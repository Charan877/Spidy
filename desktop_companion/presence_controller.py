"""
SPIDY 2.1 — Companion Presence Controller
==========================================
Dedicated local presence loop governing SPIDY's living desktop state:
- Zero LLM overhead
- Continuous evaluation of user input, foreground workspace, and voice interaction
- Organic 15–20 second curiosity peek timing (randomized with cooldowns)
- Smart work/typing suppression
- Immediate caught-peeking interruption
- NO automatic sleep/rest state during ordinary silence — companion stays alive!
"""

from enum import Enum
import random
import time
from typing import Any, Callable, Dict, Optional, Tuple

from desktop_companion.desktop_awareness import DesktopAwareness, DesktopContextState
from desktop_companion.protocol import AgentState
from runtime_identity import telemetry


class PresenceState(str, Enum):
    """Authoritative living presence states for SPIDY."""
    DORMANT = "DORMANT"
    COMPANION_IDLE = "COMPANION_IDLE"
    COMPANION_CURIOSITY = "COMPANION_CURIOSITY"
    PEEKING = "PEEKING"
    ACTIVE = "ACTIVE"


class CompanionPresenceController:
    """
    Manages companion presence, autonomous micro-reactions, and organic curiosity peeks.
    Runs locally on the client tick loop without any LLM calls.
    """

    def __init__(
        self,
        desktop_awareness: Optional[DesktopAwareness] = None,
        on_peek_trigger: Optional[Callable[[str], Any]] = None,
        on_caught_peeking: Optional[Callable[[], Any]] = None,
    ):
        self.awareness = desktop_awareness or DesktopAwareness()
        self.on_peek_trigger = on_peek_trigger
        self.on_caught_peeking = on_caught_peeking

        self.current_state: PresenceState = PresenceState.COMPANION_IDLE
        self._last_speech_or_command_time: float = time.time()
        self._last_peek_completion_time: float = 0.0
        self._is_peeking: bool = False
        self._peek_start_time: float = 0.0
        self._peek_duration: float = 1.8  # ~1.8s duration for a full peek cycle

        # Schedule next organic peek: 15–20 seconds from now
        self._next_peek_delay: float = random.uniform(15.2, 19.8)
        self._next_peek_time: float = time.time() + self._next_peek_delay

        # Cooldown between peeks (min 14s after a peek completes before next peek is eligible)
        self._peek_cooldown_sec: float = 14.0

        # Micro-reactions (blinks, glances) timer
        self._next_micro_reaction_time: float = time.time() + random.uniform(4.0, 9.0)

        # External state tracking
        self._agent_state: AgentState = AgentState.IDLE
        self._is_user_busy: bool = False
        self._is_typing_suppressed: bool = False
        self._is_fullscreen: bool = False
        self._permission_active: bool = False
        self._last_suppressed_log_time: float = 0.0

    @property
    def is_peeking(self) -> bool:
        return self._is_peeking

    def notify_user_interaction(self):
        """Called whenever user speaks, clicks, or issues a command."""
        now = time.time()
        self._last_speech_or_command_time = now

        # Caught peeking check
        if self._is_peeking:
            self._handle_caught_peeking()

        # Reschedule next organic peek
        self._next_peek_delay = random.uniform(15.2, 19.8)
        self._next_peek_time = now + self._next_peek_delay

    def notify_agent_state(self, state: Any):
        """Syncs backend agent state into presence evaluation."""
        if isinstance(state, str):
            state = AgentState.from_str(state)
        prev_state = self._agent_state
        self._agent_state = state
        active_states = (
            AgentState.LISTENING,
            AgentState.THINKING,
            AgentState.WORKING,
            AgentState.SPEAKING,
            AgentState.WAITING_FOR_PERMISSION,
        )
        if state in active_states:
            if self._is_peeking:
                self._handle_caught_peeking()
            self.current_state = PresenceState.ACTIVE
            self._last_speech_or_command_time = time.time()
        elif state == AgentState.DISCONNECTED:
            self.current_state = PresenceState.DORMANT
        else:
            if prev_state in active_states:
                now = time.time()
                self._last_speech_or_command_time = now
                self._next_peek_delay = random.uniform(15.2, 19.8)
                self._next_peek_time = max(self._next_peek_time, now + self._next_peek_delay)
            if not self._is_peeking:
                self.current_state = PresenceState.COMPANION_IDLE

    def set_permission_active(self, active: bool):
        self._permission_active = active
        if active and self._is_peeking:
            self._cancel_peek()

    def set_typing_suppressed(self, suppressed: bool):
        self._is_typing_suppressed = suppressed

    def _handle_caught_peeking(self):
        """Instant micro-reaction: User catches SPIDY peeking."""
        if not self._is_peeking:
            return
        now = time.time()
        self._is_peeking = False
        self._last_peek_completion_time = now
        self._next_peek_delay = random.uniform(15.2, 19.8)
        self._next_peek_time = now + self._next_peek_delay
        self.current_state = PresenceState.ACTIVE
        telemetry.log("USER_INTERRUPT_CONFIRMED", {"context": "caught_peeking"})
        if self.on_caught_peeking:
            try:
                self.on_caught_peeking()
            except Exception:
                pass

    def should_peek(self) -> bool:
        """Query if conditions are met for an idle curiosity peek."""
        now = time.time()
        inactivity_sec = now - self._last_speech_or_command_time
        time_since_last_peek = now - self._last_peek_completion_time
        return bool(
            not self._is_peeking
            and inactivity_sec >= 15.0
            and now >= self._next_peek_time
            and time_since_last_peek >= self._peek_cooldown_sec
            and not self._is_user_busy
            and not self._permission_active
        )

    def _cancel_peek(self):
        if not self._is_peeking:
            return
        now = time.time()
        self._is_peeking = False
        self._last_peek_completion_time = now
        self._next_peek_delay = random.uniform(15.2, 19.8)
        self._next_peek_time = now + self._next_peek_delay
        self.current_state = PresenceState.COMPANION_IDLE
        telemetry.log("PEEK_COMPLETED", {"reason": "cancelled"})

    def tick(self, dt: float = 0.016, is_user_typing: bool = False) -> Dict[str, Any]:
        """
        Continuous local tick evaluated at 60 FPS.
        Decides presence state, peek emergence, and non-distracting visual life.
        """
        now = time.time()
        ctx = self.awareness.poll_context()

        # Evaluate user activity
        self._is_user_busy = is_user_typing or ctx.is_user_typing or self._is_typing_suppressed

        # If peeking is active, monitor progression and natural retreat
        if self._is_peeking:
            elapsed = now - self._peek_start_time
            if elapsed >= self._peek_duration:
                self._is_peeking = False
                self.current_state = PresenceState.COMPANION_IDLE
                self._last_peek_completion_time = now
                # Schedule next organic peek 15-20s after completion
                self._next_peek_delay = random.uniform(15.2, 19.8)
                self._next_peek_time = now + self._next_peek_delay
                telemetry.log("PEEK_COMPLETED", {"duration": round(elapsed, 2)})
            return {
                "state": PresenceState.PEEKING,
                "is_peeking": True,
                "elapsed": elapsed,
            }

        # If agent is busy or active, presence is ACTIVE
        if self._agent_state in (
            AgentState.LISTENING,
            AgentState.THINKING,
            AgentState.WORKING,
            AgentState.SPEAKING,
            AgentState.WAITING_FOR_PERMISSION,
        ) or self._permission_active:
            self.current_state = PresenceState.ACTIVE
            return {"state": PresenceState.ACTIVE, "is_peeking": False}

        # Normal companion idle state
        self.current_state = PresenceState.COMPANION_IDLE

        # Delay peek if user is typing or busy
        if self._is_user_busy:
            self._next_peek_time = max(self._next_peek_time, now + 10.0)
            if (now - self._last_suppressed_log_time) >= 5.0:
                self._last_suppressed_log_time = now
                telemetry.log("PEEK_SUPPRESSED", {"reason": "user_typing"})
            return {"state": PresenceState.COMPANION_IDLE, "is_peeking": False}

        # Inactivity duration
        inactivity_sec = now - self._last_speech_or_command_time

        # Check organic peek condition:
        # 1. conversational inactivity >= 15.0 seconds
        # 2. current time >= scheduled randomized peek time
        # 3. at least 14s passed since previous peek completed
        # 4. user is not actively typing/busy
        time_since_last_peek = now - self._last_peek_completion_time
        if (
            inactivity_sec >= 15.0
            and now >= self._next_peek_time
            and time_since_last_peek >= self._peek_cooldown_sec
            and not self._is_user_busy
            and not self._permission_active
        ):
            # Trigger real visible curiosity peek!
            self._is_peeking = True
            self._peek_start_time = now
            self.current_state = PresenceState.PEEKING
            orientation = ctx.workspace_orientation or "CENTER"
            telemetry.log("PEEK_STARTED", {
                "inactivity_sec": round(inactivity_sec, 2),
                "orientation": orientation,
            })
            if self.on_peek_trigger:
                try:
                    self.on_peek_trigger(orientation)
                except Exception:
                    pass

            return {
                "state": PresenceState.PEEKING,
                "is_peeking": True,
                "orientation": orientation,
            }

        return {
            "state": PresenceState.COMPANION_IDLE,
            "is_peeking": False,
            "inactivity_sec": inactivity_sec,
        }
