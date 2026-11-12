"""The ground station: one modem, a recorder, and a WebSocket server that
any number of clients watch and command through.

Everything runs on one asyncio event loop. The modem's events are recorded
first and then broadcast, so what a client sees is exactly what's on disk.
"""

from __future__ import annotations

import asyncio
import dataclasses
import ipaddress
import logging
import socket
import time
from collections import deque
from pathlib import Path
from typing import Awaitable, Callable

from websockets.asyncio.server import ServerConnection, serve
from websockets.exceptions import ConnectionClosed

from .. import __version__, rawlog
from ..cli import parse_command, run_command
from ..core import CommandError, CommandTimeout, StationCore, Telemetry
from ..device_link import REBOOT_MAGIC, DeviceLink, DeviceLinkError
from ..proto import device_link_msgs as dl
from ..proto import radio_msgs as rl
from . import protocol as P
from .clock import Clock
from .geo import look_angles
from .gps import NmeaGps
from .modem import find_modem_port, open_modem
from .tracker import StationSettings, Tracker

log = logging.getLogger("spacenav.station")

MODEM_RETRY_S = 2.0
STATUS_INTERVAL_S = 1.0
MAX_CLIENT_BACKLOG = 5000        # queued messages before a client counts as stuck
POSITION_MAX_AGE_S = 600.0       # older vehicle positions aren't pointed at
UNKNOWN_I32 = -(2 ** 31)

# Networks whose clients may send commands; anyone else may only watch.
# The station's own Wi-Fi network and the Pi itself (including SSH tunnels).
DEFAULT_COMMAND_NETWORKS = ("127.0.0.0/8", "::1/128", "192.168.4.0/24")


class _Client:
    """One connected client and its outgoing queue. Sending never blocks the
    station: messages queue up per client, and a client that stops reading
    is disconnected rather than slowing everyone else down."""

    def __init__(self, ws: ServerConnection, peer: str, may_command: bool) -> None:
        self.ws = ws
        self.peer = peer
        self.may_command = may_command
        self.subscribed = False
        self.closed = False
        self.queue: asyncio.Queue[str] = asyncio.Queue()

    def send(self, msg: dict | str) -> None:
        if self.closed:
            return
        if self.queue.qsize() >= MAX_CLIENT_BACKLOG:
            log.warning("client %s isn't keeping up - disconnecting it", self.peer)
            self.closed = True
            asyncio.get_running_loop().create_task(self.ws.close(1013, "too far behind"))
            return
        self.queue.put_nowait(msg if isinstance(msg, str) else P.encode(msg))

    async def run_sender(self) -> None:
        try:
            while True:
                await self.ws.send(await self.queue.get())
        except ConnectionClosed:
            self.closed = True


class Station:
    def __init__(self, *, recordings_dir: Path, key: bytes | None = None, seq_file: Path | None = None,
                 modem_port: str | None = None, gps: NmeaGps | None = None, clock: Clock | None = None,
                 command_networks=DEFAULT_COMMAND_NETWORKS, history_len: int = 50000, name: str | None = None,
                 opener: Callable[[str], Awaitable[DeviceLink]] = open_modem,
                 finder: Callable[[], str | None] = find_modem_port,
                 settings_path: Path | None = None, tracker: bool = True, tracker_kwargs: dict | None = None) -> None:
        self.recordings_dir = Path(recordings_dir)
        self.key = key
        self.seq_file = seq_file
        self.modem_port = modem_port          # None: find one
        self.gps = gps
        self.clock = clock or Clock()
        self.command_networks = [ipaddress.ip_network(n, strict=False) for n in command_networks]
        self.history: deque[dict] = deque(maxlen=history_len)
        self.name = name or socket.gethostname()
        self._opener = opener
        self._finder = finder

        self.clients: set[_Client] = set()
        self.link: DeviceLink | None = None
        self.core: StationCore | None = None
        self.port: str | None = None
        self.recorder: rawlog.RawLogWriter | None = None
        self.vehicle_positions: dict[int, tuple[float, float, float, float]] = {}   # lat, lon, alt, host time
        self.position_history: dict[int, deque] = {}                                # the last few of those
        self.settings_path = Path(settings_path) if settings_path else self.recordings_dir.parent / "settings.json"
        self.settings = StationSettings.load(self.settings_path)
        self.tracker = Tracker(self.settings, self.settings_path, positions=self._positions,
                               station_position=self.station_position, broadcast=self._broadcast,
                               **(tracker_kwargs or {})) if tracker else None
        self.started_at = time.time()
        self._command_lock = asyncio.Lock()
        self._record_error_logged = False
        self.on_restart: Callable[[], None] | None = None     # set by the service: stop so systemd restarts it
        self._tasks: list[asyncio.Task] = []
        self._server = None

    # ------------------------------------------------------------------ lifecycle

    async def start(self, host: str = "0.0.0.0", port: int = P.DEFAULT_PORT) -> int:
        """Starts serving and looking for the modem. Returns the TCP port
        (useful with port=0)."""
        self.recordings_dir.mkdir(parents=True, exist_ok=True)
        if self.gps is not None and hasattr(self.gps, "start"):
            self.gps.start()
        self._server = await serve(self._handle_client, host, port, max_size=2 ** 20)
        self._tasks = [asyncio.create_task(self._modem_loop()), asyncio.create_task(self._status_loop())]
        if self.tracker is not None:
            self.tracker.start()
        bound = self._server.sockets[0].getsockname()[1]
        log.info("station %s listening on %s:%d", self.name, host, bound)
        return bound

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
        for t in self._tasks:
            t.cancel()
        for t in self._tasks:
            try:
                await t
            except (asyncio.CancelledError, Exception):
                pass
        if self.gps is not None and hasattr(self.gps, "stop"):
            self.gps.stop()
        if self.tracker is not None:
            await self.tracker.stop()

    # ------------------------------------------------------------------ the modem

    async def _modem_loop(self) -> None:
        waiting_logged = False
        while True:
            port = self.modem_port or self._finder()
            if port is None:
                if not waiting_logged:
                    log.info("no modem connected - waiting for one")
                    waiting_logged = True
                await asyncio.sleep(MODEM_RETRY_S)
                continue
            try:
                link = await self._opener(port)
            except Exception as exc:          # unplugged mid-open, busy, wrong device...
                log.warning("modem on %s: %s", port, exc)
                await asyncio.sleep(MODEM_RETRY_S)
                continue
            waiting_logged = False
            await self._run_modem(port, link)
            await asyncio.sleep(MODEM_RETRY_S)

    async def _run_modem(self, port: str, link: DeviceLink) -> None:
        info = link.info
        kind = dl.DeviceType(info.device_type).name.lower()
        path = self.recordings_dir / f"{time.strftime('%Y%m%d-%H%M%S')}-{kind}.jsonl"
        self.recorder = rawlog.RawLogWriter(path)
        self.core = StationCore(link, key=self.key, uplink_seq_file=self.seq_file)
        self.core.subscribe(self._on_telemetry)
        link.on_event(self._on_event)              # after the core's own handler
        self.link, self.port = link, port
        log.info("%s connected on %s (fw %d.%d), recording to %s", kind, port,
                 info.fw_version >> 8, info.fw_version & 0xFF, path.name)
        self._broadcast({"type": P.MODEM, "connected": True, "port": port, "info": P.info_to_dict(info)})
        try:
            await link.wait_closed()
            log.warning("%s on %s disconnected", kind, port)
        finally:
            self.link = self.core = self.port = None
            self.recorder.close()
            self.recorder = None
            self._broadcast({"type": P.MODEM, "connected": False, "port": None, "info": None})
            await link.close()

    def _on_event(self, msg_type: int, event, header) -> None:
        rec = rawlog.record_from_event(msg_type, event, time.time())
        if self.recorder is not None:
            try:
                self.recorder.write_record(rec)
            except OSError as exc:        # disk full, card failing: keep serving clients anyway
                if not self._record_error_logged:
                    log.error("recording to %s failed: %s", self.recorder.path, exc)
                    self._record_error_logged = True
        self.history.append(rec)
        text = P.encode({"type": P.RECORD, "record": rec})
        for c in self.clients:
            if c.subscribed:
                c.send(text)

    def _on_telemetry(self, t: Telemetry) -> None:
        m = t.message
        if isinstance(m, (rl.StatusMsg, rl.FlightMsg, rl.BeaconMsg)) and m.lat != UNKNOWN_I32 \
                and m.lon != UNKNOWN_I32 and m.gps_alt != UNKNOWN_I32:
            pos = (m.lat * 1e-7, m.lon * 1e-7, m.gps_alt / 100.0, t.host_time)
            self.vehicle_positions[t.vehicle_id] = pos
            self.position_history.setdefault(t.vehicle_id, deque(maxlen=4)).append(pos)

    def _positions(self, vehicle_id: int) -> list:
        return list(self.position_history.get(vehicle_id, ()))

    def station_position(self) -> tuple[float, float, float] | None:
        """(lat, lon, alt) of the station: the manual position if set, else a GPS fix."""
        s = self.settings
        if s.manual_position:
            return s.station_lat, s.station_lon, s.station_alt_m
        fix = self.gps.fix if self.gps is not None else None
        if fix is not None and fix.has_fix and fix.alt_m is not None:
            return fix.lat, fix.lon, fix.alt_m
        return None

    def _broadcast(self, msg: dict) -> None:
        text = P.encode(msg)
        for c in self.clients:
            c.send(text)

    # ------------------------------------------------------------------ status

    def status(self) -> dict:
        now = time.time()
        fix = self.gps.fix if self.gps is not None else None
        pointing = {}
        here = self.station_position()
        if here is not None:
            for vid, (lat, lon, alt, t) in self.vehicle_positions.items():
                if now - t < POSITION_MAX_AGE_S:
                    la = look_angles(here, (lat, lon, alt))
                    pointing[str(vid)] = {**dataclasses.asdict(la), "age_s": round(now - t, 1)}
        return {
            "type": P.STATUS, "time": now, "uptime_s": round(now - self.started_at),
            "clock": self.clock.current_source(),
            "gps": None if fix is None else fix.as_dict(),
            "modem": {"connected": self.link is not None, "port": self.port},
            "recording": self.recorder.path.name if self.recorder else None,
            "clients": len(self.clients), "key": self.key is not None, "pointing": pointing,
            "position_source": "manual" if self.settings.manual_position else ("gps" if here else None),
            "tracker": self.tracker.snapshot() if self.tracker is not None else None,
        }

    async def _status_loop(self) -> None:
        while True:
            await asyncio.sleep(STATUS_INTERVAL_S)
            self._broadcast(self.status())

    # ------------------------------------------------------------------ clients

    def may_command(self, peer: str) -> bool:
        try:
            addr = ipaddress.ip_address(peer.split("%")[0])
        except ValueError:
            return False
        if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
            addr = addr.ipv4_mapped
        return any(addr in net for net in self.command_networks if net.version == addr.version)

    def hello(self, client: _Client) -> dict:
        return {
            "type": P.HELLO, "protocol": P.PROTOCOL_VERSION, "time": time.time(),
            "station": {"name": self.name, "version": __version__},
            "modem": {"connected": self.link is not None, "port": self.port,
                      "info": P.info_to_dict(self.link.info if self.link else None)},
            "may_command": client.may_command, "key": self.key is not None,
            "tracker": self.tracker.snapshot() if self.tracker is not None else None,
        }

    async def _handle_client(self, ws: ServerConnection) -> None:
        peer = ws.remote_address[0] if ws.remote_address else "?"
        client = _Client(ws, peer, self.may_command(peer))
        self.clients.add(client)
        sender = asyncio.create_task(client.run_sender())
        log.info("client %s connected (%s)", peer, "may command" if client.may_command else "watch only")
        try:
            client.send(self.hello(client))
            async for raw in ws:
                try:
                    msg = P.decode(raw)
                except ValueError:
                    log.warning("client %s sent something that isn't a station message", peer)
                    continue
                self._dispatch(client, msg)
        except ConnectionClosed:
            pass
        finally:
            client.closed = True
            self.clients.discard(client)
            sender.cancel()
            log.info("client %s disconnected", peer)

    def _dispatch(self, client: _Client, msg: dict) -> None:
        kind = msg["type"]
        if kind == P.SUBSCRIBE:
            self._subscribe(client, msg.get("since"))
        elif kind == P.COMMAND:
            asyncio.get_running_loop().create_task(self._reply(client, msg, self._command(client, msg)))
        elif kind == P.DEVICE:
            asyncio.get_running_loop().create_task(self._reply(client, msg, self._device(client, msg)))
        elif kind == P.SET_TIME:
            asyncio.get_running_loop().create_task(self._reply(client, msg, self._set_time(client, msg)))
        elif kind == P.TRACKER:
            asyncio.get_running_loop().create_task(self._reply(client, msg, self._tracker(client, msg)))
        elif kind == P.SETTINGS:
            asyncio.get_running_loop().create_task(self._reply(client, msg, self._settings(client, msg)))
        elif kind == P.STATION:
            asyncio.get_running_loop().create_task(self._reply(client, msg, self._station_action(client, msg)))
        else:
            client.send({"type": P.REPLY, "id": msg.get("id"), "ok": False, "kind": P.E_BAD_REQUEST,
                         "error": f"unknown message type {kind!r}"})

    def _subscribe(self, client: _Client, since) -> None:
        # No await between taking the history and setting `subscribed`: every
        # record is either in the history sent here or broadcast afterwards.
        records = [r for r in self.history if since is None or r["t"] > since]
        for i in range(0, max(len(records), 1), P.HISTORY_CHUNK):
            chunk = records[i:i + P.HISTORY_CHUNK]
            client.send({"type": P.HISTORY, "records": chunk, "final": i + P.HISTORY_CHUNK >= len(records)})
        client.subscribed = True

    async def _reply(self, client: _Client, msg: dict, work) -> None:
        try:
            result = await work
            reply = {"type": P.REPLY, "id": msg.get("id"), "ok": True, "result": result}
        except _Refused as exc:
            reply = {"type": P.REPLY, "id": msg.get("id"), "ok": False, "kind": exc.kind, "error": str(exc)}
        except Exception as exc:          # never let one request take the station down
            log.exception("request %s failed", msg.get("type"))
            reply = {"type": P.REPLY, "id": msg.get("id"), "ok": False, "kind": P.E_FAILED,
                     "error": f"{type(exc).__name__}: {exc}"}
        client.send(reply)

    def _require_command_rights(self, client: _Client) -> None:
        if not client.may_command:
            nets = ", ".join(str(n) for n in self.command_networks)
            raise _Refused(P.E_NOT_ALLOWED, f"this connection ({client.peer}) may only watch - commands are "
                                            f"accepted from {nets}")

    async def _command(self, client: _Client, msg: dict) -> dict:
        self._require_command_rights(client)
        try:
            vehicle = int(msg["vehicle"])
            words = [str(w) for w in msg["words"]]
            parse_command(words)
        except (KeyError, TypeError, ValueError) as exc:
            raise _Refused(P.E_BAD_REQUEST, str(exc)) from exc
        if self.key is None:
            raise _Refused(P.E_NO_KEY, "the station has no vehicle key - set key_file in its configuration")
        # One command on the air at a time, whoever sent it.
        async with self._command_lock:
            core = self.core
            if core is None:
                raise _Refused(P.E_NO_MODEM, "no modem is connected to the station")
            log.info("command from %s to vehicle %d: %s", client.peer, vehicle, " ".join(words))
            try:
                ack = await run_command(core, vehicle, words)
            except CommandTimeout as exc:
                raise _Refused(P.E_TIMEOUT, str(exc)) from exc
            except (CommandError, DeviceLinkError, ConnectionError, asyncio.TimeoutError) as exc:
                raise _Refused(P.E_FAILED, str(exc) or type(exc).__name__) from exc
            attempts = core.last_command_attempts
        result_name = rl.AckResult(ack.result).name if ack.result in rl.AckResult._value2member_map_ else str(ack.result)
        log.info("command %s -> %s (%d attempts)", " ".join(words), result_name, attempts)
        return {"command": ack.command, "result": ack.result, "result_name": result_name,
                "data": ack.data.hex(), "attempts": attempts}

    async def _device(self, client: _Client, msg: dict) -> dict:
        name = msg.get("request")
        if name not in P.DEVICE_REQUESTS:
            raise _Refused(P.E_BAD_REQUEST, f"unknown device request {name!r}")
        if name != "get_status":
            self._require_command_rights(client)
        msg_type, cls = P.DEVICE_REQUESTS[name]
        try:
            req = P.from_jsonable(cls, msg.get("fields") or {}) if cls else None
            if name == "reboot":
                req = dl.RebootReq(magic=REBOOT_MAGIC)
        except (KeyError, TypeError, ValueError) as exc:
            raise _Refused(P.E_BAD_REQUEST, f"bad fields for {name}: {exc}") from exc
        link = self.link
        if link is None:
            raise _Refused(P.E_NO_MODEM, "no modem is connected to the station")
        try:
            resp = await link.request(msg_type, req)
        except DeviceLinkError as exc:
            raise _Refused(P.E_FAILED, str(exc)) from exc
        except (asyncio.TimeoutError, ConnectionError) as exc:
            raise _Refused(P.E_FAILED, "the modem didn't answer") from exc
        log.info("device request %s from %s: done", name, client.peer)
        # None for an empty response (a request that only says "done").
        return {"response": (P.to_jsonable(resp) or None) if resp is not None else None}

    async def _tracker(self, client: _Client, msg: dict) -> dict:
        if self.tracker is None:
            raise _Refused(P.E_BAD_REQUEST, "this station has tracker support turned off")
        action = msg.get("action")
        if action not in P.TRACKER_READ_ONLY:
            self._require_command_rights(client)
        args = {k: v for k, v in msg.items() if k not in ("type", "id", "action")}
        try:
            result = await self.tracker.request(str(action), args)
        except LookupError as exc:
            raise _Refused(P.E_NO_MODEM, str(exc)) from exc
        except (KeyError, TypeError, ValueError) as exc:
            raise _Refused(P.E_BAD_REQUEST, str(exc) or type(exc).__name__) from exc
        except DeviceLinkError as exc:
            raise _Refused(P.E_FAILED, f"the tracker refused it: {exc}") from exc
        except (asyncio.TimeoutError, ConnectionError) as exc:
            raise _Refused(P.E_FAILED, "the tracker didn't answer") from exc
        if action not in P.TRACKER_READ_ONLY:
            log.info("tracker %s from %s", action, client.peer)
        return result

    async def _settings(self, client: _Client, msg: dict) -> dict:
        values = msg.get("values")
        if values:
            self._require_command_rights(client)
            if not isinstance(values, dict):
                raise _Refused(P.E_BAD_REQUEST, "values must be an object")
            backup = dataclasses.asdict(self.settings)
            try:
                self.settings.update(values)
            except (TypeError, ValueError) as exc:
                self.settings.update(backup)
                raise _Refused(P.E_BAD_REQUEST, str(exc)) from exc
            self.settings.save(self.settings_path)
            log.info("settings changed by %s: %s", client.peer, ", ".join(sorted(values)))
        return {"settings": dataclasses.asdict(self.settings)}

    async def _station_action(self, client: _Client, msg: dict) -> dict:
        self._require_command_rights(client)
        if msg.get("action") != "restart":
            raise _Refused(P.E_BAD_REQUEST, f"unknown station action {msg.get('action')!r}")
        if self.on_restart is None:
            raise _Refused(P.E_FAILED, "this station can't restart itself (not running as a service)")
        log.warning("restart requested by %s", client.peer)
        asyncio.get_running_loop().call_later(0.5, self.on_restart)      # after the reply is out
        return {"restarting": True}

    async def _set_time(self, client: _Client, msg: dict) -> dict:
        self._require_command_rights(client)
        try:
            t = float(msg["unix"])
        except (KeyError, TypeError, ValueError) as exc:
            raise _Refused(P.E_BAD_REQUEST, "set_time needs a numeric 'unix'") from exc
        changed = self.clock.offer(t, "client")
        return {"changed": changed, "clock": self.clock.current_source()}


class _Refused(Exception):
    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind
