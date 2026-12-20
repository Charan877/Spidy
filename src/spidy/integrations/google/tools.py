"""Register Google Hub tools with SPIDY's ToolRegistry."""

from __future__ import annotations

from spidy.tools.registry import RiskLevel, ToolRegistry, ToolResult, ToolSpec

from .hub import GoogleAccountHub
from .services import GmailService, GoogleCalendarService


def register_google_tools(registry: ToolRegistry, hub: GoogleAccountHub) -> None:
    cal = GoogleCalendarService(hub)
    gmail = GmailService(hub)

    def _list_accounts() -> ToolResult:
        st = hub.status()
        return ToolResult(tool_name="list_google_accounts", ok=True, verified=True, output=st)

    async def _upcoming_calendar(account: str = "", days: int = 7) -> ToolResult:
        out = await cal.list_upcoming_events(account_hint=account or None, days=days)
        return ToolResult(
            tool_name="get_upcoming_calendar_events",
            ok=bool(out.get("ok")),
            verified=bool(out.get("ok")),
            output=out,
            message=str(out.get("message", "")),
        )

    async def _search_gmail(
        query: str = "", account: str = "", max_results: int = 10
    ) -> ToolResult:
        out = await gmail.search_messages(
            query=query, account_hint=account or None, max_results=max_results
        )
        return ToolResult(
            tool_name="search_gmail_messages",
            ok=bool(out.get("ok")),
            verified=bool(out.get("ok")),
            output=out,
            message=str(out.get("message", "")),
        )

    registry.register(
        ToolSpec(
            "list_google_accounts",
            (
                "List connected Google accounts, bindings, "
                "and OAuth setup status (never exposes tokens)."
            ),
            {},
            risk=RiskLevel.LOW,
            handler=_list_accounts,
        )
    )
    registry.register(
        ToolSpec(
            "get_upcoming_calendar_events",
            "Read upcoming meetings from the connected Google Calendar (read-only).",
            {"account": {"type": "string"}, "days": {"type": "integer"}},
            risk=RiskLevel.LOW,
            handler=_upcoming_calendar,
        )
    )
    registry.register(
        ToolSpec(
            "search_gmail_messages",
            "Search emails in the connected Gmail account (read-only).",
            {
                "query": {"type": "string"},
                "account": {"type": "string"},
                "max_results": {"type": "integer"},
            },
            risk=RiskLevel.LOW,
            handler=_search_gmail,
        )
    )
