"""Placement rules for the V2 board: the starting layout, the small-part placer and the checks.

    python3 tool/placer.py          rewrite layout.json with the starting layout
    python3 tool/placer.py --check  check the layout that is there now

Units are millimetres from the board's top left corner, both sides seen from the front.
"Outline" means the courtyard: the part, its pads and KiCad's usual clearance.
"""
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import parts

TOOL = os.path.dirname(os.path.abspath(__file__))
LAYOUT = os.path.join(os.path.dirname(TOOL), "layout.json")
GEO = json.load(open(os.path.join(TOOL, "geometry.json")))
TABLE = parts.build()
W, H, R = 38.0, 82.0, 2.0
EPS = 0.011

# u-blox's antenna strip beside the Bluetooth module, 6.5 x 3.5 mm in the module's own coordinates
KEEPOUT = {"U15": (-3.25, -6.75, 3.25, -3.25)}

# Where the outline's centre goes, or where the footprint's origin goes when `at` is "origin".
#   ref: (x, y, rotation, side)
CENTRE = {
    # forward end: LoRa on the back behind its SMA, both GPS receivers under their antenna sockets
    "U13": (24.15, 27.05, 0, "back"),
    "J3": (9.6, 3.1, 90, "front"), "J4": (28.6, 3.1, 90, "front"),
    "U11": (5.6, 12.3, 90, "front"), "U12": (21.6, 15.75, 0, "front"),
    "BT1": (4.6, 31.0, 0, "back"), "BT2": (33.5, 11.8, 0, "front"),
    "BZ1": (5.3, 11.6, 0, "back"), "Q6": (6.4, 18.9, 0, "back"),
    # left edge: everything you reach with a laptop on the bench
    "U15": (7.05, 22.1, 90, "front"),
    "SW1": (3.1, 50.0, 0, "front"), "SW2": (3.1, 54.6, 0, "front"), "D2": (2.0, 59.2, 0, "front"),
    "D1": (10.4, 41.5, 90, "front"), "U21": (8.8, 41.5, 90, "back"),
    # processor in the middle, memory beside it
    "U1": (18.0, 33.5, 180, "front"), "Y1": (17.8, 25.9, 0, "front"), "L1": (14.6, 40.6, 0, "front"),
    "U2": (28.4, 28.95, 90, "front"), "U3": (12.6, 49.9, 0, "back"),
    # sensors on the centre line, away from converters, buzzer and pyro
    "U7": (14.2, 44.6, 0, "front"), "U4": (18.8, 44.6, 0, "front"), "U5": (23.4, 44.6, 0, "front"),
    "U8": (12.6, 49.9, 0, "front"), "U9": (18.0, 49.9, 0, "front"), "U6": (22.8, 49.9, 0, "front"),
    "U10": (28.6, 48.6, 0, "front"),
    # right edge: wiring to the rest of the rocket
    "C1": (32.4, 39.95, 0, "front"), "U14": (18.8, 48.6, 0, "back"),
    "D10": (30.6, 21.6, 0, "front"), "D11": (30.1, 34.6, 90, "front"),
    "U25": (4.3, 51.3, 0, "back"), "U26": (28.4, 49.2, 90, "back"), "U27": (23.4, 49.2, 90, "back"),
    # servo option beside its connectors
    "U22": (24.4, 57.0, 0, "back"), "L4": (28.6, 57.0, 0, "back"), "R2": (29.0, 61.2, 0, "back"),
    # aft end: tall capacitors in the middle, main battery left, pyro battery right
    "C2": (13.65, 57.7, 180, "front"), "C3": (13.65, 66.55, 180, "front"),
    "C4": (24.3, 57.7, 0, "front"), "C5": (24.3, 66.55, 0, "front"),
    "D3": (6.95, 71.4, 90, "back"), "U16": (11.4, 69.95, 0, "back"), "R1": (12.7, 73.4, 0, "back"), "U17": (18.9, 72.1, 0, "back"),
    "U18": (11.6, 61.3, 0, "back"), "L2": (11.6, 66.0, 0, "back"), "U20": (4.4, 60.2, 0, "back"),
    "U19": (18.2, 61.3, 0, "back"), "L3": (18.2, 66.0, 0, "back"),
    "D4": (31.1, 71.2, 90, "back"), "Q1": (30.4, 65.1, 0, "back"), "U23": (24.6, 64.7, 0, "back"), "D5": (23.4, 61.0, 0, "back"),
    "R3": (25.3, 73.2, 0, "back"), "U24": (24.4, 69.8, 0, "back"),
    "H1": (3.0, 3.0, 0, "front"), "H2": (35.0, 3.0, 0, "front"),
    "H3": (3.0, 79.0, 0, "front"), "H4": (35.0, 79.0, 0, "front"),
}
for i in range(4):   # one firing cell per pair of e-match terminals: transistor in front, surge protector behind
    x = 11.38 + 5.08 * i
    CENTRE[f"Q{i + 2}"] = (x, 73.2, 90, "front")
    CENTRE[f"D{i + 6}"] = (x, 76.3, 0, "back")
ORIGIN = {
    "J5": (19.0, 4.75, 270, "back"),       # flange on the board edge, centre pin on the radio's side
    "J1": (3.675, 41.5, 270, "front"),     # shell flush with the edge
    "J2": (3.0, 31.3, 270, "front"),
    "J11": (35.0, 21.3, 90, "front"), "J12": (35.05, 30.4, 90, "front"),
    "J7": (33.9, 47.9, 0, "front"), "J8": (33.9, 56.65, 0, "front"),
    "J6": (3.125, 66.2, 270, "front"),     # from the front of the board: switch, switch, battery -, battery +
    "J9": (34.875, 73.8, 90, "front"),     # from the front of the board: 5 V, ground, pyro -, pyro +
    "J10": (10.11, 78.875, 0, "front"),
}
# Small parts that belong beside certain pins, or on a given side, rather than anywhere around the chip
PINS = {"U13": ("9", "10")}
SIDE = {"U13": "any", "Q2": "any", "Q3": "any", "Q4": "any", "Q5": "any", "J12": "any", "SW1": "any", "SW2": "any",
        "D2": "any", "J1": "any", "D1": "any"}
FIRST = ["D5", "U18", "U22", "U19", "U27", "U26", "U13", "Y1", "U1", "U4", "U5", "U6", "U7", "U9", "U8", "U11", "U12", "U15"]
TEXTS = [
    {"text": "SWITCH", "x": 7.5, "y": 67.3, "size": 0.8, "rot": 90, "side": "front"},
    {"text": "+BAT-", "x": 7.5, "y": 72.55, "size": 0.8, "rot": 90, "side": "front"},
    {"text": "5V", "x": 30.5, "y": 66.0, "size": 0.8, "rot": 90, "side": "front"},
    {"text": "GND", "x": 30.5, "y": 68.4, "size": 0.8, "rot": 90, "side": "front"},
    {"text": "+PYRO-", "x": 30.5, "y": 72.6, "size": 0.8, "rot": 90, "side": "front"},
    {"text": "1", "x": 8.85, "y": 74.4, "size": 0.8, "side": "front"},
    {"text": "2", "x": 13.92, "y": 74.4, "size": 0.8, "side": "front"},
    {"text": "3", "x": 19.0, "y": 74.4, "size": 0.8, "side": "front"},
    {"text": "4", "x": 24.08, "y": 74.4, "size": 0.8, "side": "front"},
    {"text": "BOOT", "x": 7.2, "y": 50.0, "size": 0.8, "rot": 90, "side": "front"},
    {"text": "USER", "x": 7.2, "y": 54.6, "size": 0.8, "rot": 90, "side": "front"},
    {"text": "SWD", "x": 8.0, "y": 31.3, "size": 0.8, "side": "front"},
    {"text": "I2C", "x": 30.2, "y": 18.6, "size": 0.8, "side": "front"},
    {"text": "SERVO", "x": 31.2, "y": 56.0, "size": 0.8, "rot": 90, "side": "front"},
    {"text": "SpaceNav", "x": 28.6, "y": 2.2, "size": 0.85, "side": "back"},
    {"text": "V2", "x": 28.6, "y": 4.3, "size": 1.4, "side": "back"},
]


def turn(x, y, rot, side):
    """A footprint point to board directions, the way KiCad does it: mirror first, then rotate."""
    if side == "back":
        y = -y
    a = math.radians(rot)
    c, s = round(math.cos(a), 9), round(math.sin(a), 9)
    return x * c + y * s, -x * s + y * c


def box(rect, p):
    a, b = turn(rect[0], rect[1], p["rot"], p["side"]), turn(rect[2], rect[3], p["rot"], p["side"])
    return (p["x"] + min(a[0], b[0]), p["y"] + min(a[1], b[1]), p["x"] + max(a[0], b[0]), p["y"] + max(a[1], b[1]))


def outline(ref, p):
    return box(GEO[TABLE[ref]["fp"]]["court"], p)


def pins(ref, p):
    """Rectangles that block both sides: through-hole pads and drilled holes."""
    return [box(q[2:6], p) for q in GEO[TABLE[ref]["fp"]]["pads"] if q[1] == "both"]


def both(ref):
    """Edge-mount connectors grip the board, so their outline counts on both sides."""
    return GEO[TABLE[ref]["fp"]].get("both", False)


def pad(ref, p, number):
    q = next(q for q in GEO[TABLE[ref]["fp"]]["pads"] if q[0] == number)
    b = box(q[2:6], p)
    return (b[0] + b[2]) / 2, (b[1] + b[3]) / 2


def hit(a, b, gap=0.0):
    return a[0] < b[2] + gap - EPS and b[0] < a[2] + gap - EPS and a[1] < b[3] + gap - EPS and b[1] < a[3] + gap - EPS


def apart(a, b):
    return math.hypot(max(a[0] - b[2], b[0] - a[2], 0), max(a[1] - b[3], b[1] - a[3], 0))


def text_box(t):
    w, h = len(t["text"]) * t["size"] * 0.92, t["size"] * 1.1
    if t.get("rot", 0) % 180:
        w, h = h, w
    return (t["x"] - w / 2, t["y"] - h / 2, t["x"] + w / 2, t["y"] + h / 2)


def from_centre(ref, x, y, rot, side):
    p = {"x": 0.0, "y": 0.0, "rot": rot, "side": side}
    b = outline(ref, p)
    p["x"], p["y"] = round(x - (b[0] + b[2]) / 2, 3), round(y - (b[1] + b[3]) / 2, 3)
    return p


def start():
    placed = {}
    for ref, *_ in parts.MAIN:
        if ref in ORIGIN:
            x, y, rot, side = ORIGIN[ref]
            placed[ref] = {"x": x, "y": y, "rot": rot, "side": side}
        else:
            placed[ref] = from_centre(ref, *CENTRE[ref])
    layout = {"board": {"w": W, "h": H, "r": R}, "texts": TEXTS, "parts": placed}
    tidy(layout)
    return layout


class Taken:
    """What already covers each side of the board."""

    def __init__(self, layout, skip=()):
        self.side = {"front": [], "back": []}
        self.w, self.h = layout["board"]["w"], layout["board"]["h"]
        for ref, p in layout["parts"].items():
            if ref not in skip:
                self.add(ref, p)
        for t in layout.get("texts", []):     # so the labels stay readable
            self.side[t["side"]].append(text_box(t))

    def add(self, ref, p):
        other = "back" if p["side"] == "front" else "front"
        self.side[p["side"]].append(outline(ref, p))
        if both(ref):
            self.side[other].append(outline(ref, p))
        self.side[other] += [(b[0] - .2, b[1] - .2, b[2] + .2, b[3] + .2) for b in pins(ref, p)]
        if ref in KEEPOUT:
            for s in self.side.values():
                s.append(box(KEEPOUT[ref], p))

    def free(self, b, side):
        if b[0] < .3 or b[1] < .3 or b[2] > self.w - .3 or b[3] > self.h - .3:
            return False
        return not any(hit(b, o) for o in self.side[side])


def tidy(layout, only=None):
    """Place small parts in rows around the chip they belong to, nearest free spot first."""
    children = {}
    for ref, info in TABLE.items():
        if info["parent"] and (only is None or info["parent"] in only):
            children.setdefault(info["parent"], []).append(ref)
    taken = Taken(layout, skip={r for rs in children.values() for r in rs})
    failed = []
    order = sorted(children, key=lambda r: (FIRST.index(r) if r in FIRST else 99))
    for parent in order:
        p = layout["parts"][parent]
        home = outline(parent, p)
        target = [pad(parent, p, n) for n in PINS.get(parent, ())]
        side = SIDE.get(parent, p["side"])
        crowd = {}
        for ref in sorted(children[parent], key=lambda r: -size(r)):
            spot = find(ref, home, target, ("front", "back") if side == "any" else (side,), p["side"], taken, crowd)
            if spot is None:
                failed.append(ref)
                spot = {"x": round(layout["board"]["w"] + 4, 3), "y": round(2 + 2.2 * len(failed), 3), "rot": 0, "side": "front"}
            layout["parts"][ref] = spot
            taken.add(ref, spot)
    layout["parts"] = {r: layout["parts"][r] for r in TABLE if r in layout["parts"]}
    return failed


def size(ref):
    c = GEO[TABLE[ref]["fp"]]["court"]
    return (c[2] - c[0]) * (c[3] - c[1])


def find(ref, home, target, sides, own, taken, crowd):
    """The best free spot around a chip. Looks close by first, further out only if that is full."""
    return search(ref, home, target, sides, own, taken, crowd, 16) or search(ref, home, target, sides, own, taken, crowd, 61)


def search(ref, home, target, sides, own, taken, crowd, rings):
    # the processor wants its capacitors on all four sides, small chips look better with one or two rows
    spread = 0.35 if TABLE[ref]["parent"] == "U1" else 0.1
    c = GEO[TABLE[ref]["fp"]]["court"]
    long, short = c[2] - c[0], c[3] - c[1]
    cx, cy = (home[0] + home[2]) / 2, (home[1] + home[3]) / 2
    options = []
    for rot in (0, 90):
        w, h = (long, short) if rot == 0 else (short, long)
        for ring in range(0, rings):
            d = 0.05 + ring * 0.25
            for k in range(-60, 61):
                t = k * 0.25
                for name, x, y, off, reach in (
                        ("up", cx + t, home[1] - d - h / 2, t, (home[2] - home[0]) / 2), ("down", cx + t, home[3] + d + h / 2, t, (home[2] - home[0]) / 2),
                        ("left", home[0] - d - w / 2, cy + t, t, (home[3] - home[1]) / 2), ("right", home[2] + d + w / 2, cy + t, t, (home[3] - home[1]) / 2)):
                    past = max(0, abs(off) - reach)
                    if past > 6:
                        continue
                    if target:
                        score = min(math.hypot(x - tx, y - ty) for tx, ty in target)
                    else:
                        score = d + past + 0.06 * abs(off) + spread * crowd.get(name, 0)
                    # rows look tidier when the short edge faces the chip
                    score += 0.0 if (rot == 90) == (name in ("up", "down")) else 0.12
                    options.append((score, name, x, y, w, h, rot))
    options.sort(key=lambda o: o[0])
    best = None
    for side in sides:
        for score, name, x, y, w, h, rot in options:
            score += 0 if side == own else 1.2
            if best and score >= best[0]:
                break
            if taken.free((x - w / 2, y - h / 2, x + w / 2, y + h / 2), side):
                best = (score, name, {"x": round(x, 3), "y": round(y, 3), "rot": rot, "side": side})
                break
    if best is None:
        return None
    crowd[best[1]] = crowd.get(best[1], 0) + 1
    return best[2]


def check(layout):
    """Everything wrong with a layout, as (level, refs, sentence)."""
    out, ps = [], layout["parts"]
    w, h = layout["board"]["w"], layout["board"]["h"]
    boxes = {r: outline(r, p) for r, p in ps.items()}
    refs = list(ps)
    for i, a in enumerate(refs):
        b = boxes[a]
        if a not in parts.EDGE and (b[0] < -EPS or b[1] < -EPS or b[2] > w + EPS or b[3] > h + EPS):
            out.append(("error", [a], f"{a} hangs over the board edge"))
        for c in refs[i + 1:]:
            if ps[a]["side"] == ps[c]["side"] or both(a) or both(c):
                if hit(b, boxes[c]):
                    out.append(("error", [a, c], f"{a} and {c} overlap"))
            elif any(hit(q, boxes[c]) for q in pins(a, ps[a])) or any(hit(q, b) for q in pins(c, ps[c])):
                out.append(("error", [a, c], f"{a} and {c}: a pin comes through the other part"))
    for ref, rect in KEEPOUT.items():
        k = box(rect, ps[ref])
        for a in refs:
            if a != ref and (hit(boxes[a], k) or any(hit(q, k) for q in pins(a, ps[a]))):
                out.append(("error", [ref, a], f"{a} sits in the Bluetooth antenna strip"))
        if min(k[0], k[1], w - k[2], h - k[3]) > 0.6:
            out.append(("error", [ref], "the Bluetooth antenna strip is not at the board edge"))
    for t in layout.get("texts", []):
        b = text_box(t)
        for a in refs:
            near = 0.5 if TABLE[a]["group"] == "mech" else 0   # text may reach under a washer, not under a screw head
            if ps[a]["side"] == t["side"] and hit(boxes[a], b, -near):
                out.append(("warn", [a], f"the label {t['text']} runs over {a}"))
    for a, info in TABLE.items():
        for b, limit in info["near"].items():
            d = apart(boxes[a], boxes[b])
            if d > limit:
                out.append(("warn", [a, b], f"{a} {info['name']} is {d:.0f} mm from {b} {TABLE[b]['name']} (aim for {limit})"))
        if info["parent"]:
            d = apart(boxes[a], boxes[info["parent"]])
            if d > 6:
                out.append(("warn", [a, info["parent"]], f"{a} is {d:.0f} mm from its chip {info['parent']}"))
    for a, b, limit, why in parts.APART:
        d = apart(boxes[a], boxes[b])
        if d < limit:
            out.append(("warn", [a, b], f"{a} {TABLE[a]['name']} is {d:.0f} mm from {b} {TABLE[b]['name']} (aim for {limit}): {why}"))
    return out


def dump(layout):
    """One part per line, so a git diff shows what moved."""
    head = {k: v for k, v in layout.items() if k != "parts"}
    body = ",\n".join(f'  "{r}": {json.dumps(p)}' for r, p in layout["parts"].items())
    return json.dumps(head, indent=1, ensure_ascii=False)[:-2] + ',\n "parts": {\n' + body + "\n }\n}\n"


if __name__ == "__main__":
    if "--check" in sys.argv:
        layout = json.load(open(LAYOUT))
    else:
        layout = start()
        if os.path.exists(LAYOUT):   # keep the notes written in the layout tool
            old = json.load(open(LAYOUT))
            layout.update({k: old[k] for k in ("notes", "part_notes") if old.get(k)})
        with open(LAYOUT, "w") as f:
            f.write(dump(layout))
    problems = check(layout)
    for level, _, text in problems:
        print(f"{level:5} {text}")
    area = sum(size(r) for r in layout["parts"])
    print(f"{len(layout['parts'])} parts, {layout['board']['w']:g} x {layout['board']['h']:g} mm, "
          f"{area / (2 * layout['board']['w'] * layout['board']['h']):.0%} of both sides covered, "
          f"{sum(p[0] == 'error' for p in problems)} errors, {sum(p[0] == 'warn' for p in problems)} warnings")
