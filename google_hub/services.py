"""Read-only Google Calendar and Gmail REST service adapters for SPIDY.

Uses the official Google REST APIs via httpx and obtains valid short-lived
access tokens through GoogleAccountHub (never exposing tokens to callers or LLM).
"""

from __future__ import annotations

import base64
import datetime
from typing import Any, Dict, List, Optional

import httpx

from .hub import GoogleAccountHub


CALENDAR_READONLY_SCOPE = "https://www.googleapis.com/auth/calendar.readonly"
GMAIL_READONLY_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"


class GoogleCalendarService:
    """Read-only Google Calendar API v3 client."""

    BASE_URL = "https://www.googleapis.com/calendar/v3"

    def __init__(self, hub: GoogleAccountHub, timeout: float = 15.0):
        self.hub = hub
        self.timeout = timeout

    async def list_upcoming_events(
        self,
        account_hint: Optional[str] = None,
        days: int = 7,
        max_results: int = 10,
        calendar_id: str = "primary",
    ) -> Dict[str, Any]:
        resolution = self.hub.resolve_account("calendar", account_hint=account_hint)
        if resolution.ambiguous or not resolution.account:
            return {
                "success": False,
                "ambiguous": resolution.ambiguous,
                "reason": resolution.reason,
                "candidates": [c.to_public_dict() for c in resolution.candidates],
                "message": resolution.message,
                "events": [],
            }

        acct = resolution.account
        try:
            token = await self.hub.get_valid_access_token(
                acct.account_id,
                required_scope=CALENDAR_READONLY_SCOPE,
            )
        except Exception as exc:
            return {
                "success": False,
                "account": acct.to_public_dict(),
                "message": str(exc),
                "events": [],
            }

        now_utc = datetime.datetime.now(datetime.timezone.utc)
        time_min = now_utc.isoformat()
        time_max = (now_utc + datetime.timedelta(days=max(1, min(int(days), 90)))).isoformat()

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.get(
                f"{self.BASE_URL}/calendars/{calendar_id}/events",
                headers={"Authorization": f"Bearer {token}"},
                params={
                    "singleEvents": "true",
                    "orderBy": "startTime",
                    "timeMin": time_min,
                    "timeMax": time_max,
                    "maxResults": max(1, min(int(max_results), 50)),
                },
            )

        if resp.status_code != 200:
            return {
                "success": False,
                "account": acct.to_public_dict(),
                "message": f"Google Calendar API returned HTTP {resp.status_code}.",
                "events": [],
            }

        items = resp.json().get("items") or []
        events: List[Dict[str, Any]] = []
        for ev in items:
            start = ev.get("start") or {}
            end = ev.get("end") or {}
            events.append({
                "id": ev.get("id", ""),
                "title": ev.get("summary") or "(No title)",
                "start": start.get("dateTime") or start.get("date") or "",
                "end": end.get("dateTime") or end.get("date") or "",
                "location": ev.get("location") or "",
                "organizer": (ev.get("organizer") or {}).get("email", ""),
                "status": ev.get("status", ""),
                "html_link": ev.get("htmlLink", ""),
            })

        return {
            "success": True,
            "account": acct.to_public_dict(),
            "selection_reason": resolution.reason,
            "count": len(events),
            "events": events,
            "message": f"Found {len(events)} upcoming event(s) in {acct.email}.",
        }


class GmailService:
    """Read-only Gmail API v1 client."""

    BASE_URL = "https://gmail.googleapis.com/gmail/v1/users/me"

    def __init__(self, hub: GoogleAccountHub, timeout: float = 15.0):
        self.hub = hub
        self.timeout = timeout

    async def search_messages(
        self,
        query: str = "",
        account_hint: Optional[str] = None,
        max_results: int = 10,
    ) -> Dict[str, Any]:
        resolution = self.hub.resolve_account("gmail", account_hint=account_hint)
        if resolution.ambiguous or not resolution.account:
            return {
                "success": False,
                "ambiguous": resolution.ambiguous,
                "reason": resolution.reason,
                "candidates": [c.to_public_dict() for c in resolution.candidates],
                "message": resolution.message,
                "messages": [],
            }

        acct = resolution.account
        try:
            token = await self.hub.get_valid_access_token(
                acct.account_id,
                required_scope=GMAIL_READONLY_SCOPE,
            )
        except Exception as exc:
            return {
                "success": False,
                "account": acct.to_public_dict(),
                "message": str(exc),
                "messages": [],
            }

        headers = {"Authorization": f"Bearer {token}"}
        params: Dict[str, Any] = {"maxResults": max(1, min(int(max_results), 25))}
        if query and query.strip():
            params["q"] = query.strip()

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.get(f"{self.BASE_URL}/messages", headers=headers, params=params)
            if resp.status_code != 200:
                return {
                    "success": False,
                    "account": acct.to_public_dict(),
                    "message": f"Gmail API returned HTTP {resp.status_code}.",
                    "messages": [],
                }
            raw_msgs = resp.json().get("messages") or []
            summaries: List[Dict[str, Any]] = []
            for m in raw_msgs[: max(1, min(int(max_results), 15))]:
                mid = m.get("id")
                if not mid:
                    continue
                detail = await client.get(
                    f"{self.BASE_URL}/messages/{mid}",
                    headers=headers,
                    params={"format": "metadata", "metadataHeaders": ["From", "To", "Subject", "Date"]},
                )
                if detail.status_code != 200:
                    continue
                d = detail.json()
                hdrs = {
                    h.get("name", "").lower(): h.get("value", "")
                    for h in (d.get("payload") or {}).get("headers") or []
                }
                summaries.append({
                    "id": mid,
                    "thread_id": d.get("threadId", ""),
                    "subject": hdrs.get("subject", "(No subject)"),
                    "from": hdrs.get("from", ""),
                    "to": hdrs.get("to", ""),
                    "date": hdrs.get("date", ""),
                    "snippet": d.get("snippet", ""),
                    "labels": d.get("labelIds") or [],
                })

        return {
            "success": True,
            "account": acct.to_public_dict(),
            "selection_reason": resolution.reason,
            "count": len(summaries),
            "messages": summaries,
            "message": f"Found {len(summaries)} email(s) in {acct.email}.",
        }

    async def get_message_summary(
        self,
        message_id: str,
        account_hint: Optional[str] = None,
        max_chars: int = 2000,
    ) -> Dict[str, Any]:
        resolution = self.hub.resolve_account("gmail", account_hint=account_hint)
        if resolution.ambiguous or not resolution.account:
            return {
                "success": False,
                "ambiguous": resolution.ambiguous,
                "reason": resolution.reason,
                "candidates": [c.to_public_dict() for c in resolution.candidates],
                "message": resolution.message,
            }

        acct = resolution.account
        try:
            token = await self.hub.get_valid_access_token(
                acct.account_id,
                required_scope=GMAIL_READONLY_SCOPE,
            )
        except Exception as exc:
            return {"success": False, "account": acct.to_public_dict(), "message": str(exc)}

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.get(
                f"{self.BASE_URL}/messages/{message_id}",
                headers={"Authorization": f"Bearer {token}"},
                params={"format": "full"},
            )
        if resp.status_code != 200:
            return {
                "success": False,
                "account": acct.to_public_dict(),
                "message": f"Gmail API returned HTTP {resp.status_code}.",
            }
        data = resp.json()
        payload = data.get("payload") or {}
        hdrs = {h.get("name", "").lower(): h.get("value", "") for h in payload.get("headers") or []}
        body_text = _extract_plain_text(payload)[:max_chars]
        return {
            "success": True,
            "account": acct.to_public_dict(),
            "message_data": {
                "id": data.get("id", message_id),
                "subject": hdrs.get("subject", "(No subject)"),
                "from": hdrs.get("from", ""),
                "to": hdrs.get("to", ""),
                "date": hdrs.get("date", ""),
                "snippet": data.get("snippet", ""),
                "body_preview": body_text,
            },
            "message": f"Loaded email from {acct.email}.",
        }


def _extract_plain_text(payload: Dict[str, Any]) -> str:
    """Recursively extract decoded text/plain body from a Gmail message payload."""
    mime = str(payload.get("mimeType") or "")
    body = payload.get("body") or {}
    data_b64 = body.get("data")
    if mime == "text/plain" and data_b64:
        try:
            padded = data_b64 + "=" * (-len(data_b64) % 4)
            return base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8", errors="replace").strip()
        except Exception:
            return ""
    for part in payload.get("parts") or []:
        text = _extract_plain_text(part)
        if text:
            return text
    return ""
