"""Qt signal bridge connecting SPIDY's thread-safe EventBus to the PySide6 UI thread."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from spidy.core.events import Event, EventBus


class UIBridge(QObject):
    mood_changed = Signal(str, str)
    task_progress = Signal(dict)

    def __init__(self, event_bus: EventBus, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._unsubs = [
            event_bus.subscribe("companion.mood", self._on_mood),
            event_bus.subscribe("task.progress", self._on_task_progress),
        ]

    def _on_mood(self, event: Event) -> None:
        self.mood_changed.emit(
            str(event.payload.get("mood") or "idle"),
            str(event.payload.get("reason") or ""),
        )

    def _on_task_progress(self, event: Event) -> None:
        self.task_progress.emit(dict(event.payload))

    def close(self) -> None:
        for fn in self._unsubs:
            fn()
        self._unsubs.clear()
