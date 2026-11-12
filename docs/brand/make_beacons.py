#!/usr/bin/env python3
"""Beacon family: six minimal variants of the rocket-as-transmitter idea,
on the 1024 app-icon grid. Writes beacon-*.svg and beacons.svg (gallery)."""
from pathlib import Path

OUT = Path(__file__).parent
FONT = "-apple-system, SF Pro Display, Helvetica Neue, sans-serif"

def rocket(fill, s=1.0, cx=512, cy=512, angle=0, window=None):
    """A clean rocket silhouette: one body, two fins; nose up at (cx, cy-282*s)."""
    w = f'<circle cx="512" cy="440" r="38" fill="{window}"/>' if window else ""
    return (f'<g transform="translate({cx} {cy}) rotate({angle}) scale({s}) translate(-512 -512)">'
            f'<path d="M512 230 C 568 292, 590 384, 590 476 L 590 700 L 434 700 L 434 476 C 434 384, 456 292, 512 230 Z '
            f'M434 590 L 360 708 L 360 760 L 434 716 Z M590 590 L 664 708 L 664 760 L 590 716 Z" fill="{fill}"/>{w}</g>')

def waves(cx, cy, radii, stroke, width=34, a0=-90, a1=0, opac=(0.95, 0.55, 0.3)):
    """Arcs centred on (cx, cy) from angle a0 to a1 (degrees, 0 = right, -90 = up)."""
    import math
    out = ""
    for r, o in zip(radii, opac):
        x0, y0 = cx + r * math.cos(math.radians(a0)), cy + r * math.sin(math.radians(a0))
        x1, y1 = cx + r * math.cos(math.radians(a1)), cy + r * math.sin(math.radians(a1))
        large = 1 if abs(a1 - a0) > 180 else 0
        out += (f'<path d="M{x0:.1f} {y0:.1f} A{r} {r} 0 {large} 1 {x1:.1f} {y1:.1f}" fill="none" '
                f'stroke="{stroke}" stroke-width="{width}" stroke-linecap="round" opacity="{o}"/>')
    return out

def bg(id_, top, bottom, rx=229):
    return (f'<defs><linearGradient id="{id_}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{top}"/>'
            f'<stop offset="1" stop-color="{bottom}"/></linearGradient></defs>'
            f'<rect width="1024" height="1024" rx="{rx}" fill="url(#{id_})"/>')

ICONS = {
    # 1. B, stripped to essentials: no window or flame, waves aligned with the nose.
    "b1-pure": ("Pure", "B reduced to two shapes: the rocket and its signal. Nothing to decode.",
        lambda: bg("g", "#2350E6", "#0B1A5C") + rocket("#FFFFFF", 0.92, 470, 560, 45)
                + waves(683, 349, (105, 175), "#FFFFFF", 36, -100, 10)),
    # 2. Upright and symmetric, broadcasting both ways: reads like a radio mast.
    "b2-broadcast": ("Broadcast", "Upright and symmetric: the rocket is a radio mast. Calm and very legible.",
        lambda: bg("g", "#1E3A8A", "#0A0F2C") + rocket("#FFFFFF", 0.82, 512, 600, 0)
                + waves(512, 368, (110, 180), "#7DD3FC", 34, -150, -30)),
    # 3. Rocket in a radar ping: tracked and found.
    "b3-ping": ("Ping", "The rocket inside a radar ping: tracked, located, found. The rings carry the signal idea.",
        lambda: bg("g", "#0F766E", "#042F2E")
                + "".join(f'<circle cx="512" cy="512" r="{r}" fill="none" stroke="#5EEAD4" stroke-width="22" opacity="{o}"/>'
                          for r, o in ((190, 0.6), (300, 0.32), (410, 0.15)))
                + rocket("#FFFFFF", 0.62, 512, 520, 45)),
    # 4. Light icon, orange rocket on white, signal in blue: the iOS 26 light look.
    "b4-daylight": ("Daylight", "A light icon like Apple's own: orange rocket, blue signal on white. Pops on any wallpaper.",
        lambda: bg("g", "#FFFFFF", "#EEF1F7") + rocket("#FF7A00", 0.92, 470, 560, 45)
                + waves(683, 349, (105, 175), "#0A84FF", 36, -100, 10, (1, 0.6))),
    # 5. The signal as a big fan; the rocket cut out of it (negative space).
    "b5-fan": ("Fan", "The signal is the shape: a bold broadcast fan with the rocket cut out of it.",
        lambda: bg("g", "#0B1026", "#05070F")
                + waves(300, 724, (240, 380, 520), "#FF9F0A", 92, -90, 0, (1, 0.7, 0.4))
                + rocket("#0B1026", 0.55, 300, 724, 45)
                + rocket("#FFFFFF", 0.42, 300, 724, 45)),
    # 6. B1 with a Liquid Glass feel: soft top light, translucent waves, glyph gradient.
    "b6-glass": ("Glass", "B1 as a layered iOS 26 icon: glossy light from above, glass-like waves, a glyph with depth.",
        lambda: bg("g", "#3B6CFF", "#0B1A5C")
                + '<defs><radialGradient id="hl" cx="0.3" cy="0.05" r="0.75"><stop offset="0" stop-color="#FFFFFF" stop-opacity="0.35"/>'
                  '<stop offset="1" stop-color="#FFFFFF" stop-opacity="0"/></radialGradient>'
                  '<linearGradient id="gl" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#FFFFFF"/>'
                  '<stop offset="1" stop-color="#C7D6FF"/></linearGradient></defs>'
                  '<rect width="1024" height="1024" rx="229" fill="url(#hl)"/>'
                + rocket("url(#gl)", 0.92, 470, 560, 45)
                + waves(683, 349, (105, 175), "#FFFFFF", 40, -100, 10, (0.85, 0.45))),
}

def svg(body, w=1024, h=1024, vb="0 0 1024 1024"):
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="{vb}">{body}</svg>\n'

def place(name, x, y, size):
    body = ICONS[name][2]().replace('id="', f'id="{name}{size}{x}{y}').replace("url(#", f"url(#{name}{size}{x}{y}")
    return f'<g transform="translate({x} {y}) scale({size / 1024})">{body}</g>'

def text(x, y, s, size, weight=600, fill="#1D1D1F"):
    return f'<text x="{x}" y="{y}" font-family="{FONT}" font-size="{size}" font-weight="{weight}" fill="{fill}">{s}</text>'

for name, (_, _, make) in ICONS.items():
    (OUT / f"beacon-{name}.svg").write_text(svg(make()))

parts = ['<rect width="2000" height="2000" fill="#F5F5F7"/>']
for i, name in enumerate(ICONS):
    title, idea, _ = ICONS[name]
    x, y = 70 + (i % 3) * 650, 60 + (i // 3) * 960
    parts.append(text(x, y + 50, f"{i + 1} · {title}", 46, 700))
    parts.append(place(name, x, y + 90, 520))
    for s, dx in ((120, 0), (60, 150), (29, 240)):
        parts.append(place(name, x + dx, y + 650 + (120 - s) // 2, s))
    words, line, lines = idea.split(), "", []
    for w in words:
        if len(line + " " + w) > 40:
            lines.append(line); line = w
        else:
            line = (line + " " + w).strip()
    lines.append(line)
    for k, l in enumerate(lines):
        parts.append(text(x, y + 820 + k * 34, l, 26, 400, "#6E6E73"))
(OUT / "beacons.svg").write_text(svg("".join(parts), 2000, 2000, "0 0 2000 2000"))
print("ok")
