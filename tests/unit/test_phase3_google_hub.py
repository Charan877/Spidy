"""Phase 3 Google Multi-Account Hub behavioral tests."""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from spidy.integrations.google import (
    GOOGLE_SERVICES_CATALOG,
    DPAPITokenStore,
    GoogleAccountHub,
    GoogleOAuthClient,
    OAuthError,
    TokenBundle,
    register_google_tools,
)
from spidy.integrations.google.oauth import generate_pkce_pair
from spidy.persistence import AccountRepository, Database
from spidy.tools import ToolRegistry


def _make_hub(tmp_path: Path, env_path: Path | None = None) -> GoogleAccountHub:
    db = Database(tmp_path / "spidy.db")
    db.initialize()
    return GoogleAccountHub(
        accounts=AccountRepository(db),
        tokens=DPAPITokenStore(tmp_path / "tokens"),
        oauth=GoogleOAuthClient(
            client_json_path=tmp_path / "missing_client.json",
            env_file_path=env_path or (tmp_path / "missing.env"),
        ),
    )


@pytest.mark.skipif(sys.platform != "win32", reason="Windows DPAPI test")
def test_dpapi_tokens_isolated_from_sqlite(tmp_path: Path):
    hub = _make_hub(tmp_path)
    access = "ya29.super-secret-access-token-XYZ"
    refresh = "1//0g-super-secret-refresh-token-ABC"
    hub.register_with_tokens(
        "sub-1",
        "alice@example.com",
        "Alice",
        TokenBundle(
            access,
            refresh,
            "openid https://www.googleapis.com/auth/gmail.readonly",
            time.time() + 3600,
        ),
        label="personal",
    )
    assert access.encode() not in (tmp_path / "tokens" / "sub-1.dpapi").read_bytes()
    assert access.encode() not in (tmp_path / "spidy.db").read_bytes()
    assert refresh.encode() not in (tmp_path / "spidy.db").read_bytes()
    assert access not in json.dumps(hub.status())
    loaded = hub.tokens.load("sub-1")
    assert loaded is not None and loaded.access_token == access


@pytest.mark.skipif(sys.platform != "win32", reason="Windows DPAPI test")
def test_multi_account_resolution_and_disconnect(tmp_path: Path):
    hub = _make_hub(tmp_path)
    b = TokenBundle("t1", "r1", "openid", time.time() + 3600)
    hub.register_with_tokens(
        "u1", "personal@example.com", "P", b, label="personal", set_default=False
    )
    hub.register_with_tokens("u2", "work@example.com", "W", b, label="work", set_default=False)

    assert hub.resolve_account("gmail").ambiguous is True
    assert hub.resolve_account("gmail", hint="work").account.email == "work@example.com"
    assert hub.bind_service("gmail", "u2") is True
    assert hub.set_default("u1") is True
    assert hub.resolve_account("gmail").account.email == "work@example.com"
    assert hub.resolve_account("calendar").account.email == "personal@example.com"

    with patch.object(hub.oauth, "revoke", new=AsyncMock(return_value=True)):
        res = asyncio.run(hub.disconnect("u2", revoke=True))
    assert res["removed"] is True and res["tokens_deleted"] is True and res["revoked"] is True
    assert hub.tokens.exists("u2") is False


def test_dotenv_detection_pkce_and_tools(tmp_path: Path):
    v, c = generate_pkce_pair()
    assert len(v) >= 43 and len(c) >= 43 and v != c

    env_ok = tmp_path / "ok.env"
    env_ok.write_text(
        "GOOGLE_OAUTH_CLIENT_ID=123-abc.apps.googleusercontent.com\nGOOGLE_OAUTH_CLIENT_SECRET=GOCSPX-fake\n"
    )
    hub_ok = _make_hub(tmp_path, env_path=env_ok)
    with patch.dict("os.environ", {}, clear=False):
        import os

        os.environ.pop("GOOGLE_OAUTH_CLIENT_ID", None)
        assert hub_ok.oauth.get_status().configured is True
        assert hub_ok.oauth.get_status().source == "env_file"

    hub_missing = _make_hub(tmp_path)
    with patch.dict("os.environ", {}, clear=False):
        import os

        os.environ.pop("GOOGLE_OAUTH_CLIENT_ID", None)
        with pytest.raises(OAuthError):
            hub_missing.oauth.build_auth_url("http://127.0.0.1:9000/callback", ["openid"], "s", c)

    reg = ToolRegistry()
    register_google_tools(reg, hub_missing)
    assert "list_google_accounts" in reg.names()
    assert "get_upcoming_calendar_events" in reg.names()
    assert "search_gmail_messages" in reg.names()
    assert GOOGLE_SERVICES_CATALOG["keep"].status == "restricted"
    assert GOOGLE_SERVICES_CATALOG["photos"].status == "restricted"
