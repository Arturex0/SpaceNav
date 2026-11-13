"""The plot board: any number of plots for the selected vehicle, each its own
small dock that can be switched to another kind of plot, dragged next to,
above or onto (as a tab) another, floated out as a window, or closed.

The board is a QMainWindow nested inside the app's central area, so Qt's own
dock handling does the arranging and saveState()/restoreState() remember it.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QByteArray, QEvent, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (QApplication, QComboBox, QDockWidget, QHBoxLayout, QLabel, QMainWindow, QMenu,
                               QPushButton, QStackedLayout, QToolButton, QVBoxLayout, QWidget)

from ..model import AppModel, VehicleModel

pg.setConfigOptions(antialias=True)

# Curve colours by name, from the colour-blind-friendly Okabe-Ito palette:
# darker variants on a light background, lighter ones on a dark background.
BLUE, ORANGE, GREEN, RED, PURPLE, GREY = "blue", "orange", "green", "red", "purple", "grey"
PALETTES = {
    "light": {"blue": "#0072B2", "orange": "#E69F00", "green": "#009E73", "red": "#D55E00",
              "purple": "#CC79A7", "grey": "#8A8A8A"},
    "dark": {"blue": "#56B4E9", "orange": "#F0B030", "green": "#2FC79A", "red": "#FF7A3D",
             "purple": "#E39BC4", "grey": "#9A9A9A"},
}


@dataclass(frozen=True)
class Theme:
    """Plot colours that match the app's own (light or dark) palette."""
    dark: bool
    background: str
    foreground: str
    axis: str

    def color(self, name: str) -> str:
        return PALETTES["dark" if self.dark else "light"].get(name, name)

    @classmethod
    def current(cls) -> "Theme":
        pal = QApplication.palette()
        base = pal.color(QPalette.ColorRole.Base)
        text = pal.color(QPalette.ColorRole.Text)
        dark = base.lightness() < 128
        axis = QColor(text)
        axis.setAlpha(150)
        return cls(dark, base.name(), text.name(), axis.name(QColor.NameFormat.HexArgb))


class TimeAxis(pg.AxisItem):
    """Session time as a clock (m:ss, or h:mm:ss past an hour) with ticks
    on round time steps - never "ks"."""

    STEPS = (0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 10800, 21600,
             43200, 86400)

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.enableAutoSIPrefix(False)

    def tickSpacing(self, minVal, maxVal, size):
        span = maxVal - minVal
        if span <= 0 or size <= 0:
            return super().tickSpacing(minVal, maxVal, size)
        wanted = span * 80.0 / size                       # roughly one label per 80 px
        major = next((s for s in self.STEPS if s >= wanted), self.STEPS[-1])
        minor = max((s for s in self.STEPS if s <= major / 2 and (major / s) % 1 < 1e-9), default=major / 2)
        return [(major, 0), (minor, 0)]

    def tickStrings(self, values, scale, spacing):
        hours = any(abs(v) >= 3600 for v in values)
        out = []
        for v in values:
            sign = "-" if v < 0 else ""
            if spacing < 1:
                tenths = int(round(abs(v) * 10))
                whole, frac = divmod(tenths, 10)
            else:
                whole, frac = int(round(abs(v))), None
            h, rem = divmod(whole, 3600)
            m, sec = divmod(rem, 60)
            s = f"{sec:02d}" + (f".{frac}" if frac is not None else "")
            out.append(f"{sign}{h}:{m:02d}:{s}" if hours else f"{sign}{m + 60 * h}:{s}")
        return out


@dataclass(frozen=True)
class Curve:
    series: str          # a VehicleModel.series name
    label: str
    color: str


@dataclass(frozen=True)
class PlotKind:
    key: str
    title: str
    y_label: str = ""
    curves: tuple[Curve, ...] = ()
    refs: tuple[tuple[float, str], ...] = ()   # horizontal guide lines: (value, label)
    track: bool = False                        # latitude against longitude instead of against time


KINDS: dict[str, PlotKind] = {k.key: k for k in (
    PlotKind("signal", "Signal", "dB / dBm", (Curve("rssi", "RSSI (dBm)", BLUE), Curve("snr", "SNR (dB)", ORANGE),
                                              Curve("margin", "margin (dB)", GREEN))),
    PlotKind("margin", "Link margin", "dB", (Curve("margin", "margin", GREEN),),
             refs=((10.0, "comfortable"), (3.0, "marginal"), (0.0, "frames lost"))),
    PlotKind("rssi", "RSSI", "dBm", (Curve("rssi", "RSSI", BLUE),)),
    # One frame per plot, both sensors in each (GPS blue, baro red in both).
    PlotKind("altitude", "Altitude above pad", "m", (Curve("gps_agl", "GPS", BLUE),
                                                     Curve("baro_alt", "baro", RED))),
    PlotKind("altitude_msl", "Altitude above sea level", "m", (Curve("gps_alt", "GPS", BLUE),
                                                               Curve("baro_msl", "baro (+ pad GPS height)", RED))),
    PlotKind("motion", "Motion", "", (Curve("accel", "axial accel (g)", PURPLE),
                                      Curve("vel_z", "vertical speed (m/s)", GREEN))),
    PlotKind("accel", "Acceleration", "g", (Curve("accel", "axial", PURPLE),)),
    PlotKind("velocity", "Vertical speed", "m/s", (Curve("vel_z", "vertical speed", GREEN),)),
    PlotKind("battery", "Battery", "V", (Curve("battery", "battery", ORANGE),)),
    PlotKind("temperature", "Temperature", "°C", (Curve("temperature", "temperature", RED),)),
    PlotKind("track", "GPS track", track=True),
)}

DEFAULT_LAYOUT = ("signal", "altitude", "motion", "track")
MIN_PLOT_W, MIN_PLOT_H = 220, 150

# The time window choices: (label, seconds or None for everything).
WINDOWS = [("all", None), ("last 30 s", 30.0), ("last 2 min", 120.0), ("last 10 min", 600.0)]


class PlotView(QWidget):
    """One plot of one kind; refresh() redraws it from a vehicle's series."""

    def __init__(self, kind: PlotKind, theme: Theme | None = None) -> None:
        super().__init__()
        self.kind = kind
        t = self.theme = theme or Theme.current()
        self.applied_window: object = "unset"
        self.setMinimumSize(MIN_PLOT_W, MIN_PLOT_H)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        axes = {} if kind.track else {"bottom": TimeAxis(orientation="bottom")}
        self.widget = pg.PlotWidget(axisItems=axes, background=t.background)
        self.widget.setMinimumSize(0, 0)
        layout.addWidget(self.widget)
        p = self.plot = self.widget.getPlotItem()
        for name in ("left", "bottom"):
            ax = p.getAxis(name)
            ax.setPen(pg.mkPen(t.axis))
            ax.setTextPen(pg.mkPen(t.foreground))
        p.showGrid(x=True, y=True, alpha=0.25 if t.dark else 0.2)
        if kind.track:
            p.setLabel("bottom", "longitude °")
            p.setLabel("left", "latitude °")
            p.setAspectLocked(True)
            self.line = p.plot(pen=pg.mkPen(t.color(BLUE), width=2))
            self.last = p.plot(pen=None, symbol="o", symbolSize=10, symbolBrush=t.color(RED))
            self.curves = []
            return
        p.setLabel("bottom", "time since start")
        if kind.y_label:
            p.setLabel("left", kind.y_label)
        if len(kind.curves) > 1:
            legend_bg = QColor(t.background)
            legend_bg.setAlpha(170)
            p.addLegend(offset=(5, 5), labelTextColor=t.foreground, brush=legend_bg)
        self.curves = [(c.series, p.plot(pen=pg.mkPen(t.color(c.color), width=2), name=c.label)) for c in kind.curves]
        for value, label in kind.refs:
            p.addItem(pg.InfiniteLine(pos=value, angle=0, pen=pg.mkPen(t.color(GREY), style=Qt.PenStyle.DashLine),
                                      label=label, labelOpts={"position": 0.03, "color": t.color(GREY)}))

    def center(self) -> None:
        """Back to showing all of the data, and following new data again."""
        self.plot.enableAutoRange()
        self.applied_window = "unset"
        self.plot.autoRange()

    def clear(self) -> None:
        if self.kind.track:
            self.line.setData([], [])
            self.last.setData([], [])
        for _, curve in self.curves:
            curve.setData([], [])

    def refresh(self, v: VehicleModel, window: float | None) -> None:
        if self.kind.track:
            if v.track_lat:
                lon = np.fromiter(v.track_lon, float, len(v.track_lon))
                lat = np.fromiter(v.track_lat, float, len(v.track_lat))
                self.line.setData(lon, lat)
                self.last.setData(lon[-1:], lat[-1:])
            return
        # Every plot shows the same span, ending at the vehicle's newest
        # frame - not at each series' own newest point, which for e.g.
        # temperature (STATUS frames only) can be long ago.
        end = v.last_rel
        if window is not None and end is not None:
            # A scrolling window: the time axis always spans it, even where
            # a series has no points in it.
            self.plot.setXRange(max(0.0, end - window), max(window, end), padding=0)
        elif window is None and self.applied_window is not None:
            self.plot.enableAutoRange(axis="x")     # back to "all", once - then zooming is the user's
        self.applied_window = window
        for name, curve in self.curves:
            s = v.series[name]
            t = np.fromiter(s.t, float, len(s.t))
            y = np.fromiter(s.v, float, len(s.v))
            if window is not None and end is not None and len(t):
                first = int(np.searchsorted(t, end - window))
                t, y = t[first:], y[first:]
            curve.setData(t, y)


class TitleBar(QWidget):
    """A plot dock's title bar: drag it to move the plot, pick the plot kind,
    float it out or close it. Clicks on empty space are left to QDockWidget,
    which does the dragging and docking."""

    kind_chosen = Signal(str)
    close_clicked = Signal()
    float_clicked = Signal()
    center_clicked = Signal()

    def __init__(self, kind: str) -> None:
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(6, 2, 2, 2)
        grip = QLabel("⠿")
        grip.setToolTip("Drag to move this plot. Drop it on another plot's title to stack them as tabs.")
        grip.setStyleSheet(f"color: {GREY};")
        row.addWidget(grip)
        self.combo = QComboBox()
        # Narrow plots keep a usable (if shortened) title bar rather than
        # forcing the whole board wider.
        self.combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.combo.setMinimumContentsLength(7)
        for k in KINDS.values():
            self.combo.addItem(k.title, k.key)
        self.combo.setCurrentIndex(self.combo.findData(kind))
        self.combo.setToolTip("What this plot shows")
        self.combo.activated.connect(lambda i: self.kind_chosen.emit(self.combo.itemData(i)))
        row.addWidget(self.combo)
        row.addStretch()
        for text, tip, signal in (("⌖", "Center: show all the data and follow new data again", self.center_clicked),
                                  ("⧉", "Float this plot as its own window (double-click the title to dock it again)",
                                   self.float_clicked),
                                  ("✕", "Remove this plot", self.close_clicked)):
            b = QToolButton()
            b.setText(text)
            b.setToolTip(tip)
            b.setAutoRaise(True)
            b.clicked.connect(signal.emit)
            row.addWidget(b)

    def set_kind(self, kind: str) -> None:
        self.combo.setCurrentIndex(self.combo.findData(kind))


class PlotDock(QDockWidget):
    def __init__(self, name: str, kind: str, board: "PlotBoard") -> None:
        super().__init__(KINDS[kind].title, board)
        self.setObjectName(name)            # how saveState()/restoreState() know it
        self.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetMovable |
                         QDockWidget.DockWidgetFeature.DockWidgetFloatable)
        self.title_bar = TitleBar(kind)
        self.setTitleBarWidget(self.title_bar)
        self.title_bar.kind_chosen.connect(self.set_kind)
        self.title_bar.close_clicked.connect(lambda: board.remove_plot(self))
        self.title_bar.float_clicked.connect(lambda: self.setFloating(not self.isFloating()))
        self.title_bar.center_clicked.connect(lambda: self.view.center())
        self.view: PlotView | None = None
        self.set_kind(kind)

    @property
    def kind(self) -> str:
        return self.view.kind.key

    def set_kind(self, kind: str, *, rebuild: bool = False) -> None:
        if self.view is not None and self.view.kind.key == kind and not rebuild:
            return
        old = self.view
        self.view = PlotView(KINDS[kind])
        self.setWidget(self.view)
        self.setWindowTitle(KINDS[kind].title)      # the tab text when stacked
        self.title_bar.set_kind(kind)
        if old is not None:
            old.deleteLater()

    def on_screen(self) -> bool:
        return self.isVisible() and not self.visibleRegion().isEmpty()


class PlotBoard(QMainWindow):
    """Holds the plot docks. Not a top-level window: it fills the app's
    central area."""

    changed = Signal()          # plots added, removed or switched

    def __init__(self) -> None:
        super().__init__()
        self.setWindowFlags(Qt.WindowType.Widget)
        self.setDockOptions(QMainWindow.DockOption.AllowNestedDocks | QMainWindow.DockOption.AllowTabbedDocks |
                            QMainWindow.DockOption.AnimatedDocks)
        self.setDockNestingEnabled(True)
        # QMainWindow needs a central widget. This one only shows (as a
        # hint) when there are no plots; hidden, it takes no space and the
        # docks fill the board.
        self.empty_hint = QLabel("No plots. Use “Add plot” above to add one.")
        self.empty_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_hint.setStyleSheet(f"color: {GREY}; font-size: 15px;")
        self.setCentralWidget(self.empty_hint)
        self.docks: list[PlotDock] = []
        self._next = 0

    def _new_dock(self, kind: str, name: str | None = None) -> PlotDock:
        if name is None:
            name = f"plot-{self._next}"
        self._next = max(self._next, _index(name) + 1)
        dock = PlotDock(name, kind, self)
        dock.title_bar.kind_chosen.connect(lambda _k: self.changed.emit())
        self.docks.append(dock)
        self.empty_hint.setVisible(False)
        return dock

    def minimumSizeHint(self) -> QSize:
        # At least room for two plots side by side; more if the plots'
        # arrangement needs it (Qt works that out from the docks).
        return super().minimumSizeHint().expandedTo(QSize(2 * MIN_PLOT_W + 20, MIN_PLOT_H + 40))

    def add_plot(self, kind: str) -> PlotDock:
        """Adds a plot by splitting the biggest one along its longer side,
        or, when even that one has no room for two, as a tab on it."""
        docked = [d for d in self.docks if not d.isFloating() and d.isVisible()]
        dock = self._new_dock(kind)
        if not docked:
            self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, dock)
        else:
            big = max(docked, key=lambda d: d.width() * d.height())
            fits_beside = big.width() >= 2 * MIN_PLOT_W + 10
            fits_below = big.height() >= 2 * (MIN_PLOT_H + 30) + 10       # + the title bar
            self.addDockWidget(self.dockWidgetArea(big), dock)
            if fits_beside and (big.width() >= big.height() or not fits_below):
                self.splitDockWidget(big, dock, Qt.Orientation.Horizontal)
            elif fits_below:
                self.splitDockWidget(big, dock, Qt.Orientation.Vertical)
            else:
                self.tabifyDockWidget(big, dock)
                QTimer.singleShot(0, dock.raise_)       # once its tab exists
        self.changed.emit()
        return dock

    def _discard(self, dock: PlotDock) -> None:
        self.removeDockWidget(dock)
        # Deletion waits for the event loop: until then the dock must not
        # answer to its name, or restoreState() could place it instead of
        # its replacement.
        dock.setObjectName("")
        dock.hide()
        dock.deleteLater()

    def remove_plot(self, dock: PlotDock) -> None:
        self._discard(dock)
        self.docks.remove(dock)
        self.empty_hint.setVisible(not self.docks)
        self.changed.emit()

    def clear_plots(self) -> None:
        for dock in self.docks:
            self._discard(dock)
        self.docks.clear()
        self._next = 0
        self.empty_hint.setVisible(True)

    def default_layout(self) -> None:
        """Signal and altitude on top, motion and GPS track below."""
        self.clear_plots()
        a, b, c, d = (self._new_dock(k) for k in DEFAULT_LAYOUT)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, a)
        self.splitDockWidget(a, b, Qt.Orientation.Horizontal)
        self.splitDockWidget(a, c, Qt.Orientation.Vertical)
        self.splitDockWidget(b, d, Qt.Orientation.Vertical)
        self.changed.emit()

    # ------------------------------------------------------------ persistence

    def save(self) -> dict:
        return {"plots": [[d.objectName(), d.kind] for d in self.docks],
                "state": bytes(self.saveState().data()).hex()}

    def restore(self, saved: dict | None) -> bool:
        """Recreates a save()d board. False (and the default layout) if it
        can't be used."""
        try:
            plots = [(str(name), str(kind)) for name, kind in saved["plots"]]
            state = QByteArray(bytes.fromhex(saved["state"]))
        except (TypeError, KeyError, ValueError):
            self.default_layout()
            return False
        self.clear_plots()
        for name, kind in plots:
            if kind in KINDS:
                self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self._new_dock(kind, name))
        if not self.docks:
            self.empty_hint.setVisible(True)
            return True
        if not self.restoreState(state):
            self.default_layout()
            return False
        return True


def _index(name: str) -> int:
    try:
        return int(name.rsplit("-", 1)[1])
    except (IndexError, ValueError):
        return -1


class PlotsPanel(QWidget):
    """The central area: a bar (add plot, time window, reset) above the
    plot board, or a message in place of both."""

    def __init__(self) -> None:
        super().__init__()
        self.vehicle_id: int | None = None
        self.stack = QStackedLayout(self)

        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        bar = QHBoxLayout()
        bar.setContentsMargins(6, 4, 6, 4)
        self.add_button = QPushButton("Add plot")
        self.add_menu = QMenu(self)
        for k in KINDS.values():
            self.add_menu.addAction(k.title, lambda key=k.key: self.board.add_plot(key))
        self.add_button.setMenu(self.add_menu)
        bar.addWidget(self.add_button)
        bar.addWidget(QLabel("  Show"))
        self.window_combo = QComboBox()
        for label, _ in WINDOWS:
            self.window_combo.addItem(label)
        self.window_combo.setToolTip("How much history the time plots show")
        bar.addWidget(self.window_combo)
        bar.addStretch()
        center = QPushButton("Center all")
        center.setToolTip("Show all the data in every plot and follow new data again")
        center.clicked.connect(self.center_all)
        bar.addWidget(center)
        reset = QPushButton("Reset layout")
        reset.setToolTip("Back to the four default plots")
        reset.clicked.connect(lambda: self.board.default_layout())
        bar.addWidget(reset)
        col.addLayout(bar)
        self.board = PlotBoard()
        col.addWidget(self.board, 1)
        self.page = page
        self.stack.addWidget(page)

        self.message = QLabel()
        self.message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message.setWordWrap(True)
        self.message.setStyleSheet("color: #757575; font-size: 15px; padding: 40px;")
        self.stack.addWidget(self.message)
        self.board.default_layout()

    # The window size choice and the board are what's remembered.
    def save(self) -> dict:
        return {**self.board.save(), "window": self.window_combo.currentIndex()}

    def restore(self, saved: dict | None) -> None:
        self.board.restore(saved)
        if isinstance(saved, dict) and isinstance(saved.get("window"), int) and 0 <= saved["window"] < len(WINDOWS):
            self.window_combo.setCurrentIndex(saved["window"])

    def center_all(self) -> None:
        for dock in self.board.docks:
            dock.view.center()

    def changeEvent(self, event) -> None:
        # The system switched between light and dark: redraw the plots to match.
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.ApplicationPaletteChange):
            theme = Theme.current()
            for dock in self.board.docks:
                if dock.view.theme != theme:
                    dock.set_kind(dock.kind, rebuild=True)
        super().changeEvent(event)

    def show_message(self, text: str | None) -> None:
        """Replaces the plots with an explanation (None shows the plots)."""
        if text:
            self.message.setText(text)
            self.stack.setCurrentWidget(self.message)
        else:
            self.stack.setCurrentWidget(self.page)

    def set_vehicle(self, vehicle_id: int | None) -> None:
        self.vehicle_id = vehicle_id
        self.reset()

    def reset(self) -> None:
        for dock in self.board.docks:
            dock.view.clear()

    def refresh(self, model: AppModel) -> None:
        v = model.vehicles.get(self.vehicle_id) if self.vehicle_id is not None else None
        if v is None or self.stack.currentWidget() is not self.page:
            return
        window = WINDOWS[self.window_combo.currentIndex()][1]
        for dock in self.board.docks:
            # Plots hidden behind another tab are skipped: they catch up
            # the moment they're shown.
            if dock.on_screen():
                dock.view.refresh(v, window)
