"""KiCad side of the layout tool. Run it with KiCad's own Python, which has the pcbnew module.

    board.py geometry   footprint outlines and pads  -> tool/geometry.json
    board.py apply      layout.json                  -> SpaceNav_V2.kicad_pcb
    board.py read       SpaceNav_V2.kicad_pcb        -> layout.json (positions only)
    board.py strip      the board without its battery and e-match connectors -> view3d/board.kicad_pcb

`apply` moves the parts that are already on the board and adds the missing ones. It leaves
everything else in the file alone, so drawings, zones or tracks you add in KiCad survive.
Positions are footprint origins in millimetres from the board's top left corner, seen from the front.
"""
import json
import os
import sys

import pcbnew

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import parts

TOOL = os.path.dirname(os.path.abspath(__file__))
HERE = os.path.dirname(TOOL)
LIB = os.path.join(HERE, "SpaceNav_V2.pretty")
BOARD = os.path.join(HERE, "SpaceNav_V2.kicad_pcb")
LAYOUT = os.path.join(HERE, "layout.json")
GEOMETRY = os.path.join(TOOL, "geometry.json")
X0, Y0 = 100.0, 50.0          # where the board's top left corner sits on KiCad's sheet
OURS = "SpaceNav_V2 layout"   # group that holds the outline and the texts this script draws
mm, MM = pcbnew.ToMM, pcbnew.FromMM


def rect(b):
    return [round(mm(v), 3) for v in (b.GetLeft(), b.GetTop(), b.GetRight(), b.GetBottom())]


def geometry():
    out = {}
    for name in parts.FOOTPRINTS:
        fp = pcbnew.FootprintLoad(LIB, name)
        court, lines, both = None, [], False
        for g in fp.GraphicalItems():
            if isinstance(g, (pcbnew.PCB_TEXT, pcbnew.PCB_FIELD)):
                continue
            layer = g.GetLayer()
            both = both or layer == pcbnew.B_CrtYd
            if layer == pcbnew.F_CrtYd:
                b = g.GetBoundingBox()
                if court is None:
                    court = b
                else:
                    court.Merge(b)
            elif layer in (pcbnew.F_Fab, pcbnew.F_SilkS):
                kind, w = ("fab" if layer == pcbnew.F_Fab else "silk"), round(mm(g.GetWidth()), 2)
                shape = g.GetShape()
                if shape == pcbnew.SHAPE_T_CIRCLE:
                    c = g.GetCenter()
                    lines.append([kind, "c", round(mm(c.x), 2), round(mm(c.y), 2), round(mm(g.GetRadius()), 2), w])
                elif shape == pcbnew.SHAPE_T_RECT:
                    a, z = g.GetStart(), g.GetEnd()
                    x1, y1, x2, y2 = (round(mm(v), 2) for v in (a.x, a.y, z.x, z.y))
                    lines.append([kind, "p", [x1, y1, x2, y1, x2, y2, x1, y2, x1, y1], w])
                else:
                    poly = pcbnew.SHAPE_POLY_SET()
                    if shape == pcbnew.SHAPE_T_SEGMENT:
                        a, z = g.GetStart(), g.GetEnd()
                        lines.append([kind, "p", [round(mm(v), 2) for v in (a.x, a.y, z.x, z.y)], w])
                    elif shape == pcbnew.SHAPE_T_ARC:
                        a, m, z = g.GetStart(), g.GetArcMid(), g.GetEnd()
                        lines.append([kind, "p", [round(mm(v), 2) for v in (a.x, a.y, m.x, m.y, z.x, z.y)], w])
        pads = []
        for p in fp.Pads():
            c, s = p.GetPosition(), p.GetBoundingBox()
            through = p.GetAttribute() in (pcbnew.PAD_ATTRIB_PTH, pcbnew.PAD_ATTRIB_NPTH)
            on = "both" if through else ("back" if p.IsOnLayer(pcbnew.B_Cu) and not p.IsOnLayer(pcbnew.F_Cu) else "front")
            round_ = p.GetShape() in (pcbnew.PAD_SHAPE_CIRCLE, pcbnew.PAD_SHAPE_OVAL)
            pads.append([p.GetNumber(), on, *rect(s), int(round_)])
        out[name] = {"court": rect(court), "lines": lines, "pads": pads, **({"both": True} if both else {})}
    with open(GEOMETRY, "w") as f:
        f.write("{\n" + ",\n".join(f'"{k}":{json.dumps(v, separators=(",", ":"))}' for k, v in out.items()) + "\n}\n")
    print(f"{len(out)} footprints -> {os.path.relpath(GEOMETRY, HERE)}")


def place(fp, p):
    """Side first: flipping changes the angle, so the position and angle are set after it."""
    if fp.IsFlipped() != (p["side"] == "back"):
        fp.Flip(fp.GetPosition(), pcbnew.FLIP_DIRECTION_LEFT_RIGHT)
    fp.SetPosition(pcbnew.VECTOR2I(MM(X0 + p["x"]), MM(Y0 + p["y"])))
    fp.SetOrientationDegrees(p["rot"])


def outline(board, layout):
    """Redraw the board edge and the titles. They live in one group, so nothing else is touched."""
    for g in list(board.Groups()):
        if g.GetName() == OURS:
            for item in list(g.GetItems()):
                board.Remove(item)
            board.Remove(g)
    group = pcbnew.PCB_GROUP(board)
    group.SetName(OURS)
    board.Add(group)

    def add(item):
        board.Add(item)
        group.AddItem(item)

    w, h, r = layout["board"]["w"], layout["board"]["h"], layout["board"]["r"]
    pt = lambda x, y: pcbnew.VECTOR2I(MM(X0 + x), MM(Y0 + y))
    for a, z in (((r, 0), (w - r, 0)), ((w, r), (w, h - r)), ((w - r, h), (r, h)), ((0, h - r), (0, r))):
        s = pcbnew.PCB_SHAPE(board, pcbnew.SHAPE_T_SEGMENT)
        s.SetStart(pt(*a)), s.SetEnd(pt(*z)), s.SetLayer(pcbnew.Edge_Cuts), s.SetWidth(MM(0.1))
        add(s)
    k = r * (1 - 0.70710678)
    for a, m, z in (((0, r), (k, k), (r, 0)), ((w - r, 0), (w - k, k), (w, r)),
                    ((w, h - r), (w - k, h - k), (w - r, h)), ((r, h), (k, h - k), (0, h - r))):
        s = pcbnew.PCB_SHAPE(board, pcbnew.SHAPE_T_ARC)
        s.SetArcGeometry(pt(*a), pt(*m), pt(*z)), s.SetLayer(pcbnew.Edge_Cuts), s.SetWidth(MM(0.1))
        add(s)
    for t in layout.get("texts", []):
        s = pcbnew.PCB_TEXT(board)
        back = t["side"] == "back"
        s.SetText(t["text"]), s.SetLayer(pcbnew.B_SilkS if back else pcbnew.F_SilkS), s.SetMirrored(back)
        s.SetTextSize(pcbnew.VECTOR2I(MM(t["size"]), MM(t["size"]))), s.SetTextThickness(MM(t["size"] * 0.16))
        s.SetPosition(pt(t["x"], t["y"])), s.SetTextAngleDegrees(t.get("rot", 0))
        add(s)


def rules():
    """Design rules for a new project: what common 6-layer board makers accept, so KiCad's check stays useful."""
    path = BOARD.replace(".kicad_pcb", ".kicad_pro")
    pro = json.load(open(path))
    r = pro["board"]["design_settings"]["rules"]
    r.update(min_clearance=0.1, min_copper_edge_clearance=0.2, min_hole_clearance=0.15)
    for c in pro["net_settings"]["classes"]:
        c["clearance"] = 0.13
    with open(path, "w") as f:
        json.dump(pro, f, indent=2)
        f.write("\n")


def apply():
    layout = json.load(open(LAYOUT))
    table = parts.build()
    new = not os.path.exists(BOARD)
    board = pcbnew.NewBoard(BOARD) if new else pcbnew.LoadBoard(BOARD)
    if new:
        board.SetCopperLayerCount(6)
        board.GetDesignSettings().SetBoardThickness(MM(1.6))
    have = {f.GetReference(): f for f in board.GetFootprints()}
    added = moved = 0
    for ref, p in layout["parts"].items():
        info, fp = table[ref], have.get(ref)
        if fp is not None and str(fp.GetFPID().GetLibItemName()) != info["fp"]:
            board.Remove(fp)
            fp = None
        if fp is None:
            fp = pcbnew.FootprintLoad(LIB, info["fp"])
            fp.SetFPID(pcbnew.LIB_ID("SpaceNav_V2", info["fp"]))
            fp.SetReference(ref)
            fp.SetValue(info["value"] or info["name"])
            fp.SetLibDescription(info["name"])
            fp.Reference().SetVisible(False)
            fp.Value().SetVisible(False)
            board.Add(fp)
            added += 1
        else:
            moved += 1
        place(fp, p)
    gone = [f for r, f in have.items() if r not in layout["parts"] and r in table]
    for f in gone:
        board.Remove(f)
    outline(board, layout)
    pcbnew.SaveBoard(BOARD, board)
    if new:
        rules()
    print(f"{added} parts added, {moved} placed, {len(gone)} removed -> {os.path.basename(BOARD)}")


def read():
    layout = json.load(open(LAYOUT))
    board = pcbnew.LoadBoard(BOARD)
    changed = []
    for fp in board.GetFootprints():
        p = layout["parts"].get(fp.GetReference())
        if p is None:
            continue
        at = fp.GetPosition()
        now = {"x": round(mm(at.x) - X0, 3), "y": round(mm(at.y) - Y0, 3),
               "rot": round(fp.GetOrientationDegrees() % 360, 1), "side": "back" if fp.IsFlipped() else "front"}
        if any(abs(now[k] - p[k]) > 0.002 for k in ("x", "y")) or (now["rot"] - p["rot"]) % 360 or now["side"] != p["side"]:
            changed.append(fp.GetReference())
            p.update(now)
    with open(LAYOUT, "w") as f:
        f.write(dump(layout))
    print(f"{len(changed)} parts moved in KiCad" + (": " + ", ".join(changed[:12]) if changed else ""))


def strip():
    """The /terminals page puts other connectors in their place."""
    import terminals
    board = pcbnew.LoadBoard(BOARD)
    gone = [f for f in board.GetFootprints() if f.GetReference() in terminals.REPLACED]
    gone += [t for t in board.GetDrawings() if isinstance(t, pcbnew.PCB_TEXT) and t.GetText() in ("MAIN BATTERY", "PYRO BATTERY")]
    for item in gone:
        board.Remove(item)
    os.makedirs(os.path.join(HERE, "view3d"), exist_ok=True)
    pcbnew.SaveBoard(os.path.join(HERE, "view3d", "board.kicad_pcb"), board)


def dump(layout):
    """One part per line, so a git diff shows what moved."""
    head = {k: v for k, v in layout.items() if k != "parts"}
    body = ",\n".join(f'  "{r}": {json.dumps(p)}' for r, p in layout["parts"].items())
    return json.dumps(head, indent=1, ensure_ascii=False)[:-2] + ',\n "parts": {\n' + body + "\n }\n}\n"


if __name__ == "__main__":
    {"geometry": geometry, "apply": apply, "read": read, "strip": strip}[sys.argv[1]]()
    # KiCad's module can crash while Python shuts down, after everything is written. Leave before that.
    sys.stdout.flush()
    os._exit(0)
