"""The log viewer's Python side (spacenav_ground.viewer): the vectorised log
loader against the reference reader (flightlog.py), trimming / converting
logs, and the local server's token check and API. Needs numpy; skipped
without it (the station and CLI tests don't)."""

import json
import os
import struct
import tempfile
import time
import unittest
import urllib.error
import urllib.request
import zlib
from pathlib import Path

try:
    import numpy as np
except ImportError:          # the viewer needs numpy; the rest of the ground package doesn't
    np = None

from spacenav_ground import flightlog
from spacenav_ground.proto import log_msgs as lg

GOLDEN = Path(__file__).resolve().parents[2] / "tests" / "vectors" / "log_session.bin"
PAGE = flightlog.PAGE_SIZE


def make_page(sid, seq, t0, records):
    payload = b"".join(struct.pack("<BBi", t, len(p), dt) + p for t, dt, p in records)
    head = struct.pack("<IIIHHQiII", flightlog.PAGE_MAGIC, sid, seq, len(payload), 0, t0,
                       max((dt for _, dt, _ in records), default=0), zlib.crc32(payload), 0xFFFFFFFF)
    head += struct.pack("<I", zlib.crc32(head))
    return (head + payload).ljust(PAGE, b"\xff")


@unittest.skipIf(np is None, "numpy not installed")
class ViewerTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        os.environ["SPACENAV_VIEWER_HOME"] = str(self.dir / "home")
        from spacenav_ground.viewer import loader
        loader.VIEWER_HOME = self.dir / "home"
        loader.CACHE_DIR = loader.VIEWER_HOME / "cache"
        self.loader = loader

    def tearDown(self):
        self.tmp.cleanup()


class Loader(ViewerTestCase):
    def reference(self, path):
        """Columns built record by record from the reference reader."""
        recs, _ = flightlog.read_records(path)
        imu = [r for r in recs if r.name == "imu"]
        baro = [r for r in recs if r.name == "baro"]
        gps = [r for r in recs if r.name == "gps"]
        return imu, baro, gps

    def test_binary_matches_reference_reader(self):
        log = self.loader.load(GOLDEN, use_cache=False)
        imu, baro, gps = self.reference(GOLDEN)
        c = log.columns
        self.assertEqual(log.fmt, "bin")
        self.assertEqual(len(c["imu.t"]), len(imu))
        np.testing.assert_allclose(c["imu.t"], [r.time_us / 1e6 for r in imu])
        np.testing.assert_allclose(c["imu.ax"], [r.msg.accel_x / 100 for r in imu], rtol=1e-6)
        np.testing.assert_allclose(c["imu.gz"], [r.msg.gyro_z / 900 for r in imu], rtol=1e-6)
        self.assertEqual(c["imu.cal"].tolist(), [r.msg.calib for r in imu])
        np.testing.assert_allclose(c["baro.alt"], [r.msg.altitude / 100 for r in baro], rtol=1e-6)
        np.testing.assert_allclose(c["gps.lat"], [r.msg.lat / 1e7 for r in gps])
        self.assertEqual(log.meta["session"]["callsign"], "N0CALL")
        self.assertIn("pad", log.meta)
        self.assertTrue(any(e["kind"] == "fault" for e in log.events))

    def test_text_export_loads_the_same(self):
        txt = self.dir / "golden.TXT"
        txt.write_text("\n".join(flightlog.text_lines(GOLDEN)) + "\n")
        a = self.loader.load(GOLDEN, use_cache=False)
        b = self.loader.load(txt, use_cache=False)
        self.assertEqual(b.fmt, "txt")
        for k, v in a.columns.items():
            np.testing.assert_allclose(b.columns[k].astype(float), v.astype(float), atol=1e-3, err_msg=k)
        self.assertEqual(a.meta["records"], b.meta["records"])

    def test_damaged_and_rewritten_pages_like_the_reference(self):
        batt = lambda v: lg.BatteryMsg(v).encode()
        p0 = make_page(7, 0, 1000, [(lg.MSG_BATTERY, 0, batt(10000))])
        p1 = make_page(7, 1, 2000, [(lg.MSG_BATTERY, 0, batt(10001)), (lg.MSG_BATTERY, 50, batt(10003))])
        redone = make_page(7, 1, 2000, [(lg.MSG_BATTERY, 0, batt(9999))])
        torn = bytearray(make_page(7, 2, 3000, [(lg.MSG_BATTERY, 0, batt(1))]))
        torn[44] ^= 0xFF
        p3 = make_page(7, 3, 4000, [(lg.MSG_BATTERY, 0, batt(10004))])
        f = self.dir / "damaged.BIN"
        f.write_bytes(p0 + p1 + redone + bytes(torn) + p3 + b"\xff" * PAGE)
        log = self.loader.load(f, use_cache=False)
        recs, _ = flightlog.read_records(f)
        self.assertEqual(log.columns["batt.v"].tolist(), [r.msg.voltage for r in recs])
        self.assertEqual(log.meta["pages"]["redone"], 1)
        self.assertEqual(log.meta["pages"]["seq_gaps"], 1)

    def test_cache_round_trip(self):
        a = self.loader.load(GOLDEN)
        for _ in range(50):                    # the cache is written in the background
            if list(self.loader.CACHE_DIR.glob("*.json")):
                break
            time.sleep(0.05)
        b = self.loader.load(GOLDEN)
        self.assertTrue(b.from_cache)
        for k, v in a.columns.items():
            np.testing.assert_array_equal(b.columns[k], v)

    def test_pack_layout(self):
        log = self.loader.load(GOLDEN, use_cache=False)
        blob = self.loader.pack(log)
        hl = struct.unpack_from("<I", blob)[0]
        head = json.loads(blob[4:4 + hl])
        base = 4 + hl
        self.assertEqual(base % 8, 0)
        col = next(c for c in head["columns"] if c["name"] == "imu.ax")
        arr = np.frombuffer(blob, dtype="<f4", count=col["length"], offset=base + col["offset"])
        np.testing.assert_array_equal(arr, log.columns["imu.ax"])


class Trim(ViewerTestCase):
    def setUp(self):
        super().setUp()
        from spacenav_ground.viewer import trim
        self.trim = trim
        recs, _ = flightlog.read_records(GOLDEN)
        times = sorted(r.time_us for r in recs if r.name == "imu")
        self.t0, self.t1 = times[50] / 1e6, times[150] / 1e6
        self.recs = recs

    def kept(self, recs):
        return [r for r in recs if r.type in (lg.MSG_SESSION, lg.MSG_TIME, lg.MSG_PAD)
                or self.t0 * 1e6 <= r.time_us <= self.t1 * 1e6]

    def test_bin_to_bin_keeps_window_and_metadata(self):
        out = self.dir / "cut.BIN"
        res = self.trim.export(GOLDEN, out, self.t0, self.t1, "same")
        self.assertEqual(res["format"], "bin")
        got, info = flightlog.read_records(out)
        want = self.kept(self.recs)
        self.assertEqual([(r.time_us, r.type, r.raw) for r in got], [(r.time_us, r.type, r.raw) for r in want])
        self.assertEqual(info.invalid_pages, 0)
        self.assertEqual(info.sessions, {1})

    def test_bin_to_txt(self):
        out = self.dir / "cut.TXT"
        self.trim.export(GOLDEN, out, self.t0, self.t1, "txt")
        want = [flightlog.record_to_line(r) for r in self.kept(self.recs)]
        self.assertEqual(out.read_text().splitlines(), want)

    def test_txt_to_bin_round_trip(self):
        txt = self.dir / "golden.TXT"
        txt.write_text("\n".join(flightlog.text_lines(GOLDEN)) + "\n")
        out = self.dir / "conv.BIN"
        self.trim.export(txt, out, 0, 1e9, "bin")
        self.assertEqual(list(flightlog.text_lines(out)), list(flightlog.text_lines(GOLDEN)))

    def test_csv_folder(self):
        out = self.dir / "csv"
        self.trim.export(GOLDEN, out, self.t0, self.t1, "csv")
        imu = (out / "imu.csv").read_text().splitlines()
        self.assertEqual(imu[0], flightlog.SPLIT_COLUMNS["imu"])
        self.assertEqual(len(imu) - 1, sum(1 for r in self.kept(self.recs) if r.name == "imu"))

    def test_refuses_to_overwrite_the_source(self):
        with self.assertRaises(self.trim.ExportError):
            self.trim.export(GOLDEN, GOLDEN, 0, 1, "same")

    def test_long_gaps_start_new_pages(self):
        pw_out = self.dir / "gap.BIN"
        with open(pw_out, "wb") as f:
            pw = self.trim.PageWriter(f, 3)
            pw.add(lg.MSG_BATTERY, 1_000_000, lg.BatteryMsg(1).encode())
            pw.add(lg.MSG_BATTERY, 5_000_000_000, lg.BatteryMsg(2).encode())   # 83 min later: dt won't fit
            pw.finish()
        recs, info = flightlog.read_records(pw_out)
        self.assertEqual([r.time_us for r in recs], [1_000_000, 5_000_000_000])
        self.assertEqual(info.valid_pages, 2)


class Server(ViewerTestCase):
    def setUp(self):
        super().setUp()
        from spacenav_ground.viewer import server
        server.SETTINGS_FILE = self.dir / "home" / "settings.json"
        self.srv = server.ViewerServer(None, 0).start()
        self.base = f"http://127.0.0.1:{self.srv.port}"
        self.tok = self.srv.state.token

    def tearDown(self):
        self.srv.stop()
        super().tearDown()

    def get(self, path, token=True):
        req = urllib.request.Request(self.base + path, headers={"X-Token": self.tok} if token else {})
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.read()

    def post(self, path, body):
        req = urllib.request.Request(self.base + path, data=json.dumps(body).encode(), method="POST",
                                     headers={"X-Token": self.tok, "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read())

    def test_api_needs_the_token(self):
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self.get("/api/hello", token=False)
        self.assertEqual(cm.exception.code, 403)
        cm.exception.close()
        self.assertIn(b"SpaceNav", self.get("/", token=False))       # the page itself is public
        self.assertEqual(json.loads(self.get("/api/hello"))["native"], False)

    def test_static_files_stay_inside_web(self):
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self.get("/../server.py", token=False)
        self.assertEqual(cm.exception.code, 404)
        cm.exception.close()

    def test_open_and_fetch(self):
        job = self.post("/api/open", {"path": str(GOLDEN)})
        for _ in range(100):
            j = json.loads(self.get(f"/api/job/{job['id']}"))
            if j["done"]:
                break
            time.sleep(0.05)
        self.assertIsNone(j["error"])
        blob = self.get(f"/api/log/{j['result']['log']}/data")
        hl = struct.unpack_from("<I", blob)[0]
        head = json.loads(blob[4:4 + hl])
        self.assertEqual(head["name"], GOLDEN.name)

    def test_write_only_to_paths_from_the_save_dialog(self):
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self.post("/api/write", {"path": str(self.dir / "x.txt"), "text": "hi"})
        self.assertEqual(cm.exception.code, 403)
        cm.exception.close()


if __name__ == "__main__":
    unittest.main()
