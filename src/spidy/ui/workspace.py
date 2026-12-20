"""Native PySide6 Developer Workspace window for SPIDY Desktop."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .character import SpidyCharacterWidget
from .theme import THEME
from .worker import ConversationWorker


class WorkspaceWindow(QWidget):
    """Unified native workspace with interactive conversation, tasks, and Google Hub state."""

    message_submitted = Signal(str)
    cancel_requested = Signal()

    def __init__(
        self,
        worker: ConversationWorker | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._worker = worker
        self.setWindowTitle("SPIDY Workspace")
        self.resize(820, 580)
        self.setStyleSheet(
            f"background: {THEME['bg_top']}; color: {THEME['text']}; font-family: 'Segoe UI';"
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(10)

        hdr = QHBoxLayout()
        self.avatar = SpidyCharacterWidget(self)
        self.avatar.setFixedSize(48, 48)
        hdr.addWidget(self.avatar)
        self.title_lbl = QLabel("SPIDY Desktop Companion")
        self.title_lbl.setStyleSheet("font-size: 18px; font-weight: 600;")
        hdr.addWidget(self.title_lbl)
        hdr.addStretch(1)
        self.provider_lbl = QLabel("Ready")
        self.provider_lbl.setStyleSheet(f"color: {THEME['text_muted']}; font-size: 12px;")
        hdr.addWidget(self.provider_lbl)
        self.mood_lbl = QLabel("Idle")
        self.mood_lbl.setStyleSheet(
            f"background: {THEME['recessed']}; border: 1px solid {THEME['border']}; "
            "border-radius: 10px; padding: 4px 10px; font-size: 12px;"
        )
        hdr.addWidget(self.mood_lbl)
        root.addLayout(hdr)

        self.google_status_lbl = QLabel("Google Accounts: not loaded")
        self.google_status_lbl.setStyleSheet(f"color: {THEME['text_sec']}; font-size: 12px;")
        root.addWidget(self.google_status_lbl)

        # Interactive conversation transcript
        self.chat_list = QListWidget()
        self.chat_list.setWordWrap(True)
        self.chat_list.setStyleSheet(
            f"background: {THEME['surface']}; border: 1px solid {THEME['border']}; "
            "border-radius: 8px; padding: 6px; font-size: 13px;"
        )
        root.addWidget(self.chat_list, 3)

        # Message input row
        input_row = QHBoxLayout()
        input_row.setSpacing(8)
        self.chat_input = QLineEdit()
        self.chat_input.setPlaceholderText("Ask SPIDY anything...")
        self.chat_input.setStyleSheet(
            f"background: {THEME['surface']}; border: 1px solid {THEME['border']}; "
            "border-radius: 6px; padding: 8px 10px; font-size: 13px;"
        )
        self.chat_input.returnPressed.connect(self._on_send_clicked)
        input_row.addWidget(self.chat_input, 1)

        self.send_btn = QPushButton("Send")
        self.send_btn.clicked.connect(self._on_send_clicked)
        input_row.addWidget(self.send_btn)

        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self._on_cancel_clicked)
        input_row.addWidget(self.cancel_btn)
        root.addLayout(input_row)

        # Task activity list
        act_lbl = QLabel("Task Activity")
        act_lbl.setStyleSheet(f"color: {THEME['text_sec']}; font-size: 12px; font-weight: 600;")
        root.addWidget(act_lbl)

        self.activity_list = QListWidget()
        self.activity_list.setMaximumHeight(110)
        self.activity_list.setStyleSheet(
            f"background: {THEME['surface']}; border: 1px solid {THEME['border']}; "
            "border-radius: 8px; padding: 4px; font-size: 12px;"
        )
        root.addWidget(self.activity_list, 1)

        footer = QHBoxLayout()
        footer.addStretch(1)
        self.close_btn = QPushButton("Hide")
        self.close_btn.clicked.connect(self.hide)
        footer.addWidget(self.close_btn)
        root.addLayout(footer)

        if self._worker is not None:
            self.attach_worker(self._worker)

    def attach_worker(self, worker: ConversationWorker) -> None:
        self._worker = worker
        worker.request_started.connect(self._on_request_started)
        worker.response_ready.connect(self._on_response_ready)
        worker.request_failed.connect(self._on_request_failed)
        worker.request_cancelled.connect(self._on_request_cancelled)

    def load_messages(self, rows: list[dict[str, Any]]) -> None:
        self.chat_list.clear()
        for r in rows:
            role = "You" if r.get("role") == "user" else "SPIDY"
            self.chat_list.addItem(f"{role}: {r.get('content', '')}")
        self.chat_list.scrollToBottom()

    def _on_send_clicked(self) -> None:
        text = self.chat_input.text().strip()
        if not text:
            return
        if self._worker is not None and self._worker.is_busy():
            return
        self.chat_input.clear()
        self.message_submitted.emit(text)
        if self._worker is not None:
            self._worker.submit(text)

    def _on_cancel_clicked(self) -> None:
        self.cancel_requested.emit()
        if self._worker is not None:
            self._worker.cancel()

    def _on_request_started(self, user_text: str) -> None:
        self.chat_list.addItem(f"You: {user_text}")
        self.chat_list.scrollToBottom()
        self.provider_lbl.setText("Thinking...")
        self.send_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)

    def _on_response_ready(self, payload: dict[str, Any]) -> None:
        reply = str(payload.get("reply") or "")
        provider = str(payload.get("provider") or "")
        model = str(payload.get("model") or "")
        self.chat_list.addItem(f"SPIDY: {reply}")
        self.chat_list.scrollToBottom()
        self.provider_lbl.setText(f"{provider} · {model}".strip(" ·") or "Completed")
        self.send_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)

    def _on_request_failed(self, error_text: str) -> None:
        self.chat_list.addItem(f"Error: {error_text}")
        self.chat_list.scrollToBottom()
        self.provider_lbl.setText("Error")
        self.send_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)

    def _on_request_cancelled(self) -> None:
        self.chat_list.addItem("Cancelled.")
        self.chat_list.scrollToBottom()
        self.provider_lbl.setText("Cancelled")
        self.send_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)

    def set_mood(self, mood: str, reason: str = "") -> None:
        self.avatar.set_mood(mood)
        label = mood.capitalize() + (f" · {reason}" if reason else "")
        self.mood_lbl.setText(label)

    def set_google_summary(self, status: dict[str, Any]) -> None:
        oauth = status.get("oauth_client") or {}
        if not oauth.get("configured"):
            self.google_status_lbl.setText(
                "Google Accounts: OAuth setup needed (see docs/google-setup.md)"
            )
        else:
            count = int(status.get("connected_count") or 0)
            src = oauth.get("source", "")
            self.google_status_lbl.setText(
                f"Google Accounts: {count} connected (OAuth ready via {src})"
            )

    def push_task_progress(self, payload: dict[str, Any]) -> None:
        tid = payload.get("task_id", "")
        st = payload.get("status", "")
        pct = int(float(payload.get("progress") or 0.0) * 100)
        obj = payload.get("objective", "")
        self.activity_list.addItem(f"[{tid}] {st} ({pct}%) — {obj}")
        self.activity_list.scrollToBottom()
