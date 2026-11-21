"""The command parser shared by `spacenav command` and the monitor prompt."""

import unittest

from spacenav_ground.cli import parse_command
from spacenav_ground.proto import radio_msgs as rl


class ParseCommand(unittest.TestCase):
    def test_simple(self):
        self.assertEqual(parse_command(["ping"]), (rl.Command.PING, b""))
        self.assertEqual(parse_command(["STATUS"]), (rl.Command.REQUEST_STATUS, b""))
        self.assertEqual(parse_command(["reboot"]), (rl.Command.REBOOT, b""))
        self.assertEqual(parse_command(["arm"]), "arm")

    def test_with_arguments(self):
        self.assertEqual(parse_command(["locate", "on"]),
                         (rl.Command.LOCATE_BUZZER, rl.ArgsOnOff(on=1).encode()))
        self.assertEqual(parse_command(["camera", "on"]),
                         (rl.Command.CAMERA, rl.ArgsOnOff(on=1).encode()))
        self.assertEqual(parse_command(["CAMERA", "off"]),
                         (rl.Command.CAMERA, rl.ArgsOnOff(on=0).encode()))
        self.assertEqual(parse_command(["radio", "beacon", "14"]),
                         (rl.Command.SET_RADIO, rl.ArgsSetRadio(profile=rl.Profile.BEACON, tx_power_dbm=14).encode()))
        self.assertEqual(parse_command(["reset", "gnss"]),
                         (rl.Command.RESET_SENSOR, rl.ArgsResetSensor(sensor=rl.Sensor.GNSS).encode()))
        self.assertEqual(parse_command(["locate on"]), parse_command(["locate", "on"]))
        self.assertEqual(parse_command(["beacon", "10"]),
                         (rl.Command.SET_BEACON_INTERVAL, rl.ArgsSetBeaconInterval(seconds=10).encode()))

    def test_rejects_bad_input(self):
        for words in ([], ["fly"], ["locate"], ["locate", "maybe"], ["radio", "warp", "10"],
                      ["reset", "gyro"], ["beacon", "soon"]):
            with self.subTest(words=words):
                with self.assertRaises(ValueError):
                    parse_command(words)


if __name__ == "__main__":
    unittest.main()
