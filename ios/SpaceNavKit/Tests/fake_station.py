#!/usr/bin/env python3
"""A real spacenav-station server with a fake modem and a fake vehicle
behind it, for SpaceNavKit's StationClient tests (and for trying the app in
the simulator without hardware).

    python3 ios/SpaceNavKit/Tests/fake_station.py [--port 8765] [--interval 0.2]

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

    async def frames():
        while True:
            await device.emit_frame(status_frame())
            await asyncio.sleep(args.interval)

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
