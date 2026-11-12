#!/usr/bin/env python3
"""Pure, Glass and Ping in six colour palettes. Writes palette-*.svg and palettes.svg."""
from pathlib import Path
from make_beacons import rocket, waves, svg, text   # (re-running make_beacons is harmless)

OUT = Path(__file__).parent
# name: (background top, background bottom, signal colour)
PALETTES = {
    "Midnight": ("#232B52", "#05070F", "#FF9F0A"),
    "Indigo":   ("#7B6BFF", "#24178A", "#C9C1FF"),
    "Teal":     ("#17C3B2", "#074E49", "#B5F5E6"),
    "Sunset":   ("#FF7A45", "#A3195B", "#FFE27A"),
    "Graphite": ("#48484C", "#0C0C0E", "#32D74B"),
    "Rocket Red": ("#FF4D3D", "#7A0F12", "#FFD0C9"),
}

def background(top, bottom):
    return (f'<defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{top}"/>'
            f'<stop offset="1" stop-color="{bottom}"/></linearGradient></defs><rect width="1024" height="1024" rx="229" fill="url(#g)"/>')

def pure(top, bottom, sig):
    return background(top, bottom) + rocket("#FFFFFF", 0.92, 470, 560, 45) + waves(683, 349, (105, 175), sig, 36, -100, 10, (1, 0.6))

def glass(top, bottom, sig):
    return (background(top, bottom)
            + '<defs><radialGradient id="hl" cx="0.3" cy="0.05" r="0.75"><stop offset="0" stop-color="#FFFFFF" stop-opacity="0.35"/>'
              '<stop offset="1" stop-color="#FFFFFF" stop-opacity="0"/></radialGradient>'
              f'<linearGradient id="gl" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#FFFFFF"/><stop offset="1" stop-color="{sig}"/></linearGradient></defs>'
              '<rect width="1024" height="1024" rx="229" fill="url(#hl)"/>'
            + rocket("url(#gl)", 0.92, 470, 560, 45) + waves(683, 349, (105, 175), "#FFFFFF", 40, -100, 10, (0.85, 0.45)))

def ping(top, bottom, sig):
    return (background(top, bottom)
            + "".join(f'<circle cx="512" cy="512" r="{r}" fill="none" stroke="{sig}" stroke-width="22" opacity="{o}"/>'
                      for r, o in ((190, 0.65), (300, 0.35), (410, 0.16)))
            + rocket("#FFFFFF", 0.62, 512, 520, 45))

STYLES = {"Pure": pure, "Glass": glass, "Ping": ping}

def place(body, key, x, y, size):
    body = body.replace('id="', f'id="{key}').replace("url(#", f"url(#{key}")
    return f'<g transform="translate({x} {y}) scale({size / 1024})">{body}</g>'

parts = ['<rect width="2000" height="2000" fill="#F5F5F7"/>']
for c, pal in enumerate(PALETTES):
    parts.append(text(250 + c * 290, 90, pal, 34, 700))
for r, (style, make) in enumerate(STYLES.items()):
    y = 130 + r * 620
    parts.append(text(40, y + 150, style, 40, 700))
    for c, (pal, colours) in enumerate(PALETTES.items()):
        body = make(*colours)
        (OUT / f"palette-{style.lower()}-{pal.lower().replace(' ', '-')}.svg").write_text(svg(body))
        x = 250 + c * 290
        parts.append(place(body, f"{style}{c}a", x, y, 260))
        for s, dx in ((60, 0), (29, 80)):                     # small sizes under each
            parts.append(place(body, f"{style}{c}{s}", x + dx, y + 290 + (60 - s) // 2, s))
(OUT / "palettes.svg").write_text(svg("".join(parts), 2000, 2000, "0 0 2000 2000"))
print("palettes ok")
