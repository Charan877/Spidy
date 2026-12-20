"""Deterministic lightweight intent classifier to route chat vs tool-calling turns."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class IntentKind(StrEnum):
    CHAT = "chat"
    MEMORY_RECALL = "memory_recall"
    SYSTEM_QUERY = "system_query"
    LIVE_INFO = "live_info"
    TASK = "task"


@dataclass(frozen=True)
class IntentResult:
    kind: IntentKind
    needs_tools: bool
    needs_memory_context: bool


_MEMORY_CUES = (
    "remember",
    "what did we",
    "what did i",
    "yesterday",
    "last week",
    "earlier",
    "my preference",
    "what is my",
    "do you recall",
    "did we decide",
)
_SYSTEM_CUES = (
    "cpu",
    "ram",
    "memory usage",
    "disk",
    "storage",
    "battery",
    "what time",
    "what day",
    "today's date",
    "todays date",
    "current date",
    "system status",
)
_LIVE_CUES = (
    "latest",
    "news",
    "today",
    "current",
    "standings",
    "score",
    "weather",
    "price",
    "stock",
    "release",
    "who won",
    "search",
)
_TASK_CUES = (
    "open ",
    "launch ",
    "create ",
    "run ",
    "check my",
    "find my",
    "schedule ",
    "send ",
    "summarize my",
    "list my",
    "set ",
    "update ",
    "delete ",
)


def classify_intent(text: str) -> IntentResult:
    low = (text or "").strip().lower()
    if not low:
        return IntentResult(IntentKind.CHAT, needs_tools=False, needs_memory_context=False)
    if any(c in low for c in _MEMORY_CUES):
        return IntentResult(IntentKind.MEMORY_RECALL, needs_tools=True, needs_memory_context=True)
    if any(c in low for c in _SYSTEM_CUES):
        return IntentResult(IntentKind.SYSTEM_QUERY, needs_tools=True, needs_memory_context=False)
    if any(c in low for c in _TASK_CUES):
        return IntentResult(IntentKind.TASK, needs_tools=True, needs_memory_context=True)
    if any(c in low for c in _LIVE_CUES):
        return IntentResult(IntentKind.LIVE_INFO, needs_tools=True, needs_memory_context=False)
    return IntentResult(IntentKind.CHAT, needs_tools=False, needs_memory_context=True)
