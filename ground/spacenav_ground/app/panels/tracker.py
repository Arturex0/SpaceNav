"""The antenna tracker, through the ground station: its live state, manual
control, following a vehicle, calibration - and the dialog for every
station and tracker setting."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
                               QGridLayout, QGroupBox, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSpinBox,
                               QTabWidget, QVBoxLayout, QWidget)

from ...proto import device_link_msgs as dl
from .common import BAD, GOOD, MUTED, WARN, ValueForm, big_label

F = dl.TrackerFlags


def _deg(mdeg) -> float:
    return mdeg / 1000.0


class TrackerPanel(QWidget):
    # (action, arguments, what to show the user)
    action_requested = Signal(str, dict, str)
    settings_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll)
        body = QWidget()
        scroll.setWidget(body)
        layout = QVBoxLayout(body)

        self.state = big_label("no tracker")
        self.note = QLabel("")
        self.note.setWordWrap(True)
        self.note.setStyleSheet(f"color: {MUTED};")
        layout.addWidget(self.state)
        layout.addWidget(self.note)

        self.info = ValueForm("Position (mount angles)", [
            ("az", "Azimuth"), ("el", "Elevation"), ("aim", "Aiming at"), ("homed", "Homed"),
            ("drivers", "Drivers"), ("fault", "Fault"),
        ])
        layout.addWidget(self.info)

        self.controls = QGroupBox("Control")
        g = QGridLayout(self.controls)
        row = 0
        for col, (label, action, args, tip) in enumerate((
                ("Enable", "enable", {"enabled": True}, "Power the motors (also clears a fault)"),
                ("Disable", "enable", {"enabled": False}, "Motors off: the axes can be turned by hand (homing is lost)"),
                ("Home elevation", "home", {}, "Find the elevation switch; that point is -90 deg"),
                ("Stop", "stop", {}, "Decelerate to a stop"))):
            b = QPushButton(label)
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, a=action, ar=args, l=label: self.action_requested.emit(a, dict(ar), l.lower()))
            g.addWidget(b, row, col)
        row += 1
        estop = QPushButton("EMERGENCY STOP")
        estop.setStyleSheet(f"font-weight: bold; color: {BAD};")
        estop.setToolTip("Stop at once and cut motor power (Enable clears it)")
        estop.clicked.connect(lambda: self.action_requested.emit("stop", {"emergency": True}, "emergency stop"))
        g.addWidget(estop, row, 0, 1, 4)

        row += 1
        g.addWidget(QLabel("Jog by"), row, 0)
        self.jog = QComboBox()
        for d in ("0.1", "1", "5", "10", "45", "90"):
            self.jog.addItem(f"{d}°", float(d))
        self.jog.setCurrentIndex(2)
        g.addWidget(self.jog, row, 1)
        row += 1
        for col, (label, axis, sign) in enumerate((("◀ Az −", "az", -1), ("Az + ▶", "az", 1),
                                                    ("▼ El −", "el", -1), ("El + ▲", "el", 1))):
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, a=axis, s=sign: self.action_requested.emit(
                "jog", {"axis": a, "deg": s * self.jog.currentData()}, f"jog {a} {s * self.jog.currentData():+g}°"))
            g.addWidget(b, row, col)

        row += 1
        g.addWidget(QLabel("Go to (mount)"), row, 0)
        self.goto_az = self._spin(-3600, 3600, 0, "az ")
        self.goto_el = self._spin(-90, 90, 0, "el ")
        g.addWidget(self.goto_az, row, 1)
        g.addWidget(self.goto_el, row, 2)
        b = QPushButton("Go")
        b.setToolTip("Mount angles: elevation 0 = straight up, -90 = the switch side's horizon")
        b.clicked.connect(lambda: self.action_requested.emit(
            "goto", {"az": self.goto_az.value(), "el": self.goto_el.value()},
            f"go to az {self.goto_az.value():g}°, el {self.goto_el.value():g}°"))
        g.addWidget(b, row, 3)

        row += 1
        g.addWidget(QLabel("Point at (sky)"), row, 0)
        self.point_az = self._spin(0, 360, 0, "az ")
        self.point_el = self._spin(-5, 90, 45, "el ")
        g.addWidget(self.point_az, row, 1)
        g.addWidget(self.point_el, row, 2)
        b = QPushButton("Point")
        b.setToolTip("A true direction: azimuth from true north, elevation above the horizon")
        b.clicked.connect(lambda: self.action_requested.emit(
            "point", {"az": self.point_az.value(), "el": self.point_el.value()},
            f"point at az {self.point_az.value():g}°, el {self.point_el.value():g}°"))
        g.addWidget(b, row, 3)

        row += 1
        g.addWidget(QLabel("Follow vehicle"), row, 0)
        self.follow_vid = QSpinBox()
        self.follow_vid.setRange(1, 254)
        g.addWidget(self.follow_vid, row, 1)
        self.follow_btn = QPushButton("Follow")
        self.follow_btn.clicked.connect(lambda: self.action_requested.emit(
            "follow", {"vehicle": self.follow_vid.value()}, f"follow vehicle {self.follow_vid.value()}"))
        g.addWidget(self.follow_btn, row, 2)
        unfollow = QPushButton("Stop following")
        unfollow.clicked.connect(lambda: self.action_requested.emit("follow", {"vehicle": 0}, "stop following"))
        g.addWidget(unfollow, row, 3)

        row += 1
        g.addWidget(QLabel("Front faces"), row, 0)
        self.cal_az = self._spin(0, 360, 0, "true az ")
        g.addWidget(self.cal_az, row, 1)
        b = QPushButton("Calibrate north")
        b.setToolTip("Point the mount's front at something whose true azimuth you know (a landmark, the Sun), "
                     "enter that azimuth, press this")
        b.clicked.connect(lambda: self.action_requested.emit(
            "calibrate_north", {"true_az": self.cal_az.value()}, f"front faces {self.cal_az.value():g}°"))
        g.addWidget(b, row, 2, 1, 2)
        layout.addWidget(self.controls)

        row_w = QHBoxLayout()
        self.settings_btn = QPushButton("Station && tracker settings…")
        self.settings_btn.clicked.connect(self.settings_requested.emit)
        row_w.addWidget(self.settings_btn)
        self.restart_btn = QPushButton("Restart tracker…")
        self.restart_btn.setToolTip("Restarts the motion controller (elevation must be homed again)")
        self.restart_btn.clicked.connect(self._confirm_restart)
        row_w.addWidget(self.restart_btn)
        row_w.addStretch()
        layout.addLayout(row_w)
        layout.addStretch()
        self.show_tracker(None, False)

    def _confirm_restart(self) -> None:
        from PySide6.QtWidgets import QMessageBox
        if QMessageBox.question(self, "Restart the tracker?",
                                "The motion controller restarts and comes back in a few seconds, with the motors "
                                "off and elevation not homed.") == QMessageBox.StandardButton.Yes:
            self.action_requested.emit("reboot", {}, "restart the tracker")

    @staticmethod
    def _spin(lo, hi, value, prefix) -> QDoubleSpinBox:
        s = QDoubleSpinBox()
        s.setRange(lo, hi)
        s.setDecimals(1)
        s.setValue(value)
        s.setPrefix(prefix)
        s.setSuffix("°")
        return s

    def show_tracker(self, t: dict | None, may_command: bool) -> None:
        self.controls.setEnabled(bool(t and t.get("connected") and may_command))
        self.restart_btn.setEnabled(bool(t and t.get("connected") and may_command))
        self.settings_btn.setEnabled(t is not None)
        if not t or not t.get("connected"):
            self.state.setText("no tracker")
            self.state.setStyleSheet("")
            self.note.setText("No motion controller is connected to the ground station. Plug the tracker's Pico "
                              "into the Pi: the station finds it by itself." if t is not None else
                              "Connect to the ground station to use the tracker.")
            self.info.clear()
            return
        s = t.get("status") or {}
        state = dl.TrackerState(s.get("state", 0)).name if s else "?"
        following = t.get("follow")
        flags = s.get("flags", 0)
        self.state.setText(f"FOLLOWING vehicle {following}" if following and t.get("follow_note") == "following"
                           else state)
        self.state.setStyleSheet(f"color: {BAD};" if state == "FAULT" else
                                 (f"color: {GOOD};" if following else ""))
        notes = []
        if following and t.get("follow_note") != "following":
            notes.append(f"Following vehicle {following}: {t.get('follow_note')}")
        if not may_command:
            notes.append("Watch only: join the station's Wi-Fi to control the tracker.")
        self.note.setText(" ".join(notes))
        self.info.set("az", f"{_deg(s.get('az', 0)):.2f}° (target {_deg(s.get('az_target', 0)):.2f}°, "
                            f"{_deg(s.get('az_speed', 0)):.1f}°/s)")
        self.info.set("el", f"{_deg(s.get('el', 0)):.2f}° (target {_deg(s.get('el_target', 0)):.2f}°, "
                            f"{_deg(s.get('el_speed', 0)):.1f}°/s)" + ("  [on the switch]" if flags & F.EL_SWITCH else ""))
        aim = t.get("aim")
        self.info.set("aim", f"vehicle {aim['vehicle']}: az {aim['azimuth_deg']:.1f}°, el {aim['elevation_deg']:.1f}°, "
                             f"{aim['range_m'] / 1000:.2f} km" + (" (over the top)" if t.get("flipped") else "")
                      if aim and following else "—")
        self.info.set("homed", "elevation homed" if flags & F.EL_HOMED else "elevation NOT homed",
                      GOOD if flags & F.EL_HOMED else WARN)
        drv = []
        for name, ok, hot in (("az", F.AZ_DRIVER_OK, F.AZ_OVERTEMP), ("el", F.EL_DRIVER_OK, F.EL_OVERTEMP)):
            drv.append(f"{name} " + ("hot!" if flags & hot else ("ok" if flags & ok else "not answering")))
        self.info.set("drivers", ", ".join(drv) + ("" if flags & F.ENABLED else " (motors off)"),
                      None if flags & F.AZ_DRIVER_OK and flags & F.EL_DRIVER_OK else WARN)
        fault = s.get("fault", 0)
        self.info.set("fault", "none" if not fault else dl.TrackerFault(fault).name.lower().replace("_", " "),
                      None if not fault else BAD)


# --------------------------------------------------------------------------- settings dialog

# (key, label, kind, unit, min, max, decimals). kind: "deg" = millidegrees shown in
# degrees, "int", "bool", "choice:<a,b,..>" for a value picked from a list.
AXIS_FIELDS = [
    ("motor_steps", "Motor steps per turn", "int", "", 1, 1000, 0),
    ("microsteps", "Microsteps", "choice:1,2,4,8,16,32,64,128,256", "", 0, 0, 0),
    ("gear_num", "Gear ratio: motor turns", "int", "", 1, 65535, 0),
    ("gear_den", "...per axis turns", "int", "", 1, 65535, 0),
    ("invert", "Reverse direction", "bool", "", 0, 1, 0),
    ("max_speed", "Max speed", "deg", "°/s", 0.001, 720, 3),
    ("accel", "Acceleration", "deg", "°/s²", 0.001, 72000, 3),
    ("run_ma", "Current moving", "int", "mA", 0, 2000, 0),
    ("hold_ma", "Current standing", "int", "mA", 0, 2000, 0),
    ("min", "Lower limit", "deg", "°", -2147483, 2147483, 3),
    ("max", "Upper limit", "deg", "°", -2147483, 2147483, 3),
    ("limits", "Keep within the limits", "bool", "", 0, 1, 0),
]
HOMING_FIELDS = [
    ("home_dir", "Direction to the switch", "choice:-1,1", "", 0, 0, 0),
    ("home_speed", "Search speed", "deg", "°/s", 0.001, 720, 3),
    ("home_slow_speed", "Final approach speed", "deg", "°/s", 0.001, 720, 3),
    ("home_backoff", "Back off", "deg", "°", 0.001, 360, 3),
    ("home_travel", "Give up after", "deg", "°", 0.001, 1000, 3),
    ("home_position", "Elevation at the switch", "deg", "°", -360, 360, 3),
    ("switch_active_low", "Switch connects to GND when pressed", "bool", "", 0, 1, 0),
]
DRIVER_FIELDS = [
    ("stealth_max_speed", "Quiet mode up to (0 = always)", "deg", "°/s", 0, 720, 3),
    ("target_timeout_ms", "Stop extrapolating a target after", "int", "ms", 0, 60000, 0),
    ("rsense_mohm", "Driver sense resistors", "int", "mΩ", 50, 1000, 0),
    ("uart_tx_pin", "UART transmit GPIO", "int", "", 0, 28, 0),
    ("uart_rx_pin", "UART receive GPIO", "int", "", 0, 28, 0),
    ("az_uart_addr", "Azimuth driver address", "int", "", 0, 255, 0),
    ("el_uart_addr", "Elevation driver address", "int", "", 0, 255, 0),
    ("az_step_pin", "Azimuth STEP GPIO *", "int", "", 0, 28, 0),
    ("az_dir_pin", "Azimuth DIR GPIO *", "int", "", 0, 28, 0),
    ("az_en_pin", "Azimuth EN GPIO *", "int", "", 0, 28, 0),
    ("el_step_pin", "Elevation STEP GPIO *", "int", "", 0, 28, 0),
    ("el_dir_pin", "Elevation DIR GPIO *", "int", "", 0, 28, 0),
    ("el_en_pin", "Elevation EN GPIO *", "int", "", 0, 28, 0),
    ("el_switch_pin", "Elevation switch GPIO *", "int", "", 0, 28, 0),
]
STATION_FIELDS = [
    ("tracker_north_deg", "Mount front faces (at azimuth 0)", "float", "° true", 0, 360, 2),
    ("follow_lead_s", "Aim ahead by", "float", "s", 0, 5, 2),
    ("follow_rate_hz", "Target updates", "float", "per second", 1, 50, 1),
    ("min_elevation_deg", "Never aim below", "float", "° elevation", -10, 90, 1),
    ("allow_flip", "Lean over the top when it's shorter", "bool", "", 0, 1, 0),
    ("manual_position", "Use this position instead of the GPS", "bool", "", 0, 1, 0),
    ("station_lat", "Station latitude", "float", "°", -90, 90, 7),
    ("station_lon", "Station longitude", "float", "°", -180, 180, 7),
    ("station_alt_m", "Station altitude", "float", "m", -500, 9000, 1),
]


class _Form(QWidget):
    def __init__(self, fields, values: dict, prefix: str = "") -> None:
        super().__init__()
        self.fields = fields
        self.prefix = prefix
        self.widgets = {}
        form = QFormLayout(self)
        for key, label, kind, unit, lo, hi, dec in fields:
            full = prefix + key
            v = values.get(full)
            if kind == "bool":
                w = QCheckBox()
                w.setChecked(bool(v))
            elif kind.startswith("choice:"):
                w = QComboBox()
                for opt in kind[7:].split(","):
                    w.addItem(opt, int(opt))
                w.setCurrentIndex(max(0, w.findData(int(v) if v is not None else 0)))
            elif kind == "int":
                w = QSpinBox()
                w.setRange(int(lo), int(hi))
                w.setValue(int(v or 0))
            else:
                w = QDoubleSpinBox()
                w.setRange(lo, hi)
                w.setDecimals(dec)
                w.setValue((v or 0) / 1000.0 if kind == "deg" else float(v or 0))
            if unit and hasattr(w, "setSuffix"):
                w.setSuffix(" " + unit)
            form.addRow(label, w)
            self.widgets[full] = (w, kind)

    def values(self) -> dict:
        out = {}
        for full, (w, kind) in self.widgets.items():
            if kind == "bool":
                out[full] = w.isChecked()
            elif kind.startswith("choice:"):
                out[full] = w.currentData()
            elif kind == "int":
                out[full] = w.value()
            elif kind == "deg":
                out[full] = int(round(w.value() * 1000))
            else:
                out[full] = w.value()
        return out


class StationSettingsDialog(QDialog):
    def __init__(self, parent, data: dict, may_command: bool) -> None:
        super().__init__(parent)
        self.setWindowTitle("Station and tracker settings")
        self.resize(520, 640)
        self.data = data
        layout = QVBoxLayout(self)
        tabs = QTabWidget()
        layout.addWidget(tabs)
        self.station_form = _Form(STATION_FIELDS, data["station"])
        tabs.addTab(self._scroll(self.station_form, "Settings the station keeps (in its state directory)."),
                    "Station")
        self.tracker_forms = []
        cfg = data.get("tracker")
        if cfg is not None:
            for title, fields, prefix, note in (
                    ("Azimuth", AXIS_FIELDS, "az_", "The horizontal axis. Positive = clockwise from above."),
                    ("Elevation", AXIS_FIELDS, "el_", "The tilt axis: 0 = straight up, -90 / +90 = the horizons."),
                    ("Homing", HOMING_FIELDS, "", "Elevation homing on its switch."),
                    ("Drivers && pins", DRIVER_FIELDS, "", "* Pin changes take effect after saving and a "
                                                           "power cycle of the tracker.")):
                f = _Form(fields, cfg, prefix)
                self.tracker_forms.append(f)
                tabs.addTab(self._scroll(f, note), title)
        else:
            tabs.addTab(QLabel("No tracker connected to the station."), "Tracker")
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setEnabled(may_command)
        if not may_command:
            layout.addWidget(QLabel("Watch only: join the station's Wi-Fi to change settings."))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    @staticmethod
    def _scroll(form: QWidget, note: str) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        lab = QLabel(note)
        lab.setWordWrap(True)
        lab.setStyleSheet(f"color: {MUTED};")
        v.addWidget(lab)
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setWidget(form)
        v.addWidget(sc)
        return w

    def changes(self) -> tuple[dict, dict]:
        """(station changes, tracker changes) - only what differs."""
        station = {k: v for k, v in self.station_form.values().items() if self.data["station"].get(k) != v}
        tracker = {}
        cfg = self.data.get("tracker") or {}
        for f in self.tracker_forms:
            for k, v in f.values().items():
                if cfg.get(k) != int(v):
                    tracker[k] = int(v)
        return station, tracker
