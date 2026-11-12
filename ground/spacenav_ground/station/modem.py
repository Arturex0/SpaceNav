"""Finding and opening the station's radio modem (or a handheld used as one)."""

from __future__ import annotations

from ..device_link import DeviceLink, SerialTransport
from ..ports import find_ports
from ..proto import device_link_msgs as dl

RADIO_TYPES = {"modem", "handheld"}


def find_modem_port() -> str | None:
    """The link port of the first connected modem (preferred) or handheld."""
    try:
        ports = [p for p in find_ports() if p.kind == "link" and p.device_type in RADIO_TYPES]
    except RuntimeError:          # pyserial missing
        return None
    ports.sort(key=lambda p: (p.device_type != "modem", p.device))
    return ports[0].device if ports else None


async def open_modem(port: str) -> DeviceLink:
    """Opens and identifies the device on `port`; refuses one without a radio
    (e.g. a flight computer plugged in by mistake)."""
    link = DeviceLink(SerialTransport(port))
    await link.start()
    try:
        info = await link.handshake()
        if not info.capabilities & dl.Capability.RADIO:
            raise RuntimeError(f"{port} is a {dl.DeviceType(info.device_type).name.lower()} - it has no radio")
    except BaseException:
        await link.close()
        raise
    return link
