"""Consistent Overhead Byte Stuffing - same algorithm as common/proto/cobs.c.

The encoded output never contains 0x00, so 0x00 delimits frames on a byte
stream. The delimiter is not part of encode()'s output or decode()'s input.
"""

from __future__ import annotations


class CobsError(ValueError):
    """Malformed COBS input."""


def encode(data: bytes) -> bytes:
    out = bytearray(b"\x00")
    code_pos = 0
    code = 1
    n = len(data)
    for i, b in enumerate(data):
        if b == 0:
            out[code_pos] = code
            code_pos = len(out)
            out.append(0)
            code = 1
        else:
            out.append(b)
            code += 1
        if code == 0xFF:
            # A full 254-byte block. Only start another if more input follows.
            out[code_pos] = code
            if i + 1 < n:
                code_pos = len(out)
                out.append(0)
                code = 1
            else:
                return bytes(out)
    out[code_pos] = code
    return bytes(out)


def decode(data: bytes) -> bytes:
    out = bytearray()
    i = 0
    n = len(data)
    while i < n:
        code = data[i]
        i += 1
        if code == 0:
            raise CobsError("zero byte inside a COBS frame")
        end = i + code - 1
        if end > n:
            raise CobsError("COBS block runs past the end of the frame")
        block = data[i:end]
        if 0 in block:
            raise CobsError("zero byte inside a COBS frame")
        out += block
        i = end
        if code != 0xFF and i < n:
            out.append(0)
    return bytes(out)
