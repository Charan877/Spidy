"""Data models for SPIDY's dependency-aware task planning and orchestration."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List


class StepStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"
    CANCELLED = "cancelled"


@dataclass
class PlanStep:
    step_id: str
    description: str
    tool_name: str
    arguments: Dict[str, Any] = field(default_factory=dict)
    depends_on: List[str] = field(default_factory=list)
    status: StepStatus = StepStatus.PENDING
    verified: bool = False
    output: Any = None
    error: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "step_id": self.step_id,
            "description": self.description,
            "tool_name": self.tool_name,
            "arguments": dict(self.arguments),
            "depends_on": list(self.depends_on),
            "status": self.status.value,
            "verified": bool(self.verified),
            "output": self.output,
            "error": self.error,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "PlanStep":
        return cls(
            step_id=str(data["step_id"]),
            description=str(data.get("description") or ""),
            tool_name=str(data["tool_name"]),
            arguments=dict(data.get("arguments") or {}),
            depends_on=list(data.get("depends_on") or []),
            status=StepStatus(str(data.get("status") or "pending")),
            verified=bool(data.get("verified", False)),
            output=data.get("output"),
            error=str(data.get("error") or ""),
        )


@dataclass
class TaskPlan:
    task_id: str
    objective: str
    steps: List[PlanStep] = field(default_factory=list)
    status: str = "pending"  # "pending" | "running" | "completed" | "partial" | "failed" | "cancelled"

    def progress(self) -> float:
        if not self.steps:
            return 1.0
        done = sum(1 for s in self.steps if s.status in (StepStatus.COMPLETED, StepStatus.SKIPPED))
        return round(done / len(self.steps), 3)

    def to_step_dicts(self) -> List[Dict[str, Any]]:
        return [s.to_dict() for s in self.steps]
