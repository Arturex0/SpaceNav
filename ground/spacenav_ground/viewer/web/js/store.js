// App-wide state with a tiny event bus. Views subscribe to the keys they draw.

const listeners = new Map();

export const state = {
  log: null,          // { head, cols } from api.fetchLog
  flight: null,       // analysis result (analysis.js)
  t: 0,               // current time, seconds since boot
  playing: false,
  speed: 1,
  loop: false,
  view: { t0: 0, t1: 1 },    // chart x-range
  hover: null,               // time under the mouse in a chart, or null
  trim: null,                // { t0, t1 } while trimming
  layout: 'split',
  camera: 'orbit',
  settings: {},
};

export function on(key, fn) {
  if (!listeners.has(key)) listeners.set(key, new Set());
  listeners.get(key).add(fn);
  return () => listeners.get(key).delete(fn);
}

export function emit(key, ...args) {
  const set = listeners.get(key);
  if (set) for (const fn of [...set]) fn(...args);
}

export function set(key, value) {
  state[key] = value;
  emit(key, value);
}

// Defaults for every setting. Saved to ~/.spacenav/viewer/settings.json.
export const DEFAULTS = {
  units: 'metric',
  clock: 'mission',           // mission (T±) | boot | utc
  mounting: 'auto',           // auto | +X | -X | +Y | -Y | +Z | -Z  (board axis along the nose)
  heading: 'auto',            // auto | gps | mag | none
  declination: 0,
  baroTrust: 100,             // m/s: the baro is trusted below this speed
  gpsMinSats: 5,
  launchG: 3,
  imagery: 'satellite',       // satellite | topo | none
  terrain: true,
  terrainScale: 1,
  quality: 'high',            // high | medium | low
  bloom: true,
  rocketLength: 1.6,
  rocketColor: '#f4f6fb',
  rocketAccent: '#ff9f0a',
  charts: ['alt', 'vel', 'acc', 'att', 'rates', 'mach'],
  chartHeight: 150,
  layers: {},
  pathColor: 'phase',
  rocketScale: 'auto',
  splitFrac: 0.58,
  snapshot: { markers: true, data: true, title: true, rings: false, scale: 1 },
  library_dirs: [],
  recent: [],
};

export function setting(k) {
  return state.settings[k] ?? DEFAULTS[k];
}
