"""The client side of the station protocol, used by the desktop app and the
`spacenav` command. It hands over records exactly as the station recorded
them; decoding them is up to the caller (normally a local StationCore,
just like replaying a recording)."""

from __future__ import annotations

import asyncio
import itertools
import time
from typing import Callable

from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed

from ..core import CommandError, CommandTimeout
from . import protocol as P


class StationError(CommandError):
    """The station refused or failed a request; `kind` is one of protocol.E_*."""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind


class StationClient:
    """One connection to a station.

    on_record(rec)   every record, history first (oldest first), then live
    on_message(msg)  everything else the station sends (modem, status...)
    """

    def __init__(self, address: str, *, on_record: Callable[[dict], None] | None = None,
                 on_message: Callable[[dict], None] | None = None) -> None:
        self.url = P.station_url(address)
        self.on_record = on_record
        self.on_message = on_message
        self.hello: dict | None = None
        self.last_record_time: float | None = None
        self.history_done = asyncio.Event()
        self._ws: ClientConnection | None = None
        self._reader: asyncio.Task | None = None
        self._pending: dict[int, asyncio.Future] = {}
        self._ids = itertools.count(1)

    async def connect(self, *, since: float | None = None, timeout: float = 5.0) -> dict:
        """Connects, reads the hello, and subscribes to records newer than
        `since` (None: all the station's history). Returns the hello."""
        self._ws = await asyncio.wait_for(connect(self.url, max_size=2 ** 22, open_timeout=timeout), timeout)
        try:
            hello = P.decode(await asyncio.wait_for(self._ws.recv(), timeout))
            if hello["type"] != P.HELLO:
                raise StationError(P.E_FAILED, f"expected hello, got {hello['type']}")
            if hello.get("protocol") != P.PROTOCOL_VERSION:
                raise StationError(P.E_FAILED, f"the station speaks protocol {hello.get('protocol')}, "
                                               f"this software {P.PROTOCOL_VERSION}")
        except BaseException:
            await self._ws.close()
            raise
        self.hello = hello
        self.history_done.clear()
        await self._ws.send(P.encode({"type": P.SUBSCRIBE, "since": since}))
        self._reader = asyncio.create_task(self._read_loop())
        return hello

    @property
    def may_command(self) -> bool:
        return bool(self.hello and self.hello.get("may_command"))

    @property
    def station_has_key(self) -> bool:
        return bool(self.hello and self.hello.get("key"))

    async def _read_loop(self) -> None:
        try:
            async for raw in self._ws:
                msg = P.decode(raw)
                kind = msg["type"]
                if kind == P.RECORD:
                    self._record(msg["record"])
                elif kind == P.HISTORY:
                    for rec in msg["records"]:
                        self._record(rec)
                    if msg.get("final"):
                        self.history_done.set()
                elif kind == P.REPLY:
                    fut = self._pending.pop(msg.get("id"), None)
                    if fut is not None and not fut.done():
                        fut.set_result(msg)
                elif self.on_message:
                    self.on_message(msg)
        except ConnectionClosed:
            pass
        finally:
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_exception(ConnectionError("lost the connection to the station"))
            self._pending.clear()

    def _record(self, rec: dict) -> None:
        self.last_record_time = rec.get("t", self.last_record_time)
        if self.on_record:
            self.on_record(rec)

    async def wait_closed(self) -> None:
        if self._reader is not None:
            await asyncio.shield(self._reader)

    @property
    def closed(self) -> bool:
        return self._reader is None or self._reader.done()

    async def close(self) -> None:
        if self._ws is not None:
            await self._ws.close()
        if self._reader is not None:
            try:
                await self._reader
            except asyncio.CancelledError:
                pass

    # ------------------------------------------------------------------ requests

    async def request(self, kind: str, *, timeout: float = 10.0, **fields) -> dict:
        """Sends a request and returns its result; raises StationError if the
        station refused or failed it."""
        if self.closed:
            raise ConnectionError("not connected to the station")
        rid = next(self._ids)
        fut = asyncio.get_running_loop().create_future()
        self._pending[rid] = fut
        await self._ws.send(P.encode({"type": kind, "id": rid, **fields}))
        try:
            reply = await asyncio.wait_for(fut, timeout)
        finally:
            self._pending.pop(rid, None)
        if not reply.get("ok"):
            kind_ = reply.get("kind", P.E_FAILED)
            cls = _StationTimeout if kind_ == P.E_TIMEOUT else StationError
            raise cls(kind_, reply.get("error", "failed"))
        return reply.get("result") or {}

    async def command(self, vehicle: int, words: list[str], *, timeout: float = 120.0) -> dict:
        """A vehicle command, e.g. command(1, ["locate", "on"]). The result has
        result (an AckResult), result_name, data (hex) and attempts. A command
        the vehicle never acknowledged raises CommandTimeout."""
        return await self.request(P.COMMAND, timeout=timeout, vehicle=vehicle, words=list(words))

    async def device(self, request: str, fields: dict | None = None, *, timeout: float = 10.0) -> dict | None:
        """A modem request by name (protocol.DEVICE_REQUESTS); returns the
        response's fields, or None for an empty response."""
        result = await self.request(P.DEVICE, timeout=timeout, request=request, fields=fields or {})
        return result.get("response")

    async def set_time(self, unix: float | None = None) -> dict:
        return await self.request(P.SET_TIME, unix=time.time() if unix is None else unix)


class _StationTimeout(StationError, CommandTimeout):
    """The vehicle never acknowledged - catchable as CommandTimeout, like a
    local command."""
