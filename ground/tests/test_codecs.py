"""Generated codecs against the golden vectors, COBS, radio frames and
command authentication. The same vectors are checked by the C codecs in
tests/host, so both sides provably agree byte for byte."""

import json
import random
import struct
import unittest
import zlib
from pathlib import Path

from spacenav_ground import auth, cobs, radio_frame
from spacenav_ground.proto import DecodeError, EncodeError, device_link_msgs, log_msgs, radio_msgs as rl

VECTORS = Path(__file__).resolve().parents[2] / "tests" / "vectors"


class GoldenVectors(unittest.TestCase):
    def _run(self, name, module):
        data = json.loads((VECTORS / f"{name}.json").read_text())
        self.assertTrue(data["vectors"])
        for v in data["vectors"]:
            with self.subTest(shape=v["shape"], variant=v["variant"]):
                cls = getattr(module, v["class"])
                fields = {k: (bytes.fromhex(val) if k in v["bytes_fields"] else val)
                          for k, val in v["fields"].items()}
                obj = cls(**fields)
                raw = bytes.fromhex(v["hex"])
                self.assertEqual(obj.encode(), raw)
                self.assertEqual(cls.decode(raw), obj)
                self.assertEqual(cls.decode(raw + b"\x5a"), obj)   # newer minor version: extra tail
                with self.assertRaises(DecodeError):
                    cls.decode(raw[:-1])

    def test_radio(self):
        self._run("radio", rl)

    def test_device_link(self):
        self._run("device_link", device_link_msgs)

    def test_log(self):
        self._run("log", log_msgs)

    def test_older_minor_payload(self):
        # A 1.1 sender's STATUS stops before the 1.2 pad fields: they decode as unknown.
        full = rl.StatusMsg(baro_alt=1234, pad_pressure=84200, pad_gps_alt=156000).encode()
        old = rl.StatusMsg.decode(full[:rl.StatusMsg.MIN_SIZE])
        self.assertEqual((old.baro_alt, old.pad_pressure, old.pad_gps_alt), (1234, 0, -2**31))
        self.assertEqual(rl.StatusMsg.decode(full).pad_gps_alt, 156000)
        with self.assertRaises(DecodeError):      # half of the new group: truncated
            rl.StatusMsg.decode(full[:rl.StatusMsg.MIN_SIZE + 2])

    def test_out_of_range_rejected(self):
        with self.assertRaises(EncodeError):
            rl.EventMsg(event=256).encode()
        with self.assertRaises(EncodeError):
            rl.IdMsg(callsign="ELEVENCHARS").encode()
        with self.assertRaises(EncodeError):
            rl.AckMsg(data=b"123456789").encode()


class Cobs(unittest.TestCase):
    CASES = [
        (b"\x00", b"\x01\x01"),
        (b"\x00\x00", b"\x01\x01\x01"),
        (b"\x00\x11\x00", b"\x01\x02\x11\x01"),
        (b"\x11\x22\x00\x33", b"\x03\x11\x22\x02\x33"),
        (b"\x11\x22\x33\x44", b"\x05\x11\x22\x33\x44"),
        (b"\x11\x00\x00\x00", b"\x02\x11\x01\x01\x01"),
        (b"", b"\x01"),
        (bytes(range(1, 255)), b"\xff" + bytes(range(1, 255))),
        (bytes(range(0, 255)), b"\x01\xff" + bytes(range(1, 255))),
        (bytes(range(1, 256)), b"\xff" + bytes(range(1, 255)) + b"\x02\xff"),
    ]

    def test_known(self):
        for raw, enc in self.CASES:
            self.assertEqual(cobs.encode(raw), enc)
            self.assertEqual(cobs.decode(enc), raw)

    def test_random_round_trip(self):
        rng = random.Random(1234)
        for _ in range(2000):
            n = rng.randrange(0, 600)
            data = bytes(0 if rng.random() < 0.25 else rng.randrange(1, 256) for _ in range(n))
            enc = cobs.encode(data)
            self.assertNotIn(0, enc)
            self.assertLessEqual(len(enc), n + n // 254 + 1)
            self.assertEqual(cobs.decode(enc), data)

    def test_malformed(self):
        for bad in (b"\x03\x11", b"\x03\x00\x11", b"\x00"):
            with self.assertRaises(cobs.CobsError):
                cobs.decode(bad)


class RadioFrame(unittest.TestCase):
    def header(self, **kw):
        base = dict(version=1, type=rl.MSG_EVENT, vehicle_id=7,
                    flags=radio_frame.make_flags(radio_frame.DIR_DOWN, rl.Profile.BEACON, 2, rl.Profile.FLIGHT),
                    seq=0xBEEF, boot=3, time_ms=123456, state=rl.FlightState.DESCENT)
        base.update(kw)
        return rl.FrameHeader(**base)

    def test_round_trip(self):
        ev = rl.EventMsg(event=rl.Event.APOGEE, event_count=5, event_time_ms=99, value=-1234)
        raw = radio_frame.build(self.header(), ev.encode())
        self.assertEqual(len(raw), radio_frame.OVERHEAD + rl.EventMsg.MIN_SIZE)
        self.assertEqual(struct.unpack("<I", raw[-4:])[0], zlib.crc32(raw[:-4]))
        f = radio_frame.parse(raw)
        self.assertEqual(f.header, self.header())
        self.assertEqual(f.message(), ev)
        self.assertEqual(radio_frame.flags_profile(f.header.flags), rl.Profile.BEACON)
        self.assertEqual(radio_frame.flags_countdown(f.header.flags), 2)
        self.assertEqual(radio_frame.flags_target(f.header.flags), rl.Profile.FLIGHT)

    def test_every_bit_flip_detected(self):
        raw = bytearray(radio_frame.build(self.header(), rl.EventMsg().encode()))
        for i in range(len(raw)):
            for bit in range(8):
                raw[i] ^= 1 << bit
                with self.assertRaises(radio_frame.FrameError):
                    radio_frame.parse(bytes(raw))
                raw[i] ^= 1 << bit
        radio_frame.parse(bytes(raw))

    def test_rejections(self):
        raw = radio_frame.build(self.header(), rl.EventMsg().encode())
        for bad, reason in ((raw[:15], "too_short"), (b"\x02" + raw[1:], "bad_version"),
                            (raw[:-1] + bytes([raw[-1] ^ 1]), "bad_crc")):
            with self.assertRaises(radio_frame.FrameError) as cm:
                radio_frame.parse(bad)
            self.assertEqual(cm.exception.reason, reason)
        with self.assertRaises(ValueError):
            radio_frame.build(self.header(), bytes(radio_frame.MAX_PAYLOAD + 1))

    def test_unknown_type_is_none(self):
        f = radio_frame.parse(radio_frame.build(self.header(type=0x3E), b"\x01\x02"))
        self.assertIsNone(f.message())


class Auth(unittest.TestCase):
    KEY = bytes(range(32))

    def test_cross_language_vector(self):
        # tests/host/test_proto.c checks exactly the same value.
        self.assertEqual(auth.compute_mac(self.KEY, 0x12345678, bytes(range(18))).hex(), "39b5cea4bef29f72")

    def test_command_frame_layout(self):
        args = rl.ArgsArmConfirm(token=0xDEADBEEF).encode()
        raw = auth.build_command_frame(self.KEY, 0xCAFEF00D, 9, 0x4242, rl.Command.ARM_CONFIRM, args, profile=1)
        f = radio_frame.parse(raw)
        self.assertEqual((f.header.type, f.header.vehicle_id, f.header.seq), (rl.MSG_COMMAND, 9, 0x4242))
        self.assertEqual(f.direction, radio_frame.DIR_UP)
        self.assertEqual(radio_frame.flags_profile(f.header.flags), 1)
        cmd = f.message()
        self.assertEqual((cmd.command, cmd.args), (rl.Command.ARM_CONFIRM, args))
        # The MAC is the last thing before the CRC and covers everything ahead of it.
        self.assertEqual(len(f.payload), 2 + len(args) + auth.MAC_LEN)
        covered = raw[:radio_frame.HEADER_SIZE + len(f.payload) - auth.MAC_LEN]
        self.assertEqual(cmd.mac, auth.compute_mac(self.KEY, 0xCAFEF00D, covered))
        self.assertNotEqual(cmd.mac, auth.compute_mac(self.KEY, 0xCAFEF00E, covered))

    def test_load_key(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "k"
            p.write_text(self.KEY.hex()[:32] + "\n " + self.KEY.hex()[32:] + "\n")
            self.assertEqual(auth.load_key(p), self.KEY)
            p.write_text("abcd")
            with self.assertRaises(ValueError):
                auth.load_key(p)


if __name__ == "__main__":
    unittest.main()
