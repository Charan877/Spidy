"""Native PySide6 Developer Workspace window for SPIDY Desktop."""

from __future__ import annotations

from typing import Any, Dict

from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .character import SpidyCharacterWidget
from .theme import THEME


class WorkspaceWindow(QWidget):
    """Unified native workspace showing companion status, tasks, memory, and Google Hub state."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("SPIDY Workspace")
        self.resize(780, 520)
        self.setStyleSheet(
            f"background: {THEME['bg_top']}; color: {THEME['text']}; font-family: 'Segoe UI';"
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(12)

        hdr = QHBoxLayout()
        self.avatar = SpidyCharacterWidget(self)
        self.avatar.setFixedSize(48, 48)
        hdr.addWidget(self.avatar)
        self.title_lbl = QLabel("SPIDY Desktop Companion")
        self.title_lbl.setStyleSheet("font-size: 18px; font-weight: 600;")
        hdr.addWidget(self.title_lbl)
        hdr.addStretch(1)
        self.mood_lbl = QLabel("Idle")
        self.mood_lbl.setStyleSheet(
            f"background: {THEME['recessed']}; border: 1px solid {THEME['border']}; "
            "border-radius: 10px; padding: 4px 10px; font-size: 12px;"
        )
        hdr.addWidget(self.mood_lbl)
        root.addLayout(hdr)

        self.google_status_lbl = QLabel("Google Accounts: not loaded")
        self.google_status_lbl.setStyleSheet(f"color: {THEME['text_sec']}; font-size: 13px;")
        root.addWidget(self.google_status_lbl)

        self.activity_list = QListWidget()
        self.activity_list.setStyleSheet(
            f"background: {THEME['surface']}; border: 1px solid {THEME['border']}; border-radius: 8px; padding: 6px;"
        )
        root.addWidget(self.activity_list, 1)

        footer = QHBoxLayout()
        footer.addStretch(1)
        self.close_btn = QPushButton("Hide")
        self.close_btn.clicked.connect(self.hide)
        footer.addWidget(self.close_btn)
        root.addLayout(footer)

    def set_mood(self, mood: str, reason: str = "") -> None:
        self.avatar.set_mood(mood)
        label = mood.capitalize() + (f" · {reason}" if reason else "")
        self.mood_lbl.setText(label)

    def set_google_summary(self, status: Dict[str, Any]) -> None:
        oauth = status.get("oauth_client") or {}
        if not oauth.get("configured"):
            self.google_status_lbl.setText("Google Accounts: OAuth setup needed (see docs/google-setup.md)")
        else:
            count = int(status.get("connected_count") or 0)
            self.google_status_lbl.setText(f"Google Accounts: {count} connected (OAuth ready via {oauth.get('source', '')})")

    def push_task_progress(self, payload: Dict[str, Any]) -> None:
        tid = payload.get("task_id", "")
        st = payload.get("status", "")
        pct = int(float(payload.get("progress") or 0.0) * 100)
        self.activity_list.addItem(f"[{tid}] {st} ({pct}%) — {payload.get('objective', '')}")
        self.activity_list.scrollToBottom()
