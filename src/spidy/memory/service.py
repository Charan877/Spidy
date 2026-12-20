"""Persistent memory service with secret refusal and temporal context retrieval."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from spidy.persistence.database import Database
from spidy.persistence.memory_repo import MemoryRepository
from spidy.security.redaction import contains_secret, redact_secrets


class MemoryRejectedError(ValueError):
    """Raised when an attempt is made to persist sensitive credentials in memory."""


def resolve_temporal_dates(query: str, today: date | None = None) -> list[str]:
    """Extract ISO date strings referenced by natural relative time phrases."""
    ref = today or date.today()
    low = (query or "").lower()
    if "today" in low:
        return [ref.isoformat()]
    if "yesterday" in low:
        return [(ref - timedelta(days=1)).isoformat()]
    if "last week" in low or "past week" in low:
        return [(ref - timedelta(days=d)).isoformat() for d in range(1, 8)]
    if "this week" in low:
        return [(ref - timedelta(days=d)).isoformat() for d in range(0, ref.weekday() + 1)]
    return []


class MemoryService:
    """High-level memory manager enforcing secret separation and temporal recall."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self.repo = MemoryRepository(db)

    def remember_fact(
        self,
        key: str,
        value: Any,
        category: str = "user_facts",
        confidence: float = 1.0,
    ) -> None:
        """Persist a non-secret fact; refuses values containing detected credentials."""
        clean_key = key.strip().lower().replace(" ", "_")
        if not clean_key:
            raise ValueError("Memory key cannot be empty.")
        raw_text = f"{clean_key} {value}"
        if contains_secret(raw_text):
            raise MemoryRejectedError("Refusing to store detected secret or token in memory.")

        previous = self.repo.get_fact(clean_key)
        self.repo.upsert_fact(clean_key, value, category=category, confidence=confidence)
        # Mark superseded fact event when value changes
        if previous and previous.get("value") != value:
            self.record_event(
                content=f"Updated {clean_key} to {value}",
                kind="decision",
                key=clean_key,
            )

    def get_fact(self, key: str) -> dict[str, Any] | None:
        return self.repo.get_fact(key.strip().lower().replace(" ", "_"))

    def delete_fact(self, key: str) -> bool:
        return self.repo.delete_fact(key.strip().lower().replace(" ", "_"))

    def list_facts(self, limit: int = 50) -> list[dict[str, Any]]:
        with self.db.transaction() as conn:
            rows = conn.execute(
                "SELECT key, value_json, category, confidence, updated_at FROM memories "
                "ORDER BY updated_at DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
        import json

        out = []
        for r in rows:
            out.append(
                {
                    "key": r["key"],
                    "value": json.loads(r["value_json"]),
                    "category": r["category"],
                    "confidence": float(r["confidence"]),
                    "updated_at": float(r["updated_at"]),
                }
            )
        return out

    def record_event(
        self,
        content: str,
        kind: str = "discussion",
        key: str = "",
        source_session: str = "",
        event_date: str | None = None,
    ) -> int | None:
        """Record an episodic event, redacting secrets and superseding older entries."""
        text = (content or "").strip()
        if not text:
            return None
        safe_text = redact_secrets(text)
        if contains_secret(text):
            raise MemoryRejectedError(
                "Refusing to store detected secret or token in episodic memory."
            )
        day = event_date or date.today().isoformat()
        clean_key = key.strip().lower().replace(" ", "_")

        with self.db.transaction() as conn:
            # Supersede active events with the same non-empty key
            supersedes_id = None
            if clean_key:
                prev = conn.execute(
                    "SELECT id FROM memory_events WHERE key = ? AND status = 'active' "
                    "ORDER BY id DESC LIMIT 1",
                    (clean_key,),
                ).fetchone()
                if prev:
                    supersedes_id = int(prev["id"])
                    conn.execute(
                        "UPDATE memory_events SET status = 'superseded' "
                        "WHERE key = ? AND status = 'active'",
                        (clean_key,),
                    )
            import time

            now = time.time()
            cur = conn.execute(
                """
                INSERT INTO memory_events
                    (kind, key, content, event_date, created_at,
                     updated_at, source_session, status, supersedes_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'active', ?)
                """,
                (kind, clean_key, safe_text, day, now, now, source_session, supersedes_id),
            )
            return int(cur.lastrowid)

    def recall_events(
        self,
        query: str = "",
        limit: int = 12,
        today: date | None = None,
    ) -> list[dict[str, Any]]:
        """Retrieve active episodic events filtered by relative date or keyword match."""
        target_dates = resolve_temporal_dates(query, today=today)
        with self.db.transaction() as conn:
            if target_dates:
                placeholders = ",".join("?" for _ in target_dates)
                rows = conn.execute(
                    "SELECT * FROM memory_events "
                    f"WHERE status = 'active' AND event_date IN ({placeholders}) "
                    "ORDER BY event_date DESC, id DESC LIMIT ?",
                    (*target_dates, int(limit)),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM memory_events WHERE status = 'active' "
                    "ORDER BY event_date DESC, id DESC LIMIT ?",
                    (max(int(limit) * 3, 30),),
                ).fetchall()
        items = [dict(r) for r in rows]
        if query and not target_dates:
            tokens = [t for t in query.lower().split() if len(t) > 2]
            if tokens:
                scored = []
                for it in items:
                    hay = f"{it.get('key', '')} {it.get('content', '')}".lower()
                    score = sum(1 for t in tokens if t in hay)
                    if score > 0:
                        scored.append((score, it))
                if scored:
                    scored.sort(key=lambda x: (-x[0], -x[1]["id"]))
                    items = [x[1] for x in scored]
        return items[: int(limit)]

    def build_context_block(
        self,
        query: str,
        max_facts: int = 10,
        max_events: int = 6,
        today: date | None = None,
    ) -> str:
        """Build a concise, secret-free context block for LLM system prompting."""
        facts = self.list_facts(limit=max_facts)
        events = self.recall_events(query=query, limit=max_events, today=today)
        if not facts and not events:
            return ""
        lines: list[str] = ["Relevant persistent memory:"]
        if facts:
            for f in facts:
                lines.append(f"- {f['key']}: {f['value']}")
        if events:
            lines.append("Recent context:")
            for ev in events:
                lines.append(f"- [{ev['event_date']} | {ev['kind']}] {ev['content']}")
        return "\n".join(lines)
