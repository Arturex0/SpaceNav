"""The station's antenna tracker support: pointing into the mount's angles,
settings, and the station driving a simulated motion controller."""

import asyncio
import json
import tempfile
import time
import unittest
from pathlib import Path

from spacenav_ground.device_link import Deframer, DeviceLink, MemoryTransport, encode_frame
from spacenav_ground.proto import device_link_msgs as dl
from spacenav_ground.station.tracker import StationSettings, mount_angles, wrap180

try:
    import websockets  # noqa: F401
    HAVE_WEBSOCKETS = True
except ImportError:
    HAVE_WEBSOCKETS = False


class Pointing(unittest.TestCase):
    def test_wrap(self):
        self.assertEqual(wrap180(190), -170)
        self.assertEqual(wrap180(-190), 170)
        self.assertEqual(wrap180(180), -180)

    def test_shortest_way_round(self):
        # At mount azimuth 350, a target at true 10 is 20 degrees on - not 340 back.
        az, tilt, flipped = mount_angles(10, 30, 0, 350, False, allow_flip=False)
        self.assertAlmostEqual(az, 370)
        self.assertAlmostEqual(tilt, 60)                    # 30 above the horizon = 60 from straight up
        self.assertFalse(flipped)
        # Unlimited azimuth: many turns in, it stays near the current reading.
        az, _, _ = mount_angles(10, 30, 0, 3*360 + 5, False, allow_flip=False)
        self.assertAlmostEqual(az, 3*360 + 10)

    def test_north_calibration(self):
        # The mount's front faces true 90 when its azimuth reads 0.
        az, _, _ = mount_angles(90, 45, 90, 0, False, allow_flip=False)
        self.assertAlmostEqual(az, 0)

    def test_flip_through_zenith(self):
        # A rocket passing almost overhead: from az 0 / el 85 to az 180 / el 85.
        # Normally that's a 180-degree azimuth swing; leaning over the top it's none.
        az1, t1, f1 = mount_angles(0, 85, 0, 0, False, allow_flip=True)
        self.assertEqual((round(az1), round(t1), f1), (0, 5, False))
        az2, t2, f2 = mount_angles(180, 85, 0, az1, f1, allow_flip=True)
        self.assertTrue(f2)
        self.assertAlmostEqual(az2, 0)
        self.assertAlmostEqual(t2, -5)
        # Hysteresis: a small move doesn't flip back and forth.
        az3, t3, f3 = mount_angles(175, 85, 0, az2, f2, allow_flip=True)
        self.assertTrue(f3)

    def test_below_horizon_is_clamped(self):
        _, tilt, _ = mount_angles(0, -10, 0, 0, False, allow_flip=False)
        self.assertEqual(tilt, 90)


class Settings(unittest.TestCase):
    def test_update_and_persist(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "settings.json"
            s = StationSettings.load(path)              # missing file: defaults
            self.assertEqual(s.follow_vehicle, 0)
            s.update({"follow_vehicle": 3, "manual_position": True, "station_lat": "34.5"})
            s.save(path)
            again = StationSettings.load(path)
            self.assertEqual((again.follow_vehicle, again.manual_position, again.station_lat), (3, True, 34.5))
            for bad in ({"nope": 1}, {"follow_rate_hz": 0}, {"station_lat": 95}, {"tracker_north_deg": "nan"}):
                with self.assertRaises(ValueError):
                    StationSettings().update(bad)


class FakeTracker:
    """Answers the tracker device link messages like firmware/tracker."""

    def __init__(self, transport: MemoryTransport) -> None:
        self.t = transport
        self.deframer = Deframer()
        self.targets: list[dl.TrackerTargetReq] = []
        self.config = dl.TrackerConfig(az_motor_steps=200, az_microsteps=16, az_gear_num=120, az_gear_den=19,
                                       el_motor_steps=200, el_microsteps=16, el_gear_num=168, el_gear_den=19,
                                       az_max_speed=30000, el_max_speed=20000, az_run_ma=1000, el_run_ma=1000)
        self.status = dl.TrackerStatus(state=dl.TrackerState.IDLE,
                                       flags=dl.TrackerFlags.EL_HOMED | dl.TrackerFlags.ENABLED)
        self.saved = False
        self.homed_calls = 0
        self.task = asyncio.create_task(self._run())
        self.seq = 0

    async def _run(self):
        while True:
            data = await self.t.read()
            if not data:
                return
            for header, payload in self.deframer.feed(data):
                await self._handle(header, payload)

    async def _respond(self, header, payload=b""):
        await self.t.write(encode_frame(dl.Header(type=header.type, flags=dl.HeaderFlags.RESPONSE, seq=header.seq),
                                        payload))

    async def _handle(self, header, payload):
        T = header.type
        if T == dl.MSG_GET_INFO:
            await self._respond(header, dl.GetInfoResp(device_type=dl.DeviceType.TRACKER, fw_version=2, link_major=1,
                                                       link_minor=1, radio_major=1, radio_minor=0,
                                                       unique_id=bytes(8), capabilities=dl.Capability.TRACKER,
                                                       max_message=512).encode())
        elif T == dl.MSG_PING:
            req = dl.PingReq.decode(payload)
            await self._respond(header, dl.PingResp(host_time=req.host_time, device_time_us=1).encode())
        elif T == dl.MSG_TRACKER_GET_CONFIG:
            await self._respond(header, self.config.encode())
        elif T == dl.MSG_TRACKER_SET_CONFIG:
            self.config = dl.TrackerConfig.decode(payload)
            await self._respond(header)
        elif T == dl.MSG_TRACKER_SAVE_CONFIG:
            self.saved = True
            await self._respond(header)
        elif T == dl.MSG_TRACKER_GET_STATUS:
            await self._respond(header, self.status.encode())
        elif T == dl.MSG_TRACKER_TARGET:
            req = dl.TrackerTargetReq.decode(payload)
            self.targets.append(req)
            self.status.az_target, self.status.el_target = req.az, req.el
            await self._respond(header)
        elif T == dl.MSG_TRACKER_HOME:
            self.homed_calls += 1
            await self._respond(header)
        elif T == dl.MSG_REBOOT:
            self.reboots = getattr(self, "reboots", 0) + 1
            await self._respond(header)
        elif T in (dl.MSG_TRACKER_STOP, dl.MSG_TRACKER_ENABLE, dl.MSG_TRACKER_SET_POSITION):
            await self._respond(header)
        else:
            await self.t.write(encode_frame(dl.Header(type=T, flags=dl.HeaderFlags.RESPONSE | dl.HeaderFlags.ERROR,
                                                      seq=header.seq), dl.ErrorPayload(code=dl.Error.UNKNOWN_TYPE).encode()))

    async def emit_status(self):
        self.seq += 1
        await self.t.write(encode_frame(dl.Header(type=dl.MSG_TRACKER_STATUS, flags=0, seq=self.seq),
                                        self.status.encode()))


@unittest.skipUnless(HAVE_WEBSOCKETS, "websockets not installed")
class StationWithTracker(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from spacenav_ground.station.client import StationClient
        from spacenav_ground.station.gps import NmeaGps
        from spacenav_ground.station.server import Station
        self.tmp = tempfile.TemporaryDirectory()
        host, dev = MemoryTransport.pair()
        self.fake = FakeTracker(dev)
        given = []

        async def opener(port):
            link = DeviceLink(host)
            await link.start()
            await link.handshake()
            return link

        def finder():
            if given:
                return None
            given.append(1)
            return "fake-tracker"

        self.station = Station(recordings_dir=Path(self.tmp.name) / "rec", gps=NmeaGps(),
                               command_networks=("127.0.0.0/8",), finder=lambda: None,
                               tracker_kwargs={"opener": opener, "finder": finder})
        self.port = await self.station.start("127.0.0.1", 0)
        await self.until(lambda: self.station.tracker.link is not None)
        self.messages = []
        self.client = StationClient(f"127.0.0.1:{self.port}", on_message=self.messages.append)
        await self.client.connect()

    async def asyncTearDown(self):
        await self.client.close()
        await self.station.stop()
        self.fake.task.cancel()
        self.tmp.cleanup()

    async def until(self, cond, timeout=5.0):
        deadline = time.time() + timeout
        while not cond():
            if time.time() > deadline:
                self.fail("timed out waiting")
            await asyncio.sleep(0.01)

    async def test_manual_control_and_config(self):
        self.assertTrue(self.client.hello["tracker"]["connected"])
        await self.client.request("tracker", action="home")
        self.assertEqual(self.fake.homed_calls, 1)
        await self.client.request("tracker", action="jog", axis="az", deg=10)
        t = self.fake.targets[-1]
        self.assertEqual((t.axes, t.az), (dl.TrackerAxes.AZ | dl.TrackerAxes.RELATIVE, 10000))
        await self.client.request("tracker", action="goto", el=-45.5)
        self.assertEqual((self.fake.targets[-1].axes, self.fake.targets[-1].el), (dl.TrackerAxes.EL, -45500))

        result = await self.client.request("tracker", action="set_config", fields={"az_max_speed": 15000})
        self.assertEqual(result["config"]["az_max_speed"], 15000)
        self.assertEqual(self.fake.config.az_max_speed, 15000)
        await self.client.request("tracker", action="save_config")
        self.assertTrue(self.fake.saved)
        await self.client.request("tracker", action="reboot")
        self.assertEqual(self.fake.reboots, 1)
        from spacenav_ground.station.client import StationError
        with self.assertRaises(StationError):
            await self.client.request("tracker", action="set_config", fields={"no_such": 1})

        # Live status reaches clients.
        self.fake.status.az = 12345
        await self.fake.emit_status()
        await self.until(lambda: any(m["type"] == "tracker_status" and m["status"] and m["status"]["az"] == 12345
                                     for m in self.messages))

    async def test_follow_a_vehicle(self):
        st = self.station
        await self.client.request("settings", values={"manual_position": True, "station_lat": 35.0,
                                                      "station_lon": -117.0, "station_alt_m": 600.0,
                                                      "follow_lead_s": 0.0, "follow_rate_hz": 20})
        now = time.time()
        # A vehicle 1 km north, climbing: two positions half a second apart.
        st.position_history[1] = __import__("collections").deque(
            [(35.009, -117.0, 600.0, now - 0.5), (35.009, -117.0, 700.0, now)], maxlen=4)
        await self.client.request("tracker", action="follow", vehicle=1)
        await self.until(lambda: len(self.fake.targets) >= 3)
        t = self.fake.targets[-1]
        self.assertEqual(t.axes, dl.TrackerAxes.AZ | dl.TrackerAxes.EL)
        self.assertAlmostEqual(t.az / 1000, 0.0, delta=0.5)          # north
        self.assertGreater(t.el, 70000)                              # low above the horizon = tilted far
        self.assertEqual(st.tracker.follow_note, "following")
        # A manual command takes over from following.
        await self.client.request("tracker", action="stop")
        self.assertEqual(st.settings.follow_vehicle, 0)
        saved = json.loads(st.settings_path.read_text())
        self.assertEqual(saved["follow_vehicle"], 0)

    async def test_watch_only_clients_cannot_move_it(self):
        from spacenav_ground.station.client import StationClient, StationError
        self.station.command_networks = []            # rights are decided when a client connects
        await self.client.close()
        self.client = StationClient(f"127.0.0.1:{self.port}", on_message=self.messages.append)
        await self.client.connect()
        self.assertFalse(self.client.may_command)
        r = await self.client.request("tracker", action="get_config")       # reading is fine
        self.assertIn("config", r)
        with self.assertRaises(StationError) as cm:
            await self.client.request("tracker", action="home")
        self.assertEqual(cm.exception.kind, "not_allowed")
        with self.assertRaises(StationError):
            await self.client.request("settings", values={"follow_vehicle": 1})


if __name__ == "__main__":
    unittest.main()
