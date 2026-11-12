"""Append-only raw log of everything a device link delivers, and replay.

One JSON object per line. Every record has "t" (host UNIX time) and
"event" (the device link event name); field values are the event's own,
with byte fields as hex. RX_FRAME records keep the radio frame exactly as
received, so a session can be decoded again later with newer software.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Iterator

from .proto import device_link_msgs as dl


def record_from_event(msg_type: int, event, host_time: float) -> dict:
    """The log record for one device link event (what write_event() writes)."""
    rec = {"t": round(host_time, 6), "event": dl.MESSAGE_NAMES.get(msg_type, hex(msg_type))}
    for f in dataclasses.fields(event):
        v = getattr(event, f.name)
        rec[f.name] = v.hex() if isinstance(v, (bytes, bytearray)) else int(v) if isinstance(v, int) else v
    return rec


class RawLogWriter:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = open(self.path, "a", buffering=1)   # line-buffered: survives a crash

    def write_event(self, msg_type: int, event, host_time: float) -> None:
        self.write_record(record_from_event(msg_type, event, host_time))

    def write_record(self, rec: dict) -> None:
        self._fh.write(json.dumps(rec, separators=(",", ":")) + "\n")

    def close(self) -> None:
        self._fh.close()


def iter_records(path: str | Path) -> Iterator[dict]:
    with open(path) as fh:
        for line in fh:
            line = line.strip()
            if line:
                yield json.loads(line)


def rx_frame_from_record(rec: dict) -> dl.RxFrameEvt:
    return dl.RxFrameEvt(
        rx_time_us=rec["rx_time_us"], profile=rec["profile"], rssi_dbm=rec["rssi_dbm"],
        snr_q4=rec["snr_q4"], freq_error_hz=rec["freq_error_hz"], status=rec["status"],
        frame=bytes.fromhex(rec["frame"]),
    )


_EVENT_TYPES = {name: t for t, name in dl.MESSAGE_NAMES.items() if t in dl.EVENTS}


def event_from_record(rec: dict):
    """(msg_type, event) rebuilt from any logged record, or None for one this
    version doesn't know (e.g. written by newer software)."""
    msg_type = _EVENT_TYPES.get(rec.get("event"))
    if msg_type is None:
        return None
    cls = dl.EVENTS[msg_type]
    kwargs = {}
    for f in dataclasses.fields(cls):
        if f.name not in rec:
            return None
        v = rec[f.name]
        kwargs[f.name] = bytes.fromhex(v) if f.type == "bytes" else v
    return msg_type, cls(**kwargs)


def replay(path: str | Path, core) -> int:
    """Feeds every RX_FRAME in a log to a StationCore, as if live. Returns
    how many frames were replayed."""
    n = 0
    for rec in iter_records(path):
        if rec.get("event") == "rx_frame":
            core.handle_rx_frame(rx_frame_from_record(rec), rec["t"])
            n += 1
    return n
