#!/usr/bin/env python3
"""Drag-and-drop layout tool for the SpaceNav V2 board.

    double-click "Layout tool.command", or run: python3 hardware/SpaceNav_V2/tool/layout_tool.py

Opens a page in the browser. Saving there writes layout.json and SpaceNav_V2.kicad_pcb.
Needs Python 3.9 or newer and KiCad 10, nothing else. It only listens on this computer.
"""
import argparse
import glob
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import urllib.parse
import webbrowser

TOOL = os.path.dirname(os.path.abspath(__file__))
HERE = os.path.dirname(TOOL)
sys.path.insert(0, TOOL)
sys.dont_write_bytecode = True
import parts
import placer
import terminals

APP = os.environ.get("KICAD_APP", "/Applications/KiCad/KiCad.app")
CLI = APP + "/Contents/MacOS/kicad-cli"
BOARD = os.path.join(HERE, "SpaceNav_V2.kicad_pcb")
VIEWS = {
    "front": ["--side", "top"],
    "back": ["--side", "bottom"],
    "front-angle": ["--side", "top", "--perspective", "--rotate", "-45,0,35", "--zoom", "0.85"],
    "back-angle": ["--side", "bottom", "--perspective", "--rotate", "-45,0,35", "--zoom", "0.85"],
}
kicad = threading.Lock()   # one KiCad job at a time
VIEW = os.path.join(HERE, "view3d")
# The 3D files for /terminals. Separate, so KiCad can make them at the same time.
MODELS = {
    "blocks": (terminals.PLATE, "0x0mm", ["--no-board-body"]),
    "board": ("strip", "100x50mm", ["--no-components", "--include-silkscreen", "--include-soldermask", "--include-pads"]),
    "chips": ("strip", "100x50mm", ["--no-board-body", "--component-filter", "U*"]),
    "rest": ("strip", "100x50mm", ["--no-board-body", "--component-filter", "B*,C*,D*,J*,L*,Q*,R*,S*,Y*"]),
}
busy = {name: threading.Lock() for name in (*MODELS, "strip")}


def kicad_python():
    found = sorted(glob.glob(APP + "/Contents/Frameworks/Python.framework/Versions/3*/bin/python3"))
    if not found:
        raise RuntimeError(f"KiCad 10 was not found at {APP}. Set KICAD_APP to where it is installed.")
    return found[-1]


def run(args):
    r = subprocess.run(args, capture_output=True, text=True, timeout=120, cwd=HERE)
    if r.returncode:
        noise = ("wxApp", "swig/python detected")
        said = [s for s in (r.stderr or r.stdout).splitlines() if s.strip() and not any(n in s for n in noise)]
        raise RuntimeError("KiCad reported: " + said[-1] if said else "KiCad stopped without a message.")
    return r.stdout.strip()


def open_in_kicad():
    return os.path.exists(os.path.join(HERE, "~SpaceNav_V2.kicad_pcb.lck"))


def load():
    with open(placer.LAYOUT, encoding="utf-8") as f:
        return json.load(f)


def valid(layout):
    """Refuse anything that would break the file: unknown parts, missing numbers, absurd sizes."""
    b = layout["board"]
    if not (10 <= b["w"] <= 300 and 10 <= b["h"] <= 300 and 0 <= b["r"] <= 20):
        raise ValueError("The board size is out of range.")
    if set(layout["parts"]) != set(placer.TABLE):
        raise ValueError("The list of parts does not match parts.py. Restart the tool.")
    for ref, p in layout["parts"].items():
        if p["side"] not in ("front", "back") or not all(isinstance(p[k], (int, float)) for k in ("x", "y", "rot")):
            raise ValueError(f"{ref} has no valid position.")
    return layout


def save(layout):
    text = placer.dump(valid(layout))
    fd, tmp = tempfile.mkstemp(dir=HERE, prefix=".layout-")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, placer.LAYOUT)   # never leaves half a file behind


def state():
    return {
        "layout": load(), "geometry": placer.GEO, "keepout": placer.KEEPOUT, "edge": parts.EDGE,
        "groups": parts.GROUPS, "apart": parts.APART, "parts": placer.TABLE,
    }


def board(job):
    said = run([kicad_python(), "-B", os.path.join(TOOL, "board.py"), job])
    return said.splitlines()[-1] if said else ""


def newer(path, *sources):
    return os.path.exists(path) and all(os.path.getmtime(path) >= os.path.getmtime(s) for s in sources)


def model(name):
    """A 3D file for the browser, made by KiCad when the board has changed since the last one."""
    source, origin, options = MODELS[name]
    if source == "strip":
        source = os.path.join(VIEW, "board.kicad_pcb")
        with busy["strip"]:
            if not newer(source, BOARD, os.path.join(TOOL, "terminals.py")):
                with kicad:
                    board("strip")
    out = os.path.join(VIEW, name + ".glb")
    with busy[name]:
        if not newer(out, source):
            os.makedirs(VIEW, exist_ok=True)
            made = os.path.join(VIEW, "." + name + ".glb")
            run([CLI, "pcb", "export", "glb", "--force", *options, "--user-origin", origin,
                 "-D", "KIPRJMOD=" + HERE, "-o", made, source])
            os.replace(made, out)
        with open(out, "rb") as f:
            return f.read()


def terminal_state(picks=None):
    layout = load()
    arranger = terminals.Arranger(layout)
    picks = terminals.valid(picks) if picks else terminals.chosen(layout)
    return {"picks": picks, "places": arranger.arrange(picks), "options": arranger.options(picks)}


def post(path, data):
    if path == "/terminals/arrange":
        return terminal_state(data["picks"])
    if path == "/terminals/save":
        with kicad:
            layout = load()
            layout["terminals"] = terminals.valid(data["picks"])
            save(layout)
        return {"picks": layout["terminals"]}
    if path == "/save":
        with kicad:
            data["layout"].setdefault("terminals", load().get("terminals"))   # chosen on the other page
            if not data["layout"]["terminals"]:
                del data["layout"]["terminals"]
            save(data["layout"])
            said = board("apply")
        return {"said": said, "open": open_in_kicad()}
    if path == "/read":
        with kicad:
            said = board("read")
        return {"said": said, "layout": load()}
    if path == "/tidy":
        layout = valid(data["layout"])
        return {"failed": placer.tidy(layout, data.get("only")), "layout": layout}
    if path == "/start":
        return {"layout": placer.start()}
    raise KeyError(path)


def picture(view):
    size = ("1500", "1200") if "angle" in view else ("1500", "1400")
    with kicad, tempfile.TemporaryDirectory() as folder:
        out = os.path.join(folder, "view.png")
        run([CLI, "pcb", "render", *VIEWS[view], "--quality", "basic", "--background", "transparent",
             "-w", size[0], "--height", size[1], "-o", out, BOARD])
        with open(out, "rb") as f:
            return f.read()


class Handler(http.server.BaseHTTPRequestHandler):
    def local(self):
        """Only pages this tool served may talk to it, so no other website can reach the files."""
        here = self.headers.get("Host", "")
        origin = self.headers.get("Origin")
        return here.rsplit(":", 1)[0] in ("127.0.0.1", "localhost") and origin in (None, f"http://{here}")

    def answer(self, code, body, kind="application/json"):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        try:
            if not self.local():
                self.answer(403, {"error": "This request did not come from the layout tool."})
            elif url.path == "/":
                with open(os.path.join(TOOL, "layout_tool.html"), "rb") as f:
                    self.answer(200, f.read(), "text/html; charset=utf-8")
            elif url.path in ("/terminals", "/three.min.js"):
                name, kind = {"/terminals": ("terminals.html", "text/html"), "/three.min.js": ("three.min.js", "text/javascript")}[url.path]
                with open(os.path.join(TOOL, name), "rb") as f:
                    self.answer(200, f.read(), kind + "; charset=utf-8")
            elif url.path == "/terminals/state":
                shape = terminals.shapes()
                self.answer(200, {**terminal_state(), "blocks": terminals.BLOCKS, "kinds": terminals.KINDS, "roles": terminals.ROLES,
                                  "best": terminals.recommended(), "shapes": {k: v["court"] for k, v in shape.items()},
                                  "plate": terminals.plate(shape), "wide": terminals.PLATE_W, "names": {r: t["name"] for r, t in placer.TABLE.items()},
                                  "board": load()["board"], "saved": bool(load().get("terminals"))})
            elif url.path == "/terminals/model":
                self.answer(200, model(urllib.parse.parse_qs(url.query)["name"][0]), "model/gltf-binary")
            elif url.path == "/state":
                self.answer(200, state())
            elif url.path == "/picture":
                self.answer(200, picture(urllib.parse.parse_qs(url.query)["view"][0]), "image/png")
            else:
                self.answer(404, {"error": "There is no such page."})
        except Exception as e:
            self.answer(500, {"error": str(e)})

    def do_POST(self):
        try:
            if not self.local() or self.headers.get("Content-Type") != "application/json":
                return self.answer(403, {"error": "This request did not come from the layout tool."})
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.answer(200, post(self.path, data))
        except Exception as e:
            self.answer(500, {"error": str(e)})

    def log_message(self, *_):
        pass


def main():
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    a.add_argument("--port", type=int, default=8642)
    a.add_argument("--no-browser", action="store_true", help="don't open the page")
    a.add_argument("--kicad-python", action="store_true", help="print the path of KiCad's Python and stop")
    a = a.parse_args()
    if a.kicad_python:
        return print(kicad_python())
    url = f"http://127.0.0.1:{a.port}"
    try:
        server = http.server.ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    except OSError:
        print(f"Port {a.port} is in use, so the tool is probably already running at {url}.\n"
              f"If something else uses that port, start the tool with --port {a.port + 1}.")
        return None if a.no_browser else webbrowser.open(url)
    print(f"SpaceNav V2 layout tool: {url}\nPress Ctrl+C here to stop it.", flush=True)
    if not a.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print()


if __name__ == "__main__":
    main()
