"""Core multi-account Google Hub manager for SPIDY.

Coordinates:
- Persistent account metadata & service bindings in SpidyStateStore (NO tokens)
- Encrypted OAuth token bundles in EncryptedTokenStore (DPAPI, separate on disk)
- Intelligent account resolution (explicit hint -> service binding -> default -> ask)
- Safe token refresh, disconnection, and scope/permission checks
"""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from spidy_state_store import SpidyStateStore

from .crypto import EncryptedTokenStore, TokenEncryptionError
from .models import (
    GOOGLE_SERVICES_CATALOG,
    AccountResolution,
    GoogleAccount,
    ServiceBinding,
    TokenBundle,
    get_default_readonly_scopes,
)
from .oauth import GoogleOAuthClient, OAuthError


class GoogleAccountHub:
    """Unified multi-account Google connection and preference hub."""

    def __init__(
        self,
        state_store: Optional[SpidyStateStore] = None,
        token_store: Optional[EncryptedTokenStore] = None,
        oauth_client: Optional[GoogleOAuthClient] = None,
    ):
        self.state_store = state_store or SpidyStateStore()
        self.token_store = token_store or EncryptedTokenStore()
        self.oauth_client = oauth_client or GoogleOAuthClient()

    # ------------------------------------------------------------------
    # Status & Catalog
    # ------------------------------------------------------------------

    def get_status(self) -> Dict[str, Any]:
        oauth_status = self.oauth_client.get_status()
        accounts = self.list_accounts()
        bindings = self.list_service_bindings()
        return {
            "oauth_client": oauth_status.to_dict(),
            "connected_count": sum(1 for a in accounts if a.status == "connected"),
            "accounts": [a.to_public_dict() for a in accounts],
            "bindings": {b.service_id: b.account_id for b in bindings},
            "services": {sid: spec.to_dict() for sid, spec in GOOGLE_SERVICES_CATALOG.items()},
        }

    # ------------------------------------------------------------------
    # Account CRUD (metadata in SQLite, secrets in DPAPI token store)
    # ------------------------------------------------------------------

    def list_accounts(self) -> List[GoogleAccount]:
        rows = self.state_store.list_google_accounts()
        return [self._row_to_account(r) for r in rows]

    def get_account(self, account_id: str) -> Optional[GoogleAccount]:
        row = self.state_store.get_google_account(account_id)
        return self._row_to_account(row) if row else None

    def register_account_with_tokens(
        self,
        account_id: str,
        email: str,
        display_name: str,
        bundle: TokenBundle,
        label: str = "",
        set_default: Optional[bool] = None,
    ) -> GoogleAccount:
        """Persist encrypted tokens separately and store non-secret metadata in SQLite."""
        self.token_store.save_tokens(account_id, bundle)
        now = time.time()
        existing = self.list_accounts()
        existing_self = next((a for a in existing if a.account_id == account_id), None)
        should_default = (
            bool(set_default)
            if set_default is not None
            else (True if not existing else (existing_self.is_default if existing_self else False))
        )
        scopes = sorted(set((bundle.scope or "").split()))
        self.state_store.upsert_google_account(
            account_id=account_id,
            email=email,
            display_name=display_name or email,
            label=(label.strip().lower() if label else (existing_self.label if existing_self else "")),
            is_default=should_default,
            granted_scopes=scopes,
            status="connected",
            token_expires_at=bundle.expires_at,
            last_refreshed_at=now,
            last_error="",
        )
        if should_default:
            self.state_store.set_default_google_account(account_id)
        acct = self.get_account(account_id)
        assert acct is not None
        return acct

    async def connect_account_interactive(
        self,
        label: str = "",
        services: Optional[List[str]] = None,
        set_default: Optional[bool] = None,
        timeout_seconds: int = 180,
        open_browser: bool = True,
        login_hint: Optional[str] = None,
    ) -> GoogleAccount:
        """Launch official Google OAuth 2.0 desktop loopback PKCE sign-in."""
        scopes = get_default_readonly_scopes(services or ["calendar", "gmail"])
        bundle, profile = await self.oauth_client.authorize_interactive(
            scopes=scopes,
            timeout_seconds=timeout_seconds,
            open_browser=open_browser,
            login_hint=login_hint,
        )
        account_id = str(profile.get("sub") or profile.get("email") or "").strip()
        if not account_id:
            raise OAuthError("Google profile response missing account identifier.")
        return self.register_account_with_tokens(
            account_id=account_id,
            email=str(profile.get("email") or ""),
            display_name=str(profile.get("name") or ""),
            bundle=bundle,
            label=label,
            set_default=set_default,
        )

    def set_default_account(self, account_id: str) -> bool:
        if not self.get_account(account_id):
            return False
        return self.state_store.set_default_google_account(account_id)

    def update_account_label(self, account_id: str, label: str) -> bool:
        acct = self.get_account(account_id)
        if not acct:
            return False
        self.state_store.upsert_google_account(
            account_id=acct.account_id,
            email=acct.email,
            display_name=acct.display_name,
            label=label.strip().lower(),
            is_default=acct.is_default,
            granted_scopes=acct.granted_scopes,
            status=acct.status,
            token_expires_at=acct.token_expires_at,
            last_refreshed_at=acct.last_refreshed_at,
            last_error=acct.last_error,
        )
        return True

    async def disconnect_account(self, account_id: str, revoke: bool = True) -> Dict[str, Any]:
        """Disconnect an account, delete its encrypted token, revoke if requested, and clean bindings."""
        revoked = False
        if revoke:
            try:
                bundle = self.token_store.load_tokens(account_id)
                if bundle:
                    token = bundle.refresh_token or bundle.access_token
                    if token:
                        revoked = await self.oauth_client.revoke_token(token)
            except Exception:
                revoked = False

        deleted_tokens = self.token_store.delete_tokens(account_id)
        deleted_meta = self.state_store.delete_google_account(account_id)

        # If default account was removed, promote the first remaining connected account if only one exists
        remaining = self.list_accounts()
        if remaining and not any(a.is_default for a in remaining):
            if len(remaining) == 1:
                self.state_store.set_default_google_account(remaining[0].account_id)

        return {
            "account_id": account_id,
            "removed": bool(deleted_meta),
            "tokens_deleted": bool(deleted_tokens),
            "revoked": bool(revoked),
        }

    # ------------------------------------------------------------------
    # Service Bindings
    # ------------------------------------------------------------------

    def bind_service(self, service_id: str, account_id: str) -> bool:
        sid = service_id.strip().lower()
        if sid not in GOOGLE_SERVICES_CATALOG:
            raise ValueError(f"Unknown Google service: {service_id}")
        if not self.get_account(account_id):
            return False
        self.state_store.set_google_service_binding(sid, account_id)
        return True

    def unbind_service(self, service_id: str) -> bool:
        return self.state_store.delete_google_service_binding(service_id.strip().lower())

    def list_service_bindings(self) -> List[ServiceBinding]:
        rows = self.state_store.list_google_service_bindings()
        return [
            ServiceBinding(
                service_id=r["service_id"],
                account_id=r["account_id"],
                updated_at=float(r.get("updated_at") or 0.0),
            )
            for r in rows
        ]

    # ------------------------------------------------------------------
    # Intelligent Account Resolution (never silently guesses when ambiguous)
    # ------------------------------------------------------------------

    def resolve_account(
        self,
        service_id: str,
        account_hint: Optional[str] = None,
    ) -> AccountResolution:
        sid = service_id.strip().lower()
        accounts = [a for a in self.list_accounts() if a.status == "connected"]

        if not accounts:
            return AccountResolution(
                service_id=sid,
                reason="none",
                message="No Google accounts are connected yet. Connect an account in SPIDY's Google Accounts settings first.",
            )

        # 1. Explicit hint (email, label, display_name, or account_id)
        if account_hint and account_hint.strip():
            h = account_hint.strip().lower()
            matches = [
                a for a in accounts
                if a.account_id.lower() == h
                or a.email.lower() == h
                or (a.label and a.label.lower() == h)
                or h in a.email.lower()
                or (a.display_name and h in a.display_name.lower())
            ]
            if len(matches) == 1:
                return AccountResolution(
                    service_id=sid,
                    account=matches[0],
                    reason="explicit_hint",
                    message=f"Selected {matches[0].email} from your request.",
                )
            if len(matches) > 1:
                labels = ", ".join(self._format_choice(a) for a in matches)
                return AccountResolution(
                    service_id=sid,
                    ambiguous=True,
                    candidates=matches,
                    reason="ambiguous",
                    message=f"Multiple connected accounts matched '{account_hint}': {labels}. Which one should I use?",
                )
            labels = ", ".join(self._format_choice(a) for a in accounts)
            return AccountResolution(
                service_id=sid,
                ambiguous=True,
                candidates=accounts,
                reason="ambiguous",
                message=f"I couldn't find a connected account matching '{account_hint}'. Available accounts: {labels}.",
            )

        # 2. Per-service binding
        bindings = {b.service_id: b.account_id for b in self.list_service_bindings()}
        bound_id = bindings.get(sid)
        if bound_id:
            bound_acct = next((a for a in accounts if a.account_id == bound_id), None)
            if bound_acct:
                return AccountResolution(
                    service_id=sid,
                    account=bound_acct,
                    reason="service_binding",
                    message=f"Using {bound_acct.email} (assigned to {sid}).",
                )

        # 3. Default account
        default_acct = next((a for a in accounts if a.is_default), None)
        if default_acct:
            return AccountResolution(
                service_id=sid,
                account=default_acct,
                reason="default",
                message=f"Using default account {default_acct.email}.",
            )

        # 4. Single connected account
        if len(accounts) == 1:
            return AccountResolution(
                service_id=sid,
                account=accounts[0],
                reason="only_account",
                message=f"Using your connected account {accounts[0].email}.",
            )

        # 5. Multiple accounts with no binding/default -> ASK, never guess!
        labels = ", ".join(self._format_choice(a) for a in accounts)
        return AccountResolution(
            service_id=sid,
            ambiguous=True,
            candidates=accounts,
            reason="ambiguous",
            message=f"You have multiple Google accounts connected for {sid} ({labels}), and no default or {sid} preference is set. Which account should I use?",
        )

    # ------------------------------------------------------------------
    # Access Token Retrieval & Automatic Refresh
    # ------------------------------------------------------------------

    async def get_valid_access_token(
        self,
        account_id: str,
        required_scope: Optional[str] = None,
    ) -> str:
        acct = self.get_account(account_id)
        if not acct:
            raise OAuthError(f"Google account '{account_id}' is not connected.")
        if required_scope and not acct.has_scope(required_scope):
            raise OAuthError(
                f"Account {acct.email} does not have permission '{required_scope}'. Reconnect to grant access."
            )

        try:
            bundle = self.token_store.load_tokens(account_id)
        except TokenEncryptionError as exc:
            self._mark_status(acct, "needs_reauth", str(exc))
            raise OAuthError(f"Stored credentials for {acct.email} could not be decrypted. Please reconnect.") from exc

        if not bundle or not bundle.access_token:
            self._mark_status(acct, "needs_reauth", "Missing token bundle")
            raise OAuthError(f"No stored tokens found for {acct.email}. Please reconnect.")

        if not bundle.is_expired(skew_seconds=60.0):
            return bundle.access_token

        # Token expired — refresh automatically
        try:
            refreshed = await self.oauth_client.refresh_access_token(bundle.refresh_token)
            if not refreshed.scope:
                refreshed.scope = bundle.scope
            self.token_store.save_tokens(account_id, refreshed)
            self.state_store.upsert_google_account(
                account_id=acct.account_id,
                email=acct.email,
                display_name=acct.display_name,
                label=acct.label,
                is_default=acct.is_default,
                granted_scopes=sorted(set((refreshed.scope or "").split())) or acct.granted_scopes,
                status="connected",
                token_expires_at=refreshed.expires_at,
                last_refreshed_at=time.time(),
                last_error="",
            )
            return refreshed.access_token
        except Exception as exc:
            self._mark_status(acct, "needs_reauth", str(exc))
            raise

    def _mark_status(self, acct: GoogleAccount, status: str, error: str) -> None:
        self.state_store.upsert_google_account(
            account_id=acct.account_id,
            email=acct.email,
            display_name=acct.display_name,
            label=acct.label,
            is_default=acct.is_default,
            granted_scopes=acct.granted_scopes,
            status=status,
            token_expires_at=acct.token_expires_at,
            last_refreshed_at=acct.last_refreshed_at,
            last_error=error[:240],
        )

    @staticmethod
    def _format_choice(acct: GoogleAccount) -> str:
        if acct.label:
            return f"{acct.label} ({acct.email})"
        return acct.email

    @staticmethod
    def _row_to_account(row: Dict[str, Any]) -> GoogleAccount:
        return GoogleAccount(
            account_id=row["account_id"],
            email=row["email"],
            display_name=row.get("display_name") or "",
            label=row.get("label") or "",
            is_default=bool(row.get("is_default")),
            granted_scopes=list(row.get("granted_scopes") or []),
            status=row.get("status") or "connected",
            token_expires_at=float(row.get("token_expires_at") or 0.0),
            last_refreshed_at=float(row.get("last_refreshed_at") or 0.0),
            last_error=row.get("last_error") or "",
            connected_at=float(row.get("connected_at") or 0.0),
            updated_at=float(row.get("updated_at") or 0.0),
        )


_default_hub: Optional[GoogleAccountHub] = None


def get_google_hub() -> GoogleAccountHub:
    """Return the singleton GoogleAccountHub instance."""
    global _default_hub
    if _default_hub is None:
        _default_hub = GoogleAccountHub()
    return _default_hub
