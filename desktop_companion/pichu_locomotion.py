"""
SPIDY — Pichu Spatial Locomotion & Living Daily-Behaviour Controller
===================================================================
Coherent character state machine managing Pichu's autonomous life inside the Dynamic Island:
- Modes: IDLE, WALKING, TURNING, HOPPING, SITTING, YAWNING, SLEEPING, ATTENTIVE.
- True 3/4 body orientation (`facing`: -1.0 left .. 0.0 front .. +1.0 right) with smooth turning.
- Walking coordinates alternating foot lift & forward/back stride, body bob, arm swing, ear bounce, and tail inertia.
- Hopping uses 4-phase anticipation crouch -> upward arc -> landing squash -> recovery.
- Sitting, yawning, and sleeping provide natural rest cycles with smooth wake-up transitions.
- Passive LISTENING standby permits natural roaming; actual detected user speech locks ATTENTIVE.
- Driven by the single central SpidyCharacterCore._tick() loop (zero extra timers).
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import random
from typing import Tuple


@dataclass
class LocomotionFrame:
    """Computed per-frame locomotion & posture offsets for the 2D anime Pichu renderer."""
    x: float = 0.0
    y: float = 0.0
    facing: float = 0.0          # -1.0 (left) .. 0.0 (front) .. +1.0 (right)
    target_facing: float = 0.0
    walk_foot_l_y: float = 0.0
    walk_foot_r_y: float = 0.0
    walk_foot_l_x: float = 0.0
    walk_foot_r_x: float = 0.0
    walk_arm_l_rot: float = 0.0
    walk_arm_r_rot: float = 0.0
    walk_ear_bob: float = 0.0
    walk_tail_sway: float = 0.0
    squash_x: float = 1.0
    squash_y: float = 1.0
    sit_amount: float = 0.0      # 0.0 standing .. 1.0 seated
    sleep_amount: float = 0.0    # 0.0 awake .. 1.0 asleep
    yawn_amount: float = 0.0     # 0.0 normal .. 1.0 yawning
    mode: str = "IDLE"


class PichuLocomotionController:
    """Coherent spatial movement, orientation, and daily-behaviour state machine for Pichu."""

    SILHOUETTE_HALF_W = 17.5
    SILHOUETTE_HALF_H = 17.5

    def __init__(self, seed: int | None = None):
        self._rng = random.Random(seed)
        self.x: float = 0.0
        self.y: float = 0.0
        self.facing: float = 0.0
        self.target_facing: float = 0.0
        self.target_x: float = 0.0
        self.mode: str = "IDLE"

        self._walk_phase: float = 0.0
        self._walk_speed: float = 28.0
        self._next_roam_in: float = self._rng.uniform(0.8, 1.4)
        self._quiet_idle_elapsed: float = 0.0
        self._sit_remaining: float = 0.0
        self._yawn_remaining: float = 0.0
        self._sit_amount: float = 0.0
        self._sleep_amount: float = 0.0
        self._yawn_amount: float = 0.0

        self._hop_active: bool = False
        self._hop_elapsed: float = 0.0
        self._hop_duration: float = 0.56
        self._hop_height: float = 3.2
        self._squash_x: float = 1.0
        self._squash_y: float = 1.0
        self._last_roam_action: str = ""

    def compute_safe_x_bounds(self, widget_w: float, u: float = 1.56) -> Tuple[float, float]:
        """Return (min_x, max_x) relative to widget center keeping full silhouette inside widget_w."""
        half_span = (widget_w / 2.0) - (self.SILHOUETTE_HALF_W * u) - 3.0
        if half_span <= 0.0:
            return 0.0, 0.0
        return -half_span, half_span

    def wake_up(self):
        """Smoothly wake Pichu from sitting/yawning/sleeping without snapping position."""
        self._quiet_idle_elapsed = 0.0
        self._sit_remaining = 0.0
        self._yawn_remaining = 0.0
        if self.mode in ("SITTING", "YAWNING", "SLEEPING"):
            self.mode = "IDLE"

    def trigger_hop(self, height: float = 3.2, duration: float = 0.54):
        """Start a 4-phase hop (anticipation -> ascent -> landing -> recovery)."""
        if self._hop_active:
            return
        self.wake_up()
        self._hop_active = True
        self._hop_elapsed = 0.0
        self._hop_duration = max(0.32, float(duration))
        self._hop_height = max(1.5, min(4.5, float(height)))
        self.mode = "HOPPING"

    def walk_to(self, target_x: float, widget_w: float = 160.0, u: float = 1.56, speed: float = 28.0):
        """Command Pichu to smoothly turn and walk toward target_x within safe bounds."""
        self.wake_up()
        min_x, max_x = self.compute_safe_x_bounds(widget_w, u)
        clamped = max(min_x, min(max_x, float(target_x)))
        if abs(clamped - self.x) < 1.5:
            return
        self.target_x = clamped
        self.target_facing = 1.0 if clamped > self.x else -1.0
        self._walk_speed = max(12.0, min(44.0, float(speed)))
        self.mode = "TURNING" if abs(self.facing - self.target_facing) > 0.35 else "WALKING"

    def settle_front(self):
        """Gently face forward and stop roaming (used for active speech/speaking/permissions)."""
        self.wake_up()
        self.target_x = self.x
        self.target_facing = 0.0
        if not self._hop_active:
            self.mode = "ATTENTIVE"

    def enter_sleep(self):
        """Settle into a peaceful sleeping pose at the current position."""
        self.target_x = self.x
        self.target_facing = 0.0 if abs(self.facing) < 0.25 else math.copysign(0.35, self.facing)
        self.mode = "SLEEPING"

    def update(
        self,
        dt: float,
        widget_w: float,
        is_island: bool,
        agent_state_name: str,
        allow_roam: bool = True,
        is_user_speaking: bool = False,
        char_scale: float = 1.56,
    ) -> LocomotionFrame:
        """Advance locomotion and daily-behaviour state machine by dt seconds."""
        dt = max(0.001, min(0.05, float(dt)))
        u = char_scale if is_island else max(1.0, widget_w / 140.0)
        min_x, max_x = self.compute_safe_x_bounds(widget_w, u)

        if not is_island:
            self.x += (0.0 - self.x) * min(1.0, dt * 6.0)
            self.target_x = 0.0
            allow_roam = False

        st = (agent_state_name or "IDLE").upper()
        is_active_interrupt = st in ("SPEAKING", "WAITING_FOR_PERMISSION", "ERROR", "WARNING", "WORKING") or (
            st == "LISTENING" and is_user_speaking
        )
        if is_active_interrupt:
            self.settle_front()
            allow_roam = False
        elif st == "THINKING":
            self.wake_up()
            allow_roam = False
            if self.mode in ("WALKING", "TURNING"):
                self.target_x = self.x
                self.mode = "IDLE"
        elif self.mode == "ATTENTIVE" and not self._hop_active:
            self.mode = "IDLE"

        # ── 1. Autonomous Daily Behaviour & Roaming Scheduler ───────────
        if allow_roam and not self._hop_active:
            if self.mode in ("IDLE", "SITTING"):
                self._quiet_idle_elapsed += dt
            elif self.mode in ("WALKING", "TURNING"):
                self._quiet_idle_elapsed = 0.0

            if self.mode == "SITTING":
                self._sit_remaining -= dt
                if self._sit_remaining <= 0.0:
                    if self._quiet_idle_elapsed >= 22.0:
                        self.mode = "YAWNING"
                        self._yawn_remaining = 1.35
                    else:
                        self.mode = "IDLE"
                        self._next_roam_in = self._rng.uniform(1.0, 2.2)
            elif self.mode == "YAWNING":
                self._yawn_remaining -= dt
                if self._yawn_remaining <= 0.0:
                    self.enter_sleep()
            elif self.mode == "SLEEPING":
                pass
            elif self.mode == "IDLE":
                self._next_roam_in -= dt
                if self._next_roam_in <= 0.0:
                    if self._quiet_idle_elapsed >= 24.0:
                        self.mode = "YAWNING"
                        self._yawn_remaining = 1.35
                    else:
                        self._next_roam_in = self._rng.uniform(1.6, 3.4)
                        roll = self._rng.random()
                        if roll < 0.68 and (max_x - min_x) > 12.0:
                            span = max_x - min_x
                            cand = self.x
                            for _ in range(6):
                                cand = self._rng.uniform(min_x, max_x)
                                if abs(cand - self.x) >= min(26.0, span * 0.42):
                                    break
                            self.walk_to(cand, widget_w=widget_w, u=u, speed=self._rng.uniform(24.0, 34.0))
                            self._last_roam_action = "walk"
                        elif roll < 0.82 and self._last_roam_action != "sit":
                            self.mode = "SITTING"
                            self._sit_remaining = self._rng.uniform(3.5, 6.5)
                            self.target_facing = self._rng.choice([-0.35, 0.0, 0.35])
                            self._last_roam_action = "sit"
                        elif roll < 0.92 and self._last_roam_action != "hop":
                            self.trigger_hop(height=self._rng.uniform(2.4, 3.2), duration=0.52)
                            self._last_roam_action = "hop"
                        else:
                            self.target_facing = self._rng.choice([-0.75, 0.0, 0.75])
                            self._last_roam_action = "look"

        # ── 2. Smooth Facing / 3/4 Turning Interpolation ────────────────
        turn_diff = self.target_facing - self.facing
        turn_step = min(abs(turn_diff), dt * 5.2)
        if abs(turn_diff) > 0.005:
            self.facing += math.copysign(turn_step, turn_diff)
        else:
            self.facing = self.target_facing

        if self.mode == "TURNING" and abs(self.target_facing - self.facing) < 0.25:
            self.mode = "WALKING"

        # ── 3. Smooth Posture Blending (Sit, Yawn, Sleep) ───────────────
        target_sit = 1.0 if self.mode in ("SITTING", "YAWNING", "SLEEPING") else 0.0
        target_sleep = 1.0 if self.mode == "SLEEPING" else 0.0
        target_yawn = 1.0 if self.mode == "YAWNING" else 0.0
        self._sit_amount += (target_sit - self._sit_amount) * min(1.0, dt * 6.0)
        self._sleep_amount += (target_sleep - self._sleep_amount) * min(1.0, dt * 4.0)
        self._yawn_amount += (target_yawn - self._yawn_amount) * min(1.0, dt * 8.0)

        # ── 4. Walking Locomotion (Coordinated Gait + Stride) ───────────
        walk_foot_l_y = 0.0
        walk_foot_r_y = 0.0
        walk_foot_l_x = 0.0
        walk_foot_r_x = 0.0
        walk_arm_l_rot = 0.0
        walk_arm_r_rot = 0.0
        walk_ear_bob = 0.0
        walk_tail_sway = 0.0
        walk_y = 0.0

        if self.mode == "WALKING":
            dx = self.target_x - self.x
            step = self._walk_speed * dt
            if abs(dx) <= step:
                self.x = self.target_x
                self.mode = "IDLE"
                self.target_facing = 0.0 if self._rng.random() < 0.55 else self.facing * 0.5
            else:
                self.x += math.copysign(step, dx)
                self._walk_phase += dt * 13.5
                s = math.sin(self._walk_phase)
                c = math.cos(self._walk_phase)
                walk_foot_l_y = -max(0.0, s) * 1.85
                walk_foot_r_y = -max(0.0, -s) * 1.85
                walk_foot_l_x = c * 1.35 * (1.0 if self.facing >= 0 else -1.0)
                walk_foot_r_x = -c * 1.35 * (1.0 if self.facing >= 0 else -1.0)
                walk_y = -abs(s) * 1.45
                walk_arm_l_rot = s * 22.0
                walk_arm_r_rot = -s * 22.0
                walk_ear_bob = c * 4.5
                walk_tail_sway = s * 11.0
        else:
            self._walk_phase *= max(0.0, 1.0 - dt * 8.0)

        self.x = max(min_x, min(max_x, self.x))

        # ── 5. Natural 4-Phase Hop ──────────────────────────────────────
        hop_y = 0.0
        target_sx = 1.0 + 0.04 * self._sit_amount
        target_sy = 1.0 - 0.04 * self._sit_amount
        if self._hop_active:
            self._hop_elapsed += dt
            p = self._hop_elapsed / self._hop_duration
            if p >= 1.0:
                self._hop_active = False
                self.mode = "IDLE" if allow_roam else "ATTENTIVE"
            elif p < 0.18:
                cp = math.sin((p / 0.18) * math.pi * 0.5)
                hop_y = 1.0 * cp
                target_sx = 1.0 + 0.08 * cp
                target_sy = 1.0 - 0.08 * cp
            elif p < 0.72:
                ap = (p - 0.18) / 0.54
                arc = math.sin(ap * math.pi)
                hop_y = -self._hop_height * arc
                target_sx = 1.0 - 0.05 * arc
                target_sy = 1.0 + 0.06 * arc
            elif p < 0.88:
                lp = math.sin(((p - 0.72) / 0.16) * math.pi)
                hop_y = 1.0 * lp
                target_sx = 1.0 + 0.09 * lp
                target_sy = 1.0 - 0.09 * lp
            else:
                rp = 1.0 - ((p - 0.88) / 0.12)
                hop_y = 0.3 * rp

        self._squash_x += (target_sx - self._squash_x) * min(1.0, dt * 16.0)
        self._squash_y += (target_sy - self._squash_y) * min(1.0, dt * 16.0)
        sit_drop = self._sit_amount * 1.15
        self.y = walk_y + hop_y + sit_drop

        return LocomotionFrame(
            x=self.x,
            y=self.y,
            facing=self.facing,
            target_facing=self.target_facing,
            walk_foot_l_y=walk_foot_l_y,
            walk_foot_r_y=walk_foot_r_y,
            walk_foot_l_x=walk_foot_l_x,
            walk_foot_r_x=walk_foot_r_x,
            walk_arm_l_rot=walk_arm_l_rot,
            walk_arm_r_rot=walk_arm_r_rot,
            walk_ear_bob=walk_ear_bob,
            walk_tail_sway=walk_tail_sway,
            squash_x=self._squash_x,
            squash_y=self._squash_y,
            sit_amount=self._sit_amount,
            sleep_amount=self._sleep_amount,
            yawn_amount=self._yawn_amount,
            mode=self.mode,
        )
