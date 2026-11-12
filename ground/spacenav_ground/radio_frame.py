"""Radio link frames - same layout and checks as common/proto/radio_frame.c.

    FrameHeader (12 B) | message payload | CRC-32 (4 B, little-endian)
"""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass

from .proto import radio_msgs as rl
from .proto import DecodeError

HEADER_SIZE = rl.FrameHeader.MIN_SIZE
CRC_SIZE = 4
OVERHEAD = HEADER_SIZE + CRC_SIZE
MAX_SIZE = 255
MAX_PAYLOAD = MAX_SIZE - OVERHEAD

DIR_DOWN = 0  # vehicle -> ground
DIR_UP = 1    # ground -> vehicle


class FrameError(ValueError):
    """A frame that failed validation. `reason` is "too_short", "bad_version" or "bad_crc"."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def make_flags(direction: int, profile: int, countdown: int = 0, target: int = 0) -> int:
    return (direction & 1) | ((profile & 3) << 1) | ((countdown & 3) << 3) | ((target & 3) << 5)


def flags_dir(flags: int) -> int:
    return flags & 1


def flags_profile(flags: int) -> int:
    return (flags >> 1) & 3


def flags_countdown(flags: int) -> int:
    return (flags >> 3) & 3


def flags_target(flags: int) -> int:
    return (flags >> 5) & 3


@dataclass
class Frame:
    header: rl.FrameHeader
    payload: bytes
    raw: bytes

    @property
    def direction(self) -> int:
        return flags_dir(self.header.flags)

    def message(self):
        """The decoded payload, or None for a message type this version
        doesn't know. Raises DecodeError if a known type is too short."""
        cls = rl.MESSAGES.get(self.header.type)
        return cls.decode(self.payload) if cls else None


def build(header: rl.FrameHeader, payload: bytes) -> bytes:
    if len(payload) > MAX_PAYLOAD:
        raise ValueError(f"payload of {len(payload)} bytes exceeds {MAX_PAYLOAD}")
    body = header.encode() + payload
    return body + struct.pack("<I", zlib.crc32(body))


def parse(raw: bytes) -> Frame:
    raw = bytes(raw)
    if not (OVERHEAD <= len(raw) <= MAX_SIZE):
        raise FrameError("too_short")
    if raw[0] != rl.PROTO_MAJOR:
        raise FrameError("bad_version")
    body = raw[:-CRC_SIZE]
    if zlib.crc32(body) != struct.unpack("<I", raw[-CRC_SIZE:])[0]:
        raise FrameError("bad_crc")
    return Frame(rl.FrameHeader.decode(body[:HEADER_SIZE]), body[HEADER_SIZE:], raw)


__all__ = [
    "HEADER_SIZE", "CRC_SIZE", "OVERHEAD", "MAX_SIZE", "MAX_PAYLOAD", "DIR_DOWN", "DIR_UP",
    "FrameError", "DecodeError", "Frame", "make_flags", "flags_dir", "flags_profile",
    "flags_countdown", "flags_target", "build", "parse",
]
