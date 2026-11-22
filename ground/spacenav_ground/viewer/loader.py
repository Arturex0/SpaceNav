"""Columnar loading of flight logs for the log viewer.

Reads a binary flight log (FLTnnnnn.BIN / LOGnnnnn.BIN) or a text log /
`spacenav log export` file (.TXT) into numpy columns, one set per sensor
stream, plus the events and the session metadata.

Binary logs are decoded with vectorised numpy: the page walk, CRC check and
record split are done over all pages at once, so a 100 MB log decodes in well
under a second. Text logs go through numpy's C text reader (a few seconds for
a 90 MB file). Either way the result is cached on disk
(~/.spacenav/viewer/cache/), so a log opens instantly the second time.

The file format is described in flightlog.py and docs/log-tools.md; this
module must agree with flightlog.iter_records (the test suite checks that).
"""

from __future__ import annotations

import hashlib
import json
import os
import struct
import threading
import time
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np

from .. import flightlog
from ..proto import log_msgs as lg
from ..proto import radio_msgs as rl

CACHE_VERSION = 3
VIEWER_HOME = Path(os.environ.get("SPACENAV_VIEWER_HOME", Path.home() / ".spacenav" / "viewer"))
CACHE_DIR = VIEWER_HOME / "cache"
CACHE_MAX_FILES = 40

Progress = Callable[[str, float], None]

# Page header, read for every page at once through a strided view.
_HDR_DT = np.dtype([("magic", "<u4"), ("sid", "<u4"), ("seq", "<u4"), ("len", "<u2"), ("flags", "<u2"),
                    ("t0", "<u8"), ("dt_last", "<i4"), ("pcrc", "<u4"), ("res", "<u4"), ("hcrc", "<u4")])

# Record payloads (schema/log.toml), as numpy structured types.
_PAYLOAD_DT = {
    lg.MSG_IMU: np.dtype([("ax", "<i2"), ("ay", "<i2"), ("az", "<i2"), ("mx", "<i2"), ("my", "<i2"), ("mz", "<i2"),
                          ("gx", "<i2"), ("gy", "<i2"), ("gz", "<i2"), ("temp", "i1"), ("cal", "u1")]),
    lg.MSG_BARO: np.dtype([("p", "<i4"), ("temp", "<i2"), ("alt", "<i4")]),
    lg.MSG_GPS: np.dtype([("lat", "<i4"), ("lon", "<i4"), ("alt", "<i4"), ("unix", "<u4"), ("fix", "u1"),
                          ("sats", "u1")]),
    lg.MSG_BATTERY: np.dtype([("v", "<u2")]),
}

# Columns of every stream, in the order the text format lists them.
STREAMS = {
    "imu": ["t", "ax", "ay", "az", "mx", "my", "mz", "gx", "gy", "gz", "temp", "cal"],
    "baro": ["t", "p", "temp", "alt"],
    "gps": ["t", "lat", "lon", "alt", "fix", "sats", "unix"],
    "batt": ["t", "v"],
}
_F64 = {"t", "lat", "lon", "unix"}   # everything else is float32 (or u8 for cal / fix / sats)
_U8 = {"cal", "fix", "sats"}

EVENT_NAMES = {e.value: e.name for e in rl.Event}
STATE_NAMES = {s.value: s.name for s in rl.FlightState}
FAULT_NAMES = {f.value: f.name for f in rl.FaultBits}
SENSOR_NAMES = {s.value: s.name for s in rl.Sensor}


@dataclass
class LogData:
    path: str
    name: str
    fmt: str                                   # "bin" or "txt"
    size: int
    mtime: float
    columns: dict[str, np.ndarray] = field(default_factory=dict)   # "imu.t", "imu.ax", ...
    events: list[dict] = field(default_factory=list)
    meta: dict = field(default_factory=dict)
    load_seconds: float = 0.0
    from_cache: bool = False

    def count(self, stream: str) -> int:
        col = self.columns.get(f"{stream}.t")
        return 0 if col is None else len(col)

    def time_range(self) -> tuple[float, float] | None:
        lo, hi = [], []
        for s in STREAMS:
            t = self.columns.get(f"{s}.t")
            if t is not None and len(t):
                lo.append(float(t[0]))
                hi.append(float(t[-1]))
        return (min(lo), max(hi)) if lo else None


# ---------------------------------------------------------------- public API

def load(path: str | Path, progress: Progress | None = None, use_cache: bool = True) -> LogData:
    """Load a log, from the cache when the file hasn't changed since."""
    progress = progress or (lambda stage, frac: None)
    p = Path(path).expanduser().resolve()
    st = p.stat()
    t_start = time.perf_counter()
    key = _cache_key(p, st)
    if use_cache:
        cached = _read_cache(key)
        if cached is not None:
            cached.path, cached.name = str(p), p.name
            cached.load_seconds = time.perf_counter() - t_start
            cached.from_cache = True
            progress("Opened from cache", 1.0)
            return cached
    progress("Reading file", 0.02)
    data = p.read_bytes()
    binary = len(data) >= 4 and struct.unpack_from("<I", data)[0] == flightlog.PAGE_MAGIC
    log = LogData(path=str(p), name=p.name, fmt="bin" if binary else "txt", size=st.st_size, mtime=st.st_mtime)
    if binary:
        _parse_bin(data, log, progress)
    else:
        _parse_txt(data, log, progress)
    del data
    _finish(log)
    log.load_seconds = time.perf_counter() - t_start
    if use_cache:
        # written in the background: the viewer doesn't wait for it
        def write():
            try:
                _write_cache(key, log)
            except OSError:
                pass
        threading.Thread(target=write, daemon=True, name="log-cache").start()
    progress("Decoded", 1.0)
    return log


def quick_info(path: str | Path) -> dict:
    """Cheap facts about a log file for the library list, without decoding it."""
    p = Path(path)
    st = p.stat()
    info = {"path": str(p), "name": p.name, "size": st.st_size, "mtime": st.st_mtime,
            "kind": "flight" if p.name.upper().startswith("FLT") else "bench"}
    try:
        with open(p, "rb") as f:
            head = f.read(4096)
    except OSError:
        return info
    if len(head) >= 4 and struct.unpack_from("<I", head)[0] == flightlog.PAGE_MAGIC:
        info["format"] = "bin"
    else:
        info["format"] = "txt"
    summary = _read_summary(_cache_key(p.resolve(), st))
    if summary:
        info["summary"] = summary
    return info


# ---------------------------------------------------------------- binary logs

def _parse_bin(data: bytes, log: LogData, progress: Progress) -> None:
    page = flightlog.PAGE_SIZE
    hsize = flightlog.HEADER_SIZE
    n_pages = len(data) // page
    meta = log.meta
    pages_info = {"pages": n_pages, "valid": 0, "invalid": 0, "redone": 0, "seq_gaps": 0}
    meta["pages"] = pages_info
    if n_pages == 0:
        return
    buf = np.frombuffer(data, np.uint8, count=n_pages * page)
    hdr = np.ndarray((n_pages,), dtype=_HDR_DT, buffer=data, offset=0, strides=(page,))
    plen = hdr["len"].astype(np.int64)
    cand = np.flatnonzero((hdr["magic"] == flightlog.PAGE_MAGIC) & (plen <= page - hsize))
    progress("Checking pages", 0.08)
    ok = np.zeros(n_pages, bool)
    mv = memoryview(data)
    crc = zlib.crc32
    hcrc = hdr["hcrc"]
    pcrc = hdr["pcrc"]
    for i in cand.tolist():
        base = i * page
        if crc(mv[base:base + 36]) == hcrc[i] and crc(mv[base + hsize:base + hsize + plen[i]]) == pcrc[i]:
            ok[i] = True
    valid = np.flatnonzero(ok)
    pages_info["invalid"] = int(n_pages - len(valid))
    if len(valid) == 0:
        return
    # A page is used when its seq is above every earlier valid page's (a page
    # whose write failed is written again with the same seq in the next block).
    seq = hdr["seq"][valid].astype(np.int64)
    prev_max = np.concatenate(([-1], np.maximum.accumulate(seq)[:-1]))
    keep = seq > prev_max
    pages_info["redone"] = int((~keep).sum())
    valid = valid[keep]
    seq = seq[keep]
    pages_info["valid"] = int(len(valid))
    pages_info["seq_gaps"] = int(np.clip(np.diff(seq) - 1, 0, None).sum()) if len(seq) > 1 else 0
    meta["sessions"] = sorted(set(hdr["sid"][valid].tolist()))

    # Walk the records of all pages in lockstep: one step = one record per page.
    progress("Splitting records", 0.2)
    pos = valid.astype(np.int64) * page + hsize
    end = pos + plen[valid]
    page_no = np.arange(len(valid))
    starts, owners = [], []
    alive = np.flatnonzero(pos + 6 <= end)
    p_cur = pos.copy()
    while len(alive):
        p = p_cur[alive]
        rlen = buf[p + 1].astype(np.int64)
        fits = p + 6 + rlen <= end[alive]
        alive, p, rlen = alive[fits], p[fits], rlen[fits]
        starts.append(p)
        owners.append(page_no[alive])
        p_cur[alive] = p + 6 + rlen
        alive = alive[p_cur[alive] + 6 <= end[alive]]
    if not starts:
        return
    starts = np.concatenate(starts)
    owners = np.concatenate(owners)
    order = np.argsort(starts, kind="stable")
    starts, owners = starts[order], owners[order]
    t0 = hdr["t0"][valid].astype(np.int64)
    rtype = buf[starts]
    rlen = buf[starts + 1]
    dt = _gather(buf, starts + 2, 4).view("<i4").ravel().astype(np.int64)
    t_us = t0[owners] + dt
    progress("Decoding sensors", 0.45)

    counts = {}
    for rt, name in lg.MESSAGE_NAMES.items():
        counts[name] = int((rtype == rt).sum())
    counts["unknown"] = int(len(rtype) - sum(counts.values()))
    meta["records"] = {k: v for k, v in counts.items() if v}

    cols = log.columns
    for rt, dtp in _PAYLOAD_DT.items():
        m = (rtype == rt) & (rlen == dtp.itemsize)
        n = int(m.sum())
        s = starts[m] + 6
        rec = _gather(buf, s, dtp.itemsize).view(dtp).ravel() if n else np.zeros(0, dtp)
        t = t_us[m] / 1e6
        if rt == lg.MSG_IMU:
            _put(cols, "imu", t=t, ax=rec["ax"] / 100, ay=rec["ay"] / 100, az=rec["az"] / 100,
                 mx=rec["mx"] / 16, my=rec["my"] / 16, mz=rec["mz"] / 16,
                 gx=rec["gx"] / 900, gy=rec["gy"] / 900, gz=rec["gz"] / 900, temp=rec["temp"], cal=rec["cal"])
        elif rt == lg.MSG_BARO:
            _put(cols, "baro", t=t, p=rec["p"], temp=rec["temp"] / 100, alt=rec["alt"] / 100)
        elif rt == lg.MSG_GPS:
            _put(cols, "gps", t=t, lat=rec["lat"] / 1e7, lon=rec["lon"] / 1e7, alt=rec["alt"] / 100,
                 fix=rec["fix"], sats=rec["sats"], unix=rec["unix"])
        elif rt == lg.MSG_BATTERY:
            _put(cols, "batt", t=t, v=rec["v"])

    progress("Reading events", 0.7)
    rare = np.flatnonzero(np.isin(rtype, [lg.MSG_SESSION, lg.MSG_TIME, lg.MSG_TEXT, lg.MSG_PAD]))
    for i in rare.tolist():
        s, n, t = int(starts[i]), int(rlen[i]), int(t_us[i])
        raw = data[s + 6:s + 6 + n]
        cls = lg.MESSAGES.get(int(rtype[i]))
        try:
            msg = cls.decode(raw)
        except Exception:
            continue
        if isinstance(msg, lg.SessionMsg):
            meta.setdefault("session", {
                "t": t / 1e6, "session_id": msg.session_id,
                "firmware": f"{msg.fw_version >> 8}.{msg.fw_version & 0xFF}", "boot_count": msg.boot_count,
                "vehicle_id": msg.vehicle_id, "device_type": msg.device_type,
                "flash_clock_khz": msg.flash_clock_khz, "callsign": msg.callsign})
        elif isinstance(msg, lg.TimeMsg):
            meta.setdefault("time", {"t": t / 1e6, "unix": msg.unix_time})
        elif isinstance(msg, lg.PadMsg):
            meta.setdefault("pad", {"t": t / 1e6, "pressure": msg.pressure,
                                    "gps_alt": None if msg.gps_alt == -2**31 else msg.gps_alt / 100})
        elif isinstance(msg, lg.TextMsg):
            ev = _text_event(msg.text.decode("ascii", "replace"), t)
            if ev:
                log.events.append(ev)


def _gather(buf: np.ndarray, starts: np.ndarray, width: int) -> np.ndarray:
    """(len(starts), width) bytes from buf at each start, contiguous. One
    1-D gather per byte column is much faster than a 2-D fancy index."""
    out = np.empty((len(starts), width), np.uint8)
    for j in range(width):
        np.take(buf, starts + j, out=out[:, j])
    return out


# ---------------------------------------------------------------- text logs

_TXT_WIDTH = {"IMU": 15, "BARO": 5, "GPS": 8, "BATT": 3}      # fields per line, tag included
_TXT_STREAM = {"IMU": "imu", "BARO": "baro", "GPS": "gps", "BATT": "batt"}
_TXT_RECORD = {"IMU": "imu", "BARO": "baro", "GPS": "gps", "BATT": "battery", "SESSION": "session",
               "TIME": "time", "PAD": "pad"}      # record names as the binary format calls them
_PARALLEL_MIN = 12_000_000                          # bytes; smaller text logs parse in-process


def _parse_txt_chunk(text: str) -> tuple[dict, list[str], int]:
    """Sensor lines of a piece of a text log as float arrays (one per tag),
    the other lines as they are, and how many lines were malformed."""
    groups: dict[str, list[str]] = {"IMU": [], "BARO": [], "GPS": [], "BATT": []}
    other: list[str] = []
    imu_a, baro_a, gps_a, batt_a = (groups[k].append for k in ("IMU", "BARO", "GPS", "BATT"))
    for line in text.split("\n"):
        c = line[:3]
        if c == "IMU":
            imu_a(line)
        elif c == "BAR":
            baro_a(line)
        elif c == "BAT":
            batt_a(line)
        elif c == "GPS":
            gps_a(line)
        elif line:
            other.append(line.rstrip("\r"))
    arrays, bad = {}, 0
    for tag, rows in groups.items():
        want = _TXT_WIDTH[tag]
        good = [r for r in rows if r.count(",") == want - 1 and r[len(tag)] == ","]
        bad += len(rows) - len(good)
        if good:
            try:
                arrays[tag] = np.loadtxt(good, delimiter=",", usecols=range(1, want), dtype=np.float64, ndmin=2)
            except ValueError:            # a damaged number somewhere: go line by line
                ok = []
                for r in good:
                    try:
                        ok.append([float(x) for x in r.split(",")[1:]])
                    except ValueError:
                        bad += 1
                arrays[tag] = np.array(ok, dtype=np.float64).reshape(-1, want - 1)
        else:
            arrays[tag] = np.zeros((0, want - 1))
    return arrays, other, bad


def _parse_txt_file_part(args: tuple[str, int, int]) -> tuple[dict, list[str], int]:
    path, a, b = args
    with open(path, "rb") as f:
        f.seek(a)
        return _parse_txt_chunk(f.read(b - a).decode("latin-1"))


def _txt_parts(data: bytes, n: int) -> list[tuple[int, int]]:
    """n byte ranges of the file, each ending at a line end."""
    bounds = [0]
    for i in range(1, n):
        cut = data.find(b"\n", len(data) * i // n)
        if cut < 0 or cut + 1 <= bounds[-1]:
            continue
        bounds.append(cut + 1)
    bounds.append(len(data))
    return list(zip(bounds[:-1], bounds[1:]))


def _parse_txt(data: bytes, log: LogData, progress: Progress) -> None:
    workers = min(os.cpu_count() or 1, 8, max(1, len(data) // _PARALLEL_MIN))
    results = None
    if workers > 1:
        progress(f"Parsing text on {workers} cores", 0.1)
        try:
            import multiprocessing as mp
            from concurrent.futures import ProcessPoolExecutor
            parts = [(log.path, a, b) for a, b in _txt_parts(data, workers * 2)]
            with ProcessPoolExecutor(workers, mp_context=mp.get_context("spawn")) as ex:
                results = list(ex.map(_parse_txt_file_part, parts))
        except Exception:                 # no subprocesses here (sandbox, frozen app): do it in-process
            results = None
    if results is None:
        progress("Parsing text", 0.1)
        results = [_parse_txt_chunk(data.decode("latin-1"))]
    progress("Merging", 0.85)
    counts: dict[str, int] = {}
    bad = sum(r[2] for r in results)
    if bad:
        log.meta["bad_lines"] = bad
    for tag, stream in _TXT_STREAM.items():
        arr = np.concatenate([r[0][tag] for r in results]) if results else np.zeros((0, _TXT_WIDTH[tag] - 1))
        counts[_TXT_RECORD[tag]] = len(arr)
        names = STREAMS[stream]
        vals = {}
        if tag == "IMU":
            for j, n in enumerate(names[:11]):
                vals[n] = arr[:, j]
            ci = arr[:, 11:14].astype(np.int64)
            vals["cal"] = (ci[:, 0] << 4) | (ci[:, 1] << 2) | ci[:, 2]
        else:
            for j, n in enumerate(names):
                vals[n] = arr[:, j]
        vals["t"] = arr[:, 0] / 1e6
        _put(log.columns, stream, **vals)
    other = [line for r in results for line in r[1]]
    progress("Reading events", 0.9)
    meta = log.meta
    for line in other:
        parts = line.rstrip("\r").split(",")
        tag = parts[0]
        try:
            t = int(parts[1])
        except (IndexError, ValueError):
            continue
        rname = _TXT_RECORD.get(tag, "text")
        counts[rname] = counts.get(rname, 0) + 1
        try:
            if tag == "SESSION" and len(parts) >= 9:
                meta.setdefault("session", {
                    "t": t / 1e6, "session_id": int(parts[2]), "firmware": parts[3], "boot_count": int(parts[4]),
                    "vehicle_id": int(parts[5]), "device_type": int(parts[6]), "flash_clock_khz": int(parts[7]),
                    "callsign": parts[8]})
            elif tag == "TIME" and len(parts) >= 3:
                meta.setdefault("time", {"t": t / 1e6, "unix": int(parts[2])})
            elif tag == "PAD" and len(parts) >= 4:
                alt = float(parts[3])
                meta.setdefault("pad", {"t": t / 1e6, "pressure": int(float(parts[2])),
                                        "gps_alt": None if alt != alt else alt})
            else:
                ev = _text_event(line, t)
                if ev:
                    log.events.append(ev)
        except ValueError:
            continue
    meta["records"] = {k: v for k, v in counts.items() if v}


def _text_event(line: str, t_us: int) -> dict | None:
    """An event line (EVENT/FAULT/RADIO/RESET/...) as a dict for the viewer."""
    parts = line.strip().split(",")
    tag = parts[0]
    try:
        t = int(parts[1]) / 1e6
    except (IndexError, ValueError):
        t = t_us / 1e6
    ev = {"t": t, "kind": tag.lower(), "raw": line.strip()}
    try:
        if tag == "EVENT":
            code, value = int(parts[2]), int(parts[3])
            name = EVENT_NAMES.get(code, f"EVENT {code}")
            ev.update(code=code, value=value, name=name)
            if code == rl.Event.STATE_CHANGE:
                ev["label"] = f"State → {STATE_NAMES.get(value, value)}"
            elif code in (rl.Event.FAULT_SET, rl.Event.FAULT_CLEARED):
                ev["label"] = f"{name.replace('_', ' ').title()}: {FAULT_NAMES.get(value, value)}"
            else:
                ev["label"] = name.replace("_", " ").title()
        elif tag == "FAULT":
            bit, on = int(parts[2]), int(parts[3])
            nm = FAULT_NAMES.get(bit, f"bit {bit}")
            ev.update(code=bit, value=on, name=nm, label=f"Fault {nm} {'set' if on else 'cleared'}")
        elif tag == "RADIO":
            ev.update(name=parts[2] if len(parts) > 2 else "radio",
                      label="Radio " + " ".join(parts[2:]).replace("_", " ").lower())
        elif tag == "RESET":
            ev.update(name=parts[2] if len(parts) > 2 else "sensor", label=f"Sensor reset: {','.join(parts[2:])}")
        else:
            ev.update(name=tag, label=line.strip())
    except (IndexError, ValueError):
        ev.update(name=tag, label=line.strip())
    return ev


# ---------------------------------------------------------------- shared

def _put(cols: dict, stream: str, **vals) -> None:
    for name in STREAMS[stream]:
        v = np.asarray(vals[name])
        if name in _F64:
            v = v.astype(np.float64)
        elif name in _U8:
            v = np.clip(v, 0, 255).astype(np.uint8)
        else:
            v = v.astype(np.float32)
        cols[f"{stream}.{name}"] = v


def _finish(log: LogData) -> None:
    """Sort every stream by time (a page rewritten out of order can leave a
    record or two behind) and note the time span."""
    for s in STREAMS:
        t = log.columns.get(f"{s}.t")
        if t is None or len(t) < 2:
            continue
        if np.any(np.diff(t) < 0):
            order = np.argsort(t, kind="stable")
            for name in STREAMS[s]:
                log.columns[f"{s}.{name}"] = log.columns[f"{s}.{name}"][order]
    log.events.sort(key=lambda e: e["t"])
    tr = log.time_range()
    if tr:
        log.meta["t_first"], log.meta["t_last"] = tr


# ---------------------------------------------------------------- cache

def _cache_key(p: Path, st: os.stat_result) -> str:
    h = hashlib.sha1(f"{CACHE_VERSION}|{p}|{st.st_size}|{int(st.st_mtime_ns)}".encode()).hexdigest()[:20]
    return h


def _read_cache(key: str) -> LogData | None:
    f = CACHE_DIR / f"{key}.npz"
    j = CACHE_DIR / f"{key}.json"
    if not (f.exists() and j.exists()):
        return None
    try:
        head = json.loads(j.read_text())
        with np.load(f, allow_pickle=False) as z:
            cols = {k: z[k] for k in z.files}
        os.utime(f)
    except (OSError, ValueError, KeyError):
        return None
    return LogData(path=head["path"], name=head["name"], fmt=head["fmt"], size=head["size"], mtime=head["mtime"],
                   columns=cols, events=head["events"], meta=head["meta"])


def _write_cache(key: str, log: LogData) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CACHE_DIR / f"{key}.tmp.npz"
    np.savez(tmp, **log.columns)
    tmp.replace(CACHE_DIR / f"{key}.npz")
    head = {"path": log.path, "name": log.name, "fmt": log.fmt, "size": log.size, "mtime": log.mtime,
            "events": log.events, "meta": log.meta}
    (CACHE_DIR / f"{key}.json").write_text(json.dumps(head))
    _prune_cache()


def write_summary(path: str | Path, summary: dict) -> None:
    """Remember the analysis summary (apogee, flight time...) the viewer
    computed, so the library can show it without decoding the log again."""
    p = Path(path).resolve()
    try:
        st = p.stat()
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        (CACHE_DIR / f"{_cache_key(p, st)}.summary.json").write_text(json.dumps(summary))
    except OSError:
        pass


def _read_summary(key: str) -> dict | None:
    f = CACHE_DIR / f"{key}.summary.json"
    try:
        return json.loads(f.read_text())
    except (OSError, ValueError):
        return None


def _prune_cache() -> None:
    files = sorted(CACHE_DIR.glob("*.npz"), key=lambda f: f.stat().st_mtime, reverse=True)
    for f in files[CACHE_MAX_FILES:]:
        stem = f.name[:-4]
        for g in (f, CACHE_DIR / f"{stem}.json"):
            try:
                g.unlink()
            except OSError:
                pass


# ---------------------------------------------------------------- wire form

def pack(log: LogData) -> bytes:
    """The log as one binary blob for the web front end: a little-endian u32
    header length, a JSON header (metadata, events, and where each column
    is), then the columns, each 8-byte aligned so JS can view them in place."""
    entries = []
    chunks = []
    offset = 0
    for name, arr in log.columns.items():
        a = np.ascontiguousarray(arr)
        pad = (-offset) % 8
        if pad:
            chunks.append(b"\0" * pad)
            offset += pad
        entries.append({"name": name, "dtype": a.dtype.str.lstrip("<|="), "length": int(len(a)), "offset": offset})
        b = a.tobytes()
        chunks.append(b)
        offset += len(b)
    head = {"path": log.path, "name": log.name, "fmt": log.fmt, "size": log.size, "mtime": log.mtime,
            "meta": log.meta, "events": log.events, "columns": entries,
            "load_seconds": round(log.load_seconds, 3), "from_cache": log.from_cache}
    hj = json.dumps(head).encode()
    hj += b" " * ((-(4 + len(hj))) % 8)
    return struct.pack("<I", len(hj)) + hj + b"".join(chunks)
