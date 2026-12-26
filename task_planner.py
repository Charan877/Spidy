"""SPIDY Phase C3 — Lightweight Explicit Multi-Step AI Task Planner.

Converts complex natural-language objectives into validated TaskStep DAGs
executed through TaskOrchestrator and ToolRegistry, reusing existing
CanonicalTask, TaskStep, DependencyCycleError, and voice_permissions.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple

from specialized_agents import DependencyCycleError, PlanValidationError
from task_orchestrator import CanonicalTask, TaskStep
from tool_registry import ToolRegistry, tool_registry
from ui_automation import DESTRUCTIVE_CONTROL_KEYWORDS
from voice_permissions import RiskLevel, classify_risk


MUTATING_TOOLS: Set[str] = {
    "write_file",
    "create_file",
    "delete_file",
    "copy_file",
    "rename_file",
    "create_directory",
    "execute_terminal_command",
    "close_application",
    "close_window",
    "mouse_click",
    "mouse_double_click",
    "mouse_right_click",
    "mouse_drag",
    "type_text",
    "press_key",
    "hotkey",
    "hybrid_click_target",
    "hybrid_type_target",
    "ui_click_element",
    "ui_type_into_element",
    "browser_click_element",
    "browser_type_text",
    "system_power_action",
}

READ_ONLY_REQUEST_HINTS = (
    "summarize",
    "read ",
    "inspect",
    "list ",
    "check ",
    "explain",
    "what is",
    "show me",
    "find ",
)

PARALLEL_READ_ONLY_TOOLS: Set[str] = {
    "web_search",
    "fetch_url",
    "read_file",
    "list_directory",
    "search_files",
    "get_news",
    "get_market_data",
    "get_system_stats",
    "get_memory_usage",
    "get_cpu_usage",
    "get_disk_usage",
    "get_desktop_context",
    "list_windows",
    "get_active_window",
    "capture_screen",
}

AMBIGUOUS_REQUEST_PATTERNS = (
    r"^(?:do|fix|handle|run|complete|finish|organize|move|delete)\s+(?:it|that|this|them|these|those)$",
    r"^(?:it|that|this|these|those)$",
)


@dataclass
class TaskPlan:
    """Validated multi-step plan bound to TaskOrchestrator TaskStep instances."""

    objective: str
    expected_outcome: str = ""
    steps: List[TaskStep] = field(default_factory=list)
    is_read_only: bool = True
    requires_permission: bool = False
    highest_risk: RiskLevel = RiskLevel.LOW_RISK
    mutating_step_ids: List[int] = field(default_factory=list)
    needs_clarification: bool = False
    clarification_question: Optional[str] = None
    validation_errors: List[str] = field(default_factory=list)

    @property
    def is_valid(self) -> bool:
        return (not self.validation_errors) and (self.needs_clarification or len(self.steps) > 0)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "objective": self.objective,
            "expected_outcome": self.expected_outcome,
            "steps": [s.to_dict() for s in self.steps],
            "is_read_only": self.is_read_only,
            "requires_permission": self.requires_permission,
            "highest_risk": self.highest_risk.value,
            "mutating_step_ids": list(self.mutating_step_ids),
            "needs_clarification": self.needs_clarification,
            "clarification_question": self.clarification_question,
            "validation_errors": list(self.validation_errors),
        }


class TaskPlanner:
    """Generates and strictly validates multi-step TaskStep plans using ToolRegistry schemas."""

    def __init__(
        self,
        provider: Optional[Any] = None,
        registry: ToolRegistry = tool_registry,
        max_steps: int = 12,
        max_budget_seconds: float = 120.0,
    ):
        self.provider = provider
        self.registry = registry
        self.max_steps = max_steps
        self.max_budget_seconds = max_budget_seconds

    @staticmethod
    def should_use_planner(user_request: str) -> bool:
        """Detect multi-step operational requests suitable for explicit TaskStep planning."""
        t = (user_request or "").strip().lower()
        if not t or len(t) < 10:
            return False
        if any(sep in t for sep in (" and then ", " then ", " after that ", "; ")):
            return True
        action_verbs = (
            "open ", "launch ", "find ", "search ", "read ", "summarize ",
            "explain ", "inspect ", "create ", "write ", "organize ", "move ",
            "delete ", "check ", "verify ", "click ", "type ", "navigate ",
        )
        hits = sum(1 for v in action_verbs if v in t)
        if hits >= 2 and (" and " in t or "," in t):
            return True
        return False

    @staticmethod
    def _is_ambiguous_request(user_request: str) -> Optional[str]:
        t = (user_request or "").strip().lower()
        if not t:
            return "What task would you like me to perform?"
        for pat in AMBIGUOUS_REQUEST_PATTERNS:
            if re.match(pat, t):
                return f"Your request '{user_request.strip()}' is ambiguous. Which specific file, app, or target should I act on?"
        if "organize these" in t or "organize those" in t or "move these" in t:
            if not any(tok in t for tok in ("\\", "/", "desktop", "downloads", "documents", "folder", "directory")):
                return "Which folder or files would you like me to organize, and where should they go?"
        return None

    @staticmethod
    def _request_implies_read_only(user_request: str) -> bool:
        t = (user_request or "").strip().lower()
        has_read_hint = any(h in t for h in READ_ONLY_REQUEST_HINTS)
        has_write_hint = any(
            w in t
            for w in (
                "write ", "create ", "delete ", "remove ", "move ", "rename ",
                "organize ", "edit ", "modify ", "close ", "run ", "execute ",
                "click ", "type ", "open ", "launch ",
            )
        )
        return has_read_hint and not has_write_hint

    @staticmethod
    def _extract_json_payload(raw_text: str) -> Dict[str, Any]:
        txt = (raw_text or "").strip()
        if txt.startswith("```"):
            txt = re.sub(r"^```(?:json)?\s*", "", txt, flags=re.IGNORECASE)
            txt = re.sub(r"\s*```$", "", txt)
        start = txt.find("{")
        end = txt.rfind("}")
        if start != -1 and end != -1 and end > start:
            txt = txt[start : end + 1]
        return json.loads(txt)

    @staticmethod
    def _detect_cycles(steps: List[TaskStep]) -> None:
        """Raise DependencyCycleError if steps contain any dependency cycle."""
        graph: Dict[int, List[int]] = {s.step_id: list(s.depends_on) for s in steps}
        visiting: Set[int] = set()
        visited: Set[int] = set()

        def dfs(node: int) -> None:
            if node in visiting:
                raise DependencyCycleError(f"Dependency cycle detected involving step {node}.")
            if node in visited:
                return
            visiting.add(node)
            for dep in graph.get(node, []):
                dfs(dep)
            visiting.remove(node)
            visited.add(node)

        for sid in graph:
            dfs(sid)

    def validate_plan(self, plan: TaskPlan, request_is_read_only: bool = False) -> TaskPlan:
        """Strictly validate step IDs, ToolRegistry tools, schemas, dependencies, cycles, and risks."""
        errors: List[str] = []
        if plan.needs_clarification:
            return plan

        if not plan.steps:
            errors.append("Plan contains zero executable steps.")
            plan.validation_errors = errors
            return plan

        if len(plan.steps) > self.max_steps:
            errors.append(f"Plan exceeds maximum allowed steps ({len(plan.steps)} > {self.max_steps}).")

        seen_ids: Set[int] = set()
        for step in plan.steps:
            if step.step_id <= 0:
                errors.append(f"Invalid step_id {step.step_id}; must be positive.")
            if step.step_id in seen_ids:
                errors.append(f"Duplicate step_id {step.step_id}.")
            seen_ids.add(step.step_id)

        # Validate tools, arguments, and dependencies
        mutating_ids: List[int] = []
        highest_risk = RiskLevel.LOW_RISK
        risk_order = {
            RiskLevel.LOW_RISK: 0,
            RiskLevel.MEDIUM_RISK: 1,
            RiskLevel.HIGH_RISK: 2,
            RiskLevel.CRITICAL: 3,
        }

        for step in plan.steps:
            tool = self.registry.get(step.tool_name)
            if tool is None:
                errors.append(f"Step {step.step_id} references unknown tool '{step.tool_name}'.")
                continue

            # Normalize alias to canonical registered tool name
            step.tool_name = tool.name

            if not isinstance(step.arguments, dict):
                errors.append(f"Step {step.step_id} ('{step.tool_name}') arguments must be a dictionary.")
            else:
                for req in tool.required_parameters:
                    if req not in step.arguments or step.arguments[req] in (None, ""):
                        errors.append(f"Step {step.step_id} ('{step.tool_name}') missing required argument '{req}'.")
                if tool.parameters:
                    unknown_keys = set(step.arguments.keys()) - set(tool.parameters.keys())
                    if unknown_keys:
                        errors.append(
                            f"Step {step.step_id} ('{step.tool_name}') has invalid argument(s): {sorted(unknown_keys)}."
                        )

            for dep in step.depends_on:
                if dep == step.step_id:
                    errors.append(f"Step {step.step_id} cannot depend on itself.")
                elif dep not in seen_ids:
                    errors.append(f"Step {step.step_id} depends on non-existent step {dep}.")

            # Risk & mutability classification
            step_risk = classify_risk(step.tool_name, step.arguments if isinstance(step.arguments, dict) else {})
            desc_low = f"{step.description} {step.arguments}".lower()
            if any(kw in desc_low for kw in DESTRUCTIVE_CONTROL_KEYWORDS):
                step_risk = RiskLevel.HIGH_RISK
            if risk_order[step_risk] > risk_order[highest_risk]:
                highest_risk = step_risk

            if step.tool_name in MUTATING_TOOLS or step_risk in (RiskLevel.HIGH_RISK, RiskLevel.CRITICAL):
                mutating_ids.append(step.step_id)
                step.retry_safe = False  # Never auto-retry mutating/destructive operations
                if step.owner_role in ("", "CHIEF"):
                    step.owner_role = "EXECUTION"
                    step.role = "EXECUTION"
            elif step.tool_name in PARALLEL_READ_ONLY_TOOLS and step_risk == RiskLevel.LOW_RISK:
                if step.owner_role in ("", "CHIEF"):
                    step.owner_role = "RESEARCH"
                    step.role = "RESEARCH"
                step.retry_safe = True

            step.max_retries = max(0, min(int(step.max_retries), 2))

        if not errors:
            try:
                self._detect_cycles(plan.steps)
            except DependencyCycleError as cyc_err:
                errors.append(str(cyc_err))

        if request_is_read_only and mutating_ids:
            errors.append(
                f"Read-only request cannot silently include mutating step(s) {mutating_ids}."
            )

        plan.mutating_step_ids = mutating_ids
        plan.is_read_only = len(mutating_ids) == 0
        plan.highest_risk = highest_risk
        plan.requires_permission = highest_risk in (RiskLevel.HIGH_RISK, RiskLevel.CRITICAL)
        plan.validation_errors = errors
        return plan

    async def generate_plan(
        self,
        user_request: str,
        context_summary: str = "",
        max_tools: int = 24,
    ) -> TaskPlan:
        """Use the configured LLM to produce and validate an explicit TaskStep plan."""
        clarify_msg = self._is_ambiguous_request(user_request)
        if clarify_msg:
            return TaskPlan(
                objective=user_request,
                needs_clarification=True,
                clarification_question=clarify_msg,
            )

        if not self.provider or not self.provider.is_configured():
            return TaskPlan(
                objective=user_request,
                validation_errors=["LLM provider is not configured for TaskPlanner."],
            )

        tools_schema = self.registry.get_budgeted_openai_tools(user_request, max_tools=max_tools)
        tool_catalog = [
            {
                "name": t["function"]["name"],
                "description": t["function"].get("description", ""),
                "parameters": t["function"].get("parameters", {}).get("properties", {}),
                "required": t["function"].get("parameters", {}).get("required", []),
            }
            for t in (tools_schema or [])
            if "function" in t
        ]

        sys_prompt = (
            "You are SPIDY's TaskPlanner. Decompose the user's objective into a valid JSON execution plan.\n"
            "Rules:\n"
            "1. Use ONLY tool names from the provided Registered Tools list.\n"
            "2. Include all required parameters for each tool and never invent parameters.\n"
            "3. Set depends_on to a list of prior step_ids that must finish first.\n"
            "4. Set retry_safe=true ONLY for read-only/idempotent queries; set retry_safe=false for mutating actions.\n"
            "5. If the request is ambiguous or missing critical details, return {\"needs_clarification\": true, \"clarification_question\": \"...\"}.\n"
            "Return ONLY valid JSON matching:\n"
            "{\"objective\": str, \"expected_outcome\": str, \"needs_clarification\": false, "
            "\"steps\": [{\"step_id\": 1, \"name\": str, \"description\": str, \"tool_name\": str, "
            "\"arguments\": {}, \"depends_on\": [], \"retry_safe\": bool, \"max_retries\": int, \"verification\": str}]}"
        )
        user_msg = (
            f"Objective: {user_request}\n"
            + (f"Context:\n{context_summary}\n" if context_summary else "")
            + f"Registered Tools:\n{json.dumps(tool_catalog, ensure_ascii=False)}"
        )

        llm_res = await self.provider.generate(
            messages=[{"role": "user", "content": user_msg}],
            system_prompt=sys_prompt,
            tools=None,
            max_tokens=700,
        )
        if not llm_res or not getattr(llm_res, "success", False):
            return TaskPlan(
                objective=user_request,
                validation_errors=[getattr(llm_res, "error", None) or "Planner LLM call failed."],
            )

        try:
            payload = self._extract_json_payload(llm_res.content)
        except Exception as exc:
            return TaskPlan(
                objective=user_request,
                validation_errors=[f"Planner produced invalid JSON: {exc}"],
            )

        if payload.get("needs_clarification"):
            return TaskPlan(
                objective=user_request,
                needs_clarification=True,
                clarification_question=str(payload.get("clarification_question") or "Could you clarify the target for this task?"),
            )

        steps: List[TaskStep] = []
        for idx, raw in enumerate(payload.get("steps") or [], start=1):
            if not isinstance(raw, dict):
                return TaskPlan(objective=user_request, validation_errors=["Planner returned non-object step entry."])
            steps.append(
                TaskStep(
                    step_id=int(raw.get("step_id", idx)),
                    name=str(raw.get("name") or f"Step {idx}"),
                    description=str(raw.get("description") or raw.get("name") or ""),
                    tool_name=str(raw.get("tool_name") or ""),
                    arguments=raw.get("arguments") if isinstance(raw.get("arguments"), dict) else {},
                    depends_on=[int(d) for d in (raw.get("depends_on") or [])],
                    inputs={"verification": str(raw.get("verification") or "")},
                    retry_safe=bool(raw.get("retry_safe", False)),
                    max_retries=int(raw.get("max_retries", 1 if raw.get("retry_safe", False) else 0)),
                )
            )

        plan = TaskPlan(
            objective=str(payload.get("objective") or user_request),
            expected_outcome=str(payload.get("expected_outcome") or ""),
            steps=steps,
        )
        return self.validate_plan(plan, request_is_read_only=self._request_implies_read_only(user_request))

    async def replan_remaining(
        self,
        task: CanonicalTask,
        failed_step: TaskStep,
        error: str,
    ) -> Optional[TaskPlan]:
        """Conservative single-shot replanning for remaining steps after a non-destructive failure."""
        replan_count = int(task.metadata.get("replan_count", 0))
        if replan_count >= 1:
            return None
        if failed_step.tool_name in MUTATING_TOOLS:
            return None
        if any(s.status == "INTERRUPTED" for s in task.steps):
            return None

        completed_summary = [
            f"Step {s.step_id} ({s.tool_name}): {s.observation or 'COMPLETED'}"
            for s in task.steps
            if s.status == "COMPLETED"
        ]
        ctx = (
            f"Already COMPLETED steps (DO NOT repeat these):\n"
            + ("\n".join(completed_summary) if completed_summary else "None")
            + f"\nFailed step: Step {failed_step.step_id} ({failed_step.tool_name}) failed with: {error}"
        )
        plan = await self.generate_plan(task.original_request, context_summary=ctx)
        if not plan.is_valid or plan.needs_clarification:
            return None
        task.metadata["replan_count"] = replan_count + 1
        return plan
