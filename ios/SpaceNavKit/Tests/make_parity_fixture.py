#!/usr/bin/env python3
"""Builds the Swift/Python parity fixture for SpaceNavKit's tests.

    PYTHONPATH=ground:ground/tests python3 ios/SpaceNavKit/Tests/make_parity_fixture.py

Takes ground/tests/sample_recording.py's synthetic flight, damages it on
purpose (lost frames, duplicates, bad CRC, failed LoRa CRC, a reboot), and
replays it through the Python StationCore. Writes:

  Fixtures/parity.jsonl          the damaged recording
  Fixtures/parity_expected.json  what the Python core made of it

ParityTests.swift replays the same recording through VehicleCore and must
get the same answers. Re-run this after changing core.py or the recording.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "ground"), str(ROOT / "ground/tests")]

import sample_recording                                   # noqa: E402
from spacenav_ground import rawlog                        # noqa: E402
from spacenav_ground.core import StationCore              # noqa: E402

OUT = Path(__file__).resolve().parent / "SpaceNavKitTests/Fixtures"


def damage(records: list[dict]) -> list[dict]:
    out, n = [], 0
    for rec in records:
        if rec.get("event") != "rx_frame":
            out.append(rec)
            continue
        n += 1
        if n % 7 == 0:
            continue                                      # lost
        if n % 13 == 0:
            frame = bytearray.fromhex(rec["frame"])
            frame[-1] ^= 0xFF                             # bad CRC
            rec = {**rec, "frame": frame.hex()}
        if n % 17 == 0:
            rec = {**rec, "status": rec["status"] & ~1}   # LoRa CRC failed
        if n == 40:                                       # a reboot: boot counter changes
            frame = bytearray.fromhex(rec["frame"])
            frame[6] = (frame[6] + 1) & 0xFF
            import struct, zlib
            frame[-4:] = struct.pack("<I", zlib.crc32(bytes(frame[:-4])))
            rec = {**rec, "frame": frame.hex()}
        out.append(rec)
        if n % 11 == 0:
            out.append(dict(rec))                         # heard twice
    return out


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "sample.jsonl"
        sample_recording.write(str(src))
        records = damage(list(rawlog.iter_records(src)))

    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "parity.jsonl"
    path.write_text("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in records))

    core = StationCore()
    tel = []
    core.subscribe(tel.append)
    rawlog.replay(path, core)

    vehicles = {}
    for vid, vs in sorted(core.vehicles.items()):
        st = vs.stats
        vehicles[str(vid)] = {
            "received": st.received, "lost": st.lost, "duplicates": st.duplicates,
            "reboots": st.reboots, "rejected": st.rejected,
            "last_rssi_dbm": st.last_rssi_dbm, "last_snr_db": st.last_snr_db,
            "last_margin_db": st.last_margin_db, "last_rx_host_time": st.last_rx_host_time,
            "boot": vs.boot, "last_seq": vs.last_seq, "nonce": vs.nonce,
            "flight_state": vs.flight_state, "unix_time_at_boot": vs.unix_time_at_boot,
            "frame_interval_s": vs.frame_interval_s,
            "last_status_battery_mv": vs.last_status.battery_mv if vs.last_status else None,
        }
    expected = {
        "rejected": core.rejected,
        "vehicles": vehicles,
        "telemetry": len(tel),
        "telemetry_duplicates": sum(t.duplicate for t in tel),
        "repeat_events": sum(t.repeat_event for t in tel),
        "type_counts": {name: sum(t.type_name == name for t in tel) for name in sorted({t.type_name for t in tel})},
    }
    (OUT / "parity_expected.json").write_text(json.dumps(expected, indent=1, sort_keys=True) + "\n")
    print(f"wrote {path.relative_to(ROOT)} ({len(records)} records), parity_expected.json")


if __name__ == "__main__":
    main()
