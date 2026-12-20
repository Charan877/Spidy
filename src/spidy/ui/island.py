"""Compact symmetrical floating Dynamic Island hosting SPIDY only (no clutter labels)."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QHBoxLayout, QWidget

from .character import SpidyCharacterWidget
from .theme import THEME


class DynamicIslandWindow(QWidget):
    """Compact 148x50 capsule showing only the SPIDY avatar; click opens the workspace."""

    clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedSize(148, 50)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 2)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.character = SpidyCharacterWidget(self)
        self.character.setFixedSize(44, 44)
        lay.addWidget(self.character)

    def set_mood(self, mood: str) -> None:
        self.character.set_mood(mood)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = self.rect().adjusted(1, 1, -1, -1)
        path = QPainterPath()
        path.addRoundedRect(rect.toRectF(), 24.0, 24.0)
        p.fillPath(path, QColor(THEME["island_bg"]))
        p.setPen(QPen(QColor(THEME["island_border"]), 1.0))
        p.drawPath(path)
