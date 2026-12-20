"""SPIDY Desktop Companion application bootstrap and native PySide6 launcher."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from spidy import __version__
from spidy.core.config import SpidyConfig, load_config
from spidy.core.events import EventBus
from spidy.core.logging import configure_logging
from spidy.core.state import AppState
from spidy.integrations.google import (
    DPAPITokenStore,
    GoogleAccountHub,
    GoogleOAuthClient,
    register_google_tools,
)
from spidy.intelligence import ConversationEngine, build_default_router
from spidy.memory import MemoryService
from spidy.orchestration import TaskExecutor
from spidy.persistence import (
    AccountRepository,
    ConversationRepository,
    Database,
    TaskRepository,
)
from spidy.tools import ToolRegistry, register_core_tools


def build_foundation_status(config: SpidyConfig) -> dict[str, Any]:
    """Return non-secret startup diagnostics."""
    return {
        "product": "SPIDY",
        "version": __version__,
        "phase": "native-desktop-rebuild",
        "platform": sys.platform,
        "data_dir": str(config.data_dir),
        "db_path": str(config.db_path),
        "ipc_endpoint": f"http://{config.ipc_host}:{config.ipc_port}",
        "llm_provider": config.llm_provider,
    }


def bootstrap(project_root: Path | None = None):
    """Initialize config, logging, persistence, memory, Google Hub, tools, and orchestration."""
    cfg = load_config(project_root=project_root)
    configure_logging(log_dir=cfg.logs_dir)
    bus = EventBus()
    db = Database(cfg.db_path)
    db.initialize()
    state = AppState()

    memory = MemoryService(db)
    tools = ToolRegistry()
    register_core_tools(tools, memory)

    google_hub = GoogleAccountHub(
        accounts=AccountRepository(db),
        tokens=DPAPITokenStore(cfg.tokens_dir),
        oauth=GoogleOAuthClient(
            client_json_path=cfg.credentials_dir / "google_oauth_client.json",
            env_file_path=cfg.project_root / ".env",
        ),
    )
    register_google_tools(tools, google_hub)

    history_repo = ConversationRepository(db)
    router = build_default_router(cfg)
    conversation = ConversationEngine(
        router,
        memory,
        tools,
        event_bus=bus,
        state=state,
        history_repo=history_repo,
    )
    executor = TaskExecutor(tools, TaskRepository(db), event_bus=bus, state=state)
    return cfg, bus, db, state, memory, google_hub, tools, conversation, executor


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="SPIDY native Windows desktop AI companion")
    parser.add_argument(
        "--status",
        action="store_true",
        help="Print non-secret diagnostics and exit",
    )
    args = parser.parse_args(argv)

    cfg, bus, _db, _state, _mem, google_hub, _tools, conv, _exec = bootstrap()
    if args.status:
        out = build_foundation_status(cfg)
        out["google"] = google_hub.status()["oauth_client"]
        print(json.dumps(out, indent=2))
        return 0

    from PySide6.QtWidgets import QApplication

    from spidy.ui import ConversationWorker, DynamicIslandWindow, UIBridge, WorkspaceWindow

    app = QApplication(sys.argv)
    bridge = UIBridge(bus)
    worker = ConversationWorker(conv)
    island = DynamicIslandWindow()
    workspace = WorkspaceWindow(worker=worker)
    workspace.set_google_summary(google_hub.status())
    workspace.load_messages(conv.load_history())

    bridge.mood_changed.connect(lambda m, r: (island.set_mood(m), workspace.set_mood(m, r)))
    bridge.task_progress.connect(workspace.push_task_progress)
    island.clicked.connect(
        lambda: (workspace.show(), workspace.raise_(), workspace.activateWindow())
    )

    island.show()
    try:
        return app.exec()
    finally:
        worker.shutdown()
        bridge.close()


if __name__ == "__main__":
    raise SystemExit(main())
