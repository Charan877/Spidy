"""
SPIDY Voice — Visual Core Widget

Renders a futuristic glowing orb/ring reflecting the live computational state
of the SPIDY agent on the Windows desktop.
"""

import math
from typing import Dict, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget

from desktop_companion.protocol import AgentState


# Palette mapping each state to primary RGB and secondary accents
STATE_PALETTES: Dict[AgentState, Tuple[QColor, QColor, float]] = {
    # (Primary Glow, Outer Accent, Pulse Speed Multiplier)
    AgentState.IDLE: (QColor(0, 240, 255), QColor(10, 25, 47), 1.0),
    AgentState.LISTENING: (QColor(0, 240, 255), QColor(0, 180, 220), 1.8),
    AgentState.THINKING: (QColor(121, 40, 202), QColor(139, 92, 246), 2.2),
    AgentState.WORKING: (QColor(139, 92, 246), QColor(121, 40, 202), 2.5),
    AgentState.OBSERVING: (QColor(16, 185, 129), QColor(5, 150, 105), 1.4),
    AgentState.SPEAKING: (QColor(0, 240, 255), QColor(255, 255, 255), 2.0),
    AgentState.WAITING_FOR_PERMISSION: (QColor(244, 63, 94), QColor(251, 113, 133), 3.0),
    AgentState.WAITING_FOR_USER: (QColor(251, 191, 36), QColor(245, 158, 11), 1.2),
    AgentState.SUCCESS: (QColor(34, 197, 94), QColor(16, 185, 129), 1.0),
    AgentState.WARNING: (QColor(245, 158, 11), QColor(234, 88, 12), 1.5),
    AgentState.ERROR: (QColor(239, 68, 68), QColor(185, 28, 28), 2.0),
    AgentState.DISCONNECTED: (QColor(100, 116, 139), QColor(71, 85, 105), 0.5),
}


class VisualCoreWidget(QWidget):
    """Futuristic animated visual core reflecting agent state."""

    def __init__(self, size: int = 40, parent: QWidget = None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

        self._state = AgentState.IDLE
        self._phase = 0.0
        self._orbit_angle = 0.0

        # Animation timer (approx 40 FPS for smooth rendering)
        self._timer = QTimer(self)
        self._timer.setInterval(25)
        self._timer.timeout.connect(self._on_tick)
        self._timer.start()

    def set_state(self, state: AgentState):
        if self._state != state:
            self._state = state
            self.update()

    def get_state(self) -> AgentState:
        return self._state

    def _on_tick(self):
        palette = STATE_PALETTES.get(self._state, STATE_PALETTES[AgentState.IDLE])
        speed = palette[2]
        self._phase += 0.06 * speed
        if self._phase > 2 * math.pi:
            self._phase -= 2 * math.pi

        self._orbit_angle += 2.5 * speed
        if self._orbit_angle >= 360.0:
            self._orbit_angle -= 360.0

        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        width = self.width()
        height = self.height()
        center = QPointF(width / 2.0, height / 2.0)
        max_radius = min(width, height) / 2.0 - 2.0

        primary_col, secondary_col, _ = STATE_PALETTES.get(self._state, STATE_PALETTES[AgentState.IDLE])

        # State-specific pulse factor
        if self._state == AgentState.LISTENING:
            pulse = 0.92 + 0.12 * math.sin(self._phase * 1.5)
        elif self._state == AgentState.SPEAKING:
            # Multi-harmonic voice audio simulation
            pulse = 0.88 + 0.14 * (0.6 * math.sin(self._phase * 2.2) + 0.4 * math.sin(self._phase * 4.4))
        elif self._state == AgentState.THINKING:
            pulse = 0.88 + 0.10 * math.sin(self._phase * 1.2)
        elif self._state == AgentState.WORKING:
            pulse = 0.90 + 0.12 * math.sin(self._phase * 2.0)
        else:
            pulse = 0.92 + 0.08 * math.sin(self._phase)

        core_radius = max_radius * 0.42 * pulse

        # 1. Outer ambient glow
        outer_grad = QRadialGradient(center, max_radius)
        glow_col = QColor(primary_col)
        glow_alpha = int(55 + 30 * math.sin(self._phase))
        if self._state == AgentState.SPEAKING:
            glow_alpha = int(75 + 35 * math.sin(self._phase * 2.2))
        glow_col.setAlpha(max(10, min(255, glow_alpha)))
        outer_grad.setColorAt(0.0, glow_col)
        outer_grad.setColorAt(0.65, QColor(secondary_col.red(), secondary_col.green(), secondary_col.blue(), 25))
        outer_grad.setColorAt(1.0, QColor(0, 0, 0, 0))

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(outer_grad))
        painter.drawEllipse(center, max_radius, max_radius)

        # 2. State-Specific Middle Features
        ring_radius = max_radius * 0.76

        if self._state == AgentState.LISTENING:
            # Concentric acoustic wave ripples
            for i in range(2):
                wave_phase = (self._phase + i * math.pi) % (2 * math.pi)
                wave_r = core_radius + (ring_radius - core_radius) * (wave_phase / (2 * math.pi))
                wave_alpha = int(180 * (1.0 - (wave_phase / (2 * math.pi))))
                wave_pen = QPen(QColor(primary_col.red(), primary_col.green(), primary_col.blue(), max(0, wave_alpha)))
                wave_pen.setWidthF(1.2)
                painter.setPen(wave_pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawEllipse(center, wave_r, wave_r)

        elif self._state == AgentState.OBSERVING:
            # Visual scanning radar/lidar arc
            painter.save()
            painter.translate(center)
            painter.rotate(self._orbit_angle)
            scan_rect = QRectF(-ring_radius, -ring_radius, ring_radius * 2, ring_radius * 2)
            scan_pen = QPen(QColor(primary_col.red(), primary_col.green(), primary_col.blue(), 200))
            scan_pen.setWidthF(1.8)
            painter.setPen(scan_pen)
            painter.setBrush(QBrush(QColor(primary_col.red(), primary_col.green(), primary_col.blue(), 45)))
            # Draw 60 degree sweeping arc pie
            painter.drawPie(scan_rect, 0, 60 * 16)
            painter.restore()

        elif self._state == AgentState.SPEAKING:
            # Audio-responsive waveform ripple ring
            wave_pts = 16
            pen_speak = QPen(QColor(primary_col.red(), primary_col.green(), primary_col.blue(), 220))
            pen_speak.setWidthF(1.5)
            painter.setPen(pen_speak)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            for step in range(wave_pts):
                angle_deg = (step / wave_pts) * 360.0
                rad = math.radians(angle_deg)
                harm = 0.08 * math.sin(step * 3 + self._phase * 4.0)
                r_step = ring_radius * (1.0 + harm)
                px = center.x() + r_step * math.cos(rad)
                py = center.y() + r_step * math.sin(rad)
                painter.drawPoint(QPointF(px, py))

        # 3. Outer tech ring with state-specific dashes/rotation
        pen = QPen()
        ring_col = QColor(primary_col)
        ring_col.setAlpha(170)
        pen.setColor(ring_col)
        pen.setWidthF(1.5)

        if self._state == AgentState.THINKING:
            pen.setStyle(Qt.PenStyle.DashLine)
            pen.setDashPattern([4, 4])
        elif self._state == AgentState.WORKING:
            pen.setStyle(Qt.PenStyle.DashDotLine)
        elif self._state == AgentState.WAITING_FOR_PERMISSION:
            pen.setStyle(Qt.PenStyle.DotLine)
            pen.setWidthF(2.0)
        else:
            pen.setStyle(Qt.PenStyle.SolidLine)

        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)

        painter.save()
        painter.translate(center)
        painter.rotate(self._orbit_angle)
        rect = QRectF(-ring_radius, -ring_radius, ring_radius * 2, ring_radius * 2)
        painter.drawEllipse(rect)
        painter.restore()

        # 4. Inner glowing energy core
        inner_grad = QRadialGradient(center, core_radius)
        inner_bright = QColor(primary_col)
        inner_bright.setAlpha(240)
        inner_center = QColor(255, 255, 255, 245)

        inner_grad.setColorAt(0.0, inner_center)
        inner_grad.setColorAt(0.5, inner_bright)
        inner_grad.setColorAt(1.0, QColor(secondary_col.red(), secondary_col.green(), secondary_col.blue(), 100))

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(inner_grad))
        painter.drawEllipse(center, core_radius, core_radius)

        # 5. Floating satellite / orbital nodes for active states
        if self._state in (AgentState.THINKING, AgentState.WORKING, AgentState.SPEAKING):
            node_angle_rad = math.radians(self._orbit_angle)
            node_x = center.x() + (ring_radius * math.cos(node_angle_rad))
            node_y = center.y() + (ring_radius * math.sin(node_angle_rad))
            painter.setBrush(QBrush(QColor(255, 255, 255, 230)))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(QPointF(node_x, node_y), 2.4, 2.4)

            # Secondary opposing orbital node for WORKING
            if self._state == AgentState.WORKING:
                opp_angle_rad = math.radians(self._orbit_angle + 180.0)
                opp_x = center.x() + (ring_radius * math.cos(opp_angle_rad))
                opp_y = center.y() + (ring_radius * math.sin(opp_angle_rad))
                painter.drawEllipse(QPointF(opp_x, opp_y), 2.0, 2.0)

        painter.end()
