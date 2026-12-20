"""Original SPIDY character widget: white sphere, expressive eyes, floating hands, NO mouth."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget

from .theme import THEME


class SpidyCharacterWidget(QWidget):
    """Renders SPIDY's white spherical head, expressive eyes, and floating hands (no mouth)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._mood = "idle"
        self._phase = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMinimumSize(36, 36)

    def mood(self) -> str:
        return self._mood

    def set_mood(self, mood: str) -> None:
        self._mood = (mood or "idle").strip().lower()
        self.update()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._timer.start()

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def _tick(self) -> None:
        self._phase += 0.09
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        cx, cy = w * 0.5, h * 0.5
        r = min(w, h) * 0.34
        bob = math.sin(self._phase) * (r * 0.06)

        # Floating hands positioned snugly beside the spherical head
        hand_r = r * 0.24
        hand_dx = r * 1.18
        left_y = cy + r * 0.22 + math.sin(self._phase + 1.1) * (r * 0.08)
        right_y = cy + r * 0.22 + math.sin(self._phase + 2.2) * (r * 0.08)
        for hx, hy in ((cx - hand_dx, left_y), (cx + hand_dx, right_y)):
            hg = QRadialGradient(QPointF(hx - hand_r * 0.25, hy - hand_r * 0.25), hand_r * 1.3)
            hg.setColorAt(0.0, QColor(THEME["char_white"]))
            hg.setColorAt(1.0, QColor(THEME["char_shade"]))
            p.setBrush(hg)
            p.setPen(QPen(QColor(0, 0, 0, 28), 0.8))
            p.drawEllipse(QPointF(hx, hy), hand_r, hand_r)

        # White spherical head
        head_y = cy + bob
        grad = QRadialGradient(QPointF(cx - r * 0.3, head_y - r * 0.32), r * 1.35)
        grad.setColorAt(0.0, QColor(THEME["char_white"]))
        grad.setColorAt(1.0, QColor(THEME["char_shade"]))
        p.setBrush(grad)
        p.setPen(QPen(QColor(0, 0, 0, 32), 0.9))
        p.drawEllipse(QPointF(cx, head_y), r, r)

        # Expressive eyes (strictly NO mouth)
        eye_dx = r * 0.34
        eye_w = r * 0.22
        eye_h = r * (0.34 if self._mood not in ("thinking", "alert") else 0.28)
        gaze_x = r * (0.10 if self._mood == "thinking" else 0.0)
        gaze_y = r * (-0.12 if self._mood == "thinking" else 0.0)
        p.setBrush(QColor(THEME["char_eye"]))
        p.setPen(Qt.PenStyle.NoPen)
        for sign in (-1.0, 1.0):
            ex = cx + sign * eye_dx + gaze_x
            ey = head_y - r * 0.05 + gaze_y
            p.drawRoundedRect(
                QRectF(ex - eye_w * 0.5, ey - eye_h * 0.5, eye_w, eye_h), eye_w * 0.5, eye_w * 0.5
            )
            # Subtle catchlight
            p.setBrush(QColor(255, 255, 255, 210))
            p.drawEllipse(QPointF(ex - eye_w * 0.16, ey - eye_h * 0.22), eye_w * 0.18, eye_w * 0.18)
            p.setBrush(QColor(THEME["char_eye"]))
