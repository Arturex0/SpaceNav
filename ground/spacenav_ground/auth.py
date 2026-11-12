"""Uplink command authentication - the ground half of common/proto/command_auth.c.

    mac = HMAC-SHA256(key, nonce_le32 | everything in the frame before the MAC)[:8]

`nonce` is the vehicle's per-boot session nonce, read from its STATUS frames.
"""

from __future__ import annotations

import hashlib
import hmac
import struct
from pathlib import Path

from . import radio_frame
from .proto import radio_msgs as rl

KEY_LEN = 32
MAC_LEN = 8


def compute_mac(key: bytes, nonce: int, covered: bytes) -> bytes:
    if len(key) != KEY_LEN:
        raise ValueError(f"key must be {KEY_LEN} bytes")
    return hmac.new(key, struct.pack("<I", nonce) + covered, hashlib.sha256).digest()[:MAC_LEN]


def build_command_frame(key: bytes, nonce: int, vehicle_id: int, seq: int, command: int,
                        args: bytes = b"", *, profile: int = 0, time_ms: int = 0) -> bytes:
    """A complete, authenticated COMMAND frame ready for TRANSMIT."""
    header = rl.FrameHeader(
        version=rl.PROTO_MAJOR, type=rl.MSG_COMMAND, vehicle_id=vehicle_id,
        flags=radio_frame.make_flags(radio_frame.DIR_UP, profile),
        seq=seq & 0xFFFF, boot=0, time_ms=time_ms & 0xFFFFFFFF, state=0,
    )
    unsigned = rl.CommandMsg(command=command, args=args, mac=bytes(MAC_LEN)).encode()[:-MAC_LEN]
    mac = compute_mac(key, nonce, header.encode() + unsigned)
    return radio_frame.build(header, unsigned + mac)


def load_key(path: str | Path) -> bytes:
    """A key file holds the 32-byte key as 64 hex digits (whitespace ignored)."""
    text = "".join(Path(path).read_text().split())
    key = bytes.fromhex(text)
    if len(key) != KEY_LEN:
        raise ValueError(f"{path}: expected {2 * KEY_LEN} hex digits, got {len(text)}")
    return key
