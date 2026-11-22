"""spacenav-viewer: the flight log viewer.

A native window (Qt WebEngine) showing the viewer's web front end, which
the local server in server.py feeds with decoded logs. With --browser it
runs the same front end in your normal web browser instead.

    spacenav-viewer                       the log library
    spacenav-viewer FLT00025.BIN          open a log right away
    spacenav-viewer --browser [FILE]      use the web browser instead of a window
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
import urllib.parse
import webbrowser
from pathlib import Path

from .server import VERSION, ViewerServer

LOG_FILTER = "Flight logs (*.BIN *.bin *.TXT *.txt);;All files (*)"


def _browser_main(args) -> int:
    server = ViewerServer(None, args.port).start()
    url = server.url + (("&open=" + urllib.parse.quote(str(Path(args.file).resolve()))) if args.file else "")
    print(f"SpaceNav log viewer {VERSION}: {url}")
    print("Press Ctrl+C to stop.")
    if not args.no_open:
        webbrowser.open(url)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        server.stop()
    return 0


def _qt_main(args) -> int:
    os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--enable-gpu-rasterization --ignore-gpu-blocklist")
    from PySide6.QtCore import QEvent, QObject, Qt, QTimer, QUrl, Signal, Slot
    from PySide6.QtGui import QAction, QColor, QIcon, QKeySequence
    from PySide6.QtWebEngineCore import QWebEngineDownloadRequest, QWebEnginePage, QWebEngineProfile, QWebEngineSettings
    from PySide6.QtWebEngineWidgets import QWebEngineView
    from PySide6.QtWidgets import QApplication, QFileDialog, QMainWindow


    QApplication.setAttribute(Qt.AA_ShareOpenGLContexts)
    app = QApplication(sys.argv[:1])
    app.setApplicationName("SpaceNav Flight Viewer")
    app.setOrganizationName("SpaceNav")
    icon_path = Path(__file__).resolve().parent / "web" / "img" / "icon.png"
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))

    class Dialogs(QObject):
        """Runs file dialogs on the GUI thread for the server's threads."""
        request = Signal(str, object, object)

        def __init__(self, window_getter):
            super().__init__()
            self.window = window_getter
            self.request.connect(self._run, Qt.QueuedConnection)

        @Slot(str, object, object)
        def _run(self, kind, arg, box):
            w = self.window()
            try:
                if kind == "open":
                    path, _ = QFileDialog.getOpenFileName(w, "Open a flight log", arg or str(Path.home()), LOG_FILTER)
                elif kind == "save":
                    sug, filters = arg
                    path, _ = QFileDialog.getSaveFileName(w, "Save as", sug or str(Path.home()),
                                                          filters or "All files (*)")
                else:
                    path = QFileDialog.getExistingDirectory(w, "Choose a folder", arg or str(Path.home()))
            finally:
                pass
            box["path"] = path or None
            box["event"].set()

        def _ask(self, kind, arg):
            box = {"event": threading.Event(), "path": None}
            self.request.emit(kind, arg, box)
            box["event"].wait()
            return box["path"]

        def open_file(self, start):
            return self._ask("open", start)

        def save_file(self, suggested, filters):
            return self._ask("save", (suggested, filters))

        def pick_folder(self, start):
            return self._ask("folder", start)

    win_ref = {}
    dialogs = Dialogs(lambda: win_ref.get("w"))
    server = ViewerServer(dialogs, args.port).start()

    # An in-memory profile: the viewer keeps its settings in the server's
    # settings file, and a disk profile can't be shared by two open windows
    # (the second one then fails to run its scripts).
    profile = QWebEngineProfile(app)
    profile.setHttpCacheType(QWebEngineProfile.HttpCacheType.MemoryHttpCache)

    class Page(QWebEnginePage):
        def javaScriptConsoleMessage(self, level, message, line, source):
            if os.environ.get("SPACENAV_VIEWER_DEBUG") or level == QWebEnginePage.JavaScriptConsoleMessageLevel.ErrorMessageLevel:
                sys.stderr.write(f"js: {message} ({Path(source).name}:{line})\n")

    class Window(QMainWindow):
        def __init__(self):
            super().__init__()
            self.setWindowTitle("SpaceNav Flight Viewer")
            self.resize(1680, 1020)
            self.view = QWebEngineView(self)
            self.page = Page(profile, self.view)
            self.page.setBackgroundColor(QColor("#05070f"))
            self.view.setPage(self.page)
            s = self.page.settings()
            for attr in (QWebEngineSettings.WebGLEnabled, QWebEngineSettings.Accelerated2dCanvasEnabled,
                         QWebEngineSettings.LocalStorageEnabled, QWebEngineSettings.FullScreenSupportEnabled):
                s.setAttribute(attr, True)
            self.setCentralWidget(self.view)
            self._menus()
            url = server.url
            if args.file:
                url += "&open=" + urllib.parse.quote(str(Path(args.file).resolve()))
            if args.url_args:
                url += "&" + args.url_args
            self.view.load(QUrl(url))
            self.view.setAcceptDrops(True)
            QTimer.singleShot(0, self._hook_drops)

        def _hook_drops(self):
            proxy = self.view.focusProxy()
            if proxy is not None:
                proxy.installEventFilter(self)
            self.view.installEventFilter(self)

        def eventFilter(self, obj, ev):
            t = ev.type()
            if t in (QEvent.DragEnter, QEvent.DragMove) and ev.mimeData().hasUrls():
                if any(u.isLocalFile() for u in ev.mimeData().urls()):
                    ev.acceptProposedAction()
                    self.js("viewer.command('drag-over')")
                    return True
            if t == QEvent.DragLeave:
                self.js("viewer.command('drag-leave')")
            if t == QEvent.Drop and ev.mimeData().hasUrls():
                files = [u.toLocalFile() for u in ev.mimeData().urls() if u.isLocalFile()]
                if files:
                    ev.acceptProposedAction()
                    self.js(f"viewer.command('open-path', {json.dumps(files[0])})")
                    return True
            return super().eventFilter(obj, ev)

        def js(self, code):
            self.page.runJavaScript(f"window.viewer && {code}")

        def _menus(self):
            mb = self.menuBar()
            def add(menu, text, cmd, key=None):
                a = QAction(text, self)
                if key:
                    a.setShortcut(QKeySequence(key))
                a.triggered.connect(lambda: self.js(f"viewer.command({json.dumps(cmd)})"))
                menu.addAction(a)
                return a
            f = mb.addMenu("&File")
            add(f, "Open Log…", "open", QKeySequence.Open)
            add(f, "Library", "library", "Ctrl+L")
            f.addSeparator()
            add(f, "Trim / Export…", "export", "Ctrl+E")
            add(f, "Save 3D View as Image", "snapshot", "Ctrl+Shift+S")
            add(f, "Reveal Log in Finder" if sys.platform == "darwin" else "Show Log in Folder", "reveal")
            v = mb.addMenu("&View")
            add(v, "3D + Charts", "layout-split", "Ctrl+1")
            add(v, "3D Only", "layout-3d", "Ctrl+2")
            add(v, "Charts Only", "layout-charts", "Ctrl+3")
            v.addSeparator()
            add(v, "Zoom Charts to Flight", "zoom-flight", "Ctrl+F")
            add(v, "Zoom Charts to Whole Log", "zoom-all", "Ctrl+0")
            v.addSeparator()
            add(v, "Settings…", "settings", "Ctrl+,")
            fs = QAction("Enter Full Screen", self)
            fs.setShortcut(QKeySequence.FullScreen)
            fs.triggered.connect(lambda: self.showNormal() if self.isFullScreen() else self.showFullScreen())
            v.addAction(fs)
            p = mb.addMenu("&Playback")
            add(p, "Play / Pause", "play-toggle", "Ctrl+P")
            add(p, "Go to Launch", "goto-launch", "Ctrl+Shift+L")
            add(p, "Go to Apogee", "goto-apogee", "Ctrl+Shift+A")
            add(p, "Go to Landing", "goto-landing", "Ctrl+Shift+D")
            dev = mb.addMenu("&Help")
            a = QAction("Developer Tools", self)
            a.setShortcut(QKeySequence("Ctrl+Alt+I"))
            a.triggered.connect(self._devtools)
            dev.addAction(a)
            add(dev, "Keyboard Shortcuts", "shortcuts", "Ctrl+/")

        def _devtools(self):
            self._dev = QWebEngineView()
            self._dev.setWindowTitle("Viewer developer tools")
            self._dev.resize(1100, 700)
            self.page.setDevToolsPage(self._dev.page())
            self._dev.show()

    def on_download(req: QWebEngineDownloadRequest):
        w = win_ref.get("w")
        suggested = str(Path(req.downloadDirectory()) / req.downloadFileName())
        path, _ = QFileDialog.getSaveFileName(w, "Save", suggested)
        if not path:
            req.cancel()
            return
        req.setDownloadDirectory(str(Path(path).parent))
        req.setDownloadFileName(Path(path).name)
        req.accept()
        req.isFinishedChanged.connect(lambda: w and w.js(
            f"viewer.command('downloaded', {json.dumps(path)})") if req.isFinished() else None)

    profile.downloadRequested.connect(on_download)

    w = Window()
    win_ref["w"] = w
    if args.size:
        sw, sh = (int(x) for x in args.size.lower().split("x"))
        w.resize(sw, sh)
    w.show()
    if args.screenshot:
        # Test aid: grab the window once the front end says it's ready.
        def grab():
            w.view.grab().save(args.screenshot)
            app.quit()
        QTimer.singleShot(int(args.screenshot_delay * 1000), grab)
    rc = app.exec()
    server.stop()
    return rc


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="spacenav-viewer",
                                 description="SpaceNav flight log viewer: 3D flight path, playback, charts, trimming.")
    ap.add_argument("file", nargs="?", help="a log to open right away (.BIN or .TXT)")
    ap.add_argument("--browser", action="store_true", help="show the viewer in your web browser instead of a window")
    ap.add_argument("--no-open", action="store_true", help="with --browser: only print the address")
    ap.add_argument("--port", type=int, default=0, help="local port for the viewer's server (default: any free one)")
    ap.add_argument("--screenshot", help=argparse.SUPPRESS)
    ap.add_argument("--screenshot-delay", type=float, default=12.0, help=argparse.SUPPRESS)
    ap.add_argument("--url-args", help=argparse.SUPPRESS)   # test aid: e.g. "at=12&cam=chase"
    ap.add_argument("--size", help=argparse.SUPPRESS)       # test aid: window size WxH
    args = ap.parse_args(argv)
    if args.file and not Path(args.file).is_file():
        ap.error(f"no such file: {args.file}")
    if args.browser:
        return _browser_main(args)
    try:
        import PySide6.QtWebEngineWidgets  # noqa: F401
    except ImportError:
        print("The desktop window needs PySide6 with Qt WebEngine "
              "(pip install -e \"ground[gui]\"). Opening in your browser instead.", file=sys.stderr)
        return _browser_main(args)
    return _qt_main(args)


if __name__ == "__main__":
    sys.exit(main())
