"""Link quality: what's arriving, what's lost, how much margin is left."""

from __future__ import annotations

import time

from PySide6.QtWidgets import QHeaderView, QLabel, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget

from ..model import AppModel
from .common import BAD, GOOD, MUTED, WARN

COLUMNS = ["Vehicle", "Received", "Lost", "Loss", "Dup", "Reboots", "RSSI", "SNR", "Margin", "Frame every", "Rejected"]


def margin_color(m: float | None) -> str | None:
    if m is None:
        return None
    return GOOD if m >= 10 else (WARN if m >= 3 else BAD)


class LinkPanel(QWidget):
    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        layout.addWidget(self.table)
        self.footer = QLabel("")
        self.footer.setWordWrap(True)
        self.footer.setStyleSheet(f"color: {MUTED};")
        layout.addWidget(self.footer)
        self.help = QLabel("Margin is how far the signal is above what this radio profile can still decode: "
                           "above 10 dB is comfortable, near 0 frames start getting lost.")
        self.help.setWordWrap(True)
        self.help.setStyleSheet(f"color: {MUTED};")
        layout.addWidget(self.help)

    def reset(self) -> None:
        self.table.setRowCount(0)
        self.footer.setText("")

    def refresh(self, model: AppModel) -> None:
        snap = model.stats or {}
        vehicles = snap.get("vehicles", {})
        self.table.setRowCount(len(vehicles))
        for row, (vid, s) in enumerate(sorted(vehicles.items())):
            cells = [
                (str(vid), None),
                (str(s["received"]), None),
                (str(s["lost"]), BAD if s["lost"] else None),
                (f"{s['loss_ratio']:.1%}", BAD if s["loss_ratio"] > 0.05 else (WARN if s["loss_ratio"] > 0 else None)),
                (str(s["duplicates"]), None),
                (str(s["reboots"]), WARN if s["reboots"] else None),
                ("—" if s["rssi"] is None else f"{s['rssi']} dBm", None),
                ("—" if s["snr"] is None else f"{s['snr']:.1f} dB", None),
                ("—" if s["margin"] is None else f"{s['margin']:.1f} dB", margin_color(s["margin"])),
                ("—" if not s["interval"] else f"{s['interval']:.2f} s", None),
                (", ".join(f"{k} {n}" for k, n in s["rejected"].items()) or "none", None),
            ]
            for col, (text, color) in enumerate(cells):
                item = QTableWidgetItem(text)
                if color:
                    item.setForeground(_brush(color))
                self.table.setItem(row, col, item)

        parts = []
        if snap.get("rejected"):
            parts.append("not attributable to a vehicle: " + ", ".join(f"{k} {n}" for k, n in snap["rejected"].items()))
        link = snap.get("link")
        if link:
            parts.append(f"USB link: {link['events']} events, {link['events_lost']} lost, "
                         f"{link['bad_frames']} bad frames, {link['timeouts']} request timeouts")
        if not model.is_replay:
            for vid, s in vehicles.items():
                if s["last_rx"] and time.time() - s["last_rx"] > 10:
                    parts.append(f"vehicle {vid}: nothing heard for {time.time() - s['last_rx']:.0f} s")
        self.footer.setText(" · ".join(parts))


def _brush(color: str):
    from PySide6.QtGui import QBrush, QColor
    return QBrush(QColor(color))
