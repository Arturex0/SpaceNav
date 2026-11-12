"""The station's own GPS receiver: where the station is (for pointing the
antenna) and what time it is (the Pi has no battery-backed clock).

Reads NMEA sentences from a serial port - the Pi's UART (/dev/serial0) or a
USB receiver (/dev/ttyACM*, /dev/ttyUSB*).
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from dataclasses import dataclass
from typing import Callable

from . import nmea

log = logging.getLogger("spacenav.station.gps")

STALE_S = 5.0          # no sentence for this long: the receiver is gone


@dataclass
class StationFix:
    lat: float | None = None
    lon: float | None = None
    alt_m: float | None = None
    quality: int = 0              # GGA fix quality, 0 = none
    satellites: int = 0
    hdop: float | None = None
    last_sentence: float | None = None     # host time of the last good sentence
    last_fix: float | None = None          # host time of the last position

    @property
    def has_fix(self) -> bool:
        return (self.quality > 0 and self.lat is not None and self.last_fix is not None
                and time.time() - self.last_fix < STALE_S)

    def as_dict(self) -> dict:
        alive = self.last_sentence is not None and time.time() - self.last_sentence < STALE_S
        return {"receiver": alive, "fix": self.has_fix, "quality": self.quality, "satellites": self.satellites,
                "hdop": self.hdop, "lat": self.lat, "lon": self.lon, "alt_m": self.alt_m}


class NmeaGps:
    """Keeps `fix` current from a stream of NMEA lines. on_time(unix, source)
    is called with the receiver's time once per valid RMC sentence."""

    def __init__(self, on_time: Callable[[float], None] | None = None) -> None:
        self.fix = StationFix()
        self.on_time = on_time
        self.bad_sentences = 0

    def feed_line(self, line: str, host_time: float | None = None) -> None:
        now = time.time() if host_time is None else host_time
        if not line.startswith("$"):
            return
        try:
            parsed = nmea.parse(line)
        except nmea.NmeaError:
            self.bad_sentences += 1
            return
        self.fix.last_sentence = now
        if isinstance(parsed, nmea.GgaFix):
            f = self.fix
            f.quality, f.satellites, f.hdop = parsed.quality, parsed.satellites, parsed.hdop
            if parsed.quality and parsed.lat is not None:
                f.lat, f.lon, f.alt_m, f.last_fix = parsed.lat, parsed.lon, parsed.alt_m, now
        elif isinstance(parsed, nmea.RmcFix):
            if parsed.valid and parsed.unix_time is not None and self.on_time:
                self.on_time(parsed.unix_time)


class SerialGps(NmeaGps):
    """An NmeaGps fed from a serial port by a reader thread. Reopens the port
    if it disappears (e.g. a USB receiver unplugged)."""

    def __init__(self, device: str, baud: int = 9600, on_time: Callable[[float], None] | None = None) -> None:
        super().__init__(on_time)
        self.device = device
        self.baud = baud
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop = threading.Event()

    def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        threading.Thread(target=self._run, name="gps", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        import serial
        while not self._stop.is_set():
            try:
                with serial.Serial(self.device, self.baud, timeout=1) as port:
                    log.info("reading GPS from %s at %d baud", self.device, self.baud)
                    while not self._stop.is_set():
                        raw = port.readline()
                        if raw:
                            line = raw.decode("ascii", "replace").strip()
                            # Parsed on the event loop: the fix is only ever
                            # touched from one thread.
                            self._loop.call_soon_threadsafe(self.feed_line, line, time.time())
            except (OSError, serial.SerialException) as exc:
                log.warning("GPS %s: %s - retrying in 5 s", self.device, exc)
                self._stop.wait(5)
