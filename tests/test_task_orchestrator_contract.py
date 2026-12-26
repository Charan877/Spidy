"""Minimal regression tests for SPIDY_VOICE TaskOrchestrator legal transitions."""

from __future__ import annotations

from task_orchestrator import LEGAL_TRANSITIONS, TaskStatus


def test_terminal_states_forbid_all_outgoing_transitions() -> None:
    for terminal in ("SUCCEEDED", "SUCCESS", "FAILED", "CANCELLED", "PARTIAL"):
        assert LEGAL_TRANSITIONS[terminal] == set()


def test_task_status_terminal_classification() -> None:
    assert TaskStatus.SUCCEEDED.is_terminal() is True
    assert TaskStatus.FAILED.is_terminal() is True
    assert TaskStatus.CANCELLED.is_terminal() is True
    assert TaskStatus.RUNNING.is_active() is True
    assert TaskStatus.PLANNING.is_active() is True
