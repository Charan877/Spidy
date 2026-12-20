"""Multi-account Google Hub built on AccountRepository and DPAPITokenStore."""

from __future__ import annotations

from typing import Any

from spidy.persistence.account_repo import AccountRepository
from spidy.security.dpapi import SecretStorageError

from .models import (
    GOOGLE_SERVICES_CATALOG,
    AccountResolution,
    GoogleAccount,
    TokenBundle,
    default_readonly_scopes,
)
from .oauth import GoogleOAuthClient, OAuthError
from .token_store import DPAPITokenStore


class GoogleAccountHub:
    def __init__(
        self,
        accounts: AccountRepository,
        tokens: DPAPITokenStore,
        oauth: GoogleOAuthClient,
    ) -> None:
        self.accounts = accounts
        self.tokens = tokens
        self.oauth = oauth

    def status(self) -> dict[str, Any]:
        accts = self.list_accounts()
        return {
            "oauth_client": self.oauth.get_status().to_dict(),
            "connected_count": sum(1 for a in accts if a.status == "connected"),
            "accounts": [a.to_public_dict() for a in accts],
            "bindings": self.accounts.list_bindings(),
            "services": {k: v.to_dict() for k, v in GOOGLE_SERVICES_CATALOG.items()},
        }

    def list_accounts(self) -> list[GoogleAccount]:
        return [
            GoogleAccount(
                account_id=r["account_id"],
                email=r["email"],
                display_name=r.get("display_name") or "",
                label=r.get("label") or "",
                is_default=bool(r.get("is_default")),
                granted_scopes=list(r.get("granted_scopes") or []),
                status=r.get("status") or "connected",
                last_error=r.get("last_error") or "",
            )
            for r in self.accounts.list_accounts()
        ]

    def register_with_tokens(
        self,
        account_id: str,
        email: str,
        display_name: str,
        bundle: TokenBundle,
        label: str = "",
        set_default: bool | None = None,
    ) -> GoogleAccount:
        self.tokens.save(account_id, bundle)
        existing = self.list_accounts()
        is_def = bool(set_default) if set_default is not None else (not existing)
        scopes = sorted(set((bundle.scope or "").split()))
        if is_def:
            for a in existing:
                if a.is_default and a.account_id != account_id:
                    self.accounts.upsert_account(
                        a.account_id,
                        a.email,
                        a.display_name,
                        a.label,
                        False,
                        a.granted_scopes,
                        a.status,
                        a.last_error,
                    )
        self.accounts.upsert_account(
            account_id=account_id,
            email=email,
            display_name=display_name or email,
            label=label.strip().lower(),
            is_default=is_def,
            granted_scopes=scopes,
            status="connected",
            last_error="",
        )
        return next(a for a in self.list_accounts() if a.account_id == account_id)

    async def connect_interactive(
        self,
        label: str = "",
        services: list[str] | None = None,
        set_default: bool | None = None,
    ) -> GoogleAccount:
        bundle, profile = await self.oauth.authorize_interactive(
            scopes=default_readonly_scopes(services)
        )
        aid = (profile.get("sub") or profile.get("email") or "").strip()
        if not aid:
            raise OAuthError("Google profile did not include an account ID.")
        return self.register_with_tokens(
            account_id=aid,
            email=profile.get("email") or "",
            display_name=profile.get("name") or "",
            bundle=bundle,
            label=label,
            set_default=set_default,
        )

    def bind_service(self, service_id: str, account_id: str) -> bool:
        sid = service_id.strip().lower()
        if sid not in GOOGLE_SERVICES_CATALOG:
            raise ValueError(f"Unknown service: {service_id}")
        if not any(a.account_id == account_id for a in self.list_accounts()):
            return False
        self.accounts.set_binding(sid, account_id)
        return True

    def set_default(self, account_id: str) -> bool:
        accts = self.list_accounts()
        if not any(a.account_id == account_id for a in accts):
            return False
        for a in accts:
            self.accounts.upsert_account(
                a.account_id,
                a.email,
                a.display_name,
                a.label,
                a.account_id == account_id,
                a.granted_scopes,
                a.status,
                a.last_error,
            )
        return True

    async def disconnect(self, account_id: str, revoke: bool = True) -> dict[str, Any]:
        revoked = False
        if revoke:
            try:
                bundle = self.tokens.load(account_id)
                if bundle:
                    revoked = await self.oauth.revoke(bundle.refresh_token or bundle.access_token)
            except Exception:
                revoked = False
        deleted_tok = self.tokens.delete(account_id)
        removed = self.accounts.delete_account(account_id)
        return {
            "account_id": account_id,
            "removed": removed,
            "tokens_deleted": deleted_tok,
            "revoked": revoked,
        }

    def resolve_account(self, service_id: str, hint: str | None = None) -> AccountResolution:
        sid = service_id.strip().lower()
        connected = [a for a in self.list_accounts() if a.status == "connected"]
        if not connected:
            return AccountResolution(
                sid, reason="none", message="No Google accounts are connected."
            )

        if hint and hint.strip():
            h = hint.strip().lower()
            matches = [
                a
                for a in connected
                if h in (a.account_id.lower(), a.email.lower(), a.label.lower())
            ]
            if len(matches) == 1:
                return AccountResolution(sid, account=matches[0], reason="explicit_hint")
            return AccountResolution(
                sid,
                ambiguous=True,
                candidates=matches or connected,
                reason="ambiguous",
                message=f"Clarify which Google account to use for '{hint}'.",
            )

        bound_id = self.accounts.list_bindings().get(sid)
        if bound_id:
            acct = next((a for a in connected if a.account_id == bound_id), None)
            if acct:
                return AccountResolution(sid, account=acct, reason="service_binding")

        default_acct = next((a for a in connected if a.is_default), None)
        if default_acct:
            return AccountResolution(sid, account=default_acct, reason="default")

        if len(connected) == 1:
            return AccountResolution(sid, account=connected[0], reason="only_account")

        return AccountResolution(
            sid,
            ambiguous=True,
            candidates=connected,
            reason="ambiguous",
            message=f"Multiple Google accounts connected for {sid}; please specify which to use.",
        )

    async def get_access_token(self, account_id: str, required_scope: str | None = None) -> str:
        acct = next((a for a in self.list_accounts() if a.account_id == account_id), None)
        if not acct:
            raise OAuthError(f"Account '{account_id}' is not connected.")
        if required_scope and not acct.has_scope(required_scope):
            raise OAuthError(f"Account {acct.email} lacks required scope '{required_scope}'.")
        try:
            bundle = self.tokens.load(account_id)
        except SecretStorageError as exc:
            self._set_error(acct, str(exc))
            raise OAuthError(f"Could not decrypt tokens for {acct.email}.") from exc
        if not bundle or not bundle.access_token:
            self._set_error(acct, "Missing token bundle")
            raise OAuthError(f"No tokens found for {acct.email}.")
        if not bundle.is_expired():
            return bundle.access_token
        try:
            refreshed = await self.oauth.refresh_token(bundle.refresh_token)
            if not refreshed.scope:
                refreshed.scope = bundle.scope
            self.tokens.save(account_id, refreshed)
            self.accounts.upsert_account(
                acct.account_id,
                acct.email,
                acct.display_name,
                acct.label,
                acct.is_default,
                sorted(set((refreshed.scope or "").split())) or acct.granted_scopes,
                "connected",
                "",
            )
            return refreshed.access_token
        except Exception as exc:
            self._set_error(acct, str(exc))
            raise

    def _set_error(self, acct: GoogleAccount, message: str) -> None:
        self.accounts.upsert_account(
            acct.account_id,
            acct.email,
            acct.display_name,
            acct.label,
            acct.is_default,
            acct.granted_scopes,
            "needs_reauth",
            message[:200],
        )
