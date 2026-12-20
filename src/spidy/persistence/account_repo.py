"""Repository for non-secret Google account metadata and service bindings."""

from __future__ import annotations

import json
import time
from typing import Any

from .database import Database


class AccountRepository:
    """Stores account metadata and per-service bindings ONLY — zero tokens or secrets."""

    def __init__(self, db: Database) -> None:
        self.db = db

    def upsert_account(
        self,
        account_id: str,
        email: str,
        display_name: str = "",
        label: str = "",
        is_default: bool = False,
        granted_scopes: list[str] | None = None,
        status: str = "connected",
        last_error: str = "",
    ) -> None:
        now = time.time()
        scopes_json = json.dumps(list(granted_scopes or []), ensure_ascii=False)
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO google_accounts (
                    account_id, email, display_name, label, is_default,
                    granted_scopes_json, status, last_error, connected_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(account_id) DO UPDATE SET
                    email = excluded.email,
                    display_name = excluded.display_name,
                    label = excluded.label,
                    is_default = excluded.is_default,
                    granted_scopes_json = excluded.granted_scopes_json,
                    status = excluded.status,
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
                    last_error,
                    now,
                    now,
                ),
            )

    def list_accounts(self) -> list[dict[str, Any]]:
        with self.db.transaction() as conn:
            rows = conn.execute(
                "SELECT * FROM google_accounts ORDER BY is_default DESC, connected_at ASC"
            ).fetchall()
        return [
            {
                "account_id": r["account_id"],
                "email": r["email"],
                "display_name": r["display_name"],
                "label": r["label"],
                "is_default": bool(r["is_default"]),
                "granted_scopes": json.loads(r["granted_scopes_json"]),
                "status": r["status"],
                "last_error": r["last_error"],
                "connected_at": float(r["connected_at"]),
                "updated_at": float(r["updated_at"]),
            }
            for r in rows
        ]

    def set_binding(self, service_id: str, account_id: str) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO google_service_bindings (service_id, account_id, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(service_id) DO UPDATE SET
                    account_id = excluded.account_id,
                    updated_at = excluded.updated_at
                """,
                (service_id.strip().lower(), account_id, time.time()),
            )

    def list_bindings(self) -> dict[str, str]:
        with self.db.transaction() as conn:
            rows = conn.execute(
                "SELECT service_id, account_id FROM google_service_bindings"
            ).fetchall()
        return {r["service_id"]: r["account_id"] for r in rows}

    def delete_account(self, account_id: str) -> bool:
        with self.db.transaction() as conn:
            cur = conn.execute("DELETE FROM google_accounts WHERE account_id = ?", (account_id,))
            return cur.rowcount > 0
