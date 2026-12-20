"""Phase 1 Foundation unit tests for SPIDY Desktop."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from spidy.app import bootstrap, build_foundation_status
from spidy.core.config import load_config
from spidy.core.events import EventBus
from spidy.core.state import AppState, CompanionMood
from spidy.persistence import AccountRepository, Database, MemoryRepository, TaskRepository
from spidy.security import (
    contains_secret,
    dpapi_protect,
    dpapi_unprotect,
    is_placeholder,
    read_env_file,
    redact_secrets,
)


def test_config_reads_env_and_json_safely(tmp_path: Path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "config.json").write_text(
        json.dumps(
            {"llm_provider": "openrouter", "ipc_port": 9123, "startup_greeting_enabled": True}
        ),
        encoding="utf-8",
    )
    (tmp_path / ".env").write_text(
        "# comment\nSPIDY_STARTUP_GREETING_ENABLED=false\nGROQ_API_KEY=gsk_test_ignored\n",
        encoding="utf-8",
    )
    cfg = load_config(project_root=tmp_path)
    assert cfg.llm_provider == "openrouter"
    assert cfg.ipc_port == 9123
    assert cfg.startup_greeting_enabled is True
    assert read_env_file(tmp_path / ".env")["GROQ_API_KEY"] == "gsk_test_ignored"


def test_secret_redaction_and_placeholders():
    sample = "Error with sk-1234567890abcdefghij and Bearer abcdefghijklmnopqrstuvwx"
    assert contains_secret(sample) is True
    cleaned = redact_secrets(sample)
    assert "sk-123456" not in cleaned
    assert "abcdefghijklmnop" not in cleaned
    assert "[REDACTED]" in cleaned

    assert is_placeholder("YOUR_CLIENT_ID") is True
    assert is_placeholder("") is True
    assert is_placeholder("real-value-12345") is False


@pytest.mark.skipif(sys.platform != "win32", reason="Windows DPAPI test")
def test_windows_dpapi_roundtrip():
    secret = b'{"refresh_token": "1//0g-test-secret-value-12345"}'
    encrypted = dpapi_protect(secret)
    assert encrypted != secret
    assert b"refresh_token" not in encrypted
    assert dpapi_unprotect(encrypted) == secret


def test_event_bus_and_app_state():
    bus = EventBus()
    received = []

    def bad_sub(_event):
        raise RuntimeError("boom")

    bus.subscribe("mood", bad_sub)
    unsub = bus.subscribe("mood", lambda ev: received.append(ev.payload["mood"]))
    bus.publish("mood", {"mood": "thinking"})
    unsub()
    bus.publish("mood", {"mood": "idle"})
    assert received == ["thinking"]

    state = AppState()
    snap = state.update(mood=CompanionMood.WORKING, active_task_count=2)
    assert snap.mood == CompanionMood.WORKING
    assert snap.active_task_count == 2
    assert snap.to_dict()["mood"] == "working"


def test_persistence_repositories_and_cascade(tmp_path: Path):
    db_path = tmp_path / "spidy.db"
    db = Database(db_path)
    db.initialize()

    mem = MemoryRepository(db)
    mem.upsert_fact("editor", "VS Code", category="user_preferences")
    assert mem.get_fact("editor")["value"] == "VS Code"
    ev_id = mem.add_event("Planned native rebuild", event_date="2026-12-20", kind="decision")
    assert ev_id > 0
    assert len(mem.list_events()) == 1
    assert mem.delete_fact("editor") is True
    assert mem.get_fact("editor") is None

    tasks = TaskRepository(db)
    tasks.save_checkpoint(
        "t1", "Inspect calendar", "running", progress=0.5, steps=[{"id": 1, "done": True}]
    )
    cp = tasks.get_checkpoint("t1")
    assert cp is not None and cp["progress"] == 0.5 and cp["steps"][0]["done"] is True

    accts = AccountRepository(db)
    accts.upsert_account(
        "u1", "work@example.com", label="work", is_default=True, granted_scopes=["openid"]
    )
    accts.set_binding("gmail", "u1")
    assert accts.list_bindings() == {"gmail": "u1"}
    assert accts.delete_account("u1") is True
    # Foreign key cascade removes orphan binding automatically
    assert accts.list_bindings() == {}


def test_bootstrap_returns_clean_status(tmp_path: Path):
    cfg, _bus, _db, _state, _mem, _hub, tools, _conv, _exec = bootstrap(project_root=tmp_path)
    status = build_foundation_status(cfg)
    assert status["product"] == "SPIDY"
    assert status["phase"] == "native-desktop-rebuild"
    assert cfg.db_path.exists()
    assert "get_current_datetime" in tools.names()
    assert "list_google_accounts" in tools.names()
