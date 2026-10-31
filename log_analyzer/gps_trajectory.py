#!/usr/bin/env python3
"""Plot the GPS trajectory from a SpaceNav log, as a static overview and as
an animation over time.

Usage:
    python gps_trajectory.py                 # pick a log interactively
    python gps_trajectory.py 39              # LOG00039.TXT from data/
    python gps_trajectory.py path/to/LOG.TXT
    python gps_trajectory.py 39 --speed 20   # play back at 20x real time
    python gps_trajectory.py 39 --save trajectory.gif
"""

import argparse
import math
import sys

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.animation import FuncAnimation
from matplotlib.collections import LineCollection

from log_parser import choose_log, read_gps, to_local_xy


def load(path, include_dr):
    samples = read_gps(path, include_dead_reckoning=include_dr)
    if len(samples) < 2:
        sys.exit(f"{path.name}: not enough GPS fixes to plot ({len(samples)})")
    x, y = (np.array(v) for v in to_local_xy(samples))
    t = np.array([(s.t_us - samples[0].t_us) / 1e6 for s in samples])
    alt = np.array([s.alt for s in samples])
    dr = np.array([s.fix == 6 for s in samples])
    return samples, t, x, y, alt, dr


def summary(t, x, y, alt):
    dist = float(np.sum(np.hypot(np.diff(x), np.diff(y))))
    return (f"{len(t)} fixes  |  {t[-1]:.0f} s  |  {dist:.0f} m travelled  |  "
            f"alt {alt.min():.0f}-{alt.max():.0f} m")


def plot_static(name, t, x, y, alt, dr):
    fig, (ax, ax_alt) = plt.subplots(
        1, 2, figsize=(13, 6), gridspec_kw={"width_ratios": [3, 2]})
    fig.suptitle(f"{name} - trajectory\n{summary(t, x, y, alt)}")

    # Path coloured by elapsed time
    pts = np.column_stack([x, y]).reshape(-1, 1, 2)
    segs = np.concatenate([pts[:-1], pts[1:]], axis=1)
    lc = LineCollection(segs, cmap="viridis", linewidth=2)
    lc.set_array(t[:-1])
    ax.add_collection(lc)
    fig.colorbar(lc, ax=ax, label="time [s]")
    if dr.any():
        ax.scatter(x[dr], y[dr], s=12, c="orange", zorder=3,
                   label="dead reckoning")
    ax.plot(x[0], y[0], "go", ms=10, label="start", zorder=4)
    ax.plot(x[-1], y[-1], "rs", ms=10, label="end", zorder=4)
    ax.autoscale()
    ax.set_aspect("equal", adjustable="datalim")
    ax.set_xlabel("east [m]")
    ax.set_ylabel("north [m]")
    ax.grid(True, alpha=0.3)
    ax.legend(loc="best")

    ax_alt.plot(t, alt, color="tab:blue")
    ax_alt.set_xlabel("time [s]")
    ax_alt.set_ylabel("altitude [m]")
    ax_alt.set_title("altitude")
    ax_alt.grid(True, alpha=0.3)

    fig.tight_layout()
    return fig


def plot_animated(name, t, x, y, alt, speed, trail):
    fig, (ax, ax_alt) = plt.subplots(
        1, 2, figsize=(13, 6), gridspec_kw={"width_ratios": [3, 2]})
    fig.suptitle(f"{name} - animated ({speed:g}x)")

    # Fix the axes to the full extent so the view doesn't jump around
    pad = max(np.ptp(x), np.ptp(y), 10) * 0.05
    ax.set_xlim(x.min() - pad, x.max() + pad)
    ax.set_ylim(y.min() - pad, y.max() + pad)
    ax.set_aspect("equal", adjustable="box")
    ax.set_xlabel("east [m]")
    ax.set_ylabel("north [m]")
    ax.grid(True, alpha=0.3)
    ax.plot(x, y, color="lightgray", lw=1, zorder=1)  # full path as a ghost
    ax.plot(x[0], y[0], "go", ms=8, zorder=4)
    path_line, = ax.plot([], [], color="tab:blue", lw=2, zorder=2)
    head, = ax.plot([], [], "o", color="tab:red", ms=9, zorder=5)
    info = ax.text(0.02, 0.98, "", transform=ax.transAxes, va="top",
                   family="monospace",
                   bbox=dict(boxstyle="round", fc="white", alpha=0.8))

    ax_alt.plot(t, alt, color="lightgray")
    alt_line, = ax_alt.plot([], [], color="tab:blue")
    alt_head, = ax_alt.plot([], [], "o", color="tab:red")
    ax_alt.set_xlim(t[0], t[-1])
    ax_alt.set_ylim(alt.min() - 5, alt.max() + 5)
    ax_alt.set_xlabel("time [s]")
    ax_alt.set_ylabel("altitude [m]")
    ax_alt.grid(True, alpha=0.3)

    # Resample onto a uniform clock so playback speed is true to real time
    fps = 30
    frame_dt = speed / fps                     # log seconds per frame
    frame_times = np.arange(t[0], t[-1] + frame_dt, frame_dt)
    idx = np.clip(np.searchsorted(t, frame_times, side="right") - 1,
                  0, len(t) - 1)

    def update(frame):
        i = idx[frame]
        start = 0 if trail <= 0 else max(0, np.searchsorted(t, t[i] - trail))
        path_line.set_data(x[start:i + 1], y[start:i + 1])
        head.set_data([x[i]], [y[i]])
        alt_line.set_data(t[:i + 1], alt[:i + 1])
        alt_head.set_data([t[i]], [alt[i]])
        dist = np.sum(np.hypot(np.diff(x[:i + 1]), np.diff(y[:i + 1])))
        spd = 0.0
        if i > 0 and t[i] > t[i - 1]:
            spd = math.hypot(x[i] - x[i - 1], y[i] - y[i - 1]) / (t[i] - t[i - 1])
        info.set_text(f"t    {frame_times[frame]:7.1f} s\n"
                      f"dist {dist:7.0f} m\n"
                      f"spd  {spd:7.1f} m/s\n"
                      f"alt  {alt[i]:7.1f} m")
        return path_line, head, alt_line, alt_head, info

    fig.tight_layout()
    anim = FuncAnimation(fig, update, frames=len(frame_times),
                         interval=1000 / fps, blit=True, repeat=True)
    return fig, anim, fps


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("log", nargs="?",
                    help="log number, file name in data/, or path (prompts if omitted)")
    ap.add_argument("--speed", type=float, default=10,
                    help="animation playback speed vs real time (default 10)")
    ap.add_argument("--trail", type=float, default=0,
                    help="only show the last N seconds of path in the animation "
                         "(default: whole path)")
    ap.add_argument("--no-dr", action="store_true",
                    help="drop dead-reckoning fixes (fix quality 6)")
    ap.add_argument("--static", action="store_true",
                    help="only show the static plot")
    ap.add_argument("--animate", action="store_true",
                    help="only show the animation")
    ap.add_argument("--save", metavar="FILE",
                    help="save the animation to FILE (.gif or .mp4; mp4 needs ffmpeg) "
                         "and the static plot to FILE's name with .png")
    args = ap.parse_args()

    path = choose_log(args.log)
    samples, t, x, y, alt, dr = load(path, include_dr=not args.no_dr)
    print(f"{path.name}: {summary(t, x, y, alt)}")
    print(f"start: {samples[0].lat:.6f}, {samples[0].lon:.6f}")

    show_static = not args.animate
    show_anim = not args.static

    static_fig = plot_static(path.name, t, x, y, alt, dr) if show_static else None
    anim = None
    if show_anim:
        _, anim, fps = plot_animated(path.name, t, x, y, alt, args.speed, args.trail)

    if args.save:
        from pathlib import Path
        out = Path(args.save)
        if static_fig is not None:
            static_fig.savefig(out.with_suffix(".png"), dpi=150)
            print(f"saved {out.with_suffix('.png')}")
        if anim is not None:
            print(f"rendering {out} ...")
            anim.save(out, fps=fps, dpi=100)
            print(f"saved {out}")
    else:
        plt.show()


if __name__ == "__main__":
    main()
