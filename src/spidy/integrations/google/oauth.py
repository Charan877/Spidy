"""Official Google OAuth 2.0 Desktop App flow (RFC 8252 loopback + PKCE S256)."""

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
from typing import Any

import httpx

from spidy.security.env_loader import is_placeholder, read_env_file

from .models import OAuthClientStatus, TokenBundle

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_REVOKE_URL = "https://oauth2.googleapis.com/revoke"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"


class OAuthError(RuntimeError):
    """Raised on OAuth configuration, CSRF state, or token exchange failures."""


def generate_pkce_pair() -> tuple[str, str]:
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode("ascii")
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
        .rstrip(b"=")
        .decode("ascii")
    )
    return verifier, challenge


class _CallbackServer(http.server.HTTPServer):
    allow_reuse_address = False

    def __init__(self, addr: tuple[str, int], expected_state: str) -> None:
        super().__init__(addr, _CallbackHandler)
        self.expected_state = expected_state
        self.auth_code: str | None = None
        self.oauth_error: str | None = None
        self.done = threading.Event()


class _CallbackHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return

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
        srv: _CallbackServer = self.server  # type: ignore[assignment]
        if not state or not secrets.compare_digest(state, srv.expected_state):
            srv.oauth_error = "OAuth state mismatch."
            status, body = 400, b"<h3>Sign-in failed</h3><p>State validation failed.</p>"
        elif err:
            srv.oauth_error = f"Authorization denied: {err}"
            status, body = 400, b"<h3>Sign-in cancelled</h3>"
        elif not code:
            srv.oauth_error = "Missing authorization code."
            status, body = 400, b"<h3>Sign-in failed</h3><p>No authorization code received.</p>"
        else:
            srv.auth_code = code
            status, body = (
                200,
                b"<h3>SPIDY Google Account Connected</h3><p>You may close this tab.</p>",
            )
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        srv.done.set()


class GoogleOAuthClient:
    def __init__(self, client_json_path: Path, env_file_path: Path, timeout: float = 15.0) -> None:
        self.client_json_path = Path(client_json_path)
        self.env_file_path = Path(env_file_path)
        self.timeout = timeout

    def _load_credentials(self) -> tuple[str | None, str | None, OAuthClientStatus]:
        if self.client_json_path.exists() and self.client_json_path.is_file():
            try:
                raw = json.loads(self.client_json_path.read_text(encoding="utf-8"))
                sec = raw.get("installed") or raw.get("web") or raw
                cid = str(sec.get("client_id") or "").strip()
                csec = str(sec.get("client_secret") or "").strip()
                if cid and not is_placeholder(cid):
                    return cid, csec, OAuthClientStatus(True, "client_json")
                return (
                    None,
                    None,
                    OAuthClientStatus(False, "invalid", ["Invalid client_id in JSON file."]),
                )
            except Exception as exc:
                return (
                    None,
                    None,
                    OAuthClientStatus(
                        False, "invalid", [f"Invalid OAuth JSON: {type(exc).__name__}"]
                    ),
                )

        env_id = (os.environ.get("GOOGLE_OAUTH_CLIENT_ID") or "").strip()
        env_sec = (os.environ.get("GOOGLE_OAUTH_CLIENT_SECRET") or "").strip()
        if env_id:
            if is_placeholder(env_id):
                return (
                    None,
                    None,
                    OAuthClientStatus(False, "invalid", ["Placeholder GOOGLE_OAUTH_CLIENT_ID."]),
                )
            return env_id, env_sec, OAuthClientStatus(True, "env")

        dot = read_env_file(self.env_file_path)
        fid = (dot.get("GOOGLE_OAUTH_CLIENT_ID") or "").strip()
        fsec = (dot.get("GOOGLE_OAUTH_CLIENT_SECRET") or "").strip()
        if fid:
            if is_placeholder(fid):
                return (
                    None,
                    None,
                    OAuthClientStatus(
                        False, "invalid", ["Placeholder GOOGLE_OAUTH_CLIENT_ID in .env."]
                    ),
                )
            return fid, fsec, OAuthClientStatus(True, "env_file")

        return (
            None,
            None,
            OAuthClientStatus(
                False,
                "missing",
                [
                    (
                    f"Save Desktop OAuth JSON to {self.client_json_path} "
                    "or set GOOGLE_OAUTH_CLIENT_ID in .env."
                )
                ],
            ),
        )

    def get_status(self) -> OAuthClientStatus:
        return self._load_credentials()[2]

    def _require(self) -> tuple[str, str]:
        cid, csec, st = self._load_credentials()
        if not cid:
            raise OAuthError(
                st.missing_items[0] if st.missing_items else "Google OAuth not configured."
            )
        return cid, csec or ""

    def build_auth_url(
        self, redirect_uri: str, scopes: list[str], state: str, challenge: str
    ) -> str:
        cid, _ = self._require()
        params = {
            "client_id": cid,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": " ".join(scopes),
            "access_type": "offline",
            "prompt": "consent select_account",
            "include_granted_scopes": "true",
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        return f"{GOOGLE_AUTH_URL}?{urllib.parse.urlencode(params)}"

    async def authorize_interactive(
        self,
        scopes: list[str],
        timeout_seconds: int = 180,
        open_browser: bool = True,
    ) -> tuple[TokenBundle, dict[str, str]]:
        self._require()
        verifier, challenge = generate_pkce_pair()
        state = secrets.token_urlsafe(24)
        srv = _CallbackServer(("127.0.0.1", 0), expected_state=state)
        port = srv.server_address[1]
        redirect_uri = f"http://127.0.0.1:{port}/callback"
        url = self.build_auth_url(redirect_uri, scopes, state, challenge)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            if open_browser:
                webbrowser.open(url, new=1, autoraise=True)
            done = await asyncio.to_thread(srv.done.wait, timeout_seconds)
            if not done:
                raise OAuthError(f"Sign-in timed out after {timeout_seconds}s.")
            if srv.oauth_error or not srv.auth_code:
                raise OAuthError(srv.oauth_error or "No authorization code received.")
            bundle = await self.exchange_code(srv.auth_code, redirect_uri, verifier)
            profile = await self.fetch_userinfo(bundle.access_token)
            return bundle, profile
        finally:
            srv.shutdown()
            srv.server_close()

    async def exchange_code(self, code: str, redirect_uri: str, code_verifier: str) -> TokenBundle:
        cid, csec = self._require()
        data = {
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
        p = resp.json()
        return TokenBundle(
            access_token=str(p.get("access_token") or ""),
            refresh_token=str(p.get("refresh_token") or ""),
            scope=str(p.get("scope") or ""),
            expires_at=time.time() + float(p.get("expires_in") or 3600.0),
        )

    async def refresh_token(self, refresh_token: str) -> TokenBundle:
        if not refresh_token:
            raise OAuthError("Missing refresh token; reconnect account.")
        cid, csec = self._require()
        data = {"client_id": cid, "grant_type": "refresh_token", "refresh_token": refresh_token}
        if csec:
            data["client_secret"] = csec
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(GOOGLE_TOKEN_URL, data=data)
        if resp.status_code != 200:
            raise OAuthError(f"Token refresh failed (HTTP {resp.status_code}).")
        p = resp.json()
        return TokenBundle(
            access_token=str(p.get("access_token") or ""),
            refresh_token=str(p.get("refresh_token") or refresh_token),
            scope=str(p.get("scope") or ""),
            expires_at=time.time() + float(p.get("expires_in") or 3600.0),
        )

    async def fetch_userinfo(self, access_token: str) -> dict[str, str]:
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.get(
                GOOGLE_USERINFO_URL, headers={"Authorization": f"Bearer {access_token}"}
            )
        if resp.status_code != 200:
            raise OAuthError(f"Profile lookup failed (HTTP {resp.status_code}).")
        d = resp.json()
        return {
            "sub": str(d.get("sub") or ""),
            "email": str(d.get("email") or ""),
            "name": str(d.get("name") or ""),
        }

    async def revoke(self, token: str) -> bool:
        if not token:
            return False
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                r = await client.post(GOOGLE_REVOKE_URL, data={"token": token})
            return r.status_code == 200
        except Exception:
            return False
