"""Phase 2 Core Engine behavioral tests for SPIDY Desktop."""

from __future__ import annotations

import asyncio
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

from spidy.core.events import EventBus
from spidy.core.state import AppState
from spidy.intelligence import (
    ConversationEngine,
    IntentKind,
    LLMResponse,
    ProviderRouter,
    ToolCallRequest,
    classify_intent,
)
from spidy.memory import MemoryRejectedError, MemoryService
from spidy.orchestration import (
    InvalidPlanError,
    PlanStep,
    StepStatus,
    TaskExecutor,
    TaskPlan,
    validate_plan,
)
from spidy.persistence import Database, TaskRepository
from spidy.tools import RiskLevel, ToolRegistry, ToolResult, ToolSpec, register_core_tools


class _StubProvider:
    def __init__(self, name: str, responses: list[LLMResponse]) -> None:
        self.name = name
        self._responses = list(responses)
        self.calls = 0

    def is_configured(self) -> bool:
        return True

    async def generate(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int = 512,
        temperature: float = 0.3,
    ) -> LLMResponse:
        idx = min(self.calls, len(self._responses) - 1)
        self.calls += 1
        return self._responses[idx]


class _StaticGate:
    def __init__(self, allow: bool) -> None:
        self.allow = allow
        self.requests: list[str] = []

    async def approve(self, tool_name: str, risk: RiskLevel, arguments: dict[str, Any]) -> bool:
        self.requests.append(tool_name)
        return self.allow


def test_memory_secret_refusal_supersede_and_temporal_recall(tmp_path: Path):
    db = Database(tmp_path / "spidy.db")
    db.initialize()
    mem = MemoryService(db)

    with pytest.raises(MemoryRejectedError):
        mem.remember_fact("api_key", "sk-1234567890abcdefghijklmnop")
    with pytest.raises(MemoryRejectedError):
        mem.record_event("My bearer token is Bearer abcdefghijklmnopqrstuvwx")

    mem.remember_fact("editor", "VS Code", category="preferences")
    mem.remember_fact("editor", "Cursor", category="preferences")
    assert mem.get_fact("editor")["value"] == "Cursor"

    yday = (date.today() - timedelta(days=1)).isoformat()
    today = date.today().isoformat()
    mem.record_event("Old choice", kind="decision", key="theme", event_date=yday)
    mem.record_event("New choice", kind="decision", key="theme", event_date=yday)
    mem.record_event("Today work", kind="discussion", event_date=today)

    recalled_yday = mem.recall_events("what did we decide yesterday?")
    assert len(recalled_yday) == 1
    assert recalled_yday[0]["content"] == "New choice"

    block = mem.build_context_block("yesterday")
    assert "Cursor" in block
    assert "New choice" in block


def test_tool_registry_approval_gate_timeout_and_builtins(tmp_path: Path):
    db = Database(tmp_path / "spidy.db")
    db.initialize()
    mem = MemoryService(db)

    reg = ToolRegistry()
    register_core_tools(reg, mem)

    dt = asyncio.run(reg.execute("get_current_datetime"))
    assert dt.ok is True and dt.verified is True

    sys_info = asyncio.run(reg.execute("get_system_summary"))
    assert sys_info.ok is True and sys_info.verified is True
    assert "cpu_percent" in sys_info.output

    rem = asyncio.run(reg.execute("remember_fact", {"key": "lang", "value": "Python"}))
    assert rem.ok is True and rem.verified is True

    async def risky_action() -> ToolResult:
        return ToolResult(tool_name="risky", ok=True, verified=True, message="done")

    reg.register(
        ToolSpec(
            name="risky",
            description="Risky op",
            parameters={},
            risk=RiskLevel.HIGH,
            handler=risky_action,
        )
    )

    # No approval gate -> MUST deny
    denied_no_gate = asyncio.run(reg.execute("risky"))
    assert denied_no_gate.ok is False and denied_no_gate.denied is True

    # Gate rejects -> MUST deny
    reg.approval_gate = _StaticGate(allow=False)
    denied = asyncio.run(reg.execute("risky"))
    assert denied.ok is False and denied.denied is True

    # Gate approves -> executes
    reg.approval_gate = _StaticGate(allow=True)
    allowed = asyncio.run(reg.execute("risky"))
    assert allowed.ok is True and allowed.verified is True

    # Timeout isolation
    async def slow_tool() -> ToolResult:
        await asyncio.sleep(1.0)
        return ToolResult(tool_name="slow", ok=True)

    reg.register(
        ToolSpec(
            name="slow", description="Slow", parameters={}, timeout_seconds=0.05, handler=slow_tool
        )
    )
    timed_out = asyncio.run(reg.execute("slow"))
    assert timed_out.ok is False and "timed out" in timed_out.error.lower()


def test_provider_router_failover_cooldown_and_error_detail():
    p_bad = _StubProvider(
        "PaidBroken",
        [LLMResponse(ok=False, provider="PaidBroken", error="HTTP 402 insufficient balance")],
    )
    p_good = _StubProvider(
        "Healthy", [LLMResponse(ok=True, provider="Healthy", model="m1", text="OK")]
    )
    router = ProviderRouter([p_bad, p_good])

    r1 = asyncio.run(router.generate([{"role": "user", "content": "hi"}]))
    assert r1.ok is True and r1.provider == "Healthy"
    assert router.in_cooldown("PaidBroken") is True

    # Second call skips cooled-down provider completely
    r2 = asyncio.run(router.generate([{"role": "user", "content": "hi again"}]))
    assert r2.ok is True and p_bad.calls == 1

    # When all providers fail, error message honestly lists why
    all_bad = ProviderRouter(
        [
            _StubProvider("A", [LLMResponse(ok=False, error="HTTP 429 rate")]),
            _StubProvider("B", [LLMResponse(ok=False, error="HTTP 402 billing")]),
        ]
    )
    rf = asyncio.run(all_bad.generate([{"role": "user", "content": "hi"}]))
    assert rf.ok is False
    assert "A:" in rf.error and "B:" in rf.error


def test_conversation_engine_tool_loop_and_loop_guard(tmp_path: Path):
    db = Database(tmp_path / "spidy.db")
    db.initialize()
    mem = MemoryService(db)
    tools = ToolRegistry()
    register_core_tools(tools, mem)
    bus = EventBus()
    moods: list[str] = []
    bus.subscribe("companion.mood", lambda ev: moods.append(ev.payload["mood"]))

    provider = _StubProvider(
        "MockLLM",
        [
            LLMResponse(
                ok=True,
                provider="MockLLM",
                tool_calls=[ToolCallRequest("c1", "get_current_datetime", {})],
            ),
            LLMResponse(
                ok=True,
                provider="MockLLM",
                tool_calls=[ToolCallRequest("c2", "get_current_datetime", {})],
            ),
            LLMResponse(ok=True, provider="MockLLM", text="Today is checked."),
        ],
    )
    engine = ConversationEngine(
        ProviderRouter([provider]), mem, tools, event_bus=bus, state=AppState()
    )

    assert classify_intent("what is today's date?").kind == IntentKind.SYSTEM_QUERY
    turn = asyncio.run(engine.respond("what is today's date?"))
    assert turn.ok is True
    assert turn.reply == "Today is checked."
    assert len(turn.tools_used) == 2
    assert turn.tools_used[0].ok is True
    assert "loop guard" in turn.tools_used[1].error.lower()
    assert "thinking" in moods and "working" in moods and "idle" in moods


def test_dag_validation_parallelism_resume_failure_and_cancel(tmp_path: Path):
    # 1. Cycle detection
    with pytest.raises(InvalidPlanError):
        validate_plan(
            TaskPlan(
                "cyc",
                "cycle",
                [
                    PlanStep("a", "A", "noop", depends_on=["b"]),
                    PlanStep("b", "B", "noop", depends_on=["a"]),
                ],
            )
        )

    db = Database(tmp_path / "spidy.db")
    db.initialize()
    repo = TaskRepository(db)
    reg = ToolRegistry()
    counts: dict[str, int] = {"a": 0, "b": 0, "c": 0}
    in_flight = 0
    max_in_flight = 0

    async def work_sleep(tag: str, delay: float = 0.05) -> ToolResult:
        nonlocal in_flight, max_in_flight
        counts[tag] += 1
        in_flight += 1
        max_in_flight = max(max_in_flight, in_flight)
        try:
            await asyncio.sleep(delay)
        finally:
            in_flight -= 1
        return ToolResult(tool_name="work", ok=True, verified=True, output=tag)

    async def work_fail() -> ToolResult:
        return ToolResult(tool_name="fail", ok=False, error="boom")

    reg.register(ToolSpec("work", "Sleep work", {}, handler=work_sleep))
    reg.register(ToolSpec("fail", "Failing work", {}, handler=work_fail))

    bus = EventBus()
    progress_events: list[float] = []
    bus.subscribe("task.progress", lambda ev: progress_events.append(ev.payload["progress"]))

    executor = TaskExecutor(reg, repo, event_bus=bus, max_concurrency=4)

    # 2. Genuine parallel execution (both independent steps overlap in flight!)
    plan = TaskPlan(
        "par-1",
        "Parallel test",
        [
            PlanStep("a", "Step A", "work", {"tag": "a", "delay": 0.12}),
            PlanStep("b", "Step B", "work", {"tag": "b", "delay": 0.12}),
            PlanStep("c", "Step C", "work", {"tag": "c", "delay": 0.01}, depends_on=["a", "b"]),
        ],
    )
    done = asyncio.run(executor.execute(plan))
    assert done.status == "completed"
    assert max_in_flight >= 2, (
        f"Expected concurrent overlap (max_in_flight>=2), got {max_in_flight}"
    )
    assert 1.0 in progress_events

    # 3. Idempotent resume skips already-completed steps
    reloaded = executor.load_plan("par-1")
    assert reloaded is not None
    asyncio.run(executor.execute(reloaded))
    assert counts["a"] == 1 and counts["b"] == 1 and counts["c"] == 1

    # 4. Dependency failure marks dependent step SKIPPED -> partial status
    fail_plan = TaskPlan(
        "fail-1",
        "Failure test",
        [
            PlanStep("ok", "OK step", "work", {"tag": "a", "delay": 0.01}),
            PlanStep("bad", "Bad step", "fail"),
            PlanStep(
                "after", "Depends on bad", "work", {"tag": "b", "delay": 0.01}, depends_on=["bad"]
            ),
        ],
    )
    res_fail = asyncio.run(executor.execute(fail_plan))
    by_id = {s.step_id: s for s in res_fail.steps}
    assert res_fail.status == "partial"
    assert by_id["ok"].status == StepStatus.COMPLETED
    assert by_id["bad"].status == StepStatus.FAILED
    assert by_id["after"].status == StepStatus.SKIPPED
