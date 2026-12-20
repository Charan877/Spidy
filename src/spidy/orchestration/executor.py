"""Dependency-aware parallel DAG task executor with checkpointing and cancellation."""

from __future__ import annotations

import asyncio

from spidy.core.events import EventBus
from spidy.core.state import AppState
from spidy.persistence.task_repo import TaskRepository
from spidy.tools.registry import ToolRegistry

from .models import PlanStep, StepStatus, TaskPlan
from .planner import validate_plan


class TaskExecutor:
    """Executes TaskPlans with bounded parallelism, step checkpointing, resume, and cancellation."""

    def __init__(
        self,
        tools: ToolRegistry,
        task_repo: TaskRepository,
        event_bus: EventBus | None = None,
        state: AppState | None = None,
        max_concurrency: int = 4,
    ) -> None:
        self.tools = tools
        self.task_repo = task_repo
        self.event_bus = event_bus or EventBus()
        self.state = state or AppState()
        self.max_concurrency = max(1, int(max_concurrency))
        self._cancel_events: dict[str, asyncio.Event] = {}

    def cancel(self, task_id: str) -> bool:
        """Cooperatively request cancellation of a running task."""
        ev = self._cancel_events.get(task_id)
        if ev is None:
            return False
        ev.set()
        return True

    def load_plan(self, task_id: str) -> TaskPlan | None:
        """Rehydrate a TaskPlan and its step states from SQLite checkpoint."""
        cp = self.task_repo.get_checkpoint(task_id)
        if not cp:
            return None
        steps = [PlanStep.from_dict(s) for s in cp.get("steps") or []]
        return TaskPlan(
            task_id=cp["task_id"],
            objective=cp["objective"],
            steps=steps,
            status=cp["status"],
        )

    async def execute(self, plan: TaskPlan) -> TaskPlan:
        """Run all pending steps respecting dependencies, running independent steps concurrently."""
        validate_plan(plan)
        cancel_ev = asyncio.Event()
        self._cancel_events[plan.task_id] = cancel_ev
        plan.status = "running"
        self._checkpoint(plan)
        self._update_active_count(1)

        step_map: dict[str, PlanStep] = {s.step_id: s for s in plan.steps}
        sem = asyncio.Semaphore(self.max_concurrency)

        async def _run_step(step: PlanStep) -> None:
            async with sem:
                if cancel_ev.is_set():
                    step.status = StepStatus.CANCELLED
                    self._checkpoint(plan)
                    return
                step.status = StepStatus.RUNNING
                self._emit_progress(plan, step.step_id)
                result = await self.tools.execute(step.tool_name, step.arguments)
                if cancel_ev.is_set() and not result.ok:
                    step.status = StepStatus.CANCELLED
                    step.error = "Cancelled."
                elif result.ok:
                    step.status = StepStatus.COMPLETED
                    step.verified = result.verified
                    step.output = result.output
                    step.error = ""
                else:
                    step.status = StepStatus.FAILED
                    step.verified = False
                    step.error = result.error or result.message or "Step failed."
                # Persist immediately so restart/resume skips completed steps!
                self._checkpoint(plan)
                self._emit_progress(plan, step.step_id)

        try:
            while True:
                if cancel_ev.is_set():
                    for s in plan.steps:
                        if s.status == StepStatus.PENDING:
                            s.status = StepStatus.CANCELLED
                    plan.status = "cancelled"
                    self._checkpoint(plan)
                    break

                # Mark pending steps whose dependency failed/cancelled as SKIPPED
                changed = False
                for s in plan.steps:
                    if s.status != StepStatus.PENDING:
                        continue
                    dep_statuses = [step_map[d].status for d in s.depends_on]
                    if any(
                        ds in (StepStatus.FAILED, StepStatus.SKIPPED, StepStatus.CANCELLED)
                        for ds in dep_statuses
                    ):
                        s.status = StepStatus.SKIPPED
                        s.error = "Skipped because a prerequisite step did not complete."
                        changed = True
                if changed:
                    self._checkpoint(plan)

                ready: list[PlanStep] = [
                    s
                    for s in plan.steps
                    if s.status == StepStatus.PENDING
                    and all(step_map[d].status == StepStatus.COMPLETED for d in s.depends_on)
                ]
                if not ready:
                    break

                # Execute all independent ready steps concurrently!
                await asyncio.gather(*(_run_step(s) for s in ready))

            if plan.status != "cancelled":
                statuses = {s.status for s in plan.steps}
                if all(s == StepStatus.COMPLETED for s in statuses):
                    plan.status = "completed"
                elif StepStatus.COMPLETED in statuses:
                    plan.status = "partial"
                else:
                    plan.status = "failed"
            self._checkpoint(plan)
            self._emit_progress(plan, "")
            return plan
        finally:
            self._cancel_events.pop(plan.task_id, None)
            self._update_active_count(-1)

    def _checkpoint(self, plan: TaskPlan) -> None:
        self.task_repo.save_checkpoint(
            task_id=plan.task_id,
            objective=plan.objective,
            status=plan.status,
            progress=plan.progress(),
            steps=plan.to_step_dicts(),
        )

    def _emit_progress(self, plan: TaskPlan, active_step_id: str) -> None:
        self.event_bus.publish(
            "task.progress",
            {
                "task_id": plan.task_id,
                "objective": plan.objective,
                "status": plan.status,
                "progress": plan.progress(),
                "active_step_id": active_step_id,
            },
        )

    def _update_active_count(self, delta: int) -> None:
        cur = self.state.snapshot().active_task_count
        self.state.update(active_task_count=max(0, cur + delta))
