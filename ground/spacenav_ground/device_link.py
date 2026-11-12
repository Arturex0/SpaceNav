"""Host side of the device link protocol (docs/protocols.md section 2).

    COBS(Header (4 B) | payload | CRC-32 (4 B, little-endian)) 0x00

DeviceLink runs over any transport with `async read() -> bytes` (b"" at
end of stream), `async write(data)` and `async close()`: SerialTransport
for a real device's link port, MemoryTransport for tests.
"""

from __future__ import annotations

import asyncio
import os
import struct
import threading
import time
import zlib
from dataclasses import dataclass, field
from typing import Callable

from . import cobs
from .proto import DecodeError
from .proto import device_link_msgs as dl

HEADER_SIZE = dl.Header.MIN_SIZE
CRC_SIZE = 4
MAX_MESSAGE = 512
BOOTLOADER_MAGIC = 0x53504E42
REBOOT_MAGIC = 0x52424F54          # "RBOT"

EventHandler = Callable[[int, object, dl.Header], None]


class DeviceLinkError(Exception):
    """The device answered a request with an error."""

    def __init__(self, msg_type: int, code: int) -> None:
        try:
            name = dl.Error(code).name
        except ValueError:
            name = f"error {code}"
        super().__init__(f"{dl.MESSAGE_NAMES.get(msg_type, hex(msg_type))}: {name}")
        self.msg_type = msg_type
        self.code = code


class VersionMismatch(Exception):
    """The device speaks a different major version of the link protocol."""


def encode_frame(header: dl.Header, payload: bytes = b"") -> bytes:
    raw = header.encode() + payload
    raw += struct.pack("<I", zlib.crc32(raw))
    if len(raw) > MAX_MESSAGE:
        raise ValueError(f"message of {len(raw)} bytes exceeds {MAX_MESSAGE}")
    return cobs.encode(raw) + b"\x00"


@dataclass
class DeframerStats:
    frames_ok: int = 0
    too_long: int = 0
    bad_cobs: int = 0
    too_short: int = 0
    bad_crc: int = 0


class Deframer:
    """Byte stream -> (Header, payload) messages, mirroring dl_framing.c."""

    MAX_ENCODED = MAX_MESSAGE + MAX_MESSAGE // 254 + 2

    def __init__(self) -> None:
        self._buf = bytearray()
        self._overflow = False
        self.stats = DeframerStats()

    def feed(self, data: bytes) -> list[tuple[dl.Header, bytes]]:
        out = []
        for b in data:
            if b != 0:
                if len(self._buf) < self.MAX_ENCODED:
                    self._buf.append(b)
                else:
                    self._overflow = True
                continue
            frame, overflow = bytes(self._buf), self._overflow
            self._buf.clear()
            self._overflow = False
            if not frame and not overflow:
                continue
            if overflow:
                self.stats.too_long += 1
                continue
            try:
                raw = cobs.decode(frame)
            except cobs.CobsError:
                self.stats.bad_cobs += 1
                continue
            if len(raw) < HEADER_SIZE + CRC_SIZE:
                self.stats.too_short += 1
                continue
            body = raw[:-CRC_SIZE]
            if zlib.crc32(body) != struct.unpack("<I", raw[-CRC_SIZE:])[0]:
                self.stats.bad_crc += 1
                continue
            self.stats.frames_ok += 1
            out.append((dl.Header.decode(body[:HEADER_SIZE]), body[HEADER_SIZE:]))
        return out


@dataclass
class LinkStats:
    requests: int = 0
    timeouts: int = 0
    events: int = 0
    events_lost: int = 0          # gaps in the device's event sequence
    unknown_events: int = 0
    undecodable: int = 0
    stray_responses: int = 0
    deframer: DeframerStats = field(default_factory=DeframerStats)


class DeviceLink:
    def __init__(self, transport, *, request_timeout: float = 1.0) -> None:
        self._t = transport
        self._timeout = request_timeout
        self._deframer = Deframer()
        self.stats = LinkStats(deframer=self._deframer.stats)
        self._pending: dict[int, asyncio.Future] = {}
        self._seq = 0
        self._last_event_seq: int | None = None
        self._handlers: list[EventHandler] = []
        self._reader: asyncio.Task | None = None
        self._closed = asyncio.Event()
        self.info: dl.GetInfoResp | None = None
        # host_time_s = device_time_us * 1e-6 + clock_offset_s
        self.clock_offset_s: float | None = None

    # ------------------------------------------------------------------ lifecycle

    async def start(self) -> None:
        self._reader = asyncio.create_task(self._read_loop())
        # Flushes any half-received frame on the device side.
        await self._t.write(b"\x00")

    async def close(self) -> None:
        if self._reader:
            self._reader.cancel()
            try:
                await self._reader
            except asyncio.CancelledError:
                pass
        await self._t.close()

    async def __aenter__(self) -> "DeviceLink":
        await self.start()
        return self

    async def __aexit__(self, *exc) -> None:
        await self.close()

    async def wait_closed(self) -> None:
        await self._closed.wait()

    @property
    def closed(self) -> bool:
        """True once the device side of the link has gone away."""
        return self._closed.is_set()

    # ------------------------------------------------------------------ receive

    def on_event(self, handler: EventHandler) -> None:
        """handler(msg_type, decoded_event, header) for every event."""
        self._handlers.append(handler)

    async def _read_loop(self) -> None:
        try:
            while True:
                data = await self._t.read()
                if not data:
                    break
                for header, payload in self._deframer.feed(data):
                    self._dispatch(header, payload)
        finally:
            self._closed.set()
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_exception(ConnectionError("device link closed"))

    def _dispatch(self, header: dl.Header, payload: bytes) -> None:
        if header.flags & dl.HeaderFlags.RESPONSE:
            fut = self._pending.get(header.seq)
            if fut is None or fut.done():
                self.stats.stray_responses += 1
                return
            fut.set_result((header, payload))
            return

        self.stats.events += 1
        if self._last_event_seq is not None:
            gap = (header.seq - self._last_event_seq - 1) & 0xFFFF
            if gap < 0x8000:
                self.stats.events_lost += gap
        self._last_event_seq = header.seq

        cls = dl.EVENTS.get(header.type)
        if cls is None:
            self.stats.unknown_events += 1
            return
        try:
            event = cls.decode(payload)
        except DecodeError:
            self.stats.undecodable += 1
            return
        for h in list(self._handlers):
            h(header.type, event, header)

    # ------------------------------------------------------------------ requests

    def _next_seq(self) -> int:
        for _ in range(0x10000):
            self._seq = (self._seq + 1) & 0xFFFF
            if self._seq not in self._pending:
                return self._seq
        raise RuntimeError("no free request sequence numbers")

    async def request(self, msg_type: int, req=None, *, timeout: float | None = None):
        """Sends a request and returns the decoded response (or None for an
        empty one). Raises DeviceLinkError, asyncio.TimeoutError or
        ConnectionError."""
        seq = self._next_seq()
        fut = asyncio.get_running_loop().create_future()
        self._pending[seq] = fut
        self.stats.requests += 1
        try:
            payload = req.encode() if req is not None else b""
            await self._t.write(encode_frame(dl.Header(type=msg_type, flags=0, seq=seq), payload))
            try:
                header, data = await asyncio.wait_for(fut, timeout or self._timeout)
            except asyncio.TimeoutError:
                self.stats.timeouts += 1
                raise
        finally:
            self._pending.pop(seq, None)

        if header.flags & dl.HeaderFlags.ERROR:
            raise DeviceLinkError(msg_type, dl.ErrorPayload.decode(data).code)
        cls = dl.RESPONSES.get(msg_type)
        return cls.decode(data) if cls is not None else None

    async def handshake(self) -> dl.GetInfoResp:
        info = await self.request(dl.MSG_GET_INFO)
        if info.link_major != dl.PROTO_MAJOR:
            raise VersionMismatch(f"device link protocol {info.link_major}.{info.link_minor}, "
                                  f"this software speaks {dl.PROTO_MAJOR}.x")
        self.info = info
        await self.sync_time()
        return info

    async def sync_time(self, samples: int = 8) -> float:
        """Estimates the device clock offset from the ping with the smallest
        round trip. Returns that round trip in seconds."""
        best = None
        for _ in range(samples):
            t0 = time.time()
            resp = await self.request(dl.MSG_PING, dl.PingReq(host_time=int(t0 * 1e6)))
            t1 = time.time()
            rtt = t1 - t0
            if best is None or rtt < best[0]:
                best = (rtt, (t0 + t1) / 2 - resp.device_time_us * 1e-6)
        self.clock_offset_s = best[1]
        return best[0]

    def device_to_host_time(self, device_time_us: int) -> float | None:
        if self.clock_offset_s is None:
            return None
        return device_time_us * 1e-6 + self.clock_offset_s

    async def enter_bootloader(self) -> None:
        await self.request(dl.MSG_ENTER_BOOTLOADER, dl.EnterBootloaderReq(magic=BOOTLOADER_MAGIC))

    async def reboot(self) -> None:
        """Restarts the device (after it answers). The flight computer refuses
        with NOT_PERMITTED unless it's in STANDBY."""
        await self.request(dl.MSG_REBOOT, dl.RebootReq(magic=REBOOT_MAGIC))


# ---------------------------------------------------------------------- transports

class SerialTransport:
    """A device's link port via pyserial, read on a background thread."""

    def __init__(self, port: str) -> None:
        try:
            import serial  # pyserial - optional dependency
        except ImportError as exc:
            raise RuntimeError("talking to hardware needs pyserial: pip install pyserial") from exc
        self._loop = asyncio.get_running_loop()
        self._queue: asyncio.Queue[bytes] = asyncio.Queue()
        # Exclusive: two programs sharing one link port would split the
        # incoming bytes between them, and when one closes, the device sees
        # the host go away and stops sending to the other.
        options = {"exclusive": True} if os.name == "posix" else {}
        try:
            self._ser = serial.Serial(port, 115200, timeout=0.05, **options)
        except serial.SerialException as exc:
            if "lock" in str(exc).lower() or "busy" in str(exc).lower() or "denied" in str(exc).lower():
                raise RuntimeError(f"{port} is already in use by another program (another spacenav?). "
                                   "Only one program can use a link port at a time - to send commands "
                                   "while monitoring, use: spacenav monitor --key-file ...") from exc
            raise RuntimeError(f"could not open {port}: {exc}") from exc
        self._ser.dtr = True   # the device treats DTR as "host connected"
        self._running = True
        self._thread = threading.Thread(target=self._read_thread, name=f"link-{port}", daemon=True)
        self._thread.start()

    def _read_thread(self) -> None:
        while self._running:
            try:
                data = self._ser.read(512)
            except Exception:
                break
            if data:
                self._loop.call_soon_threadsafe(self._queue.put_nowait, data)
        self._loop.call_soon_threadsafe(self._queue.put_nowait, b"")

    async def read(self) -> bytes:
        return await self._queue.get()

    async def write(self, data: bytes) -> None:
        await self._loop.run_in_executor(None, self._ser.write, data)

    async def close(self) -> None:
        self._running = False
        await self._loop.run_in_executor(None, self._thread.join, 1.0)
        self._ser.close()


class MemoryTransport:
    """One end of an in-memory byte pipe. Use pair() for both ends."""

    def __init__(self, rx: asyncio.Queue, tx: asyncio.Queue) -> None:
        self._rx = rx
        self._tx = tx

    @staticmethod
    def pair() -> tuple["MemoryTransport", "MemoryTransport"]:
        a: asyncio.Queue = asyncio.Queue()
        b: asyncio.Queue = asyncio.Queue()
        return MemoryTransport(a, b), MemoryTransport(b, a)

    async def read(self) -> bytes:
        return await self._rx.get()

    async def write(self, data: bytes) -> None:
        await self._tx.put(bytes(data))

    async def close(self) -> None:
        await self._tx.put(b"")


async def open_serial(port: str, *, handshake: bool = True) -> DeviceLink:
    link = DeviceLink(SerialTransport(port))
    await link.start()
    if handshake:
        await link.handshake()
    return link


__all__ = [
    "DeviceLink", "DeviceLinkError", "VersionMismatch", "Deframer", "encode_frame",
    "SerialTransport", "MemoryTransport", "open_serial", "LinkStats",
]
