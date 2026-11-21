"""Sending signed commands to the vehicle."""

from __future__ import annotations

import time

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (QComboBox, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                               QPlainTextEdit, QPushButton, QSpinBox, QVBoxLayout, QWidget)

from ...cli import COMMAND_HELP, parse_command
from .common import MUTED


class CommandsPanel(QWidget):
    # words, e.g. ["locate", "on"]
    command_requested = Signal(list)
    choose_key = Signal()

    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)

        key_row = QHBoxLayout()
        self.key_label = QLabel("no key loaded")
        key_button = QPushButton("Key file…")
        key_button.clicked.connect(self.choose_key.emit)
        key_row.addWidget(QLabel("Signing key:"))
        key_row.addWidget(self.key_label, 1)
        key_row.addWidget(key_button)
        layout.addLayout(key_row)

        self.reason = QLabel("")
        self.reason.setWordWrap(True)
        self.reason.setStyleSheet(f"color: {MUTED};")
        layout.addWidget(self.reason)

        self.box = QGroupBox("Commands")
        grid = QGridLayout(self.box)
        buttons = [
            ("Ping", ["ping"]), ("Request status", ["status"]), ("Request ID", ["id"]),
            ("Locate on", ["locate", "on"]), ("Locate off", ["locate", "off"]), ("Save config", ["save-config"]),
            ("Camera on", ["camera", "on"]), ("Camera off", ["camera", "off"]), ("Disarm", ["disarm"]),
        ]
        for i, (label, words) in enumerate(buttons):
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, w=words: self.command_requested.emit(list(w)))
            grid.addWidget(b, i // 3, i % 3)

        restart = QPushButton("Restart vehicle…")
        restart.setToolTip("Restarts the flight computer by radio - only accepted in STANDBY")
        restart.clicked.connect(self._confirm_restart)
        grid.addWidget(restart, 3, 2)

        self.arm_button = QPushButton("ARM…")
        self.arm_button.setStyleSheet("font-weight: bold; color: #c62828;")
        self.arm_button.clicked.connect(self._confirm_arm)
        grid.addWidget(self.arm_button, 3, 1)

        row = 4
        self.sensor = QComboBox()
        self.sensor.addItems(["gnss", "radio", "imu", "baro"])
        reset = QPushButton("Reset sensor")
        reset.clicked.connect(lambda: self.command_requested.emit(["reset", self.sensor.currentText()]))
        grid.addWidget(QLabel("Sensor"), row, 0)
        grid.addWidget(self.sensor, row, 1)
        grid.addWidget(reset, row, 2)

        row += 1
        self.beacon = QSpinBox()
        self.beacon.setRange(1, 3600)
        self.beacon.setValue(5)
        self.beacon.setSuffix(" s")
        beacon = QPushButton("Set beacon interval")
        beacon.setToolTip("Recovery (after landing) only")
        beacon.clicked.connect(lambda: self.command_requested.emit(["beacon", str(self.beacon.value())]))
        grid.addWidget(QLabel("Beacon every"), row, 0)
        grid.addWidget(self.beacon, row, 1)
        grid.addWidget(beacon, row, 2)

        row += 1
        self.profile = QComboBox()
        self.profile.addItems(["flight", "beacon"])
        self.power = QSpinBox()
        self.power.setRange(2, 20)
        self.power.setValue(17)
        self.power.setSuffix(" dBm")
        radio = QPushButton("Switch radio…")
        radio.clicked.connect(self._confirm_radio)
        prow = QHBoxLayout()
        prow.addWidget(self.profile)
        prow.addWidget(self.power)
        grid.addWidget(QLabel("Vehicle radio"), row, 0)
        grid.addLayout(prow, row, 1)
        grid.addWidget(radio, row, 2)
        layout.addWidget(self.box)

        line = QHBoxLayout()
        self.line = QLineEdit()
        self.line.setPlaceholderText("or type a command, e.g. locate on")
        self.line.setToolTip(COMMAND_HELP)
        self.line.returnPressed.connect(self._typed)
        send = QPushButton("Send")
        send.clicked.connect(self._typed)
        line.addWidget(self.line, 1)
        line.addWidget(send)
        layout.addLayout(line)

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(500)
        layout.addWidget(self.log, 1)
        self.set_enabled(False, "Connect a modem or handheld to send commands.")

    def set_key_name(self, name: str | None) -> None:
        self.key_label.setText(name or "no key loaded")

    def set_enabled(self, enabled: bool, reason: str = "") -> None:
        self.box.setEnabled(enabled)
        self.line.setEnabled(enabled)
        self.reason.setText(reason)
        self.reason.setVisible(bool(reason))

    def add_log(self, text: str) -> None:
        self.log.appendPlainText(f"{time.strftime('%H:%M:%S')}  {text}")

    def _typed(self) -> None:
        words = self.line.text().split()
        if not words:
            return
        try:
            parse_command(words)
        except ValueError as exc:
            self.add_log(str(exc))
            return
        if words[0].lower() == "arm":
            self._confirm_arm()
        else:
            self.command_requested.emit(words)
        self.line.clear()

    def _confirm_arm(self) -> None:
        answer = QMessageBox.warning(
            self, "Arm the vehicle?",
            "Arming tells the flight computer to get ready for launch.\n\n"
            "Only arm when the rocket is on the pad and everyone is clear.",
            QMessageBox.StandardButton.Cancel | QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.Cancel)
        if answer == QMessageBox.StandardButton.Yes:
            self.command_requested.emit(["arm"])

    def _confirm_restart(self) -> None:
        answer = QMessageBox.question(
            self, "Restart the vehicle?",
            "The flight computer restarts about 2.5 s after acknowledging (its flight log is saved first). "
            "It's only accepted in STANDBY - armed, in flight or recovering, it's refused.",
            QMessageBox.StandardButton.Cancel | QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.Cancel)
        if answer == QMessageBox.StandardButton.Yes:
            self.command_requested.emit(["reboot"])

    def _confirm_radio(self) -> None:
        profile, power = self.profile.currentText(), self.power.value()
        answer = QMessageBox.question(
            self, "Switch the vehicle's radio?",
            f"The vehicle will announce the switch and change to the {profile.upper()} profile at {power} dBm; "
            f"the modem follows it. Send any command (e.g. Ping) within 10 s afterwards to confirm, "
            f"otherwise the vehicle switches back by itself.",
            QMessageBox.StandardButton.Cancel | QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.Cancel)
        if answer == QMessageBox.StandardButton.Yes:
            self.command_requested.emit(["radio", profile, str(power)])
