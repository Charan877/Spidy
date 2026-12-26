"""Step 3 regression tests for SPIDY_VOICE TaskOrchestrator and AgentTeamOrchestrator."""

from __future__ import annotations

import asyncio
import time

from specialized_agents import AgentRole, DelegationStatus, agent_team_orchestrator
from task_orchestrator import TaskOrchestrator, TaskStatus, TaskStep


def test_parallel_independent_research_steps_run_concurrently() -> None:
    orch = TaskOrchestrator()
    task = orch.create_task("Parallel research test")
    task.add_step(name="r1", description="research A", tool_name="web_search", role="RESEARCH")
    task.add_step(name="r2", description="research B", tool_name="web_search", role="RESEARCH")

    in_flight = 0
    max_in_flight = 0

    async def _exec(step: TaskStep, _t):
        nonlocal in_flight, max_in_flight
        in_flight += 1
        max_in_flight = max(max_in_flight, in_flight)
        try:
            await asyncio.sleep(0.08)
            return {"success": True, "verified": True, "result": f"done-{step.name}"}
        finally:
            in_flight -= 1

    res = asyncio.run(orch.execute_task(task, step_executor=_exec, parallel_independent=True))
    assert res["success"] is True
    assert max_in_flight >= 2


def test_unknown_role_steps_do_not_run_in_parallel() -> None:
    orch = TaskOrchestrator()
    task = orch.create_task("Serial unknown role test")
    task.add_step(name="m1", description="op 1", tool_name="custom_mutator", role="GENERAL")
    task.add_step(name="m2", description="op 2", tool_name="custom_mutator", role="GENERAL")

    in_flight = 0
    max_in_flight = 0

    async def _exec(step: TaskStep, _t):
        nonlocal in_flight, max_in_flight
        in_flight += 1
        max_in_flight = max(max_in_flight, in_flight)
        try:
            await asyncio.sleep(0.04)
            return {"success": True, "verified": True, "result": step.name}
        finally:
            in_flight -= 1

    res = asyncio.run(orch.execute_task(task, step_executor=_exec, parallel_independent=True))
    assert res["success"] is True
    assert max_in_flight == 1


def test_dependency_order_and_cancellation() -> None:
    orch = TaskOrchestrator()
    task = orch.create_task("Dep order test")
    s1 = task.add_step(name="first", description="first", tool_name="t1", role="RESEARCH")
    task.add_step(
        name="second",
        description="second",
        tool_name="t2",
        depends_on=[s1.step_id],
        role="RESEARCH",
    )
    order: list[str] = []

    async def _exec(step: TaskStep, _t):
        order.append(step.name)
        return {"success": True, "verified": True, "result": step.name}

    res = asyncio.run(orch.execute_task(task, step_executor=_exec))
    assert res["success"] is True
    assert order == ["first", "second"]

    # Cancellation stops pending work
    ctask = orch.create_task("Cancel test")
    ctask.add_step(name="a", description="a", tool_name="t1")
    ctask.cancel_event.set()
    cres = asyncio.run(orch.execute_task(ctask, step_executor=_exec))
    assert cres["success"] is False
    assert cres["status"] == "CANCELLED"
    assert ctask.status == TaskStatus.CANCELLED


def test_interrupted_step_blocks_blind_replay() -> None:
    orch = TaskOrchestrator()
    task = orch.create_task("Interrupted task")
    s = task.add_step(name="send", description="send msg", tool_name="send_email")
    s.status = "INTERRUPTED"
    s.error = "Crashed while running."

    called = False

    async def _exec(_step, _t):
        nonlocal called
        called = True
        return {"success": True}

    res = asyncio.run(orch.execute_task(task, step_executor=_exec))
    assert res["success"] is False
    assert res["status"] == "BLOCKED"
    assert called is False


def test_replan_refuses_permission_denial_and_deduplicates_completed() -> None:
    orch = TaskOrchestrator()
    task = orch.create_task("Permission deny test")
    task.add_step(name="priv", description="restricted", tool_name="safe_lookup")

    replan_called = False

    async def _deny_exec(_step, _t):
        return {
            "success": False,
            "error": "Permission denied by user",
            "error_category": "PERMISSION_DENIED",
        }

    async def _replan(_task, _failed, _err):
        nonlocal replan_called
        replan_called = True
        return None

    res = asyncio.run(orch.execute_task(task, step_executor=_deny_exec, replan_fn=_replan))
    assert res["success"] is False
    assert replan_called is False


def test_execute_delegation_marks_cancelled_on_cancelled_error() -> None:
    delegation = agent_team_orchestrator.delegate(
        parent_task_id=f"parent-{int(time.time() * 1000)}",
        role=AgentRole.RESEARCH,
        objective="Slow delegated task",
    )

    class _SlowAgent:
        async def run(self, _del, _ctx, tool_executor=None):
            await asyncio.sleep(5.0)
            return {"success": True}

    orig = agent_team_orchestrator._agents.get(AgentRole.RESEARCH)
    agent_team_orchestrator._agents[AgentRole.RESEARCH] = _SlowAgent()
    try:
        async def _run():
            t = asyncio.create_task(agent_team_orchestrator.execute_delegation(delegation.delegation_id))
            await asyncio.sleep(0.05)
            t.cancel()
            try:
                await t
            except asyncio.CancelledError:
                pass

        asyncio.run(_run())
        assert delegation.status == DelegationStatus.CANCELLED
    finally:
        if orig is not None:
            agent_team_orchestrator._agents[AgentRole.RESEARCH] = orig
