"""Thread-safe SQLite WAL database connection & idempotent schema initialization."""

from __future__ import annotations

import contextlib
import sqlite3
import threading
from collections.abc import Iterator
from pathlib import Path

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS memories (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'user_facts',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    confidence REAL NOT NULL DEFAULT 1.0
);

CREATE TABLE IF NOT EXISTS memory_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL DEFAULT 'discussion',
    key TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL,
    event_date TEXT NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    source_session TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active',
    supersedes_id INTEGER
);

CREATE INDEX IF NOT EXISTS idx_mem_events_date ON memory_events(event_date DESC, id DESC);

CREATE TABLE IF NOT EXISTS task_checkpoints (
    task_id TEXT PRIMARY KEY,
    objective TEXT NOT NULL,
    status TEXT NOT NULL,
    progress REAL NOT NULL DEFAULT 0.0,
    steps_json TEXT NOT NULL DEFAULT '[]',
    error TEXT DEFAULT '',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

-- Non-secret Google account metadata ONLY. OAuth tokens live in DPAPI storage.
CREATE TABLE IF NOT EXISTS google_accounts (
    account_id TEXT PRIMARY KEY,
    email TEXT NOT NULL,
    display_name TEXT NOT NULL DEFAULT '',
    label TEXT NOT NULL DEFAULT '',
    is_default INTEGER NOT NULL DEFAULT 0,
    granted_scopes_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'connected',
    last_error TEXT NOT NULL DEFAULT '',
    connected_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS google_service_bindings (
    service_id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL,
    updated_at REAL NOT NULL,
    FOREIGN KEY(account_id) REFERENCES google_accounts(account_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS conversation_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL DEFAULT 'default',
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    provider TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_conv_messages_session ON conversation_messages(session_id, id);
"""


class Database:
    """Thread-safe SQLite database wrapper using WAL mode."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = str(db_path)
        self._lock = threading.RLock()

    def _connect(self) -> sqlite3.Connection:
        if self.db_path != ":memory:":
            parent = Path(self.db_path).resolve().parent
            parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path, timeout=10.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    @contextlib.contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            conn = self._connect()
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def initialize(self) -> None:
        with self.transaction() as conn:
            if self.db_path != ":memory:":
                try:
                    conn.execute("PRAGMA journal_mode=WAL;")
                except sqlite3.Error:
                    pass
            conn.executescript(SCHEMA_SQL)
