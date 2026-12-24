"""Build SpaceNav_V2.pretty and 3dmodels/ from KiCad's own library and the downloaded files.

Run with KiCad's Python (layout_tool.py --kicad-python prints its path):
    <kicad python> tool/make_library.py             everything
    <kicad python> tool/make_library.py NAME ...    only these footprints, and drop the ones no longer in parts.py
The pads are not redrawn. The only change to a downloaded footprint is its courtyard, the
rectangle KiCad and the layout tool use to find overlaps: it now covers the pads and the body.
"""
import os
import shutil
import sys

import pcbnew

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import parts

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB, MODELS, RAW = (os.path.join(HERE, d) for d in ("SpaceNav_V2.pretty", "3dmodels", "downloads"))
SHARE = "/Applications/KiCad/KiCad.app/Contents/SharedSupport"
MM = pcbnew.FromMM


def load(source):
    if ":" in source:
        lib, name = source.split(":", 1)
        return pcbnew.FootprintLoad(f"{SHARE}/footprints/{lib}.pretty", name)
    name = {"v1": "S1216F8"}.get(source, source.replace(".kicad_mod", ""))
    # FootprintLoad wants a library folder, so give each raw file one of its own
    tmp = os.path.join(RAW, "one.pretty")
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    shutil.copy(os.path.join(RAW, name + ".kicad_mod"), os.path.join(tmp, name + ".kicad_mod"))
    fp = pcbnew.FootprintLoad(tmp, name)
    shutil.rmtree(tmp)
    return fp


def model(fp, name, source):
    """Point the footprint at the model that belongs to it, keeping the download's own offset."""
    ms = fp.Models()
    if source is None:
        assert len(ms) == 1, name
        return ms[0].m_Filename
    m = pcbnew.FP_3DMODEL()   # a fresh one: ms[0] points into the list that is cleared below
    if len(ms):
        for field in ("m_Offset", "m_Rotation", "m_Scale"):
            old, now = getattr(ms[0], field), getattr(m, field)
            now.x, now.y, now.z = old.x, old.y, old.z
    if ":" in source:
        lib, model_name = source.split(":", 1)
        path = f"${{KICAD10_3DMODEL_DIR}}/{lib}.3dshapes/{model_name}.step"
        assert os.path.exists(path.replace("${KICAD10_3DMODEL_DIR}", f"{SHARE}/3dmodels")), path
    else:
        raw = os.path.join(RAW, source if source.endswith(".step") else source + ".step")
        shutil.copy(raw, os.path.join(MODELS, name + ".step"))
        path = f"${{KIPRJMOD}}/3dmodels/{name}.step"
    if name in PLACE:
        offset, rotation = PLACE[name]
        m.m_Offset.x, m.m_Offset.y, m.m_Offset.z = offset
        if rotation is not None:
            m.m_Rotation.x, m.m_Rotation.y, m.m_Rotation.z = rotation
    m.m_Filename, m.m_Show = path, True
    ms.clear()
    ms.push_back(m)
    return path


# Offset (mm, y up) and rotation (degrees) that seat a downloaded STEP model on its pads.
# Measured from the models' own extents and checked in a render; None keeps the download's rotation.
PLACE = {
    "ANNA-B412": ((0, 0, 0.25), None),
    "Button_PTS815": ((0, 0, 1.5), None),
    "Buzzer_CMT-8540S": ((0, 0, 1.51), (0, 0, 0)),
    "DMP3013SFV": ((0, 0.8, 0), None),
    "E22-400M30S": ((0, -1.41, 0), None),
    "MS621FE-FL11E": ((-1, -8.75, 0), (0, 0, -90)),
    "S1216F8": ((-6.1, 8, 0), (-90, 0, 90)),
    "TPS63070": ((0, 0.19, 0), None),
}


BODY = {"S1216F8": (12.2, 16.0)}   # body sizes from the datasheet, for footprints that don't draw one


def courtyard(fp, name, downloaded):
    """KiCad's footprints have a proper courtyard. Downloaded ones have none, or only the body's."""
    old = [i for i in fp.GraphicalItems() if i.GetLayer() == pcbnew.F_CrtYd]
    if old and not downloaded:
        return False
    boxes = [i.GetBoundingBox() for i in list(fp.Pads()) + old]
    edges = [(b.GetLeft(), b.GetTop(), b.GetRight(), b.GetBottom()) for b in boxes]
    if name in BODY:
        w, h = BODY[name]
        edges.append((MM(-w / 2), MM(-h / 2), MM(w / 2), MM(h / 2)))
    x1, y1, x2, y2 = (f(e[i] for e in edges) for i, f in enumerate((min, min, max, max)))
    for i in old:
        fp.Delete(i)
    gap = MM(0.2)
    r = pcbnew.PCB_SHAPE(fp, pcbnew.SHAPE_T_RECT)
    r.SetStart(pcbnew.VECTOR2I(x1 - gap, y1 - gap))
    r.SetEnd(pcbnew.VECTOR2I(x2 + gap, y2 + gap))
    r.SetLayer(pcbnew.F_CrtYd)
    r.SetWidth(MM(0.05))
    fp.Add(r)
    return True


def main():
    raw = {"v1": "S1216F8.kicad_mod"}
    chosen = {n: parts.FOOTPRINTS[n] for n in sys.argv[1:]} or parts.FOOTPRINTS
    need = {raw.get(s, s if "." in s else s + ext) for f, m, _ in chosen.values()
            for s, ext in ((f, ".kicad_mod"), (m, ".step")) if s and ":" not in s}
    missing = sorted(n for n in need if not os.path.exists(os.path.join(RAW, n)))
    if missing:   # stop before touching the library that is already there
        sys.exit("Nothing was changed. These files are missing from downloads/ (see README.md): " + ", ".join(missing))
    if chosen is parts.FOOTPRINTS:
        shutil.rmtree(LIB, ignore_errors=True)
    else:
        for f in os.listdir(LIB):
            if f[:-len(".kicad_mod")] not in parts.FOOTPRINTS:
                os.remove(os.path.join(LIB, f))
    io = pcbnew.PCB_IO_MGR.FindPlugin(pcbnew.PCB_IO_MGR.KICAD_SEXP)
    os.makedirs(LIB, exist_ok=True)
    os.makedirs(MODELS, exist_ok=True)
    for name, (source, model_source, note) in chosen.items():
        fp = load(source)
        assert fp, f"{name}: {source} not found"
        fp.SetFPID(pcbnew.LIB_ID("SpaceNav_V2", name))
        fp.SetReference("REF**")
        fp.SetValue(name)
        path = "no model" if name.startswith("Hole") else model(fp, name, model_source)
        added = courtyard(fp, name, ":" not in source)
        if note:
            fp.SetLibDescription(f"{fp.GetLibDescription()} ({note})".strip())
        io.FootprintSave(LIB, fp)
        print(f"{name:26} {os.path.basename(path):55} {'courtyard set' if added else ''}")


if __name__ == "__main__":
    main()
