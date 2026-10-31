#!/usr/bin/env python3
"""Render the trajectory from a SpaceNav log on a real map, coloured by
acceleration (or speed, cornering, g-force, altitude) from fused IMU + GPS data.

2D: top-down view on satellite / street / topo tiles, as a static plot and an
    animation (matplotlib windows, or saved to .png/.gif), with speed /
    acceleration timelines and a g-g (friction circle) diagram.
3D: interactive browser view with real terrain and satellite imagery, play /
    scrub controls, colour-mode switch, event list, timeline and g-g diagram.
    Written to output/<LOG>_3d.html and opened in your browser.

See motion.py for how IMU and GPS are combined.

Usage:
    python gps_map.py                        # pick a log, show 2D + 3D
    python gps_map.py 39 --view 3d
    python gps_map.py 39 --view 2d --color speed --map topo
    python gps_map.py 39 --view 2d --save output/log39.gif
"""

import argparse
import json
import math
import sys
import webbrowser
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.animation import FuncAnimation
from matplotlib.collections import LineCollection
from matplotlib.colors import LinearSegmentedColormap, Normalize
from mpl_toolkits.axes_grid1.anchored_artists import AnchoredSizeBar

import motion
from log_parser import choose_log
from map_tiles import PROVIDERS, DynamicBasemap, to_mercator

OUTPUT_DIR = Path(__file__).resolve().parent / "output"
G = motion.G

# Colour ramps shared by the 2D plots and the 3D page: (position, (r, g, b))
DIVERGING = [(0.0, (215, 25, 28)), (0.25, (253, 174, 97)), (0.5, (255, 255, 191)),
             (0.75, (166, 217, 106)), (1.0, (26, 150, 65))]           # red..green
SEQUENTIAL = [(0.0, (70, 40, 170)), (0.25, (150, 30, 160)), (0.5, (215, 75, 115)),
              (0.75, (250, 150, 60)), (1.0, (240, 249, 33))]          # plasma-like
EVENT_STYLE = {  # kind: (matplotlib marker, colour)
    "hard brake": ("v", "#d7191c"),
    "hard accel": ("^", "#1a9641"),
    "sharp turn": ("D", "#fdae61"),
    "stop": ("s", "#ffffff"),
}


def _cmap(stops):
    return LinearSegmentedColormap.from_list(
        "m", [(p, tuple(c / 255 for c in rgb)) for p, rgb in stops])


def _sym_limit(v, lo=0.1, hi=0.6):
    """Symmetric colour limit: 98th percentile, rounded to 0.05 g."""
    return float(np.clip(math.ceil(np.percentile(np.abs(v), 98) / 0.05) * 0.05, lo, hi))


class Track:
    """Fused motion of one log plus colour metrics."""

    def __init__(self, path, include_dr=True):
        self.name = path.stem
        try:
            m = motion.compute(path, include_dr=include_dr)
        except ValueError as e:
            sys.exit(str(e))
        self.m = m
        self.t, self.lat, self.lon, self.alt = m.t, m.lat, m.lon, m.alt
        self.speed, self.dist, self.events = m.speed, m.dist, m.events
        self.along_g, self.alat_g = m.a_long / G, m.a_lat / G

        la = _sym_limit(self.along_g)
        ll = _sym_limit(self.alat_g)
        gt = np.hypot(self.along_g, self.alat_g)
        self.metrics = {
            "accel": dict(label="longitudinal accel [g]  (- braking / + accelerating)",
                          values=self.along_g, vmin=-la, vmax=la, stops=DIVERGING,
                          unit="g", digits=2),
            "lateral": dict(label="lateral accel [g]  (- right turn / + left turn)",
                            values=self.alat_g, vmin=-ll, vmax=ll, stops=DIVERGING,
                            unit="g", digits=2),
            "gforce": dict(label="total horizontal g-force [g]", values=gt, vmin=0,
                           vmax=max(0.1, float(np.percentile(gt, 98))), stops=SEQUENTIAL,
                           unit="g", digits=2),
            "speed": dict(label="speed [km/h]", values=self.speed * 3.6, vmin=0,
                          vmax=max(5.0, float(self.speed.max() * 3.6)), stops=SEQUENTIAL,
                          unit="km/h", digits=0),
            "alt": dict(label="GPS altitude [m]", values=self.alt,
                        vmin=float(self.alt.min()), vmax=float(self.alt.max()) + 1e-3,
                        stops=SEQUENTIAL, unit="m", digits=0),
            "time": dict(label="time [s]", values=self.t, vmin=0,
                         vmax=float(self.t[-1]), stops=SEQUENTIAL, unit="s", digits=0),
        }

    def fusion_note(self):
        m = self.m
        if m.source == "imu+gps":
            return (f"IMU+GPS fusion (forward-axis fit R²={m.fit_r2:.2f}, "
                    f"GPS lag {-m.gps_lag:.2f} s)")
        return (f"GPS only - IMU not fixed to the vehicle (fit R²={m.fit_r2:.2f}); "
                f"cornering not available")

    def summary(self):
        return (f"{self.t[-1]:.0f} s  |  {self.dist[-1]:.0f} m  |  "
                f"max {self.speed.max() * 3.6:.0f} km/h  |  "
                f"peak brake {-self.along_g.min():.2f} g  |  "
                f"peak accel {self.along_g.max():.2f} g"
                + (f"  |  peak lateral {np.abs(self.alat_g).max():.2f} g"
                   if self.m.has_lateral else ""))


# ---------------------------------------------------------------------------
# 2D
# ---------------------------------------------------------------------------

def _map_axes(ax, trk, provider, zoom):
    """Set up ax as a map around the track; return mercator x, y of the track.

    The basemap re-fetches tiles at a matching zoom level whenever the view is
    zoomed or panned, and the scale bar resizes with it.
    """
    # Pad the box and make it at least ~300 m across so short logs have context
    lat_c = (trk.lat.min() + trk.lat.max()) / 2
    lon_c = (trk.lon.min() + trk.lon.max()) / 2
    half_lat = max(np.ptp(trk.lat) / 2 * 1.15, 0.0015)
    half_lon = max(np.ptp(trk.lon) / 2 * 1.15, 0.0015 / math.cos(math.radians(lat_c)))
    (x0, x1), (y0, y1) = to_mercator([lat_c - half_lat, lat_c + half_lat],
                                     [lon_c - half_lon, lon_c + half_lon])
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])

    print(f"fetching {provider} tiles ...", end=" ", flush=True)
    basemap = DynamicBasemap(ax, provider, zoom)
    print(f"zoom {basemap.load_now()}")
    ax.figure.text(0.005, 0.005, basemap.attribution, fontsize=6, color="gray")

    # Scale bar: mercator metres are stretched by 1/cos(lat)
    k = 1 / math.cos(math.radians(lat_c))
    ink = "white" if provider == "satellite" else "black"
    bar = [None]

    def update_scale_bar(_ax=None):
        (vx0, vx1), (vy0, vy1) = ax.get_xlim(), ax.get_ylim()
        span_m = (vx1 - vx0) / k
        nice = [v * m for m in (1, 10, 100, 1000, 10000) for v in (1, 2, 5)]
        bar_m = max((v for v in nice if v <= span_m / 4), default=1)
        label = f"{bar_m / 1000:g} km" if bar_m >= 1000 else f"{bar_m:g} m"
        if bar[0] is not None:
            bar[0].remove()
        bar[0] = AnchoredSizeBar(ax.transData, bar_m * k, label, "lower left",
                                 pad=0.5, color=ink, frameon=False,
                                 size_vertical=(vy1 - vy0) / 200)
        ax.add_artist(bar[0])

    update_scale_bar()
    ax.callbacks.connect("xlim_changed", update_scale_bar)
    ax.scale_bar_cb = update_scale_bar  # keep alive (callbacks are weak refs)
    return to_mercator(trk.lat, trk.lon)


def _segments(x, y):
    pts = np.column_stack([x, y]).reshape(-1, 1, 2)
    return np.concatenate([pts[:-1], pts[1:]], axis=1)


def _layout(trk, title):
    fig = plt.figure(figsize=(15, 8.5))
    gs = fig.add_gridspec(3, 2, width_ratios=[3, 2], height_ratios=[1, 1, 1.25],
                          hspace=0.35, wspace=0.12)
    ax = fig.add_subplot(gs[:, 0])
    ax_v = fig.add_subplot(gs[0, 1])
    ax_a = fig.add_subplot(gs[1, 1], sharex=ax_v)
    ax_gg = fig.add_subplot(gs[2, 1])
    fig.suptitle(f"{trk.name} - {title}\n{trk.summary()}\n{trk.fusion_note()}",
                 fontsize=10)

    ax_v.plot(trk.m.gps_t, trk.m.gps_speed * 3.6, ".", ms=3, color="0.6",
              label="GPS (raw)")
    ax_v.plot(trk.t, trk.speed * 3.6, color="tab:blue", lw=1.2, label="fused")
    ax_v.set_ylabel("speed [km/h]")
    ax_v.legend(loc="upper right", fontsize=7)
    ax_v.grid(True, alpha=0.3)
    ax_v.tick_params(labelbottom=False)

    a = trk.along_g
    ax_a.fill_between(trk.t, a, 0, where=a >= 0, color="#1a9641", lw=0, alpha=0.8)
    ax_a.fill_between(trk.t, a, 0, where=a < 0, color="#d7191c", lw=0, alpha=0.8)
    ax_a.axhline(0, color="0.3", lw=0.6)
    ax_a.set_ylabel("long. accel [g]")
    ax_a.set_xlabel("time [s]")
    ax_a.set_xlim(trk.t[0], trk.t[-1])
    ax_a.grid(True, alpha=0.3)

    lim = max(0.3, math.ceil(np.percentile(np.hypot(a, trk.alat_g), 99.5) * 10) / 10)
    for r in np.arange(0.1, lim + 1e-9, 0.1):
        ax_gg.add_patch(plt.Circle((0, 0), r, fill=False, color="0.7", lw=0.6))
    ax_gg.axhline(0, color="0.6", lw=0.6)
    ax_gg.axvline(0, color="0.6", lw=0.6)
    ax_gg.set_xlim(-lim, lim)
    ax_gg.set_ylim(-lim, lim)
    ax_gg.set_aspect("equal")
    ax_gg.set_xlabel("lateral [g]   (right  <  >  left)", fontsize=8)
    ax_gg.set_ylabel("long. [g]", fontsize=8)
    ax_gg.set_title("g-g diagram", fontsize=9)
    ax_gg.tick_params(labelsize=7)
    return fig, ax, ax_v, ax_a, ax_gg


def _colorbar(fig, mappable, ax, met):
    cb = fig.colorbar(mappable, ax=ax, orientation="horizontal", fraction=0.04,
                      pad=0.015, aspect=35)
    cb.set_label(met["label"], fontsize=9)
    cb.ax.tick_params(labelsize=8)


def _mark_events(ax, ax_a, trk, x_of, y_of):
    seen = set()
    for e in trk.events:
        marker, colour = EVENT_STYLE[e["kind"]]
        mx, my = to_mercator(e["lat"], e["lon"])
        label = e["kind"] if e["kind"] not in seen else None
        seen.add(e["kind"])
        ax.plot(mx, my, marker, ms=9, mfc=colour, mec="black", mew=0.8, zorder=6,
                label=label)
        if e["kind"] != "stop":
            ax_a.plot(e["t"], trk.along_g[np.searchsorted(trk.t, e["t"])], marker,
                      ms=5, mfc=colour, mec="black", mew=0.5)


def plot_static_2d(trk, provider, zoom, color):
    fig, ax, ax_v, ax_a, ax_gg = _layout(trk, "trajectory")
    x, y = _map_axes(ax, trk, provider, zoom)
    met = trk.metrics[color]
    cmap, norm = _cmap(met["stops"]), Normalize(met["vmin"], met["vmax"])

    segs = _segments(x, y)
    vals = met["values"]
    ax.add_collection(LineCollection(segs, colors="black", lw=5, alpha=0.55, zorder=1))
    lc = LineCollection(segs, cmap=cmap, norm=norm, lw=3.5, zorder=2)
    lc.set_array((vals[:-1] + vals[1:]) / 2)
    ax.add_collection(lc)
    ax.plot(x[0], y[0], "o", ms=10, mfc="lime", mec="black", zorder=7, label="start")
    ax.plot(x[-1], y[-1], "s", ms=10, mfc="none", mec="red", mew=2.5, zorder=7,
            label="end")
    _mark_events(ax, ax_a, trk, x, y)
    ax.legend(loc="upper right", fontsize=8).set_zorder(10)
    _colorbar(fig, lc, ax, met)

    ax_gg.scatter(trk.alat_g, trk.along_g, c=met["values"], cmap=cmap, norm=norm,
                  s=3, alpha=0.7)
    return fig


def plot_animated_2d(trk, provider, zoom, color, speed, trail):
    fig, ax, ax_v, ax_a, ax_gg = _layout(trk, f"animated ({speed:g}x)")
    x, y = _map_axes(ax, trk, provider, zoom)
    t = trk.t
    met = trk.metrics[color]
    cmap, norm = _cmap(met["stops"]), Normalize(met["vmin"], met["vmax"])
    segs = _segments(x, y)
    seg_vals = (met["values"][:-1] + met["values"][1:]) / 2

    ax.plot(x, y, color="white", lw=1, alpha=0.5, zorder=1)  # ghost of full path
    ax.plot(x[0], y[0], "o", ms=8, mfc="lime", mec="black", zorder=4)
    lc = LineCollection([], cmap=cmap, norm=norm, lw=3, zorder=2)
    lc.set_array(np.array([]))
    ax.add_collection(lc)
    _colorbar(fig, lc, ax, met)
    head, = ax.plot([], [], "o", ms=10, mfc="red", mec="white", mew=1.5, zorder=5)
    info = ax.text(0.02, 0.98, "", transform=ax.transAxes, va="top",
                   family="monospace", color="white", fontsize=9,
                   bbox=dict(boxstyle="round", fc="black", alpha=0.6))
    cur_v = ax_v.axvline(0, color="red", lw=1)
    cur_a = ax_a.axvline(0, color="red", lw=1)
    gg_trail, = ax_gg.plot([], [], "-", color="tab:blue", lw=1.2, alpha=0.7)
    gg_dot, = ax_gg.plot([], [], "o", ms=8, mfc="red", mec="white")

    fps = 30
    frame_dt = speed / fps
    frame_times = np.arange(t[0], t[-1] + frame_dt, frame_dt)
    idx = np.clip(np.searchsorted(t, frame_times, side="right") - 1, 0, len(t) - 1)
    gg_n = int(3 * motion.OUT_HZ)  # 3 s trail in the g-g diagram

    def update(frame):
        i = idx[frame]
        s = 0 if trail <= 0 else max(0, np.searchsorted(t, t[i] - trail))
        lc.set_segments(segs[s:i])
        lc.set_array(seg_vals[s:i])
        head.set_data([x[i]], [y[i]])
        cur_v.set_xdata([t[i]])
        cur_a.set_xdata([t[i]])
        j = max(0, i - gg_n)
        gg_trail.set_data(trk.alat_g[j:i + 1], trk.along_g[j:i + 1])
        gg_dot.set_data([trk.alat_g[i]], [trk.along_g[i]])
        info.set_text(f"t     {t[i]:6.1f} s\n"
                      f"speed {trk.speed[i] * 3.6:6.1f} km/h\n"
                      f"long  {trk.along_g[i]:+6.2f} g\n"
                      f"lat   {trk.alat_g[i]:+6.2f} g\n"
                      f"dist  {trk.dist[i]:6.0f} m")
        return lc, head, info, cur_v, cur_a, gg_trail, gg_dot

    anim = FuncAnimation(fig, update, frames=len(frame_times),
                         interval=1000 / fps, blit=True, repeat=True)
    # Blitting caches the background per view; a full redraw (e.g. new tiles
    # arriving) must invalidate it or the old map would keep being restored.
    fig.canvas.mpl_connect("draw_event", lambda _e: anim._blit_cache.clear())
    return fig, anim, fps


# ---------------------------------------------------------------------------
# 3D (deck.gl page)
# ---------------------------------------------------------------------------

HTML_3D = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__ 3D</title>
<script src="https://unpkg.com/deck.gl@9.1.14/dist.min.js"></script>
<style>
  html, body { margin: 0; height: 100%; background: #111; color: #eee;
               font: 13px/1.4 -apple-system, system-ui, sans-serif; overflow: hidden; }
  #map { position: absolute; inset: 0; }
  .panel { position: absolute; background: rgba(15,15,20,.84); border-radius: 8px;
           padding: 10px 12px; box-shadow: 0 2px 10px rgba(0,0,0,.4); }
  #hud { top: 12px; left: 12px; font-family: ui-monospace, Menlo, monospace;
         white-space: pre; }
  #hud b { font-family: -apple-system, system-ui, sans-serif; font-size: 14px; }
  #hud .note { font: 11px -apple-system, system-ui, sans-serif; color: #aaa;
               white-space: normal; max-width: 220px; display: block; margin-top: 4px; }
  #side { top: 12px; right: 12px; width: 190px; display: flex; flex-direction: column;
          gap: 8px; max-height: calc(100% - 250px); }
  #gg { width: 166px; height: 166px; display: block; }
  #events { overflow-y: auto; font-size: 12px; }
  #events div { padding: 3px 4px; border-radius: 4px; cursor: pointer; display: flex;
                gap: 6px; align-items: center; }
  #events div:hover { background: #333; }
  .dot { width: 9px; height: 9px; border-radius: 2px; flex: none; border: 1px solid #000; }
  #bottom { left: 12px; right: 12px; bottom: 22px; display: flex; flex-direction: column;
            gap: 8px; }
  #chart { width: 100%; height: 92px; display: block; cursor: crosshair; }
  #controls { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; }
  #legend { display: flex; align-items: center; gap: 8px; font-size: 11px; color: #ccc; }
  #ramp { width: 160px; height: 10px; border-radius: 3px; }
  button { background: #ffb000; color: #111; border: 0; border-radius: 5px;
           padding: 5px 14px; font-weight: 600; cursor: pointer; min-width: 70px; }
  select, input[type=number] { background: #222; color: #eee; border: 1px solid #444;
           border-radius: 4px; padding: 3px; }
  label { white-space: nowrap; }
  h4 { margin: 0 0 4px; font-size: 12px; color: #bbb; font-weight: 600; }
  #attr { position: absolute; right: 4px; bottom: 2px; font-size: 10px; color: #bbb; }
  @media (max-width: 700px) { #side { width: 150px; } #gg { width: 126px; height: 126px; }
                              #evbox { display: none; } }
</style>
</head>
<body>
<div id="map"></div>
<div id="hud" class="panel"></div>
<div id="side" class="panel">
  <div><h4>g-g diagram</h4><canvas id="gg"></canvas></div>
  <div id="evbox"><h4>events</h4><div id="events"></div></div>
</div>
<div id="bottom" class="panel">
  <canvas id="chart" title="speed (line) and longitudinal acceleration (bars) - click to jump"></canvas>
  <div id="controls">
    <button id="play">Play</button>
    <input id="scrub" type="range" min="0" step="0.1" value="0" style="flex:1 1 160px">
    <label>colour <select id="color">
      <option value="accel" selected>braking / accel</option>
      <option value="lateral">cornering</option>
      <option value="gforce">total g-force</option>
      <option value="speed">speed</option>
      <option value="alt">altitude</option>
      <option value="plain">plain</option></select></label>
    <label>speed <select id="speed">
      <option>1</option><option>5</option><option selected>10</option>
      <option>20</option><option>50</option></select>x</label>
    <label>trail <select id="trail">
      <option value="0" selected>full</option><option value="30">30 s</option>
      <option value="60">60 s</option></select></label>
    <label>height <select id="mode">
      <option value="ground" selected>on ground</option>
      <option value="gps">GPS altitude</option></select></label>
    <label id="liftbox" hidden>lift <input id="lift" type="number" value="0" step="5" style="width:4em"> m</label>
    <label><input id="follow" type="checkbox"> follow</label>
    <div id="legend"><span id="lmin"></span><canvas id="ramp" width="160" height="10"></canvas><span id="lmax"></span><span id="lname"></span></div>
  </div>
</div>
<div id="attr">Imagery © Esri, Maxar, Earthstar Geographics · Terrain: AWS Terrain Tiles (Mapzen) · deck.gl</div>
<script>
const D = __DATA__;
const N = D.t.length, T_END = D.t[N - 1];
const $ = id => document.getElementById(id);
let time = 0, playing = false, last = null;
let viewState;
// Terrain and track are both shifted down by BASE metres so the scene sits near
// z=0 - deck.gl picks terrain tiles assuming the ground is around sea level.
const BASE = Math.round(D.p.reduce((a, p) => a + p[2], 0) / N);

const scrub = $('scrub');
scrub.max = T_END;

function idxAt(t) {               // last sample with D.t <= t
  let lo = 0, hi = N - 1;
  while (lo < hi) { const m = (lo + hi + 1) >> 1; if (D.t[m] <= t) lo = m; else hi = m - 1; }
  return lo;
}
function posAt(t, lift) {          // linear interpolation between samples
  const i = idxAt(t), j = Math.min(i + 1, N - 1);
  const f = j > i ? (t - D.t[i]) / (D.t[j] - D.t[i]) : 0;
  return [0, 1, 2].map(k => D.p[i][k] + (D.p[j][k] - D.p[i][k]) * f)
                  .map((v, k) => k === 2 ? v - BASE + lift : v);
}

// ---- colour ramps (same stops as the Python plots) ----
function ramp(stops, x) {
  x = Math.min(1, Math.max(0, x));
  for (let k = 1; k < stops.length; k++) {
    if (x <= stops[k][0]) {
      const [p0, c0] = stops[k - 1], [p1, c1] = stops[k], f = (x - p0) / (p1 - p0 || 1);
      return c0.map((c, i) => Math.round(c + (c1[i] - c) * f));
    }
  }
  return stops[stops.length - 1][1];
}
const colorCache = {};
function vertexColors(key) {
  if (key === 'plain') return null;
  if (!colorCache[key]) {
    const m = D.metrics[key];
    colorCache[key] = m.values.map(v => ramp(m.stops, (v - m.vmin) / (m.vmax - m.vmin)));
  }
  return colorCache[key];
}
function drawLegend() {
  const key = $('color').value, cv = $('ramp'), g = cv.getContext('2d');
  $('legend').style.display = key === 'plain' ? 'none' : 'flex';
  if (key === 'plain') return;
  const m = D.metrics[key];
  for (let x = 0; x < cv.width; x++) {
    g.fillStyle = `rgb(${ramp(m.stops, x / (cv.width - 1)).join(',')})`;
    g.fillRect(x, 0, 1, cv.height);
  }
  $('lmin').textContent = m.vmin.toFixed(m.digits);
  $('lmax').textContent = m.vmax.toFixed(m.digits);
  $('lname').textContent = m.label;
}

// ---- map layers ----
const IMAGERY = 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}';

// Elevation tiles only exist up to zoom 15, so the terrain mesh stops there
// (deeper zooms reuse z15 heights). Its built-in texture is just a low-res
// fallback; the sharp imagery is a separate tile layer draped on top below.
const terrain = new deck.TerrainLayer({
  id: 'terrain',
  minZoom: 0, maxZoom: 15,
  elevationDecoder: { rScaler: 256, gScaler: 1, bScaler: 1 / 256, offset: -32768 - BASE },
  elevationData: 'https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png',
  texture: IMAGERY,
  operation: 'terrain+draw',
});

// "ground": path draped on the terrain (GPS altitude is often tens of metres
// off). "gps": path drawn at the logged altitude, always on top of terrain.
const drape = [new deck._TerrainExtension()];

// Satellite imagery up to Esri's max zoom (19, ~0.3 m/px), draped on the
// terrain. On HiDPI screens request one level deeper so tiles stay crisp.
const imagery = new deck.TileLayer({
  id: 'imagery', data: IMAGERY,
  minZoom: 0, maxZoom: 19, tileSize: 256,
  zoomOffset: devicePixelRatio > 1 ? 1 : 0,
  maxRequests: 12,
  extensions: drape,
  renderSubLayers: props => {
    const { west, south, east, north } = props.tile.bbox;
    return new deck.BitmapLayer(props, {
      data: null, image: props.data, bounds: [west, south, east, north],
    });
  },
});

const EVENT_COLORS = { 'hard brake': [215, 25, 28], 'hard accel': [26, 150, 65],
                       'sharp turn': [253, 174, 97], 'stop': [255, 255, 255] };

function layers() {
  // layer ids include the height mode: extensions can't change in place
  const mode = $('mode').value, gps = mode === 'gps', key = $('color').value;
  const lift = gps ? (+$('lift').value || 0) : 0;
  const trail = +$('trail').value;
  const path = gps ? D.p.map(p => [p[0], p[1], p[2] - BASE + lift]) : D.p.map(p => [p[0], p[1]]);
  const h = posAt(time, lift), head = gps ? h : [h[0], h[1]];
  const style = gps ? { parameters: { depthTest: false } } : { extensions: drape };
  // draped layers render into a texture, so size lines in metres there
  const w = px => gps ? { widthUnits: 'pixels', getWidth: px }
                      : { widthUnits: 'meters', getWidth: px / 2, widthMinPixels: px };
  // draped billboards get clipped at terrain-tile edges; lay dots flat instead
  const dot = px => gps ? { radiusUnits: 'pixels', getRadius: px, billboard: true }
                        : { radiusUnits: 'meters', getRadius: px * 1.2, radiusMinPixels: px,
                            billboard: false };
  const colors = vertexColors(key);
  const evPos = e => { const i = idxAt(e.t);
                       return gps ? [D.p[i][0], D.p[i][1], D.p[i][2] - BASE + lift] : [e.lon, e.lat]; };
  const out = [
    terrain,
    imagery,
    new deck.PathLayer({
      id: 'ghost-' + mode, data: [{ path }], getPath: d => d.path,
      getColor: [255, 255, 255, 110], ...w(3), ...style,
    }),
    new deck.TripsLayer({           // dark casing so pale colours read on bright ground
      id: 'casing-' + mode, data: [{ path, ts: D.t }], getPath: d => d.path,
      getTimestamps: d => d.ts, getColor: [0, 0, 0, 170], ...w(9),
      capRounded: true, jointRounded: true,
      currentTime: time, trailLength: trail > 0 ? trail : T_END + 1, fadeTrail: trail > 0,
      ...style,
    }),
    new deck.TripsLayer({
      id: 'trip-' + mode + key, data: [{ path, ts: D.t, colors }], getPath: d => d.path,
      getTimestamps: d => d.ts, getColor: d => d.colors || [255, 176, 0],
      ...w(6), capRounded: true, jointRounded: true,
      currentTime: time, trailLength: trail > 0 ? trail : T_END + 1, fadeTrail: trail > 0,
      ...style,
    }),
    new deck.ScatterplotLayer({
      id: 'events-' + mode, data: D.events, pickable: true,
      getPosition: evPos, getFillColor: e => EVENT_COLORS[e.kind], getLineColor: [0, 0, 0],
      stroked: true, lineWidthMinPixels: 1, ...dot(5), ...style,
    }),
    new deck.ScatterplotLayer({
      id: 'points-' + mode, data: [
        { p: path[0], c: [60, 255, 60] }, { p: path[N - 1], c: [255, 255, 255] },
        { p: head, c: [255, 40, 40] }],
      getPosition: d => d.p, getFillColor: d => d.c, getLineColor: [0, 0, 0],
      stroked: true, lineWidthMinPixels: 1, ...dot(7), ...style,
    }),
  ];
  if (gps) out.splice(1, 0, new deck.LineLayer({   // drop line to show height
    id: 'drop', data: [{ a: head, b: [head[0], head[1], head[2] - 500] }],
    getSourcePosition: d => d.a, getTargetPosition: d => d.b,
    getColor: [255, 60, 60, 200], getWidth: 2,
  }));
  return out;
}

function fmtEvent(e) {
  const v = e.kind === 'stop' ? `${(e.t_end - e.t).toFixed(0)} s`
          : `${(e.peak / 9.80665).toFixed(2)} g`;
  return `${e.kind} · ${v} · ${e.t.toFixed(0)} s`;
}

// ---- HUD and side panels ----
function hud() {
  const i = idxAt(time);
  $('hud').innerHTML = `<b>${D.name}</b>\n` +
    `t      ${time.toFixed(1).padStart(7)} s\n` +
    `speed  ${(D.speed[i] * 3.6).toFixed(1).padStart(7)} km/h\n` +
    `long   ${(D.along[i] >= 0 ? '+' : '') + D.along[i].toFixed(2).padStart(6)} g\n` +
    `lat    ${(D.alat[i] >= 0 ? '+' : '') + D.alat[i].toFixed(2).padStart(6)} g\n` +
    `dist   ${D.dist[i].toFixed(0).padStart(7)} m\n` +
    `alt    ${D.p[i][2].toFixed(1).padStart(7)} m` +
    `<span class="note">${D.note}</span>`;
}

function sizeCanvas(cv) {         // match backing store to CSS size x DPR
  const r = cv.getBoundingClientRect(), d = devicePixelRatio || 1;
  if (cv.width !== Math.round(r.width * d) || cv.height !== Math.round(r.height * d)) {
    cv.width = Math.round(r.width * d); cv.height = Math.round(r.height * d);
  }
  const g = cv.getContext('2d'); g.setTransform(d, 0, 0, d, 0, 0);
  return [g, r.width, r.height];
}

const GG_LIM = D.gg_lim;
function drawGG() {
  const [g, W, H] = sizeCanvas($('gg')), c = W / 2, s = (W / 2 - 4) / GG_LIM;
  g.clearRect(0, 0, W, H);
  g.strokeStyle = '#555'; g.lineWidth = 1; g.fillStyle = '#888'; g.font = '9px sans-serif';
  for (let r = 0.1; r <= GG_LIM + 1e-9; r += 0.1) {
    g.beginPath(); g.arc(c, c, r * s, 0, 2 * Math.PI); g.stroke();
  }
  g.beginPath(); g.moveTo(0, c); g.lineTo(W, c); g.moveTo(c, 0); g.lineTo(c, H); g.stroke();
  g.fillText('accel', c + 3, 10); g.fillText('brake', c + 3, H - 3);
  g.fillText('L', 3, c - 3); g.fillText('R', W - 9, c - 3);
  // whole-drive cloud, then the last 3 s trail and the current point.
  // x: left turns plotted to the left (a_lat > 0 = left)
  const X = v => c - v * s, Y = v => c - v * s;
  g.fillStyle = 'rgba(120,170,255,0.18)';
  for (let k = 0; k < N; k += 2) g.fillRect(X(D.alat[k]) - 1, Y(D.along[k]) - 1, 2, 2);
  const i = idxAt(time), j = Math.max(0, i - 30);
  g.strokeStyle = '#ffb000'; g.lineWidth = 1.5; g.beginPath();
  for (let k = j; k <= i; k++) (k === j ? g.moveTo : g.lineTo).call(g, X(D.alat[k]), Y(D.along[k]));
  g.stroke();
  g.fillStyle = '#ff3030'; g.strokeStyle = '#fff'; g.beginPath();
  g.arc(X(D.alat[i]), Y(D.along[i]), 4.5, 0, 2 * Math.PI); g.fill(); g.stroke();
}

function drawChart() {
  const [g, W, H] = sizeCanvas($('chart'));
  g.clearRect(0, 0, W, H);
  const X = t => t / T_END * W;
  const aLim = Math.max(D.metrics.accel.vmax, 0.1), mid = H * 0.55, aScale = (H * 0.42) / aLim;
  // acceleration bars around the midline: green accelerating, red braking
  const bw = Math.max(1, W / N);
  for (let k = 0; k < N; k++) {
    const a = D.along[k], h = Math.min(Math.abs(a), aLim) * aScale;
    g.fillStyle = a >= 0 ? 'rgba(26,150,65,0.85)' : 'rgba(215,25,28,0.85)';
    g.fillRect(X(D.t[k]), a >= 0 ? mid - h : mid, bw, h);
  }
  g.strokeStyle = '#666'; g.beginPath(); g.moveTo(0, mid); g.lineTo(W, mid); g.stroke();
  // speed line on its own scale
  const vMax = Math.max(...D.speed) || 1;
  g.strokeStyle = '#7ab8ff'; g.lineWidth = 1.5; g.beginPath();
  for (let k = 0; k < N; k++) {
    const y = H - 4 - D.speed[k] / vMax * (H - 10);
    k ? g.lineTo(X(D.t[k]), y) : g.moveTo(X(D.t[k]), y);
  }
  g.stroke();
  // event ticks along the top
  for (const e of D.events) {
    g.fillStyle = `rgb(${EVENT_COLORS[e.kind].join(',')})`;
    g.fillRect(X(e.t) - 1, 0, 3, 6);
  }
  g.fillStyle = '#aaa'; g.font = '10px sans-serif';
  g.fillText(`speed (max ${(vMax * 3.6).toFixed(0)} km/h)`, 4, 12);
  g.fillText(`±${aLim.toFixed(2)} g`, 4, mid - aLim * aScale + 10);
  // time cursor
  g.strokeStyle = '#fff'; g.lineWidth = 1.5; g.beginPath();
  g.moveTo(X(time), 0); g.lineTo(X(time), H); g.stroke();
}

function buildEventList() {
  const box = $('events');
  if (!D.events.length) { $('evbox').style.display = 'none'; return; }
  box.innerHTML = '';
  for (const e of D.events) {
    const row = document.createElement('div');
    row.innerHTML = `<span class="dot" style="background:rgb(${EVENT_COLORS[e.kind].join(',')})"></span>${fmtEvent(e)}`;
    row.onclick = () => {
      time = Math.max(0, e.t - 2);
      viewState = { ...viewState, longitude: e.lon, latitude: e.lat,
                    zoom: Math.max(viewState.zoom, 17), transitionDuration: 800,
                    transitionInterpolator: new deck.FlyToInterpolator() };
      map.setProps({ initialViewState: viewState });
      render();
    };
    box.appendChild(row);
  }
}

// ---- view and render loop ----
function fitView() {
  const lons = D.p.map(p => p[0]), lats = D.p.map(p => p[1]);
  const fit = new deck.WebMercatorViewport({ width: innerWidth, height: innerHeight })
    .fitBounds([[Math.min(...lons), Math.min(...lats)], [Math.max(...lons), Math.max(...lats)]],
               { padding: Math.min(innerWidth, innerHeight) * 0.15 });
  return { longitude: fit.longitude, latitude: fit.latitude, zoom: fit.zoom - 0.7,
           pitch: 50, bearing: -15, maxPitch: 85 };
}
viewState = fitView();

const map = new deck.Deck({
  parent: $('map'),
  initialViewState: viewState,
  controller: true,
  onViewStateChange: ({ viewState: v }) => { viewState = v; return v; },
  getTooltip: ({ object }) => object && object.kind && { text: fmtEvent(object) },
  onLoad: () => render(),   // layers must not be set before the GPU device is ready
});

function render() {
  if ($('follow').checked) {
    const h = posAt(time, 0);
    viewState = { ...viewState, longitude: h[0], latitude: h[1], transitionDuration: 0 };
    map.setProps({ initialViewState: viewState });
  }
  map.setProps({ layers: layers() });
  scrub.value = time;
  hud(); drawGG(); drawChart();
}

function tick(ts) {
  if (!playing) return;
  if (last !== null) time += (ts - last) / 1000 * +$('speed').value;
  last = ts;
  if (time >= T_END) { time = T_END; playing = false; $('play').textContent = 'Replay'; }
  render();
  if (playing) requestAnimationFrame(tick);
}

$('play').onclick = () => {
  if (playing) { playing = false; $('play').textContent = 'Play'; return; }
  if (time >= T_END) time = 0;
  playing = true; last = null; $('play').textContent = 'Pause';
  requestAnimationFrame(tick);
};
scrub.oninput = () => { time = +scrub.value; render(); };
const chart = $('chart');
function chartSeek(ev) {
  const r = chart.getBoundingClientRect();
  time = Math.min(T_END, Math.max(0, (ev.clientX - r.left) / r.width * T_END)); render();
}
chart.onpointerdown = ev => { chart.setPointerCapture(ev.pointerId); chartSeek(ev); };
chart.onpointermove = ev => { if (ev.buttons) chartSeek(ev); };
['trail', 'lift'].forEach(id => $(id).oninput = render);
$('color').oninput = () => { drawLegend(); render(); };
$('mode').oninput = () => { $('liftbox').hidden = $('mode').value !== 'gps'; render(); };
addEventListener('resize', () => { drawGG(); drawChart(); });
time = T_END;   // start by showing the whole path
if (!D.has_lateral) $('color').querySelector('[value=lateral]').disabled = true;
buildEventList(); drawLegend(); hud(); drawGG(); drawChart();
</script>
</body>
</html>
"""


def write_3d(trk):
    r = lambda v, n: [round(float(x), n) for x in v]
    metrics = {k: {"label": m["label"], "values": r(m["values"], 3),
                   "vmin": round(float(m["vmin"]), 3), "vmax": round(float(m["vmax"]), 3),
                   "stops": [[p, list(c)] for p, c in m["stops"]], "digits": m["digits"]}
               for k, m in trk.metrics.items() if k != "time"}
    gg = np.hypot(trk.along_g, trk.alat_g)
    data = {
        "name": trk.name,
        "note": trk.fusion_note(),
        "has_lateral": trk.m.has_lateral,
        "t": r(trk.t, 2),
        "p": [[round(float(lo), 7), round(float(la), 7), round(float(a), 1)]
              for lo, la, a in zip(trk.lon, trk.lat, trk.alt)],
        "dist": r(trk.dist, 1),
        "speed": r(trk.speed, 2),
        "along": r(trk.along_g, 3),
        "alat": r(trk.alat_g, 3),
        "metrics": metrics,
        "gg_lim": max(0.3, math.ceil(np.percentile(gg, 99.5) * 10) / 10),
        "events": [{k: (round(v, 6) if isinstance(v, float) else v) for k, v in e.items()}
                   for e in trk.events],
    }
    OUTPUT_DIR.mkdir(exist_ok=True)
    out = OUTPUT_DIR / f"{trk.name}_3d.html"
    out.write_text(HTML_3D.replace("__TITLE__", trk.name)
                          .replace("__DATA__", json.dumps(data)))
    return out


# ---------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("log", nargs="?",
                    help="log number, file name in data/, or path (prompts if omitted)")
    ap.add_argument("--view", choices=["2d", "3d", "both"], default="both")
    ap.add_argument("--color", choices=["accel", "lateral", "gforce", "speed", "alt", "time"],
                    default="accel", help="2D path colour (default accel; the 3D page "
                                          "has a switch)")
    ap.add_argument("--map", choices=sorted(PROVIDERS), default="satellite",
                    help="2D basemap (default satellite)")
    ap.add_argument("--zoom", type=int, help="force 2D tile zoom level")
    ap.add_argument("--speed", type=float, default=10,
                    help="2D animation playback speed vs real time (default 10)")
    ap.add_argument("--trail", type=float, default=0,
                    help="2D animation: only show the last N seconds of path")
    ap.add_argument("--no-dr", action="store_true",
                    help="drop dead-reckoning fixes (fix quality 6)")
    ap.add_argument("--static", action="store_true", help="2D: static plot only")
    ap.add_argument("--animate", action="store_true", help="2D: animation only")
    ap.add_argument("--save", metavar="FILE",
                    help="2D: save animation to FILE (.gif/.mp4) and the static "
                         "plot as .png instead of opening windows")
    ap.add_argument("--no-browser", action="store_true",
                    help="3D: write the HTML but don't open it")
    args = ap.parse_args()

    trk = Track(choose_log(args.log), include_dr=not args.no_dr)
    if args.color == "lateral" and not trk.m.has_lateral:
        print("note: no cornering data for this log (IMU not fixed); colouring by accel")
        args.color = "accel"
    print(f"{trk.name}: {trk.summary()}")
    print(f"  {trk.fusion_note()}")
    print(f"  {len(trk.events)} events: " + ", ".join(
        f"{sum(e['kind'] == k for e in trk.events)} {k}" for k in EVENT_STYLE))

    if args.view in ("3d", "both"):
        out = write_3d(trk)
        print(f"3D view: {out}")
        if not args.no_browser:
            webbrowser.open(out.as_uri())

    if args.view in ("2d", "both"):
        static_fig = anim = None
        if not args.animate:
            static_fig = plot_static_2d(trk, args.map, args.zoom, args.color)
        if not args.static:
            _, anim, fps = plot_animated_2d(trk, args.map, args.zoom, args.color,
                                            args.speed, args.trail)
        if args.save:
            out = Path(args.save)
            out.parent.mkdir(parents=True, exist_ok=True)
            if static_fig is not None:
                static_fig.savefig(out.with_suffix(".png"), dpi=130)
                print(f"saved {out.with_suffix('.png')}")
            if anim is not None:
                print(f"rendering {out} ...")
                anim.save(out, fps=fps, dpi=90)
                print(f"saved {out}")
        else:
            plt.show()


if __name__ == "__main__":
    main()
