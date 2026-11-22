// Units and number formatting. Every value is stored in SI; the unit system
// only changes what is shown.

export const units = { system: 'metric' };

const M_FT = 3.280839895;

export function setUnitSystem(sys) { units.system = sys === 'imperial' ? 'imperial' : 'metric'; }

export const U = {
  len(m) { return units.system === 'imperial' ? { v: m * M_FT, u: 'ft' } : { v: m, u: 'm' }; },
  dist(m) {
    if (units.system === 'imperial') {
      const ft = m * M_FT;
      return Math.abs(ft) >= 5280 ? { v: ft / 5280, u: 'mi', d: 2 } : { v: ft, u: 'ft', d: 0 };
    }
    return Math.abs(m) >= 1000 ? { v: m / 1000, u: 'km', d: 2 } : { v: m, u: 'm', d: 0 };
  },
  speed(ms) { return units.system === 'imperial' ? { v: ms * M_FT, u: 'ft/s' } : { v: ms, u: 'm/s' }; },
  lenUnit() { return units.system === 'imperial' ? 'ft' : 'm'; },
  speedUnit() { return units.system === 'imperial' ? 'ft/s' : 'm/s'; },
  lenK() { return units.system === 'imperial' ? M_FT : 1; },
};

export function num(v, d = 0) {
  if (v == null || !isFinite(v)) return '—';
  return v.toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });
}

export function fixed(v, d = 1) {
  if (v == null || !isFinite(v)) return '—';
  return v.toFixed(d);
}

export function signed(v, d = 1) {
  if (v == null || !isFinite(v)) return '—';
  const s = v.toFixed(d);
  return v > 0 ? '+' + s : s;
}

export function len(m, d = 0) { const r = U.len(m); return `${num(r.v, d)} ${r.u}`; }
export function dist(m) { const r = U.dist(m); return `${num(r.v, r.d)} ${r.u}`; }
export function speed(ms, d = 0) { const r = U.speed(ms); return `${num(r.v, d)} ${r.u}`; }

export function bytes(n) {
  if (n == null) return '—';
  if (n < 1024) return `${n} B`;
  if (n < 1024 ** 2) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 ** 3) return `${(n / 1024 ** 2).toFixed(1)} MB`;
  return `${(n / 1024 ** 3).toFixed(2)} GB`;
}

// Mission clock: T-/T+ mm:ss.cc relative to launch.
export function tplus(dt, cs = true) {
  if (dt == null || !isFinite(dt)) return '—';
  const sign = dt < 0 ? '−' : '+';
  let a = Math.abs(dt);
  const h = Math.floor(a / 3600); a -= h * 3600;
  const m = Math.floor(a / 60); a -= m * 60;
  const s = cs ? a.toFixed(2).padStart(5, '0') : Math.floor(a).toString().padStart(2, '0');
  return `T${sign} ${h ? h + ':' + String(m).padStart(2, '0') : String(m).padStart(2, '0')}:${s}`;
}

export function dur(s) {
  if (s == null || !isFinite(s)) return '—';
  const a = Math.abs(s);
  if (a < 60) return `${a.toFixed(a < 10 ? 2 : 1)} s`;
  if (a < 3600) return `${Math.floor(a / 60)} min ${Math.round(a % 60)} s`;
  return `${Math.floor(a / 3600)} h ${Math.round((a % 3600) / 60)} min`;
}

export function shortDur(s) {
  if (s == null || !isFinite(s)) return '—';
  const a = Math.abs(s);
  if (a < 60) return `${a.toFixed(1)}s`;
  if (a < 3600) return `${Math.floor(a / 60)}m ${String(Math.round(a % 60)).padStart(2, '0')}s`;
  return `${Math.floor(a / 3600)}h ${String(Math.round((a % 3600) / 60)).padStart(2, '0')}m`;
}

export function utc(unix, withDate = false) {
  if (unix == null || !isFinite(unix)) return '—';
  const d = new Date(unix * 1000);
  const iso = d.toISOString();
  return withDate ? `${iso.slice(0, 10)} ${iso.slice(11, 22)}Z` : `${iso.slice(11, 22)}Z`;
}

export function dateStr(unix) {
  if (unix == null || !isFinite(unix)) return '—';
  const d = new Date(unix * 1000);
  return d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
}

export function latlon(lat, lon) {
  if (lat == null || !isFinite(lat)) return '—';
  return `${Math.abs(lat).toFixed(5)}° ${lat >= 0 ? 'N' : 'S'}, ${Math.abs(lon).toFixed(5)}° ${lon >= 0 ? 'E' : 'W'}`;
}

export function bearing(deg) {
  if (deg == null || !isFinite(deg)) return '—';
  const n = ((deg % 360) + 360) % 360;
  const names = ['N', 'NNE', 'NE', 'ENE', 'E', 'ESE', 'SE', 'SSE', 'S', 'SSW', 'SW', 'WSW', 'W', 'WNW', 'NW', 'NNW'];
  return `${Math.round(n)}° ${names[Math.round(n / 22.5) % 16]}`;
}

// "Nice" tick step for an axis.
export function niceStep(range, target) {
  const raw = range / Math.max(1, target);
  const p = Math.pow(10, Math.floor(Math.log10(raw)));
  const f = raw / p;
  const n = f < 1.5 ? 1 : f < 3.5 ? 2 : f < 7.5 ? 5 : 10;
  return n * p;
}

export function timeStep(range, target) {
  const raw = range / Math.max(1, target);
  const steps = [0.001, 0.002, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200];
  for (const s of steps) if (s >= raw) return s;
  return 7200 * Math.ceil(raw / 7200);
}

export function axisNum(v, step) {
  const d = step >= 1 ? 0 : Math.min(4, Math.ceil(-Math.log10(step) - 1e-9));
  const a = Math.abs(v);
  if (a >= 1e5 && step >= 1000) return (v / 1000).toFixed(step >= 10000 ? 0 : 1) + 'k';
  return v.toFixed(d);
}

export function clockTick(t, step) {
  const a = Math.abs(t);
  const sign = t < 0 ? '−' : t > 0 ? '+' : '';
  if (step >= 60) {
    const h = Math.floor(a / 3600), m = Math.floor((a % 3600) / 60);
    return h ? `${sign}${h}:${String(m).padStart(2, '0')}h` : `${sign}${m}m`;
  }
  if (a >= 60) {
    const m = Math.floor(a / 60), s = a - m * 60;
    return `${sign}${m}:${s.toFixed(step < 1 ? 1 : 0).padStart(step < 1 ? 4 : 2, '0')}`;
  }
  return `${sign}${a.toFixed(step < 0.1 ? 2 : step < 1 ? 1 : 0)}s`;
}

export function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}
