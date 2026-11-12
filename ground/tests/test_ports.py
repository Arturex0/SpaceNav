"""Port classification - Linux (interface names) and macOS (name order) styles."""

import unittest
from types import SimpleNamespace as P

from spacenav_ground.ports import classify


class Ports(unittest.TestCase):
    def test_linux_interface_names(self):
        infos = [
            P(device="/dev/ttyACM1", vid=0xCAFE, pid=0x4002, serial_number="AA", interface="SpaceNav Link"),
            P(device="/dev/ttyACM0", vid=0xCAFE, pid=0x4002, serial_number="AA", interface="SpaceNav Console"),
            P(device="/dev/ttyUSB0", vid=0x0403, pid=0x6001, serial_number="X", interface=None),
        ]
        out = classify(infos)
        self.assertEqual([(p.device, p.kind, p.device_type) for p in out],
                         [("/dev/ttyACM0", "console", "modem"), ("/dev/ttyACM1", "link", "modem")])

    def test_macos_name_order(self):
        infos = [
            P(device="/dev/cu.usbmodemE6614103E7123453", vid=0xCAFE, pid=0x4001, serial_number="E6", interface=None),
            P(device="/dev/cu.usbmodemE6614103E7123451", vid=0xCAFE, pid=0x4001, serial_number="E6", interface=None),
            P(device="/dev/cu.usbmodem99993", vid=0xCAFE, pid=0x4002, serial_number="99", interface=None),
            P(device="/dev/cu.usbmodem99991", vid=0xCAFE, pid=0x4002, serial_number="99", interface=None),
        ]
        links = {p.device_type: p.device for p in classify(infos) if p.kind == "link"}
        self.assertEqual(links, {"flight": "/dev/cu.usbmodemE6614103E7123453", "modem": "/dev/cu.usbmodem99993"})


if __name__ == "__main__":
    unittest.main()
