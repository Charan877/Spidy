"""
SPIDY Voice — Dedicated Parametric Eye Controller
==================================================
Manages all organic ocular dynamics for SPIDY:
- Organic Blinking: Normal blink (120ms), Slow blink (280ms), Double blink (rapid succession).
- Continuous Gaze Dynamics: Smooth second-order harmonic spring damping (no snapping).
- Directional Glances: Center, Left, Right, Down, Workspace-aware Gaze, Thinking (Up-Right).
- Expressive Geometries: Surprised widening, Happy crescents, Attentive focus, Squint slits.
- Workspace Awareness: Directs gaze toward the active application window quadrant.
"""

from enum import Enum
import math
import random
import time
from typing import Dict, Optional, Tuple


class BlinkType(str, Enum):
    NORMAL = "NORMAL"
    SLOW = "SLOW"
    DOUBLE = "DOUBLE"


class GazeMode(str, Enum):
    CENTER = "CENTER"
    LEFT = "LEFT"
    RIGHT = "RIGHT"
    DOWN = "DOWN"
    THINKING = "THINKING"
    WORKSPACE = "WORKSPACE"
    CURIOUS = "CURIOUS"
    ATTENTIVE = "ATTENTIVE"


class EyeSpring:
    """Second-order critically damped scalar spring for smooth eye transitions."""

    def __init__(self, val: float = 0.0, omega: float = 16.0, zeta: float = 0.82):
        self.val: float = val
        self.target: float = val
        self.vel: float = 0.0
        self.omega: float = omega
        self.zeta: float = zeta

    def set_target(self, target: float):
        self.target = target

    def snap_to(self, val: float):
        self.val = val
        self.target = val
        self.vel = 0.0

    def update(self, dt: float) -> float:
        dt = max(0.001, min(0.05, dt))
        f = 1.0 + 2.0 * dt * self.zeta * self.omega
        oo = self.omega * self.omega
        hoo = dt * oo
        hhoo = dt * hoo
        detInv = 1.0 / (f + hhoo)
        detX = f * self.val + dt * self.vel + hhoo * self.target
        detV = self.vel + hoo * (self.target - self.val)
        self.val = detX * detInv
        self.vel = detV * detInv
        return self.val


class EyeController:
    """
    Dedicated ocular subsystem governing blinking, gaze transitions, and focus.
    Evaluated at ~60 FPS within the character rendering tick loop.
    """

    def __init__(self):
        # Blinking state
        self._blink_value: float = 1.0  # 1.0 = fully open, 0.0 = fully closed
        self._is_blinking: bool = False
        self._blink_start_time: float = 0.0
        self._blink_duration: float = 0.12
        self._blink_type: BlinkType = BlinkType.NORMAL
        self._double_blink_phase: int = 0  # 0 = none, 1 = first blink, 2 = pause, 3 = second blink
        self._next_blink_time: float = time.time() + random.uniform(2.5, 5.0)

        # Smooth Gaze Coordinates (-1.0 to 1.0 normalized)
        self.gaze_x_spring = EyeSpring(0.0, omega=14.0, zeta=0.85)
        self.gaze_y_spring = EyeSpring(0.0, omega=14.0, zeta=0.85)

        # Eye Scale & Geometry Springs
        self.scale_w_spring = EyeSpring(1.0, omega=18.0, zeta=0.80)
        self.scale_h_spring = EyeSpring(1.0, omega=18.0, zeta=0.80)
        self.arc_spring = EyeSpring(0.0, omega=16.0, zeta=0.80)
        self.squint_spring = EyeSpring(0.0, omega=16.0, zeta=0.80)

        # Current Mode & Target
        self.current_gaze_mode: GazeMode = GazeMode.CENTER
        self._workspace_quadrant: str = "CENTER"  # LEFT, RIGHT, CENTER, DOWN

        # Micro-saccade timing
        self._next_saccade_time: float = time.time() + random.uniform(3.0, 7.0)

    @property
    def blink_value(self) -> float:
        """Returns eye openness (0.0 = closed, 1.0 = open)."""
        return max(0.04, min(1.0, self._blink_value))

    @property
    def gaze_x(self) -> float:
        return self.gaze_x_spring.val

    @property
    def gaze_y(self) -> float:
        return self.gaze_y_spring.val

    @property
    def scale_w(self) -> float:
        return self.scale_w_spring.val

    @property
    def scale_h(self) -> float:
        return self.scale_h_spring.val

    @property
    def arc(self) -> float:
        return self.arc_spring.val

    @property
    def squint(self) -> float:
        return self.squint_spring.val

    def trigger_blink(self, blink_type: BlinkType = BlinkType.NORMAL):
        """Manually trigger a blink animation."""
        self._blink_type = blink_type
        self._is_blinking = True
        self._blink_start_time = time.time()
        if blink_type == BlinkType.SLOW:
            self._blink_duration = 0.28
        elif blink_type == BlinkType.DOUBLE:
            self._blink_duration = 0.10
            self._double_blink_phase = 1
        else:
            self._blink_duration = 0.12
            self._double_blink_phase = 0

    def set_gaze_mode(self, mode: GazeMode, workspace_hint: str = "CENTER"):
        """Transition smoothly to a target gaze mode."""
        self.current_gaze_mode = mode
        self._workspace_quadrant = workspace_hint

        if mode == GazeMode.CENTER:
            self.gaze_x_spring.set_target(0.0)
            self.gaze_y_spring.set_target(0.0)
            self.scale_w_spring.set_target(1.0)
            self.scale_h_spring.set_target(1.0)
            self.arc_spring.set_target(0.0)
            self.squint_spring.set_target(0.0)
        elif mode == GazeMode.LEFT:
            self.gaze_x_spring.set_target(-1.2)
            self.gaze_y_spring.set_target(0.1)
        elif mode == GazeMode.RIGHT:
            self.gaze_x_spring.set_target(1.2)
            self.gaze_y_spring.set_target(0.1)
        elif mode == GazeMode.DOWN:
            self.gaze_x_spring.set_target(0.0)
            self.gaze_y_spring.set_target(1.3)
        elif mode == GazeMode.THINKING:
            self.gaze_x_spring.set_target(1.1)
            self.gaze_y_spring.set_target(-1.2)
            self.squint_spring.set_target(0.35)
        elif mode == GazeMode.CURIOUS:
            gx = -0.8 if workspace_hint == "LEFT" else 0.8
            self.gaze_x_spring.set_target(gx)
            self.gaze_y_spring.set_target(0.3)
            self.scale_h_spring.set_target(1.2)
        elif mode == GazeMode.ATTENTIVE:
            self.gaze_x_spring.set_target(0.0)
            self.gaze_y_spring.set_target(0.2)
            self.scale_h_spring.set_target(1.3)
            self.scale_w_spring.set_target(1.1)
        elif mode == GazeMode.WORKSPACE:
            if workspace_hint == "LEFT":
                self.gaze_x_spring.set_target(-1.1)
                self.gaze_y_spring.set_target(0.6)
            elif workspace_hint == "RIGHT":
                self.gaze_x_spring.set_target(1.1)
                self.gaze_y_spring.set_target(0.6)
            else:
                self.gaze_x_spring.set_target(0.0)
                self.gaze_y_spring.set_target(0.8)

    def set_workspace_quadrant(self, quadrant: str):
        """Update active workspace orientation (LEFT, RIGHT, CENTER)."""
        self._workspace_quadrant = quadrant
        if self.current_gaze_mode == GazeMode.WORKSPACE:
            self.set_gaze_mode(GazeMode.WORKSPACE, quadrant)

    def _schedule_next_blink(self, now: float, agent_state: Optional[object] = None) -> float:
        """Compute a natural, non-mechanical next blink timestamp based on current state."""
        state_name = getattr(agent_state, "value", str(agent_state or "IDLE")).upper()
        if state_name in ("LISTENING", "WAITING_FOR_PERMISSION"):
            return now + random.uniform(4.0, 7.5)
        if state_name in ("SPEAKING", "THINKING"):
            return now + random.uniform(3.2, 6.0)
        return now + random.uniform(2.8, 6.2)

    @staticmethod
    def _eased_blink_curve(elapsed: float, duration: float) -> float:
        """Organic blink curve: brisk 40% close, smooth 60% ease-out reopen."""
        t = max(0.0, min(1.0, elapsed / max(0.04, duration)))
        close_frac = 0.40
        if t < close_frac:
            p = t / close_frac
            return max(0.0, 1.0 - (p * p))
        p = (t - close_frac) / (1.0 - close_frac)
        inv = 1.0 - p
        return min(1.0, 1.0 - (inv * inv * inv))

    def tick(self, dt: float = 0.016, is_user_typing: bool = False, agent_state: Optional[object] = None):
        """Tick ocular dynamics at 60 FPS."""
        now = time.time()

        # ── 1. Blinking State Machine ──────────────────────────────────
        if self._is_blinking:
            elapsed = now - self._blink_start_time

            if self._double_blink_phase == 1:
                # First blink of double blink
                if elapsed < self._blink_duration:
                    self._blink_value = self._eased_blink_curve(elapsed, self._blink_duration)
                else:
                    self._double_blink_phase = 2
                    self._blink_start_time = now  # brief 60ms pause
            elif self._double_blink_phase == 2:
                # Pause between double blinks
                self._blink_value = 1.0
                if elapsed >= 0.06:
                    self._double_blink_phase = 3
                    self._blink_start_time = now
            elif self._double_blink_phase == 3:
                # Second blink of double blink
                if elapsed < self._blink_duration:
                    self._blink_value = self._eased_blink_curve(elapsed, self._blink_duration)
                else:
                    self._is_blinking = False
                    self._double_blink_phase = 0
                    self._blink_value = 1.0
                    self._next_blink_time = self._schedule_next_blink(now, agent_state)
            else:
                # Standard or slow single blink
                if elapsed < self._blink_duration:
                    self._blink_value = self._eased_blink_curve(elapsed, self._blink_duration)
                else:
                    self._is_blinking = False
                    self._blink_value = 1.0
                    self._next_blink_time = self._schedule_next_blink(now, agent_state)
        else:
            self._blink_value = 1.0
            if now >= self._next_blink_time:
                # Decide blink type: 82% normal, 12% double, 6% slow
                roll = random.random()
                if roll < 0.12:
                    self.trigger_blink(BlinkType.DOUBLE)
                elif roll < 0.18:
                    self.trigger_blink(BlinkType.SLOW)
                else:
                    self.trigger_blink(BlinkType.NORMAL)

        # ── 2. Micro-saccades (organic tiny eye jitters) ───────────────
        if self.current_gaze_mode == GazeMode.CENTER and not is_user_typing and now >= self._next_saccade_time:
            # Tiny natural glance (-0.25 to 0.25)
            self.gaze_x_spring.set_target(random.uniform(-0.25, 0.25))
            self.gaze_y_spring.set_target(random.uniform(-0.15, 0.20))
            self._next_saccade_time = now + random.uniform(2.5, 6.0)

        # ── 3. Update Harmonic Springs ────────────────────────────────
        self.gaze_x_spring.update(dt)
        self.gaze_y_spring.update(dt)
        self.scale_w_spring.update(dt)
        self.scale_h_spring.update(dt)
        self.arc_spring.update(dt)
        self.squint_spring.update(dt)
