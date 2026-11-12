"""The antenna tracker, seen from the station: the motion controller on USB
(firmware/tracker), pointing a vehicle's direction into the mount's own
angles, and following a vehicle.

The mount: azimuth turns forever (slip ring); elevation is a tilt where 0 is
straight up and -90 / +90 are the two horizons (the home switch is at -90).
So every direction can be reached two ways - leaning toward the target, or
turned round 180 degrees and leaning over the top - and the tracker picks
the one that needs less movement, which keeps it smooth through the zenith.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import logging
import math
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from ..device_link import DeviceLink, DeviceLinkError, SerialTransport
from ..ports import find_ports
from ..proto import device_link_msgs as dl
from . import protocol as P
from .geo import look_angles

log = logging.getLogger("spacenav.station.tracker")

RETRY_S = 2.0
STATUS_FORWARD_S = 0.1          # live tracker status to clients at 10 Hz
FOLLOW_STALE_S = 10.0           # don't point at positions older than this
EXTRAPOLATE_MAX_S = 3.0
FLIP_HYSTERESIS_DEG = 20.0      # only change sides if it saves this much azimuth travel


# --------------------------------------------------------------------------- settings

@dataclass
class StationSettings:
    """Station settings that the app can change over the network (saved in
    the station's state directory). The service's own network settings
    stay in station.toml."""
    # The true azimuth the mount's front faces when its azimuth reads 0
    # (set by "calibrate north": point at something of known azimuth).
    tracker_north_deg: float = 0.0
    # Follow: which vehicle (0 = none), how far ahead to aim, how often.
    follow_vehicle: int = 0
    follow_lead_s: float = 0.3
    follow_rate_hz: float = 10.0
    min_elevation_deg: float = -2.0          # never aim lower than this
    allow_flip: bool = True                  # use the over-the-top solution when it's shorter
    # Where the station is, if it has no GPS fix (or to override it).
    manual_position: bool = False
    station_lat: float = 0.0
    station_lon: float = 0.0
    station_alt_m: float = 0.0

    @classmethod
    def load(cls, path: Path) -> "StationSettings":
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            return cls()
        known = {f.name for f in dataclasses.fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known})

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(dataclasses.asdict(self), indent=2))
        tmp.replace(path)

    def update(self, values: dict) -> None:
        """Applies a partial update, with type checks. Raises ValueError."""
        types = {f.name: f.type for f in dataclasses.fields(self)}
        for k, v in values.items():
            if k not in types:
                raise ValueError(f"unknown setting {k!r}")
            t = types[k]
            if t in (float, "float"):
                v = float(v)
                if not math.isfinite(v):
                    raise ValueError(f"{k} must be a number")
            elif t in (int, "int"):
                v = int(v)
            elif t in (bool, "bool"):
                v = bool(v)
            setattr(self, k, v)
        if not 0 <= self.follow_vehicle <= 254:
            raise ValueError("follow_vehicle must be 0-254")
        if not 1 <= self.follow_rate_hz <= 50:
            raise ValueError("follow_rate_hz must be 1-50")
        if not 0 <= self.follow_lead_s <= 5:
            raise ValueError("follow_lead_s must be 0-5")
        if not -90 <= self.station_lat <= 90 or not -180 <= self.station_lon <= 180:
            raise ValueError("station position out of range")


# --------------------------------------------------------------------------- pointing

def wrap180(deg: float) -> float:
    return (deg + 180.0) % 360.0 - 180.0


def mount_angles(az_true: float, el_true: float, north: float, current_az: float,
                 current_flipped: bool, allow_flip: bool) -> tuple[float, float, bool]:
    """A direction (true azimuth, elevation above the horizon) as the mount's
    (azimuth, tilt), choosing between leaning toward it and leaning over the
    top from the other side, whichever needs less azimuth movement. Azimuth
    is returned unwrapped near current_az (the mount turns forever)."""
    tilt = 90.0 - max(min(el_true, 90.0), -90.0)
    tilt = min(tilt, 90.0)                                    # never below the horizon
    normal_az = current_az + wrap180((az_true - north) - current_az)
    flipped_az = current_az + wrap180((az_true + 180.0 - north) - current_az)
    if not allow_flip:
        return normal_az, tilt, False
    cost_normal = abs(normal_az - current_az) - (FLIP_HYSTERESIS_DEG if not current_flipped else 0.0)
    cost_flipped = abs(flipped_az - current_az) - (FLIP_HYSTERESIS_DEG if current_flipped else 0.0)
    if cost_flipped < cost_normal:
        return flipped_az, -tilt, True
    return normal_az, tilt, False


def to_mdeg(deg: float) -> int:
    return int(round(deg * 1000.0))


# --------------------------------------------------------------------------- the tracker

def find_tracker_port() -> str | None:
    try:
        ports = [p for p in find_ports() if p.kind == "link" and p.device_type == "tracker"]
    except RuntimeError:
        return None
    return ports[0].device if ports else None


async def open_tracker(port: str) -> DeviceLink:
    link = DeviceLink(SerialTransport(port), request_timeout=3.0)    # a UART probe takes a moment
    await link.start()
    try:
        info = await link.handshake()
        if not info.capabilities & dl.Capability.TRACKER:
            raise RuntimeError(f"{port} is not a tracker")
    except BaseException:
        await link.close()
        raise
    return link


class Tracker:
    """Owns the motion controller and the follow loop. `positions(vid)`
    gives the vehicle's recent GPS positions [(lat, lon, alt, host_time)],
    `station_position()` the station's (lat, lon, alt) or None, and
    `broadcast(msg)` sends to every client."""

    def __init__(self, settings: StationSettings, settings_path: Path, *,
                 positions: Callable[[int], list], station_position: Callable[[], tuple | None],
                 broadcast: Callable[[dict], None],
                 opener=open_tracker, finder=find_tracker_port) -> None:
        self.settings = settings
        self.settings_path = settings_path
        self.positions = positions
        self.station_position = station_position
        self.broadcast = broadcast
        self._opener = opener
        self._finder = finder
        self.link: DeviceLink | None = None
        self.port: str | None = None
        self.config: dl.TrackerConfig | None = None
        self.status: dl.TrackerStatus | None = None
        self.flipped = False
        self.follow_note = ""                      # why following isn't pointing right now
        self.last_aim: dict | None = None
        self._last_forward = 0.0
        self._tasks: list[asyncio.Task] = []

    # ------------------------------------------------------------------ lifecycle

    def start(self) -> None:
        self._tasks = [asyncio.create_task(self._connect_loop()), asyncio.create_task(self._follow_loop())]

    async def stop(self) -> None:
        for t in self._tasks:
            t.cancel()
        for t in self._tasks:
            try:
                await t
            except (asyncio.CancelledError, Exception):
                pass
        if self.link is not None:
            await self.link.close()

    async def _connect_loop(self) -> None:
        while True:
            port = self._finder()
            if port is None:
                await asyncio.sleep(RETRY_S)
                continue
            try:
                link = await self._opener(port)
                self.config = await link.request(dl.MSG_TRACKER_GET_CONFIG)
                self.status = await link.request(dl.MSG_TRACKER_GET_STATUS)
            except Exception as exc:
                log.warning("tracker on %s: %s", port, exc)
                await asyncio.sleep(RETRY_S)
                continue
            self.link, self.port = link, port
            link.on_event(self._on_event)
            log.info("tracker connected on %s", port)
            self.broadcast({"type": P.TRACKER_STATUS, **self.snapshot()})
            await link.wait_closed()
            log.warning("tracker on %s disconnected", port)
            self.link = self.port = None
            self.status = None
            self.broadcast({"type": P.TRACKER_STATUS, **self.snapshot()})
            await link.close()
            await asyncio.sleep(RETRY_S)

    def _on_event(self, msg_type: int, event, header) -> None:
        if msg_type != dl.MSG_TRACKER_STATUS:
            return
        self.status = event
        now = time.time()
        if now - self._last_forward >= STATUS_FORWARD_S:
            self._last_forward = now
            self.broadcast({"type": P.TRACKER_STATUS, **self.snapshot()})

    def snapshot(self) -> dict:
        s = self.status
        return {
            "connected": self.link is not None, "port": self.port,
            "status": P.to_jsonable(s) if s is not None else None,
            "follow": self.settings.follow_vehicle, "follow_note": self.follow_note,
            "flipped": self.flipped, "aim": self.last_aim,
        }

    # ------------------------------------------------------------------ following

    async def _follow_loop(self) -> None:
        prev: tuple[float, float, float] | None = None       # (time, az, tilt) last commanded
        while True:
            await asyncio.sleep(1.0 / self.settings.follow_rate_hz)
            vid = self.settings.follow_vehicle
            if not vid or self.link is None or self.status is None:
                prev = None
                self.follow_note = "" if not vid else "no tracker connected"
                continue
            aim = self.aim_at_vehicle(vid)
            if aim is None:
                prev = None
                continue
            az_true, el_true, rng = aim
            st = self.status
            if st.state in (dl.TrackerState.FAULT, dl.TrackerState.HOMING):
                self.follow_note = "the tracker is " + dl.TrackerState(st.state).name.lower()
                prev = None
                continue
            if not st.flags & dl.TrackerFlags.EL_HOMED:
                self.follow_note = "home the elevation first"
                prev = None
                continue
            el = max(el_true, self.settings.min_elevation_deg)
            cur_az = st.az_target / 1000.0
            az_m, tilt, self.flipped = mount_angles(az_true, el, self.settings.tracker_north_deg, cur_az,
                                                    self.flipped, self.settings.allow_flip)
            now = time.time()
            az_rate = tilt_rate = 0.0
            if prev is not None and now > prev[0]:
                dt = now - prev[0]
                az_rate = (az_m - prev[1]) / dt
                tilt_rate = (tilt - prev[2]) / dt
                if abs(tilt - prev[2]) > 30 or abs(az_m - prev[1]) > 30:      # changed sides: no feed-forward
                    az_rate = tilt_rate = 0.0
            prev = (now, az_m, tilt)
            self.last_aim = {"vehicle": vid, "azimuth_deg": az_true, "elevation_deg": el_true, "range_m": rng,
                             "mount_az_deg": az_m, "mount_el_deg": tilt}
            self.follow_note = "following"
            try:
                await self.link.request(dl.MSG_TRACKER_TARGET, dl.TrackerTargetReq(
                    axes=dl.TrackerAxes.AZ | dl.TrackerAxes.EL, az=to_mdeg(az_m), el=to_mdeg(tilt),
                    az_rate=to_mdeg(az_rate), el_rate=to_mdeg(tilt_rate)))
            except (DeviceLinkError, ConnectionError, asyncio.TimeoutError) as exc:
                self.follow_note = f"tracker refused the target: {exc}"

    def aim_at_vehicle(self, vid: int) -> tuple[float, float, float] | None:
        """(true azimuth, elevation, range) to the vehicle, extrapolated to
        now + lead from its last two positions; None (with follow_note set)
        if that isn't possible."""
        station = self.station_position()
        if station is None:
            self.follow_note = "no station position (GPS fix or manual position)"
            return None
        pts = self.positions(vid)
        if not pts:
            self.follow_note = f"no GPS position from vehicle {vid} yet"
            return None
        now = time.time()
        lat, lon, alt, t1 = pts[-1]
        if now - t1 > FOLLOW_STALE_S:
            self.follow_note = f"vehicle {vid}'s position is {now - t1:.0f} s old"
            return None
        la = look_angles(station, (lat, lon, alt))
        az, el = la.azimuth_deg, la.elevation_deg
        if len(pts) >= 2:
            plat, plon, palt, t0 = pts[-2]
            if 0.05 < t1 - t0 < 5:
                prev = look_angles(station, (plat, plon, palt))
                ahead = min(now - t1 + self.settings.follow_lead_s, EXTRAPOLATE_MAX_S)
                az += wrap180(az - prev.azimuth_deg) / (t1 - t0) * ahead
                el += (el - prev.elevation_deg) / (t1 - t0) * ahead
        return az % 360.0, max(min(el, 90.0), -90.0), la.range_m

    # ------------------------------------------------------------------ requests

    def _need_link(self) -> DeviceLink:
        if self.link is None:
            raise LookupError("no tracker is connected to the station")
        return self.link

    async def request(self, action: str, args: dict) -> dict:
        """One tracker request from a client (protocol 'tracker' message)."""
        link = self._need_link() if action not in ("follow", "status") else self.link
        A = dl.TrackerAxes
        if action == "status":
            return self.snapshot()
        if action in ("jog", "goto", "home", "stop", "set_position", "point", "reboot"):
            self.settings.follow_vehicle = 0                 # a manual command takes over
            self.settings.save(self.settings_path)
        if action == "enable":
            await link.request(dl.MSG_TRACKER_ENABLE, dl.TrackerEnableReq(enabled=1 if args.get("enabled", True) else 0))
        elif action == "stop":
            await link.request(dl.MSG_TRACKER_STOP, dl.TrackerStopReq(emergency=1 if args.get("emergency") else 0))
        elif action == "home":
            await link.request(dl.MSG_TRACKER_HOME)
        elif action == "jog":
            axis, deg = args["axis"], float(args["deg"])
            await link.request(dl.MSG_TRACKER_TARGET, dl.TrackerTargetReq(
                axes=(A.AZ if axis == "az" else A.EL) | A.RELATIVE,
                az=to_mdeg(deg) if axis == "az" else 0, el=to_mdeg(deg) if axis == "el" else 0, az_rate=0, el_rate=0))
        elif action == "goto":
            axes = (A.AZ if "az" in args else 0) | (A.EL if "el" in args else 0)
            if not axes:
                raise ValueError("goto needs az and/or el")
            await link.request(dl.MSG_TRACKER_TARGET, dl.TrackerTargetReq(
                axes=axes, az=to_mdeg(float(args.get("az", 0))), el=to_mdeg(float(args.get("el", 0))),
                az_rate=0, el_rate=0))
        elif action == "point":
            # A true direction (azimuth, elevation above the horizon).
            cur = (self.status.az_target / 1000.0) if self.status else 0.0
            az_m, tilt, self.flipped = mount_angles(float(args["az"]), float(args["el"]),
                                                    self.settings.tracker_north_deg, cur, self.flipped,
                                                    self.settings.allow_flip)
            await link.request(dl.MSG_TRACKER_TARGET, dl.TrackerTargetReq(
                axes=A.AZ | A.EL, az=to_mdeg(az_m), el=to_mdeg(tilt), az_rate=0, el_rate=0))
        elif action == "set_position":
            axis, deg = args["axis"], float(args["deg"])
            await link.request(dl.MSG_TRACKER_SET_POSITION, dl.TrackerSetPositionReq(
                axes=A.AZ if axis == "az" else A.EL, az=to_mdeg(deg) if axis == "az" else 0,
                el=to_mdeg(deg) if axis == "el" else 0))
        elif action == "calibrate_north":
            # "The mount's front faces true azimuth X right now."
            if self.status is None:
                raise LookupError("no tracker status yet")
            mount_az = self.status.az / 1000.0
            self.settings.tracker_north_deg = wrap180(float(args["true_az"]) - mount_az) % 360.0
            self.settings.save(self.settings_path)
        elif action == "follow":
            vid = int(args.get("vehicle", 0))
            if not 0 <= vid <= 254:
                raise ValueError("vehicle must be 0-254")
            self.settings.follow_vehicle = vid
            self.settings.save(self.settings_path)
            if vid and self.link is not None and self.status is not None \
                    and self.status.state == dl.TrackerState.DISABLED:
                await self.link.request(dl.MSG_TRACKER_ENABLE, dl.TrackerEnableReq(enabled=1))
        elif action == "probe":
            r = await link.request(dl.MSG_TRACKER_PROBE_UART, timeout=5.0)
            self.config = await link.request(dl.MSG_TRACKER_GET_CONFIG)
            return {"probe": P.to_jsonable(r), "config": P.to_jsonable(self.config)}
        elif action == "get_config":
            self.config = await link.request(dl.MSG_TRACKER_GET_CONFIG)
            return {"config": P.to_jsonable(self.config)}
        elif action == "set_config":
            current = P.to_jsonable(await link.request(dl.MSG_TRACKER_GET_CONFIG))
            unknown = set(args.get("fields", {})) - set(current)
            if unknown:
                raise ValueError(f"unknown tracker settings {', '.join(sorted(unknown))}")
            current.update({k: int(v) for k, v in args.get("fields", {}).items()})
            await link.request(dl.MSG_TRACKER_SET_CONFIG, P.from_jsonable(dl.TrackerSetConfigReq, current))
            self.config = await link.request(dl.MSG_TRACKER_GET_CONFIG)
            return {"config": P.to_jsonable(self.config)}
        elif action == "save_config":
            await link.request(dl.MSG_TRACKER_SAVE_CONFIG)
        elif action == "reboot":
            from ..device_link import REBOOT_MAGIC
            await link.request(dl.MSG_REBOOT, dl.RebootReq(magic=REBOOT_MAGIC))
        elif action == "drivers":
            out = []
            for axis in (0, 1):
                d = await link.request(dl.MSG_TRACKER_DRIVER_STATUS, dl.TrackerDriverStatusReq(axis=axis))
                out.append(P.to_jsonable(d))
            return {"drivers": out}
        else:
            raise ValueError(f"unknown tracker action {action!r}")
        return self.snapshot()
