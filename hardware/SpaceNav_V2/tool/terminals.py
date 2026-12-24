"""Terminal blocks for the batteries, power switch, 5 V output and e-matches, to compare in 3D.

    <KiCad's python> tool/terminals.py    measure the footprints  -> tool/terminals.json
                                          draw the comparison board -> Terminal blocks.kicad_pcb

layout_tool.py imports this file for the page at /terminals. Every footprint and 3D model comes from
KiCad 10's own library. Units are millimetres.

Ratings: the UL figure where a seller shows one, otherwise the maker's. Prices are DigiKey US for one
piece, stock is DigiKey US or Mouser, both read 24 Dec 2026. None means it was not looked up.
"""
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import placer

TOOL = os.path.dirname(os.path.abspath(__file__))
HERE = os.path.dirname(TOOL)
SHAPES = os.path.join(TOOL, "terminals.json")
PLATE = os.path.join(HERE, "Terminal blocks.kicad_pcb")
WAYS = (4, 8)                                     # wires per block on the board
PLATE_W = 246.0                                   # width of the comparison board

PX, MC, MSTB, SPT = ("TerminalBlock_Phoenix:TerminalBlock_Phoenix_", "Connector_Phoenix_MC:PhoenixContact_",
                     "Connector_Phoenix_MSTB:PhoenixContact_", "Connector_Phoenix_SPT:PhoenixContact_")
KINDS = {
    "screw": "Screw blocks: the wire goes straight into the block on the board",
    "plug": "Plug-in: a socket on the board, and a plug with the screws",
    "spring": "Spring: push the wire in, no screw",
}


def B(key, kind, name, pitch, height, fp, codes, amps, awg, price=(None, None), stock=(None, None), ways=WAYS, note="", two=None):
    return dict(key=key, kind=kind, name=name, pitch=pitch, height=height, fp=fp, codes=codes, amps=amps, awg=awg,
                price=price, stock=stock, ways=ways, note=note, two=two)


# height: above the board, measured on the 3D model. codes, price, stock: for 4 and for 8 ways.
# two: the order code of the 2-way version, shown when the 4-way one was not looked up.
BLOCKS = [
    B("MPT254", "screw", "MPT 0,5", 2.54, 8.5, PX + "MPT-0,5-{n}-2.54_1x{n:02d}_P2.54mm_Horizontal",
      ("1725672", "1725711"), 6, "30-20", (2.86, 5.72), (10791, 6613),
      note="On the board. The smallest, for thin wire up to 20 AWG. 0.12 to 0.15 Nm."),
    B("PT35", "screw", "PT 1,5", 3.5, 9.2, PX + "PT-1,5-{n}-3.5-H_1x{n:02d}_P3.50mm_Horizontal",
      ("1984633", "1984675"), 10, "26-16", (1.15, 2.27), (None, 5111),
      note="The step up for thicker wire and more current. M2 screws, 0.22 Nm."),
    B("MKDS381", "screw", "MKDS 1", 3.81, 8.5, PX + "MKDS-1-{n}-3.81_1x{n:02d}_P3.81mm_Horizontal",
      ("1727036", "1727078"), 10, None, (2.26, 4.54), (None, None),
      note="Almost the same size as the PT 1,5 at 3.5 mm, for twice the price."),
    B("PT50", "screw", "PT 1,5", 5.0, 11.4, PX + "PT-1,5-{n}-5.0-H_1x{n:02d}_P5.00mm_Horizontal",
      ("1935187", "1935226"), 18, "26-12", (1.03, 2.03), (None, 2881),
      note="Bigger M2.6 screws, 0.35 Nm."),
    B("MKDS508", "screw", "MKDS 1,5", 5.08, 13.8, PX + "MKDS-1,5-{n}-5.08_1x{n:02d}_P5.08mm_Horizontal",
      ("1715747", "1715789"), 15, "30-14", (2.28, 4.59), (None, None),
      note="The common green block. M3 screws, 0.5 Nm. Also made with 5.00 mm spacing."),
    B("AK300", "screw", "Altech AK300, wires at 45°", 5.0, 12.6, "TerminalBlock_Altech:Altech_AK300_1x{n:02d}_P5.00mm_45-Degree",
      (None, None), 15, "22-12", two="30.602", note="Wires come in from above at 45°. Few in stock."),
    B("MKDS3", "screw", "MKDS 3", 5.08, 18.0, PX + "MKDS-3-{n}-5.08_1x{n:02d}_P5.08mm_Horizontal",
      (None, None), 15, "30-12", two="1711725", note="For thick wire. Twice as tall as the PT 1,5 at 3.5 mm."),
    B("HB95", "screw", "Barrier strip HB9500", 9.5, 14.2, "TerminalBlock_Ningbo-Kagnex:TerminalBlock_Ningbo-Kagnex_HB9500_1x{n:02d}_P9.5mm",
      (None, None), None, None, ways=(4,), note="For ring terminals. Only here for scale: far too big for this board."),
    B("MC35H", "plug", "MC 1,5 sideways", 3.5, 7.5, MC + "MC_1,5_{n}-G-3.5_1x{n:02d}_P3.50mm_Horizontal",
      (None, None), 8, "30-14", two="1844210 + plug 1840366",
      note="The plug isn't drawn: it sticks out past the board edge. Held by friction only."),
    B("MC35V", "plug", "MC 1,5 upright", 3.5, 9.2, MC + "MCV_1,5_{n}-G-3.5_1x{n:02d}_P3.50mm_Vertical",
      (None, None), 8, "30-14", two="1843606 + plug 1840366",
      note="The plug isn't drawn: it goes in from above and adds height. Held by friction only."),
    B("MC35HF", "plug", "MC 1,5 sideways, locking", 3.5, 7.5, MC + "MC_1,5_{n}-GF-3.5_1x{n:02d}_P3.50mm_Horizontal_ThreadedFlange",
      (None, None), 8, "30-14", two="1843790 + plug 1847055",
      note="The plug isn't drawn: it sticks out past the board edge. Two screws hold it."),
    B("MC35VF", "plug", "MC 1,5 upright, locking", 3.5, 9.2, MC + "MCV_1,5_{n}-GF-3.5_1x{n:02d}_P3.50mm_Vertical_ThreadedFlange",
      (None, "1843282 + plug 1847181"), 8, "30-14", two="1843224 + plug 1847055",
      note="The plug isn't drawn: it goes in from above and adds height. Two screws hold it."),
    B("MC381H", "plug", "MC 1,5 sideways", 3.81, 7.5, MC + "MC_1,5_{n}-G-3.81_1x{n:02d}_P3.81mm_Horizontal",
      (None, None), 8, None, two="1803277", note="The plug isn't drawn: it sticks out past the board edge."),
    B("MSTB508H", "plug", "MSTB 2,5 sideways", 5.08, 8.6, MSTB + "MSTBA_2,5_{n}-G-5,08_1x{n:02d}_P5.08mm_Horizontal",
      (None, None), 15, "30-12", two="1757242 + plug 1757019",
      note="The plug isn't drawn: it sticks out past the board edge. Held by friction only."),
    B("MSTB508V", "plug", "MSTB 2,5 upright", 5.08, 12.0, MSTB + "MSTBVA_2,5_{n}-G-5,08_1x{n:02d}_P5.08mm_Vertical",
      (None, None), 15, "30-12", two="1755736 + plug 1757019",
      note="The plug isn't drawn: it goes in from above and adds height."),
    B("SPT35", "spring", "SPT 1,5", 3.5, 13.5, SPT + "SPT_1.5_{n}-H-3.5_1x{n:02d}_P3.5mm_Horizontal",
      ("1990753", None), 10, "24-16", (2.21, None),
      note="A spring can't shake loose the way a screw can, but the block is 14 mm deep."),
    B("SPT50", "spring", "SPT 2,5", 5.0, 13.5, SPT + "SPT_2.5_{n}-H-5.0_1x{n:02d}_P5.0mm_Horizontal",
      (None, None), 24, None, two="1990973", note="The larger spring block, also 14 mm deep."),
]
BLOCK = {b["key"]: b for b in BLOCKS}

# The connectors to choose for. need: the most current it has to carry, in amps. edge: where it sits.
# now: what is on the board. ref: the part it stands in for.
ROLES = [
    dict(id="power", ref="J6", name="Main battery and switch", ways=4, edge="left", need=5.5, now="MPT254",
         about="Battery: up to 1.9 A without servos and 4.7 A with them. The input protection trips at 5.5 A."),
    dict(id="pyro", ref="J9", name="Pyro battery and 5 V output", ways=4, edge="right", need=5.0, now="MPT254",
         about="Pyro: short pulses of up to 5 A when a match fires. 5 V: for a camera or other device, up to 1 A."),
    dict(id="match", ref="J10", name="E-matches 1 to 4", ways=8, edge="aft", need=5.0, now="MPT254",
         about="Two wires per match, one match at a time."),
]
REPLACED = tuple(r["ref"] for r in ROLES)
FACE = {"left": 270, "right": 90, "aft": 0}       # turns the wire side to that board edge
REACH = 26.0                                      # mm above the aft mounting holes where a side block may stand
SMALL = 16.0                                      # mm2: a part this size can move out of the way
SHIFT = 1.0                                       # mm: a larger part can still move this far
STEP = 0.25


def shapes():
    with open(SHAPES) as f:
        return json.load(f)


def plate(shape):
    """Where each block stands on the comparison board: screw blocks left, the rest right."""
    out, columns = {}, (([b for b in BLOCKS if b["kind"] == "screw"], 34.0), ([b for b in BLOCKS if b["kind"] != "screw"], 168.0))
    for blocks, x0 in columns:
        y = 8.0
        for b in blocks:
            for n, x in zip(b["ways"], (x0, x0 + 27.0)):
                c = shape[f"{b['key']}-{n}"]["court"]
                out[f"{b['key']}-{n}"] = [round(x - c[0], 3), round(y - c[1], 3)]
            y += c[3] - c[1] + 6.0
    return out


class Arranger:
    """Puts the chosen blocks on the board's edges and says what is in the way."""

    def __init__(self, layout):
        self.w, self.h = layout["board"]["w"], layout["board"]["h"]
        self.shape, self.seen, self.front, self.back, self.holes = shapes(), {}, [], [], []
        for ref, p in layout["parts"].items():
            if ref in REPLACED:
                continue
            box = placer.outline(ref, p)
            if ref[0] == "H":
                self.holes.append((ref, (box[0] + box[2]) / 2, (box[1] + box[3]) / 2, (box[2] - box[0]) / 2))
                continue
            small = (box[2] - box[0]) * (box[3] - box[1]) <= SMALL
            for side, boxes in ((self.front, [box] if p["side"] == "front" or placer.both(ref) else placer.pins(ref, p)),
                                (self.back, [box] if p["side"] == "back" else [])):
                side += [(ref, small, b) for b in boxes]

    def spot(self, key, edge, at):
        """The footprint origin with the wire side flush with the edge and the block's middle at `at`."""
        c = self.shape[key]["court"]
        face, mid = c[3] - 0.5, (c[0] + c[2]) / 2
        x, y = {"left": (face, at - mid), "right": (self.w - face, at + mid), "aft": (at - mid, self.h - face)}[edge]
        return {"x": round(x, 3), "y": round(y, 3), "rot": FACE[edge], "side": "front"}

    def clash(self, key, edge, at):
        """The block's outline there, and what it hits: {part: (mm to move it, easy to move)}."""
        k = (key, edge, at)
        if k not in self.seen:
            s, p = self.shape[key], self.spot(key, edge, at)
            body, pins, hit = placer.box(s["court"], p), [placer.box(q, p) for q in s["pads"]], {}
            for mine, others in (([body], self.front), (pins, self.back)):
                for ref, small, b in others:
                    for m in mine:
                        if placer.hit(m, b):
                            far = min(m[2] - b[0], b[2] - m[0], m[3] - b[1], b[3] - m[1])
                            far = max(far, hit[ref][0] if ref in hit else 0)
                            hit[ref] = (round(far + 0.04, 1), small or far <= SHIFT)
            for ref, x, y, r in self.holes:
                near = math.hypot(x - min(max(x, body[0]), body[2]), y - min(max(y, body[1]), body[3]))
                if near < r - placer.EPS:
                    hit[ref] = (round(r - near, 1), False)
            self.seen[k] = (body, hit)
        return self.seen[k]

    def side(self, edge, key):
        """The best place along one side: nothing in the way if possible, and close to the aft end."""
        c, hi = self.shape[key]["court"], self.h - 6.0
        half = (c[2] - c[0]) / 2
        spots = [round(hi - half - i * STEP, 3) for i in range(max(1, int((REACH - 2 * half) / STEP) + 1))]
        cost = lambda at: sum((5 if easy else 200) + 10 * far for far, easy in self.clash(key, edge, at)[1].values())
        return min(spots, key=cost)

    def arrange(self, picks):
        out = {}
        for r in ROLES:
            edge, key = r["edge"], f"{picks[r['id']]}-{r['ways']}"
            at = self.w / 2 if edge == "aft" else self.side(edge, key)
            body, hit = self.clash(key, edge, at)
            wide = body[2] - body[0] - 1.0 if edge == "aft" else 0
            out[r["id"]] = {**self.spot(key, edge, at), "block": key,
                            "wide": round(wide, 1) if wide > self.w else None,
                            "blocked": {k: v[0] for k, v in sorted(hit.items()) if not v[1]},
                            "move": {k: v[0] for k, v in sorted(hit.items()) if v[1]}}
        return out

    def options(self, picks):
        """For every connector and every size: fits, fits after moving small parts, or doesn't fit."""
        out = {}
        for r in ROLES:
            out[r["id"]] = {}
            for b in BLOCKS:
                if r["ways"] in b["ways"]:
                    m = self.arrange({**picks, r["id"]: b["key"]})[r["id"]]
                    weak = b["amps"] is not None and b["amps"] < r["need"]
                    out[r["id"]][b["key"]] = ("weak" if weak else "no" if m["blocked"] or m["wide"]
                                              else "nudge" if m["move"] else "yes")
        return out


def on_board():
    return {r["id"]: r["now"] for r in ROLES}


def chosen(layout):
    """What was saved, or what is on the board for anything missing or no longer offered."""
    saved = layout.get("terminals") or {}
    return {r["id"]: saved[r["id"]] if saved.get(r["id"]) in BLOCK and r["ways"] in BLOCK[saved[r["id"]]]["ways"] else r["now"]
            for r in ROLES}


def valid(picks):
    for r in ROLES:
        b = BLOCK.get(picks.get(r["id"]))
        if b is None or r["ways"] not in b["ways"]:
            raise ValueError(f"There is no such size for {r['name']}.")
    return {r["id"]: picks[r["id"]] for r in ROLES}


def draw():
    import pcbnew
    mm, MM = pcbnew.ToMM, pcbnew.FromMM
    lib = os.path.join(os.path.dirname(os.path.dirname(pcbnew.__file__)), "")
    for up in range(8):                                   # KiCad's library sits a few folders above its Python
        lib = os.path.dirname(lib)
        if os.path.isdir(os.path.join(lib, "SharedSupport", "footprints")):
            break
    lib = os.path.join(lib, "SharedSupport", "footprints")
    shape, prints = {}, {}
    for b in BLOCKS:
        for n in b["ways"]:
            folder, name = b["fp"].format(n=n).split(":")
            fp = pcbnew.FootprintLoad(os.path.join(lib, folder + ".pretty"), name)
            if fp is None:
                sys.exit(f"KiCad's library has no footprint {folder}:{name}")
            fp.SetFPID(pcbnew.LIB_ID(folder, name))
            court = None
            for g in fp.GraphicalItems():
                if g.GetLayer() == pcbnew.F_CrtYd:
                    box = g.GetBoundingBox()
                    if court is None:
                        court = box
                    else:
                        court.Merge(box)
            rect = lambda r: [round(mm(v), 3) for v in (r.GetLeft(), r.GetTop(), r.GetRight(), r.GetBottom())]
            shape[f"{b['key']}-{n}"] = {"court": rect(court), "pads": [rect(p.GetBoundingBox()) for p in fp.Pads()]}
            prints[f"{b['key']}-{n}"] = (fp, b)
    with open(SHAPES, "w") as f:
        f.write("{\n" + ",\n".join(f'"{k}":{json.dumps(v, separators=(",", ":"))}' for k, v in shape.items()) + "\n}\n")

    board, places = pcbnew.NewBoard(PLATE), plate(shape)
    board.GetDesignSettings().SetBoardThickness(MM(1.6))

    def text(s, x, y, size, right=False):
        t = pcbnew.PCB_TEXT(board)
        t.SetText(s), t.SetLayer(pcbnew.F_SilkS), t.SetPosition(pcbnew.VECTOR2I(MM(x), MM(y)))
        t.SetTextSize(pcbnew.VECTOR2I(MM(size), MM(size))), t.SetTextThickness(MM(size * 0.15))
        t.SetHorizJustify(pcbnew.GR_TEXT_H_ALIGN_RIGHT if right else pcbnew.GR_TEXT_H_ALIGN_LEFT)
        board.Add(t)

    bottom = 0
    for key, (x, y) in places.items():
        fp, b = prints[key]
        fp.SetReference(key), fp.SetValue(b["name"])
        fp.Reference().SetVisible(False), fp.Value().SetVisible(False)
        fp.SetPosition(pcbnew.VECTOR2I(MM(x), MM(y)))
        board.Add(fp)
        c = shape[key]["court"]
        bottom = max(bottom, y + c[3])
        if key.endswith("-4"):
            mid = y + (c[1] + c[3]) / 2
            text(b["name"].split(",  ")[0].replace(", wires at 45°", "").replace("Barrier strip ", ""), x + c[0] - 2, mid - 1.6, 1.6, True)
            text(f"{b['pitch']:g} mm" + ("  (on the board)" if b["key"] == "MPT254" else ""), x + c[0] - 2, mid + 1.4, 1.6, True)
    edge = pcbnew.PCB_SHAPE(board, pcbnew.SHAPE_T_RECT)
    edge.SetStart(pcbnew.VECTOR2I(0, 0)), edge.SetEnd(pcbnew.VECTOR2I(MM(PLATE_W), MM(round(bottom + 6))))
    edge.SetLayer(pcbnew.Edge_Cuts), edge.SetWidth(MM(0.1))
    board.Add(edge)
    pcbnew.SaveBoard(PLATE, board)
    print(f"{len(places)} blocks -> {os.path.basename(SHAPES)}, {os.path.basename(PLATE)}")


if __name__ == "__main__":
    draw()
    sys.stdout.flush()
    os._exit(0)      # KiCad's module can crash while Python shuts down, after everything is written
