"""StationCore - what the ground does with a device link (docs/protocols.md
1.7, 1.12, 1.13, 1.15): validates and decodes every received frame, keeps
per-vehicle link statistics, de-duplicates events, and sends authenticated
commands with retries until they're acknowledged.

The same core runs inside the desktop app for a USB modem/handheld and on
the Pi station daemon; replaying a raw log feeds it exactly like live data.
"""

from __future__ import annotations

import asyncio
import random
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import auth, radio_frame
from .proto import DecodeError
from .proto import device_link_msgs as dl
from .proto import radio_msgs as rl

# Demodulation SNR limit per spreading factor (SX1276 datasheet) - the
# link margin is how far above this the last packet arrived.
SNR_LIMIT_DB = {7: -7.5, 8: -10.0, 9: -12.5, 10: -15.0, 11: -17.5, 12: -20.0}
PROFILE_SF = {rl.Profile.FLIGHT: 9, rl.Profile.BEACON: 11}

RECENT_SEQS = 64

# Frames sent on the vehicle's fixed schedule - their spacing is how often
# it opens a talk window, which sets how long a command attempt should wait.
SCHEDULED_TYPES = (rl.MSG_STATUS, rl.MSG_FLIGHT, rl.MSG_BEACON, rl.MSG_SUMMARY)
DEFAULT_FRAME_INTERVAL_S = 1.0


class CommandError(Exception):
    """A command couldn't be sent (no key, nothing heard from the vehicle yet...)."""


class CommandTimeout(CommandError):
    """No ACK after every attempt."""


@dataclass
class LinkStats:
    received: int = 0
    lost: int = 0
    duplicates: int = 0
    reboots: int = 0
    rejected: dict[str, int] = field(default_factory=dict)   # by validation step
    last_rssi_dbm: int | None = None
    last_snr_db: float | None = None
    last_margin_db: float | None = None
    last_rx_host_time: float | None = None

    @property
    def loss_ratio(self) -> float:
        total = self.received + self.lost
        return self.lost / total if total else 0.0


@dataclass
class Telemetry:
    """One valid frame from a vehicle, decoded."""
    vehicle_id: int
    host_time: float
    header: rl.FrameHeader
    type_name: str
    message: object | None        # decoded payload, None for an unknown type
    rssi_dbm: int
    snr_db: float
    freq_error_hz: int
    profile: int
    raw: bytes
    duplicate: bool = False       # same seq seen before (e.g. heard twice)
    repeat_event: bool = False    # an EVENT copy already reported


@dataclass
class VehicleState:
    vehicle_id: int
    stats: LinkStats = field(default_factory=LinkStats)
    boot: int | None = None
    last_seq: int | None = None
    recent_seqs: deque = field(default_factory=lambda: deque(maxlen=RECENT_SEQS))
    nonce: int | None = None              # from STATUS - needed to sign commands
    last_status: rl.StatusMsg | None = None
    last_id: rl.IdMsg | None = None
    flight_state: int | None = None
    events_seen: set = field(default_factory=set)
    unix_time_at_boot: int = 0
    frame_interval_s: float | None = None    # smoothed spacing of scheduled frames
    last_scheduled_time: float | None = None


class StationCore:
    def __init__(self, link=None, *, key: bytes | None = None, raw_log=None,
                 uplink_seq_file: str | Path | None = None) -> None:
        self.link = link
        self.key = key
        self.raw_log = raw_log
        self.vehicles: dict[int, VehicleState] = {}
        self.rejected: dict[str, int] = {}     # frames not attributable to a vehicle
        self.modem_profile: int = rl.Profile.FLIGHT
        self._subscribers: list[Callable[[Telemetry], None]] = []
        self._acks: dict[tuple[int, int], asyncio.Future] = {}
        self._seq_file = Path(uplink_seq_file) if uplink_seq_file else None
        self._uplink_seq = self._load_seq()
        self._start = time.time()
        self.last_command_attempts = 0     # transmissions the last send_command() needed
        if link is not None:
            link.on_event(self._on_link_event)

    # ------------------------------------------------------------------ subscriptions

    def subscribe(self, callback: Callable[[Telemetry], None]) -> None:
        self._subscribers.append(callback)

    def vehicle(self, vehicle_id: int) -> VehicleState:
        vs = self.vehicles.get(vehicle_id)
        if vs is None:
            vs = self.vehicles[vehicle_id] = VehicleState(vehicle_id)
        return vs

    # ------------------------------------------------------------------ receive

    def _on_link_event(self, msg_type: int, event, header) -> None:
        if msg_type == dl.MSG_RX_FRAME:
            host_time = (self.link.device_to_host_time(event.rx_time_us)
                         if self.link is not None else None) or time.time()
            self.handle_rx_frame(event, host_time)
        elif msg_type == dl.MSG_HEARTBEAT:
            self.modem_profile = event.profile
        elif msg_type == dl.MSG_RADIO_EVENT and event.kind == dl.RadioEventKind.PROFILE_CHANGED:
            self.modem_profile = event.value
        if self.raw_log is not None:
            self.raw_log.write_event(msg_type, event, time.time())

    def _reject(self, reason: str, vs: VehicleState | None = None) -> None:
        target = vs.stats.rejected if vs else self.rejected
        target[reason] = target.get(reason, 0) + 1

    def handle_rx_frame(self, evt: dl.RxFrameEvt, host_time: float) -> Telemetry | None:
        """Validation steps 1-7 of docs/protocols.md 1.7, then decode and
        account. Returns the Telemetry delivered to subscribers, if any."""
        if not evt.status & dl.RxStatus.LORA_CRC_OK:
            self._reject("lora_crc")
            return None
        try:
            frame = radio_frame.parse(evt.frame)
        except radio_frame.FrameError as exc:
            self._reject(exc.reason)
            return None
        if frame.direction != radio_frame.DIR_DOWN:
            self._reject("uplink")            # another ground station, or our own echo
            return None

        h = frame.header
        vs = self.vehicle(h.vehicle_id)
        try:
            message = frame.message()
        except DecodeError:
            self._reject("short_payload", vs)
            return None

        st = vs.stats
        duplicate = self._account_seq(vs, h)
        snr_db = evt.snr_q4 / 4.0
        st.last_rssi_dbm = evt.rssi_dbm
        st.last_snr_db = snr_db
        sf = PROFILE_SF.get(radio_frame.flags_profile(h.flags))
        st.last_margin_db = snr_db - SNR_LIMIT_DB[sf] if sf else None
        st.last_rx_host_time = host_time
        vs.flight_state = h.state

        if h.type in SCHEDULED_TYPES and not duplicate:
            if vs.last_scheduled_time is not None:
                gap = host_time - vs.last_scheduled_time
                if 0.05 < gap < 60:
                    prev = vs.frame_interval_s
                    vs.frame_interval_s = gap if prev is None else 0.7 * prev + 0.3 * gap
            vs.last_scheduled_time = host_time

        repeat_event = False
        if isinstance(message, rl.StatusMsg):
            vs.last_status = message
            vs.nonce = message.session_nonce
            vs.unix_time_at_boot = message.unix_time_at_boot or vs.unix_time_at_boot
        elif isinstance(message, rl.IdMsg):
            vs.last_id = message
            vs.unix_time_at_boot = message.unix_time_at_boot or vs.unix_time_at_boot
        elif isinstance(message, rl.EventMsg):
            key = (h.boot, message.event_count)
            repeat_event = key in vs.events_seen
            vs.events_seen.add(key)
        elif isinstance(message, rl.AckMsg):
            fut = self._acks.get((h.vehicle_id, message.ack_seq))
            if fut is not None and not fut.done():
                fut.set_result(message)

        tel = Telemetry(
            vehicle_id=h.vehicle_id, host_time=host_time, header=h,
            type_name=rl.MESSAGE_NAMES.get(h.type, f"0x{h.type:02X}"), message=message,
            rssi_dbm=evt.rssi_dbm, snr_db=snr_db, freq_error_hz=evt.freq_error_hz,
            profile=evt.profile, raw=frame.raw, duplicate=duplicate, repeat_event=repeat_event,
        )
        for cb in list(self._subscribers):
            cb(tel)
        return tel

    def _account_seq(self, vs: VehicleState, h: rl.FrameHeader) -> bool:
        """Loss accounting from the sequence number (1.15). True for a duplicate."""
        st = vs.stats
        if vs.boot is not None and h.boot != vs.boot:
            st.reboots += 1
            vs.last_seq = None
            vs.recent_seqs.clear()
            vs.events_seen.clear()
        vs.boot = h.boot

        if h.seq in vs.recent_seqs:
            st.duplicates += 1
            return True
        vs.recent_seqs.append(h.seq)
        st.received += 1

        if vs.last_seq is not None:
            ahead = (h.seq - vs.last_seq) & 0xFFFF
            if 0 < ahead < 0x8000:
                st.lost += ahead - 1
                vs.last_seq = h.seq
            # else: an older frame arriving late - received, not a gap
        else:
            vs.last_seq = h.seq
        return False

    # ------------------------------------------------------------------ commands

    def _load_seq(self) -> int:
        if self._seq_file and self._seq_file.exists():
            try:
                return int(self._seq_file.read_text().strip()) & 0xFFFF
            except ValueError:
                pass
        return random.randrange(0x10000)

    def _next_uplink_seq(self) -> int:
        # Persisted so a restarted ground station keeps counting upwards -
        # the vehicle drops anything that isn't newer than its last command.
        self._uplink_seq = (self._uplink_seq + 1) & 0xFFFF
        if self._seq_file:
            self._seq_file.parent.mkdir(parents=True, exist_ok=True)
            self._seq_file.write_text(str(self._uplink_seq))
        return self._uplink_seq

    def attempt_timeout_for(self, vehicle_id: int) -> float:
        """How long one command attempt waits for its ACK: a bit more than one
        talk-window period (the spacing of the vehicle's scheduled frames)
        plus a command and an ACK on air."""
        vs = self.vehicles.get(vehicle_id)
        interval = (vs.frame_interval_s if vs and vs.frame_interval_s else DEFAULT_FRAME_INTERVAL_S)
        return min(max(1.5 * interval + 0.8, 1.5), 15.0)

    async def send_command(self, vehicle_id: int, command: int, args: bytes = b"", *,
                           attempts: int = 4, attempt_timeout: float | None = None) -> rl.AckMsg:
        """Sends one authenticated command and waits for its ACK, retrying
        the identical frame (same seq, same MAC) in later talk windows. The
        vehicle answers a retry from its ACK cache without running it twice.
        attempt_timeout defaults to attempt_timeout_for(vehicle_id)."""
        if self.link is None:
            raise CommandError("no device link")
        if self.key is None:
            raise CommandError("no authentication key loaded")
        vs = self.vehicles.get(vehicle_id)
        if vs is None or vs.nonce is None:
            raise CommandError(f"no STATUS heard from vehicle {vehicle_id} yet - its session nonce is unknown")

        if attempt_timeout is None:
            attempt_timeout = self.attempt_timeout_for(vehicle_id)
        seq = self._next_uplink_seq()
        frame = auth.build_command_frame(
            self.key, vs.nonce, vehicle_id, seq, command, args,
            profile=self.modem_profile, time_ms=int((time.time() - self._start) * 1000),
        )
        fut = asyncio.get_running_loop().create_future()
        self._acks[(vehicle_id, seq)] = fut
        self.last_command_attempts = 0
        try:
            for _ in range(attempts):
                self.last_command_attempts += 1
                await self.link.request(dl.MSG_TRANSMIT, dl.TransmitReq(
                    timing=dl.TxTiming.NEXT_TALK_WINDOW, vehicle_id=vehicle_id,
                    expire_ms=int(attempt_timeout * 1000), frame=frame))
                try:
                    return await asyncio.wait_for(asyncio.shield(fut), attempt_timeout)
                except asyncio.TimeoutError:
                    continue
            raise CommandTimeout(f"no ACK for command 0x{command:02X} after {attempts} attempts")
        finally:
            self._acks.pop((vehicle_id, seq), None)

    async def arm(self, vehicle_id: int, **kw) -> rl.AckMsg:
        """Two-step arming (1.11): ARM_REQUEST returns a token, ARM_CONFIRM sends it back."""
        first = await self.send_command(vehicle_id, rl.Command.ARM_REQUEST, **kw)
        if first.result != rl.AckResult.PENDING_CONFIRM:
            return first
        token = rl.AckArmToken.decode(first.data).token
        return await self.send_command(vehicle_id, rl.Command.ARM_CONFIRM,
                                       rl.ArgsArmConfirm(token=token).encode(), **kw)
