"""The connected device: identity, status, and (on radio devices) its radio settings."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QGroupBox, QHBoxLayout, QLabel, QPushButton,
                               QSpinBox, QVBoxLayout, QWidget)

from ...proto import device_link_msgs as dl
from .. import formatting as f
from .common import BAD, GOOD, MUTED, ValueForm


class DevicePanel(QWidget):
    # (message type, request object | None, human description)
    request = Signal(int, object, str)
    bootloader_requested = Signal()
    restart_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setMinimumWidth(360)
        layout = QVBoxLayout(self)

        self.identity = ValueForm("Device", [
            ("source", "Source"), ("type", "Type"), ("fw", "Firmware"), ("proto", "Protocols"),
            ("id", "Unique id"), ("caps", "Capabilities"),
        ])
        layout.addWidget(self.identity)

        self.station = ValueForm("Ground station", [
            ("name", "Station"), ("connection", "Connection"), ("access", "You may"), ("clock", "Clock"),
            ("gps", "Station GPS"), ("pointing", "Point at"), ("recording", "Recording"), ("clients", "Clients"),
        ])
        self.station.setVisible(False)
        layout.addWidget(self.station)

        self.status = ValueForm("Status", [
            ("uptime", "Uptime"), ("faults", "Faults"), ("radio", "Radio"), ("settings", "Settings"),
            ("tx", "Transmitted"), ("rx", "Received"), ("other", "Other"),
        ])
        layout.addWidget(self.status)

        self.controls = QGroupBox("Radio controls")
        c = QVBoxLayout(self.controls)

        row = QHBoxLayout()
        self.profile = QComboBox()
        self.profile.addItems(["FLIGHT", "BEACON"])
        set_profile = QPushButton("Set profile")
        set_profile.setToolTip("Switches the modem's own radio profile. This turns auto-follow off.")
        set_profile.clicked.connect(lambda: self.request.emit(
            dl.MSG_SET_PROFILE, dl.SetProfileReq(profile=self.profile.currentIndex()),
            f"set modem profile {self.profile.currentText()}"))
        row.addWidget(QLabel("Profile"))
        row.addWidget(self.profile)
        row.addWidget(set_profile)
        c.addLayout(row)

        row = QHBoxLayout()
        self.auto_follow = QCheckBox("Auto-follow the vehicle's profile switches")
        self.auto_follow.setChecked(True)
        self.auto_follow.clicked.connect(lambda on: self.request.emit(
            dl.MSG_SET_AUTO_FOLLOW, dl.SetAutoFollowReq(enabled=1 if on else 0, vehicle_id=0),
            f"auto-follow {'on' if on else 'off'}"))
        row.addWidget(self.auto_follow)
        c.addLayout(row)

        row = QHBoxLayout()
        self.power = QSpinBox()
        self.power.setRange(2, 20)
        self.power.setValue(17)
        self.power.setSuffix(" dBm")
        set_power = QPushButton("Set power")
        set_power.clicked.connect(lambda: self.request.emit(
            dl.MSG_SET_TX_POWER, dl.SetTxPowerReq(dbm=self.power.value()), f"set modem power {self.power.value()} dBm"))
        row.addWidget(QLabel("TX power"))
        row.addWidget(self.power)
        row.addWidget(set_power)
        c.addLayout(row)

        row = QHBoxLayout()
        reset = QPushButton("Reset counters")
        reset.clicked.connect(lambda: self.request.emit(dl.MSG_RESET_STATS, None, "reset counters"))
        boot = QPushButton("Bootloader…")
        boot.setToolTip("Reboots the device into its USB flashing mode (RPI-RP2 drive).")
        boot.clicked.connect(self.bootloader_requested.emit)
        row.addWidget(reset)
        row.addWidget(boot)
        row.addStretch()
        c.addLayout(row)
        layout.addWidget(self.controls)

        restart_row = QHBoxLayout()
        self.restart_btn = QPushButton("Restart device…")
        self.restart_btn.setToolTip("Restarts the connected board (through a ground station: its modem). "
                                    "A flight computer only restarts in STANDBY.")
        self.restart_btn.clicked.connect(self.restart_requested.emit)
        restart_row.addWidget(self.restart_btn)
        restart_row.addStretch()
        layout.addLayout(restart_row)

        self.note = QLabel("")
        self.note.setWordWrap(True)
        self.note.setStyleSheet(f"color: {MUTED};")
        layout.addWidget(self.note)
        layout.addStretch()
        self.set_session(None, "", False)

    def set_session(self, info: dl.GetInfoResp | None, source: str, replay: bool, *, station: bool = False) -> None:
        self.identity.clear()
        self.status.clear()
        self.station.setVisible(station)
        self.restart_btn.setEnabled(bool(source) and not replay and (info is not None))
        if not source:
            self.identity.set("source", "not connected")
            self.controls.setVisible(False)
            self.note.setText("Pick a device in the toolbar and press Connect, or open a recording.")
            return
        from pathlib import Path
        self.identity.set("source", f"recording {Path(source).name}" if replay else source)
        self.identity.values["source"].setToolTip(source)
        if info is None:
            self.identity.set("type", "recording" if replay else "—")
            self.controls.setVisible(False)
            self.note.setText("The ground station has no modem connected. Plug one into the Pi: the station "
                              "picks it up by itself." if station else
                              "Replaying a recording: device status comes from the logged heartbeats, if any.")
            return
        if station:
            self.identity.set("source", f"{source}, its {f.device_type_name(info.device_type).lower()}")
        self.identity.set("type", f.device_type_name(info.device_type))
        self.identity.set("fw", f"{info.fw_version >> 8}.{info.fw_version & 0xFF}")
        self.identity.set("proto", f"link {info.link_major}.{info.link_minor}, radio {info.radio_major}.{info.radio_minor}")
        self.identity.set("id", info.unique_id.hex())
        self.identity.set("caps", ", ".join(f.capability_names(info.capabilities)) or "none")
        has_radio = bool(info.capabilities & dl.Capability.RADIO)
        self.controls.setVisible(has_radio)
        if station:
            self.note.setText("Through the ground station: its modem, its recording, its vehicle key.")
        elif info.device_type == dl.DeviceType.FLIGHT:
            self.note.setText("This is the flight computer itself. Its telemetry arrives over the radio: "
                              "connect a modem or handheld to see it and send commands.")
        else:
            self.note.setText("")

    def show_status(self, st: dl.DeviceStatus | None) -> None:
        if st is None:
            return
        self.status.set("uptime", f"{st.device_time_us / 1e6:,.0f} s")
        names = f.fault_names(st.faults)
        self.status.set("faults", ", ".join(names) or "none",
                        BAD if f.has_critical_fault(st.faults) else (GOOD if not names else None))
        if st.radio_state == dl.RadioState.NONE:
            self.status.set("radio", "no radio on this link")
            self.status.set("settings", "—")
            self.status.set("tx", "—")
            self.status.set("rx", "—")
        else:
            state = f.radio_state_name(st.radio_state)
            self.status.set("radio", state, BAD if st.radio_state == dl.RadioState.FAULT else None)
            self.status.set("settings", f"{f.profile_name(st.profile)}, {st.tx_power_dbm} dBm, rest {f.rest_mode_name(st.rest_mode)}, "
                                        f"auto-follow {'on' if st.auto_follow else 'off'}")
            self.status.set("tx", f"{st.tx_done} of {st.tx_started} sent, {st.tx_timeouts} timeouts")
            self.status.set("rx", f"{st.rx_packets} packets, {st.rx_crc_errors} bad CRC, {st.rx_dropped} dropped")
            if not self.auto_follow.hasFocus():
                self.auto_follow.setChecked(bool(st.auto_follow))
        self.status.set("other", f"{st.recoveries} radio recoveries, {st.usb_events_dropped} USB events dropped")

    def show_station(self, st: dict | None, vehicle_id: int | None) -> None:
        """The ground station's own state (StationSession.snapshot()["station"])."""
        if not st or not self.station.isVisible():
            return
        name = st.get("name") or st.get("address")
        self.station.set("name", f"{name} ({st.get('address')}), version {st.get('version')}")
        conn = st.get("connection", "?")
        self.station.set("connection", conn, GOOD if conn == "connected" else BAD)
        if not st.get("may_command"):
            self.station.set("access", "watch only (not on the station's Wi-Fi)", MUTED)
        elif not st.get("key"):
            self.station.set("access", "watch only (the station has no vehicle key)", BAD)
        else:
            self.station.set("access", "watch and command", GOOD)
        clock = st.get("clock")
        if clock is not None:
            text = {"ntp": "internet time", "gps": "from its GPS", "client": "from a laptop",
                    "unsynced": "not set - may be wrong"}.get(clock, clock)
            self.station.set("clock", text, BAD if clock == "unsynced" else None)
        gps = st.get("gps", "absent")
        if gps is None:
            self.station.set("gps", "none configured", MUTED)
        elif isinstance(gps, dict):
            if gps.get("fix"):
                self.station.set("gps", f"{gps['lat']:.6f}°, {gps['lon']:.6f}°, {gps['alt_m']:.0f} m, "
                                        f"{gps['satellites']} satellites", GOOD)
            else:
                self.station.set("gps", "receiver found, no fix yet" if gps.get("receiver") else "not responding",
                                 None if gps.get("receiver") else BAD)
        pointing = (st.get("pointing") or {}).get(str(vehicle_id)) if vehicle_id is not None else None
        if pointing:
            self.station.set("pointing", f"azimuth {pointing['azimuth_deg']:.1f}°, elevation "
                                         f"{pointing['elevation_deg']:.1f}°, {pointing['range_m'] / 1000:.2f} km")
        else:
            self.station.set("pointing", "needs the station's and the vehicle's GPS positions", MUTED)
        self.station.set("recording", st.get("recording") or "nothing (no modem)")
        if "clients" in st:
            self.station.set("clients", str(st["clients"]))
