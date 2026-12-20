"""Read-only Google Calendar API v3 and Gmail API v1 clients."""

from __future__ import annotations

import datetime
from typing import Any

import httpx

from .hub import GoogleAccountHub

CALENDAR_READONLY_SCOPE = "https://www.googleapis.com/auth/calendar.readonly"
GMAIL_READONLY_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"


class GoogleCalendarService:
    BASE_URL = "https://www.googleapis.com/calendar/v3"

    def __init__(self, hub: GoogleAccountHub, timeout: float = 15.0) -> None:
        self.hub = hub
        self.timeout = timeout

    async def list_upcoming_events(
        self,
        account_hint: str | None = None,
        days: int = 7,
        max_results: int = 10,
    ) -> dict[str, Any]:
        res = self.hub.resolve_account("calendar", hint=account_hint)
        if res.ambiguous or not res.account:
            return {"ok": False, "ambiguous": res.ambiguous, "message": res.message, "events": []}
        try:
            token = await self.hub.get_access_token(res.account.account_id, CALENDAR_READONLY_SCOPE)
        except Exception as exc:
            return {"ok": False, "message": str(exc), "events": []}

        now = datetime.datetime.now(datetime.UTC)
        params = {
            "singleEvents": "true",
            "orderBy": "startTime",
            "timeMin": now.isoformat(),
            "timeMax": (now + datetime.timedelta(days=max(1, min(days, 90)))).isoformat(),
            "maxResults": max(1, min(max_results, 50)),
        }
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.get(
                f"{self.BASE_URL}/calendars/primary/events",
                headers={"Authorization": f"Bearer {token}"},
                params=params,
            )
        if resp.status_code != 200:
            return {
                "ok": False,
                "message": f"Calendar API returned HTTP {resp.status_code}.",
                "events": [],
            }
        events: list[dict[str, str]] = []
        for ev in resp.json().get("items") or []:
            events.append(
                {
                    "id": ev.get("id", ""),
                    "title": ev.get("summary") or "(No title)",
                    "start": (ev.get("start") or {}).get("dateTime")
                    or (ev.get("start") or {}).get("date")
                    or "",
                    "end": (ev.get("end") or {}).get("dateTime")
                    or (ev.get("end") or {}).get("date")
                    or "",
                }
            )
        return {
            "ok": True,
            "account": res.account.to_public_dict(),
            "events": events,
            "count": len(events),
        }


class GmailService:
    BASE_URL = "https://gmail.googleapis.com/gmail/v1/users/me"

    def __init__(self, hub: GoogleAccountHub, timeout: float = 15.0) -> None:
        self.hub = hub
        self.timeout = timeout

    async def search_messages(
        self,
        query: str = "",
        account_hint: str | None = None,
        max_results: int = 10,
    ) -> dict[str, Any]:
        res = self.hub.resolve_account("gmail", hint=account_hint)
        if res.ambiguous or not res.account:
            return {"ok": False, "ambiguous": res.ambiguous, "message": res.message, "messages": []}
        try:
            token = await self.hub.get_access_token(res.account.account_id, GMAIL_READONLY_SCOPE)
        except Exception as exc:
            return {"ok": False, "message": str(exc), "messages": []}

        headers = {"Authorization": f"Bearer {token}"}
        params: dict[str, Any] = {"maxResults": max(1, min(max_results, 25))}
        if query.strip():
            params["q"] = query.strip()

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.get(f"{self.BASE_URL}/messages", headers=headers, params=params)
            if resp.status_code != 200:
                return {
                    "ok": False,
                    "message": f"Gmail API returned HTTP {resp.status_code}.",
                    "messages": [],
                }
            messages: list[dict[str, str]] = []
            for item in (resp.json().get("messages") or [])[:max_results]:
                mid = item.get("id")
                if not mid:
                    continue
                detail = await client.get(
                    f"{self.BASE_URL}/messages/{mid}",
                    headers=headers,
                    params={"format": "metadata", "metadataHeaders": ["From", "Subject", "Date"]},
                )
                if detail.status_code != 200:
                    continue
                d = detail.json()
                hdrs = {
                    h.get("name", "").lower(): h.get("value", "")
                    for h in (d.get("payload") or {}).get("headers") or []
                }
                messages.append(
                    {
                        "id": mid,
                        "subject": hdrs.get("subject", "(No subject)"),
                        "from": hdrs.get("from", ""),
                        "date": hdrs.get("date", ""),
                        "snippet": d.get("snippet", ""),
                    }
                )
        return {
            "ok": True,
            "account": res.account.to_public_dict(),
            "messages": messages,
            "count": len(messages),
        }
