"""
SPIDY Voice — Animation Engine & Layered Priority Blending
==========================================================
Manages layered procedural animations, priority arbitration, multi-step choreographies,
anticipation pauses, and smooth recovery transitions back to neutral.

Layer Stack:
- BASE_IDLE: Ambient breathing and sinusoidal hover
- GAZE: Gaze offsets and spring tracking
- ATTENTION: Psychological attention posture (curious perk, attentive rise)
- EXPRESSION: Morphing facial pill eyes and shape
- HEAD_MOTION: 3D rotational pitch/yaw/roll and lean
- HAND_MOTION: Asymmetric side pod movement
- INTERACTION: Squish/recoil, tap reactions
- TASK: Dynamic Island size and state
- SPEECH: Audio-synchronized soft pulse
- EMOTION: Mood overlays (joy, concern, annoyance)

Priority Hierarchy:
EMERGENCY_ERROR > INTERACTION > CAMERA_GESTURE > LISTENING > SPEAKING > TASK > ATTENTION > PERSONALITY > IDLE
"""

import math
import random
import time
from dataclasses import dataclass
from enum import IntEnum
from typing import Callable, Dict, List, Optional, Tuple

from desktop_companion.expression_controller import ExpressionController, ExpressionPose


class AnimationPriority(IntEnum):
    IDLE = 10
    PERSONALITY = 20
    USER_PRESENCE = 25
    ATTENTION = 30
    TASK = 35
    SPEAKING = 45
    LISTENING = 55
    CAMERA_GESTURE = 70
    INTERACTION = 80
    FILE_DROP = 85
    EMERGENCY_ERROR = 90



@dataclass
class Keyframe:
    duration: float              # duration in seconds to reach/hold this keyframe
    pose_name: str               # preset pose or custom
    anticipation_delay: float = 0.0 # optional brief pause before moving
    custom_pose: Optional[ExpressionPose] = None


class AnimationSequence:
    """Multi-step procedural animation with anticipation and clean recovery."""

    def __init__(self, name: str, keyframes: List[Keyframe], priority: AnimationPriority, on_complete: Optional[Callable] = None):
        self.name = name
        self.keyframes = keyframes
        self.priority = priority
        self.on_complete = on_complete
        self.current_idx = 0
        self.start_time = 0.0
        self.total_duration = sum(k.duration + k.anticipation_delay for k in keyframes)
        self.is_active = False

    def start(self, now: float):
        self.current_idx = 0
        self.start_time = now
        self.is_active = True

    def get_current_keyframe(self, now: float) -> Optional[Tuple[Keyframe, float]]:
        if not self.is_active:
            return None
        elapsed = now - self.start_time
        accum = 0.0
        for k in self.keyframes:
            step_dur = k.duration + k.anticipation_delay
            if elapsed < accum + step_dur:
                step_elapsed = elapsed - accum
                progress = max(0.0, min(1.0, (step_elapsed - k.anticipation_delay) / max(0.001, k.duration)))
                return k, progress
            accum += step_dur

        self.is_active = False
        if self.on_complete:
            self.on_complete()
        return None


class AnimationEngine:
    """
    Coordinates character animation layers, active sequences,
    priority arbitration, and speech-synchronization.
    """

    def __init__(self, expression_controller: ExpressionController):
        self.expr = expression_controller
        self.active_sequence: Optional[AnimationSequence] = None
        self.active_priority = AnimationPriority.IDLE

        # Layer overrides & additive offsets
        self.gaze_x: float = 0.0
        self.gaze_y: float = 0.0
        self.head_sway: float = 0.0
        self.head_bob: float = 0.0
        self.hover_y: float = 0.0
        self.breathe_s: float = 1.0

        # Audio-reactive pulse
        self.audio_energy: float = 0.0
        self.speech_pulse: float = 0.0
        self.speech_ear_boost: float = 0.0
        self.speech_body_bob: float = 0.0

        # Hand independent timing
        self.hand_l_offset_y: float = 0.0
        self.hand_r_offset_y: float = 0.0
        self._last_tick = time.time()

        # Operational state recovery hook (prevents clobbering active state on complete)
        self.recovery_pose_provider: Optional[Callable[[], str]] = None

        # Sequence catalog
        self._sequences: Dict[str, Callable[[], AnimationSequence]] = self._init_sequence_catalog()

    def play_sequence(self, name: str, priority: Optional[AnimationPriority] = None, on_complete: Optional[Callable] = None) -> bool:
        """Play a choreographic sequence if it meets or exceeds active priority."""
        seq_factory = self._sequences.get(name)
        if not seq_factory:
            # Wrap standalone preset in a protective sequence so it is not instantly wiped
            seq = AnimationSequence(
                name=name,
                priority=priority if priority is not None else AnimationPriority.INTERACTION,
                keyframes=[
                    Keyframe(duration=1.80, pose_name=name),
                    Keyframe(duration=0.35, pose_name="neutral"),
                ]
            )
        else:
            seq = seq_factory()
            if priority is not None:
                seq.priority = priority

        if on_complete:
            seq.on_complete = on_complete

        # Priority arbitration: only interrupt if priority is greater or equal, or if current finished
        if self.active_sequence and self.active_sequence.is_active:
            if seq.priority < self.active_sequence.priority:
                return False  # Yield to higher-priority animation

        self.active_sequence = seq
        self.active_priority = seq.priority
        self.active_sequence.start(time.time())
        return True

    def stop_sequence(self, recover_to_neutral: bool = True):
        """Immediately halt active sequence and smoothly ease back to operational state."""
        if self.active_sequence:
            self.active_sequence.is_active = False
            self.active_sequence = None
        self.active_priority = AnimationPriority.IDLE
        if recover_to_neutral:
            recovery_pose = "neutral"
            if self.recovery_pose_provider:
                try:
                    recovery_pose = self.recovery_pose_provider() or "neutral"
                except Exception:
                    recovery_pose = "neutral"
            self.expr.apply_preset(recovery_pose)

    def set_audio_energy(self, energy: float):
        """Feed real-time microphone or TTS output energy (0.0 to 1.0) for speech pulsing."""
        self.audio_energy = max(0.0, min(1.0, energy))

    def update(self, dt: float, phase: float, is_island: bool = True):
        """Perform layer blending and parameter simulation for the current tick."""
        now = time.time()

        # ── 1. Update Active Sequence Choreography ───────────────────
        if self.active_sequence and self.active_sequence.is_active:
            res = self.active_sequence.get_current_keyframe(now)
            if res:
                keyframe, progress = res
                if keyframe.custom_pose:
                    self.expr.set_target_pose(keyframe.custom_pose)
                else:
                    self.expr.apply_preset(keyframe.pose_name)
            else:
                # Sequence finished: Clean recovery to operational state
                self.active_sequence = None
                self.active_priority = AnimationPriority.IDLE
                recovery_pose = "neutral"
                if self.recovery_pose_provider:
                    try:
                        recovery_pose = self.recovery_pose_provider() or "neutral"
                    except Exception:
                        recovery_pose = "neutral"
                self.expr.apply_preset(recovery_pose)

        # ── 2. Layer: BASE_IDLE (Continuous Sinusoidal Float & Breathe) ─
        if is_island:
            self.hover_y = 1.2 * math.sin(phase * 1.1) + 0.3 * math.sin(phase * 2.1)
            self.head_sway = 0.6 * math.sin(phase * 0.7 + 0.4)
            self.head_bob = 0.4 * math.sin(phase * 1.3)
        else:
            self.hover_y = 8.5 * math.sin(phase * 1.0) + 1.5 * math.sin(phase * 2.3)
            self.head_sway = 2.0 * math.sin(phase * 0.7 + 0.5)
            self.head_bob = 2.5 * math.sin(phase * 1.4)

        self.breathe_s = 1.0 + 0.008 * math.sin(phase * 0.9)

        # ── 3. Layer: SPEECH (Audio-Synchronized Soft Pulse) ──────────
        # Driven strictly by genuine audio_energy (0.0 when silent/unavailable)
        if self.audio_energy > 0.005:
            target_pulse = self.audio_energy * 0.045
            self.speech_pulse += (target_pulse - self.speech_pulse) * 0.35
            self.speech_ear_boost += (min(0.6, self.audio_energy * 0.8) - self.speech_ear_boost) * 0.30
            self.speech_body_bob += (min(2.0, self.audio_energy * 2.5) - self.speech_body_bob) * 0.30
        else:
            self.speech_pulse *= 0.75
            self.speech_ear_boost *= 0.75
            self.speech_body_bob *= 0.75
        self.breathe_s += self.speech_pulse

        # ── 4. Layer: HAND INDEPENDENCE & ASYMMETRY ───────────────────
        # Hand asymmetry: left leads, right follows with phase offset
        l_phase = phase * 1.0 + 0.85
        r_phase = phase * 1.0 + 2.15
        self.hand_l_offset_y = 1.5 * math.sin(l_phase)
        self.hand_r_offset_y = 1.5 * math.sin(r_phase)

        # ── 5. Advance Expression Spring Simulations ─────────────────
        self.expr.update(dt)

    def _init_sequence_catalog(self) -> Dict[str, Callable[[], AnimationSequence]]:
        """Construct multi-step keyframe sequences with natural timing and anticipation."""
        return {
            # STATE B: GREETING (0.8-2.0s multi-step friendly sequence)
            "greeting": lambda: AnimationSequence(
                name="greeting",
                priority=AnimationPriority.PERSONALITY,
                keyframes=[
                    # Step 1-3: Anticipation lift & focus
                    Keyframe(duration=0.25, pose_name="attentive", anticipation_delay=0.08),
                    # Step 4-7: Friendly lean, soft eye arc, hand peek
                    Keyframe(duration=0.65, pose_name="greeting"),
                    # Step 8-10: Soft nod & settle
                    Keyframe(duration=0.45, pose_name="curious"),
                    # Step 11: Clean recovery
                    Keyframe(duration=0.35, pose_name="neutral"),
                ]
            ),

            # STATE C: CURIOUS (Anticipation pause, head tilt, focus, relax)
            "curious": lambda: AnimationSequence(
                name="curious",
                priority=AnimationPriority.ATTENTION,
                keyframes=[
                    # Step 1: Notice & anticipation pause
                    Keyframe(duration=0.18, pose_name="neutral", anticipation_delay=0.10),
                    # Step 2: Head tilt & vertical eye asymmetry
                    Keyframe(duration=0.75, pose_name="curious"),
                    # Step 3: Focused hold
                    Keyframe(duration=0.40, pose_name="curious"),
                    # Step 4: Gentle relaxation back
                    Keyframe(duration=0.35, pose_name="neutral"),
                ]
            ),

            # STATE F: PLAYFUL (Bounce, lean, hand out, rebound)
            "playful": lambda: AnimationSequence(
                name="playful",
                priority=AnimationPriority.PERSONALITY,
                keyframes=[
                    Keyframe(duration=0.22, pose_name="click_reaction", anticipation_delay=0.05),
                    Keyframe(duration=0.60, pose_name="playful"),
                    Keyframe(duration=0.35, pose_name="greeting"),
                    Keyframe(duration=0.30, pose_name="neutral"),
                ]
            ),

            # STATE L: SURPRISE / STARTLE (Quick widen, backward recoil, recover 300-900ms)
            "surprise": lambda: AnimationSequence(
                name="surprise",
                priority=AnimationPriority.INTERACTION,
                keyframes=[
                    Keyframe(duration=0.28, pose_name="surprise", anticipation_delay=0.02),
                    Keyframe(duration=0.32, pose_name="attentive"),
                    Keyframe(duration=0.25, pose_name="neutral"),
                ]
            ),

            # STATE M: ANNOYED ("Really?" flatter eyes, subtle downward tilt, blink, recover)
            "annoyed": lambda: AnimationSequence(
                name="annoyed",
                priority=AnimationPriority.PERSONALITY,
                keyframes=[
                    Keyframe(duration=0.20, pose_name="neutral", anticipation_delay=0.12),
                    Keyframe(duration=0.90, pose_name="annoyed"),
                    Keyframe(duration=0.25, pose_name="sleepy"), # brief blink
                    Keyframe(duration=0.35, pose_name="neutral"),
                ]
            ),

            # STATE: FRUSTRATED (Tight compressed flat eyes with inward slant, squashed head)
            "frustrated": lambda: AnimationSequence(
                name="frustrated",
                priority=AnimationPriority.TASK,
                keyframes=[
                    Keyframe(duration=0.18, pose_name="neutral", anticipation_delay=0.06),
                    Keyframe(duration=1.70, pose_name="frustrated"),
                    Keyframe(duration=0.35, pose_name="annoyed"),
                    Keyframe(duration=0.30, pose_name="neutral"),
                ]
            ),

            # STATE: CONFUSED (Quizzical puppy tilt, asymmetric eye slit, curious look)
            "confused": lambda: AnimationSequence(
                name="confused",
                priority=AnimationPriority.INTERACTION,
                keyframes=[
                    Keyframe(duration=0.18, pose_name="attentive", anticipation_delay=0.04),
                    Keyframe(duration=1.75, pose_name="confused"),
                    Keyframe(duration=0.35, pose_name="curious"),
                    Keyframe(duration=0.30, pose_name="neutral"),
                ]
            ),

            # STATE: SAD (Outward droop, downcast gaze, gentle recovery)
            "sad": lambda: AnimationSequence(
                name="sad",
                priority=AnimationPriority.INTERACTION,
                keyframes=[
                    Keyframe(duration=0.20, pose_name="neutral", anticipation_delay=0.05),
                    Keyframe(duration=1.80, pose_name="sad"),
                    Keyframe(duration=0.40, pose_name="sleepy"),
                    Keyframe(duration=0.30, pose_name="neutral"),
                ]
            ),

            # STATE: SCARED (Alert recoil, tense widened circular orbs, cautious recover)
            "scared": lambda: AnimationSequence(
                name="scared",
                priority=AnimationPriority.INTERACTION,
                keyframes=[
                    Keyframe(duration=0.15, pose_name="surprise", anticipation_delay=0.02),
                    Keyframe(duration=1.60, pose_name="scared"),
                    Keyframe(duration=0.35, pose_name="attentive"),
                    Keyframe(duration=0.30, pose_name="neutral"),
                ]
            ),

            # STATE: SUSPICIOUS (Half-lidded asymmetric squint, sideways glance)
            "suspicious": lambda: AnimationSequence(
                name="suspicious",
                priority=AnimationPriority.INTERACTION,
                keyframes=[
                    Keyframe(duration=0.20, pose_name="neutral", anticipation_delay=0.06),
                    Keyframe(duration=1.80, pose_name="suspicious"),
                    Keyframe(duration=0.35, pose_name="attentive"),
                    Keyframe(duration=0.30, pose_name="neutral"),
                ]
            ),

            # STATE: HAPPY (Smiling upturned crescent arcs)
            "happy": lambda: AnimationSequence(
                name="happy",
                priority=AnimationPriority.TASK,
                keyframes=[
                    Keyframe(duration=0.18, pose_name="attentive", anticipation_delay=0.04),
                    Keyframe(duration=1.60, pose_name="happy"),
                    Keyframe(duration=0.40, pose_name="greeting"),
                    Keyframe(duration=0.30, pose_name="neutral"),
                ]
            ),

            # STATE: EXCITED (Joyful bounce, energetic crescents)
            "excited": lambda: AnimationSequence(
                name="excited",
                priority=AnimationPriority.TASK,
                keyframes=[
                    Keyframe(duration=0.15, pose_name="click_reaction", anticipation_delay=0.03),
                    Keyframe(duration=1.70, pose_name="excited"),
                    Keyframe(duration=0.40, pose_name="happy"),
                    Keyframe(duration=0.30, pose_name="neutral"),
                ]
            ),

            # STATE: AMUSED (Playful curved eye compression, head tilt)
            "amused": lambda: AnimationSequence(
                name="amused",
                priority=AnimationPriority.INTERACTION,
                keyframes=[
                    Keyframe(duration=0.18, pose_name="playful", anticipation_delay=0.04),
                    Keyframe(duration=1.60, pose_name="amused"),
                    Keyframe(duration=0.35, pose_name="happy"),
                    Keyframe(duration=0.30, pose_name="neutral"),
                ]
            ),

            # STATE: PROUD (Puffed posture, chin up, confident crescents)
            "proud": lambda: AnimationSequence(
                name="proud",
                priority=AnimationPriority.TASK,
                keyframes=[
                    Keyframe(duration=0.20, pose_name="confident", anticipation_delay=0.05),
                    Keyframe(duration=1.80, pose_name="proud"),
                    Keyframe(duration=0.35, pose_name="neutral"),
                ]
            ),

            # STATE: CELEBRATING (Celebration bounce & waves)
            "celebrating": lambda: AnimationSequence(
                name="celebrating",
                priority=AnimationPriority.TASK,
                keyframes=[
                    Keyframe(duration=0.18, pose_name="excited", anticipation_delay=0.04),
                    Keyframe(duration=1.70, pose_name="celebrating"),
                    Keyframe(duration=0.40, pose_name="happy"),
                    Keyframe(duration=0.30, pose_name="neutral"),
                ]
            ),

            # STATE: SLEEPY (Gradual eyelid drop, heavy lids, calm resting)
            "sleepy": lambda: AnimationSequence(
                name="sleepy",
                priority=AnimationPriority.PERSONALITY,
                keyframes=[
                    Keyframe(duration=0.30, pose_name="relaxed", anticipation_delay=0.08),
                    Keyframe(duration=2.00, pose_name="sleepy"),
                    Keyframe(duration=0.35, pose_name="neutral"),
                ]
            ),

            # STATE: RELAXED (Soft settle, calm presence)
            "relaxed": lambda: AnimationSequence(
                name="relaxed",
                priority=AnimationPriority.PERSONALITY,
                keyframes=[
                    Keyframe(duration=0.25, pose_name="neutral", anticipation_delay=0.06),
                    Keyframe(duration=1.80, pose_name="relaxed"),
                    Keyframe(duration=0.35, pose_name="neutral"),
                ]
            ),

            # STATE: CONFIDENT (Steady gaze, composure)
            "confident": lambda: AnimationSequence(
                name="confident",
                priority=AnimationPriority.INTERACTION,
                keyframes=[
                    Keyframe(duration=0.20, pose_name="attentive", anticipation_delay=0.04),
                    Keyframe(duration=1.80, pose_name="confident"),
                    Keyframe(duration=0.35, pose_name="neutral"),
                ]
            ),

            # STATE: OBSERVING (Focused attention)
            "observing": lambda: AnimationSequence(
                name="observing",
                priority=AnimationPriority.INTERACTION,
                keyframes=[
                    Keyframe(duration=0.20, pose_name="attentive", anticipation_delay=0.04),
                    Keyframe(duration=1.80, pose_name="observing"),
                    Keyframe(duration=0.35, pose_name="neutral"),
                ]
            ),

            # STATE: ANGRY (Intense furrowed eyes, slight head forward lean, soft outline)
            "angry": lambda: AnimationSequence(
                name="angry",
                priority=AnimationPriority.INTERACTION,
                keyframes=[
                    Keyframe(duration=0.20, pose_name="neutral", anticipation_delay=0.08),
                    Keyframe(duration=1.80, pose_name="angry"),
                    Keyframe(duration=0.45, pose_name="annoyed"),
                    Keyframe(duration=0.35, pose_name="neutral"),
                ]
            ),

            # STATE: APOLOGETIC (Downcast shy look, subtle head dip, hands hesitant)
            "apologetic": lambda: AnimationSequence(
                name="apologetic",
                priority=AnimationPriority.TASK,
                keyframes=[
                    Keyframe(duration=0.25, pose_name="neutral", anticipation_delay=0.06),
                    Keyframe(duration=1.80, pose_name="apologetic"),
                    Keyframe(duration=0.45, pose_name="sleepy"),
                    Keyframe(duration=0.35, pose_name="neutral"),
                ]
            ),

            # STATE: CONCERNED / ERROR
            "concerned": lambda: AnimationSequence(
                name="concerned",
                priority=AnimationPriority.TASK,
                keyframes=[
                    Keyframe(duration=0.20, pose_name="attentive", anticipation_delay=0.05),
                    Keyframe(duration=1.80, pose_name="concerned"),
                    Keyframe(duration=0.40, pose_name="neutral"),
                ]
            ),
            "error_concerned": lambda: AnimationSequence(
                name="error_concerned",
                priority=AnimationPriority.TASK,
                keyframes=[
                    Keyframe(duration=0.20, pose_name="attentive", anticipation_delay=0.05),
                    Keyframe(duration=1.80, pose_name="error_concerned"),
                    Keyframe(duration=0.45, pose_name="neutral"),
                ]
            ),

            # STATE: THINKING & HEAD TILT
            "thinking": lambda: AnimationSequence(
                name="thinking",
                priority=AnimationPriority.TASK,
                keyframes=[
                    Keyframe(duration=0.20, pose_name="attentive", anticipation_delay=0.05),
                    Keyframe(duration=1.60, pose_name="thinking"),
                    Keyframe(duration=0.40, pose_name="neutral"),
                ]
            ),
            "curious_head_tilt": lambda: AnimationSequence(
                name="curious_head_tilt",
                priority=AnimationPriority.ATTENTION,
                keyframes=[
                    Keyframe(duration=0.20, pose_name="neutral", anticipation_delay=0.05),
                    Keyframe(duration=1.50, pose_name="curious"),
                    Keyframe(duration=0.40, pose_name="neutral"),
                ]
            ),

            # STATE O: SUCCESS / HAPPY (1.8-2.4s celebratory upward tilt, bounce, return)
            "success_happy": lambda: AnimationSequence(
                name="success_happy",
                priority=AnimationPriority.TASK,
                keyframes=[
                    Keyframe(duration=0.20, pose_name="attentive", anticipation_delay=0.04),
                    Keyframe(duration=1.50, pose_name="success_happy"),
                    Keyframe(duration=0.45, pose_name="greeting"),
                    Keyframe(duration=0.35, pose_name="neutral"),
                ]
            ),


            # STATE P: DIZZY (Temporary head roll, misaligned eyes, wobble, stabilize, 1.2-1.8s)
            "dizzy": lambda: AnimationSequence(
                name="dizzy",
                priority=AnimationPriority.INTERACTION,
                keyframes=[
                    Keyframe(duration=0.45, pose_name="dizzy"),
                    Keyframe(duration=0.45, pose_name="dizzy"),
                    Keyframe(duration=0.40, pose_name="curious"),
                    Keyframe(duration=0.35, pose_name="neutral"),
                ]
            ),

            # STATE Q: SLAP_IMPACT (Fast recoil, horizontal eye compression, rebound)
            "slap_impact": lambda: AnimationSequence(
                name="slap_impact",
                priority=AnimationPriority.INTERACTION,
                keyframes=[
                    Keyframe(duration=0.16, pose_name="slap_impact", anticipation_delay=0.01),
                    Keyframe(duration=0.35, pose_name="click_reaction"),
                    Keyframe(duration=0.30, pose_name="annoyed"),
                    Keyframe(duration=0.35, pose_name="neutral"),
                ]
            ),

            # STATE R: TRANSFORMATION_SILLY (Rare temporary morph to rounded squircle, pause, morph back)
            "transformation_silly": lambda: AnimationSequence(
                name="transformation_silly",
                priority=AnimationPriority.PERSONALITY,
                keyframes=[
                    Keyframe(duration=0.35, pose_name="curious", anticipation_delay=0.08),
                    Keyframe(duration=0.95, pose_name="transformation_silly"),
                    Keyframe(duration=0.45, pose_name="transformation_silly"),
                    Keyframe(duration=0.40, pose_name="neutral"),
                ]
            ),

            # AUTONOMOUS LIVING CREATURE SEQUENCES
            "slow_blink": lambda: AnimationSequence(
                name="slow_blink",
                priority=AnimationPriority.PERSONALITY,
                keyframes=[
                    Keyframe(duration=0.22, pose_name="sleepy_dip", anticipation_delay=0.04),
                    Keyframe(duration=0.18, pose_name="sleepy"),
                    Keyframe(duration=0.25, pose_name="neutral"),
                ]
            ),
            "double_blink": lambda: AnimationSequence(
                name="double_blink",
                priority=AnimationPriority.PERSONALITY,
                keyframes=[
                    Keyframe(duration=0.10, pose_name="sleepy"),
                    Keyframe(duration=0.08, pose_name="attentive"),
                    Keyframe(duration=0.12, pose_name="sleepy"),
                    Keyframe(duration=0.20, pose_name="neutral"),
                ]
            ),
            "tiny_gaze_shift": lambda: AnimationSequence(
                name="tiny_gaze_shift",
                priority=AnimationPriority.PERSONALITY,
                keyframes=[
                    Keyframe(duration=0.30, pose_name="attentive", anticipation_delay=0.06),
                    Keyframe(duration=0.55, pose_name="playful_glance"),
                    Keyframe(duration=0.35, pose_name="neutral"),
                ]
            ),
            "curious_head_tilt": lambda: AnimationSequence(
                name="curious_head_tilt",
                priority=AnimationPriority.PERSONALITY,
                keyframes=[
                    Keyframe(duration=0.25, pose_name="attentive", anticipation_delay=0.05),
                    Keyframe(duration=0.75, pose_name="curious_tilt"),
                    Keyframe(duration=0.40, pose_name="curious"),
                    Keyframe(duration=0.35, pose_name="neutral"),
                ]
            ),
            "sleepy_dip": lambda: AnimationSequence(
                name="sleepy_dip",
                priority=AnimationPriority.PERSONALITY,
                keyframes=[
                    Keyframe(duration=0.45, pose_name="sleepy_dip", anticipation_delay=0.08),
                    Keyframe(duration=0.35, pose_name="sleepy"),
                    Keyframe(duration=0.30, pose_name="attentive"),
                    Keyframe(duration=0.35, pose_name="neutral"),
                ]
            ),
            "short_stretch": lambda: AnimationSequence(
                name="short_stretch",
                priority=AnimationPriority.PERSONALITY,
                keyframes=[
                    Keyframe(duration=0.30, pose_name="short_stretch", anticipation_delay=0.05),
                    Keyframe(duration=0.45, pose_name="short_stretch"),
                    Keyframe(duration=0.35, pose_name="neutral"),
                ]
            ),
            "small_bounce": lambda: AnimationSequence(
                name="small_bounce",
                priority=AnimationPriority.PERSONALITY,
                keyframes=[
                    Keyframe(duration=0.18, pose_name="click_reaction", anticipation_delay=0.03),
                    Keyframe(duration=0.45, pose_name="small_bounce"),
                    Keyframe(duration=0.30, pose_name="neutral"),
                ]
            ),
            "playful_glance": lambda: AnimationSequence(
                name="playful_glance",
                priority=AnimationPriority.PERSONALITY,
                keyframes=[
                    Keyframe(duration=0.20, pose_name="attentive", anticipation_delay=0.04),
                    Keyframe(duration=0.60, pose_name="playful_glance"),
                    Keyframe(duration=0.35, pose_name="neutral"),
                ]
            ),
            "relaxed_look_around": lambda: AnimationSequence(
                name="relaxed_look_around",
                priority=AnimationPriority.PERSONALITY,
                keyframes=[
                    Keyframe(duration=0.40, pose_name="curious_tilt", anticipation_delay=0.06),
                    Keyframe(duration=0.50, pose_name="playful_glance"),
                    Keyframe(duration=0.45, pose_name="quiet_settle"),
                    Keyframe(duration=0.35, pose_name="neutral"),
                ]
            ),
            "quiet_settle": lambda: AnimationSequence(
                name="quiet_settle",
                priority=AnimationPriority.PERSONALITY,
                keyframes=[
                    Keyframe(duration=0.45, pose_name="quiet_settle", anticipation_delay=0.05),
                    Keyframe(duration=0.40, pose_name="neutral"),
                ]
            ),
        }
