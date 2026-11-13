"""The binary flight-log reader (spacenav_ground.flightlog) against the golden
file the firmware's own log store writes (tests/vectors/log_session.bin, made
by tests/host/test_log_store.c), plus damaged and unusual files, and the
`spacenav log` command."""

import io
import struct
import tempfile
import unittest
import zlib
from contextlib import redirect_stdout
from pathlib import Path

from spacenav_ground import cli, flightlog
from spacenav_ground.proto import log_msgs as lg

GOLDEN = Path(__file__).resolve().parents[2] / "tests" / "vectors" / "log_session.bin"
PAGE = flightlog.PAGE_SIZE


def make_page(sid: int, seq: int, t0: int, records: list[tuple[int, int, bytes]]) -> bytes:
    payload = b"".join(struct.pack("<BBi", t, len(p), dt) + p for t, dt, p in records)
    head = struct.pack("<IIIHHQiII", flightlog.PAGE_MAGIC, sid, seq, len(payload), 0, t0,
                       max((dt for _, dt, _ in records), default=0), zlib.crc32(payload), 0xFFFFFFFF)
    head += struct.pack("<I", zlib.crc32(head))
    return (head + payload).ljust(PAGE, b"\xff")


class GoldenFile(unittest.TestCase):
    def setUp(self):
        self.records, self.info = flightlog.read_records(GOLDEN)

    def test_counts(self):
        self.assertEqual(self.info.valid_pages, self.info.pages)
        self.assertEqual(self.info.sessions, {1})
        self.assertEqual(dict(self.info.records),
                         {"session": 1, "time": 1, "imu": 300, "baro": 30, "battery": 12, "gps": 3, "text": 1, "pad": 1})

    def test_values(self):
        first = self.records[0]
        self.assertIsInstance(first.msg, lg.SessionMsg)
        self.assertEqual((first.msg.boot_count, first.msg.callsign, first.time_us), (42, "N0CALL", 5000000))
        imus = [r for r in self.records if r.name == "imu"]
        self.assertEqual(imus[0].msg.accel_x, 40)
        self.assertEqual(imus[299].msg.gyro_z, 299)
        self.assertEqual(imus[1].time_us - imus[0].time_us, 2040)   # timestamps survive page boundaries
        times = [r.time_us for r in imus]
        self.assertEqual(times, sorted(times))

    def test_text_lines(self):
        lines = list(flightlog.text_lines(GOLDEN))
        self.assertEqual(lines[0], "SESSION,5000000,1,0.4,42,1,1,31250,N0CALL")
        self.assertEqual(lines[2], "IMU,5002000,0.4000,-0.0700,-10.0300,18.7500,-1.0000,56.2500,"
                                   "0.010000,-0.010000,0.000000,35.00,3,3,3")
        self.assertIn("FAULT,5612345,128,1", lines)
        self.assertTrue(any(l.startswith("PAD,") and l.endswith(",nan") for l in lines))
        gps = next(l for l in lines if l.startswith("GPS,"))
        self.assertEqual(gps.split(",")[2:5], ["12.3456789", "-45.6789012", "1580.70"])

    def test_summary(self):
        text = "\n".join(flightlog.summarize(self.records, self.info))
        self.assertIn("session 1, firmware 0.4", text)
        self.assertIn("started 2026-11-13", text)


class DamagedFiles(unittest.TestCase):
    def _info(self, data: bytes):
        info = flightlog.LogInfo()
        return list(flightlog.iter_records(data, info)), info

    def test_torn_unwritten_and_redone_pages(self):
        p0 = make_page(7, 0, 1000, [(0x13, 0, b"\x10\x27")])
        p1 = make_page(7, 1, 2000, [(0x13, 0, b"\x11\x27")])
        p2 = make_page(7, 2, 3000, [(0x13, 5, b"\x12\x27")])
        torn = bytearray(p2)
        torn[45] ^= 0xFF                                       # inside the payload: its CRC fails
        redone = make_page(7, 1, 2000, [(0x13, 0, b"\x99\x99")])   # a failed write, rewritten later
        data = p0 + p1 + redone + bytes(torn) + p2 + b"\xff" * PAGE
        records, info = self._info(data)
        self.assertEqual([r.msg.voltage for r in records], [10000, 10001, 10002])
        self.assertEqual(records[2].time_us, 3005)
        self.assertEqual((info.redone_pages, info.invalid_pages, info.valid_pages), (1, 2, 3))

    def test_unknown_record_kept(self):
        records, _ = self._info(make_page(1, 0, 0, [(0x7E, 3, b"abc"), (0x13, 4, b"\x01\x00")]))
        self.assertEqual((records[0].name, records[0].raw), ("unknown", b"abc"))
        self.assertEqual(flightlog.record_to_line(records[0]), "UNKNOWN,3,126,616263")
        self.assertEqual(records[1].msg.voltage, 1)

    def test_negative_dt(self):
        records, _ = self._info(make_page(1, 0, 10_000, [(0x13, 0, b"\x01\x00"), (0x13, -500, b"\x02\x00")]))
        self.assertEqual([r.time_us for r in records], [10_000, 9_500])

    def test_old_text_log(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "LOG00001.TXT"
            p.write_text("GPS,1,2,3,4,1,5,6\nBATT,2,7000\n")
            self.assertFalse(flightlog.is_binary_log(p))
            self.assertEqual(list(flightlog.text_lines(p)), ["GPS,1,2,3,4,1,5,6", "BATT,2,7000"])


class LogCommand(unittest.TestCase):
    def test_export_and_split(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "golden.txt"
            with redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main(["log", "export", str(GOLDEN), "-o", str(out)]), 0)
                self.assertEqual(cli.main(["log", "export", str(GOLDEN), "--split", d]), 0)
            self.assertEqual(len(out.read_text().splitlines()), 349)
            imu = (Path(d) / "imu.csv").read_text().splitlines()
            self.assertEqual(imu[0], flightlog.SPLIT_COLUMNS["imu"])
            self.assertEqual(len(imu), 301)
            self.assertTrue((Path(d) / "text.csv").read_text().splitlines()[1].startswith('"FAULT,'))

    def test_info(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(cli.main(["log", "info", str(GOLDEN)]), 0)
        self.assertIn("records: baro 30", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
