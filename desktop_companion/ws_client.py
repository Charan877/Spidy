"""
SPIDY Voice — Desktop Companion WebSocket Client

Manages resilient, bi-directional communication with the SPIDY_VOICE backend.
Features:
- Native Qt event-loop integration via QWebSocket
- Automatic reconnection with exponential backoff
- Structured protocol message serialization and parsing
- Clean state synchronization with signal emission
"""

import json
import time
from typing import Any, Dict, Optional

from PySide6.QtCore import QObject, QTimer, QUrl, Signal
from PySide6.QtWebSockets import QWebSocket

from desktop_companion.protocol import (
    ActivityItem,
    AgentState,
    MessageType,
    MicrophoneState,
    PermissionRequest,
    PermissionResponse,
    SurfaceAction,
    SurfaceModel,
)


class CompanionWebSocketClient(QObject):
    """Asynchronous WebSocket client communicating with the SPIDY_VOICE server."""

    # Signals for UI and controller layers
    connected = Signal()
    disconnected = Signal()
    connection_status_changed = Signal(bool, str)  # (is_connected, description)
    agent_state_changed = Signal(object, str, str)  # (AgentState, message, detail)
    microphone_state_changed = Signal(object, str)  # (MicrophoneState, message)
    surface_event_received = Signal(object, object)  # (SurfaceAction, SurfaceModel)
    activity_added = Signal(object)  # (ActivityItem)
    permission_requested = Signal(object)  # (PermissionRequest)
    response_received = Signal(dict)
    speech_started = Signal(str, bool)  # (text, has_audio)
    speech_ended = Signal()
    speech_lifecycle = Signal(str, dict)  # (kind: started|progress|ended|interrupted|failed, metadata)
    startup_intro_requested = Signal()
    emotion_received = Signal(str, float)  # (emotion_name, hold_seconds)
    operating_mode_changed = Signal(str)  # (mode_id)
    audio_amplitude_received = Signal(float)  # (amplitude / energy)
    task_progress_received = Signal(dict)
    app_quit_requested = Signal()

    def __init__(self, host: str = "127.0.0.1", port: int = 8340, parent: Optional[QObject] = None):
        super().__init__(parent)
        self.host = host
        self.port = port
        self.is_connected = False
        self.url = f"ws://{host}:{port}/ws"

        # Reconnect parameters
        self._reconnect_timer = QTimer(self)
        self._reconnect_timer.setSingleShot(True)
        self._reconnect_timer.timeout.connect(self._do_connect)
        self._current_backoff_ms = 1000
        self._max_backoff_ms = 8000
        self._auto_reconnect = True

        # Ping heartbeat timer
        self._ping_timer = QTimer(self)
        self._ping_timer.setInterval(15000)
        self._ping_timer.timeout.connect(self._send_ping)

        # QWebSocket instance
        self._ws = QWebSocket()
        self._ws.connected.connect(self._on_connected)
        self._ws.disconnected.connect(self._on_disconnected)
        self._ws.textMessageReceived.connect(self._on_text_message)
        self._ws.errorOccurred.connect(self._on_error)

    def set_endpoint(self, host: str, port: int):
        """Update backend endpoint and reconnect if needed."""
        self.host = host
        self.port = port
        self.url = f"ws://{host}:{port}/ws"
        if self.is_connected:
            self.disconnect_from_server()
        self.connect_to_server()

    def connect_to_server(self):
        """Initiate connection to SPIDY backend."""
        self._auto_reconnect = True
        self._current_backoff_ms = 1000
        self._do_connect()

    def disconnect_from_server(self):
        """Gracefully disconnect from backend."""
        self._auto_reconnect = False
        self._reconnect_timer.stop()
        self._ping_timer.stop()
        if self._ws.isValid():
            self._ws.close()
        self.is_connected = False
        self.connection_status_changed.emit(False, "Disconnected by user")

    def _do_connect(self):
        if self.is_connected:
            return
        self.connection_status_changed.emit(False, f"Connecting to {self.url}...")
        self._ws.open(QUrl(self.url))

    def _on_connected(self):
        self.is_connected = True
        self._current_backoff_ms = 1000
        self._reconnect_timer.stop()
        self._ping_timer.start()

        # Announce client identity and capabilities to backend
        hello_msg = {
            "type": "client_hello",
            "client": "desktop_companion",
            "version": "1.0.0",
            "capabilities": ["permission_gating", "rich_activities", "state_sync"],
        }
        self._ws.sendTextMessage(json.dumps(hello_msg))

        self.connected.emit()
        self.connection_status_changed.emit(True, f"Connected to SPIDY Voice ({self.host}:{self.port})")
        self.agent_state_changed.emit(AgentState.IDLE, "SPIDY is ready", "")

    def _on_disconnected(self):
        was_connected = self.is_connected
        self.is_connected = False
        self._ping_timer.stop()

        self.disconnected.emit()
        self.connection_status_changed.emit(False, "Disconnected from server")
        self.agent_state_changed.emit(AgentState.DISCONNECTED, "SPIDY Voice offline", "Attempting reconnection...")

        if self._auto_reconnect:
            self._schedule_reconnect()

    def _on_error(self, error_code):
        try:
            error_str = self._ws.errorString() if self._ws is not None else "socket destroyed"
        except RuntimeError:
            return
        self.connection_status_changed.emit(False, f"Connection error: {error_str}")
        if self._auto_reconnect and not self.is_connected and not self._reconnect_timer.isActive():
            self._schedule_reconnect()

    def _schedule_reconnect(self):
        if not self._auto_reconnect:
            return
        delay = self._current_backoff_ms
        self._current_backoff_ms = min(self._current_backoff_ms * 2, self._max_backoff_ms)
        self.connection_status_changed.emit(False, f"Reconnecting in {delay // 1000}s...")
        self._reconnect_timer.start(delay)

    def _send_ping(self):
        if self.is_connected and self._ws.isValid():
            try:
                self._ws.sendTextMessage(json.dumps({"type": "ping", "timestamp": time.time()}))
            except Exception:
                pass

    def send_user_message(self, text: str):
        """Send a natural language instruction to SPIDY."""
        if not self.is_connected or not self._ws.isValid():
            # Emit error state locally
            self.agent_state_changed.emit(
                AgentState.ERROR,
                "Cannot send instruction",
                "Desktop companion is disconnected from SPIDY backend."
            )
            return False

        payload = {"type": "user_input", "text": text.strip()}
        self._ws.sendTextMessage(json.dumps(payload))

        # Immediately transition to THINKING state
        self.agent_state_changed.emit(AgentState.THINKING, "SPIDY is thinking...", text.strip())
        return True

    def send_permission_decision(self, req_id: str, decision: str, reason: str = ""):
        """Send user permission response (ALLOW or DENY)."""
        if not self.is_connected or not self._ws.isValid():
            return False

        resp = PermissionResponse(id=req_id, decision=decision.upper(), reason=reason)
        payload = {
            "type": MessageType.PERMISSION_RESPONSE.value,
            **resp.to_dict(),
        }
        self._ws.sendTextMessage(json.dumps(payload))
        return True

    def send_camera_state(self, state_dict: Dict[str, Any]) -> bool:
        """Send local camera perception status to backend server."""
        if not self.is_connected or not self._ws.isValid():
            return False
        payload = {"type": "camera_state", **state_dict}
        try:
            self._ws.sendTextMessage(json.dumps(payload))
            return True
        except Exception:
            return False

    def send_speech_request(self, text: str) -> bool:
        """Request backend server to speak text, ensuring mic suppression and echo gating are active."""
        if not self.is_connected or not self._ws.isValid():
            return False
        payload = {"type": "speak_greeting", "text": text.strip()}
        try:
            self._ws.sendTextMessage(json.dumps(payload))
            return True
        except Exception:
            return False

    def send_companion_ready(self) -> bool:
        """Signal to backend server that companion UI is rendered and ready for greeting."""
        if not self.is_connected or not self._ws.isValid():
            return False
        payload = {"type": "companion_ready_for_greeting"}
        try:
            self._ws.sendTextMessage(json.dumps(payload))
            return True
        except Exception:
            return False

    def send_operating_mode(self, mode_id: str) -> bool:
        """Send operating mode change request to SPIDY backend."""
        if not self.is_connected or not self._ws.isValid():
            return False
        payload = {"type": "set_operating_mode", "mode": mode_id.strip()}
        try:
            self._ws.sendTextMessage(json.dumps(payload))
            return True
        except Exception:
            return False

    def send_json(self, payload: Dict[str, Any]) -> bool:
        """Send a JSON control payload to the SPIDY backend when connected."""
        if not self.is_connected or not self._ws.isValid():
            return False
        try:
            self._ws.sendTextMessage(json.dumps(payload))
            return True
        except Exception:
            return False

    def send_cancel_task(self, task_id: str = "") -> bool:
        """Request targeted cancellation of a specific task_id (or active task if empty)."""
        payload: Dict[str, Any] = {"type": "cancel_task"}
        if task_id:
            payload["task_id"] = str(task_id)
        return self.send_json(payload)

    def _on_text_message(self, text: str):
        """Parse incoming WebSocket text message."""
        try:
            data = json.loads(text)
        except Exception:
            return

        msg_type = data.get("type", "")

        # 0. Startup Intro trigger from backend
        if msg_type == "startup_intro":
            action = data.get("action", "START")
            if action == "START":
                self.startup_intro_requested.emit()

        # 1. State change event
        if msg_type in ("agent_state", "status_change"):
            raw_state = data.get("state", "IDLE")
            state = AgentState.from_str(raw_state)
            message = data.get("message", "")
            detail = data.get("detail", "")
            self.agent_state_changed.emit(state, message, detail)

        # 1b. Microphone / Audio state change event
        elif msg_type in ("microphone_state", "audio_state"):
            raw_mic = data.get("state", "MIC READY")
            mic_state = MicrophoneState.from_str(raw_mic)
            msg = data.get("message", "")
            self.microphone_state_changed.emit(mic_state, msg)

        # 1c. Emotion event
        elif msg_type == "emotion":
            emotion_name = str(data.get("emotion", "CALM"))
            hold_sec = float(data.get("hold_seconds", data.get("duration", 2.2)))
            self.emotion_received.emit(emotion_name, hold_sec)

        # 1d. Operating mode change event
        elif msg_type == "operating_mode_changed":
            mode_id = data.get("mode", "")
            if mode_id:
                self.operating_mode_changed.emit(mode_id)

        # 1e. Audio energy / amplitude
        elif msg_type in ("audio_amplitude", "audio_energy"):
            amp = float(data.get("amplitude", data.get("energy", data.get("amp", 0.0))))
            self.audio_amplitude_received.emit(amp)

        # 1f. Dynamic Surface Event
        elif msg_type == "surface_event":
            raw_action = data.get("action", "OPEN")
            try:
                action = SurfaceAction(raw_action)
            except Exception:
                action = SurfaceAction.OPEN
            surface = SurfaceModel.from_dict(data.get("surface", {}))
            self.surface_event_received.emit(action, surface)

        # 2. Activity event
        elif msg_type == "activity":
            raw_activity = data.get("activity", {})
            if raw_activity:
                item = ActivityItem.from_dict(raw_activity)
                self.activity_added.emit(item)

        # 3. Permission request
        elif msg_type == "permission_request":
            req_data = data.get("request", data)
            req = PermissionRequest.from_dict(req_data)
            self.agent_state_changed.emit(
                AgentState.WAITING_FOR_PERMISSION,
                f"Action Requires Permission: {req.action}",
                req.description or json.dumps(req.arguments)
            )
            self.permission_requested.emit(req)

        # 4. Tool event
        elif msg_type == "tool_event":
            event_kind = data.get("event", "started")
            tool_name = data.get("tool_name", "tool")
            args = data.get("arguments", {})
            verified = data.get("verified", False)
            if event_kind == "started":
                self.agent_state_changed.emit(
                    AgentState.WORKING,
                    f"Executing: {tool_name.replace('_', ' ').title()}...",
                    json.dumps(args)
                )
                self.activity_added.emit(ActivityItem(
                    id=f"tool_{time.time()}",
                    title=f"Started: {tool_name.replace('_', ' ').title()}",
                    description=json.dumps(args),
                    category="tool",
                    level="info",
                ))
            elif event_kind in ("completed", "finished"):
                self.activity_added.emit(ActivityItem(
                    id=f"tool_{time.time()}",
                    title=f"Completed: {tool_name.replace('_', ' ').title()}",
                    description="Verified on desktop" if verified else "Executed",
                    category="tool",
                    level="success" if verified else "info",
                ))

        # 5. Full response / TTS event
        elif msg_type == "response":
            resp_text = data.get("text", "")
            spoken_text = data.get("spoken_text", resp_text)
            has_audio = bool(data.get("audio"))
            action = data.get("action_executed")
            action_success = data.get("action_success", False)
            played_on_host = bool(data.get("played_on_host") or data.get("host_audio_played"))

            if has_audio and not played_on_host:
                self.agent_state_changed.emit(AgentState.SPEAKING, "SPIDY is speaking...", spoken_text)
                self.speech_started.emit(spoken_text, has_audio)
                self.speech_lifecycle.emit("started", {"text": spoken_text, "has_amplitude": False})
            else:
                final_state = AgentState.SUCCESS if action_success or not action else AgentState.IDLE
                self.agent_state_changed.emit(final_state, resp_text[:120], "")
                self.speech_ended.emit()
                self.speech_lifecycle.emit("ended", {"reason": "response_complete"})
                self.audio_amplitude_received.emit(0.0)

            self.activity_added.emit(ActivityItem(
                id=f"resp_{time.time()}",
                title="Response Formulated",
                description=resp_text,
                category="speech",
                level="success" if action_success else "info",
            ))
            self.response_received.emit(data)

        # 6. Speech events
        elif msg_type == "speech_event":
            kind = data.get("event")
            if kind == "start":
                lc_meta = {
                    "text": data.get("text", ""),
                    "has_amplitude": bool(data.get("has_amplitude", True)),
                }
                if data.get("emotion"):
                    lc_meta["emotion"] = str(data["emotion"])
                if data.get("intensity") is not None:
                    lc_meta["intensity"] = float(data["intensity"])
                self.speech_started.emit(data.get("text", ""), data.get("has_audio", False))
                self.speech_lifecycle.emit("started", lc_meta)
            elif kind == "end":
                self.speech_ended.emit()
                self.speech_lifecycle.emit("ended", {"reason": "speech_event_end"})

        # 6b. Forwarded Voice Event Bus events from backend
        elif msg_type == "voice_event":
            evt_kind = data.get("event_type", "")
            evt_data = data.get("data", {}) or {}
            if evt_kind == "AUDIO_PLAYBACK_STARTED":
                self.speech_started.emit(evt_data.get("text", ""), True)
                self.speech_lifecycle.emit("started", dict(evt_data))
            elif evt_kind == "AUDIO_PLAYBACK_PROGRESS":
                amp = float(evt_data.get("amplitude", 0.0))
                self.audio_amplitude_received.emit(amp)
                self.speech_lifecycle.emit("progress", dict(evt_data))
            elif evt_kind in ("AUDIO_PLAYBACK_ENDED", "AUDIO_PLAYBACK_INTERRUPTED", "AUDIO_PLAYBACK_FAILED"):
                self.audio_amplitude_received.emit(0.0)
                self.speech_ended.emit()
                lc_kind = "interrupted" if evt_kind == "AUDIO_PLAYBACK_INTERRUPTED" else ("failed" if evt_kind == "AUDIO_PLAYBACK_FAILED" else "ended")
                self.speech_lifecycle.emit(lc_kind, dict(evt_data))
            elif evt_kind in (
                "TASK_START",
                "TASK_STEP_START",
                "TASK_STEP_COMPLETE",
                "TASK_STEP_FAILED",
                "TASK_COMPLETE",
                "TASK_SUCCESS",
                "TASK_FAILURE",
                "TASK_CANCELLED",
            ):
                task_id = evt_data.get("task_id") or evt_data.get("parent_task_id") or data.get("task_id")
                if task_id:
                    status_map = {
                        "TASK_START": "RUNNING",
                        "TASK_STEP_START": "RUNNING",
                        "TASK_STEP_COMPLETE": "RUNNING",
                        "TASK_STEP_FAILED": "FAILED",
                        "TASK_COMPLETE": "COMPLETED",
                        "TASK_SUCCESS": "SUCCEEDED",
                        "TASK_FAILURE": "FAILED",
                        "TASK_CANCELLED": "CANCELLED",
                    }
                    forwarded = dict(evt_data)
                    forwarded.setdefault("task_id", str(task_id))
                    forwarded.setdefault("task_status", str(evt_data.get("new_status") or status_map[evt_kind]))
                    forwarded.setdefault("event_type", evt_kind)
                    self.task_progress_received.emit(forwarded)

        # 6.5 Live multi-step task progress
        elif msg_type == "task_progress":
            self.task_progress_received.emit(dict(data))

        # 7. Explicit application exit requested from backend
        elif msg_type == "app_quit":
            self.app_quit_requested.emit()
