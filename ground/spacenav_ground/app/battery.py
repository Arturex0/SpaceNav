"""Battery charge and time left, estimated from the voltage the vehicle reports.

State of charge comes from a lithium-polymer (LiPo / Li-ion) discharge
curve per cell; the time left from how fast that charge has been falling
over the last few minutes. Both are estimates: voltage sags under load
(the motor, the radio transmitting) and recovers at rest, so treat them as
a guide, not a gauge.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

# Resting voltage per cell -> % charge, typical LiPo.
CURVE = ((4.20, 100), (4.15, 95), (4.11, 90), (4.08, 85), (4.02, 80), (3.98, 75), (3.95, 70), (3.91, 65),
         (3.87, 60), (3.85, 55), (3.84, 50), (3.82, 45), (3.80, 40), (3.79, 35), (3.77, 30), (3.75, 25),
         (3.73, 20), (3.71, 15), (3.69, 10), (3.61, 5), (3.27, 0))

CELL_MIN_V, CELL_MAX_V = 3.0, 4.35      # outside this it isn't a LiPo cell (e.g. 5 V USB power)
WINDOW_S = 600.0                         # trend over the last 10 minutes...
MIN_SPAN_S = 120.0                       # ...but at least 2 minutes of it


def soc_percent(cell_v: float) -> float:
    """Charge in % for a resting cell voltage (0..100, clamped)."""
    if cell_v >= CURVE[0][0]:
        return 100.0
    for (v_hi, p_hi), (v_lo, p_lo) in zip(CURVE, CURVE[1:]):
        if cell_v >= v_lo:
            return p_lo + (cell_v - v_lo) / (v_hi - v_lo) * (p_hi - p_lo)
    return 0.0


def detect_cells(max_v: float) -> int:
    """Cells in series, from the highest pack voltage seen (a full cell is 4.2 V)."""
    return max(1, math.ceil(max_v / 4.25))


@dataclass
class BatteryEstimate:
    volts: float
    cells: int
    cell_v: float
    plausible: bool              # per-cell voltage in the LiPo range
    soc: float | None            # %
    remaining_s: float | None    # None: not enough data yet, or not discharging
    drain_pct_per_h: float | None

    def summary(self) -> str:
        if not self.plausible:
            return (f"{self.volts:.2f} V ({self.cell_v:.2f} V per cell for {self.cells}S: "
                    f"not a LiPo pack - set the cell count, or it's on external power)")
        text = f"{self.volts:.2f} V, {self.cells}S LiPo ~{self.soc:.0f} %"
        if self.remaining_s is not None:
            text += f", ~{format_duration(self.remaining_s)} left"
        elif self.drain_pct_per_h is None:
            text += ", time left: measuring…"
        else:
            text += ", not discharging"
        return text


def format_duration(seconds: float) -> str:
    minutes = int(round(seconds / 60))
    if minutes >= 120:
        return f"{minutes // 60} h {minutes % 60:02d} min"
    if minutes >= 60:
        return f"1 h {minutes - 60:02d} min"
    return f"{max(minutes, 1)} min"


def estimate(times: list[float], volts: list[float], cells: int | None = None) -> BatteryEstimate | None:
    """From a voltage series (seconds, volts). `cells` None: detect them."""
    if not volts:
        return None
    v = volts[-1]
    n = cells or detect_cells(max(volts))
    cell_v = v / n
    plausible = CELL_MIN_V <= cell_v <= CELL_MAX_V
    if not plausible:
        return BatteryEstimate(v, n, cell_v, False, None, None, None)
    soc = soc_percent(cell_v)

    # Least-squares slope of charge against time over the recent window.
    t_end = times[-1]
    pts = [(t, soc_percent(x / n)) for t, x in zip(times, volts) if t >= t_end - WINDOW_S]
    remaining = drain = None
    if len(pts) >= 5 and pts[-1][0] - pts[0][0] >= MIN_SPAN_S:
        mt = sum(p[0] for p in pts) / len(pts)
        ms = sum(p[1] for p in pts) / len(pts)
        den = sum((p[0] - mt) ** 2 for p in pts)
        slope = sum((p[0] - mt) * (p[1] - ms) for p in pts) / den if den else 0.0   # % per second
        drain = -slope * 3600.0
        if slope < -1e-6:
            remaining = soc / -slope
    return BatteryEstimate(v, n, cell_v, True, soc, remaining, drain)
