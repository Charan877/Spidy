"""Secret detection and redaction for logs, errors, and conversational memory."""

from __future__ import annotations

import re

_SECRET_PATTERNS = [
    re.compile(r"\bsk-[a-zA-Z0-9_-]{16,}\b"),
    re.compile(r"\bgsk_[a-zA-Z0-9_-]{16,}\b"),
    re.compile(r"\bAIza[a-zA-Z0-9_-]{20,}\b"),
    re.compile(r"\bGOCSPX-[a-zA-Z0-9_-]{12,}\b"),
    re.compile(r"\bya29\.[a-zA-Z0-9._-]{16,}\b"),
    re.compile(r"\b1//[a-zA-Z0-9._-]{16,}\b"),
    re.compile(r"(?i)\bBearer\s+[a-zA-Z0-9._~+/-]{16,}=*"),
]


def contains_secret(text: str) -> bool:
    """Return True if text appears to contain an API key, OAuth secret, or bearer token."""
    if not text:
        return False
    return any(p.search(text) for p in _SECRET_PATTERNS)


def redact_secrets(text: str) -> str:
    """Replace detected secret tokens with [REDACTED]."""
    if not text:
        return text
    out = text
    for pattern in _SECRET_PATTERNS:
        out = pattern.sub("[REDACTED]", out)
    return out
