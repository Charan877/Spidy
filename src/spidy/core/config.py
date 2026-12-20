"""Application configuration loader with safe defaults and zero secret exposure."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from spidy.security.env_loader import read_env_file


@dataclass(frozen=True)
class SpidyConfig:
    """Immutable runtime configuration for SPIDY Desktop."""

    project_root: Path
    data_dir: Path
    db_path: Path
    tokens_dir: Path
    logs_dir: Path
    credentials_dir: Path
    llm_provider: str = "groq"
    ipc_host: str = "127.0.0.1"
    ipc_port: int = 8340
    startup_greeting_enabled: bool = False
    startup_greeting: str = ""
    quiet_hours: str = ""
    tts_provider: str = "kokoro"
    user_name: str = ""
    city: str = ""


def _parse_bool(value: object, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def load_config(project_root: Optional[Path] = None) -> SpidyConfig:
    """Load configuration from config/config.json, .env, and process environment."""
    root = Path(project_root).resolve() if project_root else Path(__file__).resolve().parents[3]
    env_vars = read_env_file(root / ".env")

    def _get_env(name: str, default: str = "") -> str:
        return (os.environ.get(name) or env_vars.get(name) or default).strip()

    cfg_data = {}
    for candidate in (root / "config" / "config.json", root / "config.json"):
        if candidate.exists() and candidate.is_file():
            try:
                loaded = json.loads(candidate.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    cfg_data = loaded
                break
            except Exception:
                pass

    custom_data_dir = _get_env("SPIDY_DATA_DIR")
    data_dir = Path(custom_data_dir).resolve() if custom_data_dir else (root / "data")
    db_path = data_dir / "spidy.db"
    tokens_dir = data_dir / "tokens"
    logs_dir = data_dir / "logs"
    credentials_dir = root / "credentials"

    llm_provider = (
        str(cfg_data.get("llm_provider") or "").strip().lower()
        or _get_env("LLM_PROVIDER", "groq").lower()
    )
    greeting_enabled = _parse_bool(
        cfg_data.get("startup_greeting_enabled"),
        default=_parse_bool(_get_env("SPIDY_STARTUP_GREETING_ENABLED"), default=False),
    )

    return SpidyConfig(
        project_root=root,
        data_dir=data_dir,
        db_path=db_path,
        tokens_dir=tokens_dir,
        logs_dir=logs_dir,
        credentials_dir=credentials_dir,
        llm_provider=llm_provider,
        ipc_host=str(cfg_data.get("ipc_host") or "127.0.0.1").strip(),
        ipc_port=int(cfg_data.get("ipc_port") or _get_env("PORT", "8340") or 8340),
        startup_greeting_enabled=greeting_enabled,
        startup_greeting=str(cfg_data.get("startup_greeting") or "").strip(),
        quiet_hours=str(cfg_data.get("quiet_hours") or _get_env("SPIDY_QUIET_HOURS")).strip(),
        tts_provider=str(cfg_data.get("tts_provider") or "kokoro").strip().lower(),
        user_name=str(cfg_data.get("user_name") or "").strip(),
        city=str(cfg_data.get("city") or "").strip(),
    )
