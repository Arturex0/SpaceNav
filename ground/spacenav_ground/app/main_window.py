"""The SpaceNav ground app's main window."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDockWidget, QFileDialog, QInputDialog, QLabel,
                               QMainWindow, QMessageBox, QPushButton, QSpinBox, QToolBar, QWidget)

from ..core import CommandError, CommandTimeout
from ..device_link import DeviceLinkError
from ..ports import find_ports
from ..proto import device_link_msgs as dl
from ..proto import radio_msgs as rl
from .bridge import Bridge
from .model import AppModel
from .panels import (CommandsPanel, DevicePanel, EventsPanel, FramesPanel, LinkPanel, PlotsPanel,
                     StationSettingsDialog, TrackerPanel, VehiclePanel)
from .sessions import LiveSession, ReplaySession, StationSession

REFRESH_MS = 200
PORT_SCAN_MS = 2000
RECORDINGS_DIR = Path.home() / "spacenav-logs"
SPEEDS = [("1×", 1.0), ("10×", 10.0), ("100×", 100.0), ("instant", None)]
DEFAULT_STATIONS = ["192.168.4.1"]       # the ground station Pi on its own Wi-Fi
STATION_PREFIX = "station:"


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("SpaceNav Ground")
        self.resize(1500, 950)
        # SPACENAV_APP_PROFILE keeps a separate set of settings (used by tests,
        # or to run two differently-arranged windows).
        profile = os.environ.get("SPACENAV_APP_PROFILE")
        self.settings = QSettings("SpaceNav", f"GroundApp-{profile}" if profile else "GroundApp")
        self.model = AppModel()
        self.bridge = Bridge()
        self.session = None
        self.connecting = False
        self.key_file: str | None = self.settings.value("key_file", None)
        if self.key_file and not Path(self.key_file).exists():
            self.key_file = None

        self.model.battery_cells = self.settings.value("battery_cells", 0, type=int)
        self._build_panels()
        self._build_toolbar()
        self._build_menus()
        self._wire_bridge()

        self.status_label = QLabel("not connected")
        self.statusBar().addPermanentWidget(self.status_label)

        geometry = self.settings.value("geometry")
        if geometry is not None:
            self.restoreGeometry(geometry)
        state = self.settings.value("window_state")
        if state is not None and self.restoreState(state):
            self.default_docks_pending = False
        try:
            self.plots.restore(json.loads(self.settings.value("plots", "")))
        except (TypeError, ValueError):
            pass                                    # first run: the default plots stay

        self.commands.set_key_name(Path(self.key_file).name if self.key_file else None)
        self._apply_capabilities(None, replay=False, connected=False)

        self.refresh_timer = QTimer(self)
        self.refresh_timer.timeout.connect(self._refresh)
        self.refresh_timer.start(REFRESH_MS)
        self.port_timer = QTimer(self)
        self.port_timer.timeout.connect(self._scan_ports)
        self.port_timer.start(PORT_SCAN_MS)
        self._scan_ports()

    # ------------------------------------------------------------------ layout

    def _dock(self, title: str, widget: QWidget, area, name: str) -> QDockWidget:
        dock = QDockWidget(title, self)
        dock.setObjectName(name)            # lets saveState()/restoreState() remember it
        dock.setWidget(widget)
        self.addDockWidget(area, dock)
        return dock

    def _build_panels(self) -> None:
        self.plots = PlotsPanel()
        self.setCentralWidget(self.plots)
        self.vehicle = VehiclePanel()
        self.device = DevicePanel()
        self.link = LinkPanel()
        self.commands = CommandsPanel()
        self.frames = FramesPanel()
        self.events = EventsPanel()
        self.tracker = TrackerPanel()

        L, R, B = Qt.DockWidgetArea.LeftDockWidgetArea, Qt.DockWidgetArea.RightDockWidgetArea, Qt.DockWidgetArea.BottomDockWidgetArea
        self.vehicle_dock = self._dock("Vehicle", self.vehicle, L, "vehicle")
        self.device_dock = self._dock("Device", self.device, L, "device")
        self.link_dock = self._dock("Link quality", self.link, R, "link")
        self.commands_dock = self._dock("Commands", self.commands, R, "commands")
        self.tracker_dock = self._dock("Tracker", self.tracker, R, "tracker")
        self.frames_dock = self._dock("Frames", self.frames, B, "frames")
        self.events_dock = self._dock("Events", self.events, B, "events")
        self.radio_docks = [self.vehicle_dock, self.link_dock, self.commands_dock, self.frames_dock]
        # The default tab groups are made once the window is on screen
        # (_default_dock_layout): tabifying a second group before the first
        # show leaves Qt drawing a stray copy of its tab bar.
        self.default_docks_pending = True

        self.vehicle.vehicle_selected.connect(self._vehicle_selected)
        self.commands.command_requested.connect(self._send_command)
        self.commands.choose_key.connect(self._choose_key)
        self.device.request.connect(self._device_request)
        self.device.bootloader_requested.connect(self._bootloader)
        self.device.restart_requested.connect(self._restart_device)
        self.tracker.action_requested.connect(self._tracker_action)
        self.tracker.settings_requested.connect(self._open_station_settings)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self.default_docks_pending:
            self.default_docks_pending = False
            QTimer.singleShot(0, self._default_dock_layout)

    def _default_dock_layout(self) -> None:
        self.tabifyDockWidget(self.vehicle_dock, self.device_dock)
        self.vehicle_dock.raise_()
        self.tabifyDockWidget(self.frames_dock, self.events_dock)
        self.frames_dock.raise_()
        self.tabifyDockWidget(self.commands_dock, self.tracker_dock)
        self.commands_dock.raise_()
        self.resizeDocks([self.vehicle_dock, self.link_dock], [400, 470], Qt.Orientation.Horizontal)

    def _build_toolbar(self) -> None:
        tb = QToolBar("Connection")
        tb.setObjectName("connection")
        tb.setMovable(False)
        self.addToolBar(tb)

        tb.addWidget(QLabel(" Device "))
        self.port_combo = QComboBox()
        self.port_combo.setMinimumWidth(330)
        tb.addWidget(self.port_combo)
        self.connect_button = QPushButton("Connect")
        self.connect_button.clicked.connect(self._toggle_connect)
        tb.addWidget(self.connect_button)
        self.record = QCheckBox("Record")
        self.record.setToolTip(f"Save everything received to {RECORDINGS_DIR}/ for replay")
        self.record.setChecked(self.settings.value("record", True, type=bool))
        tb.addWidget(self.record)

        tb.addSeparator()
        open_button = QPushButton("Open recording…")
        open_button.clicked.connect(self._open_recording)
        tb.addWidget(open_button)
        tb.addWidget(QLabel(" speed "))
        self.speed = QComboBox()
        for label, _ in SPEEDS:
            self.speed.addItem(label)
        self.speed.setCurrentIndex(1)
        tb.addWidget(self.speed)

        tb.addSeparator()
        tb.addWidget(QLabel(" Commands go to vehicle "))
        self.vehicle_spin = QSpinBox()
        self.vehicle_spin.setRange(1, 254)
        self.vehicle_spin.setValue(self.settings.value("vehicle", 1, type=int))
        tb.addWidget(self.vehicle_spin)

    def _build_menus(self) -> None:
        file_menu = self.menuBar().addMenu("&File")
        open_action = QAction("Open recording…", self)
        open_action.setShortcut(QKeySequence.StandardKey.Open)
        open_action.triggered.connect(self._open_recording)
        file_menu.addAction(open_action)
        station_action = QAction("Connect to ground station…", self)
        station_action.triggered.connect(self._ask_station)
        file_menu.addAction(station_action)
        key_action = QAction("Load signing key…", self)
        key_action.triggered.connect(self._choose_key)
        file_menu.addAction(key_action)
        file_menu.addSeparator()
        quit_action = QAction("Quit", self)
        quit_action.setShortcut(QKeySequence.StandardKey.Quit)
        quit_action.triggered.connect(self.close)
        file_menu.addAction(quit_action)

        settings_menu = self.menuBar().addMenu("&Settings")
        battery_action = QAction("Vehicle battery…", self)
        battery_action.triggered.connect(self._ask_battery_cells)
        settings_menu.addAction(battery_action)
        station_settings = QAction("Station && tracker…", self)
        station_settings.triggered.connect(self._open_station_settings)
        settings_menu.addAction(station_settings)
        restart_station = QAction("Restart ground station service…", self)
        restart_station.triggered.connect(self._restart_station)
        settings_menu.addAction(restart_station)
        self.settings_menu = settings_menu

        view = self.menuBar().addMenu("&View")
        for dock in (self.vehicle_dock, self.device_dock, self.link_dock, self.commands_dock,
                     self.tracker_dock, self.frames_dock, self.events_dock):
            view.addAction(dock.toggleViewAction())
        view.addSeparator()
        view.addMenu(self.plots.add_menu).setText("Add plot")
        reset_plots = QAction("Reset plot layout", self)
        reset_plots.triggered.connect(self.plots.board.default_layout)
        view.addAction(reset_plots)

    def _wire_bridge(self) -> None:
        b = self.bridge
        b.telemetry_received.connect(self.model.on_telemetry)
        b.link_event_received.connect(self._on_link_event)
        b.status_received.connect(self.model.on_status)
        b.stats_updated.connect(self._on_stats)
        b.session_started.connect(self._on_started)
        b.session_ended.connect(self._on_ended)
        b.task_finished.connect(self._on_task_finished)
        b.notice_received.connect(self._on_notice)

    # ------------------------------------------------------------------ ports and sessions

    def _scan_ports(self) -> None:
        if self.session is not None or self.connecting:
            return
        try:
            links = [p for p in find_ports() if p.kind == "link"]
        except RuntimeError:
            links = []
        current = self.port_combo.currentData()
        items = [(f"{p.device_type}  ·  {p.serial_number}  ·  {p.device}", p.device) for p in links]
        items += [(f"ground station  ·  {a}", STATION_PREFIX + a) for a in self.stations()]
        if [self.port_combo.itemData(i) for i in range(self.port_combo.count())] != [d for _, d in items]:
            self.port_combo.clear()
            for text, device in items:
                self.port_combo.addItem(text, device)
            if not items:
                self.port_combo.addItem("no SpaceNav devices found", None)
            idx = self.port_combo.findData(current)
            self.port_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.connect_button.setEnabled(self.port_combo.currentData() is not None)

    def stations(self) -> list[str]:
        """Ground station addresses offered in the device list, most recent first."""
        saved = self.settings.value("stations", None)
        if isinstance(saved, str):
            saved = [saved]
        return list(saved) if saved else list(DEFAULT_STATIONS)

    def _remember_station(self, address: str) -> None:
        self.settings.setValue("stations", [address] + [a for a in self.stations() if a != address][:4])

    def _new_log_path(self, kind: str) -> str | None:
        if not self.record.isChecked():
            return None
        RECORDINGS_DIR.mkdir(parents=True, exist_ok=True)
        return str(RECORDINGS_DIR / f"{time.strftime('%Y%m%d-%H%M%S')}-{kind}.jsonl")

    def _toggle_connect(self) -> None:
        if self.session is not None:
            self._stop_session()
            return
        port = self.port_combo.currentData()
        if port is None:
            return
        if port.startswith(STATION_PREFIX):
            self.connect_station(port[len(STATION_PREFIX):])
            return
        self.connect_to(port, self._new_log_path(self.port_combo.currentText().split()[0]))

    def _ask_battery_cells(self) -> None:
        options = ["Detect from the voltage"] + [f"{n}S LiPo ({n} cells, {3.7 * n:.1f} V nominal)" for n in range(1, 7)]
        choice, ok = QInputDialog.getItem(
            self, "Vehicle battery",
            "The battery's cell count, for the charge and time-left estimate (LiPo / Li-ion):",
            options, self.model.battery_cells, False)
        if ok:
            self.model.battery_cells = options.index(choice)
            self.settings.setValue("battery_cells", self.model.battery_cells)

    def _ask_station(self) -> None:
        address, ok = QInputDialog.getText(
            self, "Connect to ground station",
            "The ground station's address (on its own Wi-Fi network it's 192.168.4.1):",
            text=self.stations()[0])
        address = address.strip()
        if ok and address:
            if self.session is not None:
                self._stop_session()
            self.connect_station(address)

    def connect_station(self, address: str) -> None:
        self._remember_station(address)
        self._scan_ports()                   # so the device list shows this station
        self.model.reset()
        self._reset_views()
        self.connecting = True
        self.connect_button.setEnabled(False)
        self.status_label.setText(f"connecting to the ground station at {address}…")
        self.session = StationSession(address, self.bridge, log_path=self._new_log_path("station"))
        self.bridge.submit(self.session.start(), tag=("start", f"the ground station at {address}"))

    def connect_to(self, port: str, log_path: str | None = None) -> None:
        self.model.reset()
        self._reset_views()
        self.connecting = True
        self.connect_button.setEnabled(False)
        self.status_label.setText(f"connecting to {port}…")
        try:
            self.session = LiveSession(port, self.bridge, log_path=log_path, key_file=self.key_file)
        except (OSError, ValueError) as exc:
            self._failed(f"Could not load the key file: {exc}")
            return
        self.bridge.submit(self.session.start(), tag=("start", port))

    def open_recording(self, path: str, speed: float | None) -> None:
        if self.session is not None:
            self._stop_session()
        self.model.reset()
        self._reset_views()
        self.connecting = True
        self.session = ReplaySession(path, self.bridge, speed=speed)
        self.bridge.submit(self.session.start(), tag=("start", path))

    def _open_recording(self) -> None:
        start = str(RECORDINGS_DIR) if RECORDINGS_DIR.exists() else str(Path.home())
        path, _ = QFileDialog.getOpenFileName(self, "Open recording", start, "Recordings (*.jsonl);;All files (*)")
        if path:
            self.open_recording(path, SPEEDS[self.speed.currentIndex()][1])

    def _stop_session(self) -> None:
        if self.session is not None:
            self.bridge.submit(self.session.stop(), tag=("stop",))

    def _failed(self, message: str) -> None:
        self.session = None
        self.connecting = False
        self.connect_button.setText("Connect")
        self.connect_button.setEnabled(True)
        self.status_label.setText("not connected")
        self.statusBar().showMessage(message, 15000)
        QMessageBox.warning(self, "SpaceNav", message)

    def _on_started(self, info, source: str, replay: bool) -> None:
        self.connecting = False
        station = isinstance(self.session, StationSession)
        if not replay:
            idx = self.port_combo.findData(STATION_PREFIX + self.session.address if station else source)
            if idx >= 0:
                self.port_combo.setCurrentIndex(idx)
        self.model.source = source
        self.model.is_replay = replay
        self.model.device_info = info
        self.device.set_session(info, source, replay, station=station)
        self.connect_button.setText("Stop replay" if replay else "Disconnect")
        self.connect_button.setEnabled(True)
        if replay:
            self.status_label.setText(f"replaying {Path(source).name}")
            self.model.note("replay", Path(source).name)
        elif station:
            self.status_label.setText(f"ground station {self.session.address}"
                                      + ("" if info else " (no modem connected to it)"))
            self.model.note("connected", source)
        else:
            self.status_label.setText(f"{info and dl.DeviceType(info.device_type).name.lower()} on {source}")
            self.model.note("connected", source)
        self._apply_capabilities(info, replay=replay, connected=True)

    def _on_ended(self, reason: str) -> None:
        was_replay = self.model.is_replay
        self.session = None
        self.connecting = False
        self.connect_button.setText("Connect")
        self._scan_ports()
        self.status_label.setText(reason if was_replay else "not connected")
        if not was_replay:
            self.statusBar().showMessage(reason, 15000)
        self.model.note("ended", reason)
        self._apply_capabilities(self.model.device_info, replay=was_replay, connected=False)
        if getattr(self, "_reconnect_port", None):
            self.statusBar().showMessage("restarting - reconnecting when it's back…", 20000)
            QTimer.singleShot(2500, self._try_reconnect)
        if was_replay:
            self.connect_button.setEnabled(self.port_combo.currentData() is not None)

    def _apply_capabilities(self, info, *, replay: bool, connected: bool) -> None:
        """Shows the panels the connected device can actually feed."""
        station = connected and isinstance(self.session, StationSession)
        # A station is a radio source even while its modem is unplugged.
        has_radio = replay or station or bool(info and info.capabilities & dl.Capability.RADIO)
        self.tracker_dock.setVisible(station)
        if connected:
            for dock in self.radio_docks:
                dock.setVisible(has_radio)
            if not has_radio:
                self.device_dock.raise_()
            self.plots.show_message(None if has_radio else
                                    "This device has no radio, so there's no telemetry to plot.\n\n"
                                    "The flight computer's telemetry arrives by radio: connect a modem or a "
                                    "handheld to see it live, or open a recording.")
        elif info is None and not replay:
            self.plots.show_message("Not connected.\n\nPick a device in the toolbar and press Connect, "
                                    "or open a recording (File → Open recording…).")
        if not station:
            self.commands.set_key_name(Path(self.key_file).name if self.key_file else None)
        if not connected:
            self.commands.set_enabled(False, "Connect a modem or handheld to send commands.")
        elif replay:
            self.commands.set_enabled(False, "Replaying a recording - commands are disabled.")
        elif not has_radio:
            self.commands.set_enabled(False, "This device has no radio. Connect a modem or handheld to command the vehicle.")
        elif station:
            s = self.session
            self.commands.set_key_name("held by the ground station")
            if not s.may_command:
                self.commands.set_enabled(False, "Watch only: the ground station accepts commands from its own "
                                                 "Wi-Fi network (SpaceNav-GS). Join that network to command.")
            elif not s.station_has_key:
                self.commands.set_enabled(False, "The ground station has no vehicle key, so it can't sign commands. "
                                                 "See docs/ground-station-service.md.")
            else:
                self.commands.set_enabled(True, "Commands are signed and sent by the ground station.")
        elif not self.key_file:
            self.commands.set_enabled(False, "Load the vehicle's signing key (Key file…) to send commands. "
                                             "Create one with: spacenav keygen")
        else:
            self.commands.set_enabled(True)

    def _reset_views(self) -> None:
        for panel in (self.vehicle, self.link, self.frames, self.events, self.plots):
            panel.reset()

    # ------------------------------------------------------------------ data in

    def _on_notice(self, text: str) -> None:
        self.statusBar().showMessage(text, 10000)
        self.model.note("station", text)
        if isinstance(self.session, StationSession):
            self._apply_capabilities(self.model.device_info, replay=False, connected=True)

    def _on_link_event(self, msg_type: int, event, host_time: float) -> None:
        self.model.on_link_event(msg_type, event, host_time)

    def _on_stats(self, snapshot: dict) -> None:
        self.model.stats = snapshot

    def _vehicle_selected(self, vehicle_id: int) -> None:
        self.plots.set_vehicle(vehicle_id)
        self.vehicle_spin.setValue(vehicle_id)

    def _refresh(self) -> None:
        self.vehicle.refresh(self.model)
        self.device.show_status(self.model.device_status)
        self.device.show_station(self.model.stats.get("station") if self.model.stats else None,
                                 self.vehicle.vehicle_id)
        if isinstance(self.session, StationSession) and self.tracker_dock.isVisible():
            self.tracker.show_tracker(self.model.stats.get("tracker") if self.model.stats else None,
                                      self.session.may_command)
        self.link.refresh(self.model)
        self.plots.refresh(self.model)
        self.frames.refresh(self.model)
        self.events.refresh(self.model)

    # ------------------------------------------------------------------ actions

    def _choose_key(self) -> None:
        start = str(Path(self.key_file).parent) if self.key_file else str(Path.home() / ".spacenav")
        path, _ = QFileDialog.getOpenFileName(self, "Vehicle signing key", start, "Key files (*.key);;All files (*)")
        if not path:
            return
        self.set_key_file(path)

    def set_key_file(self, path: str) -> None:
        from ..auth import load_key
        try:
            load_key(path)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "SpaceNav", f"That isn't a valid key file:\n{exc}")
            return
        self.key_file = path
        self.settings.setValue("key_file", path)
        self.commands.set_key_name(Path(path).name)
        if self.session is not None:
            self.bridge.call_soon(self.session.set_key, path)
        self._apply_capabilities(self.model.device_info, replay=self.model.is_replay,
                                 connected=self.session is not None and not self.connecting)

    def _send_command(self, words: list) -> None:
        if not isinstance(self.session, (LiveSession, StationSession)):
            return
        vid = self.vehicle_spin.value()
        self.commands.add_log(f"→ vehicle {vid}: {' '.join(words)}")
        self.bridge.submit(self.session.command(vid, words), tag=("command", " ".join(words), vid))

    def _device_request(self, msg_type: int, req, description: str) -> None:
        if not isinstance(self.session, (LiveSession, StationSession)):
            return
        self.bridge.submit(self.session.request(msg_type, req), tag=("request", description))

    def _tracker_action(self, action: str, args: dict, description: str) -> None:
        if not isinstance(self.session, StationSession):
            return
        if action == "follow" and args.get("vehicle"):
            self.vehicle_spin.setValue(args["vehicle"])
        self.bridge.submit(self.session.tracker_request(action, **args), tag=("request", f"tracker: {description}"))

    def _open_station_settings(self) -> None:
        if not isinstance(self.session, StationSession):
            QMessageBox.information(self, "SpaceNav", "Connect to the ground station first.")
            return
        self.bridge.submit(self.session.load_settings(), tag=("settings_loaded",))

    def _show_settings_dialog(self, data: dict) -> None:
        if not isinstance(self.session, StationSession):
            return
        dlg = StationSettingsDialog(self, data, self.session.may_command)
        if dlg.exec() == StationSettingsDialog.DialogCode.Accepted:
            station, tracker = dlg.changes()
            self.bridge.submit(self.session.save_settings(station, tracker), tag=("request", "settings"))

    def _restart_device(self) -> None:
        s = self.session
        if isinstance(s, StationSession):
            what = "the ground station's modem"
        elif isinstance(s, LiveSession) and s.info is not None:
            what = f"the {dl.DeviceType(s.info.device_type).name.lower()} on {s.port}"
        else:
            return
        extra = (" A flight computer only restarts in STANDBY." if isinstance(s, LiveSession)
                 and s.info.device_type == dl.DeviceType.FLIGHT else "")
        if QMessageBox.question(self, "Restart?", f"Restart {what}? It comes back in a few seconds."
                                + extra) != QMessageBox.StandardButton.Yes:
            return
        if isinstance(s, StationSession):
            self.bridge.submit(s.request(dl.MSG_REBOOT, dl.RebootReq(magic=0)), tag=("request", f"restart {what}"))
        else:
            self._reconnect_port = s.port          # reconnect once it's back
            self._reconnect_until = time.time() + 20
            self.bridge.submit(s.link.reboot(), tag=("restart", what))

    def _restart_station(self) -> None:
        if not isinstance(self.session, StationSession):
            QMessageBox.information(self, "SpaceNav", "Connect to the ground station first.")
            return
        if QMessageBox.question(self, "Restart the station service?",
                                "The ground station's service restarts (about 5 s). The app reconnects by itself; "
                                "recording continues in a new file.") == QMessageBox.StandardButton.Yes:
            self.bridge.submit(self.session.client.request("station", action="restart"),
                               tag=("request", "restart the ground station service"))

    def _try_reconnect(self) -> None:
        port = getattr(self, "_reconnect_port", None)
        if port is None or self.session is not None:
            return
        if time.time() > self._reconnect_until:
            self._reconnect_port = None
            self.statusBar().showMessage(f"{port} didn't come back after the restart", 15000)
            return
        if port in [p.device for p in find_ports() if p.kind == "link"]:
            self._reconnect_port = None
            self.connect_to(port, self._new_log_path(self.port_combo.currentText().split()[0]))
        else:
            QTimer.singleShot(1000, self._try_reconnect)

    def _bootloader(self) -> None:
        if isinstance(self.session, StationSession):
            self.statusBar().showMessage("Rebooting a device into its bootloader works over USB only, "
                                         "not through the ground station.", 10000)
            return
        if not isinstance(self.session, LiveSession):
            return
        answer = QMessageBox.question(self, "Reboot into the bootloader?",
                                      "The device disconnects and reappears as the RPI-RP2 drive, ready for new "
                                      "firmware. It stays there until it's flashed or power-cycled.")
        if answer == QMessageBox.StandardButton.Yes:
            self.bridge.submit(self.session.link.enter_bootloader(), tag=("request", "reboot into bootloader"))

    def _on_task_finished(self, tag, result, exc) -> None:
        kind = tag[0] if tag else None
        if kind == "start":
            if exc is not None:
                self._failed(f"Could not open {tag[1]}:\n{exc}")
        elif kind == "command":
            words, vid = tag[1], tag[2]
            if exc is None:
                outcome = rl.AckResult(result.result).name
                extra = f" (data {result.data.hex()})" if result.data else ""
                self.commands.add_log(f"← vehicle {vid}: {words}: {outcome}{extra}")
                self.model.note("command", f"{words} -> {outcome}")
            elif isinstance(exc, CommandTimeout):
                self.commands.add_log(f"← vehicle {vid}: {words}: no answer after every attempt")
                self.model.note("command", f"{words} -> no answer")
            elif isinstance(exc, (CommandError, ValueError, DeviceLinkError)):
                self.commands.add_log(f"✗ {words}: {exc}")
            else:
                self.commands.add_log(f"✗ {words}: {type(exc).__name__}: {exc}")
        elif kind == "restart":
            if exc is None:
                self.statusBar().showMessage(f"{tag[1]} is restarting", 10000)
                self.model.note("device", f"restart {tag[1]}")
            else:
                self._reconnect_port = None
                QMessageBox.warning(self, "SpaceNav", f"Couldn't restart {tag[1]}: {exc}"
                                    + ("\n\nA flight computer only restarts in STANDBY." if "NOT_PERMITTED" in str(exc) else ""))
        elif kind == "settings_loaded":
            if exc is None:
                self._show_settings_dialog(result)
            else:
                QMessageBox.warning(self, "SpaceNav", f"Couldn't read the settings: {exc}")
        elif kind == "request":
            if exc is None:
                self.statusBar().showMessage(f"{tag[1]}: {result if isinstance(result, str) else 'done'}", 5000)
                self.model.note("device", f"{tag[1]}: done")
            else:
                self.statusBar().showMessage(f"{tag[1]}: {exc}", 10000)
                self.model.note("device", f"{tag[1]}: {exc}")

    # ------------------------------------------------------------------ shutdown

    def closeEvent(self, event) -> None:
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("window_state", self.saveState())
        self.settings.setValue("plots", json.dumps(self.plots.save()))
        self.settings.setValue("record", self.record.isChecked())
        self.settings.setValue("vehicle", self.vehicle_spin.value())
        if self.session is not None:
            fut = self.bridge.submit(self.session.stop())
            try:
                fut.result(timeout=2)
            except Exception:
                pass
        self.bridge.shutdown()
        super().closeEvent(event)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="spacenav-app", description="SpaceNav ground app")
    ap.add_argument("--port", help="connect to this link port at start-up")
    ap.add_argument("--station", metavar="ADDRESS", help="connect to this ground station at start-up, "
                                                          "e.g. 192.168.4.1")
    ap.add_argument("--replay", metavar="FILE", help="open this recording at start-up")
    ap.add_argument("--speed", type=float, default=10.0, help="replay speed (0 = instant)")
    ap.add_argument("--key-file", help="signing key for commands (remembered for next time)")
    ap.add_argument("--no-record", action="store_true", help="don't record this session")
    ap.add_argument("--screenshot", metavar="PNG", help=argparse.SUPPRESS)   # testing: save the window and quit
    ap.add_argument("--after", type=float, default=5.0, help=argparse.SUPPRESS)
    args = ap.parse_args(argv)

    app = QApplication(sys.argv[:1])
    app.setApplicationName("SpaceNav Ground")
    win = MainWindow()
    if args.key_file:
        win.set_key_file(args.key_file)
    if args.no_record:
        win.record.setChecked(False)
    win.show()
    if args.replay:
        win.open_recording(args.replay, args.speed or None)
    elif args.station:
        win.connect_station(args.station)
    elif args.port:
        log = None
        if win.record.isChecked():
            RECORDINGS_DIR.mkdir(parents=True, exist_ok=True)
            log = str(RECORDINGS_DIR / f"{time.strftime('%Y%m%d-%H%M%S')}.jsonl")
        win.connect_to(args.port, log)
    if args.screenshot:
        def snap():
            win._refresh()
            win.grab().save(args.screenshot)
            win.close()
            app.quit()
        QTimer.singleShot(int(args.after * 1000), snap)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
