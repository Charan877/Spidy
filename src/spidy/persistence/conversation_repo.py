"""Repository for persistent conversation history (secret-redacted)."""

from __future__ import annotations

import time
from typing import Any

from spidy.security.redaction import redact_secrets

from .database import Database


class ConversationRepository:
    """Stores recent conversation turns so context survives restarts."""

    def __init__(self, db: Database) -> None:
        self.db = db

    def append(
        self,
        role: str,
        content: str,
        session_id: str = "default",
        provider: str = "",
        model: str = "",
    ) -> int:
        safe_content = redact_secrets(content or "")
        with self.db.transaction() as conn:
            cur = conn.execute(
                """
                INSERT INTO conversation_messages
                    (session_id, role, content, provider, model, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (session_id, role, safe_content, provider, model, time.time()),
            )
            return int(cur.lastrowid)

    def list_recent(self, session_id: str = "default", limit: int = 20) -> list[dict[str, Any]]:
        with self.db.transaction() as conn:
            rows = conn.execute(
                """
                SELECT id, session_id, role, content, provider, model, created_at
                FROM conversation_messages
                WHERE session_id = ?
                ORDER BY id DESC LIMIT ?
                """,
                (session_id, int(limit)),
            ).fetchall()
        return [dict(r) for r in reversed(rows)]

    def clear(self, session_id: str = "default") -> int:
        with self.db.transaction() as conn:
            cur = conn.execute(
                "DELETE FROM conversation_messages WHERE session_id = ?",
                (session_id,),
            )
            return cur.rowcount
