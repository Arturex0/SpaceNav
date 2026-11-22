// HUD over the 3D view and the sidebar tabs (Live, Summary, Events, Log).

import { state, on, emit, setting } from './store.js';
import { U, num, fixed, signed, tplus, dur, utc, latlon, bearing, bytes, esc, dist, len, speed, dateStr } from './format.js';
import { lowerBound } from './analysis.js';
import { icon } from './icons.js';

const $ = (id) => document.getElementById(id);
const PHASE_NAME = ['PAD', 'BOOST', 'COAST', 'DESCENT', 'MAIN', 'LANDED', 'LOG'];
const PHASE_VAR = ['--ph-pad', '--ph-boost', '--ph-coast', '--ph-descent', '--ph-main', '--ph-landed', '--ph-pad'];
const FIX = { 0: 'no fix', 1: 'GPS', 2: 'DGPS', 4: 'RTK', 5: 'RTK float', 6: 'dead reckoning' };

function at(S, t) {
  const T = S.t, n = T.length;
  const i = lowerBound(T, t);
  if (i <= 0) return { i: 0, j: 0, f: 0 };
  if (i >= n) return { i: n - 1, j: n - 1, f: 0 };
  return { i: i - 1, j: i, f: (t - T[i - 1]) / (T[i] - T[i - 1] || 1) };
}
const lerp = (arr, a) => arr[a.i] + (arr[a.j] - arr[a.i]) * a.f;
function nearest(tArr, t) { if (!tArr || !tArr.length) return -1; const i = lowerBound(tArr, t); if (i <= 0) return 0; if (i >= tArr.length) return tArr.length - 1; return t - tArr[i - 1] < tArr[i] - t ? i - 1 : i; }
function prevIdx(tArr, t) { if (!tArr || !tArr.length) return -1; const i = lowerBound(tArr, t + 1e-9); return Math.max(0, i - 1); }

export class Hud {
  constructor() {
    this.adi = $('adi');
    this.dirty = true;
    on('t', () => { this.dirty = true; });
    const loop = () => { if (this.dirty && state.flight) { this.dirty = false; this.update(); } requestAnimationFrame(loop); };
    requestAnimationFrame(loop);
    document.querySelectorAll('#sideTabs button').forEach((b) => b.addEventListener('click', () => this.tab(b.dataset.tab)));
    $('clockLabel').parentElement.addEventListener('click', () => emit('command', 'cycle-clock'));
  }

  tab(name) {
    document.querySelectorAll('#sideTabs button').forEach((b) => b.classList.toggle('on', b.dataset.tab === name));
    for (const k of ['live', 'summary', 'events', 'info']) $(`tab-${k}`).classList.toggle('hidden', k !== name);
    this.curTab = name;
    this.dirty = true;
  }

  setFlight(f, log) {
    this.f = f; this.log = log;
    this.rollAngle = 0; this.rollT = null;
    this.buildLive();
    this.buildSummary();
    this.buildEvents();
    this.buildInfo();
    this.dirty = true;
  }

  // ------------------------------------------------------------------ live tab

  buildLive() {
    const f = this.f;
    const card = (id, title, ic, cc, body) => `<div class="card" id="${id}" style="--cc:${cc}"><div class="card-h"><div class="card-t">${icon(ic)}${title}</div><div class="card-x" data-x></div></div>${body}</div>`;
    const kv = (rows) => `<div class="kv">${rows.map(([k, id]) => `<span>${k}</span><b id="${id}">—</b>`).join('')}</div>`;
    $('tab-live').innerHTML = [
      card('cAlt', 'Altitude', 'apogee', 'var(--accent)', `<div class="big-read"><b id="lAlt">0</b><u id="lAltU">m</u><em id="lAltMsl"></em></div>
        <div class="gauge"><span id="lAltG" style="width:0"></span></div><div class="gauge-scale"><span>pad</span><span id="lApoLab">apogee</span></div>
        <canvas class="spark" id="sparkAlt"></canvas>`),
      card('cVel', 'Velocity', 'speed', 'var(--cyan)', `<div class="big-read"><b id="lSpd">0</b><u id="lSpdU">m/s</u><em id="lMach">M 0.00</em></div>
        ${kv([['Vertical', 'lVz'], ['Horizontal', 'lVh'], ['Flight path', 'lFpa']])}`),
      card('cAcc', 'Acceleration', 'accel', 'var(--pink)', `<div class="big-read"><b id="lAx">0.0</b><u>g axial</u><em id="lSat"></em></div>
        <div class="gauge"><span id="lAccG" style="--gc1:#ff6bb5;--gc2:#ffd54a;width:0"></span></div><div class="gauge-scale"><span>−5 g</span><span>0</span><span>+20 g</span></div>
        ${kv([['Total', 'lAt'], ['Lateral', 'lAl']])}`),
      card('cAtt', 'Attitude', 'compass', 'var(--green)', kv([['Tilt from vertical', 'lTilt'], ['Nose heading', 'lHdg'], ['Roll rate', 'lRoll'], ['Rotation rate', 'lRot']])),
      card('cAir', 'Air', 'wind', 'var(--violet)', kv([['Dynamic pressure', 'lQ'], ['Static pressure', 'lP'], ['Baro temperature', 'lBt']])),
      card('cPos', 'Position', 'pin', 'var(--teal)', kv([['From the pad', 'lRange'], ['Bearing', 'lBrg'], ['Coordinates', 'lLL']])),
      card('cGps', 'GPS', 'satellite', 'var(--green)', kv([['Fix', 'lFix'], ['Satellites', 'lSats'], ['GPS altitude (MSL)', 'lGalt']])),
      card('cSys', 'Board', 'battery', 'var(--yellow)', kv([['Battery', 'lBatt'], ['IMU temperature', 'lItemp'], ['IMU calibration', 'lCal']])),
    ].join('');
    this.sparkCtx = null;
  }

  drawSpark() {
    const c = $('sparkAlt');
    if (!c) return;
    const f = this.f, S = f.series;
    const w = c.clientWidth, h = c.clientHeight, dpr = Math.min(2, devicePixelRatio || 1);
    if (!w) return;
    if (c.width !== Math.round(w * dpr)) { c.width = Math.round(w * dpr); c.height = Math.round(h * dpr); this.sparkBg = null; }
    const ctx = c.getContext('2d');
    const t0 = f.tLaunch != null ? f.tLaunch - 2 : f.summary.tFirst, t1 = f.tLaunch != null ? (f.tLand ?? f.tLaunch + 600) + 5 : f.summary.tLast;
    const hmax = Math.max(1, f.summary.apogee || Math.max(...S.u.slice(0, 2000)));
    const X = (t) => ((t - t0) / (t1 - t0)) * w, Y = (u) => h - 2 - (Math.max(0, u) / hmax) * (h - 6);
    if (!this.sparkBg) {
      const off = document.createElement('canvas'); off.width = c.width; off.height = c.height;
      const o = off.getContext('2d'); o.setTransform(dpr, 0, 0, dpr, 0, 0);
      const p = new Path2D();
      const i0 = lowerBound(S.t, t0), i1 = lowerBound(S.t, t1);
      const step = Math.max(1, Math.floor((i1 - i0) / (w * 2)));
      p.moveTo(X(S.t[i0]), Y(S.u[i0]));
      for (let i = i0; i < i1; i += step) p.lineTo(X(S.t[i]), Y(S.u[i]));
      const a = new Path2D(p); a.lineTo(w, h); a.lineTo(0, h); a.closePath();
      const g = o.createLinearGradient(0, 0, 0, h); g.addColorStop(0, 'rgba(255,159,10,.35)'); g.addColorStop(1, 'rgba(255,159,10,0)');
      o.fillStyle = g; o.fill(a); o.strokeStyle = 'rgba(255,180,60,.9)'; o.lineWidth = 1.3; o.stroke(p);
      this.sparkBg = off;
    }
    ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.clearRect(0, 0, c.width, c.height); ctx.drawImage(this.sparkBg, 0, 0);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const t = state.t;
    if (t >= t0 && t <= t1) {
      const a = at(S, t), x = X(t), y = Y(lerp(S.u, a));
      ctx.fillStyle = '#fff'; ctx.shadowColor = '#ff9f0a'; ctx.shadowBlur = 8;
      ctx.beginPath(); ctx.arc(x, y, 3, 0, 7); ctx.fill(); ctx.shadowBlur = 0;
    }
  }

  // ------------------------------------------------------------------ per-frame update

  update() {
    const f = this.f, S = f.series, t = state.t, c = this.log.cols;
    const a = at(S, t);
    const phase = S.phase[a.i];
    const u = lerp(S.u, a), msl = lerp(S.msl, a), sp = lerp(S.speed, a), vz = lerp(S.vu, a), vh = lerp(S.hspeed, a);
    const mach = lerp(S.mach, a), gAx = lerp(S.gAx, a), gT = lerp(S.gTot, a), gL = lerp(S.gLat, a);
    const tilt = S.tilt[a.i], az = S.azim[a.i], roll = lerp(S.roll, a), q = lerp(S.qdyn, a), range = lerp(S.range, a);
    const E = lerp(S.e, a), N = lerp(S.n, a);
    // clock
    const mode = setting('clock');
    const tl = f.tLaunch;
    let main, sub, label;
    if (mode === 'utc' && f.utc0 != null) { main = utc(f.utc0 + t).replace('Z', ''); label = 'UTC'; sub = tl != null ? tplus(t - tl) : `boot ${fixed(t, 2)} s`; }
    else if (mode === 'boot' || tl == null) { main = `${fixed(t, 2)} s`; label = 'SINCE BOOT'; sub = f.utc0 != null ? utc(f.utc0 + t, true) : (tl != null ? tplus(t - tl) : ''); }
    else { main = tplus(t - tl); label = 'MISSION TIME'; sub = f.utc0 != null ? utc(f.utc0 + t, true) : `boot ${fixed(t, 2)} s`; }
    $('clock').textContent = main; $('clockLabel').textContent = label; $('clockSub').textContent = sub;
    $('tlTime').textContent = tl != null ? tplus(t - tl) : `${fixed(t, 2)} s`;
    $('tlBoot').textContent = `boot ${fixed(t, 3)} s`;
    $('tlUtc').textContent = f.utc0 != null ? utc(f.utc0 + t, true) : 'no GPS time';
    const pb = $('phaseBadge');
    pb.style.setProperty('--pc', `var(${PHASE_VAR[phase]})`);
    $('phaseName').textContent = PHASE_NAME[phase];
    pb.classList.toggle('live', phase === 1);
    // HUD strip
    const L = U.len(u), V = U.speed(sp), VZ = U.speed(vz);
    $('hAlt').textContent = num(L.v, 0); $('hAltU').textContent = L.u;
    $('hAltSub').textContent = `AGL · ${num(U.len(msl).v, 0)} MSL`;
    $('hSpd').textContent = num(V.v, 0); $('hSpdU').textContent = V.u;
    $('hSpdSub').textContent = `Mach ${fixed(mach, 2)}`;
    $('hVz').textContent = num(Math.abs(VZ.v), 0); $('hVzU').textContent = VZ.u;
    $('hVzSub').textContent = vz > 0.5 ? '▲ climbing' : vz < -0.5 ? '▼ descending' : '— level';
    $('hAcc').textContent = fixed(gAx, 1);
    const sat = S.satA[a.i];
    $('hAcc').parentElement.parentElement.classList.toggle('warn', !!sat);
    $('hAccSub').textContent = sat ? 'SENSOR LIMIT' : `axial · ${fixed(gT, 1)} g total`;
    // attitude
    $('aTilt').textContent = `${fixed(tilt, 1)}°`;
    $('aHdg').textContent = tilt > 2 ? bearing(az) : '—';
    $('aRoll').textContent = `${fixed(roll, 2)} rps`;
    this.drawAdi(t, tilt, az);
    if (this.curTab === 'live' || !this.curTab) {
      $('lAlt').textContent = num(L.v, 0); $('lAltU').textContent = L.u;
      $('lAltMsl').textContent = `${num(U.len(msl).v, 0)} ${L.u} MSL`;
      const apo = f.summary.apogee;
      if (apo) { $('lAltG').style.width = `${Math.max(0, Math.min(100, (u / apo) * 100))}%`; $('lApoLab').textContent = `apogee ${len(apo)}`; }
      $('lSpd').textContent = num(V.v, 0); $('lSpdU').textContent = V.u; $('lMach').textContent = `Mach ${fixed(mach, 2)}`;
      $('lVz').textContent = `${signed(VZ.v, 1)} ${VZ.u}`;
      $('lVh').textContent = speed(vh, 1);
      $('lFpa').textContent = sp > 2 ? `${fixed(Math.atan2(vz, vh) * 180 / Math.PI, 1)}°` : '—';
      $('lAx').textContent = fixed(gAx, 1);
      $('lSat').innerHTML = sat ? '<span class="flag warn">AT SENSOR LIMIT</span>' : '';
      const gp = Math.max(0, Math.min(100, ((gAx + 5) / 25) * 100));
      $('lAccG').style.width = `${gp}%`;
      $('lAt').textContent = `${fixed(gT, 2)} g`; $('lAl').textContent = `${fixed(gL, 2)} g`;
      $('lTilt').textContent = `${fixed(tilt, 1)}°`; $('lHdg').textContent = tilt > 2 ? bearing(az) : '—';
      $('lRoll').textContent = `${fixed(roll, 2)} rev/s`;
      const ii = nearest(c['imu.t'], t);
      if (ii >= 0) {
        const w = Math.hypot(c['imu.gx'][ii], c['imu.gy'][ii], c['imu.gz'][ii]) * 180 / Math.PI;
        $('lRot').innerHTML = `${num(w, 0)} °/s${S.satG[a.i] ? ' <span class="flag warn">LIMIT</span>' : ''}`;
        $('lItemp').textContent = `${fixed(c['imu.temp'][ii], 0)} °C`;
        const cal = c['imu.cal'][ii];
        const dots = (v) => `<span class="cal-dots">${[1, 2, 3].map((k) => `<i class="${v >= k ? 'on' : ''}"></i>`).join('')}</span>`;
        $('lCal').innerHTML = `A${dots((cal >> 4) & 3)} M${dots((cal >> 2) & 3)} G${dots(cal & 3)}`;
      }
      $('lQ').textContent = `${fixed(q / 1000, 1)} kPa`;
      const bi = nearest(c['baro.t'], t);
      if (bi >= 0) { $('lP').textContent = `${fixed(c['baro.p'][bi] / 100, 1)} hPa`; $('lBt').textContent = `${fixed(c['baro.temp'][bi], 1)} °C`; }
      $('lRange').textContent = dist(range);
      $('lBrg').textContent = range > 3 ? bearing(Math.atan2(E, N) * 180 / Math.PI) : '—';
      $('lLL').textContent = f.origin.hasPos ? latlon(f.origin.lat + N / f.origin.kLat, f.origin.lon + E / f.origin.kLon) : '—';
      const gi = prevIdx(c['gps.t'], t);
      if (gi >= 0) {
        const fix = c['gps.fix'][gi], age = t - c['gps.t'][gi];
        $('lFix').innerHTML = `<span class="flag ${fix === 0 ? 'warn' : fix === 6 ? 'info' : 'ok'}">${esc(FIX[fix] || `fix ${fix}`)}</span>${age > 3 ? ` <small>${fixed(age, 0)} s ago</small>` : ''}`;
        $('lSats').textContent = c['gps.sats'][gi];
        $('lGalt').textContent = len(c['gps.alt'][gi]);
      }
      const bt = prevIdx(c['batt.t'], t);
      if (bt >= 0) { const v = c['batt.v'][bt]; $('lBatt').textContent = v > 0 ? `${fixed(v / 1000, 2)} V` : 'not connected'; }
      this.drawSpark();
    }
    // events tab highlight
    if (this.curTab === 'events') {
      let cur = -1;
      this.evRows.forEach((r, k) => { if (r.t <= t + 0.01) cur = k; });
      this.evRows.forEach((r, k) => r.el.classList.toggle('now', k === cur));
    }
  }

  // Nose direction on a sky dome seen from above: centre = straight up,
  // ring = horizon, outer edge = straight down. A short trail shows the last seconds.
  drawAdi(t, tilt, az) {
    const c = this.adi, ctx = c.getContext('2d');
    const W = c.width, R = W / 2 - 10, cx = W / 2, cy = W / 2;
    ctx.clearRect(0, 0, W, W);
    const g = ctx.createRadialGradient(cx, cy, 0, cx, cy, R);
    g.addColorStop(0, 'rgba(70,120,230,.45)'); g.addColorStop(0.5, 'rgba(40,80,170,.3)'); g.addColorStop(0.5, 'rgba(120,80,40,.25)'); g.addColorStop(1, 'rgba(60,40,20,.35)');
    ctx.fillStyle = g; ctx.beginPath(); ctx.arc(cx, cy, R, 0, 7); ctx.fill();
    ctx.strokeStyle = 'rgba(220,230,255,.18)'; ctx.lineWidth = 1;
    for (const d of [30, 60, 120, 150]) { ctx.beginPath(); ctx.arc(cx, cy, (d / 180) * R, 0, 7); ctx.stroke(); }
    ctx.strokeStyle = 'rgba(220,230,255,.55)'; ctx.lineWidth = 1.5;
    ctx.beginPath(); ctx.arc(cx, cy, R / 2, 0, 7); ctx.stroke();      // horizon
    ctx.strokeStyle = 'rgba(220,230,255,.12)'; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(cx - R, cy); ctx.lineTo(cx + R, cy); ctx.moveTo(cx, cy - R); ctx.lineTo(cx, cy + R); ctx.stroke();
    ctx.fillStyle = 'rgba(220,230,255,.75)'; ctx.font = '700 15px -apple-system, sans-serif'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    ctx.fillStyle = '#ff5d6c'; ctx.fillText('N', cx, cy - R - 0.5 + 7 - 7);
    ctx.fillStyle = 'rgba(220,230,255,.6)';
    ctx.fillText('E', cx + R - 6, cy); ctx.fillText('S', cx, cy + R - 7); ctx.fillText('W', cx - R + 6, cy);
    const P = (tl, a) => { const r = (tl / 180) * R, an = (a * Math.PI) / 180; return [cx + Math.sin(an) * r, cy - Math.cos(an) * r]; };
    // trail
    const S = this.f.series;
    const i1 = lowerBound(S.t, t), i0 = lowerBound(S.t, t - 3);
    const step = Math.max(1, Math.floor((i1 - i0) / 60));
    ctx.lineWidth = 2; ctx.lineCap = 'round';
    let prev = null;
    for (let i = i0; i < i1; i += step) {
      const p = P(S.tilt[i], S.azim[i]);
      if (prev && Math.hypot(p[0] - prev[0], p[1] - prev[1]) < R * 0.6) {
        ctx.strokeStyle = `rgba(255,159,10,${0.15 + 0.6 * ((i - i0) / Math.max(1, i1 - i0))})`;
        ctx.beginPath(); ctx.moveTo(prev[0], prev[1]); ctx.lineTo(p[0], p[1]); ctx.stroke();
      }
      prev = p;
    }
    const [x, y] = P(tilt, az);
    ctx.fillStyle = '#ff9f0a'; ctx.shadowColor = '#ff9f0a'; ctx.shadowBlur = 12;
    ctx.beginPath(); ctx.arc(x, y, 6.5, 0, 7); ctx.fill(); ctx.shadowBlur = 0;
    ctx.strokeStyle = '#fff'; ctx.lineWidth = 2; ctx.beginPath(); ctx.arc(x, y, 6.5, 0, 7); ctx.stroke();
  }

  // ------------------------------------------------------------------ summary

  buildSummary() {
    const f = this.f, s = f.summary;
    const el = $('tab-summary');
    if (!f.isFlight) {
      el.innerHTML = `<div class="card"><div class="card-h"><div class="card-t">${icon('info')}No flight in this log</div></div>
        <div class="note">No launch was detected (no burst above ${setting('launchG')} g followed by a climb). This looks like a bench or ground session, so the viewer shows the raw sensors and the GPS track.</div></div>
        ${this.infoStats()}`;
      return;
    }
    const stat = (label, ic, sc, value, unit, sub, t) => `<div class="stat"${t != null ? ` data-t="${t}"` : ''} style="--sc:${sc}"><label>${icon(ic)}${label}</label><b>${value}<u>${unit}</u></b><small>${sub || '&nbsp;'}</small></div>`;
    const L = (m) => U.len(m), V = (ms) => U.speed(ms);
    const apo = L(s.apogee), msl = L(s.apogeeMsl);
    const ms = V(s.maxSpeed);
    const land = s.landing;
    const ld = land ? U.dist(land.range) : null;
    const desc = isFinite(s.descentRate) ? V(s.descentRate) : null;
    const gNote = s.accSaturated ? `3-axis total · ±${s.accRangeG.toFixed(0)} g/axis limit hit` : `3-axis total · T+${fixed(s.tMaxG - s.tLaunch, 1)} s`;
    el.innerHTML = `
      <div class="hero">
        <label>Apogee</label>
        <div class="hv">${num(apo.v, 0)}<u>${apo.u}</u></div>
        <div class="hs">${num(msl.v, 0)} ${msl.u} MSL · T+${fixed(s.timeToApogee, 1)} s</div>
        <canvas id="heroProfile"></canvas>
      </div>
      <div class="stats">
        ${stat('Max speed', 'speed', 'var(--cyan)', num(ms.v, 0), ms.u, `Mach ${fixed(s.maxMach, 2)} · T+${fixed(s.tMaxSpeed - s.tLaunch, 1)} s`, s.tMaxSpeed)}
        ${stat('Max accel', 'accel', 'var(--pink)', fixed(s.maxG, 1), 'g', gNote, s.tMaxG)}
        ${stat('Burn', 'flame', 'var(--ph-boost)', fixed(s.burnTime, 2), 's', s.burns > 1 ? `${s.burns} motors` : `coast ${fixed(s.coastTime, 1)} s`, s.tLaunch)}
        ${stat('Max-Q', 'gauge', 'var(--violet)', fixed(s.maxQ / 1000, 0), 'kPa', `T+${fixed(s.tMaxQ - s.tLaunch, 1)} s`, s.tMaxQ)}
        ${stat('Descent', 'parachute', 'var(--ph-descent)', desc ? fixed(desc.v, 1) : '—', desc ? desc.u : '', s.deploys.length ? `deploy at ${len(s.deploys[0].h)}` : 'no deployment found', s.deploys.length ? s.deploys[0].t : null)}
        ${stat('Flight time', 'clock', 'var(--text-1)', isFinite(s.flightTime) ? dur(s.flightTime).replace(/ s$/, '') : '—', isFinite(s.flightTime) && s.flightTime < 60 ? 's' : '', 'launch to landing', s.tLand)}
        ${stat('Landed', 'pin', 'var(--teal)', ld ? num(ld.v, ld.d) : '—', ld ? ld.u : '', land ? `${bearing(land.bearing)} of the pad` : '', s.tLand)}
        ${stat('Max tilt', 'compass', 'var(--green)', fixed(s.maxTilt, 0), '°', `roll up to ${fixed(Math.abs(s.maxRoll), 2)} rev/s`, null)}
      </div>
      ${f.notes.length ? `<div class="card"><div class="card-h"><div class="card-t" style="--cc:var(--yellow)">${icon('alert')}What the data says</div></div>${f.notes.map((n) => `<div class="note">• ${esc(n)}</div>`).join('')}</div>` : ''}
      <div class="card"><div class="card-h"><div class="card-t">${icon('info')}How this was computed</div></div>
        <div class="kv">
          <span>Rocket axis</span><b>${esc(f.noseLabel)} <small>(${esc(f.mountingSource)})</small></b>
          <span>Heading</span><b style="white-space:normal;font-size:11.5px">${esc(f.headingSource)}</b>
          <span>Pad</span><b>${f.origin.hasPos ? latlon(f.pad.lat, f.pad.lon) : 'no GPS'}</b>
          <span>Pad elevation</span><b>${len(f.pad.msl)} MSL</b>
          <span>Raw baro max</span><b>${isFinite(s.rawBaroMax) ? len(s.rawBaroMax) : '—'}</b>
          <span>GPS max (AGL)</span><b>${isFinite(s.gpsMax) ? len(s.gpsMax) : '—'}</b>
          <span>Analysis</span><b>${f.ms} ms</b>
        </div></div>
      ${this.infoStats()}`;
    el.querySelectorAll('.stat[data-t]').forEach((d) => d.addEventListener('click', () => emit('seek', Number(d.dataset.t))));
    requestAnimationFrame(() => this.drawHero());
  }

  infoStats() {
    const s = this.f.summary;
    const b = s.battery;
    return b ? `<div class="card"><div class="card-h"><div class="card-t" style="--cc:var(--yellow)">${icon('battery')}Battery</div></div>
      <div class="kv"><span>At start</span><b>${fixed(b.first / 1000, 2)} V</b><span>Lowest</span><b>${fixed(b.min / 1000, 2)} V</b><span>At end</span><b>${fixed(b.last / 1000, 2)} V</b></div></div>` : '';
  }

  drawHero() {
    const c = $('heroProfile');
    if (!c) return;
    const f = this.f, S = f.series;
    const w = c.clientWidth, h = c.clientHeight, dpr = Math.min(2, devicePixelRatio || 1);
    c.width = w * dpr; c.height = h * dpr;
    const ctx = c.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const t0 = f.tLaunch - 1, t1 = (f.tLand ?? f.tLaunch + 300) + 2;
    const apo = Math.max(1, f.summary.apogee);
    const X = (t) => ((t - t0) / (t1 - t0)) * w, Y = (u) => h - 3 - (Math.max(0, u) / apo) * (h - 10);
    const i0 = lowerBound(S.t, t0), i1 = lowerBound(S.t, t1);
    const step = Math.max(1, Math.floor((i1 - i0) / (w * 2)));
    const p = new Path2D();
    p.moveTo(X(S.t[i0]), Y(S.u[i0]));
    for (let i = i0; i < i1; i += step) p.lineTo(X(S.t[i]), Y(S.u[i]));
    const a = new Path2D(p); a.lineTo(w, h); a.lineTo(0, h); a.closePath();
    const g = ctx.createLinearGradient(0, 0, 0, h); g.addColorStop(0, 'rgba(255,159,10,.45)'); g.addColorStop(1, 'rgba(255,159,10,0)');
    ctx.fillStyle = g; ctx.fill(a);
    ctx.strokeStyle = '#ffb340'; ctx.lineWidth = 1.6; ctx.shadowColor = '#ff9f0a'; ctx.shadowBlur = 8; ctx.stroke(p); ctx.shadowBlur = 0;
    for (const e of f.events) {
      if (e.source !== 'detected' || !['launch', 'apogee', 'deploy', 'main', 'land', 'burnout'].includes(e.key)) continue;
      const x = X(e.t), y = Y(S.u[Math.min(S.u.length - 1, lowerBound(S.t, e.t))]);
      ctx.fillStyle = e.color; ctx.beginPath(); ctx.arc(x, y, 2.8, 0, 7); ctx.fill();
    }
  }

  // ------------------------------------------------------------------ events

  buildEvents() {
    const f = this.f, el = $('tab-events');
    const rows = f.events.map((e) => {
      const when = f.tLaunch != null ? tplus(e.t - f.tLaunch, true).replace('T', 'T') : `${fixed(e.t, 2)} s`;
      let d = e.detail || '';
      if (e.vals) {
        if (e.vals.h != null) d = `${len(e.vals.h)} AGL`;
        if (e.vals.speed != null) d = `${speed(e.vals.speed)} · Mach ${fixed(e.vals.mach, 2)}`;
        if (e.vals.q != null) d = `${fixed(e.vals.q / 1000, 1)} kPa`;
        if (e.vals.burn != null) d = `burn ${fixed(e.vals.burn, 2)} s`;
        if (e.vals.range != null) d = `${dist(e.vals.range)} from the pad`;
        if (e.vals.g != null && e.vals.h != null) d = `${fixed(e.vals.g, 1)} g shock at ${len(e.vals.h)}`;
      }
      return `<div class="ev" data-t="${e.t}" style="--ec:${e.color}"><div class="et">${esc(when.replace(/^T/, 'T'))}</div><div class="eb"><div class="en">${esc(e.label)}<span class="src">${e.source}</span></div><div class="ed">${esc(d)}</div></div></div>`;
    });
    el.innerHTML = rows.length ? `<div class="ev-list">${rows.join('')}</div>` : '<div class="note">No events in this log.</div>';
    this.evRows = [...el.querySelectorAll('.ev')].map((r) => ({ el: r, t: Number(r.dataset.t) }));
    this.evRows.forEach((r) => r.el.addEventListener('click', () => emit('seek', r.t)));
  }

  // ------------------------------------------------------------------ log info

  buildInfo() {
    const log = this.log, h = log.head, m = h.meta || {}, f = this.f;
    const ses = m.session || {};
    const rec = m.records || {};
    const rates = f.summary.rates || {};
    const kv = (rows) => `<div class="kv">${rows.filter(Boolean).map(([k, v]) => `<span>${k}</span><b>${v}</b>`).join('')}</div>`;
    const start = f.utc0 != null ? f.utc0 + f.summary.tFirst : null;
    const pages = m.pages;
    $('tab-info').innerHTML = `
      <div class="card"><div class="card-h"><div class="card-t">${icon('file')}File</div><div class="card-x">${esc(h.fmt.toUpperCase())}</div></div>
        ${kv([['Name', esc(h.name)], ['Size', bytes(h.size)], ['Format', h.fmt === 'bin' ? 'binary log' : 'text log'], ['Opened in', `${fixed(h.load_seconds, 2)} s${h.from_cache ? ' (cached)' : ''}`]])}
        <div class="note" style="margin-top:6px;word-break:break-all;user-select:text">${esc(h.path)}</div></div>
      <div class="card"><div class="card-h"><div class="card-t">${icon('rocket')}Session</div></div>
        ${kv([['Session', ses.session_id ?? '—'], ['Firmware', ses.firmware ?? '—'], ['Boot', ses.boot_count ?? '—'], ['Vehicle', ses.vehicle_id ?? '—'], ['Callsign', esc(ses.callsign || '—')],
          ['Started', start ? `${dateStr(start)} ${utc(start)}` : 'no GPS time'], ['Covers', dur(f.summary.duration)]])}</div>
      <div class="card"><div class="card-h"><div class="card-t">${icon('table')}Records</div></div>
        ${kv(Object.entries(rec).map(([k, v]) => [k, `${num(v)}${rates[k === 'battery' ? 'batt' : k] ? ` <small>${fixed(rates[k === 'battery' ? 'batt' : k], 1)} Hz</small>` : ''}`]))}</div>
      ${pages ? `<div class="card"><div class="card-h"><div class="card-t">${icon('layers')}Pages</div></div>
        ${kv([['Pages', num(pages.pages)], ['With data', num(pages.valid)], ['Not written / torn', num(pages.invalid)], ['Rewritten (failed write)', num(pages.redone)], ['Missing', num(pages.seq_gaps)]])}</div>` : ''}
      ${m.bad_lines ? `<div class="card"><div class="note">${num(m.bad_lines)} malformed lines were skipped.</div></div>` : ''}`;
  }
}
