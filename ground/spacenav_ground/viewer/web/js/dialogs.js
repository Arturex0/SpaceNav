// Modal dialogs: Trim & Export, Settings, Keyboard shortcuts. And toasts.

import * as api from './api.js';
import { state, set, emit, setting, DEFAULTS } from './store.js';
import { tplus, fixed, bytes, num, esc, dur, shortDur } from './format.js';
import { icon, hydrateIcons } from './icons.js';
import { lowerBound } from './analysis.js';

const $ = (id) => document.getElementById(id);

export function toast(msg, opts = {}) {
  const el = document.createElement('div');
  el.className = 'toast' + (opts.error ? ' err' : '');
  el.innerHTML = `${icon(opts.error ? 'alert' : 'check')}<span>${msg}</span>`;
  for (const a of opts.actions || []) {
    const b = document.createElement('button');
    b.className = 'btn sm ghost'; b.textContent = a.label;
    b.onclick = () => { a.run(); el.remove(); };
    el.appendChild(b);
  }
  $('toasts').appendChild(el);
  setTimeout(() => el.remove(), opts.ms || (opts.error ? 9000 : 6000));
}

function modal(html, onClose) {
  const root = $('modalRoot');
  root.innerHTML = `<div class="modal">${html}</div>`;
  root.classList.add('open');
  hydrateIcons(root);
  const close = () => { root.classList.remove('open'); root.innerHTML = ''; document.removeEventListener('keydown', esc_); onClose && onClose(); };
  const esc_ = (e) => { if (e.key === 'Escape') close(); };
  document.addEventListener('keydown', esc_);
  root.onclick = (e) => { if (e.target === root) close(); };
  root.querySelectorAll('[data-close]').forEach((b) => (b.onclick = close));
  return { root, close, q: (s) => root.querySelector(s), qa: (s) => root.querySelectorAll(s) };
}

export const isOpen = () => $('modalRoot').classList.contains('open');

// ------------------------------------------------------------------ trim & export

export function exportDialog(ctx) {
  const { flight: f, log, logId, native } = ctx;
  const h = log.head;
  const s = f.summary;
  const srcFmt = h.fmt;
  const tl = f.tLaunch;
  const presets = [];
  if (f.isFlight) {
    const arm = f.events.find((e) => e.label === 'Armed');
    // start at arming if that was shortly before launch, so the ARMED event stays in
    const fs = arm && arm.t < tl && tl - arm.t < 180 ? Math.min(tl - 30, arm.t - 2) : tl - 30;
    presets.push({ id: 'flight', label: 'Flight only', t0: fs, t1: (f.tLand ?? tl + 600) + 30, hint: fs < tl - 30 ? 'arming to landing +30 s' : 'launch −30 s to landing +30 s' });
    if (arm) presets.push({ id: 'armed', label: 'From arming', t0: arm.t - 5, t1: (f.tLand ?? tl + 600) + 60, hint: 'arming −5 s to landing +60 s' });
    presets.push({ id: 'ascent', label: 'Launch → apogee', t0: tl - 5, t1: f.tApogee + 10, hint: '' });
  }
  presets.push({ id: 'view', label: 'Current chart view', t0: state.view.t0, t1: state.view.t1, hint: '' });
  if (state.trim) presets.unshift({ id: 'marked', label: 'Marked on timeline', t0: state.trim.t0, t1: state.trim.t1, hint: '' });
  presets.push({ id: 'all', label: 'Whole log', t0: s.tFirst, t1: s.tLast, hint: '' });
  let sel = { ...presets[0] };
  let fmt = 'same';
  const stem = h.name.replace(/\.[^.]+$/, '');
  const dir = h.path.slice(0, h.path.length - h.name.length);
  const ext = (k) => (k === 'csv' ? '' : (k === 'same' ? srcFmt : k) === 'bin' ? '.BIN' : '.TXT');
  const suggest = () => `${dir}${stem}_${sel.id === 'flight' ? 'flight' : 'trim'}${ext(fmt)}`;
  let outPath = suggest();
  let pathTouched = false;

  const m = modal(`
    <div class="modal-h"><div class="mi"><i data-icon="scissors"></i></div><div><h2>Trim &amp; export</h2><p>Write the part of <b>${esc(h.name)}</b> you want to keep as a new log. The original isn't changed.</p></div>
      <button class="btn icon ghost x" data-close><i data-icon="close"></i></button></div>
    <div class="modal-b">
      <div class="field"><label>Keep</label><div class="chips" id="xPresets">${presets.map((p) => `<button class="chip" data-p="${p.id}" title="${esc(p.hint)}">${esc(p.label)}</button>`).join('')}</div></div>
      <div class="range-viz"><canvas id="xViz"></canvas></div>
      <div class="row">
        <div class="field grow"><label>From</label><input type="text" id="xFrom"></div>
        <div class="field grow"><label>To</label><input type="text" id="xTo"></div>
        <div class="field grow"><label>Length</label><input type="text" id="xLen" disabled></div>
      </div>
      <div class="hint" style="margin-top:-6px;color:var(--text-3);font-size:11.5px">Times as ${tl != null ? 'mission time (e.g. <b>-30</b> or <b>T+400</b>) or boot seconds with a <b>b</b> (e.g. <b>b712.5</b>)' : 'seconds since boot'}. Session, UTC time and pad records are always kept.</div>
      <div class="est" id="xEst"></div>
      <div class="field"><label>Format</label><div class="fmt-grid" id="xFmt">
        <button class="fmt" data-f="same"><b>Same as original</b><small>${srcFmt === 'bin' ? 'binary .BIN' : 'text .TXT'}</small></button>
        <button class="fmt" data-f="bin"><b>Binary .BIN</b><small>the flight computer's format, smallest</small></button>
        <button class="fmt" data-f="txt"><b>Text .TXT</b><small>one record per line</small></button>
        <button class="fmt" data-f="csv"><b>CSV folder</b><small>one file per sensor, for spreadsheets</small></button>
      </div></div>
      <div class="field"><label>Save to</label><div class="row"><input type="text" id="xPath" class="grow" spellcheck="false">${native ? '<button class="btn" id="xBrowse">Choose…</button>' : ''}</div></div>
      <div class="progress hidden" id="xProg"><span></span></div>
      <div class="field"><label>Also export</label><div class="extra-grid">
        <button class="extra" data-x="traj">${icon('table')}<b>Trajectory CSV</b><small>fused position, velocity, attitude for the range</small></button>
        <button class="extra" data-x="kml">${icon('globe')}<b>Google Earth</b><small>3D path as .KML</small></button>
        <button class="extra" data-x="png">${icon('image')}<b>3D view</b><small>the current view as .PNG</small></button>
        <button class="extra" data-x="summary">${icon('file')}<b>Flight summary</b><small>key numbers as .JSON</small></button>
      </div></div>
    </div>
    <div class="modal-f"><span class="grow" id="xNote"></span><button class="btn ghost" data-close>Cancel</button><button class="btn primary" id="xGo">${icon('download')}<span>Export log</span></button></div>`);

  const parseT = (str) => {
    str = String(str).trim().replace(/\s/g, '').replace('−', '-');
    if (!str) return NaN;
    if (/^b/i.test(str)) return Number(str.slice(1));
    if (tl == null) return Number(str);
    const m2 = str.match(/^T?([+-]?)(\d+(?::\d+(?:\.\d+)?)?(?:\.\d+)?)$/i);
    if (!m2) return NaN;
    let v = m2[2].includes(':') ? m2[2].split(':').reduce((a, b) => a * 60 + Number(b), 0) : Number(m2[2]);
    if (m2[1] === '-') v = -v;
    return tl + v;
  };
  const showT = (t) => (tl != null ? tplus(t - tl).replace(/ /g, '') : fixed(t, 2));
  const counts = (t0, t1) => {
    const c = log.cols, out = {};
    for (const k of ['imu', 'baro', 'gps', 'batt']) {
      const t = c[`${k}.t`];
      out[k] = t ? lowerBound(t, t1) - lowerBound(t, t0) : 0;
    }
    return out;
  };
  const totals = counts(-Infinity, Infinity);
  const update = () => {
    m.qa('#xPresets .chip').forEach((b) => b.classList.toggle('on', b.dataset.p === sel.id));
    m.qa('#xFmt .fmt').forEach((b) => b.classList.toggle('on', b.dataset.f === fmt));
    if (document.activeElement !== m.q('#xFrom')) m.q('#xFrom').value = showT(sel.t0);
    if (document.activeElement !== m.q('#xTo')) m.q('#xTo').value = showT(sel.t1);
    m.q('#xLen').value = dur(sel.t1 - sel.t0);
    const c = counts(sel.t0, sel.t1);
    const kept = c.imu + c.baro + c.gps + c.batt, all = totals.imu + totals.baro + totals.gps + totals.batt;
    const frac = all ? kept / all : 0;
    const outFmt = fmt === 'same' ? srcFmt : fmt;
    const estSize = h.size * frac * (outFmt === srcFmt ? 1 : outFmt === 'bin' ? 0.31 : outFmt === 'txt' ? 3.2 : 2.6);
    m.q('#xEst').innerHTML = `<div><small>Records kept</small><b>${num(kept)}</b></div><div><small>Of the log</small><b>${fixed(frac * 100, 1)} %</b></div>
      <div><small>Size about</small><b>${bytes(Math.round(estSize))}</b></div><div><small>Removed</small><b>${shortDur(s.duration - (sel.t1 - sel.t0))}</b></div>`;
    if (!pathTouched) outPath = suggest();
    m.q('#xPath').value = outPath;
    drawViz();
  };
  const drawViz = () => {
    const c = m.q('#xViz');
    const w = c.clientWidth, hh = c.clientHeight, dpr = Math.min(2, devicePixelRatio || 1);
    if (!w) return;
    c.width = w * dpr; c.height = hh * dpr;
    const g = c.getContext('2d'); g.setTransform(dpr, 0, 0, dpr, 0, 0);
    const S = f.series, t0 = s.tFirst, t1 = s.tLast;
    const X = (t) => 8 + ((t - t0) / (t1 - t0)) * (w - 16);
    const apo = Math.max(1, s.apogee || 1);
    g.strokeStyle = 'rgba(255,180,60,.9)'; g.lineWidth = 1.2; g.beginPath();
    const step = Math.max(1, Math.floor(S.t.length / (w * 2)));
    for (let i = 0; i < S.t.length; i += step) { const x = X(S.t[i]), y = hh - 6 - (Math.max(0, S.u[i]) / apo) * (hh - 14); i ? g.lineTo(x, y) : g.moveTo(x, y); }
    g.stroke();
    const a = X(Math.max(t0, sel.t0)), b = X(Math.min(t1, sel.t1));
    g.fillStyle = 'rgba(3,5,11,.65)'; g.fillRect(0, 0, a, hh); g.fillRect(b, 0, w - b, hh);
    g.strokeStyle = '#3ddc97'; g.lineWidth = 2; g.strokeRect(a, 1, Math.max(2, b - a), hh - 2);
  };
  m.qa('#xPresets .chip').forEach((b) => b.addEventListener('click', () => { sel = { ...presets.find((p) => p.id === b.dataset.p) }; update(); }));
  m.qa('#xFmt .fmt').forEach((b) => b.addEventListener('click', () => { fmt = b.dataset.f; if (pathTouched) outPath = outPath.replace(/(\.BIN|\.TXT|\.bin|\.txt)?$/, ext(fmt)); update(); }));
  for (const [id, key] of [['#xFrom', 't0'], ['#xTo', 't1']]) {
    m.q(id).addEventListener('change', (e) => {
      const v = parseT(e.target.value);
      if (isFinite(v)) { sel = { ...sel, id: 'custom', [key]: v }; if (sel.t1 < sel.t0) [sel.t0, sel.t1] = [sel.t1, sel.t0]; }
      update();
    });
  }
  m.q('#xPath').addEventListener('input', (e) => { outPath = e.target.value; pathTouched = true; });
  if (native) m.q('#xBrowse').addEventListener('click', async () => {
    const r = await api.post('/api/dialog/save', { suggested: outPath, filters: fmt === 'csv' ? '' : 'Flight logs (*.BIN *.TXT)' });
    if (r.path) { outPath = r.path; pathTouched = true; update(); }
  });
  m.q('#xGo').addEventListener('click', async () => {
    const go = m.q('#xGo');
    go.disabled = true;
    const prog = m.q('#xProg'); prog.classList.remove('hidden');
    try {
      const job = await api.post('/api/export', { log: logId, t0: sel.t0, t1: sel.t1, format: fmt, path: outPath });
      const r = await api.waitJob(job.id, (j) => { prog.firstElementChild.style.width = `${Math.round(j.frac * 100)}%`; m.q('#xNote').textContent = j.stage; });
      m.close();
      toast(`Saved <b>${esc(r.path.split('/').pop())}</b> · ${bytes(r.size)}`, { ms: 12000, actions: [
        { label: 'Show', run: () => api.post('/api/reveal', { path: r.path }) },
        ...(r.format !== 'csv' ? [{ label: 'Open it', run: () => emit('open-path', r.path) }] : []),
      ] });
      set('trim', null);
    } catch (e) {
      go.disabled = false;
      m.q('#xNote').innerHTML = `<span style="color:var(--red)">${esc(e.message)}</span>`;
    }
  });
  m.qa('.extra').forEach((b) => b.addEventListener('click', () => emit('extra-export', b.dataset.x, { t0: sel.t0, t1: sel.t1 })));
  requestAnimationFrame(update);
}

// ------------------------------------------------------------------ settings

export function settingsDialog(onSave) {
  const S = { ...DEFAULTS, ...state.settings };
  const sel = (k, opts) => `<select data-k="${k}">${opts.map(([v, l]) => `<option value="${v}"${String(S[k]) === String(v) ? ' selected' : ''}>${l}</option>`).join('')}</select>`;
  const numIn = (k, step = 1, min = '', max = '') => `<input type="number" data-k="${k}" value="${S[k]}" step="${step}" min="${min}" max="${max}">`;
  const tog = (k, l) => `<label class="tog"><input type="checkbox" data-k="${k}"${S[k] ? ' checked' : ''}><span>${l}</span></label>`;
  const m = modal(`
    <div class="modal-h"><div class="mi"><i data-icon="gear"></i></div><div><h2>Settings</h2><p>Saved for next time. Analysis changes re-run the flight analysis.</p></div>
      <button class="btn icon ghost x" data-close><i data-icon="close"></i></button></div>
    <div class="modal-b"><div class="settings-grid">
      <div class="section-t">Display</div>
      <div class="field"><label>Units</label>${sel('units', [['metric', 'Metric (m, m/s)'], ['imperial', 'Imperial (ft, ft/s)']])}</div>
      <div class="field"><label>Clock</label>${sel('clock', [['mission', 'Mission time (T±)'], ['boot', 'Since boot'], ['utc', 'UTC']])}</div>
      <div class="section-t">Rocket</div>
      <div class="field"><label>Board axis along the nose</label>${sel('mounting', [['auto', 'Detect from launch'], ['+X', '+X'], ['-X', '−X'], ['+Y', '+Y'], ['-Y', '−Y'], ['+Z', '+Z'], ['-Z', '−Z']])}</div>
      <div class="field"><label>Length (m)</label>${numIn('rocketLength', 0.1, 0.2, 30)}</div>
      <div class="field"><label>Body colour</label><input type="color" data-k="rocketColor" value="${S.rocketColor}" style="height:32px;padding:2px;width:100%"></div>
      <div class="field"><label>Accent colour</label><input type="color" data-k="rocketAccent" value="${S.rocketAccent}" style="height:32px;padding:2px;width:100%"></div>
      <div class="section-t">Analysis</div>
      <div class="field"><label>Heading reference</label>${sel('heading', [['auto', 'GPS, else magnetometer'], ['gps', 'GPS only'], ['mag', 'Magnetometer'], ['none', 'None (board X = north)']])}<span class="hint">The magnetometer isn't calibrated in raw mode, so GPS alignment is usually better.</span></div>
      <div class="field"><label>Magnetic declination (°, east +)</label>${numIn('declination', 0.5, -60, 60)}</div>
      <div class="field"><label>Trust the baro below (m/s)</label>${numIn('baroTrust', 5, 20, 400)}<span class="hint">Above this speed the baro reads wrong near Mach 1 and is ignored.</span></div>
      <div class="field"><label>Launch detection (g)</label>${numIn('launchG', 0.5, 1.5, 20)}</div>
      <div class="field"><label>GPS: minimum satellites</label>${numIn('gpsMinSats', 1, 3, 12)}</div>
      <div class="section-t">Map &amp; graphics</div>
      <div class="field"><label>Ground</label>${sel('imagery', [['satellite', 'Satellite imagery'], ['topo', 'Topographic map'], ['none', 'Grid only (offline)']])}</div>
      <div class="field"><label>Quality</label>${sel('quality', [['high', 'High'], ['medium', 'Medium'], ['low', 'Low (laptops on battery)']])}</div>
      <div class="field">${tog('terrain', 'Terrain relief')}</div>
      <div class="field"><label>Terrain exaggeration</label>${numIn('terrainScale', 0.5, 1, 5)}</div>
      <div class="field">${tog('bloom', 'Glow (bloom)')}</div>
    </div></div>
    <div class="modal-f"><span class="grow">Map tiles are cached in ~/.spacenav/viewer/tiles, so the field works offline once a site was viewed.</span>
      <button class="btn ghost" id="sReset">Defaults</button><button class="btn primary" id="sSave">Save</button></div>`);
  m.q('#sReset').addEventListener('click', () => {
    m.qa('[data-k]').forEach((el) => {
      const v = DEFAULTS[el.dataset.k];
      if (el.type === 'checkbox') el.checked = !!v; else el.value = v;
    });
  });
  m.q('#sSave').addEventListener('click', () => {
    const out = { ...state.settings };
    m.qa('[data-k]').forEach((el) => {
      const k = el.dataset.k;
      out[k] = el.type === 'checkbox' ? el.checked : el.type === 'number' ? Number(el.value) : el.value;
    });
    m.close();
    onSave(out);
  });
}

export function shortcutsDialog() {
  const rows = [
    ['Space', 'Play / pause'], ['← →', 'Step 0.1 s (Shift: 1 s, Alt: 10 s)'], ['[ ]', 'Previous / next event'], ['Home End', 'Start / end of the chart view'],
    ['− +', 'Slower / faster'], ['L', 'Jump to launch'], ['A', 'Jump to apogee'], ['D', 'Jump to landing'],
    ['C', 'Next camera'], ['F', 'Follow the rocket'], ['T', 'Mark a trim range'], ['⌘E', 'Trim & export'],
    ['⌘1 ⌘2 ⌘3', 'Split / 3D / charts'], ['⌘F', 'Zoom charts to the flight'], ['⌘0', 'Zoom charts to the whole log'], ['⌘O', 'Open a log'],
    ['Drag on a chart', 'Zoom to that range'], ['Scroll on a chart', 'Zoom; sideways scroll pans'], ['Double-click a chart', 'Back to the flight'], ['Click the path', 'Jump to that moment'],
  ];
  modal(`<div class="modal-h"><div class="mi"><i data-icon="keyboard"></i></div><div><h2>Keyboard &amp; mouse</h2></div><button class="btn icon ghost x" data-close><i data-icon="close"></i></button></div>
    <div class="modal-b"><div class="kbd-grid">${rows.map(([k, d]) => `<span>${k.split(' ').map((x) => `<kbd>${esc(x)}</kbd>`).join(' ')}</span><span>${esc(d)}</span>`).join('')}</div></div>`);
}
