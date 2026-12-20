"""Phase 5 tests: interactive conversation UI, persistence, worker lifecycle, and cancellation."""

from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path
from typing import Any

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from spidy.core.events import EventBus
from spidy.core.state import AppState
from spidy.intelligence import ConversationEngine, LLMResponse, ProviderRouter
from spidy.memory import MemoryService
from spidy.persistence import ConversationRepository, Database
from spidy.tools import ToolRegistry, register_core_tools
from spidy.ui import ConversationWorker, WorkspaceWindow


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])  # type: ignore[return-value]


class _FakeProvider:
    def __init__(self, responses: list[LLMResponse], delay: float = 0.0) -> None:
        self.name = "FakeLLM"
        self._responses = list(responses)
        self._delay = delay
        self.calls = 0

    def is_configured(self) -> bool:
        return True

    async def generate(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int = 512,
        temperature: float = 0.3,
    ) -> LLMResponse:
        if self._delay > 0:
            await asyncio.sleep(self._delay)
        idx = min(self.calls, len(self._responses) - 1)
        self.calls += 1
        return self._responses[idx]


def _wait_until(app: QApplication, predicate, timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    app.processEvents()
    return predicate()


def test_interactive_conversation_persistence_and_provider_error(tmp_path: Path):
    app = _app()
    db = Database(tmp_path / "spidy.db")
    db.initialize()
    mem = MemoryService(db)
    hist = ConversationRepository(db)
    tools = ToolRegistry()
    register_core_tools(tools, mem)

    ok_provider = _FakeProvider(
        [
            LLMResponse(
                ok=True,
                text="Hello from SPIDY.",
                provider="FakeLLM",
                model="test-model",
            )
        ],
        delay=0.05,
    )
    engine = ConversationEngine(
        ProviderRouter([ok_provider]),
        mem,
        tools,
        event_bus=EventBus(),
        state=AppState(),
        history_repo=hist,
    )
    worker = ConversationWorker(engine)
    win = WorkspaceWindow(worker=worker)

    try:
        win.chat_input.setText("Hi SPIDY")
        win._on_send_clicked()
        # Non-blocking: UI enters busy state immediately
        assert not win.send_btn.isEnabled()
        assert win.cancel_btn.isEnabled()

        assert _wait_until(app, lambda: win.chat_list.count() >= 2)
        assert "You: Hi SPIDY" in win.chat_list.item(0).text()
        assert "SPIDY: Hello from SPIDY." in win.chat_list.item(1).text()
        assert "FakeLLM" in win.provider_lbl.text()
        assert win.send_btn.isEnabled()
        assert not win.cancel_btn.isEnabled()

        # History survives restart & redacts secrets
        hist.append("user", "key is sk-1234567890abcdefghijklmnop")
        engine2 = ConversationEngine(
            ProviderRouter([ok_provider]),
            mem,
            tools,
            history_repo=hist,
        )
        loaded = engine2.load_history()
        assert len(loaded) == 3
        assert "sk-123456" not in loaded[-1]["content"]
        assert "[REDACTED]" in loaded[-1]["content"]

        # Provider failure surfaces honestly in UI
        fail_engine = ConversationEngine(
            ProviderRouter([_FakeProvider([LLMResponse(ok=False, error="HTTP 429 quota")])]),
            mem,
            tools,
        )
        fail_worker = ConversationWorker(fail_engine)
        fail_win = WorkspaceWindow(worker=fail_worker)
        try:
            fail_win.chat_input.setText("Test error")
            fail_win._on_send_clicked()
            assert _wait_until(app, lambda: fail_win.chat_list.count() >= 2)
            assert "Error:" in fail_win.chat_list.item(1).text()
            assert "429" in fail_win.chat_list.item(1).text()
            assert fail_win.provider_lbl.text() == "Error"
            assert fail_win.send_btn.isEnabled()
        finally:
            fail_worker.shutdown()
            fail_win.close()
    finally:
        worker.shutdown()
        win.close()


def test_conversation_worker_cancellation_and_shutdown(tmp_path: Path):
    app = _app()
    db = Database(tmp_path / "spidy.db")
    db.initialize()
    mem = MemoryService(db)
    tools = ToolRegistry()
    register_core_tools(tools, mem)

    slow_provider = _FakeProvider(
        [LLMResponse(ok=True, text="Too late", provider="FakeLLM", model="slow")],
        delay=1.5,
    )
    engine = ConversationEngine(ProviderRouter([slow_provider]), mem, tools)
    worker = ConversationWorker(engine)
    win = WorkspaceWindow(worker=worker)

    try:
        win.chat_input.setText("Slow question")
        win._on_send_clicked()
        assert win.cancel_btn.isEnabled()
        win._on_cancel_clicked()
        assert _wait_until(app, lambda: win.provider_lbl.text() == "Cancelled", timeout=2.0)
        assert win.send_btn.isEnabled()
        assert not win.cancel_btn.isEnabled()
    finally:
        worker.shutdown()
        win.close()
