"""OS-protected token storage for SPIDY's Google Multi-Account Hub.

Stores OAuth access/refresh tokens OUTSIDE SQLite and conversational memory,
encrypted with Windows DPAPI (CryptProtectData / CryptUnprotectData) bound to
the current Windows user account. Never silently falls back to plaintext.
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import sys
from ctypes import wintypes
from pathlib import Path
from typing import Optional

from .models import TokenBundle


class TokenEncryptionError(RuntimeError):
    """Raised when OS-backed token encryption/decryption fails."""


_SAFE_ID_RE = re.compile(r"[^a-zA-Z0-9._-]+")
DEFAULT_TOKEN_DIR = Path(__file__).resolve().parent.parent / "data" / "google_tokens"


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def _dpapi_protect(plaintext: bytes, entropy: bytes = b"SPIDY_GOOGLE_HUB_V1") -> bytes:
    if sys.platform != "win32":
        raise TokenEncryptionError("Windows DPAPI is only available on Windows.")
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32

    in_buf = ctypes.create_string_buffer(plaintext, len(plaintext))
    in_blob = _DATA_BLOB(len(plaintext), ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_char)))

    ent_buf = ctypes.create_string_buffer(entropy, len(entropy))
    ent_blob = _DATA_BLOB(len(entropy), ctypes.cast(ent_buf, ctypes.POINTER(ctypes.c_char)))

    out_blob = _DATA_BLOB()
    # CRYPTPROTECT_UI_FORBIDDEN = 0x1
    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "SPIDY Google OAuth Token",
        ctypes.byref(ent_blob),
        None,
        None,
        0x1,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise TokenEncryptionError("DPAPI CryptProtectData failed.")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _dpapi_unprotect(ciphertext: bytes, entropy: bytes = b"SPIDY_GOOGLE_HUB_V1") -> bytes:
    if sys.platform != "win32":
        raise TokenEncryptionError("Windows DPAPI is only available on Windows.")
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32

    in_buf = ctypes.create_string_buffer(ciphertext, len(ciphertext))
    in_blob = _DATA_BLOB(len(ciphertext), ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_char)))

    ent_buf = ctypes.create_string_buffer(entropy, len(entropy))
    ent_blob = _DATA_BLOB(len(entropy), ctypes.cast(ent_buf, ctypes.POINTER(ctypes.c_char)))

    out_blob = _DATA_BLOB()
    desc = wintypes.LPWSTR()
    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        ctypes.byref(desc),
        ctypes.byref(ent_blob),
        None,
        None,
        0x1,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise TokenEncryptionError("DPAPI CryptUnprotectData failed (wrong user or corrupted token file).")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        if desc:
            kernel32.LocalFree(desc)
        kernel32.LocalFree(out_blob.pbData)


class EncryptedTokenStore:
    """Stores per-account OAuth tokens encrypted with Windows DPAPI on disk."""

    def __init__(self, token_dir: Optional[Path] = None):
        self.token_dir = Path(token_dir) if token_dir else DEFAULT_TOKEN_DIR

    def _path_for(self, account_id: str) -> Path:
        safe = _SAFE_ID_RE.sub("_", str(account_id).strip())
        if not safe:
            raise ValueError("Invalid account_id for token storage.")
        return self.token_dir / f"{safe}.dpapi"

    def save_tokens(self, account_id: str, bundle: TokenBundle) -> None:
        self.token_dir.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(bundle.to_secret_dict(), ensure_ascii=False).encode("utf-8")
        encrypted = _dpapi_protect(payload)
        target = self._path_for(account_id)
        tmp = target.with_suffix(".dpapi.tmp")
        tmp.write_bytes(encrypted)
        os.replace(tmp, target)

    def load_tokens(self, account_id: str) -> Optional[TokenBundle]:
        target = self._path_for(account_id)
        if not target.exists():
            return None
        encrypted = target.read_bytes()
        plaintext = _dpapi_unprotect(encrypted)
        data = json.loads(plaintext.decode("utf-8"))
        return TokenBundle.from_secret_dict(data)

    def delete_tokens(self, account_id: str) -> bool:
        target = self._path_for(account_id)
        if target.exists():
            target.unlink()
            return True
        return False

    def has_tokens(self, account_id: str) -> bool:
        return self._path_for(account_id).exists()
