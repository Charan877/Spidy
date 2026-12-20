"""SPIDY hybrid voice subsystem — Phase 6.2 local voice engine."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from .capture import AudioCaptureController
from .normalizer import normalize_for_speech, split_sentences
from .playback import AudioPlaybackController
from .vad import EnergyVAD, VADDecision, VADEventKind, compute_pcm16_rms, wrap_pcm16_as_wav


class VoiceState(StrEnum):
    IDLE = "idle"
    LISTENING = "listening"
    PROCESSING = "processing"
    SPEAKING = "speaking"
    MUTED = "muted"


@dataclass(frozen=True)
class VoiceSettings:
    tts_provider: str = "kokoro"
    voice_name: str = "af_heart"
    barge_in_enabled: bool = True
    startup_greeting_enabled: bool = False
    quiet_hours: str = ""
    local_only: bool = False


__all__ = [
    "AudioCaptureController",
    "AudioPlaybackController",
    "EnergyVAD",
    "VADDecision",
    "VADEventKind",
    "VoiceSettings",
    "VoiceState",
    "compute_pcm16_rms",
    "normalize_for_speech",
    "split_sentences",
    "wrap_pcm16_as_wav",
]
