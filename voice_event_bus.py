"""
SPIDY 4.0 — Authoritative Voice & System Event Bus
==================================================
Central decoupled pub/sub event pipeline eliminating competing state machines.
Guarantees single authoritative state broadcast across:
- Hardware audio capture (VAD, speech start, final utterance)
- Audio playback timeline (playback start, amplitude progress, playback end, barge-in)
- Autonomous task orchestration (task start, step, observation, verification, completion)
- Permission decisions and safety challenges
- Dynamic Island & desktop companion visual states
"""

import asyncio
from dataclasses import asdict, dataclass, field
from enum import Enum
import threading
import time
from typing import Any, Callable, Dict, List, Optional


class VoiceEventType(str, Enum):
    # User Speech Lifecycle
    USER_SPEECH_START = "USER_SPEECH_START"
    USER_SPEECH_CONTINUING = "USER_SPEECH_CONTINUING"
    USER_SPEECH_END = "USER_SPEECH_END"
    USER_UTTERANCE_FINAL = "USER_UTTERANCE_FINAL"
    USER_UTTERANCE_REJECTED = "USER_UTTERANCE_REJECTED"

    # Audio Playback Timeline (Authoritative Clock)
    AUDIO_PLAYBACK_REQUESTED = "AUDIO_PLAYBACK_REQUESTED"
    AUDIO_PLAYBACK_STARTED = "AUDIO_PLAYBACK_STARTED"
    AUDIO_PLAYBACK_PROGRESS = "AUDIO_PLAYBACK_PROGRESS"
    AUDIO_PLAYBACK_ENDED = "AUDIO_PLAYBACK_ENDED"
    AUDIO_PLAYBACK_INTERRUPTED = "AUDIO_PLAYBACK_INTERRUPTED"
    BARGE_IN = "BARGE_IN"

    # Agent Cognitive Lifecycle
    AGENT_THINKING = "AGENT_THINKING"
    AGENT_PLANNING = "AGENT_PLANNING"
    AGENT_SPEAKING = "AGENT_SPEAKING"
    AGENT_LISTENING = "AGENT_LISTENING"
    AGENT_IDLE = "AGENT_IDLE"

    # Autonomous Task Lifecycle
    TASK_START = "TASK_START"
    TASK_STEP_START = "TASK_STEP_START"
    TASK_STEP_COMPLETE = "TASK_STEP_COMPLETE"
    TASK_STEP_FAILED = "TASK_STEP_FAILED"
    TASK_OBSERVATION = "TASK_OBSERVATION"
    TASK_RECOVERY = "TASK_RECOVERY"
    TASK_SUCCESS = "TASK_SUCCESS"
    TASK_FAILURE = "TASK_FAILURE"
    TASK_CANCELLED = "TASK_CANCELLED"
    TASK_COMPLETE = "TASK_COMPLETE"

    # Permissions
    PERMISSION_REQUIRED = "PERMISSION_REQUIRED"
    PERMISSION_RESOLVED = "PERMISSION_RESOLVED"


class EventContractViolationError(TypeError):
    """Raised when an event or subscriber violates the authoritative VoiceEventBus contract."""

    def __init__(
        self,
        event: Any,
        source: str,
        subscriber: Any,
        expected_type: str,
        reason: str = "",
    ):
        self.event = event
        self.source = source
        self.subscriber = subscriber
        self.expected_type = expected_type
        self.reason = reason
        lines = [
            "",
            "============================================================",
            "VOICE EVENT BUS — CONTRACT VIOLATION ERROR",
            "============================================================",
            f"  EVENT:         {event}",
            f"  SOURCE:        {source}",
            f"  SUBSCRIBER:    {subscriber}",
            f"  EXPECTED TYPE: {expected_type}",
        ]
        if reason:
            lines.append(f"  REASON:        {reason}")
        lines.append("============================================================")
        super().__init__("\n".join(lines))


@dataclass
class VoiceEvent:
    event_type: VoiceEventType
    timestamp: float = field(default_factory=time.time)
    data: Dict[str, Any] = field(default_factory=dict)
    utterance_id: Optional[str] = None
    task_id: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["event_type"] = self.event_type.value
        return d


class VoiceEventBus:
    """Thread-safe and asyncio-compatible event distributor with contract validation."""

    def __init__(self):
        self._subscribers: Dict[VoiceEventType, List[Callable[[VoiceEvent], Any]]] = {
            t: [] for t in VoiceEventType
        }
        self._wildcard_subscribers: List[Callable[[VoiceEvent], Any]] = []
        self._lock = threading.Lock()
        self._async_loop: Optional[asyncio.AbstractEventLoop] = None
        self._history: List[VoiceEvent] = []
        self._max_history = 200

    def set_event_loop(self, loop: asyncio.AbstractEventLoop):
        self._async_loop = loop

    def subscribe(self, event_type: VoiceEventType, handler: Callable[[VoiceEvent], Any], source: str = "caller"):
        if not isinstance(event_type, VoiceEventType):
            raise EventContractViolationError(
                event=event_type,
                source=source,
                subscriber=getattr(handler, "__name__", str(handler)),
                expected_type="VoiceEventType",
                reason=f"event_type must be a member of VoiceEventType enum, got {type(event_type).__name__}: {event_type!r}",
            )
        if not callable(handler):
            raise EventContractViolationError(
                event=event_type,
                source=source,
                subscriber=handler,
                expected_type="Callable[[VoiceEvent], Any]",
                reason=f"handler must be callable, got {type(handler).__name__}",
            )
        with self._lock:
            if handler not in self._subscribers[event_type]:
                self._subscribers[event_type].append(handler)

    def subscribe_all(self, handler: Callable[[VoiceEvent], Any], source: str = "caller"):
        if not callable(handler):
            raise EventContractViolationError(
                event="WILDCARD",
                source=source,
                subscriber=handler,
                expected_type="Callable[[VoiceEvent], Any]",
                reason=f"wildcard handler must be callable, got {type(handler).__name__}",
            )
        with self._lock:
            if handler not in self._wildcard_subscribers:
                self._wildcard_subscribers.append(handler)

    def unsubscribe(self, event_type: VoiceEventType, handler: Callable[[VoiceEvent], Any]):
        with self._lock:
            if handler in self._subscribers[event_type]:
                self._subscribers[event_type].remove(handler)

    def validate_event_graph(self) -> Dict[str, Any]:
        """Validates all registered subscribers against VoiceEventType contract.

        Raises EventContractViolationError if any subscription is malformed.
        """
        with self._lock:
            report = {
                "total_event_types": len(VoiceEventType),
                "subscribed_event_types": 0,
                "total_handlers": 0,
                "wildcard_handlers": len(self._wildcard_subscribers),
                "event_types": [e.value for e in VoiceEventType],
                "validated": True,
            }
            for et in VoiceEventType:
                handlers = self._subscribers.get(et, [])
                if handlers:
                    report["subscribed_event_types"] += 1
                    report["total_handlers"] += len(handlers)
                for h in handlers:
                    if not callable(h):
                        raise EventContractViolationError(
                            event=et,
                            source="validate_event_graph",
                            subscriber=h,
                            expected_type="Callable[[VoiceEvent], Any]",
                            reason=f"Registered handler for {et} is not callable: {type(h).__name__}",
                        )
            for wh in self._wildcard_subscribers:
                if not callable(wh):
                    raise EventContractViolationError(
                        event="WILDCARD",
                        source="validate_event_graph",
                        subscriber=wh,
                        expected_type="Callable[[VoiceEvent], Any]",
                        reason=f"Registered wildcard handler is not callable: {type(wh).__name__}",
                    )
            return report

    def emit(
        self,
        event_type: VoiceEventType,
        data: Optional[Dict[str, Any]] = None,
        utterance_id: Optional[str] = None,
        task_id: Optional[str] = None,
        source: str = "emitter",
    ) -> VoiceEvent:
        if not isinstance(event_type, VoiceEventType):
            raise EventContractViolationError(
                event=event_type,
                source=source,
                subscriber="N/A (emit)",
                expected_type="VoiceEventType",
                reason=f"emitted event_type must be a member of VoiceEventType enum, got {type(event_type).__name__}: {event_type!r}",
            )
        event = VoiceEvent(
            event_type=event_type,
            timestamp=time.time(),
            data=data or {},
            utterance_id=utterance_id,
            task_id=task_id,
        )

        with self._lock:
            self._history.append(event)
            if len(self._history) > self._max_history:
                self._history.pop(0)

            handlers = list(self._subscribers.get(event_type, []))
            wildcard = list(self._wildcard_subscribers)

        for h in handlers + wildcard:
            try:
                if asyncio.iscoroutinefunction(h):
                    if self._async_loop and self._async_loop.is_running():
                        asyncio.run_coroutine_threadsafe(h(event), self._async_loop)
                    else:
                        asyncio.create_task(h(event))
                else:
                    h(event)
            except Exception as exc:
                print(f"  [voice_event_bus] Error in event handler {getattr(h, '__name__', str(h))}: {exc}", flush=True)

        return event

    def get_recent_events(self, limit: int = 50) -> List[VoiceEvent]:
        with self._lock:
            return list(self._history[-limit:])

    def clear(self):
        with self._lock:
            self._history.clear()


# Global singleton instance
voice_event_bus = VoiceEventBus()
