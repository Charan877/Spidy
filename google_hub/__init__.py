"""SPIDY Stage 6C — Unified Google Multi-Account Hub.

Provides secure, least-privilege multi-account Google OAuth 2.0 desktop
authentication, OS-protected token storage (separate from conversational
memory), intelligent account selection, and progressive service adapters
starting with read-only Google Calendar and Gmail.
"""

from .crypto import EncryptedTokenStore, TokenEncryptionError
from .hub import GoogleAccountHub, get_google_hub
from .models import (
    GOOGLE_SERVICES_CATALOG,
    AccountResolution,
    GoogleAccount,
    GoogleServiceSpec,
    OAuthClientStatus,
    ServiceBinding,
    TokenBundle,
)
from .oauth import GoogleOAuthClient, OAuthError
from .services import GoogleCalendarService, GmailService

__all__ = [
    "AccountResolution",
    "EncryptedTokenStore",
    "GOOGLE_SERVICES_CATALOG",
    "GoogleAccount",
    "GoogleAccountHub",
    "GoogleCalendarService",
    "GoogleOAuthClient",
    "GoogleServiceSpec",
    "GmailService",
    "OAuthClientStatus",
    "OAuthError",
    "ServiceBinding",
    "TokenBundle",
    "TokenEncryptionError",
    "get_google_hub",
]
