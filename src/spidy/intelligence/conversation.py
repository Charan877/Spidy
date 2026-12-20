"""Contextual conversation engine coordinating LLM router, memory, tools, and events."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from spidy.core.events import EventBus
from spidy.core.state import AppState, CompanionMood
from spidy.memory.service import MemoryRejectedError, MemoryService
from spidy.persistence.conversation_repo import ConversationRepository
from spidy.security.redaction import redact_secrets
from spidy.tools.registry import ToolRegistry, ToolResult

from .intent import classify_intent
from .providers import LLMResponse, ProviderRouter

SYSTEM_PROMPT_BASE = (
    "You are SPIDY, a concise, helpful, honest native Windows desktop AI companion. "
    "Never claim an action or tool succeeded unless its verified result confirms it. "
    "If a provider or tool fails, explain the failure plainly."
)


@dataclass(frozen=True)
class ConversationTurnResult:
    ok: bool
    reply: str
    provider: str = ""
    model: str = ""
    intent: str = "chat"
    tools_used: list[ToolResult] = field(default_factory=list)
    error: str = ""
    cancelled: bool = False


class ConversationEngine:
    """Runs bounded tool-calling turns with persistent memory, history, and state transitions."""

    def __init__(
        self,
        router: ProviderRouter,
        memory: MemoryService,
        tools: ToolRegistry,
        event_bus: EventBus | None = None,
        state: AppState | None = None,
        history_repo: ConversationRepository | None = None,
        max_tool_steps: int = 5,
    ) -> None:
        self.router = router
        self.memory = memory
        self.tools = tools
        self.event_bus = event_bus or EventBus()
        self.state = state or AppState()
        self.history_repo = history_repo
        self.max_tool_steps = max_tool_steps
        self._history: list[dict[str, Any]] = []

    def load_history(self, session_id: str = "default", limit: int = 20) -> list[dict[str, Any]]:
        """Hydrate in-memory context from persisted conversation messages."""
        if self.history_repo is None:
            return list(self._history)
        rows = self.history_repo.list_recent(session_id=session_id, limit=limit)
        self._history = [{"role": r["role"], "content": r["content"]} for r in rows]
        return rows

    def clear_history(self, session_id: str = "default") -> None:
        self._history.clear()
        if self.history_repo is not None:
            self.history_repo.clear(session_id=session_id)

    async def respond(
        self,
        user_text: str,
        session_id: str = "default",
        cancel_check: Callable[[], bool] | None = None,
    ) -> ConversationTurnResult:
        text = (user_text or "").strip()
        if not text:
            return ConversationTurnResult(ok=False, reply="", error="Empty message.")

        if cancel_check and cancel_check():
            self._set_mood(CompanionMood.IDLE, "cancelled")
            return ConversationTurnResult(ok=False, reply="", error="Cancelled.", cancelled=True)

        intent = classify_intent(text)
        self._set_mood(CompanionMood.THINKING, intent.kind.value)

        system_parts = [SYSTEM_PROMPT_BASE]
        if intent.needs_memory_context:
            mem_block = self.memory.build_context_block(query=text)
            if mem_block:
                system_parts.append(mem_block)

        messages: list[dict[str, Any]] = [{"role": "system", "content": "\n\n".join(system_parts)}]
        messages.extend(self._history[-10:])
        messages.append({"role": "user", "content": text})

        tool_schemas = self.tools.schemas() if intent.needs_tools else None
        tools_used: list[ToolResult] = []
        seen_calls: set[str] = set()
        last_resp = LLMResponse(ok=False, error="No response generated.")

        for _step in range(self.max_tool_steps):
            if cancel_check and cancel_check():
                self._set_mood(CompanionMood.IDLE, "cancelled")
                return ConversationTurnResult(
                    ok=False,
                    reply="",
                    intent=intent.kind.value,
                    tools_used=tools_used,
                    error="Cancelled.",
                    cancelled=True,
                )

            last_resp = await self.router.generate(messages=messages, tools=tool_schemas)
            if not last_resp.ok or not last_resp.tool_calls:
                break

            self._set_mood(CompanionMood.WORKING, "executing_tools")
            assistant_msg: dict[str, Any] = {
                "role": "assistant",
                "content": last_resp.text or "",
                "tool_calls": [
                    {
                        "id": tc.call_id or f"call_{i}",
                        "type": "function",
                        "function": {"name": tc.name, "arguments": json.dumps(tc.arguments)},
                    }
                    for i, tc in enumerate(last_resp.tool_calls)
                ],
            }
            messages.append(assistant_msg)

            for i, tc in enumerate(last_resp.tool_calls):
                if cancel_check and cancel_check():
                    self._set_mood(CompanionMood.IDLE, "cancelled")
                    return ConversationTurnResult(
                        ok=False,
                        reply="",
                        intent=intent.kind.value,
                        tools_used=tools_used,
                        error="Cancelled.",
                        cancelled=True,
                    )
                sig = f"{tc.name}:{json.dumps(tc.arguments, sort_keys=True)}"
                if sig in seen_calls:
                    result = ToolResult(
                        tool_name=tc.name,
                        ok=False,
                        attempted=False,
                        verified=False,
                        error="Duplicate tool call blocked by loop guard.",
                    )
                else:
                    seen_calls.add(sig)
                    result = await self.tools.execute(tc.name, tc.arguments)
                tools_used.append(result)
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.call_id or f"call_{i}",
                        "content": json.dumps(
                            {
                                "ok": result.ok,
                                "verified": result.verified,
                                "denied": result.denied,
                                "message": result.message,
                                "output": result.output,
                                "error": result.error,
                            },
                            default=str,
                        ),
                    }
                )

        if not last_resp.ok:
            self._set_mood(CompanionMood.ALERT, "provider_error")
            return ConversationTurnResult(
                ok=False,
                reply=last_resp.error or "I couldn't reach any AI provider right now.",
                provider=last_resp.provider,
                model=last_resp.model,
                intent=intent.kind.value,
                tools_used=tools_used,
                error=last_resp.error,
            )

        reply = last_resp.text or (tools_used[-1].message if tools_used else "")
        safe_user = redact_secrets(text)
        safe_reply = redact_secrets(reply)
        self._history.append({"role": "user", "content": safe_user})
        self._history.append({"role": "assistant", "content": safe_reply})

        if self.history_repo is not None:
            self.history_repo.append("user", safe_user, session_id=session_id)
            self.history_repo.append(
                "assistant",
                safe_reply,
                session_id=session_id,
                provider=last_resp.provider,
                model=last_resp.model,
            )

        try:
            self.memory.record_event(
                content=f"User: {text[:160]} | SPIDY: {reply[:160]}",
                kind="discussion",
                source_session=session_id,
            )
        except MemoryRejectedError:
            pass

        self._set_mood(CompanionMood.IDLE, "completed")
        return ConversationTurnResult(
            ok=True,
            reply=reply,
            provider=last_resp.provider,
            model=last_resp.model,
            intent=intent.kind.value,
            tools_used=tools_used,
        )

    def _set_mood(self, mood: CompanionMood, reason: str) -> None:
        self.state.update(mood=mood)
        self.event_bus.publish("companion.mood", {"mood": mood.value, "reason": reason})
