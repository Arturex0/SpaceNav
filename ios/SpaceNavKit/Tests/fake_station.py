#!/usr/bin/env python3
"""A real spacenav-station server with a fake modem and a fake vehicle
behind it, for SpaceNavKit's StationClient tests (and for trying the app in
the simulator without hardware).

    python3 ios/SpaceNavKit/Tests/fake_station.py [--port 8765] [--interval 0.2] [--flight]

Prints "PORT <n>" once it listens (port 0 = any free port), then sends a
STATUS frame from vehicle 1 every --interval seconds (arm-ready, on a pad,
ARMED once armed). Commands are signed by the station and answered by the
fake vehicle (ping -> OK, arm -> two-step). Station settings are kept in a
temporary folder; "restart" isn't available (not running as a service).
Stops when stdin closes (so a test that dies takes it along) or on Ctrl-C.
Needs `websockets` (the repo's .venv has it).
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "ground"), str(ROOT / "ground/tests")]

from fakes import FakeDevice, FakeVehicle, downlink, wire_vehicle   # noqa: E402
from spacenav_ground.device_link import DeviceLink, MemoryTransport  # noqa: E402
from spacenav_ground.proto import radio_msgs as rl                   # noqa: E402
from spacenav_ground.station.server import Station                  # noqa: E402

KEY = bytes(range(32))


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--interval", type=float, default=0.2)
    ap.add_argument("--no-stdin", action="store_true", help="don't stop when stdin closes")
    ap.add_argument("--flight", action="store_true",
                    help="loop a whole flight (pad, ~950 m flight, recovery beacons) instead of a rocket on the pad")
    args = ap.parse_args()

    tmp = tempfile.TemporaryDirectory()
    host_side, device_side = MemoryTransport.pair()
    device = FakeDevice(device_side)
    vehicle = FakeVehicle(KEY)
    execute = vehicle._execute

    def execute_and_disarm(seq, cmd):            # the shared fake never leaves ARMED
        ack = execute(seq, cmd)
        if cmd.command == rl.Command.DISARM:
            vehicle.armed = False
        return ack

    vehicle._execute = execute_and_disarm
    wire_vehicle(device, vehicle)
    handed_out = []

    async def opener(port):
        link = DeviceLink(host_side)
        await link.start()
        await link.handshake()
        return link

    def finder():
        if handed_out:
            return None
        handed_out.append(1)
        return "fake-modem"

    station = Station(recordings_dir=Path(tmp.name) / "rec", key=KEY, seq_file=Path(tmp.name) / "seq",
                      opener=opener, finder=finder, command_networks=("127.0.0.0/8", "::1/128"),
                      tracker_kwargs={"finder": lambda: None})
    port = await station.start("127.0.0.1", args.port)
    for _ in range(100):
        if station.link is not None:
            break
        await asyncio.sleep(0.05)
    print(f"PORT {port}", flush=True)

    def status_frame() -> bytes:
        # An arm-ready rocket on a pad, with a GPS fix and a 2S battery.
        # After a successful arm it reports ARMED.
        vehicle.seq += 1
        state = rl.FlightState.ARMED if vehicle.armed else rl.FlightState.STANDBY
        msg = rl.StatusMsg(battery_mv=8100, lat=353466000, lon=-1178089000, gps_alt=62000,
                           gps_fix_sats=(2 << 5) | 9, baro_alt=0, temperature=21, log_free_pct=93,
                           sys_flags=rl.SysFlags.LOGGING | rl.SysFlags.ARM_READY,
                           session_nonce=vehicle.nonce, uplink_rssi=-32768)
        return downlink(vehicle.vehicle_id, msg, seq=vehicle.seq, state=state)

    def flight_frame(t: float) -> tuple[bytes, float]:
        # A loop of: 15 s on the pad, a 60 s flight to ~950 m drifting
        # north-east, then recovery beacons from the landing spot (45 s).
        # Returns the frame and the time to the next one.
        t %= 120.0
        vehicle.seq += 1
        lat0, lon0 = 35.3466, -117.8089
        if t < 15:
            vehicle.seq -= 1                      # status_frame() counts it
            return status_frame(), 1.0
        ft = t - 15
        if ft < 60:
            alt = 950 * min(1.0, ft / 22) ** 0.6 if ft < 22 else max(0.0, 950 - (ft - 22) * 25)
            vz = (950 * 0.6 / 22) * max(ft, 0.5) ** -0.4 if ft < 22 else -25.0
            drift = ft / 60
            state = rl.FlightState.ASCENT if ft < 22 else rl.FlightState.DESCENT
            msg = rl.FlightMsg(baro_alt=int(alt * 100), vel_z=int(vz * 10), accel_axial=int((6 if ft < 3 else -0.1) * 100),
                               lat=int((lat0 + 0.004 * drift) * 1e7), lon=int((lon0 + 0.006 * drift) * 1e7),
                               gps_alt=int((620 + alt) * 100), gps_fix_sats=(2 << 5) | 10, gps_age=20,
                               events=0x1 | (0x4 if ft > 22 else 0), battery_mv=int(8100 - ft * 3))
            return downlink(vehicle.vehicle_id, msg, seq=vehicle.seq, state=state), 0.25
        msg = rl.BeaconMsg(lat=int((lat0 + 0.004) * 1e7), lon=int((lon0 + 0.006) * 1e7), gps_alt=62000,
                           gps_fix_sats=(2 << 5) | 11, battery_mv=7900, time_since_landing=int(ft - 60))
        return downlink(vehicle.vehicle_id, msg, seq=vehicle.seq, state=rl.FlightState.RECOVERY), 1.0

    async def frames():
        start = asyncio.get_running_loop().time()
        while True:
            if args.flight:
                frame, wait = flight_frame(asyncio.get_running_loop().time() - start)
            else:
                frame, wait = status_frame(), args.interval
            await device.emit_frame(frame)
            await asyncio.sleep(wait)

    async def stdin_closed():
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, sys.stdin.read)

    tasks = [asyncio.create_task(frames())]
    if args.no_stdin:
        await asyncio.Event().wait()
    else:
        await stdin_closed()
    for t in tasks:
        t.cancel()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
