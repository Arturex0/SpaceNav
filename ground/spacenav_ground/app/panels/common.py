"""Small widgets shared by the panels."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFormLayout, QGroupBox, QLabel, QSizePolicy, QWidget

GOOD = "#2e7d32"
WARN = "#ef6c00"
BAD = "#c62828"
MUTED = "#757575"


class ValueForm(QGroupBox):
    """A titled group of `label: value` rows, addressed by key."""

    def __init__(self, title: str, rows: list[tuple[str, str]], parent: QWidget | None = None) -> None:
        super().__init__(title, parent)
        layout = QFormLayout(self)
        layout.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        layout.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.values: dict[str, QLabel] = {}
        for key, label in rows:
            value = QLabel("—")
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            # No wrapping: wrapped labels in nested form layouts don't get
            # their full height and get clipped. Long values widen the panel
            # (it scrolls), and the tooltip always has the full text.
            # Ignored horizontal policy: a long value (e.g. a file path) is cut
            # at the panel's edge instead of forcing the whole dock wider.
            value.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            value.setMinimumWidth(60)
            layout.addRow(label + ":", value)
            self.values[key] = value

    def set(self, key: str, text: str, color: str | None = None) -> None:
        label = self.values[key]
        label.setText(text)
        label.setToolTip(text)
        label.setStyleSheet(f"color: {color}; font-weight: bold;" if color else "")

    def clear(self) -> None:
        for label in self.values.values():
            label.setText("—")
            label.setStyleSheet("")


def big_label(text: str = "—") -> QLabel:
    label = QLabel(text)
    font = label.font()
    font.setPointSize(font.pointSize() + 8)
    font.setBold(True)
    label.setFont(font)
    return label
