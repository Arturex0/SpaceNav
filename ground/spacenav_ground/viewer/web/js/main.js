// SpaceNav Flight Viewer: wiring.

import * as api from './api.js';
import { state, on, emit, set, setting, DEFAULTS } from './store.js';
import { hydrateIcons, setIcon } from './icons.js';
import { setUnitSystem, tplus, fixed, bytes, dur, esc, utc, U, num } from './format.js';
import { ChartStack, CHARTS } from './charts.js';
import { Timeline } from './timeline.js';
import { Hud } from './hud.js';
import { Library } from './library.js';
import { FlightScene } from './scene/scene.js';
import { exportDialog, settingsDialog, shortcutsDialog, toast, isOpen } from './dialogs.js';
import { lowerBound } from './analysis.js';

const $ = (id) => document.getElementById(id);
const app = $('app');
const SPEEDS = [0.1, 0.25, 0.5, 1, 2, 5, 10, 25, 100];
const CAMS = ['orbit', 'chase', 'ground', 'top', 'onboard'];

let hello = { native: false };
let current = null;          // { logId, path, log, flight }
let worker = null;
let charts, timeline, hud, scene, library;

// ------------------------------------------------------------------ boot

async function boot() {
  hydrateIcons();
  try { hello = await api.get('/api/hello'); } catch (e) { toast(`Can't reach the viewer service: ${esc(e.message)}`, { error: true }); }
  state.settings = { ...DEFAULTS, ...(hello.settings || {}) };
  setUnitSystem(setting('units'));
  charts = new ChartStack($('charts'));
  timeline = new Timeline($('overviewCanvas'));
  hud = new Hud();
  scene = new FlightScene($('scene'), $('labels'), {
    seek: (t) => seek(t),
    groundStatus: (s) => groundNote(s),
    rebuildGround: () => rebuildGround(),
  });
  scene.setQuality(setting('quality'), setting('bloom'));
  library = new Library((p) => openPath(p), hello.native);
  buildSpeed();
  bindUi();
  applyLayerSettings();
  window.viewer = { command, state, get scene() { return scene; }, get charts() { return charts; }, seek: (t) => seek(t), setCamera: (m) => setCamera(m), snapOverlay: () => snapOverlay(), saveSnapshot: () => saveSnapshot() };
  if (api.OPEN_ON_START) openPath(api.OPEN_ON_START);
  else library.show(null);
}

function saveSettings() {
  api.post('/api/settings', state.settings).catch(() => {});
}

// ------------------------------------------------------------------ loading

function loading(on, title) {
  app.classList.toggle('is-loading', on);
  if (title) $('loadTitle').textContent = title;
}

function step(name, frac, stage) {
  const order = ['read', 'fetch', 'analyse', 'scene'];
  const k = order.indexOf(name);
  document.querySelectorAll('#loadSteps li').forEach((li, i) => { li.classList.toggle('done', i < k); li.classList.toggle('active', i === k); });
  const base = [0, 0.55, 0.7, 0.92][k] ?? 0, span = [0.55, 0.15, 0.22, 0.08][k] ?? 0.1;
  $('loadBar').style.width = `${Math.round((base + span * (frac || 0)) * 100)}%`;
  if (stage) $('loadStage').textContent = stage;
}

function runAnalysis(log) {
  return new Promise((resolve, reject) => {
    if (!worker) worker = new Worker('js/worker.js', { type: 'module' });
    const id = Math.random();
    worker.onmessage = (e) => {
      if (e.data.id !== id) return;
      if (e.data.error) reject(new Error(e.data.error)); else resolve(e.data.result);
    };
    worker.onerror = (e) => reject(new Error(e.message || 'analysis worker failed'));
    const opts = {};
    for (const k of ['mounting', 'heading', 'declination', 'baroTrust', 'gpsMinSats', 'launchG']) opts[k] = setting(k);
    worker.postMessage({ id, cols: log.cols, head: log.head, opts });
  });
}

async function openPath(path, file) {
  if (!path && !file) return;
  const tOpen = performance.now();
  const mark = {};
  library.hide();
  loading(true, `Opening ${(file ? file.name : path).split('/').pop()}`);
  step('read', 0, 'Reading the file');
  set('playing', false);
  try {
    let job;
    if (file) job = await api.upload(file, (p) => step('read', p * 0.3, `Uploading ${Math.round(p * 100)} %`));
    else job = await api.post('/api/open', { path });
    const res = await api.waitJob(job.id, (j) => step('read', j.frac, j.stage));
    mark.decode = performance.now() - tOpen;
    step('fetch', 0, `Transferring ${bytes(res.bytes)}`);
    const log = await api.fetchLog(res.log, (p) => step('fetch', p));
    mark.fetch = performance.now() - tOpen;
    step('analyse', 0.2, 'Fusing trajectory and attitude');
    const flight = await runAnalysis(log);
    mark.analyse = performance.now() - tOpen;
    if (flight.empty) throw new Error(flight.notes[0]);
    step('scene', 0.3, 'Building the scene');
    await new Promise((r) => setTimeout(r, 16));
    current = { logId: res.log, path: res.path, log, flight };
    show(current);
    mark.shown = performance.now() - tOpen;
    console.info(`timing: decode ${mark.decode | 0} ms (server ${res.load_seconds}s${res.from_cache ? ', cached' : ''}), fetch ${mark.fetch - mark.decode | 0} ms, analyse ${mark.analyse - mark.fetch | 0} ms (${JSON.stringify(flight.timing)}), scene+ui ${mark.shown - mark.analyse | 0} ms, total ${mark.shown | 0} ms`);
    step('scene', 1, 'Ready');
    setTimeout(() => loading(false), 120);
    rememberSummary(current);
    // test / deep-link aids: ?at=<T+ seconds>&cam=<mode>&layout=<split|3d|charts>&tab=<name>
    const q = new URLSearchParams(location.search);
    if (q.get('layout')) setLayout(q.get('layout'));
    if (q.get('tab')) hud.tab(q.get('tab'));
    if (q.get('at') != null) { const t = (flight.tLaunch ?? flight.summary.tFirst) + Number(q.get('at')); seek(t); ensureVisible(t); }
    if (q.get('cam')) setTimeout(() => setCamera(q.get('cam')), 300);
    if (q.get('snaptest')) {
      // test aid: show the saved image full-window so a window grab can check it
      setTimeout(async () => {
        const b = await scene.snapshot({ ...snapOpts(), rings: true, scale: Number(q.get('snaptest')) || 1 }, snapOverlay());
        const img = document.createElement('img');
        img.src = URL.createObjectURL(b);
        img.style.cssText = 'position:fixed;inset:0;width:100%;height:100%;object-fit:contain;z-index:999;background:#000';
        document.body.appendChild(img);
      }, 3500);
    }
  } catch (e) {
    console.error(e);
    loading(false);
    toast(`Couldn't open the log: ${esc(e.message.split('\n')[0])}`, { error: true });
    if (!current) library.show(null);
  }
}

function show(cur) {
  const { log, flight: f } = cur;
  state.log = log; state.flight = f;
  app.classList.remove('no-log');
  const h = log.head, kind = h.name.toUpperCase().startsWith('FLT') ? 'FLT' : h.name.slice(0, 3).toUpperCase();
  $('fileKind').textContent = f.isFlight ? 'FLIGHT' : 'LOG';
  $('fileKind').classList.toggle('bench', !f.isFlight);
  $('fileName').textContent = h.name;
  const ses = (h.meta || {}).session;
  const start = f.utc0 != null ? f.utc0 + f.summary.tFirst : null;
  $('fileMeta').textContent = [ses ? `session ${ses.session_id} · fw ${ses.firmware}` : null, start ? utc(start, true).slice(0, 16).replace('T', ' ') + ' UTC' : null, dur(f.summary.duration)].filter(Boolean).join(' · ');
  document.title = `${h.name} — SpaceNav Flight Viewer`;
  void kind;
  charts.setCharts(setting('charts'));
  charts.setData(f, log.cols);
  timeline.setData(f);
  hud.setFlight(f, log);
  hud.tab(hud.curTab || 'live');
  scene.scaleMode = setting('rocketScale');
  scene.setFlight(f, sceneOpts());
  scene.setColorBy(setting('pathColor'));
  applyLayerSettings();
  zoom(f.isFlight ? 'flight' : 'all');
  const t0 = f.isFlight ? f.tLaunch - 5 : f.summary.tFirst;
  seek(t0);
  buildChartMenu();
  set('trim', null);
  trimUi(false);
  if (f.notes.length && f.isFlight) setTimeout(() => toast(`${f.notes.length} note${f.notes.length > 1 ? 's' : ''} about this flight's data in Summary`, { actions: [{ label: 'Show', run: () => hud.tab('summary') }] }), 900);
}

function sceneOpts() {
  return {
    imagery: scene && !scene.layers.map ? 'none' : setting('imagery'),
    terrain: setting('terrain') && (!scene || scene.layers.terrain),
    terrainScale: setting('terrainScale'), quality: setting('quality'),
    rocketLength: setting('rocketLength'), rocketColor: setting('rocketColor'), rocketAccent: setting('rocketAccent'),
  };
}

function rebuildGround() {
  if (!current) return;
  scene.opts = { ...scene.opts, ...sceneOpts() };
  scene.ground.build(current.flight.origin, scene.R, scene.opts).then(() => scene.afterGround());
}

function groundNote(s) {
  const el = $('sceneNote');
  const msg = { loading: 'Loading map and terrain…', offline: 'Map tiles unavailable (offline?) — showing the grid', 'no-position': 'No GPS position in this log — showing the grid' }[s];
  el.textContent = msg || '';
  el.classList.toggle('show', !!msg);
  if (s === 'map' || s === 'grid') setTimeout(() => el.classList.remove('show'), 10);
}

async function rememberSummary(cur) {
  const f = cur.flight, s = f.summary, S = f.series;
  const t0 = f.isFlight ? f.tLaunch - 2 : s.tFirst, t1 = f.isFlight ? (f.tLand ?? f.tLaunch + 600) + 5 : s.tLast;
  const prof = [];
  for (let k = 0; k <= 60; k++) { const t = t0 + (k / 60) * (t1 - t0); const i = Math.min(S.t.length - 1, lowerBound(S.t, t)); prof.push(Math.round(S.u[i])); }
  let maxAlt = 0; for (let i = 0; i < S.u.length; i += 10) if (S.u[i] > maxAlt) maxAlt = S.u[i];
  const summary = {
    isFlight: f.isFlight, apogee: s.apogee, maxSpeed: s.maxSpeed, flightTime: s.flightTime, duration: s.duration, maxAlt,
    utcStart: f.utc0 != null ? f.utc0 + s.tFirst : null, profile: prof, key: Math.random().toString(36).slice(2, 8),
  };
  api.post('/api/summary', { path: cur.path, summary }).catch(() => {});
}

// ------------------------------------------------------------------ time & playback

function bounds() {
  const f = state.flight;
  return f ? [f.summary.tFirst, f.summary.tLast] : [0, 1];
}

function seek(t) {
  const [a, b] = bounds();
  t = Math.max(a, Math.min(b, t));
  set('t', t);
  scene.setTime(t);
}

let lastFrame = performance.now();
function tick(now) {
  const dt = Math.min(0.25, (now - lastFrame) / 1000);
  lastFrame = now;
  if (state.playing && state.flight) {
    let t = state.t + dt * state.speed;
    const end = state.loop ? state.view.t1 : bounds()[1];
    if (t >= end) {
      if (state.loop) t = state.view.t0;
      else { t = end; set('playing', false); }
    }
    seek(t);
    // keep the playhead inside the chart view
    const v = state.view;
    if (!state.loop && (t > v.t1 || t < v.t0)) { const span = v.t1 - v.t0; charts.setView(t - span * 0.1, t + span * 0.9); }
  }
  requestAnimationFrame(tick);
}
requestAnimationFrame(tick);

on('playing', (p) => {
  setIcon($('playBtn').querySelector('i'), p ? 'pause' : 'play');
  if (p) {
    const [, end] = bounds();
    if (state.t >= end - 0.01) seek(state.loop ? state.view.t0 : (state.flight.tLaunch ?? bounds()[0]) - 3);
    if (scene.mode === 'orbit') scene.followTarget = true;
  }
});

function setSpeed(s) {
  set('speed', s);
  document.querySelectorAll('#speedSeg button').forEach((b) => b.classList.toggle('on', Number(b.dataset.s) === s));
}

function buildSpeed() {
  $('speedSeg').innerHTML = SPEEDS.map((s) => `<button data-s="${s}">${s < 1 ? s.toString().replace('0.', '.') : s}×</button>`).join('');
  $('speedSeg').querySelectorAll('button').forEach((b) => b.addEventListener('click', () => setSpeed(Number(b.dataset.s))));
  setSpeed(1);
}

function jumpEvent(dir) {
  const f = state.flight;
  if (!f) return;
  const evs = f.events.filter((e) => e.key !== 'maxv' && e.key !== 'mach');
  const t = state.t;
  const e = dir > 0 ? evs.find((x) => x.t > t + 0.05) : [...evs].reverse().find((x) => x.t < t - 0.05);
  if (e) { seek(e.t); ensureVisible(e.t); }
}

function goto(key) {
  const f = state.flight;
  if (!f) return;
  const t = key === 'launch' ? f.tLaunch : key === 'apogee' ? f.tApogee : key === 'landing' ? f.tLand : null;
  if (t != null) { seek(t); ensureVisible(t); }
}

function ensureVisible(t) {
  const v = state.view;
  if (t < v.t0 || t > v.t1) { const span = v.t1 - v.t0; charts.setView(t - span / 2, t + span / 2); }
}

// ------------------------------------------------------------------ zoom / view

function zoom(kind) {
  const f = state.flight;
  if (!f) return;
  const s = f.summary;
  let a = s.tFirst, b = s.tLast;
  if (kind === 'flight' && f.isFlight) { a = f.tLaunch - 6; b = (f.tLand ?? f.tLaunch + 600) + 15; }
  if (kind === 'ascent' && f.isFlight) { a = f.tLaunch - 2; b = f.tApogee + 8; }
  charts.setView(a, b);
  document.querySelectorAll('#zoomSeg button').forEach((x) => x.classList.toggle('on', x.dataset.zoom === kind));
  state.zoomKind = kind;
}

on('view', (v, user) => {
  const f = state.flight;
  if (!f) return;
  $('chartRange').textContent = f.tLaunch != null ? `${tplus(v.t0 - f.tLaunch, false)} → ${tplus(v.t1 - f.tLaunch, false)}` : `${fixed(v.t0, 1)} → ${fixed(v.t1, 1)} s`;
  if (user) document.querySelectorAll('#zoomSeg button').forEach((x) => x.classList.remove('on'));
});
on('set-view', (a, b) => charts.setView(a, b, true));
on('seek', (t) => seek(t));
on('open-path', (p) => openPath(p));
on('charts-changed', (ids) => { state.settings.charts = ids; saveSettings(); buildChartMenu(); });

// ------------------------------------------------------------------ trim

function trimUi(on_) {
  $('trimTools').classList.toggle('hidden', !on_);
  $('trimBtn').classList.toggle('hidden', on_);
}

function startTrim() {
  const f = state.flight;
  if (!f) return;
  const t0 = f.isFlight ? f.tLaunch - 30 : state.view.t0, t1 = f.isFlight ? (f.tLand ?? f.tLaunch + 600) + 30 : state.view.t1;
  set('trim', { t0: Math.max(f.summary.tFirst, t0), t1: Math.min(f.summary.tLast, t1) });
  trimUi(true);
}

on('trim', (tr) => {
  const f = state.flight;
  if (!tr || !f) { $('trimRead').textContent = ''; return; }
  const fmtT = (t) => (f.tLaunch != null ? tplus(t - f.tLaunch, false) : `${fixed(t, 1)} s`);
  $('trimRead').innerHTML = `${fmtT(tr.t0)} → ${fmtT(tr.t1)} <span style="color:var(--text-3)">· keeps ${dur(tr.t1 - tr.t0)} of ${dur(f.summary.duration)}</span>`;
});

// ------------------------------------------------------------------ extra exports

function download(blob, name) {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = name;
  document.body.appendChild(a);
  a.click();
  setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 4000);
}

on('extra-export', async (kind, range) => {
  if (!current) return;
  const f = current.flight, S = f.series, stem = current.log.head.name.replace(/\.[^.]+$/, '');
  const i0 = lowerBound(S.t, range.t0), i1 = lowerBound(S.t, range.t1);
  if (kind === 'png') { await saveSnapshot(); return; }
  if (kind === 'summary') {
    const s = { file: current.log.head.name, ...f.summary, events: f.events.map((e) => ({ t: e.t, tPlus: f.tLaunch != null ? e.t - f.tLaunch : null, label: e.label, source: e.source, ...(e.vals || {}) })), notes: f.notes, rocketAxis: f.noseLabel, heading: f.headingSource, pad: f.pad };
    download(new Blob([JSON.stringify(s, null, 2)], { type: 'application/json' }), `${stem}_summary.json`);
    return;
  }
  if (kind === 'traj') {
    const lines = ['time_s,t_plus_s,east_m,north_m,up_m,alt_msl_m,lat_deg,lon_deg,v_east_ms,v_north_ms,v_up_ms,speed_ms,mach,q_pa,axial_g,total_g,tilt_deg,heading_deg,roll_rps,qw,qx,qy,qz,phase'];
    const o = f.origin, ph = ['pad', 'boost', 'coast', 'descent', 'main', 'landed', 'log'];
    for (let i = i0; i < i1; i++) {
      const lat = o.hasPos ? (o.lat + S.n[i] / o.kLat).toFixed(7) : '', lon = o.hasPos ? (o.lon + S.e[i] / o.kLon).toFixed(7) : '';
      lines.push([S.t[i].toFixed(4), f.tLaunch != null ? (S.t[i] - f.tLaunch).toFixed(4) : '', S.e[i].toFixed(2), S.n[i].toFixed(2), S.u[i].toFixed(2), S.msl[i].toFixed(2), lat, lon,
        S.ve[i].toFixed(2), S.vn[i].toFixed(2), S.vu[i].toFixed(2), S.speed[i].toFixed(2), S.mach[i].toFixed(3), S.qdyn[i].toFixed(0), S.gAx[i].toFixed(3), S.gTot[i].toFixed(3),
        S.tilt[i].toFixed(2), S.azim[i].toFixed(1), S.roll[i].toFixed(3), S.q[4 * i].toFixed(5), S.q[4 * i + 1].toFixed(5), S.q[4 * i + 2].toFixed(5), S.q[4 * i + 3].toFixed(5), ph[S.phase[i]]].join(','));
    }
    download(new Blob([lines.join('\n') + '\n'], { type: 'text/csv' }), `${stem}_trajectory.csv`);
    return;
  }
  if (kind === 'kml') {
    const o = f.origin;
    if (!o.hasPos) { toast('No GPS position in this log, so there is nothing to place on a map.', { error: true }); return; }
    const pts = [];
    const step = Math.max(1, Math.floor((i1 - i0) / 4000));
    for (let i = i0; i < i1; i += step) pts.push(`${(o.lon + S.e[i] / o.kLon).toFixed(7)},${(o.lat + S.n[i] / o.kLat).toFixed(7)},${S.msl[i].toFixed(1)}`);
    const pm = (name, lon, lat, alt) => `<Placemark><name>${esc(name)}</name><Point><altitudeMode>absolute</altitudeMode><coordinates>${lon},${lat},${alt}</coordinates></Point></Placemark>`;
    const evs = f.events.filter((e) => e.source === 'detected' && e.t >= range.t0 && e.t <= range.t1).map((e) => {
      const i = Math.min(S.t.length - 1, lowerBound(S.t, e.t));
      return pm(e.label, (o.lon + S.e[i] / o.kLon).toFixed(7), (o.lat + S.n[i] / o.kLat).toFixed(7), S.msl[i].toFixed(1));
    }).join('');
    const kml = `<?xml version="1.0" encoding="UTF-8"?><kml xmlns="http://www.opengis.net/kml/2.2"><Document><name>${esc(stem)}</name>
<Style id="p"><LineStyle><color>ff0a9fff</color><width>4</width></LineStyle><PolyStyle><color>440a9fff</color></PolyStyle></Style>
<Placemark><name>Flight path</name><styleUrl>#p</styleUrl><LineString><extrude>1</extrude><tessellate>1</tessellate><altitudeMode>absolute</altitudeMode><coordinates>${pts.join(' ')}</coordinates></LineString></Placemark>${evs}</Document></kml>`;
    download(new Blob([kml], { type: 'application/vnd.google-earth.kml+xml' }), `${stem}.kml`);
  }
});

// ------------------------------------------------------------------ snapshot

function snapOpts() { return { ...DEFAULTS.snapshot, ...(state.settings.snapshot || {}) }; }

// What the HUD shows right now, for the image's flight-data card and title.
function snapOverlay() {
  const f = current.flight, h = current.log.head;
  const ses = (h.meta || {}).session;
  const t = state.t;
  const when = f.utc0 != null ? utc(f.utc0 + t, true).slice(0, 19).replace('T', ' ') + ' UTC' : null;
  const txt = (id) => $(id).textContent;
  const pb = getComputedStyle($('phaseBadge')).getPropertyValue('--pc').trim();
  const phaseColor = pb.startsWith('var(') ? getComputedStyle(document.documentElement).getPropertyValue(pb.slice(4, -1)).trim() : pb;
  return {
    title: h.name.replace(/\.[^.]+$/, '') + (f.isFlight && f.summary.apogee ? ` · apogee ${num(U.len(f.summary.apogee).v, 0)} ${U.len(f.summary.apogee).u}` : ''),
    subtitle: [when, ses ? `session ${ses.session_id}` : null, f.origin.hasPos ? `${Math.abs(f.pad.lat).toFixed(4)}°${f.pad.lat >= 0 ? 'N' : 'S'} ${Math.abs(f.pad.lon).toFixed(4)}°${f.pad.lon >= 0 ? 'E' : 'W'}` : null].filter(Boolean).join(' · '),
    clockLabel: txt('clockLabel'), clock: txt('clock'), phase: txt('phaseName'), phaseColor: phaseColor || '#7b88a8',
    metrics: [
      { label: 'Altitude', value: txt('hAlt'), unit: txt('hAltU'), sub: txt('hAltSub') },
      { label: 'Speed', value: txt('hSpd'), unit: txt('hSpdU'), sub: txt('hSpdSub') },
      { label: 'Vertical', value: txt('hVz'), unit: txt('hVzU'), sub: txt('hVzSub') },
      { label: 'Accel', value: txt('hAcc'), unit: 'g', sub: txt('hAccSub'), warn: $('hAcc').closest('.metric').classList.contains('warn') },
    ],
  };
}

async function saveSnapshot() {
  if (!current) return;
  const o = snapOpts();
  const b = await scene.snapshot(o, snapOverlay());
  const tPart = current.flight.tLaunch != null ? `_T${state.t - current.flight.tLaunch >= 0 ? '+' : '-'}${Math.abs(state.t - current.flight.tLaunch).toFixed(1)}s` : '';
  download(b, `${current.log.head.name.replace(/\.[^.]+$/, '')}${tPart}.png`);
}

function bindSnapshotUi() {
  const pop = $('snapPop');
  const sync = () => {
    const o = snapOpts();
    pop.querySelectorAll('[data-snap]').forEach((el) => { el.checked = !!o[el.dataset.snap]; });
    pop.querySelectorAll('#snapScale button').forEach((b) => b.classList.toggle('on', Number(b.dataset.scale) === o.scale));
  };
  const save = (patch) => { state.settings.snapshot = { ...snapOpts(), ...patch }; saveSettings(); sync(); };
  $('snapBtn').addEventListener('click', () => { sync(); pop.classList.toggle('open'); $('layersPop').classList.remove('open'); });
  pop.querySelectorAll('[data-snap]').forEach((el) => el.addEventListener('change', () => save({ [el.dataset.snap]: el.checked })));
  pop.querySelectorAll('#snapScale button').forEach((b) => b.addEventListener('click', () => save({ scale: Number(b.dataset.scale) })));
  $('snapGo').addEventListener('click', async () => { pop.classList.remove('open'); await saveSnapshot(); });
}

// ------------------------------------------------------------------ commands

async function openDialog() {
  if (hello.native) {
    const r = await api.post('/api/dialog/open', { start: current ? current.path.replace(/[^/]+$/, '') : null });
    if (r.path) openPath(r.path);
  } else $('fileInput').click();
}

function command(cmd, arg) {
  switch (cmd) {
    case 'open': return openDialog();
    case 'open-path': return openPath(arg);
    case 'library': return library.open && current ? library.hide() : library.show(current && current.path);
    case 'export': if (current) exportDialog({ flight: current.flight, log: current.log, logId: current.logId, native: hello.native }); return;
    case 'settings': return settingsDialog(applySettings);
    case 'shortcuts': return shortcutsDialog();
    case 'snapshot': return saveSnapshot();
    case 'reveal': if (current) api.post('/api/reveal', { path: current.path }); return;
    case 'play-toggle': if (current) set('playing', !state.playing); return;
    case 'goto-launch': return goto('launch');
    case 'goto-apogee': return goto('apogee');
    case 'goto-landing': return goto('landing');
    case 'goto-start': return seek(state.view.t0);
    case 'goto-end': return seek(state.view.t1);
    case 'prev-event': return jumpEvent(-1);
    case 'next-event': return jumpEvent(1);
    case 'layout-split': case 'layout-3d': case 'layout-charts': return setLayout(cmd.slice(7));
    case 'zoom-flight': return zoom('flight');
    case 'zoom-all': return zoom('all');
    case 'zoom-toggle': return zoom(state.zoomKind === 'flight' ? 'all' : 'flight');
    case 'fullscreen-3d': app.classList.toggle('max3d'); if (app.classList.contains('max3d') && state.layout === 'charts') setLayout('split'); return;
    case 'cycle-clock': { const order = ['mission', 'boot', 'utc']; state.settings.clock = order[(order.indexOf(setting('clock')) + 1) % 3]; saveSettings(); emit('t', state.t); return; }
    case 'drag-over': app.classList.add('dragging'); return;
    case 'drag-leave': app.classList.remove('dragging'); return;
    case 'downloaded': toast(`Saved <b>${esc(String(arg).split('/').pop())}</b>`, { actions: [{ label: 'Show', run: () => api.post('/api/reveal', { path: arg }) }] }); return;
    default: return undefined;
  }
}

function setLayout(l) {
  state.layout = l;
  app.classList.remove('layout-split', 'layout-3d', 'layout-charts');
  app.classList.add(`layout-${l}`);
  document.querySelectorAll('#layoutSeg button').forEach((b) => b.classList.toggle('on', b.dataset.layout === l));
  requestAnimationFrame(() => { charts.layout(); scene.resize(); });
}

function setCamera(m) {
  scene.setMode(m);
  state.camera = m;
  document.querySelectorAll('#camSeg button').forEach((b) => b.classList.toggle('on', b.dataset.cam === m));
}

function applySettings(next) {
  const prev = state.settings;
  state.settings = next;
  saveSettings();
  setUnitSystem(setting('units'));
  scene.setQuality(setting('quality'), setting('bloom'));
  const reanalyse = ['mounting', 'heading', 'declination', 'baroTrust', 'gpsMinSats', 'launchG'].some((k) => prev[k] !== next[k]);
  const rebuild = ['rocketLength', 'rocketColor', 'rocketAccent', 'imagery', 'terrain', 'terrainScale'].some((k) => prev[k] !== next[k]);
  if (!current) return;
  if (reanalyse) {
    loading(true, 'Re-running the analysis');
    step('analyse', 0.3, 'Fusing trajectory and attitude');
    runAnalysis(current.log).then((f) => { current.flight = f; const t = state.t; show(current); seek(t); loading(false); rememberSummary(current); })
      .catch((e) => { loading(false); toast(esc(e.message), { error: true }); });
  } else {
    if (rebuild) { const t = state.t; scene.setFlight(current.flight, sceneOpts()); seek(t); }
    hud.setFlight(current.flight, current.log);
    charts.setData(current.flight, current.log.cols);
    timeline.bgDirty = true; timeline.dirty = true;
    emit('t', state.t);
  }
}

function applyLayerSettings() {
  const L = setting('layers') || {};
  document.querySelectorAll('#layersPop [data-layer]').forEach((el) => {
    const k = el.dataset.layer;
    if (k in L) el.checked = !!L[k];
    scene.layers[k] = el.checked;
  });
  scene.applyLayers();
  document.querySelectorAll('#colorSeg button').forEach((b) => b.classList.toggle('on', b.dataset.color === setting('pathColor')));
  document.querySelectorAll('#scaleSeg button').forEach((b) => b.classList.toggle('on', b.dataset.scale === setting('rocketScale')));
}

function buildChartMenu() {
  const on_ = new Set(charts.charts.map((c) => c.id));
  $('chartPop').innerHTML = `<div class="pop-title">Charts</div>` + Object.entries(CHARTS).map(([id, c]) =>
    `<label class="tog"><input type="checkbox" data-chart="${id}"${on_.has(id) ? ' checked' : ''}><span>${esc(c.title)}<small>${esc(c.desc)}</small></span></label>`).join('');
  $('chartPop').querySelectorAll('[data-chart]').forEach((el) => el.addEventListener('change', () => {
    const ids = charts.charts.map((c) => c.id).filter((x) => x !== el.dataset.chart);
    if (el.checked) ids.push(el.dataset.chart);
    charts.setCharts(ids);
    state.settings.charts = ids;
    saveSettings();
  }));
}

// ------------------------------------------------------------------ UI bindings

function bindUi() {
  document.addEventListener('click', (e) => {
    const b = e.target.closest('[data-cmd]');
    if (b) { command(b.dataset.cmd); return; }
    if (!e.target.closest('.popover') && !e.target.closest('#layersBtn') && !e.target.closest('#addChartBtn') && !e.target.closest('#snapBtn')) document.querySelectorAll('.popover.open').forEach((p) => p.classList.remove('open'));
  });
  $('layersBtn').addEventListener('click', () => { $('layersPop').classList.toggle('open'); $('snapPop').classList.remove('open'); });
  bindSnapshotUi();
  $('addChartBtn').addEventListener('click', () => $('chartPop').classList.toggle('open'));
  document.querySelectorAll('#layersPop [data-layer]').forEach((el) => el.addEventListener('change', () => {
    scene.setLayer(el.dataset.layer, el.checked);
    state.settings.layers = { ...(state.settings.layers || {}), [el.dataset.layer]: el.checked };
    saveSettings();
  }));
  document.querySelectorAll('#colorSeg button').forEach((b) => b.addEventListener('click', () => {
    scene.setColorBy(b.dataset.color); state.settings.pathColor = b.dataset.color; saveSettings();
    document.querySelectorAll('#colorSeg button').forEach((x) => x.classList.toggle('on', x === b));
  }));
  document.querySelectorAll('#scaleSeg button').forEach((b) => b.addEventListener('click', () => {
    scene.scaleMode = b.dataset.scale; scene.needs = true; state.settings.rocketScale = b.dataset.scale; saveSettings();
    document.querySelectorAll('#scaleSeg button').forEach((x) => x.classList.toggle('on', x === b));
  }));
  document.querySelectorAll('#camSeg button').forEach((b) => b.addEventListener('click', () => setCamera(b.dataset.cam)));
  document.querySelectorAll('#layoutSeg button').forEach((b) => b.addEventListener('click', () => setLayout(b.dataset.layout)));
  document.querySelectorAll('#zoomSeg button').forEach((b) => b.addEventListener('click', () => zoom(b.dataset.zoom)));
  $('loopBtn').addEventListener('click', () => { set('loop', !state.loop); $('loopBtn').classList.toggle('on', state.loop); });
  $('trimBtn').addEventListener('click', startTrim);
  $('trimCancel').addEventListener('click', () => { set('trim', null); trimUi(false); });
  $('trimPreset').addEventListener('click', () => {
    const f = state.flight;
    if (f && f.isFlight) set('trim', { t0: f.tLaunch - 30, t1: (f.tLand ?? f.tLaunch + 600) + 30 });
  });
  $('fileInput').addEventListener('change', (e) => { const f = e.target.files[0]; if (f) openPath(null, f); e.target.value = ''; });

  // split resizer
  const rz = $('resizer');
  rz.addEventListener('mousedown', (e) => {
    e.preventDefault();
    const stage = $('stage').getBoundingClientRect();
    rz.classList.add('drag');
    const move = (ev) => {
      const frac = Math.max(0.2, Math.min(0.85, (ev.clientY - stage.top) / stage.height));
      app.style.setProperty('--split', `${frac * 100}%`);
      state.settings.splitFrac = frac;
    };
    const up = () => { rz.classList.remove('drag'); window.removeEventListener('mousemove', move); window.removeEventListener('mouseup', up); saveSettings(); };
    window.addEventListener('mousemove', move);
    window.addEventListener('mouseup', up);
  });
  if (setting('splitFrac')) app.style.setProperty('--split', `${setting('splitFrac') * 100}%`);

  // drag & drop (browser mode; the desktop window handles drops natively)
  let dragDepth = 0;
  window.addEventListener('dragenter', (e) => { if (e.dataTransfer && [...e.dataTransfer.types].includes('Files')) { dragDepth++; app.classList.add('dragging'); e.preventDefault(); } });
  window.addEventListener('dragover', (e) => { if (app.classList.contains('dragging')) e.preventDefault(); });
  window.addEventListener('dragleave', () => { dragDepth = Math.max(0, dragDepth - 1); if (!dragDepth) app.classList.remove('dragging'); });
  window.addEventListener('drop', (e) => {
    e.preventDefault(); dragDepth = 0; app.classList.remove('dragging');
    const f = e.dataTransfer.files && e.dataTransfer.files[0];
    if (f) openPath(null, f);
  });

  // keyboard
  window.addEventListener('keydown', (e) => {
    if (e.target.closest && e.target.closest('input, select, textarea')) return;
    const meta = e.metaKey || e.ctrlKey;
    if (meta) {
      const k = e.key.toLowerCase();
      const map = { o: 'open', e: 'export', l: 'library', ',': 'settings', '1': 'layout-split', '2': 'layout-3d', '3': 'layout-charts', f: 'zoom-flight', '0': 'zoom-all', '/': 'shortcuts' };
      if (map[k] && !hello.native) { e.preventDefault(); command(map[k]); }
      return;
    }
    if (isOpen() || library.open) return;
    const k = e.key;
    const big = e.shiftKey ? 1 : e.altKey ? 10 : 0.1;
    if (k === ' ') { e.preventDefault(); command('play-toggle'); }
    else if (k === 'ArrowRight') { e.preventDefault(); seek(state.t + big); }
    else if (k === 'ArrowLeft') { e.preventDefault(); seek(state.t - big); }
    else if (k === ']') jumpEvent(1);
    else if (k === '[') jumpEvent(-1);
    else if (k === 'Home') seek(state.view.t0);
    else if (k === 'End') seek(state.view.t1);
    else if (k === '+' || k === '=') setSpeed(SPEEDS[Math.min(SPEEDS.length - 1, SPEEDS.indexOf(state.speed) + 1)]);
    else if (k === '-' || k === '_') setSpeed(SPEEDS[Math.max(0, SPEEDS.indexOf(state.speed) - 1)]);
    else if (k === 'l' && !e.shiftKey) goto('launch');
    else if (k === 'L' && e.shiftKey) $('loopBtn').click();
    else if (k === 'a') goto('apogee');
    else if (k === 'd') goto('landing');
    else if (k === 'c') setCamera(CAMS[(CAMS.indexOf(scene.mode) + 1) % CAMS.length]);
    else if (k === 'f') { scene.focusRocket(); }
    else if (k === 't') { if (state.trim) { set('trim', null); trimUi(false); } else startTrim(); }
    else if (k === '?') shortcutsDialog();
    else if (k === 'Escape') { document.querySelectorAll('.popover.open').forEach((p) => p.classList.remove('open')); if (app.classList.contains('max3d')) app.classList.remove('max3d'); }
  });
}

boot();
