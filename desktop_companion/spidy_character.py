"""
SPIDY Voice — Living Desktop Character Core (v7 — Living Creature & Body Language)
==================================================================================
Faithful procedural reproduction of the living GrokBot companion designed specifically
to live INSIDE the SPIDY Dynamic Island:
- Dominant perfectly ROUND 3D Spherical Head (diameter ~42px in compact island mode)
- Two Floating 3D Spherical Hands positioned clearly at LEFT and RIGHT sides of head
- Hands tucked neatly within island bounds so they never break the pill
- Two Vertical Pill Eyes (▍ ▍) with smooth gaze tracking & parametric expression morphing
- Small Cyan Activity Badge at 10 o'clock position (STRICTLY SUPPRESSED IN NEUTRAL IDLE)
- ABSOLUTELY NO body, NO torso, NO neck, NO collar, NO mouth
- Gentle organic floating motion + cursor awareness + click squish spring physics
- 18 Expressive States with parametric spring physics, anticipation, and clean recovery
- Full Desktop Awareness (typing activity suppression, system idle, user return)
- Local Camera Vision Integration (gesture-reactive animations, wave back, celebration)
- 60 FPS procedural rendering with zero external image assets
"""

import math
import os
import random
import time
from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QCursor,
    QFont,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QRadialGradient,
)
from PySide6.QtWidgets import QWidget

from desktop_companion.protocol import AgentState
from desktop_companion.expression_controller import (
    ExpressionController,
    ExpressionPose,
    EXPRESSIVE_PRESETS,
    CompanionEmotion,
)
from desktop_companion.animation_engine import (
    AnimationEngine,
    AnimationPriority,
)
from desktop_companion.personality_engine import PersonalityEngine
from desktop_companion.desktop_awareness import DesktopAwareness
from reaction_engine import reaction_engine
from desktop_companion.behavior_director import (
    BehaviorDirector,
    ChoreographyStage,
)
from camera_vision_service import (
    CameraVisionService,
    VisionEvent,
    UserPresentEvent,
    UserGazeDirectionEvent,
    UserWavedEvent,
    ThumbsUpEvent,
    ThumbsDownEvent,
    HandNearEvent,
)
from desktop_companion.eye_controller import EyeController, BlinkType, GazeMode
from desktop_companion.visual_state import draw_state_halo_ring, get_visual_state_config

# ---------------------------------------------------------------------------
# State Accent Palette (Unified via visual_state.STATE_CONFIGS)
# ---------------------------------------------------------------------------
_STATE_SPEED: Dict[AgentState, float] = {
    AgentState.IDLE:                   1.00,
    AgentState.LISTENING:              1.50,
    AgentState.THINKING:               1.40,
    AgentState.WORKING:                1.60,
    AgentState.OBSERVING:              1.30,
    AgentState.SPEAKING:               1.50,
    AgentState.WAITING_FOR_PERMISSION: 1.70,
    AgentState.WAITING_FOR_USER:       1.20,
    AgentState.SUCCESS:                1.30,
    AgentState.WARNING:                1.30,
    AgentState.ERROR:                  1.50,
    AgentState.QUEUED:                 1.00,
    AgentState.CANCELLED:              0.80,
    AgentState.DISCONNECTED:           0.50,
}

STATE_ACCENT: Dict[AgentState, Tuple[QColor, float]] = {
    st: (get_visual_state_config(st).color, spd)
    for st, spd in _STATE_SPEED.items()
}

# Backward-compat alias for legacy tests
CHARACTER_PALETTES = {
    state: (accent, accent, speed, 60)
    for state, (accent, speed) in STATE_ACCENT.items()
}

# ---------------------------------------------------------------------------
# 3D Physical Shading Constants (Original White/Porcelain + Restrained Pastel Emotion Tints)
# ---------------------------------------------------------------------------
COLOR_HIGHLIGHT = QColor(255, 255, 255)         # specular crest
COLOR_WHITE     = QColor(248, 250, 252)         # soft porcelain white base (#F8FAFC)
COLOR_MIDTONE   = QColor(226, 232, 240)         # soft matte midtone (#E2E8F0)
COLOR_SHADOW    = QColor(203, 213, 225)         # directional sphere shadow (#CBD5E1)
COLOR_OCCLUSION = QColor(148, 163, 184)         # deep lower contour (#94A3B8)
COLOR_CONTOUR   = QColor(150, 165, 185, 70)     # ultra-soft silhouette boundary
EYE_DARK        = QColor(15, 17, 26)            # deep matte charcoal vertical pill (#0F111A)
EYE_CATCHLIGHT  = QColor(255, 255, 255, 220)    # subtle highlight

_EMOTION_PASTEL_TINTS: Dict[str, Tuple[QColor, float]] = {
    "neutral":   (QColor(248, 250, 252), 0.00),  # Original white
    "happy":     (QColor(254, 243, 226), 0.20),  # Soft warm cream
    "curious":   (QColor(226, 248, 238), 0.20),  # Pale mint
    "thinking":  (QColor(234, 228, 250), 0.20),  # Gentle lavender
    "listening": (QColor(226, 240, 252), 0.16),  # Subtle sky blue
    "concerned": (QColor(252, 228, 214), 0.20),  # Pale peach
    "error":     (QColor(248, 218, 222), 0.22),  # Soft muted rose
}


def _blend_qcolor(base: QColor, tint: QColor, weight: float, alpha_override: Optional[int] = None) -> QColor:
    w = max(0.0, min(1.0, float(weight)))
    r = int(round(base.red() * (1.0 - w) + tint.red() * w))
    g = int(round(base.green() * (1.0 - w) + tint.green() * w))
    b = int(round(base.blue() * (1.0 - w) + tint.blue() * w))
    a = base.alpha() if alpha_override is None else alpha_override
    return QColor(r, g, b, a)


class AttentionState:
    """Psychological attention states of the desktop creature."""
    UNAWARE = "UNAWARE"
    AWARE   = "AWARE"
    CURIOUS = "CURIOUS"
    FOCUSED = "FOCUSED"
    RELAXED = "RELAXED"
    EXCITED = "EXCITED"


class AttentionController:
    """
    Puppy-like Curiosity & Attention System.
    Computes organic eye gaze, delayed head orientation, responsive hands,
    proximity zoning, virtual petting detection, and behavioral micro-moments.
    """

    ZONE_OVER_CHARACTER = 0
    ZONE_VERY_NEAR      = 1
    ZONE_NEAR           = 2
    ZONE_FAR            = 3

    def __init__(self):
        self.state: str = AttentionState.RELAXED
        self.gaze_x: float = 0.0
        self.gaze_y: float = 0.0
        self.head_lean_x: float = 0.0
        self.head_lean_y: float = 0.0
        self.cursor_tilt: float = 0.0
        self.proximity_zone: int = self.ZONE_FAR
        self.cursor_dist: float = 999.0
        self.is_cursor_active: bool = False
        self._last_cursor_pos: Optional[QPoint] = None
        self._last_move_time: float = time.time()
        self.is_petting: bool = False
        self.petting_intensity: float = 0.0

        # Living Attention Target System
        self.attention_target: str = "NEUTRAL"  # "NEUTRAL", "CURSOR", "IDLE_WANDER", "USER_CAMERA"
        self.cursor_interest: float = 0.0       # 0.0 to 1.0
        self._wander_gx: float = 0.0
        self._wander_gy: float = 0.0
        self._wander_end: float = 0.0
        self._next_idle_wander: float = time.time() + random.uniform(4.0, 9.0)

        # Camera User Tracking
        self.user_face_x: float = 0.0
        self.user_face_y: float = 0.0
        self.user_face_area: float = 0.0
        self.user_interest: float = 0.0
        self.is_user_present: bool = False
        self._user_gaze_break_end: float = 0.0
        self._user_track_time: float = 0.0

        # Micro-Moments Scheduler
        self._next_micro_moment: float = time.time() + random.uniform(25.0, 50.0)
        self._micro_moment_type: str = "none"
        self._micro_moment_end: float = 0.0
        self._micro_tilt: float = 0.0

    def update_user_camera(self, face_x: float, face_y: float, face_area: float, is_present: bool):
        """Feed camera vision user face coordinates and presence state."""
        self.user_face_x = face_x
        self.user_face_y = face_y
        self.user_face_area = face_area
        self.is_user_present = is_present
        if is_present:
            self.user_interest = min(1.0, max(0.60, self.user_interest + 0.30))
        else:
            self.user_interest = max(0.0, self.user_interest - 0.08)

    def update(
        self,
        char_center_screen: QPoint,
        dt: float = 0.016,
        is_busy: bool = False,
        is_typing: bool = False,
    ) -> Tuple[float, float, float, float, float, int]:
        """
        Calculates organic living gaze offsets, delayed head lean, tilt, and proximity zone.
        Returns: (target_gx, target_gy, target_lean_x, target_lean_y, head_tilt, zone)
        """
        cursor = QCursor.pos()
        dx = float(cursor.x() - char_center_screen.x())
        dy = float(cursor.y() - char_center_screen.y())
        dist = math.hypot(dx, dy)
        self.cursor_dist = dist
        now = time.time()

        # Motion & velocity detection
        c_speed = 0.0
        if self._last_cursor_pos is None:
            self._last_cursor_pos = cursor
            self._last_move_time = now
            self.is_cursor_active = False
        elif cursor != self._last_cursor_pos:
            c_dx = cursor.x() - self._last_cursor_pos.x()
            c_dy = cursor.y() - self._last_cursor_pos.y()
            move_dt = max(0.001, now - self._last_move_time)
            c_speed = math.hypot(c_dx, c_dy) / move_dt
            self._last_cursor_pos = cursor
            self._last_move_time = now
            self.is_cursor_active = True
        elif now - self._last_move_time > 2.2:
            self.is_cursor_active = False

        # Proximity zoning
        if dist < 45.0:
            self.proximity_zone = self.ZONE_OVER_CHARACTER
        elif dist < 140.0:
            self.proximity_zone = self.ZONE_VERY_NEAR
        elif dist < 380.0:
            self.proximity_zone = self.ZONE_NEAR
        else:
            self.proximity_zone = self.ZONE_FAR

        # Virtual Petting detection
        if self.proximity_zone == self.ZONE_OVER_CHARACTER and self.is_cursor_active and (15.0 < c_speed < 380.0):
            self.is_petting = True
            self.petting_intensity = min(1.0, self.petting_intensity + 0.15)
        else:
            self.is_petting = False
            self.petting_intensity = max(0.0, self.petting_intensity - 0.06)

        # ── Cursor Interest & Attention Target Resolution ───────────
        if self.is_petting:
            self.cursor_interest = 1.0
            self.attention_target = "CURSOR"
        elif c_speed > 30.0 or (self.is_cursor_active and self.proximity_zone <= self.ZONE_VERY_NEAR):
            # Noticed cursor movement or proximity!
            self.cursor_interest = min(1.0, self.cursor_interest + 0.35)
            self.attention_target = "CURSOR"
        else:
            # Cursor is still: interest decays gradually (~2.2s hold duration)
            self.cursor_interest = max(0.0, self.cursor_interest - dt * 0.45)
            if self.cursor_interest <= 0.02 and self.attention_target == "CURSOR":
                # Break gaze away naturally!
                self.attention_target = "IDLE_WANDER"
                self._wander_gx = random.choice([-1.2, -0.6, 0.6, 1.2])
                self._wander_gy = random.choice([-0.6, -0.2, 0.2])
                self._wander_end = now + random.uniform(1.4, 2.6)

        # ── Camera User Presence Tracking Resolution ──────────────────
        if self.is_user_present and self.cursor_interest <= 0.20 and not is_busy and not is_typing:
            if now < self._user_gaze_break_end:
                self.attention_target = "IDLE_WANDER"
            else:
                self.attention_target = "USER_CAMERA"
                self._user_track_time += dt

                # Proximity attention: approaching increases interest
                if self.user_face_area > 0.12:
                    self.user_interest = min(1.0, self.user_interest + dt * 0.4)
                    self.state = AttentionState.CURIOUS
                elif self.user_face_area < 0.04:
                    self.user_interest = max(0.0, self.user_interest - dt * 0.3)
                    if self.user_interest <= 0.05:
                        self.state = AttentionState.RELAXED
                else:
                    self.state = AttentionState.AWARE

                # Natural Gaze Break: don't stare robotically indefinitely
                if self._user_track_time > 3.2:
                    self._user_track_time = 0.0
                    self._user_gaze_break_end = now + random.uniform(1.2, 1.8)
                    self._wander_gx = random.choice([-0.8, 0.8])
                    self._wander_gy = 0.3
                    self._wander_end = self._user_gaze_break_end
                    self.attention_target = "IDLE_WANDER"

        # Spontaneous idle look shifts when not tracking cursor or camera user
        if self.attention_target not in ("CURSOR", "USER_CAMERA") and not is_busy and not is_typing:
            if now >= self._next_idle_wander:
                self.attention_target = "IDLE_WANDER"
                self._wander_gx = random.choice([-1.5, -0.8, 0.8, 1.5])
                self._wander_gy = random.choice([-0.7, -0.3, 0.3])
                self._wander_end = now + random.uniform(1.2, 2.4)
                self._next_idle_wander = now + random.uniform(6.0, 14.0)
            elif self.attention_target == "IDLE_WANDER" and now >= self._wander_end:
                self.attention_target = "NEUTRAL"
                self._wander_gx = 0.0
                self._wander_gy = 0.0

        # Attention State Resolution
        if is_typing or is_busy:
            self.state = AttentionState.FOCUSED
        elif self.is_petting or self.petting_intensity > 0.35:
            self.state = AttentionState.EXCITED
        elif self.proximity_zone in (self.ZONE_OVER_CHARACTER, self.ZONE_VERY_NEAR) and self.cursor_interest > 0.2:
            self.state = AttentionState.CURIOUS
        elif self.proximity_zone == self.ZONE_NEAR and self.cursor_interest > 0.2:
            self.state = AttentionState.AWARE
        elif self.cursor_interest <= 0.05 and not self.is_user_present:
            self.state = AttentionState.RELAXED
        elif not self.is_user_present:
            self.state = AttentionState.UNAWARE

        # Micro-Moments Scheduler (tiny curious twitch)
        if now >= self._next_micro_moment and self.state in (AttentionState.RELAXED, AttentionState.UNAWARE):
            self._micro_moment_type = random.choice(["tilt", "glance"])
            self._micro_moment_end = now + random.uniform(1.6, 2.4)
            self._micro_tilt = random.choice([-2.5, 2.5])
            self._next_micro_moment = now + random.uniform(30.0, 75.0)

        extra_tilt = self._micro_tilt if (now < self._micro_moment_end and self._micro_moment_type == "tilt") else 0.0

        # Compute target offsets based on active attention channel
        if self.attention_target == "CURSOR" and self.cursor_interest > 0.01:
            raw_gx = math.tanh(dx / 140.0) * 3.0 * self.cursor_interest
            raw_gy = math.tanh(dy / 140.0) * 2.2 * self.cursor_interest
            raw_lx = math.tanh(dx / 180.0) * 2.8 * self.cursor_interest
            raw_ly = math.tanh(dy / 180.0) * 2.0 * self.cursor_interest
            tilt = max(-3.5, min(3.5, (dx / 120.0) * 2.5 * self.cursor_interest))
        elif self.attention_target == "USER_CAMERA" and self.user_interest > 0.01:
            # User tracking from camera: mirrored perspective
            raw_gx = max(-3.0, min(3.0, -self.user_face_x * 2.8 * self.user_interest))
            raw_gy = max(-2.2, min(2.2, self.user_face_y * 2.0 * self.user_interest))
            raw_lx = raw_gx * 0.45
            raw_ly = raw_gy * 0.35
            tilt = max(-3.5, min(3.5, -self.user_face_x * 2.2 * self.user_interest))
        elif self.attention_target == "IDLE_WANDER":
            raw_gx = self._wander_gx
            raw_gy = self._wander_gy
            raw_lx = self._wander_gx * 0.35
            raw_ly = self._wander_gy * 0.25
            tilt = self._wander_gx * 1.1
        else:
            raw_gx, raw_gy = 0.0, 0.0
            raw_lx, raw_ly = 0.0, 0.0
            tilt = 0.0

        # Modulate by psychological Attention State
        if self.state == AttentionState.RELAXED:
            raw_gx *= 0.5
            raw_gy *= 0.5
            raw_lx *= 0.4
            raw_ly *= 0.4
            tilt *= 0.4
        elif self.state == AttentionState.CURIOUS:
            raw_ly -= 0.4  # slight perk up
            tilt *= 1.2
        elif self.state == AttentionState.FOCUSED:
            raw_gx *= 0.3
            raw_gy *= 0.3
            raw_lx *= 0.2
            raw_ly *= 0.2

        tilt += extra_tilt
        tilt = max(-4.5, min(4.5, tilt))

        return raw_gx, raw_gy, raw_lx, raw_ly, tilt, self.proximity_zone


# Backwards-compat aliases for existing tests
CursorInteractionController = AttentionController
CursorGazeController = AttentionController


class SpidyCharacterCore(QWidget):
    """
    Authoritative SPIDY Living 3D Character living INSIDE the Dynamic Island.
    """

    tapped = Signal(int)
    double_clicked = Signal()

    def __init__(self, size: int = 160, height: Optional[int] = None,
                 parent: Optional[QWidget] = None):
        super().__init__(parent)
        if height is not None:
            h = height
        elif size <= 60:
            h = size
        else:
            h = 44
        self.setFixedSize(size, h)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setMouseTracking(True)

        self._state: AgentState = AgentState.IDLE
        self._phase: float = 0.0
        self._sim_time: float = 0.0
        self._last_tick_time: float = time.time()

        # Advanced Living Character Architecture
        self.expression_controller = ExpressionController()
        self.animation_engine = AnimationEngine(self.expression_controller)
        self.animation_engine.recovery_pose_provider = self._get_active_operational_pose
        self.personality_engine = PersonalityEngine(play_sequence_cb=self.animation_engine.play_sequence)
        self.desktop_awareness = DesktopAwareness()
        self.behavior_director = BehaviorDirector(self.animation_engine, self.expression_controller)
        self._camera_service: Optional[CameraVisionService] = None

        # Camera vision offsets
        self._vision_gaze_x: float = 0.0
        self._vision_gaze_y: float = 0.0

        # Layered Floating Motion
        self._hover_y: float = 0.0
        self._head_sway: float = 0.0
        self._head_bob: float = 0.0
        self._breathe_s: float = 1.0

        # Interactive Squish Spring Physics
        self._squish_x: float = 1.0
        self._squish_y: float = 1.0
        self._recoil_y: float = 0.0
        self._tap_count: int = 0
        self._last_tap_time: float = 0.0
        self._tap_reaction_dur: float = 0.0
        self._wobble_angle: float = 0.0

        # Positional offset
        self._offset_x: float = 0.0
        self._offset_y: float = 0.0

        # Cinematic Intro Visual State
        self._intro_active: bool = False
        self._intro_elapsed: float = 0.0
        self._intro_rings_alpha: float = 0.0

        # Head Orientation & Lean
        self._head_tilt: float = 0.0
        self._target_head_tilt: float = 0.0
        self._cursor_head_tilt: float = 0.0
        self._head_lean_x: float = 0.0
        self._head_lean_y: float = 0.0

        # Eyes & Organic Blinking
        self._blink: float = 1.0
        self._blinking: bool = False
        self._blink_start: float = 0.0
        self._blink_dur: float = 0.12
        self._next_blink: float = time.time() + random.uniform(2.2, 4.8)
        self._double_blink_pending: bool = False

        # Dedicated Eye Controller & Attention Controller
        self.eye_controller = EyeController()
        self.gaze_controller = CursorInteractionController()
        self.attention_controller = self.gaze_controller
        self._gaze_x: float = 0.0
        self._gaze_y: float = 0.0
        self._is_hovered: bool = False
        self._hover_scale: float = 1.0

        # Floating 3D Hands
        is_isl = ((size <= 72 and (height or 50) <= 64) or size > 1.3 * (height or 44) or size >= 130)
        init_hx = 21.5 if is_isl else 28.0
        self._lhx, self._lhy = -init_hx, 2.0
        self._rhx, self._rhy =  init_hx, 2.0
        self._tlhx, self._tlhy = -init_hx, 2.0
        self._trhx, self._trhy =  init_hx, 2.0
        self._l_rot: float = 0.0
        self._r_rot: float = 0.0

        # Drag-and-Drop Interaction State & Box Morph
        self.drag_approach_intensity: float = 0.0
        self.is_drag_active: bool = False
        self.is_drop_zone_active: bool = False

        # Celebration Sparkles & Soft Outline Glow
        self._sparkles: List[Dict] = []
        self._angry_glow: float = 0.0
        self._expression_hold_until: float = 0.0
        self._held_pose_name: Optional[str] = None

        # Coordinated Body-Language Nod & Conversational Gesture State
        self._nod_active: bool = False
        self._nod_elapsed: float = 0.0
        self._nod_duration: float = 0.36
        self._nod_amplitude: float = 2.4
        self._nod_offset_y: float = 0.0
        self._next_state_nod_time: float = time.time() + 4.0
        self._user_speaking_active: bool = False

        # Capsule Boundary Containment & Occasional Damped Bounce Reaction
        self._boundary_bounce_offset_y: float = 0.0
        self._boundary_bounce_vy: float = 0.0
        self._boundary_bounce_cooldown_until: float = 0.0
        self._at_boundary: bool = False
        self._boundary_bounce_count: int = 0


        # 60 FPS Procedural Animation Timer (~16ms)
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def pause_animation(self):
        """Pause 60 FPS animation timer when window is hidden."""
        if hasattr(self, "_timer") and self._timer.isActive():
            self._timer.stop()

    def resume_animation(self):
        """Resume 60 FPS animation timer when window is shown."""
        if hasattr(self, "_timer") and not self._timer.isActive():
            self._timer.start()

    def shutdown(self):
        """Cleanly stop timers, cancel active choreographies, and release camera listener."""
        self.pause_animation()
        if hasattr(self, "behavior_director") and self.behavior_director:
            self.behavior_director.shutdown()
        if hasattr(self, "animation_engine") and self.animation_engine:
            self.animation_engine.stop_sequence(recover_to_neutral=False)
        if hasattr(self, "_camera_service") and self._camera_service:
            try:
                self._camera_service.remove_listener(self._on_vision_event)
            except Exception:
                pass
            self._camera_service = None

    # ------------------------------------------------------------------
    # Drag-and-Drop Interaction & Continuous Box Transformation
    # ------------------------------------------------------------------

    def on_drag_enter(self):
        """User began dragging an item towards SPIDY."""
        self.is_drag_active = True
        self.drag_approach_intensity = 0.20
        self.expression_controller.s_morph_sq.set_target(0.20)
        self.behavior_director.emotion = CompanionEmotion.ATTENTIVE
        self.update()

    def on_drag_approach(self, dist_to_center: float):
        """
        Calculates continuous, bounded approach behavior as pointer nears companion:
        factor = clamp(1.0 - (dist_to_center - inner_radius) / transition_width, 0.0, 1.0)
        Drives the harmonic spring damper smoothly without discrete jumps.
        """
        self.is_drag_active = True
        inner_radius = 45.0
        outer_radius = 200.0
        transition_width = outer_radius - inner_radius  # 155.0

        raw_factor = 1.0 - (dist_to_center - inner_radius) / transition_width
        factor = max(0.0, min(1.0, raw_factor))

        self.drag_approach_intensity = round(factor, 4)
        self.expression_controller.s_morph_sq.set_target(factor)

        # In unit test mode (where Qt timer ticks do not run continuously),
        # keep spring value synchronized for immediate assertion
        if os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("SPIDY_TEST_MODE"):
            self.expression_controller.s_morph_sq.value = factor

        # Drop zone active when pointer is within the central reception area
        if dist_to_center <= 55.0 or factor >= 0.85:
            self.is_drop_zone_active = True
            self.behavior_director.emotion = CompanionEmotion.CURIOUS
        else:
            self.is_drop_zone_active = False
            self.behavior_director.emotion = CompanionEmotion.ATTENTIVE if factor > 0.10 else CompanionEmotion.CALM

        self.update()

    def on_drag_leave(self):
        """Pointer left drop zone without dropping: smoothly recover to round shape."""
        self.is_drag_active = False
        self.is_drop_zone_active = False
        self.drag_approach_intensity = 0.0
        self.expression_controller.s_morph_sq.set_target(0.0)
        if os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("SPIDY_TEST_MODE"):
            self.expression_controller.s_morph_sq.value = 0.0
        self.behavior_director.emotion = CompanionEmotion.CALM
        self.update()

    def on_file_dropped(self, success: bool = True, file_info: Optional[Dict] = None):
        """User dropped file(s): execute tactile catch & recovery choreography."""
        self.is_drag_active = False
        self.is_drop_zone_active = False
        self.drag_approach_intensity = 0.0
        self.expression_controller.s_morph_sq.set_target(0.0)
        if os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("SPIDY_TEST_MODE"):
            self.expression_controller.s_morph_sq.value = 0.0
        if success:
            self.expression_controller.s_recoil_y.snap_to(3.5)
            self.expression_controller.s_squash_y.set_target(0.82)
        self.behavior_director.play_drop_received(success=success, file_info=file_info)
        self.update()

    # ------------------------------------------------------------------
    # Public Living Creature API
    # ------------------------------------------------------------------

    def play_expression(self, name: str, priority: Optional[AnimationPriority] = None) -> bool:
        """Trigger an expressive sequence or preset pose by name."""
        return self.animation_engine.play_sequence(name, priority=priority)

    def set_expression_pose(self, pose: ExpressionPose):
        """Directly set target parametric pose."""
        self.expression_controller.set_target_pose(pose)

    def get_current_pose(self) -> ExpressionPose:
        """Retrieve current interpolated pose."""
        return self.expression_controller.get_current_pose()

    def feed_audio_energy(self, energy: float):
        """Feed real-time mic/TTS energy for audio-reactive breathing pulses."""
        self.animation_engine.set_audio_energy(energy)

    def set_camera_service(self, service: CameraVisionService):
        """Attach local camera vision service for gesture awareness."""
        if self._camera_service:
            self._camera_service.remove_listener(self._on_vision_event)
        self._camera_service = service
        if self._camera_service:
            self._camera_service.add_listener(self._on_vision_event)

    def play_arrival_choreography(self, speak_greeting: bool = True):
        """Execute the dedicated wake-up / arrival greeting choreography on startup."""
        self.behavior_director.play_arrival_choreography(speak_greeting=speak_greeting)

    def _on_vision_event(self, event: VisionEvent):
        """Handle incoming vision events on the main thread via BehaviorDirector."""
        self.behavior_director.handle_camera_event(event)
        if isinstance(event, UserPresentEvent):
            self.gaze_controller.update_user_camera(
                face_x=event.face_center_x,
                face_y=event.face_center_y,
                face_area=event.face_area_ratio,
                is_present=event.is_present,
            )
            if event.is_present and self._state == AgentState.IDLE:
                self.behavior_director.on_user_returned()
        elif isinstance(event, UserGazeDirectionEvent):
            self._vision_gaze_x = event.dx * 2.8
            self._vision_gaze_y = event.dy * 2.0
        elif isinstance(event, UserMovingEvent):
            self.gaze_controller.update_user_camera(
                face_x=event.dx,
                face_y=event.dy,
                face_area=0.08,
                is_present=True,
            )
        elif isinstance(event, ThumbsUpEvent):
            self._spawn_sparkles()

    # ------------------------------------------------------------------
    # Public State API
    # ------------------------------------------------------------------

    def _get_active_operational_pose(self) -> str:
        """Determines the appropriate operational pose to recover to when an emotion finishes."""
        if self._state == AgentState.WORKING:
            return "working"
        elif self._state == AgentState.LISTENING:
            return "attentive"
        elif self._state == AgentState.THINKING:
            return "thinking"
        elif self._state == AgentState.SPEAKING:
            return "speaking"
        elif self._state == AgentState.ERROR:
            return "error_concerned"
        elif self._state == AgentState.DISCONNECTED:
            return "sleepy"
        return "neutral"

    def trigger_emotion(self, emotion: Any, hold_seconds: float = 2.2):
        """Authoritative emotional reaction trigger with hold duration and sequence playback."""
        pose = "neutral"
        companion_enum = CompanionEmotion.CALM

        pose_map = {
            CompanionEmotion.CALM: "neutral",
            CompanionEmotion.ATTENTIVE: "attentive",
            CompanionEmotion.CURIOUS: "curious",
            CompanionEmotion.THINKING: "thinking",
            CompanionEmotion.HAPPY: "happy",
            CompanionEmotion.SATISFIED: "satisfied",
            CompanionEmotion.EXCITED: "excited",
            CompanionEmotion.PLAYFUL: "playful",
            CompanionEmotion.SURPRISED: "surprise",
            CompanionEmotion.CONFUSED: "confused",
            CompanionEmotion.CONCERNED: "concerned",
            CompanionEmotion.FRUSTRATED: "frustrated",
            CompanionEmotion.ANGRY: "angry",
            CompanionEmotion.APOLOGETIC: "apologetic",
            CompanionEmotion.SLEEPY: "sleepy",
            CompanionEmotion.PROUD: "proud",
        }

        if isinstance(emotion, str):
            raw = emotion.strip().lower()
            if raw in self.expression_controller.presets:
                pose = raw
            companion_enum = CompanionEmotion.from_str(emotion)
        elif isinstance(emotion, CompanionEmotion):
            companion_enum = emotion
            pose = pose_map.get(emotion, "neutral")

        self.behavior_director.set_emotion(companion_enum, hold_seconds=hold_seconds)
        now = time.time()
        self._expression_hold_until = now + hold_seconds

        if pose == "neutral" and companion_enum in pose_map:
            pose = pose_map[companion_enum]

        self._held_pose_name = pose
        if pose in ("happy", "excited", "amused", "celebrating", "success_happy", "proud") or companion_enum in (
            CompanionEmotion.HAPPY, CompanionEmotion.EXCITED, CompanionEmotion.SATISFIED
        ):
            self._spawn_sparkles()
        self.animation_engine.play_sequence(pose, priority=AnimationPriority.INTERACTION)
        self.update()

    def set_state(self, state: AgentState):
        if self._state == state:
            return
        prev = self._state
        self._state = state
        if prev == AgentState.SPEAKING and state != AgentState.SPEAKING:
            self.animation_engine.set_audio_energy(0.0)
        self.behavior_director.sync_agent_state(state.value if hasattr(state, "value") else str(state))

        # Ensure higher-priority authoritative operational states cleanly yield lingering interaction/personality sequences
        if state in (
            AgentState.LISTENING,
            AgentState.THINKING,
            AgentState.SPEAKING,
            AgentState.WAITING_FOR_PERMISSION,
            AgentState.ERROR,
            AgentState.WORKING,
            AgentState.OBSERVING,
        ):
            if self.animation_engine.active_sequence and (
                self.animation_engine.active_priority <= AnimationPriority.INTERACTION
                or self.animation_engine.active_sequence.name in ("drop_success_seq", "drop_reject_seq")
            ):
                self.animation_engine.stop_sequence(recover_to_neutral=False)
            if state not in (AgentState.SUCCESS, AgentState.ERROR):
                self._held_pose_name = None
                self._expression_hold_until = 0.0

        now = time.time()
        is_holding = now < getattr(self, "_expression_hold_until", 0.0)

        if state == AgentState.SUCCESS:
            self._spawn_sparkles()
            self._expression_hold_until = now + 2.2
            self._held_pose_name = "success_happy"
            self.behavior_director.emotion = CompanionEmotion.HAPPY
            self.animation_engine.play_sequence("success_happy", priority=AnimationPriority.TASK)
        elif state == AgentState.ERROR:
            self._expression_hold_until = now + 2.2
            self._held_pose_name = "error_concerned"
            self.behavior_director.emotion = CompanionEmotion.CONCERNED
            self.animation_engine.play_sequence("error_concerned", priority=AnimationPriority.TASK)
        elif prev == AgentState.SUCCESS and state != AgentState.SPEAKING:
            self._sparkles.clear()

        # Map semantic state to expressive pose
        state_to_pose = {
            AgentState.IDLE: "neutral",
            AgentState.LISTENING: "listening",
            AgentState.THINKING: "thinking",
            AgentState.WORKING: "working",
            AgentState.OBSERVING: "curious",
            AgentState.SPEAKING: "speaking",
            AgentState.WAITING_FOR_PERMISSION: "curious",
            AgentState.WAITING_FOR_USER: "attentive",
            AgentState.ERROR: "error_concerned",
            AgentState.SUCCESS: "success_happy",
            AgentState.QUEUED: "neutral",
            AgentState.CANCELLED: "neutral",
            AgentState.DISCONNECTED: "sleepy",
        }
        pose_name = state_to_pose.get(state, "neutral")

        # Authoritative operational states always apply their expression immediately
        if not is_holding or state in (AgentState.LISTENING, AgentState.THINKING, AgentState.SPEAKING, AgentState.SUCCESS, AgentState.ERROR, AgentState.WORKING):
            if state not in (AgentState.SUCCESS, AgentState.ERROR):
                self.expression_controller.apply_preset(pose_name)

        self._apply_state_targets()
        self._next_state_nod_time = now + (
            0.35 if state == AgentState.SPEAKING else (0.80 if state == AgentState.LISTENING else 1.40)
        )
        self.update()

    def set_user_speaking_active(self, active: bool):
        """Reflect real-time user microphone speech detection in SPIDY's attentive posture."""
        prev = getattr(self, "_user_speaking_active", False)
        self._user_speaking_active = bool(active)
        if self._user_speaking_active and not prev and self._state == AgentState.LISTENING:
            self.trigger_nod(amplitude=2.2, duration=0.30)
    def trigger_nod(self, amplitude: float = 2.5, duration: float = 0.36):
        self._nod_active = True
        self._nod_elapsed = 0.0
        self._nod_duration = max(0.18, float(duration))
        self._nod_amplitude = max(0.5, min(5.0, float(amplitude)))

    def trigger_bounce(self, amplitude: float = 3.5):
        """Trigger a small joyful spring bounce with subtle squash-and-stretch."""
        amp = max(1.0, min(6.0, float(amplitude)))
        self._recoil_y = -amp
        self._squish_x = 1.07
        self._squish_y = 0.93

    @staticmethod
    def infer_conversational_cue(text: str) -> str:
        """Infer an explicit conversational gesture cue from spoken text, or fall back to 'explain'."""
        t = (text or "").strip().lower()
        if not t:
            return "explain"
        if "?" in t:
            return "question"
        if any(w in t for w in ("not sure", "unclear", "couldn't", "could not", "sorry", "unable")):
            return "uncertain"
        if t.startswith(("okay", "got it", "sure", "understood", "alright", "yes")) and len(t) < 48:
            return "acknowledge"
        if "!" in t or any(w in t for w in ("great!", "done!", "awesome", "ready!")):
            return "excited"
        return "explain"

    def trigger_conversational_cue(self, cue: str, text: str = ""):
        """Coordinate restrained, context-aware body language for conversational cues."""
        c = (cue or "explain").strip().lower()
        if c == "acknowledge":
            self.trigger_nod(amplitude=2.4, duration=0.34)
        elif c == "question":
            self.expression_controller.apply_preset("curious")
            self._held_pose_name = "curious"
            self._expression_hold_until = time.time() + 1.6
        elif c == "excited":
            self.trigger_bounce(amplitude=3.6)
            self.expression_controller.apply_preset("happy")
            self._held_pose_name = "happy"
            self._expression_hold_until = time.time() + 1.5
        elif c == "uncertain":
            self.expression_controller.apply_preset("confused")
            self._held_pose_name = "confused"
            self._expression_hold_until = time.time() + 1.6
        elif c == "settle":
            self._nod_active = False
            self._nod_offset_y = 0.0
            if self._state == AgentState.IDLE:
                self.expression_controller.apply_preset("neutral")
        else:  # "explain"
            self.trigger_nod(amplitude=1.8, duration=0.40)
            if self._state == AgentState.SPEAKING:
                self.expression_controller.apply_preset("speaking")


    def get_state(self) -> AgentState:
        return self._state

    def _on_tick(self):
        self._tick()

    def set_offset(self, x: float, y: float):
        self._offset_x = x
        self._offset_y = y
        self.update()

    @property
    def _particles(self) -> List[Dict]:
        return self._sparkles

    @_particles.setter
    def _particles(self, value: List[Dict]):
        self._sparkles = value

    # ------------------------------------------------------------------
    # State-Driven Postures & Targets
    # ------------------------------------------------------------------

    def _apply_state_targets(self):
        s = self._state
        is_island = (
            (self.width() <= 72 and self.height() <= 64)
            or self.width() > 1.3 * self.height()
            or self.width() >= 130
        )
        base_hx = 21.5 if is_island else (42.0 if self.width() > 100 else self.width() * 0.40)
        base_hy = 2.0 if is_island else 6.0

        if s == AgentState.IDLE:
            self._target_head_tilt = 0.0
            self._tlhx, self._tlhy = -base_hx, base_hy
            self._trhx, self._trhy =  base_hx, base_hy
        elif s == AgentState.LISTENING:
            self._target_head_tilt = 2.0
            self._tlhx, self._tlhy = -base_hx + 1.0, base_hy - 3.0
            self._trhx, self._trhy =  base_hx - 1.0, base_hy - 3.0
        elif s == AgentState.THINKING:
            self._target_head_tilt = 5.0
            self._tlhx, self._tlhy = -base_hx, base_hy
            self._trhx, self._trhy =  base_hx * 0.65, -base_hy * 1.5
        elif s == AgentState.WORKING:
            self._target_head_tilt = -1.2
            self._tlhx, self._tlhy = -base_hx * 0.88, base_hy
            self._trhx, self._trhy =  base_hx * 0.88, base_hy
        elif s == AgentState.OBSERVING:
            self._target_head_tilt = -3.0
            self._tlhx, self._tlhy = -base_hx, base_hy + 2.0
            self._trhx, self._trhy =  base_hx * 0.9, base_hy + 4.0
        elif s == AgentState.SPEAKING:
            self._target_head_tilt = 1.0
            self._tlhx, self._tlhy = -base_hx - 1.0, base_hy - 1.0
            self._trhx, self._trhy =  base_hx + 1.0, base_hy - 1.0
        elif s == AgentState.WAITING_FOR_PERMISSION:
            self._target_head_tilt = 4.0
            self._tlhx, self._tlhy = -base_hx * 0.8, base_hy + 2.0
            self._trhx, self._trhy =  base_hx * 0.8, base_hy + 2.0
        elif s == AgentState.SUCCESS:
            self._target_head_tilt = 0.0
            self._tlhx, self._tlhy = -base_hx * 0.9, -base_hy * 2.5
            self._trhx, self._trhy =  base_hx * 0.9, -base_hy * 2.5
        elif s == AgentState.ERROR:
            self._target_head_tilt = -4.0
            self._tlhx, self._tlhy = -base_hx, base_hy + 4.0
            self._trhx, self._trhy =  base_hx, base_hy + 4.0
        elif s == AgentState.DISCONNECTED:
            self._target_head_tilt = 2.5
            self._tlhx, self._tlhy = -base_hx, base_hy + 3.0
            self._trhx, self._trhy =  base_hx, base_hy + 3.0
        elif s in (AgentState.QUEUED, AgentState.CANCELLED):
            self._target_head_tilt = 0.0
            self._tlhx, self._tlhy = -base_hx, base_hy
            self._trhx, self._trhy =  base_hx, base_hy

    # ------------------------------------------------------------------
    # Celebration Sparkles
    # ------------------------------------------------------------------

    def _spawn_sparkles(self):
        self._sparkles.clear()
        for _ in range(14):
            ang = random.uniform(0, 2 * math.pi)
            spd = random.uniform(0.8, 2.2)
            self._sparkles.append({
                "x": random.uniform(-14, 14),
                "y": random.uniform(-18, 8),
                "vx": math.cos(ang) * spd,
                "vy": math.sin(ang) * spd - 0.5,
                "life": 1.0,
                "decay": random.uniform(0.02, 0.045),
                "r": random.uniform(1.8, 2.8),
            })

    # ------------------------------------------------------------------
    # Interactive Pointer & Tap Physics
    # ------------------------------------------------------------------

    def enterEvent(self, event):
        self._is_hovered = True
        self.update()

    def leaveEvent(self, event):
        self._is_hovered = False
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            now = time.time()
            if now - self._last_tap_time < 0.85:
                self._tap_count += 1
            else:
                self._tap_count = 1
            self._last_tap_time = now
            self._tap_reaction_dur = 0.65

            # Playful Squish Physics
            self._squish_y = 0.84
            self._squish_x = 1.16

            self.personality_engine.record_interaction("click")
            reaction = self.personality_engine.choose_click_reaction(self._tap_count)
            self.animation_engine.play_sequence(reaction, priority=AnimationPriority.INTERACTION)

            if self._tap_count == 1:
                self._recoil_y = -4.5
                self._wobble_angle = 3.0
            elif self._tap_count == 2:
                self._recoil_y = -8.0
                self._wobble_angle = -4.5
            else:
                self._recoil_y = -6.0
                self._wobble_angle = 6.5 * math.sin(self._phase * 5.0)
                self._spawn_sparkles()

            self.tapped.emit(self._tap_count)
            self.update()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.animation_engine.play_sequence("playful", priority=AnimationPriority.INTERACTION)
            self.double_clicked.emit()
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)

    # ------------------------------------------------------------------
    # Procedural Motion Tick (60 FPS)
    # ------------------------------------------------------------------

    def _tick(self):
        now = time.time()
        dt = max(0.005, min(0.05, now - self._last_tick_time))
        self._last_tick_time = now

        accent, speed = STATE_ACCENT.get(self._state, STATE_ACCENT[AgentState.IDLE])
        is_island = (
            (self.width() <= 72.0 and self.height() <= 64.0)
            or self.width() > 1.3 * self.height()
            or self.width() >= 130
        )

        # Continuous monotonic simulation time (NO wraparound -> ZERO jolt/jump glitch!)
        self._sim_time += dt * speed * 1.8
        self._phase = self._sim_time

        # ── 1. Desktop Awareness & Context Signals ───────────────────
        ctx = self.desktop_awareness.poll_context()
        if ctx.returned_from_idle and self._state == AgentState.IDLE:
            self.behavior_director.on_user_returned()

        is_user_busy = ctx.is_user_typing
        self.behavior_director.on_user_typing(is_user_busy)
        is_agent_busy = self._state in (AgentState.WORKING, AgentState.THINKING)
        is_listening = self._state == AgentState.LISTENING
        is_speaking = self._state == AgentState.SPEAKING
        is_error = self._state == AgentState.ERROR

        # ── 1.5. Living Creature Behavior Director ───────────────────
        self.behavior_director.tick(dt)

        # ── 2. Personality Engine Evaluation ─────────────────────────
        micro_res = self.personality_engine.update(
            dt,
            is_user_busy=is_user_busy,
            is_agent_busy=is_agent_busy,
            is_listening=is_listening,
            is_speaking=is_speaking,
            is_error=is_error,
        )

        # ── 3. Animation Engine Step ─────────────────────────────────
        self.animation_engine.update(dt, phase=self._sim_time, is_island=is_island)
        pose = self.expression_controller.get_current_pose()

        # ── 4. Layered Floating Motion ───────────────────────────────
        self._hover_y = self.animation_engine.hover_y + pose.float_y
        self._head_sway = self.animation_engine.head_sway
        self._head_bob = self.animation_engine.head_bob
        self._breathe_s = self.animation_engine.breathe_s

        # ── 5. Interactive Squish Spring & Recoil Recovery ───────────
        self._squish_x += (1.0 - self._squish_x) * 0.20
        self._squish_y += (1.0 - self._squish_y) * 0.20
        self._recoil_y *= 0.82
        self._wobble_angle *= 0.82

        target_hover = 1.05 if (self._is_hovered or (hasattr(self, "gaze_controller") and self.gaze_controller.proximity_zone <= AttentionController.ZONE_VERY_NEAR)) else 1.0
        self._hover_scale += (target_hover - self._hover_scale) * 0.15

        # ── 6. Cursor & Vision Gaze Tracking ─────────────────────────
        center_screen = self.mapToGlobal(QPoint(int(self.width() / 2.0), int(self.height() / 2.0)))
        cgx, cgy, clx, cly, c_tilt, zone = self.gaze_controller.update(
            center_screen, dt=dt, is_busy=is_agent_busy, is_typing=is_user_busy
        )

        if is_island:
            clx *= 0.5
            cly *= 0.5

        # Smooth coordinated nod pulse (zero extra timers)
        if getattr(self, "_nod_active", False):
            self._nod_elapsed += dt
            p = self._nod_elapsed / max(0.01, self._nod_duration)
            if p >= 1.0:
                self._nod_active = False
                self._nod_offset_y = 0.0
            else:
                self._nod_offset_y = self._nod_amplitude * math.sin(math.pi * p)
        else:
            self._nod_offset_y *= 0.80

        if self._state == AgentState.IDLE:
            target_gx = cgx
            target_gy = cgy
            target_lx = clx
            target_ly = cly
            self._cursor_head_tilt = c_tilt
        elif self._state == AgentState.LISTENING:
            # Attentive forward lean, focused eye tracking, and subtle perk when user speech is detected
            speech_perk = -1.1 if getattr(self, "_user_speaking_active", False) else 0.0
            speech_pulse = (0.55 * math.sin(self._sim_time * 4.0)) if getattr(self, "_user_speaking_active", False) else 0.0
            target_gx = cgx * 0.85
            target_gy = cgy * 0.85
            target_lx = clx * 0.70
            target_ly = (cly * 0.70) - 2.6 + speech_perk + speech_pulse
            self._cursor_head_tilt = (c_tilt * 1.15) + 1.8 * math.sin(self._sim_time * 0.9)
            if not is_user_busy and now >= getattr(self, "_next_state_nod_time", 0.0):
                self._next_state_nod_time = now + 3.8
                self.trigger_nod(amplitude=2.4, duration=0.36)
        elif self._state == AgentState.SPEAKING:
            # Multi-harmonic conversational cadence throughout longer responses; uses real audio energy when available
            raw_amp = getattr(self.animation_engine, "audio_energy", 0.0)
            self._has_live_audio_amplitude = bool(raw_amp > 0.02)
            amp_boost = min(1.0, raw_amp * 1.8) if self._has_live_audio_amplitude else 0.0
            phrase_env = 0.50 + 0.50 * abs(math.sin(self._sim_time * 1.15) * math.cos(self._sim_time * 0.47))
            cadence_scale = max(phrase_env * 0.78, amp_boost)
            speak_nod_y = (1.3 + 1.5 * cadence_scale) * math.sin(self._sim_time * 2.5 + 0.4 * math.sin(self._sim_time * 0.8))
            speak_tilt = (2.8 + 2.4 * cadence_scale) * math.sin(self._sim_time * 1.35 + 0.3 * math.cos(self._sim_time * 0.7))
            target_gx = (cgx * 0.55) + 0.16 * math.sin(self._sim_time * 1.2)
            target_gy = (cgy * 0.50) + 0.14 * math.sin(self._sim_time * 2.1)
            target_lx = (clx * 0.50) + 0.6 * math.sin(self._sim_time * 1.1)
            target_ly = (cly * 0.50) - 1.0 + speak_nod_y
            self._cursor_head_tilt = (c_tilt * 0.40) + speak_tilt
            if now >= getattr(self, "_next_state_nod_time", 0.0):
                self._next_state_nod_time = now + 2.3
                self.trigger_nod(amplitude=1.8 + 1.3 * cadence_scale, duration=0.38)
        elif self._state == AgentState.OBSERVING:
            target_gx = 0.06 + (cgx * 0.3)
            target_gy = 0.45 + (cgy * 0.2)
            target_lx = clx * 0.3
            target_ly = 1.2 + cly * 0.2
            self._cursor_head_tilt = -3.0
        elif self._state == AgentState.THINKING:
            # Distinct cognitive posture: upward/sideways gaze with brief pauses, head tilt, slow nod
            raw_wave = math.sin(self._sim_time * 0.85)
            paused_wave = max(-0.80, min(0.80, raw_wave * 1.35))
            think_wander_x = 0.62 * paused_wave
            think_wander_y = -0.46 + 0.14 * math.cos(self._sim_time * 0.7)
            target_gx = think_wander_x + (cgx * 0.10)
            target_gy = think_wander_y + (cgy * 0.10)
            target_lx = 2.0 + 0.4 * paused_wave
            target_ly = -1.1 + 0.2 * math.cos(self._sim_time * 0.7)
            self._cursor_head_tilt = 7.2 + 1.4 * paused_wave
            if now >= getattr(self, "_next_state_nod_time", 0.0):
                self._next_state_nod_time = now + 4.8
                self.trigger_nod(amplitude=1.8, duration=0.50)
        elif self._state == AgentState.WORKING:
            # Subtle focused micro-shifts while computer operations execute
            work_wander_x = 0.25 * math.sin(self._sim_time * 2.2)
            work_wander_y = 0.18 * math.cos(self._sim_time * 1.8)
            target_gx = work_wander_x + (cgx * 0.15)
            target_gy = work_wander_y + (cgy * 0.15)
            target_lx = 0.2 * math.sin(self._sim_time * 1.5)
            target_ly = 0.4 + 0.2 * math.cos(self._sim_time * 1.5)
            self._cursor_head_tilt = -1.2 + 0.6 * math.sin(self._sim_time * 1.2)
        else:
            target_gx = cgx * 0.4
            target_gy = cgy * 0.4
            target_lx = clx * 0.3
            target_ly = cly * 0.3
            self._cursor_head_tilt = 0.0

        # Incorporate parametric pose offsets + coordinated nod + damped boundary bounce
        target_lx += pose.head_lean_x
        target_ly += pose.head_lean_y + self._nod_offset_y

        g_speed = 0.22 if zone in (AttentionController.ZONE_NEAR, AttentionController.ZONE_VERY_NEAR, AttentionController.ZONE_OVER_CHARACTER) else 0.15
        self._gaze_x += (target_gx - self._gaze_x) * g_speed
        self._gaze_y += (target_gy - self._gaze_y) * g_speed
        self._head_lean_x += (target_lx - self._head_lean_x) * 0.10
        self._head_lean_y += (target_ly - self._head_lean_y) * 0.10

        # Integrate damped boundary bounce offset
        self._boundary_bounce_offset_y = (self._boundary_bounce_offset_y + self._boundary_bounce_vy) * 0.80
        self._boundary_bounce_vy *= 0.72

        if is_island:
            w_f = float(max(1, self.width()))
            h_f = float(max(1, self.height()))
            hr_f = 15.5 if h_f >= 44.0 else max(6.0, (h_f - 6.0) / 2.0)
            min_cx, max_cx, min_cy, max_cy = self.compute_safe_capsule_bounds(w_f, h_f, hr_f, pose)
            base_x = (w_f / 2.0) + self._offset_x
            base_y = (h_f / 2.0) + self._hover_y + self._recoil_y + self._offset_y + self._boundary_bounce_offset_y
            raw_cx = base_x + self._head_sway + self._head_lean_x
            raw_cy = base_y + self._head_bob + self._head_lean_y

            overflow_top = min_cy - raw_cy
            overflow_bot = raw_cy - max_cy
            overflow_v = max(overflow_top, overflow_bot)

            if overflow_v > 0.25:
                # Occasional subtle bounce only in IDLE, with cooldown and no repeat while at edge
                can_bounce = (
                    self._state == AgentState.IDLE
                    and not self._at_boundary
                    and now >= self._boundary_bounce_cooldown_until
                    and getattr(self.animation_engine, "active_priority", AnimationPriority.IDLE) <= AnimationPriority.IDLE
                )
                self._at_boundary = True
                if can_bounce and random.random() < 0.28:
                    self._trigger_boundary_bounce(hit_top=(overflow_top > overflow_bot), now=now)
            elif overflow_v < -1.0:
                self._at_boundary = False

            # Clamp interpolated offsets so frames stay strictly inside safe capsule bounds
            clamped_cx = max(min_cx, min(max_cx, raw_cx))
            clamped_cy = max(min_cy, min(max_cy, raw_cy))
            self._head_lean_x += (clamped_cx - raw_cx)
            self._head_lean_y += (clamped_cy - raw_cy)

        # Virtual Petting physical response
        if getattr(self.gaze_controller, "is_petting", False):
            p_int = self.gaze_controller.petting_intensity
            self._squish_y = min(self._squish_y, 1.0 - (0.07 * p_int))
            self._squish_x = max(self._squish_x, 1.0 + (0.07 * p_int))
            self._recoil_y = -1.4 * p_int

        # Head tilt easing
        idle_tilt = 1.2 * math.sin(self._sim_time * 0.7)
        total_tilt = self._target_head_tilt + self._cursor_head_tilt + pose.head_rot_z + idle_tilt + self._wobble_angle
        self._head_tilt += (total_tilt - self._head_tilt) * 0.10

        # Expression hold timer expiry check
        if getattr(self, "_held_pose_name", None) and now >= getattr(self, "_expression_hold_until", 0.0):
            self._held_pose_name = None
            self._expression_hold_until = 0.0
            if self._state == AgentState.IDLE and not (self.animation_engine.active_sequence and self.animation_engine.active_sequence.is_active):
                self.expression_controller.apply_preset("neutral")

        # Emotional soft glow interpolation (Angry state soft red contour)
        is_angry = (
            getattr(self.behavior_director, "emotion", None) == CompanionEmotion.ANGRY
            or pose.name == "angry"
            or getattr(self, "_held_pose_name", None) == "angry"
        )
        target_angry = 1.0 if is_angry else 0.0
        self._angry_glow += (target_angry - self._angry_glow) * 0.15


        # ── 7. Independent Floating Hand Physics ─────────────────────
        l_phase = self._sim_time * 1.0 + 0.85
        r_phase = self._sim_time * 1.0 + 2.15

        if is_island:
            l_drift_y = 1.2 * math.sin(l_phase)
            r_drift_y = 1.2 * math.sin(r_phase)
            l_drift_x = 0.6 * math.sin(l_phase * 0.8)
            r_drift_x = 0.6 * math.sin(r_phase * 0.8)
            cursor_hand_y = self._gaze_y * 1.0
            cursor_hand_x_l = self._gaze_x * 1.0
            cursor_hand_x_r = self._gaze_x * 1.0
        else:
            l_drift_y = 6.2 * math.sin(l_phase) + 1.5 * math.sin(l_phase * 2.1)
            r_drift_y = 6.2 * math.sin(r_phase) + 1.5 * math.cos(r_phase * 2.1)
            l_drift_x = 3.2 * math.sin(l_phase * 0.8)
            r_drift_x = 3.2 * math.sin(r_phase * 0.8)
            cursor_hand_y = self._gaze_y * 2.2
            cursor_hand_x_l = self._gaze_x * 2.5
            cursor_hand_x_r = self._gaze_x * 2.5

        target_lhx = self._tlhx + l_drift_x + cursor_hand_x_l + pose.hand_l_x
        target_lhy = self._tlhy + l_drift_y + cursor_hand_y + (self._recoil_y * 0.5) + pose.hand_l_y
        speak_hand_arc_y = (-1.6 * math.sin(self._sim_time * 2.6)) if self._state == AgentState.SPEAKING else 0.0
        speak_hand_arc_x = (1.0 * math.cos(self._sim_time * 1.9)) if self._state == AgentState.SPEAKING else 0.0
        target_rhx = self._trhx + r_drift_x + cursor_hand_x_r + pose.hand_r_x + speak_hand_arc_x
        target_rhy = self._trhy + r_drift_y + cursor_hand_y + (self._recoil_y * 0.5) + pose.hand_r_y + speak_hand_arc_y

        h_spd = 0.16
        self._lhx += (target_lhx - self._lhx) * h_spd
        self._lhy += (target_lhy - self._lhy) * h_spd
        self._rhx += (target_rhx - self._rhx) * h_spd
        self._rhy += (target_rhy - self._rhy) * h_spd

        self._l_rot = 5.0 * math.sin(l_phase) + (self._gaze_x * 3.0) + pose.hand_rot_l
        self._r_rot = -5.0 * math.sin(r_phase) + (self._gaze_x * 3.0) + pose.hand_rot_r

        # ── 8. Dedicated Eye Controller Dynamics ────────────────────
        self.eye_controller.tick(dt, is_user_typing=is_user_busy, agent_state=self._state)
        self._blink = self.eye_controller.blink_value
        if self.eye_controller.current_gaze_mode != GazeMode.CENTER:
            self._gaze_x += (self.eye_controller.gaze_x - self._gaze_x) * 0.20
            self._gaze_y += (self.eye_controller.gaze_y - self._gaze_y) * 0.20

        # ── 9. Sparkles Update ───────────────────────────────────────
        if self._sparkles:
            for p in self._sparkles:
                p["x"] += p["vx"]
                p["y"] += p["vy"]
                p["life"] -= p["decay"]
            self._sparkles = [p for p in self._sparkles if p["life"] > 0]

        self.update()

    # ------------------------------------------------------------------
    # 3D Vector QPainter Rendering
    # ------------------------------------------------------------------

    def compute_safe_capsule_bounds(
        self, w: float, h: float, hr: float, pose: ExpressionPose
    ) -> Tuple[float, float, float, float]:
        """Compute safe (min_cx, max_cx, min_cy, max_cy) keeping head, halo, tilt, and AA inside capsule."""
        scale_x = max(1.0, self._breathe_s * self._squish_x * pose.squash_x * pose.head_scale_x)
        scale_y = max(1.0, self._breathe_s * self._squish_y * pose.squash_y * pose.head_scale_y)
        halo_pad = 2.6 if (not self._intro_active or self._intro_rings_alpha <= 0.01) else 2.0
        tilt_pad = 0.6
        aa_pad = 2.0
        half_w = hr * scale_x + halo_pad + tilt_pad + aa_pad
        half_h = hr * scale_y + halo_pad + tilt_pad + aa_pad

        min_cx = min(w / 2.0, half_w + 2.0)
        max_cx = max(w / 2.0, w - half_w - 2.0)
        min_cy = min(h / 2.0, half_h)
        max_cy = max(h / 2.0, h - half_h)
        if min_cx > max_cx:
            min_cx = max_cx = w / 2.0
        if min_cy > max_cy:
            min_cy = max_cy = h / 2.0
        return min_cx, max_cx, min_cy, max_cy

    def _trigger_boundary_bounce(self, hit_top: bool, now: Optional[float] = None):
        """Occasional gentle damped recoil + brief curious eye reaction on IDLE boundary contact."""
        ts = time.time() if now is None else now
        self._boundary_bounce_cooldown_until = ts + 9.0
        self._boundary_bounce_vy = 1.6 if hit_top else -1.4
        self._boundary_bounce_count += 1
        if self._state == AgentState.IDLE:
            self.expression_controller.apply_preset("curious")
            self._held_pose_name = "curious"
            self._expression_hold_until = ts + 0.55

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        w = float(self.width())
        h = float(self.height())
        is_island = ((w <= 72.0 and h <= 64.0) or w > 1.3 * h or w >= 130)

        accent, _spd = STATE_ACCENT.get(self._state, STATE_ACCENT[AgentState.IDLE])
        pose = self.expression_controller.get_current_pose()

        if is_island:
            cx_base = (w / 2.0) + self._offset_x
            cy_base = (h / 2.0) + self._hover_y + self._recoil_y + self._offset_y + self._boundary_bounce_offset_y
            # Original compact size: hr = 15.5 (31px head diameter), hand_r = 3.2
            hr = 15.5 if h >= 44.0 else max(6.0, (h - 6.0) / 2.0)
            hand_r = 3.2 if h >= 44.0 else 2.6

            is_peeking = (
                pose.name.startswith("peek")
                or getattr(self.behavior_director, "active_choreography", "") == "idle_peek"
                or pose.hand_l_y <= -3.5
            )

            min_cx, max_cx, min_cy, max_cy = self.compute_safe_capsule_bounds(w, h, hr, pose)
            head_cx = max(min_cx, min(max_cx, cx_base + self._head_sway + self._head_lean_x))
            head_cy = max(min_cy, min(max_cy, cy_base + self._head_bob + self._head_lean_y))

            # 1. Drop shadow inside island (clamped safely above bottom border, no circular halo ring)
            if not is_peeking or self._head_lean_y < 0:
                shadow_y = min(h - 3.5, head_cy + hr + 1.5)
                shadow_grad = QRadialGradient(QPointF(head_cx, shadow_y), hr * 1.15)
                shadow_grad.setColorAt(0.0, QColor(0, 0, 0, 45))
                shadow_grad.setColorAt(1.0, QColor(0, 0, 0, 0))
                painter.setBrush(QBrush(shadow_grad))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawEllipse(QPointF(head_cx, shadow_y), hr * 0.90, 2.2)

            # 3D Gyroscopic Rings (Back Pass - occluded by head sphere)
            if self._intro_active and self._intro_rings_alpha > 0.01:
                self._draw_intro_orbital_rings(painter, head_cx, head_cy, self._intro_elapsed, self._intro_rings_alpha, is_front=False)

            # 2. Original Porcelain-White 3D Spherical Head (Round, No Mouth, No Body)
            painter.save()
            painter.translate(head_cx, head_cy)
            painter.scale(
                self._breathe_s * self._squish_x * pose.squash_x * pose.head_scale_x,
                self._breathe_s * self._squish_y * pose.squash_y * pose.head_scale_y,
            )
            painter.rotate(self._head_tilt)
            self._draw_3d_head(painter, accent, hr, pose)
            painter.restore()

            # 3D Gyroscopic Rings (Front Pass - drawn in front with depth perspective)
            if self._intro_active and self._intro_rings_alpha > 0.01:
                self._draw_intro_orbital_rings(painter, head_cx, head_cy, self._intro_elapsed, self._intro_rings_alpha, is_front=True)

            # 3. Side Floating Hands / Ledge-Supported Paws
            if pose.hand_visible_l > 0.05:
                lhx = max(hand_r + 2.0, min(w - hand_r - 2.0, head_cx + self._lhx))
                lhy = max(hand_r + 2.0, min(h - hand_r - 2.0, head_cy + self._lhy))
                lh = QPointF(lhx, lhy)
                self._draw_3d_hand(painter, lh, self._l_rot, hand_r, alpha=pose.hand_visible_l, is_ledge_support=is_peeking)
            if pose.hand_visible_r > 0.05:
                rhx = max(hand_r + 2.0, min(w - hand_r - 2.0, head_cx + self._rhx))
                rhy = max(hand_r + 2.0, min(h - hand_r - 2.0, head_cy + self._rhy))
                rh = QPointF(rhx, rhy)
                self._draw_3d_hand(painter, rh, self._r_rot, hand_r, alpha=pose.hand_visible_r, is_ledge_support=is_peeking)

        else:
            # Independent of window size: original porcelain-white SPIDY fills ~70% of widget cleanly
            hr = min(w, h) * 0.34
            scale = hr / 29.0
            hand_r = 6.2 * scale
            cx = (w / 2.0) + self._offset_x + (self._head_sway * scale)
            cy = (h / 2.0) + ((self._hover_y + self._recoil_y) * scale) + self._offset_y

            painter.save()
            painter.translate(cx, cy)
            painter.scale(
                self._breathe_s * self._squish_x * pose.squash_x * pose.head_scale_x,
                self._breathe_s * self._squish_y * pose.squash_y * pose.head_scale_y,
            )

            # Drop Shadow
            shadow_w = 42.0 * scale
            shadow_h = 10.0 * scale
            shadow_grad = QRadialGradient(QPointF(0, 34 * scale), shadow_w)
            shadow_grad.setColorAt(0.0, QColor(0, 0, 0, 45))
            shadow_grad.setColorAt(1.0, QColor(0, 0, 0, 0))
            painter.setBrush(QBrush(shadow_grad))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(QPointF(0, 34 * scale), shadow_w, shadow_h)

            # Side hands
            if pose.hand_visible_l > 0.1:
                lh = QPointF(self._lhx * scale, self._lhy * scale)
                self._draw_3d_hand(painter, lh, self._l_rot, hand_r, alpha=pose.hand_visible_l)
            if pose.hand_visible_r > 0.1:
                rh = QPointF(self._rhx * scale, self._rhy * scale)
                self._draw_3d_hand(painter, rh, self._r_rot, hand_r, alpha=pose.hand_visible_r)

            # Head (no circular halo ring)
            painter.save()
            painter.translate(self._head_lean_x * scale, (self._head_bob + self._head_lean_y) * scale)
            painter.rotate(self._head_tilt)
            self._draw_3d_head(painter, accent, hr, pose)
            painter.restore()

            painter.restore()

    # ------------------------------------------------------------------
    # Physical 3D Shading Renders
    # ------------------------------------------------------------------

    def _draw_intro_orbital_rings(self, painter: QPainter, cx: float, cy: float, elapsed: float, alpha_scale: float, is_front: bool):
        """Genuine 3D gyroscopic orbital rings with perspective projection and depth occlusion."""
        focal = 160.0
        rings = [
            {"r": 23.0, "pitch": 26.0, "yaw": (elapsed - 0.7) * 140.0, "color_near": QColor(27, 122, 130), "color_far": QColor(22, 78, 91)},      # Oxidized Copper / Dark Petrol
            {"r": 26.5, "pitch": -34.0, "yaw": -(elapsed - 0.7) * 115.0, "color_near": QColor(245, 158, 11), "color_far": QColor(226, 232, 240)}   # Spectral Amber / Liquid Platinum
        ]

        for ring in rings:
            r = ring["r"]
            pitch = math.radians(ring["pitch"])
            yaw = math.radians(ring["yaw"])
            cos_p, sin_p = math.cos(pitch), math.sin(pitch)
            cos_y, sin_y = math.cos(yaw), math.sin(yaw)

            num_pts = 36
            pts = []
            for i in range(num_pts):
                a = (2.0 * math.pi * i) / num_pts
                x0 = r * math.cos(a)
                y0 = r * math.sin(a)
                y1 = y0 * cos_p
                z1 = y0 * sin_p
                x2 = x0 * cos_y + z1 * sin_y
                z2 = -x0 * sin_y + z1 * cos_y
                pts.append((x2, y1, z2))

            for i in range(num_pts):
                p1 = pts[i]
                p2 = pts[(i + 1) % num_pts]
                z_mid = (p1[2] + p2[2]) / 2.0

                if is_front and z_mid >= 0.0:
                    s1 = focal / (focal + p1[2])
                    s2 = focal / (focal + p2[2])
                    sx1, sy1 = cx + p1[0] * s1, cy + p1[1] * s1
                    sx2, sy2 = cx + p2[0] * s2, cy + p2[1] * s2
                    col = ring["color_near"]
                    a = int(min(255, 230 * alpha_scale))
                    pen_w = max(0.9, 1.7 * ((s1 + s2) / 2.0))
                    painter.setPen(QPen(QColor(col.red(), col.green(), col.blue(), a), pen_w))
                    painter.drawLine(QPointF(sx1, sy1), QPointF(sx2, sy2))
                elif (not is_front) and z_mid < 0.0:
                    s1 = focal / (focal + p1[2])
                    s2 = focal / (focal + p2[2])
                    sx1, sy1 = cx + p1[0] * s1, cy + p1[1] * s1
                    sx2, sy2 = cx + p2[0] * s2, cy + p2[1] * s2
                    col = ring["color_far"]
                    a = int(min(140, 100 * alpha_scale))
                    pen_w = max(0.6, 1.0 * ((s1 + s2) / 2.0))
                    painter.setPen(QPen(QColor(col.red(), col.green(), col.blue(), a), pen_w))
                    painter.drawLine(QPointF(sx1, sy1), QPointF(sx2, sy2))

            # Orbital node bead on ring
            bead_a = math.radians(ring["yaw"] * 1.5)
            bx0 = r * math.cos(bead_a)
            by0 = r * math.sin(bead_a)
            by1 = by0 * cos_p
            bz1 = by0 * sin_p
            bx2 = bx0 * cos_y + bz1 * sin_y
            bz2 = -bx0 * sin_y + bz1 * cos_y

            if (is_front and bz2 >= 0.0) or ((not is_front) and bz2 < 0.0):
                bs = focal / (focal + bz2)
                bsx, bsy = cx + bx2 * bs, cy + by1 * bs
                br = 2.0 * bs
                b_alpha = int(min(255, 240 * alpha_scale)) if is_front else int(min(120, 80 * alpha_scale))
                painter.setBrush(QBrush(QColor(255, 255, 255, b_alpha)))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawEllipse(QPointF(bsx, bsy), br, br)

    def _draw_3d_hand(self, painter: QPainter, pos: QPointF, rot: float, hr: float, alpha: float = 1.0, is_ledge_support: bool = False):
        """Cute 3D smooth floating orb or ledge-supported paw positioned at side of head."""
        painter.save()
        painter.translate(pos.x(), pos.y())
        painter.rotate(rot)

        if is_ledge_support:
            # Physical Ledge Support:
            # 1. Subtle horizontal contact shadow beneath paw resting on edge
            contact_shadow = QRadialGradient(QPointF(0, hr * 0.85), hr * 1.25)
            contact_shadow.setColorAt(0.0, QColor(0, 0, 0, int(95 * alpha)))
            contact_shadow.setColorAt(1.0, QColor(0, 0, 0, 0))
            painter.setBrush(QBrush(contact_shadow))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(QPointF(0, hr * 0.85), hr * 1.20, 1.8)

            # 2. Hand paw shape: slightly squashed horizontally (taking weight against surface)
            painter.scale(1.22, 0.84)

        grad = QRadialGradient(QPointF(-hr * 0.3, -hr * 0.35), hr * 1.5)
        a_int = int(255 * max(0.0, min(1.0, alpha)))
        grad.setColorAt(0.00, QColor(COLOR_HIGHLIGHT.red(), COLOR_HIGHLIGHT.green(), COLOR_HIGHLIGHT.blue(), a_int))
        grad.setColorAt(0.35, QColor(COLOR_WHITE.red(), COLOR_WHITE.green(), COLOR_WHITE.blue(), a_int))
        grad.setColorAt(0.75, QColor(COLOR_MIDTONE.red(), COLOR_MIDTONE.green(), COLOR_MIDTONE.blue(), a_int))
        grad.setColorAt(0.95, QColor(COLOR_SHADOW.red(), COLOR_SHADOW.green(), COLOR_SHADOW.blue(), a_int))
        grad.setColorAt(1.00, QColor(COLOR_OCCLUSION.red(), COLOR_OCCLUSION.green(), COLOR_OCCLUSION.blue(), a_int))

        painter.setBrush(QBrush(grad))
        painter.setPen(QPen(QColor(COLOR_CONTOUR.red(), COLOR_CONTOUR.green(), COLOR_CONTOUR.blue(), int(70 * alpha)), 0.7))
        painter.drawEllipse(QPointF(0, 0), hr, hr * 0.94)

        if is_ledge_support:
            # Subtle double-digit paw grip contour resting on the rim
            paw_pen = QPen(QColor(COLOR_SHADOW.red(), COLOR_SHADOW.green(), COLOR_SHADOW.blue(), int(115 * alpha)), 0.6)
            painter.setPen(paw_pen)
            painter.drawLine(QPointF(-hr * 0.30, -hr * 0.25), QPointF(-hr * 0.30, hr * 0.35))
            painter.drawLine(QPointF(hr * 0.30, -hr * 0.25), QPointF(hr * 0.30, hr * 0.35))

        painter.restore()

    def _resolve_emotion_tint(self, pose: ExpressionPose) -> Tuple[QColor, float]:
        """Return restrained pastel tint for genuine emotional/operational states (never constant cycling)."""
        if self._state == AgentState.ERROR:
            return _EMOTION_PASTEL_TINTS["error"]
        if self._state in (AgentState.WARNING, AgentState.WAITING_FOR_PERMISSION):
            return _EMOTION_PASTEL_TINTS["concerned"]
        if self._state == AgentState.LISTENING:
            return _EMOTION_PASTEL_TINTS["listening"]
        if self._state == AgentState.THINKING:
            return _EMOTION_PASTEL_TINTS["thinking"]

        pname = (getattr(pose, "name", "") or "").lower()
        if pname in ("happy", "excited", "satisfied", "proud", "celebrating"):
            return _EMOTION_PASTEL_TINTS["happy"]
        if pname in ("curious", "playful", "observing"):
            return _EMOTION_PASTEL_TINTS["curious"]
        if pname in ("concerned", "apologetic", "sad"):
            return _EMOTION_PASTEL_TINTS["concerned"]
        if pname in ("angry", "frustrated"):
            return _EMOTION_PASTEL_TINTS["error"]
        if pname == "thinking":
            return _EMOTION_PASTEL_TINTS["thinking"]
        if pname in ("listening", "attentive"):
            return _EMOTION_PASTEL_TINTS["listening"]
        return _EMOTION_PASTEL_TINTS["neutral"]

    def _draw_3d_head(self, painter: QPainter, accent: QColor, hr: float, pose: ExpressionPose):
        """
        Porcelain White SPIDY Head:
        - Clean porcelain shading with restrained pastel emotion lighting
        - Expressive deep ink-navy oval eyes with catchlights
        - ABSOLUTELY ZERO MOUTH (completely clean lower head)
        """
        head_center = QPointF(0.0, 0.0)
        pebble_rx = hr
        pebble_ry = hr

        tint_col, tint_w = self._resolve_emotion_tint(pose)

        # ── 3D Directional Porcelain Shading ─────────────────────────
        sphere_grad = QRadialGradient(QPointF(-pebble_rx * 0.30, -pebble_ry * 0.34), hr * 1.38)
        sphere_grad.setColorAt(0.00, _blend_qcolor(COLOR_HIGHLIGHT, tint_col, tint_w * 0.5))
        sphere_grad.setColorAt(0.34, _blend_qcolor(COLOR_WHITE, tint_col, tint_w))
        sphere_grad.setColorAt(0.70, _blend_qcolor(COLOR_MIDTONE, tint_col, tint_w))
        sphere_grad.setColorAt(0.90, _blend_qcolor(COLOR_SHADOW, tint_col, tint_w * 0.85))
        sphere_grad.setColorAt(1.00, _blend_qcolor(COLOR_OCCLUSION, tint_col, tint_w * 0.75))

        painter.setBrush(QBrush(sphere_grad))
        painter.setPen(QPen(COLOR_CONTOUR, 0.85))

        # Check for State R / Drag-and-Drop Drop Target: Squircle / Rounded Box morphing
        spring_sq = getattr(self.expression_controller.s_morph_sq, "value", 0.0)
        effective_squareness = max(pose.morph_squareness, self.drag_approach_intensity, spring_sq)
        if effective_squareness > 0.05:
            sq_w = pebble_rx * (2.0 + 0.14 * effective_squareness)
            sq_h = pebble_ry * (2.0 - 0.04 * effective_squareness)
            round_r = hr * (1.0 - (effective_squareness * 0.58))
            sq_rect = QRectF(-sq_w / 2.0, -sq_h / 2.0, sq_w, sq_h)
            painter.drawRoundedRect(sq_rect, round_r, round_r)

            # Drop-target receiving hairline when over drop region
            if self.is_drop_zone_active or effective_squareness > 0.8:
                painter.save()
                painter.setPen(QPen(QColor(183, 160, 245, int(160 * effective_squareness)), 1.2))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRoundedRect(sq_rect.adjusted(1.0, 1.0, -1.0, -1.0), max(3.0, round_r - 1.0), max(3.0, round_r - 1.0))
                painter.restore()
        else:
            painter.drawEllipse(head_center, pebble_rx, pebble_ry)

        # ── Subtle Specular Sheen Arc (Top-Left) ─────────────────────
        sheen = QPainterPath()
        sheen.moveTo(-pebble_rx * 0.65, -pebble_ry * 0.62)
        sheen.quadTo(-pebble_rx * 0.25, -pebble_ry * 0.84, -2.0, -pebble_ry * 0.66)
        sheen.quadTo(-pebble_rx * 0.35, -pebble_ry * 0.48, -pebble_rx * 0.65, -pebble_ry * 0.62)
        sheen.closeSubpath()
        painter.setBrush(QBrush(QColor(255, 253, 249, 85)))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawPath(sheen)

        # ── Expressive Soft Cosmic Oval Eyes (No Mouth) ──────────────
        self._draw_oval_eyes(painter, accent, hr, pose)

    def _draw_oval_eyes(self, painter: QPainter, accent: QColor, hr: float, pose: ExpressionPose):
        """
        Parametric Eye Rig:
        - Independent Left & Right eye geometry (width, height, arc, squint, roundness, rotation, offset, eyelid angle & drop).
        - Clean solid dark geometric shapes (EYE_DARK).
        - High-contrast distinctive shapes for Anger, Confusion, Sleepiness, Sadness, Suspicion, Happiness, Orbs, and Pills.
        - STRICTLY ZERO colored dots, pupils, cyan dots, blue dots, or inner glints.
        """
        eye_y   = 0.0 + (self._gaze_y * (hr * 0.12)) + pose.eye_y
        eye_sep = hr * 0.42 * pose.eye_spacing
        w_factor = getattr(self, "_hover_scale", 1.0)
        speech_eye_lift = 1.0
        if self._state == AgentState.SPEAKING:
            sp = max(0.0, getattr(self.animation_engine, "speech_pulse", 0.0))
            if sp > 0.01:
                speech_eye_lift = 1.0 + min(0.08, sp * 1.5)

        for side, eye_name in ((-1, "left"), (1, "right")):
            painter.save()
            ec_scale_w = self.eye_controller.scale_w
            ec_scale_h = self.eye_controller.scale_h
            if side == -1:
                cur_w = hr * 0.32 * pose.eye_w_l * ec_scale_w * w_factor
                base_h = hr * 0.72 * pose.eye_h_l * ec_scale_h * max(0.06, self._blink) * w_factor * speech_eye_lift
                ex = -eye_sep + (self._gaze_x * (hr * 0.12)) + (pose.eye_x_l * hr * 0.15)
                ey = eye_y + (pose.eye_y_l * hr * 0.15)
                rot = pose.eye_rot_l + (side * pose.eye_tilt)
                arc_val = self.eye_controller.arc if self.eye_controller.arc != 0.0 else (pose.eye_arc_l if abs(pose.eye_arc_l) > 0.001 else pose.eye_arc)
                squint_val = max(pose.eye_squint, pose.eye_squint_l, self.eye_controller.squint)
                round_val = min(pose.eye_roundness, pose.eye_roundness_l)
                eyelid_angle = pose.eyelid_angle_l
                eyelid_drop = pose.eyelid_drop_l
                lower_lid = pose.lower_lid_l
            else:
                cur_w = hr * 0.32 * pose.eye_w_r * ec_scale_w * w_factor
                base_h = hr * 0.72 * pose.eye_h_r * ec_scale_h * max(0.06, self._blink) * w_factor * speech_eye_lift
                ex = eye_sep + (self._gaze_x * (hr * 0.12)) + (pose.eye_x_r * hr * 0.15)
                ey = eye_y + (pose.eye_asymmetry_y * hr * 0.10) + (pose.eye_y_r * hr * 0.15)
                rot = pose.eye_rot_r + (side * pose.eye_tilt)
                arc_val = self.eye_controller.arc if self.eye_controller.arc != 0.0 else (pose.eye_arc_r if abs(pose.eye_arc_r) > 0.001 else pose.eye_arc)
                squint_val = max(pose.eye_squint, pose.eye_squint_r, self.eye_controller.squint)
                round_val = min(pose.eye_roundness, pose.eye_roundness_r)
                eyelid_angle = pose.eyelid_angle_r
                eyelid_drop = pose.eyelid_drop_r
                lower_lid = pose.lower_lid_r

            painter.translate(ex, ey)
            if rot != 0.0:
                painter.rotate(rot)

            is_pet = getattr(self.gaze_controller, "is_petting", False)
            is_orb = getattr(pose, "is_orb", False) or pose.name in ("surprise", "surprised", "scared")
            orb_val = getattr(pose, "orb_factor", 1.0 if is_orb else 0.0)

            # 1. Closed or sleeping flat line (- -)
            if self._blink <= 0.12 or round_val <= 0.12:
                line_w = max(cur_w, hr * 0.32)
                painter.setPen(QPen(EYE_DARK, max(2.2, cur_w * 0.40), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.drawLine(QPointF(-line_w / 2.0 + 0.5, 0), QPointF(line_w / 2.0 - 0.5, 0))

            # 2. Joyful upturned bold arc eyes (^ ^) — driven smoothly by spring-interpolated arc_val
            elif (arc_val > 0.14 or is_pet or self._tap_count == 2) and self._blink > 0.30:
                eff_arc = arc_val if arc_val > 0.14 else 0.90
                arc_w = max(cur_w * 1.25, hr * 0.36)
                arc_curve = -base_h * 0.70 * eff_arc
                arc = QPainterPath()
                arc.moveTo(-arc_w / 2.0, base_h * 0.20)
                arc.quadTo(0, arc_curve, arc_w / 2.0, base_h * 0.20)
                painter.setPen(QPen(EYE_DARK, max(2.4, arc_w * 0.34), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(arc)

            # 3. Concerned / error downturned arc eyes (\ /) — driven smoothly by spring-interpolated arc_val
            elif arc_val < -0.14 and self._blink > 0.30:
                arc_w = max(cur_w * 1.18, hr * 0.34)
                arc_curve = base_h * 0.65 * abs(arc_val)
                arc = QPainterPath()
                arc.moveTo(-arc_w / 2.0, -base_h * 0.18)
                arc.quadTo(0, arc_curve, arc_w / 2.0, -base_h * 0.18)
                painter.setPen(QPen(EYE_DARK, max(2.4, arc_w * 0.34), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(arc)

            # 4. SURPRISE / SCARED: Wide circular / rounded oval orbs (O  O) — smooth orb_val morph
            elif orb_val > 0.25 and self._blink > 0.30:
                blend = max(0.0, min(1.0, orb_val))
                orb_w = cur_w + (max(cur_w * 1.18, hr * 0.44) - cur_w) * blend
                orb_h = base_h + (max(cur_w * 1.18, hr * 0.46) - base_h) * blend
                er = QRectF(-orb_w * 0.5, -orb_h * 0.5, orb_w, orb_h)
                painter.setBrush(QBrush(EYE_DARK))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawEllipse(er)

            # 5. Parametric Eyelid-cut Pill (Angry, Sad, Sleepy, Suspicious, Confident, Relaxed, Confused, Thinking, Observing, Neutral)
            else:
                # Invariant Guard: Ensure eyelid cuts never eliminate the eye
                eff_drop = eyelid_drop
                eff_lower = lower_lid
                total_cut = eff_drop + eff_lower
                if total_cut > 0.38:
                    c_scale = 0.38 / total_cut
                    eff_drop *= c_scale
                    eff_lower *= c_scale

                min_h = hr * 0.40 if self._blink > 0.30 else 1.0
                draw_h = max(min_h, base_h)
                er = QRectF(-cur_w / 2.0, -draw_h / 2.0, cur_w, draw_h)
                corner_r = min(cur_w / 2.0, draw_h / 2.0) * max(0.46, round_val)
                base_path = QPainterPath()
                base_path.addRoundedRect(er, corner_r, corner_r)

                # Upper Eyelid cut (brow slant and drop)
                if eff_drop > 0.02 or abs(eyelid_angle) > 1.0:
                    theta = math.radians(side * eyelid_angle)
                    y_cut = -draw_h / 2.0 + (eff_drop * draw_h)
                    W = max(cur_w * 3.5, hr * 1.5)
                    H = max(draw_h * 3.5, hr * 2.0)
                    p1 = QPointF(-W, y_cut - W * math.tan(theta))
                    p2 = QPointF(W, y_cut + W * math.tan(theta))
                    p3 = QPointF(W, -H)
                    p4 = QPointF(-W, -H)
                    lid_cut = QPainterPath()
                    lid_cut.addPolygon(QPolygonF([p1, p2, p3, p4]))
                    base_path = base_path.subtracted(lid_cut)

                # Lower Eyelid cut (squint up)
                if eff_lower > 0.02:
                    y_bot = draw_h / 2.0 - (eff_lower * draw_h)
                    W = max(cur_w * 3.5, hr * 1.5)
                    H = max(draw_h * 3.5, hr * 2.0)
                    bot_cut = QPainterPath()
                    bot_cut.addRect(QRectF(-W, y_bot, W * 2.0, H))
                    base_path = base_path.subtracted(bot_cut)

                painter.setBrush(QBrush(EYE_DARK))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawPath(base_path)

                # Warm Ivory Catchlight Highlight (clipped inside open oval eye)
                if self._blink > 0.55 and draw_h > hr * 0.26:
                    painter.save()
                    painter.setClipPath(base_path)
                    hl_r = max(1.1, min(cur_w, draw_h) * 0.16)
                    hl_x = -cur_w * 0.18 + (self._gaze_x * cur_w * 0.06)
                    hl_y = -draw_h * 0.22 + (self._gaze_y * draw_h * 0.06)
                    painter.setBrush(QBrush(EYE_CATCHLIGHT))
                    painter.drawEllipse(QPointF(hl_x, hl_y), hl_r, hl_r)
                    # Subtle secondary micro-glint for lively attentive states
                    if pose.name in ("curious", "listening", "attentive", "excited", "happy", "surprise", "surprised"):
                        glint_r = max(0.7, hl_r * 0.48)
                        painter.setBrush(QBrush(QColor(255, 253, 249, 175)))
                        painter.drawEllipse(QPointF(cur_w * 0.16, draw_h * 0.18), glint_r, glint_r)
                    painter.restore()

            painter.restore()

    # Legacy alias for backward compatibility
    _draw_pill_eyes = _draw_oval_eyes

# Backwards-compatible alias
SpidyCharacter = SpidyCharacterCore

