#!/usr/bin/env python3
"""Writes the SpaceNav logo drafts (SVG). Each glyph is drawn on a 1024 grid,
the iOS app icon canvas; the squircle is approximated with a 22.4 % corner."""
from pathlib import Path

OUT = Path(__file__).parent

def squircle(fill):
    return f'<rect width="1024" height="1024" rx="229" fill="{fill}"/>'

# ---------------------------------------------------------------- glyphs

def glyph_apogee(ascent_from, ascent_to, ink, gid):
    """A: the flight itself. Solid ascent (flame-warm at launch), apogee as a
    beacon with two telemetry waves, dashed descent (still to be found)."""
    return f'''
  <linearGradient id="{gid}" x1="250" y1="800" x2="600" y2="300" gradientUnits="userSpaceOnUse">
    <stop offset="0" stop-color="{ascent_from}"/><stop offset="1" stop-color="{ascent_to}"/>
  </linearGradient>
  <path d="M250 800 C 320 500, 470 300, 600 300" fill="none" stroke="url(#{gid})" stroke-width="58" stroke-linecap="round"/>
  <path d="M600 300 C 700 300, 765 420, 795 590" fill="none" stroke="{ink}" stroke-width="40" stroke-linecap="round" stroke-dasharray="1 78" opacity="0.85"/>
  <path d="M190 834 H 330" stroke="{ink}" stroke-width="26" stroke-linecap="round" opacity="0.45"/>
  <path d="M619 192 A110 110 0 0 1 708 281" fill="none" stroke="{ink}" stroke-width="34" stroke-linecap="round" opacity="0.9"/>
  <path d="M630 128 A175 175 0 0 1 772 270" fill="none" stroke="{ink}" stroke-width="34" stroke-linecap="round" opacity="0.5"/>
  <circle cx="600" cy="300" r="50" fill="{ink}"/>'''

def glyph_beacon(body, flame, window, waves):
    """B: a rocket that is itself the transmitter - the link is the product."""
    rocket = (f'<g transform="rotate(45 512 512)">'
              f'<path d="M512 230 C 566 290, 588 380, 588 470 L 588 650 L 436 650 L 436 470 C 436 380, 458 290, 512 230 Z" fill="{body}"/>'
              f'<path d="M436 560 L 366 668 L 366 712 L 436 672 Z M588 560 L 658 668 L 658 712 L 588 672 Z" fill="{body}"/>'
              f'<circle cx="512" cy="430" r="40" fill="{window}"/>'
              f'<path d="M466 676 Q 512 820 558 676 Z" fill="{flame}"/></g>')
    # nose after rotation ~ (709, 315); waves open to the top-right
    cx, cy = 712, 312
    arcs = ''.join(
        f'<path d="M{cx} {cy - r} A{r} {r} 0 0 1 {cx + r} {cy}" fill="none" stroke="{waves}" '
        f'stroke-width="34" stroke-linecap="round" opacity="{o}"/>'
        for r, o in ((100, 0.9), (165, 0.55)))
    return rocket + arcs

def glyph_seeker(gid, c1, c2, trail):
    """C: the recovery arrow - SpaceNav points you to the rocket."""
    return f'''
  <linearGradient id="{gid}" x1="300" y1="800" x2="720" y2="200" gradientUnits="userSpaceOnUse">
    <stop offset="0" stop-color="{c1}"/><stop offset="1" stop-color="{c2}"/>
  </linearGradient>
  <g fill="{trail}">
    <circle cx="214" cy="842" r="18" opacity="0.35"/><circle cx="268" cy="760" r="22" opacity="0.5"/>
    <circle cx="334" cy="688" r="26" opacity="0.7"/></g>
  <g transform="rotate(40 540 470)">
    <path d="M540 170 L 740 770 L 540 668 L 340 770 Z" fill="url(#{gid})" stroke="url(#{gid})" stroke-width="40" stroke-linejoin="round"/>
  </g>'''

# ---------------------------------------------------------------- icons

ICONS = {
    "a-apogee": lambda: f'''<defs><linearGradient id="bgA" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#1F2C7A"/><stop offset="1" stop-color="#070B22"/></linearGradient></defs>
  {squircle("url(#bgA)")}{glyph_apogee("#FF9F0A", "#FFFFFF", "#FFFFFF", "asA")}''',
    "a-apogee-light": lambda: f'''{squircle("#FFFFFF")}{glyph_apogee("#FF9F0A", "#1F2C7A", "#1F2C7A", "asAL")}''',
    "a-apogee-dark": lambda: f'''{squircle("#000000")}{glyph_apogee("#FF9F0A", "#FFFFFF", "#E6E9FF", "asAD")}''',
    "a-apogee-tinted": lambda: f'''{squircle("#111318")}{glyph_apogee("#8FA8FF", "#C9D5FF", "#C9D5FF", "asAT")}''',
    "b-beacon": lambda: f'''<defs><radialGradient id="bgB" cx="0.35" cy="0.3" r="0.9">
      <stop offset="0" stop-color="#1D4ED8"/><stop offset="1" stop-color="#060B1F"/></radialGradient></defs>
  {squircle("url(#bgB)")}{glyph_beacon("#FFFFFF", "#FF9F0A", "#1D3A9E", "#7DD3FC")}''',
    "c-seeker": lambda: f'''<defs><linearGradient id="bgC" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#FFFFFF"/><stop offset="1" stop-color="#E9ECF5"/></linearGradient></defs>
  {squircle("url(#bgC)")}{glyph_seeker("arC", "#5E5CE6", "#0A84FF", "#0A84FF")}''',
}

def svg(body, size=1024):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 1024 1024">'
            f'{body}</svg>\n')

for name, make in ICONS.items():
    (OUT / f"{name}.svg").write_text(svg(make()))

# ---------------------------------------------------------------- gallery

def place(name, x, y, size):
    """An icon at (x, y), `size` px; its gradient ids made unique per copy."""
    body = ICONS[name]()
    prefix = f"{name}{size}{x}"
    body = body.replace('id="', f'id="{prefix}').replace("url(#", f"url(#{prefix}")
    return f'<g transform="translate({x} {y}) scale({size / 1024})">{body}</g>'

def label(x, y, text, size=34, weight=600, fill="#1D1D1F"):
    return (f'<text x="{x}" y="{y}" font-family="-apple-system, SF Pro Display, Helvetica Neue, sans-serif" '
            f'font-size="{size}" font-weight="{weight}" fill="{fill}">{text}</text>')

parts = ['<rect width="2000" height="2000" fill="#F5F5F7"/>']
cols = [("a-apogee", "A · Apogee"), ("b-beacon", "B · Beacon"), ("c-seeker", "C · Seeker")]
for i, (name, title) in enumerate(cols):
    x = 90 + i * 650
    parts.append(label(x, 110, title, 44, 700))
    parts.append(place(name, x, 150, 520))
    for s, dx in ((120, 0), (60, 150), (29, 240)):            # home screen, settings, notification sizes
        parts.append(place(name, x + dx, 720 + (120 - s) // 2, s))
    parts.append(label(x + 300, 790, "120 · 60 · 29 pt", 24, 400, "#6E6E73"))
parts.append(label(90, 950, "A in the iOS 18+ appearances", 40, 700))
for j, (name, cap) in enumerate((("a-apogee", "default"), ("a-apogee-light", "light"),
                                  ("a-apogee-dark", "dark"), ("a-apogee-tinted", "tinted"))):
    x = 90 + j * 330
    parts.append(place(name, x, 990, 280))
    parts.append(label(x, 1320, cap, 28, 500, "#6E6E73"))
# wordmark lockup
parts.append(label(90, 1480, "Lockup", 40, 700))
parts.append(place("a-apogee", 90, 1530, 220))
parts.append(label(350, 1680, "SpaceNav", 120, 700))
parts.append(label(354, 1740, "ground station · telemetry · recovery", 32, 400, "#6E6E73"))
(OUT / "drafts.svg").write_text(
    '<svg xmlns="http://www.w3.org/2000/svg" width="2000" height="2000" viewBox="0 0 2000 2000">'
    + "".join(parts) + "</svg>\n")
print("wrote", ", ".join(f"{n}.svg" for n in ICONS), "and drafts.svg")
