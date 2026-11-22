"""The log viewer's local HTTP server.

Serves the web front end (web/) and a small JSON/binary API on 127.0.0.1:

    GET  /api/hello                      version, whether native dialogs exist, settings
    GET  /api/library                    log files in the library folders, mounted boards, recents
    POST /api/open        {path}         start loading a log  -> {job}
    POST /api/upload?name=N  <bytes>     a dropped file (browser mode) -> {job}
    GET  /api/job/<id>                   progress of a load / export
    GET  /api/log/<id>/data              the decoded log (loader.pack)
    POST /api/summary     {path, summary}  remember what the analysis found (for the library)
    POST /api/export      {log, t0, t1, format, path}  trim/convert -> {job}
    POST /api/dialog/<open|save|folder>  native file dialogs (desktop window only)
    POST /api/reveal      {path}         show a file in Finder / Explorer
    POST /api/write       {path, data}   write a file the user picked with the save dialog
    GET|POST /api/settings               the viewer's settings (~/.spacenav/viewer/settings.json)
    GET  /tiles/<layer>/<z>/<x>/<y>      map tiles, fetched once and cached on disk

Every /api and /tiles request must carry the session token (X-Token header
or ?token=), and the Host header must be the loopback address, so web pages
in a browser can't read local files through the viewer.
"""

from __future__ import annotations

import base64
import json
import mimetypes
import os
import platform
import secrets
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import loader, trim

WEB_DIR = Path(__file__).resolve().parent / "web"
REPO_DATA = Path(__file__).resolve().parents[3] / "log_analyzer" / "data"
OLD_TILE_CACHE = Path(__file__).resolve().parents[3] / "log_analyzer" / ".tile_cache"
TILE_DIR = loader.VIEWER_HOME / "tiles"
SETTINGS_FILE = loader.VIEWER_HOME / "settings.json"
UPLOAD_DIR = loader.VIEWER_HOME / "uploads"
USER_AGENT = "SpaceNav-log-viewer/1.0"
VERSION = "1.0"
LOG_PATTERNS = ("FLT", "LOG")
LOG_SUFFIXES = (".BIN", ".TXT")
MAX_OPEN_LOGS = 3

TILE_LAYERS = {
    "satellite": ("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
                  "jpg"),
    "topo": ("https://tile.opentopomap.org/{z}/{x}/{y}.png", "png"),
    "osm": ("https://tile.openstreetmap.org/{z}/{x}/{y}.png", "png"),
    "terrain": ("https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png", "png"),
}

mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("image/svg+xml", ".svg")


class NativeDialogs:
    """Interface the desktop window implements; None in browser mode."""

    def open_file(self, start: str | None) -> str | None: ...
    def save_file(self, suggested: str, filters: str) -> str | None: ...
    def pick_folder(self, start: str | None) -> str | None: ...


class Job:
    def __init__(self, kind: str) -> None:
        self.id = secrets.token_hex(6)
        self.kind = kind
        self.stage = "Starting"
        self.frac = 0.0
        self.done = False
        self.error: str | None = None
        self.result: dict | None = None

    def progress(self, stage: str, frac: float) -> None:
        self.stage, self.frac = stage, frac

    def as_dict(self) -> dict:
        return {"id": self.id, "kind": self.kind, "stage": self.stage, "frac": round(self.frac, 3),
                "done": self.done, "error": self.error, "result": self.result}


class ViewerState:
    def __init__(self, native: NativeDialogs | None) -> None:
        self.native = native
        self.token = secrets.token_urlsafe(18)
        self.jobs: dict[str, Job] = {}
        self.logs: dict[str, loader.LogData] = {}
        self.blobs: dict[str, bytes] = {}
        self.writable: set[str] = set()      # paths the user chose in a save dialog
        self.lock = threading.Lock()
        self.settings_lock = threading.Lock()
        self.settings = self._read_settings()

    # settings
    def _read_settings(self) -> dict:
        try:
            return json.loads(SETTINGS_FILE.read_text())
        except (OSError, ValueError):
            return {}

    def save_settings(self, s: dict) -> None:
        with self.settings_lock:     # requests run in parallel threads
            self.settings = s
            SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
            tmp = SETTINGS_FILE.with_name(f"settings.{secrets.token_hex(4)}.tmp")
            tmp.write_text(json.dumps(s, indent=1))
            tmp.replace(SETTINGS_FILE)

    def add_recent(self, path: str) -> None:
        rec = [p for p in self.settings.get("recent", []) if p != path]
        rec.insert(0, path)
        self.settings["recent"] = rec[:12]
        try:
            self.save_settings(self.settings)
        except OSError:
            pass

    # loading
    def start_load(self, path: str) -> Job:
        job = Job("load")
        self.jobs[job.id] = job

        def run():
            try:
                log = loader.load(path, job.progress)
                log_id = secrets.token_hex(6)
                blob = loader.pack(log)
                with self.lock:
                    self.logs[log_id] = log
                    self.blobs[log_id] = blob
                    while len(self.logs) > MAX_OPEN_LOGS:
                        old = next(iter(self.logs))
                        self.logs.pop(old, None)
                        self.blobs.pop(old, None)
                self.add_recent(log.path)
                job.result = {"log": log_id, "name": log.name, "path": log.path, "bytes": len(blob),
                              "load_seconds": round(log.load_seconds, 3), "from_cache": log.from_cache}
            except Exception as exc:     # shown to the user in the front end
                traceback.print_exc()
                job.error = f"{type(exc).__name__}: {exc}"
            finally:
                job.done = True
                job.frac = 1.0

        threading.Thread(target=run, daemon=True, name=f"load-{job.id}").start()
        return job

    def start_export(self, log_id: str, t0: float, t1: float, fmt: str, out: str) -> Job:
        job = Job("export")
        self.jobs[job.id] = job
        log = self.logs.get(log_id)

        def run():
            try:
                if log is None:
                    raise trim.ExportError("the log isn't open any more; open it again")
                job.result = trim.export(log.path, out, t0, t1, fmt, job.progress)
            except Exception as exc:
                traceback.print_exc()
                job.error = str(exc) if isinstance(exc, trim.ExportError) else f"{type(exc).__name__}: {exc}"
            finally:
                job.done = True
                job.frac = 1.0

        threading.Thread(target=run, daemon=True, name=f"export-{job.id}").start()
        return job

    # library
    def library(self) -> dict:
        dirs = []
        if REPO_DATA.is_dir():
            dirs.append({"path": str(REPO_DATA), "label": "log_analyzer/data", "kind": "repo"})
        for d in self.settings.get("library_dirs", []):
            if Path(d).is_dir() and all(x["path"] != d for x in dirs):
                dirs.append({"path": d, "label": Path(d).name or d, "kind": "folder"})
        for vol in _mounted_boards():
            dirs.append({"path": vol, "label": Path(vol).name, "kind": "board"})
        seen, logs = set(), []
        for d in dirs:
            for f in _scan(Path(d["path"])):
                key = str(f.resolve())
                if key in seen:
                    continue
                seen.add(key)
                try:
                    info = loader.quick_info(f)
                except OSError:
                    continue
                info["dir"] = d["path"]
                info["source"] = d["kind"]
                logs.append(info)
        recent = []
        for p in self.settings.get("recent", []):
            if Path(p).exists():
                try:
                    info = loader.quick_info(p)
                    info["source"] = "recent"
                    recent.append(info)
                except OSError:
                    pass
        logs.sort(key=lambda i: i["mtime"], reverse=True)
        return {"dirs": dirs, "logs": logs, "recent": recent}


def _scan(d: Path) -> list[Path]:
    try:
        return [f for f in d.iterdir()
                if f.is_file() and f.suffix.upper() in LOG_SUFFIXES and not f.name.startswith(".")
                and (f.name.upper().startswith(LOG_PATTERNS) or f.suffix.upper() == ".BIN")]
    except OSError:
        return []


def _mounted_boards() -> list[str]:
    """Flight computers in CONFIG mode show up as USB drives holding FLT/LOG files."""
    roots = []
    if sys.platform == "darwin":
        roots = [Path("/Volumes")]
    elif sys.platform.startswith("linux"):
        roots = [Path("/media") / os.environ.get("USER", ""), Path("/run/media") / os.environ.get("USER", "")]
    out = []
    for r in roots:
        try:
            for v in r.iterdir():
                if v.is_dir() and any(f.suffix.upper() == ".BIN" and f.name.upper().startswith(LOG_PATTERNS)
                                      for f in _scan(v)):
                    out.append(str(v))
        except OSError:
            continue
    return out


def _fetch_tile(layer: str, z: int, x: int, y: int) -> tuple[bytes | None, str]:
    url_t, ext = TILE_LAYERS[layer]
    ctype = "image/jpeg" if ext == "jpg" else "image/png"
    path = TILE_DIR / layer / str(z) / str(x) / f"{y}.{ext}"
    miss = path.with_suffix(".miss")
    if path.exists():
        return path.read_bytes(), ctype
    if layer == "satellite":        # gps_map.py's cache, if it has the tile
        for old in (OLD_TILE_CACHE / "satellite" / str(z) / str(x) / f"{y}.jpg",
                    OLD_TILE_CACHE / "satellite" / str(z) / str(x) / f"{y}.png"):
            if old.exists():
                return old.read_bytes(), ctype
    if miss.exists() and time.time() - miss.stat().st_mtime < 7 * 86400:
        return None, ctype
    req = urllib.request.Request(url_t.format(z=z, x=x, y=y), headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=12) as r:
            data = r.read()
    except urllib.error.HTTPError as e:
        if e.code in (404, 400):
            path.parent.mkdir(parents=True, exist_ok=True)
            miss.touch()
        return None, ctype
    except (urllib.error.URLError, TimeoutError, OSError):
        return None, ctype
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part")
    tmp.write_bytes(data)
    tmp.replace(path)
    return data, ctype


def make_handler(state: ViewerState):
    class Handler(BaseHTTPRequestHandler):
        server_version = "SpaceNavViewer/" + VERSION
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):     # quiet
            if os.environ.get("SPACENAV_VIEWER_DEBUG"):
                sys.stderr.write("viewer: " + fmt % args + "\n")

        # ---- helpers
        def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, obj, code: int = 200) -> None:
            self._send(code, json.dumps(obj).encode(), "application/json")

        def _err(self, code: int, msg: str) -> None:
            self._json({"error": msg}, code)

        def _body(self) -> bytes:
            n = int(self.headers.get("Content-Length") or 0)
            return self.rfile.read(n) if n else b""

        def _authorised(self) -> bool:
            host = (self.headers.get("Host") or "").split(":")[0]
            if host not in ("127.0.0.1", "localhost", "[::1]"):
                return False
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            tok = self.headers.get("X-Token") or (q.get("token") or [""])[0]
            return secrets.compare_digest(tok, state.token)

        # ---- routing
        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            url = urllib.parse.urlsplit(self.path)
            p = url.path
            try:
                if p.startswith("/api/") or p.startswith("/tiles/"):
                    if not self._authorised():
                        return self._err(403, "forbidden")
                    return self._api_get(p)
                return self._static(p)
            except BrokenPipeError:
                pass
            except Exception as exc:
                traceback.print_exc()
                self._err(500, f"{type(exc).__name__}: {exc}")

        def do_POST(self):
            p = urllib.parse.urlsplit(self.path).path
            try:
                if not self._authorised():
                    return self._err(403, "forbidden")
                return self._api_post(p)
            except BrokenPipeError:
                pass
            except Exception as exc:
                traceback.print_exc()
                self._err(500, f"{type(exc).__name__}: {exc}")

        def _static(self, p: str) -> None:
            if p in ("", "/"):
                p = "/index.html"
            f = (WEB_DIR / p.lstrip("/")).resolve()
            if WEB_DIR not in f.parents or not f.is_file():
                return self._err(404, "not found")
            ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
            self._send(200, f.read_bytes(), ctype)

        def _api_get(self, p: str) -> None:
            parts = p.strip("/").split("/")
            if p == "/api/hello":
                return self._json({"version": VERSION, "native": state.native is not None,
                                   "platform": sys.platform, "python": platform.python_version(),
                                   "settings": state.settings, "home": str(Path.home())})
            if p == "/api/library":
                return self._json(state.library())
            if p == "/api/settings":
                return self._json(state.settings)
            if len(parts) == 3 and parts[1] == "job":
                job = state.jobs.get(parts[2])
                return self._json(job.as_dict()) if job else self._err(404, "no such job")
            if len(parts) == 4 and parts[1] == "log" and parts[3] == "data":
                blob = state.blobs.get(parts[2])
                if blob is None:
                    return self._err(404, "log not open")
                return self._send(200, blob, "application/octet-stream")
            if parts[0] == "tiles" and len(parts) == 5 and parts[1] in TILE_LAYERS:
                try:
                    z, x, y = int(parts[2]), int(parts[3]), int(parts[4].split(".")[0])
                except ValueError:
                    return self._err(400, "bad tile")
                if not (0 <= z <= 19 and 0 <= x < 2 ** z and 0 <= y < 2 ** z):
                    return self._err(400, "bad tile")
                data, ctype = _fetch_tile(parts[1], z, x, y)
                if data is None:
                    return self._err(404, "tile unavailable")
                return self._send(200, data, ctype, {"Cache-Control": "max-age=86400"})
            return self._err(404, "not found")

        def _api_post(self, p: str) -> None:
            if p == "/api/upload":
                q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
                name = Path((q.get("name") or ["upload.BIN"])[0]).name or "upload.BIN"
                UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
                dst = UPLOAD_DIR / name
                n = int(self.headers.get("Content-Length") or 0)
                with open(dst, "wb") as f:
                    left = n
                    while left > 0:
                        chunk = self.rfile.read(min(left, 1 << 20))
                        if not chunk:
                            break
                        f.write(chunk)
                        left -= len(chunk)
                return self._json(state.start_load(str(dst)).as_dict())
            body = self._body()
            req = json.loads(body or b"{}")
            if p == "/api/open":
                path = os.path.expanduser(req.get("path", ""))
                if not Path(path).is_file():
                    return self._err(404, f"no such file: {path}")
                return self._json(state.start_load(path).as_dict())
            if p == "/api/summary":
                loader.write_summary(req["path"], req.get("summary") or {})
                return self._json({"ok": True})
            if p == "/api/settings":
                state.save_settings(req)
                return self._json({"ok": True})
            if p == "/api/export":
                out = os.path.expanduser(req.get("path", ""))
                if not out:
                    return self._err(400, "no output path")
                job = state.start_export(req["log"], float(req["t0"]), float(req["t1"]),
                                         req.get("format", "same"), out)
                return self._json(job.as_dict())
            if p.startswith("/api/dialog/"):
                if state.native is None:
                    return self._err(501, "no native dialogs in browser mode")
                kind = p.rsplit("/", 1)[1]
                if kind == "open":
                    path = state.native.open_file(req.get("start"))
                elif kind == "save":
                    path = state.native.save_file(req.get("suggested", ""), req.get("filters", ""))
                    if path:
                        state.writable.add(os.path.abspath(path))
                elif kind == "folder":
                    path = state.native.pick_folder(req.get("start"))
                else:
                    return self._err(404, "no such dialog")
                return self._json({"path": path})
            if p == "/api/reveal":
                path = req.get("path", "")
                if Path(path).exists():
                    _reveal(path)
                return self._json({"ok": True})
            if p == "/api/write":
                path = os.path.abspath(os.path.expanduser(req.get("path", "")))
                if path not in state.writable:
                    return self._err(403, "pick the file with the save dialog first")
                data = base64.b64decode(req["base64"]) if "base64" in req else req.get("text", "").encode()
                Path(path).write_bytes(data)
                return self._json({"ok": True, "path": path, "size": len(data)})
            if p == "/api/library/add":
                d = req.get("path", "")
                if Path(d).is_dir():
                    dirs = state.settings.setdefault("library_dirs", [])
                    if d not in dirs:
                        dirs.append(d)
                        state.save_settings(state.settings)
                return self._json(state.library())
            if p == "/api/library/remove":
                d = req.get("path", "")
                state.settings["library_dirs"] = [x for x in state.settings.get("library_dirs", []) if x != d]
                state.save_settings(state.settings)
                return self._json(state.library())
            return self._err(404, "not found")

    return Handler


def _reveal(path: str) -> None:
    try:
        if sys.platform == "darwin":
            subprocess.Popen(["open", "-R", path])
        elif sys.platform.startswith("win"):
            subprocess.Popen(["explorer", "/select,", path])
        else:
            subprocess.Popen(["xdg-open", str(Path(path).parent)])
    except OSError:
        pass


class ViewerServer:
    def __init__(self, native: NativeDialogs | None = None, port: int = 0) -> None:
        self.state = ViewerState(native)
        self.httpd = ThreadingHTTPServer(("127.0.0.1", port), make_handler(self.state))
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True, name="viewer-http")

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/?token={self.state.token}"

    def start(self) -> "ViewerServer":
        self.thread.start()
        return self

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
