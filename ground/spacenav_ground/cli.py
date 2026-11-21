"""spacenav - command-line tools for SpaceNav devices.

  spacenav ports
  spacenav info       [--port PORT] [--device TYPE] | --station ADDRESS
  spacenav monitor    [--port PORT] [--device TYPE] [--log FILE] [--hide TYPES]
                      [--key-file FILE [--vehicle N]]   (then type commands while it runs)
  spacenav command    [--port PORT] [--device TYPE] --vehicle N --key-file FILE CMD [ARGS...]
  spacenav linktest   [--port PORT] [--device TYPE] --key-file FILE [--vehicle N] [--count N]
  spacenav bootloader [--port PORT] [--device TYPE]
  spacenav reboot     [--port PORT] [--device TYPE] | --station ADDRESS [--what modem|tracker|station]
  spacenav replay     FILE
  spacenav keygen     FILE

Without --port the link port of the one connected SpaceNav device is used
(--device modem|flight|handheld picks among several). Only one program can
use a link port at a time. info, monitor, command and linktest also work
through a ground station: --station ADDRESS instead of a port (the station
signs commands, so no --key-file). Full guide: docs/spacenav-cli.md.
"""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import secrets
import sys
import threading
import time
from pathlib import Path

from . import rawlog
from .auth import load_key
from .core import PROFILE_SF, SNR_LIMIT_DB, CommandError, StationCore, Telemetry
from .device_link import open_serial
from .ports import find_ports, pick_link_port
from .proto import device_link_msgs as dl
from .proto import radio_msgs as rl

DEFAULT_SEQ_FILE = Path.home() / ".spacenav" / "uplink_seq"

COMMAND_HELP = ("ping | status | id | arm | disarm | locate on|off | camera on|off | beacon SECONDS | "
                "radio flight|beacon DBM | reset gnss|imu|radio | save-config | reboot")


def _fmt_message(msg) -> str:
    if msg is None:
        return ""
    parts = []
    for f in dataclasses.fields(msg):
        v = getattr(msg, f.name)
        parts.append(f"{f.name}={v.hex() if isinstance(v, bytes) else v}")
    return " ".join(parts)


def _telemetry_printer(hide: set[str]):
    def show(t: Telemetry) -> None:
        if t.duplicate or t.type_name in hide:
            return
        stamp = time.strftime("%H:%M:%S", time.localtime(t.host_time))
        margin = t.snr_db - SNR_LIMIT_DB[PROFILE_SF.get(t.profile, 9)]
        try:
            state = rl.FlightState(t.header.state).name
        except ValueError:
            state = str(t.header.state)
        flag = " (repeat)" if t.repeat_event else ""
        print(f"{stamp} veh {t.vehicle_id} #{t.header.seq:<5} {t.type_name:<8} {state:<9} "
              f"rssi {t.rssi_dbm:4d} snr {t.snr_db:5.1f} margin {margin:5.1f}{flag}  {_fmt_message(t.message)}",
              flush=True)
    return show


def _port(args) -> str:
    return args.port or pick_link_port(args.device)


# ---------------------------------------------------------------------- commands

def parse_command(words: list[str]) -> tuple[int, bytes] | str:
    """("ping",) -> (command, args). "arm" -> "arm" (two-step). Raises
    ValueError with a usage hint for anything malformed."""
    words = " ".join(words).split()     # "locate on" given as one quoted argument works too
    if not words:
        raise ValueError(f"commands: {COMMAND_HELP}")
    name, rest = words[0].lower(), [w.lower() for w in words[1:]]
    C = rl.Command
    simple = {"ping": C.PING, "status": C.REQUEST_STATUS, "id": C.REQUEST_ID,
              "disarm": C.DISARM, "save-config": C.SAVE_CONFIG, "reboot": C.REBOOT}
    try:
        if name == "arm":
            return "arm"
        if name in simple:
            return simple[name], b""
        if name == "locate" and rest in (["on"], ["off"]):
            return C.LOCATE_BUZZER, rl.ArgsOnOff(on=1 if rest[0] == "on" else 0).encode()
        if name == "camera" and rest in (["on"], ["off"]):
            return C.CAMERA, rl.ArgsOnOff(on=1 if rest[0] == "on" else 0).encode()
        if name == "beacon" and len(rest) == 1:
            return C.SET_BEACON_INTERVAL, rl.ArgsSetBeaconInterval(seconds=int(rest[0])).encode()
        if name == "radio" and len(rest) == 2:
            return C.SET_RADIO, rl.ArgsSetRadio(profile=rl.Profile[rest[0].upper()],
                                                tx_power_dbm=int(rest[1])).encode()
        if name == "reset" and len(rest) == 1:
            return C.RESET_SENSOR, rl.ArgsResetSensor(sensor=rl.Sensor[rest[0].upper()]).encode()
    except (KeyError, ValueError) as exc:
        raise ValueError(f"bad arguments for {name}: {exc}") from exc
    raise ValueError(f"unknown command '{' '.join(words)}' - commands: {COMMAND_HELP}")


async def run_command(core: StationCore, vehicle: int, words: list[str]) -> rl.AckMsg:
    parsed = parse_command(words)
    if parsed == "arm":
        return await core.arm(vehicle)
    command, payload = parsed
    return await core.send_command(vehicle, command, payload)


def _fmt_ack(name: str, ack: rl.AckMsg) -> str:
    return f"{name}: {rl.AckResult(ack.result).name}" + (f" data={ack.data.hex()}" if ack.data else "")


async def _wait_for_status(core: StationCore, vehicle: int, timeout: float) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        vs = core.vehicles.get(vehicle)
        if vs is not None and vs.nonce is not None:
            return True
        await asyncio.sleep(0.1)
    return False


# ---------------------------------------------------------------------- subcommands

def cmd_ports(args) -> int:
    ports = find_ports()
    if not ports:
        print("no SpaceNav devices found")
        return 1
    for p in ports:
        print(f"{p.device_type:<9} {p.kind:<8} {p.device}   (serial {p.serial_number})")
    return 0


async def cmd_bootloader(args) -> int:
    port = _port(args)
    link = await open_serial(port)
    try:
        await link.enter_bootloader()
    finally:
        await link.close()
    print(f"{port}: rebooting into the USB bootloader - it reappears as the RPI-RP2 drive")
    return 0


async def cmd_reboot(args) -> int:
    """Restarts a board on USB, or through a ground station its modem,
    tracker, or the station service itself."""
    from .device_link import DeviceLinkError
    if args.station:
        from .station.client import StationClient
        client = StationClient(args.station)
        await client.connect()
        try:
            if args.what == "tracker":
                await client.request("tracker", action="reboot")
            elif args.what == "station":
                await client.request("station", action="restart")
            else:
                await client.device("reboot")
        finally:
            await client.close()
        name = {"station": "service"}.get(args.what, args.what)
        print(f"the ground station's {name} is restarting")
        return 0
    port = _port(args)
    link = await open_serial(port)
    try:
        await link.reboot()
    except DeviceLinkError as exc:
        print(f"{port}: refused ({exc}) - a flight computer only restarts in STANDBY", file=sys.stderr)
        return 1
    finally:
        await link.close()
    print(f"{port}: restarting")
    return 0


async def cmd_info(args) -> int:
    link = await open_serial(_port(args))
    try:
        i = link.info
        print(f"device   {dl.DeviceType(i.device_type).name}  fw {i.fw_version >> 8}.{i.fw_version & 0xFF}")
        print(f"link     {i.link_major}.{i.link_minor}   radio protocol {i.radio_major}.{i.radio_minor}")
        print(f"id       {i.unique_id.hex()}   capabilities {dl.Capability(i.capabilities)!r}")
        st = await link.request(dl.MSG_GET_STATUS)
        print(f"status   {_fmt_message(st)}")
    finally:
        await link.close()
    return 0


def _start_stdin_reader(loop: asyncio.AbstractEventLoop) -> asyncio.Queue:
    """Lines typed on stdin, delivered into the event loop. A daemon thread,
    so a blocked read never stops the program from exiting."""
    lines: asyncio.Queue = asyncio.Queue()

    def reader():
        for line in sys.stdin:
            loop.call_soon_threadsafe(lines.put_nowait, line)
        loop.call_soon_threadsafe(lines.put_nowait, None)

    threading.Thread(target=reader, name="stdin", daemon=True).start()
    return lines


async def _command_prompt(send, vehicle: int, lines: asyncio.Queue) -> None:
    """send(words) -> AckMsg: run_command on a local core, or via a station."""
    async def execute(words):
        try:
            ack = await send(words)
            print(f">>> {_fmt_ack(words[0], ack)}", flush=True)
        except (ValueError, CommandError) as exc:
            print(f">>> {words[0] if words else ''}: {exc}", flush=True)

    while True:
        line = await lines.get()
        if line is None:
            return                      # stdin closed - keep monitoring
        words = line.split()
        if not words:
            continue
        if words[0].lower() in ("help", "?"):
            print(f">>> commands: {COMMAND_HELP}", flush=True)
            continue
        try:
            parse_command(words)
        except ValueError as exc:
            print(f">>> {exc}", flush=True)
            continue
        print(f">>> sending {' '.join(words)} to vehicle {vehicle}...", flush=True)
        asyncio.create_task(execute(words))


# ---------------------------------------------------------------------- through a ground station

class _StationView:
    """A ground station connection plus a local StationCore fed with its
    records - the same decoding, statistics and printing as a local modem."""

    def __init__(self, args, *, printer=None, log=None) -> None:
        from .station.client import StationClient
        self.core = StationCore()
        self.live = False                       # history is decoded but not printed
        self.log = log
        if printer is not None:
            self.core.subscribe(lambda t: self.live and printer(t))
        self.client = StationClient(args.station, on_record=self._on_record, on_message=self._on_message)
        self.last_attempts = 0

    def _on_record(self, rec: dict) -> None:
        if self.log is not None:
            self.log.write_record(rec)
        if rec.get("event") == "rx_frame":
            self.core.handle_rx_frame(rawlog.rx_frame_from_record(rec), rec["t"])

    def _on_message(self, msg: dict) -> None:
        if msg.get("type") == "modem" and self.live:
            print(f"-- the station's modem {'connected on ' + msg['port'] if msg['connected'] else 'disconnected'}",
                  flush=True)

    async def connect(self) -> dict:
        hello = await self.client.connect()
        await asyncio.wait_for(self.client.history_done.wait(), 30)
        self.live = True
        return hello

    async def send(self, vehicle: int, words: list[str]) -> rl.AckMsg:
        r = await self.client.command(vehicle, words)
        self.last_attempts = r["attempts"]
        return rl.AckMsg(ack_seq=0, command=r["command"], result=r["result"], data=bytes.fromhex(r["data"]))


def _station_banner(hello: dict) -> str:
    st, modem = hello["station"], hello["modem"]
    access = ("may command" if hello["may_command"] and hello["key"] else
              "watch only - the station has no vehicle key" if hello["may_command"] else
              "watch only - commands are accepted from the station's own Wi-Fi")
    return (f"ground station {st['name']} (version {st['version']}): "
            f"modem {'on ' + modem['port'] if modem['connected'] else 'NOT connected'}, {access}")


async def cmd_info_station(args) -> int:
    view = _StationView(args)
    hello = await view.connect()
    print(_station_banner(hello))
    status = []
    view.client.on_message = status.append
    for _ in range(30):
        if any(m.get("type") == "status" for m in status):
            break
        await asyncio.sleep(0.1)
    st = next((m for m in status if m.get("type") == "status"), None)
    if st:
        gps = st["gps"]
        print(f"clock    {st['clock']}   uptime {st['uptime_s']} s   clients {st['clients']}")
        print(f"gps      {'not configured' if gps is None else _fmt_station_gps(gps)}")
        print(f"record   {st['recording'] or '-'}")
        for vid, p in st["pointing"].items():
            print(f"vehicle {vid}: azimuth {p['azimuth_deg']:.1f}, elevation {p['elevation_deg']:.1f}, "
                  f"range {p['range_m']:.0f} m")
    for vs in view.core.vehicles.values():
        s = vs.stats
        print(f"vehicle {vs.vehicle_id}: {s.received} frames in the station's memory, {s.lost} lost")
    await view.client.close()
    return 0


def _fmt_station_gps(g: dict) -> str:
    if g.get("fix"):
        return f"{g['lat']:.6f}, {g['lon']:.6f}, {g['alt_m']:.0f} m, {g['satellites']} satellites"
    return "receiver found, no fix yet" if g.get("receiver") else "no data from the receiver"


async def cmd_monitor_station(args) -> int:
    log = rawlog.RawLogWriter(args.log) if args.log else None
    view = _StationView(args, printer=_telemetry_printer(set(t.strip().lower() for t in args.hide.split(",")
                                                              if t.strip())), log=log)
    try:
        hello = await view.connect()
        print(_station_banner(hello), flush=True)
        print("monitoring - Ctrl-C to stop" + (f", logging to {args.log}" if log else ""), flush=True)
        if hello["may_command"] and hello["key"]:
            print(f"type a command and press Enter to send it to vehicle {args.vehicle} (help lists them)",
                  flush=True)
            asyncio.create_task(_command_prompt(lambda w: view.send(args.vehicle, w), args.vehicle,
                                                _start_stdin_reader(asyncio.get_running_loop())))
        while True:
            await asyncio.sleep(10)
            for vs in view.core.vehicles.values():
                s = vs.stats
                print(f"-- veh {vs.vehicle_id}: {s.received} rx, {s.lost} lost ({s.loss_ratio:.1%}), "
                      f"{s.duplicates} dup, {s.reboots} reboots, rejected {s.rejected or '{}'}", flush=True)
            if view.client.closed:
                print("lost the connection to the station", file=sys.stderr)
                return 1
    finally:
        if log:
            log.close()
        await view.client.close()


async def cmd_command_station(args) -> int:
    view = _StationView(args)
    try:
        await view.connect()
        if not await _wait_for_status(view.core, args.vehicle, args.wait):
            print(f"no STATUS from vehicle {args.vehicle} within {args.wait:.0f} s", file=sys.stderr)
            return 1
        ack = await view.send(args.vehicle, [args.cmd] + args.args)
        print(_fmt_ack(args.cmd, ack))
        return 0 if ack.result == rl.AckResult.OK else 1
    except CommandError as exc:
        print(f"{args.cmd}: {exc}", file=sys.stderr)
        return 1
    finally:
        await view.client.close()


# ---------------------------------------------------------------------- monitor

async def cmd_monitor(args) -> int:
    port = _port(args)
    key = load_key(args.key_file) if args.key_file else None
    link = await open_serial(port)
    log = rawlog.RawLogWriter(args.log) if args.log else None
    core = StationCore(link, key=key, raw_log=log, uplink_seq_file=args.seq_file)
    core.subscribe(_telemetry_printer(set(t.strip().lower() for t in args.hide.split(",") if t.strip())))
    print(f"monitoring {port} - Ctrl-C to stop" + (f", logging to {args.log}" if log else ""), flush=True)
    if key is not None:
        print(f"type a command and press Enter to send it to vehicle {args.vehicle} "
              f"(help lists them)", flush=True)
        asyncio.create_task(_command_prompt(lambda w: run_command(core, args.vehicle, w), args.vehicle,
                                            _start_stdin_reader(asyncio.get_running_loop())))
    try:
        while True:
            await asyncio.sleep(10)
            for vs in core.vehicles.values():
                s = vs.stats
                print(f"-- veh {vs.vehicle_id}: {s.received} rx, {s.lost} lost ({s.loss_ratio:.1%}), "
                      f"{s.duplicates} dup, {s.reboots} reboots, rejected {s.rejected or '{}'}", flush=True)
            if link.closed:
                print("link closed by the device", file=sys.stderr)
                return 1
    finally:
        if log:
            log.close()
        await link.close()


async def cmd_command(args) -> int:
    try:
        parse_command([args.cmd] + args.args)      # reject typos before opening anything
    except ValueError as exc:
        print(f"spacenav: {exc}", file=sys.stderr)
        return 2
    link = await open_serial(_port(args))
    core = StationCore(link, key=load_key(args.key_file), uplink_seq_file=args.seq_file)
    try:
        if not await _wait_for_status(core, args.vehicle, args.wait):
            print(f"no STATUS from vehicle {args.vehicle} within {args.wait:.0f} s", file=sys.stderr)
            return 1
        ack = await run_command(core, args.vehicle, [args.cmd] + args.args)
        print(_fmt_ack(args.cmd, ack))
        return 0 if ack.result == rl.AckResult.OK else 1
    except CommandError as exc:
        print(f"{args.cmd}: {exc}", file=sys.stderr)
        return 1
    finally:
        await link.close()


async def cmd_linktest(args) -> int:
    if args.station:
        view = _StationView(args)
        await view.connect()
        ping = lambda: view.send(args.vehicle, ["ping"])            # noqa: E731
        attempts = lambda: view.last_attempts                       # noqa: E731
        try:
            return await _linktest(args, view.core, ping, attempts)
        finally:
            await view.client.close()
    link = await open_serial(_port(args))
    core = StationCore(link, key=load_key(args.key_file), uplink_seq_file=args.seq_file)
    try:
        return await _linktest(args, core, lambda: core.send_command(args.vehicle, rl.Command.PING),
                               lambda: core.last_command_attempts)
    finally:
        await link.close()


async def _linktest(args, core: StationCore, ping, attempts) -> int:
    from .core import CommandTimeout
    if not await _wait_for_status(core, args.vehicle, args.wait):
        print(f"no STATUS from vehicle {args.vehicle} within {args.wait:.0f} s", file=sys.stderr)
        return 1
    state = rl.FlightState(core.vehicles[args.vehicle].flight_state).name
    print(f"pinging vehicle {args.vehicle} ({state}) {args.count} times...", flush=True)
    ok = first_try = 0
    times = []
    for i in range(args.count):
        t = time.time()
        try:
            ack = await ping()
            result = rl.AckResult(ack.result).name
        except CommandTimeout:
            result = "NO ANSWER"
        except CommandError as exc:
            result = str(exc)
        dt = time.time() - t
        tries = attempts()
        if result == "OK":
            ok += 1
            first_try += tries == 1
            times.append(dt)
        print(f"  {i + 1:3d}: {result:<10} attempts {tries}  {dt:5.2f} s", flush=True)
    st = core.vehicles[args.vehicle].stats
    print(f"\n{ok}/{args.count} acknowledged, {first_try} on the first attempt")
    if times:
        print(f"round trip: median {sorted(times)[len(times) // 2]:.2f} s, worst {max(times):.2f} s "
              f"(includes waiting for the vehicle's next talk window)")
    print(f"downlink meanwhile: {st.received} frames, {st.lost} lost ({st.loss_ratio:.1%}), "
          f"last margin {st.last_margin_db:.1f} dB" if st.last_margin_db is not None else "")
    return 0 if ok == args.count else 1


def cmd_replay(args) -> int:
    core = StationCore()
    core.subscribe(_telemetry_printer(set()))
    n = rawlog.replay(args.file, core)
    print(f"-- replayed {n} frames")
    for vs in core.vehicles.values():
        s = vs.stats
        print(f"-- veh {vs.vehicle_id}: {s.received} rx, {s.lost} lost ({s.loss_ratio:.1%}), "
              f"{s.duplicates} dup, {s.reboots} reboots")
    return 0


def cmd_log(args) -> int:
    from . import flightlog

    if args.log_action == "info":
        for f in args.files:
            print(f"{f}:")
            if not flightlog.is_binary_log(f):
                n = sum(1 for _ in flightlog.text_lines(f))
                print(f"  an old text log ({n} lines) - it opens as it is")
                continue
            records, info = flightlog.read_records(f)
            if not info.valid_pages:
                print("  no log data in it (not a SpaceNav flight log?)")
                continue
            for line in flightlog.summarize(records, info):
                print("  " + line)
        return 0

    src = Path(args.file)
    if args.split:
        out_dir = Path(args.split)
        out_dir.mkdir(parents=True, exist_ok=True)
        files, counts = {}, {}
        info = flightlog.LogInfo()
        for r in flightlog.iter_records(src.read_bytes(), info):
            fh = files.get(r.name)
            if fh is None:
                fh = files[r.name] = open(out_dir / f"{r.name}.csv", "w")
                fh.write(flightlog.SPLIT_COLUMNS.get(r.name, "data") + "\n")
            fh.write(flightlog.split_row(r) + "\n")
            counts[r.name] = counts.get(r.name, 0) + 1
        for fh in files.values():
            fh.close()
        print(f"wrote {', '.join(f'{k}.csv ({v})' for k, v in sorted(counts.items()))} to {out_dir}")
        return 0

    out = Path(args.output) if args.output else Path.cwd() / (src.stem + ".TXT")
    n = 0
    with open(out, "w") as fh:
        for line in flightlog.text_lines(src):
            fh.write(line + "\n")
            n += 1
    print(f"wrote {out} ({n} lines)")
    return 0


def cmd_keygen(args) -> int:
    path = Path(args.file)
    if path.exists():
        print(f"{path} already exists - not overwriting", file=sys.stderr)
        return 1
    key = secrets.token_bytes(32)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(key.hex() + "\n")
    path.chmod(0o600)
    print(f"wrote {path}")
    print("on the flight computer console (then CONFIG SAVE and reboot):")
    print(f"  CONFIG KEY {key.hex().upper()}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="spacenav", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="action", required=True)

    def device_args(p, station: bool = False):
        p.add_argument("--port", help="the device's link serial port (default: find it)")
        p.add_argument("--device", choices=["modem", "flight", "handheld"],
                       help="which kind of device to use when several are plugged in")
        if station:
            p.add_argument("--station", metavar="ADDRESS",
                           help="go through a ground station instead, e.g. 192.168.4.1")

    sub.add_parser("ports", help="list connected SpaceNav devices and their serial ports")

    p = sub.add_parser("info", help="identify a device and show its status")
    device_args(p, station=True)

    p = sub.add_parser("monitor", help="print every decoded frame; optionally log, and send commands")
    device_args(p, station=True)
    p.add_argument("--log", help="append raw link events to this JSONL file")
    p.add_argument("--hide", default="", help="comma-separated frame types not to print, e.g. status")
    p.add_argument("--key-file", help="enable typing commands while monitoring")
    p.add_argument("--vehicle", type=int, default=1, help="vehicle typed commands go to (default 1)")
    p.add_argument("--seq-file", default=str(DEFAULT_SEQ_FILE))

    p = sub.add_parser("command", help="send one authenticated command to a vehicle")
    device_args(p, station=True)
    p.add_argument("--vehicle", type=int, required=True)
    p.add_argument("--key-file", help="the vehicle key (not needed with --station)")
    p.add_argument("--seq-file", default=str(DEFAULT_SEQ_FILE))
    p.add_argument("--wait", type=float, default=15.0, help="seconds to wait for the vehicle's STATUS")
    p.add_argument("cmd", help=COMMAND_HELP)
    p.add_argument("args", nargs="*")

    p = sub.add_parser("linktest", help="ping a vehicle repeatedly and report how reliable the link is")
    device_args(p, station=True)
    p.add_argument("--key-file", help="the vehicle key (not needed with --station)")
    p.add_argument("--vehicle", type=int, default=1)
    p.add_argument("--count", type=int, default=20)
    p.add_argument("--seq-file", default=str(DEFAULT_SEQ_FILE))
    p.add_argument("--wait", type=float, default=15.0, help="seconds to wait for the vehicle's STATUS")

    p = sub.add_parser("bootloader", help="reboot a device into its USB bootloader for flashing")
    device_args(p)

    p = sub.add_parser("reboot", help="restart a board (flight computer: only in STANDBY), or a station's "
                                      "modem/tracker/service")
    device_args(p, station=True)
    p.add_argument("--what", choices=["modem", "tracker", "station"], default="modem",
                   help="with --station: what to restart (default: its modem)")

    p = sub.add_parser("replay", help="decode a raw log as if it were live")
    p.add_argument("file")

    p = sub.add_parser("keygen", help="create a new authentication key file")
    p.add_argument("file")

    p = sub.add_parser("log", help="read the flight computer's binary flight logs (FLTnnnnn.BIN / LOGnnnnn.BIN)")
    logsub = p.add_subparsers(dest="log_action", required=True)
    q = logsub.add_parser("info", help="summarise logs: session, time span, records, damaged pages")
    q.add_argument("files", nargs="+")
    q = logsub.add_parser("export", help="convert a log to the text format (or one CSV per record type)")
    q.add_argument("file")
    q.add_argument("-o", "--output", help="text file to write (default: <name>.TXT in the current folder)")
    q.add_argument("--split", metavar="DIR", help="instead, write imu.csv, baro.csv, gps.csv ... with headers into DIR")

    args = ap.parse_args(argv)
    try:
        if args.action == "replay":
            return cmd_replay(args)
        if args.action == "keygen":
            return cmd_keygen(args)
        if args.action == "log":
            return cmd_log(args)
        if args.action == "ports":
            return cmd_ports(args)
        station = getattr(args, "station", None)
        if args.action in ("command", "linktest") and not station and not args.key_file:
            print(f"spacenav {args.action}: --key-file is required (or go through a ground station with --station)",
                  file=sys.stderr)
            return 2
        if station:
            runner = {"info": cmd_info_station, "monitor": cmd_monitor_station, "command": cmd_command_station,
                      "linktest": cmd_linktest, "reboot": cmd_reboot}[args.action]
        else:
            runner = {"info": cmd_info, "monitor": cmd_monitor, "command": cmd_command,
                      "linktest": cmd_linktest, "bootloader": cmd_bootloader, "reboot": cmd_reboot}[args.action]
        return asyncio.run(runner(args))
    except KeyboardInterrupt:
        return 130
    except (LookupError, RuntimeError, OSError, asyncio.TimeoutError) as exc:
        print(f"spacenav: {exc or type(exc).__name__}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
