"""The vehicle dashboard: what the rocket last told us, decoded."""

from __future__ import annotations

import time

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QScrollArea, QSizePolicy,
                               QVBoxLayout, QWidget)

from ...proto import radio_msgs as rl
from .. import battery
from .. import formatting as f
from ..model import AppModel
from .common import BAD, GOOD, MUTED, WARN, ValueForm, big_label

STATE_COLORS = {rl.FlightState.ARMED: WARN, rl.FlightState.ASCENT: BAD, rl.FlightState.DESCENT: BAD,
                rl.FlightState.RECOVERY: GOOD}


class VehiclePanel(QWidget):
    vehicle_selected = Signal(int)

    def __init__(self) -> None:
        super().__init__()
        self.setMinimumWidth(340)
        self.vehicle_id: int | None = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        outer.addWidget(scroll)
        body = QWidget()
        scroll.setWidget(body)
        layout = QVBoxLayout(body)

        top = QHBoxLayout()
        top.addWidget(QLabel("Vehicle"))
        self.selector = QComboBox()
        self.selector.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.selector.setMinimumWidth(120)
        self.selector.currentIndexChanged.connect(self._selector_changed)
        top.addWidget(self.selector)
        top.addStretch()
        layout.addLayout(top)

        head = QGridLayout()
        self.state = big_label("no vehicle heard yet")
        self.heard = QLabel("")
        self.heard.setStyleSheet(f"color: {MUTED};")
        head.addWidget(self.state, 0, 0)
        head.addWidget(self.heard, 1, 0)
        layout.addLayout(head)

        grid = QGridLayout()
        self.position = ValueForm("Position (GPS)", [
            ("lat", "Latitude"), ("lon", "Longitude"), ("alt", "Altitude"), ("pad", "Pad"), ("fix", "Fix"),
            ("age", "Fix age")])
        self.flight = ValueForm("Flight", [
            ("baro", "Baro altitude"), ("velz", "Vertical speed"), ("accel", "Axial accel"), ("events", "Events")])
        self.system = ValueForm("System", [
            ("faults", "Faults"), ("battery", "Battery"), ("temp", "Temperature"), ("log", "Log free"),
            ("flags", "Flags"), ("uplink", "Uplink heard"), ("time", "GPS time")])
        self.recovery = ValueForm("Recovery", [
            ("landed", "Landed"), ("apogee", "Apogee"), ("maxacc", "Max accel"), ("tapo", "Time to apogee"),
            ("tland", "Flight time")])
        self.ident = ValueForm("Identity", [("callsign", "Callsign"), ("fw", "Firmware"), ("profile", "Radio profile")])
        # One column: the panel stays narrow and scrolls instead of
        # squeezing the plots.
        for row, form in enumerate((self.position, self.flight, self.system, self.recovery, self.ident)):
            grid.addWidget(form, row, 0)
        layout.addLayout(grid)
        layout.addStretch()

    def _selector_changed(self, index: int) -> None:
        if index >= 0:
            vid = self.selector.itemData(index)
            if vid != self.vehicle_id:
                self.vehicle_id = vid
                self.vehicle_selected.emit(vid)

    def reset(self) -> None:
        self.selector.clear()
        self.vehicle_id = None
        self.state.setText("no vehicle heard yet")
        self.state.setStyleSheet("")
        self.heard.setText("")
        for form in (self.position, self.flight, self.system, self.recovery, self.ident):
            form.clear()

    def refresh(self, model: AppModel) -> None:
        for vid in sorted(model.vehicles):
            if self.selector.findData(vid) < 0:
                self.selector.addItem(f"vehicle {vid}", vid)
        if self.vehicle_id is None and model.vehicles:
            self.selector.setCurrentIndex(0)
        v = model.vehicles.get(self.vehicle_id) if self.vehicle_id is not None else None
        if v is None:
            return

        now = time.time() if not model.is_replay else (v.last_heard or 0)
        age = None if v.last_heard is None else max(0.0, now - v.last_heard)
        name = f.state_name(v.state) if v.state is not None else "—"
        self.state.setText(name)
        self.state.setStyleSheet(f"color: {STATE_COLORS.get(v.state, '')};" if v.state in STATE_COLORS else "")
        self.heard.setText(f"last heard {f.fmt_age(age)}" + ("" if not model.is_replay else " (replay)"))
        if age is not None and age > 10 and not model.is_replay:
            self.heard.setStyleSheet(f"color: {BAD}; font-weight: bold;")
        else:
            self.heard.setStyleSheet(f"color: {MUTED};")

        pos_t = v.latest_of("status", "flight", "beacon")
        if pos_t is not None:
            m = pos_t.message
            self.position.set("lat", f.fmt(f.degrees(m.lat), "{:.6f}", "°"))
            self.position.set("lon", f.fmt(f.degrees(m.lon), "{:.6f}", "°"))
            above = v.gps_above_pad(m.gps_alt)
            self.position.set("alt", f.fmt(f.cm_to_m(m.gps_alt), "{:.1f}", "m MSL")
                              + (f", {above:.1f} m above pad" if above is not None else ""))
            fix, sats = f.fix_and_sats(m.gps_fix_sats)
            self.position.set("fix", f"{fix}, {sats} satellites", BAD if fix == "no fix" else None)
            age_s = f.gps_age_s(m.gps_age) if isinstance(m, rl.FlightMsg) else None
            self.position.set("age", f.fmt(age_s, "{:.2f}", "s"))

        ft = v.latest_of("flight")
        if ft is not None:
            m = ft.message
            msl = v.baro_above_sea(m.baro_alt)
            self.flight.set("baro", f.fmt(f.cm_to_m(m.baro_alt), "{:.1f}", "m above pad")
                            + (f", {msl:.1f} m MSL" if msl is not None else ""))
            self.flight.set("velz", f.fmt(f.dm_s_to_m_s(m.vel_z), "{:.1f}", "m/s"))
            self.flight.set("accel", f.fmt(f.centi_g_to_g(m.accel_axial), "{:.2f}", "g"))
            self.flight.set("events", ", ".join(f.flag_names(rl.EventBits, m.events)) or "none")

        # Every frame type with a position carries the battery voltage too.
        bs = v.series["battery"]
        est = battery.estimate(list(bs.t), list(bs.v), model.battery_cells or None) if bs.v else None
        if est is not None:
            color = None
            if est.plausible and est.soc is not None:
                color = BAD if est.soc < 20 else (WARN if est.soc < 40 else None)
            self.system.set("battery", est.summary(), color)
        elif pos_t is not None:
            self.system.set("battery", f.fmt(f.battery_v(pos_t.message.battery_mv), "{:.2f}", "V"))

        st = v.latest_of("status")
        if st is not None:
            m = st.message
            names = f.fault_names(m.faults)
            self.system.set("faults", ", ".join(names) or "none",
                            BAD if f.has_critical_fault(m.faults) else (GOOD if not names else WARN))
            self.system.set("temp", f.fmt(f.temperature_c(m.temperature), "{}", "°C"))
            pad = [f"{v.pad_gps_alt_m:.1f} m MSL (GPS average)"] if v.pad_gps_alt_m is not None else []
            if v.pad_pressure_pa:
                pad.append(f"{v.pad_pressure_pa / 100:.2f} hPa")
            self.position.set("pad", ", ".join(pad) or f.DASH)
            self.system.set("log", "—" if m.log_free_pct == 255 else f"{m.log_free_pct} %",
                            WARN if m.log_free_pct != 255 and m.log_free_pct < 10 else None)
            self.system.set("flags", ", ".join(f.flag_names(rl.SysFlags, m.sys_flags)) or "none")
            self.system.set("uplink", "never" if m.uplink_rssi == f.UNKNOWN_I16
                            else f"{m.uplink_rssi} dBm, SNR {m.uplink_snr_q4 / 4:.1f} dB")
            self.system.set("time", "no GPS time yet" if not m.unix_time_at_boot else
                            time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(m.unix_time_at_boot + st.header.time_ms / 1000)))
        elif (fl := v.latest_of("flight", "beacon")) is not None:
            names = f.fault_names(fl.message.faults)
            self.system.set("faults", ", ".join(names) or "none",
                            BAD if f.has_critical_fault(fl.message.faults) else (GOOD if not names else WARN))

        bt = v.latest_of("beacon")
        if bt is not None:
            self.recovery.set("landed", f"{bt.message.time_since_landing} s before the last beacon")
        sm = v.latest_of("summary")
        if sm is not None:
            m = sm.message
            self.recovery.set("apogee", f.fmt(f.cm_to_m(m.apogee), "{:.1f}", "m above pad"))
            self.recovery.set("maxacc", f.fmt(f.centi_g_to_g(m.max_accel), "{:.2f}", "g"))
            self.recovery.set("tapo", f.fmt(f.tenths_s(m.t_apogee), "{:.1f}", "s"))
            self.recovery.set("tland", f.fmt(f.tenths_s(m.t_landing), "{:.1f}", "s"))

        idt = v.latest_of("id")
        if idt is not None:
            self.ident.set("callsign", idt.message.callsign or "—")
            self.ident.set("fw", f"{idt.message.fw_version >> 8}.{idt.message.fw_version & 0xFF}")
        if v.profile is not None:
            self.ident.set("profile", f.profile_name(v.profile))
