"""Voice pipeline state contracts and speech normalization for SPIDY Desktop."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum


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


_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_CODE_FENCE_RE = re.compile(r"```.*?```", re.DOTALL)


def normalize_for_speech(text: str) -> str:
    """Strip markdown formatting and code blocks so TTS speaks natural prose."""
    cleaned = _CODE_FENCE_RE.sub(" (code omitted) ", text or "")
    cleaned = _MD_LINK_RE.sub(r"\1", cleaned)
    cleaned = cleaned.replace("**", "").replace("`", "").replace("#", "")
    return " ".join(cleaned.split()).strip()
