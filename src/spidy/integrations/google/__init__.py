"""SPIDY Google Multi-Account Hub (Phase 3)."""

from .hub import GoogleAccountHub
from .models import (
    GOOGLE_SERVICES_CATALOG,
    AccountResolution,
    GoogleAccount,
    OAuthClientStatus,
    ServiceSpec,
    TokenBundle,
)
from .oauth import GoogleOAuthClient, OAuthError
from .services import GoogleCalendarService, GmailService
from .token_store import DPAPITokenStore
from .tools import register_google_tools

__all__ = [
    "AccountResolution",
    "DPAPITokenStore",
    "GOOGLE_SERVICES_CATALOG",
    "GoogleAccount",
    "GoogleAccountHub",
    "GoogleCalendarService",
    "GoogleOAuthClient",
    "GmailService",
    "OAuthClientStatus",
    "OAuthError",
    "ServiceSpec",
    "TokenBundle",
    "register_google_tools",
]
