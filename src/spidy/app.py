"""SPIDY Desktop Companion application bootstrap (Phase 1 foundation)."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, Optional

from spidy import __version__
from spidy.core.config import SpidyConfig, load_config
from spidy.core.events import EventBus
from spidy.core.logging import configure_logging
from spidy.core.state import AppState
from spidy.persistence.database import Database


def build_foundation_status(config: SpidyConfig) -> Dict[str, Any]:
    """Return non-secret startup diagnostics for the Phase 1 foundation."""
    return {
        "product": "SPIDY",
        "version": __version__,
        "phase": "phase-1-foundation",
        "platform": sys.platform,
        "data_dir": str(config.data_dir),
        "db_path": str(config.db_path),
        "ipc_endpoint": f"http://{config.ipc_host}:{config.ipc_port}",
        "llm_provider": config.llm_provider,
    }


def bootstrap(project_root: Optional[Path] = None) -> tuple[SpidyConfig, EventBus, Database, AppState]:
    """Initialize core config, logging, event bus, SQLite WAL database, and state."""
    cfg = load_config(project_root=project_root)
    configure_logging(log_dir=cfg.logs_dir)
    bus = EventBus()
    db = Database(cfg.db_path)
    db.initialize()
    state = AppState()
    return cfg, bus, db, state


def main() -> int:
    cfg, _bus, _db, _state = bootstrap()
    print(json.dumps(build_foundation_status(cfg), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
