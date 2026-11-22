// Stacked, time-synchronised canvas charts.
//
// Each series is drawn from its own (t, y) arrays at full resolution: when a
// pixel column covers many samples it's reduced to first/min/max/last (M4),
// which keeps spikes visible and costs one pass over the visible samples.
// The cursor, hover line and selection live on a separate overlay canvas, so
// moving the playhead never redraws the data.

import { state, on, emit, set, setting } from './store.js';
import { U, axisNum, niceStep, timeStep, clockTick, tplus, fixed, esc } from './format.js';
import { lowerBound } from './analysis.js';

const G = 9.80665;
const PHASE_COLORS = ['#7b88a8', '#ff7a1a', '#ffc53d', '#5ab8ff', '#2dd4bf', '#9aa6c4', '#7b88a8'];
const GUTTER = 58;      // y-axis labels
const RIGHT = 14;
const TOP = 26;         // header row
const BOTTOM_AXIS = 20;

// ------------------------------------------------------------------ chart catalogue

const len = () => ({ unit: U.lenUnit(), k: U.lenK() });
const spd = () => ({ unit: U.speedUnit(), k: U.lenK() });

export const CHARTS = {
  alt: {
    title: 'Altitude', desc: 'Fused altitude above the pad, raw baro and GPS', units: len,
    series: (f, c) => [
      { name: 'Fused', t: f.series.t, y: f.series.u, color: '#ff9f0a', width: 2, area: true },
      c['baro.t'] && f.baroAgl && { name: 'Baro', t: c['baro.t'], y: f.baroAgl, color: '#5ad8ff', width: 1, dash: true },
      c['gps.t'] && f.gpsAgl && { name: 'GPS', t: c['gps.t'], y: f.gpsAgl, color: '#3ddc97', dots: true, small: true, mask: c['gps.fix'] },
    ],
  },
  vel: {
    title: 'Velocity', desc: 'Speed, vertical and horizontal velocity', units: spd,
    series: (f) => [
      { name: 'Speed', t: f.series.t, y: f.series.speed, color: '#5ad8ff', width: 2, area: true },
      { name: 'Vertical', t: f.series.t, y: f.series.vu, color: '#ff9f0a', width: 1.4 },
      { name: 'Horizontal', t: f.series.t, y: f.series.hspeed, color: '#a48bff', width: 1.2 },
    ],
  },
  acc: {
    title: 'Acceleration', desc: 'Specific force along the nose, total and sideways (g)', units: () => ({ unit: 'g', k: 1 }),
    series: (f) => [
      { name: 'Axial', t: f.series.t, y: f.series.gAx, color: '#ff6bb5', width: 1.6 },
      { name: 'Total', t: f.series.t, y: f.series.gTot, color: '#ffd54a', width: 1.1 },
      { name: 'Lateral', t: f.series.t, y: f.series.gLat, color: '#5b8cff', width: 1 },
    ],
    limits: (f) => (isFinite(f.accRangeG) ? [f.accRangeG, -f.accRangeG] : []),
  },
  mach: {
    title: 'Mach', desc: 'Mach number (ISA speed of sound)', units: () => ({ unit: 'M', k: 1 }),
    series: (f) => [{ name: 'Mach', t: f.series.t, y: f.series.mach, color: '#ff6bb5', width: 2, area: true }],
    refLines: [1],
  },
  q: {
    title: 'Dynamic pressure', desc: 'q = ½ρv² (kPa)', units: () => ({ unit: 'kPa', k: 0.001 }),
    series: (f) => [{ name: 'q', t: f.series.t, y: f.series.qdyn, color: '#a48bff', width: 2, area: true }],
  },
  att: {
    title: 'Attitude', desc: 'Tilt of the nose from vertical (°)', units: () => ({ unit: '°', k: 1 }),
    series: (f) => [{ name: 'Tilt', t: f.series.t, y: f.series.tilt, color: '#3ddc97', width: 1.8 }],
    fixedMin: 0,
  },
  heading: {
    title: 'Nose heading', desc: 'Compass direction the nose points (°)', units: () => ({ unit: '°', k: 1 }),
    series: (f) => [{ name: 'Azimuth', t: f.series.t, y: f.series.azim, color: '#2dd4bf', width: 1.2, dots: true, small: true }],
    fixed: [0, 360],
  },
  rates: {
    title: 'Rotation rates', desc: 'Gyro X / Y / Z (°/s)', units: () => ({ unit: '°/s', k: 180 / Math.PI }),
    series: (f, c) => c['imu.t'] ? [
      { name: 'X', t: c['imu.t'], y: c['imu.gx'], color: '#ff5d6c', width: 1 },
      { name: 'Y', t: c['imu.t'], y: c['imu.gy'], color: '#3ddc97', width: 1 },
      { name: 'Z', t: c['imu.t'], y: c['imu.gz'], color: '#5b8cff', width: 1 },
    ] : [],
    limits: (f) => (isFinite(f.gyroRange) ? [f.gyroRange, -f.gyroRange] : []),
  },
  roll: {
    title: 'Roll rate', desc: 'Spin about the nose (rev/s)', units: () => ({ unit: 'rps', k: 1 }),
    series: (f) => [{ name: 'Roll', t: f.series.t, y: f.series.roll, color: '#ffc53d', width: 1.4 }],
  },
  rawacc: {
    title: 'Accelerometer', desc: 'Raw accelerometer X / Y / Z (m/s²)', units: () => ({ unit: 'm/s²', k: 1 }),
    series: (f, c) => c['imu.t'] ? [
      { name: 'X', t: c['imu.t'], y: c['imu.ax'], color: '#ff5d6c', width: 1 },
      { name: 'Y', t: c['imu.t'], y: c['imu.ay'], color: '#3ddc97', width: 1 },
      { name: 'Z', t: c['imu.t'], y: c['imu.az'], color: '#5b8cff', width: 1 },
    ] : [],
  },
  mag: {
    title: 'Magnetometer', desc: 'Raw magnetometer X / Y / Z (µT)', units: () => ({ unit: 'µT', k: 1 }),
    series: (f, c) => c['imu.t'] ? [
      { name: 'X', t: c['imu.t'], y: c['imu.mx'], color: '#ff5d6c', width: 1 },
      { name: 'Y', t: c['imu.t'], y: c['imu.my'], color: '#3ddc97', width: 1 },
      { name: 'Z', t: c['imu.t'], y: c['imu.mz'], color: '#5b8cff', width: 1 },
    ] : [],
  },
  range: {
    title: 'Position', desc: 'Distance from the pad, east and north', units: len,
    series: (f) => [
      { name: 'Range', t: f.series.t, y: f.series.range, color: '#5ad8ff', width: 1.8, area: true },
      { name: 'East', t: f.series.t, y: f.series.e, color: '#ff9f0a', width: 1 },
      { name: 'North', t: f.series.t, y: f.series.n, color: '#3ddc97', width: 1 },
    ],
  },
  pressure: {
    title: 'Pressure', desc: 'Barometer pressure (hPa)', units: () => ({ unit: 'hPa', k: 0.01 }),
    series: (f, c) => c['baro.t'] ? [{ name: 'Pressure', t: c['baro.t'], y: c['baro.p'], color: '#5ad8ff', width: 1.5 }] : [],
  },
  temp: {
    title: 'Temperature', desc: 'IMU and baro sensor temperatures (°C)', units: () => ({ unit: '°C', k: 1 }),
    series: (f, c) => [
      c['baro.t'] && { name: 'Baro', t: c['baro.t'], y: c['baro.temp'], color: '#ff9f0a', width: 1.5 },
      c['imu.t'] && { name: 'IMU', t: c['imu.t'], y: c['imu.temp'], color: '#a48bff', width: 1.2, step: true },
    ],
  },
  gps: {
    title: 'GPS', desc: 'Satellites in use and fix quality', units: () => ({ unit: '', k: 1 }),
    series: (f, c) => c['gps.t'] ? [
      { name: 'Satellites', t: c['gps.t'], y: c['gps.sats'], color: '#3ddc97', width: 1.6, step: true, area: true },
      { name: 'Fix', t: c['gps.t'], y: c['gps.fix'], color: '#ffd54a', width: 1, step: true },
    ] : [],
    fixedMin: 0,
  },
  batt: {
    title: 'Battery', desc: 'Battery voltage (V)', units: () => ({ unit: 'V', k: 0.001 }),
    series: (f, c) => c['batt.t'] ? [{ name: 'Battery', t: c['batt.t'], y: c['batt.v'], color: '#3ddc97', width: 1.8, area: true, skipZero: true }] : [],
  },
};

// ------------------------------------------------------------------ one chart

class Chart {
  constructor(stack, id) {
    this.stack = stack;
    this.id = id;
    this.def = CHARTS[id];
    this.el = document.createElement('div');
    this.el.className = 'chart';
    this.el.innerHTML = `<canvas class="base"></canvas><canvas class="over"></canvas>
      <div class="c-head"><span class="c-title">${esc(this.def.title)}</span><span class="c-leg"></span></div>
      <button class="c-close" title="Remove chart">✕</button>`;
    this.base = this.el.querySelector('.base');
    this.over = this.el.querySelector('.over');
    this.leg = this.el.querySelector('.c-leg');
    this.el.querySelector('.c-close').onclick = () => stack.remove(id);
    this.series = [];
    this.yr = [0, 1];
    this.bindMouse();
  }

  setData(f, cols) {
    this.series = (this.def.series(f, cols) || []).filter(Boolean).filter((s) => s.t && s.y && s.t.length);
    this.limits = this.def.limits ? this.def.limits(f) : [];
    this.leg.innerHTML = this.series.map((s, i) => `<span class="${s.dash ? 'dash' : s.dots ? 'dots' : ''}" style="--sc:${s.color}">${esc(s.name)} <b data-i="${i}">—</b></span>`).join('');
    this.legB = [...this.leg.querySelectorAll('b')];
  }

  size(w, h, dpr) {
    this.w = w; this.h = h; this.dpr = dpr;
    for (const c of [this.base, this.over]) {
      c.width = Math.round(w * dpr); c.height = Math.round(h * dpr);
      c.style.width = w + 'px'; c.style.height = h + 'px';
    }
    this.el.style.setProperty('--ch', h + 'px');
  }

  get plot() {
    const bottom = this.isLast ? BOTTOM_AXIS : 4;
    return { x: GUTTER, y: TOP, w: Math.max(10, this.w - GUTTER - RIGHT), h: Math.max(10, this.h - TOP - bottom) };
  }

  tx(t) { const v = this.stack.view, p = this.plot; return p.x + ((t - v.t0) / (v.t1 - v.t0)) * p.w; }
  xt(x) { const v = this.stack.view, p = this.plot; return v.t0 + ((x - p.x) / p.w) * (v.t1 - v.t0); }
  ty(y) { const p = this.plot; return p.y + p.h - ((y - this.yr[0]) / (this.yr[1] - this.yr[0])) * p.h; }

  // M4 reduction of one series over the visible range: per pixel column first/min/max/last
  reduce(s) {
    const v = this.stack.view, p = this.plot, dpr = this.dpr;
    const t = s.t, y = s.y;
    const cols = Math.max(1, Math.round(p.w * dpr));
    let i0 = Math.max(0, lowerBound(t, v.t0) - 1), i1 = Math.min(t.length, lowerBound(t, v.t1) + 1);
    const N = i1 - i0;
    const out = { raw: N <= cols * 2, i0, i1 };
    let mn = Infinity, mx = -Infinity;
    const mask = s.mask, skipZero = s.skipZero;
    if (out.raw) {
      for (let i = i0; i < i1; i++) {
        const val = y[i];
        if (!isFinite(val) || (mask && !mask[i]) || (skipZero && val === 0)) continue;
        if (val < mn) mn = val; if (val > mx) mx = val;
      }
    } else {
      const F = new Float32Array(cols * 4).fill(NaN);
      const scale = cols / (v.t1 - v.t0);
      for (let i = i0; i < i1; i++) {
        const val = y[i];
        if (!isFinite(val) || (mask && !mask[i]) || (skipZero && val === 0)) continue;
        let c = Math.floor((t[i] - v.t0) * scale);
        if (c < 0 || c >= cols) continue;
        const b = c * 4;
        if (F[b] !== F[b]) { F[b] = val; F[b + 1] = val; F[b + 2] = val; }
        else { if (val < F[b + 1]) F[b + 1] = val; if (val > F[b + 2]) F[b + 2] = val; }
        F[b + 3] = val;
        if (val < mn) mn = val; if (val > mx) mx = val;
      }
      out.F = F; out.cols = cols;
    }
    out.mn = mn; out.mx = mx;
    return out;
  }

  draw() {
    const ctx = this.base.getContext('2d');
    const { w, h, dpr } = this;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    if (!this.series.length) {
      ctx.fillStyle = 'rgba(133,144,178,.5)'; ctx.font = '12px -apple-system, sans-serif'; ctx.textAlign = 'center';
      ctx.fillText('No data for this chart in this log', w / 2, h / 2 + 8);
      return;
    }
    const p = this.plot, f = this.stack.flight;
    const u = this.def.units();
    this.k = u.k; this.unit = u.unit;
    // reduce, then the y range
    const red = this.series.map((s) => this.reduce(s));
    let mn = Infinity, mx = -Infinity;
    for (const r of red) { if (r.mn < mn) mn = r.mn; if (r.mx > mx) mx = r.mx; }
    if (!isFinite(mn)) { mn = 0; mx = 1; }
    mn *= u.k; mx *= u.k;
    if (this.def.fixed) [mn, mx] = this.def.fixed;
    if (this.def.fixedMin != null) mn = Math.min(this.def.fixedMin, mn);
    if (mx - mn < 1e-9) { mn -= 1; mx += 1; }
    const pad = (mx - mn) * 0.08;
    if (!this.def.fixed) { mn -= pad; mx += pad; if (this.def.fixedMin != null && mn < this.def.fixedMin) mn = this.def.fixedMin; }
    this.yr = [mn, mx];

    // phase bands
    const v = this.stack.view;
    for (const b of this.stack.bands) {
      if (b.t1 < v.t0 || b.t0 > v.t1 || b.p === 0 || b.p === 6) continue;
      const x0 = Math.max(p.x, this.tx(b.t0)), x1 = Math.min(p.x + p.w, this.tx(b.t1));
      const g = ctx.createLinearGradient(0, p.y, 0, p.y + p.h);
      g.addColorStop(0, hexA(PHASE_COLORS[b.p], 0.10)); g.addColorStop(1, hexA(PHASE_COLORS[b.p], 0.02));
      ctx.fillStyle = g;
      ctx.fillRect(x0, p.y, x1 - x0, p.h);
    }

    // grid + y labels
    const step = niceStep(mx - mn, Math.max(2, Math.round(p.h / 34)));
    ctx.font = '500 10.5px "SF Mono", ui-monospace, Menlo, monospace';
    ctx.textAlign = 'right'; ctx.textBaseline = 'middle';
    for (let yv = Math.ceil(mn / step) * step; yv <= mx; yv += step) {
      const yy = Math.round(this.ty(yv)) + 0.5;
      ctx.strokeStyle = Math.abs(yv) < step * 1e-6 ? 'rgba(150,170,230,.22)' : 'rgba(150,170,230,.07)';
      ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(p.x, yy); ctx.lineTo(p.x + p.w, yy); ctx.stroke();
      ctx.fillStyle = 'rgba(133,144,178,.85)';
      ctx.fillText(axisNum(yv, step), p.x - 8, yy);
    }
    ctx.save();
    ctx.translate(12, p.y + p.h / 2); ctx.rotate(-Math.PI / 2);
    ctx.textAlign = 'center'; ctx.fillStyle = 'rgba(133,144,178,.55)'; ctx.font = '600 9.5px -apple-system, sans-serif';
    ctx.fillText(u.unit, 0, 0);
    ctx.restore();

    // time grid
    const tstep = timeStep(v.t1 - v.t0, Math.max(3, Math.round(p.w / 95)));
    const ref = f.tLaunch ?? 0;
    ctx.textAlign = 'center'; ctx.textBaseline = 'top';
    for (let tt = Math.ceil((v.t0 - ref) / tstep) * tstep; tt + ref <= v.t1; tt += tstep) {
      const xx = Math.round(this.tx(tt + ref)) + 0.5;
      ctx.strokeStyle = Math.abs(tt) < 1e-9 && f.tLaunch != null ? 'rgba(255,122,26,.35)' : 'rgba(150,170,230,.06)';
      ctx.beginPath(); ctx.moveTo(xx, p.y); ctx.lineTo(xx, p.y + p.h); ctx.stroke();
      if (this.isLast) {
        ctx.fillStyle = 'rgba(133,144,178,.85)';
        ctx.fillText(f.tLaunch != null ? clockTick(tt, tstep) : `${axisNum(tt, tstep)}s`, xx, p.y + p.h + 5);
      }
    }

    // limit / reference lines
    ctx.setLineDash([4, 4]);
    for (const L of this.limits || []) {
      const yy = this.ty(L * u.k);
      if (yy < p.y || yy > p.y + p.h) continue;
      ctx.strokeStyle = 'rgba(255,93,108,.55)';
      ctx.beginPath(); ctx.moveTo(p.x, yy); ctx.lineTo(p.x + p.w, yy); ctx.stroke();
    }
    for (const L of this.def.refLines || []) {
      const yy = this.ty(L);
      if (yy < p.y || yy > p.y + p.h) continue;
      ctx.strokeStyle = 'rgba(255,255,255,.25)';
      ctx.beginPath(); ctx.moveTo(p.x, yy); ctx.lineTo(p.x + p.w, yy); ctx.stroke();
    }
    ctx.setLineDash([]);

    // events
    for (const e of this.stack.events) {
      if (e.t < v.t0 || e.t > v.t1 || e.source !== 'detected' || e.key === 'maxv' || e.key === 'mach') continue;
      const xx = Math.round(this.tx(e.t)) + 0.5;
      ctx.strokeStyle = hexA(e.color, 0.35); ctx.setLineDash([2, 3]);
      ctx.beginPath(); ctx.moveTo(xx, p.y); ctx.lineTo(xx, p.y + p.h); ctx.stroke();
      ctx.setLineDash([]);
    }

    // series
    ctx.save();
    ctx.beginPath(); ctx.rect(p.x, p.y - 2, p.w, p.h + 4); ctx.clip();
    this.series.forEach((s, si) => this.drawSeries(ctx, s, red[si], u.k));
    ctx.restore();
  }

  drawSeries(ctx, s, r, k) {
    const p = this.plot, v = this.stack.view;
    const path = new Path2D();
    let started = false, first = null, lastX = 0;
    const X = (t) => p.x + ((t - v.t0) / (v.t1 - v.t0)) * p.w;
    const Y = (y) => this.ty(y * k);
    if (s.dots) {
      ctx.fillStyle = hexA(s.color, s.small ? 0.8 : 1);
      const rr = s.small ? 1.2 : 1.8;
      if (r.raw) {
        for (let i = r.i0; i < r.i1; i++) {
          const val = s.y[i];
          if (!isFinite(val) || (s.mask && !s.mask[i])) continue;
          ctx.beginPath(); ctx.arc(X(s.t[i]), Y(val), rr, 0, 7); ctx.fill();
        }
      } else {
        const F = r.F, cw = p.w / r.cols;
        for (let c = 0; c < r.cols; c++) {
          const b = c * 4; if (F[b] !== F[b]) continue;
          const xx = p.x + (c + 0.5) * cw;
          ctx.fillRect(xx - 0.6, Y(F[b + 2]), 1.2, Math.max(1.2, Y(F[b + 1]) - Y(F[b + 2])));
        }
      }
      return;
    }
    const pt = (x, y) => { if (!started) { path.moveTo(x, y); started = true; first = x; } else path.lineTo(x, y); lastX = x; };
    let gapT = s.step ? Infinity : estimateGap(s.t);
    if (r.raw) {
      let prevT = null, prevY = null;
      for (let i = r.i0; i < r.i1; i++) {
        const val = s.y[i];
        if (!isFinite(val) || (s.mask && !s.mask[i]) || (s.skipZero && val === 0)) continue;
        const t = s.t[i];
        if (prevT != null && t - prevT > gapT) { started = false; }
        if (s.step && prevY != null) pt(X(t), Y(prevY));
        pt(X(t), Y(val));
        prevT = t; prevY = val;
      }
    } else {
      const F = r.F, cw = p.w / r.cols;
      let gap = 0;
      for (let c = 0; c < r.cols; c++) {
        const b = c * 4;
        if (F[b] !== F[b]) { if (++gap > 6) started = false; continue; }
        gap = 0;
        const xx = p.x + (c + 0.5) * cw;
        pt(xx, Y(F[b])); pt(xx, Y(F[b + 1])); pt(xx, Y(F[b + 2])); pt(xx, Y(F[b + 3]));
      }
    }
    if (!started && first == null) return;
    if (s.area) {
      const area = new Path2D(path);
      const y0 = Math.min(p.y + p.h, Math.max(p.y, this.ty(Math.max(this.yr[0], Math.min(this.yr[1], 0)))));
      area.lineTo(lastX, y0); area.lineTo(first, y0); area.closePath();
      const g = ctx.createLinearGradient(0, p.y, 0, p.y + p.h);
      g.addColorStop(0, hexA(s.color, 0.28)); g.addColorStop(1, hexA(s.color, 0.0));
      ctx.fillStyle = g; ctx.fill(area);
    }
    ctx.lineJoin = 'round'; ctx.lineCap = 'round';
    if (s.width >= 1.4) {
      ctx.strokeStyle = hexA(s.color, 0.18); ctx.lineWidth = s.width + 4; ctx.stroke(path);
    }
    if (s.dash) ctx.setLineDash([5, 4]);
    ctx.strokeStyle = s.color; ctx.lineWidth = s.width || 1.2; ctx.stroke(path);
    ctx.setLineDash([]);
  }

  // overlay: playhead, hover, selection, trim
  drawOver() {
    const ctx = this.over.getContext('2d');
    const { w, h, dpr } = this;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    if (!this.series.length) return;
    const p = this.plot, v = this.stack.view;
    const trim = state.trim;
    if (trim) {
      ctx.fillStyle = 'rgba(3,5,11,.55)';
      const a = this.tx(trim.t0), b = this.tx(trim.t1);
      if (a > p.x) ctx.fillRect(p.x, p.y, Math.min(p.w, a - p.x), p.h);
      if (b < p.x + p.w) ctx.fillRect(Math.max(p.x, b), p.y, p.x + p.w - Math.max(p.x, b), p.h);
      ctx.strokeStyle = 'rgba(61,220,151,.8)'; ctx.lineWidth = 1.5;
      for (const x of [a, b]) if (x >= p.x && x <= p.x + p.w) { ctx.beginPath(); ctx.moveTo(x, p.y); ctx.lineTo(x, p.y + p.h); ctx.stroke(); }
    }
    if (this.sel) {
      const a = Math.min(this.sel.x0, this.sel.x1), b = Math.max(this.sel.x0, this.sel.x1);
      ctx.fillStyle = 'rgba(255,159,10,.10)'; ctx.fillRect(a, p.y, b - a, p.h);
      ctx.strokeStyle = 'rgba(255,159,10,.6)'; ctx.lineWidth = 1;
      ctx.strokeRect(a + 0.5, p.y + 0.5, b - a, p.h - 1);
    }
    const hov = state.hover;
    if (hov != null && hov >= v.t0 && hov <= v.t1) {
      const x = Math.round(this.tx(hov)) + 0.5;
      ctx.strokeStyle = 'rgba(220,230,255,.35)'; ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(x, p.y); ctx.lineTo(x, p.y + p.h); ctx.stroke();
      if (this.hovering) {
        for (const s of this.series) {
          const val = valueAt(s, hov);
          if (!isFinite(val)) continue;
          const y = this.ty(val * this.k);
          if (y < p.y || y > p.y + p.h) continue;
          ctx.fillStyle = '#0b1122'; ctx.beginPath(); ctx.arc(x, y, 4, 0, 7); ctx.fill();
          ctx.strokeStyle = s.color; ctx.lineWidth = 2; ctx.stroke();
        }
      }
    }
    const t = state.t;
    if (t >= v.t0 && t <= v.t1) {
      const x = Math.round(this.tx(t)) + 0.5;
      ctx.strokeStyle = 'rgba(255,159,10,.25)'; ctx.lineWidth = 5;
      ctx.beginPath(); ctx.moveTo(x, p.y); ctx.lineTo(x, p.y + p.h); ctx.stroke();
      ctx.strokeStyle = '#ff9f0a'; ctx.lineWidth = 1.5;
      ctx.beginPath(); ctx.moveTo(x, p.y); ctx.lineTo(x, p.y + p.h); ctx.stroke();
      for (const s of this.series) {
        if (s.dots) continue;
        const val = valueAt(s, t);
        if (!isFinite(val)) continue;
        const y = this.ty(val * this.k);
        if (y < p.y || y > p.y + p.h) continue;
        ctx.fillStyle = s.color; ctx.beginPath(); ctx.arc(x, y, 3, 0, 7); ctx.fill();
      }
    }
  }

  updateLegend(t) {
    if (!this.legB) return;
    this.series.forEach((s, i) => {
      const val = valueAt(s, t) * this.k;
      this.legB[i].textContent = isFinite(val) ? fmtVal(val, this.yr[1] - this.yr[0]) : '—';
    });
  }

  bindMouse() {
    const ov = this.over;
    const local = (e) => { const r = ov.getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top }; };
    ov.addEventListener('mousemove', (e) => {
      const { x } = local(e);
      const p = this.plot;
      if (this.drag) {
        this.sel = { x0: this.drag.x, x1: Math.max(p.x, Math.min(p.x + p.w, x)) };
        this.drawOver();
        return;
      }
      if (x < p.x || x > p.x + p.w) { this.hovering = false; set('hover', null); this.stack.tip(null); return; }
      this.hovering = true;
      const t = this.xt(x);
      set('hover', t);
      this.stack.tip(this, t, e.clientX, e.clientY);
    });
    ov.addEventListener('mouseleave', () => { this.hovering = false; set('hover', null); this.stack.tip(null); });
    ov.addEventListener('mousedown', (e) => {
      if (e.button !== 0) return;
      const { x } = local(e);
      this.drag = { x, t: this.xt(x) };
      const up = (ev) => {
        window.removeEventListener('mouseup', up);
        const d = this.drag; this.drag = null;
        const { x: x1 } = local(ev);
        this.sel = null;
        if (Math.abs(x1 - d.x) > 5) {
          const a = this.xt(Math.min(d.x, x1)), b = this.xt(Math.max(d.x, x1));
          this.stack.setView(a, b, true);
        } else {
          emit('seek', this.xt(d.x));
        }
        this.drawOver();
      };
      window.addEventListener('mouseup', up);
    });
    ov.addEventListener('wheel', (e) => {
      e.preventDefault();
      const { x } = local(e);
      const v = this.stack.view;
      const span = v.t1 - v.t0;
      if (Math.abs(e.deltaX) > Math.abs(e.deltaY) || e.shiftKey) {
        const d = (e.shiftKey ? e.deltaY : e.deltaX) / this.plot.w * span;
        this.stack.setView(v.t0 + d, v.t1 + d, true);
      } else {
        const z = Math.exp(e.deltaY * (e.ctrlKey ? 0.01 : 0.0022));
        const tm = this.xt(x);
        this.stack.setView(tm - (tm - v.t0) * z, tm + (v.t1 - tm) * z, true);
      }
    }, { passive: false });
    ov.addEventListener('dblclick', () => emit('command', 'zoom-toggle'));
  }
}

function estimateGap(t) {
  if (t.length < 3) return Infinity;
  const n = Math.min(200, t.length - 1);
  let s = 0;
  for (let i = 1; i <= n; i++) s += t[i] - t[i - 1];
  return Math.max(1.5, (s / n) * 12);
}

export function valueAt(s, t) {
  const tt = s.t, n = tt.length;
  if (!n || t < tt[0] - 1 || t > tt[n - 1] + 1) return NaN;
  const i = lowerBound(tt, t);
  if (i <= 0) return s.y[0];
  if (i >= n) return s.y[n - 1];
  if (s.step || s.dots) return s.y[i - 1];
  const f = (t - tt[i - 1]) / (tt[i] - tt[i - 1] || 1);
  if (tt[i] - tt[i - 1] > 5) return NaN;
  return s.y[i - 1] + (s.y[i] - s.y[i - 1]) * f;
}

function fmtVal(v, range) {
  const a = Math.abs(range);
  const d = a >= 200 ? 0 : a >= 20 ? 1 : a >= 2 ? 2 : 3;
  return v.toFixed(d);
}

export function hexA(hex, a) {
  const h = hex.replace('#', '');
  const r = parseInt(h.slice(0, 2), 16), g = parseInt(h.slice(2, 4), 16), b = parseInt(h.slice(4, 6), 16);
  return `rgba(${r},${g},${b},${a})`;
}

// ------------------------------------------------------------------ the stack

export class ChartStack {
  constructor(container) {
    this.container = container;
    this.charts = [];
    this.view = { t0: 0, t1: 1 };
    this.bands = [];
    this.events = [];
    this.tipEl = document.createElement('div');
    this.tipEl.className = 'chart-tip';
    document.body.appendChild(this.tipEl);
    this.dirty = true; this.dirtyOver = true;
    new ResizeObserver(() => { this.layout(); }).observe(container);
    on('t', () => { this.dirtyOver = true; this.legendDirty = true; });
    on('hover', () => { this.dirtyOver = true; this.legendDirty = true; });
    on('trim', () => { this.dirtyOver = true; });
    const loop = () => {
      if (this.dirty) { this.dirty = false; for (const c of this.charts) c.draw(); this.dirtyOver = true; this.legendDirty = true; }
      if (this.dirtyOver) { this.dirtyOver = false; for (const c of this.charts) c.drawOver(); }
      if (this.legendDirty) { this.legendDirty = false; const t = state.hover ?? state.t; for (const c of this.charts) c.updateLegend(t); }
      requestAnimationFrame(loop);
    };
    requestAnimationFrame(loop);
  }

  setData(flight, cols) {
    this.flight = flight; this.cols = cols;
    this.events = flight.events || [];
    // phase bands
    const ph = flight.series.phase, t = flight.series.t;
    const bands = [];
    let start = 0;
    for (let i = 1; i <= ph.length; i++) {
      if (i === ph.length || ph[i] !== ph[start]) { bands.push({ t0: t[start], t1: t[Math.min(i, ph.length - 1)], p: ph[start] }); start = i; }
    }
    this.bands = bands;
    for (const c of this.charts) c.setData(flight, cols);
    this.dirty = true;
  }

  setCharts(ids) {
    this.container.innerHTML = '';
    this.charts = ids.filter((id) => CHARTS[id]).map((id) => new Chart(this, id));
    for (const c of this.charts) this.container.appendChild(c.el);
    if (this.flight) for (const c of this.charts) c.setData(this.flight, this.cols);
    this.layout();
  }

  remove(id) {
    const ids = this.charts.map((c) => c.id).filter((x) => x !== id);
    this.setCharts(ids);
    emit('charts-changed', ids);
  }

  layout() {
    const w = this.container.clientWidth;
    const H = this.container.clientHeight;
    if (!w || !H) return;
    const n = Math.max(1, this.charts.length);
    const minH = 118;
    const h = Math.max(minH, Math.floor((H - 6) / n) - 2);
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    this.charts.forEach((c, i) => { c.isLast = i === this.charts.length - 1; c.size(w - 6, c.isLast ? h + BOTTOM_AXIS - 4 : h, dpr); });
    this.dirty = true;
  }

  setView(t0, t1, user = false) {
    const f = this.flight;
    const lo = f ? f.summary.tFirst : 0, hi = f ? f.summary.tLast : 1;
    let span = Math.max(0.05, Math.min(t1 - t0, (hi - lo) * 1.02));
    if (span < 0.05) span = 0.05;
    let a = t0, b = t0 + span;
    if (a < lo - span * 0.01) { a = lo - span * 0.01; b = a + span; }
    if (b > hi + span * 0.01) { b = hi + span * 0.01; a = b - span; }
    this.view = { t0: a, t1: b };
    state.view = this.view;
    this.dirty = true;
    emit('view', this.view, user);
  }

  redraw() { this.dirty = true; }

  tip(chart, t, cx, cy) {
    const el = this.tipEl;
    if (!chart) { el.style.display = 'none'; return; }
    const f = this.flight;
    const rows = chart.series.map((s) => {
      const v = valueAt(s, t) * chart.k;
      return `<div class="row"><span><i style="--sc:${s.color}"></i>${esc(s.name)}</span><b>${isFinite(v) ? fmtVal(v, chart.yr[1] - chart.yr[0]) : '—'} ${esc(chart.unit)}</b></div>`;
    }).join('');
    el.innerHTML = `<div class="tt">${f.tLaunch != null ? tplus(t - f.tLaunch) : `t = ${fixed(t, 2)} s`}</div>${rows}`;
    el.style.display = 'block';
    const r = el.getBoundingClientRect();
    let x = cx + 16, y = cy + 14;
    if (x + r.width > innerWidth - 8) x = cx - r.width - 16;
    if (y + r.height > innerHeight - 8) y = cy - r.height - 14;
    el.style.left = x + 'px'; el.style.top = y + 'px';
  }
}
