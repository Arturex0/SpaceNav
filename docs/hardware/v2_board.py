"""The Board section's drawing: both sides of the V2 board, taken from the real layout.

Positions come from hardware/SpaceNav_V2/layout.json, which the layout tool saves, and outlines
from the footprints in that project, so the page follows whatever is placed there. The build
stops if two parts overlap or one hangs over the edge.
"""
import base64
import html
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.join(HERE, "..", "..", "hardware", "SpaceNav_V2")
sys.path.insert(0, os.path.join(PROJECT, "tool"))
import parts    # noqa: E402
import placer   # noqa: E402

with open(os.path.join(PROJECT, "layout.json"), encoding="utf-8") as f:
    LAYOUT = json.load(f)
PARTS = LAYOUT["parts"]
W, H = LAYOUT["board"]["w"], LAYOUT["board"]["h"]
V1_W, V1_H = 32.0, 61.5   # SpaceNav_V1/SpaceNav_FC.kicad_pcb, board edge
FILL = sum(placer.size(r) for r in PARTS) / (2 * W * H)
KIND = {"mcu": "logic", "mem": "logic", "io": "logic", "servo": "logic", "sense": "sense", "power": "power",
        "pyro": "pyro", "gps": "rf", "radio": "rf", "bt": "rf"}

wrong = [text for level, _, text in placer.check(LAYOUT) if level == "error"]
assert not wrong, "layout.json has errors, fix them in the layout tool first: " + "; ".join(wrong)


def label(name, w, h):
    """The name on up to three lines, or nothing if it would be smaller than 8 units."""
    words = name.replace(" µF", "\u00a0µF").split(" ")
    for size in (12, 11, 10, 9, 8):
        lines = [""]
        for word in words:
            if len(lines[-1] + " " + word) * size * .54 <= w - 4 or not lines[-1]:
                lines[-1] = (lines[-1] + " " + word).strip()
            else:
                lines.append(word)
        if max(map(len, lines)) * size * .54 <= w - 4 and len(lines) * size * 1.15 <= h - 2 and len(lines) <= 3:
            return size, lines
    return 0, []


def svg(side, title, aria):
    s, m, over = 8, 6, 9.7   # drawing units per millimetre, margin, how far the SMA and servo pins reach out
    left, top = m + over * s, m + over * s
    out = [f'<svg viewBox="0 0 {W * s + 2 * left:.0f} {H * s + top + m:.0f}" role="img" aria-label="{aria}">'
           f'<rect class="pcb" x="{left}" y="{top}" width="{W * s:.0f}" height="{H * s:.0f}" rx="10"/>']

    def rect(b, cls, tip=""):
        x1, x2 = (b[0], b[2]) if side == "front" else (W - b[2], W - b[0])   # the back as you see it
        X, Y, w, h = left + x1 * s, top + b[1] * s, (x2 - x1) * s, (b[3] - b[1]) * s
        out.append(f'<rect class="{cls}" x="{X:.1f}" y="{Y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="2">'
                   f'<title>{html.escape(tip)}</title></rect>')
        return X, Y, w, h

    for ref, p in PARTS.items():
        info, b = placer.TABLE[ref], placer.outline(ref, p)
        if info["group"] == "mech":
            cx = p["x"] if side == "front" else W - p["x"]
            out.append(f'<circle class="b-hole" cx="{left + cx * s:.1f}" cy="{top + p["y"] * s:.1f}" r="{2.7 * s / 2:.1f}"/>')
        elif p["side"] != side:
            for q in placer.pins(ref, p):
                rect(q, "b-pin", f"{info['name']}, pin")
        elif info["parent"]:
            rect(b, "b-small", info["name"])
    for ref, p in PARTS.items():   # chips on top of the small parts
        info = placer.TABLE[ref]
        if p["side"] != side or info["parent"] or info["group"] == "mech":
            continue
        kind = "conn" if ref in parts.EDGE else KIND[info["group"]]
        X, Y, w, h = rect(placer.outline(ref, p), "b-" + kind, info["name"])
        size, lines = label(info["name"], w, h)
        first = Y + h / 2 - (len(lines) - 1) * size * .575 + size * .36
        out += [f'<text class="b-t{" b-tc" if kind == "conn" else ""}" style="font-size:{size}px" x="{X + w / 2:.1f}" '
                f'y="{first + i * size * 1.15:.1f}">{html.escape(t)}</text>' for i, t in enumerate(lines)]
    for ref, strip in placer.KEEPOUT.items():
        rect(placer.box(strip, PARTS[ref]), "b-keep", "No copper here: Bluetooth antenna")
    return f'<figure class="side"><figcaption>{title}</figcaption>{"".join(out)}</svg></figure>'


def figure():
    return ('<div class="sides">'
            + svg("front", "Front", "Front of the board: GPS receivers at the antenna end, processor and sensors in the middle, "
                                    "terminal blocks for the batteries, power switch, 5 V output and e-matches at the aft end.")
            + svg("back", "Back", "Back of the board: the 1 W radio behind its SMA connector, the converters and the battery "
                                  "and pyro protection at the aft end.")
            + "</div>")


def pictures():
    """KiCad's own 3D pictures of the board, embedded so the page stays one file."""
    out = '<div class="shots">'
    for name, alt in (("front", "The front of the V2 board in 3D"), ("back", "The back of the V2 board in 3D")):
        with open(os.path.join(HERE, f"v2-board-{name}.webp"), "rb") as f:
            out += f'<img alt="{alt}" src="data:image/webp;base64,{base64.b64encode(f.read()).decode()}">'
    return out + "</div>"


if __name__ == "__main__":
    print(f"{W:g} x {H:g} mm, {FILL:.0%} of both sides covered; V1 was {V1_W:g} x {V1_H:g} mm")
