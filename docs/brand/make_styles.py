#!/usr/bin/env python3
"""Eight different icon styles for SpaceNav (not Beacon-based), on the 1024
app-icon grid. Writes style-*.svg and styles.svg (gallery)."""
import math
from pathlib import Path

OUT = Path(__file__).parent
FONT = "-apple-system, SF Pro Display, Helvetica Neue, sans-serif"

def bg(top, bottom):
    return (f'<defs><linearGradient id="b" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{top}"/>'
            f'<stop offset="1" stop-color="{bottom}"/></linearGradient></defs><rect width="1024" height="1024" rx="229" fill="url(#b)"/>')

def star4(cx, cy, r, w, fill):
    """A four-point star (navigation sparkle)."""
    p = [(cx, cy - r), (cx + w, cy - w), (cx + r, cy), (cx + w, cy + w), (cx, cy + r), (cx - w, cy + w), (cx - r, cy), (cx - w, cy - w)]
    return f'<path d="M{" L".join(f"{x:.0f} {y:.0f}" for x, y in p)} Z" fill="{fill}"/>'

def rocket(fill, s, cx, cy, a):
    return (f'<g transform="translate({cx} {cy}) rotate({a}) scale({s}) translate(-512 -512)">'
            f'<path d="M512 230 C 568 292, 590 384, 590 476 L 590 700 L 434 700 L 434 476 C 434 384, 456 292, 512 230 Z '
            f'M434 590 L 360 708 L 360 760 L 434 716 Z M590 590 L 664 708 L 664 760 L 590 716 Z" fill="{fill}"/></g>')

STYLES = {
    "orbit": ("Orbit", "A world and a satellite on its orbit: space, path, position. Calm, iconic.",
        bg("#5B5BF7", "#1B1464") + '<circle cx="512" cy="512" r="190" fill="#FFFFFF"/>'
        '<ellipse cx="512" cy="512" rx="360" ry="120" fill="none" stroke="#FFFFFF" stroke-width="34" opacity="0.55" transform="rotate(-24 512 512)"/>'
        '<path d="M178 600 A360 120 0 0 0 846 424" fill="none" stroke="#FFFFFF" stroke-width="34" transform="rotate(-24 512 512)"/>'
        '<circle cx="826" cy="318" r="44" fill="#FFD60A"/>'),
    "north-star": ("North Star", "A navigation star whose north point is a rocket's nose: finding your way to it.",
        bg("#0B1026", "#1C2B6B") + star4(512, 512, 330, 64, "#FFFFFF") + star4(512, 512, 330, 64, "url(#ns)")
        + '<defs><linearGradient id="ns" x1="0.5" y1="0" x2="0.5" y2="1"><stop offset="0" stop-color="#FF9F0A"/><stop offset="0.5" stop-color="#FF9F0A" stop-opacity="0"/></linearGradient></defs>'
        + star4(812, 230, 70, 16, "#FFFFFF")),
    "horizon": ("Horizon", "Flat landscape: the flight arcs over the horizon at dusk. Warm, friendly, story-like.",
        bg("#FF8A3D", "#5B2A86") + '<circle cx="512" cy="760" r="150" fill="#FFD60A" opacity="0.9"/>'
        '<defs><clipPath id="sq"><rect width="1024" height="1024" rx="229"/></clipPath></defs>'
        '<rect x="0" y="760" width="1024" height="264" fill="#2A1450" clip-path="url(#sq)"/>'
        '<path d="M190 760 C 300 300, 720 300, 834 760" fill="none" stroke="#FFFFFF" stroke-width="40" stroke-linecap="round" stroke-dasharray="2 70"/>'
        '<circle cx="512" cy="418" r="40" fill="#FFFFFF"/>'),
    "monogram": ("Monogram", "An S drawn as a trajectory with the rocket at its tip: the brand letter.",
        bg("#111827", "#000000") + '<path d="M690 300 C 640 230, 400 220, 380 350 C 360 470, 650 520, 640 650 C 630 790, 380 800, 320 720" '
        'fill="none" stroke="#FFFFFF" stroke-width="88" stroke-linecap="round"/>' + '<circle cx="690" cy="300" r="62" fill="#FF9F0A"/>'),
    "pin": ("Pin", "A map pin with a rocket in it: where the rocket landed. Recovery first.",
        bg("#34C759", "#0E6B2C") + '<path d="M512 860 C 512 860, 270 590, 270 420 C 270 285, 378 180, 512 180 C 646 180, 754 285, 754 420 C 754 590, 512 860, 512 860 Z" fill="#FFFFFF"/>'
        + rocket("#0E6B2C", 0.42, 512, 420, 45)),
    "scope": ("Scope", "A tracking reticle locked on a rocket: the ground station and tracker.",
        bg("#1F2937", "#030712") + '<circle cx="512" cy="512" r="300" fill="none" stroke="#30D158" stroke-width="30"/>'
        + "".join(f'<path d="M{x1} {y1} L{x2} {y2}" stroke="#30D158" stroke-width="30" stroke-linecap="round"/>'
                  for x1, y1, x2, y2 in ((512, 150, 512, 300), (512, 724, 512, 874), (150, 512, 300, 512), (724, 512, 874, 512)))
        + rocket("#FFFFFF", 0.5, 512, 512, 45)),
    "dish": ("Dish", "A ground-station dish listening to the sky: what the system physically is.",
        bg("#0A84FF", "#0A2A6E") + '<g transform="rotate(-35 470 600)"><path d="M250 560 A260 160 0 0 0 690 560 Z" fill="#FFFFFF"/>'
        '<path d="M470 560 L 470 330" stroke="#FFFFFF" stroke-width="28" stroke-linecap="round"/><circle cx="470" cy="320" r="34" fill="#FFFFFF"/></g>'
        '<path d="M430 640 L 360 840 H 640 L 560 640" fill="#FFFFFF" opacity="0.9"/>'
        + star4(790, 250, 70, 16, "#FFD60A")),
    "constellation": ("Constellation", "Three stars joined into an N: navigation by the stars, abstract and elegant.",
        bg("#0B1026", "#000000") + '<path d="M300 760 L 300 280 L 724 760 L 724 280" fill="none" stroke="#FFFFFF" stroke-width="18" opacity="0.5" stroke-linejoin="round"/>'
        + "".join(star4(x, y, r, r // 4, "#FFFFFF") for x, y, r in ((300, 760, 70), (300, 280, 90), (724, 760, 90), (724, 280, 110)))),
}

def svg(body, w=1024, h=1024, vb="0 0 1024 1024"):
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="{vb}">{body}</svg>\n'

def place(name, x, y, size):
    body = STYLES[name][2].replace('id="', f'id="{name}{size}{x}{y}').replace("url(#", f"url(#{name}{size}{x}{y}")
    return f'<g transform="translate({x} {y}) scale({size / 1024})">{body}</g>'

def text(x, y, s, size, weight=600, fill="#1D1D1F"):
    return f'<text x="{x}" y="{y}" font-family="{FONT}" font-size="{size}" font-weight="{weight}" fill="{fill}">{s}</text>'

for name, (_, _, body) in STYLES.items():
    (OUT / f"style-{name}.svg").write_text(svg(body))

parts = ['<rect width="2000" height="2000" fill="#F5F5F7"/>']
for i, name in enumerate(STYLES):
    title, idea, _ = STYLES[name]
    x, y = 50 + (i % 4) * 490, 50 + (i // 4) * 980
    parts.append(text(x, y + 44, f"{i + 1} · {title}", 40, 700))
    parts.append(place(name, x, y + 80, 430))
    for s, dx in ((120, 0), (60, 140), (29, 220)):
        parts.append(place(name, x + dx, y + 540 + (120 - s) // 2, s))
    words, line, lines = idea.split(), "", []
    for w in words:
        if len(line + " " + w) > 32:
            lines.append(line); line = w
        else:
            line = (line + " " + w).strip()
    lines.append(line)
    for k, l in enumerate(lines):
        parts.append(text(x, y + 710 + k * 32, l, 25, 400, "#6E6E73"))
(OUT / "styles.svg").write_text(svg("".join(parts), 2000, 2000, "0 0 2000 2000"))
print("ok")
