"""Background asyncio worker bridging ConversationEngine safely to the PySide6 UI thread."""

from __future__ import annotations

import asyncio
import threading
from typing import Any

from PySide6.QtCore import QObject, Signal

from spidy.intelligence.conversation import ConversationEngine


class ConversationWorker(QObject):
    """Runs ConversationEngine turns on a dedicated background thread so Qt never freezes."""

    request_started = Signal(str)
    response_ready = Signal(dict)
    request_failed = Signal(str)
    request_cancelled = Signal()

    def __init__(self, engine: ConversationEngine, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.engine = engine
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._active_future: asyncio.Future[Any] | None = None
        self._cancel_event: threading.Event | None = None
        self._ready = threading.Event()
        self._lock = threading.Lock()
        self._start_loop()

    def _start_loop(self) -> None:
        def _runner() -> None:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            self._loop = loop
            self._ready.set()
            try:
                loop.run_forever()
            finally:
                pending = asyncio.all_tasks(loop)
                for task in pending:
                    task.cancel()
                if pending:
                    loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                loop.close()

        self._thread = threading.Thread(target=_runner, name="spidy-conv-worker", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=5.0)

    def submit(self, text: str, session_id: str = "default") -> bool:
        """Queue a user message without blocking the Qt UI thread."""
        clean = (text or "").strip()
        if not clean or self._loop is None or self._loop.is_closed():
            return False
        with self._lock:
            if self._active_future is not None and not self._active_future.done():
                return False
            cancel_ev = threading.Event()
            self._cancel_event = cancel_ev
            self.request_started.emit(clean)
            fut = asyncio.run_coroutine_threadsafe(
                self._run_turn(clean, session_id, cancel_ev),
                self._loop,
            )
            self._active_future = fut
        return True

    async def _run_turn(
        self,
        text: str,
        session_id: str,
        cancel_ev: threading.Event,
    ) -> None:
        try:
            res = await self.engine.respond(
                text,
                session_id=session_id,
                cancel_check=cancel_ev.is_set,
            )
            if cancel_ev.is_set():
                self.request_cancelled.emit()
                return
            if res.ok:
                self.response_ready.emit(
                    {
                        "reply": res.reply,
                        "provider": res.provider,
                        "model": res.model,
                        "intent": res.intent,
                        "tools_used": [t.tool_name for t in res.tools_used],
                    }
                )
            else:
                self.request_failed.emit(res.error or res.reply or "Provider request failed.")
        except asyncio.CancelledError:
            self.request_cancelled.emit()
        except Exception as exc:
            self.request_failed.emit(f"{type(exc).__name__}: {exc}")
        finally:
            with self._lock:
                self._active_future = None
                self._cancel_event = None

    def cancel(self) -> bool:
        """Request cooperative cancellation of the active turn."""
        with self._lock:
            ev = self._cancel_event
            fut = self._active_future
            if ev is None:
                return False
            ev.set()
            if fut is not None and not fut.done():
                fut.cancel()
            return True

    def is_busy(self) -> bool:
        with self._lock:
            return self._active_future is not None and not self._active_future.done()

    def shutdown(self, timeout: float = 3.0) -> None:
        """Cancel any active task and stop the background event loop cleanly."""
        self.cancel()
        loop = self._loop
        if loop is not None and not loop.is_closed():
            loop.call_soon_threadsafe(loop.stop)
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=timeout)
