"""Focused Phase 9 regression tests for honest specialist execution."""

from __future__ import annotations

import asyncio

from specialized_agents import AgentRole, AgentTeamOrchestrator
from task_orchestrator import TaskStep
from task_planner import TaskPlan


def test_news_info_agent_fails_honestly_without_executor():
    team = AgentTeamOrchestrator()
    d = team.delegate(
        parent_task_id="p9-news-no-exec",
        role=AgentRole.NEWS_INFO,
        objective="Fetch headlines",
    )
    res = asyncio.run(team.execute_delegation(d.delegation_id, context={"category": "tech"}))
    assert res["success"] is False
    assert "No live feed tool executor" in res["error"]


def test_news_info_agent_executes_real_tool_and_reports_result():
    team = AgentTeamOrchestrator()
    d = team.delegate(
        parent_task_id="p9-news-ok",
        role=AgentRole.NEWS_INFO,
        objective="Fetch quote",
    )

    async def _exec(tool_name, args):
        return {"success": True, "verified": True, "price": 24500.0, "tool": tool_name}

    res = asyncio.run(
        team.execute_delegation(
            d.delegation_id,
            context={"tool_name": "fetch_market_quote", "tool_args": {"symbol": "^NSEI"}},
            tool_executor=_exec,
        )
    )
    assert res["success"] is True
    assert res["price"] == 24500.0


def test_coding_agent_fails_honestly_without_executor():
    team = AgentTeamOrchestrator()
    d = team.delegate(
        parent_task_id="p9-code-no-exec",
        role=AgentRole.CODING,
        objective="Edit file",
    )
    res = asyncio.run(team.execute_delegation(d.delegation_id, context={"file": "app.py"}))
    assert res["success"] is False


def test_orchestrate_plan_propagates_real_research_result_to_next_step():
    team = AgentTeamOrchestrator()
    seen_dep: dict = {}

    async def _exec(tool_name, args):
        if tool_name == "search_web":
            return {"success": True, "verified": True, "summary": "Key finding: Qt6 canvas works."}
        if tool_name == "create_file":
            return {"success": True, "verified": True, "path": "notes.md"}
        return {"success": True, "verified": True}

    plan = TaskPlan(
        objective="Research then save",
        steps=[
            TaskStep(step_id=0, name="Research", description="Search", tool_name="search_web", arguments={"query": "Qt6"}, role=AgentRole.RESEARCH, depends_on=[]),
            TaskStep(step_id=1, name="Save", description="Write", tool_name="create_file", arguments={"path": "notes.md"}, role=AgentRole.CODING, depends_on=[0]),
        ],
    )
    out = asyncio.run(team.orchestrate_plan("p9-chain", plan, tool_executor=_exec))
    assert out["success"] is True
    # Verify Step 1 delegation actually received dependency_outputs from Step 0
    for d in team._delegations.values():
        if d.parent_task_id == "p9-chain" and d.role == AgentRole.CODING:
            seen_dep = d.inputs.get("dependency_outputs", {})
    assert 0 in seen_dep
