"""DeviceLink against a fake device, and StationCore end to end against a
fake vehicle: link statistics, rejection reasons, event de-duplication,
authenticated commands with retries, two-step arming, raw log replay."""

import asyncio
import tempfile
import unittest
from pathlib import Path

from spacenav_ground import radio_frame, rawlog
from spacenav_ground.core import CommandError, CommandTimeout, StationCore
from spacenav_ground.device_link import DeviceLink, DeviceLinkError, MemoryTransport, VersionMismatch
from spacenav_ground.proto import device_link_msgs as dl
from spacenav_ground.proto import radio_msgs as rl

from fakes import FakeDevice, FakeVehicle, downlink, wire_vehicle

KEY = bytes(range(32))


async def settle():
    for _ in range(20):
        await asyncio.sleep(0)


class LinkTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        host_end, dev_end = MemoryTransport.pair()
        self.device = FakeDevice(dev_end)
        self.link = DeviceLink(host_end, request_timeout=0.3)
        await self.link.start()

    async def asyncTearDown(self):
        await self.link.close()
        self.device.task.cancel()

    async def test_handshake_and_ping(self):
        info = await self.link.handshake()
        self.assertEqual(info.device_type, dl.DeviceType.MODEM)
        self.assertIsNotNone(self.link.clock_offset_s)
        resp = await self.link.request(dl.MSG_PING, dl.PingReq(host_time=42))
        self.assertEqual((resp.host_time, resp.device_time_us), (42, 123456))

    async def test_error_response(self):
        with self.assertRaises(DeviceLinkError) as cm:
            await self.link.request(dl.MSG_SET_PROFILE, dl.SetProfileReq(profile=7))
        self.assertEqual(cm.exception.code, dl.Error.BAD_PARAM)
        with self.assertRaises(DeviceLinkError) as cm:
            await self.link.request(dl.MSG_OPEN_RX_WINDOW, dl.OpenRxWindowReq(ms=10))
        self.assertEqual(cm.exception.code, dl.Error.UNKNOWN_TYPE)

    async def test_timeout(self):
        self.device.silent = True
        with self.assertRaises(asyncio.TimeoutError):
            await self.link.request(dl.MSG_PING, dl.PingReq())
        self.assertEqual(self.link.stats.timeouts, 1)

    async def test_events_and_gaps(self):
        got = []
        self.link.on_event(lambda t, e, h: got.append((t, e)))
        await self.device.emit(dl.MSG_RADIO_EVENT, dl.RadioEventEvt(kind=1, value=1, cause=0))
        await self.device.emit(dl.MSG_RADIO_EVENT, dl.RadioEventEvt(kind=2), skip_seq=3)
        await settle()
        self.assertEqual([e.kind for _, e in got], [1, 2])
        self.assertEqual(self.link.stats.events_lost, 3)

    async def test_garbage_is_skipped(self):
        await self.device.t.write(b"\x55\x66\x77\x00\x00\x12\x00")
        resp = await self.link.request(dl.MSG_PING, dl.PingReq(host_time=7))
        self.assertEqual(resp.host_time, 7)
        d = self.link.stats.deframer
        self.assertGreaterEqual(d.bad_cobs + d.too_short + d.bad_crc, 1)


class VersionTests(unittest.IsolatedAsyncioTestCase):
    async def test_major_mismatch_refused(self):
        host_end, dev_end = MemoryTransport.pair()
        device = FakeDevice(dev_end, link_major=dl.PROTO_MAJOR + 1)
        link = DeviceLink(host_end, request_timeout=0.3)
        await link.start()
        with self.assertRaises(VersionMismatch):
            await link.handshake()
        await link.close()
        device.task.cancel()


class CoreTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        host_end, dev_end = MemoryTransport.pair()
        self.device = FakeDevice(dev_end)
        self.link = DeviceLink(host_end, request_timeout=0.3)
        await self.link.start()
        self.tmp = tempfile.TemporaryDirectory()
        self.core = StationCore(self.link, key=KEY, uplink_seq_file=Path(self.tmp.name) / "seq")
        self.received = []
        self.core.subscribe(self.received.append)
        self.vehicle = FakeVehicle(KEY)
        wire_vehicle(self.device, self.vehicle)

    async def asyncTearDown(self):
        await self.link.close()
        self.device.task.cancel()
        self.tmp.cleanup()

    async def send_status(self, seq, boot=1, vehicle_id=1):
        msg = rl.StatusMsg(session_nonce=self.vehicle.nonce, lat=-2**31, lon=-2**31, gps_alt=-2**31,
                           baro_alt=-2**31, temperature=-128, uplink_rssi=-2**15, log_free_pct=255)
        await self.device.emit_frame(downlink(vehicle_id, msg, seq=seq, boot=boot))

    async def test_loss_duplicates_reboots(self):
        for s in (1, 2, 5):
            await self.send_status(s)
        await self.send_status(5)                 # heard twice
        await self.send_status(65535)             # older frame arriving late: not a gap
        await self.send_status(1, boot=2)         # reboot: sequence restarts
        await self.send_status(2, boot=2)
        await settle()
        st = self.core.vehicles[1].stats
        self.assertEqual(st.lost, 2)
        self.assertEqual(st.duplicates, 1)
        self.assertEqual(st.reboots, 1)
        self.assertEqual(st.received, 6)
        self.assertAlmostEqual(st.last_margin_db, 20 / 4 - (-12.5))
        self.assertEqual(sum(1 for t in self.received if t.duplicate), 1)

    async def test_wraparound(self):
        await self.send_status(65534)
        await self.send_status(65535)
        await self.send_status(0)
        await settle()
        self.assertEqual(self.core.vehicles[1].stats.lost, 0)

    async def test_rejections(self):
        good = downlink(1, rl.BeaconMsg(), seq=1)
        await self.device.emit_frame(good[:-1] + bytes([good[-1] ^ 0xFF]))
        await self.device.emit_frame(good, lora_ok=False)
        up = radio_frame.build(rl.FrameHeader(version=1, type=rl.MSG_GROUND_ID, vehicle_id=1,
                                              flags=radio_frame.make_flags(radio_frame.DIR_UP, 0),
                                              seq=1, boot=0, time_ms=0, state=0), rl.GroundIdMsg().encode())
        await self.device.emit_frame(up)
        await self.device.emit_frame(b"short")                 # under 16 bytes
        await self.device.emit_frame(b"not a frame at all")    # long enough, first byte isn't a version
        await settle()
        self.assertEqual(self.core.rejected,
                         {"bad_crc": 1, "lora_crc": 1, "uplink": 1, "too_short": 1, "bad_version": 1})
        self.assertEqual(self.received, [])

    async def test_event_copies_deduplicated(self):
        for seq in (1, 2, 3):
            await self.device.emit_frame(downlink(1, rl.EventMsg(event=rl.Event.APOGEE, event_count=9), seq=seq))
        await settle()
        self.assertEqual([t.repeat_event for t in self.received], [False, True, True])

    async def test_command_needs_status_first(self):
        with self.assertRaises(CommandError):
            await self.core.send_command(1, rl.Command.PING)

    async def test_ping(self):
        await self.send_status(1)
        await settle()
        ack = await self.core.send_command(1, rl.Command.PING, attempt_timeout=0.5)
        self.assertEqual(ack.result, rl.AckResult.OK)
        self.assertEqual(self.vehicle.executed, [rl.Command.PING])
        tx = self.device.transmits[0]
        self.assertEqual((tx.timing, tx.vehicle_id), (dl.TxTiming.NEXT_TALK_WINDOW, 1))

    async def test_lost_ack_retried_without_double_execution(self):
        await self.send_status(1)
        await settle()
        self.vehicle.drop_acks = 1
        ack = await self.core.send_command(1, rl.Command.LOCATE_BUZZER, rl.ArgsOnOff(on=1).encode(),
                                           attempt_timeout=0.2)
        self.assertEqual(ack.result, rl.AckResult.OK)
        self.assertEqual(len(self.device.transmits), 2)
        self.assertEqual(self.device.transmits[0].frame, self.device.transmits[1].frame)  # identical retry
        self.assertEqual(self.vehicle.executed, [rl.Command.LOCATE_BUZZER])               # ran once

    async def test_two_step_arm(self):
        await self.send_status(1)
        await settle()
        ack = await self.core.arm(1, attempt_timeout=0.5)
        self.assertEqual(ack.result, rl.AckResult.OK)
        self.assertTrue(self.vehicle.armed)
        self.assertEqual(self.vehicle.executed, [rl.Command.ARM_REQUEST, rl.Command.ARM_CONFIRM])

    async def test_wrong_key(self):
        self.core.key = bytes(32)
        await self.send_status(1)
        await settle()
        ack = await self.core.send_command(1, rl.Command.PING, attempt_timeout=0.5)
        self.assertEqual(ack.result, rl.AckResult.AUTH_FAILED)
        self.assertEqual(self.vehicle.executed, [])

    async def test_no_answer_times_out(self):
        await self.send_status(1)
        await settle()
        self.vehicle.drop_acks = 99
        with self.assertRaises(CommandTimeout):
            await self.core.send_command(1, rl.Command.PING, attempts=2, attempt_timeout=0.1)
        self.assertEqual(len(self.device.transmits), 2)

    async def test_uplink_seq_persists(self):
        await self.send_status(1)
        await settle()
        await self.core.send_command(1, rl.Command.PING, attempt_timeout=0.5)
        first = self.vehicle.last_seq
        restarted = StationCore(self.link, key=KEY, uplink_seq_file=Path(self.tmp.name) / "seq")
        restarted.vehicles = self.core.vehicles
        self.core._acks = restarted._acks  # one core receiving for both (shared link)
        self.link._handlers.clear()
        self.link.on_event(restarted._on_link_event)
        await restarted.send_command(1, rl.Command.PING, attempt_timeout=0.5)
        self.assertEqual(self.vehicle.last_seq, (first + 1) & 0xFFFF)  # accepted as newer

    async def test_attempt_timeout_follows_frame_rate(self):
        self.assertAlmostEqual(self.core.attempt_timeout_for(1), 2.3)   # nothing heard: 1 s default
        vs = self.core.vehicle(1)
        vs.frame_interval_s = 5.0                                      # recovery beacons
        self.assertAlmostEqual(self.core.attempt_timeout_for(1), 8.3)
        vs.frame_interval_s = 0.25                                     # fast flight frames
        self.assertAlmostEqual(self.core.attempt_timeout_for(1), 1.5)

    async def test_frame_interval_learned(self):
        core = StationCore()
        for i, t in enumerate((100.0, 101.0, 102.0, 103.0)):
            ev = dl.RxFrameEvt(rx_time_us=0, profile=0, rssi_dbm=-50, snr_q4=0, freq_error_hz=0,
                               status=dl.RxStatus.LORA_CRC_OK, frame=downlink(1, rl.StatusMsg(
                                   lat=-2**31, lon=-2**31, gps_alt=-2**31, baro_alt=-2**31,
                                   temperature=-128, uplink_rssi=-2**15), seq=i + 1))
            core.handle_rx_frame(ev, t)
        self.assertAlmostEqual(core.vehicles[1].frame_interval_s, 1.0)

    async def test_raw_log_replay(self):
        log_path = Path(self.tmp.name) / "session.jsonl"
        self.core.raw_log = rawlog.RawLogWriter(log_path)
        for s in (1, 2, 4):
            await self.send_status(s)
        await self.device.emit_frame(downlink(1, rl.EventMsg(event=rl.Event.LANDED, event_count=1), seq=5))
        await settle()
        self.core.raw_log.close()

        fresh = StationCore()
        self.assertEqual(rawlog.replay(log_path, fresh), 4)
        a, b = self.core.vehicles[1].stats, fresh.vehicles[1].stats
        self.assertEqual((a.received, a.lost), (b.received, b.lost))
        self.assertEqual(fresh.vehicles[1].nonce, self.vehicle.nonce)


if __name__ == "__main__":
    unittest.main()
