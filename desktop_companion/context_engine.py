"""
SPIDY Dynamic Island — Central Context & State Engine
======================================================
Manages contextual awareness and state prioritization across:
1. SPIDY AI Companion Voice Interactions (Listening, Thinking, Speaking, Tools)
2. Windows System Events (Master Volume, Battery / Power, Clipboard Snippets)
3. Desktop Media Playback (Spotify, Chrome, VLC, Edge)
4. File & Text Snippet Shelf
5. Quiet Ambient Desktop Presence

Guarantees clean state transitions, priority enforcement, and automatic
restoration after temporary events without flickering or stale UI overwrite.
"""

from enum import Enum
import time
from typing import Any, Dict, Optional

from PySide6.QtCore import QObject, QTimer, Signal

from desktop_companion.protocol import AgentState


class IslandContextMode(str, Enum):
    AMBIENT = "AMBIENT"     # Compact resting stadium capsule (SPIDY avatar + clock/battery)
    VOICE   = "VOICE"       # Active conversation (waveform, transcript, reasoning badge)
    MEDIA   = "MEDIA"       # Media player (album art, track info, scrubber, transport)
    ALERT   = "ALERT"       # Transient system alert (volume slider, power change, clipboard)
    SHELF   = "SHELF"       # File parking & text snippet shelf


class DynamicIslandContextEngine(QObject):
    """
    Central intelligence engine deciding what the Dynamic Island displays.
    """

    mode_changed = Signal(str)                        # (IslandContextMode value)
    alert_posted = Signal(str, str, str, float)       # (title, subtitle, icon, value_0_to_1)
    battery_telemetry_updated = Signal(int, bool)     # (battery_percent, is_ac_plugged)
    battery_alert_posted = Signal(str, str, str, float) # (title, subtitle, icon, value)
    transcript_updated = Signal(str, bool)           # (text, is_final)
    reasoning_updated = Signal(str)                  # (reasoning_step)
    media_updated = Signal(str, str, str, bool)      # (title, artist, app_name, is_playing)

    def __init__(self, parent: Optional[QObject] = None):
        super().__init__(parent)
        self._current_mode = IslandContextMode.AMBIENT
        self._previous_mode = IslandContextMode.AMBIENT

        # Voice session state
        self._agent_state = AgentState.IDLE
        self._current_transcript = ""
        self._current_reasoning = ""

        # Media state
        self._is_media_active = False
        self._media_title = "Desktop Audio"
        self._media_artist = "Ready"
        self._media_app = "System"
        self._media_playing = False

        # Alert timer (auto-restores to previous mode after timeout)
        self._alert_timer = QTimer(self)
        self._alert_timer.setSingleShot(True)
        self._alert_timer.timeout.connect(self._on_alert_timeout)

        # Voice post-speech settle timer (stays in voice mode briefly after speech ends)
        self._voice_settle_timer = QTimer(self)
        self._voice_settle_timer.setSingleShot(True)
        self._voice_settle_timer.timeout.connect(self._on_voice_settle_timeout)

        # Pin / lock mode
        self._is_pinned = False

        # Battery / Power Telemetry State (Passive)
        self._battery_pct: int = -1
        self._battery_plugged: bool = False

    @property
    def current_mode(self) -> IslandContextMode:
        return self._current_mode

    def set_pinned(self, pinned: bool):
        self._is_pinned = pinned

    def transition_to_mode(self, mode: IslandContextMode, force: bool = False):
        if self._current_mode == mode and not force:
            return

        # Voice mode takes precedence over everything except forced overrides
        if self._current_mode == IslandContextMode.VOICE and not force:
            if self._agent_state in (AgentState.LISTENING, AgentState.THINKING, AgentState.SPEAKING, AgentState.WORKING):
                # Voice interaction is actively underway; don't interrupt with ambient or media
                if mode in (IslandContextMode.AMBIENT, IslandContextMode.MEDIA):
                    return

        if self._current_mode != IslandContextMode.ALERT:
            self._previous_mode = self._current_mode

        self._current_mode = mode
        self.mode_changed.emit(mode.value)

    # ── Voice & Companion Handlers ──

    def handle_agent_state(self, state: AgentState, text: str = ""):
        self._agent_state = state
        if state in (AgentState.LISTENING, AgentState.THINKING, AgentState.SPEAKING, AgentState.WORKING, AgentState.WAITING_FOR_PERMISSION):
            self._alert_timer.stop()
            self._voice_settle_timer.stop()
            self.transition_to_mode(IslandContextMode.VOICE)
        elif state in (AgentState.IDLE, AgentState.SUCCESS, AgentState.ERROR, AgentState.CANCELLED):
            if self._current_mode == IslandContextMode.VOICE:
                # Settle for 1.8 seconds so the user can read the final response/outcome, then restore
                self._voice_settle_timer.start(1800)

    def handle_transcript(self, text: str, is_final: bool = False):
        self._current_transcript = text
        self.transcript_updated.emit(text, is_final)
        if text.strip() and self._current_mode != IslandContextMode.VOICE:
            self.transition_to_mode(IslandContextMode.VOICE)

    def handle_reasoning(self, step: str):
        self._current_reasoning = step
        self.reasoning_updated.emit(step)

    def _on_voice_settle_timeout(self):
        if self._agent_state not in (AgentState.LISTENING, AgentState.THINKING, AgentState.SPEAKING, AgentState.WORKING):
            if self._is_media_active and self._media_playing:
                self.transition_to_mode(IslandContextMode.MEDIA)
            else:
                self.transition_to_mode(IslandContextMode.AMBIENT)

    # ── Battery & Power Telemetry Handlers ──

    def handle_battery_telemetry(self, pct: int, is_charging: bool):
        """
        Passive battery telemetry ingestion.
        Guaranteed non-interruptive: updates state and emits telemetry without
        triggering alerts, changing modes, altering geometry, or restarting animations.
        """
        self._battery_pct = pct
        self._battery_plugged = is_charging
        self.battery_telemetry_updated.emit(pct, is_charging)

    def post_battery_alert(self, title: str, subtitle: str, icon: str, value: float = -1.0, timeout_ms: int = 3000):
        """
        Explicit post for legitimate battery alerts (e.g. low battery / critical discharge warnings).
        """
        self.battery_alert_posted.emit(title, subtitle, icon, value)
        self.post_alert(title, subtitle, icon, value, timeout_ms)

    # ── System Alert Handlers ──

    def post_alert(self, title: str, subtitle: str, icon: str, value: float = -1.0, timeout_ms: int = 2400):
        # Don't interrupt active voice conversations with minor system alerts
        if self._current_mode == IslandContextMode.VOICE and self._agent_state in (
            AgentState.LISTENING, AgentState.THINKING, AgentState.SPEAKING
        ):
            return

        self.alert_posted.emit(title, subtitle, icon, value)
        self.transition_to_mode(IslandContextMode.ALERT)
        self._alert_timer.start(timeout_ms)

    def _on_alert_timeout(self):
        if self._current_mode == IslandContextMode.ALERT:
            if self._is_pinned:
                self.transition_to_mode(self._previous_mode or IslandContextMode.AMBIENT)
            elif self._is_media_active and self._media_playing:
                self.transition_to_mode(IslandContextMode.MEDIA)
            else:
                self.transition_to_mode(IslandContextMode.AMBIENT)

    # ── Media Handlers ──

    def handle_media_activity(self, is_playing: bool, app_name: str):
        self._is_media_active = is_playing
        self._media_playing = is_playing
        if is_playing and self._current_mode == IslandContextMode.AMBIENT:
            # Auto-surface media card when media starts playing on Windows
            self.transition_to_mode(IslandContextMode.MEDIA)
        elif not is_playing and self._current_mode == IslandContextMode.MEDIA:
            # Return to ambient when media stops
            self.transition_to_mode(IslandContextMode.AMBIENT)

    def update_media_track(self, title: str, artist: str, app_name: str = "System", is_playing: bool = True):
        self._media_title = title or "Desktop Audio"
        self._media_artist = artist or "Active Playback"
        self._media_app = app_name or "System"
        self._media_playing = is_playing
        self.media_updated.emit(self._media_title, self._media_artist, self._media_app, is_playing)

    # ── Manual Toggles ──

    def toggle_expanded_view(self):
        if self._current_mode == IslandContextMode.AMBIENT:
            # Expand to either active media or companion voice
            if self._is_media_active:
                self.transition_to_mode(IslandContextMode.MEDIA)
            else:
                self.transition_to_mode(IslandContextMode.VOICE)
        else:
            self.transition_to_mode(IslandContextMode.AMBIENT)
