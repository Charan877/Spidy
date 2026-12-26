"""Focused Phase 8 regression tests for autonomous agent coordination."""

from __future__ import annotations

import asyncio

from specialized_agents import AgentRole, AgentTeamOrchestrator
from task_orchestrator import TaskStep
from task_planner import TaskPlan
from voice_event_bus import VoiceEventType, voice_event_bus


def test_execute_delegation_emits_task_step_failed_on_failure():
    team = AgentTeamOrchestrator()
    seen: list[tuple[VoiceEventType, dict]] = []

    def _cap(ev):
        seen.append((ev.event_type, dict(ev.data)))

    voice_event_bus.subscribe(VoiceEventType.TASK_STEP_FAILED, _cap, source="test_p8")
    try:
        d = team.delegate(
            parent_task_id="p8-fail-task",
            role=AgentRole.RESEARCH,
            objective="Fail cleanly",
        )

        async def _boom(tool_name, args):
            raise RuntimeError("network unreachable")

        res = asyncio.run(team.execute_delegation(d.delegation_id, context={"tool_name": "web_search"}, tool_executor=_boom))
        assert res["success"] is False
        assert any(et == VoiceEventType.TASK_STEP_FAILED for et, _ in seen)
    finally:
        voice_event_bus.unsubscribe(VoiceEventType.TASK_STEP_FAILED, _cap)


def test_orchestrate_plan_propagates_dependency_outputs_and_stops_on_permission_denial():
    team = AgentTeamOrchestrator()
    calls: list[tuple[str, dict]] = []

    async def _exec(tool_name, args):
        calls.append((tool_name, dict(args)))
        if tool_name == "web_search":
            return {"success": True, "verified": True, "data": "SPIDY research finding"}
        if tool_name == "create_file":
            return {"success": False, "error": "denied by user", "error_category": "PERMISSION_DENIED"}
        return {"success": True, "verified": True}

    plan = TaskPlan(
        objective="Research and save findings",
        steps=[
            TaskStep(step_id=0, name="Research", description="Search", tool_name="web_search", arguments={}, role=AgentRole.RESEARCH, depends_on=[]),
            TaskStep(step_id=1, name="Save", description="Write doc", tool_name="create_file", arguments={}, role=AgentRole.CODING, depends_on=[0], retry_safe=True, max_retries=3),
            TaskStep(step_id=2, name="Report", description="Summarize", tool_name="inspect_system", arguments={}, role=AgentRole.VERIFICATION, depends_on=[1]),
        ],
    )
    out = asyncio.run(team.orchestrate_plan("p8-dep-task", plan, tool_executor=_exec))
    assert out["success"] is False
    # Step 1 (create_file) must NOT be retried after PERMISSION_DENIED
    save_calls = [c for c in calls if c[0] == "create_file"]
    assert len(save_calls) == 1
    # Step 2 (Report) must be CANCELLED because its dependency failed
    statuses = {s["step_id"]: s["status"] for s in out["step_results"]}
    assert statuses == {0: "COMPLETED", 1: "FAILED", 2: "CANCELLED"}
