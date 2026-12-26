"""
SPIDY Unified Developer Workspace
=================================
Premium, layered AI command centre with purposeful native PySide6 motion:
- Warm ivory & soft graphite tonal surfaces with restrained cyan/blue accents
- Layered elevation shadows with hover depth transitions
- Smooth window entrance + subtle staggered section reveal
- Eased telemetry value transitions (only between real backend readings)
- Animated market chart line drawing + state-aware typing/activity indicators
- Clean animation teardown on hide/close + reduced-motion support
"""

from __future__ import annotations

import json
import math
import os
import threading
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from typing import Any, Dict, List, Optional

from PySide6.QtCore import (
    QEasingCurve,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRectF,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
    Slot,
)
from PySide6.QtGui import QBrush, QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QGraphicsDropShadowEffect,
    QGraphicsOpacityEffect,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)


_DEFAULT_BASE_URL = os.environ.get("SPIDY_SERVER_HTTP_URL", "http://127.0.0.1:8340")

_THEME = {
    "bg_top": "#F6F5F0",          # Warm ivory top
    "bg_bot": "#EEECE6",          # Soft warm stone bottom
    "surface_top": "#FFFFFF",     # Card top highlight
    "surface_bot": "#FAF9F6",     # Card subtle tonal base
    "recessed": "#F1EFEA",        # Recessed input/chip surface
    "hover": "#EAE7E0",
    "border": "#E3E0D7",          # Crisp hairline border
    "border_hover": "#CBC7BC",
    "text": "#18181B",            # Deep graphite primary
    "text_sec": "#52525B",
    "text_muted": "#71717A",
    "accent": "#0284C7",          # Restrained cyan-blue
    "accent_hover": "#0369A1",
    "accent_soft": "#E0F2FE",
    "green": "#15803D",
    "red": "#DC2626",
    "console_top": "#171B22",     # Integrated developer console
    "console_bot": "#11141A",
    "console_fg": "#E4E7EC",
}


class WorkspaceCanvas(QWidget):
    """Subtle static ambient background warmth + tonal vertical depth."""

    def paintEvent(self, event):
        painter = QPainter(self)
        rect = QRectF(self.rect())
        bg_grad = QLinearGradient(0, 0, 0, rect.height())
        bg_grad.setColorAt(0.0, QColor(_THEME["bg_top"]))
        bg_grad.setColorAt(1.0, QColor(_THEME["bg_bot"]))
        painter.fillRect(rect, bg_grad)

        # Very subtle top-center ambient cyan-ivory warmth (static, never competing)
        amb = QRadialGradient(QPointF(rect.width() * 0.5, 0.0), max(320.0, rect.width() * 0.55))
        amb.setColorAt(0.0, QColor(2, 132, 199, 10))
        amb.setColorAt(1.0, QColor(2, 132, 199, 0))
        painter.fillRect(rect, amb)


class ElevatedPanel(QFrame):
    """Layered surface with refined shadow and smooth hover elevation."""

    def __init__(self, primary: bool = False, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._primary = primary
        self._reduced_motion = False
        self._hover_t = 0.0
        self.setObjectName("PrimaryPanel" if primary else "Panel")

        self._shadow = QGraphicsDropShadowEffect(self)
        self._shadow.setBlurRadius(18.0 if not primary else 22.0)
        self._shadow.setOffset(0.0, 3.0 if not primary else 4.0)
        self._shadow.setColor(QColor(24, 24, 27, 14 if not primary else 18))
        self.setGraphicsEffect(self._shadow)

        self._hover_anim = QVariantAnimation(self)
        self._hover_anim.setDuration(160)
        self._hover_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._hover_anim.valueChanged.connect(self._on_hover_step)

    def set_reduced_motion(self, enabled: bool):
        self._reduced_motion = bool(enabled)
        if self._reduced_motion and self._hover_anim.state() == QVariantAnimation.State.Running:
            self._hover_anim.stop()

    def stop_animations(self):
        if self._hover_anim.state() == QVariantAnimation.State.Running:
            self._hover_anim.stop()

    def _on_hover_step(self, val):
        self._hover_t = float(val)
        base_blur = 22.0 if self._primary else 18.0
        base_off = 4.0 if self._primary else 3.0
        base_a = 18 if self._primary else 14
        self._shadow.setBlurRadius(base_blur + 6.0 * self._hover_t)
        self._shadow.setOffset(0.0, base_off + 2.0 * self._hover_t)
        self._shadow.setColor(QColor(24, 24, 27, int(base_a + 10 * self._hover_t)))

    def enterEvent(self, event):
        super().enterEvent(event)
        if self._reduced_motion:
            self._on_hover_step(1.0)
            return
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._hover_t)
        self._hover_anim.setEndValue(1.0)
        self._hover_anim.start()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        if self._reduced_motion:
            self._on_hover_step(0.0)
            return
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._hover_t)
        self._hover_anim.setEndValue(0.0)
        self._hover_anim.start()


class AnimatedMetricLabel(QLabel):
    """Eases numeric telemetry transitions between real backend values (never fabricates data)."""

    def __init__(self, initial: str = "—", parent: Optional[QWidget] = None):
        super().__init__(initial, parent)
        self._current_num: Optional[float] = None
        self._fmt: str = "{:.1f}%"
        self._reduced_motion: bool = False
        self._num_anim = QVariantAnimation(self)
        self._num_anim.setDuration(320)
        self._num_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._num_anim.valueChanged.connect(self._on_num_step)

    def set_reduced_motion(self, enabled: bool):
        self._reduced_motion = bool(enabled)
        if self._reduced_motion and self._num_anim.state() == QVariantAnimation.State.Running:
            self._num_anim.stop()

    def stop_animations(self):
        if self._num_anim.state() == QVariantAnimation.State.Running:
            self._num_anim.stop()

    def set_numeric_value(self, value: Optional[float], fmt: str = "{:.1f}%", fallback: str = "Unavailable"):
        if value is None:
            self.stop_animations()
            self._current_num = None
            self.setText(fallback)
            return
        target = float(value)
        self._fmt = fmt
        if self._reduced_motion or self._current_num is None or abs(target - self._current_num) < 0.05:
            self._current_num = target
            self.setText(self._fmt.format(target))
            return
        start = self._current_num
        self._current_num = target
        self._num_anim.stop()
        self._num_anim.setStartValue(start)
        self._num_anim.setEndValue(target)
        self._num_anim.start()

    def _on_num_step(self, val):
        self.setText(self._fmt.format(float(val)))


class ActivityDotsIndicator(QWidget):
    """Restrained 3-dot indicator active ONLY during Thinking / Working / Command execution."""

    def __init__(self, color_hex: str = _THEME["accent"], parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._color = QColor(color_hex)
        self._phase = 0.0
        self._active = False
        self._reduced_motion = False
        self.setFixedSize(26, 14)
        self.setVisible(False)
        self._timer = QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._tick)

    def set_reduced_motion(self, enabled: bool):
        self._reduced_motion = bool(enabled)
        if self._reduced_motion and self._timer.isActive():
            self._timer.stop()
            self.update()

    def set_active(self, active: bool):
        self._active = bool(active)
        self.setVisible(self._active)
        if self._active and not self._reduced_motion:
            if not self._timer.isActive():
                self._timer.start()
        else:
            if self._timer.isActive():
                self._timer.stop()
        self.update()

    def _tick(self):
        self._phase = (self._phase + 0.18) % (2.0 * math.pi)
        self.update()

    def paintEvent(self, event):
        if not self._active:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        cy = self.height() / 2.0
        for i in range(3):
            cx = 5.0 + i * 8.0
            wave = 0.55 if self._reduced_motion else (0.35 + 0.65 * (0.5 + 0.5 * math.sin(self._phase - i * 0.9)))
            col = QColor(self._color.red(), self._color.green(), self._color.blue(), int(90 + 165 * wave))
            painter.setBrush(col)
            painter.drawEllipse(QPointF(cx, cy), 2.1, 2.1)


class MarketChartWidget(QWidget):
    """Warm-light QPainter time-series chart with smooth line-draw animation."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setMinimumHeight(185)
        self.setMaximumHeight(215)
        self._symbol: str = ""
        self._range: str = "1M"
        self._currency: str = "USD"
        self._points: List[Dict[str, Any]] = []
        self._freshness: str = "LOADING"
        self._error: Optional[str] = None
        self._draw_progress: float = 1.0
        self._reduced_motion: bool = False

        self._draw_anim = QVariantAnimation(self)
        self._draw_anim.setDuration(420)
        self._draw_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._draw_anim.valueChanged.connect(self._on_draw_step)

    def set_reduced_motion(self, enabled: bool):
        self._reduced_motion = bool(enabled)
        if self._reduced_motion and self._draw_anim.state() == QVariantAnimation.State.Running:
            self._draw_anim.stop()
            self._draw_progress = 1.0
            self.update()

    def stop_animations(self):
        if self._draw_anim.state() == QVariantAnimation.State.Running:
            self._draw_anim.stop()

    def _on_draw_step(self, val):
        self._draw_progress = float(val)
        self.update()

    def set_series(
        self,
        symbol: str,
        range_key: str,
        points: List[Dict[str, Any]],
        freshness: str,
        currency: str = "USD",
        error: Optional[str] = None,
    ):
        self._symbol = symbol
        self._range = range_key
        self._points = list(points or [])
        self._freshness = (freshness or "UNAVAILABLE").upper()
        self._currency = currency or "USD"
        self._error = error

        self._draw_anim.stop()
        if self._points and not self._reduced_motion:
            self._draw_progress = 0.0
            self._draw_anim.setStartValue(0.0)
            self._draw_anim.setEndValue(1.0)
            self._draw_anim.start()
        else:
            self._draw_progress = 1.0
            self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setBrush(QColor(_THEME["recessed"]))
        painter.setPen(QPen(QColor(_THEME["border"]), 1.0))
        painter.drawRoundedRect(rect, 8.0, 8.0)

        if not self._points:
            painter.setPen(QColor(_THEME["text_sec"]))
            painter.setFont(QFont("Segoe UI", 10))
            if self._freshness == "LOADING":
                msg = f"Loading market series for {self._symbol or 'symbol'}..."
            elif self._error:
                msg = f"Market data unavailable ({self._error})"
            else:
                msg = "No live market data available from provider"
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, msg)
            return

        pad_l, pad_r, pad_t, pad_b = 58.0, 16.0, 14.0, 24.0
        plot = QRectF(
            rect.left() + pad_l,
            rect.top() + pad_t,
            max(40.0, rect.width() - pad_l - pad_r),
            max(40.0, rect.height() - pad_t - pad_b),
        )

        closes = [float(p["close"]) for p in self._points]
        min_v = min(closes)
        max_v = max(closes)
        span = max(1e-6, max_v - min_v)
        min_v -= span * 0.06
        max_v += span * 0.06
        span = max(1e-6, max_v - min_v)

        grid_pen = QPen(QColor(24, 24, 27, 16), 1.0)
        label_pen = QPen(QColor(_THEME["text_muted"]))
        painter.setFont(QFont("Consolas", 8))

        for i in range(4):
            frac = i / 3.0
            y = plot.bottom() - frac * plot.height()
            painter.setPen(grid_pen)
            painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            val = min_v + frac * span
            painter.setPen(label_pen)
            painter.drawText(
                QRectF(rect.left() + 4.0, y - 9.0, pad_l - 10.0, 18.0),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                f"{val:,.2f}",
            )

        is_up = closes[-1] >= closes[0]
        line_color = QColor(_THEME["green"] if is_up else _THEME["red"])

        n = len(self._points)
        pts: List[QPointF] = []
        for idx, p in enumerate(self._points):
            x = plot.left() + (idx / max(1, n - 1)) * plot.width()
            y = plot.bottom() - ((float(p["close"]) - min_v) / span) * plot.height()
            pts.append(QPointF(x, y))

        # Clip horizontal draw progress smoothly during entrance
        painter.save()
        clip_w = max(2.0, plot.width() * max(0.0, min(1.0, self._draw_progress)) + 6.0)
        painter.setClipRect(QRectF(plot.left() - 2.0, plot.top() - 4.0, clip_w, plot.height() + 8.0))

        path = QPainterPath()
        path.moveTo(pts[0])
        for pt in pts[1:]:
            path.lineTo(pt)

        fill_path = QPainterPath(path)
        fill_path.lineTo(QPointF(pts[-1].x(), plot.bottom()))
        fill_path.lineTo(QPointF(pts[0].x(), plot.bottom()))
        fill_path.closeSubpath()
        fill_grad = QLinearGradient(0, plot.top(), 0, plot.bottom())
        fill_grad.setColorAt(0.0, QColor(line_color.red(), line_color.green(), line_color.blue(), 34))
        fill_grad.setColorAt(1.0, QColor(line_color.red(), line_color.green(), line_color.blue(), 4))
        painter.fillPath(fill_path, QBrush(fill_grad))

        painter.setPen(QPen(line_color, 2.0))
        painter.drawPath(path)
        painter.restore()

        if self._draw_progress >= 0.96:
            painter.setBrush(line_color)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(pts[-1], 3.5, 3.5)

        painter.setPen(label_pen)
        fmt = "%H:%M" if self._range == "1D" else "%b %d"
        t_start = datetime.fromtimestamp(int(self._points[0]["ts"])).strftime(fmt)
        t_end = datetime.fromtimestamp(int(self._points[-1]["ts"])).strftime(fmt)
        painter.drawText(
            QRectF(plot.left(), plot.bottom() + 3.0, 100.0, 16.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            t_start,
        )
        painter.drawText(
            QRectF(plot.right() - 100.0, plot.bottom() + 3.0, 100.0, 16.0),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            t_end,
        )


class DeveloperWorkspaceWindow(QWidget):
    """Layered, motion-refined SPIDY desktop AI command centre."""

    send_command = Signal(str)
    inspect_screen_requested = Signal()
    permission_decided = Signal(str, str)
    cancel_task_requested = Signal(str)
    _async_result = Signal(str, object)
    _live_event_received = Signal(str, object)

    _TERMINAL_TASK_STATUSES = frozenset(
        {"SUCCEEDED", "FAILED", "CANCELLED", "COMPLETED", "ERROR"}
    )
    _SPEECH_LIFECYCLE_MAP = {
        "started": "AUDIO_PLAYBACK_STARTED",
        "progress": "AUDIO_PLAYBACK_PROGRESS",
        "ended": "AUDIO_PLAYBACK_ENDED",
        "interrupted": "AUDIO_PLAYBACK_INTERRUPTED",
        "failed": "AUDIO_PLAYBACK_INTERRUPTED",
    }
    _TASK_BUS_EVENT_STATUS = {
        "TASK_START": "RUNNING",
        "TASK_STEP_START": "RUNNING",
        "TASK_STEP_COMPLETE": "RUNNING",
        "TASK_STEP_FAILED": "FAILED",
        "TASK_OBSERVATION": "RUNNING",
        "TASK_VERIFYING": "VERIFYING",
        "TASK_SUCCESS": "SUCCEEDED",
        "TASK_COMPLETE": "COMPLETED",
        "TASK_FAILURE": "FAILED",
        "TASK_CANCELLED": "CANCELLED",
    }

    def __init__(self, ws_client: Optional[Any] = None, base_url: str = _DEFAULT_BASE_URL, parent: Optional[QWidget] = None):
        super().__init__(parent, Qt.WindowType.Window)
        self.ws_client = ws_client
        self._base_url = base_url.rstrip("/")
        self._selected_symbol = "^NSEI"
        self._selected_range = "1M"
        self._pending_terminal_cmd: Optional[str] = None
        self._permission_cards: Dict[str, QWidget] = {}
        self._live_tasks: Dict[str, Dict[str, Any]] = {}
        self._last_task_fingerprints: Dict[str, tuple] = {}
        self._ws_connected: bool = bool(getattr(ws_client, "is_connected", False)) if ws_client is not None else False
        self._is_two_col: Optional[bool] = None
        self._reduced_motion: bool = False
        self._entrance_played: bool = False
        self._active_anims: List[Any] = []

        self.setWindowTitle("SPIDY")
        self.resize(1120, 740)
        self.setMinimumSize(680, 520)
        self._apply_stylesheet()

        self._async_result.connect(self._on_async_result)
        self._live_event_received.connect(self._dispatch_live_event_on_ui_thread)
        self._build_ui()

        self._auto_timer = QTimer(self)
        self._auto_timer.setInterval(20000)
        self._auto_timer.timeout.connect(self.refresh_all)

    def set_reduced_motion(self, enabled: bool):
        self._reduced_motion = bool(enabled)
        if hasattr(self, "btn_motion"):
            self.btn_motion.setText("Motion: Off" if self._reduced_motion else "Motion: On")
        for panel in getattr(self, "_elevated_panels", []):
            panel.set_reduced_motion(self._reduced_motion)
        for lbl in getattr(self, "_animated_metrics", []):
            lbl.set_reduced_motion(self._reduced_motion)
        for ind in getattr(self, "_activity_indicators", []):
            ind.set_reduced_motion(self._reduced_motion)
        if hasattr(self, "market_chart"):
            self.market_chart.set_reduced_motion(self._reduced_motion)

    def _stop_all_animations(self):
        for anim in list(self._active_anims):
            try:
                anim.stop()
            except Exception:
                pass
        self._active_anims.clear()
        for panel in getattr(self, "_elevated_panels", []):
            panel.stop_animations()
        for lbl in getattr(self, "_animated_metrics", []):
            lbl.stop_animations()
        for ind in getattr(self, "_activity_indicators", []):
            ind.set_active(False)
        if hasattr(self, "market_chart"):
            self.market_chart.stop_animations()

    def showEvent(self, event):
        super().showEvent(event)
        if not self._auto_timer.isActive():
            self._auto_timer.start()
        self.refresh_all()

    def hideEvent(self, event):
        self._stop_all_animations()
        if self._auto_timer.isActive():
            self._auto_timer.stop()
        super().hideEvent(event)

    def closeEvent(self, event):
        self._stop_all_animations()
        if self._auto_timer.isActive():
            self._auto_timer.stop()
        super().closeEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._relayout_grid()

    def open_and_focus(self, section: Optional[str] = None, reserved_top_y: Optional[int] = None):
        """Open or focus the workspace cleanly below the Dynamic Island with a restrained entrance."""
        target_geom = None
        screen = self.screen() or QApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            if avail.isValid():
                w = min(self.width(), max(680, avail.width() - 32))
                title_bar_h = 32 if self.frameGeometry().height() <= self.geometry().height() else (self.frameGeometry().height() - self.geometry().height())
                min_frame_top = reserved_top_y if reserved_top_y is not None else (avail.top() + 72)
                max_h = max(480, avail.bottom() - min_frame_top - title_bar_h - 12)
                h = min(self.height(), max_h)
                x = avail.left() + max(16, (avail.width() - w) // 2)
                client_y = max(avail.top() + title_bar_h + 8, min(min_frame_top + title_bar_h, avail.bottom() - h - 8))
                target_geom = (x, client_y, w, h)
                self.setGeometry(x, client_y, w, h)

        was_hidden = not self.isVisible()
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()

        if was_hidden and not self._reduced_motion:
            self._play_entrance_motion(target_geom)

    def _play_entrance_motion(self, target_geom):
        self._stop_all_animations()
        try:
            self.setWindowOpacity(0.0)
            fade = QPropertyAnimation(self, b"windowOpacity", self)
            fade.setDuration(190)
            fade.setStartValue(0.0)
            fade.setEndValue(1.0)
            fade.setEasingCurve(QEasingCurve.Type.OutCubic)
            self._active_anims.append(fade)
            fade.start()

            if target_geom is not None:
                x, y, _w, _h = target_geom
                slide = QPropertyAnimation(self, b"pos", self)
                slide.setDuration(210)
                slide.setStartValue(QPoint(x, y + 10))
                slide.setEndValue(QPoint(x, y))
                slide.setEasingCurve(QEasingCurve.Type.OutCubic)
                self._active_anims.append(slide)
                slide.start()
        except Exception:
            self.setWindowOpacity(1.0)

    def _apply_stylesheet(self):
        self.setStyleSheet(f"""
            QWidget {{
                background-color: transparent;
                color: {_THEME['text']};
                font-family: "Segoe UI";
                font-size: 13px;
            }}
            QLabel {{
                background: transparent;
            }}
            QScrollArea {{
                border: none;
                background: transparent;
            }}
            QFrame#TelemetryStrip {{
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 {_THEME['surface_top']}, stop:1 {_THEME['surface_bot']});
                border: 1px solid {_THEME['border']};
                border-radius: 10px;
            }}
            QFrame#Panel {{
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 {_THEME['surface_top']}, stop:1 {_THEME['surface_bot']});
                border: 1px solid {_THEME['border']};
                border-radius: 10px;
            }}
            QFrame#PrimaryPanel {{
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 {_THEME['surface_top']}, stop:1 {_THEME['surface_bot']});
                border: 1px solid {_THEME['border']};
                border-top: 2px solid {_THEME['accent']};
                border-radius: 10px;
            }}
            QFrame#Panel:hover, QFrame#PrimaryPanel:hover {{
                border-color: {_THEME['border_hover']};
            }}
            QFrame.VDivider {{
                background-color: {_THEME['border']};
                max-width: 1px;
                min-width: 1px;
            }}
            QPushButton.PrimaryBtn {{
                background-color: {_THEME['accent']};
                color: #FFFFFF;
                border: none;
                border-radius: 8px;
                padding: 6px 14px;
                font-weight: 600;
            }}
            QPushButton.PrimaryBtn:hover {{
                background-color: {_THEME['accent_hover']};
            }}
            QPushButton.PrimaryBtn:pressed {{
                background-color: #075985;
            }}
            QPushButton.GhostBtn {{
                background-color: {_THEME['recessed']};
                color: {_THEME['text']};
                border: 1px solid {_THEME['border']};
                border-radius: 8px;
                padding: 5px 10px;
                font-weight: 500;
            }}
            QPushButton.GhostBtn:hover {{
                background-color: {_THEME['hover']};
                border-color: {_THEME['border_hover']};
            }}
            QPushButton.GhostBtn[active="true"] {{
                background-color: {_THEME['accent_soft']};
                border-color: {_THEME['accent']};
                color: {_THEME['accent']};
            }}
            QLineEdit, QListWidget, QPlainTextEdit {{
                background-color: {_THEME['recessed']};
                color: {_THEME['text']};
                border: 1px solid {_THEME['border']};
                border-radius: 8px;
                padding: 6px 10px;
                selection-background-color: {_THEME['accent']};
                selection-color: #FFFFFF;
            }}
            QLineEdit:focus {{
                border: 1.5px solid {_THEME['accent']};
                background-color: #FFFFFF;
            }}
            QListWidget::item {{
                padding: 4px 6px;
                border-radius: 6px;
            }}
            QListWidget::item:selected {{
                background-color: {_THEME['accent_soft']};
                color: {_THEME['text']};
            }}
            QPlainTextEdit#TerminalOutput {{
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 {_THEME['console_top']}, stop:1 {_THEME['console_bot']});
                color: {_THEME['console_fg']};
                border: 1px solid #262C38;
                border-radius: 8px;
                padding: 8px 10px;
            }}
            QLabel.SectionTitle {{
                font-size: 13px;
                font-weight: 600;
                color: {_THEME['text']};
            }}
            QLabel.PrimaryTitle {{
                font-size: 15px;
                font-weight: 600;
                color: {_THEME['text']};
            }}
            QLabel.Muted {{
                color: {_THEME['text_muted']};
                font-size: 11.5px;
            }}
            QLabel.TelemetryVal {{
                font-family: "Consolas";
                font-size: 13px;
                font-weight: 600;
                color: {_THEME['text']};
            }}
            QLabel.StatusPill {{
                background-color: {_THEME['accent_soft']};
                color: {_THEME['accent']};
                border-radius: 6px;
                padding: 2px 8px;
                font-size: 11px;
                font-weight: 600;
            }}
        """)

    def _make_panel(self, title: str, primary: bool = False) -> tuple[ElevatedPanel, QVBoxLayout, QHBoxLayout]:
        panel = ElevatedPanel(primary=primary)
        self._elevated_panels.append(panel)
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        t_lbl = QLabel(title)
        t_lbl.setProperty("class", "PrimaryTitle" if primary else "SectionTitle")
        hdr.addWidget(t_lbl)
        hdr.addStretch()
        lay.addLayout(hdr)
        return panel, lay, hdr

    def _build_ui(self):
        self._elevated_panels: List[ElevatedPanel] = []
        self._animated_metrics: List[AnimatedMetricLabel] = []
        self._activity_indicators: List[ActivityDotsIndicator] = []

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        # Primary production surface: empty-by-default 2.5D atmospheric spatial workspace
        from desktop_companion.spatial_workspace import (
            SpatialCommandCapsule,
            SpatialWorkspaceCanvas,
        )
        from PySide6.QtGui import QKeySequence, QShortcut

        self.spatial_canvas = SpatialWorkspaceCanvas(self)
        self.spatial_canvas.command_summon_requested.connect(self.toggle_command_capsule)
        self.spatial_canvas.ask_spidy_requested.connect(self._on_spatial_ask_spidy)
        outer.addWidget(self.spatial_canvas, 1)

        self.spatial_command = SpatialCommandCapsule(self.spatial_canvas)
        self.spatial_command.submitted.connect(self._on_spatial_command_submitted)
        self.spatial_command.dismissed.connect(self.spatial_canvas.setFocus)

        self._sc_spatial_cmd = QShortcut(QKeySequence("Ctrl+Space"), self)
        self._sc_spatial_cmd.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._sc_spatial_cmd.activated.connect(self.toggle_command_capsule)

        # Legacy dashboard widgets retained hidden for API/test compatibility
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.hide()
        outer.addWidget(self.scroll)

        self.canvas = WorkspaceCanvas()
        self.root_lay = QVBoxLayout(self.canvas)
        self.root_lay.setContentsMargins(18, 16, 18, 18)
        self.root_lay.setSpacing(14)
        self.scroll.setWidget(self.canvas)

        self.telemetry_strip = self._build_telemetry_strip()
        self.root_lay.addWidget(self.telemetry_strip)

        # Step 4: Content-driven Dynamic Self-Adapting Workspace surface
        # (hidden when empty so idle state has zero clutter; coexists with existing panels).
        self.dynamic_surface = DynamicCompositionSurface(self.canvas)
        self.root_lay.addWidget(self.dynamic_surface)

        self.grid_host = QWidget()
        self.grid = QGridLayout(self.grid_host)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(14)
        self.root_lay.addWidget(self.grid_host, 1)

        self.panel_conversation = self._build_conversation_panel()
        self.panel_context = self._build_context_stack_panel()
        self.panel_markets = self._build_markets_panel()
        self.panel_terminal = self._build_terminal_panel()
        self.panel_dev = self._build_dev_panel()
        self.panel_google = self._build_google_panel()

        self._relayout_grid(force=True)

    def _relayout_grid(self, force: bool = False):
        two_col = self.width() >= 900
        if not force and two_col == self._is_two_col:
            return
        self._is_two_col = two_col

        panels = [
            self.panel_conversation,
            self.panel_context,
            self.panel_markets,
            self.panel_terminal,
            self.panel_dev,
            self.panel_google,
        ]
        for p in panels:
            self.grid.removeWidget(p)

        if two_col:
            self.grid.addWidget(self.panel_conversation, 0, 0, 1, 7)
            self.grid.addWidget(self.panel_context, 0, 7, 1, 5)
            self.grid.addWidget(self.panel_markets, 1, 0, 1, 12)
            self.grid.addWidget(self.panel_terminal, 2, 0, 1, 6)
            self.grid.addWidget(self.panel_dev, 2, 6, 1, 6)
            self.grid.addWidget(self.panel_google, 3, 0, 1, 12)
            for c in range(12):
                self.grid.setColumnStretch(c, 1)
        else:
            for row, p in enumerate(panels):
                self.grid.addWidget(p, row, 0, 1, 12)
            for c in range(12):
                self.grid.setColumnStretch(c, 1)

    # ------------------------------------------------------------------
    # Section Builders
    # ------------------------------------------------------------------
    def _build_telemetry_strip(self) -> QFrame:
        strip = QFrame()
        strip.setObjectName("TelemetryStrip")
        shadow = QGraphicsDropShadowEffect(strip)
        shadow.setBlurRadius(14.0)
        shadow.setOffset(0.0, 2.0)
        shadow.setColor(QColor(24, 24, 27, 12))
        strip.setGraphicsEffect(shadow)

        lay = QHBoxLayout(strip)
        lay.setContentsMargins(14, 8, 14, 8)
        lay.setSpacing(12)

        self._sys_vals: Dict[str, QLabel] = {}
        metrics = [
            ("cpu", "CPU", True),
            ("ram", "RAM", True),
            ("gpu", "GPU", True),
            ("disk", "Disk free", True),
            ("net", "Net", False),
            ("mic", "Mic", False),
            ("worker", "Worker", False),
            ("ws", "Clients", False),
        ]
        for idx, (k, label, is_numeric) in enumerate(metrics):
            if idx > 0:
                div = QFrame()
                div.setProperty("class", "VDivider")
                lay.addWidget(div)
            cell = QVBoxLayout()
            cell.setSpacing(1)
            l_w = QLabel(label)
            l_w.setProperty("class", "Muted")
            if is_numeric:
                v_w = AnimatedMetricLabel("—")
                self._animated_metrics.append(v_w)
            else:
                v_w = QLabel("—")
            v_w.setProperty("class", "TelemetryVal")
            cell.addWidget(l_w)
            cell.addWidget(v_w)
            lay.addLayout(cell, 1)
            self._sys_vals[k] = v_w

        self.sys_backend_pill = QLabel("Checking")
        self.sys_backend_pill.setProperty("class", "StatusPill")
        lay.addWidget(self.sys_backend_pill)

        self.btn_motion = QPushButton("Motion: On")
        self.btn_motion.setProperty("class", "GhostBtn")
        self.btn_motion.clicked.connect(lambda: self.set_reduced_motion(not self._reduced_motion))
        lay.addWidget(self.btn_motion)

        btn_ref = QPushButton("Refresh")
        btn_ref.setProperty("class", "GhostBtn")
        btn_ref.clicked.connect(self.refresh_overview)
        lay.addWidget(btn_ref)
        return strip

    def _build_conversation_panel(self) -> ElevatedPanel:
        panel, lay, hdr = self._make_panel("Conversation", primary=True)
        self.conv_activity = ActivityDotsIndicator()
        self._activity_indicators.append(self.conv_activity)
        hdr.addWidget(self.conv_activity)

        self.conv_state_pill = QLabel("Idle")
        self.conv_state_pill.setProperty("class", "StatusPill")
        hdr.addWidget(self.conv_state_pill)

        self.chat_history = QListWidget()
        self.chat_history.setWordWrap(True)
        self.chat_history.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.chat_history.setMinimumHeight(185)
        lay.addWidget(self.chat_history, 1)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.chat_input = QLineEdit()
        self.chat_input.setPlaceholderText("Ask SPIDY anything or give a task...")
        self.chat_input.returnPressed.connect(self._send_chat)
        btn_send = QPushButton("Send")
        btn_send.setProperty("class", "PrimaryBtn")
        btn_send.clicked.connect(self._send_chat)
        row.addWidget(self.chat_input, 1)
        row.addWidget(btn_send)
        lay.addLayout(row)

        mem_hdr = QHBoxLayout()
        mem_hdr.setSpacing(8)
        mem_lbl = QLabel("Memory")
        mem_lbl.setProperty("class", "Muted")
        self.mem_search = QLineEdit()
        self.mem_search.setPlaceholderText("Filter memories")
        self.mem_search.returnPressed.connect(self.refresh_memory)
        b_sum = QPushButton("Summaries")
        b_sum.setProperty("class", "GhostBtn")
        b_sum.clicked.connect(self.refresh_daily_summaries)
        b_edit = QPushButton("Edit")
        b_edit.setProperty("class", "GhostBtn")
        b_edit.clicked.connect(self._edit_selected_memory)
        b_del = QPushButton("Forget")
        b_del.setProperty("class", "GhostBtn")
        b_del.clicked.connect(self._delete_selected_memory)
        mem_hdr.addWidget(mem_lbl)
        mem_hdr.addWidget(self.mem_search, 1)
        mem_hdr.addWidget(b_sum)
        mem_hdr.addWidget(b_edit)
        mem_hdr.addWidget(b_del)
        lay.addLayout(mem_hdr)

        self.memory_list = QListWidget()
        self.memory_list.setWordWrap(True)
        self.memory_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.memory_list.setMaximumHeight(68)
        lay.addWidget(self.memory_list)
        return panel

    def _build_context_stack_panel(self) -> ElevatedPanel:
        panel, lay, hdr = self._make_panel("Tasks & screen context")
        b_ref = QPushButton("Refresh")
        b_ref.setProperty("class", "GhostBtn")
        b_ref.clicked.connect(self.refresh_tasks)
        b_can = QPushButton("Cancel task")
        b_can.setProperty("class", "GhostBtn")
        b_can.clicked.connect(self._on_cancel_selected_task)
        b_ins = QPushButton("Inspect screen")
        b_ins.setProperty("class", "PrimaryBtn")
        b_ins.clicked.connect(self._on_inspect_screen_clicked)
        hdr.addWidget(b_ref)
        hdr.addWidget(b_can)
        hdr.addWidget(b_ins)

        self.perm_container = QVBoxLayout()
        self.perm_container.setSpacing(6)
        lay.addLayout(self.perm_container)

        t_lbl = QLabel("Tasks & automation")
        t_lbl.setProperty("class", "Muted")
        lay.addWidget(t_lbl)
        self.tasks_list = QListWidget()
        self.tasks_list.setWordWrap(True)
        self.tasks_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tasks_list.setMaximumHeight(115)
        lay.addWidget(self.tasks_list)

        s_lbl = QLabel("Active screen awareness")
        s_lbl.setProperty("class", "Muted")
        lay.addWidget(s_lbl)
        self.screen_context_view = QPlainTextEdit()
        self.screen_context_view.setReadOnly(True)
        self.screen_context_view.setMaximumHeight(135)
        self.screen_context_view.setPlainText("Click 'Inspect screen' to capture active window context.")
        lay.addWidget(self.screen_context_view)
        return panel

    def _build_markets_panel(self) -> ElevatedPanel:
        panel, lay, hdr = self._make_panel("Markets")
        self.market_activity = ActivityDotsIndicator()
        self._activity_indicators.append(self.market_activity)
        hdr.addWidget(self.market_activity)

        self.market_status_lbl = QLabel("LOADING")
        self.market_status_lbl.setProperty("class", "StatusPill")
        hdr.addWidget(self.market_status_lbl)

        self.ticker_input = QLineEdit()
        self.ticker_input.setPlaceholderText("Add symbol (e.g. MSFT, INFY.NS)")
        self.ticker_input.setMaximumWidth(210)
        self.ticker_input.returnPressed.connect(self._add_ticker)
        b_add = QPushButton("Add")
        b_add.setProperty("class", "GhostBtn")
        b_add.clicked.connect(self._add_ticker)
        b_ref = QPushButton("Refresh")
        b_ref.setProperty("class", "GhostBtn")
        b_ref.clicked.connect(lambda: self.refresh_markets(force=True))
        hdr.addWidget(self.ticker_input)
        hdr.addWidget(b_add)
        hdr.addWidget(b_ref)

        body = QHBoxLayout()
        body.setSpacing(14)

        wl_col = QVBoxLayout()
        wl_col.setSpacing(6)
        self.watchlist_widget = QListWidget()
        self.watchlist_widget.setMinimumWidth(240)
        self.watchlist_widget.setMaximumWidth(280)
        self.watchlist_widget.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.watchlist_widget.setWordWrap(True)
        self.watchlist_widget.setMinimumHeight(200)
        self.watchlist_widget.currentItemChanged.connect(self._on_watchlist_selected)
        wl_col.addWidget(self.watchlist_widget, 1)
        b_rem = QPushButton("Remove selected")
        b_rem.setProperty("class", "GhostBtn")
        b_rem.clicked.connect(self._remove_selected_ticker)
        wl_col.addWidget(b_rem)
        body.addLayout(wl_col)

        ch_col = QVBoxLayout()
        ch_col.setSpacing(8)
        ch_hdr = QHBoxLayout()
        self.chart_title_lbl = QLabel("^NSEI")
        self.chart_title_lbl.setStyleSheet("font-size: 14px; font-weight: 600;")
        self.chart_price_lbl = QLabel("—")
        self.chart_price_lbl.setStyleSheet("font-family: 'Consolas'; font-size: 15px; font-weight: 600;")
        ch_hdr.addWidget(self.chart_title_lbl)
        ch_hdr.addSpacing(8)
        ch_hdr.addWidget(self.chart_price_lbl)
        ch_hdr.addStretch()

        self._range_buttons: Dict[str, QPushButton] = {}
        for rk in ("1D", "5D", "1M", "6M", "1Y"):
            rb = QPushButton(rk)
            rb.setProperty("class", "GhostBtn")
            rb.setFixedWidth(40)
            rb.clicked.connect(lambda _c=False, r=rk: self._select_market_range(r))
            ch_hdr.addWidget(rb)
            self._range_buttons[rk] = rb
        ch_col.addLayout(ch_hdr)

        self.market_chart = MarketChartWidget()
        ch_col.addWidget(self.market_chart, 1)
        body.addLayout(ch_col, 1)
        lay.addLayout(body)
        self._update_range_buttons()
        return panel

    def _build_terminal_panel(self) -> ElevatedPanel:
        panel, lay, hdr = self._make_panel("Terminal & applications")
        self.term_activity = ActivityDotsIndicator()
        self._activity_indicators.append(self.term_activity)
        hdr.addWidget(self.term_activity)

        b_apps = QPushButton("Refresh apps")
        b_apps.setProperty("class", "GhostBtn")
        b_apps.clicked.connect(self.refresh_apps)
        hdr.addWidget(b_apps)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.term_input = QLineEdit()
        self.term_input.setPlaceholderText("PowerShell command (e.g. git status --short)")
        self.term_input.returnPressed.connect(lambda: self._run_terminal(confirmed=False))
        b_run = QPushButton("Run")
        b_run.setProperty("class", "PrimaryBtn")
        b_run.clicked.connect(lambda: self._run_terminal(confirmed=False))
        row.addWidget(self.term_input, 1)
        row.addWidget(b_run)
        lay.addLayout(row)

        self.term_confirm_bar = QFrame()
        self.term_confirm_bar.setObjectName("Panel")
        self.term_confirm_bar.setVisible(False)
        c_lay = QHBoxLayout(self.term_confirm_bar)
        c_lay.setContentsMargins(10, 6, 10, 6)
        self.term_confirm_lbl = QLabel("")
        self.term_confirm_lbl.setWordWrap(True)
        c_lay.addWidget(self.term_confirm_lbl, 1)
        b_ok = QPushButton("Confirm")
        b_ok.setProperty("class", "PrimaryBtn")
        b_ok.clicked.connect(lambda: self._run_terminal(confirmed=True))
        b_no = QPushButton("Cancel")
        b_no.setProperty("class", "GhostBtn")
        b_no.clicked.connect(lambda: self.term_confirm_bar.setVisible(False))
        c_lay.addWidget(b_ok)
        c_lay.addWidget(b_no)
        lay.addWidget(self.term_confirm_bar)

        self.term_output = QPlainTextEdit()
        self.term_output.setObjectName("TerminalOutput")
        self.term_output.setReadOnly(True)
        self.term_output.setFont(QFont("Consolas", 9))
        self.term_output.setMaximumHeight(115)
        lay.addWidget(self.term_output)

        self.apps_list = QListWidget()
        self.apps_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.apps_list.setMaximumHeight(74)
        lay.addWidget(self.apps_list)
        return panel

    def _build_dev_panel(self) -> ElevatedPanel:
        panel, lay, hdr = self._make_panel("Development activity")
        b_ref = QPushButton("Refresh")
        b_ref.setProperty("class", "GhostBtn")
        b_ref.clicked.connect(self.refresh_projects)
        hdr.addWidget(b_ref)

        self.project_header_lbl = QLabel("Checking repository...")
        self.project_header_lbl.setProperty("class", "Muted")
        lay.addWidget(self.project_header_lbl)

        self.projects_list = QListWidget()
        self.projects_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.projects_list.setWordWrap(True)
        self.projects_list.setMaximumHeight(205)
        lay.addWidget(self.projects_list, 1)
        return panel

    def _build_google_panel(self) -> ElevatedPanel:
        panel = ElevatedPanel()
        self._elevated_panels.append(panel)
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        hdr = QHBoxLayout()
        title = QLabel("Google Accounts")
        title.setProperty("class", "SectionTitle")
        hdr.addWidget(title)
        self.google_activity = ActivityDotsIndicator()
        self._activity_indicators.append(self.google_activity)
        hdr.addWidget(self.google_activity)
        hdr.addStretch(1)
        self.google_status_pill = QLabel("Checking...")
        self.google_status_pill.setProperty("class", "Pill")
        hdr.addWidget(self.google_status_pill)
        b_refresh = QPushButton("Refresh")
        b_refresh.setProperty("class", "GhostBtn")
        b_refresh.clicked.connect(self.refresh_google_hub)
        hdr.addWidget(b_refresh)
        lay.addLayout(hdr)

        # Honest setup / auth / error banner (hidden when healthy)
        self.google_notice = QLabel("")
        self.google_notice.setWordWrap(True)
        self.google_notice.setStyleSheet(
            f"background: {_THEME['recessed']}; color: {_THEME['text_sec']}; "
            f"border: 1px solid {_THEME['border']}; border-radius: 6px; padding: 8px 10px; font-size: 12px;"
        )
        self.google_notice.setVisible(False)
        lay.addWidget(self.google_notice)

        # Connect row
        conn_row = QHBoxLayout()
        conn_row.setSpacing(8)
        self.google_label_input = QLineEdit()
        self.google_label_input.setPlaceholderText("Label (e.g. personal, work)")
        self.google_label_input.setMaximumWidth(220)
        conn_row.addWidget(self.google_label_input)
        self.google_connect_btn = QPushButton("Connect Google Account")
        self.google_connect_btn.setProperty("class", "PrimaryBtn")
        self.google_connect_btn.clicked.connect(self._on_google_connect_clicked)
        conn_row.addWidget(self.google_connect_btn)
        conn_row.addStretch(1)

        # Per-service account binding selectors
        cal_lbl = QLabel("Calendar:")
        cal_lbl.setStyleSheet(f"color: {_THEME['text_sec']}; font-size: 12px;")
        conn_row.addWidget(cal_lbl)
        self.google_bind_calendar = QComboBox()
        self.google_bind_calendar.setMinimumWidth(150)
        self.google_bind_calendar.currentIndexChanged.connect(
            lambda _idx: self._on_google_binding_changed("calendar", self.google_bind_calendar)
        )
        conn_row.addWidget(self.google_bind_calendar)

        mail_lbl = QLabel("Gmail:")
        mail_lbl.setStyleSheet(f"color: {_THEME['text_sec']}; font-size: 12px;")
        conn_row.addWidget(mail_lbl)
        self.google_bind_gmail = QComboBox()
        self.google_bind_gmail.setMinimumWidth(150)
        self.google_bind_gmail.currentIndexChanged.connect(
            lambda _idx: self._on_google_binding_changed("gmail", self.google_bind_gmail)
        )
        conn_row.addWidget(self.google_bind_gmail)
        lay.addLayout(conn_row)

        # Main split: connected accounts left, read-only test output right
        body = QHBoxLayout()
        body.setSpacing(12)

        left = QVBoxLayout()
        left.setSpacing(6)
        self.google_accounts_list = QListWidget()
        self.google_accounts_list.setMinimumHeight(92)
        self.google_accounts_list.setMaximumHeight(150)
        left.addWidget(self.google_accounts_list, 1)

        acct_btns = QHBoxLayout()
        acct_btns.setSpacing(6)
        self.google_default_btn = QPushButton("Set default")
        self.google_default_btn.setProperty("class", "GhostBtn")
        self.google_default_btn.clicked.connect(self._on_google_set_default_clicked)
        acct_btns.addWidget(self.google_default_btn)
        self.google_disconnect_btn = QPushButton("Disconnect")
        self.google_disconnect_btn.setProperty("class", "GhostBtn")
        self.google_disconnect_btn.clicked.connect(self._on_google_disconnect_clicked)
        acct_btns.addWidget(self.google_disconnect_btn)
        acct_btns.addStretch(1)
        left.addLayout(acct_btns)
        body.addLayout(left, 5)

        right = QVBoxLayout()
        right.setSpacing(6)
        self.google_test_output = QPlainTextEdit()
        self.google_test_output.setReadOnly(True)
        self.google_test_output.setMinimumHeight(92)
        self.google_test_output.setMaximumHeight(150)
        self.google_test_output.setPlaceholderText("Read-only Calendar and Gmail checks appear here.")
        right.addWidget(self.google_test_output, 1)

        test_btns = QHBoxLayout()
        test_btns.setSpacing(6)
        self.google_test_cal_btn = QPushButton("Check Calendar")
        self.google_test_cal_btn.setProperty("class", "GhostBtn")
        self.google_test_cal_btn.clicked.connect(self._on_google_test_calendar)
        test_btns.addWidget(self.google_test_cal_btn)
        self.google_test_gmail_btn = QPushButton("Check Gmail")
        self.google_test_gmail_btn.setProperty("class", "GhostBtn")
        self.google_test_gmail_btn.clicked.connect(self._on_google_test_gmail)
        test_btns.addWidget(self.google_test_gmail_btn)
        test_btns.addStretch(1)
        right.addLayout(test_btns)
        body.addLayout(right, 6)
        lay.addLayout(body)

        self.google_catalog_lbl = QLabel(
            "Calendar & Gmail: read-only ready (requires Google OAuth client). "
            "Drive, Docs, Contacts, YouTube, Tasks: planned. Keep & Photos: API restricted."
        )
        self.google_catalog_lbl.setWordWrap(True)
        self.google_catalog_lbl.setStyleSheet(f"color: {_THEME['text_muted']}; font-size: 11px;")
        lay.addWidget(self.google_catalog_lbl)

        self._google_oauth_configured = False
        self._google_accounts_cache: List[Dict[str, Any]] = []
        self._google_bindings_cache: Dict[str, str] = {}
        return panel

    # ------------------------------------------------------------------
    # Refreshers & Async HTTP Helpers
    # ------------------------------------------------------------------
    def refresh_all(self):
        self.refresh_overview()
        self.refresh_markets()
        self.refresh_projects()
        self.refresh_tasks()
        self.refresh_apps()
        self.refresh_memory()
        self.refresh_google_hub()

    def _http_async(
        self,
        tag: str,
        path: str,
        method: str = "GET",
        body: Optional[Dict[str, Any]] = None,
        timeout: float = 16.0,
    ):
        url = f"{self._base_url}{path}"

        def _worker():
            try:
                data_bytes = json.dumps(body).encode("utf-8") if body is not None else None
                req = urllib.request.Request(url, data=data_bytes, method=method)
                if data_bytes is not None:
                    req.add_header("Content-Type", "application/json")
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    raw = resp.read().decode("utf-8")
                    payload = json.loads(raw)
            except urllib.error.HTTPError as he:
                try:
                    payload = json.loads(he.read().decode("utf-8"))
                except Exception:
                    payload = {"status": "error", "error": f"HTTP {he.code}"}
            except Exception as exc:
                payload = {"status": "error", "error": str(exc)}
            try:
                self._async_result.emit(tag, payload)
            except RuntimeError:
                pass

        threading.Thread(target=_worker, daemon=True).start()

    @Slot(str, object)
    def _on_async_result(self, tag: str, payload: Any):
        if not isinstance(payload, dict):
            return
        if tag == "overview":
            self._render_overview(payload)
        elif tag == "watchlist":
            self._render_watchlist(payload)
        elif tag == "market_chart":
            self._render_market_chart(payload)
        elif tag == "projects":
            self._render_projects(payload)
        elif tag == "tasks":
            self._render_tasks(payload)
        elif tag == "terminal":
            self._render_terminal(payload)
        elif tag == "apps":
            self._render_apps(payload)
        elif tag == "memory":
            self._render_memory(payload)
        elif tag == "memory_summaries":
            self._render_daily_summaries(payload)
        elif tag == "google_status":
            self._render_google_status(payload)
        elif tag == "google_connect":
            self._render_google_connect(payload)
        elif tag in ("google_default", "google_disconnect", "google_binding"):
            self._render_google_mutation(tag, payload)
        elif tag == "google_test_calendar":
            self._render_google_calendar_test(payload)
        elif tag == "google_test_gmail":
            self._render_google_gmail_test(payload)

    def refresh_overview(self):
        self._http_async("overview", "/api/overview")

    def _render_overview(self, p: Dict[str, Any]):
        if p.get("status") == "error":
            self.sys_backend_pill.setText("Offline")
            return
        self.sys_backend_pill.setText("Connected")
        self._sys_vals["cpu"].set_numeric_value(p.get("cpu_percent"), "{:.1f}%", "N/A")
        self._sys_vals["ram"].set_numeric_value(p.get("ram_percent"), "{:.0f}%", "N/A")
        self._sys_vals["gpu"].set_numeric_value(p.get("gpu_percent"), "{:.0f}%", "Unavailable")
        self._sys_vals["disk"].set_numeric_value(p.get("disk_free_gb"), "{:.1f} GB", "N/A")

        ns = p.get("net_sent_mb")
        nr = p.get("net_recv_mb")
        self._sys_vals["net"].setText(f"{nr:.0f}/{ns:.0f}M" if (nr is not None and ns is not None) else "Unavailable")
        self._sys_vals["mic"].setText(str(p.get("mic_status", "unknown")))
        self._sys_vals["worker"].setText(str(p.get("worker_state", "standby")))
        self._sys_vals["ws"].setText(str(p.get("ws_clients", 0)))

    def refresh_markets(self, force: bool = False):
        self.market_status_lbl.setText("LOADING")
        self.market_activity.set_active(True)
        q = "?force_refresh=true" if force else ""
        self._http_async("watchlist", f"/api/market/watchlist{q}")
        self._fetch_chart(self._selected_symbol, self._selected_range, force=force)

    def _fetch_chart(self, symbol: str, range_key: str, force: bool = False):
        qs = urllib.parse.urlencode({"symbol": symbol, "range": range_key, "force_refresh": str(force).lower()})
        self.market_chart.set_series(symbol, range_key, [], "LOADING")
        self._http_async("market_chart", f"/api/market/chart?{qs}")

    def _render_watchlist(self, payload: Dict[str, Any]):
        self.market_activity.set_active(False)
        if payload.get("status") == "error":
            self.market_status_lbl.setText("UNAVAILABLE")
            return
        self.market_status_lbl.setText(str(payload.get("freshness", "UNAVAILABLE")).upper())
        items = payload.get("items") or []
        self.watchlist_widget.blockSignals(True)
        self.watchlist_widget.clear()
        sel_row = 0
        for idx, q in enumerate(items):
            sym = q.get("symbol", "")
            name = q.get("name", sym)
            fresh = q.get("freshness", "UNAVAILABLE")
            if fresh in ("LIVE", "STALE") and q.get("price", 0) > 0:
                sign = "+" if float(q.get("change", 0)) >= 0 else ""
                text = f"{name} ({sym})\n{q.get('price'):,.2f} {q.get('currency', '')}  {sign}{q.get('change_percent', 0)}%"
            else:
                text = f"{name} ({sym})\n{fresh}"
            li = QListWidgetItem(text)
            li.setData(Qt.ItemDataRole.UserRole, sym)
            self.watchlist_widget.addItem(li)
            if sym == self._selected_symbol:
                sel_row = idx
        if self.watchlist_widget.count() > 0:
            self.watchlist_widget.setCurrentRow(sel_row)
        self.watchlist_widget.blockSignals(False)

    def _render_market_chart(self, payload: Dict[str, Any]):
        self.market_activity.set_active(False)
        sym = payload.get("symbol", self._selected_symbol)
        name = payload.get("name", sym)
        fresh = str(payload.get("freshness", "UNAVAILABLE")).upper()
        self.chart_title_lbl.setText(f"{name} ({sym}) · {fresh}")
        price = float(payload.get("price") or 0.0)
        if price > 0 and payload.get("points"):
            chg = float(payload.get("change") or 0.0)
            pct = float(payload.get("change_percent") or 0.0)
            sign = "+" if chg >= 0 else ""
            col = _THEME["green"] if chg >= 0 else _THEME["red"]
            self.chart_price_lbl.setStyleSheet(f"font-family: 'Consolas'; font-size: 15px; font-weight: 600; color: {col};")
            self.chart_price_lbl.setText(f"{price:,.2f} {payload.get('currency', '')} ({sign}{pct}%)")
        else:
            self.chart_price_lbl.setStyleSheet(f"font-family: 'Consolas'; font-size: 14px; color: {_THEME['text_muted']};")
            self.chart_price_lbl.setText("Unavailable")

        self.market_chart.set_series(
            symbol=sym,
            range_key=payload.get("range", self._selected_range),
            points=payload.get("points") or [],
            freshness=fresh,
            currency=payload.get("currency", "USD"),
            error=payload.get("error_message") or payload.get("error"),
        )

    def _on_watchlist_selected(self, current: Optional[QListWidgetItem], _prev):
        if current is None:
            return
        sym = current.data(Qt.ItemDataRole.UserRole)
        if sym and sym != self._selected_symbol:
            self._selected_symbol = sym
            self._fetch_chart(sym, self._selected_range)

    def _select_market_range(self, rk: str):
        self._selected_range = rk
        self._update_range_buttons()
        self._fetch_chart(self._selected_symbol, rk)

    def _update_range_buttons(self):
        for rk, btn in self._range_buttons.items():
            btn.setProperty("active", "true" if rk == self._selected_range else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _add_ticker(self):
        sym = self.ticker_input.text().strip().upper()
        if not sym:
            return
        self.ticker_input.clear()
        self._selected_symbol = sym
        self._http_async("watchlist_add", "/api/market/watchlist", method="POST", body={"symbol": sym})
        QTimer.singleShot(250, lambda: self.refresh_markets(force=True))

    def _remove_selected_ticker(self):
        cur = self.watchlist_widget.currentItem()
        if not cur:
            return
        sym = cur.data(Qt.ItemDataRole.UserRole)
        if sym:
            self._http_async("watchlist_del", f"/api/market/watchlist/{urllib.parse.quote(sym)}", method="DELETE")
            QTimer.singleShot(250, self.refresh_markets)

    def refresh_projects(self):
        self._http_async("projects", "/api/projects")

    def _render_projects(self, payload: Dict[str, Any]):
        self.projects_list.clear()
        projs = payload.get("projects") or []
        if not projs:
            self.project_header_lbl.setText(payload.get("error") or "No project metadata")
            return
        p = projs[0]
        self.project_header_lbl.setText(f"{p.get('name')} · branch {p.get('branch')} · {p.get('dirty_count', 0)} modified")
        for c in p.get("recent_commits") or []:
            self.projects_list.addItem(f"{c['hash']}  {c['subject']} ({c['when']})")
        for df in (p.get("dirty_files") or [])[:10]:
            self.projects_list.addItem(f"modified: {df}")

    def refresh_tasks(self):
        self._http_async("tasks", "/api/tasks")

    def _render_tasks(self, payload: Dict[str, Any]):
        tasks = payload.get("tasks") or []
        for t in tasks:
            tid = str(t.get("task_id") or t.get("id") or t.get("title") or "task")
            if tid not in self._live_tasks:
                self._live_tasks[tid] = {
                    "task_id": tid,
                    "task_title": t.get("title") or t.get("goal") or tid,
                    "task_status": t.get("status") or t.get("state") or "unknown",
                    "progress": float(t.get("progress") or 0.0),
                    "verified": bool(t.get("final_verification", False)),
                    "steps": list(t.get("steps") or []),
                }
        self._render_live_tasks()

    def update_task_progress(self, payload: Dict[str, Any]):
        self.handle_task_progress_event(payload)

    def _render_live_tasks(self):
        self.tasks_list.clear()
        if not self._live_tasks:
            self.tasks_list.addItem("No active or recent tasks")
            return
        for tid, t in reversed(list(self._live_tasks.items())):
            title = str(t.get("task_title") or t.get("title") or tid)[:60]
            st = str(t.get("task_status") or t.get("status") or "RUNNING")
            pct = int(round(float(t.get("progress") or 0.0) * 100))
            ver_tag = " [Verified]" if t.get("verified") else (" [Unverified]" if st == "SUCCEEDED" else "")
            item = QListWidgetItem(f"[{st} {pct}%{ver_tag}] {title}")
            item.setData(Qt.ItemDataRole.UserRole, tid)
            self.tasks_list.addItem(item)
            for s in (t.get("steps") or [])[:6]:
                sname = str(s.get("name") or s.get("description") or f"Step {s.get('step_id', '')}")[:48]
                sst = str(s.get("status") or "PENDING")
                step_item = QListWidgetItem(f"   • [{sst}] {sname}")
                step_item.setData(Qt.ItemDataRole.UserRole, tid)
                self.tasks_list.addItem(step_item)

    def _on_cancel_selected_task(self):
        cur = self.tasks_list.currentItem()
        tid = cur.data(Qt.ItemDataRole.UserRole) if cur is not None else None
        if not tid and self._live_tasks:
            tid = next(reversed(list(self._live_tasks.keys())))
        if tid:
            self.cancel_task_requested.emit(str(tid))

    def refresh_apps(self):
        self._http_async("apps", "/api/apps")

    def _render_apps(self, payload: Dict[str, Any]):
        self.apps_list.clear()
        apps = payload.get("apps") or []
        if not apps:
            self.apps_list.addItem("No windowed applications detected")
            return
        for a in apps:
            self.apps_list.addItem(f"{a.get('name', '')}: {a.get('title', '')}")

    def _run_terminal(self, confirmed: bool = False):
        cmd = self._pending_terminal_cmd if confirmed and self._pending_terminal_cmd else self.term_input.text().strip()
        if not cmd:
            return
        self.term_confirm_bar.setVisible(False)
        self._pending_terminal_cmd = cmd
        self.term_activity.set_active(True)
        self.term_output.appendPlainText(f"> {cmd}")
        self._http_async("terminal", "/api/terminal/run", method="POST", body={"command": cmd, "confirmed": confirmed})

    def _render_terminal(self, payload: Dict[str, Any]):
        self.term_activity.set_active(False)
        if payload.get("status") == "permission_required":
            self.term_confirm_lbl.setText(f"High-risk ({payload.get('risk')}): {payload.get('command')}")
            self.term_confirm_bar.setVisible(True)
            return
        out = (payload.get("stdout") or "").rstrip()
        err = (payload.get("stderr") or "").rstrip()
        if out:
            self.term_output.appendPlainText(out)
        if err:
            self.term_output.appendPlainText(f"[stderr] {err}")
        self.term_output.appendPlainText(f"[exit {payload.get('exit_code', 0)}]")

    def _on_inspect_screen_clicked(self):
        self.screen_context_view.setPlainText("Inspecting active desktop window...")
        self.inspect_screen_requested.emit()

    def set_screen_context(self, title: str, detail: str):
        self.screen_context_view.setPlainText(f"{title}\n\n{detail}".strip())

    def set_agent_status(self, status_text: str):
        if hasattr(self, "spatial_canvas") and status_text:
            self.spatial_canvas.set_agent_state(status_text)
        if hasattr(self, "conv_state_pill") and status_text:
            self.conv_state_pill.setText(status_text)
            is_busy = status_text.strip().lower() in ("thinking", "working", "listening")
            if hasattr(self, "conv_activity"):
                self.conv_activity.set_active(is_busy)

    def append_chat_message(self, role: str, text: str):
        if not text:
            return
        prefix = "You" if role == "user" else "SPIDY"
        self.chat_history.addItem(f"{prefix}: {text}")
        self.chat_history.scrollToBottom()
        if role == "assistant" and hasattr(self, "spatial_canvas"):
            clean = str(text).strip()
            if len(clean) >= 24:
                self.spatial_canvas.upsert_object(
                    "response:latest",
                    "research",
                    "SPIDY Findings",
                    [ln for ln in clean.splitlines() if ln.strip()] or [clean],
                )

    def _send_chat(self):
        txt = self.chat_input.text().strip()
        if not txt:
            return
        self.chat_input.clear()
        self.append_chat_message("user", txt)
        self.send_command.emit(txt)

    def show_permission_request(self, req: Any):
        pid = getattr(req, "id", None) or (req.get("id") if isinstance(req, dict) else "perm")
        if pid in self._permission_cards:
            return
        action = getattr(req, "action", None) or (req.get("action") if isinstance(req, dict) else "Action")
        desc = getattr(req, "description", None) or (req.get("description") if isinstance(req, dict) else "")

        card = QFrame()
        card.setObjectName("Panel")
        lay = QHBoxLayout(card)
        lay.setContentsMargins(10, 8, 10, 8)
        lbl = QLabel(desc or f"Approval needed: {action.replace('_', ' ')}")
        lbl.setWordWrap(True)
        lay.addWidget(lbl, 1)
        b_allow = QPushButton("Allow Once")
        b_allow.setProperty("class", "PrimaryBtn")
        b_allow.clicked.connect(lambda: self._decide_permission(pid, "ALLOW"))
        b_deny = QPushButton("Deny")
        b_deny.setProperty("class", "GhostBtn")
        b_deny.clicked.connect(lambda: self._decide_permission(pid, "DENY"))
        lay.addWidget(b_allow)
        lay.addWidget(b_deny)
        self._permission_cards[pid] = card
        self.perm_container.addWidget(card)

    def clear_permission_card(self, perm_id: str):
        card = self._permission_cards.pop(perm_id, None)
        if card is not None:
            card.setParent(None)
            card.deleteLater()

    def _decide_permission(self, perm_id: str, decision: str):
        self.clear_permission_card(perm_id)
        self.permission_decided.emit(perm_id, decision)

    def refresh_memory(self):
        q = urllib.parse.quote(self.mem_search.text().strip())
        self._http_async("memory", f"/api/memory?q={q}")

    def refresh_daily_summaries(self):
        import datetime
        today = datetime.date.today().isoformat()
        self._http_async("memory_summaries", f"/api/memory/summaries?refresh_date={today}")

    def _render_daily_summaries(self, payload: Dict[str, Any]):
        self.memory_list.clear()
        items = payload.get("items") or []
        if not items:
            self.memory_list.addItem("No daily summaries yet")
            return
        for item in items:
            day = item.get("day_date") or ""
            txt = item.get("summary_text") or ""
            li = QListWidgetItem(f"[summary {day}] {txt}")
            li.setData(Qt.ItemDataRole.UserRole, {"type": "summary", "day_date": day, "value": txt})
            self.memory_list.addItem(li)

    def _render_memory(self, payload: Dict[str, Any]):
        self.memory_list.clear()
        items = payload.get("items") or []
        if not items:
            self.memory_list.addItem("No saved memories")
            return
        for item in items:
            key = item.get("key") or item.get("id") or ""
            val = item.get("value") or item.get("content") or str(item)
            cat = item.get("category") or item.get("kind") or "fact"
            li = QListWidgetItem(f"[{cat}] {key}: {val}")
            li.setData(Qt.ItemDataRole.UserRole, {"type": "fact", "key": key, "value": str(val), "category": cat})
            self.memory_list.addItem(li)

    def _edit_selected_memory(self):
        cur = self.memory_list.currentItem()
        if not cur:
            return
        meta = cur.data(Qt.ItemDataRole.UserRole)
        if not isinstance(meta, dict) or meta.get("type") != "fact":
            return
        key = str(meta.get("key") or "")
        if not key:
            return
        from PySide6.QtWidgets import QInputDialog
        new_val, ok = QInputDialog.getText(self, "Edit memory", f"Update value for '{key}':", text=str(meta.get("value") or ""))
        if ok and new_val.strip():
            self._http_async(
                "mem_edit",
                f"/api/memory/{urllib.parse.quote(key)}",
                method="PUT",
                body={"value": new_val.strip(), "category": meta.get("category", "user_facts")},
            )
            QTimer.singleShot(200, self.refresh_memory)

    def _delete_selected_memory(self):
        cur = self.memory_list.currentItem()
        if not cur:
            return
        meta = cur.data(Qt.ItemDataRole.UserRole)
        key = meta.get("key") if isinstance(meta, dict) else meta
        if key:
            self._http_async("mem_del", f"/api/memory/{urllib.parse.quote(str(key))}", method="DELETE")
            QTimer.singleShot(200, self.refresh_memory)

    # ------------------------------------------------------------------
    # Stage 6C Continuation: Google Accounts Dashboard Handlers
    # ------------------------------------------------------------------
    def refresh_google_hub(self):
        if not hasattr(self, "google_status_pill"):
            return
        self.google_activity.set_active(True)
        self._http_async("google_status", "/api/google/status")

    def _render_google_status(self, payload: Dict[str, Any]):
        self.google_activity.set_active(False)
        if payload.get("status") == "error":
            self.google_status_pill.setText("Offline")
            self.google_notice.setText(f"Could not reach SPIDY Google Hub: {payload.get('error', 'backend offline')}")
            self.google_notice.setVisible(True)
            return

        oauth_info = payload.get("oauth_client") or {}
        configured = bool(oauth_info.get("configured"))
        self._google_oauth_configured = configured
        accounts = payload.get("accounts") or []
        bindings = payload.get("bindings") or {}
        self._google_accounts_cache = list(accounts)
        self._google_bindings_cache = dict(bindings)

        connected_count = int(payload.get("connected_count") or 0)
        needs_reauth = [a for a in accounts if a.get("status") == "needs_reauth"]

        if not configured:
            self.google_status_pill.setText("Setup needed")
            missing = oauth_info.get("missing_items") or []
            hint = missing[0] if missing else (
                "Configure a Google Cloud Console Desktop App OAuth client and save it to "
                "credentials\\google_oauth_client.json (with Calendar and Gmail APIs enabled)."
            )
            self.google_notice.setText(f"OAuth not configured: {hint}")
            self.google_notice.setVisible(True)
        elif needs_reauth:
            self.google_status_pill.setText("Re-auth needed")
            emails = ", ".join(a.get("email", "") for a in needs_reauth)
            self.google_notice.setText(
                f"Token refresh failed or permission expired for: {emails}. Reconnect to restore access."
            )
            self.google_notice.setVisible(True)
        elif connected_count > 0:
            self.google_status_pill.setText(f"Connected ({connected_count})")
            self.google_notice.setVisible(False)
        else:
            self.google_status_pill.setText("Ready")
            self.google_notice.setVisible(False)

        # Render accounts list (never holds tokens)
        self.google_accounts_list.clear()
        if not accounts:
            self.google_accounts_list.addItem("No Google accounts connected yet.")
        else:
            for a in accounts:
                label = a.get("label") or ""
                email = a.get("email") or a.get("account_id") or ""
                status = a.get("status") or "connected"
                scopes = a.get("granted_scopes") or []
                svc_tags = []
                if any("calendar" in s for s in scopes):
                    svc_tags.append("Calendar")
                if any("gmail" in s for s in scopes):
                    svc_tags.append("Gmail")
                scope_str = ", ".join(svc_tags) if svc_tags else "identity"
                default_tag = " · Default" if a.get("is_default") else ""
                err_tag = f" · {a.get('last_error')}" if (status != "connected" and a.get("last_error")) else ""
                prefix = f"[{label}] " if label else ""
                li = QListWidgetItem(f"{prefix}{email}{default_tag} ({status}) · {scope_str}{err_tag}")
                li.setData(Qt.ItemDataRole.UserRole, a.get("account_id"))
                self.google_accounts_list.addItem(li)

        # Refresh service binding combos without firing change signals
        for sid, combo in (("calendar", self.google_bind_calendar), ("gmail", self.google_bind_gmail)):
            combo.blockSignals(True)
            combo.clear()
            combo.addItem("Default / Auto", "")
            selected_idx = 0
            bound_id = bindings.get(sid, "")
            for idx, a in enumerate(accounts, start=1):
                aid = a.get("account_id", "")
                lbl = a.get("label") or ""
                text = f"{lbl} ({a.get('email', '')})" if lbl else str(a.get("email", aid))
                combo.addItem(text, aid)
                if aid and aid == bound_id:
                    selected_idx = idx
            combo.setCurrentIndex(selected_idx)
            combo.blockSignals(False)

        has_accts = len(accounts) > 0
        self.google_default_btn.setEnabled(has_accts)
        self.google_disconnect_btn.setEnabled(has_accts)
        self.google_test_cal_btn.setEnabled(has_accts)
        self.google_test_gmail_btn.setEnabled(has_accts)

    def _selected_google_account_id(self) -> Optional[str]:
        cur = self.google_accounts_list.currentItem()
        if not cur:
            return None
        aid = cur.data(Qt.ItemDataRole.UserRole)
        return str(aid) if aid else None

    def _on_google_connect_clicked(self):
        if not self._google_oauth_configured:
            self.google_notice.setVisible(True)
            self.google_test_output.setPlainText(
                "Google OAuth Desktop credentials are not configured yet.\n"
                "Save your OAuth client JSON to:\n"
                "  D:\\AI_Coding_Agent\\SPIDY_VOICE\\credentials\\google_oauth_client.json\n"
                "and enable Google Calendar API + Gmail API in Google Cloud Console."
            )
            return
        label = self.google_label_input.text().strip()
        self.google_status_pill.setText("Connecting...")
        self.google_activity.set_active(True)
        self.google_connect_btn.setEnabled(False)
        self.google_test_output.setPlainText("Opening browser for Google sign-in... Complete authorization to return to SPIDY.")
        self._http_async(
            "google_connect",
            "/api/google/accounts/connect",
            method="POST",
            body={"label": label, "services": ["calendar", "gmail"]},
            timeout=195.0,
        )

    def _render_google_connect(self, payload: Dict[str, Any]):
        self.google_activity.set_active(False)
        self.google_connect_btn.setEnabled(True)
        if payload.get("status") != "ok":
            err = payload.get("error") or "Google sign-in did not complete."
            self.google_status_pill.setText("Auth failed")
            self.google_notice.setText(str(err))
            self.google_notice.setVisible(True)
            self.google_test_output.setPlainText(f"Connection failed: {err}")
            return
        acct = payload.get("account") or {}
        self.google_label_input.clear()
        self.google_test_output.setPlainText(f"Connected {acct.get('email', '')} successfully.")
        self.refresh_google_hub()

    def _on_google_set_default_clicked(self):
        aid = self._selected_google_account_id()
        if not aid:
            return
        self.google_activity.set_active(True)
        self._http_async("google_default", f"/api/google/accounts/{urllib.parse.quote(aid)}/default", method="POST")

    def _on_google_disconnect_clicked(self):
        aid = self._selected_google_account_id()
        if not aid:
            return
        acct = next((a for a in self._google_accounts_cache if a.get("account_id") == aid), {})
        email = acct.get("email") or aid
        ans = QMessageBox.question(
            self,
            "Disconnect Google Account",
            f"Disconnect {email} and delete its encrypted local tokens?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        self.google_activity.set_active(True)
        self._http_async("google_disconnect", f"/api/google/accounts/{urllib.parse.quote(aid)}?revoke=true", method="DELETE")

    def _on_google_binding_changed(self, service_id: str, combo: QComboBox):
        aid = str(combo.currentData() or "")
        if not aid:
            return
        self.google_activity.set_active(True)
        self._http_async(
            "google_binding",
            "/api/google/bindings",
            method="PUT",
            body={"service_id": service_id, "account_id": aid},
        )

    def _render_google_mutation(self, tag: str, payload: Dict[str, Any]):
        self.google_activity.set_active(False)
        if payload.get("status") != "ok":
            err = payload.get("error") or payload.get("message") or f"{tag} failed"
            self.google_notice.setText(str(err))
            self.google_notice.setVisible(True)
            return
        if tag == "google_binding":
            sid = payload.get("service_id", "")
            self.google_test_output.setPlainText(f"Saved preferred account for {sid}.")
        elif tag == "google_disconnect":
            revoked = " (revoked with Google)" if payload.get("revoked") else ""
            self.google_test_output.setPlainText(f"Account disconnected and local tokens deleted{revoked}.")
        self.refresh_google_hub()

    def _on_google_test_calendar(self):
        self.google_activity.set_active(True)
        self.google_test_output.setPlainText("Loading upcoming Google Calendar events...")
        self._http_async("google_test_calendar", "/api/google/calendar/upcoming?days=7&max_results=5")

    def _on_google_test_gmail(self):
        self.google_activity.set_active(True)
        self.google_test_output.setPlainText("Searching recent Gmail inbox messages...")
        self._http_async("google_test_gmail", "/api/google/gmail/search?query=in:inbox&max_results=5")

    def _render_google_calendar_test(self, payload: Dict[str, Any]):
        self.google_activity.set_active(False)
        if not payload.get("success"):
            self.google_test_output.setPlainText(payload.get("message") or payload.get("error") or "Calendar check failed.")
            return
        events = payload.get("events") or []
        acct_email = (payload.get("account") or {}).get("email", "")
        if not events:
            self.google_test_output.setPlainText(f"Calendar ({acct_email}): No upcoming events in the next 7 days.")
            return
        lines = [f"Calendar ({acct_email}) — {len(events)} upcoming:"]
        for ev in events:
            lines.append(f"• {ev.get('start', '')} — {ev.get('title', '(No title)')}")
        self.google_test_output.setPlainText("\n".join(lines))

    def _render_google_gmail_test(self, payload: Dict[str, Any]):
        self.google_activity.set_active(False)
        if not payload.get("success"):
            self.google_test_output.setPlainText(payload.get("message") or payload.get("error") or "Gmail check failed.")
            return
        msgs = payload.get("messages") or []
        acct_email = (payload.get("account") or {}).get("email", "")
        if not msgs:
            self.google_test_output.setPlainText(f"Gmail ({acct_email}): No matching messages found.")
            return
        lines = [f"Gmail ({acct_email}) — {len(msgs)} message(s):"]
        for m in msgs:
            lines.append(f"• {m.get('subject', '(No subject)')} — {m.get('from', '')}")
        self.google_test_output.setPlainText("\n".join(lines))

    # ------------------------------------------------------------------
    # Step 4: Dynamic Self-Adapting Workspace Public Facade
    # ------------------------------------------------------------------
    def compose_block(
        self,
        block_id: str,
        kind: str,
        title: str,
        content: Any,
        *,
        span: int = 1,
        focus: bool = False,
        pinned: bool = False,
    ) -> None:
        self.dynamic_surface.add_or_update_block(
            block_id,
            kind,
            title,
            content,
            span=span,
            focus=focus,
            pinned=pinned,
        )

    def adapt_workspace_to_task(
        self,
        task_mode: str,
        payload: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.dynamic_surface.adapt_to_task(task_mode, payload=payload)

    def sync_workspace_with_speech(
        self,
        event_type: str,
        data: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.dynamic_surface.sync_speech_event(event_type, data=data)

    # ------------------------------------------------------------------
    # Step 5: Live Agent-to-Workspace Integration
    # ------------------------------------------------------------------
    def _on_ui_thread(self) -> bool:
        try:
            from PySide6.QtCore import QThread
            return QThread.currentThread() == self.thread()
        except Exception:
            return True

    def _dispatch_live_event_on_ui_thread(self, channel: str, payload: object) -> None:
        if channel == "task" and isinstance(payload, dict):
            self._apply_task_progress_event(payload)
        elif channel == "speech" and isinstance(payload, tuple) and len(payload) == 2:
            kind, meta = payload
            self._apply_speech_lifecycle_event(str(kind), meta if isinstance(meta, dict) else {})
        elif channel == "connection" and isinstance(payload, tuple) and len(payload) == 2:
            connected, message = payload
            self._apply_connection_changed(bool(connected), str(message or ""))

    def _infer_task_block_kind(self, payload: Dict[str, Any]) -> str:
        explicit = str(payload.get("kind") or "").strip().lower()
        if explicit in _VALID_BLOCK_KINDS:
            return explicit
        hints = [
            str(payload.get("role") or ""),
            str(payload.get("agent_role") or ""),
            str(payload.get("agent") or ""),
            str((payload.get("current_step") or {}).get("role") or "")
            if isinstance(payload.get("current_step"), dict) else "",
            str((payload.get("current_step") or {}).get("tool_name") or "")
            if isinstance(payload.get("current_step"), dict) else "",
        ]
        blob = " ".join(hints).lower()
        if any(k in blob for k in ("research", "news", "search", "web", "browse")):
            return "research"
        if any(k in blob for k in ("market", "data", "chart", "finance", "stock")):
            return "data"
        if any(k in blob for k in ("code", "diff", "patch", "refactor", "git")):
            return "code"
        if any(k in blob for k in ("learn", "explain", "tutorial", "walkthrough")):
            return "learning"
        if any(k in blob for k in ("computer", "desktop", "auto", "click", "type", "window", "screen")):
            return "automation"
        return "automation" if payload.get("steps") else "note"

    def _honest_verification_label(self, status: str, payload: Dict[str, Any]) -> str:
        st = (status or "").strip().upper()
        ver_state = str(payload.get("verification_state") or "").strip().upper()
        if payload.get("verified") is True or ver_state == "VERIFIED":
            return "VERIFIED"
        if st in ("SUCCEEDED", "COMPLETED"):
            return "COMPLETED (UNVERIFIED)" if payload.get("verified") is False else (ver_state or "COMPLETED")
        if st in ("FAILED", "ERROR"):
            return "FAILED"
        if st == "CANCELLED":
            return "CANCELLED"
        if st == "VERIFYING":
            return "VERIFYING"
        if ver_state in ("REQUESTED", "ATTEMPTED", "EXECUTED", "VERIFIED", "COMPLETED"):
            return ver_state
        return st or "REQUESTED"

    def _build_task_block_body(self, tid: str, status: str, payload: Dict[str, Any]) -> str:
        pct = int(round(max(0.0, min(1.0, float(payload.get("progress") or 0.0))) * 100))
        ver_label = self._honest_verification_label(status, payload)
        lines = [f"Status: {status} ({pct}%) · Verification: {ver_label}"]

        agent = str(payload.get("agent_role") or payload.get("agent") or payload.get("role") or "").strip()
        if agent:
            lines.append(f"Agent: {agent}")

        cur = payload.get("current_step")
        if isinstance(cur, dict):
            cur_name = str(cur.get("name") or cur.get("description") or cur.get("step_id") or "").strip()
            cur_role = str(cur.get("role") or cur.get("agent") or "").strip()
            if cur_name:
                suffix = f" ({cur_role})" if cur_role else ""
                lines.append(f"Current: {cur_name}{suffix}")

        raw_steps = payload.get("steps")
        if isinstance(raw_steps, list) and raw_steps:
            lines.append("Steps:")
            for step in raw_steps[:8]:
                if not isinstance(step, dict):
                    continue
                sname = str(step.get("name") or step.get("description") or step.get("step_id") or "Step")
                sst = str(step.get("status") or "PENDING").upper()
                srole = str(step.get("role") or step.get("agent") or "").strip()
                role_tag = f" [{srole}]" if srole else ""
                lines.append(f"  • [{sst}]{role_tag} {sname}")

        err = str(payload.get("error") or payload.get("error_message") or "").strip()
        if err:
            lines.append(f"Error: {err}")

        summary = str(payload.get("summary") or payload.get("result_summary") or "").strip()
        if summary:
            lines.append(f"Summary: {summary}")
        return "\n".join(lines)

    def _task_fingerprint(self, tid: str, status: str, payload: Dict[str, Any]) -> tuple:
        raw_steps = payload.get("steps") if isinstance(payload.get("steps"), list) else []
        step_sig = tuple(
            (
                str(s.get("step_id") or s.get("name") or ""),
                str(s.get("status") or ""),
                str(s.get("role") or s.get("agent") or ""),
            )
            for s in raw_steps[:8]
            if isinstance(s, dict)
        )
        cur = payload.get("current_step") if isinstance(payload.get("current_step"), dict) else {}
        return (
            tid,
            status,
            round(float(payload.get("progress") or 0.0), 4),
            bool(payload.get("verified")) if "verified" in payload else None,
            str(payload.get("verification_state") or ""),
            str(payload.get("error") or payload.get("error_message") or ""),
            str(payload.get("summary") or payload.get("result_summary") or ""),
            str(cur.get("name") or cur.get("step_id") or ""),
            step_sig,
        )

    def toggle_command_capsule(self) -> None:
        if not hasattr(self, "spatial_command"):
            return
        if self.spatial_command.isVisible():
            self.spatial_command.dismiss()
        else:
            self.spatial_command.summon()

    def _on_spatial_ask_spidy(self, obj_title: str) -> None:
        if hasattr(self, "spatial_command"):
            self.spatial_command.summon(prefill=f"Tell me about {obj_title}: ")

    def _on_spatial_command_submitted(self, text: str) -> None:
        local_msg = self.spatial_canvas.try_execute_local_command(
            text,
            confirm_clear=self.spatial_canvas.confirm_and_clear,
        )
        if local_msg is not None:
            self.spatial_command.set_response(local_msg)
            return
        # Forward real natural-language request directly to SPIDY backend
        self.send_command.emit(text)
        self.spatial_command.set_response("Sent to SPIDY")

    def _sync_spatial_task_object(self, tid: str, status: str, stored: Dict[str, Any]) -> None:
        if not hasattr(self, "spatial_canvas"):
            return
        # Clean enum prefixes (e.g. 'TASKSTATUS.FAILED' -> 'FAILED')
        clean_status = str(status or "").rsplit(".", 1)[-1].strip().upper()
        cur = stored.get("current_step")
        cur_name = str(cur.get("name") or cur.get("description") or "").strip() if isinstance(cur, dict) else ""
        summary = str(stored.get("summary") or stored.get("result_summary") or "").strip()
        err = str(stored.get("error") or stored.get("error_message") or "").strip()
        goal = str(stored.get("goal") or stored.get("objective") or "").strip()
        reason = str(stored.get("reason") or "").strip()
        explicit_title = str(stored.get("task_title") or stored.get("title") or "").strip()
        agent = str(stored.get("agent_role") or stored.get("agent") or stored.get("role") or "").strip()

        # Do NOT create empty spatial widgets for status-only events with no meaningful info
        has_meaningful = bool(explicit_title or goal or summary or err or cur_name)
        existing_obj = self.spatial_canvas.objects.get(f"task:{tid}")
        if not has_meaningful and existing_obj is None:
            return

        title = (explicit_title or goal or cur_name or reason or "Active Task")[:64]
        kind_raw = self._infer_task_block_kind(stored)
        spatial_kind = {
            "research": "research",
            "data": "data",
            "code": "code",
            "automation": "terminal" if stored.get("command") else "agent",
            "note": "agent",
        }.get(kind_raw, "agent")
        pct = max(0.0, min(1.0, float(stored.get("progress") or 0.0)))
        ver_raw = stored.get("verified")
        ver_bool = ver_raw if isinstance(ver_raw, bool) else None
        lines = []
        if agent:
            lines.append(f"Agent: {agent}")
        if cur_name and cur_name != title:
            lines.append(cur_name)
        elif reason and reason != title:
            lines.append(reason)
        if summary:
            lines.append(summary)
        if err:
            lines.append(f"Error: {err}")
        subtitle = " · ".join(p for p in (agent, summary or err or cur_name or reason) if p)
        self.spatial_canvas.upsert_object(
            f"task:{tid}",
            spatial_kind,
            title,
            lines if lines else subtitle or f"Status: {clean_status}",
            subtitle=subtitle,
            status=clean_status,
            verified=ver_bool,
            progress=pct if (pct > 0.0 or existing_obj is not None) else None,
        )

    def handle_task_progress_event(self, payload: Optional[Dict[str, Any]]) -> bool:
        """Ingest a live task progress event safely on any thread."""
        if not isinstance(payload, dict):
            return False
        if not self._on_ui_thread():
            self._live_event_received.emit("task", dict(payload))
            return True
        return self._apply_task_progress_event(payload)

    def _apply_task_progress_event(self, payload: Dict[str, Any]) -> bool:
        tid = str(payload.get("task_id") or "active_task").strip() or "active_task"
        status = str(payload.get("task_status") or payload.get("status") or "RUNNING").strip().upper()
        prev = self._live_tasks.get(tid)
        if prev is not None:
            prev_status = str(prev.get("task_status") or prev.get("status") or "").strip().upper()
            if prev_status in self._TERMINAL_TASK_STATUSES and status not in self._TERMINAL_TASK_STATUSES:
                return False  # Ignore out-of-order stale update after terminal state

        fp = self._task_fingerprint(tid, status, payload)
        if self._last_task_fingerprints.get(tid) == fp:
            return False  # Idempotent duplicate event

        stored = dict(payload)
        stored["task_id"] = tid
        stored["task_status"] = status
        self._live_tasks[tid] = stored
        self._last_task_fingerprints[tid] = fp
        if len(self._live_tasks) > 12:
            oldest = next(iter(self._live_tasks))
            self._live_tasks.pop(oldest, None)
            self._last_task_fingerprints.pop(oldest, None)

        self._render_live_tasks()

        title = str(stored.get("task_title") or stored.get("title") or tid)[:72]
        kind = self._infer_task_block_kind(stored)
        body = self._build_task_block_body(tid, status, stored)
        self.dynamic_surface.add_or_update_block(
            f"task:{tid}",
            kind,
            title,
            body,
            span=2 if status in ("RUNNING", "VERIFYING") else 1,
            focus=False,
            pinned=False,
        )
        self._sync_spatial_task_object(tid, status, stored)
        return True

    def handle_speech_lifecycle_event(
        self,
        kind: str,
        meta: Optional[Dict[str, Any]] = None,
    ) -> bool:
        """Forward speech lifecycle events (started/progress/ended/interrupted/failed)."""
        mapped = self._SPEECH_LIFECYCLE_MAP.get(str(kind or "").strip().lower())
        if not mapped:
            return False
        info = dict(meta) if isinstance(meta, dict) else {}
        if not self._on_ui_thread():
            self._live_event_received.emit("speech", (kind, info))
            return True
        return self._apply_speech_lifecycle_event(kind, info)

    def _apply_speech_lifecycle_event(self, kind: str, meta: Dict[str, Any]) -> bool:
        mapped = self._SPEECH_LIFECYCLE_MAP.get(str(kind or "").strip().lower())
        if not mapped:
            return False
        self.sync_workspace_with_speech(mapped, meta)
        if hasattr(self, "spatial_canvas"):
            if mapped in ("AUDIO_PLAYBACK_STARTED", "AUDIO_PLAYBACK_PROGRESS"):
                target_id = str(meta.get("block_id") or "").strip() or None
                if not target_id and self.spatial_canvas.objects:
                    target_id = next(reversed(list(self.spatial_canvas.objects.keys())))
                self.spatial_canvas.set_speech_highlight(target_id)
                em = str(meta.get("emotion") or "").strip()
                if em:
                    self.spatial_canvas.set_agent_state(em)
            else:
                self.spatial_canvas.set_speech_highlight(None)
                self.spatial_canvas.set_agent_state("idle")
        return True

    def handle_voice_bus_event(
        self,
        event_type: str,
        data: Optional[Dict[str, Any]] = None,
    ) -> bool:
        """Route a forwarded VoiceEventBus event directly into the dynamic workspace."""
        evt = str(event_type or "").strip().upper()
        info = dict(data) if isinstance(data, dict) else {}
        if evt in (
            "AUDIO_PLAYBACK_STARTED",
            "AUDIO_PLAYBACK_PROGRESS",
            "AUDIO_PLAYBACK_ENDED",
            "AUDIO_PLAYBACK_INTERRUPTED",
        ):
            self.sync_workspace_with_speech(evt, info)
            return True
        if evt == "AUDIO_PLAYBACK_FAILED":
            self.sync_workspace_with_speech("AUDIO_PLAYBACK_INTERRUPTED", info)
            return True
        if evt in self._TASK_BUS_EVENT_STATUS:
            info.setdefault("task_status", self._TASK_BUS_EVENT_STATUS[evt])
            return self.handle_task_progress_event(info)
        return False

    def handle_connection_changed(self, connected: bool, message: str = "") -> None:
        """Clear stale speaking highlight on disconnect without replaying old events."""
        if not self._on_ui_thread():
            self._live_event_received.emit("connection", (bool(connected), str(message or "")))
            return
        self._apply_connection_changed(bool(connected), str(message or ""))

    def _apply_connection_changed(self, connected: bool, message: str = "") -> None:
        self._ws_connected = bool(connected)
        if not connected:
            self.sync_workspace_with_speech(
                "AUDIO_PLAYBACK_INTERRUPTED",
                {"reason": message or "disconnected"},
            )
            if hasattr(self, "spatial_canvas"):
                self.spatial_canvas.set_speech_highlight(None)


# ======================================================================
# Step 4 — Content-Driven Dynamic Composition Surface
# ======================================================================

_VALID_BLOCK_KINDS = frozenset(
    {"code", "diff", "research", "data", "learning", "automation", "note"}
)
_TASK_MODE_META = {
    "programming": ("CODE", "Programming Focus"),
    "research": ("RESEARCH", "Research Synthesis"),
    "data": ("DATA", "Data Analysis"),
    "learning": ("LEARN", "Concept Walkthrough"),
    "automation": ("AUTO", "Verified Desktop Activity"),
    "idle": ("IDLE", ""),
}


class WorkspaceBlock:
    """Mutable state record for a single dynamically composed workspace block."""

    def __init__(
        self,
        block_id: str,
        kind: str,
        title: str,
        content: Any,
        *,
        span: int = 1,
        pinned: bool = False,
        focused: bool = False,
        order: int = 0,
    ) -> None:
        self.block_id = str(block_id)
        norm_kind = str(kind or "note").strip().lower()
        self.kind = norm_kind if norm_kind in _VALID_BLOCK_KINDS else "note"
        self.title = str(title or "")
        self.content = content
        self.span = 2 if int(span or 1) >= 2 else 1
        self.pinned = bool(pinned)
        self.focused = bool(focused)
        self.order = int(order)
        self.speech_active = False


def _format_block_body(block: WorkspaceBlock) -> str:
    """Render block payload safely as readable plain text without executing untrusted HTML."""
    content = block.content
    if content is None:
        return ""
    if block.kind == "diff" and isinstance(content, dict):
        before = str(content.get("before") or "")
        after = str(content.get("after") or "")
        return f"--- before\n{before}\n\n+++ after\n{after}"
    if block.kind == "research" and isinstance(content, dict):
        lines: List[str] = []
        summary = str(content.get("summary") or "").strip()
        if summary:
            lines.append(summary)
        for src in content.get("sources") or []:
            if isinstance(src, dict):
                t = str(src.get("title") or "").strip()
                u = str(src.get("url") or "").strip()
                lines.append(f"• {t} — {u}" if u else f"• {t}")
            else:
                lines.append(f"• {src}")
        return "\n".join(lines)
    if block.kind == "data" and isinstance(content, list):
        lines = []
        for row in content[:30]:
            if isinstance(row, dict):
                lines.append(" | ".join(f"{k}: {v}" for k, v in row.items()))
            elif isinstance(row, (list, tuple)):
                lines.append(" | ".join(str(cell) for cell in row))
            else:
                lines.append(str(row))
        return "\n".join(lines)
    if block.kind == "learning" and isinstance(content, list):
        return "\n".join(f"{idx}. {step}" for idx, step in enumerate(content, start=1))
    if block.kind == "automation" and isinstance(content, dict):
        app_name = str(content.get("application") or "unknown")
        action = str(content.get("action") or "")
        state = str(content.get("state") or "unknown")
        verified = "VERIFIED" if content.get("verified") else "UNVERIFIED"
        detail = str(content.get("detail") or "").strip()
        lines = [
            f"App: {app_name}",
            f"Action: {action}",
            f"State: {state} ({verified})",
        ]
        if detail:
            lines.append(detail)
        return "\n".join(lines)
    if isinstance(content, (dict, list)):
        try:
            return json.dumps(content, indent=2, ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            return str(content)
    return str(content)


class DynamicCompositionSurface(QWidget):
    """Content-driven, task-adaptive workspace surface inside DeveloperWorkspaceWindow.

    Supports creating, updating, reordering, focusing, pinning, and clearing blocks
    for programming, research, data analysis, learning, and verified computer automation
    without fixed navbars, sidebars, or competing playback controllers.
    """

    composition_changed = Signal(int)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._blocks: Dict[str, WorkspaceBlock] = {}
        self._widgets: Dict[str, ElevatedPanel] = {}
        self._next_order = 0
        self._task_mode = "idle"
        self._active_speech_block_id: Optional[str] = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(10)

        self._bar = QHBoxLayout()
        self._mode_label = QLabel("")
        self._mode_label.setStyleSheet(
            f"color: {_THEME['text_sec']}; font-size: 11px; font-weight: 600; "
            "letter-spacing: 0.8px;"
        )
        self._bar.addWidget(self._mode_label)
        self._bar.addStretch(1)

        self._overview_btn = QPushButton("Overview")
        self._overview_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._overview_btn.setStyleSheet(
            f"background: {_THEME['recessed']}; color: {_THEME['text_sec']}; "
            f"border: 1px solid {_THEME['border']}; border-radius: 6px; "
            "padding: 2px 10px; font-size: 11px;"
        )
        self._overview_btn.clicked.connect(self.show_overview)
        self._bar.addWidget(self._overview_btn)

        self._clear_btn = QPushButton("Clear")
        self._clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._clear_btn.setStyleSheet(
            f"background: {_THEME['recessed']}; color: {_THEME['text_sec']}; "
            f"border: 1px solid {_THEME['border']}; border-radius: 6px; "
            "padding: 2px 10px; font-size: 11px;"
        )
        self._clear_btn.clicked.connect(self.clear_unpinned)
        self._bar.addWidget(self._clear_btn)
        outer.addLayout(self._bar)

        self._grid = QGridLayout()
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(12)
        outer.addLayout(self._grid)

        self.setVisible(False)

    @property
    def task_mode(self) -> str:
        return self._task_mode

    def block_ids(self) -> List[str]:
        return [
            b.block_id
            for b in sorted(self._blocks.values(), key=lambda x: x.order)
        ]

    def get_block(self, block_id: str) -> Optional[WorkspaceBlock]:
        return self._blocks.get(str(block_id))

    def add_or_update_block(
        self,
        block_id: str,
        kind: str,
        title: str,
        content: Any,
        *,
        span: int = 1,
        focus: bool = False,
        pinned: bool = False,
    ) -> WorkspaceBlock:
        bid = str(block_id).strip()
        if not bid:
            raise ValueError("block_id cannot be empty.")
        existing = self._blocks.get(bid)
        if existing is not None:
            norm_kind = str(kind or existing.kind).strip().lower()
            existing.kind = norm_kind if norm_kind in _VALID_BLOCK_KINDS else "note"
            existing.title = str(title or existing.title)
            existing.content = content
            existing.span = 2 if int(span or 1) >= 2 else 1
            existing.pinned = bool(pinned) if pinned else existing.pinned
            block = existing
        else:
            self._next_order += 1
            block = WorkspaceBlock(
                block_id=bid,
                kind=kind,
                title=title,
                content=content,
                span=span,
                pinned=pinned,
                focused=False,
                order=self._next_order,
            )
            self._blocks[bid] = block
        if focus:
            for other in self._blocks.values():
                other.focused = other.block_id == bid
        self._rebuild_layout()
        return block

    def remove_block(self, block_id: str) -> bool:
        bid = str(block_id)
        if bid not in self._blocks:
            return False
        self._blocks.pop(bid, None)
        if self._active_speech_block_id == bid:
            self._active_speech_block_id = None
        self._rebuild_layout()
        return True

    def focus_block(self, block_id: str) -> bool:
        bid = str(block_id)
        if bid not in self._blocks:
            return False
        for b in self._blocks.values():
            b.focused = b.block_id == bid
        self._rebuild_layout()
        return True

    def show_overview(self) -> None:
        for b in self._blocks.values():
            b.focused = False
        self._rebuild_layout()

    def reorder_blocks(self, ordered_ids: List[str]) -> None:
        pos = 0
        for bid in ordered_ids:
            if bid in self._blocks:
                pos += 1
                self._blocks[bid].order = pos
        for b in self._blocks.values():
            if b.block_id not in ordered_ids:
                pos += 1
                b.order = pos
        self._next_order = pos
        self._rebuild_layout()

    def clear_unpinned(self) -> int:
        to_remove = [bid for bid, b in self._blocks.items() if not b.pinned]
        for bid in to_remove:
            self._blocks.pop(bid, None)
        if not self._blocks:
            self._task_mode = "idle"
            self._active_speech_block_id = None
        self._rebuild_layout()
        return len(to_remove)

    def adapt_to_task(
        self,
        task_mode: str,
        payload: Optional[Dict[str, Any]] = None,
    ) -> None:
        mode = (task_mode or "idle").strip().lower()
        if mode not in _TASK_MODE_META:
            mode = "idle"
        self._task_mode = mode
        if mode == "idle":
            self.clear_unpinned()
            return
        if not payload:
            self._rebuild_layout()
            return
        blocks = payload.get("blocks")
        if isinstance(blocks, list):
            for idx, item in enumerate(blocks):
                if not isinstance(item, dict):
                    continue
                bid = str(item.get("block_id") or f"{mode}_{idx}")
                self.add_or_update_block(
                    bid,
                    str(item.get("kind") or "note"),
                    str(item.get("title") or mode.title()),
                    item.get("content"),
                    span=int(item.get("span") or 1),
                    focus=bool(item.get("focus", False)),
                    pinned=bool(item.get("pinned", False)),
                )
        else:
            kind_map = {
                "programming": "code",
                "research": "research",
                "data": "data",
                "learning": "learning",
                "automation": "automation",
            }
            self.add_or_update_block(
                f"{mode}_primary",
                kind_map.get(mode, "note"),
                str(payload.get("title") or _TASK_MODE_META[mode][1]),
                payload.get("content", payload),
                span=2,
                focus=True,
            )

    def sync_speech_event(
        self,
        event_type: str,
        data: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Synchronize block highlight state with existing voice_event_bus speech events."""
        evt = (event_type or "").strip().upper()
        info = data or {}
        if evt in ("AUDIO_PLAYBACK_STARTED", "AUDIO_PLAYBACK_PROGRESS"):
            target_id = str(info.get("block_id") or "").strip()
            if not target_id and self._blocks:
                # Highlight the focused block or most recent block during speech.
                focused = next((b for b in self._blocks.values() if b.focused), None)
                target_id = focused.block_id if focused else self.block_ids()[-1]
            self._active_speech_block_id = target_id or None
            for b in self._blocks.values():
                b.speech_active = b.block_id == self._active_speech_block_id
            self._rebuild_layout()
        elif evt in ("AUDIO_PLAYBACK_ENDED", "AUDIO_PLAYBACK_INTERRUPTED"):
            self._active_speech_block_id = None
            for b in self._blocks.values():
                b.speech_active = False
            self._rebuild_layout()

    def _build_block_widget(self, block: WorkspaceBlock) -> ElevatedPanel:
        panel = ElevatedPanel(primary=block.focused or block.speech_active, parent=self)
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(6)

        hdr = QHBoxLayout()
        tag = QLabel(block.kind.upper())
        accent = _THEME["accent"] if (block.focused or block.speech_active) else _THEME["text_muted"]
        tag.setStyleSheet(
            f"color: {accent}; font-size: 10px; font-weight: 700; letter-spacing: 0.9px;"
        )
        hdr.addWidget(tag)

        title_lbl = QLabel(block.title or block.block_id)
        title_lbl.setStyleSheet(
            f"color: {_THEME['text']}; font-size: 13px; font-weight: 600;"
        )
        hdr.addWidget(title_lbl, 1)

        if block.speech_active:
            live_lbl = QLabel("SPEAKING")
            live_lbl.setStyleSheet(
                f"color: {_THEME['accent']}; font-size: 10px; font-weight: 700;"
            )
            hdr.addWidget(live_lbl)

        focus_btn = QPushButton("Expand" if not block.focused else "Fit")
        focus_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        focus_btn.setStyleSheet(
            f"background: transparent; color: {_THEME['text_sec']}; "
            f"border: 1px solid {_THEME['border']}; border-radius: 5px; "
            "padding: 1px 8px; font-size: 10px;"
        )
        focus_btn.clicked.connect(
            lambda _=False, bid=block.block_id, f=block.focused: (
                self.show_overview() if f else self.focus_block(bid)
            )
        )
        hdr.addWidget(focus_btn)

        close_btn = QPushButton("×")
        close_btn.setFixedWidth(22)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setStyleSheet(
            f"background: transparent; color: {_THEME['text_muted']}; "
            "border: none; font-size: 14px;"
        )
        close_btn.clicked.connect(lambda _=False, bid=block.block_id: self.remove_block(bid))
        hdr.addWidget(close_btn)
        lay.addLayout(hdr)

        body_text = _format_block_body(block)
        view = QPlainTextEdit()
        view.setReadOnly(True)
        view.setPlainText(body_text)
        view.setMaximumHeight(240 if block.focused else 150)
        if block.kind in ("code", "diff"):
            view.setStyleSheet(
                f"background: {_THEME['console_top']}; color: {_THEME['console_fg']}; "
                "border: none; border-radius: 6px; padding: 8px; "
                "font-family: 'Cascadia Code', 'Consolas', monospace; font-size: 12px;"
            )
        else:
            view.setStyleSheet(
                f"background: {_THEME['recessed']}; color: {_THEME['text']}; "
                f"border: 1px solid {_THEME['border']}; border-radius: 6px; "
                "padding: 8px; font-size: 12px;"
            )
        lay.addWidget(view)
        return panel

    def _rebuild_layout(self) -> None:
        while self._grid.count():
            item = self._grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        self._widgets.clear()

        ordered = sorted(self._blocks.values(), key=lambda b: b.order)
        if not ordered:
            self.setVisible(False)
            self._mode_label.setText("")
            self.composition_changed.emit(0)
            return

        prefix, label = _TASK_MODE_META.get(self._task_mode, ("WORKSPACE", ""))
        self._mode_label.setText(f"{prefix} · {label}" if label else f"{prefix} · {len(ordered)} block(s)")
        self.setVisible(True)

        row = 0
        col = 0
        for block in ordered:
            w = self._build_block_widget(block)
            self._widgets[block.block_id] = w
            effective_span = 2 if block.focused else block.span
            if effective_span >= 2:
                if col != 0:
                    row += 1
                    col = 0
                self._grid.addWidget(w, row, 0, 1, 2)
                row += 1
                col = 0
            else:
                self._grid.addWidget(w, row, col, 1, 1)
                col += 1
                if col >= 2:
                    row += 1
                    col = 0

        self._grid.setColumnStretch(0, 1)
        self._grid.setColumnStretch(1, 1)
        self.composition_changed.emit(len(ordered))
