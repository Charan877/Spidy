"""Data models and honest API availability catalog for SPIDY's Google Hub."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

BASE_IDENTITY_SCOPES: list[str] = [
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",
]


@dataclass(frozen=True)
class ServiceSpec:
    service_id: str
    display_name: str
    status: str  # "read_only_implemented" | "planned" | "restricted"
    readonly_scopes: list[str] = field(default_factory=list)
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "service_id": self.service_id,
            "display_name": self.display_name,
            "status": self.status,
            "readonly_scopes": list(self.readonly_scopes),
            "notes": self.notes,
        }


GOOGLE_SERVICES_CATALOG: dict[str, ServiceSpec] = {
    "calendar": ServiceSpec(
        "calendar",
        "Google Calendar",
        "read_only_implemented",
        ["https://www.googleapis.com/auth/calendar.readonly"],
        "Read-only upcoming events via Calendar API v3.",
    ),
    "gmail": ServiceSpec(
        "gmail",
        "Gmail",
        "read_only_implemented",
        ["https://www.googleapis.com/auth/gmail.readonly"],
        (
            "Read-only search and summaries via Gmail API v1. "
            "Restricted scope: add Test Users in Testing mode."
        ),
    ),
    "drive": ServiceSpec(
        "drive",
        "Google Drive",
        "planned",
        ["https://www.googleapis.com/auth/drive.metadata.readonly"],
        "Planned via drive.metadata.readonly / drive.file.",
    ),
    "docs": ServiceSpec(
        "docs",
        "Google Docs",
        "planned",
        ["https://www.googleapis.com/auth/documents.readonly"],
        "Planned alongside Drive file discovery.",
    ),
    "contacts": ServiceSpec(
        "contacts",
        "Google Contacts",
        "planned",
        ["https://www.googleapis.com/auth/contacts.readonly"],
        "Planned via People API v1.",
    ),
    "youtube": ServiceSpec(
        "youtube",
        "YouTube",
        "planned",
        ["https://www.googleapis.com/auth/youtube.readonly"],
        (
            "Public transcripts work without OAuth; "
            "OAuth needed only for private playlists/subscriptions."
        ),
    ),
    "tasks": ServiceSpec(
        "tasks",
        "Google Tasks",
        "planned",
        ["https://www.googleapis.com/auth/tasks.readonly"],
        "Planned via Tasks API v1.",
    ),
    "keep": ServiceSpec(
        "keep",
        "Google Keep",
        "restricted",
        [],
        "No public consumer API (Google Workspace Enterprise only).",
    ),
    "photos": ServiceSpec(
        "photos",
        "Google Photos",
        "restricted",
        [],
        (
            "Broad library read scopes removed March 2025; "
            "only user-selected media via Photos Picker API."
        ),
    ),
}


def default_readonly_scopes(services: list[str] | None = None) -> list[str]:
    scopes: list[str] = list(BASE_IDENTITY_SCOPES)
    for sid in services or ["calendar", "gmail"]:
        spec = GOOGLE_SERVICES_CATALOG.get(sid.strip().lower())
        if spec:
            for sc in spec.readonly_scopes:
                if sc not in scopes:
                    scopes.append(sc)
    return scopes


@dataclass(frozen=True)
class GoogleAccount:
    account_id: str
    email: str
    display_name: str = ""
    label: str = ""
    is_default: bool = False
    granted_scopes: list[str] = field(default_factory=list)
    status: str = "connected"
    last_error: str = ""

    def has_scope(self, scope: str) -> bool:
        return scope in self.granted_scopes

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "account_id": self.account_id,
            "email": self.email,
            "display_name": self.display_name,
            "label": self.label,
            "is_default": self.is_default,
            "granted_scopes": list(self.granted_scopes),
            "status": self.status,
            "last_error": self.last_error,
        }


@dataclass
class TokenBundle:
    """Sensitive OAuth tokens — stored exclusively in DPAPI storage, never SQLite."""

    access_token: str
    refresh_token: str = ""
    scope: str = ""
    expires_at: float = 0.0

    def is_expired(self, skew_seconds: float = 60.0) -> bool:
        return self.expires_at <= (time.time() + skew_seconds)

    def to_dict(self) -> dict[str, Any]:
        return {
            "access_token": self.access_token,
            "refresh_token": self.refresh_token,
            "scope": self.scope,
            "expires_at": self.expires_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TokenBundle:
        return cls(
            access_token=str(data.get("access_token") or ""),
            refresh_token=str(data.get("refresh_token") or ""),
            scope=str(data.get("scope") or ""),
            expires_at=float(data.get("expires_at") or 0.0),
        )


@dataclass(frozen=True)
class AccountResolution:
    service_id: str
    account: GoogleAccount | None = None
    reason: str = ""
    ambiguous: bool = False
    candidates: list[GoogleAccount] = field(default_factory=list)
    message: str = ""


@dataclass(frozen=True)
class OAuthClientStatus:
    configured: bool
    source: str  # "client_json" | "env" | "env_file" | "invalid" | "missing"
    missing_items: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "configured": self.configured,
            "source": self.source,
            "missing_items": list(self.missing_items),
        }
