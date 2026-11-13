"""Reading the flight computer's binary flight logs (FLTnnnnn.BIN / LOGnnnnn.BIN).

These are the files on the board's USB drive (CONFIG mode). `spacenav log`
uses this module; so do the scripts in log_analyzer/.

File format (boards/spacenav/log_store.h): a sequence of 2048-byte pages.
Each page starts with a 40-byte little-endian header

    magic "SNL1" (u32), session_id (u32), seq (u32), len (u16), flags (u16),
    t0_us (u64), dt_last_us (i32), payload_crc (u32), reserved (u32), hdr_crc (u32)

followed by `len` bytes of records, each

    type (u8), length (u8), dt_us (i32, from the page's t0_us), payload

with payloads defined in schema/log.toml (proto/log_msgs.py). Timestamps are
microseconds since the board booted (time_us_64()).

Pages are skipped when they aren't valid (never written: all FFh; torn by a
power cut: a CRC fails) and when their seq isn't higher than the previous
page's: a page whose write failed is written again, with the same seq, at the
start of the next block. Record types this module doesn't know are kept
(as raw bytes), so newer firmware's logs still open.
"""

from __future__ import annotations

import struct
import zlib
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Iterator

from .proto import DecodeError
from .proto import log_msgs as lg

PAGE_SIZE = 2048
HEADER_SIZE = 40
PAGE_MAGIC = 0x314C4E53   # "SNL1"
_HEADER = struct.Struct("<IIIHHQiIII")
_RECORD = struct.Struct("<BBi")

# Old text logs (LOGnnnnn.TXT, firmware before the binary format) start with
# a tag like these.
TEXT_TAGS = ("GPS,", "IMU,", "BARO,", "BATT,", "PAD,", "FAULT,", "RADIO,", "EVENT,", "RESET,")


@dataclass
class Record:
    time_us: int
    type: int
    name: str              # "imu", "baro", ... or "unknown"
    msg: object | None     # the decoded log_msgs dataclass, None if unknown / undecodable
    raw: bytes


@dataclass
class LogInfo:
    pages: int = 0
    valid_pages: int = 0
    invalid_pages: int = 0       # never written (normal at the end of a file) or torn
    redone_pages: int = 0        # skipped because their seq didn't increase
    seq_gaps: int = 0            # missing page numbers
    records: Counter = field(default_factory=Counter)
    undecodable: int = 0
    sessions: set = field(default_factory=set)
    first_us: int | None = None
    last_us: int | None = None


def _pages(data: bytes, info: LogInfo) -> Iterator[tuple[int, int, bytes]]:
    """Valid pages in file order: (seq, t0_us, payload)."""
    last_seq = None
    for off in range(0, len(data) - PAGE_SIZE + 1, PAGE_SIZE):
        info.pages += 1
        page = data[off:off + PAGE_SIZE]
        magic, sid, seq, length, _flags, t0, _dt_last, pcrc, _res, hcrc = _HEADER.unpack_from(page)
        if (magic != PAGE_MAGIC or hcrc != zlib.crc32(page[:36]) or length > PAGE_SIZE - HEADER_SIZE
                or pcrc != zlib.crc32(page[HEADER_SIZE:HEADER_SIZE + length])):
            info.invalid_pages += 1
            continue
        if last_seq is not None and seq <= last_seq:
            info.redone_pages += 1
            continue
        if last_seq is not None and seq != last_seq + 1:
            info.seq_gaps += seq - last_seq - 1
        last_seq = seq
        info.valid_pages += 1
        info.sessions.add(sid)
        yield seq, t0, page[HEADER_SIZE:HEADER_SIZE + length]


def iter_records(data: bytes, info: LogInfo | None = None) -> Iterator[Record]:
    """Every record of a binary log, in the order it was written."""
    info = info if info is not None else LogInfo()
    for _seq, t0, payload in _pages(data, info):
        o = 0
        while o + _RECORD.size <= len(payload):
            rtype, rlen, dt = _RECORD.unpack_from(payload, o)
            raw = payload[o + _RECORD.size:o + _RECORD.size + rlen]
            o += _RECORD.size + rlen
            if len(raw) != rlen:
                break
            t = t0 + dt
            cls = lg.MESSAGES.get(rtype)
            name = lg.MESSAGE_NAMES.get(rtype, "unknown")
            msg = None
            if cls is not None:
                try:
                    msg = cls.decode(raw)
                except DecodeError:
                    info.undecodable += 1
            info.records[name] += 1
            info.first_us = t if info.first_us is None else min(info.first_us, t)
            info.last_us = t if info.last_us is None else max(info.last_us, t)
            yield Record(t, rtype, name, msg, raw)


def read_records(path: str | Path) -> tuple[list[Record], LogInfo]:
    info = LogInfo()
    data = Path(path).read_bytes()
    return list(iter_records(data, info)), info


def is_binary_log(path: str | Path) -> bool:
    """True for the binary format, False for an old text log."""
    with open(path, "rb") as f:
        head = f.read(4)
    return len(head) == 4 and struct.unpack("<I", head)[0] == PAGE_MAGIC or Path(path).suffix.upper() == ".BIN"


# ---------------------------------------------------------------- text form

def record_to_line(r: Record) -> str:
    """One record as a line of the old text log format (docs/log-tools.md)."""
    m, t = r.msg, r.time_us
    if m is None:
        return f"UNKNOWN,{t},{r.type},{r.raw.hex()}"
    if isinstance(m, lg.ImuMsg):
        return (f"IMU,{t},{m.accel_x / 100:.4f},{m.accel_y / 100:.4f},{m.accel_z / 100:.4f},"
                f"{m.mag_x / 16:.4f},{m.mag_y / 16:.4f},{m.mag_z / 16:.4f},"
                f"{m.gyro_x / 900:.6f},{m.gyro_y / 900:.6f},{m.gyro_z / 900:.6f},"
                f"{m.temperature:.2f},{(m.calib >> 4) & 3},{(m.calib >> 2) & 3},{m.calib & 3}")
    if isinstance(m, lg.BaroMsg):
        return f"BARO,{t},{m.pressure},{m.temperature / 100:.2f},{m.altitude / 100:.2f}"
    if isinstance(m, lg.GpsMsg):
        return f"GPS,{t},{m.lat / 1e7:.7f},{m.lon / 1e7:.7f},{m.alt / 100:.2f},{m.fix},{m.sats},{m.unix_time}"
    if isinstance(m, lg.BatteryMsg):
        return f"BATT,{t},{m.voltage}"
    if isinstance(m, lg.PadMsg):
        alt = "nan" if m.gps_alt == -2**31 else f"{m.gps_alt / 100:.2f}"
        return f"PAD,{t},{m.pressure},{alt}"
    if isinstance(m, lg.TextMsg):
        return m.text.decode("ascii", "replace")
    if isinstance(m, lg.TimeMsg):
        return f"TIME,{t},{m.unix_time}"
    if isinstance(m, lg.SessionMsg):
        return (f"SESSION,{t},{m.session_id},{m.fw_version >> 8}.{m.fw_version & 0xFF},{m.boot_count},"
                f"{m.vehicle_id},{m.device_type},{m.flash_clock_khz},{m.callsign}")
    return f"UNKNOWN,{t},{r.type},{r.raw.hex()}"


def text_lines(path: str | Path) -> Iterator[str]:
    """Lines of a log in the old text format, whichever format the file is in."""
    p = Path(path)
    if is_binary_log(p):
        data = p.read_bytes()
        for r in iter_records(data):
            yield record_to_line(r)
    else:
        with open(p, "r", errors="replace") as f:
            for line in f:
                yield line.rstrip("\r\n")


# Column names for --split (one CSV per record type).
SPLIT_COLUMNS = {
    "imu": "time_us,ax_mps2,ay_mps2,az_mps2,mx_uT,my_uT,mz_uT,gx_radps,gy_radps,gz_radps,temp_C,accel_cal,mag_cal,gyro_cal",
    "baro": "time_us,pressure_Pa,temp_C,altitude_m",
    "gps": "time_us,lat_deg,lon_deg,alt_m,fix,sats,unix_time",
    "battery": "time_us,battery_mV",
    "pad": "time_us,pressure_Pa,gps_alt_m",
    "text": "line",
    "time": "time_us,unix_time",
    "session": "time_us,session_id,firmware,boot_count,vehicle_id,device_type,flash_clock_kHz,callsign",
    "unknown": "time_us,type,payload_hex",
}


def split_row(r: Record) -> str:
    """The record's CSV row for its per-type file (the text line minus its tag)."""
    line = record_to_line(r)
    if r.name == "text":
        return '"' + line.replace('"', '""') + '"'
    return line.split(",", 1)[1]


def summarize(records: Iterable[Record], info: LogInfo) -> list[str]:
    """Human-readable summary lines for `spacenav log info`."""
    out = []
    session = next((r.msg for r in records if isinstance(r.msg, lg.SessionMsg)), None)
    utc = next((r for r in records if isinstance(r.msg, lg.TimeMsg)), None)
    if session:
        out.append(f"session {session.session_id}, firmware {session.fw_version >> 8}.{session.fw_version & 0xFF}, "
                   f"boot {session.boot_count}, vehicle {session.vehicle_id}"
                   + (f" ({session.callsign})" if session.callsign else ""))
    if info.first_us is not None:
        out.append(f"time {info.first_us / 1e6:.3f} s to {info.last_us / 1e6:.3f} s after boot "
                   f"({(info.last_us - info.first_us) / 1e6:.1f} s)")
    if utc:
        import datetime
        start = utc.msg.unix_time - (utc.time_us - (info.first_us or utc.time_us)) / 1e6
        out.append("started " + datetime.datetime.fromtimestamp(start, datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"))
    out.append("records: " + ", ".join(f"{k} {v}" for k, v in sorted(info.records.items())))
    out.append(f"pages: {info.valid_pages} with data of {info.pages}"
               + (f", {info.redone_pages} rewritten after a failed write" if info.redone_pages else "")
               + (f", {info.seq_gaps} missing" if info.seq_gaps else "")
               + (f", {info.undecodable} undecodable records" if info.undecodable else ""))
    return out
