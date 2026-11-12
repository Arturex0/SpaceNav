"""The ground station service: its building blocks, and the whole thing
end to end - a real WebSocket server and client, with a fake modem and a
fake vehicle behind it."""

import asyncio
import calendar
import json
import tempfile
import time
import unittest
from pathlib import Path

from spacenav_ground.device_link import DeviceLink, MemoryTransport
from spacenav_ground.proto import device_link_msgs as dl
from spacenav_ground.proto import radio_msgs as rl
from spacenav_ground.station import geo, nmea
from spacenav_ground.station import protocol as P
from spacenav_ground.station.clock import Clock
from spacenav_ground.station.gps import NmeaGps

from fakes import FakeDevice, FakeVehicle, downlink, wire_vehicle

try:
    import websockets  # noqa: F401
    HAVE_WEBSOCKETS = True
except ImportError:
    HAVE_WEBSOCKETS = False

KEY = bytes(range(32))
GGA = "$GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,*47"
RMC = "$GPRMC,123519,A,4807.038,N,01131.000,E,022.4,084.4,230394,003.1,W*6A"


class Nmea(unittest.TestCase):
    def test_gga(self):
        g = nmea.parse(GGA)
        self.assertAlmostEqual(g.lat, 48 + 7.038 / 60, places=9)
        self.assertAlmostEqual(g.lon, 11 + 31.0 / 60, places=9)
        self.assertEqual((g.quality, g.satellites, g.hdop, g.alt_m), (1, 8, 0.9, 545.4))
        self.assertEqual(g.utc_seconds, 12 * 3600 + 35 * 60 + 19)

    def test_rmc(self):
        r = nmea.parse(RMC)
        self.assertTrue(r.valid)
        self.assertEqual(r.unix_time, calendar.timegm((1994, 3, 23, 12, 35, 19)))
        self.assertAlmostEqual(r.speed_m_s, 22.4 * 0.514444)

    def test_southern_western_and_no_fix(self):
        line = "$GNGGA,000000.00,3520.000,S,11748.000,W,1,05,1.2,10.0,M,0,M,,"
        cs = 0
        for ch in line[1:]:
            cs ^= ord(ch)
        g = nmea.parse(f"{line}*{cs:02X}")
        self.assertAlmostEqual(g.lat, -(35 + 20 / 60))
        self.assertAlmostEqual(g.lon, -(117 + 48 / 60))
        nofix = "$GPGGA,,,,,,0,00,99.99,,,,,,"
        cs = 0
        for ch in nofix[1:]:
            cs ^= ord(ch)
        g = nmea.parse(f"{nofix}*{cs:02X}")
        self.assertEqual(g.quality, 0)
        self.assertIsNone(g.lat)

    def test_corrupt(self):
        with self.assertRaises(nmea.NmeaError):
            nmea.parse(GGA.replace("545.4", "545.5"))
        self.assertIsNone(nmea.parse("$GPGSV,1,1,00*79"))

    def test_gps_tracks_fix_and_time(self):
        times = []
        gps = NmeaGps(on_time=times.append)
        gps.feed_line(GGA)
        gps.feed_line(RMC)
        gps.feed_line("garbage")
        gps.feed_line(GGA[:-1] + "0")         # bad checksum
        self.assertTrue(gps.fix.has_fix)
        self.assertEqual(gps.fix.satellites, 8)
        self.assertEqual(times, [calendar.timegm((1994, 3, 23, 12, 35, 19))])
        self.assertEqual(gps.bad_sentences, 1)


class Geo(unittest.TestCase):
    STATION = (35.3466, -117.8089, 620.0)

    def test_north_east_and_overhead(self):
        north = geo.look_angles(self.STATION, (self.STATION[0] + 0.009, self.STATION[1], 620.0))
        self.assertAlmostEqual(north.azimuth_deg % 360, 0.0, delta=0.01)
        self.assertAlmostEqual(north.ground_m, 998.6, delta=1.0)
        self.assertLess(north.elevation_deg, 0)                  # the Earth curves away
        self.assertGreater(north.elevation_deg, -0.01)
        east = geo.look_angles(self.STATION, (self.STATION[0], self.STATION[1] + 0.011, 620.0))
        self.assertAlmostEqual(east.azimuth_deg, 90.0, delta=0.05)
        up = geo.look_angles(self.STATION, (self.STATION[0], self.STATION[1], 1620.0))
        self.assertAlmostEqual(up.elevation_deg, 90.0, places=6)
        self.assertAlmostEqual(up.range_m, 1000.0, places=3)

    def test_rocket_at_apogee_downrange(self):
        # 3 km up, 1 km south-west: high elevation, azimuth ~225.
        la = geo.look_angles(self.STATION, (self.STATION[0] - 0.00637, self.STATION[1] - 0.00780, 3620.0))
        self.assertAlmostEqual(la.azimuth_deg, 225.0, delta=1.0)
        self.assertAlmostEqual(la.elevation_deg, 71.6, delta=0.5)


class ClockTest(unittest.TestCase):
    def test_sources_rank(self):
        with tempfile.TemporaryDirectory() as d:
            flag = Path(d) / "synchronized"
            set_to = []
            clock = Clock(ntp_flag=flag, setter=set_to.append)
            self.assertFalse(clock.offer(time.time() + 0.5, "client"))    # close enough
            self.assertEqual(clock.current_source(), "client")
            self.assertTrue(clock.offer(time.time() + 100, "gps"))
            self.assertEqual(clock.current_source(), "gps")
            self.assertFalse(clock.offer(time.time() + 300, "client"))    # GPS beats a client
            self.assertEqual(len(set_to), 1)
            flag.touch()
            self.assertFalse(clock.offer(time.time() + 100, "gps"))       # internet time beats GPS
            self.assertEqual(clock.current_source(), "ntp")

    def test_implausible_time_ignored(self):
        set_to = []
        clock = Clock(ntp_flag=Path("/nonexistent/flag"), setter=set_to.append)
        self.assertFalse(clock.offer(calendar.timegm((2006, 3, 1, 0, 0, 0)), "gps"))   # week rollover
        self.assertEqual(set_to, [])

    def test_no_permission(self):
        def deny(_):
            raise PermissionError
        clock = Clock(ntp_flag=Path("/nonexistent/flag"), setter=deny)
        self.assertFalse(clock.offer(time.time() + 100, "gps"))
        self.assertEqual(clock.current_source(), "unsynced")


class Protocol(unittest.TestCase):
    def test_urls(self):
        self.assertEqual(P.station_url("spacenav-gs"), "ws://spacenav-gs:8765")
        self.assertEqual(P.station_url("192.168.4.1:9000"), "ws://192.168.4.1:9000")
        self.assertEqual(P.station_url("ws://x:1/"), "ws://x:1/")

    def test_jsonable_round_trip(self):
        info = dl.GetInfoResp(device_type=dl.DeviceType.MODEM, fw_version=2, link_major=1, link_minor=0,
                              radio_major=1, radio_minor=0, unique_id=bytes(range(8)),
                              capabilities=dl.Capability.RADIO, max_message=512)
        d = json.loads(json.dumps(P.info_to_dict(info)))
        self.assertEqual(P.info_from_dict(d), info)
        self.assertEqual(P.from_jsonable(dl.SetProfileReq, {"profile": 1, "extra": 5}), dl.SetProfileReq(profile=1))
        with self.assertRaises(KeyError):
            P.from_jsonable(dl.SetProfileReq, {})


@unittest.skipUnless(HAVE_WEBSOCKETS, "websockets not installed")
class StationEndToEnd(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from spacenav_ground.station.server import Station
        self.tmp = tempfile.TemporaryDirectory()
        host_side, self.device_side = MemoryTransport.pair()
        self.device = FakeDevice(self.device_side)
        self.vehicle = FakeVehicle(KEY)
        wire_vehicle(self.device, self.vehicle)
        handed_out = []

        async def opener(port):
            link = DeviceLink(host_side)
            await link.start()
            await link.handshake()
            return link

        def finder():
            if handed_out:
                return None
            handed_out.append(1)
            return "fake-modem"

        self.gps = NmeaGps()
        self.station = Station(recordings_dir=Path(self.tmp.name) / "rec", key=KEY,
                               seq_file=Path(self.tmp.name) / "seq", opener=opener, finder=finder,
                               gps=self.gps, command_networks=self.networks(),
                               tracker_kwargs={"finder": lambda: None})
        self.port = await self.station.start("127.0.0.1", 0)
        await self.until(lambda: self.station.link is not None)

    def networks(self):
        return ("127.0.0.0/8",)

    async def asyncTearDown(self):
        await self.station.stop()
        self.device.task.cancel()
        self.tmp.cleanup()

    async def until(self, cond, timeout=5.0):
        deadline = time.time() + timeout
        while not cond():
            if time.time() > deadline:
                self.fail("timed out waiting")
            await asyncio.sleep(0.01)

    async def client(self, **kw):
        from spacenav_ground.station.client import StationClient
        records, messages = [], []
        c = StationClient(f"127.0.0.1:{self.port}", on_record=records.append, on_message=messages.append, **kw)
        await c.connect()
        self.addAsyncCleanup(c.close)
        return c, records, messages

    async def test_records_history_commands(self):
        c, records, messages = await self.client()
        self.assertTrue(c.hello["modem"]["connected"])
        self.assertTrue(c.may_command and c.station_has_key)
        await asyncio.wait_for(c.history_done.wait(), 2)

        await self.device.emit_frame(self.vehicle.status_frame())
        await self.until(lambda: any(r["event"] == "rx_frame" for r in records))

        result = await c.command(1, ["locate", "on"])
        self.assertEqual(result["result_name"], "OK")
        self.assertEqual(result["attempts"], 1)
        self.assertEqual(self.vehicle.executed, [rl.Command.LOCATE_BUZZER])

        result = await c.command(1, ["arm"])                 # both steps, done by the station
        self.assertEqual(result["result_name"], "OK")
        self.assertTrue(self.vehicle.armed)

        resp = await c.device("set_profile", {"profile": 1})
        self.assertIsNone(resp)
        status = await c.device("get_status")
        self.assertEqual(status["device_time_us"], 5)

        # A client joining later gets everything so far as history.
        late, late_records, _ = await self.client()
        await asyncio.wait_for(late.history_done.wait(), 2)
        self.assertEqual([r["t"] for r in late_records], [r["t"] for r in records][:len(late_records)])
        self.assertGreaterEqual(len(late_records), 3)        # status + the ACKs

        # Everything is on disk, in the raw log format.
        files = list((Path(self.tmp.name) / "rec").glob("*-modem.jsonl"))
        self.assertEqual(len(files), 1)
        on_disk = [json.loads(line) for line in files[0].read_text().splitlines()]
        self.assertEqual(on_disk, list(self.station.history))

    async def test_restarts(self):
        c, _, _ = await self.client()
        self.assertIsNone(await c.device("reboot"))                 # the station adds the magic number
        self.assertEqual(self.device.reboots, 1)
        restarted = []
        self.station.on_restart = lambda: restarted.append(1)
        r = await c.request("station", action="restart")
        self.assertTrue(r["restarting"])
        await self.until(lambda: restarted == [1])

    async def test_bad_requests(self):
        from spacenav_ground.station.client import StationError
        c, _, _ = await self.client()
        with self.assertRaises(StationError) as cm:
            await c.command(1, ["launch", "now"])
        self.assertEqual(cm.exception.kind, P.E_BAD_REQUEST)
        with self.assertRaises(StationError) as cm:
            await c.command(1, ["ping"])                     # no STATUS heard yet
        self.assertEqual(cm.exception.kind, P.E_FAILED)
        with self.assertRaises(StationError) as cm:
            await c.device("enter_bootloader")
        self.assertEqual(cm.exception.kind, P.E_BAD_REQUEST)

    async def test_command_timeout_is_a_command_timeout(self):
        from spacenav_ground.core import CommandTimeout
        c, _, _ = await self.client()
        await self.device.emit_frame(self.vehicle.status_frame())
        await self.until(lambda: self.station.core.vehicles.get(1) is not None)
        self.vehicle.drop_acks = 100
        self.station.core.attempt_timeout_for = lambda vid: 0.05
        with self.assertRaises(CommandTimeout):
            await c.command(1, ["ping"])

    async def test_resume_and_modem_unplugged(self):
        c, records, messages = await self.client()
        await self.device.emit_frame(self.vehicle.status_frame())
        await self.until(lambda: len(records) == 1)
        last = c.last_record_time
        await c.close()
        await self.device.emit_frame(self.vehicle.status_frame())     # while the client is away
        await self.until(lambda: len(self.station.history) == 2)

        from spacenav_ground.station.client import StationClient
        again = []
        c2 = StationClient(f"127.0.0.1:{self.port}", on_record=again.append, on_message=messages.append)
        await c2.connect(since=last)
        self.addAsyncCleanup(c2.close)
        await asyncio.wait_for(c2.history_done.wait(), 2)
        self.assertEqual(len(again), 1)                      # only what it missed

        await self.device_side.close()                       # the modem goes away
        await self.until(lambda: any(m["type"] == P.MODEM and not m["connected"] for m in messages))
        self.assertIsNone(self.station.link)

    async def test_status_and_pointing(self):
        self.gps.feed_line(GGA)
        c, _, messages = await self.client()
        frame = downlink(1, rl.StatusMsg(session_nonce=1, lat=int(48.12 * 1e7), lon=int(11.52 * 1e7),
                                         gps_alt=100000, baro_alt=0, temperature=20, uplink_rssi=0,
                                         log_free_pct=50), seq=1)
        await self.device.emit_frame(frame)
        await self.until(lambda: 1 in self.station.vehicle_positions)
        st = self.station.status()
        self.assertTrue(st["gps"]["fix"])
        self.assertTrue(st["modem"]["connected"])
        self.assertIn("1", st["pointing"])
        self.assertGreater(st["pointing"]["1"]["elevation_deg"], 0)
        await self.until(lambda: any(m["type"] == P.STATUS for m in messages), timeout=3)


@unittest.skipUnless(HAVE_WEBSOCKETS, "websockets not installed")
class ThroughTheStation(StationEndToEnd):
    """The app's StationSession and the CLI's --station, against a real station."""

    class Sink:
        def __init__(self):
            self.telemetry_list, self.started_calls, self.notices, self.stats_list = [], [], [], []
            self.ended_reason = None
        def telemetry(self, t): self.telemetry_list.append(t)
        def link_event(self, *a): pass
        def started(self, *a): self.started_calls.append(a)
        def device_status(self, s): pass
        def stats(self, s): self.stats_list.append(s)
        def ended(self, r): self.ended_reason = r
        def notice(self, text): self.notices.append(text)

    async def test_records_history_commands(self):
        from spacenav_ground.app.sessions import StationSession
        await self.device.emit_frame(self.vehicle.status_frame())          # before the app connects
        await self.until(lambda: len(self.station.history) == 1)
        sink = self.Sink()
        with tempfile.TemporaryDirectory() as d:
            session = StationSession(f"127.0.0.1:{self.port}", sink, log_path=str(Path(d) / "copy.jsonl"))
            await session.start()
            self.assertEqual(sink.started_calls[0][0].device_type, dl.DeviceType.MODEM)
            self.assertTrue(session.may_command and session.station_has_key)
            await self.until(lambda: len(sink.telemetry_list) == 1)        # the history

            ack = await session.command(1, ["locate", "on"])
            self.assertEqual(ack.result, rl.AckResult.OK)
            self.assertIsNone(await session.request(dl.MSG_SET_PROFILE, dl.SetProfileReq(profile=1)))
            status = await session.request(dl.MSG_GET_STATUS)
            self.assertEqual(status.device_time_us, 5)
            with self.assertRaises(Exception):
                await session.request(dl.MSG_ENTER_BOOTLOADER, dl.EnterBootloaderReq(magic=0))

            # The connection drops; the station keeps receiving; the session
            # reconnects and gets only what it missed.
            seen = len(sink.telemetry_list)
            await session.client._ws.close()
            await self.device.emit_frame(self.vehicle.status_frame())
            await self.until(lambda: session.connection == "reconnecting")
            await self.until(lambda: session.connection == "connected", timeout=10)
            await self.until(lambda: len(sink.telemetry_list) == seen + 1)
            await asyncio.sleep(0.2)
            self.assertEqual(len(sink.telemetry_list), seen + 1)          # nothing twice
            self.assertTrue(any("reconnected" in n for n in sink.notices))
            self.assertEqual(sum(t.duplicate for t in sink.telemetry_list), 0)
            await self.until(lambda: sink.stats_list and "station" in sink.stats_list[-1])
            await session.stop()
            self.assertEqual(sink.ended_reason, "disconnected")
            copy = [json.loads(line) for line in (Path(d) / "copy.jsonl").read_text().splitlines()]
            self.assertEqual([r["t"] for r in copy], [r["t"] for r in self.station.history])

    async def test_cli_command_and_info(self):
        import argparse
        import contextlib
        import io
        from spacenav_ground import cli
        await self.device.emit_frame(self.vehicle.status_frame())
        await self.until(lambda: len(self.station.history) == 1)
        out = io.StringIO()
        args = argparse.Namespace(station=f"127.0.0.1:{self.port}", vehicle=1, wait=5.0, cmd="locate", args=["on"])
        with contextlib.redirect_stdout(out):
            self.assertEqual(await cli.cmd_command_station(args), 0)
            self.assertEqual(await cli.cmd_info_station(argparse.Namespace(station=args.station)), 0)
        text = out.getvalue()
        self.assertIn("locate: OK", text)
        self.assertIn("modem on fake-modem, may command", text)
        self.assertEqual(self.vehicle.executed, [rl.Command.LOCATE_BUZZER])

    test_bad_requests = test_command_timeout_is_a_command_timeout = test_resume_and_modem_unplugged = None
    test_status_and_pointing = test_restarts = None


@unittest.skipUnless(HAVE_WEBSOCKETS, "websockets not installed")
class WatchOnly(StationEndToEnd):
    """A client outside the command networks can watch but not command."""

    def networks(self):
        return ("10.0.0.0/8",)

    async def test_records_history_commands(self):
        from spacenav_ground.station.client import StationError
        c, records, _ = await self.client()
        self.assertFalse(c.may_command)
        await self.device.emit_frame(self.vehicle.status_frame())
        await self.until(lambda: len(records) == 1)
        for call in (c.command(1, ["ping"]), c.device("set_profile", {"profile": 1}), c.set_time()):
            with self.assertRaises(StationError) as cm:
                await call
            self.assertEqual(cm.exception.kind, P.E_NOT_ALLOWED)
        self.assertEqual((await c.device("get_status"))["device_time_us"], 5)     # reading is fine
        self.assertEqual(self.vehicle.executed, [])

    test_bad_requests = test_command_timeout_is_a_command_timeout = test_resume_and_modem_unplugged = None
    test_status_and_pointing = test_restarts = None


if __name__ == "__main__":
    unittest.main()
