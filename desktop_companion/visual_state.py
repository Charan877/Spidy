"""
SPIDY Voice — Centralized Visual State Indicator System
======================================================
Defines the authoritative visual language, color tokens, icons, and rendering
primitives for SPIDY's operational states.

Visual Language:
1. IDLE (READY)        - Soft cyan (#38BDF8) steady luminous indicator, calm breathing
2. LISTENING           - Bright cyan (#00E5FF) illuminated status ring, microphone icon, reactive soundwave
3. THINKING            - Violet (#A855F7) rotating segmented ring, orbiting cognitive dots
4. SPEAKING            - Teal / green (#14B8A6) pulsing glow synchronized with audio amplitude
5. EXECUTING (WORKING) - Amber (#F59E0B) rotating segmented arc / progress indicator, gear icon
6. QUEUED              - Blue (#3B82F6) steady ring, queue icon
7. SUCCESS (COMPLETED) - Green (#22C55E) confirmation halo, checkmark
8. ERROR               - Red (#EF4444) stable warning ring, warning icon
9. CANCELLED           - Neutral gray (#94A3B8) muted ring, cancellation icon
"""

from dataclasses import dataclass
import math
from typing import Dict, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QRadialGradient,
)

from desktop_companion.protocol import AgentState


# ==============================================================================
# SPIDY Authoritative Haishoku Jiten Design System Tokens (Dark & Light)
# Inspired by Sanzo Wada's A Dictionary of Color Combinations
# ==============================================================================
class SpidyPalette:
    """Authoritative Haishoku Jiten design tokens for SPIDY's native Windows interface."""
    # Dark Mode (Ink Navy base + Porcelain ink)
    CANVAS_BG         = "#1C2834"
    SURFACE_ELEVATED  = "#263746"
    SURFACE_SECONDARY = "#314557"
    SURFACE_HOVER     = "#3B5266"
    SURFACE_ACTIVE    = "#466076"

    # Light Mode (Porcelain base + Ink Navy ink)
    LIGHT_CANVAS_BG         = "#F2E9DA"
    LIGHT_SURFACE_ELEVATED  = "#FAF5EC"
    LIGHT_SURFACE_SECONDARY = "#E5DAC7"
    LIGHT_SURFACE_HOVER     = "#DBD0BC"
    LIGHT_TEXT_PRIMARY      = "#1C2834"
    LIGHT_TEXT_SECONDARY    = "#415364"
    LIGHT_TEXT_MUTED        = "#6F7E8A"
    LIGHT_BORDER_SUBTLE     = "rgba(28, 40, 52, 0.12)"

    # Hairline Borders
    BORDER_SUBTLE     = "rgba(242, 233, 218, 0.12)"
    BORDER_MEDIUM     = "rgba(242, 233, 218, 0.20)"
    BORDER_FOCUS      = "rgba(200, 121, 91, 0.65)"

    # Haishoku Jiten Restrained Accents
    ACCENT_PERSIMMON    = "#C8795B"
    ACCENT_SAGE         = "#91A99A"
    ACCENT_GOLD         = "#D5B978"
    ACCENT_PORCELAIN    = "#F2E9DA"
    # Compatibility aliases mapped cleanly to Haishoku Jiten (no neon cyan)
    ACCENT_LAVENDER     = "#C8795B"
    ACCENT_PEACH        = "#C8795B"
    ACCENT_MINT         = "#91A99A"
    ACCENT_BUTTER       = "#D5B978"
    ACCENT_CYAN         = "#C8795B"
    ACCENT_CYAN_DIM     = "#A86046"
    ACCENT_CYAN_GLOW    = "rgba(200, 121, 91, 0.16)"
    ACCENT_TEAL         = "#91A99A"

    # Semantic Colors
    SUCCESS_GREEN       = "#91A99A"
    SUCCESS_GREEN_BG    = "rgba(145, 169, 154, 0.16)"
    DANGER_ROSE         = "#C45C54"
    DANGER_ROSE_BG      = "rgba(196, 92, 84, 0.16)"
    WARNING_AMBER       = "#D5B978"
    WARNING_AMBER_BG    = "rgba(213, 185, 120, 0.16)"

    # Dark Mode Text Roles (Porcelain Ramp)
    TEXT_PRIMARY        = "#F2E9DA"
    TEXT_SECONDARY      = "#CFC4B4"
    TEXT_MUTED          = "#98A6B2"
    TEXT_DISABLED       = "#687784"

    # QColor variants for QPainter operations
    Q_CANVAS_BG         = QColor(28, 40, 52, 250)
    Q_SURFACE_ELEVATED  = QColor(38, 55, 70, 248)
    Q_SURFACE_SECONDARY = QColor(49, 69, 87, 230)
    Q_BORDER_SUBTLE     = QColor(242, 233, 218, 30)
    Q_ACCENT_PERSIMMON  = QColor(200, 121, 91)
    Q_ACCENT_SAGE       = QColor(145, 169, 154)
    Q_ACCENT_GOLD       = QColor(213, 185, 120)
    Q_ACCENT_LAVENDER   = Q_ACCENT_PERSIMMON
    Q_ACCENT_PEACH      = Q_ACCENT_PERSIMMON
    Q_ACCENT_MINT       = Q_ACCENT_SAGE
    Q_ACCENT_BUTTER     = Q_ACCENT_GOLD
    Q_ACCENT_CYAN       = Q_ACCENT_PERSIMMON
    Q_ACCENT_TEAL       = Q_ACCENT_SAGE
    Q_TEXT_PRIMARY      = QColor(242, 233, 218)
    Q_TEXT_SECONDARY    = QColor(207, 196, 180)
    Q_TEXT_MUTED        = QColor(152, 166, 178)


@dataclass(frozen=True)
class VisualStateConfig:
    state: AgentState
    label: str
    color: QColor
    glow_color: QColor
    icon_type: str
    description: str


# Authoritative color tokens for operational states (Haishoku Jiten Palette)
STATE_CONFIGS: Dict[AgentState, VisualStateConfig] = {
    AgentState.IDLE: VisualStateConfig(
        state=AgentState.IDLE,
        label="Ready",
        color=QColor(242, 233, 218),         # Porcelain (#F2E9DA)
        glow_color=QColor(242, 233, 218, 28),
        icon_type="dot",
        description="SPIDY is ready for commands",
    ),
    AgentState.LISTENING: VisualStateConfig(
        state=AgentState.LISTENING,
        label="Listening",
        color=QColor(145, 169, 154),         # Sage (#91A99A)
        glow_color=QColor(145, 169, 154, 52),
        icon_type="mic",
        description="Actively listening to user voice",
    ),
    AgentState.THINKING: VisualStateConfig(
        state=AgentState.THINKING,
        label="Thinking",
        color=QColor(213, 185, 120),         # Soft gold (#D5B978)
        glow_color=QColor(213, 185, 120, 48),
        icon_type="orbit",
        description="Reasoning and processing request",
    ),
    AgentState.SPEAKING: VisualStateConfig(
        state=AgentState.SPEAKING,
        label="Speaking",
        color=QColor(200, 121, 91),          # Persimmon (#C8795B)
        glow_color=QColor(200, 121, 91, 55),
        icon_type="speaker",
        description="Speaking response aloud",
    ),
    AgentState.WORKING: VisualStateConfig(
        state=AgentState.WORKING,
        label="Working",
        color=QColor(145, 169, 154),         # Sage (#91A99A)
        glow_color=QColor(145, 169, 154, 45),
        icon_type="gear",
        description="Executing computer automation or tool",
    ),
    AgentState.QUEUED: VisualStateConfig(
        state=AgentState.QUEUED,
        label="Queued",
        color=QColor(207, 196, 180),         # Warm stone (#CFC4B4)
        glow_color=QColor(207, 196, 180, 35),
        icon_type="queue",
        description="Request queued in line",
    ),
    AgentState.SUCCESS: VisualStateConfig(
        state=AgentState.SUCCESS,
        label="Done",
        color=QColor(145, 169, 154),         # Sage (#91A99A)
        glow_color=QColor(145, 169, 154, 45),
        icon_type="check",
        description="Action completed successfully",
    ),
    AgentState.ERROR: VisualStateConfig(
        state=AgentState.ERROR,
        label="Error",
        color=QColor(196, 92, 84),           # Muted terracotta (#C45C54)
        glow_color=QColor(196, 92, 84, 50),
        icon_type="warning",
        description="Operation encountered an issue",
    ),
    AgentState.CANCELLED: VisualStateConfig(
        state=AgentState.CANCELLED,
        label="Cancelled",
        color=QColor(152, 166, 178),         # Cool mist (#98A6B2)
        glow_color=QColor(152, 166, 178, 30),
        icon_type="cancel",
        description="Task was cancelled",
    ),
    AgentState.OBSERVING: VisualStateConfig(
        state=AgentState.OBSERVING,
        label="Observing",
        color=QColor(145, 169, 154),         # Sage (#91A99A)
        glow_color=QColor(145, 169, 154, 40),
        icon_type="eye",
        description="Inspecting screen context",
    ),
    AgentState.WAITING_FOR_PERMISSION: VisualStateConfig(
        state=AgentState.WAITING_FOR_PERMISSION,
        label="Approve",
        color=QColor(200, 121, 91),          # Persimmon (#C8795B)
        glow_color=QColor(200, 121, 91, 60),
        icon_type="lock",
        description="Awaiting security authorization",
    ),
    AgentState.WAITING_FOR_USER: VisualStateConfig(
        state=AgentState.WAITING_FOR_USER,
        label="Waiting",
        color=QColor(213, 185, 120),         # Soft gold (#D5B978)
        glow_color=QColor(213, 185, 120, 40),
        icon_type="user",
        description="Waiting for user input",
    ),
    AgentState.WARNING: VisualStateConfig(
        state=AgentState.WARNING,
        label="Warning",
        color=QColor(213, 185, 120),         # Soft gold (#D5B978)
        glow_color=QColor(213, 185, 120, 45),
        icon_type="warning",
        description="Warning status",
    ),
    AgentState.DISCONNECTED: VisualStateConfig(
        state=AgentState.DISCONNECTED,
        label="Offline",
        color=QColor(152, 166, 178),         # Cool mist (#98A6B2)
        glow_color=QColor(152, 166, 178, 25),
        icon_type="offline",
        description="Disconnected from SPIDY backend",
    ),
}

DEFAULT_CONFIG = STATE_CONFIGS[AgentState.IDLE]


def get_visual_state_config(state: AgentState) -> VisualStateConfig:
    """Retrieve authoritative visual state presentation configuration."""
    return STATE_CONFIGS.get(state, DEFAULT_CONFIG)


def draw_state_halo_ring(
    painter: QPainter,
    cx: float,
    cy: float,
    head_r: float,
    state: AgentState,
    phase: float,
    amplitude: float = 0.0,
):
    """
    Renders a restrained 1px-1.5px hairline state ring around SPIDY's head.
    No radial glow blobs, no fake audio motion when amplitude is unavailable.
    """
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    cfg = get_visual_state_config(state)
    col = cfg.color
    r, g, b = col.red(), col.green(), col.blue()
    center_pt = QPointF(cx, cy)
    rim_r = head_r + 1.4
    painter.setBrush(Qt.BrushStyle.NoBrush)

    if state == AgentState.IDLE:
        breath = 0.5 + 0.5 * math.sin(phase * 1.2)
        painter.setPen(QPen(QColor(r, g, b, int(20 + 14 * breath)), 0.9))
        painter.drawEllipse(center_pt, rim_r, rim_r)

    elif state == AgentState.LISTENING:
        amp = min(1.0, amplitude * 2.5) if amplitude > 0.02 else 0.0
        ring_r = rim_r + (1.8 * amp)
        painter.setPen(QPen(QColor(r, g, b, int(115 + 95 * amp)), 1.25))
        painter.drawEllipse(center_pt, ring_r, ring_r)

    elif state == AgentState.THINKING:
        rot_deg = (phase * 70.0) % 360.0
        painter.setPen(QPen(QColor(r, g, b, 35), 0.9))
        painter.drawEllipse(center_pt, rim_r, rim_r)
        rect = QRectF(cx - rim_r, cy - rim_r, rim_r * 2.0, rim_r * 2.0)
        arc_pen = QPen(QColor(r, g, b, 175), 1.35, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        painter.setPen(arc_pen)
        painter.drawArc(rect, int(rot_deg * 16.0), int(90.0 * 16.0))

    elif state == AgentState.SPEAKING:
        # Driven strictly by real audio amplitude; calm steady hairline when unavailable
        amp = min(1.0, amplitude * 2.6) if amplitude > 0.02 else 0.0
        ring_r = rim_r + (2.0 * amp)
        painter.setPen(QPen(QColor(r, g, b, int(110 + 110 * amp)), 1.2 + 0.4 * amp))
        painter.drawEllipse(center_pt, ring_r, ring_r)

    elif state == AgentState.WORKING:
        rot_deg = (phase * 65.0) % 360.0
        painter.setPen(QPen(QColor(r, g, b, 35), 0.9))
        painter.drawEllipse(center_pt, rim_r, rim_r)
        rect = QRectF(cx - rim_r, cy - rim_r, rim_r * 2.0, rim_r * 2.0)
        arc_pen = QPen(QColor(r, g, b, 190), 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        painter.setPen(arc_pen)
        painter.drawArc(rect, int(rot_deg * 16.0), int(105.0 * 16.0))

    elif state == AgentState.WAITING_FOR_PERMISSION:
        pulse = 0.5 + 0.5 * math.sin(phase * 3.0)
        painter.setPen(QPen(QColor(r, g, b, int(145 + 75 * pulse)), 1.5))
        painter.drawEllipse(center_pt, rim_r + 0.4, rim_r + 0.4)

    elif state in (AgentState.SUCCESS, AgentState.ERROR, AgentState.WARNING, AgentState.OBSERVING):
        painter.setPen(QPen(QColor(r, g, b, 150), 1.25))
        painter.drawEllipse(center_pt, rim_r, rim_r)

    elif state == AgentState.QUEUED:
        painter.setPen(QPen(QColor(r, g, b, 85), 1.0))
        painter.drawEllipse(center_pt, rim_r, rim_r)

    else:
        painter.setPen(QPen(QColor(r, g, b, 45), 0.9))
        painter.drawEllipse(center_pt, rim_r, rim_r)

    painter.restore()


def draw_state_icon(
    painter: QPainter,
    center: QPointF,
    icon_type: str,
    color: QColor,
    phase: float,
    amplitude: float = 0.0,
):
    """Renders a minimal geometric icon representing the operational state."""
    cx, cy = center.x(), center.y()
    r = color.red()
    g = color.green()
    b = color.blue()

    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    if icon_type == "dot":
        # Calm resting dot
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor(r, g, b, 220)))
        painter.drawEllipse(QPointF(cx, cy), 2.2, 2.2)

    elif icon_type == "mic":
        # Pure acoustic pulse (zero microphone hardware glyphs)
        wave_amp = min(1.0, amplitude * 2.5) if amplitude > 0.01 else (0.3 + 0.3 * math.sin(phase * 3.0))
        painter.setPen(QPen(QColor(r, g, b, int(140 + 95 * wave_amp)), 1.1, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawArc(QRectF(cx - 2.2, cy - 2.8, 4.4, 5.6), -70 * 16, 140 * 16)
        painter.drawArc(QRectF(cx - 3.8, cy - 4.2, 7.6, 8.4), -70 * 16, 140 * 16)

    elif icon_type == "orbit":
        # 3 orbiting dots
        painter.setPen(Qt.PenStyle.NoPen)
        for i in range(3):
            angle = phase * 3.2 + i * (2.0 * math.pi / 3.0)
            ox = cx + 3.2 * math.cos(angle)
            oy = cy + 3.2 * math.sin(angle)
            a = int(140 + 100 * ((math.sin(angle) + 1.0) / 2.0))
            painter.setBrush(QBrush(QColor(r, g, b, a)))
            painter.drawEllipse(QPointF(ox, oy), 1.2, 1.2)

    elif icon_type == "speaker":
        # Small speaker cone + wave
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor(r, g, b, 230)))
        # Cone base
        painter.drawRect(QRectF(cx - 3.2, cy - 1.8, 2.0, 3.6))
        # Cone flare
        poly = QPolygonF([
            QPointF(cx - 1.4, cy - 1.8),
            QPointF(cx + 1.0, cy - 3.4),
            QPointF(cx + 1.0, cy + 3.4),
            QPointF(cx - 1.4, cy + 1.8),
        ])
        painter.drawPolygon(poly)
        # Sound wave arc
        painter.setPen(QPen(QColor(r, g, b, 210), 0.9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawArc(QRectF(cx + 0.2, cy - 3.0, 3.8, 6.0), -60 * 16, 120 * 16)

    elif icon_type == "gear":
        # Minimal action gear / rotating hub
        painter.setPen(QPen(QColor(r, g, b, 225), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QPointF(cx, cy), 2.2, 2.2)
        # 4 rotating teeth ticks
        rot = phase * 1.8
        for i in range(4):
            a = rot + i * (math.pi / 2.0)
            p1 = QPointF(cx + 2.4 * math.cos(a), cy + 2.4 * math.sin(a))
            p2 = QPointF(cx + 3.8 * math.cos(a), cy + 3.8 * math.sin(a))
            painter.drawLine(p1, p2)

    elif icon_type == "queue":
        # Stacked micro-lines
        painter.setPen(QPen(QColor(r, g, b, 220), 1.1, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(QPointF(cx - 3.0, cy - 2.4), QPointF(cx + 3.0, cy - 2.4))
        painter.drawLine(QPointF(cx - 3.0, cy), QPointF(cx + 3.0, cy))
        painter.drawLine(QPointF(cx - 3.0, cy + 2.4), QPointF(cx + 3.0, cy + 2.4))

    elif icon_type == "check":
        # Smooth checkmark
        path = QPainterPath()
        path.moveTo(cx - 3.2, cy + 0.2)
        path.lineTo(cx - 0.8, cy + 2.8)
        path.lineTo(cx + 3.6, cy - 2.8)
        painter.setPen(QPen(QColor(r, g, b, 240), 1.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)

    elif icon_type == "warning":
        # Warning triangle
        tri = QPolygonF([
            QPointF(cx, cy - 3.8),
            QPointF(cx - 3.8, cy + 3.2),
            QPointF(cx + 3.8, cy + 3.2),
        ])
        painter.setPen(QPen(QColor(r, g, b, 230), 1.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPolygon(tri)
        # Exclamation point
        painter.setPen(QPen(QColor(r, g, b, 240), 1.0))
        painter.drawLine(QPointF(cx, cy - 1.5), QPointF(cx, cy + 0.8))
        painter.drawPoint(QPointF(cx, cy + 2.2))

    elif icon_type == "cancel":
        # Circle with cross/minus
        painter.setPen(QPen(QColor(r, g, b, 200), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QPointF(cx, cy), 3.2, 3.2)
        painter.drawLine(QPointF(cx - 2.0, cy), QPointF(cx + 2.0, cy))

    else:
        # Default dot
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor(r, g, b, 200)))
        painter.drawEllipse(QPointF(cx, cy), 2.0, 2.0)

    painter.restore()
