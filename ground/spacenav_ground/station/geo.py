"""Where to point: azimuth, elevation and range from the station to a vehicle.

WGS-84 positions are converted to Earth-centred coordinates and the
difference is expressed in the station's local east/north/up frame - exact
at any distance, unlike a flat-Earth approximation.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

_A = 6378137.0                  # WGS-84 semi-major axis, m
_F = 1 / 298.257223563
_E2 = _F * (2 - _F)             # first eccentricity squared


@dataclass
class LookAngles:
    azimuth_deg: float          # 0 = true north, 90 = east
    elevation_deg: float        # 0 = horizon, 90 = straight up
    range_m: float              # straight-line distance
    ground_m: float             # distance along the ground (horizontal)


def ecef(lat_deg: float, lon_deg: float, alt_m: float) -> tuple[float, float, float]:
    lat, lon = math.radians(lat_deg), math.radians(lon_deg)
    n = _A / math.sqrt(1 - _E2 * math.sin(lat) ** 2)
    x = (n + alt_m) * math.cos(lat) * math.cos(lon)
    y = (n + alt_m) * math.cos(lat) * math.sin(lon)
    z = (n * (1 - _E2) + alt_m) * math.sin(lat)
    return x, y, z


def look_angles(station: tuple[float, float, float], target: tuple[float, float, float]) -> LookAngles:
    """station and target are (lat deg, lon deg, altitude m above sea level)."""
    sx, sy, sz = ecef(*station)
    tx, ty, tz = ecef(*target)
    dx, dy, dz = tx - sx, ty - sy, tz - sz
    lat, lon = math.radians(station[0]), math.radians(station[1])
    east = -math.sin(lon) * dx + math.cos(lon) * dy
    north = -math.sin(lat) * math.cos(lon) * dx - math.sin(lat) * math.sin(lon) * dy + math.cos(lat) * dz
    up = math.cos(lat) * math.cos(lon) * dx + math.cos(lat) * math.sin(lon) * dy + math.sin(lat) * dz
    ground = math.hypot(east, north)
    return LookAngles(
        azimuth_deg=math.degrees(math.atan2(east, north)) % 360.0,
        elevation_deg=math.degrees(math.atan2(up, ground)),
        range_m=math.sqrt(east * east + north * north + up * up),
        ground_m=ground,
    )
