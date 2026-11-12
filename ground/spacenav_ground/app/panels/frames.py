"""Every frame received, newest at the bottom."""

from __future__ import annotations

import time

from PySide6.QtWidgets import (QCheckBox, QHBoxLayout, QHeaderView, QTableWidget, QTableWidgetItem, QVBoxLayout,
                               QWidget)

from ..model import AppModel, FRAMES_LEN

COLUMNS = ["Time", "Veh", "Seq", "Type", "State", "RSSI", "SNR", "Margin", "Details"]


class FramesPanel(QWidget):
    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        opts = QHBoxLayout()
        self.hide_status = QCheckBox("Hide STATUS")
        self.pause = QCheckBox("Pause")
        opts.addWidget(self.hide_status)
        opts.addWidget(self.pause)
        opts.addStretch()
        layout.addLayout(opts)
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(20)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        layout.addWidget(self.table)
        self._shown = 0

    def reset(self) -> None:
        self.table.setRowCount(0)
        self._shown = 0

    def refresh(self, model: AppModel) -> None:
        if self.pause.isChecked():
            return
        new = model.frames_added - self._shown
        if new <= 0:
            return
        rows = list(model.frames)[-min(new, len(model.frames)):]
        self._shown = model.frames_added
        at_bottom = self.table.verticalScrollBar().value() >= self.table.verticalScrollBar().maximum() - 2
        for r in rows:
            if self.hide_status.isChecked() and r.type_name == "status":
                continue
            row = self.table.rowCount()
            self.table.insertRow(row)
            values = [time.strftime("%H:%M:%S", time.localtime(r.host_time)), str(r.vehicle_id), str(r.seq),
                      r.type_name, r.state, str(r.rssi), f"{r.snr:.1f}",
                      "—" if r.margin is None else f"{r.margin:.1f}", r.detail]
            for col, v in enumerate(values):
                self.table.setItem(row, col, QTableWidgetItem(v))
        extra = self.table.rowCount() - FRAMES_LEN
        for _ in range(max(0, extra)):
            self.table.removeRow(0)
        if at_bottom:
            self.table.scrollToBottom()
