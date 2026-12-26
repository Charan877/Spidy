"""SPIDY Voice — Lightweight SQLite Persistent Memory & Task Checkpoint Store.

Provides durable, thread-safe local persistence across restarts using Python's
built-in sqlite3 (WAL mode, zero external dependencies, minimal RAM footprint):
1. Durable memories (user_facts, user_preferences, project_context, frequent_apps)
2. Conversation rolling summaries & recent turns per session
3. CanonicalTask checkpoints for interrupted-workflow recovery & history
"""

from __future__ import annotations

import contextlib
import json
import os
import sqlite3
import threading
import time
from typing import Any, Dict, List, Optional


DEFAULT_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "spidy_memory.db")


class SpidyStateStore:
    """Thread-safe SQLite persistence backend for memories, conversations, and task checkpoints."""

    def __init__(self, db_path: str = DEFAULT_DB_PATH):
        self.db_path = db_path
        self._lock = threading.RLock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        if self.db_path != ":memory:":
            parent = os.path.dirname(os.path.abspath(self.db_path))
            if parent and not os.path.exists(parent):
                os.makedirs(parent, exist_ok=True)
        conn = sqlite3.connect(self.db_path, timeout=10.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    @contextlib.contextmanager
    def _tx(self):
        conn = self._connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._lock:
            with self._tx() as conn:
                if self.db_path != ":memory:":
                    try:
                        conn.execute("PRAGMA journal_mode=WAL;")
                    except sqlite3.Error:
                        pass
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS memories (
                        key TEXT PRIMARY KEY,
                        value_json TEXT NOT NULL,
                        category TEXT NOT NULL DEFAULT 'user_facts',
                        created_at REAL NOT NULL,
                        updated_at REAL NOT NULL,
                        access_count INTEGER NOT NULL DEFAULT 0,
                        confidence REAL NOT NULL DEFAULT 1.0
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS conversation_summaries (
                        session_id TEXT PRIMARY KEY,
                        summary_json TEXT NOT NULL,
                        updated_at REAL NOT NULL
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS conversation_turns (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        session_id TEXT NOT NULL,
                        role TEXT NOT NULL,
                        content TEXT NOT NULL,
                        tool_executed TEXT,
                        tool_success INTEGER NOT NULL DEFAULT 0,
                        metadata_json TEXT,
                        timestamp REAL NOT NULL
                    )
                    """
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_conv_turns_session ON conversation_turns(session_id, id)"
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS task_checkpoints (
                        task_id TEXT PRIMARY KEY,
                        session_id TEXT NOT NULL,
                        original_request TEXT NOT NULL,
                        normalized_goal TEXT NOT NULL,
                        current_objective TEXT NOT NULL,
                        status TEXT NOT NULL,
                        current_step_index INTEGER NOT NULL DEFAULT 0,
                        current_step_id INTEGER,
                        progress REAL NOT NULL DEFAULT 0.0,
                        plan_json TEXT NOT NULL DEFAULT '[]',
                        steps_json TEXT NOT NULL DEFAULT '[]',
                        observations_json TEXT NOT NULL DEFAULT '[]',
                        evidence_json TEXT NOT NULL DEFAULT '[]',
                        error TEXT,
                        error_category TEXT,
                        final_result_summary TEXT DEFAULT '',
                        metadata_json TEXT NOT NULL DEFAULT '{}',
                        created_at REAL NOT NULL,
                        started_at REAL,
                        completed_at REAL,
                        updated_at REAL NOT NULL
                    )
                    """
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_task_status_updated ON task_checkpoints(status, updated_at DESC)"
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS memory_events (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        kind TEXT NOT NULL DEFAULT 'discussion',
                        key TEXT NOT NULL DEFAULT '',
                        content TEXT NOT NULL,
                        event_date TEXT NOT NULL,
                        created_at REAL NOT NULL,
                        updated_at REAL NOT NULL,
                        source_session TEXT NOT NULL DEFAULT '',
                        sensitivity TEXT NOT NULL DEFAULT 'normal',
                        status TEXT NOT NULL DEFAULT 'active',
                        supersedes_id INTEGER
                    )
                    """
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_mem_events_date ON memory_events(event_date DESC, id DESC)"
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_mem_events_kind_status ON memory_events(kind, status)"
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS daily_summaries (
                        day_date TEXT PRIMARY KEY,
                        summary_text TEXT NOT NULL,
                        decisions_json TEXT NOT NULL DEFAULT '[]',
                        completed_json TEXT NOT NULL DEFAULT '[]',
                        unresolved_json TEXT NOT NULL DEFAULT '[]',
                        discussions_json TEXT NOT NULL DEFAULT '[]',
                        updated_at REAL NOT NULL
                    )
                    """
                )
                # Stage 6C: Google Multi-Account Hub metadata ONLY (NO OAuth tokens/secrets here!)
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS google_accounts (
                        account_id TEXT PRIMARY KEY,
                        email TEXT NOT NULL,
                        display_name TEXT NOT NULL DEFAULT '',
                        label TEXT NOT NULL DEFAULT '',
                        is_default INTEGER NOT NULL DEFAULT 0,
                        granted_scopes_json TEXT NOT NULL DEFAULT '[]',
                        status TEXT NOT NULL DEFAULT 'connected',
                        token_expires_at REAL NOT NULL DEFAULT 0.0,
                        last_refreshed_at REAL NOT NULL DEFAULT 0.0,
                        last_error TEXT NOT NULL DEFAULT '',
                        connected_at REAL NOT NULL,
                        updated_at REAL NOT NULL
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS google_service_bindings (
                        service_id TEXT PRIMARY KEY,
                        account_id TEXT NOT NULL,
                        updated_at REAL NOT NULL,
                        FOREIGN KEY(account_id) REFERENCES google_accounts(account_id) ON DELETE CASCADE
                    )
                    """
                )

    # ------------------------------------------------------------------
    # Memories
    # ------------------------------------------------------------------

    def upsert_memory(
        self,
        key: str,
        value: Any,
        category: str = "user_facts",
        created_at: Optional[float] = None,
        updated_at: Optional[float] = None,
        access_count: int = 1,
        confidence: float = 1.0,
    ) -> None:
        now = time.time()
        c_at = created_at if created_at is not None else now
        u_at = updated_at if updated_at is not None else now
        val_json = json.dumps(value, ensure_ascii=False)
        with self._lock:
            with self._tx() as conn:
                conn.execute(
                    """
                    INSERT INTO memories (key, value_json, category, created_at, updated_at, access_count, confidence)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(key) DO UPDATE SET
                        value_json = excluded.value_json,
                        category = excluded.category,
                        updated_at = excluded.updated_at,
                        access_count = excluded.access_count,
                        confidence = excluded.confidence
                    """,
                    (key, val_json, category, float(c_at), float(u_at), int(access_count), float(confidence)),
                )

    def delete_memory(self, key: str, category: Optional[str] = None) -> bool:
        with self._lock:
            with self._tx() as conn:
                if category:
                    cur = conn.execute("DELETE FROM memories WHERE key = ? AND category = ?", (key, category))
                else:
                    cur = conn.execute("DELETE FROM memories WHERE key = ?", (key,))
                return cur.rowcount > 0

    def load_all_memories(self) -> Dict[str, Dict[str, Any]]:
        with self._lock:
            with self._tx() as conn:
                rows = conn.execute(
                    "SELECT key, value_json, category, created_at, updated_at, access_count, confidence FROM memories"
                ).fetchall()
        out: Dict[str, Dict[str, Any]] = {}
        for row in rows:
            try:
                val = json.loads(row["value_json"])
            except Exception:
                val = row["value_json"]
            out[row["key"]] = {
                "key": row["key"],
                "value": val,
                "category": row["category"],
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
                "access_count": row["access_count"],
                "confidence": row["confidence"],
            }
        return out

    def clear_memories(self) -> None:
        with self._lock:
            with self._tx() as conn:
                conn.execute("DELETE FROM memories")

    # ------------------------------------------------------------------
    # Conversation Summaries & Turns
    # ------------------------------------------------------------------

    def save_conversation_summary(self, session_id: str, summary_dict: Dict[str, Any]) -> None:
        with self._lock:
            with self._tx() as conn:
                conn.execute(
                    """
                    INSERT INTO conversation_summaries (session_id, summary_json, updated_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT(session_id) DO UPDATE SET
                        summary_json = excluded.summary_json,
                        updated_at = excluded.updated_at
                    """,
                    (session_id, json.dumps(summary_dict, ensure_ascii=False), time.time()),
                )

    def load_conversation_summary(self, session_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            with self._tx() as conn:
                row = conn.execute(
                    "SELECT summary_json FROM conversation_summaries WHERE session_id = ?",
                    (session_id,),
                ).fetchone()
        if not row:
            return None
        try:
            return json.loads(row["summary_json"])
        except Exception:
            return None

    def append_conversation_turn(
        self,
        session_id: str,
        role: str,
        content: str,
        tool_executed: Optional[str] = None,
        tool_success: bool = False,
        metadata: Optional[Dict[str, Any]] = None,
        timestamp: Optional[float] = None,
        max_persisted_turns: int = 40,
    ) -> None:
        ts = timestamp if timestamp is not None else time.time()
        meta_json = json.dumps(metadata or {}, ensure_ascii=False)
        with self._lock:
            with self._tx() as conn:
                conn.execute(
                    """
                    INSERT INTO conversation_turns
                        (session_id, role, content, tool_executed, tool_success, metadata_json, timestamp)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (session_id, role, content, tool_executed, 1 if tool_success else 0, meta_json, float(ts)),
                )
                if max_persisted_turns > 0:
                    conn.execute(
                        """
                        DELETE FROM conversation_turns
                        WHERE session_id = ? AND id NOT IN (
                            SELECT id FROM conversation_turns
                            WHERE session_id = ?
                            ORDER BY id DESC LIMIT ?
                        )
                        """,
                        (session_id, session_id, int(max_persisted_turns)),
                    )

    def load_recent_turns(self, session_id: str, limit: int = 16) -> List[Dict[str, Any]]:
        with self._lock:
            with self._tx() as conn:
                rows = conn.execute(
                    """
                    SELECT role, content, tool_executed, tool_success, metadata_json, timestamp
                    FROM conversation_turns
                    WHERE session_id = ?
                    ORDER BY id DESC LIMIT ?
                    """,
                    (session_id, int(limit)),
                ).fetchall()
        turns: List[Dict[str, Any]] = []
        for row in reversed(rows):
            try:
                meta = json.loads(row["metadata_json"]) if row["metadata_json"] else {}
            except Exception:
                meta = {}
            turns.append(
                {
                    "role": row["role"],
                    "content": row["content"],
                    "tool_executed": row["tool_executed"],
                    "tool_success": bool(row["tool_success"]),
                    "metadata": meta,
                    "timestamp": row["timestamp"],
                }
            )
        return turns

    def clear_conversation_session(self, session_id: str) -> None:
        with self._lock:
            with self._tx() as conn:
                conn.execute("DELETE FROM conversation_summaries WHERE session_id = ?", (session_id,))
                conn.execute("DELETE FROM conversation_turns WHERE session_id = ?", (session_id,))

    # ------------------------------------------------------------------
    # Task Checkpoints
    # ------------------------------------------------------------------

    def save_task_checkpoint(self, task_data: Dict[str, Any]) -> None:
        now = time.time()
        with self._lock:
            with self._tx() as conn:
                conn.execute(
                    """
                    INSERT INTO task_checkpoints (
                        task_id, session_id, original_request, normalized_goal, current_objective,
                        status, current_step_index, current_step_id, progress,
                        plan_json, steps_json, observations_json, evidence_json,
                        error, error_category, final_result_summary, metadata_json,
                        created_at, started_at, completed_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(task_id) DO UPDATE SET
                        current_objective = excluded.current_objective,
                        status = excluded.status,
                        current_step_index = excluded.current_step_index,
                        current_step_id = excluded.current_step_id,
                        progress = excluded.progress,
                        plan_json = excluded.plan_json,
                        steps_json = excluded.steps_json,
                        observations_json = excluded.observations_json,
                        evidence_json = excluded.evidence_json,
                        error = excluded.error,
                        error_category = excluded.error_category,
                        final_result_summary = excluded.final_result_summary,
                        metadata_json = excluded.metadata_json,
                        started_at = excluded.started_at,
                        completed_at = excluded.completed_at,
                        updated_at = excluded.updated_at
                    """,
                    (
                        task_data["task_id"],
                        task_data.get("session_id", "default"),
                        task_data.get("original_request", ""),
                        task_data.get("normalized_goal", ""),
                        task_data.get("current_objective", ""),
                        task_data.get("status", "CREATED"),
                        int(task_data.get("current_step_index", 0)),
                        task_data.get("current_step_id"),
                        float(task_data.get("progress", 0.0)),
                        json.dumps(task_data.get("plan", []), ensure_ascii=False),
                        json.dumps(task_data.get("steps", []), ensure_ascii=False),
                        json.dumps(task_data.get("observations", []), ensure_ascii=False),
                        json.dumps(task_data.get("evidence", []), ensure_ascii=False),
                        task_data.get("error"),
                        task_data.get("error_category"),
                        task_data.get("final_result_summary", ""),
                        json.dumps(task_data.get("metadata", {}), ensure_ascii=False),
                        float(task_data.get("created_at", now)),
                        task_data.get("started_at"),
                        task_data.get("completed_at"),
                        now,
                    ),
                )

    def _row_to_task_dict(self, row: sqlite3.Row) -> Dict[str, Any]:
        def _loads(s: Optional[str], default: Any) -> Any:
            if not s:
                return default
            try:
                return json.loads(s)
            except Exception:
                return default

        return {
            "task_id": row["task_id"],
            "session_id": row["session_id"],
            "original_request": row["original_request"],
            "normalized_goal": row["normalized_goal"],
            "current_objective": row["current_objective"],
            "status": row["status"],
            "current_step_index": row["current_step_index"],
            "current_step_id": row["current_step_id"],
            "progress": row["progress"],
            "plan": _loads(row["plan_json"], []),
            "steps": _loads(row["steps_json"], []),
            "observations": _loads(row["observations_json"], []),
            "evidence": _loads(row["evidence_json"], []),
            "error": row["error"],
            "error_category": row["error_category"],
            "final_result_summary": row["final_result_summary"],
            "metadata": _loads(row["metadata_json"], {}),
            "created_at": row["created_at"],
            "started_at": row["started_at"],
            "completed_at": row["completed_at"],
            "updated_at": row["updated_at"],
        }

    def load_task_checkpoint(self, task_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            with self._tx() as conn:
                row = conn.execute("SELECT * FROM task_checkpoints WHERE task_id = ?", (task_id,)).fetchone()
        return self._row_to_task_dict(row) if row else None

    def list_task_checkpoints(self, limit: int = 20, active_only: bool = False) -> List[Dict[str, Any]]:
        with self._lock:
            with self._tx() as conn:
                if active_only:
                    rows = conn.execute(
                        """
                        SELECT * FROM task_checkpoints
                        WHERE status NOT IN ('SUCCEEDED', 'FAILED', 'CANCELLED', 'SUCCESS')
                        ORDER BY updated_at DESC LIMIT ?
                        """,
                        (int(limit),),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT * FROM task_checkpoints ORDER BY updated_at DESC LIMIT ?",
                        (int(limit),),
                    ).fetchall()
        return [self._row_to_task_dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Stage 6A: Episodic Memory Events & Daily Summaries
    # ------------------------------------------------------------------

    def add_memory_event(
        self,
        kind: str,
        content: str,
        event_date: str,
        key: str = "",
        source_session: str = "",
        sensitivity: str = "normal",
        status: str = "active",
        supersedes_id: Optional[int] = None,
        created_at: Optional[float] = None,
        updated_at: Optional[float] = None,
    ) -> int:
        now = time.time()
        c_ts = float(created_at if created_at is not None else now)
        u_ts = float(updated_at if updated_at is not None else c_ts)
        with self._lock:
            with self._tx() as conn:
                cur = conn.execute(
                    """
                    INSERT INTO memory_events (
                        kind, key, content, event_date, created_at, updated_at,
                        source_session, sensitivity, status, supersedes_id
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        kind.strip().lower(),
                        key.strip().lower(),
                        content.strip(),
                        event_date,
                        c_ts,
                        u_ts,
                        source_session or "",
                        sensitivity.strip().lower(),
                        status.strip().lower(),
                        supersedes_id,
                    ),
                )
                return int(cur.lastrowid)

    def _row_to_memory_event(self, row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "id": row["id"],
            "kind": row["kind"],
            "key": row["key"],
            "content": row["content"],
            "event_date": row["event_date"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "source_session": row["source_session"],
            "sensitivity": row["sensitivity"],
            "status": row["status"],
            "supersedes_id": row["supersedes_id"],
        }

    def list_memory_events(
        self,
        query: str = "",
        kind: Optional[str] = None,
        key: Optional[str] = None,
        day_date: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        include_superseded: bool = False,
        include_private: bool = False,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        clauses: List[str] = []
        params: List[Any] = []
        if not include_superseded:
            clauses.append("status != 'superseded'")
        if not include_private:
            clauses.append("sensitivity = 'normal'")
        if kind:
            clauses.append("kind = ?")
            params.append(kind.strip().lower())
        if key:
            clauses.append("key = ?")
            params.append(key.strip().lower())
        if day_date:
            clauses.append("event_date = ?")
            params.append(day_date)
        if date_from:
            clauses.append("event_date >= ?")
            params.append(date_from)
        if date_to:
            clauses.append("event_date <= ?")
            params.append(date_to)
        if query and query.strip():
            like_q = f"%{query.strip().lower()}%"
            clauses.append("(LOWER(content) LIKE ? OR LOWER(key) LIKE ? OR LOWER(kind) LIKE ?)")
            params.extend([like_q, like_q, like_q])
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM memory_events {where_sql} ORDER BY event_date DESC, updated_at DESC, id DESC LIMIT ?"
        params.append(int(limit))
        with self._lock:
            with self._tx() as conn:
                rows = conn.execute(sql, tuple(params)).fetchall()
        return [self._row_to_memory_event(r) for r in rows]

    def update_memory_event(
        self,
        event_id: int,
        content: Optional[str] = None,
        kind: Optional[str] = None,
        key: Optional[str] = None,
        status: Optional[str] = None,
        sensitivity: Optional[str] = None,
    ) -> bool:
        updates: List[str] = []
        params: List[Any] = []
        if content is not None:
            updates.append("content = ?")
            params.append(content.strip())
        if kind is not None:
            updates.append("kind = ?")
            params.append(kind.strip().lower())
        if key is not None:
            updates.append("key = ?")
            params.append(key.strip().lower())
        if status is not None:
            updates.append("status = ?")
            params.append(status.strip().lower())
        if sensitivity is not None:
            updates.append("sensitivity = ?")
            params.append(sensitivity.strip().lower())
        if not updates:
            return False
        updates.append("updated_at = ?")
        params.append(time.time())
        params.append(int(event_id))
        with self._lock:
            with self._tx() as conn:
                cur = conn.execute(
                    f"UPDATE memory_events SET {', '.join(updates)} WHERE id = ?",
                    tuple(params),
                )
                return cur.rowcount > 0

    def delete_memory_event(self, event_id: int) -> bool:
        with self._lock:
            with self._tx() as conn:
                cur = conn.execute("DELETE FROM memory_events WHERE id = ?", (int(event_id),))
                return cur.rowcount > 0

    def upsert_daily_summary(
        self,
        day_date: str,
        summary_text: str,
        decisions: Optional[List[str]] = None,
        completed: Optional[List[str]] = None,
        unresolved: Optional[List[str]] = None,
        discussions: Optional[List[str]] = None,
        updated_at: Optional[float] = None,
    ) -> None:
        ts = float(updated_at if updated_at is not None else time.time())
        with self._lock:
            with self._tx() as conn:
                conn.execute(
                    """
                    INSERT INTO daily_summaries (
                        day_date, summary_text, decisions_json, completed_json,
                        unresolved_json, discussions_json, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(day_date) DO UPDATE SET
                        summary_text = excluded.summary_text,
                        decisions_json = excluded.decisions_json,
                        completed_json = excluded.completed_json,
                        unresolved_json = excluded.unresolved_json,
                        discussions_json = excluded.discussions_json,
                        updated_at = excluded.updated_at
                    """,
                    (
                        day_date,
                        summary_text.strip(),
                        json.dumps(decisions or []),
                        json.dumps(completed or []),
                        json.dumps(unresolved or []),
                        json.dumps(discussions or []),
                        ts,
                    ),
                )

    def _row_to_daily_summary(self, row: sqlite3.Row) -> Dict[str, Any]:
        def _loads_list(raw: Optional[str]) -> List[str]:
            if not raw:
                return []
            try:
                val = json.loads(raw)
                return val if isinstance(val, list) else []
            except Exception:
                return []

        return {
            "day_date": row["day_date"],
            "summary_text": row["summary_text"],
            "decisions": _loads_list(row["decisions_json"]),
            "completed": _loads_list(row["completed_json"]),
            "unresolved": _loads_list(row["unresolved_json"]),
            "discussions": _loads_list(row["discussions_json"]),
            "updated_at": row["updated_at"],
        }

    def load_daily_summary(self, day_date: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            with self._tx() as conn:
                row = conn.execute("SELECT * FROM daily_summaries WHERE day_date = ?", (day_date,)).fetchone()
        return self._row_to_daily_summary(row) if row else None

    def list_daily_summaries(self, limit: int = 14) -> List[Dict[str, Any]]:
        with self._lock:
            with self._tx() as conn:
                rows = conn.execute(
                    "SELECT * FROM daily_summaries ORDER BY day_date DESC LIMIT ?",
                    (int(limit),),
                ).fetchall()
        return [self._row_to_daily_summary(r) for r in rows]

    def load_turns_for_date(self, day_date: str, limit: int = 100) -> List[Dict[str, Any]]:
        with self._lock:
            with self._tx() as conn:
                rows = conn.execute(
                    """
                    SELECT session_id, role, content, tool_executed, tool_success, metadata_json, timestamp
                    FROM conversation_turns
                    WHERE date(timestamp, 'unixepoch', 'localtime') = ?
                    ORDER BY timestamp ASC, id ASC
                    LIMIT ?
                    """,
                    (day_date, int(limit)),
                ).fetchall()
        return [
            {
                "session_id": r["session_id"],
                "role": r["role"],
                "content": r["content"],
                "tool_executed": r["tool_executed"],
                "tool_success": bool(r["tool_success"]),
                "metadata": json.loads(r["metadata_json"]) if r["metadata_json"] else {},
                "timestamp": r["timestamp"],
            }
            for r in rows
        ]

    def list_tasks_for_date(self, day_date: str, limit: int = 30) -> List[Dict[str, Any]]:
        with self._lock:
            with self._tx() as conn:
                rows = conn.execute(
                    """
                    SELECT * FROM task_checkpoints
                    WHERE date(updated_at, 'unixepoch', 'localtime') = ?
                    ORDER BY updated_at DESC LIMIT ?
                    """,
                    (day_date, int(limit)),
                ).fetchall()
        return [self._row_to_task_dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Stage 6C: Google Multi-Account Hub Metadata (NO secrets/tokens)
    # ------------------------------------------------------------------

    def upsert_google_account(
        self,
        account_id: str,
        email: str,
        display_name: str = "",
        label: str = "",
        is_default: bool = False,
        granted_scopes: Optional[List[str]] = None,
        status: str = "connected",
        token_expires_at: float = 0.0,
        last_refreshed_at: float = 0.0,
        last_error: str = "",
    ) -> None:
        now = time.time()
        scopes_json = json.dumps(list(granted_scopes or []), ensure_ascii=False)
        with self._lock:
            with self._tx() as conn:
                existing = conn.execute(
                    "SELECT connected_at FROM google_accounts WHERE account_id = ?",
                    (account_id,),
                ).fetchone()
                connected_at = float(existing["connected_at"]) if existing else now
                conn.execute(
                    """
                    INSERT INTO google_accounts (
                        account_id, email, display_name, label, is_default,
                        granted_scopes_json, status, token_expires_at,
                        last_refreshed_at, last_error, connected_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(account_id) DO UPDATE SET
                        email = excluded.email,
                        display_name = excluded.display_name,
                        label = excluded.label,
                        is_default = excluded.is_default,
                        granted_scopes_json = excluded.granted_scopes_json,
                        status = excluded.status,
                        token_expires_at = excluded.token_expires_at,
                        last_refreshed_at = excluded.last_refreshed_at,
                        last_error = excluded.last_error,
                        updated_at = excluded.updated_at
                    """,
                    (
                        account_id,
                        email,
                        display_name,
                        label,
                        1 if is_default else 0,
                        scopes_json,
                        status,
                        float(token_expires_at or 0.0),
                        float(last_refreshed_at or 0.0),
                        last_error,
                        connected_at,
                        now,
                    ),
                )

    def get_google_account(self, account_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            with self._tx() as conn:
                row = conn.execute(
                    "SELECT * FROM google_accounts WHERE account_id = ?",
                    (account_id,),
                ).fetchone()
        return self._row_to_google_account_dict(row) if row else None

    def list_google_accounts(self) -> List[Dict[str, Any]]:
        with self._lock:
            with self._tx() as conn:
                rows = conn.execute(
                    "SELECT * FROM google_accounts ORDER BY is_default DESC, connected_at ASC"
                ).fetchall()
        return [self._row_to_google_account_dict(r) for r in rows]

    def set_default_google_account(self, account_id: str) -> bool:
        now = time.time()
        with self._lock:
            with self._tx() as conn:
                exists = conn.execute(
                    "SELECT 1 FROM google_accounts WHERE account_id = ?",
                    (account_id,),
                ).fetchone()
                if not exists:
                    return False
                conn.execute("UPDATE google_accounts SET is_default = 0, updated_at = ?", (now,))
                conn.execute(
                    "UPDATE google_accounts SET is_default = 1, updated_at = ? WHERE account_id = ?",
                    (now, account_id),
                )
        return True

    def delete_google_account(self, account_id: str) -> bool:
        with self._lock:
            with self._tx() as conn:
                conn.execute("DELETE FROM google_service_bindings WHERE account_id = ?", (account_id,))
                cur = conn.execute("DELETE FROM google_accounts WHERE account_id = ?", (account_id,))
                return cur.rowcount > 0

    def set_google_service_binding(self, service_id: str, account_id: str) -> None:
        with self._lock:
            with self._tx() as conn:
                conn.execute(
                    """
                    INSERT INTO google_service_bindings (service_id, account_id, updated_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT(service_id) DO UPDATE SET
                        account_id = excluded.account_id,
                        updated_at = excluded.updated_at
                    """,
                    (service_id, account_id, time.time()),
                )

    def delete_google_service_binding(self, service_id: str) -> bool:
        with self._lock:
            with self._tx() as conn:
                cur = conn.execute("DELETE FROM google_service_bindings WHERE service_id = ?", (service_id,))
                return cur.rowcount > 0

    def list_google_service_bindings(self) -> List[Dict[str, Any]]:
        with self._lock:
            with self._tx() as conn:
                rows = conn.execute(
                    "SELECT service_id, account_id, updated_at FROM google_service_bindings ORDER BY service_id ASC"
                ).fetchall()
        return [
            {
                "service_id": r["service_id"],
                "account_id": r["account_id"],
                "updated_at": float(r["updated_at"]),
            }
            for r in rows
        ]

    @staticmethod
    def _row_to_google_account_dict(row: sqlite3.Row) -> Dict[str, Any]:
        try:
            scopes = json.loads(row["granted_scopes_json"]) if row["granted_scopes_json"] else []
        except Exception:
            scopes = []
        return {
            "account_id": row["account_id"],
            "email": row["email"],
            "display_name": row["display_name"],
            "label": row["label"],
            "is_default": bool(row["is_default"]),
            "granted_scopes": scopes,
            "status": row["status"],
            "token_expires_at": float(row["token_expires_at"]),
            "last_refreshed_at": float(row["last_refreshed_at"]),
            "last_error": row["last_error"],
            "connected_at": float(row["connected_at"]),
            "updated_at": float(row["updated_at"]),
        }
