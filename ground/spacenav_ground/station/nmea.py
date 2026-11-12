"""Just enough NMEA 0183 for the station's own GPS: GGA (position, fix,
satellites, altitude) and RMC (date and time, validity). Any talker id
(GP, GN, GL, ...) is accepted."""

from __future__ import annotations

import calendar
from dataclasses import dataclass


class NmeaError(ValueError):
    pass


@dataclass
class GgaFix:
    utc_seconds: float | None     # seconds since midnight UTC
    lat: float | None             # degrees, north positive
    lon: float | None             # degrees, east positive
    quality: int                  # 0 = no fix, 1 = GPS, 2 = DGPS, 4/5 = RTK...
    satellites: int
    hdop: float | None
    alt_m: float | None           # above mean sea level


@dataclass
class RmcFix:
    unix_time: float | None       # None until the receiver knows the date
    valid: bool                   # "A" = the receiver trusts its position and time
    lat: float | None
    lon: float | None
    speed_m_s: float | None


def checksum_ok(sentence: str) -> bool:
    if not sentence.startswith("$") or "*" not in sentence:
        return False
    body, _, given = sentence[1:].partition("*")
    calc = 0
    for ch in body:
        calc ^= ord(ch)
    try:
        return int(given[:2], 16) == calc
    except ValueError:
        return False


def _float(s: str) -> float | None:
    return float(s) if s else None


def _coord(value: str, hemi: str) -> float | None:
    """ddmm.mmmm / dddmm.mmmm plus N/S/E/W -> signed degrees."""
    if not value or not hemi:
        return None
    dot = value.find(".")
    head = dot if dot >= 0 else len(value)
    degrees = float(value[:head - 2])
    minutes = float(value[head - 2:])
    v = degrees + minutes / 60.0
    return -v if hemi in "SW" else v


def _utc_seconds(hhmmss: str) -> float | None:
    if len(hhmmss) < 6:
        return None
    return int(hhmmss[0:2]) * 3600 + int(hhmmss[2:4]) * 60 + float(hhmmss[4:])


def parse(sentence: str) -> GgaFix | RmcFix | None:
    """One NMEA sentence -> GgaFix / RmcFix, or None for other sentence types.
    Raises NmeaError for a corrupt sentence (bad checksum, wrong field count)."""
    sentence = sentence.strip()
    if not checksum_ok(sentence):
        raise NmeaError("bad checksum")
    fields = sentence[1:sentence.index("*")].split(",")
    kind = fields[0][-3:]
    try:
        if kind == "GGA":
            if len(fields) < 10:
                raise NmeaError("short GGA")
            quality = int(fields[6] or 0)
            return GgaFix(
                utc_seconds=_utc_seconds(fields[1]),
                lat=_coord(fields[2], fields[3]) if quality else None,
                lon=_coord(fields[4], fields[5]) if quality else None,
                quality=quality, satellites=int(fields[7] or 0), hdop=_float(fields[8]),
                alt_m=_float(fields[9]) if quality else None)
        if kind == "RMC":
            if len(fields) < 10:
                raise NmeaError("short RMC")
            valid = fields[2] == "A"
            unix = None
            secs, date = _utc_seconds(fields[1]), fields[9]
            if secs is not None and len(date) == 6:
                yy = int(date[4:6])
                # Two-digit year: 80-99 are the 1900s (old logs, the NMEA
                # spec's own examples), anything else this century.
                day, month, year = int(date[0:2]), int(date[2:4]), (1900 if yy >= 80 else 2000) + yy
                unix = calendar.timegm((year, month, day, 0, 0, 0)) + secs
            knots = _float(fields[7])
            return RmcFix(unix_time=unix, valid=valid,
                          lat=_coord(fields[3], fields[4]) if valid else None,
                          lon=_coord(fields[5], fields[6]) if valid else None,
                          speed_m_s=None if knots is None else knots * 0.514444)
    except (ValueError, IndexError) as exc:
        raise NmeaError(f"malformed {kind}: {exc}") from exc
    return None
