"""The Pi has no battery-backed clock: without internet it boots with
roughly the time it was last shut down. This sets the system clock from the
best source available - the station's GPS, else a connected client - unless
NTP (internet time) already has it right.

Setting the clock needs the CAP_SYS_TIME capability, which the systemd unit
grants to the service.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path

log = logging.getLogger("spacenav.station.clock")

# systemd-timesyncd creates this once it has synchronised with an NTP server.
NTP_FLAG = Path("/run/systemd/timesync/synchronized")

# Sources, best first. A source never overrides a better one.
RANK = {"ntp": 3, "gps": 2, "client": 1, "unsynced": 0}
STEP_THRESHOLD_S = 2.0      # smaller differences aren't worth a clock jump
# Anything earlier is wrong, not a clock to follow: e.g. an old GPS module
# hit by the week-number rollover reports a date ~20 years in the past.
MIN_PLAUSIBLE_UNIX = 1767225600     # 2026-01-01 UTC


class Clock:
    def __init__(self, *, ntp_flag: Path = NTP_FLAG, setter=None) -> None:
        self.ntp_flag = ntp_flag
        self.source = "unsynced"
        self._setter = setter or (lambda t: time.clock_settime(time.CLOCK_REALTIME, t))
        self._denied = False

    def current_source(self) -> str:
        if self.ntp_flag.exists():
            self.source = "ntp"
        return self.source

    def offer(self, true_time: float, source: str) -> bool:
        """A time from `source` ("gps" or "client"). Steps the clock if no
        better source has set it and it's off by more than STEP_THRESHOLD_S.
        Returns True if the clock was changed."""
        if RANK[source] < RANK[self.current_source()] or true_time < MIN_PLAUSIBLE_UNIX:
            return False
        error = true_time - time.time()
        if abs(error) < STEP_THRESHOLD_S:
            self.source = source            # already right: that source vouches for it
            return False
        if self._denied:
            return False
        try:
            self._setter(true_time)
        except PermissionError:
            self._denied = True
            log.warning("can't set the clock (needs CAP_SYS_TIME) - it's %.0f s off", error)
            return False
        self.source = source
        log.info("clock stepped by %+.1f s from %s", error, source)
        return True
