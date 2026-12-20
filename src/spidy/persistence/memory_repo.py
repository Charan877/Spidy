"""Repository for persistent factual memories and episodic events."""

from __future__ import annotations

import json
import time
from typing import Any, Dict, List, Optional

from .database import Database


class MemoryRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def upsert_fact(
        self,
        key: str,
        value: Any,
        category: str = "user_facts",
        confidence: float = 1.0,
    ) -> None:
        now = time.time()
        val_json = json.dumps(value, ensure_ascii=False)
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO memories (key, value_json, category, created_at, updated_at, confidence)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value_json = excluded.value_json,
                    category = excluded.category,
                    updated_at = excluded.updated_at,
                    confidence = excluded.confidence
                """,
                (key, val_json, category, now, now, float(confidence)),
            )

    def get_fact(self, key: str) -> Optional[Dict[str, Any]]:
        with self.db.transaction() as conn:
            row = conn.execute("SELECT * FROM memories WHERE key = ?", (key,)).fetchone()
        if not row:
            return None
        return {
            "key": row["key"],
            "value": json.loads(row["value_json"]),
            "category": row["category"],
            "confidence": float(row["confidence"]),
            "created_at": float(row["created_at"]),
            "updated_at": float(row["updated_at"]),
        }

    def delete_fact(self, key: str) -> bool:
        with self.db.transaction() as conn:
            cur = conn.execute("DELETE FROM memories WHERE key = ?", (key,))
            return cur.rowcount > 0

    def add_event(
        self,
        content: str,
        event_date: str,
        kind: str = "discussion",
        key: str = "",
        source_session: str = "",
    ) -> int:
        now = time.time()
        with self.db.transaction() as conn:
            cur = conn.execute(
                """
                INSERT INTO memory_events
                    (kind, key, content, event_date, created_at, updated_at, source_session, status)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'active')
                """,
                (kind, key, content, event_date, now, now, source_session),
            )
            return int(cur.lastrowid)

    def list_events(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self.db.transaction() as conn:
            rows = conn.execute(
                "SELECT * FROM memory_events WHERE status = 'active' ORDER BY event_date DESC, id DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
        return [dict(r) for r in rows]
