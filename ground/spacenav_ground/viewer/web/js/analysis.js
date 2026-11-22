// Flight analysis: everything the viewer shows that isn't a raw sensor value.
//
//  1. Launch detection (accel > N g that the baro confirms with a climb).
//  2. Pad alignment: gravity (and the magnetometer) just before launch give the
//     starting attitude; the gyro bias comes from the same window.
//  3. Attitude: gyro integration (quaternions) through the flight; the
//     accelerometer corrects tilt while the rocket is still (pad, landed) and,
//     gently, under the parachute. Heading is aligned to where GPS says the
//     rocket was when the gyro attitude stops being trusted.
//  4. Trajectory: three Kalman filters (up, east, north) driven by the
//     IMU's world-frame acceleration and corrected by the baro and GPS, then a
//     Rauch-Tung-Striebel smoother run backwards, so gaps (GPS lost during the
//     boost, baro wrong near Mach 1) are bridged from both sides.
//  5. Events and phases: burnout, apogee, deployments, landing, Max-Q, Mach 1.
//
// Runs in a worker (worker.js). Pure functions on typed arrays, no DOM.

const G = 9.80665;
const R_EARTH = 6378137;
const DEG = Math.PI / 180;

export const PHASES = ['pad', 'boost', 'coast', 'descent', 'main', 'landed', 'log'];
export const PH = { pad: 0, boost: 1, coast: 2, descent: 3, main: 4, landed: 5, log: 6 };

// ------------------------------------------------------------------ helpers

function lowerBound(a, x) {
  let lo = 0, hi = a.length;
  while (lo < hi) { const m = (lo + hi) >> 1; if (a[m] < x) lo = m + 1; else hi = m; }
  return lo;
}

function interp(t, tt, yy) {
  const n = tt.length;
  if (!n) return NaN;
  if (t <= tt[0]) return yy[0];
  if (t >= tt[n - 1]) return yy[n - 1];
  const i = lowerBound(tt, t);
  const f = (t - tt[i - 1]) / (tt[i] - tt[i - 1] || 1);
  return yy[i - 1] + (yy[i] - yy[i - 1]) * f;
}

// Values of (tt, yy) at every time in T (both sorted), linear.
function resample(T, tt, yy, out) {
  const n = T.length, m = tt.length;
  out = out || new Float32Array(n);
  if (!m) { out.fill(NaN); return out; }
  let j = 0;
  for (let i = 0; i < n; i++) {
    const t = T[i];
    while (j < m - 1 && tt[j + 1] < t) j++;
    if (t <= tt[0]) out[i] = yy[0];
    else if (j >= m - 1) out[i] = yy[m - 1];
    else { const f = (t - tt[j]) / (tt[j + 1] - tt[j] || 1); out[i] = yy[j] + (yy[j + 1] - yy[j]) * Math.min(1, Math.max(0, f)); }
  }
  return out;
}

function meanIn(tt, yy, t0, t1) {
  let s = 0, n = 0;
  for (let i = lowerBound(tt, t0); i < tt.length && tt[i] <= t1; i++) { const v = yy[i]; if (isFinite(v)) { s += v; n++; } }
  return n ? s / n : NaN;
}

function median(arr) {
  const a = Array.from(arr).filter(isFinite).sort((x, y) => x - y);
  return a.length ? a[a.length >> 1] : NaN;
}

function medianDt(t) {
  if (!t || t.length < 3) return NaN;
  const n = Math.min(t.length - 1, 4000), step = Math.max(1, Math.floor((t.length - 1) / n));
  const d = [];
  for (let i = 1; i < t.length; i += step) d.push(t[i] - t[i - 1]);
  return median(d);
}

function norm3(x, y, z) { return Math.sqrt(x * x + y * y + z * z); }

// ISA atmosphere (geopotential approx.), up to 47 km; T in K, p in Pa.
export function isa(hMsl) {
  const h = Math.max(-500, hMsl);
  if (h < 11000) { const T = 288.15 - 0.0065 * h; return { T, p: 101325 * Math.pow(T / 288.15, 5.25588) }; }
  if (h < 20000) { const T = 216.65; return { T, p: 22632.1 * Math.exp(-0.000157688 * (h - 11000)) }; }
  if (h < 32000) { const T = 216.65 + 0.001 * (h - 20000); return { T, p: 5474.89 * Math.pow(216.65 / T, 34.1632) }; }
  const T = Math.min(270.65, 228.65 + 0.0028 * (h - 32000));
  return { T, p: 868.019 * Math.pow(228.65 / T, 12.2011) };
}

// ------------------------------------------------------------------ quaternions [w,x,y,z], body -> world (ENU)

function qmul(a, b) {
  return [
    a[0] * b[0] - a[1] * b[1] - a[2] * b[2] - a[3] * b[3],
    a[0] * b[1] + a[1] * b[0] + a[2] * b[3] - a[3] * b[2],
    a[0] * b[2] - a[1] * b[3] + a[2] * b[0] + a[3] * b[1],
    a[0] * b[3] + a[1] * b[2] - a[2] * b[1] + a[3] * b[0],
  ];
}

function qrot(q, v) {   // q v q*
  const [w, x, y, z] = q;
  const tx = 2 * (y * v[2] - z * v[1]), ty = 2 * (z * v[0] - x * v[2]), tz = 2 * (x * v[1] - y * v[0]);
  return [v[0] + w * tx + (y * tz - z * ty), v[1] + w * ty + (z * tx - x * tz), v[2] + w * tz + (x * ty - y * tx)];
}

function qrotInv(q, v) { return qrot([q[0], -q[1], -q[2], -q[3]], v); }

function matToQuat(m) {   // row-major 3x3
  const tr = m[0] + m[4] + m[8];
  let w, x, y, z;
  if (tr > 0) { const s = Math.sqrt(tr + 1) * 2; w = 0.25 * s; x = (m[7] - m[5]) / s; y = (m[2] - m[6]) / s; z = (m[3] - m[1]) / s; }
  else if (m[0] > m[4] && m[0] > m[8]) { const s = Math.sqrt(1 + m[0] - m[4] - m[8]) * 2; w = (m[7] - m[5]) / s; x = 0.25 * s; y = (m[1] + m[3]) / s; z = (m[2] + m[6]) / s; }
  else if (m[4] > m[8]) { const s = Math.sqrt(1 + m[4] - m[0] - m[8]) * 2; w = (m[2] - m[6]) / s; x = (m[1] + m[3]) / s; y = 0.25 * s; z = (m[5] + m[7]) / s; }
  else { const s = Math.sqrt(1 + m[8] - m[0] - m[4]) * 2; w = (m[3] - m[1]) / s; x = (m[2] + m[6]) / s; y = (m[5] + m[7]) / s; z = 0.25 * s; }
  const n = Math.hypot(w, x, y, z) || 1;
  return [w / n, x / n, y / n, z / n];
}

function unit(v) { const n = Math.hypot(v[0], v[1], v[2]) || 1; return [v[0] / n, v[1] / n, v[2] / n]; }
function cross(a, b) { return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]; }
function dot(a, b) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; }

// Rotation taking body vectors b1 (primary), b2 to world w1, w2 (TRIAD).
function triad(b1, b2, w1, w2) {
  const r1 = unit(b1), s1 = unit(w1);
  const r2 = unit(cross(r1, b2)), s2 = unit(cross(s1, w2));
  const r3 = cross(r1, r2), s3 = cross(s1, s2);
  // M = S R^T
  const m = new Array(9);
  for (let i = 0; i < 3; i++) for (let j = 0; j < 3; j++) m[i * 3 + j] = s1[i] * r1[j] + s2[i] * r2[j] + s3[i] * r3[j];
  return matToQuat(m);
}

function qz(angle) { return [Math.cos(angle / 2), 0, 0, Math.sin(angle / 2)]; }

// ------------------------------------------------------------------ Kalman filter + RTS smoother, state [pos, vel]

// T: times; acc: input acceleration per step (applied from step k-1 to k);
// qs: process noise sigma (m/s^2) per step; meas: [{t, z, s}] with s = sigma
// (NaN or <=0 = skip). Returns smoothed {x, v} (Float64Array).
function kalmanRts(T, acc, qs, meas, x0, opt = {}) {
  const n = T.length;
  const xf = new Float64Array(2 * n), xp = new Float64Array(2 * n);
  const Pf = new Float64Array(3 * n), Pp = new Float64Array(3 * n);
  let x = x0 ?? 0, v = 0, p11 = opt.p0 ?? 100, p12 = 0, p22 = opt.pv0 ?? 25;
  const ptr = meas.map(() => 0);
  const gate = opt.gate ?? 0;              // reject innovations beyond gate*sigma (0 = never)
  const reacq = opt.reacquire ?? 60;
  const rej = meas.map(() => 0);
  const accepted = opt.accepted ? meas.map((m) => new Uint8Array(m.t.length)) : null;
  for (let k = 0; k < n; k++) {
    if (k > 0) {
      const dt = T[k] - T[k - 1];
      if (dt > 0) {
        const a = acc ? acc[k - 1] : 0, q = qs[k - 1] * qs[k - 1];
        x += v * dt + 0.5 * a * dt * dt;
        v += a * dt;
        const dt2 = dt * dt;
        const n11 = p11 + 2 * dt * p12 + dt2 * p22 + q * dt2 * dt2 / 4;
        const n12 = p12 + dt * p22 + q * dt2 * dt / 2;
        const n22 = p22 + q * dt2;
        p11 = n11; p12 = n12; p22 = n22;
      }
    }
    xp[2 * k] = x; xp[2 * k + 1] = v; Pp[3 * k] = p11; Pp[3 * k + 1] = p12; Pp[3 * k + 2] = p22;
    const tk = T[k];
    for (let s = 0; s < meas.length; s++) {
      const m = meas[s];
      let j = ptr[s];
      while (j < m.t.length && m.t[j] <= tk) {
        const sig = m.s[j];
        if (sig > 0 && (k === 0 || m.t[j] > T[k - 1] - 1e-9)) {
          const off = m.t[j] - tk;               // <= 0: the measurement is slightly in the past
          const y = m.z[j] - (x + v * off);
          // H = [1, off]
          const h1 = p11 + off * p12, h2 = p12 + off * p22;
          const S = h1 + off * h2 + sig * sig;
          let ok = true;
          if (gate > 0 && y * y > gate * gate * S) {
            rej[s]++;
            if (rej[s] >= reacq) { p11 += y * y; p22 += 100; rej[s] = 0; ok = true; }
            else ok = false;
          } else rej[s] = 0;
          if (ok) {
            // after a re-acquire p11/p22 grew: recompute the gain from the current P
            const g1 = p11 + off * p12, g2 = p12 + off * p22;
            const S2 = g1 + off * g2 + sig * sig;
            const k1 = g1 / S2, k2 = g2 / S2;
            const y2 = m.z[j] - (x + v * off);
            x += k1 * y2; v += k2 * y2;
            p11 -= k1 * g1; p12 -= k1 * g2; p22 -= k2 * g2;
            if (accepted) accepted[s][j] = 1;
          }
        }
        j++;
      }
      ptr[s] = j;
    }
    xf[2 * k] = x; xf[2 * k + 1] = v; Pf[3 * k] = p11; Pf[3 * k + 1] = p12; Pf[3 * k + 2] = p22;
  }
  // RTS: xs_k = xf_k + C (xs_{k+1} - xp_{k+1}),  C = Pf_k F^T Pp_{k+1}^-1
  const xs = new Float64Array(n), vs = new Float64Array(n);
  xs[n - 1] = xf[2 * n - 2]; vs[n - 1] = xf[2 * n - 1];
  for (let k = n - 2; k >= 0; k--) {
    const dt = Math.max(0, T[k + 1] - T[k]);
    const a11 = Pf[3 * k], a12 = Pf[3 * k + 1], a22 = Pf[3 * k + 2];
    // Pf F^T, F = [[1, dt],[0, 1]]
    const b11 = a11 + a12 * dt, b12 = a12, b21 = a12 + a22 * dt, b22 = a22;
    const c11 = Pp[3 * k + 3], c12 = Pp[3 * k + 4], c22 = Pp[3 * k + 5];
    const det = c11 * c22 - c12 * c12;
    if (!(Math.abs(det) > 1e-18)) { xs[k] = xf[2 * k]; vs[k] = xf[2 * k + 1]; continue; }
    const i11 = c22 / det, i12 = -c12 / det, i22 = c11 / det;
    const C11 = b11 * i11 + b12 * i12, C12 = b11 * i12 + b12 * i22;
    const C21 = b21 * i11 + b22 * i12, C22 = b21 * i12 + b22 * i22;
    const d1 = xs[k + 1] - xp[2 * k + 2], d2 = vs[k + 1] - xp[2 * k + 3];
    xs[k] = xf[2 * k] + C11 * d1 + C12 * d2;
    vs[k] = xf[2 * k + 1] + C21 * d1 + C22 * d2;
  }
  return { x: xs, v: vs, accepted };
}

// ------------------------------------------------------------------ the analysis

export function analyse(cols, head, opts = {}) {
  const t0p = performance.now();
  const timing = {};
  let tMark = t0p;
  const mark = (k) => { const now = performance.now(); timing[k] = Math.round(now - tMark); tMark = now; };
  const o = { mounting: 'auto', heading: 'auto', declination: 0, baroTrust: 100, gpsMinSats: 5, launchG: 3, ...opts };
  const notes = [];
  const S = (name) => { const t = cols[`${name}.t`]; return t && t.length ? t : null; };
  const imuT = S('imu'), baroT = S('baro'), gpsT = S('gps'), battT = S('batt');
  const has = { imu: !!imuT && imuT.length > 50, baro: !!baroT && baroT.length > 20, gps: !!gpsT && gpsT.length > 2, batt: !!battT };

  // ---- full-rate time base: IMU samples (fastest), else baro, else GPS
  const T = has.imu ? imuT : has.baro ? baroT : has.gps ? gpsT : null;
  if (!T) return { empty: true, notes: ['This log has no sensor data.'] };
  const n = T.length;
  const tFirst = Math.min(T[0], has.baro ? baroT[0] : Infinity, has.gps ? gpsT[0] : Infinity);
  const tLast = Math.max(T[n - 1], has.baro ? baroT[baroT.length - 1] : -Infinity, has.gps ? gpsT[gpsT.length - 1] : -Infinity);
  const dtI = medianDt(T) || 0.02;

  const ax = has.imu ? cols['imu.ax'] : new Float32Array(n);
  const ay = has.imu ? cols['imu.ay'] : new Float32Array(n);
  const az = has.imu ? cols['imu.az'] : new Float32Array(n).fill(G);
  const gx = has.imu ? cols['imu.gx'] : new Float32Array(n);
  const gy = has.imu ? cols['imu.gy'] : new Float32Array(n);
  const gz = has.imu ? cols['imu.gz'] : new Float32Array(n);
  const fmag = new Float32Array(n);
  for (let i = 0; i < n; i++) { const a = ax[i], b = ay[i], c = az[i]; fmag[i] = Math.sqrt(a * a + b * b + c * c); }

  // ---- sensor saturation (values pinned at the top of the range)
  function satLevel(arr, minLevel) {
    let mx = 0;
    for (let i = 0; i < arr.length; i++) { const a = arr[i] < 0 ? -arr[i] : arr[i]; if (a > mx) mx = a; }
    if (mx < minLevel) return Infinity;
    let c = 0;
    const lvl = mx * 0.997;
    for (let i = 0; i < arr.length && c < 4; i++) if (arr[i] >= lvl || arr[i] <= -lvl) c++;
    return c >= 4 ? lvl : Infinity;
  }
  const accSat = has.imu ? [satLevel(ax, 7 * G), satLevel(ay, 7 * G), satLevel(az, 7 * G)] : [Infinity, Infinity, Infinity];
  const gyrSat = has.imu ? [satLevel(gx, 8), satLevel(gy, 8), satLevel(gz, 8)] : [Infinity, Infinity, Infinity];
  const satA = new Uint8Array(n), satG = new Uint8Array(n);
  let nSatA = 0;
  if (has.imu) {
    const [a0, a1, a2] = accSat, [g0, g1, g2] = gyrSat;
    for (let i = 0; i < n; i++) {
      if (Math.abs(ax[i]) >= a0 || Math.abs(ay[i]) >= a1 || Math.abs(az[i]) >= a2) { satA[i] = 1; nSatA++; }
      if (Math.abs(gx[i]) >= g0 || Math.abs(gy[i]) >= g1 || Math.abs(gz[i]) >= g2) satG[i] = 1;
    }
  }
  const accRange = Math.min(...accSat), gyrRange = Math.min(...gyrSat);
  mark('prep');

  const baroAlt = has.baro ? cols['baro.alt'] : null;
  const gpsLat = has.gps ? cols['gps.lat'] : null, gpsLon = has.gps ? cols['gps.lon'] : null;
  const gpsAlt = has.gps ? cols['gps.alt'] : null, gpsFix = has.gps ? cols['gps.fix'] : null, gpsSats = has.gps ? cols['gps.sats'] : null;
  const gpsGood = (i) => gpsFix[i] > 0 && gpsFix[i] !== 6 && gpsSats[i] >= o.gpsMinSats && Math.abs(gpsLat[i]) > 1e-6;

  // ---- launch: a burst above launchG that the baro (or GPS) confirms with a climb
  const loggedEvents = (head.events || []).map((e) => ({ ...e, source: 'logged' }));
  const logLaunch = loggedEvents.find((e) => e.kind === 'event' && e.name === 'LAUNCH');
  let tL = null;
  const flights = [];
  if (has.imu) {
    const thr = o.launchG * G;
    const minRun = Math.max(3, Math.round(0.06 / dtI));
    let run = 0;
    for (let i = 0; i < n; i++) {
      if (fmag[i] > thr) { run++; continue; }
      if (run >= minRun) {
        const s = i - run, ts = T[s];
        let gain = NaN;
        if (has.baro) {
          const before = meanIn(baroT, baroAlt, ts - 2, ts - 0.2);
          const rise = meanIn(baroT, baroAlt, ts + 3, ts + 6) - before;
          if (rise > 20) {
            let mx = -Infinity;
            for (let j = lowerBound(baroT, ts + 1); j < baroT.length && baroT[j] < ts + 400; j += 4) if (baroAlt[j] > mx) mx = baroAlt[j];
            gain = mx - before;
          }
        } else if (has.gps) {
          const a0 = meanIn(gpsT, gpsAlt, ts - 5, ts - 0.5);
          let mx = -Infinity;
          for (let j = lowerBound(gpsT, ts); j < gpsT.length && gpsT[j] < ts + 200; j++) if (gpsGood(j) && gpsAlt[j] > mx) mx = gpsAlt[j];
          if (mx - a0 > 30) gain = mx - a0;
        } else if (run * dtI > 0.5) gain = 0;
        if (isFinite(gain) && !flights.some((f) => Math.abs(f.t - ts) < 60)) {
          let k = s;
          while (k > 0 && T[k] > ts - 1 && fmag[k - 1] > 1.3 * G) k--;
          flights.push({ t: T[k], gain });
        }
      }
      run = 0;
    }
  }
  if (logLaunch) flights.unshift({ t: logLaunch.t, gain: Infinity, logged: true });
  if (flights.length) {
    tL = flights.reduce((a, b) => (b.gain > a.gain ? b : a)).t;
    if (flights.length > 1) notes.push(`${flights.length} launch-like events in this log; showing the highest flight.`);
  }
  const isFlight = tL != null;
  mark('launch');

  // ---- pad window and references
  const padA = isFlight ? [tL - 12, tL - 0.6] : [tFirst, tFirst + 8];
  const pad = { t0: padA[0], t1: padA[1] };
  const meanImu = (arr) => (has.imu ? meanIn(T, arr, padA[0], padA[1]) : NaN);
  let fPad = [meanImu(ax), meanImu(ay), meanImu(az)];
  if (!isFinite(fPad[0]) || norm3(...fPad) < 0.3 * G) fPad = [0, 0, G];
  const bias = has.imu ? [meanImu(gx), meanImu(gy), meanImu(gz)].map((b) => (isFinite(b) && Math.abs(b) < 0.2 ? b : 0)) : [0, 0, 0];
  const mPad = has.imu ? [meanImu(cols['imu.mx']), meanImu(cols['imu.my']), meanImu(cols['imu.mz'])] : [NaN, NaN, NaN];
  pad.baro = has.baro ? meanIn(baroT, baroAlt, padA[0], padA[1]) : NaN;
  if (!isFinite(pad.baro) && has.baro) pad.baro = baroAlt[0];
  if (!isFinite(pad.baro)) pad.baro = 0;
  pad.pressure = has.baro ? meanIn(baroT, cols['baro.p'], padA[0], padA[1]) : NaN;

  let lat0 = NaN, lon0 = NaN, alt0 = NaN;
  if (has.gps) {
    let sl = 0, so = 0, sa = 0, c = 0;
    const add = (i) => { sl += gpsLat[i]; so += gpsLon[i]; sa += gpsAlt[i]; c++; };
    const g0 = isFlight ? tL - 60 : tFirst, g1 = isFlight ? tL - 1 : tFirst + 30;
    for (let i = 0; i < gpsT.length; i++) if (gpsT[i] >= g0 && gpsT[i] <= g1 && gpsGood(i)) add(i);
    if (!c) for (let i = 0; i < gpsT.length && c < 10; i++) if (gpsGood(i) && (!isFlight || gpsT[i] < tL)) add(i);
    if (!c) for (let i = 0; i < gpsT.length && c < 10; i++) if (gpsFix[i] > 0 && Math.abs(gpsLat[i]) > 1e-6) add(i);
    if (c) { lat0 = sl / c; lon0 = so / c; alt0 = sa / c; }
  }
  const metaPad = head.meta && head.meta.pad;
  if (isFlight && metaPad && metaPad.gps_alt != null && isFinite(metaPad.gps_alt)) alt0 = metaPad.gps_alt;
  pad.lat = lat0; pad.lon = lon0; pad.msl = isFinite(alt0) ? alt0 : 0;
  const hasPos = isFinite(lat0);
  const kLat = R_EARTH * DEG, kLon = R_EARTH * DEG * Math.cos((lat0 || 0) * DEG);

  // ---- nose axis
  const AX = { '+X': [1, 0, 0], '-X': [-1, 0, 0], '+Y': [0, 1, 0], '-Y': [0, -1, 0], '+Z': [0, 0, 1], '-Z': [0, 0, -1] };
  let nose = AX[o.mounting];
  let mountingSource = 'setting';
  if (!nose) {
    let ref = fPad;
    mountingSource = 'gravity on the pad';
    if (isFlight && has.imu) {
      const b = [meanIn(T, ax, tL, tL + 0.3), meanIn(T, ay, tL, tL + 0.3), meanIn(T, az, tL, tL + 0.3)];
      if (norm3(...b) > 2 * G) { ref = b; mountingSource = 'thrust direction'; }
    }
    const k = [0, 1, 2].reduce((a, b) => (Math.abs(ref[b]) > Math.abs(ref[a]) ? b : a), 0);
    nose = [0, 0, 0]; nose[k] = Math.sign(ref[k]) || 1;
  }
  const noseLabel = `${(nose[0] + nose[1] + nose[2]) > 0 ? '+' : '−'}${nose[0] ? 'X' : nose[1] ? 'Y' : 'Z'}`;
  const side = nose[0] ? [0, 1, 0] : [1, 0, 0];   // heading reference without a magnetometer
  mark('pad');

  // ---- attitude (full rate)
  const magOk = isFinite(mPad[0]) && norm3(...mPad) > 8 && norm3(...mPad) < 150;
  const up = [0, 0, 1];
  const decl = (o.declination || 0) * DEG;
  const padQuat = (useMag) => (useMag && magOk ? triad(unit(fPad), mPad, up, [Math.sin(decl), Math.cos(decl), 0]) : triad(unit(fPad), side, up, [0, 1, 0]));
  const wantMag = o.heading === 'mag' || o.heading === 'auto';
  const q0 = padQuat(wantMag);
  let headingSource = wantMag && magOk ? 'magnetometer (uncalibrated)' : `north = body ${side[0] ? 'X' : 'Y'} on the pad`;

  const Q = new Float32Array(4 * n);
  function integrate(gainFn, qPad, tReset) {
    let q = padQuat(false);
    if (has.imu) {
      const f0 = [meanIn(T, ax, T[0], T[0] + 1), meanIn(T, ay, T[0], T[0] + 1), meanIn(T, az, T[0], T[0] + 1)];
      if (norm3(...f0) > 0.5 * G) q = triad(unit(f0), side, up, [0, 1, 0]);
    }
    let reset = tReset != null;
    let qw = q[0], qx = q[1], qy = q[2], qzz = q[3];
    const b0 = bias[0], b1 = bias[1], b2 = bias[2];
    for (let i = 0; i < n; i++) {
      if (reset && T[i] >= tReset) { qw = qPad[0]; qx = qPad[1]; qy = qPad[2]; qzz = qPad[3]; reset = false; }
      else if (i > 0 && has.imu) {
        const dt = T[i] - T[i - 1];
        if (dt > 0 && dt < 0.25) {
          let wx = 0.5 * (gx[i] + gx[i - 1]) - b0, wy = 0.5 * (gy[i] + gy[i - 1]) - b1, wz = 0.5 * (gz[i] + gz[i - 1]) - b2;
          const kp = gainFn(i);
          if (kp > 0) {
            const fm = fmag[i];
            if (fm > 0.3 * G) {
              const a0 = ax[i] / fm, a1 = ay[i] / fm, a2 = az[i] / fm;
              const v0 = 2 * (qx * qzz - qw * qy), v1 = 2 * (qy * qzz + qw * qx), v2 = 1 - 2 * (qx * qx + qy * qy);
              wx += kp * (a1 * v2 - a2 * v1); wy += kp * (a2 * v0 - a0 * v2); wz += kp * (a0 * v1 - a1 * v0);
            }
          }
          const wn = Math.sqrt(wx * wx + wy * wy + wz * wz);
          if (wn * dt > 1e-12) {
            const c = Math.cos(wn * dt / 2), s = Math.sin(wn * dt / 2) / wn;
            const bx = wx * s, by = wy * s, bz = wz * s;
            const nw = qw * c - qx * bx - qy * by - qzz * bz;
            const nx = qw * bx + qx * c + qy * bz - qzz * by;
            const ny = qw * by - qx * bz + qy * c + qzz * bx;
            const nz = qw * bz + qx * by - qy * bx + qzz * c;
            const nn = 1 / Math.sqrt(nw * nw + nx * nx + ny * ny + nz * nz);
            qw = nw * nn; qx = nx * nn; qy = ny * nn; qzz = nz * nn;
          }
        }
      }
      Q[4 * i] = qw; Q[4 * i + 1] = qx; Q[4 * i + 2] = qy; Q[4 * i + 3] = qzz;
    }
  }
  const quasiStatic = (i, tol) => Math.abs(fmag[i] - G) < tol * G && Math.abs(gx[i]) + Math.abs(gy[i]) + Math.abs(gz[i]) < 0.6;
  const tPadEnd = isFlight ? padA[1] : null;
  let tGyroSat = Infinity;
  if (isFlight) for (let i = lowerBound(T, tL); i < n; i++) if (satG[i]) { tGyroSat = T[i]; break; }
  integrate((i) => {
    if (!isFlight) return quasiStatic(i, 0.08) ? 1.5 : 0.05;
    if (T[i] < tPadEnd) return quasiStatic(i, 0.08) ? 1.5 : 0;
    return T[i] > tGyroSat && Math.abs(fmag[i] - G) < 0.5 * G ? 0.4 : 0;
  }, q0, tPadEnd);
  mark('attitude1');

  // ---- fusion base: full rate in the flight window, 10 Hz elsewhere
  function makeBase(w0, w1) {
    const k = Math.max(1, Math.round(0.1 / dtI));
    if (k === 1 || (!isFlight && n < 160000)) return null;
    const idx = [];
    for (let i = 0; i < n; i++) if ((T[i] >= w0 && T[i] <= w1) || i % k === 0) idx.push(i);
    if (idx[idx.length - 1] !== n - 1) idx.push(n - 1);
    return Uint32Array.from(idx);
  }
  let B, TB, nb;
  const aE = [], aN = [], aU = [];   // world accel at the base (filled by worldAccel)
  function setBase(w0, w1) {
    B = makeBase(w0, w1);
    if (B) { nb = B.length; TB = new Float64Array(nb); for (let j = 0; j < nb; j++) TB[j] = T[B[j]]; }
    else { nb = n; TB = T; }
    aE.length = 0;
  }
  const bi = (j) => (B ? B[j] : j);
  let AE, AN, AU;
  function worldAccel() {
    AE = new Float32Array(nb); AN = new Float32Array(nb); AU = new Float32Array(nb);
    for (let j = 0; j < nb; j++) {
      const i = bi(j);
      const w = Q[4 * i], x = Q[4 * i + 1], y = Q[4 * i + 2], z = Q[4 * i + 3];
      const vx = ax[i], vy = ay[i], vz = az[i];
      const tx = 2 * (y * vz - z * vy), ty = 2 * (z * vx - x * vz), tz = 2 * (x * vy - y * vx);
      AE[j] = vx + w * tx + (y * tz - z * ty);
      AN[j] = vy + w * ty + (z * tx - x * tz);
      AU[j] = has.imu ? vz + w * tz + (x * ty - y * tx) - G : 0;
    }
  }
  setBase(isFlight ? tL - 30 : Infinity, isFlight ? Math.min(tLast, tL + 1800) : -Infinity);
  worldAccel();

  // ---- vertical channel
  const baroAgl = has.baro ? new Float32Array(baroT.length) : null;
  if (has.baro) for (let i = 0; i < baroT.length; i++) baroAgl[i] = baroAlt[i] - pad.baro;
  const gpsAgl = has.gps ? new Float32Array(gpsT.length) : null;
  if (has.gps) for (let i = 0; i < gpsT.length; i++) gpsAgl[i] = gpsAlt[i] - pad.msl;

  let tAttEnd = tGyroSat, tLandRef = null;
  let accU, qsU;
  function buildVertical(tAtt) {
    accU = new Float32Array(nb); qsU = new Float32Array(nb);
    for (let j = 0; j < nb; j++) {
      const t = TB[j], i = bi(j);
      if (has.imu && isFlight && t >= tL - 25 && t < tAtt) {
        accU[j] = AU[j];
        qsU[j] = satA[i] ? 90 : t >= tL - 1 ? 0.6 + 0.025 * fmag[i] : 0.35;
      } else {
        accU[j] = 0;
        qsU[j] = !isFlight || t < tL ? 1.0 : tLandRef != null && t > tLandRef + 2 ? 0.8 : 3.5;
      }
    }
  }
  // GPS receivers' navigation filters lag badly under high acceleration: fixes
  // from launch until the speed is low again aren't used.
  let gpsLock = [Infinity, -Infinity];
  function setGpsLock(ref) {
    if (!isFlight) return;
    const { t, v } = ref;
    let iPeak = lowerBound(t, tL);
    for (let i = iPeak; i < t.length && t[i] < tL + 120; i++) if (Math.abs(v[i]) > Math.abs(v[iPeak])) iPeak = i;
    let j = iPeak;
    while (j < t.length - 1 && Math.abs(v[j]) > 0.8 * o.baroTrust) j++;
    gpsLock = [tL - 0.2, t[j] + 2];
  }
  function vertMeas(ref) {
    const meas = [];
    if (has.baro) {
      const s = new Float32Array(baroT.length);
      let lockUntil = -Infinity, k = 0;
      for (let i = 0; i < baroT.length; i++) {
        const t = baroT[i];
        let sp = 0;
        if (ref) { while (k < ref.t.length - 1 && ref.t[k + 1] <= t) k++; sp = Math.abs(ref.v[k]); }
        if (isFlight && sp > o.baroTrust && t > tL - 1) lockUntil = t + 1.5;
        s[i] = t < lockUntil ? NaN : 0.5 + 0.002 * Math.abs(baroAgl[i]);
      }
      meas.push({ t: baroT, z: baroAgl, s });
    }
    if (has.gps) {
      const s = new Float32Array(gpsT.length);
      for (let i = 0; i < gpsT.length; i++) {
        if (!gpsGood(i) || (gpsT[i] > gpsLock[0] && gpsT[i] < gpsLock[1])) { s[i] = NaN; continue; }
        const sats = gpsSats[i];
        s[i] = (has.baro ? 9 : 4) * (sats >= 8 ? 1 : sats >= 6 ? 1.6 : 2.6);
      }
      meas.push({ t: gpsT, z: gpsAgl, s });
    }
    return meas;
  }
  const h0 = has.baro ? baroAgl[0] : has.gps ? gpsAgl[0] : 0;
  const runVertical = (ref) => {
    const r = kalmanRts(TB, has.imu ? accU : null, qsU, vertMeas(ref), h0, { gate: ref ? 10 : 8, reacquire: ref ? 30 : 40 });
    r.t = TB;
    return r;
  };
  buildVertical(tAttEnd);
  let vert = runVertical(null);
  if (isFlight) { setGpsLock(vert); vert = runVertical({ t: TB, v: vert.v }); }
  mark('vertical1');

  // ---- events from the vertical solution
  let tApo = null, hApo = NaN, tLand = null;
  const burns = [], deploys = [];
  if (isFlight) {
    const H = vert.x, VZ = vert.v;
    const fB = (j) => fmag[bi(j)];
    const jL = lowerBound(TB, tL);
    let jA = jL;
    const jMax = lowerBound(TB, tL + 3600);
    for (let j = jL; j < Math.min(nb, jMax); j++) if (H[j] > H[jA]) jA = j;
    tApo = TB[jA]; hApo = H[jA];
    // thrust segments: axial specific force above 1.5 g
    const fax = (j) => { const i = bi(j); return ax[i] * nose[0] + ay[i] * nose[1] + az[i] * nose[2]; };
    let seg = null;
    for (let j = jL; j < jA; j++) {
      if (fax(j) > 1.5 * G) { if (!seg) seg = { j0: j }; seg.j1 = j; }
      else if (seg && TB[j] - TB[seg.j1] > 0.15) { if (TB[seg.j1] - TB[seg.j0] > 0.08) burns.push(seg); seg = null; }
    }
    if (seg && TB[seg.j1] - TB[seg.j0] > 0.08) burns.push(seg);
    if (!burns.length) burns.push({ j0: jL, j1: Math.min(nb - 1, jL + 5) });
    for (const b of burns) {
      let j = b.j1;
      while (j < jA && fax(j) > 0) j++;   // burnout: the axial force turns negative (drag)
      b.tStart = TB[b.j0]; b.tEnd = TB[j];
    }
    burns[0].tStart = tL;
    // deployments: |f| spikes from just before apogee
    const spikes = [];
    for (let j = lowerBound(TB, tApo - 3); j < nb && TB[j] < tApo + 1800; j++) {
      if (fB(j) > 4 * G) {
        let k = j, best = j;
        while (k < nb && TB[k] < TB[j] + 1.5) { if (fB(k) > fB(best)) best = k; k++; }
        spikes.push(best);
        j = k;
      }
    }
    const meanVz = (a, b) => { let s = 0, c = 0; for (let j = lowerBound(TB, a); j < nb && TB[j] < b; j += 3) { s += VZ[j]; c++; } return c ? s / c : NaN; };
    for (const j of spikes) {
      const t = TB[j];
      if (!deploys.length) { if (t < tApo + 90) deploys.push({ j, t, g: fB(j) / G }); continue; }
      const before = -meanVz(t - 10, t - 2), after = -meanVz(t + 3, t + 10);
      if (before > 6 && after > 2 && after < 0.65 * before && t - deploys[deploys.length - 1].t > 5) deploys.push({ j, t, g: fB(j) / G });
      if (deploys.length >= 3) break;
    }
    // landing: still for 5 s after the last deployment
    const tSearch = Math.max(tApo + 2, deploys.length ? deploys[deploys.length - 1].t : tApo);
    for (let j = lowerBound(TB, tSearch); j < nb; j += 5) {
      if (Math.abs(VZ[j]) > 0.8) continue;
      const t = TB[j], k = lowerBound(TB, t + 5);
      if (k >= nb) break;
      let still = true;
      for (let m = j; m < k; m += 5) if (Math.abs(VZ[m]) > 0.8) { still = false; break; }
      if (!still || H[j] - H[k] > 2.5) continue;
      let best = j;
      for (let m = lowerBound(TB, t - 4); m < Math.min(nb, lowerBound(TB, t + 1)); m++) if (fB(m) > fB(best)) best = m;
      tLand = fB(best) > 1.8 * G ? TB[best] : t;
      break;
    }
    if (tLand == null) notes.push('No landing found: the log may end before touchdown.');
    tAttEnd = Math.min(tGyroSat, deploys.length ? deploys[0].t : tApo + 3);
  }
  mark('events');

  // ---- attitude pass 2 (gentle accelerometer correction under the chute and after landing)
  if (isFlight) {
    const tChute = deploys.length ? deploys[0].t : tApo + 3;
    integrate((i) => {
      const t = T[i];
      if (t < tPadEnd) return quasiStatic(i, 0.08) ? 1.5 : 0;
      if (tLand != null && t > tLand + 2) return quasiStatic(i, 0.1) ? 1.5 : 0.1;
      if (t < tChute && t < tGyroSat) return 0;
      return Math.abs(fmag[i] - G) < 0.6 * G ? 0.5 : 0;
    }, q0, tPadEnd);
    // the final base: full rate from 30 s before launch to 30 s after landing
    setBase(tL - 30, (tLand ?? Math.min(tLast, tL + 1800)) + 30);
    worldAccel();
  }
  mark('attitude2');

  // ---- heading: rotate the ascent so the IMU path ends where GPS puts the rocket
  let headingRot = 0;
  if (isFlight && hasPos && has.imu && (o.heading === 'auto' || o.heading === 'gps')) {
    const jL = lowerBound(TB, tL), jE = Math.min(nb - 1, lowerBound(TB, tAttEnd));
    let pe = 0, pn = 0, ve = 0, vn = 0;
    for (let j = jL + 1; j <= jE; j++) {
      const dt = TB[j] - TB[j - 1];
      if (dt <= 0 || dt > 0.25) continue;
      pe += ve * dt + 0.5 * AE[j - 1] * dt * dt; pn += vn * dt + 0.5 * AN[j - 1] * dt * dt;
      ve += AE[j - 1] * dt; vn += AN[j - 1] * dt;
    }
    const gE = (i) => (gpsLon[i] - lon0) * kLon, gN = (i) => (gpsLat[i] - lat0) * kLat;
    let target = null;
    let se = 0, sn = 0, c = 0;
    for (let i = lowerBound(gpsT, Math.max(tL + 2, gpsLock[1])); i < gpsT.length && gpsT[i] <= tAttEnd; i++) {
      if (!gpsGood(i)) continue;
      const e = gE(i), nn = gN(i);
      if (Math.hypot(e, nn) > 30) { se += e; sn += nn; c++; }
    }
    if (c >= 3) target = { e: se / c, n: sn / c, how: 'fixes during the ascent' };
    if (!target) {
      const pts = [];
      for (let i = lowerBound(gpsT, tAttEnd); i < gpsT.length && gpsT[i] < tAttEnd + 90 && pts.length < 15; i++) if (gpsGood(i)) pts.push([gpsT[i], gE(i), gN(i)]);
      if (pts.length >= 4) {
        const mt = pts.reduce((s, p) => s + p[0], 0) / pts.length;
        const me = pts.reduce((s, p) => s + p[1], 0) / pts.length, mn = pts.reduce((s, p) => s + p[2], 0) / pts.length;
        let stt = 0, ste = 0, stn = 0;
        for (const p of pts) { stt += (p[0] - mt) ** 2; ste += (p[0] - mt) * (p[1] - me); stn += (p[0] - mt) * (p[2] - mn); }
        const be = stt ? ste / stt : 0, bn = stt ? stn / stt : 0;
        target = { e: me + be * (tAttEnd - mt), n: mn + bn * (tAttEnd - mt), how: 'drift extrapolated back to deployment' };
      }
    }
    if (target && Math.hypot(pe, pn) > 40 && Math.hypot(target.e, target.n) > 40) {
      headingRot = Math.atan2(pe * target.n - pn * target.e, pe * target.e + pn * target.n);
      const rw = Math.cos(headingRot / 2), rz = Math.sin(headingRot / 2);
      for (let i = lowerBound(T, tPadEnd); i < n; i++) {
        const w = Q[4 * i], x = Q[4 * i + 1], y = Q[4 * i + 2], z = Q[4 * i + 3];
        Q[4 * i] = rw * w - rz * z; Q[4 * i + 1] = rw * x - rz * y; Q[4 * i + 2] = rw * y + rz * x; Q[4 * i + 3] = rw * z + rz * w;
      }
      worldAccel();
      headingSource = `GPS-aligned (${target.how}), ${Math.round(headingRot / DEG)}° from the ${wantMag && magOk ? 'magnetometer' : 'pad reference'}`;
    } else if (o.heading === 'gps') {
      notes.push('GPS heading alignment needs GPS fixes away from the pad soon after the ascent; none here.');
    }
  }
  mark('heading');

  // ---- final vertical solution on the final base
  if (isFlight) {
    tLandRef = tLand;
    const prev = { t: vert.t, v: vert.v };
    buildVertical(tAttEnd);
    setGpsLock(prev);
    vert = runVertical(prev);
  }
  mark('vertical2');

  // ---- horizontal channels
  let E = new Float64Array(nb), Nn = new Float64Array(nb), VE = new Float64Array(nb), VN = new Float64Array(nb);
  let gpsE = null, gpsN = null;
  if (hasPos) {
    gpsE = new Float32Array(gpsT.length); gpsN = new Float32Array(gpsT.length);
    const gs = new Float32Array(gpsT.length);
    for (let i = 0; i < gpsT.length; i++) {
      gpsE[i] = (gpsLon[i] - lon0) * kLon; gpsN[i] = (gpsLat[i] - lat0) * kLat;
      const f = gpsFix[i], sats = gpsSats[i];
      if (f === 0 || Math.abs(gpsLat[i]) < 1e-6 || (gpsT[i] > gpsLock[0] && gpsT[i] < gpsLock[1])) gs[i] = NaN;
      else if (f === 6) gs[i] = 25;
      else if (sats < o.gpsMinSats) gs[i] = sats >= 4 ? 30 : NaN;
      else gs[i] = sats >= 8 ? 2.5 : sats >= 6 ? 4 : 7;
    }
    const accE = new Float32Array(nb), accN = new Float32Array(nb), qsH = new Float32Array(nb);
    for (let j = 0; j < nb; j++) {
      const t = TB[j], i = bi(j);
      if (has.imu && isFlight && t >= tL - 25 && t < tAttEnd) { accE[j] = AE[j]; accN[j] = AN[j]; qsH[j] = satA[i] ? 45 : t >= tL ? 0.8 + 0.03 * fmag[i] : 0.3; }
      else qsH[j] = isFlight && t > tL && (tLand == null || t < tLand) ? 1.2 : 0.6;
    }
    const re = kalmanRts(TB, accE, qsH, [{ t: gpsT, z: gpsE, s: gs }], 0, { gate: 8, reacquire: 6 });
    const rn = kalmanRts(TB, accN, qsH, [{ t: gpsT, z: gpsN, s: gs }], 0, { gate: 8, reacquire: 6 });
    E = re.x; VE = re.v; Nn = rn.x; VN = rn.v;
  }
  mark('horizontal');

  // ---- derived series on the base
  const f32 = (src) => Float32Array.from(src);
  const qB = new Float32Array(4 * nb);
  for (let j = 0; j < nb; j++) { const i = bi(j); qB[4 * j] = Q[4 * i]; qB[4 * j + 1] = Q[4 * i + 1]; qB[4 * j + 2] = Q[4 * i + 2]; qB[4 * j + 3] = Q[4 * i + 3]; }
  const out = { t: Float64Array.from(TB), e: f32(E), n: f32(Nn), u: f32(vert.x), ve: f32(VE), vn: f32(VN), vu: f32(vert.v), q: qB };
  const speed = new Float32Array(nb), hspeed = new Float32Array(nb), mach = new Float32Array(nb), qdyn = new Float32Array(nb);
  const tilt = new Float32Array(nb), azim = new Float32Array(nb), roll = new Float32Array(nb), gAx = new Float32Array(nb), gLat = new Float32Array(nb), gTot = new Float32Array(nb);
  const range = new Float32Array(nb), msl = new Float32Array(nb), sA = new Uint8Array(nb), sG = new Uint8Array(nb);
  // Air pressure from the fused altitude (the measured one is wrong exactly
  // where it matters, near Mach 1), scaled so it matches the pad's.
  const kP = isFinite(pad.pressure) && pad.pressure > 1000 ? pad.pressure / isa(pad.msl).p : 1;
  for (let j = 0; j < nb; j++) {
    const i = bi(j);
    const hs = Math.hypot(VE[j], VN[j]), sp = Math.hypot(hs, vert.v[j]);
    hspeed[j] = hs; speed[j] = sp;
    const hm = vert.x[j] + pad.msl;
    msl[j] = hm;
    let Tk, pa;
    if (hm < 11000) { Tk = 288.15 - 0.0065 * Math.max(-500, hm); pa = 101325 * Math.pow(Tk / 288.15, 5.25588); }
    else { const a = isa(hm); Tk = a.T; pa = a.p; }
    mach[j] = sp / Math.sqrt(401.87 * Tk);
    qdyn[j] = 0.5 * (pa * kP / (287.05 * Tk)) * sp * sp;
    const w = qB[4 * j], x = qB[4 * j + 1], y = qB[4 * j + 2], z = qB[4 * j + 3];
    const vx = nose[0], vy = nose[1], vz = nose[2];
    const tx = 2 * (y * vz - z * vy), ty = 2 * (z * vx - x * vz), tz = 2 * (x * vy - y * vx);
    const nwx = vx + w * tx + (y * tz - z * ty), nwy = vy + w * ty + (z * tx - x * tz), nwz = vz + w * tz + (x * ty - y * tx);
    tilt[j] = Math.acos(Math.max(-1, Math.min(1, nwz))) / DEG;
    azim[j] = ((Math.atan2(nwx, nwy) / DEG) + 360) % 360;
    roll[j] = has.imu ? ((gx[i] - bias[0]) * nose[0] + (gy[i] - bias[1]) * nose[1] + (gz[i] - bias[2]) * nose[2]) / (2 * Math.PI) : 0;
    const fa = ax[i] * nose[0] + ay[i] * nose[1] + az[i] * nose[2];
    gAx[j] = fa / G; gTot[j] = fmag[i] / G;
    gLat[j] = Math.sqrt(Math.max(0, fmag[i] * fmag[i] - fa * fa)) / G;
    range[j] = Math.hypot(E[j], Nn[j]);
    sA[j] = satA[i]; sG[j] = satG[i];
  }
  Object.assign(out, { speed, hspeed, mach, qdyn, tilt, azim, roll, gAx, gLat, gTot, range, msl, satA: sA, satG: sG });
  mark('derived');

  // ---- phases
  const phase = new Uint8Array(nb);
  if (isFlight) {
    const tMain = deploys.length > 1 ? deploys[deploys.length - 1].t : null;
    for (let j = 0; j < nb; j++) {
      const t = TB[j];
      let p = PH.pad;
      if (t >= tL) {
        p = PH.coast;
        for (const b of burns) if (t >= b.tStart && t < b.tEnd) { p = PH.boost; break; }
        if (t >= tApo) p = tMain && t >= tMain ? PH.main : PH.descent;
        if (tLand != null && t >= tLand) p = PH.landed;
      }
      phase[j] = p;
    }
  } else phase.fill(PH.log);
  out.phase = phase;

  // ---- events
  const C = { launch: '#ff7a1a', burnout: '#ffc53d', apogee: '#ffffff', deploy: '#5ab8ff', main: '#2dd4bf', land: '#b6c2e0', maxq: '#a48bff', mach: '#ff6bb5', maxv: '#5ad8ff', logged: '#8590b2', fault: '#ff5d6c' };
  const at = (t) => Math.min(nb - 1, lowerBound(TB, t));
  const ev = [];
  if (isFlight) {
    ev.push({ t: tL, key: 'launch', label: 'Launch', icon: 'rocket', color: C.launch, source: 'detected' });
    burns.forEach((b, k) => {
      if (k > 0) ev.push({ t: b.tStart, key: 'ignition', label: `Ignition ${k + 1}`, icon: 'flame', color: C.launch, source: 'detected' });
      ev.push({ t: b.tEnd, key: 'burnout', label: burns.length > 1 ? `Burnout ${k + 1}` : 'Burnout', icon: 'flame', color: C.burnout, source: 'detected', vals: { burn: b.tEnd - b.tStart } });
    });
    const jL = at(tL), jA = at(tApo);
    let jV = jL, jQ = jL;
    for (let j = jL; j < jA; j++) { if (speed[j] > speed[jV]) jV = j; if (qdyn[j] > qdyn[jQ]) jQ = j; }
    ev.push({ t: TB[jV], key: 'maxv', label: 'Max speed', icon: 'speed', color: C.maxv, source: 'detected', vals: { speed: speed[jV], mach: mach[jV] } });
    if (qdyn[jQ] > 2000) ev.push({ t: TB[jQ], key: 'maxq', label: 'Max-Q', icon: 'gauge', color: C.maxq, source: 'detected', vals: { q: qdyn[jQ] } });
    let sup = false;
    for (let j = jL; j < jA; j++) {
      if (!sup && mach[j] >= 1) { sup = true; ev.push({ t: TB[j], key: 'mach', label: 'Mach 1', icon: 'speed', color: C.mach, source: 'detected', detail: 'supersonic' }); }
      else if (sup && mach[j] < 1) { sup = false; ev.push({ t: TB[j], key: 'mach', label: 'Subsonic', icon: 'speed', color: C.mach, source: 'detected', detail: 'back below Mach 1' }); }
    }
    ev.push({ t: tApo, key: 'apogee', label: 'Apogee', icon: 'apogee', color: C.apogee, source: 'detected', vals: { h: hApo } });
    deploys.forEach((d, k) => {
      const main = deploys.length > 1 && k === deploys.length - 1;
      ev.push({ t: d.t, key: main ? 'main' : 'deploy', label: main ? 'Main deploy' : deploys.length > 1 ? 'Drogue deploy' : 'Deployment', icon: 'parachute', color: main ? C.main : C.deploy, source: 'detected', vals: { g: d.g, h: vert.x[at(d.t)] } });
    });
    if (tLand != null) ev.push({ t: tLand, key: 'land', label: 'Landing', icon: 'land', color: C.land, source: 'detected', vals: { range: range[at(tLand)] } });
  }
  for (const e of loggedEvents) {
    const bad = e.kind === 'fault' || (e.name || '').startsWith('FAULT');
    ev.push({ t: e.t, key: bad ? 'fault' : 'logged', label: e.label || e.name || e.kind, icon: bad ? 'alert' : 'info', color: bad ? C.fault : C.logged, source: 'logged', detail: e.raw });
  }
  ev.sort((a, b) => a.t - b.t);

  // ---- summary
  const summary = { isFlight, tFirst, tLast, duration: tLast - tFirst };
  if (isFlight) {
    const jL = at(tL), jA = at(tApo), jEnd = tLand != null ? at(tLand) : nb - 1;
    let jV = jL, jG = jL, jQ = jL, jT = jL, jR = jL, jVz = jL;
    for (let j = jL; j < jA; j++) {
      if (speed[j] > speed[jV]) jV = j;
      if (qdyn[j] > qdyn[jQ]) jQ = j;
      if (tilt[j] > tilt[jT] && TB[j] < tAttEnd) jT = j;
      if (vert.v[j] > vert.v[jVz]) jVz = j;
    }
    for (let j = jL; j < jEnd; j++) { if (gTot[j] > gTot[jG]) jG = j; if (Math.abs(roll[j]) > Math.abs(roll[jR]) && TB[j] < tAttEnd) jR = j; }
    let descent = NaN;
    if (tLand != null) {
      const ta = deploys.length ? deploys[deploys.length - 1].t + 5 : tApo + 10;
      if (tLand - ta > 10) descent = (interp(ta, TB, vert.x) - interp(tLand - 3, TB, vert.x)) / (tLand - 3 - ta);
    }
    let rawBaroMax = NaN, gpsMax = NaN;
    const tEndF = tLand ?? tL + 600;
    if (has.baro) for (let i = lowerBound(baroT, tL); i < baroT.length && baroT[i] < tEndF; i++) if (!(baroAgl[i] <= rawBaroMax)) rawBaroMax = baroAgl[i];
    if (has.gps) for (let i = lowerBound(gpsT, tL); i < gpsT.length && gpsT[i] < tEndF; i++) if (gpsGood(i) && !(gpsAgl[i] <= gpsMax)) gpsMax = gpsAgl[i];
    const gaps = [];
    if (has.gps) {
      let last = tL;
      for (let i = lowerBound(gpsT, tL); i < gpsT.length && gpsT[i] <= tEndF; i++) {
        if (!gpsGood(i)) continue;
        if (gpsT[i] - last > 3.5) gaps.push([last, gpsT[i]]);
        last = gpsT[i];
      }
    }
    const satSecs = nSatA * dtI;
    Object.assign(summary, {
      tLaunch: tL, tApogee: tApo, tLand, apogee: hApo, apogeeMsl: hApo + pad.msl, timeToApogee: tApo - tL,
      maxSpeed: speed[jV], tMaxSpeed: TB[jV], maxMach: mach[jV], maxVz: vert.v[jVz],
      maxG: gTot[jG], tMaxG: TB[jG], phaseMaxG: phase[jG], accSaturated: nSatA > 0 && isFinite(accRange), accRangeG: accRange / G,
      maxQ: qdyn[jQ], tMaxQ: TB[jQ], maxTilt: tilt[jT], maxRoll: roll[jR],
      burnTime: burns.reduce((s, b) => s + (b.tEnd - b.tStart), 0), burns: burns.length, coastTime: tApo - burns[burns.length - 1].tEnd,
      descentRate: descent, flightTime: tLand != null ? tLand - tL : NaN,
      landing: tLand != null ? { e: E[jEnd], n: Nn[jEnd], range: range[jEnd], bearing: ((Math.atan2(E[jEnd], Nn[jEnd]) / DEG) + 360) % 360, lat: lat0 + Nn[jEnd] / kLat, lon: lon0 + E[jEnd] / kLon, h: vert.x[jEnd] } : null,
      deploys: deploys.map((d) => ({ t: d.t, g: d.g, h: vert.x[at(d.t)] })),
      rawBaroMax, gpsMax, gpsGaps: gaps, gyroSaturated: isFinite(tGyroSat), tGyroSat: isFinite(tGyroSat) ? tGyroSat : null, gyroRange: gyrRange,
    });
    if (summary.accSaturated) notes.push(`The accelerometer was pinned at its ±${(accRange / G).toFixed(0)} g limit for ${satSecs.toFixed(1)} s, so the boost was harder than the log shows. The trajectory fills that in from the baro after burnout.`);
    if (summary.gyroSaturated) notes.push(`The gyro reached its ${(gyrRange * 180 / Math.PI).toFixed(0)}°/s limit at T+${(tGyroSat - tL).toFixed(1)} s; the attitude after that leans on the accelerometer and is approximate.`);
    if (isFinite(rawBaroMax) && rawBaroMax > hApo + 50) notes.push(`The raw baro peaked at ${rawBaroMax.toFixed(0)} m during the boost: that's the pressure disturbance near Mach 1, not altitude. The fused apogee ignores it.`);
    if (gaps.length) notes.push(`GPS had no fix for ${gaps.map((g) => `${(g[1] - g[0]).toFixed(0)} s`).join(', ')} during the flight, starting T+${(gaps[0][0] - tL).toFixed(0)} s; the path there comes from the IMU and baro.`);
  }
  if (has.batt) {
    const v = cols['batt.v'];
    let mn = Infinity, mx = -Infinity;
    for (let i = 0; i < v.length; i++) if (v[i] > 0) { if (v[i] < mn) mn = v[i]; if (v[i] > mx) mx = v[i]; }
    summary.battery = { first: v[0], last: v[v.length - 1], min: mn, max: mx };
  }
  const rates = {};
  for (const [k, tt] of [['imu', imuT], ['baro', baroT], ['gps', gpsT], ['batt', battT]]) if (tt && tt.length > 2) rates[k] = 1 / medianDt(tt);
  summary.rates = rates;
  mark('summary');

  // ---- decimated 3D path (indices into the base)
  const keep = [];
  const tA = isFlight ? tL - 3 : -Infinity, tB2 = isFlight ? (tLand ?? tL + 1200) + 3 : -Infinity;
  let last = -1;
  for (let j = 0; j < nb; j++) {
    const t = TB[j];
    if (t >= tA && t <= tB2) { if (last < 0 || t - TB[last] >= 0.015) { keep.push(j); last = j; } continue; }
    if (last < 0 || t - TB[last] >= 2 || Math.hypot(E[j] - E[last], Nn[j] - Nn[last], vert.x[j] - vert.x[last]) > 1.5) { keep.push(j); last = j; }
  }
  if (keep[keep.length - 1] !== nb - 1) keep.push(nb - 1);

  const timeInfo = head.meta && head.meta.time;
  return {
    isFlight, notes, pad, nose, noseLabel, mountingSource, headingSource, headingRot: headingRot / DEG,
    tLaunch: tL, tApogee: tApo, tLand, tAttEnd: isFinite(tAttEnd) ? tAttEnd : null, hApogee: hApo,
    burns: burns.map((b) => ({ t0: b.tStart, t1: b.tEnd })), deploys: deploys.map((d) => d.t),
    events: ev, summary, series: out, pathIdx: Uint32Array.from(keep),
    baroAgl, gpsAgl, gpsE, gpsN,
    utc0: timeInfo ? timeInfo.unix - timeInfo.t : null,
    accRangeG: accRange / G, gyroRange: gyrRange,
    origin: { lat: lat0, lon: lon0, kLat, kLon, hasPos },
    ms: Math.round(performance.now() - t0p), timing, baseSize: nb, fullSize: n,
  };
}

export { lowerBound, interp };
