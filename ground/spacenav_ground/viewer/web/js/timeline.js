// The overview strip at the bottom: the whole log, with the chart view as a
// brush, the playhead, event pins and (while trimming) the trim handles.

import { state, on, emit, set } from './store.js';
import { timeStep, clockTick, tplus, fixed, shortDur, esc } from './format.js';
import { lowerBound } from './analysis.js';
import { hexA } from './charts.js';

const PHASE_COLORS = ['#7b88a8', '#ff7a1a', '#ffc53d', '#5ab8ff', '#2dd4bf', '#9aa6c4', '#7b88a8'];
const PAD_X = 14;
const AXIS_H = 16;

export class Timeline {
  constructor(canvas) {
    this.c = canvas;
    this.bg = document.createElement('canvas');
    this.tip = document.createElement('div');
    this.tip.className = 'chart-tip';
    document.body.appendChild(this.tip);
    this.dirty = true;
    this.bgDirty = true;
    new ResizeObserver(() => { this.size(); }).observe(canvas.parentElement);
    for (const k of ['t', 'view', 'trim', 'hover']) on(k, () => { this.dirty = true; });
    this.bind();
    const loop = () => { if (this.dirty && this.f) { this.dirty = false; this.draw(); } requestAnimationFrame(loop); };
    requestAnimationFrame(loop);
  }

  setData(f) {
    this.f = f;
    this.t0 = f.summary.tFirst;
    this.t1 = f.summary.tLast;
    this.bgDirty = true; this.dirty = true;
  }

  size() {
    const r = this.c.parentElement.getBoundingClientRect();
    this.w = r.width; this.h = r.height;
    this.dpr = Math.min(2, window.devicePixelRatio || 1);
    for (const c of [this.c, this.bg]) { c.width = Math.round(this.w * this.dpr); c.height = Math.round(this.h * this.dpr); }
    this.bgDirty = true; this.dirty = true;
  }

  x(t) { return PAD_X + ((t - this.t0) / (this.t1 - this.t0 || 1)) * (this.w - 2 * PAD_X); }
  tAt(x) { return this.t0 + ((x - PAD_X) / (this.w - 2 * PAD_X)) * (this.t1 - this.t0); }

  drawBg() {
    const ctx = this.bg.getContext('2d');
    const { w, h, dpr, f } = this;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    const top = 8, bot = h - AXIS_H, ph = bot - top;
    const s = f.series;
    // phase bands
    const P = s.phase, T = s.t;
    let start = 0;
    for (let i = 1; i <= P.length; i++) {
      if (i < P.length && P[i] === P[start]) continue;
      const p = P[start];
      if (p !== 0 && p !== 6 && p !== 5) {
        const a = this.x(T[start]), b = this.x(T[Math.min(i, P.length - 1)]);
        ctx.fillStyle = hexA(PHASE_COLORS[p], 0.16);
        ctx.fillRect(a, top, Math.max(1, b - a), ph);
      }
      start = i;
    }
    // altitude envelope (per pixel column)
    const cols = Math.max(2, Math.round((w - 2 * PAD_X)));
    const mx = new Float32Array(cols).fill(NaN), act = new Float32Array(cols);
    const scale = cols / (this.t1 - this.t0 || 1);
    let hmax = 1;
    for (let i = 0; i < T.length; i++) {
      const c = Math.floor((T[i] - this.t0) * scale);
      if (c < 0 || c >= cols) continue;
      const u = s.u[i];
      if (!(mx[c] >= u)) mx[c] = u;
      const g = Math.abs(s.gTot[i] - 1);
      if (g > act[c]) act[c] = g;
      if (u > hmax) hmax = u;
    }
    // activity (accel deviation from 1 g): the board being handled shows up here
    let amax = 0.5;
    for (let c = 0; c < cols; c++) if (act[c] > amax) amax = act[c];
    amax = Math.min(amax, 12);
    ctx.fillStyle = 'rgba(90,216,255,.28)';
    for (let c = 0; c < cols; c++) {
      const a = Math.min(1, act[c] / amax);
      if (a < 0.02) continue;
      const hh = Math.max(1, Math.sqrt(a) * ph * 0.34);
      ctx.fillRect(PAD_X + c, bot - hh, 1, hh);
    }
    const yOf = (u) => bot - Math.max(0, u) / hmax * (ph - 6);
    const path = new Path2D();
    let started = false, firstX = 0, lastX = 0;
    for (let c = 0; c < cols; c++) {
      if (mx[c] !== mx[c]) continue;
      const xx = PAD_X + c + 0.5, yy = yOf(mx[c]);
      if (!started) { path.moveTo(xx, yy); started = true; firstX = xx; } else path.lineTo(xx, yy);
      lastX = xx;
    }
    if (started) {
      const area = new Path2D(path);
      area.lineTo(lastX, bot); area.lineTo(firstX, bot); area.closePath();
      const g = ctx.createLinearGradient(0, top, 0, bot);
      g.addColorStop(0, 'rgba(255,159,10,.45)'); g.addColorStop(1, 'rgba(255,159,10,.02)');
      ctx.fillStyle = g; ctx.fill(area);
      ctx.strokeStyle = 'rgba(255,180,60,.9)'; ctx.lineWidth = 1.2; ctx.stroke(path);
    }
    // time axis
    const span = this.t1 - this.t0;
    const step = timeStep(span, Math.max(3, Math.round(w / 110)));
    const ref = f.tLaunch ?? this.t0;
    ctx.font = '500 10px "SF Mono", ui-monospace, Menlo, monospace';
    ctx.textAlign = 'center'; ctx.textBaseline = 'top';
    for (let tt = Math.ceil((this.t0 - ref) / step) * step; tt + ref <= this.t1; tt += step) {
      const xx = Math.round(this.x(tt + ref)) + 0.5;
      ctx.strokeStyle = 'rgba(150,170,230,.12)';
      ctx.beginPath(); ctx.moveTo(xx, bot); ctx.lineTo(xx, bot + 4); ctx.stroke();
      ctx.fillStyle = 'rgba(133,144,178,.8)';
      ctx.fillText(f.tLaunch != null ? clockTick(tt, step) : `${Math.round(tt)}s`, xx, bot + 4);
    }
    this.bgDirty = false;
  }

  draw() {
    if (this.bgDirty) this.drawBg();
    const ctx = this.c.getContext('2d');
    const { w, h, dpr, f } = this;
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, this.c.width, this.c.height);
    ctx.drawImage(this.bg, 0, 0);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const top = 8, bot = h - AXIS_H;
    // events
    this.pins = [];
    for (const e of f.events) {
      if (e.key === 'maxv' || e.key === 'mach' || e.key === 'maxq') continue;
      const xx = this.x(e.t);
      this.pins.push({ x: xx, e });
    }
    // de-clutter: pins closer than 7 px collapse (keep detected over logged)
    const shown = [];
    for (const p of this.pins.sort((a, b) => (a.e.source === 'detected' ? -1 : 1) - (b.e.source === 'detected' ? -1 : 1))) {
      if (shown.some((s) => Math.abs(s.x - p.x) < 7)) continue;
      shown.push(p);
    }
    for (const p of shown) {
      ctx.fillStyle = p.e.color;
      ctx.save(); ctx.translate(p.x, top + 4); ctx.rotate(Math.PI / 4);
      ctx.shadowColor = p.e.color; ctx.shadowBlur = 6;
      ctx.fillRect(-3, -3, 6, 6); ctx.restore();
    }
    this.shownPins = shown;
    // view brush
    const v = state.view;
    const a = Math.max(PAD_X - 2, this.x(v.t0)), b = Math.min(w - PAD_X + 2, this.x(v.t1));
    this.brush = { a, b };
    ctx.fillStyle = 'rgba(255,255,255,.05)';
    ctx.fillRect(a, top - 2, Math.max(2, b - a), bot - top + 2);
    ctx.strokeStyle = 'rgba(220,230,255,.5)'; ctx.lineWidth = 1;
    roundRect(ctx, a + 0.5, top - 1.5, Math.max(2, b - a - 1), bot - top + 1, 4); ctx.stroke();
    ctx.fillStyle = 'rgba(220,230,255,.8)';
    for (const x of [a, b]) roundRect(ctx, x - 2, (top + bot) / 2 - 8, 4, 16, 2), ctx.fill();
    // trim
    const tr = state.trim;
    if (tr) {
      const ta = this.x(tr.t0), tb = this.x(tr.t1);
      ctx.fillStyle = 'rgba(3,5,11,.66)';
      ctx.fillRect(0, 0, Math.max(0, ta), h); ctx.fillRect(tb, 0, w - tb, h);
      ctx.strokeStyle = '#3ddc97'; ctx.lineWidth = 2;
      ctx.strokeRect(ta, 2, tb - ta, h - 4);
      for (const [x, side] of [[ta, -1], [tb, 1]]) {
        ctx.fillStyle = '#3ddc97';
        roundRect(ctx, x - 5, h / 2 - 14, 10, 28, 4); ctx.fill();
        ctx.fillStyle = '#04251a';
        ctx.fillRect(x - 1.5, h / 2 - 6, 1, 12); ctx.fillRect(x + 0.5, h / 2 - 6, 1, 12);
      }
      this.trimX = { a: ta, b: tb };
    }
    // playhead
    const x = this.x(state.t);
    ctx.strokeStyle = 'rgba(255,159,10,.3)'; ctx.lineWidth = 6;
    ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, bot); ctx.stroke();
    ctx.strokeStyle = '#ff9f0a'; ctx.lineWidth = 2;
    ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, bot); ctx.stroke();
    ctx.fillStyle = '#ff9f0a';
    ctx.beginPath(); ctx.moveTo(x - 6, 0); ctx.lineTo(x + 6, 0); ctx.lineTo(x, 7); ctx.closePath(); ctx.fill();
    // hover time from the charts
    if (state.hover != null) {
      const hx = this.x(state.hover);
      ctx.strokeStyle = 'rgba(220,230,255,.4)'; ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(hx, top); ctx.lineTo(hx, bot); ctx.stroke();
    }
  }

  bind() {
    const c = this.c;
    const pos = (e) => { const r = c.getBoundingClientRect(); return e.clientX - r.left; };
    let drag = null;
    c.addEventListener('mousedown', (e) => {
      if (!this.f) return;
      const x = pos(e);
      const tr = state.trim;
      if (tr && this.trimX) {
        if (Math.abs(x - this.trimX.a) < 9) drag = { kind: 'trim0' };
        else if (Math.abs(x - this.trimX.b) < 9) drag = { kind: 'trim1' };
      }
      if (!drag && this.brush && e.altKey === false) {
        const { a, b } = this.brush;
        if (Math.abs(x - a) < 6 && b - a > 14) drag = { kind: 'b0' };
        else if (Math.abs(x - b) < 6 && b - a > 14) drag = { kind: 'b1' };
        else if (x > a + 6 && x < b - 6 && e.shiftKey) drag = { kind: 'pan', x, v: { ...state.view } };
      }
      if (!drag) { drag = { kind: 'seek' }; emit('seek', this.tAt(x)); }
      const move = (ev) => {
        const xx = pos(ev), t = Math.max(this.t0, Math.min(this.t1, this.tAt(xx)));
        if (drag.kind === 'seek') emit('seek', t);
        else if (drag.kind === 'trim0') set('trim', { t0: Math.min(t, state.trim.t1 - 0.5), t1: state.trim.t1 });
        else if (drag.kind === 'trim1') set('trim', { t0: state.trim.t0, t1: Math.max(t, state.trim.t0 + 0.5) });
        else if (drag.kind === 'b0') emit('set-view', Math.min(t, state.view.t1 - 0.2), state.view.t1);
        else if (drag.kind === 'b1') emit('set-view', state.view.t0, Math.max(t, state.view.t0 + 0.2));
        else if (drag.kind === 'pan') {
          const dt = this.tAt(xx) - this.tAt(drag.x);
          emit('set-view', drag.v.t0 + dt, drag.v.t1 + dt);
        }
      };
      const up = () => { window.removeEventListener('mousemove', move); window.removeEventListener('mouseup', up); drag = null; };
      window.addEventListener('mousemove', move);
      window.addEventListener('mouseup', up);
    });
    c.addEventListener('mousemove', (e) => {
      if (!this.f) return;
      const x = pos(e);
      let cur = 'pointer';
      if (state.trim && this.trimX && (Math.abs(x - this.trimX.a) < 9 || Math.abs(x - this.trimX.b) < 9)) cur = 'ew-resize';
      else if (this.brush && (Math.abs(x - this.brush.a) < 6 || Math.abs(x - this.brush.b) < 6)) cur = 'ew-resize';
      c.style.cursor = cur;
      const t = this.tAt(x);
      const pin = (this.shownPins || []).find((p) => Math.abs(p.x - x) < 6);
      const f = this.f;
      const when = f.tLaunch != null ? tplus(t - f.tLaunch, false) : `${fixed(t, 1)} s`;
      this.tip.innerHTML = pin ? `<div class="tt">${f.tLaunch != null ? tplus(pin.e.t - f.tLaunch) : fixed(pin.e.t, 2) + ' s'}</div><b style="color:${pin.e.color}">${esc(pin.e.label)}</b>` : `<div class="tt" style="margin:0">${when}</div>`;
      this.tip.style.display = 'block';
      const r = this.tip.getBoundingClientRect();
      this.tip.style.left = Math.min(innerWidth - r.width - 8, e.clientX + 12) + 'px';
      this.tip.style.top = (e.clientY - r.height - 12) + 'px';
    });
    c.addEventListener('mouseleave', () => { this.tip.style.display = 'none'; });
    c.addEventListener('wheel', (e) => {
      e.preventDefault();
      const v = state.view, t = this.tAt(pos(e));
      const z = Math.exp(e.deltaY * 0.003);
      emit('set-view', t - (t - v.t0) * z, t + (v.t1 - t) * z);
    }, { passive: false });
  }
}

function roundRect(ctx, x, y, w, h, r) {
  ctx.beginPath();
  ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath();
}
