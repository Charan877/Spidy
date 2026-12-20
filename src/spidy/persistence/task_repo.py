"""Repository for resumable task checkpoints."""

from __future__ import annotations

import json
import time
from typing import Any, Dict, List, Optional

from .database import Database


class TaskRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def save_checkpoint(
        self,
        task_id: str,
        objective: str,
        status: str,
        progress: float = 0.0,
        steps: Optional[List[Dict[str, Any]]] = None,
        error: str = "",
    ) -> None:
        now = time.time()
        steps_json = json.dumps(list(steps or []), ensure_ascii=False)
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO task_checkpoints
                    (task_id, objective, status, progress, steps_json, error, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(task_id) DO UPDATE SET
                    objective = excluded.objective,
                    status = excluded.status,
                    progress = excluded.progress,
                    steps_json = excluded.steps_json,
                    error = excluded.error,
                    updated_at = excluded.updated_at
                """,
                (task_id, objective, status, float(progress), steps_json, error, now, now),
            )

    def get_checkpoint(self, task_id: str) -> Optional[Dict[str, Any]]:
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM task_checkpoints WHERE task_id = ?", (task_id,)
            ).fetchone()
        if not row:
            return None
        return {
            "task_id": row["task_id"],
            "objective": row["objective"],
            "status": row["status"],
            "progress": float(row["progress"]),
            "steps": json.loads(row["steps_json"]),
            "error": row["error"],
            "created_at": float(row["created_at"]),
            "updated_at": float(row["updated_at"]),
        }
