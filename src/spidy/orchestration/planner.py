"""Task plan validation and acyclic dependency checking."""

from __future__ import annotations

from typing import Dict, List

from .models import PlanStep, TaskPlan


class InvalidPlanError(ValueError):
    """Raised when a TaskPlan contains duplicate IDs, missing dependencies, or cycles."""


def validate_plan(plan: TaskPlan) -> TaskPlan:
    """Validate uniqueness, dependency existence, and acyclicity (DAG) of a TaskPlan."""
    ids = [s.step_id for s in plan.steps]
    if len(ids) != len(set(ids)):
        raise InvalidPlanError("TaskPlan contains duplicate step_id values.")

    step_map: Dict[str, PlanStep] = {s.step_id: s for s in plan.steps}
    for step in plan.steps:
        for dep in step.depends_on:
            if dep not in step_map:
                raise InvalidPlanError(f"Step '{step.step_id}' depends on unknown step '{dep}'.")

    # Kahn's topological sort for deterministic cycle detection
    in_deg: Dict[str, int] = {s.step_id: len(s.depends_on) for s in plan.steps}
    dependents: Dict[str, List[str]] = {s.step_id: [] for s in plan.steps}
    for step in plan.steps:
        for dep in step.depends_on:
            dependents[dep].append(step.step_id)

    queue = [sid for sid, deg in in_deg.items() if deg == 0]
    visited = 0
    while queue:
        cur = queue.pop(0)
        visited += 1
        for nxt in dependents[cur]:
            in_deg[nxt] -= 1
            if in_deg[nxt] == 0:
                queue.append(nxt)

    if visited != len(plan.steps):
        raise InvalidPlanError("TaskPlan contains a dependency cycle.")
    return plan
