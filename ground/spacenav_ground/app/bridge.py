"""The asyncio thread and its Qt face.

All device I/O (DeviceLink, StationCore, sessions) lives on one asyncio
event loop in a background thread, so the window never waits on a serial
port. Sessions report through this Bridge, whose Qt signals are queued
across to the GUI thread; the GUI runs coroutines on the loop with
`submit()` and gets the result back as a signal.
"""

from __future__ import annotations

import asyncio
import threading
from concurrent.futures import Future

from PySide6.QtCore import QObject, Signal


class Bridge(QObject):
    telemetry_received = Signal(object)        # core.Telemetry
    link_event_received = Signal(int, object, float)
    session_started = Signal(object, str, bool)   # GetInfoResp | None, source, is_replay
    status_received = Signal(object)           # DeviceStatus
    stats_updated = Signal(object)             # dict from sessions.stats_snapshot
    session_ended = Signal(str)
    notice_received = Signal(str)
    task_finished = Signal(object, object, object)   # tag, result, exception

    def __init__(self) -> None:
        super().__init__()
        self.loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run, name="spacenav-io", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    # Sink interface (called on the asyncio thread) -------------------------

    def telemetry(self, t) -> None:
        self.telemetry_received.emit(t)

    def link_event(self, msg_type: int, event, host_time: float) -> None:
        self.link_event_received.emit(msg_type, event, host_time)

    def started(self, info, source: str, replay: bool) -> None:
        self.session_started.emit(info, source, replay)

    def device_status(self, status) -> None:
        self.status_received.emit(status)

    def stats(self, snapshot: dict) -> None:
        self.stats_updated.emit(snapshot)

    def ended(self, reason: str) -> None:
        self.session_ended.emit(reason)

    def notice(self, text: str) -> None:
        self.notice_received.emit(text)

    # GUI side ---------------------------------------------------------------

    def submit(self, coro, tag=None) -> Future:
        """Runs `coro` on the asyncio thread. When it finishes, task_finished
        fires on the GUI thread with (tag, result, exception)."""
        fut = asyncio.run_coroutine_threadsafe(coro, self.loop)

        def done(f: Future) -> None:
            exc = f.exception()
            self.task_finished.emit(tag, None if exc else f.result(), exc)

        fut.add_done_callback(done)
        return fut

    def call_soon(self, fn, *args) -> None:
        """Runs a plain function on the asyncio thread."""
        self.loop.call_soon_threadsafe(fn, *args)

    def shutdown(self, timeout: float = 2.0) -> None:
        self.loop.call_soon_threadsafe(self.loop.stop)
        self._thread.join(timeout)
