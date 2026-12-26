"""
SPIDY Voice — Mascot Personality, Emotion & Reaction Engine
=============================================================
Provides authoritative, non-blocking, expressive emotion and mascot reactions:
- Centralized CompanionEmotion states:
  CALM, ATTENTIVE, CURIOUS, THINKING, HAPPY, SATISFIED, EXCITED, PLAYFUL,
  SURPRISED, CONFUSED, CONCERNED, FRUSTRATED, SLEEPY, PROUD
- Deterministic system event arbitration:
  USER_DETECTED, LISTENING_STARTED, SPEECH_CONFIRMED, UNDERSTANDING,
  TASK_STARTED, TASK_PROGRESS, TASK_SUCCESS, TASK_FAILED, RECOVERY_STARTED,
  RECOVERY_SUCCESS, USER_INTERRUPTED, PERMISSION_REQUIRED, PERMISSION_GRANTED,
  PERMISSION_DENIED, IDLE_TIMEOUT, SCREEN_CONTEXT_CHANGED, TTS_STARTED, TTS_FINISHED
- Backward-compatible MascotReaction enum & pose mappings
- "Caught peeking" micro-interaction sequence (IDLE_PEEK -> SURPRISED -> ATTENTIVE -> LISTENING)
- Zero blocking of background execution or LLM operations
"""

from enum import Enum
import time
from typing import Any, Callable, Dict, List, Optional, Tuple


class CompanionEmotion(str, Enum):
    """Centralized interaction emotion states."""
    CALM = "CALM"
    ATTENTIVE = "ATTENTIVE"
    CURIOUS = "CURIOUS"
    THINKING = "THINKING"
    HAPPY = "HAPPY"
    SATISFIED = "SATISFIED"
    EXCITED = "EXCITED"
    PLAYFUL = "PLAYFUL"
    SURPRISED = "SURPRISED"
    CONFUSED = "CONFUSED"
    CONCERNED = "CONCERNED"
    FRUSTRATED = "FRUSTRATED"
    SLEEPY = "SLEEPY"
    PROUD = "PROUD"
    ANGRY = "ANGRY"
    APOLOGETIC = "APOLOGETIC"

    # Semantic Aliases
    NEUTRAL = CALM
    LISTENING = ATTENTIVE

    @classmethod
    def from_str(cls, val: str) -> "CompanionEmotion":
        v = (val or "").strip().upper()
        for member in cls:
            if member.value == v or member.name == v:
                return member
        alias_map = {
            "NEUTRAL": cls.CALM,
            "RESTING": cls.CALM,
            "READY": cls.CALM,
            "LISTENING": cls.ATTENTIVE,
            "FOCUSED": cls.ATTENTIVE,
            "WONDER": cls.CURIOUS,
            "REASONING": cls.THINKING,
            "WORKING": cls.ATTENTIVE,
            "SUCCESS": cls.SATISFIED,
            "DONE": cls.SATISFIED,
            "JOYFUL": cls.HAPPY,
            "CELEBRATE": cls.EXCITED,
            "SMILE": cls.HAPPY,
            "SURPRISE": cls.SURPRISED,
            "SHOCKED": cls.SURPRISED,
            "PUZZLED": cls.CONFUSED,
            "ERROR": cls.CONCERNED,
            "WARNING": cls.CONCERNED,
            "FAILED": cls.FRUSTRATED,
            "ANGRY": cls.ANGRY,
            "MAD": cls.ANGRY,
            "IRRITATED": cls.ANGRY,
            "APOLOGETIC": cls.APOLOGETIC,
            "SORRY": cls.APOLOGETIC,
            "TIRED": cls.SLEEPY,
            "REST": cls.SLEEPY,
            "DORMANT": cls.SLEEPY,
            "ACCOMPLISHED": cls.PROUD,
            "RELAXED": cls.CALM,
            "CONFIDENT": cls.PROUD,
            "AMUSED": cls.PLAYFUL,
            "CELEBRATING": cls.EXCITED,
            "SAD": cls.CONCERNED,
            "SCARED": cls.SURPRISED,
            "SUSPICIOUS": cls.CONFUSED,
            "OBSERVING": cls.ATTENTIVE,
        }
        return alias_map.get(v, cls.CALM)


class SystemEvent(str, Enum):
    """Authoritative runtime system events driving companion emotions deterministically."""
    USER_DETECTED = "USER_DETECTED"
    LISTENING_STARTED = "LISTENING_STARTED"
    SPEECH_CONFIRMED = "SPEECH_CONFIRMED"
    UNDERSTANDING = "UNDERSTANDING"
    TASK_STARTED = "TASK_STARTED"
    TASK_PROGRESS = "TASK_PROGRESS"
    TASK_SUCCESS = "TASK_SUCCESS"
    TASK_FAILED = "TASK_FAILED"
    RECOVERY_STARTED = "RECOVERY_STARTED"
    RECOVERY_SUCCESS = "RECOVERY_SUCCESS"
    USER_INTERRUPTED = "USER_INTERRUPTED"
    PERMISSION_REQUIRED = "PERMISSION_REQUIRED"
    PERMISSION_GRANTED = "PERMISSION_GRANTED"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    IDLE_TIMEOUT = "IDLE_TIMEOUT"
    SCREEN_CONTEXT_CHANGED = "SCREEN_CONTEXT_CHANGED"
    TTS_STARTED = "TTS_STARTED"
    TTS_FINISHED = "TTS_FINISHED"


class MascotReaction(str, Enum):
    """Authoritative mascot expressive reaction events (preserved and expanded)."""
    GREETING = "GREETING"
    ACKNOWLEDGEMENT = "ACKNOWLEDGEMENT"
    LISTENING = "LISTENING"
    CURIOUS = "CURIOUS"
    THINKING = "THINKING"
    WORKING = "WORKING"
    WAITING = "WAITING"
    SUCCESS = "SUCCESS"
    CELEBRATE = "CELEBRATE"
    CONFUSED = "CONFUSED"
    FAILED = "FAILED"
    RETRYING = "RETRYING"
    SURPRISED = "SURPRISED"
    PLAYFUL = "PLAYFUL"
    PERMISSION_REQUEST = "PERMISSION_REQUEST"
    INTERRUPTED = "INTERRUPTED"
    ANGRY = "ANGRY"
    IDLE = "IDLE"
    IDLE_PEEK = "IDLE_PEEK"

    @classmethod
    def from_str(cls, val: str) -> "MascotReaction":
        v = (val or "").strip().upper()
        for member in cls:
            if member.value == v or member.name == v:
                return member
        alias_map = {
            "HELLO": cls.GREETING,
            "HI": cls.GREETING,
            "ACK": cls.ACKNOWLEDGEMENT,
            "HEARD": cls.ACKNOWLEDGEMENT,
            "LISTEN": cls.LISTENING,
            "THINK": cls.THINKING,
            "WORK": cls.WORKING,
            "ACTING": cls.WORKING,
            "EXECUTING": cls.WORKING,
            "WAIT": cls.WAITING,
            "HAPPY": cls.SUCCESS,
            "CELEBRATION": cls.CELEBRATE,
            "ERROR": cls.FAILED,
            "FAIL": cls.FAILED,
            "RETRY": cls.RETRYING,
            "SURPRISE": cls.SURPRISED,
            "PLAY": cls.PLAYFUL,
            "PERM": cls.PERMISSION_REQUEST,
            "INTERRUPT": cls.INTERRUPTED,
            "STOP": cls.INTERRUPTED,
            "ANGRY": cls.ANGRY,
            "MAD": cls.ANGRY,
            "FURIOUS": cls.ANGRY,
            "NEUTRAL": cls.IDLE,
            "PEEK": cls.IDLE_PEEK,
        }
        return alias_map.get(v, cls.IDLE)


# Deterministic mapping from system events to companion emotions (0 LLM overhead)
EVENT_TO_EMOTION_MAP: Dict[SystemEvent, CompanionEmotion] = {
    SystemEvent.USER_DETECTED: CompanionEmotion.ATTENTIVE,
    SystemEvent.LISTENING_STARTED: CompanionEmotion.ATTENTIVE,
    SystemEvent.SPEECH_CONFIRMED: CompanionEmotion.ATTENTIVE,
    SystemEvent.UNDERSTANDING: CompanionEmotion.CURIOUS,
    SystemEvent.TASK_STARTED: CompanionEmotion.ATTENTIVE,
    SystemEvent.TASK_PROGRESS: CompanionEmotion.THINKING,
    SystemEvent.TASK_SUCCESS: CompanionEmotion.SATISFIED,
    SystemEvent.TASK_FAILED: CompanionEmotion.CONCERNED,
    SystemEvent.RECOVERY_STARTED: CompanionEmotion.ATTENTIVE,
    SystemEvent.RECOVERY_SUCCESS: CompanionEmotion.PROUD,
    SystemEvent.USER_INTERRUPTED: CompanionEmotion.SURPRISED,
    SystemEvent.PERMISSION_REQUIRED: CompanionEmotion.CURIOUS,
    SystemEvent.PERMISSION_GRANTED: CompanionEmotion.HAPPY,
    SystemEvent.PERMISSION_DENIED: CompanionEmotion.CALM,
    SystemEvent.IDLE_TIMEOUT: CompanionEmotion.SLEEPY,
    SystemEvent.SCREEN_CONTEXT_CHANGED: CompanionEmotion.CURIOUS,
    SystemEvent.TTS_STARTED: CompanionEmotion.ATTENTIVE,
    SystemEvent.TTS_FINISHED: CompanionEmotion.CALM,
}

# Emotion to visual pose mapping
EMOTION_TO_POSE_MAP: Dict[CompanionEmotion, str] = {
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
    CompanionEmotion.SLEEPY: "sleepy",
    CompanionEmotion.PROUD: "proud",
    CompanionEmotion.ANGRY: "angry",
    CompanionEmotion.APOLOGETIC: "apologetic",
}

# Canonical mapping from reaction to visual sequence/pose name
REACTION_TO_POSE_MAP: Dict[MascotReaction, str] = {
    MascotReaction.GREETING: "greeting",
    MascotReaction.ACKNOWLEDGEMENT: "attentive",
    MascotReaction.LISTENING: "attentive",
    MascotReaction.CURIOUS: "curious",
    MascotReaction.THINKING: "thinking",
    MascotReaction.WORKING: "working",
    MascotReaction.WAITING: "sleepy",
    MascotReaction.SUCCESS: "happy",
    MascotReaction.CELEBRATE: "celebrating",
    MascotReaction.CONFUSED: "confused",
    MascotReaction.FAILED: "concerned",
    MascotReaction.RETRYING: "attentive",
    MascotReaction.SURPRISED: "surprise",
    MascotReaction.PLAYFUL: "playful",
    MascotReaction.PERMISSION_REQUEST: "curious",
    MascotReaction.INTERRUPTED: "surprise",
    MascotReaction.ANGRY: "angry",
    MascotReaction.IDLE: "neutral",
    MascotReaction.IDLE_PEEK: "curious",
}


class ReactionEngine:
    """Central engine for scheduling and arbitrating companion emotions and mascot reactions."""

    def __init__(self):
        self.current_reaction: MascotReaction = MascotReaction.IDLE
        self.current_emotion: CompanionEmotion = CompanionEmotion.CALM
        self.last_reaction_time: float = 0.0
        self._listeners: List[Callable[[Any, str], Any]] = []
        self._is_peeking: bool = False

    def add_listener(self, listener: Callable[[Any, str], Any]):
        """Register a callback for visual reaction or emotion dispatches."""
        self._listeners.append(listener)

    def trigger_event(self, event: SystemEvent, message: str = "") -> Tuple[CompanionEmotion, str]:
        """Deterministically resolve a system event into an emotion and visual pose."""
        emotion = EVENT_TO_EMOTION_MAP.get(event, CompanionEmotion.CALM)
        self.current_emotion = emotion
        self.last_reaction_time = time.time()
        pose_name = EMOTION_TO_POSE_MAP.get(emotion, "neutral")

        for cb in self._listeners:
            try:
                cb(emotion, pose_name)
            except Exception:
                pass

        return emotion, pose_name

    def process_event(self, event: SystemEvent, message: str = "") -> Tuple[CompanionEmotion, str]:
        """Alias for trigger_event for deterministic state processing."""
        return self.trigger_event(event, message)

    def trigger_reaction(self, reaction: MascotReaction, message: str = "") -> str:
        """Trigger a cute reaction and notify all visual listeners."""
        self.current_reaction = reaction
        self.last_reaction_time = time.time()
        pose_name = REACTION_TO_POSE_MAP.get(reaction, "neutral")

        for cb in self._listeners:
            try:
                cb(reaction, pose_name)
            except Exception:
                pass

        return pose_name

    def set_peeking_state(self, is_peeking: bool):
        """Track whether companion is currently in an idle peek."""
        self._is_peeking = is_peeking

    def is_peeking(self) -> bool:
        return self._is_peeking

    def handle_caught_peeking(self) -> List[Tuple[str, str]]:
        """
        Micro-interaction: When user speaks while SPIDY is peeking,
        immediately transition: IDLE_PEEK -> SURPRISED -> ATTENTIVE -> LISTENING.
        """
        self._is_peeking = False
        steps = [
            ("SURPRISED", "surprise"),
            ("ATTENTIVE", "attentive"),
            ("LISTENING", "attentive"),
        ]
        self.current_reaction = MascotReaction.LISTENING
        self.current_emotion = CompanionEmotion.ATTENTIVE
        self.last_reaction_time = time.time()

        for state_name, pose_name in steps:
            for cb in self._listeners:
                try:
                    cb(state_name, pose_name)
                except Exception:
                    pass

        return steps

    def get_pose_for_reaction(self, reaction: MascotReaction) -> str:
        return REACTION_TO_POSE_MAP.get(reaction, "neutral")

    def get_pose_for_emotion(self, emotion: CompanionEmotion) -> str:
        return EMOTION_TO_POSE_MAP.get(emotion, "neutral")


# Global singleton instance
reaction_engine = ReactionEngine()
