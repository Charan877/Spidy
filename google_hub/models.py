"""Data models and honest service capability catalog for SPIDY's Google Hub."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


BASE_IDENTITY_SCOPES: List[str] = [
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",
]


@dataclass(frozen=True)
class GoogleServiceSpec:
    """Metadata describing a Google service, its scopes, and honest API status."""

    service_id: str
    display_name: str
    status: str  # "read_only_implemented" | "planned" | "restricted"
    readonly_scopes: List[str] = field(default_factory=list)
    write_scopes: List[str] = field(default_factory=list)
    requires_explicit_approval_for_writes: bool = True
    notes: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "service_id": self.service_id,
            "display_name": self.display_name,
            "status": self.status,
            "readonly_scopes": list(self.readonly_scopes),
            "write_scopes": list(self.write_scopes),
            "requires_explicit_approval_for_writes": self.requires_explicit_approval_for_writes,
            "notes": self.notes,
        }


# Honest catalog of Google APIs, least-privilege scopes, and known restrictions.
GOOGLE_SERVICES_CATALOG: Dict[str, GoogleServiceSpec] = {
    "calendar": GoogleServiceSpec(
        service_id="calendar",
        display_name="Google Calendar",
        status="read_only_implemented",
        readonly_scopes=["https://www.googleapis.com/auth/calendar.readonly"],
        write_scopes=["https://www.googleapis.com/auth/calendar.events"],
        notes="Stage 6C implements read-only upcoming event listing via Calendar API v3.",
    ),
    "gmail": GoogleServiceSpec(
        service_id="gmail",
        display_name="Gmail",
        status="read_only_implemented",
        readonly_scopes=["https://www.googleapis.com/auth/gmail.readonly"],
        write_scopes=["https://www.googleapis.com/auth/gmail.send", "https://www.googleapis.com/auth/gmail.modify"],
        notes="Stage 6C implements read-only search and message summaries via Gmail API v1. "
        "Note: Gmail readonly is a restricted Google scope requiring Test Users (up to 100) in "
        "Google Cloud Console while in Testing mode, or full verification for public release.",
    ),
    "drive": GoogleServiceSpec(
        service_id="drive",
        display_name="Google Drive",
        status="planned",
        readonly_scopes=["https://www.googleapis.com/auth/drive.metadata.readonly"],
        write_scopes=["https://www.googleapis.com/auth/drive.file"],
        notes="Planned next stage. Prefer drive.file / drive.metadata.readonly for least privilege.",
    ),
    "docs": GoogleServiceSpec(
        service_id="docs",
        display_name="Google Docs",
        status="planned",
        readonly_scopes=["https://www.googleapis.com/auth/documents.readonly"],
        write_scopes=["https://www.googleapis.com/auth/documents"],
        notes="Planned alongside Drive file discovery so documents can be opened by ID.",
    ),
    "contacts": GoogleServiceSpec(
        service_id="contacts",
        display_name="Google Contacts",
        status="planned",
        readonly_scopes=["https://www.googleapis.com/auth/contacts.readonly"],
        write_scopes=["https://www.googleapis.com/auth/contacts"],
        notes="Planned via People API v1 (read-only lookup first).",
    ),
    "youtube": GoogleServiceSpec(
        service_id="youtube",
        display_name="YouTube",
        status="planned",
        readonly_scopes=["https://www.googleapis.com/auth/youtube.readonly"],
        write_scopes=[],
        notes="Public transcripts/metadata already work without OAuth via SPIDY's Agent Reach tool. "
        "OAuth is only needed for private playlists, subscriptions, or watch-later lists.",
    ),
    "tasks": GoogleServiceSpec(
        service_id="tasks",
        display_name="Google Tasks",
        status="planned",
        readonly_scopes=["https://www.googleapis.com/auth/tasks.readonly"],
        write_scopes=["https://www.googleapis.com/auth/tasks"],
        notes="Planned via Google Tasks API v1.",
    ),
    "keep": GoogleServiceSpec(
        service_id="keep",
        display_name="Google Keep",
        status="restricted",
        readonly_scopes=[],
        write_scopes=[],
        notes="No public consumer Google Keep API exists. The official Keep API is restricted to "
        "Google Workspace Enterprise domains only. Practical path: Obsidian/local notes or Drive.",
    ),
    "photos": GoogleServiceSpec(
        service_id="photos",
        display_name="Google Photos",
        status="restricted",
        readonly_scopes=[],
        write_scopes=[],
        notes="Google removed broad library read scopes in March 2025. Only user-selected media "
        "via the Photos Picker API is supported for consumer apps.",
    ),
}


def get_default_readonly_scopes(services: Optional[List[str]] = None) -> List[str]:
    """Return deduplicated least-privilege read-only scopes for selected services."""
    selected = services or ["calendar", "gmail"]
    scopes: List[str] = list(BASE_IDENTITY_SCOPES)
    for sid in selected:
        spec = GOOGLE_SERVICES_CATALOG.get(sid.strip().lower())
        if spec:
            for sc in spec.readonly_scopes:
                if sc not in scopes:
                    scopes.append(sc)
    return scopes


@dataclass
class GoogleAccount:
    """Non-secret metadata for a connected Google account stored in SQLite."""

    account_id: str  # Google 'sub' claim (stable unique user ID)
    email: str
    display_name: str = ""
    label: str = ""  # User-friendly alias like "personal" or "work"
    is_default: bool = False
    granted_scopes: List[str] = field(default_factory=list)
    status: str = "connected"  # "connected" | "needs_reauth" | "disconnected" | "error"
    token_expires_at: float = 0.0
    last_refreshed_at: float = 0.0
    last_error: str = ""
    connected_at: float = 0.0
    updated_at: float = 0.0

    def has_scope(self, scope: str) -> bool:
        return scope in (self.granted_scopes or [])

    def to_public_dict(self) -> Dict[str, Any]:
        """Serialize account metadata safely (never contains credentials or tokens)."""
        return {
            "account_id": self.account_id,
            "email": self.email,
            "display_name": self.display_name,
            "label": self.label,
            "is_default": bool(self.is_default),
            "granted_scopes": list(self.granted_scopes),
            "status": self.status,
            "token_expires_at": float(self.token_expires_at or 0.0),
            "last_refreshed_at": float(self.last_refreshed_at or 0.0),
            "last_error": self.last_error or "",
            "connected_at": float(self.connected_at or 0.0),
            "updated_at": float(self.updated_at or 0.0),
        }


@dataclass
class ServiceBinding:
    """Maps a Google service (e.g. 'calendar', 'gmail') to a specific account_id."""

    service_id: str
    account_id: str
    updated_at: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "service_id": self.service_id,
            "account_id": self.account_id,
            "updated_at": float(self.updated_at or 0.0),
        }


@dataclass
class TokenBundle:
    """Sensitive OAuth token bundle — NEVER store in SQLite or conversational memory."""

    access_token: str
    refresh_token: str = ""
    token_type: str = "Bearer"
    scope: str = ""
    expires_at: float = 0.0

    def is_expired(self, skew_seconds: float = 60.0) -> bool:
        import time
        return (self.expires_at or 0.0) <= (time.time() + skew_seconds)

    def to_secret_dict(self) -> Dict[str, Any]:
        return {
            "access_token": self.access_token,
            "refresh_token": self.refresh_token,
            "token_type": self.token_type,
            "scope": self.scope,
            "expires_at": float(self.expires_at or 0.0),
        }

    @classmethod
    def from_secret_dict(cls, data: Dict[str, Any]) -> "TokenBundle":
        return cls(
            access_token=str(data.get("access_token") or ""),
            refresh_token=str(data.get("refresh_token") or ""),
            token_type=str(data.get("token_type") or "Bearer"),
            scope=str(data.get("scope") or ""),
            expires_at=float(data.get("expires_at") or 0.0),
        )


@dataclass
class AccountResolution:
    """Outcome of resolving which connected account to use for a Google service."""

    service_id: str
    account: Optional[GoogleAccount] = None
    reason: str = ""  # "explicit_hint" | "service_binding" | "default" | "only_account" | "ambiguous" | "none"
    ambiguous: bool = False
    candidates: List[GoogleAccount] = field(default_factory=list)
    message: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "service_id": self.service_id,
            "resolved": self.account is not None and not self.ambiguous,
            "account": self.account.to_public_dict() if self.account else None,
            "reason": self.reason,
            "ambiguous": self.ambiguous,
            "candidates": [c.to_public_dict() for c in self.candidates],
            "message": self.message,
        }


@dataclass
class OAuthClientStatus:
    """Non-secret configuration status of Google OAuth Desktop credentials."""

    configured: bool
    source: str  # "client_json" | "env" | "missing"
    client_json_path: str = ""
    redirect_uri_note: str = "Loopback HTTP on http://127.0.0.1:<random_port>/callback (Desktop App OAuth client)"
    missing_items: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "configured": self.configured,
            "source": self.source,
            "client_json_path": self.client_json_path,
            "redirect_uri_note": self.redirect_uri_note,
            "missing_items": list(self.missing_items),
        }
