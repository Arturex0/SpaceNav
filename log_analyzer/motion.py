"""Fuse IMU and GPS data into speed, acceleration and turn rate along the track.

The firmware logs raw BNO055 readings (src/imu.c):

    IMU,timestamp_us,ax,ay,az,mx,my,mz,gx,gy,gz,temp,cal_acc,cal_mag,cal_gyr

with acceleration in m/s^2 *including gravity*, gyro in rad/s, all in the
sensor's own axes. To get vehicle-frame motion we:

1. Estimate gravity as a slow moving average of the accelerometer and subtract
   it, leaving linear acceleration in sensor axes. The "up" axis is the
   direction of that average.
2. Find which horizontal sensor direction points "forward" by regressing the
   IMU's horizontal acceleration against the GPS speed derivative. The same
   search also finds the GPS latency (the receiver reports position late).
3. Run a Kalman filter + RTS smoother over [speed, accel bias]: IMU forward
   acceleration drives speed at ~57 Hz, GPS speed (1 Hz) corrects it, and the
   bias state soaks up gravity leaking in from slow tilt changes.
4. Lateral acceleration = speed x yaw rate (gyro about the up axis). That's
   immune to tilt, unlike the lateral accelerometer channel.

If the forward-axis fit is poor (e.g. the board was loose or hand-held), the
module falls back to GPS-only speed and acceleration, and lateral acceleration
is reported as zero (has_lateral = False).

Everything is resampled to a 10 Hz grid over the GPS-covered time span.
"""

from dataclasses import dataclass, field

import numpy as np

import log_parser

G = 9.80665
OUT_HZ = 10.0
MIN_FIT_R2 = 0.15   # below this the IMU forward axis isn't trusted


def read_imu(path):
    """Return dict of arrays: t (s), acc (N,3), mag (N,3), gyro (N,3), temp."""
    rows = []
    with open(path, "r", errors="replace") as f:
        for line in f:
            if not line.startswith("IMU,"):
                continue
            p = line.strip().split(",")
            if len(p) != 15:
                continue
            try:
                rows.append([float(v) for v in p[1:12]])
            except ValueError:
                continue
    a = np.array(rows) if rows else np.zeros((0, 11))
    order = np.argsort(a[:, 0])
    a = a[order]
    return {"t": a[:, 0] / 1e6, "acc": a[:, 1:4], "mag": a[:, 4:7],
            "gyro": a[:, 7:10], "temp": a[:, 10]}


def _smooth(v, n):
    """Centred moving average over n samples (edge-padded), along axis 0."""
    n = max(int(n), 1)
    if n == 1:
        return v.copy()
    k = np.ones(n) / n
    pad = (n // 2, n - 1 - n // 2)
    if v.ndim == 1:
        return np.convolve(np.pad(v, pad, mode="edge"), k, mode="valid")
    return np.column_stack([_smooth(v[:, i], n) for i in range(v.shape[1])])


@dataclass
class Motion:
    """Vehicle motion on a uniform 10 Hz grid."""
    t: np.ndarray           # s, relative to first GPS fix
    lat: np.ndarray
    lon: np.ndarray
    alt: np.ndarray
    speed: np.ndarray       # m/s
    a_long: np.ndarray      # m/s^2, + accelerating / - braking
    a_lat: np.ndarray       # m/s^2, + turning left / - turning right
    yaw_rate: np.ndarray    # rad/s, + left
    dist: np.ndarray        # m travelled
    gps_t: np.ndarray       # raw GPS fix times (s, latency-corrected)
    gps_speed: np.ndarray   # raw GPS speed at those times (m/s)
    source: str             # "imu+gps" or "gps"
    fit_r2: float
    gps_lag: float          # s; GPS reports this much late (negative = late)
    events: list = field(default_factory=list)

    @property
    def has_lateral(self):
        return self.source == "imu+gps"

    @property
    def g_total(self):
        return np.hypot(self.a_long, self.a_lat)


def _gps_speed(t, x, y):
    """Central-difference speed at each fix, with outlier rejection."""
    v = np.zeros(len(t))
    v[1:-1] = np.hypot(x[2:] - x[:-2], y[2:] - y[:-2]) / np.maximum(t[2:] - t[:-2], 1e-3)
    v[0], v[-1] = v[1], v[-2]
    # Position glitches show up as isolated spikes: drop points far from the
    # local median, and anything faster than a plausible road speed
    med = np.array([np.median(v[max(0, i - 3):i + 4]) for i in range(len(v))])
    ok = (np.abs(v - med) < 6.0) & (v < 70.0)
    return v, ok


def _fit_forward(t_imu, a_h, t_gps, v_gps, ok):
    """Find the horizontal forward direction and GPS lag.

    a_h: (N,2) horizontal linear acceleration in a basis perpendicular to up.
    Returns (unit 2-vector, lag_s, r2).
    """
    t0, t1 = max(t_imu[0], t_gps[0]) + 3, min(t_imu[-1], t_gps[-1]) - 3
    if t1 - t0 < 20:
        return None, 0.0, 0.0
    grid = np.arange(t0, t1, 1.0)
    v = _smooth(np.interp(grid, t_gps[ok], v_gps[ok]), 3)
    a_gps = np.gradient(v)
    a_h_s = _smooth(a_h, 3 * _rate(t_imu))
    best = (None, 0.0, -np.inf)
    for lag in np.arange(-2.0, 0.51, 0.25):
        A = np.column_stack([np.interp(grid + lag, t_imu, a_h_s[:, k]) for k in range(2)])
        d, *_ = np.linalg.lstsq(A, a_gps, rcond=None)
        resid = a_gps - A @ d
        r2 = 1 - resid.var() / max(a_gps.var(), 1e-9)
        if r2 > best[2]:
            best = (d / max(np.linalg.norm(d), 1e-9), lag, r2)
    return best


def _rate(t):
    return 1.0 / np.median(np.diff(t))


def _kalman_speed(t, a_f, t_meas, v_meas, sig_a=0.6, sig_b=0.2, sig_v=0.8):
    """Kalman filter + RTS smoother over x = [speed, accel bias].

    Predict with IMU forward acceleration a_f at times t; correct with GPS
    speed v_meas at times t_meas. Returns (speed, bias) at times t.

    sig_b is deliberately loose: tilt changes of a few degrees leak ~0.5-1
    m/s^2 of gravity into a_f within seconds, and the bias must track that.
    GPS outliers are removed beforehand; gating here would let a drifting
    estimate reject every later fix and run away.
    """
    n = len(t)
    meas_idx = np.searchsorted(t, t_meas)
    meas_at = {}
    for i, m in zip(meas_idx, v_meas):
        if 0 <= i < n:
            meas_at[i] = m

    xf = np.zeros((n, 2)); Pf = np.zeros((n, 2, 2))
    xp = np.zeros((n, 2)); Pp = np.zeros((n, 2, 2))
    Fs = np.zeros((n, 2, 2))
    x = np.array([v_meas[0] if len(v_meas) else 0.0, 0.0])
    P = np.diag([4.0, 0.5])
    R = sig_v ** 2
    for k in range(n):
        dt = t[k] - t[k - 1] if k else 0.0
        F = np.array([[1.0, -dt], [0.0, 1.0]])
        x = F @ x + np.array([a_f[k - 1] * dt if k else 0.0, 0.0])
        P = F @ P @ F.T + np.diag([(sig_a * dt) ** 2, sig_b ** 2 * dt])
        Fs[k], xp[k], Pp[k] = F, x, P
        if k in meas_at:
            S = P[0, 0] + R
            K = P[:, 0] / S
            x = x + K * (meas_at[k] - x[0])
            P = P - np.outer(K, P[0, :])
        xf[k], Pf[k] = x, P

    xs = xf.copy()
    for k in range(n - 2, -1, -1):
        C = Pf[k] @ Fs[k + 1].T @ np.linalg.inv(Pp[k + 1])
        xs[k] = xf[k] + C @ (xs[k + 1] - xp[k + 1])
    return np.maximum(xs[:, 0], 0.0), xs[:, 1]


def _events(t, speed, a_long, a_lat, lat, lon):
    """Notable moments: hard braking/acceleration, sharp turns, stops."""
    ev = []

    def runs(mask, min_s):
        idx = np.flatnonzero(np.diff(np.r_[0, mask.astype(int), 0]))
        for s, e in zip(idx[::2], idx[1::2]):
            if t[e - 1] - t[s] >= min_s:
                yield s, e

    for kind, mask, val, min_s in (
            ("hard brake", a_long < -0.25 * G, a_long, 0.4),
            ("hard accel", a_long > 0.20 * G, a_long, 0.6),
            ("sharp turn", np.abs(a_lat) > 0.30 * G, a_lat, 0.6),
            ("stop", speed < 0.5, speed, 3.0)):
        for s, e in runs(mask, min_s):
            i = s + int(np.argmax(np.abs(val[s:e]))) if kind != "stop" else s
            ev.append({"kind": kind, "t": float(t[i]), "t_end": float(t[e - 1]),
                       "peak": float(val[i]), "lat": float(lat[i]), "lon": float(lon[i])})
    ev.sort(key=lambda e: e["t"])
    return ev


def compute(path, include_dr=True):
    gps = log_parser.read_gps(path, include_dead_reckoning=include_dr)
    if len(gps) < 5:
        raise ValueError(f"{path.name}: not enough GPS fixes ({len(gps)})")
    t_gps = np.array([s.t_us for s in gps]) / 1e6
    lat = np.array([s.lat for s in gps]); lon = np.array([s.lon for s in gps])
    alt = np.array([s.alt for s in gps])
    x, y = (np.array(v) for v in log_parser.to_local_xy(gps))
    v_gps, ok = _gps_speed(t_gps, x, y)

    imu = read_imu(path)
    t_imu, acc, gyro = imu["t"], imu["acc"], imu["gyro"]
    have_imu = len(t_imu) > 100 and t_imu[-1] > t_gps[0] and t_imu[0] < t_gps[-1]

    fwd, lag, r2 = None, 0.0, 0.0
    if have_imu:
        rate = _rate(t_imu)
        grav = _smooth(acc, 60 * rate)              # gravity: 60 s average
        up = grav / np.linalg.norm(grav, axis=1, keepdims=True)
        lin = acc - grav
        # horizontal basis perpendicular to the mean up direction
        u = up.mean(0); u /= np.linalg.norm(u)
        e1 = np.cross(u, [1.0, 0, 0] if abs(u[0]) < 0.9 else [0, 1.0, 0])
        e1 /= np.linalg.norm(e1); e2 = np.cross(u, e1)
        lin_h = lin - (lin * up).sum(1, keepdims=True) * up
        a_h = np.column_stack([lin_h @ e1, lin_h @ e2])
        fwd, lag, r2 = _fit_forward(t_imu, a_h, t_gps, v_gps, ok)
        if fwd is None or r2 < MIN_FIT_R2:
            lag = 0.0       # the lag estimate is meaningless without a fit
        yaw = (gyro * up).sum(1)                    # + = counter-clockwise (left)

    t_gps_c = t_gps + lag                           # latency-corrected fix times
    t0, t1 = t_gps_c[0], t_gps_c[-1]
    grid = np.arange(t0, t1 + 1e-9, 1.0 / OUT_HZ)

    if fwd is not None and r2 >= MIN_FIT_R2:
        source = "imu+gps"
        m = (t_imu >= t0 - 2) & (t_imu <= t1 + 2)
        ti = t_imu[m]
        a_f = _smooth(a_h[m] @ fwd, 0.2 * rate)
        v_imu, bias = _kalman_speed(ti, a_f, t_gps_c[ok], v_gps[ok])
        a_long_imu = _smooth(a_f - bias, 0.5 * rate)
        speed = np.interp(grid, ti, v_imu)
        a_long = np.interp(grid, ti, a_long_imu)
    else:
        source = "gps"
        v_s = _smooth(np.interp(grid, t_gps_c[ok], v_gps[ok]), 3 * OUT_HZ)
        speed = v_s
        a_long = _smooth(np.gradient(v_s, 1.0 / OUT_HZ), 2 * OUT_HZ)

    if source == "imu+gps":
        yaw_s = _smooth(yaw, 0.5 * rate)
        yaw_g = np.interp(grid, t_imu, yaw_s)
        # remove gyro bias using stationary periods, if any
        still = speed < 0.3
        if still.sum() > 2 * OUT_HZ:
            yaw_g = yaw_g - np.median(yaw_g[still])
    else:
        # Sensor not fixed to the vehicle: its gyro says nothing about how the
        # vehicle turns, and GPS heading is too jittery at these speeds to
        # differentiate. Report no lateral data rather than noise.
        yaw_g = np.zeros_like(grid)
    a_lat = speed * yaw_g

    xg = np.interp(grid, t_gps_c, x); yg = np.interp(grid, t_gps_c, y)
    lat_g = np.interp(grid, t_gps_c, lat)
    lon_g = np.interp(grid, t_gps_c, lon)
    alt_g = np.interp(grid, t_gps_c, alt)
    dist = np.r_[0, np.cumsum(np.hypot(np.diff(xg), np.diff(yg)))]

    tr = grid - t0
    return Motion(t=tr, lat=lat_g, lon=lon_g, alt=alt_g, speed=speed,
                  a_long=a_long, a_lat=a_lat, yaw_rate=yaw_g, dist=dist,
                  gps_t=t_gps_c[ok] - t0, gps_speed=v_gps[ok],
                  source=source, fit_r2=float(r2), gps_lag=float(lag),
                  events=_events(tr, speed, a_long, a_lat, lat_g, lon_g))
