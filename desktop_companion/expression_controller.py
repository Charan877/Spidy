"""
SPIDY Voice — Expression Controller & Parametric Eye Rig
========================================================
Provides a rich, parametric, spring-driven expression system for SPIDY:
- Parametric Eye Rig:
  - Independent left and right eye geometry (width, height, rotation, position,
    curvature/arc, roundness, squint, asymmetry).
  - Controlled asymmetry for curiosity, confusion, playfulness, dizziness, surprise.
  - Continuous morphing between eye shapes with second-order spring physics.
  - Eyes strictly constrained within believable head boundaries.
- Optional Hand System:
  - Hands are an OPTIONAL expressive layer, HIDDEN by default in neutral, thinking,
    listening, speaking, working.
  - Smooth spring-damped fade-in and tuck-in transitions (zero popping).
  - Support for HIDDEN, LEFT_ONLY, RIGHT_ONLY, and BOTH hand visibility.
- 18 Expressive States with natural timing, acceleration, overshoot, and settle.
"""

import math
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, Optional, Tuple


from reaction_engine import CompanionEmotion


@dataclass
class ExpressionPose:
    """Parametric description of character facial and body pose."""
    name: str = "neutral"

    # ── Parametric Eye Rig (Independent Left & Right Eyes) ───────────
    eye_w_l: float = 1.0         # left eye width factor
    eye_w_r: float = 1.0         # right eye width factor
    eye_h_l: float = 1.0         # left eye height factor
    eye_h_r: float = 1.0         # right eye height factor
    eye_spacing: float = 1.0     # inter-eye separation scalar
    eye_x_l: float = 0.0         # left eye horizontal offset in px
    eye_x_r: float = 0.0         # right eye horizontal offset in px
    eye_y_l: float = 0.0         # left eye vertical offset in px
    eye_y_r: float = 0.0         # right eye vertical offset in px
    eye_rot_l: float = 0.0       # left eye rotation in degrees
    eye_rot_r: float = 0.0       # right eye rotation in degrees
    eye_roundness_l: float = 1.0 # 1.0 = pill, 0.2 = flat line
    eye_roundness_r: float = 1.0
    eye_squint_l: float = 0.0    # 0.0 = open, 1.0 = squinted
    eye_squint_r: float = 0.0
    eye_arc_l: float = 0.0       # 0.0 = pill, >0 = joyful curved arch (^ ^), <0 = concerned/sad arch (\ /)
    eye_arc_r: float = 0.0
    eye_tilt: float = 0.0        # symmetric tilt angle
    eye_asymmetry_y: float = 0.0 # vertical difference between eyes
    eyelid_angle_l: float = 0.0  # inward (+) or outward (-) upper eyelid slant in degrees
    eyelid_angle_r: float = 0.0
    eyelid_drop_l: float = 0.0   # upper eyelid closure factor (0.0=open, 1.0=fully closed)
    eyelid_drop_r: float = 0.0
    lower_lid_l: float = 0.0     # lower eyelid push up factor (0.0=open, 1.0=squinted up)
    lower_lid_r: float = 0.0
    is_orb: bool = False         # wide circular/oval attentive orb (surprise, scared)
    orb_factor: float = 0.0      # spring-interpolated 0.0 (pill) -> 1.0 (orb)

    # ── Head Parameters ──────────────────────────────────────────────
    head_rot_x: float = 0.0      # pitch in degrees
    head_rot_y: float = 0.0      # yaw in degrees
    head_rot_z: float = 0.0      # roll (tilt) in degrees
    head_scale_x: float = 1.0    # horizontal scale factor
    head_scale_y: float = 1.0    # vertical scale factor
    head_lean_x: float = 0.0     # translational shift x in px
    head_lean_y: float = 0.0     # translational shift y in px

    # ── Optional Hands System (Hidden by Default!) ───────────────────
    hand_visible_l: float = 0.0  # 0.0 = hidden, 1.0 = fully present
    hand_visible_r: float = 0.0  # 0.0 = hidden, 1.0 = fully present
    hand_l_x: float = 0.0        # left hand offset x in px
    hand_l_y: float = 0.0        # left hand offset y in px
    hand_r_x: float = 0.0        # right hand offset x in px
    hand_r_y: float = 0.0        # right hand offset y in px
    hand_rot_l: float = 0.0      # left hand rotation in degrees
    hand_rot_r: float = 0.0      # right hand rotation in degrees

    # ── Silhouette & Physical Physics ────────────────────────────────
    float_y: float = 0.0         # vertical floating translation
    squash_x: float = 1.0        # horizontal squash factor
    squash_y: float = 1.0        # vertical squash factor
    recoil_y: float = 0.0        # recoil spring bounce offset
    morph_squareness: float = 0.0 # 0.0 = circular head, 1.0 = rounded squircle (State R)

    # ── Pichu Full-Body Rig Channels (Safe Neutral Defaults) ─────────
    ear_perk_l: float = 0.0      # -1.0 = drooped, 0.0 = neutral, +1.0 = perked
    ear_perk_r: float = 0.0
    ear_rot_l: float = 0.0       # left ear angle offset in degrees
    ear_rot_r: float = 0.0       # right ear angle offset in degrees
    ear_droop: float = 0.0       # 0.0 = normal, 1.0 = full droop
    ear_wiggle: float = 0.0      # subtle wiggle amplitude
    tail_angle: float = 0.0      # lightning tail angle offset in degrees
    tail_wag: float = 0.0        # tail wag intensity (0.0 = still, 1.0 = lively)
    arm_l_rot: float = 0.0       # left arm rotation in degrees
    arm_r_rot: float = 0.0       # right arm rotation in degrees
    arm_l_y: float = 0.0         # left arm vertical offset in px
    arm_r_y: float = 0.0         # right arm vertical offset in px
    foot_l_y: float = 0.0        # left foot hop/lift offset in px
    foot_r_y: float = 0.0        # right foot hop/lift offset in px
    cheek_intensity: float = 1.0 # cheek pouch blush/brightness (1.0 = neutral)
    body_bounce_y: float = 0.0   # body vertical bounce in px
    body_tilt_z: float = 0.0     # subtle body tilt in degrees

    # ── Backward-Compatibility Properties ────────────────────────────
    @property
    def eye_width(self) -> float:
        return (self.eye_w_l + self.eye_w_r) / 2.0

    @eye_width.setter
    def eye_width(self, val: float):
        self.eye_w_l = val
        self.eye_w_r = val

    @property
    def eye_height(self) -> float:
        return (self.eye_h_l + self.eye_h_r) / 2.0

    @eye_height.setter
    def eye_height(self, val: float):
        self.eye_h_l = val
        self.eye_h_r = val

    @property
    def eye_y(self) -> float:
        return (self.eye_y_l + self.eye_y_r) / 2.0

    @eye_y.setter
    def eye_y(self, val: float):
        self.eye_y_l = val
        self.eye_y_r = val

    @property
    def eye_roundness(self) -> float:
        return (self.eye_roundness_l + self.eye_roundness_r) / 2.0

    @eye_roundness.setter
    def eye_roundness(self, val: float):
        self.eye_roundness_l = val
        self.eye_roundness_r = val

    @property
    def eye_squint(self) -> float:
        return (self.eye_squint_l + self.eye_squint_r) / 2.0

    @eye_squint.setter
    def eye_squint(self, val: float):
        self.eye_squint_l = val
        self.eye_squint_r = val

    @property
    def eye_arc(self) -> float:
        return (self.eye_arc_l + self.eye_arc_r) / 2.0

    @eye_arc.setter
    def eye_arc(self, val: float):
        self.eye_arc_l = val
        self.eye_arc_r = val

    @property
    def eyelid_angle(self) -> float:
        return (self.eyelid_angle_l + self.eyelid_angle_r) / 2.0

    @eyelid_angle.setter
    def eyelid_angle(self, val: float):
        self.eyelid_angle_l = val
        self.eyelid_angle_r = val

    @property
    def eyelid_drop(self) -> float:
        return (self.eyelid_drop_l + self.eyelid_drop_r) / 2.0

    @eyelid_drop.setter
    def eyelid_drop(self, val: float):
        self.eyelid_drop_l = val
        self.eyelid_drop_r = val

    @property
    def lower_lid(self) -> float:
        return (self.lower_lid_l + self.lower_lid_r) / 2.0

    @lower_lid.setter
    def lower_lid(self, val: float):
        self.lower_lid_l = val
        self.lower_lid_r = val


class SpringDampedScalar:
    """Second-order critically damped harmonic spring for organic motion."""

    def __init__(self, value: float = 0.0, omega: float = 18.0, zeta: float = 0.78):
        self.value: float = value
        self.target: float = value
        self.velocity: float = 0.0
        self.omega: float = omega
        self.zeta: float = zeta

    def set_target(self, target: float):
        self.target = target

    def snap_to(self, value: float):
        self.value = value
        self.target = value
        self.velocity = 0.0

    def update(self, dt: float) -> float:
        dt = max(0.001, min(0.05, dt))
        f = 1.0 + 2.0 * dt * self.zeta * self.omega
        oo = self.omega * self.omega
        hoo = dt * oo
        hhoo = dt * hoo
        detInv = 1.0 / (f + hhoo)
        detVal = f * self.value + dt * self.velocity + hhoo * self.target
        detVel = self.velocity + hoo * (self.target - self.value)

        self.value = detVal * detInv
        self.velocity = detVel * detInv
        return self.value


class ExpressionController:
    """
    Manages continuous expressive parameters, blending between poses,
    and spring updates at 60 FPS.
    """

    def __init__(self):
        self.current_pose = ExpressionPose(name="neutral")
        self.target_pose = ExpressionPose(name="neutral")

        # Parametric eye springs
        self.s_eye_w_l = SpringDampedScalar(1.0, omega=22.0, zeta=0.82)
        self.s_eye_w_r = SpringDampedScalar(1.0, omega=22.0, zeta=0.82)
        self.s_eye_h_l = SpringDampedScalar(1.0, omega=22.0, zeta=0.82)
        self.s_eye_h_r = SpringDampedScalar(1.0, omega=22.0, zeta=0.82)
        self.s_eye_spacing = SpringDampedScalar(1.0, omega=16.0, zeta=0.85)
        self.s_eye_x_l = SpringDampedScalar(0.0, omega=20.0, zeta=0.80)
        self.s_eye_x_r = SpringDampedScalar(0.0, omega=20.0, zeta=0.80)
        self.s_eye_y_l = SpringDampedScalar(0.0, omega=20.0, zeta=0.80)
        self.s_eye_y_r = SpringDampedScalar(0.0, omega=20.0, zeta=0.80)
        self.s_eye_rot_l = SpringDampedScalar(0.0, omega=18.0, zeta=0.78)
        self.s_eye_rot_r = SpringDampedScalar(0.0, omega=18.0, zeta=0.78)
        self.s_eye_round_l = SpringDampedScalar(1.0, omega=20.0, zeta=0.85)
        self.s_eye_round_r = SpringDampedScalar(1.0, omega=20.0, zeta=0.85)
        self.s_eye_squint_l = SpringDampedScalar(0.0, omega=24.0, zeta=0.80)
        self.s_eye_squint_r = SpringDampedScalar(0.0, omega=24.0, zeta=0.80)
        self.s_eye_arc_l = SpringDampedScalar(0.0, omega=22.0, zeta=0.80)
        self.s_eye_arc_r = SpringDampedScalar(0.0, omega=22.0, zeta=0.80)
        self.s_eye_tilt = SpringDampedScalar(0.0, omega=18.0, zeta=0.78)
        self.s_eye_asym_y = SpringDampedScalar(0.0, omega=18.0, zeta=0.80)
        self.s_eyelid_angle_l = SpringDampedScalar(0.0, omega=24.0, zeta=0.80)
        self.s_eyelid_angle_r = SpringDampedScalar(0.0, omega=24.0, zeta=0.80)
        self.s_eyelid_drop_l = SpringDampedScalar(0.0, omega=24.0, zeta=0.80)
        self.s_eyelid_drop_r = SpringDampedScalar(0.0, omega=24.0, zeta=0.80)
        self.s_lower_lid_l = SpringDampedScalar(0.0, omega=24.0, zeta=0.80)
        self.s_lower_lid_r = SpringDampedScalar(0.0, omega=24.0, zeta=0.80)
        self.s_orb_factor = SpringDampedScalar(0.0, omega=24.0, zeta=0.82)

        # Head springs
        self.s_head_rot_x = SpringDampedScalar(0.0, omega=16.0, zeta=0.76)
        self.s_head_rot_y = SpringDampedScalar(0.0, omega=16.0, zeta=0.76)
        self.s_head_rot_z = SpringDampedScalar(0.0, omega=15.0, zeta=0.75)
        self.s_head_scale_x = SpringDampedScalar(1.0, omega=20.0, zeta=0.80)
        self.s_head_scale_y = SpringDampedScalar(1.0, omega=20.0, zeta=0.80)
        self.s_head_lean_x = SpringDampedScalar(0.0, omega=14.0, zeta=0.78)
        self.s_head_lean_y = SpringDampedScalar(0.0, omega=14.0, zeta=0.78)

        # Optional Hands springs (Smooth fade & tuck)
        self.s_hand_vis_l = SpringDampedScalar(0.0, omega=16.0, zeta=0.82)
        self.s_hand_vis_r = SpringDampedScalar(0.0, omega=16.0, zeta=0.82)
        self.s_hand_l_x = SpringDampedScalar(0.0, omega=12.0, zeta=0.75)
        self.s_hand_l_y = SpringDampedScalar(0.0, omega=12.0, zeta=0.75)
        self.s_hand_r_x = SpringDampedScalar(0.0, omega=12.0, zeta=0.75)
        self.s_hand_r_y = SpringDampedScalar(0.0, omega=12.0, zeta=0.75)
        self.s_hand_rot_l = SpringDampedScalar(0.0, omega=14.0, zeta=0.76)
        self.s_hand_rot_r = SpringDampedScalar(0.0, omega=14.0, zeta=0.76)

        # Physics springs
        self.s_squash_x = SpringDampedScalar(1.0, omega=26.0, zeta=0.70)
        self.s_squash_y = SpringDampedScalar(1.0, omega=26.0, zeta=0.70)
        self.s_recoil_y = SpringDampedScalar(0.0, omega=24.0, zeta=0.68)
        self.s_morph_sq = SpringDampedScalar(0.0, omega=14.0, zeta=0.82)

        # Pichu Full-Body Rig Springs
        self.s_ear_perk_l = SpringDampedScalar(0.0, omega=18.0, zeta=0.76)
        self.s_ear_perk_r = SpringDampedScalar(0.0, omega=18.0, zeta=0.76)
        self.s_ear_rot_l = SpringDampedScalar(0.0, omega=16.0, zeta=0.76)
        self.s_ear_rot_r = SpringDampedScalar(0.0, omega=16.0, zeta=0.76)
        self.s_ear_droop = SpringDampedScalar(0.0, omega=14.0, zeta=0.82)
        self.s_ear_wiggle = SpringDampedScalar(0.0, omega=18.0, zeta=0.78)
        self.s_tail_angle = SpringDampedScalar(0.0, omega=16.0, zeta=0.74)
        self.s_tail_wag = SpringDampedScalar(0.0, omega=14.0, zeta=0.80)
        self.s_arm_l_rot = SpringDampedScalar(0.0, omega=16.0, zeta=0.76)
        self.s_arm_r_rot = SpringDampedScalar(0.0, omega=16.0, zeta=0.76)
        self.s_arm_l_y = SpringDampedScalar(0.0, omega=16.0, zeta=0.78)
        self.s_arm_r_y = SpringDampedScalar(0.0, omega=16.0, zeta=0.78)
        self.s_foot_l_y = SpringDampedScalar(0.0, omega=18.0, zeta=0.75)
        self.s_foot_r_y = SpringDampedScalar(0.0, omega=18.0, zeta=0.75)
        self.s_cheek_intensity = SpringDampedScalar(1.0, omega=14.0, zeta=0.84)
        self.s_body_bounce_y = SpringDampedScalar(0.0, omega=18.0, zeta=0.74)
        self.s_body_tilt_z = SpringDampedScalar(0.0, omega=14.0, zeta=0.78)

        self._last_tick_time = time.time()
        self._presets: Dict[str, ExpressionPose] = self._build_expression_presets()

    @property
    def presets(self) -> Dict[str, ExpressionPose]:
        return self._presets

    def get_preset(self, name: str) -> ExpressionPose:
        return self._presets.get(name, self._presets["neutral"])

    def set_target_pose(self, pose: ExpressionPose):
        self.target_pose = pose
        self.s_eye_w_l.set_target(pose.eye_w_l)
        self.s_eye_w_r.set_target(pose.eye_w_r)
        self.s_eye_h_l.set_target(pose.eye_h_l)
        self.s_eye_h_r.set_target(pose.eye_h_r)
        self.s_eye_spacing.set_target(pose.eye_spacing)
        self.s_eye_x_l.set_target(pose.eye_x_l)
        self.s_eye_x_r.set_target(pose.eye_x_r)
        self.s_eye_y_l.set_target(pose.eye_y_l)
        self.s_eye_y_r.set_target(pose.eye_y_r)
        self.s_eye_rot_l.set_target(pose.eye_rot_l)
        self.s_eye_rot_r.set_target(pose.eye_rot_r)
        self.s_eye_round_l.set_target(pose.eye_roundness_l)
        self.s_eye_round_r.set_target(pose.eye_roundness_r)
        self.s_eye_squint_l.set_target(pose.eye_squint_l)
        self.s_eye_squint_r.set_target(pose.eye_squint_r)
        self.s_eye_arc_l.set_target(pose.eye_arc_l)
        self.s_eye_arc_r.set_target(pose.eye_arc_r)
        self.s_eye_tilt.set_target(pose.eye_tilt)
        self.s_eye_asym_y.set_target(pose.eye_asymmetry_y)
        self.s_eyelid_angle_l.set_target(pose.eyelid_angle_l)
        self.s_eyelid_angle_r.set_target(pose.eyelid_angle_r)
        self.s_eyelid_drop_l.set_target(pose.eyelid_drop_l)
        self.s_eyelid_drop_r.set_target(pose.eyelid_drop_r)
        self.s_lower_lid_l.set_target(pose.lower_lid_l)
        self.s_lower_lid_r.set_target(pose.lower_lid_r)
        self.s_orb_factor.set_target(1.0 if getattr(pose, "is_orb", False) else 0.0)

        self.s_head_rot_x.set_target(pose.head_rot_x)
        self.s_head_rot_y.set_target(pose.head_rot_y)
        self.s_head_rot_z.set_target(pose.head_rot_z)
        self.s_head_scale_x.set_target(pose.head_scale_x)
        self.s_head_scale_y.set_target(pose.head_scale_y)
        self.s_head_lean_x.set_target(pose.head_lean_x)
        self.s_head_lean_y.set_target(pose.head_lean_y)

        self.s_hand_vis_l.set_target(pose.hand_visible_l)
        self.s_hand_vis_r.set_target(pose.hand_visible_r)
        self.s_hand_l_x.set_target(pose.hand_l_x)
        self.s_hand_l_y.set_target(pose.hand_l_y)
        self.s_hand_r_x.set_target(pose.hand_r_x)
        self.s_hand_r_y.set_target(pose.hand_r_y)
        self.s_hand_rot_l.set_target(pose.hand_rot_l)
        self.s_hand_rot_r.set_target(pose.hand_rot_r)

        self.s_squash_x.set_target(pose.squash_x)
        self.s_squash_y.set_target(pose.squash_y)
        self.s_recoil_y.set_target(pose.recoil_y)
        self.s_morph_sq.set_target(pose.morph_squareness)

        self.s_ear_perk_l.set_target(pose.ear_perk_l)
        self.s_ear_perk_r.set_target(pose.ear_perk_r)
        self.s_ear_rot_l.set_target(pose.ear_rot_l)
        self.s_ear_rot_r.set_target(pose.ear_rot_r)
        self.s_ear_droop.set_target(pose.ear_droop)
        self.s_ear_wiggle.set_target(pose.ear_wiggle)
        self.s_tail_angle.set_target(pose.tail_angle)
        self.s_tail_wag.set_target(pose.tail_wag)
        self.s_arm_l_rot.set_target(pose.arm_l_rot)
        self.s_arm_r_rot.set_target(pose.arm_r_rot)
        self.s_arm_l_y.set_target(pose.arm_l_y)
        self.s_arm_r_y.set_target(pose.arm_r_y)
        self.s_foot_l_y.set_target(pose.foot_l_y)
        self.s_foot_r_y.set_target(pose.foot_r_y)
        self.s_cheek_intensity.set_target(pose.cheek_intensity)
        self.s_body_bounce_y.set_target(pose.body_bounce_y)
        self.s_body_tilt_z.set_target(pose.body_tilt_z)

    def snap_to_pose(self, pose: ExpressionPose):
        """Immediately snaps all harmonic spring dampers and current pose to the target pose."""
        self.set_target_pose(pose)
        for s in (
            self.s_eye_w_l, self.s_eye_w_r, self.s_eye_h_l, self.s_eye_h_r,
            self.s_eye_spacing, self.s_eye_x_l, self.s_eye_x_r, self.s_eye_y_l, self.s_eye_y_r,
            self.s_eye_rot_l, self.s_eye_rot_r, self.s_eye_round_l, self.s_eye_round_r,
            self.s_eye_squint_l, self.s_eye_squint_r, self.s_eye_arc_l, self.s_eye_arc_r,
            self.s_eye_tilt, self.s_eye_asym_y,
            self.s_eyelid_angle_l, self.s_eyelid_angle_r,
            self.s_eyelid_drop_l, self.s_eyelid_drop_r,
            self.s_lower_lid_l, self.s_lower_lid_r, self.s_orb_factor,
            self.s_head_rot_x, self.s_head_rot_y,
            self.s_head_rot_z, self.s_head_scale_x, self.s_head_scale_y, self.s_head_lean_x,
            self.s_head_lean_y, self.s_hand_vis_l, self.s_hand_vis_r, self.s_hand_l_x,
            self.s_hand_l_y, self.s_hand_r_x, self.s_hand_r_y, self.s_hand_rot_l,
            self.s_hand_rot_r, self.s_squash_x, self.s_squash_y,
            self.s_recoil_y, self.s_morph_sq,
            self.s_ear_perk_l, self.s_ear_perk_r, self.s_ear_rot_l, self.s_ear_rot_r,
            self.s_ear_droop, self.s_ear_wiggle, self.s_tail_angle, self.s_tail_wag,
            self.s_arm_l_rot, self.s_arm_r_rot, self.s_arm_l_y, self.s_arm_r_y,
            self.s_foot_l_y, self.s_foot_r_y, self.s_cheek_intensity,
            self.s_body_bounce_y, self.s_body_tilt_z,
        ):
            s.snap_to(s.target)
        self.update(dt=0.016)

    def reset_to_neutral(self):
        """Smoothly transition all rig channels back to neutral."""
        self.apply_preset("neutral")

    def apply_preset(self, name: str):
        preset = self.get_preset(name)
        self.set_target_pose(preset)

    def get_current_pose(self) -> ExpressionPose:
        return self.current_pose

    def update(self, dt: Optional[float] = None) -> ExpressionPose:
        now = time.time()
        if dt is None:
            dt = now - self._last_tick_time
        self._last_tick_time = now

        p = self.current_pose
        p.name = self.target_pose.name

        p.eye_w_l = self.s_eye_w_l.update(dt)
        p.eye_w_r = self.s_eye_w_r.update(dt)
        p.eye_h_l = self.s_eye_h_l.update(dt)
        p.eye_h_r = self.s_eye_h_r.update(dt)
        p.eye_spacing = self.s_eye_spacing.update(dt)
        p.eye_x_l = self.s_eye_x_l.update(dt)
        p.eye_x_r = self.s_eye_x_r.update(dt)
        p.eye_y_l = self.s_eye_y_l.update(dt)
        p.eye_y_r = self.s_eye_y_r.update(dt)
        p.eye_rot_l = self.s_eye_rot_l.update(dt)
        p.eye_rot_r = self.s_eye_rot_r.update(dt)
        p.eye_roundness_l = self.s_eye_round_l.update(dt)
        p.eye_roundness_r = self.s_eye_round_r.update(dt)
        p.eye_squint_l = self.s_eye_squint_l.update(dt)
        p.eye_squint_r = self.s_eye_squint_r.update(dt)
        p.eye_arc_l = self.s_eye_arc_l.update(dt)
        p.eye_arc_r = self.s_eye_arc_r.update(dt)
        p.eye_tilt = self.s_eye_tilt.update(dt)
        p.eye_asymmetry_y = self.s_eye_asym_y.update(dt)
        p.eyelid_angle_l = self.s_eyelid_angle_l.update(dt)
        p.eyelid_angle_r = self.s_eyelid_angle_r.update(dt)
        p.eyelid_drop_l = self.s_eyelid_drop_l.update(dt)
        p.eyelid_drop_r = self.s_eyelid_drop_r.update(dt)
        p.lower_lid_l = self.s_lower_lid_l.update(dt)
        p.lower_lid_r = self.s_lower_lid_r.update(dt)
        p.orb_factor = self.s_orb_factor.update(dt)
        p.is_orb = getattr(self.target_pose, "is_orb", False)

        p.head_rot_x = self.s_head_rot_x.update(dt)
        p.head_rot_y = self.s_head_rot_y.update(dt)
        p.head_rot_z = self.s_head_rot_z.update(dt)
        p.head_scale_x = self.s_head_scale_x.update(dt)
        p.head_scale_y = self.s_head_scale_y.update(dt)
        p.head_lean_x = self.s_head_lean_x.update(dt)
        p.head_lean_y = self.s_head_lean_y.update(dt)

        p.hand_visible_l = self.s_hand_vis_l.update(dt)
        p.hand_visible_r = self.s_hand_vis_r.update(dt)
        p.hand_l_x = self.s_hand_l_x.update(dt)
        p.hand_l_y = self.s_hand_l_y.update(dt)
        p.hand_r_x = self.s_hand_r_x.update(dt)
        p.hand_r_y = self.s_hand_r_y.update(dt)
        p.hand_rot_l = self.s_hand_rot_l.update(dt)
        p.hand_rot_r = self.s_hand_rot_r.update(dt)

        p.squash_x = self.s_squash_x.update(dt)
        p.squash_y = self.s_squash_y.update(dt)
        p.recoil_y = self.s_recoil_y.update(dt)
        p.morph_squareness = self.s_morph_sq.update(dt)

        p.ear_perk_l = self.s_ear_perk_l.update(dt)
        p.ear_perk_r = self.s_ear_perk_r.update(dt)
        p.ear_rot_l = self.s_ear_rot_l.update(dt)
        p.ear_rot_r = self.s_ear_rot_r.update(dt)
        p.ear_droop = self.s_ear_droop.update(dt)
        p.ear_wiggle = self.s_ear_wiggle.update(dt)
        p.tail_angle = self.s_tail_angle.update(dt)
        p.tail_wag = self.s_tail_wag.update(dt)
        p.arm_l_rot = self.s_arm_l_rot.update(dt)
        p.arm_r_rot = self.s_arm_r_rot.update(dt)
        p.arm_l_y = self.s_arm_l_y.update(dt)
        p.arm_r_y = self.s_arm_r_y.update(dt)
        p.foot_l_y = self.s_foot_l_y.update(dt)
        p.foot_r_y = self.s_foot_r_y.update(dt)
        p.cheek_intensity = self.s_cheek_intensity.update(dt)
        p.body_bounce_y = self.s_body_bounce_y.update(dt)
        p.body_tilt_z = self.s_body_tilt_z.update(dt)

        return p

    def trigger_squash(self, squash_y: float = 0.84, recoil_y: float = -4.5):
        self.s_squash_y.snap_to(squash_y)
        self.s_squash_x.snap_to(1.0 + (1.0 - squash_y) * 1.1)
        self.s_recoil_y.snap_to(recoil_y)

    def _build_expression_presets(self) -> Dict[str, ExpressionPose]:
        """Construct the authoritative expressive poses including the canonical emotion states."""
        return {
            # ── 1. Neutral & Everyday Expressions ─────────────────────────
            # NEUTRAL: Calm, clean vertical pills, neutral posture, hands hidden
            "neutral": ExpressionPose(
                name="neutral",
                eye_w_l=1.0, eye_w_r=1.0, eye_h_l=1.0, eye_h_r=1.0,
                eye_roundness_l=1.0, eye_roundness_r=1.0,
                eyelid_angle_l=0.0, eyelid_angle_r=0.0,
                eyelid_drop_l=0.0, eyelid_drop_r=0.0,
                head_scale_x=1.0, head_scale_y=1.0, head_rot_z=0.0, head_lean_y=0.0,
                hand_visible_l=0.0, hand_visible_r=0.0,
                ear_perk_l=0.1, ear_perk_r=0.1, tail_wag=0.20, cheek_intensity=1.0,
            ),

            # RELAXED: Softer eye geometry, slight eyelid drop, calm gentle presence
            "relaxed": ExpressionPose(
                name="relaxed",
                eye_w_l=1.05, eye_w_r=1.05, eye_h_l=0.88, eye_h_r=0.88,
                eyelid_drop_l=0.18, eyelid_drop_r=0.18,
                eyelid_angle_l=0.0, eyelid_angle_r=0.0,
                head_rot_z=1.5, head_lean_y=0.8, head_scale_y=0.98,
                hand_visible_l=0.0, hand_visible_r=0.0,
            ),

            # SLEEPY: Heavy partially-lowered eyelids, reduced height, slow calm posture
            "sleepy": ExpressionPose(
                name="sleepy",
                eye_w_l=1.14, eye_w_r=1.14, eye_h_l=0.55, eye_h_r=0.55,
                eyelid_drop_l=0.48, eyelid_drop_r=0.48,
                lower_lid_l=0.10, lower_lid_r=0.10,
                eye_y_l=1.0, eye_y_r=1.0,
                head_rot_x=3.0, head_rot_z=1.2, head_lean_y=2.0,
                hand_visible_l=0.0, hand_visible_r=0.0,
                ear_perk_l=-0.45, ear_perk_r=-0.45, ear_droop=0.55,
                tail_wag=0.05, cheek_intensity=0.75, body_tilt_z=1.5,
            ),

            # CONFIDENT: Controlled steady gaze, slightly narrowed, composed posture
            "confident": ExpressionPose(
                name="confident",
                eye_w_l=1.08, eye_w_r=1.08, eye_h_l=0.88, eye_h_r=0.88,
                eyelid_angle_l=8.0, eyelid_angle_r=8.0,
                eyelid_drop_l=0.20, eyelid_drop_r=0.20,
                lower_lid_l=0.10, lower_lid_r=0.10,
                head_rot_x=-2.0, head_lean_y=-1.2, head_scale_x=1.03, head_scale_y=1.02,
                hand_visible_l=0.0, hand_visible_r=0.0,
            ),

            # ATTENTIVE: Tall focused pills, forward attention posture
            "attentive": ExpressionPose(
                name="attentive",
                eye_w_l=1.10, eye_w_r=1.10, eye_h_l=1.35, eye_h_r=1.35,
                head_scale_y=1.04, head_lean_y=-2.0,
                hand_visible_l=0.0, hand_visible_r=0.0,
            ),

            # LISTENING: Taller focused oval eyes, forward lean, attentive head tilt
            "listening": ExpressionPose(
                name="listening",
                eye_w_l=1.12, eye_w_r=1.12, eye_h_l=1.22, eye_h_r=1.22,
                head_rot_x=-1.8, head_rot_z=-2.0, head_lean_y=-2.2,
                head_scale_x=1.03, head_scale_y=1.03,
                hand_visible_l=0.0, hand_visible_r=0.0,
                ear_perk_l=0.85, ear_perk_r=0.85, ear_rot_l=-6.0, ear_rot_r=6.0,
                ear_wiggle=0.25, tail_wag=0.35, cheek_intensity=1.05, body_tilt_z=-1.5,
            ),

            # CALM: Quiet awake resting presence
            "calm": ExpressionPose(
                name="calm",
                eye_w_l=1.0, eye_w_r=1.0, eye_h_l=0.96, eye_h_r=0.96,
                head_scale_y=0.98, head_lean_y=0.6,
                hand_visible_l=0.0, hand_visible_r=0.0,
            ),

            # ── 2. Positive Emotions ─────────────────────────────────────
            # HAPPY: Clearly upturned smiling crescent arc eyes (^ ^), warm head lift
            "happy": ExpressionPose(
                name="happy",
                eye_w_l=1.22, eye_w_r=1.22, eye_h_l=1.10, eye_h_r=1.10,
                eye_arc_l=1.0, eye_arc_r=1.0,
                head_rot_x=-2.0, head_rot_z=1.5, head_lean_y=-2.5,
                hand_visible_l=0.85, hand_visible_r=0.85,
                hand_l_x=-2.5, hand_l_y=-3.5, hand_r_x=2.5, hand_r_y=-3.5,
                hand_rot_l=-12.0, hand_rot_r=12.0,
                ear_perk_l=0.75, ear_perk_r=0.75, ear_wiggle=0.55,
                tail_angle=12.0, tail_wag=0.90, arm_l_rot=-35.0, arm_r_rot=35.0,
                arm_l_y=-2.0, arm_r_y=-2.0, foot_l_y=-1.5, foot_r_y=-1.5,
                cheek_intensity=1.35, body_bounce_y=-2.5,
            ),

            # EXCITED: Energetic large joyful crescents, vertical bounce lift
            "excited": ExpressionPose(
                name="excited",
                eye_w_l=1.28, eye_w_r=1.28, eye_h_l=1.22, eye_h_r=1.22,
                eye_arc_l=1.15, eye_arc_r=1.15,
                head_rot_x=-2.5, head_rot_z=2.0, head_lean_y=-4.0,
                squash_x=1.10, squash_y=0.92, recoil_y=-4.0,
                hand_visible_l=1.0, hand_visible_r=1.0,
                hand_l_x=-3.5, hand_l_y=-6.0, hand_r_x=3.5, hand_r_y=-6.0,
                hand_rot_l=-18.0, hand_rot_r=18.0,
            ),

            # AMUSED: Strongly curved playful eyes, head tilt, joyful compression
            "amused": ExpressionPose(
                name="amused",
                eye_w_l=1.20, eye_w_r=1.20, eye_h_l=1.02, eye_h_r=1.02,
                eye_arc_l=1.05, eye_arc_r=1.05,
                head_rot_z=4.0, head_rot_x=-1.5, head_lean_y=-1.8, head_lean_x=1.2,
                hand_visible_l=0.0, hand_visible_r=0.75,
                hand_r_x=2.0, hand_r_y=-2.0,
            ),

            # PROUD: Puffed posture, chin up, confident crescent eyes, hands on rim
            "proud": ExpressionPose(
                name="proud",
                eye_w_l=1.16, eye_w_r=1.16, eye_h_l=1.02, eye_h_r=1.02,
                eye_arc_l=0.85, eye_arc_r=0.85,
                head_rot_x=-3.5, head_lean_y=-2.5, head_scale_x=1.05, head_scale_y=1.06,
                hand_visible_l=0.85, hand_visible_r=0.85,
                hand_l_x=-2.0, hand_l_y=1.0, hand_r_x=2.0, hand_r_y=1.0,
                hand_rot_l=-5.0, hand_rot_r=5.0,
            ),

            # CELEBRATING: Distinct joyful curved eyes, celebratory bounce
            "celebrating": ExpressionPose(
                name="celebrating",
                eye_w_l=1.25, eye_w_r=1.25, eye_h_l=1.15, eye_h_r=1.15,
                eye_arc_l=1.10, eye_arc_r=1.10,
                head_rot_x=-2.8, head_rot_z=2.5, head_lean_y=-3.8,
                squash_y=1.12, recoil_y=-4.5,
                hand_visible_l=1.0, hand_visible_r=1.0,
                hand_l_x=-3.0, hand_l_y=-5.0, hand_r_x=3.0, hand_r_y=-5.0,
                hand_rot_l=-15.0, hand_rot_r=15.0,
            ),
            "celebrate": ExpressionPose(
                name="celebrate",
                eye_w_l=1.25, eye_w_r=1.25, eye_h_l=1.15, eye_h_r=1.15,
                eye_arc_l=1.10, eye_arc_r=1.10,
                head_rot_x=-2.8, head_rot_z=2.5, head_lean_y=-3.8,
                squash_y=1.12, recoil_y=-4.5,
                hand_visible_l=1.0, hand_visible_r=1.0,
                hand_l_x=-3.0, hand_l_y=-5.0, hand_r_x=3.0, hand_r_y=-5.0,
                hand_rot_l=-15.0, hand_rot_r=15.0,
            ),
            "celebration": ExpressionPose(
                name="celebration",
                eye_w_l=1.25, eye_w_r=1.25, eye_h_l=1.15, eye_h_r=1.15,
                eye_arc_l=1.10, eye_arc_r=1.10,
                head_rot_x=-2.8, head_rot_z=2.5, head_lean_y=-3.8,
                squash_y=1.12, recoil_y=-4.5,
                hand_visible_l=1.0, hand_visible_r=1.0,
                hand_l_x=-3.0, hand_l_y=-5.0, hand_r_x=3.0, hand_r_y=-5.0,
                hand_rot_l=-15.0, hand_rot_r=15.0,
            ),
            "success_happy": ExpressionPose(
                name="success_happy",
                eye_w_l=1.15, eye_w_r=1.15, eye_h_l=1.0, eye_h_r=1.0,
                eye_arc_l=0.95, eye_arc_r=0.95,
                head_rot_x=-2.5, head_rot_z=2.0, head_lean_y=-3.2,
                hand_visible_l=1.0, hand_visible_r=1.0,
                hand_l_x=-3.0, hand_l_y=-5.0, hand_r_x=3.0, hand_r_y=-5.0,
                hand_rot_l=-15.0, hand_rot_r=15.0,
                ear_perk_l=0.95, ear_perk_r=0.95, ear_wiggle=0.75,
                tail_angle=16.0, tail_wag=1.0, arm_l_rot=-45.0, arm_r_rot=45.0,
                arm_l_y=-3.0, arm_r_y=-3.0, foot_l_y=-2.5, foot_r_y=-2.5,
                cheek_intensity=1.45, body_bounce_y=-3.5,
            ),
            "satisfied": ExpressionPose(
                name="satisfied",
                eye_w_l=1.12, eye_w_r=1.12, eye_h_l=0.95, eye_h_r=0.95,
                eye_arc_l=0.90, eye_arc_r=0.90,
                head_rot_z=1.2, head_lean_y=0.5,
                hand_visible_l=0.0, hand_visible_r=0.0,
            ),
            "playful": ExpressionPose(
                name="playful",
                eye_w_l=1.15, eye_w_r=1.15, eye_h_l=1.10, eye_h_r=0.40,
                eye_arc_l=1.0, eye_arc_r=0.0, eye_roundness_r=0.20, eye_squint_r=0.85,
                head_rot_z=7.5, head_lean_x=2.2, head_lean_y=-2.5,
                hand_visible_l=0.90, hand_visible_r=0.0,
                hand_l_x=3.0, hand_l_y=-3.5, hand_rot_l=15.0,
            ),

            # ── 3. Negative & Concerned Emotions ──────────────────────────
            # ANGRY: Inward-slanted upper eyelid brows (/ \), narrowed tense eyes
            "angry": ExpressionPose(
                name="angry",
                eye_w_l=1.24, eye_w_r=1.24, eye_h_l=0.62, eye_h_r=0.62,
                eyelid_angle_l=22.0, eyelid_angle_r=22.0,
                eyelid_drop_l=0.38, eyelid_drop_r=0.38,
                lower_lid_l=0.12, lower_lid_r=0.12,
                head_rot_x=3.5, head_lean_y=1.2, head_scale_x=1.04, head_scale_y=0.96,
                hand_visible_l=0.0, hand_visible_r=0.0,
                ear_perk_l=0.4, ear_perk_r=0.4, ear_rot_l=14.0, ear_rot_r=-14.0,
                tail_angle=-12.0, arm_l_rot=15.0, arm_r_rot=-15.0,
                cheek_intensity=1.30, body_tilt_z=-2.0,
            ),

            # SAD: Drooping outward-slanted eyelids (\ /), lowered gaze, drooping posture
            "sad": ExpressionPose(
                name="sad",
                eye_w_l=0.96, eye_w_r=0.96, eye_h_l=0.76, eye_h_r=0.76,
                eyelid_angle_l=-16.0, eyelid_angle_r=-16.0,
                eyelid_drop_l=0.32, eyelid_drop_r=0.32,
                eye_y_l=1.5, eye_y_r=1.5,
                head_rot_x=3.2, head_rot_z=-2.2, head_lean_y=2.5,
                hand_visible_l=0.0, hand_visible_r=0.0,
                ear_perk_l=-0.70, ear_perk_r=-0.70, ear_droop=0.80,
                ear_rot_l=-20.0, ear_rot_r=20.0, tail_angle=-18.0, tail_wag=0.05,
                cheek_intensity=0.70, body_bounce_y=1.5, body_tilt_z=-2.5,
            ),

            # CONCERNED: Downturned worried arc (\ /), asymmetric tilt, head lowered
            "concerned": ExpressionPose(
                name="concerned",
                eye_w_l=1.12, eye_w_r=1.12, eye_h_l=0.85, eye_h_r=0.85,
                eye_rot_l=12.0, eye_rot_r=-12.0, eye_arc_l=-0.55, eye_arc_r=-0.55,
                eyelid_angle_l=-10.0, eyelid_angle_r=-10.0,
                eyelid_drop_l=0.20, eyelid_drop_r=0.20,
                eye_y_l=1.2, eye_y_r=1.2,
                head_rot_x=2.5, head_rot_z=-3.2, head_lean_y=2.0,
                hand_visible_l=0.0, hand_visible_r=0.0,
            ),
            "error_concerned": ExpressionPose(
                name="error_concerned",
                eye_w_l=1.12, eye_w_r=1.12, eye_h_l=0.85, eye_h_r=0.85,
                eye_rot_l=12.0, eye_rot_r=-12.0, eye_arc_l=-0.55, eye_arc_r=-0.55,
                eyelid_angle_l=-10.0, eyelid_angle_r=-10.0,
                eyelid_drop_l=0.20, eyelid_drop_r=0.20,
                eye_y_l=1.2, eye_y_r=1.2,
                head_rot_x=2.5, head_rot_z=-3.2, head_lean_y=2.0,
                hand_visible_l=0.0, hand_visible_r=0.0,
                ear_perk_l=-0.40, ear_perk_r=-0.40, ear_droop=0.45,
                tail_angle=-10.0, tail_wag=0.08, cheek_intensity=0.85, body_tilt_z=-3.0,
            ),

            # SCARED: Tense widened circular orbs, alert recoil, defensive hands
            "scared": ExpressionPose(
                name="scared",
                is_orb=True,
                eye_w_l=1.30, eye_w_r=1.30, eye_h_l=1.30, eye_h_r=1.30,
                eye_y_l=-1.0, eye_y_r=-1.0,
                head_scale_x=0.94, head_scale_y=1.08, recoil_y=3.5, head_lean_y=-2.0,
                hand_visible_l=0.80, hand_visible_r=0.80,
                hand_l_x=-2.0, hand_l_y=-1.5, hand_r_x=2.0, hand_r_y=-1.5,
            ),

            # APOLOGETIC: Shy downcast side glance, gentle hesitant hands
            "apologetic": ExpressionPose(
                name="apologetic",
                eye_w_l=0.96, eye_w_r=0.96, eye_h_l=0.82, eye_h_r=0.82,
                eyelid_angle_l=-12.0, eyelid_angle_r=-12.0,
                eyelid_drop_l=0.26, eyelid_drop_r=0.26,
                eye_x_l=1.2, eye_x_r=1.2, eye_y_l=1.5, eye_y_r=1.5,
                head_rot_x=4.0, head_rot_z=-3.2, head_lean_y=2.8,
                hand_visible_l=0.45, hand_visible_r=0.45,
                hand_l_x=1.0, hand_l_y=3.5, hand_r_x=-1.0, hand_r_y=3.5,
            ),

            # FRUSTRATED: Tight compressed flat eyes with inward slant, squashed head
            "frustrated": ExpressionPose(
                name="frustrated",
                eye_w_l=1.25, eye_w_r=1.25, eye_h_l=0.55, eye_h_r=0.55,
                eyelid_angle_l=14.0, eyelid_angle_r=14.0,
                eyelid_drop_l=0.28, eyelid_drop_r=0.28,
                lower_lid_l=0.12, lower_lid_r=0.12,
                squash_x=1.15, squash_y=0.85, head_rot_x=3.0, head_lean_y=1.8,
                hand_visible_l=0.0, hand_visible_r=0.0,
            ),
            "annoyed": ExpressionPose(
                name="annoyed",
                eye_w_l=1.28, eye_w_r=1.28, eye_h_l=0.48, eye_h_r=0.48,
                eyelid_angle_l=12.0, eyelid_angle_r=12.0,
                eyelid_drop_l=0.30, eyelid_drop_r=0.30,
                head_rot_x=2.0, head_rot_z=-2.5, head_lean_y=1.2,
                hand_visible_l=0.0, hand_visible_r=0.0,
            ),

            # ── 4. Cognitive & Social Expressions ─────────────────────────
            # CONFUSED: Priority expression: Strong puppy tilt, left eye wide/raised, right eye squinted quizzical slit
            "confused": ExpressionPose(
                name="confused",
                head_rot_z=-10.5, head_lean_x=-2.5, head_lean_y=-1.2,
                eye_w_l=1.24, eye_h_l=1.35, eye_y_l=-1.5,
                eye_w_r=0.88, eye_h_r=0.48, eye_squint_r=0.80,
                eyelid_angle_r=18.0, eyelid_drop_r=0.35, eye_y_r=1.0,
                eye_asymmetry_y=-2.5,
                hand_visible_l=0.0, hand_visible_r=0.0,
                ear_perk_l=0.45, ear_perk_r=-0.15, ear_rot_l=-12.0, ear_rot_r=6.0,
                tail_wag=0.15, body_tilt_z=-5.0,
            ),

            # CURIOUS: Inquisitive head tilt, attentive raised eye, one hand touching ledge
            "curious": ExpressionPose(
                name="curious",
                head_rot_z=8.5, head_rot_x=-1.5, head_lean_x=2.5, head_lean_y=-1.2,
                eye_w_l=1.14, eye_w_r=0.96, eye_h_l=1.32, eye_h_r=0.90,
                eye_asymmetry_y=-1.8, eye_tilt=3.0,
                hand_visible_l=0.0, hand_visible_r=0.85,
                hand_r_x=1.5, hand_r_y=-1.5, hand_rot_r=-8.0,
                ear_perk_l=0.65, ear_perk_r=0.30, ear_rot_l=8.0, ear_rot_r=14.0,
                tail_wag=0.45, arm_r_rot=-18.0, cheek_intensity=1.10, body_tilt_z=4.5,
            ),

            # SUSPICIOUS: Half-lidded eyes, asymmetric squint, sideways gaze
            "suspicious": ExpressionPose(
                name="suspicious",
                head_rot_z=-4.5, head_rot_x=1.5, head_lean_x=-1.5,
                eye_w_l=1.16, eye_w_r=1.16,
                eye_h_l=0.75, eyelid_drop_l=0.42, lower_lid_l=0.10,
                eye_h_r=0.65, eyelid_drop_r=0.52, lower_lid_r=0.06,
                eye_x_l=-2.0, eye_x_r=-2.0,
                hand_visible_l=0.0, hand_visible_r=0.0,
            ),

            # SURPRISED / SURPRISE: Enlarged wide round orbs (+45%), backward recoil, defensive hands
            "surprise": ExpressionPose(
                name="surprise",
                is_orb=True,
                eye_w_l=1.45, eye_w_r=1.45, eye_h_l=1.45, eye_h_r=1.45,
                eye_spacing=1.12, head_scale_x=0.95, head_scale_y=1.10,
                head_lean_y=-3.5, recoil_y=4.5,
                hand_visible_l=0.85, hand_visible_r=0.85,
                hand_l_x=-2.5, hand_l_y=-2.0, hand_r_x=2.5, hand_r_y=-2.0,
            ),
            "surprised": ExpressionPose(
                name="surprised",
                is_orb=True,
                eye_w_l=1.45, eye_w_r=1.45, eye_h_l=1.45, eye_h_r=1.45,
                eye_spacing=1.12, head_scale_x=0.95, head_scale_y=1.10,
                head_lean_y=-3.5, recoil_y=4.5,
                hand_visible_l=0.85, hand_visible_r=0.85,
                hand_l_x=-2.5, hand_l_y=-2.0, hand_r_x=2.5, hand_r_y=-2.0,
                ear_perk_l=1.0, ear_perk_r=1.0, ear_rot_l=-10.0, ear_rot_r=10.0,
                tail_angle=15.0, arm_l_rot=-30.0, arm_r_rot=30.0,
                foot_l_y=-1.5, foot_r_y=-1.5, body_bounce_y=-2.0,
            ),

            # THINKING: Gentle upward gaze, slight head tilt, one ear angled, balanced thoughtful eyes
            "thinking": ExpressionPose(
                name="thinking",
                eye_x_l=0.9, eye_x_r=0.9, eye_y_l=-1.1, eye_y_r=-1.1,
                eye_w_l=1.00, eye_w_r=1.00, eye_h_l=0.94, eye_h_r=0.94,
                eyelid_drop_l=0.14, eyelid_drop_r=0.14,
                head_rot_x=-1.6, head_rot_z=6.5, head_lean_x=1.0, head_lean_y=-0.8,
                hand_visible_l=0.0, hand_visible_r=0.0,
                ear_perk_l=0.30, ear_perk_r=0.58, ear_rot_l=-4.0, ear_rot_r=14.0,
                tail_wag=0.15, arm_r_rot=-12.0, body_tilt_z=4.5,
            ),

            # OBSERVING: Focused, slightly narrowed forward gaze, attentive presence
            "observing": ExpressionPose(
                name="observing",
                eye_w_l=1.10, eye_w_r=1.10, eye_h_l=1.18, eye_h_r=1.18,
                eyelid_drop_l=0.12, eyelid_drop_r=0.12,
                head_rot_x=-1.2, head_lean_y=-1.2,
                hand_visible_l=0.0, hand_visible_r=0.0,
            ),

            # GREETING (Warm friendly wave)
            "greeting": ExpressionPose(
                name="greeting",
                eye_w_l=1.10, eye_w_r=1.10, eye_h_l=1.08, eye_h_r=1.08,
                eye_arc_l=0.42, eye_arc_r=0.42,
                head_rot_z=-3.5, head_lean_y=-1.6, head_lean_x=1.2,
                hand_visible_l=1.0, hand_visible_r=0.35,
                hand_l_x=2.4, hand_l_y=-5.5, hand_rot_l=18.0,
                hand_r_x=1.5, hand_r_y=2.0,
            ),

            # WORKING (Focused posture)
            "working": ExpressionPose(
                name="working",
                eye_w_l=0.98, eye_w_r=0.98, eye_h_l=1.02, eye_h_r=1.02,
                head_rot_x=1.8, head_rot_z=-1.2, head_lean_y=0.5,
                hand_visible_l=0.0, hand_visible_r=0.0,
                ear_perk_l=0.45, ear_perk_r=0.45, tail_wag=0.25, body_tilt_z=-1.0,
            ),

            # SPEAKING (Lively conversational cadence with expressive right-hand gesture)
            "speaking": ExpressionPose(
                name="speaking",
                eye_w_l=1.06, eye_w_r=1.06, eye_h_l=1.12, eye_h_r=1.12,
                head_rot_x=-1.0, head_rot_z=1.5, head_lean_y=-1.4,
                hand_visible_l=0.0, hand_visible_r=0.75,
                hand_r_x=2.2, hand_r_y=0.8, hand_rot_r=-12.0,
                ear_perk_l=0.50, ear_perk_r=0.50, ear_wiggle=0.35,
                tail_wag=0.55, arm_r_rot=-22.0, cheek_intensity=1.15,
            ),

            # SHY: Averted gaze, subtle blush, tucked arms, gentle ear tilt
            "shy": ExpressionPose(
                name="shy",
                eye_w_l=0.95, eye_w_r=0.95, eye_h_l=0.90, eye_h_r=0.90,
                eye_x_l=-0.7, eye_x_r=-0.7, eye_y_l=0.4, eye_y_r=0.4,
                eyelid_drop_l=0.14, eyelid_drop_r=0.14,
                head_rot_x=2.2, head_rot_z=-4.5, head_lean_x=-1.2, head_lean_y=0.8,
                hand_visible_l=0.0, hand_visible_r=0.0,
                ear_perk_l=-0.15, ear_perk_r=-0.15, ear_rot_l=-8.0, ear_rot_r=8.0,
                tail_angle=-8.0, tail_wag=0.18, arm_l_rot=14.0, arm_r_rot=-14.0,
                cheek_intensity=1.55, body_tilt_z=-3.5,
            ),

            # Interactive Click Reaction
            "click_reaction": ExpressionPose(
                name="click_reaction",
                eye_w_l=1.18, eye_w_r=1.18, eye_h_l=0.78, eye_h_r=0.78,
                squash_x=1.16, squash_y=0.84, recoil_y=-4.5, head_rot_z=3.0,
                hand_visible_l=0.0, hand_visible_r=0.0,
            ),

            # Petting
            "petting": ExpressionPose(
                name="petting",
                eye_w_l=1.12, eye_w_r=1.12, eye_h_l=1.0, eye_h_r=1.0,
                eye_arc_l=0.95, eye_arc_r=0.95,
                squash_x=1.08, squash_y=0.92, recoil_y=-2.2, head_rot_z=-1.5,
                hand_visible_l=0.0, hand_visible_r=0.0,
            ),

            # Dizzy
            "dizzy": ExpressionPose(
                name="dizzy",
                eye_w_l=0.85, eye_w_r=0.85, eye_h_l=1.15, eye_h_r=1.15,
                eye_rot_l=25.0, eye_rot_r=-25.0, eye_asymmetry_y=2.5,
                head_rot_z=12.0, head_lean_x=2.5, head_lean_y=1.0,
                hand_visible_l=0.6, hand_visible_r=0.6,
                hand_l_x=-2.0, hand_l_y=3.0, hand_r_x=3.0, hand_r_y=-1.0,
            ),

            # Slap Impact
            "slap_impact": ExpressionPose(
                name="slap_impact",
                eye_w_l=1.35, eye_w_r=1.35, eye_h_l=0.40, eye_h_r=0.40,
                head_rot_z=-8.0, head_lean_x=4.0, head_lean_y=2.0,
                squash_x=1.24, squash_y=0.78, recoil_y=-6.0,
                hand_visible_l=0.8, hand_visible_r=0.8,
                hand_l_x=4.0, hand_l_y=2.0, hand_r_x=5.0, hand_r_y=2.0,
            ),

            # Transformation Silly
            "transformation_silly": ExpressionPose(
                name="transformation_silly",
                eye_w_l=1.18, eye_w_r=1.18, eye_h_l=0.75, eye_h_r=0.75,
                eye_roundness_l=0.7, eye_roundness_r=0.7,
                head_scale_x=1.12, head_scale_y=0.92,
                morph_squareness=0.85,
                hand_visible_l=0.85, hand_visible_r=0.85,
                hand_l_x=-4.0, hand_l_y=-2.0, hand_r_x=4.0, hand_r_y=-2.0,
                hand_rot_l=-10.0, hand_rot_r=10.0,
            ),

            # DYNAMIC ISLAND WALL/LEDGE PEEK CHOREOGRAPHY POSES
            "peek_hand_emerge": ExpressionPose(
                name="peek_hand_emerge",
                eye_w_l=1.0, eye_w_r=1.0, eye_h_l=0.90, eye_h_r=0.90,
                head_lean_y=3.0, head_rot_z=0.0, # Head tucks behind ledge
                hand_visible_l=0.85, hand_visible_r=0.85,
                hand_l_x=-2.0, hand_l_y=-2.0, hand_r_x=2.0, hand_r_y=-2.0,
            ),
            "peek_hand_support": ExpressionPose(
                name="peek_hand_support",
                eye_w_l=1.02, eye_w_r=1.02, eye_h_l=1.0, eye_h_r=1.0,
                head_lean_y=4.0, head_rot_z=0.0, # Head stays behind wall
                hand_visible_l=1.0, hand_visible_r=1.0, # Hands settle onto edge!
                hand_l_x=0.0, hand_l_y=-4.5, hand_r_x=0.0, hand_r_y=-4.5,
            ),
            "peek_head_rise": ExpressionPose(
                name="peek_head_rise",
                eye_w_l=1.18, eye_w_r=1.18, eye_h_l=1.20, eye_h_r=1.20,
                eye_y_l=-1.2, eye_y_r=-1.2,
                head_lean_y=-12.5, head_rot_z=2.0, # Head emerges over ledge!
                hand_visible_l=1.0, hand_visible_r=1.0,
                hand_l_x=0.0, hand_l_y=-4.5, hand_r_x=0.0, hand_r_y=-4.5, # Hands stay anchored!
            ),
            "peek_look_expression": ExpressionPose(
                name="peek_look_expression",
                eye_w_l=1.22, eye_w_r=1.22, eye_h_l=1.15, eye_h_r=1.15,
                eye_arc_l=0.85, eye_arc_r=0.85, # Cute curved eyes
                eye_x_l=1.2, eye_x_r=1.2, eye_y_l=-0.8, eye_y_r=-0.8,
                head_lean_y=-12.0, head_rot_z=3.5,
                hand_visible_l=1.0, hand_visible_r=1.0,
                hand_l_x=0.0, hand_l_y=-4.5, hand_r_x=0.0, hand_r_y=-4.5, # Hands stay anchored!
            ),
            "peek_hold": ExpressionPose(
                name="peek_hold",
                eye_w_l=1.18, eye_w_r=1.18, eye_h_l=1.12, eye_h_r=1.12,
                eye_arc_l=0.75, eye_arc_r=0.75,
                eye_x_l=0.4, eye_x_r=0.4,
                head_lean_y=-11.8, head_rot_z=2.0,
                hand_visible_l=1.0, hand_visible_r=1.0,
                hand_l_x=0.0, hand_l_y=-4.5, hand_r_x=0.0, hand_r_y=-4.5, # Hands stay anchored!
            ),
            "peek_head_retreat": ExpressionPose(
                name="peek_head_retreat",
                eye_w_l=1.05, eye_w_r=1.05, eye_h_l=1.0, eye_h_r=1.0,
                head_lean_y=3.5, head_rot_z=0.0, # Head ducks below ledge
                hand_visible_l=1.0, hand_visible_r=1.0, # Hands still on ledge!
                hand_l_x=0.0, hand_l_y=-4.5, hand_r_x=0.0, hand_r_y=-4.5,
            ),
            "peek_hand_release": ExpressionPose(
                name="peek_hand_release",
                eye_w_l=1.0, eye_w_r=1.0, eye_h_l=1.0, eye_h_r=1.0,
                head_lean_y=1.0, head_rot_z=0.0,
                hand_visible_l=0.35, hand_visible_r=0.35,
                hand_l_x=0.0, hand_l_y=1.5, hand_r_x=0.0, hand_r_y=1.5,
            ),

            # Drag and drop file poses
            "drop_target_squircle": ExpressionPose(
                name="drop_target_squircle",
                eye_w_l=1.12, eye_w_r=1.12, eye_h_l=1.14, eye_h_r=1.14,
                head_scale_x=1.06, head_scale_y=0.96, head_lean_y=-1.5,
                morph_squareness=1.0,
                hand_visible_l=0.0, hand_visible_r=0.0,
            ),
            "drop_received": ExpressionPose(
                name="drop_received",
                eye_w_l=1.18, eye_w_r=1.18, eye_h_l=0.88, eye_h_r=0.88,
                eye_arc_l=0.85, eye_arc_r=0.85,
                squash_x=1.16, squash_y=0.78, recoil_y=-2.0,
                head_lean_y=1.5, morph_squareness=0.75,
                hand_visible_l=0.0, hand_visible_r=0.0,
            ),
            "drop_celebrate": ExpressionPose(
                name="drop_celebrate",
                eye_w_l=1.15, eye_w_r=1.15, eye_h_l=1.02, eye_h_r=1.02,
                eye_arc_l=0.95, eye_arc_r=0.95,
                head_rot_x=-2.5, head_rot_z=1.5, head_lean_y=-3.5,
                squash_x=0.92, squash_y=1.12, recoil_y=-4.5,
                morph_squareness=0.0,
                hand_visible_l=1.0, hand_visible_r=1.0,
                hand_l_x=-2.5, hand_l_y=-4.5, hand_r_x=2.5, hand_r_y=-4.5,
                hand_rot_l=-15.0, hand_rot_r=15.0,
            ),
            "drop_rejected": ExpressionPose(
                name="drop_rejected",
                eye_w_l=1.10, eye_w_r=0.92, eye_h_l=0.82, eye_h_r=1.10,
                eye_asymmetry_y=1.2,
                head_rot_z=-4.5, head_lean_y=1.5,
                morph_squareness=0.0,
                hand_visible_l=0.0, hand_visible_r=0.0,
            ),
            # Arrival & Startup Intro Presets
            "arrival_emergence": ExpressionPose(
                name="arrival_emergence",
                eye_w_l=1.0, eye_w_r=1.0, eye_h_l=0.1, eye_h_r=0.1,
                eye_roundness_l=0.2, eye_roundness_r=0.2,
                head_scale_x=0.92, head_scale_y=0.92, head_lean_y=2.5,
                hand_visible_l=0.0, hand_visible_r=0.0,
            ),
            "arrival_eye_open": ExpressionPose(
                name="arrival_eye_open",
                eye_w_l=1.05, eye_w_r=1.05, eye_h_l=0.95, eye_h_r=0.95,
                head_scale_x=1.0, head_scale_y=1.0, head_rot_z=2.5, head_lean_y=-1.0,
                hand_visible_l=0.0, hand_visible_r=0.0,
            ),
            "arrival_perk": ExpressionPose(
                name="arrival_perk",
                eye_w_l=1.1, eye_w_r=1.02, eye_h_l=1.15, eye_h_r=1.05,
                eye_asymmetry_y=-1.2, head_rot_z=-4.2, head_lean_x=1.8, head_lean_y=-2.0,
                hand_visible_l=0.0, hand_visible_r=0.0,
            ),
        }


# Global registry of all 18 expressive presets
EXPRESSIVE_PRESETS: Dict[str, ExpressionPose] = ExpressionController()._presets
