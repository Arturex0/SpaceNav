"""Finding SpaceNav devices and their two serial ports.

Every SpaceNav device enumerates with USB vendor 0xCAFE and a product id
per firmware, and exposes two serial ports: the text console (interface 0)
and the binary link (interface 2). On Linux pyserial reports each port's
interface name ("SpaceNav Console" / "SpaceNav Link"); macOS often doesn't,
so there the two ports of one device are told apart by name order - macOS
appends the interface number, making the console's name sort first.
"""

from __future__ import annotations

from dataclasses import dataclass

SPACENAV_VID = 0xCAFE
DEVICE_TYPES = {0x4001: "flight", 0x4002: "modem", 0x4003: "handheld", 0x4004: "tracker"}


@dataclass
class SpaceNavPort:
    device: str          # e.g. /dev/ttyACM1, /dev/cu.usbmodemE66141...3, COM5
    kind: str            # "console" or "link"
    device_type: str     # "flight", "modem", "handheld", "tracker" or "unknown"
    serial_number: str


def classify(port_infos) -> list[SpaceNavPort]:
    """Pure function over pyserial ListPortInfo-like objects (needs .device,
    .vid, .pid, .serial_number, .interface) - testable without hardware."""
    groups: dict[str, list] = {}
    for p in port_infos:
        if getattr(p, "vid", None) != SPACENAV_VID:
            continue
        groups.setdefault(p.serial_number or p.device, []).append(p)

    out: list[SpaceNavPort] = []
    for serial, ports in groups.items():
        ports = sorted(ports, key=lambda p: p.device)
        for i, p in enumerate(ports):
            name = (getattr(p, "interface", None) or "").lower()
            if "link" in name:
                kind = "link"
            elif "console" in name:
                kind = "console"
            else:
                kind = "console" if i == 0 else "link"
            out.append(SpaceNavPort(p.device, kind, DEVICE_TYPES.get(p.pid, "unknown"), serial))
    return sorted(out, key=lambda s: (s.serial_number, s.kind))


def find_ports() -> list[SpaceNavPort]:
    try:
        from serial.tools import list_ports  # pyserial - optional dependency
    except ImportError as exc:
        raise RuntimeError("finding devices needs pyserial: pip install pyserial") from exc
    return classify(list_ports.comports())


def pick_link_port(device_type: str | None = None) -> str:
    """The link port of the one connected device (optionally of a given
    type). Raises LookupError with a helpful message otherwise."""
    links = [p for p in find_ports() if p.kind == "link"]
    if device_type:
        links = [p for p in links if p.device_type == device_type]
    if len(links) == 1:
        return links[0].device
    what = f"{device_type} " if device_type else ""
    if not links:
        raise LookupError(f"no SpaceNav {what}device found - is it plugged in and running SpaceNav firmware?")
    listing = "\n".join(f"  {p.device}  ({p.device_type}, serial {p.serial_number})" for p in links)
    raise LookupError(f"several SpaceNav {what}devices found - pick one with --port "
                      f"(or narrow it with --device):\n{listing}")
