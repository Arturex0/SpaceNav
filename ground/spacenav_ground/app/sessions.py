"""Sessions: where the app's data comes from. They run on the bridge's
asyncio thread and report through a Sink (implemented by bridge.Bridge,
or by a plain object in tests). No Qt here."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Protocol

from .. import rawlog
from ..auth import load_key
from ..cli import run_command
from ..core import CommandError, StationCore, Telemetry
from ..device_link import DeviceLink, SerialTransport
from ..proto import device_link_msgs as dl
from ..proto import radio_msgs as rl

STATS_INTERVAL_S = 1.0
STATION_RECONNECT_S = 2.0
DEFAULT_SEQ_FILE = Path.home() / ".spacenav" / "uplink_seq"


class Sink(Protocol):
    def telemetry(self, t: Telemetry) -> None: ...
    def link_event(self, msg_type: int, event, host_time: float) -> None: ...
    def started(self, info: dl.GetInfoResp | None, source: str, replay: bool) -> None: ...
    def device_status(self, status: dl.DeviceStatus) -> None: ...
    def stats(self, snapshot: dict) -> None: ...
    def ended(self, reason: str) -> None: ...
    def notice(self, text: str) -> None: ...     # something worth telling the user (e.g. reconnecting)


def stats_snapshot(core: StationCore, link: DeviceLink | None) -> dict:
    """A copy of everything the link panel shows, taken on the asyncio thread
    so the GUI never iterates over dicts the core is changing."""
    vehicles = {}
    for vid, vs in list(core.vehicles.items()):
        s = vs.stats
        vehicles[vid] = dict(
            received=s.received, lost=s.lost, loss_ratio=s.loss_ratio, duplicates=s.duplicates,
            reboots=s.reboots, rejected=dict(s.rejected), rssi=s.last_rssi_dbm, snr=s.last_snr_db,
            margin=s.last_margin_db, last_rx=s.last_rx_host_time, interval=vs.frame_interval_s,
            nonce_known=vs.nonce is not None,
        )
    snap = {"vehicles": vehicles, "rejected": dict(core.rejected)}
    if link is not None:
        ls = link.stats
        snap["link"] = dict(events=ls.events, events_lost=ls.events_lost, timeouts=ls.timeouts,
                            bad_frames=ls.deframer.bad_cobs + ls.deframer.bad_crc + ls.deframer.too_short
                            + ls.deframer.too_long)
    return snap


class LiveSession:
    """A device on USB: its link port, a StationCore, optionally a raw log."""

    replay = False

    def __init__(self, port: str, sink: Sink, *, log_path: str | None = None,
                 key_file: str | None = None) -> None:
        self.port = port
        self.sink = sink
        self.log_path = log_path
        self.key = load_key(key_file) if key_file else None
        self.link: DeviceLink | None = None
        self.core: StationCore | None = None
        self.info: dl.GetInfoResp | None = None
        self._log = None
        self._tasks: list[asyncio.Task] = []

    @property
    def capabilities(self) -> int:
        return self.info.capabilities if self.info else 0

    async def start(self) -> None:
        self.link = DeviceLink(SerialTransport(self.port))
        await self.link.start()
        try:
            self.info = await self.link.handshake()
            self._log = rawlog.RawLogWriter(self.log_path) if self.log_path else None
            self.core = StationCore(self.link, key=self.key, raw_log=self._log, uplink_seq_file=DEFAULT_SEQ_FILE)
            self.core.subscribe(self.sink.telemetry)
            self.link.on_event(lambda t, e, h: self.sink.link_event(t, e, time.time()))
            self.sink.started(self.info, self.port, False)
            self.sink.device_status(await self.link.request(dl.MSG_GET_STATUS))
        except BaseException:
            await self.link.close()
            raise
        self._tasks = [asyncio.create_task(self._stats_loop()), asyncio.create_task(self._watch())]

    async def _stats_loop(self) -> None:
        while True:
            self.sink.stats(stats_snapshot(self.core, self.link))
            await asyncio.sleep(STATS_INTERVAL_S)

    async def _watch(self) -> None:
        await self.link.wait_closed()
        await self._shutdown()
        self.sink.ended("the device disconnected")

    async def _shutdown(self) -> None:
        for t in self._tasks:
            if t is not asyncio.current_task():
                t.cancel()
        if self._log:
            self._log.close()
            self._log = None

    async def stop(self) -> None:
        await self._shutdown()
        if self.link:
            await self.link.close()
        self.sink.ended("disconnected")

    def set_key(self, key_file: str | None) -> None:
        self.key = load_key(key_file) if key_file else None
        if self.core:
            self.core.key = self.key

    async def request(self, msg_type: int, req=None):
        return await self.link.request(msg_type, req)

    async def command(self, vehicle_id: int, words: list[str]):
        return await run_command(self.core, vehicle_id, words)


class ReplaySession:
    """A recording from `spacenav monitor --log` or the app's own recorder,
    played back through a fresh StationCore - live, faster, or all at once."""

    replay = True
    capabilities = dl.Capability.RADIO

    def __init__(self, path: str, sink: Sink, *, speed: float | None = 1.0) -> None:
        self.path = path
        self.sink = sink
        self.speed = speed            # None = as fast as possible
        self.core = StationCore()
        self.core.subscribe(sink.telemetry)
        self._task: asyncio.Task | None = None
        self.frames = 0

    async def start(self) -> None:
        records = list(rawlog.iter_records(self.path))   # read errors surface here, before "started"
        self.sink.started(None, self.path, True)
        self._task = asyncio.create_task(self._play(records))

    async def _play(self, records: list[dict]) -> None:
        prev_t = None
        last_stats = 0.0
        try:
            for rec in records:
                t = rec.get("t", 0.0)
                if self.speed and prev_t is not None and t > prev_t:
                    await asyncio.sleep(min(t - prev_t, 5.0) / self.speed)   # long gaps squeezed to 5 s
                prev_t = t
                if rec.get("event") == "rx_frame":
                    self.core.handle_rx_frame(rawlog.rx_frame_from_record(rec), t)
                    self.frames += 1
                else:
                    ev = rawlog.event_from_record(rec)
                    if ev:
                        self.sink.link_event(ev[0], ev[1], t)
                        if ev[0] == dl.MSG_HEARTBEAT:
                            self.sink.device_status(ev[1])
                if time.time() - last_stats > STATS_INTERVAL_S:
                    last_stats = time.time()
                    self.sink.stats(stats_snapshot(self.core, None))
                    if not self.speed:
                        await asyncio.sleep(0)       # stay responsive while loading everything
            self.sink.stats(stats_snapshot(self.core, None))
            self.sink.ended(f"replay finished - {self.frames} frames")
        except asyncio.CancelledError:
            self.sink.stats(stats_snapshot(self.core, None))
            raise

    async def stop(self) -> None:
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self.sink.ended("replay stopped")

    def set_key(self, key_file: str | None) -> None:
        pass


class StationSession:
    """A ground station over the network. Its records feed a local
    StationCore exactly like a replay (so every panel works the same), and
    commands go to the station, which signs and sends them. If the
    connection drops it keeps retrying, then catches up on what it missed -
    the station keeps recording meanwhile."""

    replay = False

    def __init__(self, address: str, sink: Sink, *, log_path: str | None = None) -> None:
        self.address = address
        self.sink = sink
        self.log_path = log_path
        self.core = StationCore()
        self.core.subscribe(sink.telemetry)
        self.client = None
        self.hello: dict = {}
        self.info: dl.GetInfoResp | None = None
        self.station_status: dict = {}
        self.tracker: dict | None = None          # the station's tracker: snapshot + live status
        self.connection = "connecting"
        self.last_record_time: float | None = None
        self._log = None
        self._tasks: list[asyncio.Task] = []
        self._stopping = False

    @property
    def source(self) -> str:
        return f"station {self.address}"

    @property
    def capabilities(self) -> int:
        return self.info.capabilities if self.info else 0

    @property
    def may_command(self) -> bool:
        return bool(self.hello.get("may_command"))

    @property
    def station_has_key(self) -> bool:
        return bool(self.hello.get("key"))

    def _new_client(self):
        from ..station.client import StationClient
        return StationClient(self.address, on_record=self._on_record, on_message=self._on_message)

    async def start(self) -> None:
        self.client = self._new_client()
        self._apply_hello(await self.client.connect())
        self._log = rawlog.RawLogWriter(self.log_path) if self.log_path else None
        self.connection = "connected"
        self.sink.started(self.info, self.source, False)
        await self._offer_time()
        self._tasks = [asyncio.create_task(self._stats_loop()), asyncio.create_task(self._watch())]

    def _apply_hello(self, hello: dict) -> None:
        from ..station import protocol as P
        self.hello = hello
        self.info = P.info_from_dict(hello["modem"]["info"])
        self.tracker = hello.get("tracker")

    async def _offer_time(self) -> None:
        """The station's Pi has no battery-backed clock: our time helps if it
        has neither internet nor a GPS fix."""
        if self.may_command:
            try:
                await self.client.set_time()
            except Exception:
                pass

    def _on_record(self, rec: dict) -> None:
        if self._log is not None:
            self._log.write_record(rec)
        t = rec.get("t", 0.0)
        self.last_record_time = t
        if rec.get("event") == "rx_frame":
            self.core.handle_rx_frame(rawlog.rx_frame_from_record(rec), t)
            return
        ev = rawlog.event_from_record(rec)
        if ev is not None:
            self.sink.link_event(ev[0], ev[1], t)
            if ev[0] == dl.MSG_HEARTBEAT:
                self.sink.device_status(ev[1])

    def _on_message(self, msg: dict) -> None:
        from ..station import protocol as P
        if msg["type"] == P.STATUS:
            self.station_status = msg
        elif msg["type"] == P.TRACKER_STATUS:
            self.tracker = msg
        elif msg["type"] == P.MODEM:
            self.info = P.info_from_dict(msg["info"])
            self._notice(f"the station's modem {'connected on ' + msg['port'] if msg['connected'] else 'disconnected'}")
            self.sink.started(self.info, self.source, False)

    def _notice(self, text: str) -> None:
        notice = getattr(self.sink, "notice", None)
        if notice is not None:
            notice(text)

    def snapshot(self) -> dict:
        snap = stats_snapshot(self.core, None)
        snap["station"] = {**self.station_status, "connection": self.connection, "address": self.address,
                           "name": self.hello.get("station", {}).get("name"),
                           "version": self.hello.get("station", {}).get("version"),
                           "may_command": self.may_command, "key": self.station_has_key}
        snap["tracker"] = self.tracker
        return snap

    async def _stats_loop(self) -> None:
        while True:
            self.sink.stats(self.snapshot())
            await asyncio.sleep(STATS_INTERVAL_S)

    async def _watch(self) -> None:
        while not self._stopping:
            await self.client.wait_closed()
            if self._stopping:
                return
            self.connection = "reconnecting"
            self._notice("lost the connection to the station - reconnecting")
            while not self._stopping:
                await asyncio.sleep(STATION_RECONNECT_S)
                client = self._new_client()
                try:
                    hello = await client.connect(since=self.last_record_time)
                except asyncio.CancelledError:
                    raise
                except Exception:          # refused, unreachable, timed out: keep trying
                    continue
                self.client = client
                self._apply_hello(hello)
                self.connection = "connected"
                self._notice("reconnected to the station")
                self.sink.started(self.info, self.source, False)
                await self._offer_time()
                break

    async def stop(self) -> None:
        self._stopping = True
        for t in self._tasks:
            t.cancel()
        if self.client is not None:
            await self.client.close()
        if self._log is not None:
            self._log.close()
            self._log = None
        self.sink.ended("disconnected")

    def set_key(self, key_file: str | None) -> None:
        pass                       # the station signs with its own key

    async def command(self, vehicle_id: int, words: list[str]) -> rl.AckMsg:
        r = await self.client.command(vehicle_id, words)
        return rl.AckMsg(ack_seq=0, command=r["command"], result=r["result"], data=bytes.fromhex(r["data"]))

    async def tracker_request(self, action: str, **args) -> dict:
        """An antenna tracker action through the station (protocol 'tracker')."""
        return await self.client.request("tracker", action=action, timeout=15.0, **args)

    async def station_settings(self, values: dict | None = None) -> dict:
        return (await self.client.request("settings", values=values))["settings"]

    async def load_settings(self) -> dict:
        """Everything the settings dialog shows: station settings, and the tracker's config if there is one."""
        out = {"station": await self.station_settings(), "tracker": None}
        if self.tracker and self.tracker.get("connected"):
            out["tracker"] = (await self.tracker_request("get_config"))["config"]
        return out

    async def save_settings(self, station: dict | None, tracker: dict | None) -> str:
        done = []
        if station:
            await self.station_settings(station)
            done.append("station settings")
        if tracker:
            await self.tracker_request("set_config", fields=tracker)
            await self.tracker_request("save_config")
            done.append("tracker settings (saved in the tracker)")
        return "saved " + " and ".join(done) if done else "nothing changed"

    async def request(self, msg_type: int, req=None):
        from ..station import protocol as P
        name = P.DEVICE_REQUEST_NAMES.get(msg_type)
        if name is None:
            raise CommandError("not available through the ground station")
        resp = await self.client.device(name, P.to_jsonable(req) if req is not None else {})
        cls = dl.RESPONSES.get(msg_type)
        return P.from_jsonable(cls, resp) if cls is not None and resp else None
