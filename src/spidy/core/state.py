"""Authoritative runtime state snapshot for SPIDY Desktop."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Dict


class CompanionMood(str, Enum):
    IDLE = "idle"
    LISTENING = "listening"
    THINKING = "thinking"
    SPEAKING = "speaking"
    WORKING = "working"
    HAPPY = "happy"
    CONFUSED = "confused"
    ALERT = "alert"
    OFFLINE = "offline"


@dataclass(frozen=True)
class StateSnapshot:
    mood: CompanionMood = CompanionMood.IDLE
    active_task_count: int = 0
    mic_active: bool = False
    connected_google_accounts: int = 0
    computer_control_ready: bool = False
    updated_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, object]:
        return {
            "mood": self.mood.value,
            "active_task_count": self.active_task_count,
            "mic_active": self.mic_active,
            "connected_google_accounts": self.connected_google_accounts,
            "computer_control_ready": self.computer_control_ready,
            "updated_at": self.updated_at,
        }


class AppState:
    """Thread-safe holder for SPIDY's current immutable StateSnapshot."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._snapshot = StateSnapshot()

    def snapshot(self) -> StateSnapshot:
        with self._lock:
            return self._snapshot

    def update(self, **changes: object) -> StateSnapshot:
        with self._lock:
            self._snapshot = replace(self._snapshot, updated_at=time.time(), **changes)  # type: ignore[arg-type]
            return self._snapshot
