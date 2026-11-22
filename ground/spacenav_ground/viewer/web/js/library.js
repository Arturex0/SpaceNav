// The log library: logs in the repo's data folder, added folders, a flight
// computer plugged in as a USB drive, and recently opened files.

import * as api from './api.js';
import { bytes, dateStr, shortDur, esc, U, num } from './format.js';
import { icon } from './icons.js';

const $ = (id) => document.getElementById(id);

export class Library {
  constructor(onOpen, native) {
    this.onOpen = onOpen;
    this.native = native;
    this.data = null;
    $('libSearch').addEventListener('input', () => this.render());
    $('addFolderBtn').addEventListener('click', () => this.addFolder());
    $('libBack').addEventListener('click', () => this.hide());
  }

  async show(currentPath) {
    this.current = currentPath;
    document.getElementById('app').classList.add('lib-open');
    $('libBack').classList.toggle('hidden', !currentPath);
    await this.refresh();
    $('libSearch').focus();
  }

  hide() { document.getElementById('app').classList.remove('lib-open'); }
  get open() { return document.getElementById('app').classList.contains('lib-open'); }

  async refresh() {
    try { this.data = await api.get('/api/library'); } catch (e) { this.data = { dirs: [], logs: [], recent: [] }; }
    this.render();
  }

  async addFolder() {
    if (!this.native) {
      const p = prompt('Folder with flight logs (full path):');
      if (!p) return;
      this.data = await api.post('/api/library/add', { path: p });
      this.render();
      return;
    }
    const r = await api.post('/api/dialog/folder', {});
    if (r.path) { this.data = await api.post('/api/library/add', { path: r.path }); this.render(); }
  }

  render() {
    const d = this.data || { dirs: [], logs: [], recent: [] };
    const q = $('libSearch').value.trim().toLowerCase();
    $('libDirs').innerHTML = d.dirs.map((x) => `<span class="dir-chip ${x.kind}" title="${esc(x.path)}">${icon(x.kind === 'board' ? 'usb' : 'folder')}${esc(x.kind === 'board' ? `${x.label} (flight computer)` : x.label)}${x.kind === 'folder' ? `<button data-rm="${esc(x.path)}" title="Remove from the library">✕</button>` : ''}</span>`).join('') || '<span class="dir-chip">No library folders yet</span>';
    $('libDirs').querySelectorAll('[data-rm]').forEach((b) => b.addEventListener('click', async () => { this.data = await api.post('/api/library/remove', { path: b.dataset.rm }); this.render(); }));
    const match = (l) => !q || l.name.toLowerCase().includes(q) || (l.dir || '').toLowerCase().includes(q);
    const seen = new Set();
    const recent = d.recent.filter(match);
    recent.forEach((l) => seen.add(l.path));
    const board = d.logs.filter((l) => l.source === 'board' && match(l) && !seen.has(l.path));
    const rest = d.logs.filter((l) => l.source !== 'board' && match(l) && !seen.has(l.path));
    let html = '';
    let k = 0;
    const cards = (list) => list.map((l) => this.card(l, k++)).join('');
    if (board.length) html += `<div class="lib-section">On the flight computer</div>${cards(board)}`;
    if (recent.length) html += `<div class="lib-section">Recent</div>${cards(recent)}`;
    if (rest.length) html += `<div class="lib-section">Library</div>${cards(rest)}`;
    if (!html) html = `<div class="lib-empty">${q ? 'No logs match the filter.' : 'No logs found. Open a .BIN or .TXT file, drop one here, or add a folder.'}</div>`;
    $('libGrid').innerHTML = html;
    $('libGrid').querySelectorAll('.lcard').forEach((c) => c.addEventListener('click', () => this.onOpen(c.dataset.path)));
  }

  card(l, k) {
    const s = l.summary;
    const flight = s && s.isFlight;
    const kind = l.name.toUpperCase().startsWith('FLT') ? 'Flight' : 'Bench';
    const when = s && s.utcStart ? dateStr(s.utcStart) : dateStr(l.mtime);
    let body;
    if (s) {
      const apo = flight ? U.len(s.apogee) : null;
      const ms = flight ? U.speed(s.maxSpeed) : null;
      body = `<div class="lc-art">${this.art(s)}</div>
        <div class="lc-stats">
          <div><small>${flight ? 'Apogee' : 'Duration'}</small>${flight ? `${num(apo.v, 0)} ${apo.u}` : shortDur(s.duration)}</div>
          <div><small>${flight ? 'Max speed' : 'Max alt'}</small>${flight ? `${num(ms.v, 0)} ${ms.u}` : s.maxAlt != null ? `${num(U.len(s.maxAlt).v, 0)} ${U.lenUnit()}` : '—'}</div>
          <div><small>${flight ? 'Flight' : 'Size'}</small>${flight ? shortDur(s.flightTime) : bytes(l.size)}</div>
        </div>`;
    } else {
      body = `<div class="lc-art">${this.art(null)}</div><div class="lc-empty">Not opened yet · ${bytes(l.size)}</div>`;
    }
    return `<div class="lcard${this.current === l.path ? ' open-now' : ''}" data-path="${esc(l.path)}" style="animation-delay:${Math.min(k, 16) * 25}ms" title="${esc(l.path)}">
      <div class="lc-top">${icon(kind === 'Flight' ? 'rocket' : 'chart')}<span class="lc-name">${esc(l.name)}</span><span class="lc-fmt">${esc((l.format || '').toUpperCase())}</span></div>
      <div class="lc-sub">${kind} · ${when}${s && s.duration ? ` · ${shortDur(s.duration)} log` : ''}</div>
      ${body}</div>`;
  }

  // a small profile drawing from the cached summary
  art(s) {
    const prof = s && s.profile;
    if (!prof || prof.length < 2) {
      return `<svg viewBox="0 0 300 64" preserveAspectRatio="none"><path d="M0 60 L300 60" stroke="rgba(150,170,230,.18)" stroke-width="1" fill="none" stroke-dasharray="3 4"/></svg>`;
    }
    const mx = Math.max(1, ...prof);
    const pts = prof.map((v, i) => `${(i / (prof.length - 1)) * 300},${60 - (Math.max(0, v) / mx) * 54}`).join(' L');
    return `<svg viewBox="0 0 300 64" preserveAspectRatio="none"><defs><linearGradient id="lg${s.key}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ff9f0a" stop-opacity=".45"/><stop offset="1" stop-color="#ff9f0a" stop-opacity="0"/></linearGradient></defs>
      <path d="M0,60 L${pts} L300,60 Z" fill="url(#lg${s.key})"/><path d="M${pts}" stroke="#ffb340" stroke-width="1.6" fill="none" vector-effect="non-scaling-stroke"/></svg>`;
  }
}
