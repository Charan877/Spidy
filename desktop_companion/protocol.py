"""
SPIDY Voice — Desktop Companion Communication Protocol v1

Defines the structured event contracts exchanged between the SPIDY_VOICE backend
and the native Windows desktop companion over WebSocket.
"""

from dataclasses import asdict, dataclass, field
from enum import Enum
import json
import time
from typing import Any, Dict, List, Optional


class AgentState(str, Enum):
    """Authoritative visual states representing agent lifecycle truth."""
    IDLE = "IDLE"
    LISTENING = "LISTENING"
    THINKING = "THINKING"
    WORKING = "WORKING"
    OBSERVING = "OBSERVING"
    SPEAKING = "SPEAKING"
    WAITING_FOR_PERMISSION = "WAITING_FOR_PERMISSION"
    WAITING_FOR_USER = "WAITING_FOR_USER"
    SUCCESS = "SUCCESS"
    WARNING = "WARNING"
    ERROR = "ERROR"
    QUEUED = "QUEUED"
    CANCELLED = "CANCELLED"
    DISCONNECTED = "DISCONNECTED"

    @classmethod
    def from_str(cls, val: str) -> "AgentState":
        val_upper = (val or "").strip().upper()
        # Map common aliases/synonyms
        mapping = {
            "IDLE": cls.IDLE,
            "CONNECTED": cls.IDLE,
            "ONLINE": cls.IDLE,
            "READY": cls.IDLE,
            "LISTENING": cls.LISTENING,
            "THINKING": cls.THINKING,
            "WORKING": cls.WORKING,
            "ACTING": cls.WORKING,
            "EXECUTING": cls.WORKING,
            "OBSERVING": cls.OBSERVING,
            "READING": cls.OBSERVING,
            "INSPECTING": cls.OBSERVING,
            "SPEAKING": cls.SPEAKING,
            "WAITING_FOR_PERMISSION": cls.WAITING_FOR_PERMISSION,
            "PERMISSION": cls.WAITING_FOR_PERMISSION,
            "WAITING_FOR_USER": cls.WAITING_FOR_USER,
            "SUCCESS": cls.SUCCESS,
            "COMPLETED": cls.SUCCESS,
            "WARNING": cls.WARNING,
            "ERROR": cls.ERROR,
            "FAILED": cls.ERROR,
            "QUEUED": cls.QUEUED,
            "CANCELLED": cls.CANCELLED,
            "CANCELED": cls.CANCELLED,
            "DISCONNECTED": cls.DISCONNECTED,
            "OFFLINE": cls.DISCONNECTED,
        }
        return mapping.get(val_upper, cls.IDLE)



class MicrophoneState(str, Enum):
    """Authoritative states representing hardware microphone capture status."""
    MIC_OFF = "MIC OFF"
    MIC_READY = "MIC READY"
    MIC_LISTENING = "MIC LISTENING"
    MIC_SPEECH_DETECTED = "MIC SPEECH DETECTED"
    MIC_PROCESSING = "MIC PROCESSING"
    MIC_SUPPRESSED = "MIC SUPPRESSED"
    MIC_ERROR = "MIC ERROR"

    @classmethod
    def from_str(cls, val: str) -> "MicrophoneState":
        v = (val or "").strip().upper()
        if "OFF" in v or "DISABLED" in v:
            return cls.MIC_OFF
        if "SUPPRESS" in v or "SPEAKING" in v:
            return cls.MIC_SUPPRESSED
        if v in ("MIC SPEECH DETECTED", "SPEECH DETECTED"):
            return cls.MIC_SPEECH_DETECTED
        if "PROCESS" in v or "TRANSCRIB" in v or "UNDERSTAND" in v or "EXECUT" in v or "SPEECH_DETECTED" in v:
            return cls.MIC_PROCESSING
        if "LISTEN" in v:
            return cls.MIC_LISTENING
        if "ERROR" in v:
            return cls.MIC_ERROR
        return cls.MIC_READY


class SurfaceType(str, Enum):
    """Dynamic presentation surface categories."""
    UNIFIED = "unified"                  # Unified Continuous Intelligence & Market Interface
    INTELLIGENCE = "intelligence"        # Real-time news, geopolitical & market developments
    SCREEN_VISION = "screen_vision"      # Screen analysis, window inspection, OCR, controls
    WEB_RESEARCH = "web_research"        # Multi-source deep research, citations, summary
    SYSTEM = "system"                    # Local hardware telemetry, resource metrics
    TASK = "task"                        # Autonomous execution graph & workflow state
    PERMISSION = "permission"            # Voice-first permission prompt & safety confirmation
    MEDIA = "media"                      # Visual graphs, images, charts
    DOCUMENT = "document"                # Document preview, code editor, files
    CONVERSATION = "conversation"        # Conversational dialogue surface
    BRIEFING = "briefing"                # Daily executive briefing & personal agenda surface


class SurfaceAction(str, Enum):
    OPEN = "OPEN"
    UPDATE = "UPDATE"
    CLOSE = "CLOSE"
    FOCUS = "FOCUS"
    MINIMIZE = "MINIMIZE"
    EXPAND = "EXPAND"
    BACK = "BACK"


@dataclass
class SurfaceModel:
    surface_id: str
    surface_type: SurfaceType
    title: str
    state: str = "active"
    data: Dict[str, Any] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)
    actions: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["surface_type"] = self.surface_type.value if isinstance(self.surface_type, SurfaceType) else self.surface_type
        return d

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "SurfaceModel":
        st_val = data.get("surface_type", SurfaceType.CONVERSATION.value)
        try:
            st = SurfaceType(st_val)
        except Exception:
            st = SurfaceType.CONVERSATION
        return cls(
            surface_id=data.get("surface_id", str(time.time())),
            surface_type=st,
            title=data.get("title", "SPIDY Surface"),
            state=data.get("state", "active"),
            data=data.get("data", {}),
            timestamp=data.get("timestamp", time.time()),
            actions=data.get("actions", []),
        )


class MessageType(str, Enum):
    CONNECTION_STATE = "connection_state"
    AGENT_STATE = "agent_state"
    MICROPHONE_STATE = "microphone_state"
    AUDIO_STATE = "audio_state"
    SURFACE_EVENT = "surface_event"
    ACTIVITY = "activity"
    TOOL_EVENT = "tool_event"
    PERMISSION_REQUEST = "permission_request"
    PERMISSION_RESPONSE = "permission_response"
    USER_INPUT = "user_input"
    SPEECH_EVENT = "speech_event"
    PING = "ping"
    PONG = "pong"
    EMOTION = "emotion"
    OPERATING_MODE_CHANGED = "operating_mode_changed"
    AUDIO_AMPLITUDE = "audio_amplitude"
    STARTUP_INTRO = "startup_intro"
    COMPANION_READY = "companion_ready_for_greeting"


@dataclass
class ActivityItem:
    id: str
    title: str
    description: str
    category: str = "system"  # "tool", "reasoning", "speech", "observation", "system", "permission"
    level: str = "info"       # "info", "warning", "error", "success"
    timestamp: float = field(default_factory=time.time)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ActivityItem":
        return cls(
            id=data.get("id", str(time.time())),
            title=data.get("title", ""),
            description=data.get("description", ""),
            category=data.get("category", "system"),
            level=data.get("level", "info"),
            timestamp=data.get("timestamp", time.time()),
            metadata=data.get("metadata", {}),
        )


@dataclass
class PermissionRequest:
    id: str
    action: str
    description: str
    arguments: Dict[str, Any] = field(default_factory=dict)
    risk_level: str = "consequential"  # "consequential", "critical"
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @property
    def title(self) -> str:
        return self.action

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "PermissionRequest":
        return cls(
            id=data.get("id", ""),
            action=data.get("action", ""),
            description=data.get("description", ""),
            arguments=data.get("arguments", {}),
            risk_level=data.get("risk_level", "consequential"),
            created_at=data.get("created_at", time.time()),
        )


@dataclass
class PermissionResponse:
    id: str
    decision: str  # "ALLOW" or "DENY"
    reason: Optional[str] = None
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "PermissionResponse":
        return cls(
            id=data.get("id", ""),
            decision=data.get("decision", "DENY").upper(),
            reason=data.get("reason"),
            timestamp=data.get("timestamp", time.time()),
        )


def create_agent_state_event(state: AgentState, message: str = "", detail: str = "", emotion: Optional[str] = None) -> Dict[str, Any]:
    if emotion is None:
        state_val = state.value if hasattr(state, "value") else str(state)
        state_map = {
            "IDLE": "CALM",
            "LISTENING": "ATTENTIVE",
            "THINKING": "THINKING",
            "WORKING": "ATTENTIVE",
            "OBSERVING": "CURIOUS",
            "SPEAKING": "ATTENTIVE",
            "WAITING_FOR_PERMISSION": "CURIOUS",
            "WAITING_FOR_USER": "CURIOUS",
            "SUCCESS": "SATISFIED",
            "WARNING": "CONCERNED",
            "ERROR": "CONCERNED",
            "DISCONNECTED": "SLEEPY",
        }
        emotion = state_map.get(state_val, "CALM")

    return {
        "type": MessageType.AGENT_STATE.value,
        "state": state.value if hasattr(state, "value") else str(state),
        "message": message,
        "detail": detail,
        "emotion": emotion,
        "timestamp": time.time(),
    }


def create_activity_event(item: ActivityItem) -> Dict[str, Any]:
    return {
        "type": MessageType.ACTIVITY.value,
        "activity": item.to_dict(),
        "timestamp": item.timestamp,
    }


def create_permission_request_event(req: PermissionRequest) -> Dict[str, Any]:
    return {
        "type": MessageType.PERMISSION_REQUEST.value,
        "request": req.to_dict(),
        "timestamp": req.created_at,
    }


def create_surface_event(
    action: SurfaceAction,
    surface: SurfaceModel,
    message: str = "",
) -> Dict[str, Any]:
    return {
        "type": MessageType.SURFACE_EVENT.value,
        "action": action.value if isinstance(action, SurfaceAction) else action,
        "surface": surface.to_dict(),
        "message": message,
        "timestamp": time.time(),
    }
