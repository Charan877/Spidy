"""Safe .env parsing without mutating os.environ or logging values."""

from __future__ import annotations

from pathlib import Path
from typing import Dict


def read_env_file(env_path: Path) -> Dict[str, str]:
    """Parse KEY=VALUE entries from a .env file safely."""
    out: Dict[str, str] = {}
    if not env_path.exists() or not env_path.is_file():
        return out
    try:
        for line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            key, val = stripped.split("=", 1)
            k = key.strip()
            v = val.strip().strip('"').strip("'")
            if k and v:
                out[k] = v
    except OSError:
        return {}
    return out


def is_placeholder(value: str) -> bool:
    """Return True if a configured credential value looks like an unfilled placeholder."""
    low = value.strip().lower()
    return (
        not low
        or low.startswith("your_")
        or low.startswith("replace_")
        or low in ("changeme", "placeholder", "none", "null")
    )
