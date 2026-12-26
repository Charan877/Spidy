"""SPIDY 5.0 — Unified Action Reliability: Execution State Machine.

Maintains strict, unambiguous execution lifecycles for desktop AI operator actions:
1. REQUESTED: The user or agent planned an intentional action.
2. ATTEMPTED: Arguments and preconditions prepared; about to dispatch to OS.
3. EXECUTED: Low-level API or OS command fired.
4. VERIFIED: Ground-truth empirical evidence collected proving real-world mutation.
5. COMPLETED: High-level goal fulfilled using verified observation.
6. FAILED: Action could not be executed or failed verification.

States must NEVER be falsely conflated. An action cannot transition to COMPLETED
without an empirical VERIFIED state.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Set


class ExecutionState(str, Enum):
    REQUESTED = "REQUESTED"
    ATTEMPTED = "ATTEMPTED"
    EXECUTED = "EXECUTED"
    VERIFIED = "VERIFIED"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class InvalidStateTransitionError(Exception):
    """Raised when an illegal action lifecycle transition is attempted."""
    pass


@dataclass
class ActionEvidence:
    """Empirical ground-truth evidence captured to verify action outcome."""
    evidence_type: str  # e.g., "window_visible", "process_running", "system_state", "terminal_output"
    hwnd: Optional[int] = None
    process_name: Optional[str] = None
    pid: Optional[int] = None
    window_title: Optional[str] = None
    timestamp: float = field(default_factory=time.time)
    details: Dict[str, Any] = field(default_factory=dict)
    verified: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "evidence_type": self.evidence_type,
            "hwnd": self.hwnd,
            "process_name": self.process_name,
            "pid": self.pid,
            "window_title": self.window_title,
            "timestamp": self.timestamp,
            "details": self.details,
            "verified": self.verified,
        }


@dataclass
class ActionRecord:
    """Canonical audit record for an autonomous action."""
    action_id: str
    tool_name: str
    arguments: Dict[str, Any]
    state: ExecutionState = ExecutionState.REQUESTED
    evidence: Optional[ActionEvidence] = None
    error_message: Optional[str] = None
    start_time: float = field(default_factory=time.time)
    end_time: Optional[float] = None
    state_history: List[ExecutionState] = field(default_factory=list)

    def __post_init__(self):
        if not self.state_history:
            self.state_history.append(self.state)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "action_id": self.action_id,
            "tool_name": self.tool_name,
            "arguments": self.arguments,
            "state": self.state.value,
            "evidence": self.evidence.to_dict() if self.evidence else None,
            "error_message": self.error_message,
            "start_time": self.start_time,
            "end_time": self.end_time,
            "state_history": [s.value for s in self.state_history],
        }


class StateTransitionGuard:
    """Enforces valid lifecycle transitions and prevents false success claims."""

    # Explicit legal transitions
    LEGAL_TRANSITIONS: Dict[ExecutionState, Set[ExecutionState]] = {
        ExecutionState.REQUESTED: {ExecutionState.ATTEMPTED, ExecutionState.FAILED},
        ExecutionState.ATTEMPTED: {ExecutionState.EXECUTED, ExecutionState.FAILED},
        ExecutionState.EXECUTED: {ExecutionState.VERIFIED, ExecutionState.FAILED},
        ExecutionState.VERIFIED: {ExecutionState.COMPLETED, ExecutionState.FAILED},
        ExecutionState.COMPLETED: set(),  # Terminal state
        ExecutionState.FAILED: {ExecutionState.ATTEMPTED},  # Allows bounded recovery retry
    }

    @classmethod
    def transition(
        cls,
        record: ActionRecord,
        target_state: ExecutionState,
        evidence: Optional[ActionEvidence] = None,
        error_message: Optional[str] = None,
    ) -> ActionRecord:
        """Transitions an action record to a new state with strict validation."""
        current_state = record.state
        allowed_targets = cls.LEGAL_TRANSITIONS.get(current_state, set())

        if target_state not in allowed_targets:
            raise InvalidStateTransitionError(
                f"Illegal action transition from {current_state.value} to {target_state.value}. "
                f"Legal next states: {[s.value for s in allowed_targets]}."
            )

        # Transitioning to VERIFIED requires non-null, valid evidence
        if target_state == ExecutionState.VERIFIED:
            if evidence is None or not evidence.verified:
                raise InvalidStateTransitionError(
                    "Cannot transition to VERIFIED without verified ActionEvidence."
                )
            record.evidence = evidence

        # Transitioning to COMPLETED requires prior verification
        if target_state == ExecutionState.COMPLETED:
            if record.evidence is None or not record.evidence.verified:
                raise InvalidStateTransitionError(
                    "Cannot transition to COMPLETED without verified empirical evidence."
                )

        if target_state == ExecutionState.FAILED:
            record.error_message = error_message or "Action failed execution or verification"
            record.end_time = time.time()

        if target_state == ExecutionState.COMPLETED:
            record.end_time = time.time()

        record.state = target_state
        record.state_history.append(target_state)
        return record
