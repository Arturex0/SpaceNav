"""spacenav-station - the ground station service.

  spacenav-station [--config FILE] [--listen HOST] [--port N] [--modem PORT]
                   [--key-file FILE] [--state-dir DIR] [--gps DEVICE] [--gps-baud N]
                   [--command-from NETWORKS] [--history N] [--verbose]

Settings come from the TOML config file (default /etc/spacenav/station.toml
when it exists), then the command line. The installed service runs it with
the config file; docs/ground-station-service.md describes every setting.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import signal
import sys
import tomllib
from pathlib import Path

from ..auth import load_key
from . import protocol as P
from .clock import Clock
from .gps import SerialGps
from .server import DEFAULT_COMMAND_NETWORKS, Station

log = logging.getLogger("spacenav.station")

DEFAULT_CONFIG = Path("/etc/spacenav/station.toml")

DEFAULTS = {
    "listen": "0.0.0.0",
    "port": P.DEFAULT_PORT,
    "modem": None,                  # None: use whichever modem (or handheld) is plugged in
    "key_file": None,
    "state_dir": None,              # None: $STATE_DIRECTORY (systemd) or ~/.local/share/spacenav-station
    "gps": None,                    # e.g. "/dev/serial0"; None: no station GPS
    "gps_baud": 9600,
    "command_from": list(DEFAULT_COMMAND_NETWORKS),
    "history": 50000,
}


def load_config(path: Path | None) -> dict:
    cfg = dict(DEFAULTS)
    if path is not None:
        with open(path, "rb") as fh:
            data = tomllib.load(fh)
        unknown = set(data) - set(DEFAULTS)
        if unknown:
            raise ValueError(f"{path}: unknown settings {', '.join(sorted(unknown))}")
        cfg.update(data)
    return cfg


def default_state_dir() -> Path:
    env = os.environ.get("STATE_DIRECTORY")          # set by systemd's StateDirectory=
    if env:
        return Path(env.split(":")[0])
    return Path.home() / ".local" / "share" / "spacenav-station"


def build_station(cfg: dict) -> Station:
    state = Path(cfg["state_dir"]) if cfg["state_dir"] else default_state_dir()
    key = None
    if cfg["key_file"]:
        try:
            key = load_key(cfg["key_file"])
        except (OSError, ValueError) as exc:
            log.error("can't load the vehicle key %s: %s - commands disabled", cfg["key_file"], exc)
    else:
        log.warning("no key_file configured - the station can watch but not send commands")
    clock = Clock()
    gps = None
    if cfg["gps"]:
        gps = SerialGps(cfg["gps"], int(cfg["gps_baud"]), on_time=lambda t: clock.offer(t, "gps"))
    networks = cfg["command_from"]
    if isinstance(networks, str):
        networks = [n.strip() for n in networks.split(",") if n.strip()]
    return Station(recordings_dir=state / "recordings", seq_file=state / "uplink_seq", key=key,
                   modem_port=cfg["modem"], gps=gps, clock=clock, command_networks=networks,
                   history_len=int(cfg["history"]))


async def run(cfg: dict) -> None:
    station = build_station(cfg)
    await station.start(cfg["listen"], int(cfg["port"]))
    stop = asyncio.Event()
    # A restart from the app: stop cleanly; systemd (Restart=always) starts it again.
    station.on_restart = stop.set
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    await stop.wait()
    log.info("stopping")
    await station.stop()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="spacenav-station", description=__doc__.splitlines()[0])
    ap.add_argument("--config", help=f"TOML settings file (default {DEFAULT_CONFIG} if it exists)")
    ap.add_argument("--listen", help="address to listen on (default 0.0.0.0: every network)")
    ap.add_argument("--port", type=int, help=f"TCP port (default {P.DEFAULT_PORT})")
    ap.add_argument("--modem", help="the modem's link port (default: find it)")
    ap.add_argument("--key-file", help="the vehicle key commands are signed with")
    ap.add_argument("--state-dir", help="where recordings and the uplink counter are kept")
    ap.add_argument("--gps", help="the station GPS's serial port, e.g. /dev/serial0")
    ap.add_argument("--gps-baud", type=int)
    ap.add_argument("--command-from", help="comma-separated networks allowed to send commands")
    ap.add_argument("--history", type=int, help="records kept in memory for clients that join late")
    ap.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    args = ap.parse_args(argv)

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s"
                        if sys.stderr.isatty() else "%(levelname)s %(name)s: %(message)s")
    config_path = Path(args.config) if args.config else (DEFAULT_CONFIG if DEFAULT_CONFIG.exists() else None)
    try:
        cfg = load_config(config_path)
    except (OSError, ValueError, tomllib.TOMLDecodeError) as exc:
        print(f"spacenav-station: {exc}", file=sys.stderr)
        return 2
    for name in DEFAULTS:
        value = getattr(args, name, None)
        if value is not None:
            cfg[name] = value
    if config_path:
        log.info("settings from %s", config_path)
    try:
        asyncio.run(run(cfg))
    except OSError as exc:            # e.g. the port is already in use
        log.error("%s", exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
