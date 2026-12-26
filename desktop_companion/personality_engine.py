"""
SPIDY Voice — Personality Engine & Behavioral Scheduler
========================================================
Manages living creature autonomous behavioral moments, weighted random actions,
recency memory (never repeats the same gesture consecutively), and non-distracting
idle scheduling.

Principles:
- Weighted behavior choices (playful glance, tiny head tilt, double blink, hand stretch, curious peek)
- Dynamic natural timing (blinking 2.5-7s, gaze shift 3-10s, micro-moments 4-12s, personality events 30-90s)
- Recency memory: tracks recent 6 behaviors and excludes recent picks
- Activity suppression: NEVER distracts user during typing, voice capture, task execution, or error states.
"""

import random
import time
from collections import deque
from typing import Callable, Deque, Dict, List, Optional


class PersonalityEngine:
    """
    Selects and schedules natural autonomous behaviors based on
    context, attention state, and recent interaction history.
    """

    def __init__(
        self,
        play_sequence_cb: Optional[Callable[[str], bool]] = None,
        ambient_events_enabled: bool = True,
    ):
        self.play_sequence_cb = play_sequence_cb
        self.ambient_events_enabled = bool(ambient_events_enabled)
        self._history: Deque[str] = deque(maxlen=6)

        # Natural timing intervals
        now = time.time()
        self._next_blink = now + random.uniform(2.5, 6.0)
        self._next_gaze_shift = now + random.uniform(3.0, 9.0)
        self._next_micro_move = now + random.uniform(4.0, 11.0)
        self._next_personality_event = now + random.uniform(30.0, 75.0)

        # Micro-state signals
        self.is_blinking = False
        self.double_blink_pending = False
        self.blink_start = 0.0
        self.blink_factor = 1.0

        # Weighted personality events pool
        self._personality_pool = [
            ("curious", 25),
            ("playful", 20),
            ("greeting", 15),
            ("sleepy", 12),
            ("transformation_silly", 3),  # Rare and intentional
        ]

        # Micro-movement variations
        self._micro_moves = [
            "tilt_left",
            "tilt_right",
            "hand_wiggle_left",
            "hand_wiggle_right",
            "tiny_stretch",
            "brief_glance_away",
        ]

    def update(
        self,
        dt: float,
        is_user_busy: bool = False,
        is_agent_busy: bool = False,
        is_listening: bool = False,
        is_speaking: bool = False,
        is_error: bool = False,
    ) -> Dict[str, float]:
        """
        Evaluate autonomous behavior schedules.
        Returns a dictionary of micro-adjustments: blink, micro_tilt, micro_gaze_x, micro_gaze_y.
        """
        now = time.time()
        micro_res = {
            "blink": 1.0,
            "micro_tilt": 0.0,
            "micro_gaze_x": 0.0,
            "micro_gaze_y": 0.0,
        }

        # ── 1. Blinking is owned authoritatively by EyeController ──────
        # (Keep blink=1.0 here so PersonalityEngine never collides with EyeController.)
        self.is_blinking = False
        self.blink_factor = 1.0
        micro_res["blink"] = 1.0

        # ── 2. Activity Suppression Guard ────────────────────────────
        # Never trigger autonomous distractions during user typing, voice input,
        # active computer tasks, or error recovery!
        if is_user_busy or is_agent_busy or is_listening or is_speaking or is_error:
            # Postpone autonomous moments until calm returns
            self._next_personality_event = max(self._next_personality_event, now + 15.0)
            return micro_res

        # ── 3. Autonomous Personality Micro-Events (only when standalone scheduler is enabled) ──
        if self.ambient_events_enabled and now >= self._next_personality_event:
            self._trigger_next_personality_event(now)

        return micro_res

    def record_interaction(self, interaction_type: str):
        """Record user interaction to influence subsequent behavioral reactions."""
        self._history.append(interaction_type)

    def choose_click_reaction(self, tap_count: int) -> str:
        """Select reactive choreography with recency memory (avoids repeating)."""
        recent = list(self._history)
        if tap_count == 1:
            candidates = ["click_reaction", "surprise", "curious"]
            # Filter recent to add variety
            valid = [c for c in candidates if c != recent[-1]] if recent else candidates
            choice = random.choice(valid or candidates)
        elif tap_count == 2:
            candidates = ["playful", "greeting", "success_happy"]
            valid = [c for c in candidates if c != recent[-1]] if recent else candidates
            choice = random.choice(valid or candidates)
        else:
            candidates = ["dizzy", "slap_impact", "annoyed"]
            choice = random.choice(candidates)

        self._history.append(choice)
        return choice

    def _trigger_next_personality_event(self, now: float):
        """Pick a non-repetitive weighted autonomous personality event."""
        recent = list(self._history)
        eligible = [(name, weight) for name, weight in self._personality_pool if name not in recent[-2:]]
        if not eligible:
            eligible = self._personality_pool

        names, weights = zip(*eligible)
        chosen = random.choices(names, weights=weights, k=1)[0]
        self._history.append(chosen)
        self._next_personality_event = now + random.uniform(35.0, 85.0)

        if self.play_sequence_cb:
            self.play_sequence_cb(chosen)
