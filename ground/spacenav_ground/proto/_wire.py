"""Little-endian field reader/writer used by the generated protocol codecs."""

from __future__ import annotations

import struct


class DecodeError(ValueError):
    """Payload too short, or a length field out of range."""


class EncodeError(ValueError):
    """A field value doesn't fit its wire type."""


_FORMATS = {
    "u8": "<B", "i8": "<b", "u16": "<H", "i16": "<h",
    "u32": "<I", "i32": "<i", "u64": "<Q", "i64": "<q",
}


class Writer:
    def __init__(self) -> None:
        self._buf = bytearray()

    def _int(self, fmt: str, value: int) -> None:
        try:
            self._buf += struct.pack(fmt, value)
        except struct.error as exc:
            raise EncodeError(f"{value!r} does not fit {fmt}") from exc

    def u8(self, v: int) -> None: self._int(_FORMATS["u8"], v)
    def i8(self, v: int) -> None: self._int(_FORMATS["i8"], v)
    def u16(self, v: int) -> None: self._int(_FORMATS["u16"], v)
    def i16(self, v: int) -> None: self._int(_FORMATS["i16"], v)
    def u32(self, v: int) -> None: self._int(_FORMATS["u32"], v)
    def i32(self, v: int) -> None: self._int(_FORMATS["i32"], v)
    def u64(self, v: int) -> None: self._int(_FORMATS["u64"], v)
    def i64(self, v: int) -> None: self._int(_FORMATS["i64"], v)

    def chars(self, value: str, length: int) -> None:
        raw = value.encode("ascii")
        if len(raw) > length:
            raise EncodeError(f"{value!r} longer than {length} characters")
        self._buf += raw + bytes(length - len(raw))

    def fixed(self, value: bytes, length: int) -> None:
        if len(value) != length:
            raise EncodeError(f"expected exactly {length} bytes, got {len(value)}")
        self._buf += value

    def blob(self, value: bytes, max_len: int) -> None:
        if len(value) > max_len:
            raise EncodeError(f"blob of {len(value)} bytes exceeds {max_len}")
        self._buf.append(len(value))
        self._buf += value

    def getvalue(self) -> bytes:
        return bytes(self._buf)


class Reader:
    """Reads fields in order. Trailing bytes are ignored (newer minor versions
    append fields); running out of bytes raises DecodeError."""

    def __init__(self, data: bytes) -> None:
        self._data = bytes(data)
        self._pos = 0

    def _take(self, n: int) -> bytes:
        if self._pos + n > len(self._data):
            raise DecodeError(f"payload truncated: need {self._pos + n} bytes, have {len(self._data)}")
        out = self._data[self._pos:self._pos + n]
        self._pos += n
        return out

    def _int(self, kind: str, size: int) -> int:
        return struct.unpack(_FORMATS[kind], self._take(size))[0]

    def at_end(self) -> bool:
        """No bytes left - an older sender stopped before the appended fields."""
        return self._pos >= len(self._data)

    def u8(self) -> int: return self._int("u8", 1)
    def i8(self) -> int: return self._int("i8", 1)
    def u16(self) -> int: return self._int("u16", 2)
    def i16(self) -> int: return self._int("i16", 2)
    def u32(self) -> int: return self._int("u32", 4)
    def i32(self) -> int: return self._int("i32", 4)
    def u64(self) -> int: return self._int("u64", 8)
    def i64(self) -> int: return self._int("i64", 8)

    def chars(self, length: int) -> str:
        return self._take(length).split(b"\x00", 1)[0].decode("ascii", errors="replace")

    def fixed(self, length: int) -> bytes:
        return self._take(length)

    def blob(self, max_len: int) -> bytes:
        n = self.u8()
        if n > max_len:
            raise DecodeError(f"blob length {n} exceeds {max_len}")
        return self._take(n)
