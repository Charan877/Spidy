"""
SPIDY Soft Cosmic — Unified 8-Section Companion Experience
==========================================================
Replaces the old separate Intelligence Hub popup and ActivityDrawer with one
cohesive Soft Cosmic interface hosted directly inside SPIDY's expanded pebble:
  1. Home
  2. Chat
  3. Screen
  4. News
  5. Tasks
  6. Apps
  7. Memory
  8. Settings
"""

from __future__ import annotations

import json
import threading
import time
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, List, Optional

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from desktop_companion.protocol import AgentState, PermissionRequest, SurfaceModel, SurfaceType


SECTION_META = [
    ("home", "Home"),
    ("chat", "Chat"),
    ("screen", "Screen"),
    ("tasks", "Tasks"),
    ("apps", "Apps"),
    ("memory", "Memory"),
    ("settings", "Settings"),
]


def build_soft_cosmic_stylesheet(dark: bool = True) -> str:
    """Authoritative Haishoku Jiten stylesheet for Ink Navy Dark (#1C2834) and Porcelain Light (#F2E9DA)."""
    if dark:
        bg = "#1C2834"
        elevated = "#263746"
        secondary = "#314557"
        hover = "#3B5266"
        text_p = "#F2E9DA"
        text_s = "#CFC4B4"
        text_m = "#98A6B2"
        border = "rgba(242, 233, 218, 0.12)"
        accent = "#C8795B"          # Persimmon
        accent_bg = "rgba(200, 121, 91, 0.18)"
        btn_text = "#FAF5EC"
    else:
        bg = "#F2E9DA"
        elevated = "#FAF5EC"
        secondary = "#E5DAC7"
        hover = "#DBD0BC"
        text_p = "#1C2834"
        text_s = "#415364"
        text_m = "#6F7E8A"
        border = "rgba(28, 40, 52, 0.12)"
        accent = "#B35E3F"          # Deeper Persimmon for 4.5:1 contrast on Porcelain
        accent_bg = "rgba(179, 94, 63, 0.14)"
        btn_text = "#FAF5EC"

    return f"""
    QWidget#UnifiedCompanionShell {{
        background: transparent;
        color: {text_p};
        font-family: 'Segoe UI Variable Text', 'Segoe UI', 'Arial', sans-serif;
        font-size: 13px;
    }}
    QLabel {{
        color: {text_p};
    }}
    QFrame#NavRail {{
        background: {elevated};
        border-right: 1px solid {border};
        border-top-left-radius: 18px;
        border-bottom-left-radius: 18px;
    }}
    QPushButton.NavItem {{
        text-align: left;
        padding: 8px 14px;
        border-radius: 8px;
        border: none;
        background: transparent;
        color: {text_s};
        font-size: 13px;
        font-weight: 500;
    }}
    QPushButton.NavItem:hover {{
        background: {hover};
        color: {text_p};
    }}
    QPushButton.NavItem[active="true"] {{
        background: {accent_bg};
        color: {accent};
        font-weight: 600;
    }}
    QLabel.SectionTitle {{
        color: {text_p};
        font-size: 16px;
        font-weight: 600;
    }}
    QLabel.MutedText {{
        color: {text_m};
        font-size: 12px;
    }}
    QLabel.BodyText {{
        color: {text_s};
        font-size: 13px;
    }}
    QFrame.SoftRow {{
        background: {elevated};
        border: none;
        border-bottom: 1px solid {border};
        border-radius: 8px;
    }}
    QLineEdit.SoftInput {{
        background: {elevated};
        border: 1px solid {border};
        border-radius: 8px;
        padding: 8px 12px;
        color: {text_p};
        font-size: 13px;
    }}
    QLineEdit.SoftInput:focus {{
        border-color: {accent};
    }}
    QPushButton.SoftPrimary {{
        background: {accent};
        border: none;
        border-radius: 8px;
        padding: 8px 14px;
        color: {btn_text};
        font-size: 12px;
        font-weight: 600;
    }}
    QPushButton.SoftPrimary:hover {{
        background: {hover};
        color: {text_p};
    }}
    QPushButton.SoftGhost {{
        background: {secondary};
        border: 1px solid {border};
        border-radius: 8px;
        padding: 7px 12px;
        color: {text_s};
        font-size: 12px;
        font-weight: 500;
    }}
    QPushButton.SoftGhost:hover {{
        background: {hover};
        color: {text_p};
    }}
    QComboBox.SoftSelect {{
        background: {elevated};
        border: 1px solid {border};
        border-radius: 8px;
        padding: 6px 10px;
        color: {text_p};
        font-size: 12px;
    }}
    QCheckBox {{
        color: {text_p};
        font-size: 13px;
        spacing: 8px;
    }}
    QScrollArea {{
        border: none;
        background: transparent;
    }}
    QScrollBar:vertical {{
        background: transparent;
        width: 5px;
    }}
    QScrollBar::handle:vertical {{
        background: {border};
        border-radius: 2px;
        min-height: 20px;
    }}
    """


class UnifiedCompanionShell(QWidget):
    """Unified 8-section Soft Cosmic expanded interface."""

    command_submitted = Signal(str)
    permission_decided = Signal(str, str)  # (req_id, "ALLOW"|"ALLOW_SESSION"|"DENY")
    theme_changed = Signal(bool)           # dark: bool
    operating_mode_changed = Signal(str)
    startup_greeting_toggled = Signal(bool)
    collapse_requested = Signal()
    _async_result = Signal(str, object)

    def __init__(self, backend_base_url: str = "http://127.0.0.1:8340", parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("UnifiedCompanionShell")
        self._backend_url = backend_base_url.rstrip("/")
        self._dark_mode = True
        self._current_section = "home"
        self._active_permission: Optional[PermissionRequest] = None
        self._chat_messages: List[Dict[str, str]] = []
        self._task_history: List[Dict[str, str]] = []

        self._async_result.connect(self._on_async_data)

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── Left Navigation Rail (148px) ─────────────────────────────
        self.nav_rail = QFrame(self)
        self.nav_rail.setObjectName("NavRail")
        self.nav_rail.setFixedWidth(148)
        rail_lay = QVBoxLayout(self.nav_rail)
        rail_lay.setContentsMargins(10, 12, 10, 12)
        rail_lay.setSpacing(4)

        # Slot at top of rail for SPIDY avatar host (prominent 88x88 character)
        self.avatar_slot = QWidget(self.nav_rail)
        self.avatar_slot.setFixedHeight(96)
        self.avatar_slot_lay = QVBoxLayout(self.avatar_slot)
        self.avatar_slot_lay.setContentsMargins(0, 0, 0, 0)
        self.avatar_slot_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        rail_lay.addWidget(self.avatar_slot)

        self.nav_buttons: Dict[str, QPushButton] = {}
        for idx, (sec_id, label) in enumerate(SECTION_META):
            btn = QPushButton(label, self.nav_rail)
            btn.setProperty("class", "NavItem")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, s=sec_id: self.set_section(s))
            self.nav_buttons[sec_id] = btn
            rail_lay.addWidget(btn)

        rail_lay.addStretch()

        self.btn_collapse = QPushButton("Collapse", self.nav_rail)
        self.btn_collapse.setProperty("class", "SoftGhost")
        self.btn_collapse.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_collapse.clicked.connect(self.collapse_requested.emit)
        rail_lay.addWidget(self.btn_collapse)

        root.addWidget(self.nav_rail)

        # ── Right Fluid Content Area ─────────────────────────────────
        content_wrap = QWidget(self)
        c_lay = QVBoxLayout(content_wrap)
        c_lay.setContentsMargins(16, 14, 16, 14)
        c_lay.setSpacing(10)

        self.stack = QStackedWidget(content_wrap)
        c_lay.addWidget(self.stack, 1)

        self._pages: Dict[str, QWidget] = {}
        self._build_home_page()
        self._build_chat_page()
        self._build_screen_page()
        self._build_tasks_page()
        self._build_apps_page()
        self._build_memory_page()
        self._build_settings_page()

        root.addWidget(content_wrap, 1)

        self.apply_theme(dark=True)
        self.set_section("home")

    def apply_theme(self, dark: bool = True):
        self._dark_mode = bool(dark)
        self.setStyleSheet(build_soft_cosmic_stylesheet(dark=self._dark_mode))
        if hasattr(self, "chk_dark_mode"):
            self.chk_dark_mode.blockSignals(True)
            self.chk_dark_mode.setChecked(self._dark_mode)
            self.chk_dark_mode.blockSignals(False)

    def set_section(self, section_id: str):
        if section_id not in self._pages:
            section_id = "home"
        self._current_section = section_id
        for sid, btn in self.nav_buttons.items():
            btn.setProperty("active", "true" if sid == section_id else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self.stack.setCurrentWidget(self._pages[section_id])

        # Refresh live backend data when opening data-backed sections
        if section_id == "apps":
            self.refresh_capabilities()
        elif section_id == "memory":
            self.refresh_memory()
        elif section_id == "settings":
            self.refresh_settings()

    # ------------------------------------------------------------------
    # Section Builders
    # ------------------------------------------------------------------

    def _add_page(self, section_id: str, title: str, subtitle: str = "") -> QVBoxLayout:
        page = QWidget(self.stack)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        hdr = QLabel(title, page)
        hdr.setProperty("class", "SectionTitle")
        lay.addWidget(hdr)

        if subtitle:
            sub = QLabel(subtitle, page)
            sub.setProperty("class", "MutedText")
            sub.setWordWrap(True)
            lay.addWidget(sub)

        self._pages[section_id] = page
        self.stack.addWidget(page)
        return lay

    def _build_home_page(self):
        lay = self._add_page("home", "Home", "SPIDY desktop companion")

        self.home_status_card = QFrame()
        self.home_status_card.setProperty("class", "SoftRow")
        sc_lay = QVBoxLayout(self.home_status_card)
        sc_lay.setContentsMargins(14, 12, 14, 12)
        sc_lay.setSpacing(4)
        self.home_state_lbl = QLabel("Ready")
        self.home_state_lbl.setStyleSheet("font-size: 13px; font-weight: 600;")
        self.home_detail_lbl = QLabel("Speak naturally or ask below.")
        self.home_detail_lbl.setProperty("class", "MutedText")
        self.home_detail_lbl.setWordWrap(True)
        sc_lay.addWidget(self.home_state_lbl)
        sc_lay.addWidget(self.home_detail_lbl)
        lay.addWidget(self.home_status_card)

        # Quick actions
        qa_row = QHBoxLayout()
        qa_row.setSpacing(8)
        for label, cmd in (
            ("Inspect screen", "Analyze current screen"),
            ("Daily briefing", "Give me my daily briefing"),
            ("System status", "Show system status"),
        ):
            btn = QPushButton(label)
            btn.setProperty("class", "SoftGhost")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, c=cmd: self.command_submitted.emit(c))
            qa_row.addWidget(btn)
        qa_row.addStretch()
        lay.addLayout(qa_row)

        lay.addStretch()

        # Quick prompt bar
        inp_row = QHBoxLayout()
        inp_row.setSpacing(8)
        self.home_input = QLineEdit()
        self.home_input.setProperty("class", "SoftInput")
        self.home_input.setPlaceholderText("Ask SPIDY anything...")
        self.home_input.returnPressed.connect(self._submit_home_input)
        inp_row.addWidget(self.home_input, 1)

        send_btn = QPushButton("Send")
        send_btn.setProperty("class", "SoftPrimary")
        send_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        send_btn.clicked.connect(self._submit_home_input)
        inp_row.addWidget(send_btn)
        lay.addLayout(inp_row)

    def _build_chat_page(self):
        lay = self._add_page("chat", "Chat", "Voice and text conversation history")
        self.chat_scroll = QScrollArea()
        self.chat_scroll.setWidgetResizable(True)
        self.chat_container = QWidget()
        self.chat_list_lay = QVBoxLayout(self.chat_container)
        self.chat_list_lay.setContentsMargins(0, 0, 4, 0)
        self.chat_list_lay.setSpacing(8)
        self.chat_empty_lbl = QLabel("No messages in this session yet.")
        self.chat_empty_lbl.setProperty("class", "MutedText")
        self.chat_list_lay.addWidget(self.chat_empty_lbl)
        self.chat_list_lay.addStretch()
        self.chat_scroll.setWidget(self.chat_container)
        lay.addWidget(self.chat_scroll, 1)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.chat_input = QLineEdit()
        self.chat_input.setProperty("class", "SoftInput")
        self.chat_input.setPlaceholderText("Continue conversation...")
        self.chat_input.returnPressed.connect(self._submit_chat_input)
        row.addWidget(self.chat_input, 1)
        btn = QPushButton("Send")
        btn.setProperty("class", "SoftPrimary")
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.clicked.connect(self._submit_chat_input)
        row.addWidget(btn)
        lay.addLayout(row)

    def _build_screen_page(self):
        lay = self._add_page("screen", "Screen", "On-demand screen understanding and active window context")
        top_row = QHBoxLayout()
        self.screen_app_lbl = QLabel("No screen captured yet.")
        self.screen_app_lbl.setProperty("class", "BodyText")
        top_row.addWidget(self.screen_app_lbl, 1)
        cap_btn = QPushButton("Capture screen")
        cap_btn.setProperty("class", "SoftPrimary")
        cap_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cap_btn.clicked.connect(lambda: self.command_submitted.emit("Analyze current screen"))
        top_row.addWidget(cap_btn)
        lay.addLayout(top_row)

        self.screen_preview = QLabel()
        self.screen_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.screen_preview.setMaximumHeight(130)
        self.screen_preview.hide()
        lay.addWidget(self.screen_preview)

        self.screen_summary = QLabel("Click Capture screen or ask \"What is on my screen?\"")
        self.screen_summary.setProperty("class", "BodyText")
        self.screen_summary.setWordWrap(True)
        lay.addWidget(self.screen_summary)
        lay.addStretch()

        q_row = QHBoxLayout()
        self.screen_ask_input = QLineEdit()
        self.screen_ask_input.setProperty("class", "SoftInput")
        self.screen_ask_input.setPlaceholderText("Ask about what is on your screen...")
        self.screen_ask_input.returnPressed.connect(self._submit_screen_question)
        q_row.addWidget(self.screen_ask_input, 1)
        ask_btn = QPushButton("Ask")
        ask_btn.setProperty("class", "SoftPrimary")
        ask_btn.clicked.connect(self._submit_screen_question)
        q_row.addWidget(ask_btn)
        lay.addLayout(q_row)

    def _build_news_page(self):
        lay = self._add_page("news", "News", "Verified headlines and briefings")
        cat_row = QHBoxLayout()
        cat_row.setSpacing(6)
        self._news_category = "top"
        for cat_id, label in (("top", "Top"), ("technology", "Tech"), ("world", "World"), ("business", "Business")):
            b = QPushButton(label)
            b.setProperty("class", "SoftGhost")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _c=False, c=cat_id: self.refresh_news(c))
            cat_row.addWidget(b)
        cat_row.addStretch()
        self.news_freshness_lbl = QLabel("Loading...")
        self.news_freshness_lbl.setProperty("class", "MutedText")
        cat_row.addWidget(self.news_freshness_lbl)
        lay.addLayout(cat_row)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        cont = QWidget()
        self.news_list_lay = QVBoxLayout(cont)
        self.news_list_lay.setContentsMargins(0, 0, 4, 0)
        self.news_list_lay.setSpacing(8)
        self.news_list_lay.addStretch()
        scroll.setWidget(cont)
        lay.addWidget(scroll, 1)

    def _build_tasks_page(self):
        lay = self._add_page("tasks", "Tasks", "Execution progress, permissions, and history")
        # Inline permission banner (hidden unless WAITING_FOR_PERMISSION)
        self.perm_banner = QFrame()
        self.perm_banner.setProperty("class", "SoftRow")
        pb_lay = QVBoxLayout(self.perm_banner)
        pb_lay.setContentsMargins(12, 10, 12, 10)
        pb_lay.setSpacing(6)
        self.perm_title_lbl = QLabel("Permission required")
        self.perm_title_lbl.setStyleSheet("font-weight: 600; color: #FFA98F;")
        self.perm_desc_lbl = QLabel("")
        self.perm_desc_lbl.setProperty("class", "BodyText")
        self.perm_desc_lbl.setWordWrap(True)
        pb_lay.addWidget(self.perm_title_lbl)
        pb_lay.addWidget(self.perm_desc_lbl)
        pb_btns = QHBoxLayout()
        for label, dec in (("Allow once", "ALLOW"), ("Allow session", "ALLOW_SESSION"), ("Deny", "DENY")):
            btn = QPushButton(label)
            btn.setProperty("class", "SoftPrimary" if dec == "ALLOW" else "SoftGhost")
            btn.clicked.connect(lambda _c=False, d=dec: self._emit_permission(d))
            pb_btns.addWidget(btn)
        pb_btns.addStretch()
        pb_lay.addLayout(pb_btns)
        self.perm_banner.hide()
        lay.addWidget(self.perm_banner)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        cont = QWidget()
        self.tasks_list_lay = QVBoxLayout(cont)
        self.tasks_list_lay.setContentsMargins(0, 0, 4, 0)
        self.tasks_list_lay.setSpacing(6)
        self.tasks_empty_lbl = QLabel("No active tasks running.")
        self.tasks_empty_lbl.setProperty("class", "MutedText")
        self.tasks_list_lay.addWidget(self.tasks_empty_lbl)
        self.tasks_list_lay.addStretch()
        scroll.setWidget(cont)
        lay.addWidget(scroll, 1)

    def _build_apps_page(self):
        lay = self._add_page("apps", "Apps", "Desktop, browser, and computer-control capabilities")
        self.apps_list_lay = QVBoxLayout()
        self.apps_list_lay.setSpacing(8)
        lay.addLayout(self.apps_list_lay)
        lay.addStretch()

    def _build_memory_page(self):
        lay = self._add_page("memory", "Memory", "Persistent memories stored by SPIDY")
        top = QHBoxLayout()
        self.mem_search = QLineEdit()
        self.mem_search.setProperty("class", "SoftInput")
        self.mem_search.setPlaceholderText("Search stored memories...")
        self.mem_search.returnPressed.connect(self.refresh_memory)
        top.addWidget(self.mem_search, 1)
        srch_btn = QPushButton("Search")
        srch_btn.setProperty("class", "SoftGhost")
        srch_btn.clicked.connect(self.refresh_memory)
        top.addWidget(srch_btn)
        clr_btn = QPushButton("Clear all")
        clr_btn.setProperty("class", "SoftGhost")
        clr_btn.clicked.connect(self._clear_all_memories)
        top.addWidget(clr_btn)
        lay.addLayout(top)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        cont = QWidget()
        self.mem_list_lay = QVBoxLayout(cont)
        self.mem_list_lay.setContentsMargins(0, 0, 4, 0)
        self.mem_list_lay.setSpacing(6)
        self.mem_list_lay.addStretch()
        scroll.setWidget(cont)
        lay.addWidget(scroll, 1)

    def _build_settings_page(self):
        lay = self._add_page("settings", "Settings", "Appearance, voice, permissions, and integrations")

        # Appearance
        self.chk_dark_mode = QCheckBox("Ink Navy dark theme (uncheck for Porcelain light)")
        self.chk_dark_mode.setChecked(True)
        self.chk_dark_mode.toggled.connect(lambda checked: self.theme_changed.emit(bool(checked)))
        lay.addWidget(self.chk_dark_mode)

        # Startup greeting
        self.chk_greeting = QCheckBox("Spoken startup greeting")
        self.chk_greeting.toggled.connect(lambda checked: self.startup_greeting_toggled.emit(bool(checked)))
        lay.addWidget(self.chk_greeting)

        # Operating mode
        mode_row = QHBoxLayout()
        mode_lbl = QLabel("Operating mode:")
        mode_lbl.setProperty("class", "BodyText")
        mode_row.addWidget(mode_lbl)
        self.mode_combo = QComboBox()
        self.mode_combo.setProperty("class", "SoftSelect")
        for m_id, m_lbl in (("normal", "Normal"), ("focus", "Focus (Quiet)"), ("presentation", "Presentation"), ("verbose", "Verbose")):
            self.mode_combo.addItem(m_lbl, m_id)
        self.mode_combo.currentIndexChanged.connect(
            lambda idx: self.operating_mode_changed.emit(self.mode_combo.itemData(idx) or "normal")
        )
        mode_row.addWidget(self.mode_combo)
        mode_row.addStretch()
        lay.addLayout(mode_row)

        # Safe runtime summary (no secrets)
        self.settings_info_lbl = QLabel("Loading backend settings...")
        self.settings_info_lbl.setProperty("class", "MutedText")
        self.settings_info_lbl.setWordWrap(True)
        lay.addWidget(self.settings_info_lbl)
        lay.addStretch()

    # ------------------------------------------------------------------
    # Live Updates from CompanionWindow / Backend
    # ------------------------------------------------------------------

    def update_status(self, state: AgentState, message: str = "", detail: str = ""):
        self.home_state_lbl.setText(message or state.value.replace("_", " ").title())
        self.home_detail_lbl.setText(detail or "Ready for voice or text commands.")

    def add_chat_message(self, role: str, text: str):
        if not text:
            return
        if self.chat_empty_lbl.isVisible():
            self.chat_empty_lbl.hide()
        card = QFrame()
        card.setProperty("class", "SoftRow")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(2)
        who = QLabel("You" if role == "user" else "SPIDY")
        who.setStyleSheet("font-size: 10px; font-weight: 600; color: #B7A0F5;" if role != "user" else "font-size: 10px; font-weight: 600; color: #FFA98F;")
        body = QLabel(text)
        body.setProperty("class", "BodyText")
        body.setWordWrap(True)
        lay.addWidget(who)
        lay.addWidget(body)
        # Insert before trailing stretch
        self.chat_list_lay.insertWidget(max(0, self.chat_list_lay.count() - 1), card)

    def update_from_surface(self, surface: SurfaceModel):
        st = surface.surface_type
        data = surface.data if isinstance(surface.data, dict) else {}
        if st == SurfaceType.SCREEN_VISION:
            app = data.get("application", "Active Window")
            title = data.get("window_title", "")
            self.screen_app_lbl.setText(f"{app} — {title}" if title else str(app))
            self.screen_summary.setText(data.get("summary") or data.get("ocr_text") or "Screen captured.")
            img_b64 = data.get("image_base64") or data.get("screenshot_base64")
            if img_b64:
                import base64
                pm = QPixmap()
                if pm.loadFromData(base64.b64decode(img_b64)):
                    self.screen_preview.setPixmap(pm.scaled(420, 125, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
                    self.screen_preview.show()
            self.set_section("screen")
        elif st in (SurfaceType.INTELLIGENCE, SurfaceType.UNIFIED, SurfaceType.BRIEFING):
            articles = data.get("articles") or data.get("stories") or data.get("items") or []
            if articles:
                self._render_news_items(articles, freshness=str(data.get("freshness", "Live")))
            self.set_section("news")
        elif st == SurfaceType.TASK:
            steps = data.get("steps") or []
            self._render_task_steps(surface.title or "Task", steps)
            self.set_section("tasks")
        elif st == SurfaceType.CONVERSATION:
            self.set_section("chat")

    def show_permission_request(self, req: PermissionRequest):
        self._active_permission = req
        self.perm_title_lbl.setText(f"Approval needed: {req.action.replace('_', ' ')}")
        self.perm_desc_lbl.setText(req.description or json.dumps(req.arguments))
        self.perm_banner.show()
        self.set_section("tasks")

    def clear_permission_request(self):
        self._active_permission = None
        self.perm_banner.hide()

    def _emit_permission(self, decision: str):
        if self._active_permission:
            req_id = self._active_permission.id
            self.clear_permission_request()
            self.permission_decided.emit(req_id, decision)

    # ------------------------------------------------------------------
    # Input Helpers
    # ------------------------------------------------------------------

    def _submit_home_input(self):
        txt = self.home_input.text().strip()
        if txt:
            self.home_input.clear()
            self.add_chat_message("user", txt)
            self.command_submitted.emit(txt)

    def _submit_chat_input(self):
        txt = self.chat_input.text().strip()
        if txt:
            self.chat_input.clear()
            self.add_chat_message("user", txt)
            self.command_submitted.emit(txt)

    def _submit_screen_question(self):
        txt = self.screen_ask_input.text().strip()
        if txt:
            self.screen_ask_input.clear()
            self.add_chat_message("user", txt)
            self.command_submitted.emit(txt)

    # ------------------------------------------------------------------
    # Async Backend Fetchers (News, Apps, Memory, Settings)
    # ------------------------------------------------------------------

    def _fetch_json_async(self, tag: str, path: str, method: str = "GET"):
        url = f"{self._backend_url}{path}"

        def _worker():
            try:
                req = urllib.request.Request(url, method=method)
                with urllib.request.urlopen(req, timeout=4.0) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
                self._async_result.emit(tag, payload)
            except Exception as exc:
                self._async_result.emit(tag, {"status": "error", "error": str(exc)})

        threading.Thread(target=_worker, daemon=True).start()

    def refresh_news(self, category: Optional[str] = None):
        if category:
            self._news_category = category
        self.news_freshness_lbl.setText("Fetching...")
        self._fetch_json_async("news", f"/api/news?category={urllib.parse.quote(self._news_category)}&limit=8")

    def refresh_capabilities(self):
        self._fetch_json_async("apps", "/api/capabilities")

    def refresh_memory(self):
        q = self.mem_search.text().strip() if hasattr(self, "mem_search") else ""
        self._fetch_json_async("memory", f"/api/memory?q={urllib.parse.quote(q)}")

    def _forget_memory(self, key: str):
        self._fetch_json_async("memory_changed", f"/api/memory/{urllib.parse.quote(key)}", method="DELETE")

    def _clear_all_memories(self):
        self._fetch_json_async("memory_changed", "/api/memory/clear", method="POST")

    def refresh_settings(self):
        self._fetch_json_async("settings", "/api/settings/safe")

    def _on_async_data(self, tag: str, payload: Any):
        if not isinstance(payload, dict):
            return
        if tag == "news":
            items = payload.get("articles") or payload.get("stories") or []
            fresh = payload.get("freshness") or ("Live" if payload.get("is_live") else "Offline")
            self._render_news_items(items, freshness=str(fresh))
        elif tag == "apps":
            self._render_capabilities(payload.get("capabilities") or [])
        elif tag == "memory":
            self._render_memories(payload.get("items") or [])
        elif tag == "memory_changed":
            self.refresh_memory()
        elif tag == "settings":
            self._render_safe_settings(payload)

    def _clear_layout_items(self, lay: QVBoxLayout):
        while lay.count() > 1:
            item = lay.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

    def _render_news_items(self, items: List[Dict[str, Any]], freshness: str = "Live"):
        if not hasattr(self, "news_freshness_lbl"):
            return
        self.news_freshness_lbl.setText(freshness.capitalize())
        self._clear_layout_items(self.news_list_lay)
        if not items:
            lbl = QLabel("No headlines returned by live sources right now.")
            lbl.setProperty("class", "MutedText")
            self.news_list_lay.insertWidget(0, lbl)
            return
        for art in items[:8]:
            card = QFrame()
            card.setProperty("class", "SoftRow")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(10, 8, 10, 8)
            cl.setSpacing(4)
            title = QLabel(str(art.get("title", "")))
            title.setProperty("class", "BodyText")
            title.setWordWrap(True)
            cl.addWidget(title)
            meta_row = QHBoxLayout()
            src = QLabel(str(art.get("source", "")))
            src.setProperty("class", "MutedText")
            meta_row.addWidget(src)
            meta_row.addStretch()
            url = art.get("url") or art.get("link")
            if url:
                op = QPushButton("Open")
                op.setProperty("class", "SoftGhost")
                op.clicked.connect(lambda _c=False, u=str(url): QDesktopServices.openUrl(QUrl(u)))
                meta_row.addWidget(op)
            cl.addLayout(meta_row)
            self.news_list_lay.insertWidget(max(0, self.news_list_lay.count() - 1), card)

    def _render_task_steps(self, title: str, steps: List[Dict[str, Any]]):
        self.tasks_empty_lbl.hide()
        self._clear_layout_items(self.tasks_list_lay)
        hdr = QLabel(title)
        hdr.setStyleSheet("font-weight: 600;")
        self.tasks_list_lay.insertWidget(0, hdr)
        for idx, st in enumerate(steps):
            row = QFrame()
            row.setProperty("class", "SoftRow")
            rl = QHBoxLayout(row)
            rl.setContentsMargins(10, 7, 10, 7)
            name = st.get("description") or st.get("tool_name") or f"Step {idx + 1}"
            status = str(st.get("status", "pending")).lower()
            rl.addWidget(QLabel(f"{name}"), 1)
            st_lbl = QLabel(status.capitalize())
            st_lbl.setProperty("class", "MutedText")
            rl.addWidget(st_lbl)
            self.tasks_list_lay.insertWidget(max(0, self.tasks_list_lay.count() - 1), row)

    def _render_capabilities(self, caps: List[Dict[str, Any]]):
        while self.apps_list_lay.count():
            w = self.apps_list_lay.takeAt(0).widget()
            if w:
                w.deleteLater()
        for cap in caps:
            row = QFrame()
            row.setProperty("class", "SoftRow")
            rl = QHBoxLayout(row)
            rl.setContentsMargins(12, 10, 12, 10)
            col = QVBoxLayout()
            name = QLabel(str(cap.get("name", "")))
            name.setStyleSheet("font-weight: 600;")
            det = QLabel(str(cap.get("detail", "")))
            det.setProperty("class", "MutedText")
            col.addWidget(name)
            col.addWidget(det)
            rl.addLayout(col, 1)
            avail = bool(cap.get("available"))
            badge = QLabel("Ready" if avail else "Unavailable")
            badge.setStyleSheet("color: #A9D9C5; font-weight: 600;" if avail else "color: #E87C7C;")
            rl.addWidget(badge)
            self.apps_list_lay.addWidget(row)

    def _render_memories(self, items: List[Dict[str, Any]]):
        self._clear_layout_items(self.mem_list_lay)
        if not items:
            lbl = QLabel("No persistent memories stored.")
            lbl.setProperty("class", "MutedText")
            self.mem_list_lay.insertWidget(0, lbl)
            return
        for item in items:
            key = str(item.get("key", ""))
            val = str(item.get("value", ""))
            row = QFrame()
            row.setProperty("class", "SoftRow")
            rl = QHBoxLayout(row)
            rl.setContentsMargins(10, 8, 10, 8)
            txt = QLabel(f"{key}: {val}" if key and key != val else val)
            txt.setProperty("class", "BodyText")
            txt.setWordWrap(True)
            rl.addWidget(txt, 1)
            btn = QPushButton("Forget")
            btn.setProperty("class", "SoftGhost")
            btn.clicked.connect(lambda _c=False, k=key: self._forget_memory(k))
            rl.addWidget(btn)
            self.mem_list_lay.insertWidget(max(0, self.mem_list_lay.count() - 1), row)

    def _render_safe_settings(self, payload: Dict[str, Any]):
        if "startup_greeting_enabled" in payload:
            self.chk_greeting.blockSignals(True)
            self.chk_greeting.setChecked(bool(payload["startup_greeting_enabled"]))
            self.chk_greeting.blockSignals(False)
        op_mode = payload.get("operating_mode")
        if op_mode:
            idx = self.mode_combo.findData(op_mode)
            if idx >= 0:
                self.mode_combo.blockSignals(True)
                self.mode_combo.setCurrentIndex(idx)
                self.mode_combo.blockSignals(False)
        self.settings_info_lbl.setText(
            f"Microphone: {payload.get('microphone_name', 'Default')} ({payload.get('microphone_status', 'unknown')})  |  "
            f"Voice: {payload.get('tts_provider', 'edge')}  |  "
            f"Model provider: {payload.get('llm_provider', 'configured')}"
        )
