"""DPAPI-encrypted per-account token storage separate from SQLite and memory."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Optional

from spidy.security.dpapi import dpapi_protect, dpapi_unprotect

from .models import TokenBundle

_SAFE_RE = re.compile(r"[^a-zA-Z0-9._-]+")


class DPAPITokenStore:
    def __init__(self, tokens_dir: Path) -> None:
        self.tokens_dir = Path(tokens_dir)

    def _path(self, account_id: str) -> Path:
        safe = _SAFE_RE.sub("_", account_id.strip())
        if not safe:
            raise ValueError("Invalid account_id.")
        return self.tokens_dir / f"{safe}.dpapi"

    def save(self, account_id: str, bundle: TokenBundle) -> None:
        self.tokens_dir.mkdir(parents=True, exist_ok=True)
        raw = json.dumps(bundle.to_dict(), ensure_ascii=False).encode("utf-8")
        enc = dpapi_protect(raw, entropy=b"SPIDY_GOOGLE_OAUTH_V1")
        target = self._path(account_id)
        tmp = target.with_suffix(".dpapi.tmp")
        tmp.write_bytes(enc)
        os.replace(tmp, target)

    def load(self, account_id: str) -> Optional[TokenBundle]:
        target = self._path(account_id)
        if not target.exists():
            return None
        raw = dpapi_unprotect(target.read_bytes(), entropy=b"SPIDY_GOOGLE_OAUTH_V1")
        return TokenBundle.from_dict(json.loads(raw.decode("utf-8")))

    def delete(self, account_id: str) -> bool:
        target = self._path(account_id)
        if target.exists():
            target.unlink()
            return True
        return False

    def exists(self, account_id: str) -> bool:
        return self._path(account_id).exists()
