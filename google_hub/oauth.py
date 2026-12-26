"""Official Google OAuth 2.0 Desktop App Flow (RFC 8252 + RFC 7636 PKCE).

Uses loopback HTTP (http://127.0.0.1:<ephemeral_port>/callback), S256 PKCE,
CSRF state validation, automatic refresh handling, and token revocation.
Does not invent credentials and never logs or returns secret values.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import http.server
import json
import os
import secrets
import threading
import time
import urllib.parse
import webbrowser
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx

from .models import OAuthClientStatus, TokenBundle


GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_REVOKE_URL = "https://oauth2.googleapis.com/revoke"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"

DEFAULT_CLIENT_JSON_PATH = (
    Path(__file__).resolve().parent.parent / "credentials" / "google_oauth_client.json"
)
DEFAULT_ENV_PATH = Path(__file__).resolve().parent.parent / ".env"


class OAuthError(RuntimeError):
    """Raised on OAuth configuration, state validation, or token exchange failures."""


def generate_pkce_pair() -> Tuple[str, str]:
    """Generate RFC 7636 PKCE (code_verifier, code_challenge S256)."""
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode("ascii")
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def _read_env_file_vars(env_path: Path) -> Dict[str, str]:
    """Safely parse KEY=VALUE pairs from a .env file without mutating os.environ or logging values."""
    out: Dict[str, str] = {}
    if not env_path.exists() or not env_path.is_file():
        return out
    try:
        for line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, v = s.split("=", 1)
            key = k.strip()
            val = v.strip().strip('"').strip("'")
            if key and val:
                out[key] = val
    except Exception:
        return {}
    return out


def _is_placeholder(val: str) -> bool:
    low = val.strip().lower()
    return (
        not low
        or low.startswith("your_")
        or low.startswith("replace_")
        or low in ("changeme", "placeholder", "none", "null")
    )


def _load_client_config(
    client_json_path: Optional[Path] = None,
    env_file_path: Optional[Path] = None,
) -> Tuple[Optional[str], Optional[str], OAuthClientStatus]:
    """Load Google OAuth Desktop client_id and optional client_secret without exposing them."""
    path = Path(client_json_path) if client_json_path else DEFAULT_CLIENT_JSON_PATH
    env_path = Path(env_file_path) if env_file_path else DEFAULT_ENV_PATH

    if path.exists() and path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            section = raw.get("installed") or raw.get("web") or raw
            cid = str(section.get("client_id") or "").strip()
            csec = str(section.get("client_secret") or "").strip()
            if cid and not _is_placeholder(cid):
                return cid, csec, OAuthClientStatus(
                    configured=True,
                    source="client_json",
                    client_json_path=str(path),
                )
            return None, None, OAuthClientStatus(
                configured=False,
                source="invalid",
                client_json_path=str(path),
                missing_items=[f"{path.name} does not contain a valid client_id."],
            )
        except Exception as exc:
            return None, None, OAuthClientStatus(
                configured=False,
                source="missing",
                client_json_path=str(path),
                missing_items=[f"Invalid JSON in {path.name}: {type(exc).__name__}"],
            )

    env_id = (os.environ.get("GOOGLE_OAUTH_CLIENT_ID") or "").strip()
    env_secret = (os.environ.get("GOOGLE_OAUTH_CLIENT_SECRET") or "").strip()
    if env_id:
        if _is_placeholder(env_id):
            return None, None, OAuthClientStatus(
                configured=False,
                source="invalid",
                client_json_path=str(path),
                missing_items=["GOOGLE_OAUTH_CLIENT_ID in environment appears to be a placeholder value."],
            )
        return env_id, env_secret, OAuthClientStatus(
            configured=True,
            source="env",
            client_json_path=str(path),
        )

    dotenv_vars = _read_env_file_vars(env_path)
    file_id = (dotenv_vars.get("GOOGLE_OAUTH_CLIENT_ID") or "").strip()
    file_secret = (dotenv_vars.get("GOOGLE_OAUTH_CLIENT_SECRET") or "").strip()
    if file_id:
        if _is_placeholder(file_id):
            return None, None, OAuthClientStatus(
                configured=False,
                source="invalid",
                client_json_path=str(path),
                missing_items=[f"GOOGLE_OAUTH_CLIENT_ID in {env_path.name} appears to be a placeholder value."],
            )
        return file_id, file_secret, OAuthClientStatus(
            configured=True,
            source="env_file",
            client_json_path=str(path),
        )

    return None, None, OAuthClientStatus(
        configured=False,
        source="missing",
        client_json_path=str(path),
        missing_items=[
            f"Place Desktop App OAuth client JSON at {path} OR set GOOGLE_OAUTH_CLIENT_ID (and optional GOOGLE_OAUTH_CLIENT_SECRET) in .env."
        ],
    )


class _LoopbackCallbackServer(http.server.HTTPServer):
    allow_reuse_address = False

    def __init__(self, server_address, handler_class, expected_state: str):
        super().__init__(server_address, handler_class)
        self.expected_state = expected_state
        self.auth_code: Optional[str] = None
        self.oauth_error: Optional[str] = None
        self.done_event = threading.Event()


class _CallbackHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return  # Keep callback URL/code out of console logs

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path != "/callback":
            self.send_response(404)
            self.end_headers()
            return
        qs = urllib.parse.parse_qs(parsed.query)
        state = (qs.get("state") or [""])[0]
        err = (qs.get("error") or [""])[0]
        code = (qs.get("code") or [""])[0]
        srv: _LoopbackCallbackServer = self.server  # type: ignore[assignment]

        if not state or not secrets.compare_digest(state, srv.expected_state):
            srv.oauth_error = "OAuth state mismatch (possible CSRF attempt)."
            body = b"<html><body><h3>SPIDY Google Sign-In failed</h3><p>State validation failed. You can close this window.</p></body></html>"
            self.send_response(400)
        elif err:
            srv.oauth_error = f"Google authorization denied: {err}"
            body = f"<html><body><h3>SPIDY Google Sign-In cancelled</h3><p>{err}</p></body></html>".encode("utf-8")
            self.send_response(400)
        elif not code:
            srv.oauth_error = "Authorization callback did not contain a code."
            body = b"<html><body><h3>SPIDY Google Sign-In failed</h3><p>No authorization code received.</p></body></html>"
            self.send_response(400)
        else:
            srv.auth_code = code
            body = b"<html><body><h3>SPIDY Google Account Connected</h3><p>You can close this browser tab and return to SPIDY.</p></body></html>"
            self.send_response(200)

        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        srv.done_event.set()


class GoogleOAuthClient:
    """Handles official Google OAuth 2.0 desktop authorization, refresh, and revocation."""

    def __init__(
        self,
        client_json_path: Optional[Path] = None,
        timeout: float = 15.0,
        env_file_path: Optional[Path] = None,
    ):
        self.client_json_path = Path(client_json_path) if client_json_path else DEFAULT_CLIENT_JSON_PATH
        self.env_file_path = Path(env_file_path) if env_file_path else DEFAULT_ENV_PATH
        self.timeout = timeout

    def get_status(self) -> OAuthClientStatus:
        _, _, status = _load_client_config(self.client_json_path, self.env_file_path)
        return status

    def _require_client(self) -> Tuple[str, str]:
        cid, csec, status = _load_client_config(self.client_json_path, self.env_file_path)
        if not cid:
            msg = status.missing_items[0] if status.missing_items else "Google OAuth client is not configured."
            raise OAuthError(msg)
        return cid, csec or ""

    def build_authorization_url(
        self,
        redirect_uri: str,
        scopes: List[str],
        state: str,
        code_challenge: str,
        login_hint: Optional[str] = None,
    ) -> str:
        cid, _ = self._require_client()
        params: Dict[str, str] = {
            "client_id": cid,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": " ".join(scopes),
            "access_type": "offline",
            "prompt": "consent select_account",
            "include_granted_scopes": "true",
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        }
        if login_hint:
            params["login_hint"] = login_hint
        return f"{GOOGLE_AUTH_URL}?{urllib.parse.urlencode(params)}"

    async def authorize_interactive(
        self,
        scopes: List[str],
        timeout_seconds: int = 180,
        open_browser: bool = True,
        login_hint: Optional[str] = None,
    ) -> Tuple[TokenBundle, Dict[str, Any]]:
        """Run loopback OAuth 2.0 PKCE flow in the user's system browser."""
        self._require_client()
        verifier, challenge = generate_pkce_pair()
        state = secrets.token_urlsafe(24)

        server = _LoopbackCallbackServer(("127.0.0.1", 0), _CallbackHandler, expected_state=state)
        port = server.server_address[1]
        redirect_uri = f"http://127.0.0.1:{port}/callback"
        auth_url = self.build_authorization_url(
            redirect_uri=redirect_uri,
            scopes=scopes,
            state=state,
            code_challenge=challenge,
            login_hint=login_hint,
        )

        srv_thread = threading.Thread(target=server.serve_forever, daemon=True)
        srv_thread.start()
        try:
            if open_browser:
                webbrowser.open(auth_url, new=1, autoraise=True)
            finished = await asyncio.to_thread(server.done_event.wait, timeout_seconds)
            if not finished:
                raise OAuthError(f"Google sign-in timed out after {timeout_seconds}s.")
            if server.oauth_error:
                raise OAuthError(server.oauth_error)
            if not server.auth_code:
                raise OAuthError("No authorization code was received from Google.")
            bundle = await self.exchange_code(
                code=server.auth_code,
                redirect_uri=redirect_uri,
                code_verifier=verifier,
            )
            profile = await self.fetch_userinfo(bundle.access_token)
            return bundle, profile
        finally:
            server.shutdown()
            server.server_close()

    async def exchange_code(
        self,
        code: str,
        redirect_uri: str,
        code_verifier: str,
    ) -> TokenBundle:
        cid, csec = self._require_client()
        data: Dict[str, str] = {
            "client_id": cid,
            "code": code,
            "code_verifier": code_verifier,
            "grant_type": "authorization_code",
            "redirect_uri": redirect_uri,
        }
        if csec:
            data["client_secret"] = csec

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(GOOGLE_TOKEN_URL, data=data)
        if resp.status_code != 200:
            raise OAuthError(f"Token exchange failed (HTTP {resp.status_code}).")
        payload = resp.json()
        expires_in = float(payload.get("expires_in") or 3600.0)
        return TokenBundle(
            access_token=str(payload.get("access_token") or ""),
            refresh_token=str(payload.get("refresh_token") or ""),
            token_type=str(payload.get("token_type") or "Bearer"),
            scope=str(payload.get("scope") or ""),
            expires_at=time.time() + expires_in,
        )

    async def refresh_access_token(self, refresh_token: str) -> TokenBundle:
        if not refresh_token:
            raise OAuthError("No refresh token available. Account requires re-authentication.")
        cid, csec = self._require_client()
        data: Dict[str, str] = {
            "client_id": cid,
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
        }
        if csec:
            data["client_secret"] = csec

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(GOOGLE_TOKEN_URL, data=data)
        if resp.status_code != 200:
            raise OAuthError(f"Token refresh failed (HTTP {resp.status_code}). Re-authentication may be required.")
        payload = resp.json()
        expires_in = float(payload.get("expires_in") or 3600.0)
        return TokenBundle(
            access_token=str(payload.get("access_token") or ""),
            refresh_token=str(payload.get("refresh_token") or refresh_token),
            token_type=str(payload.get("token_type") or "Bearer"),
            scope=str(payload.get("scope") or ""),
            expires_at=time.time() + expires_in,
        )

    async def fetch_userinfo(self, access_token: str) -> Dict[str, Any]:
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.get(
                GOOGLE_USERINFO_URL,
                headers={"Authorization": f"Bearer {access_token}"},
            )
        if resp.status_code != 200:
            raise OAuthError(f"Failed to fetch Google account profile (HTTP {resp.status_code}).")
        data = resp.json()
        return {
            "sub": str(data.get("sub") or ""),
            "email": str(data.get("email") or ""),
            "name": str(data.get("name") or data.get("email") or ""),
        }

    async def revoke_token(self, token: str) -> bool:
        if not token:
            return False
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(GOOGLE_REVOKE_URL, data={"token": token})
            return resp.status_code == 200
        except Exception:
            return False
