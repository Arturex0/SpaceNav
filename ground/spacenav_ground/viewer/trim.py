"""Trimming and converting flight logs: the viewer's Export.

`export()` copies the records of a log whose timestamps fall inside a time
window into a new file, as a binary log (.BIN, the flight computer's own
format, readable by every tool here), a text log (.TXT, the
`spacenav log export` format) or a folder of CSV files (one per record type).

The session metadata (SESSION, TIME, PAD) is always kept, even when it lies
outside the window, so the trimmed file still knows its session, its UTC
time and its pad reference. Timestamps are not changed: they stay
"microseconds since the board booted", so a trimmed log lines up with the
original.

Binary pages are packed the way the firmware's log store packs them
(boards/spacenav/log_store.c: finish_page / assemble), so the result is
indistinguishable from a log the board wrote.
"""

from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path
from typing import Callable, Iterator

from .. import flightlog
from ..proto import log_msgs as lg

Progress = Callable[[str, float], None]

META_TAGS = {"SESSION", "TIME", "PAD"}
META_TYPES = {lg.MSG_SESSION, lg.MSG_TIME, lg.MSG_PAD}
PAYLOAD_MAX = flightlog.PAGE_SIZE - flightlog.HEADER_SIZE
_HDR = struct.Struct("<IIIHHQiII")
_REC = struct.Struct("<BBi")
_DT_LIMIT = 2**31 // 2


class ExportError(Exception):
    pass


class PageWriter:
    """Packs records into 2048-byte log pages, like the firmware does."""

    def __init__(self, out, session_id: int) -> None:
        self.out = out
        self.sid = session_id
        self.seq = 0
        self.buf = bytearray()
        self.t0 = 0
        self.dt_last = 0
        self.pages = 0

    def add(self, rtype: int, t_us: int, payload: bytes) -> None:
        n = len(payload)
        if n > 255:
            raise ExportError(f"record of type {rtype:#x} is {n} bytes, more than a record can hold")
        dt = t_us - self.t0 if self.buf else 0
        if self.buf and (len(self.buf) + 6 + n > PAYLOAD_MAX or not (-_DT_LIMIT < dt < _DT_LIMIT)):
            self.finish()
            dt = 0
        if not self.buf:
            self.t0, self.dt_last, dt = t_us, 0, 0
        self.buf += _REC.pack(rtype, n, dt) + payload
        self.dt_last = max(self.dt_last, dt)

    def finish(self) -> None:
        if not self.buf:
            return
        payload = bytes(self.buf)
        head = _HDR.pack(flightlog.PAGE_MAGIC, self.sid, self.seq, len(payload), 0, self.t0, self.dt_last,
                         zlib.crc32(payload), 0xFFFFFFFF)
        head += struct.pack("<I", zlib.crc32(head))
        self.out.write((head + payload).ljust(flightlog.PAGE_SIZE, b"\xff"))
        self.seq += 1
        self.pages += 1
        self.buf = bytearray()


# ---------------------------------------------------------------- reading the source

def _bin_records(data: bytes) -> Iterator[flightlog.Record]:
    yield from flightlog.iter_records(data)


def _line_time(line: str) -> int | None:
    a = line.find(",")
    if a < 0:
        return None
    b = line.find(",", a + 1)
    try:
        return int(line[a + 1:b if b > 0 else None])
    except ValueError:
        return None


def _line_to_record(line: str) -> tuple[int, int, bytes] | None:
    """A text-log line as a binary record (type, time_us, payload)."""
    p = line.split(",")
    tag = p[0]
    try:
        t = int(p[1])
        if tag == "IMU":
            m = lg.ImuMsg(round(float(p[2]) * 100), round(float(p[3]) * 100), round(float(p[4]) * 100),
                          round(float(p[5]) * 16), round(float(p[6]) * 16), round(float(p[7]) * 16),
                          round(float(p[8]) * 900), round(float(p[9]) * 900), round(float(p[10]) * 900),
                          round(float(p[11])), (int(p[12]) << 4) | (int(p[13]) << 2) | int(p[14]))
            return lg.MSG_IMU, t, m.encode()
        if tag == "BARO":
            m = lg.BaroMsg(round(float(p[2])), round(float(p[3]) * 100), round(float(p[4]) * 100))
            return lg.MSG_BARO, t, m.encode()
        if tag == "GPS":
            m = lg.GpsMsg(round(float(p[2]) * 1e7), round(float(p[3]) * 1e7), round(float(p[4]) * 100),
                          int(p[7]), int(p[5]), int(p[6]))
            return lg.MSG_GPS, t, m.encode()
        if tag == "BATT":
            return lg.MSG_BATTERY, t, lg.BatteryMsg(int(p[2])).encode()
        if tag == "PAD":
            alt = float(p[3])
            m = lg.PadMsg(round(float(p[2])), -2**31 if math.isnan(alt) else round(alt * 100))
            return lg.MSG_PAD, t, m.encode()
        if tag == "TIME":
            return lg.MSG_TIME, t, lg.TimeMsg(int(p[2])).encode()
        if tag == "SESSION":
            major, _, minor = p[3].partition(".")
            m = lg.SessionMsg(int(p[2]), (int(major) << 8) | int(minor or 0), int(p[4]), int(p[5]), int(p[6]),
                              int(p[7]), ",".join(p[8:]))
            return lg.MSG_SESSION, t, m.encode()
        if tag in ("EVENT", "FAULT", "RADIO", "RESET"):
            return lg.MSG_TEXT, t, lg.TextMsg(line.encode("ascii", "replace")[:200]).encode()
    except (IndexError, ValueError, OverflowError):
        return None
    return None


# ---------------------------------------------------------------- export

def export(src: str | Path, dst: str | Path, t0: float, t1: float, fmt: str = "same",
           progress: Progress | None = None) -> dict:
    """Write the records with t0 <= time <= t1 (seconds since boot) of `src`
    to `dst` as fmt = "bin", "txt", "csv" (a folder) or "same" (as the source).
    Returns what was written."""
    progress = progress or (lambda stage, frac: None)
    src, dst = Path(src), Path(dst)
    if src.resolve() == dst.resolve():
        raise ExportError("choose a different file: exporting over the original isn't allowed")
    data = src.read_bytes()
    binary = len(data) >= 4 and struct.unpack_from("<I", data)[0] == flightlog.PAGE_MAGIC
    if fmt == "same":
        fmt = "bin" if binary else "txt"
    if fmt not in ("bin", "txt", "csv"):
        raise ExportError(f"unknown format {fmt!r}")
    lo, hi = int(math.floor(t0 * 1e6)), int(math.ceil(t1 * 1e6))
    counts: dict[str, int] = {}

    def inside(name: str, t: int, meta: bool) -> bool:
        if meta or lo <= t <= hi:
            counts[name] = counts.get(name, 0) + 1
            return True
        return False

    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".part") if fmt != "csv" else None

    if binary:
        records = _bin_records(data)
        total = max(1, len(data) // flightlog.PAGE_SIZE)
        sid = next((r.msg.session_id for r in flightlog.iter_records(data[:flightlog.PAGE_SIZE * 4])
                    if isinstance(r.msg, lg.SessionMsg)), _first_sid(data))
        kept = (r for r in records if inside(r.name, r.time_us, r.type in META_TYPES))
        if fmt == "bin":
            with open(tmp, "wb") as out:
                pw = PageWriter(out, sid)
                for i, r in enumerate(kept):
                    pw.add(r.type, r.time_us, r.raw)
                    if i % 50000 == 0:
                        progress("Writing", min(0.99, i / (total * 60)))
                pw.finish()
            pages = pw.pages
        elif fmt == "txt":
            with open(tmp, "w", newline="\n") as out:
                for i, r in enumerate(kept):
                    out.write(flightlog.record_to_line(r) + "\n")
                    if i % 50000 == 0:
                        progress("Writing", min(0.99, i / (total * 60)))
            pages = None
        else:
            pages = None
            _write_csv_records(dst, kept)
    else:
        text = data.decode("latin-1")
        del data
        lines = text.split("\n")
        total = max(1, len(lines))
        sid = 0
        kept_lines = []
        for line in lines:
            line = line.rstrip("\r")
            if not line:
                continue
            tag = line.split(",", 1)[0]
            t = _line_time(line)
            if t is None:
                continue
            if tag == "SESSION":
                try:
                    sid = int(line.split(",")[2])
                except (IndexError, ValueError):
                    pass
            if inside(tag.lower(), t, tag in META_TAGS):
                kept_lines.append(line)
        progress("Writing", 0.3)
        if fmt == "txt":
            with open(tmp, "w", newline="\n") as out:
                out.write("\n".join(kept_lines))
                if kept_lines:
                    out.write("\n")
            pages = None
        elif fmt == "bin":
            # Stable by time: the binary format wants page times to make sense.
            recs = [r for r in (_line_to_record(l) for l in kept_lines) if r is not None]
            with open(tmp, "wb") as out:
                pw = PageWriter(out, sid)
                for i, (rt, t, payload) in enumerate(recs):
                    pw.add(rt, t, payload)
                    if i % 50000 == 0:
                        progress("Writing", 0.3 + 0.69 * i / max(1, len(recs)))
                pw.finish()
            pages = pw.pages
        else:
            pages = None
            _write_csv_lines(dst, kept_lines)

    if tmp is not None:
        tmp.replace(dst)
    progress("Done", 1.0)
    size = sum(f.stat().st_size for f in dst.iterdir()) if dst.is_dir() else dst.stat().st_size
    return {"path": str(dst), "format": fmt, "size": size, "records": counts, "pages": pages,
            "t0": t0, "t1": t1}


def _first_sid(data: bytes) -> int:
    for off in range(0, len(data) - flightlog.PAGE_SIZE + 1, flightlog.PAGE_SIZE):
        magic, sid = struct.unpack_from("<II", data, off)
        if magic == flightlog.PAGE_MAGIC:
            return sid
    return 0


_TAG_FILE = {"IMU": "imu", "BARO": "baro", "GPS": "gps", "BATT": "battery", "PAD": "pad", "TIME": "time",
             "SESSION": "session"}


def _write_csv_records(folder: Path, records) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    files = {}
    try:
        for r in records:
            f = files.get(r.name)
            if f is None:
                f = files[r.name] = open(folder / f"{r.name}.csv", "w", newline="\n")
                f.write(flightlog.SPLIT_COLUMNS.get(r.name, "data") + "\n")
            f.write(flightlog.split_row(r) + "\n")
    finally:
        for f in files.values():
            f.close()


def _write_csv_lines(folder: Path, lines: list[str]) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    files = {}
    try:
        for line in lines:
            tag, _, rest = line.partition(",")
            name = _TAG_FILE.get(tag, "text")
            f = files.get(name)
            if f is None:
                f = files[name] = open(folder / f"{name}.csv", "w", newline="\n")
                f.write(flightlog.SPLIT_COLUMNS.get(name, "line") + "\n")
            if name == "text":
                f.write('"' + line.replace('"', '""') + '"\n')
            elif name == "imu":
                f.write(rest + "\n")
            else:
                f.write(rest + "\n")
    finally:
        for f in files.values():
            f.close()


def estimate(log, t0: float, t1: float) -> dict:
    """Records a window would keep, from the loaded columns (for the dialog)."""
    import numpy as np
    out = {}
    for stream in ("imu", "baro", "gps", "batt"):
        t = log.columns.get(f"{stream}.t")
        if t is None:
            continue
        out[stream] = int(np.searchsorted(t, t1, "right") - np.searchsorted(t, t0, "left"))
    return out
