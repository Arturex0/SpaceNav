"""Shared helpers for reading SpaceNav flight logs.

Logs are either the binary files the flight computer writes now
(FLTnnnnn.BIN / LOGnnnnn.BIN, decoded by spacenav_ground.flightlog) or old
text logs (LOGnnnnn.TXT). Both are read as lines of CSV records tagged by
their first field (docs/log-tools.md):

    GPS,timestamp_us,lat,lon,alt_m,fix_quality,num_sats,unix_time
    IMU,timestamp_us,...
"""

import math
import sys
from dataclasses import dataclass
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent / "data"

# GGA fix quality values reported by the receiver
FIX_NAMES = {1: "GPS", 2: "DGPS", 4: "RTK", 5: "RTK float", 6: "dead reckoning"}


@dataclass
class GpsSample:
    t_us: int
    lat: float
    lon: float
    alt: float
    fix: int
    sats: int
    unix_time: int


LOG_SUFFIXES = (".TXT", ".BIN")


def list_logs(data_dir=DATA_DIR):
    return sorted(p for p in data_dir.iterdir() if p.suffix.upper() in LOG_SUFFIXES)


def read_lines(path):
    """The log's lines, whichever format it is in (binary logs need the
    spacenav_ground package: install the repository's ground package)."""
    try:
        from spacenav_ground.flightlog import text_lines
    except ImportError:
        if Path(path).suffix.upper() == ".BIN":
            sys.exit("Reading .BIN logs needs the spacenav_ground package (see docs/setup.md)")
        with open(path, "r", errors="replace") as f:
            for line in f:
                yield line.rstrip("\r\n")
        return
    yield from text_lines(path)


def choose_log(arg=None, data_dir=DATA_DIR):
    """Resolve a log file from a CLI argument, or prompt the user to pick one.

    `arg` may be a path, a file name inside data/, or a log number (e.g. 39).
    """
    if arg:
        p = Path(arg)
        if p.is_file():
            return p
        if (data_dir / arg).is_file():
            return data_dir / arg
        if arg.isdigit():
            for prefix in ("FLT", "LOG"):
                for suffix in (".BIN", ".TXT"):
                    p = data_dir / f"{prefix}{int(arg):05d}{suffix}"
                    if p.is_file():
                        return p
        sys.exit(f"Log file not found: {arg}")

    logs = list_logs(data_dir)
    if not logs:
        sys.exit(f"No log files in {data_dir}")
    print("Available logs:")
    for i, p in enumerate(logs, 1):
        print(f"  [{i}] {p.name}  ({p.stat().st_size / 1024:.0f} KB)")
    while True:
        choice = input(f"Select log [1-{len(logs)}]: ").strip()
        if choice.isdigit() and 1 <= int(choice) <= len(logs):
            return logs[int(choice) - 1]
        print("Invalid choice.")


def read_gps(path, include_dead_reckoning=True):
    """Return valid GPS samples from a log, sorted by timestamp."""
    samples = []
    for line in read_lines(path):
        if not line.startswith("GPS,"):
            continue
        parts = line.strip().split(",")
        if len(parts) != 8:
            continue  # truncated line (e.g. power cut mid-write)
        try:
            s = GpsSample(int(parts[1]), float(parts[2]), float(parts[3]),
                          float(parts[4]), int(parts[5]), int(parts[6]),
                          int(parts[7]))
        except ValueError:
            continue
        if s.fix <= 0 or (s.lat == 0.0 and s.lon == 0.0):
            continue
        if s.fix == 6 and not include_dead_reckoning:
            continue
        samples.append(s)
    samples.sort(key=lambda s: s.t_us)
    return samples


def to_local_xy(samples):
    """Project lat/lon to east/north metres relative to the first sample
    (equirectangular - accurate enough over a few km)."""
    R = 6371000.0
    lat0 = math.radians(samples[0].lat)
    lon0 = math.radians(samples[0].lon)
    xs, ys = [], []
    for s in samples:
        xs.append((math.radians(s.lon) - lon0) * math.cos(lat0) * R)
        ys.append((math.radians(s.lat) - lat0) * R)
    return xs, ys
