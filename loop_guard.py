"""SPIDY 5.0 — Unified Action Reliability: Multi-Signal LoopGuard Engine.

Adapted from Windows-Use (Jeomon/Windows-Use, Apache-2.0).
Provides multi-signal in-loop protection for autonomous desktop operations:
1. Action Repetition Detection: Hashes (tool_name, params) to catch infinite retries.
   - 3 consecutive: Injects observational notice.
   - 5 consecutive: Injects strong redirection directive.
   - 8 consecutive: Hard abort (prevents runaway resource consumption).
2. UI Stagnation Detection: Hashes (focused_hwnd, window_title, pid).
   - Detects when an action completes at the OS level but produces zero detectable change.
3. Cyclic Oscillation Detection: Tracks sliding-window desktop states to detect
   alternating state loops (A -> B -> A -> B).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple


class LoopGuardAbortError(Exception):
    """Raised when an autonomous action loop hits the fatal repetition threshold."""
    pass


@dataclass(frozen=True)
class LoopGuardDecision:
    """Decision emitted by LoopGuard before or after an action."""
    allow_execution: bool
    is_stagnant: bool
    is_cycling: bool
    consecutive_repetitions: int
    system_prompt_injection: Optional[str] = None
    action_hash: Optional[str] = None
    state_hash: Optional[str] = None


class LoopGuard:
    """Multi-signal execution monitor for autonomous desktop operator loops."""

    # Default actions intended to mutate the desktop UI state
    DEFAULT_STATE_CHANGING_ACTIONS = {
        "open_application", "open_chrome", "open_edge", "close_application",
        "focus_application", "focus_window", "mouse_click", "mouse_double_click",
        "key_combination", "type_text", "press_key", "lock_screen",
    }

    def __init__(
        self,
        warn_threshold: int = 3,
        strong_warn_threshold: int = 5,
        abort_threshold: int = 8,
    ):
        self.warn_threshold = warn_threshold
        self.strong_warn_threshold = strong_warn_threshold
        self.abort_threshold = abort_threshold

        self._action_hashes: List[str] = []
        self._state_hashes: List[str] = []
        self._consecutive_repetitions = 0
        self._pre_action_state_hash: Optional[str] = None

    def _hash_action(self, tool_name: str, params: Dict[str, Any]) -> str:
        """Computes deterministic SHA-256 hash of tool and sorted parameters."""
        serialized = json.dumps({"tool": tool_name, "params": params or {}}, sort_keys=True)
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()

    def _hash_ui_state(
        self,
        focused_hwnd: Optional[int],
        window_title: Optional[str],
        active_pid: Optional[int] = None,
    ) -> str:
        """Computes deterministic SHA-256 hash of active desktop state."""
        raw = f"{focused_hwnd or 0}:{window_title or ''}:{active_pid or 0}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def evaluate_pre_action(
        self,
        tool_name: str,
        params: Dict[str, Any],
        current_hwnd: Optional[int] = None,
        current_title: Optional[str] = None,
        current_pid: Optional[int] = None,
    ) -> LoopGuardDecision:
        """Evaluates whether the proposed action is entering an infinite repetition loop."""
        action_hash = self._hash_action(tool_name, params)
        if current_hwnd is not None or current_title is not None:
            self._pre_action_state_hash = self._hash_ui_state(current_hwnd, current_title, current_pid)

        if self._action_hashes and self._action_hashes[-1] == action_hash:
            self._consecutive_repetitions += 1
        else:
            self._consecutive_repetitions = 1

        self._action_hashes.append(action_hash)

        # Fatal repetition threshold (Abort)
        if self._consecutive_repetitions >= self.abort_threshold:
            return LoopGuardDecision(
                allow_execution=False,
                is_stagnant=False,
                is_cycling=False,
                consecutive_repetitions=self._consecutive_repetitions,
                action_hash=action_hash,
                system_prompt_injection=(
                    f"FATAL: Action '{tool_name}' repeated {self._consecutive_repetitions} times without progress. "
                    "Execution halted to protect system resources. Explain the block to the user."
                ),
            )

        # Strong redirection threshold
        if self._consecutive_repetitions >= self.strong_warn_threshold:
            return LoopGuardDecision(
                allow_execution=True,
                is_stagnant=False,
                is_cycling=False,
                consecutive_repetitions=self._consecutive_repetitions,
                action_hash=action_hash,
                system_prompt_injection=(
                    f"CRITICAL DIRECTIVE: You have attempted action '{tool_name}' {self._consecutive_repetitions} times consecutively. "
                    "Your current strategy is NOT working. Switch to an alternative action or ask for user clarification."
                ),
            )

        # First warning threshold
        if self._consecutive_repetitions >= self.warn_threshold:
            return LoopGuardDecision(
                allow_execution=True,
                is_stagnant=False,
                is_cycling=False,
                consecutive_repetitions=self._consecutive_repetitions,
                action_hash=action_hash,
                system_prompt_injection=(
                    f"NOTICE: Action '{tool_name}' was just attempted. Verify whether the target state changed before retrying."
                ),
            )

        return LoopGuardDecision(
            allow_execution=True,
            is_stagnant=False,
            is_cycling=False,
            consecutive_repetitions=self._consecutive_repetitions,
            action_hash=action_hash,
        )

    def evaluate_post_action(
        self,
        focused_hwnd: Optional[int],
        window_title: Optional[str],
        active_pid: Optional[int] = None,
        is_state_changing: bool = True,
    ) -> LoopGuardDecision:
        """Detects UI stagnation (action ran, but desktop did not mutate) and cyclic oscillation."""
        state_hash = self._hash_ui_state(focused_hwnd, window_title, active_pid)

        # 1. Stagnation Detection: Did the desktop state mutate after a state-changing action?
        is_stagnant = False
        if is_state_changing and self._pre_action_state_hash is not None:
            if state_hash == self._pre_action_state_hash:
                is_stagnant = True

        # 2. Cyclic Oscillation Detection: Are we bouncing between states (A -> B -> A)?
        is_cycling = False
        if len(self._state_hashes) >= 2 and self._state_hashes[-2] == state_hash and self._state_hashes[-1] != state_hash:
            is_cycling = True

        self._state_hashes.append(state_hash)

        warning_injection = None
        if is_stagnant:
            warning_injection = (
                "[System Stagnation Warning]: The previous action produced NO detectable change in the active window or UI state. "
                "The target application may have dropped the input or failed to launch. Do not assume success."
            )
        elif is_cycling:
            warning_injection = (
                "[System Cycle Warning]: Detected cyclic state oscillation between two desktop views. "
                "Break this loop by re-evaluating the current active window or concluding."
            )

        return LoopGuardDecision(
            allow_execution=True,
            is_stagnant=is_stagnant,
            is_cycling=is_cycling,
            consecutive_repetitions=self._consecutive_repetitions,
            state_hash=state_hash,
            system_prompt_injection=warning_injection,
        )

    def reset(self):
        """Clears all tracking history for a fresh autonomous session."""
        self._action_hashes.clear()
        self._state_hashes.clear()
        self._consecutive_repetitions = 0
        self._pre_action_state_hash = None
