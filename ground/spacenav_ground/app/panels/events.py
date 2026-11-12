"""Things that happened: vehicle events, modem radio events, app actions."""

from __future__ import annotations

import time

from PySide6.QtWidgets import QHeaderView, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget

from ..model import AppModel

COLUMNS = ["Time", "From", "Event", "Details"]


class EventsPanel(QWidget):
    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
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
        new = model.events_added - self._shown
        if new <= 0:
            return
        rows = list(model.events)[-min(new, len(model.events)):]
        self._shown = model.events_added
        for e in rows:
            row = self.table.rowCount()
            self.table.insertRow(row)
            source = f"vehicle {e.vehicle_id}" if e.source == "vehicle" else e.source
            for col, v in enumerate([time.strftime("%H:%M:%S", time.localtime(e.host_time)), source, e.name, e.detail]):
                self.table.setItem(row, col, QTableWidgetItem(v))
        self.table.scrollToBottom()
