"""Speech text normalization and sentence chunking for natural TTS playback."""

from __future__ import annotations

import re

_CODE_FENCE_RE = re.compile(r"```.*?```", re.DOTALL)
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_URL_RE = re.compile(r"https?://\S+")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


def normalize_for_speech(text: str) -> str:
    """Strip markdown, code blocks, and raw URLs so TTS speaks natural prose."""
    cleaned = _CODE_FENCE_RE.sub(" (code omitted) ", text or "")
    cleaned = _MD_LINK_RE.sub(r"\1", cleaned)
    cleaned = _URL_RE.sub(" link ", cleaned)
    cleaned = cleaned.replace("**", "").replace("`", "").replace("#", "")
    return " ".join(cleaned.split()).strip()


def split_sentences(text: str, max_chars: int = 360) -> list[str]:
    """Split normalized text into bounded speakable chunks for low-latency TTS."""
    norm = normalize_for_speech(text)
    if not norm:
        return []
    raw_parts = [p.strip() for p in _SENTENCE_SPLIT_RE.split(norm) if p.strip()]
    chunks: list[str] = []
    current = ""
    for part in raw_parts:
        if not current:
            current = part
        elif len(current) + 1 + len(part) <= max_chars:
            current = f"{current} {part}"
        else:
            chunks.append(current)
            current = part
    if current:
        chunks.append(current)
    return chunks
