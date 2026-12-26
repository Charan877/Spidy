"""
SPIDY Voice — True Desktop Dynamic Island (Unified Physical Companion Home)
=============================================================================
Refined floating capsule design inspired by Iconly navigation aesthetics:
- Balanced proportions, floating capsule layout, layered surfaces.
- Refined smoked-black translucent appearance (88%–91% opacity).
- Restrained translucent edge (1.0px), subtle top specular sheen, controlled depth shadows.
- Avatar anchored on the left, clear status & telemetry on the right in compact mode.
- Single unified floating surface in expanded mode without dumbbell bridges or cutoffs.
- Authoritative, idempotent 5-stage cinematic intro sequence.
- Zero emojis, zero generic gradients, zero excessive neon glow.
- Strict avatar geometry preservation: hr=15.5, hands=3.2, eyes=2.4x7.0, mouthless face.
"""

import collections
import datetime
import json
import os
import sys
import threading
from enum import Enum
import math
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from voice_event_bus import VoiceEventType, voice_event_bus

from PySide6.QtCore import (
    QEasingCurve,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRect,
    QRectF,
    Property,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QBrush,
    QColor,
    QFont,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from desktop_companion.protocol import AgentState, PermissionRequest
from desktop_companion.spidy_character import SpidyCharacterCore
from desktop_companion.companion_sections import UnifiedCompanionShell
from desktop_companion.visual_state import get_visual_state_config, draw_state_icon
from reaction_engine import reaction_engine
from desktop_companion.system_observer import WindowsSystemObserver
from desktop_companion.context_engine import DynamicIslandContextEngine, IslandContextMode


# Windows Media Key Simulation Helper
def _send_media_key(vk_code: int):
    try:
        import ctypes
        ctypes.windll.user32.keybd_event(vk_code, 0, 0, 0)
        ctypes.windll.user32.keybd_event(vk_code, 0, 2, 0)  # KEYEVENTF_KEYUP
    except Exception:
        pass

VK_VOLUME_MUTE = 0xAD
VK_VOLUME_DOWN = 0xAE
VK_VOLUME_UP = 0xAF
VK_MEDIA_NEXT_TRACK = 0xB0
VK_MEDIA_PREV_TRACK = 0xB1
VK_MEDIA_PLAY_PAUSE = 0xB3


class VectorIconButton(QPushButton):
    """
    Clean, zero-emoji, precision-rendered vector icon button.
    Renders razor-sharp 1.2px vector geometry via QPainter across high-DPI displays.
    """
    def __init__(self, icon_name: str, size: int = 18, parent: Optional[QWidget] = None):
        super().__init__("", parent)
        self.icon_name = icon_name
        self._size = size
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._is_pinned = False
        self._is_playing = False
        self._is_muted = False
        r = max(2, size // 2)
        self.setStyleSheet(f"""
            QPushButton {{
                background: transparent;
                border: 1px solid rgba(255, 255, 255, 0.08);
                border-radius: {r}px;
            }}
            QPushButton:hover {{
                background: rgba(255, 255, 255, 0.08);
                border-color: rgba(255, 255, 255, 0.16);
            }}
            QPushButton:pressed {{
                background: rgba(255, 255, 255, 0.04);
            }}
        """)

    def set_pinned(self, pinned: bool):
        self._is_pinned = pinned
        self.update()

    def set_playing(self, playing: bool):
        self._is_playing = playing
        self.update()

    def set_muted(self, muted: bool):
        self._is_muted = muted
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = float(self.width()), float(self.height())
        cx, cy = w / 2.0, h / 2.0

        if self.icon_name == "pin" and self._is_pinned:
            pen_col = QColor(245, 158, 11)  # Amber active pin
        elif self.underMouse():
            pen_col = QColor(241, 245, 249)  # Hover white
        else:
            pen_col = QColor(148, 163, 184)  # Muted slate

        pen = QPen(pen_col, 1.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)

        if self.icon_name == "close":
            s = 3.2
            painter.drawLine(QPointF(cx - s, cy - s), QPointF(cx + s, cy + s))
            painter.drawLine(QPointF(cx + s, cy - s), QPointF(cx - s, cy + s))
        elif self.icon_name == "pin":
            if self._is_pinned:
                painter.setBrush(QBrush(pen_col))
            painter.drawEllipse(QPointF(cx, cy - 2.5), 2.2, 2.2)
            painter.drawLine(QPointF(cx, cy - 0.3), QPointF(cx, cy + 3.8))
        elif self.icon_name == "prev":
            painter.drawLine(QPointF(cx - 3.2, cy - 3.5), QPointF(cx - 3.2, cy + 3.5))
            poly = QPolygonF([QPointF(cx + 3.2, cy - 3.5), QPointF(cx - 1.2, cy), QPointF(cx + 3.2, cy + 3.5)])
            painter.setBrush(QBrush(pen_col))
            painter.drawPolygon(poly)
        elif self.icon_name == "next":
            poly = QPolygonF([QPointF(cx - 3.2, cy - 3.5), QPointF(cx + 1.2, cy), QPointF(cx - 3.2, cy + 3.5)])
            painter.setBrush(QBrush(pen_col))
            painter.drawPolygon(poly)
            painter.drawLine(QPointF(cx + 3.2, cy - 3.5), QPointF(cx + 3.2, cy + 3.5))
        elif self.icon_name == "play_pause":
            if self._is_playing:
                painter.setBrush(QBrush(pen_col))
                painter.drawRoundedRect(QRectF(cx - 3.2, cy - 4.0, 2.0, 8.0), 0.8, 0.8)
                painter.drawRoundedRect(QRectF(cx + 1.2, cy - 4.0, 2.0, 8.0), 0.8, 0.8)
            else:
                poly = QPolygonF([QPointF(cx - 2.2, cy - 4.0), QPointF(cx + 4.0, cy), QPointF(cx - 2.2, cy + 4.0)])
                painter.setBrush(QBrush(pen_col))
                painter.drawPolygon(poly)
        elif self.icon_name == "volume":
            poly = QPolygonF([
                QPointF(cx - 3.5, cy - 1.5),
                QPointF(cx - 1.5, cy - 1.5),
                QPointF(cx + 1.0, cy - 3.5),
                QPointF(cx + 1.0, cy + 3.5),
                QPointF(cx - 1.5, cy + 1.5),
                QPointF(cx - 3.5, cy + 1.5),
            ])
            painter.setBrush(QBrush(pen_col))
            painter.drawPolygon(poly)
            if not self._is_muted:
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawArc(QRectF(cx, cy - 3.0, 4.0, 6.0), -60 * 16, 120 * 16)
            else:
                painter.drawLine(QPointF(cx + 2.0, cy - 2.0), QPointF(cx + 4.5, cy + 2.0))
                painter.drawLine(QPointF(cx + 4.5, cy - 2.0), QPointF(cx + 2.0, cy + 2.0))
        elif self.icon_name == "waveform":
            painter.setBrush(QBrush(pen_col))
            painter.drawRoundedRect(QRectF(cx - 4.0, cy - 3.0, 1.8, 6.0), 0.6, 0.6)
            painter.drawRoundedRect(QRectF(cx - 0.9, cy - 5.5, 1.8, 11.0), 0.6, 0.6)
            painter.drawRoundedRect(QRectF(cx + 2.2, cy - 2.0, 1.8, 4.0), 0.6, 0.6)


class DynamicIslandConfigManager:
    """Persistent user preferences for SPIDY Dynamic Island."""
    DEFAULT_CONFIG = {
        "position": "top-center",
        "scale": 1.0,
        "theme": "Obsidian Void",
        "accent_color": "#00F0FF",
        "expand_on_hover": False,
        "pinned": False,
        "active_dashboard": 0,
        "privacy_indicators": True,
        "hide_on_screen_clip": False,
    }

    def __init__(self, config_path: Optional[str] = None):
        if config_path is None:
            config_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dynamic_island_config.json")
        self.config_path = config_path
        self._config = dict(self.DEFAULT_CONFIG)
        self.load()

    def load(self) -> Dict[str, Any]:
        try:
            if os.path.exists(self.config_path):
                with open(self.config_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, dict):
                        self._config.update(data)
        except Exception:
            pass
        return self._config

    def save(self):
        try:
            with open(self.config_path, "w", encoding="utf-8") as f:
                json.dump(self._config, f, indent=2)
        except Exception:
            pass

    def get(self, key: str, default: Any = None) -> Any:
        return self._config.get(key, default)

    def set(self, key: str, value: Any):
        self._config[key] = value
        self.save()


class IslandTheme:
    OBSIDIAN_VOID = "Obsidian Void"
    CYBER_NAVY    = "Cyber Navy"
    GRAPHITE      = "Graphite"
    NORD_FROST    = "Nord Frost"
    PORCELAIN     = "Porcelain"


class IslandPalette:
    """Authoritative design tokens for SPIDY Dynamic Island (Royal Light & Smoked Obsidian Identity)."""
    SMOKED_OBSIDIAN = QColor(8, 9, 13)       # #08090D
    DEEP_SURFACE    = QColor(13, 15, 20)      # #0D0F14
    GRAPHITE        = QColor(30, 35, 46)      # #1E232E
    SUBTLE_BORDER   = QColor(36, 43, 56)      # #242B38
    WARM_BONE       = QColor(241, 245, 249)   # #F1F5F9
    MUTED_TEXT      = QColor(148, 163, 184)   # #94A3B8
    CORAL_ROSE      = QColor(251, 113, 133)   # #FB7185

    # SPIDY 5.0 Futuristic AI Command Interface Palette Tokens
    OBSIDIAN_VOID   = QColor(5, 8, 17)        # #050811 Deep Void
    DEEP_BLUE       = QColor(10, 25, 47)      # #0A192F Deep Blue
    CYBER_DEEP      = QColor(13, 32, 64)      # #0D2040 Cyber Deep
    CYBER_BORDER    = QColor(22, 42, 69)      # #162A45 Border
    ELECTRIC_CYAN   = QColor(0, 240, 255)     # #00F0FF Electric Cyan
    CYBER_VIOLET    = QColor(121, 40, 202)    # #7928CA Cyber Violet
    RADIANT_PURPLE  = QColor(139, 92, 246)    # #8B5CF6 Radiant Purple
    SPECULAR_WHITE  = QColor(255, 255, 255)   # #FFFFFF Specular White
    MUTED_CYAN      = QColor(100, 200, 220)   # #64C8DC
    SUCCESS_EMERALD = QColor(16, 185, 129)    # #10B981 Emerald
    ALERT_CRIMSON   = QColor(239, 68, 68)     # #EF4444 Crimson
    ALERT_AMBER     = QColor(245, 158, 11)    # #F59E0B Amber

    # Backward-compatible mappings
    ROYAL_INDIGO    = QColor(79, 70, 229)     # Royal Indigo
    REFINED_SAPPHIRE= QColor(59, 130, 246)    # Refined Sapphire
    PALE_GOLD       = QColor(217, 175, 82)    # Pale Gold
    MUTED_ROSE      = QColor(225, 112, 142)   # Muted Rose
    WARM_IVORY      = QColor(244, 240, 232)   # #F4F0E8 Warm Ivory
    PEARL           = QColor(237, 232, 222)   # #EDE8DE Pearl
    SOFT_CHAMPAGNE  = QColor(247, 243, 235)   # #F7F3EB Soft Champagne

    # SPIDY 4.3 Light-First Harmonious Palette Tokens
    PORCELAIN_WHITE = QColor(247, 249, 252)   # #F7F9FC
    PRIMARY_SURFACE = QColor(255, 255, 255)   # #FFFFFF
    SECONDARY_SURF  = QColor(238, 244, 250)   # #EEF4FA
    SUBTLE_BLUE     = QColor(229, 238, 248)   # #E5EEF8
    SOFT_BLUE       = QColor(169, 197, 232)   # #A9C5E8
    PRIMARY_BLUE    = QColor(102, 143, 197)   # #668FC5
    MUTED_SAPPHIRE  = QColor(69, 111, 168)    # #456FA8
    PRIMARY_TEXT    = QColor(37, 52, 73)      # #253449
    SECONDARY_TEXT  = QColor(104, 120, 140)   # #68788C
    BORDER_LIGHT    = QColor(225, 232, 240)   # #E1E8F0
    SUCCESS_JADE    = QColor(21, 128, 61)     # #15803D
    WARNING_AMBER   = QColor(197, 160, 89)    # #C5A059
    ERROR_CRIMSON   = QColor(190, 18, 60)     # #BE123C

    # Backward-compatible mappings
    ACID_CHARTREUSE = QColor(212, 255, 0)     # #D4FF00
    VIOLET          = QColor(168, 85, 247)    # #A855F7

    # Mineral & Liquid-Metal Palette Tokens (Phase 5 Redesign)
    MINERAL_PETROL    = QColor(22, 78, 91)     # #164E5B Dark Petrol
    OXIDIZED_COPPER   = QColor(27, 122, 130)   # #1B7A82 Oxidized Copper
    SPECTRAL_AMBER    = QColor(245, 158, 11)   # #F59E0B Spectral Amber
    DARK_TOPAZ        = QColor(217, 119, 6)    # #D97706 Deep Amber
    LIQUID_PLATINUM   = QColor(226, 232, 240)  # #E2E8F0 Liquid Platinum
    PEARLESCENT_SHEEN = QColor(248, 250, 252)  # #F8FAFC Pearlescent Highlight


def relative_luminance(color: QColor) -> float:
    """Calculates relative luminance per WCAG 2.1 specs (sRGB linear transformation)."""
    def _lin(val: float) -> float:
        return val / 12.92 if val <= 0.03928 else ((val + 0.055) / 1.055) ** 2.4
    return 0.2126 * _lin(color.redF()) + 0.7152 * _lin(color.greenF()) + 0.0722 * _lin(color.blueF())


def contrast_ratio(c1: QColor, c2: QColor) -> float:
    """Calculates contrast ratio between two colors (range 1.0 to 21.0)."""
    l1 = relative_luminance(c1)
    l2 = relative_luminance(c2)
    lighter = max(l1, l2)
    darker = min(l1, l2)
    return (lighter + 0.05) / (darker + 0.05)


def ensure_contrast_against_background(fg: QColor, bg: QColor, min_ratio: float = 3.0) -> QColor:
    """
    Adjusts foreground color to guarantee min_ratio contrast against bg.
    Inspired by Windhawk Dynamic Island contrast preservation algorithm.
    Preserves hue and saturation while dynamically boosting luminance against dark backdrops.
    """
    ratio = contrast_ratio(fg, bg)
    if ratio >= min_ratio:
        return fg

    bg_lum = relative_luminance(bg)
    h, s, v, a = fg.getHsvF()
    h_clamped = max(0.0, min(1.0, h if h >= 0 else 0.0))

    if bg_lum < 0.5:
        # Boost value upwards
        for val in [i / 100.0 for i in range(max(0, int(v * 100)), 101, 2)]:
            test_c = QColor.fromHsvF(h_clamped, s, val, a)
            if contrast_ratio(test_c, bg) >= min_ratio:
                return test_c
        # If still insufficient, reduce saturation
        for sat in [i / 100.0 for i in range(int(s * 100), -1, -5)]:
            test_c = QColor.fromHsvF(h_clamped, sat, 1.0, a)
            if contrast_ratio(test_c, bg) >= min_ratio:
                return test_c
        return QColor(255, 255, 255, int(a * 255))
    else:
        # Reduce value downwards
        for val in [i / 100.0 for i in range(min(100, int(v * 100)), -1, -2)]:
            test_c = QColor.fromHsvF(h_clamped, s, val, a)
            if contrast_ratio(test_c, bg) >= min_ratio:
                return test_c
        return QColor(10, 10, 10, int(a * 255))


class IslandState(str, Enum):
    """The 12 authoritative physical states of the single Dynamic Island surface."""
    DORMANT = "DORMANT"
    COMPANION = "COMPANION"
    LISTENING = "LISTENING"
    THINKING = "THINKING"
    WORKING = "WORKING"
    SPEAKING = "SPEAKING"
    SUCCESS = "SUCCESS"
    WARNING = "WARNING"
    ERROR = "ERROR"
    PERMISSION = "PERMISSION"
    CURIOSITY = "CURIOSITY"
    PEEKING = "PEEKING"
    QUEUED = "QUEUED"
    CANCELLED = "CANCELLED"


class PresenceLevel(str, Enum):
    """Dynamic Island desktop presence levels."""
    DORMANT = "DORMANT"
    COMPANION = "COMPANION"
    ACTIVE = "ACTIVE"


class StateGeometry(tuple):
    """Continuous morphing state envelope satisfying both 2-tuple and 4-tuple unpacking."""
    def __new__(cls, mw: int, mh: int, lw: int = 0, lh: int = 0):
        return super().__new__(cls, (mw, mh, lw, lh))

    def __eq__(self, other):
        if isinstance(other, (tuple, list)):
            if len(other) == 2:
                return (self[0], self[1]) == (other[0], other[1])
            elif len(other) == 4:
                return super().__eq__(other)
        return False


class SpidyDynamicIsland(QWidget):
    """
    Unified Dynamic Island Component: Single continuous floating smoked-glass capsule.
    """

    expansion_toggled = Signal(bool)
    action_requested = Signal(str)
    file_dropped = Signal(list)
    drag_state_changed = Signal(bool)
    permission_decided = Signal(str, str)  # (request_id, "ALLOW"|"DENY")
    media_source_changed = Signal(str)
    open_workspace_requested = Signal()

    COMPACT_W = 148
    COMPACT_H = 50
    EXPANDED_W = 660
    EXPANDED_H = 460

    # Symmetrical horizontal capsule dimensions (avatar-only in compact mode)
    STATE_GEOMETRY: Dict[IslandState, StateGeometry] = {
        IslandState.DORMANT:     StateGeometry(148, 50, 0, 0),
        IslandState.COMPANION:   StateGeometry(148, 50, 0, 0),
        IslandState.LISTENING:   StateGeometry(148, 50, 0, 0),
        IslandState.THINKING:    StateGeometry(148, 50, 0, 0),
        IslandState.WORKING:     StateGeometry(148, 50, 0, 0),
        IslandState.SPEAKING:    StateGeometry(148, 50, 0, 0),
        IslandState.SUCCESS:     StateGeometry(148, 50, 0, 0),
        IslandState.WARNING:     StateGeometry(148, 50, 0, 0),
        IslandState.ERROR:       StateGeometry(304, 108, 304, 56),
        IslandState.PERMISSION:  StateGeometry(360, 176, 360, 126),
        IslandState.CURIOSITY:   StateGeometry(148, 50, 0, 0),
        IslandState.PEEKING:     StateGeometry(148, 50, 0, 0),
        IslandState.QUEUED:      StateGeometry(148, 50, 0, 0),
        IslandState.CANCELLED:   StateGeometry(148, 50, 0, 0),
    }

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        config_manager: Optional[DynamicIslandConfigManager] = None,
        system_observer: Optional[WindowsSystemObserver] = None,
        context_engine: Optional[DynamicIslandContextEngine] = None,
    ):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self._is_drag_active: bool = False

        self._state: AgentState = AgentState.IDLE
        self._island_state: IslandState = IslandState.COMPANION
        self._presence_level: PresenceLevel = PresenceLevel.COMPANION
        self._accent: QColor = IslandPalette.ROYAL_INDIGO
        self._is_expanded: bool = False

        # Live telemetry
        self._title: str = "SPIDY"
        self._message: str = "Ready"
        self._detail: str = ""
        self._progress: Optional[int] = None
        self._timer_text: Optional[str] = None
        self._active_permission_req: Optional[PermissionRequest] = None
        self._permission_queue: List[PermissionRequest] = []
        self._decided_permission_ids: List[str] = []

        # Continuous Geometry & Test Backward-Compatibility
        self._cur_w: float = float(self.COMPACT_W)
        self._cur_h: float = float(self.COMPACT_H)
        self._main_w: float = float(self.COMPACT_W)
        self._main_h: float = float(self.COMPACT_H)
        self._lower_h: float = 0.0
        self._intro_particles: List[Dict[str, Any]] = []
        self.setFixedSize(int(self._cur_w), int(self._cur_h))

        # Morph Animation (kinematic spring-like OutCubic easing)
        self._anim = QPropertyAnimation(self, b"morph_size")
        self._anim.setDuration(260)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.finished.connect(self._on_anim_finished)

        # Auto-collapse timer for transient states
        self._collapse_timer = QTimer(self)
        self._collapse_timer.setSingleShot(True)
        self._collapse_timer.timeout.connect(self.collapse)

        # Auto-restore timer for temporary visual states (SUCCESS, CANCELLED)
        self._transient_restore_timer = QTimer(self)
        self._transient_restore_timer.setSingleShot(True)
        self._transient_restore_timer.timeout.connect(self._on_transient_restore_timeout)

        # Safeguard timer against stuck thinking state
        self._thinking_timeout_timer = QTimer(self)
        self._thinking_timeout_timer.setSingleShot(True)
        self._thinking_timeout_timer.timeout.connect(self._on_thinking_timeout)

        # Long-press detection
        self._press_time: float = 0.0

        # Live waveform animation phase & voice amplitude
        self._wave_phase: float = 0.0
        self._cur_amplitude: float = 0.0
        self._voice_event_queue = collections.deque()
        try:
            voice_event_bus.subscribe(VoiceEventType.AUDIO_PLAYBACK_STARTED, lambda ev: self._voice_event_queue.append((VoiceEventType.AUDIO_PLAYBACK_STARTED, ev.data)))
            voice_event_bus.subscribe(VoiceEventType.AUDIO_PLAYBACK_PROGRESS, lambda ev: self._voice_event_queue.append((VoiceEventType.AUDIO_PLAYBACK_PROGRESS, ev.data)))
            voice_event_bus.subscribe(VoiceEventType.AUDIO_PLAYBACK_ENDED, lambda ev: self._voice_event_queue.append((VoiceEventType.AUDIO_PLAYBACK_ENDED, ev.data)))
            voice_event_bus.subscribe(VoiceEventType.BARGE_IN, lambda ev: self._voice_event_queue.append((VoiceEventType.BARGE_IN, ev.data)))
            voice_event_bus.subscribe(VoiceEventType.USER_SPEECH_START, lambda ev: self._voice_event_queue.append((VoiceEventType.USER_SPEECH_START, ev.data)))
        except Exception:
            pass

        self._wave_timer = QTimer(self)
        self._wave_timer.setInterval(25)  # 40 FPS animation for island waveform
        self._wave_timer.timeout.connect(self._on_wave_tick)
        self._wave_timer.start()

        # Authoritative Cinematic Startup Intro State
        self._intro_active: bool = False
        self._intro_completed: bool = False
        self._intro_stage: int = 1
        self._intro_elapsed: float = 0.0
        self._intro_start_time: float = 0.0
        self._intro_timer: Optional[QTimer] = None
        self._on_stage4_cb: Optional[Any] = None
        self._on_intro_complete_cb: Optional[Any] = None
        self._stage4_dispatched: bool = False
        self._queue_count: int = 0

        # Persistent Configuration
        self._config_mgr = config_manager if config_manager is not None else DynamicIslandConfigManager()
        self._current_theme: str = self._config_mgr.get("theme", IslandTheme.OBSIDIAN_VOID)
        self._is_pinned: bool = self._config_mgr.get("pinned", False)
        self._expand_on_hover: bool = False
        self._privacy_indicators_enabled: bool = self._config_mgr.get("privacy_indicators", True)
        self._active_dashboard_idx: int = self._config_mgr.get("active_dashboard", 0)

        # Hardware Privacy Indicators
        self._mic_active: bool = False
        self._camera_active: bool = False

        # Parked Items (Files & Text Snippets) for File Shelf
        self._parked_items: List[Dict[str, Any]] = []

        # Weather Data Cache
        self._weather_info: Dict[str, str] = {
            "temp": "--",
            "desc": "Weather",
            "feels": "--",
            "humidity": "--",
            "wind": "--",
        }
        self._weather_last_fetched: float = 0.0

        # Battery / Power Telemetry State Tracking
        self._last_power_ac: Optional[bool] = None
        self._last_power_pct: Optional[int] = None
        self._low_battery_alerted: bool = False
        self._critical_battery_alerted: bool = False
        self._user_expanded: bool = False

        # Central System Awareness & Context Engine
        self.context_engine = context_engine or DynamicIslandContextEngine(self)
        self.system_observer = system_observer or WindowsSystemObserver(self)

        # Wire System Observer -> Context Engine
        self.system_observer.volume_changed.connect(self._on_sys_volume_changed)
        self.system_observer.power_state_changed.connect(self._on_sys_power_changed)
        self.system_observer.media_activity_changed.connect(self.context_engine.handle_media_activity)
        self.system_observer.start()

        # Wire Context Engine -> Presentation
        self.context_engine.mode_changed.connect(self._on_context_mode_changed)
        self.context_engine.alert_posted.connect(self._on_alert_posted)

        # UI Layout Construction
        self._setup_ui()

    def _setup_ui(self):
        self.root_lay = QVBoxLayout(self)
        self.root_lay.setContentsMargins(0, 0, 0, 0)
        self.root_lay.setSpacing(0)
        self.root_lay.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)

        # ── 1. Top Bar Widget (Houses Character Core + Header Controls) ──
        self.top_bar = QWidget(self)
        self.top_bar.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.top_bar.setFixedHeight(self.COMPACT_H)
        self.top_bar_lay = QHBoxLayout(self.top_bar)
        self.top_bar_lay.setContentsMargins(0, 0, 0, 0)
        self.top_bar_lay.setSpacing(0)

        # SPIDY Character Core (64x50 inside 148x50 capsule -> room for hands + full vertical containment)
        self.character = SpidyCharacterCore(size=64, height=50, parent=self.top_bar)
        self.character._offset_x = 0.0
        self.character.double_clicked.connect(self.open_workspace_requested.emit)
        self.top_bar_lay.setContentsMargins(0, 0, 0, 0)
        self.top_bar_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.top_bar_lay.addWidget(self.character)
        self.root_lay.addWidget(self.top_bar)

        # ── 2. Expanded Content Section (Unified 8-Section Soft Cosmic Shell) ──
        self.expanded_container = QWidget(self)
        self.expanded_container.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.exp_lay = QVBoxLayout(self.expanded_container)
        self.exp_lay.setContentsMargins(0, 0, 0, 0)
        self.exp_lay.setSpacing(0)

        self._soft_cosmic_dark: bool = True
        self.unified_shell = UnifiedCompanionShell(parent=self.expanded_container)
        self.unified_shell.collapse_requested.connect(lambda: self.collapse(force=True))
        self.exp_lay.addWidget(self.unified_shell, 1)

        # Dedicated compact Permission Panel (prevents UnifiedCompanionShell clipping inside 360x176 island)
        self.permission_panel = QWidget(self.expanded_container)
        self.permission_panel.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        pp_lay = QVBoxLayout(self.permission_panel)
        pp_lay.setContentsMargins(14, 6, 14, 12)
        pp_lay.setSpacing(6)

        self.perm_panel_title = QLabel("Permission Required", self.permission_panel)
        self.perm_panel_title.setWordWrap(True)
        self.perm_panel_title.setStyleSheet(
            "color: #F8FAFC; font-size: 12px; font-weight: 600; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif;"
        )
        pp_lay.addWidget(self.perm_panel_title)

        self.perm_panel_desc = QLabel("", self.permission_panel)
        self.perm_panel_desc.setWordWrap(True)
        self.perm_panel_desc.setMaximumHeight(56)
        self.perm_panel_desc.setStyleSheet(
            "color: #CBD5E1; font-size: 11px; "
            "font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif;"
        )
        pp_lay.addWidget(self.perm_panel_desc)

        pp_btn_row = QHBoxLayout()
        pp_btn_row.setContentsMargins(0, 2, 0, 0)
        pp_btn_row.setSpacing(8)
        self.perm_panel_allow = QPushButton("Allow Once", self.permission_panel)
        self.perm_panel_allow.setCursor(Qt.CursorShape.PointingHandCursor)
        self.perm_panel_allow.setMinimumHeight(28)
        self.perm_panel_allow.setStyleSheet("""
            QPushButton {
                background: rgba(34, 197, 94, 0.22);
                color: #86EFAC;
                border: 1px solid rgba(34, 197, 94, 0.48);
                border-radius: 10px;
                font-size: 11px;
                font-weight: 600;
                padding: 4px 14px;
            }
            QPushButton:hover { background: rgba(34, 197, 94, 0.34); color: #DCFCE7; }
        """)
        self.perm_panel_allow.clicked.connect(self._on_allow_clicked)
        pp_btn_row.addWidget(self.perm_panel_allow)

        self.perm_panel_deny = QPushButton("Deny", self.permission_panel)
        self.perm_panel_deny.setCursor(Qt.CursorShape.PointingHandCursor)
        self.perm_panel_deny.setMinimumHeight(28)
        self.perm_panel_deny.setStyleSheet("""
            QPushButton {
                background: rgba(244, 63, 94, 0.20);
                color: #FDA4AF;
                border: 1px solid rgba(244, 63, 94, 0.45);
                border-radius: 10px;
                font-size: 11px;
                font-weight: 600;
                padding: 4px 14px;
            }
            QPushButton:hover { background: rgba(244, 63, 94, 0.32); color: #FFE4E6; }
        """)
        self.perm_panel_deny.clicked.connect(self._on_deny_clicked)
        pp_btn_row.addWidget(self.perm_panel_deny)
        pp_btn_row.addStretch(1)
        pp_lay.addLayout(pp_btn_row)
        self.permission_panel.hide()
        self.exp_lay.addWidget(self.permission_panel)

        # Legacy hidden container for backward-compat attribute references
        self._legacy_box = QWidget(self.expanded_container)
        self._legacy_box.hide()
        self._legacy_lay = QVBoxLayout(self._legacy_box)
        self.exp_lay.addWidget(self._legacy_box)
        self.nav_bar = QWidget(self._legacy_box)
        self.nav_bar.hide()
        self.nav_lay = QHBoxLayout(self.nav_bar)
        self.nav_lay.setContentsMargins(0, 0, 0, 2)
        self.nav_lay.setSpacing(6)

        # Context Title (retained for backward compatibility and tooltips, hidden from layout)
        self.lbl_nav_title = QLabel("", self.nav_bar)
        self.lbl_nav_title.hide()

        # Segmented Tab Pill Selector (replaces repetitive dots with intuitive semantic tabs)
        self.nav_segmented = QWidget(self.nav_bar)
        self.nav_segmented.setStyleSheet("""
            QWidget {
                background: transparent;
                border: none;
            }
        """)
        seg_lay = QHBoxLayout(self.nav_segmented)
        seg_lay.setContentsMargins(0, 0, 0, 0)
        seg_lay.setSpacing(3)

        self.tab_buttons: List[QPushButton] = []
        tabs_meta = [
            ("AI", "Companion AI Core", 0),
            ("Music", "Media Player", 1),
            ("Stats", "Hardware Telemetry", 2),
            ("Sky", "Weather & Calendar", 3),
            ("Shelf", "File & Snippet Shelf", 4),
            ("Ask", "Quick Lookup & Actions", 5),
        ]
        for label, tooltip, idx in tabs_meta:
            btn = QPushButton(label, self.nav_segmented)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFixedHeight(20)
            btn.setToolTip(tooltip)
            btn.clicked.connect(lambda checked=False, i=idx: self.set_active_dashboard(i))
            self.tab_buttons.append(btn)
            seg_lay.addWidget(btn)

        self.nav_lay.addWidget(self.nav_segmented, 1)

        # Pin Button (Precision vector pin)
        self.btn_pin = VectorIconButton("pin", size=18, parent=self.nav_bar)
        self.btn_pin.setToolTip("Pin expanded view open")
        self.btn_pin.clicked.connect(self.toggle_pin)
        self.nav_lay.addWidget(self.btn_pin)

        # Collapse Button (Precision vector hairline cross)
        self.btn_collapse = VectorIconButton("close", size=18, parent=self.nav_bar)
        self.btn_collapse.setToolTip("Collapse to compact capsule")
        self.btn_collapse.clicked.connect(self.collapse)
        self.nav_lay.addWidget(self.btn_collapse)

        self._legacy_lay.addWidget(self.nav_bar)

        self.dashboard_stack = QStackedWidget(self.expanded_container)
        self.dashboard_stack.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

        # Dashboard 0: Companion (AI Core)
        self.page_companion = QWidget(self.dashboard_stack)
        self.page_companion.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        comp_lay = QVBoxLayout(self.page_companion)
        comp_lay.setContentsMargins(0, 0, 0, 0)
        comp_lay.setSpacing(8)
        comp_lay.setAlignment(Qt.AlignmentFlag.AlignTop)

        # Status & Message text (Clean readable modern typography)
        self.lbl_status = QLabel("Ready for voice and automation commands", self.page_companion)
        self.lbl_status.setStyleSheet("""
            color: #F8FAFC;
            font-size: 12px;
            font-weight: 500;
            font-family: 'Segoe UI Variable Text', 'Segoe UI', -apple-system, sans-serif;
            line-height: 16px;
        """)
        self.lbl_status.setWordWrap(True)
        comp_lay.addWidget(self.lbl_status)

        # Telemetry Row (Frosted glass action pills)
        self.bento_telemetry = QWidget(self.page_companion)
        self.bento_telemetry.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        bt_lay = QHBoxLayout(self.bento_telemetry)
        bt_lay.setContentsMargins(0, 0, 0, 0)
        bt_lay.setSpacing(6)
        bt_lay.setAlignment(Qt.AlignmentFlag.AlignLeft)

        actions = [
            ("Status", "Show system status"),
            ("Vision", "Analyze current screen"),
            ("Capabilities", "What can you do?"),
        ]
        for btn_label, cmd in actions:
            chip = QPushButton(btn_label, self.bento_telemetry)
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.setStyleSheet("""
                QPushButton {
                    background: rgba(255, 255, 255, 0.05);
                    border: 1px solid rgba(255, 255, 255, 0.08);
                    border-radius: 9px;
                    color: #CBD5E1;
                    font-size: 10px;
                    font-weight: 500;
                    letter-spacing: 0.2px;
                    padding: 2px 9px;
                    font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif;
                }
                QPushButton:hover {
                    background: rgba(255, 255, 255, 0.12);
                    color: #FFFFFF;
                    border-color: rgba(255, 255, 255, 0.18);
                }
                QPushButton:pressed {
                    background: rgba(255, 255, 255, 0.03);
                }
            """)
            chip.clicked.connect(lambda checked=False, c=cmd: self.action_requested.emit(c))
            bt_lay.addWidget(chip)
        comp_lay.addWidget(self.bento_telemetry)

        # Detail text / secondary line
        self.lbl_detail = QLabel("", self.page_companion)
        self.lbl_detail.setStyleSheet("""
            color: #94A3B8;
            font-size: 10px;
            font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif;
        """)
        self.lbl_detail.setWordWrap(True)
        self.lbl_detail.hide()
        comp_lay.addWidget(self.lbl_detail)

        # Progress bar (slim, frosted glass track with sapphire fill)
        self.progress_bar = QProgressBar(self.page_companion)
        self.progress_bar.setFixedHeight(4)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setStyleSheet("""
            QProgressBar {
                background: rgba(255, 255, 255, 0.06);
                border-radius: 2px;
                border: none;
            }
            QProgressBar::chunk {
                background: #06B6D4;
                border-radius: 2px;
            }
        """)
        self.progress_bar.hide()
        comp_lay.addWidget(self.progress_bar)

        # Permission Action Buttons Row
        self.perm_row = QWidget(self.page_companion)
        self.perm_row.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        pr_lay = QHBoxLayout(self.perm_row)
        pr_lay.setContentsMargins(0, 0, 0, 0)
        pr_lay.setSpacing(8)
        pr_lay.setAlignment(Qt.AlignmentFlag.AlignLeft)

        self.btn_allow = QPushButton("Allow Once", self.perm_row)
        self.btn_allow.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_allow.setStyleSheet("""
            QPushButton {
                background: rgba(34, 197, 94, 0.16);
                color: #4ADE80;
                border: 1px solid rgba(34, 197, 94, 0.32);
                border-radius: 10px;
                font-size: 10px;
                font-weight: 600;
                padding: 3px 12px;
                min-height: 20px;
            }
            QPushButton:hover {
                background: rgba(34, 197, 94, 0.28);
                color: #86EFAC;
                border-color: rgba(34, 197, 94, 0.45);
            }
        """)
        self.btn_allow.clicked.connect(self._on_allow_clicked)
        pr_lay.addWidget(self.btn_allow)

        self.btn_deny = QPushButton("Deny", self.perm_row)
        self.btn_deny.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_deny.setStyleSheet("""
            QPushButton {
                background: rgba(244, 63, 94, 0.16);
                color: #FB7185;
                border: 1px solid rgba(244, 63, 94, 0.32);
                border-radius: 10px;
                font-size: 10px;
                font-weight: 600;
                padding: 3px 12px;
                min-height: 20px;
            }
            QPushButton:hover {
                background: rgba(244, 63, 94, 0.28);
                color: #FDA4AF;
                border-color: rgba(244, 63, 94, 0.45);
            }
        """)
        self.btn_deny.clicked.connect(self._on_deny_clicked)
        pr_lay.addWidget(self.btn_deny)

        self.perm_row.hide()
        comp_lay.addWidget(self.perm_row)
        self.dashboard_stack.addWidget(self.page_companion)

        # Dashboard 1: Media Player
        self._setup_media_page()
        # Dashboard 2: Hardware Monitor
        self._setup_hardware_page()
        # Dashboard 3: Weather & Calendar
        self._setup_weather_page()
        # Dashboard 4: File Shelf
        self._setup_shelf_page()
        # Dashboard 5: Quick Lookup
        self._setup_lookup_page()

        self.dashboard_stack.hide()
        self._legacy_lay.addWidget(self.dashboard_stack)

        # By default, expanded container is hidden (compact idle)
        self.expanded_container.hide()
        self.root_lay.addWidget(self.expanded_container)

        # Backward compatibility alias
        self.lower_container = self.expanded_container

        # Apply initial tab active style
        self.set_active_dashboard(self._active_dashboard_idx)
        self._update_pin_button_style()

    def _setup_media_page(self):
        self.page_media = QWidget(self.dashboard_stack)
        self.page_media.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        m_lay = QVBoxLayout(self.page_media)
        m_lay.setContentsMargins(0, 0, 0, 0)
        m_lay.setSpacing(6)

        # Row 1: Source Switcher Dock (Windhawk inspired SMTC multi-source dock)
        self.media_source_dock = QWidget(self.page_media)
        self.media_source_lay = QHBoxLayout(self.media_source_dock)
        self.media_source_lay.setContentsMargins(0, 0, 0, 0)
        self.media_source_lay.setSpacing(4)
        self._media_source_buttons: Dict[str, QPushButton] = {}
        self._active_media_source: str = "desktop"
        self._default_media_sources = [
            {"id": "desktop", "name": "Desktop"},
            {"id": "spotify", "name": "Spotify"},
            {"id": "browser", "name": "Browser"},
        ]
        self._build_media_source_dock(self._default_media_sources)
        m_lay.addWidget(self.media_source_dock)

        # Row 2: Player Content (Badge + Info + Transport)
        content_row = QWidget(self.page_media)
        c_lay = QHBoxLayout(content_row)
        c_lay.setContentsMargins(0, 0, 0, 0)
        c_lay.setSpacing(8)

        # Left: Album Art / Media Badge
        self.media_badge = QFrame(content_row)
        self.media_badge.setFixedSize(32, 32)
        self.media_badge.setStyleSheet("""
            QFrame {
                background: rgba(255, 255, 255, 0.04);
                border: 1px solid rgba(255, 255, 255, 0.08);
                border-radius: 8px;
            }
        """)
        b_lay = QVBoxLayout(self.media_badge)
        b_lay.setContentsMargins(4, 4, 4, 4)
        self.lbl_media_icon = VectorIconButton("waveform", size=24, parent=self.media_badge)
        self.lbl_media_icon.setEnabled(False)
        b_lay.addWidget(self.lbl_media_icon)
        c_lay.addWidget(self.media_badge)

        # Middle: Track Info
        info_widget = QWidget(content_row)
        info_lay = QVBoxLayout(info_widget)
        info_lay.setContentsMargins(0, 0, 0, 0)
        info_lay.setSpacing(1)
        self.lbl_media_title = QLabel("Desktop Audio", info_widget)
        self.lbl_media_title.setStyleSheet("""
            color: #EDEDED;
            font-size: 11px;
            font-weight: 600;
            font-family: 'Segoe UI';
        """)
        info_lay.addWidget(self.lbl_media_title)

        self.lbl_media_artist = QLabel("Active Playback", info_widget)
        self.lbl_media_artist.setStyleSheet("""
            color: #8E929B;
            font-size: 10px;
            font-family: 'Segoe UI';
        """)
        info_lay.addWidget(self.lbl_media_artist)
        c_lay.addWidget(info_widget, 1)

        # Right: Transport Controls (Precision Vector Actions)
        ctrls = QWidget(content_row)
        ctrl_lay = QHBoxLayout(ctrls)
        ctrl_lay.setContentsMargins(0, 0, 0, 0)
        ctrl_lay.setSpacing(5)

        self.btn_media_prev = VectorIconButton("prev", size=22, parent=ctrls)
        self.btn_media_prev.setToolTip("Previous track")
        self.btn_media_prev.clicked.connect(lambda: _send_media_key(VK_MEDIA_PREV_TRACK))
        ctrl_lay.addWidget(self.btn_media_prev)

        self.btn_media_play = VectorIconButton("play_pause", size=24, parent=ctrls)
        self.btn_media_play.setToolTip("Play / Pause")
        self.btn_media_play.clicked.connect(lambda: _send_media_key(VK_MEDIA_PLAY_PAUSE))
        ctrl_lay.addWidget(self.btn_media_play)

        self.btn_media_next = VectorIconButton("next", size=22, parent=ctrls)
        self.btn_media_next.setToolTip("Next track")
        self.btn_media_next.clicked.connect(lambda: _send_media_key(VK_MEDIA_NEXT_TRACK))
        ctrl_lay.addWidget(self.btn_media_next)

        self.btn_media_mute = VectorIconButton("volume", size=22, parent=ctrls)
        self.btn_media_mute.setToolTip("Mute / Unmute")
        self.btn_media_mute.clicked.connect(lambda: _send_media_key(VK_VOLUME_MUTE))
        ctrl_lay.addWidget(self.btn_media_mute)

        c_lay.addWidget(ctrls)
        m_lay.addWidget(content_row)
        self.dashboard_stack.addWidget(self.page_media)

    def _build_media_source_dock(self, sources: List[Dict[str, Any]]):
        while self.media_source_lay.count():
            item = self.media_source_lay.takeAt(0)
            w = item.widget()
            if w:
                w.hide()
                w.deleteLater()
        self._media_source_buttons.clear()

        for src in sources:
            s_id = src.get("id", "src")
            s_name = src.get("name", s_id.capitalize())
            btn = QPushButton(s_name, self.media_source_dock)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFixedHeight(18)
            is_active = (s_id == self._active_media_source)
            self._update_media_source_btn_style(btn, is_active)
            btn.clicked.connect(lambda checked=False, target_id=s_id: self.select_media_source(target_id))
            self._media_source_buttons[s_id] = btn
            self.media_source_lay.addWidget(btn)
        self.media_source_lay.addStretch()

    def _update_media_source_btn_style(self, btn: QPushButton, is_active: bool):
        if is_active:
            btn.setStyleSheet("""
                QPushButton {
                    background: rgba(255, 255, 255, 0.16);
                    border: 1px solid rgba(255, 255, 255, 0.28);
                    border-radius: 8px;
                    color: #F8FAFC;
                    font-size: 10px;
                    font-weight: 600;
                    padding: 2px 7px;
                }
            """)
        else:
            btn.setStyleSheet("""
                QPushButton {
                    background: rgba(255, 255, 255, 0.04);
                    border: 1px solid rgba(255, 255, 255, 0.08);
                    border-radius: 8px;
                    color: #94A3B8;
                    font-size: 10px;
                    font-weight: 500;
                    padding: 2px 7px;
                }
                QPushButton:hover {
                    background: rgba(255, 255, 255, 0.08);
                    color: #F1F5F9;
                    border-color: rgba(255, 255, 255, 0.16);
                }
            """)

    def select_media_source(self, source_id: str):
        if source_id == self._active_media_source:
            return
        self._active_media_source = source_id
        for s_id, btn in self._media_source_buttons.items():
            self._update_media_source_btn_style(btn, s_id == source_id)
        self.media_source_changed.emit(source_id)

    def set_media_sources(self, sources: List[Dict[str, Any]]):
        self._build_media_source_dock(sources)

    def set_media_track(
        self,
        title: str,
        artist: str,
        source_id: Optional[str] = None,
        art_color: Optional[QColor] = None,
        icon: Optional[str] = None,
    ):
        if hasattr(self, "lbl_media_title"):
            self.lbl_media_title.setText(title or "Desktop Audio")
        if hasattr(self, "lbl_media_artist"):
            self.lbl_media_artist.setText(artist or "Active Playback")
        if icon and hasattr(self, "lbl_media_icon"):
            self.lbl_media_icon.setText(icon)
        if source_id and source_id in self._media_source_buttons:
            self.select_media_source(source_id)
        if art_color is not None and hasattr(self, "btn_media_play") and hasattr(self, "media_badge"):
            safe_c = ensure_contrast_against_background(art_color, IslandPalette.SMOKED_OBSIDIAN, min_ratio=3.0)
            hex_c = safe_c.name()
            self.media_badge.setStyleSheet(f"""
                QFrame {{
                    background: rgba(255, 255, 255, 0.05);
                    border: 1px solid {hex_c}88;
                    border-radius: 8px;
                }}
            """)
            self.btn_media_play.setStyleSheet(f"""
                QPushButton {{
                    background: {hex_c}24;
                    border: 1px solid {hex_c}66;
                    border-radius: 6px;
                    color: {hex_c};
                    font-size: 10px;
                    font-weight: 600;
                }}
                QPushButton:hover {{
                    background: {hex_c}40;
                    color: #FFFFFF;
                }}
            """)

    def _setup_hardware_page(self):
        self.page_hardware = QWidget(self.dashboard_stack)
        self.page_hardware.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        hw_lay = QVBoxLayout(self.page_hardware)
        hw_lay.setContentsMargins(0, 0, 0, 0)
        hw_lay.setSpacing(2)

        # Row 1: CPU
        cpu_row = QHBoxLayout()
        cpu_row.setContentsMargins(0, 0, 0, 0)
        cpu_row.setSpacing(6)
        cpu_lbl_title = QLabel("CPU", self.page_hardware)
        cpu_lbl_title.setFixedWidth(28)
        cpu_lbl_title.setStyleSheet("color: #8E929B; font-size: 10px; font-weight: 600; font-family: 'Segoe UI';")
        cpu_row.addWidget(cpu_lbl_title)

        self.bar_cpu = QProgressBar(self.page_hardware)
        self.bar_cpu.setFixedHeight(4)
        self.bar_cpu.setTextVisible(False)
        self.bar_cpu.setRange(0, 100)
        self.bar_cpu.setValue(15)
        self._update_bar_style(self.bar_cpu, 15)
        cpu_row.addWidget(self.bar_cpu, 1)

        self.lbl_cpu_val = QLabel("15%", self.page_hardware)
        self.lbl_cpu_val.setFixedWidth(30)
        self.lbl_cpu_val.setStyleSheet("color: #EDEDED; font-size: 10px; font-weight: 600; font-family: 'Segoe UI';")
        cpu_row.addWidget(self.lbl_cpu_val)
        hw_lay.addLayout(cpu_row)

        # Row 2: RAM
        ram_row = QHBoxLayout()
        ram_row.setContentsMargins(0, 0, 0, 0)
        ram_row.setSpacing(6)
        ram_lbl_title = QLabel("RAM", self.page_hardware)
        ram_lbl_title.setFixedWidth(28)
        ram_lbl_title.setStyleSheet("color: #8E929B; font-size: 10px; font-weight: 600; font-family: 'Segoe UI';")
        ram_row.addWidget(ram_lbl_title)

        self.bar_ram = QProgressBar(self.page_hardware)
        self.bar_ram.setFixedHeight(4)
        self.bar_ram.setTextVisible(False)
        self.bar_ram.setRange(0, 100)
        self.bar_ram.setValue(45)
        self._update_bar_style(self.bar_ram, 45)
        ram_row.addWidget(self.bar_ram, 1)

        self.lbl_ram_val = QLabel("45%", self.page_hardware)
        self.lbl_ram_val.setFixedWidth(30)
        self.lbl_ram_val.setStyleSheet("color: #EDEDED; font-size: 10px; font-weight: 600; font-family: 'Segoe UI';")
        ram_row.addWidget(self.lbl_ram_val)
        hw_lay.addLayout(ram_row)

        # Row 3: Disk & Battery telemetry summary
        sub_row = QHBoxLayout()
        sub_row.setContentsMargins(0, 0, 0, 0)
        self.lbl_disk_stat = QLabel("SSD: Ready", self.page_hardware)
        self.lbl_disk_stat.setStyleSheet("color: #8E929B; font-size: 9px; font-family: 'Segoe UI';")
        sub_row.addWidget(self.lbl_disk_stat)
        sub_row.addStretch()

        self.lbl_power_stat = QLabel("Power: Connected", self.page_hardware)
        self.lbl_power_stat.setStyleSheet("color: #10B981; font-size: 9px; font-weight: 600; font-family: 'Segoe UI';")
        sub_row.addWidget(self.lbl_power_stat)
        hw_lay.addLayout(sub_row)

        # Periodic Telemetry Update Timer
        self._hw_timer = QTimer(self)
        self._hw_timer.setInterval(1500)
        self._hw_timer.timeout.connect(self._refresh_hardware_stats)

        self.dashboard_stack.addWidget(self.page_hardware)

    def _setup_weather_page(self):
        self.page_weather = QWidget(self.dashboard_stack)
        self.page_weather.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        w_lay = QHBoxLayout(self.page_weather)
        w_lay.setContentsMargins(0, 0, 0, 0)
        w_lay.setSpacing(12)

        # Left: Live Weather
        w_box = QWidget(self.page_weather)
        wb_lay = QVBoxLayout(w_box)
        wb_lay.setContentsMargins(0, 0, 0, 0)
        wb_lay.setSpacing(2)

        self.lbl_weather_main = QLabel("22°C Clear", w_box)
        self.lbl_weather_main.setStyleSheet("color: #F8FAFC; font-size: 12px; font-weight: 600; font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif;")
        wb_lay.addWidget(self.lbl_weather_main)

        self.lbl_weather_sub = QLabel("Feels 23°C • 55% Hum", w_box)
        self.lbl_weather_sub.setStyleSheet("color: #94A3B8; font-size: 10px; font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif;")
        wb_lay.addWidget(self.lbl_weather_sub)

        self.lbl_weather_wind = QLabel("Wind 11 km/h", w_box)
        self.lbl_weather_wind.setStyleSheet("color: #64748B; font-size: 10px; font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif;")
        wb_lay.addWidget(self.lbl_weather_wind)
        w_lay.addWidget(w_box, 1)

        # Right: Mini Calendar
        cal_box = QWidget(self.page_weather)
        cb_lay = QVBoxLayout(cal_box)
        cb_lay.setContentsMargins(0, 0, 0, 0)
        cb_lay.setSpacing(2)

        now = datetime.datetime.now()
        month_str = now.strftime("%b %Y").upper()
        lbl_month = QLabel(month_str, cal_box)
        lbl_month.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl_month.setStyleSheet("color: #94A3B8; font-size: 10px; font-weight: 600; letter-spacing: 0.5px; font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif;")
        cb_lay.addWidget(lbl_month)

        days_row = QHBoxLayout()
        days_row.setContentsMargins(0, 0, 0, 0)
        days_row.setSpacing(2)
        # Display 7 days centered on today
        for offset in range(-3, 4):
            day_dt = now + datetime.timedelta(days=offset)
            d_lbl = QLabel(str(day_dt.day))
            d_lbl.setFixedSize(16, 16)
            d_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            if offset == 0:
                d_lbl.setStyleSheet("""
                    background: rgba(6, 182, 212, 0.20);
                    border: 1px solid rgba(6, 182, 212, 0.50);
                    color: #22D3EE;
                    border-radius: 8px;
                    font-size: 10px;
                    font-weight: 700;
                """)
            else:
                d_lbl.setStyleSheet("color: #94A3B8; font-size: 10px; font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif;")
            days_row.addWidget(d_lbl)
        cb_lay.addLayout(days_row)
        w_lay.addWidget(cal_box)

        self.dashboard_stack.addWidget(self.page_weather)

    def _setup_shelf_page(self):
        self.page_shelf = QWidget(self.dashboard_stack)
        self.page_shelf.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        s_lay = QVBoxLayout(self.page_shelf)
        s_lay.setContentsMargins(0, 0, 0, 0)
        s_lay.setSpacing(8)

        header_row = QHBoxLayout()
        header_row.setContentsMargins(0, 0, 0, 0)
        header_row.setSpacing(6)
        self.lbl_shelf_count = QLabel("File Shelf (0)", self.page_shelf)
        self.lbl_shelf_count.setStyleSheet("color: #F8FAFC; font-size: 12px; font-weight: 600; font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif;")
        header_row.addWidget(self.lbl_shelf_count)
        header_row.addStretch()

        btn_paste = QPushButton("+ Paste", self.page_shelf)
        btn_paste.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_paste.setStyleSheet("""
            QPushButton {
                background: rgba(255, 255, 255, 0.05);
                border: 1px solid rgba(255, 255, 255, 0.10);
                border-radius: 6px;
                color: #22D3EE;
                font-size: 10px;
                font-weight: 500;
                padding: 2px 8px;
            }
            QPushButton:hover {
                background: rgba(6, 182, 212, 0.18);
                color: #FFFFFF;
                border-color: rgba(6, 182, 212, 0.35);
            }
        """)
        btn_paste.clicked.connect(self.park_clipboard)
        header_row.addWidget(btn_paste)

        btn_clear = QPushButton("Clear", self.page_shelf)
        btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_clear.setStyleSheet("""
            QPushButton {
                background: rgba(255, 255, 255, 0.05);
                border: 1px solid rgba(255, 255, 255, 0.10);
                border-radius: 6px;
                color: #94A3B8;
                font-size: 10px;
                font-weight: 500;
                padding: 2px 8px;
            }
            QPushButton:hover {
                background: rgba(239, 68, 68, 0.16);
                color: #FB7185;
                border-color: rgba(239, 68, 68, 0.35);
            }
        """)
        btn_clear.clicked.connect(self.clear_parked_files)
        header_row.addWidget(btn_clear)
        s_lay.addLayout(header_row)

        # Parked items container
        self.shelf_items_widget = QWidget(self.page_shelf)
        self.shelf_items_lay = QHBoxLayout(self.shelf_items_widget)
        self.shelf_items_lay.setContentsMargins(0, 0, 0, 0)
        self.shelf_items_lay.setSpacing(6)
        self.shelf_items_lay.setAlignment(Qt.AlignmentFlag.AlignLeft)

        self.lbl_shelf_empty = QLabel("Drop files on island to park here", self.shelf_items_widget)
        self.lbl_shelf_empty.setStyleSheet("color: #94A3B8; font-size: 10px; font-style: italic; font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif;")
        self.shelf_items_lay.addWidget(self.lbl_shelf_empty)

        s_lay.addWidget(self.shelf_items_widget)
        self.dashboard_stack.addWidget(self.page_shelf)

    def _setup_lookup_page(self):
        self.page_lookup = QWidget(self.dashboard_stack)
        self.page_lookup.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        l_lay = QVBoxLayout(self.page_lookup)
        l_lay.setContentsMargins(0, 0, 0, 0)
        l_lay.setSpacing(6)

        self.lookup_input = QLineEdit(self.page_lookup)
        self.lookup_input.setPlaceholderText("Ask SPIDY, search Wiki, or type…")
        self.lookup_input.setFixedHeight(26)
        self.lookup_input.setStyleSheet("""
            QLineEdit {
                background: rgba(255, 255, 255, 0.05);
                border: 1px solid rgba(255, 255, 255, 0.10);
                border-radius: 6px;
                color: #F8FAFC;
                font-size: 12px;
                padding: 3px 8px;
                font-family: 'Segoe UI Variable Text', 'Segoe UI', -apple-system, sans-serif;
            }
            QLineEdit:focus {
                border-color: rgba(6, 182, 212, 0.60);
                background: rgba(255, 255, 255, 0.08);
            }
        """)
        self.lookup_input.returnPressed.connect(self._on_lookup_submitted)
        l_lay.addWidget(self.lookup_input)

        chips_row = QHBoxLayout()
        chips_row.setContentsMargins(0, 0, 0, 0)
        chips_row.setSpacing(6)
        lookups = [
            ("Wikipedia", "Search Wikipedia: "),
            ("Dictionary", "Define: "),
            ("Status", "Show system status"),
            ("Vision", "Analyze current screen"),
        ]
        for btn_label, cmd in lookups:
            c = QPushButton(btn_label, self.page_lookup)
            c.setCursor(Qt.CursorShape.PointingHandCursor)
            c.setStyleSheet("""
                QPushButton {
                    background: rgba(255, 255, 255, 0.04);
                    border: 1px solid rgba(255, 255, 255, 0.08);
                    border-radius: 6px;
                    color: #94A3B8;
                    font-size: 10px;
                    padding: 2px 7px;
                    font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif;
                }
                QPushButton:hover {
                    background: rgba(255, 255, 255, 0.10);
                    color: #F8FAFC;
                    border-color: rgba(255, 255, 255, 0.16);
                }
            """)
            c.clicked.connect(lambda checked=False, query=cmd: self._on_quick_lookup_chip(query))
            chips_row.addWidget(c)
        chips_row.addStretch()
        l_lay.addLayout(chips_row)

        self.dashboard_stack.addWidget(self.page_lookup)

    # ------------------------------------------------------------------
    # Dashboard Management & Telemetry Helpers
    # ------------------------------------------------------------------

    def set_active_dashboard(self, index: int):
        """Switches active dashboard page with active tab pill highlight."""
        if not hasattr(self, "dashboard_stack") or self.dashboard_stack.count() == 0:
            return
        clamped_idx = max(0, min(index, self.dashboard_stack.count() - 1))
        self._active_dashboard_idx = clamped_idx
        self.dashboard_stack.setCurrentIndex(clamped_idx)

        titles = [
            "SPIDY • Companion",
            "SPIDY • Media",
            "SPIDY • Telemetry",
            "SPIDY • Weather",
            "SPIDY • File Shelf",
            "SPIDY • Search",
        ]
        if hasattr(self, "lbl_nav_title"):
            t_idx = min(clamped_idx, len(titles) - 1)
            self.lbl_nav_title.setText(titles[t_idx])

        # Update styling of segmented tab buttons (Active: subtle cyan pill, Inactive: muted text)
        for i, btn in enumerate(self.tab_buttons):
            if i == clamped_idx:
                btn.setStyleSheet("""
                    QPushButton {
                        background: rgba(6, 182, 212, 0.16);
                        border: 1px solid rgba(6, 182, 212, 0.35);
                        border-radius: 8px;
                        color: #06B6D4;
                        font-size: 10px;
                        font-weight: 600;
                        padding: 0 8px;
                        font-family: 'Segoe UI Variable Text', 'Segoe UI', -apple-system, sans-serif;
                    }
                """)
            else:
                btn.setStyleSheet("""
                    QPushButton {
                        background: transparent;
                        border: 1px solid transparent;
                        border-radius: 8px;
                        color: #64748B;
                        font-size: 10px;
                        font-weight: 500;
                        padding: 0 8px;
                        font-family: 'Segoe UI Variable Text', 'Segoe UI', -apple-system, sans-serif;
                    }
                    QPushButton:hover {
                        background: rgba(255, 255, 255, 0.05);
                        color: #94A3B8;
                        border-color: rgba(255, 255, 255, 0.08);
                    }
                """)

        if hasattr(self, "_hw_timer"):
            if clamped_idx == 2 and self._is_expanded:
                self._hw_timer.start()
                self._refresh_hardware_stats()
            else:
                self._hw_timer.stop()

        # Weather auto-refresh if old
        if clamped_idx == 3:
            self._fetch_weather_async()

        if self._is_expanded:
            self._user_expanded = True

        if hasattr(self, "_config_mgr"):
            self._config_mgr.set("active_dashboard", clamped_idx)

    def _on_sys_volume_changed(self, vol: float, mute: bool):
        title = "System Volume"
        sub = "Muted" if mute else f"{int(vol * 100)}%"
        icon = "Mute" if mute else "Volume"
        if hasattr(self, "context_engine") and self.context_engine:
            self.context_engine.post_alert(title, sub, icon, vol)

    def _on_sys_power_changed(self, ac: bool, pct: int):
        """
        Passive battery telemetry & charging-state handler.
        CRITICAL: Routine percentage updates must NEVER trigger Dynamic Island expansion,
        collapse an already expanded island, interrupt active dashboards, or restart animations.
        """
        ac_changed = (self._last_power_ac is not None and self._last_power_ac != ac)
        self._last_power_ac = ac
        self._last_power_pct = pct

        # 1. Update Hardware Dashboard in place
        if hasattr(self, "lbl_power_stat"):
            plug_str = " AC" if ac else ""
            if pct >= 0:
                self.lbl_power_stat.setText(f"{pct}%{plug_str}" if ac else f"{pct}% Battery")
            else:
                self.lbl_power_stat.setText("AC Connected" if ac else "On Battery")

        # 2. Inform Context Engine passively
        if hasattr(self, "context_engine") and self.context_engine:
            if hasattr(self.context_engine, "handle_battery_telemetry"):
                self.context_engine.handle_battery_telemetry(pct, ac)

        # 3. Legitimate alerts: only for low battery warnings while discharging on battery power
        if not ac:
            if pct <= 10 and pct > 0 and not self._critical_battery_alerted:
                self._critical_battery_alerted = True
                self._low_battery_alerted = True
                if hasattr(self, "context_engine") and self.context_engine:
                    self.context_engine.post_battery_alert(
                        "Critical Battery", f"{pct}% remaining — please connect charger", "🪫", pct / 100.0, timeout_ms=3500
                    )
            elif pct <= 20 and pct > 10 and not self._low_battery_alerted:
                self._low_battery_alerted = True
                if hasattr(self, "context_engine") and self.context_engine:
                    self.context_engine.post_battery_alert(
                        "Low Battery", f"{pct}% remaining", "🪫", pct / 100.0, timeout_ms=3000
                    )
        else:
            # Re-arm alert latches when connected to AC power
            self._low_battery_alerted = False
            self._critical_battery_alerted = False

    def _on_sys_clipboard_changed(self, snip: str):
        if hasattr(self, "context_engine") and self.context_engine:
            self.context_engine.post_alert("Copied Snippet", snip, "📋", -1.0)

    def _on_context_mode_changed(self, mode_str: str):
        if mode_str == IslandContextMode.AMBIENT.value:
            if not self._is_pinned and not getattr(self, "_user_expanded", False):
                self.collapse()
        elif mode_str == IslandContextMode.VOICE.value:
            self.set_active_dashboard(0)
            if self._island_state == IslandState.PERMISSION and self._active_permission_req is not None:
                return
            if self._island_state in (IslandState.WORKING, IslandState.ERROR):
                self.expand()
        elif mode_str == IslandContextMode.MEDIA.value:
            self.set_active_dashboard(1)
            self.expand()
        elif mode_str == IslandContextMode.SHELF.value:
            self.set_active_dashboard(4)
            self.expand()

    def _on_alert_posted(self, title: str, subtitle: str, icon: str, value: float):
        if hasattr(self, "lbl_status"):
            self.lbl_status.setText(f"{icon}  {title}: {subtitle}")
        if hasattr(self, "progress_bar"):
            if value >= 0.0:
                self.progress_bar.show()
                self.progress_bar.setValue(int(min(1.0, max(0.0, value)) * 100))
            else:
                self.progress_bar.hide()

        # If island was collapsed, expand it to show the alert (unless a permission challenge is active)
        if not self._is_expanded and self._active_permission_req is None:
            self.set_active_dashboard(0)
            self.expand()

    def next_dashboard(self):
        count = self.dashboard_stack.count()
        if count > 0:
            self.set_active_dashboard((self._active_dashboard_idx + 1) % count)

    def prev_dashboard(self):
        count = self.dashboard_stack.count()
        if count > 0:
            self.set_active_dashboard((self._active_dashboard_idx - 1) % count)

    def toggle_pin(self):
        self._is_pinned = not self._is_pinned
        self._update_pin_button_style()
        if hasattr(self, "_config_mgr"):
            self._config_mgr.set("pinned", self._is_pinned)
        if hasattr(self, "context_engine") and self.context_engine:
            self.context_engine.set_pinned(self._is_pinned)

    def _update_pin_button_style(self):
        if not hasattr(self, "btn_pin"):
            return
        if isinstance(self.btn_pin, VectorIconButton):
            self.btn_pin.set_pinned(self._is_pinned)
            return
        if self._is_pinned:
            self.btn_pin.setStyleSheet("""
                QPushButton {
                    background: rgba(245, 158, 11, 0.20);
                    border: 1px solid rgba(245, 158, 11, 0.45);
                    border-radius: 4px;
                    color: #FBBF24;
                    font-size: 8px;
                }
            """)
        else:
            self.btn_pin.setStyleSheet("""
                QPushButton {
                    background: rgba(255, 255, 255, 0.06);
                    border: 1px solid rgba(255, 255, 255, 0.10);
                    border-radius: 4px;
                    color: #94A3B8;
                    font-size: 8px;
                }
                QPushButton:hover {
                    background: rgba(255, 255, 255, 0.12);
                    color: #F8FAFC;
                    border-color: rgba(255, 255, 255, 0.20);
                }
            """)

    def _update_bar_style(self, bar: QProgressBar, val: int):
        if val >= 90:
            chunk_col = "#FB7185"
        elif val >= 75:
            chunk_col = "#FBBF24"
        else:
            chunk_col = "#06B6D4"
        bar.setStyleSheet(f"""
            QProgressBar {{
                background: rgba(255, 255, 255, 0.08);
                border-radius: 2px;
                border: 1px solid rgba(255, 255, 255, 0.08);
            }}
            QProgressBar::chunk {{
                background: {chunk_col};
                border-radius: 2px;
            }}
        """)

    def _refresh_hardware_stats(self):
        try:
            from system_telemetry import system_telemetry_service
            snap = system_telemetry_service.get_snapshot()
            cpu_val = int(snap.cpu_percent)
            mem_val = int(snap.memory_percent)
            self.bar_cpu.setValue(cpu_val)
            self._update_bar_style(self.bar_cpu, cpu_val)
            self.lbl_cpu_val.setText(f"{cpu_val}%")

            self.bar_ram.setValue(mem_val)
            self._update_bar_style(self.bar_ram, mem_val)
            self.lbl_ram_val.setText(f"{mem_val}%")

            free_pct = 100 - int(snap.disk_percent)
            self.lbl_disk_stat.setText(f"SSD: {free_pct}% free ({snap.disk_free_gb:.0f}G)")

            if snap.battery_percent is not None:
                plug_str = " AC" if snap.battery_plugged else " Battery"
                self.lbl_power_stat.setText(f"{snap.battery_percent:.0f}%{plug_str}")
            else:
                self.lbl_power_stat.setText("AC Connected")
        except Exception:
            pass

    def _fetch_weather_async(self):
        now = time.time()
        if (now - getattr(self, "_weather_last_fetched", 0.0)) < 300.0:
            return
        self._weather_last_fetched = now

        def _worker():
            try:
                import urllib.request
                req = urllib.request.Request("https://wttr.in/?format=j1", headers={"User-Agent": "curl/8.0"})
                with urllib.request.urlopen(req, timeout=4.0) as resp:
                    if resp.status == 200:
                        data = json.loads(resp.read().decode("utf-8"))
                        curr = data.get("current_condition", [{}])[0]
                        temp = curr.get("temp_C", "--")
                        desc = curr.get("weatherDesc", [{}])[0].get("value", "Clear")
                        feels = curr.get("FeelsLikeC", "--")
                        hum = curr.get("humidity", "--")
                        wind = curr.get("windspeedKmph", "--")

                        # Post back safely
                        QTimer.singleShot(0, lambda: self._apply_weather(temp, desc, feels, hum, wind))
            except Exception:
                pass

        th = threading.Thread(target=_worker, daemon=True)
        th.start()

    def _apply_weather(self, temp: str, desc: str, feels: str, hum: str, wind: str):
        if hasattr(self, "lbl_weather_main"):
            self.lbl_weather_main.setText(f"{temp}°C {desc}")
        if hasattr(self, "lbl_weather_sub"):
            self.lbl_weather_sub.setText(f"Feels {feels}°C • {hum}% Hum")
        if hasattr(self, "lbl_weather_wind"):
            self.lbl_weather_wind.setText(f"Wind {wind} km/h")

    # ── File & Text Snippet Shelf Handlers (Windhawk FileTray inspired) ──
    @property
    def _parked_files(self) -> List[str]:
        return [it["content"] for it in self._parked_items if it.get("type") == "file"]

    @_parked_files.setter
    def _parked_files(self, files: List[str]):
        self._parked_items = [
            {"id": f, "type": "file", "content": f, "title": os.path.basename(f)}
            for f in files
        ]

    def park_file(self, path: str):
        if path and not any(it.get("type") == "file" and it.get("content") == path for it in self._parked_items):
            self._parked_items.append({
                "id": path,
                "type": "file",
                "content": path,
                "title": os.path.basename(path),
            })
            self._rebuild_shelf_ui()

    def park_text(self, text: str, title: Optional[str] = None):
        if not text or not text.strip():
            return
        cleaned = text.strip()
        first_line = cleaned.splitlines()[0][:14] if cleaned.splitlines() else "Snippet"
        t = title or (first_line + ("…" if len(first_line) == 14 else ""))
        item_id = f"txt_{time.time()}_{len(self._parked_items)}"
        self._parked_items.append({
            "id": item_id,
            "type": "text",
            "content": cleaned,
            "title": t,
        })
        self._rebuild_shelf_ui()

    def park_clipboard(self):
        try:
            from PySide6.QtGui import QGuiApplication
            clip = QGuiApplication.clipboard()
            if clip:
                txt = clip.text()
                if txt and txt.strip():
                    self.park_text(txt.strip())
        except Exception as e:
            print(f"[spidy:island] Could not park clipboard text: {e}", flush=True)

    def remove_parked_item(self, identifier: str):
        self._parked_items = [it for it in self._parked_items if it.get("id") != identifier and it.get("content") != identifier]
        self._rebuild_shelf_ui()

    def remove_parked_file(self, path: str):
        self.remove_parked_item(path)

    def clear_parked_files(self):
        self._parked_items.clear()
        self._rebuild_shelf_ui()

    def _copy_snippet_to_clipboard(self, text: str, widget: Optional[QWidget] = None):
        try:
            from PySide6.QtGui import QGuiApplication
            clip = QGuiApplication.clipboard()
            if clip:
                clip.setText(text)
                if widget:
                    widget.setToolTip("Copied snippet to clipboard!")
        except Exception as e:
            print(f"[spidy:island] Failed to copy text snippet: {e}", flush=True)

    def _rebuild_shelf_ui(self):
        if not hasattr(self, "shelf_items_lay"):
            return
        # Clear existing items
        while self.shelf_items_lay.count():
            item = self.shelf_items_lay.takeAt(0)
            w = item.widget()
            if w:
                w.hide()
                w.deleteLater()

        count = len(self._parked_items)
        self.lbl_shelf_count.setText(f"File Shelf ({count})")

        if count == 0:
            lbl = QLabel("Drop files or paste snippets to park here", self.shelf_items_widget)
            lbl.setStyleSheet("color: #94A3B8; font-size: 10px; font-style: italic; font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif;")
            self.shelf_items_lay.addWidget(lbl)
            return

        for it in self._parked_items[-4:]:  # Show up to 4 most recent
            is_text = (it.get("type") == "text")
            title = it.get("title", "Item")
            content = it.get("content", "")
            item_id = it.get("id", title)
            icon = "📝 " if is_text else "📄 "

            chip = QWidget(self.shelf_items_widget)
            chip.setStyleSheet("""
                QWidget {
                    background: rgba(255, 255, 255, 0.05);
                    border: 1px solid rgba(255, 255, 255, 0.10);
                    border-radius: 6px;
                }
            """)
            c_lay = QHBoxLayout(chip)
            c_lay.setContentsMargins(5, 2, 5, 2)
            c_lay.setSpacing(4)

            display_title = icon + title[:10] + ("…" if len(title) > 10 else "")
            btn_action = QPushButton(display_title)
            btn_action.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_action.setStyleSheet("border: none; background: transparent; color: #F8FAFC; font-size: 10px; font-weight: 500; font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif;")
            btn_action.setToolTip(content[:100] + ("…" if len(content) > 100 else ""))
            if is_text:
                btn_action.clicked.connect(lambda checked=False, txt=content, chip_w=btn_action: self._copy_snippet_to_clipboard(txt, chip_w))
            else:
                btn_action.clicked.connect(lambda checked=False, target=content: self._open_file(target))
            c_lay.addWidget(btn_action)

            btn_del = VectorIconButton("close", size=12)
            btn_del.setToolTip("Remove item")
            btn_del.clicked.connect(lambda checked=False, target_id=item_id: self.remove_parked_item(target_id))
            c_lay.addWidget(btn_del)

            self.shelf_items_lay.addWidget(chip)

    def _open_file(self, path: str):
        if path and os.path.exists(path):
            try:
                os.startfile(path)
            except Exception as e:
                print(f"[spidy:island] Could not launch file {path}: {e}", flush=True)

    # ── Quick Lookup Handlers ──
    def _on_lookup_submitted(self):
        text = self.lookup_input.text().strip()
        if text:
            self.action_requested.emit(text)
            self.lookup_input.clear()

    def _on_quick_lookup_chip(self, query: str):
        if query.endswith(": "):
            self.lookup_input.setText(query)
            self.lookup_input.setFocus()
        else:
            self.action_requested.emit(query)

    # ── Privacy Indicator Controls ──
    def set_mic_active(self, active: bool):
        if self._mic_active != active:
            self._mic_active = active
            self.update()

    def set_camera_active(self, active: bool):
        if self._camera_active != active:
            self._camera_active = active
            self.update()

    def set_privacy_indicators_enabled(self, enabled: bool):
        self._privacy_indicators_enabled = enabled
        if hasattr(self, "_config_mgr"):
            self._config_mgr.set("privacy_indicators", enabled)
        self.update()

    def set_theme(self, theme_name: str):
        self._current_theme = theme_name
        if hasattr(self, "_config_mgr"):
            self._config_mgr.set("theme", theme_name)
        self.update()

    def set_expand_on_hover(self, enabled: bool):
        # Hover-triggered expansion permanently disabled per Phase 4 interaction model
        self._expand_on_hover = False
        if hasattr(self, "_config_mgr"):
            self._config_mgr.set("expand_on_hover", False)

    # ------------------------------------------------------------------
    # Morph Animation Property
    # ------------------------------------------------------------------

    def set_soft_cosmic_theme(self, dark: bool):
        self._soft_cosmic_dark = bool(dark)
        if hasattr(self, "unified_shell"):
            self.unified_shell.apply_theme(dark=self._soft_cosmic_dark)
        self.update()

    @Property(QSize)
    def morph_size(self) -> QSize:
        return QSize(int(self._cur_w), int(self._cur_h))

    @morph_size.setter
    def morph_size(self, size: QSize):
        self._cur_w = float(size.width())
        self._cur_h = float(size.height())
        self._main_w = self._cur_w
        self._main_h = self._cur_h
        self.setFixedSize(size)
        if not self._is_expanded:
            self.top_bar.setFixedWidth(size.width())
            if not self._intro_active:
                self.character.setFixedSize(64, 50)
                self.character._offset_x = 0.0
        self.update()

    # ------------------------------------------------------------------
    # Smooth Geometry Transition to Target Island State
    # ------------------------------------------------------------------

    def transition_to_state(
        self,
        state: IslandState,
        custom_main_w: Optional[int] = None,
        timeout_ms: int = 0,
        custom_main_h: Optional[int] = None,
    ):
        """Morphs the physical island surface smoothly into the target IslandState."""
        self._island_state = state
        geom = self.STATE_GEOMETRY.get(state, (self.COMPACT_W, self.COMPACT_H))
        tw, th = geom[0], geom[1]
        if custom_main_w is not None:
            tw = custom_main_w
        if custom_main_h is not None:
            th = custom_main_h

        if th > self.COMPACT_H:
            self.expanded_container.show()
            self._is_expanded = True
        else:
            self._is_expanded = False
            if self.height() <= self.COMPACT_H:
                self.expanded_container.hide()

        self._anim.stop()
        self._anim.setStartValue(self.size())
        self._anim.setEndValue(QSize(tw, th))
        self._anim.start()

        if timeout_ms > 0:
            self._collapse_timer.start(timeout_ms)

    def _dock_character_to_expanded_rail(self):
        if hasattr(self, "unified_shell") and hasattr(self, "character"):
            self.top_bar.hide()
            self.character.setParent(self.unified_shell.avatar_slot)
            self.character.setFixedSize(88, 88)
            self.unified_shell.avatar_slot_lay.addWidget(self.character)
            self.character.show()

    def _dock_character_to_pebble(self):
        if hasattr(self, "top_bar") and hasattr(self, "character"):
            self.character.setParent(self.top_bar)
            self.character.setFixedSize(64, 50)
            self.top_bar_lay.addWidget(self.character)
            self.top_bar.show()
            self.character.show()

    def _on_anim_finished(self):
        """Called when geometry morph animation finishes to finalize layout states."""
        if not self._is_expanded and hasattr(self, "expanded_container"):
            if self.height() <= self.COMPACT_H + 8:
                self.expanded_container.hide()
                self._dock_character_to_pebble()

    def expand(self, timeout_ms: int = 0, immediate: bool = False, is_user: bool = False):
        """Legacy island expansion removed: always open the single authoritative Developer Workspace window."""
        self._is_expanded = False
        self._user_expanded = False
        if hasattr(self, "expanded_container"):
            self.expanded_container.hide()
        self.open_workspace_requested.emit()

    def collapse(self, force: bool = False):
        """Collapse unified interface smoothly back into compact organic pebble."""
        if getattr(self, "_is_pinned", False) and not force:
            return
        self._is_expanded = False
        self._user_expanded = False
        if hasattr(self, "_hw_timer"):
            self._hw_timer.stop()

        geom = self.STATE_GEOMETRY.get(self._island_state, (self.COMPACT_W, self.COMPACT_H))
        tw, th = geom[0], geom[1]
        self._dock_character_to_pebble()
        if hasattr(self, "permission_panel"):
            self.permission_panel.hide()
        self.expanded_container.hide()
        self._anim.stop()
        self._anim.setStartValue(self.size())
        self._anim.setEndValue(QSize(tw, th))
        self._anim.start()
        self.expansion_toggled.emit(False)

    def toggle_expansion(self):
        self.open_workspace_requested.emit()

    # ------------------------------------------------------------------
    # Authoritative 5-Stage Cinematic Startup Intro Sequence
    # ------------------------------------------------------------------

    def start_cinematic_intro(self, on_stage4: Optional[Any] = None, on_complete: Optional[Any] = None):
        """
        Launches the authoritative 5-stage cinematic intro sequence once on genuine startup:
        - Stage 1: Awakening & Materialization (0.0s - 0.6s)
        - Stage 2: Specular Identity Reveal (0.6s - 1.4s)
        - Stage 3: Cognitive Calibration & 3D Assembly (1.4s - 2.2s)
        - Stage 4: Avatar Activation & Morph to Compact (2.2s - 3.0s)
        - Stage 5: Seamless Settle to Normal Operation (3.0s+)
        """
        if self._intro_completed or self._intro_active:
            return

        self._intro_active = True
        self._intro_stage = 1
        self._intro_elapsed = 0.0
        self._intro_start_time = time.time()
        self._on_stage4_cb = on_stage4
        self._on_intro_complete_cb = on_complete
        self._stage4_dispatched = False

        # Set character into intro mode
        self.character._intro_active = True
        self.character._intro_elapsed = 0.0
        self.character._intro_rings_alpha = 0.0
        self.character._offset_x = 0.0

        # Start emergence pose
        try:
            from desktop_companion.expression_controller import EXPRESSIVE_PRESETS
            self.character.expression_controller.set_pose(EXPRESSIVE_PRESETS["arrival_emergence"])
        except Exception:
            pass

        # 24 3D perspective particles in Mineral Petrol and Liquid Platinum
        self._intro_particles = []
        for i in range(24):
            seed = i * 17.38 + 5.12
            self._intro_particles.append({
                "base_x": math.sin(seed * 1.3) * 110.0,
                "base_y": math.cos(seed * 2.1) * 14.0,
                "speed": 65.0 + (i % 5) * 18.0,
                "offset": i * 35.0,
                "tone": "cyan" if i % 3 == 0 else ("violet" if i % 3 == 1 else "white")
            })

        # Set initial dimensions for Emergence stage
        self._main_w = 80.0
        self._main_h = 18.0
        self._cur_w = 80.0
        self._cur_h = 18.0
        self.setFixedSize(80, 18)
        self.top_bar.setFixedSize(80, 18)
        self.character.setFixedSize(80, 18)
        if self.parentWidget() and self.parentWidget().size() != self.size():
            self.parentWidget().setFixedSize(self.size())

        self._intro_timer = QTimer(self)
        self._intro_timer.setInterval(16)  # 60 FPS
        self._intro_timer.timeout.connect(self._on_intro_tick)
        self._intro_timer.start()
        self.update()

    def _on_intro_tick(self):
        if not self._intro_active:
            return
        now = time.time()
        elapsed = now - self._intro_start_time
        self._intro_elapsed = elapsed
        self.character._intro_elapsed = elapsed

        if elapsed < 0.7:
            # Stage A: Emergence & Materialization from Obsidian Void (0.0s - 0.7s)
            self._intro_stage = 1
            p1 = min(1.0, elapsed / 0.7)
            e = math.sin(p1 * math.pi / 2.0)
            mw = 80.0 + (280.0 - 80.0) * e
            mh = 18.0 + (48.0 - 18.0) * e
            self._main_w = mw
            self._main_h = mh
            self._cur_w = mw
            self._cur_h = mh
            self.setFixedSize(int(mw), int(mh))
            self.top_bar.setFixedSize(int(mw), int(mh))
            self.character.setFixedSize(int(mw), int(mh))
            self.character._offset_x = 75.0 * e
            self.character._intro_rings_alpha = 0.0

        elif elapsed < 1.5:
            # Stage B: 3D Gyroscopic Assembly & Mineral Orbital Calibration (0.7s - 1.5s)
            self._intro_stage = 2
            p2 = min(1.0, (elapsed - 0.7) / 0.8)
            mw = 280.0
            mh = 48.0
            self._main_w = mw
            self._main_h = mh
            self._cur_w = mw
            self._cur_h = mh
            self.setFixedSize(280, 48)
            self.top_bar.setFixedSize(280, 48)
            self.character.setFixedSize(280, 48)
            self.character._offset_x = 75.0
            self.character._intro_rings_alpha = min(1.0, p2 / 0.5)

        elif elapsed < 2.3:
            # Stage C: Real Initialization & Liquid-Metal Typography Reveal (1.5s - 2.3s)
            self._intro_stage = 3
            mw = 280.0
            mh = 48.0
            self._main_w = mw
            self._main_h = mh
            self._cur_w = mw
            self._cur_h = mh
            self.setFixedSize(280, 48)
            self.top_bar.setFixedSize(280, 48)
            self.character.setFixedSize(280, 48)
            self.character._offset_x = 75.0
            self.character._intro_rings_alpha = 1.0

        elif elapsed < 3.2:
            # Stage D: Avatar Activation Choreography & Smooth Morph to Compact (2.3s - 3.2s)
            self._intro_stage = 4
            if not self._stage4_dispatched:
                self._stage4_dispatched = True
                if self._on_stage4_cb:
                    try:
                        self._on_stage4_cb()
                    except Exception as e:
                        print(f"[spidy:intro] Stage 4 callback notice: {e}", flush=True)

            p4 = min(1.0, (elapsed - 2.3) / 0.9)
            e = 0.5 - 0.5 * math.cos(p4 * math.pi)
            mw = 280.0 - (280.0 - float(self.COMPACT_W)) * e
            mh = 48.0 - (48.0 - float(self.COMPACT_H)) * e
            self._main_w = mw
            self._main_h = mh
            self._cur_w = mw
            self._cur_h = mh
            self.setFixedSize(int(mw), int(mh))
            self.top_bar.setFixedSize(int(mw), int(mh))
            self.character.setFixedSize(int(mw), int(mh))
            self.character._offset_x = 75.0 * (1.0 - e)
            self.character._intro_rings_alpha = max(0.0, 1.0 - p4 / 0.5)

        else:
            # Stage E: Settle to Stable Normal Operation (3.2s+)
            self._finish_cinematic_intro()
            return

        if self.parentWidget() and self.parentWidget().size() != self.size():
            self.parentWidget().setFixedSize(self.size())

        win = self.window()
        if win and win is not self:
            if hasattr(win, "_sync_window_to_island"):
                win._sync_window_to_island()
            else:
                content_h = max(win.layout().sizeHint().height() if win.layout() else int(self._main_h), int(self._main_h))
                if win.height() != content_h:
                    win.setMinimumHeight(0)
                    win.resize(win.width(), content_h)

        self.update()
        self.character.update()

    def _finish_cinematic_intro(self):
        if self._intro_completed:
            return
        self._intro_active = False
        self._intro_completed = True
        if self._intro_timer:
            self._intro_timer.stop()
            self._intro_timer = None

        self._intro_particles.clear()
        self.character._intro_active = False
        self.character._intro_rings_alpha = 0.0
        self.character._offset_x = 0.0

        self._cur_w = float(self.COMPACT_W)
        self._cur_h = float(self.COMPACT_H)
        self._main_w = float(self.COMPACT_W)
        self._main_h = float(self.COMPACT_H)
        self.setFixedSize(self.COMPACT_W, self.COMPACT_H)
        self.top_bar.setFixedSize(self.COMPACT_W, self.COMPACT_H)
        self.character.setFixedSize(64, 50)
        if self.parentWidget() and self.parentWidget().size() != self.size():
            self.parentWidget().setFixedSize(self.size())

        if hasattr(self, "_pending_post_intro_state") and self._pending_post_intro_state:
            p_state, p_msg, p_det = self._pending_post_intro_state
            self._pending_post_intro_state = None
            self.set_state(p_state, p_msg, p_det)
        else:
            self.transition_to_state(IslandState.COMPANION)
        if self._on_intro_complete_cb:
            cb = self._on_intro_complete_cb
            self._on_intro_complete_cb = None
            try:
                cb()
            except Exception as e:
                print(f"[spidy:intro] Intro complete callback notice: {e}", flush=True)

        self.update()
        self.character.update()

    def skip_cinematic_intro(self):
        """Immediately fast-forwards intro if user interacts or demands immediate access."""
        if self._intro_active:
            if not self._stage4_dispatched and self._on_stage4_cb:
                self._stage4_dispatched = True
                try:
                    self._on_stage4_cb()
                except Exception:
                    pass
            self._finish_cinematic_intro()

    def pause_ambient_animations(self):
        """Pause 40 FPS ambient animations when companion window is hidden."""
        if hasattr(self, "_wave_timer") and self._wave_timer and self._wave_timer.isActive():
            self._wave_timer.stop()
        if hasattr(self, "character") and hasattr(self.character, "pause_animation"):
            self.character.pause_animation()

    def cleanup(self):
        """Stop all timers, animations, and background observers on shutdown."""
        for attr in (
            "_wave_timer",
            "_collapse_timer",
            "_transient_restore_timer",
            "_thinking_timeout_timer",
            "_intro_timer",
        ):
            timer = getattr(self, attr, None)
            if timer is not None:
                try:
                    if timer.isActive():
                        timer.stop()
                except Exception:
                    pass
        if hasattr(self, "_anim") and self._anim is not None:
            try:
                self._anim.stop()
            except Exception:
                pass
        if hasattr(self, "character") and hasattr(self.character, "pause_animation"):
            try:
                self.character.pause_animation()
            except Exception:
                pass
        if hasattr(self, "sys_observer") and self.sys_observer is not None:
            try:
                self.sys_observer.stop()
            except Exception:
                pass

    def resume_ambient_animations(self):
        """Resume ambient animations when companion window is shown."""
        if hasattr(self, "_wave_timer") and self._wave_timer and not self._wave_timer.isActive():
            self._wave_timer.start()
        if hasattr(self, "character") and hasattr(self.character, "resume_animation"):
            self.character.resume_animation()
        self.update()

    def feed_audio_energy(self, amp: float):
        """Direct acoustic amplitude feed for reactive speech & listening visuals."""
        self._cur_amplitude = float(amp)
        if hasattr(self, "character") and self.character:
            self.character.feed_audio_energy(amp)
        self.update()

    # ------------------------------------------------------------------
    # Waveform Tick
    # ------------------------------------------------------------------

    def _dispatch_state_change(self, state: AgentState, message: str = "", detail: str = ""):
        """Dispatches operational state transitions to parent window controller if hosted, or applies locally."""
        win = self.window()
        if win and hasattr(win, "set_agent_state") and win is not self:
            win.set_agent_state(state, message, detail)
        else:
            self.set_state(state, message, detail)

    def _on_wave_tick(self):
        while self._voice_event_queue:
            try:
                evt_type, data = self._voice_event_queue.popleft()
                if evt_type == VoiceEventType.AUDIO_PLAYBACK_STARTED:
                    self._dispatch_state_change(AgentState.SPEAKING, message="Speaking...", detail="")
                elif evt_type == VoiceEventType.AUDIO_PLAYBACK_PROGRESS:
                    amp = float(data.get("amplitude", 0.0))
                    self._cur_amplitude = amp
                    self.character.feed_audio_energy(amp)
                elif evt_type == VoiceEventType.AUDIO_PLAYBACK_ENDED:
                    self._cur_amplitude = 0.0
                    self.character.feed_audio_energy(0.0)
                    if self._island_state == IslandState.SPEAKING:
                        self._dispatch_state_change(AgentState.IDLE, message="Ready", detail="")
                elif evt_type == VoiceEventType.BARGE_IN:
                    self._cur_amplitude = 0.0
                    self.character.feed_audio_energy(0.0)
                    self._dispatch_state_change(AgentState.LISTENING, message="Listening...", detail="")
                elif evt_type == VoiceEventType.USER_SPEECH_START:
                    if self._island_state not in (IslandState.SPEAKING, IslandState.WORKING):
                        self._dispatch_state_change(AgentState.LISTENING, message="Listening...", detail="")
            except Exception:
                break

        self._wave_phase += 0.15
        if self._wave_phase > 2 * math.pi:
            self._wave_phase -= 2 * math.pi
        if self._island_state in (IslandState.LISTENING, IslandState.SPEAKING, IslandState.THINKING, IslandState.WORKING):
            self.update()

    # ------------------------------------------------------------------
    # State & Context Dispatch
    # ------------------------------------------------------------------

    @property
    def presence_level(self) -> PresenceLevel:
        return self._presence_level

    def set_presence_level(self, level: PresenceLevel):
        self._presence_level = level
        self.update()

    def set_state(self, state: AgentState, message: str = "", detail: str = ""):
        if self._intro_active:
            # During cinematic intro, buffer incoming background states without aborting the animation choreography.
            # User interactions (clicking or dragging) explicitly call skip_cinematic_intro().
            self._pending_post_intro_state = (state, message, detail)
            if state == AgentState.ERROR:
                self._state = state
                self._message = message if message else state.value
                self._detail = detail
            return

        # Prevent a delayed completion event from overriding a new voice request that has already started
        if state == AgentState.SUCCESS and self._state == AgentState.LISTENING:
            return

        self._state = state
        self.character.set_state(state)

        agent_to_island: Dict[AgentState, IslandState] = {
            AgentState.IDLE:                   IslandState.COMPANION,
            AgentState.LISTENING:              IslandState.LISTENING,
            AgentState.THINKING:               IslandState.THINKING,
            AgentState.WORKING:                IslandState.WORKING,
            AgentState.OBSERVING:              IslandState.CURIOSITY,
            AgentState.SPEAKING:               IslandState.SPEAKING,
            AgentState.WAITING_FOR_PERMISSION: IslandState.PERMISSION,
            AgentState.WAITING_FOR_USER:       IslandState.LISTENING,
            AgentState.SUCCESS:                IslandState.SUCCESS,
            AgentState.WARNING:                IslandState.WARNING,
            AgentState.ERROR:                  IslandState.ERROR,
            AgentState.QUEUED:                 IslandState.QUEUED,
            AgentState.CANCELLED:              IslandState.CANCELLED,
            AgentState.DISCONNECTED:           IslandState.DORMANT,
        }

        self._island_state = agent_to_island.get(state, IslandState.COMPANION)

        # Notify decoupled Central Context Engine of agent state transitions
        if hasattr(self, "context_engine") and self.context_engine:
            self.context_engine.handle_agent_state(state, message)

        # Presence level
        if state in (AgentState.LISTENING, AgentState.THINKING, AgentState.WORKING, AgentState.SPEAKING, AgentState.WAITING_FOR_PERMISSION, AgentState.SUCCESS, AgentState.ERROR, AgentState.QUEUED):
            self._presence_level = PresenceLevel.ACTIVE
        elif state == AgentState.DISCONNECTED:
            self._presence_level = PresenceLevel.DORMANT
        else:
            self._presence_level = PresenceLevel.COMPANION

        # Unified accent from SpidyPalette via get_visual_state_config
        self._accent = get_visual_state_config(state).color
        self._message = message if message else state.value
        self._detail = detail

        # Authoritative queue position extraction
        if state == AgentState.QUEUED:
            import re
            m = re.search(r'#?(\d+)', f"{detail} {message}")
            if m:
                try:
                    self._queue_count = int(m.group(1))
                except Exception:
                    self._queue_count = 1
            else:
                self._queue_count = 1
        else:
            self._queue_count = 0

        # Update labels
        if state == AgentState.IDLE:
            self.lbl_status.setText("Ready for voice and automation commands")
            self.bento_telemetry.show()
        else:
            self.lbl_status.setText(self._message)
            self.bento_telemetry.hide()

        if detail:
            self.lbl_detail.setText(detail[:80])
            self.lbl_detail.show()
        else:
            self.lbl_detail.hide()

        if state == AgentState.WAITING_FOR_PERMISSION:
            self.perm_row.show()
            if hasattr(self, "permission_panel") and self._active_permission_req is not None:
                if hasattr(self, "unified_shell"):
                    self.unified_shell.hide()
                self.permission_panel.show()
        else:
            self.perm_row.hide()
            if hasattr(self, "permission_panel"):
                self.permission_panel.hide()
            if hasattr(self, "unified_shell"):
                self.unified_shell.show()

        if state == AgentState.DISCONNECTED:
            self._active_permission_req = None
            self._permission_queue.clear()
            self.perm_row.hide()
            if hasattr(self, "permission_panel"):
                self.permission_panel.hide()
            if self._is_expanded:
                self.collapse(force=True)

        # Sync lower section and capsule geometry cleanly without clipping
        if self._island_state == IslandState.PERMISSION and self._active_permission_req is None:
            if not self._intro_active:
                self.transition_to_state(IslandState.COMPANION)
        elif self._island_state in (IslandState.WORKING, IslandState.PERMISSION, IslandState.ERROR):
            if not self._intro_active:
                custom_h = None
                if self._island_state == IslandState.PERMISSION and hasattr(self, "permission_panel"):
                    hint_h = self.permission_panel.sizeHint().height()
                    custom_h = max(176, min(280, self.COMPACT_H + max(96, hint_h) + 18))
                self.transition_to_state(self._island_state, custom_main_h=custom_h)
        elif self._island_state == IslandState.COMPANION:
            if self._is_expanded and not getattr(self, "_is_pinned", False) and not self._intro_active:
                self.collapse()
            elif not self._is_expanded:
                self._lower_h = 0.0
                self.expanded_container.hide()

        # Manage transient auto-restore and thinking timeout timers
        if hasattr(self, "_transient_restore_timer"):
            self._transient_restore_timer.stop()
        if hasattr(self, "_thinking_timeout_timer") and state != AgentState.THINKING:
            self._thinking_timeout_timer.stop()

        if state == AgentState.SUCCESS:
            if hasattr(self, "_transient_restore_timer"):
                self._transient_restore_timer.start(2500)
        elif state == AgentState.CANCELLED:
            if hasattr(self, "_transient_restore_timer"):
                self._transient_restore_timer.start(2000)
        elif state == AgentState.THINKING:
            if hasattr(self, "_thinking_timeout_timer"):
                self._thinking_timeout_timer.start(30000)

        # Update progress bar presentation for task execution
        if hasattr(self, "progress_bar"):
            if state == AgentState.WORKING:
                cfg = get_visual_state_config(state)
                self.progress_bar.setStyleSheet(
                    f"QProgressBar {{ background: rgba(255, 255, 255, 0.08); border-radius: 1.5px; border: 1px solid rgba(255, 255, 255, 0.08); }} "
                    f"QProgressBar::chunk {{ background: {cfg.color.name()}; border-radius: 1.5px; }}"
                )
                self.progress_bar.show()
            else:
                self.progress_bar.hide()

        # Smoothly morph capsule to state geometry if not user-expanded
        if not self._is_expanded and not self._intro_active:
            geom = self.STATE_GEOMETRY.get(self._island_state, (self.COMPACT_W, self.COMPACT_H))
            tw, th = geom[0], geom[1]
            if th == self.COMPACT_H and (self.size() != QSize(tw, th) or self._anim.endValue() != QSize(tw, th)):
                self._anim.stop()
                self._anim.setStartValue(self.size())
                self._anim.setEndValue(QSize(tw, th))
                self._anim.start()

        self.update()

    def _on_transient_restore_timeout(self):
        if self._state in (AgentState.SUCCESS, AgentState.CANCELLED):
            self._dispatch_state_change(AgentState.IDLE, message="Ready", detail="")

    def _on_thinking_timeout(self):
        if self._state == AgentState.THINKING:
            self._dispatch_state_change(AgentState.ERROR, message="Request Timed Out", detail="Reasoning service did not respond within timeout window.")

    def set_permission_challenge(self, req: PermissionRequest, spoken_prompt: str = ""):
        if req.id in self._decided_permission_ids:
            return
        if self._active_permission_req is not None:
            if self._active_permission_req.id == req.id:
                return
            if any(q.id == req.id for q in self._permission_queue):
                return
            self._permission_queue.append(req)
            return
        self._present_permission_request(req, spoken_prompt=spoken_prompt)

    def _present_permission_request(self, req: PermissionRequest, spoken_prompt: str = ""):
        self._active_permission_req = req
        action_name = req.action.replace("_", " ").title()
        msg = spoken_prompt if spoken_prompt else f"Approval needed: {action_name}"
        desc = req.description or "Confirmation required before executing this action."

        if hasattr(self, "unified_shell"):
            self.unified_shell.hide()
        if hasattr(self, "permission_panel"):
            self.perm_panel_title.setText(msg)
            self.perm_panel_desc.setText(desc)
            self.permission_panel.show()
            self.permission_panel.adjustSize()

        self._dock_character_to_pebble()
        self.set_state(AgentState.WAITING_FOR_PERMISSION, message=msg, detail=desc)
        self.lbl_status.setText(msg)
        self.expanded_container.show()
        hint_h = self.permission_panel.sizeHint().height() if hasattr(self, "permission_panel") else 120
        target_h = max(176, min(280, self.COMPACT_H + max(96, hint_h) + 18))
        self.transition_to_state(IslandState.PERMISSION, custom_main_w=360, custom_main_h=target_h)
        self.update()

    def clear_permission_state(self):
        self._active_permission_req = None
        self._permission_queue.clear()
        self.perm_row.hide()
        if hasattr(self, "permission_panel"):
            self.permission_panel.hide()
        if hasattr(self, "unified_shell"):
            self.unified_shell.show()
        self._island_state = IslandState.COMPANION
        self.collapse(force=True)

    def _decide_active_permission(self, decision: str):
        req = self._active_permission_req
        if req is None:
            return
        req_id = req.id
        if req_id in self._decided_permission_ids:
            return
        self._decided_permission_ids.append(req_id)
        if len(self._decided_permission_ids) > 100:
            self._decided_permission_ids = self._decided_permission_ids[-100:]
        self._active_permission_req = None
        self.permission_decided.emit(req_id, decision)

        if self._permission_queue:
            next_req = self._permission_queue.pop(0)
            self._present_permission_request(next_req)
            return

        self.perm_row.hide()
        if hasattr(self, "permission_panel"):
            self.permission_panel.hide()
        if hasattr(self, "unified_shell"):
            self.unified_shell.show()
        self._island_state = IslandState.COMPANION
        self.collapse(force=True)

    def _on_allow_clicked(self):
        self._decide_active_permission("ALLOW")

    def _on_deny_clicked(self):
        self._decide_active_permission("DENY")

    def set_task_progress(self, percent: int, label: str = ""):
        self._progress = percent
        self.progress_bar.setValue(percent)
        self.progress_bar.show()
        if label:
            self.lbl_detail.setText(f"{label} ({percent}%)")
            self.lbl_detail.show()
        self.transition_to_state(IslandState.WORKING)
        self.update()

    # ------------------------------------------------------------------
    # Mouse & Drag Interaction
    # ------------------------------------------------------------------

    def mousePressEvent(self, event):
        if self._intro_active:
            self.skip_cinematic_intro()
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_time = time.time()
            self._press_active = True
            self._press_global_pos = event.globalPosition().toPoint() if hasattr(event, "globalPosition") else event.globalPos()
            if reaction_engine.is_peeking():
                reaction_engine.handle_caught_peeking()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            if not getattr(self, "_press_active", False):
                event.accept()
                return
            self._press_active = False
            rel_pos = event.globalPosition().toPoint() if hasattr(event, "globalPosition") else event.globalPos()
            start_pos = getattr(self, "_press_global_pos", rel_pos)
            moved = (rel_pos - start_pos).manhattanLength()
            if moved >= 6:
                event.accept()
                return
            self.open_workspace_requested.emit()
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def dragEnterEvent(self, event):
        if self._intro_active:
            self.skip_cinematic_intro()
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self._is_drag_active = True
            self.character.on_drag_enter()
            self.drag_state_changed.emit(True)
            self.update()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            pos = event.position() if hasattr(event, "position") else event.pos()
            center = QPointF(self.width() / 2.0, self.height() / 2.0)
            dist = math.hypot(pos.x() - center.x(), pos.y() - center.y())
            self.character.on_drag_approach(dist)
            self.update()
        else:
            event.ignore()

    def dragLeaveEvent(self, event):
        self._is_drag_active = False
        self.character.on_drag_leave()
        self.drag_state_changed.emit(False)
        self.update()
        event.accept()

    def dropEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            urls = event.mimeData().urls()
            paths = [u.toLocalFile() for u in urls if u.isLocalFile()]
            self._is_drag_active = False
            self.drag_state_changed.emit(False)
            if paths:
                for p in paths:
                    self.park_file(p)
                self.file_dropped.emit(paths)
                if self._is_expanded:
                    self.set_active_dashboard(4)
            self.update()
        else:
            event.ignore()

    def wheelEvent(self, event):
        if self._is_expanded and hasattr(self, "dashboard_stack"):
            delta = event.angleDelta().y()
            if delta != 0:
                if delta < 0:
                    self.next_dashboard()
                else:
                    self.prev_dashboard()
                event.accept()
                return
        super().wheelEvent(event)

    def enterEvent(self, event):
        super().enterEvent(event)

    def leaveEvent(self, event):
        super().leaveEvent(event)

    def contextMenuEvent(self, event):
        if self._intro_active:
            self.skip_cinematic_intro()
        menu = QMenu(self)
        menu.setStyleSheet("""
            QMenu {
                background-color: rgba(14, 16, 22, 0.96);
                color: #F8FAFC;
                border: 1px solid rgba(255, 255, 255, 0.12);
                border-radius: 8px;
                padding: 4px;
                font-family: 'Segoe UI', -apple-system, sans-serif;
                font-size: 10px;
            }
            QMenu::item {
                padding: 4px 18px 4px 12px;
                border-radius: 4px;
            }
            QMenu::item:selected {
                background-color: rgba(255, 255, 255, 0.12);
                color: #FFFFFF;
            }
            QMenu::separator {
                height: 1px;
                background: rgba(255, 255, 255, 0.10);
                margin: 3px 6px;
            }
        """)

        # Pin / Unpin
        pin_act = menu.addAction("Pin Open" if not self._is_pinned else "Unpin Island")
        pin_act.triggered.connect(self.toggle_pin)

        # Dashboard Switch Submenu
        dash_menu = menu.addMenu("Dashboards")
        dash_names = [
            ("AI Companion", 0),
            ("Media Player", 1),
            ("Hardware Monitor", 2),
            ("Weather & Calendar", 3),
            ("File Shelf", 4),
            ("Quick Lookup", 5),
        ]
        for name, idx in dash_names:
            prefix = "✓ " if self._active_dashboard_idx == idx else "   "
            act = dash_menu.addAction(f"{prefix}{name}")
            act.triggered.connect(lambda checked=False, i=idx: self.set_active_dashboard(i))

        # Themes Submenu
        theme_menu = menu.addMenu("Themes")
        themes = [
            IslandTheme.OBSIDIAN_VOID,
            IslandTheme.CYBER_NAVY,
            IslandTheme.GRAPHITE,
            IslandTheme.NORD_FROST,
            IslandTheme.PORCELAIN,
        ]
        for th in themes:
            prefix = "✓ " if self._current_theme == th else "   "
            act = theme_menu.addAction(f"{prefix}{th}")
            act.triggered.connect(lambda checked=False, t=th: self.set_theme(t))

        menu.addSeparator()

        # Privacy Indicators Toggle
        priv_prefix = "✓ " if self._privacy_indicators_enabled else "   "
        priv_act = menu.addAction(f"{priv_prefix}Hardware Privacy Dots")
        priv_act.triggered.connect(lambda: self.set_privacy_indicators_enabled(not self._privacy_indicators_enabled))

        menu.addSeparator()

        open_ws_act = menu.addAction("Open Workspace")
        open_ws_act.triggered.connect(lambda: self.open_workspace_requested.emit())

        menu.exec(event.globalPos())
        event.accept()
    def resizeEvent(self, event):
        super().resizeEvent(event)
        parent = self.parentWidget()
        if parent is not None and type(parent) is QWidget:
            parent.setFixedSize(self.size())

    # ------------------------------------------------------------------
    # Procedural Continuous Physical Paint (Smoked-Glass Hardware Finish)
    # ------------------------------------------------------------------

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)

        w = float(self.width())
        h = float(self.height())
        r = min(h / 2.0, 22.0) if h <= 50.0 else 20.0

        # ── 1. Restrained Ambient Shadow (Expanded Card Only) ──────────
        painter.setPen(Qt.PenStyle.NoPen)
        if self._is_expanded or h > 100.0:
            painter.setBrush(QBrush(QColor(0, 0, 0, 55)))
            painter.drawRoundedRect(QRectF(1.0, 2.0, w - 2.0, h - 2.0), 18.0, 18.0)

        # ── 2. Haishoku Jiten Symmetrical Capsule / Expanded Card ──────
        dark = getattr(self, "_soft_cosmic_dark", True)
        if dark:
            bg_col = QColor(28, 40, 52, 250)        # Ink Navy #1C2834
            border_col = QColor(242, 233, 218, 34)  # Porcelain hairline
        else:
            bg_col = QColor(242, 233, 218, 252)     # Porcelain #F2E9DA
            border_col = QColor(28, 40, 52, 36)     # Ink Navy hairline

        painter.setBrush(QBrush(bg_col))
        drag_border_col = QColor(200, 121, 91, 175)  # Persimmon drag border
        border_pen = QPen(drag_border_col if self._is_drag_active else border_col, 1.0)
        painter.setPen(border_pen)

        cap_r = (h / 2.0) if (not self._is_expanded and h <= 56.0) else 18.0
        island_rect = QRectF(0.5, 0.5, w - 1.0, h - 1.0)
        painter.drawRoundedRect(island_rect, cap_r, cap_r)

        # Subtle inner top highlight + restrained 4px state dot when active (no text/icons)
        if not self._is_expanded and h <= 56.0:
            painter.setPen(QPen(QColor(255, 255, 255, 16), 1.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(island_rect.adjusted(1.0, 1.0, -1.0, -1.0), max(1.0, cap_r - 1.0), max(1.0, cap_r - 1.0))

            dot_colors = {
                IslandState.LISTENING: QColor(125, 211, 252, 220),   # Sky blue
                IslandState.THINKING: QColor(196, 181, 253, 220),    # Lavender
                IslandState.SPEAKING: QColor(253, 230, 138, 220),    # Warm cream
                IslandState.WORKING: QColor(134, 239, 172, 220),     # Sage
                IslandState.ERROR: QColor(252, 165, 165, 230),       # Muted rose
                IslandState.PERMISSION: QColor(253, 186, 116, 230),  # Soft amber
            }
            dot_col = dot_colors.get(self._island_state)
            if dot_col is not None:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QBrush(dot_col))
                painter.drawEllipse(QPointF(w - 16.0, h / 2.0), 2.5, 2.5)

        # Compact mode displays ONLY the centered SPIDY avatar — no text, icons, or bars.
    
            # ── 6. Cinematic Intro Visual Effects (Typography Reveal & 3D Particles) ────
        if self._intro_active:
            elapsed = self._intro_elapsed

            # Stage B/C 3D Perspective Particles Matrix in Mineral Petrol, Liquid Platinum & Amber
            if 0.7 <= elapsed < 2.5 and self._intro_particles:
                focal_p = 150.0
                p_intensity = min(1.0, (elapsed - 0.7) / 0.4) if elapsed < 1.5 else (1.0 if elapsed < 2.1 else max(0.0, 1.0 - (elapsed - 2.1) / 0.4))
                for pt in self._intro_particles:
                    pz = -60.0 + ((elapsed * pt["speed"] + pt["offset"]) % 180.0) - 30.0
                    ps = focal_p / max(20.0, focal_p + pz)
                    psx = (w / 2.0) - 30.0 + pt["base_x"] * ps
                    psy = (h / 2.0) + pt["base_y"] * ps
                    pr = max(0.8, 1.8 * ps)
                    p_alpha = int(180 * p_intensity * min(1.0, ps))
                    t = pt.get("tone", "white")
                    if t == "cyan":
                        p_col = QColor(59, 130, 246, p_alpha)     # Sapphire Blue
                    elif t == "violet":
                        p_col = QColor(139, 92, 246, int(p_alpha * 0.9)) # Royal Violet
                    else:
                        p_col = QColor(255, 255, 255, p_alpha)   # Specular White
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(QBrush(p_col))
                    painter.drawEllipse(QPointF(psx, psy), pr, pr)

            text_alpha = 0.0
            if 0.6 <= elapsed < 1.3:
                text_alpha = min(1.0, (elapsed - 0.6) / 0.4)
            elif 1.3 <= elapsed < 2.0:
                text_alpha = 1.0
            elif 2.0 <= elapsed < 2.6:
                text_alpha = max(0.0, 1.0 - (elapsed - 2.0) / 0.5)

            if text_alpha > 0.01:
                tx = 22.0
                ty = 10.0

                # Clean off-white wordmark + restrained cyan hairline
                title_font = QFont("Segoe UI Variable Display", 12, QFont.Weight.DemiBold)
                title_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.6)
                painter.setFont(title_font)
                painter.setPen(QColor(248, 250, 252, int(245 * text_alpha)))
                painter.drawText(QRectF(tx, ty, 140, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "SPIDY")

                painter.setPen(QPen(QColor(6, 182, 212, int(190 * text_alpha)), 1.0))
                painter.drawLine(QPointF(tx, ty + 19.0), QPointF(tx + 96.0, ty + 19.0))

                sub_font = QFont("Segoe UI Variable Text", 8, QFont.Weight.Normal)
                painter.setFont(sub_font)
                painter.setPen(QColor(148, 163, 184, int(215 * text_alpha)))
                painter.drawText(QRectF(tx, ty + 22.0, 140, 12), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "Desktop companion")
