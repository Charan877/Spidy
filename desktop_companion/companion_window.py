"""
SPIDY Voice — Desktop Companion Window  (v4 — Character-First)
==============================================================

Compact mode = ONLY the living white character floating on the desktop.
No capsule bar, no activity drawer, no transcript, no input box.

When a contextual surface is needed, it slides in below the character.
Character stays visible at top-center always.

Layout:
    ┌─────────────────────────────────────────────┐
    │   (transparent — character floats here)     │
    │           [SPIDY character]                 │
    │                                             │
    │  [ contextual surface — hidden by default ] │
    └─────────────────────────────────────────────┘

Window: FramelessWindowHint + WA_TranslucentBackground
Position: top-center of primary monitor, y≈25px
Size (compact): 200×230px
Size (expanded surface): 520×auto
"""

import html
import json
import math
import os
import sys
import time
from typing import Optional

from PySide6.QtCore import (
    Property,
    QPoint,
    QPointF,
    QRect,
    QSize,
    Qt,
    QTimer,
    Signal,
    QPropertyAnimation,
    QEasingCurve,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QDragEnterEvent,
    QDropEvent,
    QFont,
    QIcon,
    QPainter,
    QPixmap,
    QPen,
    QBrush,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from desktop_companion.protocol import (
    ActivityItem,
    AgentState,
    MicrophoneState,
    PermissionRequest,
    SurfaceAction,
    SurfaceModel,
    SurfaceType,
)
from desktop_companion.dynamic_surfaces import (
    BaseSurfaceView,
    dynamic_surface_manager,
)
from desktop_companion.dynamic_island import SpidyDynamicIsland, IslandState
from desktop_companion.developer_workspace import DeveloperWorkspaceWindow
from desktop_companion.spidy_character import SpidyCharacterCore
from desktop_companion.ws_client import CompanionWebSocketClient
from desktop_companion.visual_state import get_visual_state_config
from reaction_engine import reaction_engine, CompanionEmotion
from operating_modes import mode_manager, OperatingMode


def is_screen_clipping_active() -> bool:
    """
    Detect if Windows Snipping Tool, ScreenClippingHost, or ScreenClip UI is foreground.
    Inspired by Windhawk Dynamic Island ScreenClipUiActive() algorithm.
    """
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return False
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return False
        kernel32 = ctypes.windll.kernel32
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        hproc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
        if not hproc:
            return False
        try:
            buf = ctypes.create_unicode_buffer(512)
            size = wintypes.DWORD(512)
            if kernel32.QueryFullProcessImageNameW(hproc, 0, buf, ctypes.byref(size)):
                exe = os.path.basename(buf.value).lower()
                return exe in ("snippingtool.exe", "screenclippinghost.exe", "screenclip.exe")
        finally:
            kernel32.CloseHandle(hproc)
    except Exception:
        pass
    return False



# ---------------------------------------------------------------------------
# Compact mode dimensions
# ---------------------------------------------------------------------------
COMPACT_W = 360   # standard window width
COMPACT_H = 220   # standard window height

# Expanded surface width
SURFACE_W = 520


# ---------------------------------------------------------------------------
# Minimal stylesheets — only for contextual surfaces and permission card
# ---------------------------------------------------------------------------
SURFACE_STYLESHEET = """
QWidget {
    font-family: 'Segoe UI Variable Text', 'Segoe UI', -apple-system, BlinkMacSystemFont, sans-serif;
    color: #F8FAFC;
    font-size: 11px;
}

QFrame#SurfacePanel {
    background: #0B0F17;
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 16px;
}

QFrame#PermissionCard {
    background: #111827;
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 14px;
}

QFrame#ActivityDrawer {
    background: #111827;
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 14px;
}

QPushButton.SurfaceBtn {
    background: rgba(255, 255, 255, 0.04);
    border: 1px solid rgba(255, 255, 255, 0.08);
    color: #94A3B8;
    font-size: 11px;
    font-weight: 500;
    padding: 3px 8px;
    border-radius: 6px;
}
QPushButton.SurfaceBtn:hover {
    background: rgba(255, 255, 255, 0.10);
    color: #F8FAFC;
    border-color: rgba(255, 255, 255, 0.16);
}
QPushButton.SurfaceBtn:pressed {
    background: rgba(255, 255, 255, 0.14);
    color: #FFFFFF;
}

QPushButton#AllowBtn {
    background: rgba(34, 197, 94, 0.18);
    color: #4ADE80;
    font-size: 11px;
    font-weight: 600;
    border: 1px solid rgba(34, 197, 94, 0.35);
    border-radius: 8px;
    padding: 6px 14px;
}
QPushButton#AllowBtn:hover {
    background: rgba(34, 197, 94, 0.30);
    color: #86EFAC;
    border-color: rgba(34, 197, 94, 0.50);
}
QPushButton#AllowBtn:pressed {
    background: rgba(34, 197, 94, 0.40);
}
QPushButton#AllowBtn:focus {
    border: 1px solid #4ADE80;
}

QPushButton#SessionAllowBtn {
    background: rgba(6, 182, 212, 0.12);
    color: #06B6D4;
    font-size: 11px;
    font-weight: 600;
    border: 1px solid rgba(6, 182, 212, 0.30);
    border-radius: 8px;
    padding: 6px 14px;
}
QPushButton#SessionAllowBtn:hover {
    background: rgba(6, 182, 212, 0.22);
    color: #22D3EE;
    border-color: rgba(6, 182, 212, 0.45);
}
QPushButton#SessionAllowBtn:pressed {
    background: rgba(6, 182, 212, 0.30);
    color: #FFFFFF;
}

QPushButton#DenyBtn {
    background: rgba(239, 68, 68, 0.16);
    color: #FB7185;
    font-size: 11px;
    font-weight: 600;
    border: 1px solid rgba(239, 68, 68, 0.35);
    border-radius: 8px;
    padding: 6px 14px;
}
QPushButton#DenyBtn:hover {
    background: rgba(239, 68, 68, 0.28);
    color: #FDA4AF;
    border-color: rgba(239, 68, 68, 0.50);
}
QPushButton#DenyBtn:pressed {
    background: rgba(239, 68, 68, 0.38);
}

QLineEdit#CommandInput {
    background: rgba(255, 255, 255, 0.05);
    border: 1px solid rgba(255, 255, 255, 0.10);
    border-radius: 8px;
    padding: 6px 10px;
    color: #F8FAFC;
    font-size: 11px;
}
QLineEdit#CommandInput:focus {
    border: 1px solid rgba(6, 182, 212, 0.60);
    background: rgba(255, 255, 255, 0.08);
}

QPushButton#SendBtn {
    background: #06B6D4;
    border: 1px solid rgba(255, 255, 255, 0.15);
    border-radius: 8px;
    color: #FFFFFF;
    font-size: 11px;
    font-weight: 600;
    padding: 6px 14px;
}
QPushButton#SendBtn:hover {
    background: #0891B2;
    color: #FFFFFF;
}
QPushButton#SendBtn:pressed {
    background: #0E7490;
}

QScrollArea { border: none; background: transparent; }"""


# ---------------------------------------------------------------------------
# Permission Card
# ---------------------------------------------------------------------------
class PermissionCard(QFrame):
    decision_made = Signal(str, str)   # (req_id, "ALLOW"|"DENY")

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("PermissionCard")
        self._req: Optional[PermissionRequest] = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)

        # Title row
        title_row = QHBoxLayout()
        badge = QLabel("PERMISSION REQUIRED")
        badge.setStyleSheet(
            "font-size: 10px; font-weight: 700; color: #BE123C; letter-spacing: 0.8px;"
        )
        title_row.addWidget(badge)
        title_row.addStretch()
        close_btn = QPushButton("✕")
        close_btn.setProperty("class", "SurfaceBtn")
        close_btn.clicked.connect(self._on_deny)
        title_row.addWidget(close_btn)
        lay.addLayout(title_row)

        # Title
        self.title_lbl = QLabel()
        self.title_lbl.setStyleSheet(
            "font-size: 13px; font-weight: 600; color: #253449; letter-spacing: -0.1px;"
        )
        self.title_lbl.setWordWrap(True)
        lay.addWidget(self.title_lbl)

        # Details
        self.details_lbl = QLabel()
        self.details_lbl.setStyleSheet(
            "font-size: 11px; color: #68788C; font-family: 'Consolas', monospace; line-height: 1.4;"
        )
        self.details_lbl.setWordWrap(True)
        lay.addWidget(self.details_lbl)

        # Voice cue
        v = QLabel("Say 'Yes' or 'Allow' to proceed, or 'No' to cancel.")
        v.setStyleSheet("color: #456FA8; font-size: 11px; font-weight: 500;")
        lay.addWidget(v)

        # Buttons
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)

        self.allow_btn = QPushButton("Allow Once")
        self.allow_btn.setObjectName("AllowBtn")
        self.allow_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.allow_btn.clicked.connect(self._on_allow)
        btn_row.addWidget(self.allow_btn)

        self.session_btn = QPushButton("Session Allow")
        self.session_btn.setObjectName("SessionAllowBtn")
        self.session_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.session_btn.clicked.connect(self._on_allow)
        btn_row.addWidget(self.session_btn)

        btn_row.addStretch()

        self.deny_btn = QPushButton("Deny")
        self.deny_btn.setObjectName("DenyBtn")
        self.deny_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.deny_btn.clicked.connect(self._on_deny)
        btn_row.addWidget(self.deny_btn)

        lay.addLayout(btn_row)
        self.hide()

    def set_request(self, req: PermissionRequest):
        self._req = req
        action_name = req.action.replace("_", " ").title()
        self.title_lbl.setText(action_name)
        args_str = ""
        if req.arguments:
            if isinstance(req.arguments, dict):
                clean = {k: v for k, v in req.arguments.items() if not k.startswith("_")}
                args_str = json.dumps(clean, indent=2)
            else:
                args_str = str(req.arguments)
            if len(args_str) > 140:
                args_str = args_str[:140] + "…}"
        desc = req.description or f"Executing '{req.action}' requires your confirmation."
        self.details_lbl.setText(f"{desc}\n{args_str}" if args_str else desc)
        self.show()

    def _on_allow(self):
        if self._req:
            self.decision_made.emit(self._req.id, "ALLOW")
            self.hide()

    def _on_deny(self):
        if self._req:
            self.decision_made.emit(self._req.id, "DENY")
            self.hide()


# ---------------------------------------------------------------------------
# Activity Drawer (hidden by default — can be toggled from tray)
# ---------------------------------------------------------------------------
class ActivityDrawer(QFrame):
    message_submitted = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("ActivityDrawer")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(6)

        hdr = QHBoxLayout()
        t = QLabel("ACTIVITY & COMMAND CONSOLE")
        t.setStyleSheet("font-size: 9px; font-weight: 700; color: #64748B; letter-spacing: 0.8px;")
        hdr.addWidget(t)
        hdr.addStretch()
        lay.addLayout(hdr)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setMinimumHeight(80)
        self.scroll.setMaximumHeight(140)
        self.scroll.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.content = QWidget()
        self.items_lay = QVBoxLayout(self.content)
        self.items_lay.setContentsMargins(0, 0, 0, 0)
        self.items_lay.setSpacing(4)

        # Bento Empty State Card (shown when no activities exist)
        self.empty_card = QFrame()
        self.empty_card.setObjectName("BentoEmptyState")
        self.empty_card.setStyleSheet("""
            QFrame#BentoEmptyState {
                background: rgba(18, 22, 30, 0.70);
                border: 1px solid rgba(255, 255, 255, 0.08);
                border-radius: 10px;
            }
        """)
        empty_lay = QVBoxLayout(self.empty_card)
        empty_lay.setContentsMargins(10, 8, 10, 8)
        empty_lay.setSpacing(6)

        # Telemetry header row
        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(4)
        sys_lbl = QLabel("SPIDY • AUTONOMOUS COMPANION")
        sys_lbl.setStyleSheet("font-size: 9px; font-weight: 700; color: #94A3B8; letter-spacing: 0.8px;")
        top_row.addWidget(sys_lbl)
        top_row.addStretch()
        status_dot = QLabel("● ACTIVE")
        status_dot.setStyleSheet("font-size: 9px; font-weight: 700; color: #22C55E; background: rgba(34, 197, 94, 0.12); border: 1px solid rgba(34, 197, 94, 0.28); border-radius: 4px; padding: 1px 6px; letter-spacing: 0.5px;")
        top_row.addWidget(status_dot)
        empty_lay.addLayout(top_row)

        # Micro telemetry pills
        pills_row = QHBoxLayout()
        pills_row.setContentsMargins(0, 0, 0, 0)
        pills_row.setSpacing(5)
        for spec in ["SPEECH: DIRECT", "NEURAL: ACTIVE", "PIPELINE: STREAM"]:
            pill = QLabel(spec)
            pill.setStyleSheet("""
                background: rgba(255, 255, 255, 0.04);
                border: 1px solid rgba(255, 255, 255, 0.07);
                border-radius: 4px;
                color: #94A3B8;
                font-size: 8px;
                font-weight: 600;
                letter-spacing: 0.4px;
                padding: 2px 6px;
            """)
            pills_row.addWidget(pill)
        pills_row.addStretch()
        empty_lay.addLayout(pills_row)

        # Quick action chips
        chips_row = QHBoxLayout()
        chips_row.setContentsMargins(0, 0, 0, 0)
        chips_row.setSpacing(5)
        actions = [
            ("Capabilities", "What can you do?"),
            ("System Status", "Show system status"),
            ("Screen Vision", "Analyze current screen"),
        ]
        for btn_label, cmd in actions:
            chip_btn = QPushButton(btn_label)
            chip_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            chip_btn.setStyleSheet("""
                QPushButton {
                    background: rgba(255, 255, 255, 0.06);
                    border: 1px solid rgba(255, 255, 255, 0.10);
                    border-radius: 6px;
                    color: #E2E8F0;
                    font-size: 9px;
                    font-weight: 600;
                    padding: 3px 8px;
                }
                QPushButton:hover {
                    background: rgba(255, 255, 255, 0.12);
                    color: #FFFFFF;
                    border-color: rgba(255, 255, 255, 0.20);
                }
                QPushButton:pressed {
                    background: rgba(255, 255, 255, 0.08);
                }
            """)
            chip_btn.clicked.connect(lambda checked=False, c=cmd: self._on_chip_clicked(c))
            chips_row.addWidget(chip_btn)
        chips_row.addStretch()
        empty_lay.addLayout(chips_row)

        self.items_lay.addWidget(self.empty_card)
        self.items_lay.addStretch()
        self.activities_layout = self.items_lay  # backward-compat alias
        self.scroll.setWidget(self.content)
        lay.addWidget(self.scroll)

        row = QHBoxLayout()
        self.inp = QLineEdit()
        self.inp.setObjectName("CommandInput")
        self.inp.setPlaceholderText("Type command or speak naturally…")
        self.inp.returnPressed.connect(self._send)
        row.addWidget(self.inp)
        self.send_btn = QPushButton("Send")
        self.send_btn.setObjectName("SendBtn")
        self.send_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.send_btn.clicked.connect(self._send)
        row.addWidget(self.send_btn)
        lay.addLayout(row)
        self._seen_ids = set()
        self._recent_signatures = {}
        self.hide()

    def _on_chip_clicked(self, command: str):
        self.inp.setText(command)
        self._send()

    def add_activity(self, item: ActivityItem):
        if hasattr(self, "empty_card") and self.empty_card.isVisible():
            self.empty_card.hide()
        now = time.time()
        if item.id and item.id in self._seen_ids:
            return
        sig = (item.category, item.title, item.description)
        if now - self._recent_signatures.get(sig, 0.0) < 1.2:
            return

        if item.id:
            self._seen_ids.add(item.id)
            if len(self._seen_ids) > 150:
                self._seen_ids.pop()
        self._recent_signatures[sig] = now

        ts = time.strftime("%H:%M:%S", time.localtime(item.timestamp))
        role_map = {
            "tool":        ("#F59E0B", "rgba(245,158,11,0.14)", "TOOL"),
            "observation": ("#34D399", "rgba(52,211,153,0.14)", "OBS"),
            "speech":      ("#A78BFA", "rgba(167,139,250,0.14)", "VOICE"),
            "system":      ("#94A3B8", "rgba(148,163,184,0.14)", "SYS"),
            "permission":  ("#FB7185", "rgba(251,113,133,0.14)", "PERM"),
        }
        rc, rb, rt = role_map.get(item.category, ("#94A3B8", "rgba(148,163,184,0.14)", "INFO"))
        safe = html.escape(item.description or item.title)
        lbl = QLabel(
            f"<span style='color:#475569;font-size:9px'>[{ts}]</span> "
            f"<span style='background:{rb};color:{rc};font-weight:700;"
            f"font-size:9px;padding:1px 4px;border-radius:3px'>{rt}</span> "
            f"<span style='color:#CBD5E1;font-size:10px'>{safe}</span>"
        )
        lbl.setWordWrap(True)
        lbl.setStyleSheet("padding:2px 0;")
        idx = max(0, self.items_lay.count() - 1)
        self.items_lay.insertWidget(idx, lbl)
        QTimer.singleShot(50, lambda: self.scroll.verticalScrollBar().setValue(
            self.scroll.verticalScrollBar().maximum()
        ))

    def _send(self):
        text = self.inp.text().strip()
        if text:
            self.message_submitted.emit(text)
            self.inp.clear()


# ---------------------------------------------------------------------------
# Main Companion Window
# ---------------------------------------------------------------------------
class DesktopCompanionWindow(QWidget):
    """
    Frameless, always-on-top companion.
    Default presence: white SPIDY character only (210×230 px).
    Expands to 520px width when a contextual surface is active.
    """

    def __init__(self, ws_client: CompanionWebSocketClient, parent=None):
        super().__init__(parent)
        self.setWindowTitle("SPIDY Desktop Companion")
        self.ws_client = ws_client
        self.on_shutdown_requested = None
        self._is_explicit_exit: bool = False

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setStyleSheet(SURFACE_STYLESHEET)
        self.setAcceptDrops(True)

        self._drag_pos: Optional[QPoint] = None
        self._user_positioned: bool = False
        self._surface_active = False
        self._drawer_open    = False
        self._mic_state      = MicrophoneState.MIC_READY
        self._agent_state    = AgentState.IDLE
        self._pending_greeting: Optional[str] = None

        # Task & Panel Lifecycle Tracking
        self._surface_pinned: bool = False
        self._active_surface_task_id: Optional[str] = None
        self._task_execution_completed: bool = False
        self._speech_active: bool = False
        self._panel_auto_close_timer: Optional[QTimer] = None

        self._setup_ui()
        self._setup_tray()
        self._connect_signals()
        self._position_on_screen()
        screen = self._get_current_screen()
        if screen:
            try:
                screen.availableGeometryChanged.connect(self._on_screen_geometry_changed)
            except Exception:
                pass
        # Connect local camera vision service in production (OFF by default for privacy)
        try:
            from camera_vision_service import CameraVisionService, get_camera_service
            self.camera_service = get_camera_service()
            self.visual_core.set_camera_service(self.camera_service)
            self._last_vision_sync_time = 0.0
            self.camera_service.add_listener(self._on_vision_sync)
            # CAMERA PRIVACY: Webcam stays completely OFF by default. Never auto-enabled on startup.
        except Exception as e:
            print(f"[spidy:companion] Camera service notice: {e}", flush=True)

        # Hook up time-aware startup voice greeting handler
        self.visual_core.behavior_director.on_speak_cb = self._speak_greeting

        # Register authoritative mascot reaction listener
        try:
            reaction_engine.add_listener(self._on_mascot_reaction)
        except Exception:
            pass

        self._intro_has_played = False

        # Watchdog & transient state timers for centralized state reliability
        self._thinking_watchdog = QTimer(self)
        self._thinking_watchdog.setSingleShot(True)
        self._thinking_watchdog.timeout.connect(self._on_thinking_timeout)

        self._speaking_watchdog = QTimer(self)
        self._speaking_watchdog.setSingleShot(True)
        self._speaking_watchdog.timeout.connect(self._on_speaking_timeout)
        self._speaking_stall_timeout_ms = 8000
        self._speaking_fallback_ceiling_ms = 120000
        self._speech_has_amplitude = True
        self._active_speech_chunk_id: Optional[str] = None
        self._speech_generation: int = 0

        self._transient_recovery_timer = QTimer(self)
        self._transient_recovery_timer.setSingleShot(True)
        self._transient_recovery_timer.timeout.connect(self._on_transient_recovery_timeout)

        # Screen clip / Snipping Tool polite topmost yielding
        self._screen_clip_active: bool = False
        self._base_window_opacity: float = 1.0
        self._screen_clip_timer = QTimer(self)
        self._screen_clip_timer.setInterval(1000)
        self._screen_clip_timer.timeout.connect(self._check_screen_clip_state)

        # ── Backward-compat shims for legacy tests ─────────────────────────
        # These attrs existed in v3 companion and are referenced by test suite
        self._is_compact_mode   = False
        self._is_drawer_expanded = False
        # Stub widgets tests may inspect
        self.tray_icon          = self.tray           # alias


    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------

    def _setup_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)

        # ── 1. Unified Dynamic Island (SPIDY lives INSIDE the island) ───
        self.island_wrap = QWidget()
        self.island_wrap.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        iw_lay = QHBoxLayout(self.island_wrap)
        iw_lay.setContentsMargins(0, 0, 0, 0)
        iw_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.dynamic_island = SpidyDynamicIsland(self.island_wrap)
        self.island_wrap.setFixedSize(self.dynamic_island.size())
        self.visual_core = self.dynamic_island.character
        self.developer_workspace = DeveloperWorkspaceWindow(ws_client=self.ws_client)
        self.dynamic_island.open_workspace_requested.connect(self.open_developer_workspace)
        self.dynamic_island.expansion_toggled.connect(self._on_island_expansion_toggled)
        self.dynamic_island.action_requested.connect(self._handle_island_action)
        self.dynamic_island._anim.valueChanged.connect(self._on_island_anim_step)
        if hasattr(self.dynamic_island, "system_observer") and self.dynamic_island.system_observer:
            self.dynamic_island.system_observer.screen_clip_changed.connect(self._on_screen_clip_detected)
        iw_lay.addWidget(self.dynamic_island)
        root.addWidget(self.island_wrap)

        # ── 2. Contextual surface panel (hidden by default) ───────────
        self.surface_panel = QFrame()
        self.surface_panel.setObjectName("SurfacePanel")
        self.surface_panel.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        sp_lay = QVBoxLayout(self.surface_panel)
        sp_lay.setContentsMargins(0, 0, 0, 0)
        sp_lay.setSpacing(0)
        self.surface_host_layout = sp_lay
        self.surface_panel.hide()
        root.addWidget(self.surface_panel)

        # ── 3. Permission card (hidden by default) ────────────────────
        self.permission_card = PermissionCard(self)
        self.permission_card.decision_made.connect(self._on_permission_decision)
        root.addWidget(self.permission_card)

        # ── 4. Activity drawer (hidden by default) ────────────────────
        self.activity_drawer = ActivityDrawer(self)
        self.activity_drawer.message_submitted.connect(self._on_user_message)
        root.addWidget(self.activity_drawer)

        # Set default window size (360px standard, 290px compact mode)
        self.setMinimumWidth(160)
        self.setMaximumWidth(1920)
        self.resize(360, root.sizeHint().height())

        # ── Backward-compat widget stubs for legacy tests ──────────────────
        # v3 had a capsule bar; v4 replaced it with character-only.
        # Create invisible stub QLabel objects so old tests don't AttributeError.
        self.surface_host      = self.surface_panel            # alias
        self.state_badge       = QLabel("")                    # invisible stub
        self.state_badge.hide()
        self.mic_badge         = QLabel("● MIC READY")        # invisible stub
        self.mic_badge.hide()
        self.subtitle_label    = QLabel("Online & Listening")  # invisible stub
        self.subtitle_label.hide()
        self.capsule           = QFrame()                      # invisible stub
        self.capsule.setObjectName("CapsuleFrame")
        self.capsule.hide()
        self.drawer_toggle_btn = QPushButton("▼")              # invisible stub
        self.drawer_toggle_btn.hide()
        root.addWidget(self.state_badge)
        root.addWidget(self.capsule)


    # ------------------------------------------------------------------
    # System Tray
    # ------------------------------------------------------------------

    def _setup_tray(self):
        self.tray = QSystemTrayIcon(self)
        self._set_tray_color(QColor(79, 195, 247))
        self.tray.setToolTip("SPIDY Autonomous Desktop Intelligence")

        menu = QMenu()

        show_a = QAction("Open Workspace", self)
        show_a.triggered.connect(self.open_developer_workspace)
        menu.addAction(show_a)

        hide_a = QAction("Hide", self)
        hide_a.triggered.connect(self.hide)
        menu.addAction(hide_a)

        drawer_a = QAction("Toggle Activity Log", self)
        drawer_a.triggered.connect(self._toggle_drawer)
        menu.addAction(drawer_a)

        menu.addSeparator()

        vision_a = QAction("Inspect Screen", self)
        vision_a.triggered.connect(
            lambda: self.ws_client.send_user_message("What is on my screen?")
        )
        menu.addAction(vision_a)

        sys_a = QAction("System Status", self)
        sys_a.triggered.connect(
            lambda: self.ws_client.send_user_message("Show system status")
        )
        menu.addAction(sys_a)

        menu.addSeparator()

        quit_a = QAction("Quit SPIDY", self)
        quit_a.triggered.connect(self._on_explicit_quit)
        menu.addAction(quit_a)

        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_tray_activated)
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray.show()

    def _set_tray_color(self, color: QColor):
        pix = QPixmap(32, 32)
        pix.fill(Qt.GlobalColor.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(color)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(4, 4, 24, 24)
        p.end()
        self.tray.setIcon(QIcon(pix))

    def _on_explicit_quit(self):
        """Explicit user action to terminate SPIDY desktop companion."""
        self._is_explicit_exit = True
        self.close()
        app_inst = QApplication.instance()
        if app_inst:
            app_inst.quit()

    def closeEvent(self, event):
        """Cleanly handle companion window close event.
        
        If closing without an explicit exit (e.g. user dismissed window or Alt+F4),
        respect tray-resident architecture by hiding to tray instead of killing the app.
        When exiting explicitly, cleanly shut down companion and signal backend termination.
        """
        # If not an explicit exit and tray is available, hide to tray rather than exiting
        if not getattr(self, "_is_explicit_exit", False) and hasattr(self, "tray") and self.tray and self.tray.isVisible():
            event.ignore()
            self.hide()
            return

        # Immediately hide window to release backing store and prevent painting on dead handle
        self.hide()

        if hasattr(self, "camera_service") and self.camera_service:
            try:
                self.camera_service.disable()
            except Exception:
                pass
        if hasattr(self, "_width_anim") and self._width_anim:
            try:
                self._width_anim.stop()
            except Exception:
                pass
        if hasattr(self, "dynamic_island") and self.dynamic_island:
            try:
                if hasattr(self.dynamic_island, "_anim") and self.dynamic_island._anim:
                    self.dynamic_island._anim.stop()
                self.dynamic_island.pause_ambient_animations()
            except Exception:
                pass
        if hasattr(self, "visual_core") and hasattr(self.visual_core, "shutdown"):
            try:
                self.visual_core.shutdown()
            except Exception:
                pass
        try:
            if callable(self.on_shutdown_requested):
                self.on_shutdown_requested()
        except Exception as e:
            print(f"[spidy:companion] Notice during shutdown callback: {e}", flush=True)
        if hasattr(self, "developer_workspace") and self.developer_workspace:
            try:
                self.developer_workspace.close()
            except Exception:
                pass
        if hasattr(self, "ws_client") and self.ws_client:
            try:
                self.ws_client.disconnect_from_server()
            except Exception:
                pass
        if hasattr(self, "tray") and self.tray:
            try:
                self.tray.hide()
            except Exception:
                pass
        event.accept()

    # ------------------------------------------------------------------
    # Signals
    # ------------------------------------------------------------------

    def _connect_signals(self):
        self.ws_client.agent_state_changed.connect(self.set_agent_state)
        self.ws_client.microphone_state_changed.connect(self.set_microphone_state)
        self.ws_client.surface_event_received.connect(self._handle_surface_event)
        self.ws_client.activity_added.connect(self.activity_drawer.add_activity)
        self.ws_client.permission_requested.connect(self._handle_permission_request)
        self.ws_client.connection_status_changed.connect(self._handle_connection_status)
        self.ws_client.emotion_received.connect(self._on_emotion_received)
        self.ws_client.operating_mode_changed.connect(self._on_operating_mode_changed)
        if hasattr(self.ws_client, "speech_started"):
            self.ws_client.speech_started.connect(self._on_speech_started)
        if hasattr(self.ws_client, "speech_ended"):
            self.ws_client.speech_ended.connect(self._on_speech_ended)
        if hasattr(self.ws_client, "speech_lifecycle"):
            self.ws_client.speech_lifecycle.connect(self._on_speech_lifecycle)
        if hasattr(self.ws_client, "audio_amplitude_received"):
            self.ws_client.audio_amplitude_received.connect(self._on_audio_progress)
        if hasattr(self.ws_client, "task_progress_received"):
            self.ws_client.task_progress_received.connect(self._handle_task_progress)
        if hasattr(self.ws_client, "app_quit_requested"):
            self.ws_client.app_quit_requested.connect(self._on_explicit_quit)
        if hasattr(self.ws_client, "startup_intro_requested"):
            self.ws_client.startup_intro_requested.connect(self._on_server_startup_intro)
        if hasattr(self, "developer_workspace") and self.developer_workspace:
            if hasattr(self.developer_workspace, "cancel_task_requested"):
                self.developer_workspace.cancel_task_requested.connect(self._on_cancel_task_requested)
        if hasattr(self, "dynamic_island"):
            self.ws_client.audio_amplitude_received.connect(self.dynamic_island.feed_audio_energy)
            self.dynamic_island.file_dropped.connect(self._on_files_dropped)
            self.dynamic_island.permission_decided.connect(self._on_permission_decision)
            if hasattr(self.dynamic_island, "unified_shell"):
                shell = self.dynamic_island.unified_shell
                shell.command_submitted.connect(self._on_user_message)
                shell.permission_decided.connect(self._on_permission_decision)
                shell.theme_changed.connect(self.dynamic_island.set_soft_cosmic_theme)
                shell.operating_mode_changed.connect(self.ws_client.send_operating_mode)
                shell.startup_greeting_toggled.connect(
                    lambda en: self.ws_client.send_json({"type": "set_startup_greeting", "enabled": bool(en)})
                    if hasattr(self.ws_client, "send_json") else None
                )
        if hasattr(self.ws_client, "response_received"):
            self.ws_client.response_received.connect(self._on_response_received_for_shell)
        if hasattr(self, "developer_workspace") and self.developer_workspace:
            self.developer_workspace.send_command.connect(self._on_user_message)
            self.developer_workspace.permission_decided.connect(self._on_permission_decision)
            self.developer_workspace.inspect_screen_requested.connect(
                lambda: self._on_user_message("What is on my screen right now?")
            )

    def _on_emotion_received(self, emotion_name: str, hold_seconds: float = 2.2):
        if hasattr(self, "visual_core") and hasattr(self.visual_core, "trigger_emotion"):
            self.visual_core.trigger_emotion(emotion_name, hold_seconds=hold_seconds)

    def _on_mascot_reaction(self, event_or_emotion, pose_name: str):
        if hasattr(self, "visual_core") and hasattr(self.visual_core, "trigger_emotion"):
            self.visual_core.trigger_emotion(event_or_emotion, hold_seconds=2.0)

    def _on_operating_mode_changed(self, mode_str: str):
        if mode_manager:
            mode_manager.set_mode(mode_str)
        # Update combo in active UnifiedIntelligenceSurfaceView if present
        for i in range(self.surface_host_layout.count()):
            w = self.surface_host_layout.itemAt(i).widget()
            if hasattr(w, "mode_combo"):
                idx = w.mode_combo.findData(mode_str)
                if idx >= 0 and w.mode_combo.currentIndex() != idx:
                    w.mode_combo.blockSignals(True)
                    w.mode_combo.setCurrentIndex(idx)
                    w.mode_combo.blockSignals(False)


    # ------------------------------------------------------------------
    # Positioning — top-center of primary monitor with safe top margin
    # ------------------------------------------------------------------
    DEFAULT_TOP_OFFSET = 28

    def sizeHint(self) -> QSize:
        target_w = SURFACE_W if getattr(self, "_surface_active", False) else (290 if getattr(self, "_is_compact_mode", False) else COMPACT_W)
        content_h = self.layout().sizeHint().height() if self.layout() else COMPACT_H
        return QSize(target_w, content_h)

    def _get_current_screen(self):
        """Retrieve the authoritative display screen with multi-monitor fallback."""
        screen = self.screen()
        if not screen:
            screen = QApplication.screenAt(self.geometry().center())
        if not screen:
            screen = QApplication.primaryScreen()
        return screen

    def _on_screen_geometry_changed(self, geom):
        """Recenter companion if screen resolution changes and companion is not user-positioned."""
        if not getattr(self, "_user_positioned", False):
            self._recenter(self.width())

    @Property(int)
    def window_width(self) -> int:
        return self.width()

    @window_width.setter
    def window_width(self, w: int):
        target_val = int(w)
        self.setMinimumWidth(target_val)
        self.setMaximumWidth(target_val)
        screen = self._get_current_screen()
        geom = screen.availableGeometry() if screen else None
        if getattr(self, "_user_positioned", False):
            if not hasattr(self, "_user_center_x") or self._user_center_x is None:
                self._user_center_x = self.x() + (self.width() / 2.0)
            target_x = int(self._user_center_x - (target_val / 2.0))
            if geom:
                target_x = max(geom.left() + 8, min(target_x, geom.right() - target_val - 8))
            self.setGeometry(target_x, self.y(), target_val, self.height())
        else:
            if geom:
                target_x = geom.left() + (geom.width() - target_val) // 2
                target_x = max(geom.left() + 8, min(target_x, geom.right() - target_val - 8))
            else:
                target_x = self.x()
            self.setGeometry(target_x, self.y(), target_val, self.height())

    def _animate_window_width(self, target_w: int, duration_ms: int = 240, finished_cb=None):
        """Smoothly interpolates companion window width symmetrically around top anchor without min>max violations."""
        start_w = self.width()
        if duration_ms <= 0 or not self.isVisible() or "unittest" in sys.modules:
            self.setMinimumWidth(target_w)
            self.setMaximumWidth(target_w)
            self.resize(target_w, self.height())
            self._recenter(target_w)
            if finished_cb and callable(finished_cb):
                finished_cb()
            return

        min_envelope = min(start_w, target_w)
        max_envelope = max(start_w, target_w)
        # Pre-open width envelope so no frame experiences minWidth > maxWidth
        self.setMinimumWidth(min_envelope)
        self.setMaximumWidth(max_envelope)

        self._pending_anim_cb = finished_cb
        self._target_anim_w = target_w

        if not hasattr(self, "_width_anim"):
            self._width_anim = QPropertyAnimation(self, b"window_width")
            self._width_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            self._width_anim.finished.connect(self._on_width_animation_finished)

        self._width_anim.stop()
        self._width_anim.setDuration(duration_ms)
        self._width_anim.setStartValue(start_w)
        self._width_anim.setEndValue(target_w)
        self._width_anim.start()

    def _on_width_animation_finished(self):
        target_w = getattr(self, "_target_anim_w", self.width())
        self.setMinimumWidth(0)
        self.setMaximumWidth(16777215)
        self.resize(target_w, self.height())
        self._recenter(target_w)
        cb = getattr(self, "_pending_anim_cb", None)
        self._pending_anim_cb = None
        if cb and callable(cb):
            cb()

    def _position_on_screen(self):
        screen = self._get_current_screen()
        if screen:
            geom = screen.availableGeometry()
            x = geom.left() + (geom.width() - self.width()) // 2
            x = max(geom.left() + 8, min(x, geom.right() - self.width() - 8))
            y = max(geom.top() + 4, geom.top() + self.DEFAULT_TOP_OFFSET)
            self.move(x, y)

    def _recenter(self, w: int):
        screen = self._get_current_screen()
        geom = screen.availableGeometry() if screen else None

        if getattr(self, "_user_positioned", False):
            if not hasattr(self, "_user_center_x") or self._user_center_x is None:
                self._user_center_x = self.x() + self.width() // 2
            new_x = self._user_center_x - w // 2
            if geom:
                new_x = max(geom.left() + 8, min(new_x, geom.right() - w - 8))
            self.move(new_x, self.y())
            return

        if geom:
            x = geom.left() + (geom.width() - w) // 2
            x = max(geom.left() + 8, min(x, geom.right() - w - 8))
            y = max(geom.top() + 4, geom.top() + self.DEFAULT_TOP_OFFSET)
            self.move(x, y)

    # ------------------------------------------------------------------
    # State Updates
    # ------------------------------------------------------------------

    def set_agent_state(self, state: AgentState, message: str = "", detail: str = ""):
        # Listening safeguard: listening indicator must not appear when mic is offline or in error
        if state == AgentState.LISTENING and self._mic_state in (MicrophoneState.MIC_ERROR, MicrophoneState.MIC_OFF):
            state = AgentState.ERROR
            message = message or "Microphone Unavailable"
            detail = detail or "Cannot listen because audio input device is unavailable or in error."

        # Stale completion guard: a delayed completion must not overwrite a new voice request that already started
        if state == AgentState.SUCCESS and self._agent_state == AgentState.LISTENING:
            return

        self._agent_state = state

        # Watchdog: Thinking cannot get stuck forever if backend fails or drops
        if hasattr(self, "_thinking_watchdog"):
            if state == AgentState.THINKING:
                self._thinking_watchdog.start(30000)
            else:
                self._thinking_watchdog.stop()

        # Watchdog: Playback-stall watchdog for SPEAKING state
        # - Amplitude-streamed providers refresh on every AUDIO_PLAYBACK_PROGRESS heartbeat (8s stall window)
        # - Non-amplitude providers (winsound/MCI fallback) use a generous 120s safety ceiling
        if hasattr(self, "_speaking_watchdog"):
            if state == AgentState.SPEAKING:
                timeout_ms = (
                    self._speaking_stall_timeout_ms
                    if getattr(self, "_speech_has_amplitude", True)
                    else self._speaking_fallback_ceiling_ms
                )
                self._speaking_watchdog.start(timeout_ms)
            else:
                self._speaking_watchdog.stop()

        # Transient state auto-recovery: SUCCESS (2.2s), CANCELLED (2.0s), and recoverable ERROR/WARNING (4.0s)
        if hasattr(self, "_transient_recovery_timer"):
            if state == AgentState.SUCCESS:
                self._transient_recovery_timer.start(2200)
            elif state == AgentState.CANCELLED:
                self._transient_recovery_timer.start(2000)
            elif state in (AgentState.ERROR, AgentState.WARNING):
                self._transient_recovery_timer.start(4000)
            else:
                self._transient_recovery_timer.stop()

        # Defer passive state overwrite on visual_core if cinematic intro is actively animating
        intro_active = hasattr(self, "dynamic_island") and getattr(self.dynamic_island, "_intro_active", False)
        if not intro_active:
            self.visual_core.set_state(state)
        if hasattr(self, "dynamic_island"):
            self.dynamic_island.set_state(state, message, detail)
            if hasattr(self.dynamic_island, "unified_shell"):
                self.dynamic_island.unified_shell.update_status(state, message, detail)

        # Keep compat stubs and workspace state pill in sync
        state_val = state.value if hasattr(state, "value") else str(state)
        self.state_badge.setText(state_val)
        if hasattr(self, "developer_workspace") and self.developer_workspace:
            self.developer_workspace.set_agent_status(state_val.replace("_", " ").title())
        if message:
            self.subtitle_label.setText(message[:80])

        # Update tray icon color per centralized visual state config
        cfg = get_visual_state_config(state)
        self._set_tray_color(cfg.color)

        # Update mic state if drawer open
        if state == AgentState.LISTENING:
            self.set_microphone_state(MicrophoneState.MIC_LISTENING)
        elif state == AgentState.SPEAKING:
            self.set_microphone_state(MicrophoneState.MIC_SUPPRESSED)
        elif state in (AgentState.THINKING, AgentState.WORKING):
            self.set_microphone_state(MicrophoneState.MIC_PROCESSING)
        elif state == AgentState.IDLE:
            self.set_microphone_state(MicrophoneState.MIC_READY)
        if hasattr(self, "visual_core") and hasattr(self.visual_core, "set_user_speaking_active"):
            self.visual_core.set_user_speaking_active(False)
        elif state == AgentState.ERROR:
            # Software/task execution errors must not falsely mark hardware microphone as faulted
            if self._mic_state in (MicrophoneState.MIC_PROCESSING, MicrophoneState.MIC_SUPPRESSED):
                self.set_microphone_state(MicrophoneState.MIC_READY)

        # Update tray tooltip
        state_label = state.value if hasattr(state, "value") else str(state)
        tip = f"SPIDY — {state_label}"
        if message:
            tip += f"\n{message[:80]}"
        self.tray.setToolTip(tip)

    def _on_thinking_timeout(self):
        if self._agent_state == AgentState.THINKING:
            self.set_agent_state(AgentState.ERROR, "Request Timed Out", "Backend operation took longer than 45s to respond.")

    def _on_speaking_timeout(self):
        if self._agent_state == AgentState.SPEAKING:
            print("[spidy:companion] Speaking stall watchdog timeout: safely resetting stuck SPEAKING state to IDLE", flush=True)
            self._speech_active = False
            self._active_speech_chunk_id = None
            self.set_agent_state(AgentState.IDLE, "Ready", "")

    def _on_transient_recovery_timeout(self):
        if self._agent_state in (AgentState.SUCCESS, AgentState.CANCELLED, AgentState.ERROR, AgentState.WARNING):
            self.set_agent_state(AgentState.IDLE, "Ready", "")

    def _on_screen_clip_detected(self, is_active: bool):
        self._check_screen_clip_state(is_active)

    def _check_screen_clip_state(self, is_active: Optional[bool] = None):
        """
        Manages window opacity during screen clipping operations.
        By default, SPIDY remains completely visible and stable so users can take
        screenshots of SPIDY or desktop context without the companion disappearing.
        Only if 'hide_on_screen_clip' is explicitly enabled in config AND SPIDY is not
        pinned or in active interaction will it yield opacity.
        """
        if is_active is None:
            is_active = is_screen_clipping_active()
        self._screen_clip_active = is_active

        cfg_mgr = getattr(self.dynamic_island, "_config_mgr", None) or getattr(self, "_config_mgr", None)
        hide_on_clip = cfg_mgr.get("hide_on_screen_clip", False) if cfg_mgr else False
        base_op = getattr(self, "_base_window_opacity", 1.0)

        if not hide_on_clip:
            # Default safe behavior: do not alter opacity on screenshot
            if self.windowOpacity() != base_op:
                self.setWindowOpacity(base_op)
            return

        if is_active:
            is_pinned = getattr(self, "_surface_pinned", False) or (
                hasattr(self, "dynamic_island") and getattr(self.dynamic_island, "_is_pinned", False)
            )
            is_active_agent = getattr(self, "_agent_state", AgentState.IDLE) in (
                AgentState.LISTENING,
                AgentState.THINKING,
                AgentState.SPEAKING,
                AgentState.WORKING,
                AgentState.WAITING_FOR_PERMISSION,
            )
            if not is_pinned and not is_active_agent:
                self.setWindowOpacity(0.0)
        else:
            self.setWindowOpacity(base_op)

    def _on_vision_sync(self, event):
        """Throttle vision state broadcast to backend server (max 2 Hz or state transitions)."""
        now = time.time()
        is_state_event = hasattr(event, "state")
        if not is_state_event and (now - getattr(self, "_last_vision_sync_time", 0.0) < 0.5):
            return
        self._last_vision_sync_time = now
        if hasattr(self, "dynamic_island"):
            cam_active = (getattr(self, "camera_service", None) is not None and
                          self.camera_service.is_active())
            self.dynamic_island.set_camera_active(cam_active)
        if hasattr(self, "ws_client") and self.ws_client.is_connected:
            cap_status = self.camera_service.get_capability_status()
            payload = {
                "camera_state": cap_status.get("state", "ACTIVE"),
                "user_present": cap_status.get("user_present", False),
                "presence_state": cap_status.get("presence_state", "NO_USER"),
                "face_x": cap_status.get("face_x", 0.0),
                "face_y": cap_status.get("face_y", 0.0),
                "face_area": cap_status.get("face_area", 0.0),
            }
            self.ws_client.send_camera_state(payload)

    def set_microphone_state(self, state: MicrophoneState, message: str = ""):
        self._mic_state = state
        self.mic_badge.setText(f"● {state.value}")
        if hasattr(self, "dynamic_island"):
            mic_active = state in (MicrophoneState.MIC_LISTENING, MicrophoneState.MIC_SPEECH_DETECTED)
            self.dynamic_island.set_mic_active(mic_active)
        if hasattr(self, "visual_core") and hasattr(self.visual_core, "set_user_speaking_active"):
            self.visual_core.set_user_speaking_active(state == MicrophoneState.MIC_SPEECH_DETECTED)
        if state in (MicrophoneState.MIC_ERROR, MicrophoneState.MIC_OFF):
            if self._agent_state == AgentState.LISTENING:
                self.set_agent_state(AgentState.ERROR, "Microphone Unavailable", "Audio input device is not accessible.")
            return

        # Server-authoritative visual mascot animation (deferred during cinematic intro)
        intro_active = hasattr(self, "dynamic_island") and getattr(self.dynamic_island, "_intro_active", False)
        if not intro_active:
            if state == MicrophoneState.MIC_SPEECH_DETECTED:
                if self._agent_state not in (AgentState.WORKING, AgentState.SPEAKING, AgentState.WAITING_FOR_PERMISSION):
                    self.visual_core.set_state(AgentState.LISTENING)
            elif state == MicrophoneState.MIC_PROCESSING:
                if self._agent_state not in (AgentState.WORKING, AgentState.SPEAKING, AgentState.WAITING_FOR_PERMISSION):
                    self.visual_core.set_state(AgentState.THINKING)
            elif state == MicrophoneState.MIC_LISTENING:
                if self._agent_state not in (AgentState.WORKING, AgentState.SPEAKING, AgentState.WAITING_FOR_PERMISSION):
                    self.visual_core.set_state(AgentState.LISTENING)

    # ------------------------------------------------------------------
    # Surface Handling
    # ------------------------------------------------------------------

    def _on_response_received_for_shell(self, data: dict):
        txt = data.get("text") or data.get("spoken_text") or ""
        if txt:
            if hasattr(self, "dynamic_island") and hasattr(self.dynamic_island, "unified_shell"):
                self.dynamic_island.unified_shell.add_chat_message("assistant", txt)
            if hasattr(self, "developer_workspace") and self.developer_workspace:
                self.developer_workspace.append_chat_message("assistant", txt)

    def _handle_surface_event(self, action: SurfaceAction, surface: SurfaceModel):
        # Permission requests are handled authoritatively by _handle_permission_request;
        # ignore duplicate permission surface_events so they never open competing panels.
        if getattr(surface, "surface_type", None) == SurfaceType.PERMISSION:
            if action == SurfaceAction.CLOSE and hasattr(self, "dynamic_island") and self.dynamic_island:
                if hasattr(self.dynamic_island, "clear_permission_state"):
                    self.dynamic_island.clear_permission_state()
            return
        # Unified Soft Cosmic Experience: route surfaces into the 8-section shell instead of Intelligence Hub popup
        if action in (SurfaceAction.OPEN, SurfaceAction.EXPAND, SurfaceAction.FOCUS):
            self.surface_panel.hide()
            self._surface_active = False
            if hasattr(self, "developer_workspace") and self.developer_workspace:
                data = getattr(surface, "data", {}) or {}
                if "ocr_text" in data or "window_title" in data or str(getattr(surface.surface_type, "value", "")).lower() == "vision":
                    self.developer_workspace.set_screen_context(
                        str(data.get("window_title") or surface.title or "Screen Context"),
                        str(data.get("ocr_text") or data.get("summary") or ""),
                    )
                self.open_developer_workspace()
                return
            # Clear existing surface widgets
            for i in reversed(range(self.surface_host_layout.count())):
                w = self.surface_host_layout.itemAt(i).widget()
                if w:
                    w.setParent(None)

            view = dynamic_surface_manager.create_surface_view(
                surface, parent=self.surface_panel
            )
            view.close_requested.connect(self._on_surface_close)
            view.back_requested.connect(self._on_surface_back)
            if hasattr(view, "decision_made"):
                view.decision_made.connect(self._on_permission_decision)
            if hasattr(view, "file_action_requested"):
                view.file_action_requested.connect(self._on_file_action)
            if hasattr(view, "action_requested"):
                def _handle_surface_action(txt: str):
                    if txt.startswith("__SET_MODE__:"):
                        target_m = txt.split(":", 1)[1]
                        self.ws_client.send_operating_mode(target_m)
                        if mode_manager:
                            mode_manager.set_mode(target_m)
                    else:
                        self.ws_client.send_user_message(txt)
                view.action_requested.connect(_handle_surface_action)


            if surface.surface_type == SurfaceType.PERMISSION:
                self.permission_card.hide()

            if hasattr(view, "pin_toggled"):
                view.pin_toggled.connect(self._on_surface_pin_toggled)

            self._surface_pinned = getattr(view, "is_pinned", False)
            self._speech_active = False
            self._task_execution_completed = False
            self._active_surface_task_id = surface.data.get("task_id") if isinstance(surface.data, dict) else f"task_{time.time()}"
            if self._panel_auto_close_timer and self._panel_auto_close_timer.isActive():
                self._panel_auto_close_timer.stop()

            self.surface_host_layout.addWidget(view)
            self.surface_panel.show()
            self._surface_active = True
            self._active_surface_model = surface

            # Synchronize top-level window bounds via authoritative geometry owner
            self.showNormal()
            self.raise_()
            self._sync_window_geometry(target_w=SURFACE_W, animate_width=True, duration_ms=240)

        elif action == SurfaceAction.CLOSE:
            self._on_surface_close(surface.surface_id)

        elif action == SurfaceAction.BACK:
            self._on_surface_back()


    # ------------------------------------------------------------------
    # Surface & Task Lifecycle Auto-Closing
    # ------------------------------------------------------------------

    def _on_audio_progress(self, amplitude: float):
        """Refresh speaking stall watchdog whenever live audio progress heartbeats arrive."""
        if getattr(self, "_agent_state", None) == AgentState.SPEAKING and hasattr(self, "_speaking_watchdog"):
            self._speech_has_amplitude = True
            self._speaking_watchdog.start(self._speaking_stall_timeout_ms)

    def _on_speech_lifecycle(self, kind: str, meta: dict):
        """Chunk-aware, idempotent speech lifecycle handler for STARTED/PROGRESS/ENDED/INTERRUPTED/FAILED."""
        meta = meta or {}
        chunk_id = meta.get("chunk_id")
        if kind == "started":
            self._speech_generation += 1
            self._active_speech_chunk_id = chunk_id
            self._speech_has_amplitude = bool(meta.get("has_amplitude", True))
            self._speech_active = True
            if getattr(self, "_agent_state", None) != AgentState.SPEAKING:
                text = str(meta.get("text", ""))
                self.set_agent_state(AgentState.SPEAKING, "SPIDY is speaking...", text[:80] if text else "")
            elif hasattr(self, "_speaking_watchdog"):
                timeout_ms = (
                    self._speaking_stall_timeout_ms
                    if self._speech_has_amplitude
                    else self._speaking_fallback_ceiling_ms
                )
                self._speaking_watchdog.start(timeout_ms)
        elif kind == "progress":
            if chunk_id and self._active_speech_chunk_id and chunk_id != self._active_speech_chunk_id:
                return  # Ignore stale progress from an older chunk
            if getattr(self, "_agent_state", None) == AgentState.SPEAKING and hasattr(self, "_speaking_watchdog"):
                self._speech_has_amplitude = True
                self._speaking_watchdog.start(self._speaking_stall_timeout_ms)
        elif kind in ("ended", "interrupted", "failed"):
            if chunk_id and self._active_speech_chunk_id and chunk_id != self._active_speech_chunk_id:
                return  # Ignore stale end/failure from an older playback session
            self._active_speech_chunk_id = None
            self._on_speech_ended()
        if (
            hasattr(self, "developer_workspace")
            and self.developer_workspace
            and hasattr(self.developer_workspace, "handle_speech_lifecycle_event")
        ):
            self.developer_workspace.handle_speech_lifecycle_event(kind, meta)

    def _on_speech_started(self, text: str, has_audio: bool):
        self._speech_active = True
        if self._panel_auto_close_timer and self._panel_auto_close_timer.isActive():
            self._panel_auto_close_timer.stop()
        if getattr(self, "_agent_state", None) != AgentState.SPEAKING:
            self.set_agent_state(AgentState.SPEAKING, "SPIDY is speaking...", text[:80] if text else "")
        if hasattr(self, "visual_core") and hasattr(self.visual_core, "trigger_conversational_cue"):
            cue = self.visual_core.infer_conversational_cue(text)
            self.visual_core.trigger_conversational_cue(cue, text)
        if text:
            if hasattr(self, "dynamic_island") and hasattr(self.dynamic_island, "context_engine") and self.dynamic_island.context_engine:
                self.dynamic_island.context_engine.handle_transcript(text, is_final=False)

    def _on_speech_ended(self):
        if not getattr(self, "_speech_active", False) and getattr(self, "_agent_state", None) != AgentState.SPEAKING:
            return  # Idempotent no-op if already ended
        self._speech_active = False
        self._active_speech_chunk_id = None
        if hasattr(self, "_speaking_watchdog") and self._speaking_watchdog.isActive():
            self._speaking_watchdog.stop()
        if getattr(self, "_agent_state", None) == AgentState.SPEAKING:
            self.set_agent_state(AgentState.IDLE, "Ready", "")
            if hasattr(self, "visual_core") and hasattr(self.visual_core, "trigger_conversational_cue"):
                self.visual_core.trigger_conversational_cue("settle")
        if self._surface_active and not self._surface_pinned:
            # Never auto-close if waiting for user permission or if active surface is a permission request
            if hasattr(self, "_agent_state") and self._agent_state == AgentState.WAITING_FOR_PERMISSION:
                return
            surf = getattr(self, "_active_surface_model", None)
            surf_type = getattr(surf, "surface_type", None)
            surf_title = str(getattr(surf, "title", "")).lower()
            if surf_type in (SurfaceType.PERMISSION, SurfaceType.BRIEFING) or "briefing" in surf_title or "agenda" in surf_title:
                return
            active_surf = getattr(dynamic_surface_manager, "active_surface", None) or getattr(dynamic_surface_manager, "get_active_surface", lambda: None)()
            active_type = getattr(active_surf, "surface_type", None)
            active_title = str(getattr(active_surf, "title", "")).lower()
            if active_type in (SurfaceType.PERMISSION, SurfaceType.BRIEFING) or "briefing" in active_title or "agenda" in active_title:
                return
            self._schedule_surface_auto_close(delay_ms=800)

    def _on_surface_pin_toggled(self, pinned: bool):
        self._surface_pinned = pinned
        if pinned:
            if self._panel_auto_close_timer and self._panel_auto_close_timer.isActive():
                self._panel_auto_close_timer.stop()
        else:
            if not self._speech_active:
                self._schedule_surface_auto_close(delay_ms=1000)

    def _schedule_surface_auto_close(self, delay_ms: int = 800):
        if not self._surface_active or self._surface_pinned:
            return
        if hasattr(self, "_agent_state") and self._agent_state == AgentState.WAITING_FOR_PERMISSION:
            return
        surf = getattr(self, "_active_surface_model", None)
        surf_type = getattr(surf, "surface_type", None)
        surf_title = str(getattr(surf, "title", "")).lower()
        if surf_type in (SurfaceType.PERMISSION, SurfaceType.BRIEFING) or "briefing" in surf_title or "agenda" in surf_title:
            return
        active_surf = getattr(dynamic_surface_manager, "active_surface", None) or getattr(dynamic_surface_manager, "get_active_surface", lambda: None)()
        active_type = getattr(active_surf, "surface_type", None)
        active_title = str(getattr(active_surf, "title", "")).lower()
        if active_type in (SurfaceType.PERMISSION, SurfaceType.BRIEFING) or "briefing" in active_title or "agenda" in active_title:
            return
        if self._panel_auto_close_timer is None:
            self._panel_auto_close_timer = QTimer(self)
            self._panel_auto_close_timer.setSingleShot(True)
            self._panel_auto_close_timer.timeout.connect(self._auto_close_surface_timeout)
        self._panel_auto_close_timer.stop()
        self._panel_auto_close_timer.start(delay_ms)

    def _auto_close_surface_timeout(self):
        if self._surface_active and not self._surface_pinned and not self._speech_active:
            self._on_surface_close()

    def _on_surface_close(self, surface_id=None):
        if self._panel_auto_close_timer and self._panel_auto_close_timer.isActive():
            self._panel_auto_close_timer.stop()
        self._surface_pinned = False
        self._active_surface_task_id = None
        self._active_surface_model = None
        dynamic_surface_manager.close_active()
        for i in reversed(range(self.surface_host_layout.count())):
            w = self.surface_host_layout.itemAt(i).widget()
            if w:
                w.setParent(None)
        self.surface_panel.hide()
        self._surface_active = False

        target_w = 290 if self._is_compact_mode else 360
        self._sync_window_geometry(target_w=target_w, animate_width=True, duration_ms=220)


    def _on_surface_back(self):
        prev = dynamic_surface_manager.go_back()
        if prev:
            self._handle_surface_event(SurfaceAction.OPEN, prev)
        else:
            self._on_surface_close()

    # ------------------------------------------------------------------
    # Permission
    # ------------------------------------------------------------------

    def _handle_permission_request(self, req: PermissionRequest):
        # Authoritative Single-Source Permission View:
        # - When Developer Workspace dashboard is open, show the request inside the dashboard ONLY
        #   and keep the Dynamic Island in compact WAITING_FOR_PERMISSION state (no duplicate expanded panel).
        # - When Developer Workspace is closed, show the request inside Dynamic Island's permission_panel ONLY.
        self.permission_card.hide()
        self.surface_panel.hide()
        self._surface_active = False

        dashboard_open = bool(
            hasattr(self, "developer_workspace")
            and self.developer_workspace
            and self.developer_workspace.isVisible()
        )
        if dashboard_open:
            self.developer_workspace.show_permission_request(req)
            if hasattr(self, "dynamic_island") and self.dynamic_island:
                self.dynamic_island._active_permission_req = None
                if hasattr(self.dynamic_island, "permission_panel"):
                    self.dynamic_island.permission_panel.hide()
                self.dynamic_island.set_state(
                    AgentState.WAITING_FOR_PERMISSION,
                    message=req.description or f"Approval needed: {req.action}",
                )
        elif hasattr(self, "dynamic_island") and self.dynamic_island:
            self.dynamic_island.set_permission_challenge(req)
        else:
            self.permission_card.set_request(req)
            self.permission_card.show()
            self.setMinimumWidth(min(160, SURFACE_W))
            self.setMaximumWidth(max(1920, SURFACE_W))
            self.resize(SURFACE_W, self.height())
            self._recenter(SURFACE_W)

        self._sync_window_to_island()
        if not dashboard_open:
            self.show()
            self.raise_()

    def _on_permission_decision(self, req_id: str, decision: str):
        if not hasattr(self, "_sent_permission_decisions"):
            self._sent_permission_decisions = set()
        if req_id in self._sent_permission_decisions:
            return
        self._sent_permission_decisions.add(req_id)
        if len(self._sent_permission_decisions) > 100:
            self._sent_permission_decisions.clear()

        self.permission_card.hide()
        if hasattr(self, "developer_workspace") and self.developer_workspace and hasattr(self.developer_workspace, "clear_permission_card"):
            self.developer_workspace.clear_permission_card(req_id)

        has_more = False
        if hasattr(self, "dynamic_island"):
            active_req = getattr(self.dynamic_island, "_active_permission_req", None)
            if active_req is not None and active_req.id == req_id:
                self.dynamic_island._active_permission_req = None
            has_more = self.dynamic_island._active_permission_req is not None
            if not has_more:
                self.dynamic_island.perm_row.hide()
                if hasattr(self.dynamic_island, "permission_panel"):
                    self.dynamic_island.permission_panel.hide()
                if hasattr(self.dynamic_island, "unified_shell"):
                    self.dynamic_island.unified_shell.clear_permission_request()
                    self.dynamic_island.unified_shell.show()
                self.dynamic_island._island_state = IslandState.COMPANION
                self.dynamic_island.collapse(force=True)
        self.ws_client.send_permission_decision(req_id, decision)
        if not has_more:
            self.set_agent_state(AgentState.WORKING, f"Permission {decision}: Resuming…")
            if not self._surface_active:
                self._sync_window_geometry(animate_width=False)

    # ------------------------------------------------------------------
    # Connection
    # ------------------------------------------------------------------

    def _on_cancel_task_requested(self, task_id: str):
        if hasattr(self.ws_client, "send_cancel_task"):
            self.ws_client.send_cancel_task(task_id)
        elif hasattr(self.ws_client, "send_json"):
            self.ws_client.send_json({"type": "cancel_task", "task_id": task_id})

    def _handle_task_progress(self, payload: dict):
        if hasattr(self, "developer_workspace") and self.developer_workspace and hasattr(self.developer_workspace, "update_task_progress"):
            self.developer_workspace.update_task_progress(payload)
        if hasattr(self, "dynamic_island") and self.dynamic_island:
            pct = int(round(float(payload.get("progress") or 0.0) * 100))
            cur = payload.get("current_step") or {}
            lbl = str(cur.get("name") or payload.get("task_title") or "")
            st = str(payload.get("task_status") or "")
            if st in ("RUNNING", "VERIFYING"):
                self.dynamic_island.set_task_progress(pct, label=lbl[:40])
            elif st in ("SUCCEEDED", "FAILED", "CANCELLED"):
                if hasattr(self.dynamic_island, "progress_bar"):
                    self.dynamic_island.progress_bar.hide()
                if st == "SUCCEEDED" and not payload.get("verified", True):
                    self.dynamic_island.set_state(AgentState.WARNING, message="Completed (unverified)")
                elif st == "SUCCEEDED":
                    self.dynamic_island.set_state(AgentState.SUCCESS, message="Task completed")
                elif st == "CANCELLED":
                    self.dynamic_island.set_state(AgentState.CANCELLED, message="Task cancelled")
                elif st == "FAILED":
                    self.dynamic_island.set_state(AgentState.ERROR, message="Task failed")

    def _handle_connection_status(self, connected: bool, message: str):
        if (
            hasattr(self, "developer_workspace")
            and self.developer_workspace
            and hasattr(self.developer_workspace, "handle_connection_changed")
        ):
            self.developer_workspace.handle_connection_changed(connected, message)
        if connected:
            self.set_agent_state(AgentState.IDLE)
            if getattr(self, "_pending_greeting", None):
                greet = self._pending_greeting
                self._pending_greeting = None
                if hasattr(self, "ws_client") and self.ws_client and self.ws_client.is_connected:
                    self.ws_client.send_speech_request(greet)
            # Only send companion_ready if Stage 4 was already reached before connecting
            if getattr(self, "_stage4_reached", False) and hasattr(self, "ws_client") and self.ws_client and self.ws_client.is_connected:
                self.ws_client.send_companion_ready()
            if hasattr(self, "camera_service") and hasattr(self, "ws_client") and self.ws_client.is_connected:
                cap_status = self.camera_service.get_capability_status()
                payload = {
                    "camera_state": cap_status.get("lifecycle_state", cap_status.get("state", "CAMERA_OFF")),
                    "lifecycle_state": cap_status.get("lifecycle_state", "CAMERA_OFF"),
                    "user_present": False,
                    "presence_state": "NO_USER",
                }
                self.ws_client.send_camera_state(payload)
        else:
            if hasattr(self, "dynamic_island") and self.dynamic_island:
                if hasattr(self.dynamic_island, "clear_permission_state"):
                    self.dynamic_island.clear_permission_state()
                else:
                    self.dynamic_island._active_permission_req = None
                    if hasattr(self.dynamic_island, "perm_row"):
                        self.dynamic_island.perm_row.hide()
            self.set_agent_state(AgentState.DISCONNECTED)

    # ------------------------------------------------------------------
    # User Message / File
    # ------------------------------------------------------------------

    def _on_user_message(self, text: str):
        self.ws_client.send_user_message(text)

    def _on_file_action(self, filename: str, action: str):
        self.ws_client.send_user_message(f"{action} for {filename}")

    # ------------------------------------------------------------------
    # Activity drawer toggle (from tray)
    # ------------------------------------------------------------------

    def toggle_drawer(self):
        self._drawer_open = not self._drawer_open
        self._is_drawer_expanded = self._drawer_open   # keep compat flag in sync
        if self._drawer_open:
            self.activity_drawer.show()
            self.drawer_toggle_btn.setText("▲")
        else:
            self.activity_drawer.hide()
            self.drawer_toggle_btn.setText("▼")
        self._sync_window_geometry(animate_width=False)

    def _toggle_drawer(self):
        self.toggle_drawer()

    def expand_presentation(self):
        """Open or focus the single authoritative Developer Workspace window."""
        self.open_developer_workspace()



    # ------------------------------------------------------------------
    # Drag and Drop (Backward-compatibility helper)
    # Note: Authoritative Qt drag/drop events are implemented in the
    # Security Gate section below (lines ~1300+)
    # ------------------------------------------------------------------

    def _process_dropped_file(self, file_path: str):
        if not file_path:
            return
        filename = os.path.basename(file_path)
        size_kb  = round(os.path.getsize(file_path) / 1024, 1) if os.path.exists(file_path) else 0
        ext      = os.path.splitext(filename)[1].upper().replace(".", "")
        ftype    = f"{ext} Document" if ext else "File"

        self.set_agent_state(AgentState.SUCCESS, f"Loaded {filename}")
        doc = SurfaceModel(
            surface_id=f"file_{int(time.time())}",
            surface_type=SurfaceType.DOCUMENT,
            title=f"File: {filename}",
            data={
                "filepath": file_path,
                "filename": filename,
                "filesize": f"{size_kb} KB",
                "filetype": ftype,
                "status":   "READY",
            },
        )
        self._handle_surface_event(SurfaceAction.OPEN, doc)

    # ------------------------------------------------------------------
    # Window helpers
    # ------------------------------------------------------------------

    def _bring_to_front(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()
        if sys.platform == "win32":
            try:
                import ctypes
                hwnd = int(self.winId())
                ctypes.windll.user32.SetForegroundWindow(hwnd)
                ctypes.windll.user32.BringWindowToTop(hwnd)
            except Exception:
                pass

    def _on_tray_activated(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            if self.isVisible():
                self.hide()
            else:
                self._bring_to_front()

    # Mouse drag (to allow manual repositioning)
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            if hasattr(self, "dynamic_island") and getattr(self.dynamic_island, "_intro_active", False):
                self.dynamic_island.skip_cinematic_intro()
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def hideEvent(self, event):
        super().hideEvent(event)
        if hasattr(self, "dynamic_island"):
            if getattr(self.dynamic_island, "_intro_active", False):
                self.dynamic_island.skip_cinematic_intro()
            self.dynamic_island.pause_ambient_animations()

    def showEvent(self, event):
        super().showEvent(event)
        if hasattr(self, "dynamic_island"):
            self.dynamic_island.resume_ambient_animations()

    def mouseMoveEvent(self, event):
        if event.buttons() == Qt.MouseButton.LeftButton and self._drag_pos:
            self._user_positioned = True
            new_pos = event.globalPosition().toPoint() - self._drag_pos
            self.move(new_pos)
            self._user_center_x = self.x() + self.width() // 2
            event.accept()

    def mouseReleaseEvent(self, event):
        self._drag_pos = None
        if getattr(self, "_user_positioned", False):
            self._user_center_x = self.x() + self.width() // 2
        event.accept()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            if self._surface_active:
                self._on_surface_close()
            elif self._drawer_open:
                self._toggle_drawer()
            else:
                self.hide()
            event.accept()
        else:
            super().keyPressEvent(event)

    # Also expose toggle_mode for any code that might call it (backward compat)
    def toggle_mode(self):
        self._is_compact_mode = not self._is_compact_mode
        target_w = 290 if self._is_compact_mode else 360
        if getattr(self, "_user_positioned", False) and getattr(self, "_user_center_x", None) is None:
            self._user_center_x = self.x() + self.width() // 2
        if not self._surface_active:
            self._sync_window_geometry(target_w=target_w, animate_width=False)
        else:
            self._sync_window_geometry(target_w=target_w, animate_width=False)

    # Backward-compat alias used by legacy tests
    def _on_surface_close_requested(self, surface_id=None):
        self._on_surface_close(surface_id)

    def _compute_target_geometry(self, target_w: Optional[int] = None) -> tuple[int, int]:
        """Authoritative calculation of companion window (width, height) from visible children and screen bounds."""
        isl_w = self.dynamic_island.width() if hasattr(self, "dynamic_island") else 96
        isl_h = self.dynamic_island.height() if hasattr(self, "dynamic_island") else 44
        drawer_open = bool(hasattr(self, "activity_drawer") and self._drawer_open and self.activity_drawer.isVisible())
        drawer_h = self.activity_drawer.sizeHint().height() if drawer_open else 0
        drawer_w = max(290 if self._is_compact_mode else 360, self.activity_drawer.sizeHint().width()) if drawer_open else 0

        surf_vis = bool(hasattr(self, "surface_panel") and self._surface_active and self.surface_panel.isVisible())
        surf_h = 0
        surf_w = 0
        if surf_vis:
            view = self.surface_host_layout.itemAt(0).widget() if self.surface_host_layout.count() > 0 else None
            view_hint_h = view.sizeHint().height() if (view is not None and hasattr(view, "sizeHint")) else 380
            surf_h = max(220, min(560, view_hint_h + 16))
            surf_w = SURFACE_W

        perm_vis = bool(hasattr(self, "permission_card") and self.permission_card.isVisible())
        perm_h = self.permission_card.sizeHint().height() if perm_vis else 0
        perm_w = self.permission_card.sizeHint().width() if perm_vis else 0

        if target_w is None:
            if surf_vis:
                target_w = max(isl_w, surf_w)
            elif drawer_open or perm_vis:
                target_w = max(isl_w, drawer_w, perm_w)
            else:
                target_w = isl_w

        desired_h = isl_h + drawer_h + surf_h + perm_h

        # Respect layout minimumSizeHint so Qt never emits QWindowsWindow::setGeometry warnings
        lay = self.layout()
        if lay is not None:
            lay.activate()
            min_sz = lay.minimumSize()
            if min_sz.isValid():
                target_w = max(target_w, min_sz.width())
                desired_h = max(desired_h, min_sz.height())

        # Clamp to current monitor availableGeometry (multi-monitor & fractional DPI safe)
        screen = self._get_current_screen()
        if screen is not None:
            geom = screen.availableGeometry()
            if geom.isValid():
                max_w = max(160, geom.width() - 16)
                max_h = max(96, geom.height() - self.DEFAULT_TOP_OFFSET - 16)
                target_w = min(target_w, max_w)
                desired_h = min(desired_h, max_h)

        return int(target_w), int(desired_h)

    def _sync_window_geometry(self, target_w: Optional[int] = None, animate_width: bool = False, duration_ms: int = 220):
        """Single authoritative owner for companion window sizing, constraints, and horizontal centering."""
        if hasattr(self, "island_wrap") and self.island_wrap and hasattr(self, "dynamic_island"):
            self.island_wrap.setFixedSize(self.dynamic_island.size())

        # Release stale min/max constraints before measuring and resizing
        self.setMinimumSize(0, 0)
        self.setMaximumSize(16777215, 16777215)

        final_w, final_h = self._compute_target_geometry(target_w=target_w)

        if animate_width and duration_ms > 0 and self.isVisible() and "unittest" not in sys.modules:
            self.resize(self.width(), final_h)
            self._animate_window_width(final_w, duration_ms=duration_ms)
        else:
            if hasattr(self, "_width_anim") and self._width_anim.state() == QPropertyAnimation.State.Running:
                self._width_anim.stop()
            self.resize(final_w, final_h)
            self._recenter(final_w)

    def _sync_window_to_island(self):
        """Keep parent window width, height, and horizontal center synced with Dynamic Island."""
        if not self._surface_active:
            self._sync_window_geometry(animate_width=False)
        else:
            if hasattr(self, "island_wrap") and self.island_wrap and hasattr(self, "dynamic_island"):
                self.island_wrap.setFixedSize(self.dynamic_island.size())

    def open_developer_workspace(self, section: Optional[str] = None):
        """Open or focus the separate Developer Workspace window cleanly below the Dynamic Island."""
        if hasattr(self, "developer_workspace") and self.developer_workspace:
            reserved_top_y = (self.y() + self.height() + 12) if self.isVisible() else None
            self.developer_workspace.open_and_focus(section=section, reserved_top_y=reserved_top_y)

    def _on_island_expansion_toggled(self, expanded: bool):
        self._sync_window_to_island()

    def _on_island_anim_step(self, val):
        self._sync_window_to_island()

    def _handle_island_action(self, action: str):
        if action == "EXPAND_CONTEXT":
            self.toggle_drawer()
        elif hasattr(self, "ws_client") and self.ws_client:
            self.ws_client.send_user_message(action)

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        menu.setStyleSheet("""
            QMenu {
                background-color: #0F121C;
                color: #F8FAFC;
                border: 1px solid rgba(255, 255, 255, 0.12);
                border-radius: 8px;
                padding: 4px;
            }
            QMenu::item {
                padding: 6px 16px;
                border-radius: 4px;
            }
            QMenu::item:selected {
                background-color: #1E293B;
                color: #38BDF8;
            }
        """)
        pause_action = menu.addAction("Pause SPIDY")
        settings_action = menu.addAction("Settings")
        restart_action = menu.addAction("Restart")
        menu.addSeparator()
        quit_action = menu.addAction("Quit")

        action = menu.exec(event.globalPos())
        if action == quit_action:
            self._on_explicit_quit()
        elif action == pause_action:
            self.set_agent_state(AgentState.IDLE, "Paused")
        elif action == restart_action:
            self.set_agent_state(AgentState.IDLE, "Restarting...")


    # ------------------------------------------------------------------
    # Drag-and-Drop Interaction & Security Gate
    # ------------------------------------------------------------------

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self.visual_core.on_drag_enter()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            pos = event.position() if hasattr(event, "position") else event.pos()
            center = QPointF(self.width() / 2.0, self.dynamic_island.height() / 2.0)
            dist = math.hypot(pos.x() - center.x(), pos.y() - center.y())
            self.visual_core.on_drag_approach(dist)
        else:
            event.ignore()

    def dragLeaveEvent(self, event):
        self.visual_core.on_drag_leave()
        event.accept()

    def dropEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            urls = event.mimeData().urls()
            paths = [u.toLocalFile() for u in urls if u.isLocalFile()]
            if paths:
                self._on_files_dropped(paths)
        else:
            event.ignore()

    def _on_files_dropped(self, file_paths: list):
        """Inspect and handle files/folders dropped onto SPIDY with security safeguards."""
        if not file_paths:
            return

        DANGEROUS_EXTS = {".exe", ".bat", ".cmd", ".ps1", ".vbs", ".sh", ".msi", ".scr", ".jar", ".com"}
        file_info_list = []
        has_dangerous = False
        danger_file = ""

        for p in file_paths:
            if not os.path.exists(p):
                continue
            is_dir = os.path.isdir(p)
            name = os.path.basename(p)
            ext = os.path.splitext(p)[1].lower() if not is_dir else ""
            size = 0 if is_dir else os.path.getsize(p)

            if ext in DANGEROUS_EXTS:
                has_dangerous = True
                danger_file = name
                category = "executable"
            elif is_dir:
                category = "directory"
            elif ext in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"):
                category = "image"
            elif ext in (".py", ".js", ".ts", ".html", ".css", ".json", ".rs", ".go", ".c", ".cpp", ".sql"):
                category = "code"
            elif ext in (".txt", ".md", ".log", ".csv", ".yaml", ".yml"):
                category = "text"
            elif ext == ".pdf":
                category = "pdf"
            elif ext in (".zip", ".tar", ".gz", ".7z", ".rar"):
                category = "archive"
            elif ext in (".mp3", ".wav", ".mp4", ".mkv", ".avi"):
                category = "media"
            else:
                category = "file"

            file_info_list.append({
                "path": p,
                "name": name,
                "extension": ext,
                "size": size,
                "is_directory": is_dir,
                "category": category,
                "timestamp": time.time(),
            })

        if has_dangerous:
            self.visual_core.on_file_dropped(success=False)
            req = PermissionRequest(
                id=f"perm_drop_{int(time.time())}",
                action=f"Security Alert: Executable File Dropped ({danger_file})",
                description=f"SPIDY will not run executable scripts or programs without explicit authorization. Do you wish to inspect {danger_file} as read-only data?",
                risk_level="HIGH",
            )
            self._handle_permission_request(req)
            self.activity_drawer.add_activity(ActivityItem(
                id=f"act_{int(time.time())}",
                title="Security Alert",
                description=f"Execution blocked for potentially dangerous file: {danger_file}",
                timestamp=time.time(),
                category="permission",
            ))
            return

        # Accepted safe file drop
        self.visual_core.on_file_dropped(success=True, file_info=file_info_list[0] if file_info_list else None)
        item_label = file_info_list[0]['name'] if len(file_info_list) == 1 else f"{len(file_info_list)} items"
        self.dynamic_island.set_state(AgentState.WORKING, f"Received {item_label}")
        self.dynamic_island.expand(timeout_ms=3500)

        self.activity_drawer.add_activity(ActivityItem(
            id=f"act_{int(time.time())}",
            title="File Dropped",
            description=f"Received {item_label} ({file_info_list[0]['category']})",
            timestamp=time.time(),
            category="tool",
        ))

        msg = f"User dropped file: {file_info_list[0]['path']}" if len(file_info_list) == 1 else f"User dropped {len(file_info_list)} items: " + ", ".join([f['path'] for f in file_info_list])
        self.ws_client.send_user_message(msg)

    # ------------------------------------------------------------------
    # Time-Aware Startup Voice Greeting
    # ------------------------------------------------------------------

    def _speak_greeting(self, text: str):
        """Asynchronously requests startup greeting playback via the backend server,
        ensuring audio capture suppression and echo registration are strictly enforced."""
        if hasattr(self, "developer_workspace") and self.developer_workspace:
            try:
                self.developer_workspace.close()
            except Exception:
                pass
        if hasattr(self, "ws_client") and self.ws_client:
            if getattr(self.ws_client, "is_connected", False):
                self.ws_client.send_speech_request(text)
            elif not os.environ.get("PYTEST_CURRENT_TEST"):
                self._pending_greeting = text

    # ------------------------------------------------------------------
    # Cinematic Startup Lifecycle Callbacks
    # ------------------------------------------------------------------

    def _on_server_startup_intro(self):
        """Triggered when backend server requests startup intro."""
        self.start_cinematic_intro()

    def start_cinematic_intro(self):
        """Public trigger to start cinematic startup intro once the app is settled."""
        self._start_cinematic_startup()

    def _start_cinematic_startup(self):
        """Launches the 5-stage cinematic intro sequence once on genuine startup."""
        if getattr(self, "_intro_has_played_flag", False) or getattr(self.dynamic_island, "_intro_active", False):
            # Guard against replay on reconnect or repaint
            return
        self._intro_has_played_flag = True

        def _on_stage4_arrival():
            self._stage4_reached = True
            self.visual_core.play_arrival_choreography(speak_greeting=False)
            if hasattr(self, "ws_client") and self.ws_client and self.ws_client.is_connected:
                self.ws_client.send_companion_ready()

        self.dynamic_island.start_cinematic_intro(
            on_stage4=_on_stage4_arrival,
            on_complete=self._on_cinematic_intro_complete
        )

    def _on_cinematic_intro_complete(self):
        """Callback when the cinematic intro settles into normal operation."""
        self._sync_window_to_island()




