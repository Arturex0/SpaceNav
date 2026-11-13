"""What the app knows, independent of how it's drawn. Pure Python - no Qt.

AppModel is fed from the GUI thread (via the bridge's signals) and the
panels read from it on their refresh timers.
"""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass, field

from ..core import PROFILE_SF, SNR_LIMIT_DB, Telemetry
from ..proto import device_link_msgs as dl
from ..proto import radio_msgs as rl
from . import formatting as f

SERIES_LEN = 20000     # points kept per time series (hours at a few Hz)
FRAMES_LEN = 3000      # rows kept in the frame log


@dataclass
class Series:
    t: deque = field(default_factory=lambda: deque(maxlen=SERIES_LEN))
    v: deque = field(default_factory=lambda: deque(maxlen=SERIES_LEN))

    def add(self, t: float, v: float | None) -> None:
        if v is not None:
            self.t.append(t)
            self.v.append(v)


# Altitude in both frames: the vehicle sends GPS above sea level (gps_alt)
# and the barometer above the pad (baro_alt), plus the pad's own GPS height
# in STATUS (1.2). gps_agl and baro_msl are the other frame of each, worked
# out here from the latest pad reference (none until a 1.2 STATUS arrives).
SERIES_NAMES = ("rssi", "snr", "margin", "gps_alt", "baro_alt", "gps_agl", "baro_msl",
                "accel", "vel_z", "temperature", "battery")


@dataclass
class EventRow:
    host_time: float
    vehicle_id: int
    source: str          # "vehicle" or "modem"
    name: str
    detail: str


@dataclass
class FrameRow:
    host_time: float
    vehicle_id: int
    seq: int
    type_name: str
    state: str
    rssi: int
    snr: float
    margin: float | None
    detail: str


class VehicleModel:
    def __init__(self, vehicle_id: int) -> None:
        self.vehicle_id = vehicle_id
        self.latest: dict[str, Telemetry] = {}           # by message type name
        self.series = {name: Series() for name in SERIES_NAMES}
        self.track_lat: deque = deque(maxlen=SERIES_LEN)
        self.track_lon: deque = deque(maxlen=SERIES_LEN)
        self.last_heard: float | None = None
        self.last_rel: float | None = None                # session time (s) of the newest frame
        self.state: int | None = None
        self.profile: int | None = None
        self.pad_gps_alt_m: float | None = None           # from STATUS; frozen on the vehicle once armed
        self.pad_pressure_pa: int | None = None

    def gps_above_pad(self, gps_alt_cm: int) -> float | None:
        alt = f.cm_to_m(gps_alt_cm)
        return None if alt is None or self.pad_gps_alt_m is None else alt - self.pad_gps_alt_m

    def baro_above_sea(self, baro_alt_cm: int) -> float | None:
        alt = f.cm_to_m(baro_alt_cm)
        return None if alt is None or self.pad_gps_alt_m is None else self.pad_gps_alt_m + alt

    def update(self, t: Telemetry, rel: float) -> None:
        self.latest[t.type_name] = t
        self.last_heard = t.host_time
        self.last_rel = rel
        self.state = t.header.state
        self.profile = t.profile

        s = self.series
        s["rssi"].add(rel, t.rssi_dbm)
        s["snr"].add(rel, t.snr_db)
        sf = PROFILE_SF.get(t.profile)
        s["margin"].add(rel, t.snr_db - SNR_LIMIT_DB[sf] if sf else None)

        m = t.message
        if isinstance(m, rl.StatusMsg):
            self.pad_gps_alt_m = f.cm_to_m(m.pad_gps_alt)
            self.pad_pressure_pa = m.pad_pressure or None
        if isinstance(m, (rl.StatusMsg, rl.FlightMsg, rl.BeaconMsg)):
            s["gps_alt"].add(rel, f.cm_to_m(m.gps_alt))
            s["gps_agl"].add(rel, self.gps_above_pad(m.gps_alt))
            s["battery"].add(rel, f.battery_v(m.battery_mv))
            lat, lon = f.degrees(m.lat), f.degrees(m.lon)
            if lat is not None and lon is not None:
                self.track_lat.append(lat)
                self.track_lon.append(lon)
        if isinstance(m, (rl.StatusMsg, rl.FlightMsg)):
            s["baro_alt"].add(rel, f.cm_to_m(m.baro_alt))
            s["baro_msl"].add(rel, self.baro_above_sea(m.baro_alt))
        if isinstance(m, rl.FlightMsg):
            s["accel"].add(rel, f.centi_g_to_g(m.accel_axial))
            s["vel_z"].add(rel, f.dm_s_to_m_s(m.vel_z))
        if isinstance(m, rl.StatusMsg):
            s["temperature"].add(rel, f.temperature_c(m.temperature))

    def latest_of(self, *type_names: str):
        """The most recent message among the given types."""
        best = None
        for name in type_names:
            t = self.latest.get(name)
            if t is not None and (best is None or t.host_time > best.host_time):
                best = t
        return best


class AppModel:
    def __init__(self) -> None:
        self.battery_cells = 0          # LiPo cells in series; 0 = detect from the voltage
        self.reset()

    def reset(self) -> None:
        self.vehicles: dict[int, VehicleModel] = {}
        self.frames: deque[FrameRow] = deque(maxlen=FRAMES_LEN)
        self.events: deque[EventRow] = deque(maxlen=FRAMES_LEN)
        self.t0: float | None = None
        self.device_info: dl.GetInfoResp | None = None
        self.device_status: dl.DeviceStatus | None = None
        self.stats: dict = {}
        self.source: str = ""
        self.is_replay = False
        self.frames_added = 0          # monotonic, lets views append only what's new
        self.events_added = 0

    def rel(self, host_time: float) -> float:
        if self.t0 is None:
            self.t0 = host_time
        return host_time - self.t0

    def vehicle(self, vehicle_id: int) -> VehicleModel:
        v = self.vehicles.get(vehicle_id)
        if v is None:
            v = self.vehicles[vehicle_id] = VehicleModel(vehicle_id)
        return v

    # ------------------------------------------------------------- inputs

    def on_telemetry(self, t: Telemetry) -> None:
        if t.duplicate:
            return
        rel = self.rel(t.host_time)
        self.vehicle(t.vehicle_id).update(t, rel)
        sf = PROFILE_SF.get(t.profile)
        self.frames.append(FrameRow(
            host_time=t.host_time, vehicle_id=t.vehicle_id, seq=t.header.seq, type_name=t.type_name,
            state=f.state_name(t.header.state), rssi=t.rssi_dbm, snr=t.snr_db,
            margin=t.snr_db - SNR_LIMIT_DB[sf] if sf else None,
            detail=("(repeat) " if t.repeat_event else "") + f.message_summary(t.message)))
        self.frames_added += 1
        if isinstance(t.message, rl.EventMsg) and not t.repeat_event:
            self._add_event(t.host_time, t.vehicle_id, "vehicle", f.event_name(t.message.event),
                            f"value {t.message.value}")

    def on_link_event(self, msg_type: int, event, host_time: float) -> None:
        if msg_type == dl.MSG_HEARTBEAT:
            self.device_status = event
        elif msg_type == dl.MSG_RADIO_EVENT:
            kind = f._name(dl.RadioEventKind, event.kind)
            cause = f._name(dl.RadioEventCause, event.cause)
            detail = f"cause {cause}"
            if event.kind in (dl.RadioEventKind.PROFILE_CHANGED, dl.RadioEventKind.SCAN_FOUND,
                              dl.RadioEventKind.SCAN_STARTED):
                detail = f"profile {f.profile_name(event.value)}, cause {cause}"
            self._add_event(host_time, 0, "modem", kind, detail)

    def on_status(self, status: dl.DeviceStatus) -> None:
        self.device_status = status

    def note(self, name: str, detail: str) -> None:
        """App-side happenings worth listing with the events (commands, connects)."""
        self._add_event(time.time(), 0, "app", name, detail)

    def _add_event(self, host_time: float, vehicle_id: int, source: str, name: str, detail: str) -> None:
        self.events.append(EventRow(host_time, vehicle_id, source, name, detail))
        self.events_added += 1
