"""
SPIDY Voice — Unified Behavior Director
========================================
Authoritative central director coordinating:
User / Camera / Desktop / Agent Event
                ↓
        Context + Memory
                ↓
       Behavior Director
                ↓
       Expression Controller (Parametric Eye Rig + Optional Hands)
                ↓
        Animation Engine
                ↓
       SPIDY Character
                ↓
       Dynamic Island Surface

Key Principles:
1. Full Choreography Transitions:
   notice → anticipation → reaction → peak → recovery → neutral.
2. Behavioral Energy / Intensity:
   Scalar (0.3 to 1.5) modulating amplitude and exuberance of reactions.
3. Quiet By Default:
   Subtle breathing and calm resting state; autonomous behavior strictly suppressed
   during user typing, speaking, or active computer-use operations.
4. Dedicated Arrival Wakeup Sequence:
   Emergence → eye activation → energetic movement → joyful bounce → calm settle.
5. User Return Greeting:
   Gentle puppy-like recognition when user comes back after being idle.
6. Camera Gesture Semantic Dispatch:
   Dispatches wave back, celebration, or curious inspection cleanly into choreographies.
"""

from dataclasses import dataclass
from datetime import datetime
import math
import random
import time
from enum import Enum
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple
from collections import deque

from desktop_companion.protocol import AgentState
from desktop_companion.expression_controller import (
    CompanionEmotion,
    ExpressionController,
    ExpressionPose,
    EXPRESSIVE_PRESETS,
)
from desktop_companion.animation_engine import (
    AnimationEngine,
    AnimationPriority,
    AnimationSequence,
    Keyframe,
)
from desktop_companion.personality_engine import PersonalityEngine
from desktop_companion.desktop_awareness import DesktopAwareness
from memory_manager import memory_manager
from reaction_engine import reaction_engine, SystemEvent
from desktop_companion.presence_controller import CompanionPresenceController, PresenceState
from runtime_identity import telemetry
from camera_vision_service import (
    VisionEvent,
    UserPresenceState,
    UserPresenceStateEvent,
    UserApproachingEvent,
    UserLeavingEvent,
    UserMovingEvent,
    FacialExpressionEvent,
    UserPresentEvent,
    UserGazeDirectionEvent,
    UserWavedEvent,
    ThumbsUpEvent,
    ThumbsDownEvent,
    HandNearEvent,
)


class ChoreographyStage(Enum):
    NEUTRAL = "NEUTRAL"
    IDLE = "IDLE"
    NOTICE = "NOTICE"
    ANTICIPATION = "ANTICIPATION"
    REACTION = "REACTION"
    PEAK = "PEAK"
    RECOVERY = "RECOVERY"
    SETTLE = "SETTLE"


@dataclass
class ProactiveBehaviorPolicy:
    """Groundwork policy for future proactive interactions (disabled by default)."""
    enabled: bool = False
    quiet_hours_active: bool = False
    cooldown_sec: float = 300.0
    last_proactive_time: float = 0.0

    def can_trigger(self, now: float, agent_state: AgentState, is_user_busy: bool) -> bool:
        if not self.enabled or self.quiet_hours_active or is_user_busy:
            return False
        if agent_state != AgentState.IDLE:
            return False
        return (now - self.last_proactive_time) >= self.cooldown_sec


class BehaviorDirector:
    """
    Authoritative behavioral brain of SPIDY desktop companion.
    """

    def __init__(
        self,
        first_arg: Any = None,
        second_arg: Any = None,
        personality_engine: Optional[PersonalityEngine] = None,
        desktop_awareness: Optional[DesktopAwareness] = None,
    ):
        if isinstance(first_arg, AnimationEngine):
            self.anim = first_arg
            self.expr = second_arg if isinstance(second_arg, ExpressionController) else first_arg.controller
        elif isinstance(first_arg, ExpressionController):
            self.expr = first_arg
            self.anim = second_arg if isinstance(second_arg, AnimationEngine) else AnimationEngine(first_arg)
        else:
            self.expr = ExpressionController()
            self.anim = AnimationEngine(self.expr)

        self.personality = personality_engine or PersonalityEngine(
            play_sequence_cb=self.anim.play_sequence,
            ambient_events_enabled=False,
        )
        self.personality.ambient_events_enabled = False
        self.desktop_awareness = desktop_awareness or DesktopAwareness()
        self._agent_state: AgentState = AgentState.IDLE
        self.proactive_policy = ProactiveBehaviorPolicy()

        # Energy / Intensity scalar (0.3 = quiet/subtle, 1.0 = standard, 1.5 = high energy)
        self.energy: float = 1.0

        # Boot / arrival state tracking
        self._has_booted: bool = False
        self._is_arriving: bool = False

        # Active choreography tracking
        self.active_choreography: Optional[str] = None
        self.current_stage: ChoreographyStage = ChoreographyStage.NEUTRAL
        self._stage_start_time: float = 0.0
        self._stage_elapsed: float = 0.0
        self._typing_suppressed: bool = False

        # Internal emotion model (CALM, CURIOUS, HAPPY, etc.)
        self.emotion: CompanionEmotion = CompanionEmotion.CALM

        # Session greeting tracking
        self.has_greeted_session: bool = False
        self._last_session_greeting_time: float = 0.0
        self.on_speak_cb: Optional[Callable[[str], None]] = None

        # Gesture & expression debouncing
        self._last_wave_reaction_time: float = 0.0
        self._last_thumbs_up_time: float = 0.0
        self._last_thumbs_down_time: float = 0.0
        self._last_expr_time: float = 0.0

        # Recency history
        self._recent_reactions: Deque[str] = deque(maxlen=6)

        # Micro-scheduler
        self._last_tick_time: float = time.time()
        self._next_subtle_twitch: float = time.time() + random.uniform(25.0, 60.0)
        # Dedicated Local Presence Controller (zero LLM overhead, no sleep)
        self.presence_controller = CompanionPresenceController(
            desktop_awareness=self.desktop_awareness,
            on_peek_trigger=self.play_idle_peek,
            on_caught_peeking=self.handle_caught_peeking,
        )
        self._last_screen_glance_time: float = 0.0

    @classmethod
    def get_time_aware_greeting(cls, dt: Optional[datetime] = None) -> Tuple[str, str]:
        """
        Determines contextually appropriate greeting from host system local time.
        Returns: (greeting_text, period_name)
        """
        now = dt or datetime.now()
        h = now.hour

        if 5 <= h < 12:
            return "Good morning! Ready whenever you are.", "morning"
        elif 12 <= h < 17:
            return "Good afternoon! How can I assist you today?", "afternoon"
        elif 17 <= h < 22:
            return "Good evening! Hope your day is going well.", "evening"
        else:
            return "Good evening! Burning the midnight oil? I'm right here with you.", "late_night"

    @property
    def current_choreography(self) -> Optional[str]:
        return self.active_choreography

    @property
    def is_typing_suppressed(self) -> bool:
        return self._typing_suppressed

    def on_user_typing(self, is_typing: bool):
        self._typing_suppressed = is_typing

    def on_user_returned(self):
        self.play_user_return_greeting()

    def set_emotion(self, emotion: CompanionEmotion | str, hold_seconds: float = 2.0):
        """Authoritative emotion setter with corresponding expressive sequence."""
        seq_direct = None
        if isinstance(emotion, str):
            raw = emotion.strip().lower()
            if hasattr(self, "anim") and raw in self.anim._sequences:
                seq_direct = raw
            emotion = CompanionEmotion.from_str(emotion)
        self.emotion = emotion
        emotion_to_seq = {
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
        seq = seq_direct or emotion_to_seq.get(emotion, "neutral")
        if seq and hasattr(self, "anim"):
            self.anim.play_sequence(seq, priority=AnimationPriority.INTERACTION)


    # ------------------------------------------------------------------
    # 1. Dedicated Arrival Choreography (First Boot Emergence)
    # ------------------------------------------------------------------

    def play_arrival_choreography(self, on_complete: Optional[Callable] = None, speak_greeting: bool = False):
        """
        Executed once upon application startup.
        Emergence → eye activation → energetic movement → joyful bounce → calm settle.
        Synchronizes with time-aware voice greeting.
        """
        self._is_arriving = True
        self.active_choreography = "arrival"
        self.current_stage = ChoreographyStage.NOTICE
        self._stage_elapsed = 0.0
        now = time.time()

        # Synchronize time-aware spoken greeting at the joyful bounce (~1.1s)
        should_speak = speak_greeting and (not self.has_greeted_session or (now - self._last_session_greeting_time > 300.0))
        if should_speak:
            self.has_greeted_session = True
            self._last_session_greeting_time = now
            greeting_text, _ = self.get_time_aware_greeting()
            if self.on_speak_cb:
                try:
                    from PySide6.QtCore import QTimer
                    QTimer.singleShot(1100, lambda: self.on_speak_cb(greeting_text))
                except Exception:
                    pass

        # Step 1: Emergence (eyes closed sleepy lines, slight tucked head, hands hidden)
        emergence_pose = ExpressionPose(
            name="arrival_emergence",
            eye_w_l=1.0, eye_w_r=1.0, eye_h_l=0.1, eye_h_r=0.1,
            eye_roundness_l=0.2, eye_roundness_r=0.2,
            head_scale_x=0.92, head_scale_y=0.92, head_lean_y=2.5,
            hand_visible_l=0.0, hand_visible_r=0.0,
        )

        # Step 2: Eye Activation (eyes slowly widen, gentle curious perk)
        eye_open_pose = ExpressionPose(
            name="arrival_eye_open",
            eye_w_l=1.05, eye_w_r=1.05, eye_h_l=0.95, eye_h_r=0.95,
            head_scale_x=1.0, head_scale_y=1.0, head_rot_z=2.5, head_lean_y=-1.0,
            hand_visible_l=0.0, hand_visible_r=0.0,
        )

        # Step 3: Energetic Movement (look around, curious asymmetric perk)
        perk_pose = ExpressionPose(
            name="arrival_perk",
            eye_w_l=1.1, eye_w_r=1.02, eye_h_l=1.15, eye_h_r=1.05,
            eye_asymmetry_y=-1.2, head_rot_z=-4.2, head_lean_x=1.8, head_lean_y=-2.0,
            hand_visible_l=0.0, hand_visible_r=0.0,
        )

        # Step 4: Joyful Bounce (positive arch eyes, spring squash/stretch, settle)
        bounce_pose = ExpressionPose(
            name="arrival_bounce",
            eye_w_l=1.12, eye_w_r=1.12, eye_h_l=1.0, eye_h_r=1.0,
            eye_arc_l=0.85, eye_arc_r=0.85,
            head_rot_z=0.0, head_lean_y=-3.5,
            squash_x=1.12, squash_y=0.86, recoil_y=-4.5,
            hand_visible_l=0.0, hand_visible_r=0.0,
        )

        seq = AnimationSequence(
            name="arrival_sequence",
            priority=AnimationPriority.INTERACTION,
            keyframes=[
                Keyframe(duration=0.35, pose_name="emergence", custom_pose=emergence_pose),
                Keyframe(duration=0.45, pose_name="eye_open", custom_pose=eye_open_pose),
                Keyframe(duration=0.55, pose_name="perk", custom_pose=perk_pose),
                Keyframe(duration=0.60, pose_name="bounce", custom_pose=bounce_pose),
                Keyframe(duration=0.40, pose_name="neutral"),
            ],
            on_complete=self._on_arrival_finished(on_complete),
        )

        self.anim._sequences["arrival_sequence"] = lambda: seq
        self.anim.play_sequence("arrival_sequence", priority=AnimationPriority.INTERACTION)

    def _on_arrival_finished(self, on_complete: Optional[Callable]):
        def _cb():
            self._has_booted = True
            self._is_arriving = False
            self.active_choreography = None
            self.current_stage = ChoreographyStage.NEUTRAL
            if on_complete:
                on_complete()
        return _cb

    # ------------------------------------------------------------------
    # 2. User Return Welcome Choreography (notice → anticipate → react → settle)
    # ------------------------------------------------------------------

    def play_user_return_greeting(self):
        """
        Executed when the user returns after being idle (> 60s).
        Puppy-like recognition: notice → anticipation → short joyful bounce → settle.
        """
        if self._is_arriving or self.anim.active_priority > AnimationPriority.ATTENTION:
            return

        self.active_choreography = "user_return"
        self.current_stage = ChoreographyStage.ANTICIPATION
        self._stage_elapsed = 0.0
        now = time.time()

        # Step 1: Notice (brief pause, gaze perk)
        notice_pose = ExpressionPose(
            name="return_notice",
            eye_w_l=1.08, eye_w_r=1.08, eye_h_l=1.12, eye_h_r=1.12,
            head_rot_z=1.5, head_lean_y=-1.5,
            hand_visible_l=0.0, hand_visible_r=0.0,
        )

        # Step 2: Anticipation (ears perk, head tilts slightly)
        anticipate_pose = ExpressionPose(
            name="return_anticipate",
            eye_w_l=1.12, eye_w_r=1.12, eye_h_l=1.18, eye_h_r=1.18,
            head_rot_z=-3.5, head_lean_x=1.2, head_lean_y=-2.0,
            hand_visible_l=0.0, hand_visible_r=0.0,
        )

        # Step 3: Joyful Recognition Peak (happy eye arch, subtle lift)
        joy_pose = ExpressionPose(
            name="return_joy",
            eye_w_l=1.10, eye_w_r=1.10, eye_h_l=1.0, eye_h_r=1.0,
            eye_arc_l=0.9, eye_arc_r=0.9,
            head_lean_y=-3.0, recoil_y=-3.0 * self.energy,
            hand_visible_l=0.0, hand_visible_r=0.0,
        )

        seq = AnimationSequence(
            name="user_return_sequence",
            priority=AnimationPriority.ATTENTION,
            keyframes=[
                Keyframe(duration=0.20, pose_name="notice", custom_pose=notice_pose),
                Keyframe(duration=0.35, pose_name="anticipate", custom_pose=anticipate_pose),
                Keyframe(duration=0.55, pose_name="joy", custom_pose=joy_pose),
                Keyframe(duration=0.35, pose_name="neutral"),
            ],
            on_complete=lambda: setattr(self, "active_choreography", None),
        )

        self.anim._sequences["user_return_sequence"] = lambda: seq
        self.anim.play_sequence("user_return_sequence", priority=AnimationPriority.ATTENTION)

    # ------------------------------------------------------------------
    # 3. Camera Gesture Semantic Events
    # ------------------------------------------------------------------

    def handle_camera_event(self, event: VisionEvent):
        """
        Translates semantic camera events into behavioral choreographies.
        Events never manipulate drawing directly; they go through the Behavior Director.
        """
        ctx = self.desktop_awareness.poll_context()
        if ctx.is_user_typing or self.anim.active_priority > AnimationPriority.CAMERA_GESTURE:
            return

        now = time.time()

        if isinstance(event, UserWavedEvent):
            if now - self._last_wave_reaction_time > 3.0:
                self._last_wave_reaction_time = now
                self.play_wave_back_choreography()
        elif isinstance(event, ThumbsUpEvent):
            if now - self._last_thumbs_up_time > 3.5:
                self._last_thumbs_up_time = now
                self.play_celebration_choreography()
        elif isinstance(event, ThumbsDownEvent):
            if now - self._last_thumbs_down_time > 3.5:
                self._last_thumbs_down_time = now
                self.play_concerned_choreography()
        elif isinstance(event, HandNearEvent):
            self.play_curious_near_choreography()
        elif isinstance(event, FacialExpressionEvent):
            if now - self._last_expr_time > 3.5 and event.confidence >= 0.75:
                self._last_expr_time = now
                if event.expression == "smile":
                    self.play_smile_reaction()
                elif event.expression == "surprise":
                    self.play_surprise_reaction()
                elif event.expression == "confused":
                    self.play_confused_reaction()
                elif event.expression == "sad":
                    self.play_sad_reaction()
        elif isinstance(event, UserPresenceStateEvent):
            self._handle_presence_state(event.state)
        elif isinstance(event, UserPresentEvent):
            if event.is_present and self.anim.active_priority <= AnimationPriority.PERSONALITY:
                self.expr.apply_preset("attentive")

    def _handle_presence_state(self, state: UserPresenceState):
        """Map high-level user presence state transitions to creature emotion and posture."""
        if state == UserPresenceState.USER_DETECTED:
            self.emotion = CompanionEmotion.ATTENTIVE
            if self.anim.active_priority <= AnimationPriority.ATTENTION:
                self.expr.apply_preset("attentive")
        elif state == UserPresenceState.USER_APPROACHING:
            self.emotion = CompanionEmotion.CURIOUS
            if self.anim.active_priority <= AnimationPriority.USER_PRESENCE:
                self.anim.play_sequence("curious_head_tilt", priority=AnimationPriority.USER_PRESENCE)
        elif state == UserPresenceState.USER_PRESENT:
            self.emotion = CompanionEmotion.RELAXED
        elif state == UserPresenceState.USER_MOVING:
            self.emotion = CompanionEmotion.ATTENTIVE
        elif state == UserPresenceState.USER_LEAVING:
            self.emotion = CompanionEmotion.CALM
            if self.anim.active_priority <= AnimationPriority.USER_PRESENCE:
                self.anim.play_sequence("quiet_settle", priority=AnimationPriority.USER_PRESENCE)
        elif state == UserPresenceState.NO_USER:
            self.emotion = CompanionEmotion.CALM
            if self.anim.active_priority <= AnimationPriority.USER_PRESENCE:
                self.expr.apply_preset("neutral")

    def play_smile_reaction(self):
        """User smiles -> SPIDY notices -> happy eyes -> small joyful bounce -> settle."""
        self.emotion = CompanionEmotion.HAPPY
        self._recent_reactions.append("smile_reaction")
        self.active_choreography = "smile_reaction"
        self.current_stage = ChoreographyStage.NOTICE
        self._stage_elapsed = 0.0

        joy_pose = ExpressionPose(
            name="smile_joy",
            eye_w_l=1.12, eye_w_r=1.12, eye_h_l=1.0, eye_h_r=1.0,
            eye_arc_l=0.92, eye_arc_r=0.92,
            head_lean_y=-2.8, recoil_y=-3.2 * self.energy,
            hand_visible_l=0.0, hand_visible_r=0.0,
        )

        seq = AnimationSequence(
            name="smile_seq",
            priority=AnimationPriority.CAMERA_GESTURE,
            keyframes=[
                Keyframe(duration=0.12, pose_name="attentive", anticipation_delay=0.03),
                Keyframe(duration=0.70, pose_name="joy", custom_pose=joy_pose),
                Keyframe(duration=0.35, pose_name="neutral"),
            ],
            on_complete=lambda: (setattr(self, "active_choreography", None), setattr(self, "current_stage", ChoreographyStage.NEUTRAL)),
        )
        self.anim._sequences["smile_seq"] = lambda: seq
        self.anim.play_sequence("smile_seq", priority=AnimationPriority.CAMERA_GESTURE)

    def play_surprise_reaction(self):
        """User looks surprised -> SPIDY briefly curious/surprised perk."""
        self.emotion = CompanionEmotion.SURPRISED
        self.active_choreography = "surprise_reaction"
        self.current_stage = ChoreographyStage.NOTICE
        self._stage_elapsed = 0.0
        self.anim.play_sequence("surprise", priority=AnimationPriority.CAMERA_GESTURE)

    def play_confused_reaction(self):
        """User looks confused -> curious head tilt."""
        self.emotion = CompanionEmotion.CONFUSED
        self.active_choreography = "confused_reaction"
        self.current_stage = ChoreographyStage.NOTICE
        self._stage_elapsed = 0.0
        self.anim.play_sequence("curious_head_tilt", priority=AnimationPriority.CAMERA_GESTURE)

    def play_sad_reaction(self):
        """User appears sad -> gentle, sympathetic concern."""
        self.emotion = CompanionEmotion.CONCERNED
        self.active_choreography = "sad_reaction"
        self.current_stage = ChoreographyStage.NOTICE
        self._stage_elapsed = 0.0
        self.anim.play_sequence("annoyed", priority=AnimationPriority.CAMERA_GESTURE)

    def play_drop_received(self, success: bool = True, file_info: Optional[Dict] = None):
        """Choreography for dropped file: squash compression -> joyful bounce -> settle."""
        self.active_choreography = "drop_received"
        self.current_stage = ChoreographyStage.REACTION
        self._stage_elapsed = 0.0

        if success:
            self.emotion = CompanionEmotion.EXCITED

            def _on_success_complete():
                setattr(self, "active_choreography", None)
                setattr(self, "current_stage", ChoreographyStage.NEUTRAL)
                state = getattr(self.presence_controller, "current_agent_state", "IDLE")
                if state in ("WORKING", "THINKING", "LISTENING"):
                    self.expr.apply_preset(state.lower())
                else:
                    self.expr.apply_preset("neutral")

            seq = AnimationSequence(
                name="drop_success_seq",
                priority=AnimationPriority.FILE_DROP,
                keyframes=[
                    Keyframe(duration=0.18, pose_name="drop_received"),
                    Keyframe(duration=0.65, pose_name="drop_celebrate"),
                    Keyframe(duration=0.30, pose_name="neutral"),
                ],
                on_complete=_on_success_complete,
            )
            self.anim._sequences["drop_success_seq"] = lambda: seq
            self.anim.play_sequence("drop_success_seq", priority=AnimationPriority.FILE_DROP)
        else:
            self.emotion = CompanionEmotion.CONCERNED

            def _on_reject_complete():
                setattr(self, "active_choreography", None)
                setattr(self, "current_stage", ChoreographyStage.NEUTRAL)
                self.expr.apply_preset("neutral")

            seq = AnimationSequence(
                name="drop_reject_seq",
                priority=AnimationPriority.FILE_DROP,
                keyframes=[
                    Keyframe(duration=0.45, pose_name="drop_rejected"),
                    Keyframe(duration=0.30, pose_name="neutral"),
                ],
                on_complete=_on_reject_complete,
            )
            self.anim._sequences["drop_reject_seq"] = lambda: seq
            self.anim.play_sequence("drop_reject_seq", priority=AnimationPriority.FILE_DROP)

    def play_wave_back_choreography(self):
        """Wave back at user: notice → lift left hand → wave → tuck hand → neutral."""
        if self._recent_reactions and self._recent_reactions[-1] == "wave_back":
            return
        self._recent_reactions.append("wave_back")
        self.emotion = CompanionEmotion.PLAYFUL
        self.active_choreography = "wave_back"
        self.current_stage = ChoreographyStage.NOTICE
        self._stage_elapsed = 0.0

        wave_pose = ExpressionPose(
            name="wave_back",
            eye_w_l=1.1, eye_w_r=1.1, eye_h_l=1.05, eye_h_r=1.05,
            eye_arc_l=0.4, eye_arc_r=0.4,
            head_rot_z=-3.5, head_lean_x=1.5, head_lean_y=-1.5,
            hand_l_x=3.0, hand_l_y=-5.0, hand_rot_l=18.0,
            hand_visible_l=1.0, hand_visible_r=0.0, # Left hand only!
        )

        seq = AnimationSequence(
            name="wave_back_seq",
            priority=AnimationPriority.CAMERA_GESTURE,
            keyframes=[
                Keyframe(duration=0.18, pose_name="attentive", anticipation_delay=0.05),
                Keyframe(duration=0.75, pose_name="wave", custom_pose=wave_pose),
                Keyframe(duration=0.35, pose_name="neutral"),
            ],
            on_complete=lambda: (setattr(self, "active_choreography", None), setattr(self, "current_stage", ChoreographyStage.NEUTRAL)),
        )
        self.anim._sequences["wave_back_seq"] = lambda: seq
        self.anim.play_sequence("wave_back_seq", priority=AnimationPriority.CAMERA_GESTURE)

    def play_celebration_choreography(self):
        """Joyful celebration: upward tilt, both hands appear, sparkles, settle."""
        self._recent_reactions.append("celebration")
        self.emotion = CompanionEmotion.HAPPY
        self.active_choreography = "celebrate"
        self.current_stage = ChoreographyStage.NOTICE
        self._stage_elapsed = 0.0

        celeb_pose = ExpressionPose(
            name="celebrate",
            eye_w_l=1.15, eye_w_r=1.15, eye_h_l=1.0, eye_h_r=1.0,
            eye_arc_l=0.95, eye_arc_r=0.95,
            head_rot_z=2.0, head_lean_y=-3.0, recoil_y=-4.0 * self.energy,
            hand_l_x=-2.5, hand_l_y=-4.5, hand_r_x=2.5, hand_r_y=-4.5,
            hand_rot_l=-15.0, hand_rot_r=15.0,
            hand_visible_l=1.0, hand_visible_r=1.0, # Both hands!
        )

        seq = AnimationSequence(
            name="celebrate_seq",
            priority=AnimationPriority.CAMERA_GESTURE,
            keyframes=[
                Keyframe(duration=0.15, pose_name="attentive", anticipation_delay=0.04),
                Keyframe(duration=0.85, pose_name="celebrate", custom_pose=celeb_pose),
                Keyframe(duration=0.40, pose_name="neutral"),
            ],
            on_complete=lambda: (setattr(self, "active_choreography", None), setattr(self, "current_stage", ChoreographyStage.NEUTRAL)),
        )
        self.anim._sequences["celebrate_seq"] = lambda: seq
        self.anim.play_sequence("celebrate_seq", priority=AnimationPriority.CAMERA_GESTURE)

    def play_concerned_choreography(self):
        """Soft concerned tilt and lowered posture."""
        self.emotion = CompanionEmotion.CONCERNED
        self.active_choreography = "concerned"
        self.current_stage = ChoreographyStage.NOTICE
        self._stage_elapsed = 0.0
        self.anim.play_sequence("annoyed", priority=AnimationPriority.CAMERA_GESTURE)

    def play_curious_near_choreography(self):
        """Inquisitive perk when hand approaches virtual companion."""
        self.emotion = CompanionEmotion.CURIOUS
        self.active_choreography = "curious"
        self.current_stage = ChoreographyStage.NOTICE
        self._stage_elapsed = 0.0
        self.anim.play_sequence("curious", priority=AnimationPriority.CAMERA_GESTURE)

    def play_idle_peek(self, orientation: str = "CENTER"):
        """
        Visible Curiosity Peek: Emerges out of Dynamic Island after 15–20s of conversational inactivity.
        1. Tiny movement from inside the island (anticipation)
        2. Head emerges / rises noticeably upward
        3. Eyes look toward the active workspace
        4. Small cute expression & brief pause
        5. Gentle retreat back into the island
        Total duration: ~1.8 seconds.
        """
        self.emotion = CompanionEmotion.CURIOUS
        self.active_choreography = "idle_peek"
        self.current_stage = ChoreographyStage.NOTICE
        self._stage_elapsed = 0.0
        reaction_engine.set_peeking_state(True)

        # Orientation-aware peek gaze
        gx, rot_z = 0.0, 0.0
        if orientation == "LEFT":
            gx, rot_z = -1.5, -3.2
        elif orientation == "RIGHT":
            gx, rot_z = 1.5, 3.2

        # ── Phase C: Hands Emerge (Both hands approach the island ledge; head stays hidden) ──
        hand_emerge_pose = ExpressionPose(
            name="peek_hand_emerge",
            eye_w_l=1.0, eye_w_r=1.0, eye_h_l=0.90, eye_h_r=0.90,
            head_lean_y=2.5, head_rot_z=rot_z * 0.2, # Head tucked behind ledge
            hand_visible_l=0.85, hand_visible_r=0.85,
            hand_l_x=-2.0, hand_l_y=-1.5, hand_r_x=2.0, hand_r_y=-1.5,
        )

        # ── Phase D: Hand Support (Both hands settle onto the edge, taking physical support) ──
        hand_support_pose = ExpressionPose(
            name="peek_hand_support",
            eye_w_l=1.02, eye_w_r=1.02, eye_h_l=1.0, eye_h_r=1.0,
            head_lean_y=3.5, head_rot_z=rot_z * 0.3, # Head stays behind wall
            hand_visible_l=1.0, hand_visible_r=1.0, # Hands anchored on edge!
            hand_l_x=0.0, hand_l_y=-4.5, hand_r_x=0.0, hand_r_y=-4.5,
        )

        # ── Phase E: Head Peeks (Only head rises over edge; hands remain firmly anchored!) ──
        head_peak_pose = ExpressionPose(
            name="peek_head_rise",
            eye_w_l=1.18, eye_w_r=1.18, eye_h_l=1.20, eye_h_r=1.20,
            eye_y_l=-1.2, eye_y_r=-1.2,
            head_lean_y=-12.5, head_rot_z=rot_z * 0.5, # Head emerges over ledge!
            hand_visible_l=1.0, hand_visible_r=1.0,
            hand_l_x=0.0, hand_l_y=-4.5, hand_r_x=0.0, hand_r_y=-4.5, # Hands stay anchored!
        )

        # ── Phase F & G: Look & Expression (Gaze sweeps workspace; visible cute expression!) ──
        peek_look_pose = ExpressionPose(
            name="peek_look_expression",
            eye_w_l=1.22, eye_w_r=1.22, eye_h_l=1.15, eye_h_r=1.15,
            eye_arc_l=0.85, eye_arc_r=0.85, # Cute curved crescent eyes!
            eye_x_l=gx, eye_x_r=gx, eye_y_l=-0.8, eye_y_r=-0.8, # Gaze directed at workspace
            head_lean_y=-12.0, head_rot_z=rot_z,
            hand_visible_l=1.0, hand_visible_r=1.0,
            hand_l_x=0.0, hand_l_y=-4.5, hand_r_x=0.0, hand_r_y=-4.5, # Hands stay anchored!
        )

        # ── Phase H: Hold (Brief hold so viewer clearly observes hands on edge + face + gaze) ──
        peek_hold_pose = ExpressionPose(
            name="peek_hold",
            eye_w_l=1.18, eye_w_r=1.18, eye_h_l=1.12, eye_h_r=1.12,
            eye_arc_l=0.75, eye_arc_r=0.75,
            eye_x_l=gx * 0.4, eye_x_r=gx * 0.4,
            head_lean_y=-11.8, head_rot_z=rot_z * 0.8,
            hand_visible_l=1.0, hand_visible_r=1.0,
            hand_l_x=0.0, hand_l_y=-4.5, hand_r_x=0.0, hand_r_y=-4.5, # Hands stay anchored!
        )

        # ── Phase I: Retreat (Head ducks down behind ledge; hands linger, then release) ──
        head_retreat_pose = ExpressionPose(
            name="peek_head_retreat",
            eye_w_l=1.05, eye_w_r=1.05, eye_h_l=1.0, eye_h_r=1.0,
            head_lean_y=3.5, head_rot_z=0.0, # Head ducks below ledge!
            hand_visible_l=1.0, hand_visible_r=1.0, # Hands still on ledge!
            hand_l_x=0.0, hand_l_y=-4.5, hand_r_x=0.0, hand_r_y=-4.5,
        )

        hand_release_pose = ExpressionPose(
            name="peek_hand_release",
            eye_w_l=1.0, eye_w_r=1.0, eye_h_l=1.0, eye_h_r=1.0,
            head_lean_y=1.0, head_rot_z=0.0,
            hand_visible_l=0.35, hand_visible_r=0.35,
            hand_l_x=0.0, hand_l_y=1.5, hand_r_x=0.0, hand_r_y=1.5,
        )

        # ── Phase J: Return to COMPANION_IDLE smoothly ──
        seq = AnimationSequence(
            name="idle_peek_seq",
            priority=AnimationPriority.PERSONALITY,
            keyframes=[
                Keyframe(duration=0.20, pose_name="peek_hand_emerge", custom_pose=hand_emerge_pose),
                Keyframe(duration=0.20, pose_name="peek_hand_support", custom_pose=hand_support_pose),
                Keyframe(duration=0.35, pose_name="peek_head_rise", custom_pose=head_peak_pose),
                Keyframe(duration=0.55, pose_name="peek_look_expression", custom_pose=peek_look_pose),
                Keyframe(duration=0.35, pose_name="peek_hold", custom_pose=peek_hold_pose),
                Keyframe(duration=0.30, pose_name="peek_head_retreat", custom_pose=head_retreat_pose),
                Keyframe(duration=0.20, pose_name="peek_hand_release", custom_pose=hand_release_pose),
                Keyframe(duration=0.25, pose_name="neutral"),
            ],
            on_complete=lambda: (
                setattr(self, "active_choreography", None),
                setattr(self, "current_stage", ChoreographyStage.NEUTRAL),
                reaction_engine.set_peeking_state(False),
            ),
        )
        self.anim._sequences["idle_peek_seq"] = lambda: seq
        self.anim.play_sequence("idle_peek_seq", priority=AnimationPriority.PERSONALITY)

    def handle_caught_peeking(self):
        """Immediate transition when user speaks or interacts while SPIDY is peeking.
        Sequence: PEEKING -> SURPRISED (wide eyes, duck) -> ATTENTIVE -> LISTENING (<10ms).
        """
        reaction_engine.handle_caught_peeking()
        self.anim.stop_sequence(recover_to_neutral=False)
        self.expr.apply_preset("surprise")
        self.emotion = CompanionEmotion.SURPRISED
        self.active_choreography = None
        self.current_stage = ChoreographyStage.NEUTRAL

        # Smooth follow-through to attentive/listening
        from PySide6.QtCore import QTimer
        QTimer.singleShot(180, lambda: self.expr.apply_preset("attentive"))

    def play_screen_glance(self, orientation: str = "CENTER"):
        """Subtly glances toward active window/workspace direction without interrupting active states."""
        active_state = getattr(self, "_agent_state", AgentState.IDLE)
        state_val = active_state.value if hasattr(active_state, "value") else str(active_state)
        if state_val in ("LISTENING", "THINKING", "SPEAKING", "WORKING", "WAITING_FOR_PERMISSION"):
            return
        now = time.time()
        self._last_screen_glance_time = now
        self.active_choreography = "screen_glance"
        self.current_stage = ChoreographyStage.NOTICE
        self._stage_elapsed = 0.0
        gx = -1.1 if orientation == "LEFT" else (1.1 if orientation == "RIGHT" else 0.0)
        gy = 0.6 if orientation == "CENTER" else 0.2
        glance_pose = ExpressionPose(
            name="screen_glance",
            eye_x_l=gx, eye_x_r=gx, eye_y_l=gy, eye_y_r=gy,
            head_rot_z=-1.8 if orientation == "LEFT" else (1.8 if orientation == "RIGHT" else 0.0),
        )
        seq = AnimationSequence(
            name="screen_glance_seq",
            priority=AnimationPriority.PERSONALITY,
            keyframes=[
                Keyframe(duration=0.65, pose_name="screen_glance", custom_pose=glance_pose),
                Keyframe(duration=0.35, pose_name="neutral"),
            ],
            on_complete=lambda: (setattr(self, "active_choreography", None), setattr(self, "current_stage", ChoreographyStage.NEUTRAL)),
        )
        self.anim._sequences["screen_glance_seq"] = lambda: seq
        self.anim.play_sequence("screen_glance_seq", priority=AnimationPriority.PERSONALITY)

    # ------------------------------------------------------------------
    # 4. Backend Agent State Synchronization
    # ------------------------------------------------------------------

    def sync_agent_state(self, state: AgentState):
        """
        Authoritative mapping from backend agent lifecycle to visual choreographies.
        """
        now = time.time()
        if isinstance(state, str):
            state = AgentState.from_str(state)
        self._agent_state = state

        # Any active state updates interaction timestamp and notifies presence controller
        if state in (AgentState.LISTENING, AgentState.THINKING, AgentState.WORKING, AgentState.SPEAKING, AgentState.WAITING_FOR_PERMISSION, AgentState.CANCELLED):
            self._last_speech_or_interaction_time = now
            self.presence_controller.notify_user_interaction()
            self._next_subtle_twitch = max(self._next_subtle_twitch, now + 15.0)

            # Cancel incompatible ambient/idle choreographies immediately
            if (
                self.active_choreography in ("idle_peek", "screen_glance", "user_return")
                or self.anim.active_priority <= AnimationPriority.ATTENTION
            ):
                self.anim.stop_sequence(recover_to_neutral=False)
                self.active_choreography = None
                self.current_stage = ChoreographyStage.NEUTRAL

            # "Caught peeking" micro-interaction:
            # If user speaks or active command arrives while SPIDY is peeking, transition immediately:
            # PEEKING -> SURPRISED -> ATTENTIVE -> LISTENING (<10ms)
            if reaction_engine.is_peeking() or self.presence_controller.is_peeking:
                reaction_engine.handle_caught_peeking()
                self.handle_caught_peeking()

        self.presence_controller.notify_agent_state(state.value if hasattr(state, "value") else str(state))

        if state in (AgentState.IDLE, AgentState.CANCELLED):
            if self.anim.active_priority <= AnimationPriority.TASK:
                self.anim.stop_sequence(recover_to_neutral=False)
            self.active_choreography = None
            self.current_stage = ChoreographyStage.NEUTRAL
            self.expr.apply_preset("neutral")
            self._next_subtle_twitch = max(self._next_subtle_twitch, now + random.uniform(14.0, 28.0))

        elif state == AgentState.LISTENING:
            self.anim.stop_sequence(recover_to_neutral=False)
            self.expr.apply_preset("attentive")

        elif state == AgentState.THINKING:
            # Notice request → thoughtful squint
            self.expr.apply_preset("thinking")

        elif state == AgentState.WORKING:
            # Focused posture
            self.expr.apply_preset("working")

        elif state == AgentState.OBSERVING:
            self.expr.apply_preset("curious")

        elif state == AgentState.SPEAKING:
            self.expr.apply_preset("speaking")

        elif state == AgentState.SUCCESS:
            self.play_celebration_choreography()

        elif state == AgentState.ERROR:
            self.expr.apply_preset("error_concerned")

        elif state == AgentState.WAITING_FOR_PERMISSION or state == AgentState.WAITING_FOR_USER:
            self.expr.apply_preset("attentive")

        elif state == AgentState.DISCONNECTED:
            self.expr.apply_preset("calm")

    def handle_interruption(self):
        """Immediately halt incompatible ambient behaviors on user interruption."""
        now = time.time()
        self.presence_controller.notify_user_interaction()
        if self.active_choreography in ("idle_peek", "screen_glance", "user_return") or self.anim.active_priority <= AnimationPriority.ATTENTION:
            self.anim.stop_sequence(recover_to_neutral=False)
        self.active_choreography = None
        self.current_stage = ChoreographyStage.NEUTRAL
        self._next_subtle_twitch = now + 15.0
        self.expr.apply_preset("attentive")

    def shutdown(self):
        """Cleanly cancel active choreographies and reset ambient state on shutdown."""
        self.active_choreography = None
        self.current_stage = ChoreographyStage.NEUTRAL
        if hasattr(self, "anim") and self.anim:
            self.anim.stop_sequence(recover_to_neutral=False)

    # ------------------------------------------------------------------
    # 5. Continuous Tick & Non-Distracting Idle Management
    # ------------------------------------------------------------------

    def tick(self, dt: float):
        """Continuous director tick called at 60 FPS."""
        now = time.time()
        ctx = self.desktop_awareness.poll_context()

        # Update active choreography progression
        if self.active_choreography:
            self._stage_elapsed += dt
            if self.active_choreography == "arrival":
                if self._stage_elapsed < 0.35:
                    self.current_stage = ChoreographyStage.NOTICE
                elif self._stage_elapsed < 0.70:
                    self.current_stage = ChoreographyStage.ANTICIPATION
                elif self._stage_elapsed < 1.25:
                    self.current_stage = ChoreographyStage.REACTION
                elif self._stage_elapsed < 1.85:
                    self.current_stage = ChoreographyStage.PEAK
                elif self._stage_elapsed < 2.25:
                    self.current_stage = ChoreographyStage.RECOVERY
                else:
                    self.active_choreography = None
                    self.current_stage = ChoreographyStage.NEUTRAL
                    self.anim.stop_sequence(recover_to_neutral=True)
            elif self.active_choreography == "idle_peek":
                if self._stage_elapsed < 0.25:
                    self.current_stage = ChoreographyStage.NOTICE
                elif self._stage_elapsed < 2.05:
                    self.current_stage = ChoreographyStage.PEAK
                elif self._stage_elapsed < 2.50:
                    self.current_stage = ChoreographyStage.RECOVERY
                else:
                    self.active_choreography = None
                    self.current_stage = ChoreographyStage.NEUTRAL
                    reaction_engine.set_peeking_state(False)
                    self.anim.stop_sequence(recover_to_neutral=True)
            elif self.active_choreography == "user_return":
                if self._stage_elapsed < 0.20:
                    self.current_stage = ChoreographyStage.NOTICE
                elif self._stage_elapsed < 0.55:
                    self.current_stage = ChoreographyStage.ANTICIPATION
                elif self._stage_elapsed < 1.10:
                    self.current_stage = ChoreographyStage.REACTION
                elif self._stage_elapsed < 1.45:
                    self.current_stage = ChoreographyStage.PEAK
                else:
                    self.active_choreography = None
                    self.current_stage = ChoreographyStage.NEUTRAL
                    self.anim.stop_sequence(recover_to_neutral=True)
            else:
                if self._stage_elapsed < 0.20:
                    self.current_stage = ChoreographyStage.NOTICE
                elif self._stage_elapsed < 0.50:
                    self.current_stage = ChoreographyStage.ANTICIPATION
                elif self._stage_elapsed < 1.10:
                    self.current_stage = ChoreographyStage.REACTION
                elif self._stage_elapsed < 1.60:
                    self.current_stage = ChoreographyStage.PEAK
                elif self._stage_elapsed < 2.10:
                    self.current_stage = ChoreographyStage.RECOVERY
                else:
                    self.active_choreography = None
                    self.current_stage = ChoreographyStage.NEUTRAL
                    self.anim.stop_sequence(recover_to_neutral=True)

        is_idle_state = (self._agent_state == AgentState.IDLE)

        # Check return from idle (only when companion is in IDLE state)
        if is_idle_state and ctx.returned_from_idle and self.anim.active_priority <= AnimationPriority.ATTENTION:
            self._last_speech_or_interaction_time = now
            self.presence_controller.notify_user_interaction()
            self.play_user_return_greeting()

        # Suppress autonomous distractions while user is busy typing or agent is active
        is_user_busy = ctx.is_user_typing or self._typing_suppressed
        if is_user_busy or not is_idle_state:
            self._next_subtle_twitch = max(self._next_subtle_twitch, now + 12.0)

        # Screen-aware glance when active workspace/app context changes (IDLE only)
        if is_idle_state and ctx.context_changed and not is_user_busy:
            if (now - self._last_screen_glance_time) > 4.5 and self.anim.active_priority <= AnimationPriority.IDLE:
                self.play_screen_glance(ctx.workspace_orientation)

        # Dedicated Local Presence Controller tick (60 FPS local evaluation)
        self.presence_controller.tick(dt, is_user_typing=is_user_busy)

        # Subtle micro-moments scheduler (Living creature autonomous life — IDLE only)
        if (
            is_idle_state
            and now >= self._next_subtle_twitch
            and not is_user_busy
            and not self.active_choreography
            and self.anim.active_priority <= AnimationPriority.IDLE
        ):
            self._next_subtle_twitch = now + random.uniform(16.0, 36.0)
            pool = [
                ("curious_head_tilt", 25),
                ("tiny_gaze_shift", 22),
                ("relaxed_look_around", 18),
                ("playful_glance", 14),
                ("relaxed", 14),
                ("small_bounce", 10),
                ("short_stretch", 10),
                ("quiet_settle", 10),
            ]
            recent = list(self._recent_reactions)
            eligible = [(name, weight) for name, weight in pool if name not in recent[-3:]]
            if not eligible:
                eligible = pool
            names, weights = zip(*eligible)
            choice = random.choices(names, weights=weights, k=1)[0]
            self._recent_reactions.append(choice)
            self.anim.play_sequence(choice, priority=AnimationPriority.PERSONALITY)
