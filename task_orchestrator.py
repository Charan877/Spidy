"""SPIDY — Authoritative Autonomous Task Orchestrator & Canonical Task Lifecycle
=============================================================================
Stage 2A Multi-Agent Architecture Foundation:
1. Canonical Task Contract:
   - Explicit typed states: CREATED, PLANNING, READY, RUNNING, WAITING, VERIFYING,
     SUCCEEDED, FAILED, CANCELLED, BLOCKED.
   - Strictly enforced legal state transition matrix. Terminal tasks cannot accidentally
     transition back to RUNNING.
   - Unique task ID, parent task ID for delegation, correlation trace ID, and timestamps.
   - Sequential step ordering with declared dependencies (depends_on).
   - Safe bounded retries for retry-safe operations only.
   - Error classification and truthful verification assertions.
2. Canonical Task Orchestrator:
   - Single authoritative task registry avoiding split-brain state.
   - Direct integration with IntentRouter (Stage 1) for <15ms fast-paths.
   - Direct integration with VoiceTaskQueue for deterministic FIFO queue dispatch.
   - Support for SpecializedAgent role delegations (CHIEF, RESEARCH, CODING, VERIFICATION, etc.).
   - Exactly-once terminal finalization guarantee.
"""

from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass, field
from enum import Enum
import time
from typing import Any, Callable, Coroutine, Dict, List, Optional, Set, Tuple
import uuid

from voice_event_bus import VoiceEventType, voice_event_bus


class TaskPriority(int, Enum):
    INTERRUPT = 3
    HIGH = 2
    NORMAL = 1
    BACKGROUND = 0


class GoalOutcome(str, Enum):
    """Honest goal-level completion semantics for multi-step plans."""
    GOAL_COMPLETED = "GOAL_COMPLETED"
    PARTIALLY_COMPLETED = "PARTIALLY_COMPLETED"
    GOAL_FAILED = "GOAL_FAILED"
    OPTIONAL_STEP_FAILED = "OPTIONAL_STEP_FAILED"
    GOAL_CANCELLED = "GOAL_CANCELLED"


_PRESENTATION_ONLY_RE = None


def _get_presentation_only_re():
    global _PRESENTATION_ONLY_RE
    if _PRESENTATION_ONLY_RE is None:
        import re
        _PRESENTATION_ONLY_RE = re.compile(
            r"^\s*(?:and\s+)?(?:please\s+)?(?:just\s+)?"
            r"(?:show|tell|display|print|report|give|return|present)\s+"
            r"(?:me\s+)?(?:the\s+)?(?:final\s+)?(?:result|results|output|answer|sum|value)s?"
            r"\s*[.!?]?\s*$",
            re.IGNORECASE,
        )
    return _PRESENTATION_ONLY_RE


def is_presentation_only_step(text: str) -> bool:
    """Return True only for pure result-reporting clauses with no standalone action."""
    return bool(text and _get_presentation_only_re().match(str(text)))


def aggregate_goal_outcome(
    step_records: List[Dict[str, Any]],
    *,
    cancelled: bool = False,
) -> Dict[str, Any]:
    """Aggregate step outcomes honestly using explicit required/optional contracts.

    Every step is treated as required unless explicitly marked ``optional=True``
    at plan-creation time. Duplicate records sharing a non-None ``step_id`` are
    deduplicated so repeated completion events never inflate counts.
    """
    deduped: Dict[Any, Dict[str, Any]] = {}
    anon_idx = 0
    for rec in step_records:
        if not isinstance(rec, dict):
            continue
        sid = rec.get("step_id")
        if sid is None:
            key: Any = ("_anon", anon_idx)
            anon_idx += 1
        else:
            key = ("_sid", sid)
        deduped[key] = rec

    records = list(deduped.values())
    required = [r for r in records if not bool(r.get("optional", False))]
    optional = [r for r in records if bool(r.get("optional", False))]

    req_total = len(required)
    req_succeeded = sum(1 for r in required if bool(r.get("success", False)))
    req_verified = sum(1 for r in required if bool(r.get("success", False) and r.get("verified", False)))
    req_failed = sum(1 for r in required if not bool(r.get("success", False)))
    unverified_req = req_succeeded - req_verified

    opt_total = len(optional)
    opt_succeeded = sum(1 for r in optional if bool(r.get("success", False)))
    opt_failed = sum(1 for r in optional if not bool(r.get("success", False)))

    any_cancelled = cancelled or any(bool(r.get("cancelled", False)) for r in required)

    if any_cancelled:
        outcome = GoalOutcome.GOAL_CANCELLED
    elif req_total == 0:
        outcome = GoalOutcome.GOAL_FAILED if opt_failed > 0 else GoalOutcome.GOAL_COMPLETED
    elif req_failed == 0 and unverified_req == 0:
        outcome = GoalOutcome.OPTIONAL_STEP_FAILED if opt_failed > 0 else GoalOutcome.GOAL_COMPLETED
    elif req_succeeded > 0:
        outcome = GoalOutcome.PARTIALLY_COMPLETED
    else:
        outcome = GoalOutcome.GOAL_FAILED

    final_verification = (
        outcome in (GoalOutcome.GOAL_COMPLETED, GoalOutcome.OPTIONAL_STEP_FAILED)
        and unverified_req == 0
        and (req_total == 0 or req_verified == req_total)
    )
    action_success = outcome in (GoalOutcome.GOAL_COMPLETED, GoalOutcome.OPTIONAL_STEP_FAILED)

    return {
        "goal_status": outcome.value,
        "action_success": action_success,
        "final_verification": final_verification,
        "required_total": req_total,
        "required_succeeded": req_succeeded,
        "required_verified": req_verified,
        "required_failed": req_failed,
        "unverified_required": unverified_req,
        "optional_total": opt_total,
        "optional_succeeded": opt_succeeded,
        "optional_failed": opt_failed,
    }


class TaskStatus(str, Enum):
    """Canonical explicit task states."""
    CREATED = "CREATED"
    PLANNING = "PLANNING"
    READY = "READY"
    RUNNING = "RUNNING"
    WAITING = "WAITING"
    VERIFYING = "VERIFYING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    BLOCKED = "BLOCKED"

    # Backward compatibility aliases
    PENDING = "PENDING"
    EXECUTING = "EXECUTING"
    OBSERVING = "OBSERVING"
    RECOVERING = "RECOVERING"
    WAITING_PERMISSION = "WAITING_PERMISSION"
    SUCCESS = "SUCCESS"
    PARTIAL = "PARTIAL"

    def is_terminal(self) -> bool:
        return self in (
            TaskStatus.SUCCEEDED,
            TaskStatus.FAILED,
            TaskStatus.CANCELLED,
            TaskStatus.SUCCESS,
        )

    def is_active(self) -> bool:
        return not self.is_terminal()

    def __eq__(self, other: Any) -> bool:
        if str.__eq__(self, other):
            return True
        val = other.value if hasattr(other, "value") else str(other)
        if self.value in ("CREATED", "PENDING") and val in ("CREATED", "PENDING"):
            return True
        if self.value in ("RUNNING", "EXECUTING", "OBSERVING", "RECOVERING") and val in ("RUNNING", "EXECUTING", "OBSERVING", "RECOVERING"):
            return True
        if self.value in ("WAITING", "WAITING_PERMISSION") and val in ("WAITING", "WAITING_PERMISSION"):
            return True
        if self.value in ("SUCCEEDED", "SUCCESS", "PARTIAL") and val in ("SUCCEEDED", "SUCCESS", "PARTIAL"):
            return True
        return False

    def __hash__(self) -> int:
        return hash(self.value)


# Backward-compatible alias
TaskSessionStatus = TaskStatus


class IllegalStateTransitionError(ValueError):
    """Raised when an illegal task state transition is attempted."""
    pass


# Legal state transition rules
LEGAL_TRANSITIONS: Dict[str, Set[str]] = {
    "CREATED": {"PLANNING", "READY", "RUNNING", "CANCELLED", "BLOCKED", "PENDING"},
    "PENDING": {"PLANNING", "READY", "RUNNING", "CANCELLED", "BLOCKED", "CREATED"},
    "PLANNING": {"READY", "RUNNING", "WAITING", "BLOCKED", "FAILED", "CANCELLED"},
    "READY": {"RUNNING", "BLOCKED", "CANCELLED"},
    "RUNNING": {"WAITING", "VERIFYING", "SUCCEEDED", "SUCCESS", "FAILED", "CANCELLED", "BLOCKED", "OBSERVING", "RECOVERING", "PARTIAL"},
    "EXECUTING": {"WAITING", "VERIFYING", "SUCCEEDED", "SUCCESS", "FAILED", "CANCELLED", "BLOCKED", "OBSERVING", "RECOVERING", "PARTIAL"},
    "OBSERVING": {"RUNNING", "VERIFYING", "RECOVERING", "SUCCEEDED", "FAILED", "CANCELLED", "PARTIAL"},
    "RECOVERING": {"RUNNING", "PLANNING", "VERIFYING", "FAILED", "CANCELLED", "PARTIAL"},
    "WAITING": {"RUNNING", "READY", "FAILED", "CANCELLED", "BLOCKED", "WAITING_PERMISSION"},
    "WAITING_PERMISSION": {"RUNNING", "READY", "FAILED", "CANCELLED", "BLOCKED", "WAITING"},
    "VERIFYING": {"SUCCEEDED", "SUCCESS", "FAILED", "RUNNING", "CANCELLED", "PARTIAL"},
    "BLOCKED": {"READY", "RUNNING", "CANCELLED", "FAILED"},
    # Terminal states: STRICTLY ZERO TRANSITIONS ALLOWED
    "SUCCEEDED": set(),
    "SUCCESS": set(),
    "FAILED": set(),
    "CANCELLED": set(),
    "PARTIAL": set(),
}


@dataclass
class TaskStep:
    """Canonical single action step within a multi-step task."""
    step_id: int
    name: str
    description: str
    tool_name: str
    arguments: Dict[str, Any] = field(default_factory=dict)
    owner_role: str = "CHIEF"
    status: str = "PENDING"  # PENDING, RUNNING, COMPLETED, FAILED, BLOCKED, SKIPPED
    depends_on: List[int] = field(default_factory=list)  # step_ids that must complete successfully
    inputs: Dict[str, Any] = field(default_factory=dict)
    outputs: Dict[str, Any] = field(default_factory=dict)
    observation: str = ""
    evidence: str = ""
    verified: bool = False
    started_at: Optional[float] = None
    completed_at: Optional[float] = None
    error: Optional[str] = None
    role: Optional[str] = None
    delegation_id: Optional[str] = None
    retries_attempted: int = 0
    max_retries: int = 2
    retry_safe: bool = False

    def __post_init__(self):
        if not self.role:
            self.role = self.owner_role
        elif not self.owner_role or self.owner_role == "CHIEF":
            self.owner_role = self.role

    def to_dict(self) -> Dict[str, Any]:
        return {
            "step_id": self.step_id,
            "name": self.name,
            "description": self.description,
            "tool_name": self.tool_name,
            "arguments": self.arguments,
            "owner_role": self.owner_role,
            "role": self.role,
            "status": self.status,
            "depends_on": self.depends_on,
            "inputs": self.inputs,
            "outputs": self.outputs,
            "observation": self.observation,
            "evidence": self.evidence,
            "verified": self.verified,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "error": self.error,
            "delegation_id": self.delegation_id,
            "retries_attempted": self.retries_attempted,
            "max_retries": self.max_retries,
            "retry_safe": self.retry_safe,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "TaskStep":
        if not isinstance(data, dict):
            raise ValueError("TaskStep checkpoint must be a dictionary.")
        if "step_id" not in data or "tool_name" not in data:
            raise ValueError("Malformed TaskStep checkpoint: missing required 'step_id' or 'tool_name'.")
        return cls(
            step_id=int(data["step_id"]),
            name=str(data.get("name") or data["tool_name"]),
            description=str(data.get("description") or ""),
            tool_name=str(data["tool_name"]),
            arguments=dict(data.get("arguments") or {}),
            owner_role=str(data.get("owner_role") or data.get("role") or "CHIEF"),
            status=str(data.get("status") or "PENDING"),
            depends_on=[int(d) for d in (data.get("depends_on") or [])],
            inputs=dict(data.get("inputs") or {}),
            outputs=dict(data.get("outputs") or {}),
            observation=str(data.get("observation") or ""),
            evidence=str(data.get("evidence") or ""),
            verified=bool(data.get("verified", False)),
            started_at=data.get("started_at"),
            completed_at=data.get("completed_at"),
            error=data.get("error"),
            role=data.get("role"),
            delegation_id=data.get("delegation_id"),
            retries_attempted=int(data.get("retries_attempted", 0)),
            max_retries=int(data.get("max_retries", 2)),
            retry_safe=bool(data.get("retry_safe", False)),
        )


@dataclass
class CanonicalTask:
    """Authoritative task session contract coordinating multi-step goals."""
    task_id: str
    original_request: str
    normalized_goal: str
    current_objective: str = ""
    parent_task_id: Optional[str] = None
    correlation_id: str = ""
    session_id: str = "default"
    priority: TaskPriority = TaskPriority.NORMAL
    status: TaskStatus = TaskStatus.CREATED
    owner_agent: str = "CHIEF"

    # Step planning & progression
    plan: List[str] = field(default_factory=list)
    steps: List[TaskStep] = field(default_factory=list)
    current_step_index: int = 0
    current_step_id: Optional[int] = None
    progress: float = 0.0

    # Operational state tracking
    current_application: str = ""
    current_window: str = ""
    current_url: str = ""
    active_tool: str = ""

    # Observations & Ground-Truth Evidence
    observations: List[str] = field(default_factory=list)
    evidence: List[str] = field(default_factory=list)

    # Retries, errors, and bounds
    recovery_attempts: int = 0
    max_recovery_attempts: int = 3
    retry_count: int = 0
    max_retries: int = 2
    error: Optional[str] = None
    error_category: Optional[str] = None

    # Lifecycle and timing
    created_at: float = field(default_factory=time.time)
    started_at: Optional[float] = None
    completed_at: Optional[float] = None
    timeout_seconds: float = 60.0
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)
    final_verification: bool = False
    final_outcome: Optional[Dict[str, Any]] = None
    final_result_summary: str = ""
    final_spoken_text: str = ""
    asyncio_task: Optional[asyncio.Task] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        if not self.current_objective:
            self.current_objective = self.normalized_goal
        if not self.correlation_id:
            self.correlation_id = f"corr_{int(time.time()*1000)}_{uuid.uuid4().hex[:4]}"

    @property
    def user_request(self) -> str:
        return self.original_request

    def transition_to(self, new_status: TaskStatus | str, reason: str = "") -> TaskStatus:
        """Execute a state transition with legal transition validation.
        Terminal states (SUCCEEDED, FAILED, CANCELLED) cannot transition back to RUNNING.
        """
        target_name = new_status.value if hasattr(new_status, "value") else str(new_status)
        current_name = self.status.value if hasattr(self.status, "value") else str(self.status)

        if current_name == target_name:
            return self.status

        allowed = LEGAL_TRANSITIONS.get(current_name, set())
        if target_name not in allowed and not (current_name in ("CREATED", "PENDING") and target_name in ("RUNNING", "EXECUTING")):
            raise IllegalStateTransitionError(
                f"Cannot transition task '{self.task_id}' from terminal or invalid state '{current_name}' to '{target_name}'."
            )

        # Resolve enum instance
        try:
            enum_status = TaskStatus(target_name)
        except ValueError:
            enum_status = TaskStatus.RUNNING if target_name == "EXECUTING" else TaskStatus.SUCCEEDED

        old_status = self.status
        self.status = enum_status

        now = time.time()
        if not self.started_at and enum_status in (TaskStatus.RUNNING, TaskStatus.PLANNING):
            self.started_at = now

        if enum_status.is_terminal():
            self.completed_at = now

        voice_event_bus.emit(
            VoiceEventType.TASK_STEP_COMPLETE if enum_status == TaskStatus.SUCCEEDED else VoiceEventType.TASK_START,
            {
                "task_id": self.task_id,
                "old_status": str(old_status),
                "new_status": str(self.status),
                "reason": reason,
            },
            task_id=self.task_id,
        )
        return self.status

    def add_step(
        self,
        name: str,
        description: str,
        tool_name: str,
        arguments: Optional[Dict[str, Any]] = None,
        role: Optional[str] = None,
        depends_on: Optional[List[int]] = None,
        retry_safe: bool = False,
        max_retries: int = 2,
        step_id: Optional[int] = None,
    ) -> TaskStep:
        if step_id is None:
            step_id = len(self.steps) + 1

        # Auto-infer agent role if not explicitly provided
        if not role:
            t_low = (tool_name or "").lower()
            if any(k in t_low for k in ("search", "read", "query", "find", "get_")):
                role = "RESEARCH"
            elif any(k in t_low for k in ("verify", "assert", "check", "inspect")):
                role = "VERIFICATION"
            elif "plan" in t_low:
                role = "PLANNING"
            elif any(k in t_low for k in ("market", "news", "rss")):
                role = "NEWS_INFO"
            elif any(k in t_low for k in ("open", "window", "media", "app", "click", "key")):
                role = "DEVICE_CONTROL"
            elif any(k in t_low for k in ("code", "edit", "lint", "write")):
                role = "CODING"
            else:
                role = "CHIEF"

        delegation_id = None
        try:
            from specialized_agents import AgentRole, agent_team_orchestrator
            agent_role = AgentRole(role) if role in AgentRole.__members__ else AgentRole.CHIEF
            delegation = agent_team_orchestrator.delegate(self.task_id, agent_role, description)
            delegation_id = delegation.delegation_id
        except Exception:
            pass

        step = TaskStep(
            step_id=step_id,
            name=name,
            description=description,
            tool_name=tool_name,
            arguments=arguments or {},
            owner_role=role,
            role=role,
            depends_on=list(depends_on or []),
            delegation_id=delegation_id,
            retry_safe=retry_safe,
            max_retries=max_retries,
        )
        self.steps.append(step)
        self.plan.append(description)
        return step

    def complete_step(
        self,
        step_id: int,
        observation: str = "",
        evidence: str = "",
        verified: bool = True,
        output: Optional[Dict[str, Any]] = None,
    ):
        for s in self.steps:
            if s.step_id == step_id:
                s.status = "COMPLETED"
                s.observation = observation
                s.evidence = evidence
                s.verified = verified
                s.outputs = output or {}
                s.completed_at = time.time()
                if observation:
                    self.observations.append(observation)
                if evidence:
                    self.evidence.append(evidence)
                if s.delegation_id:
                    try:
                        from specialized_agents import DelegationStatus, agent_team_orchestrator
                        d = agent_team_orchestrator._delegations.get(s.delegation_id)
                        if d:
                            d.status = DelegationStatus.COMPLETED
                            d.result = {"observation": observation, "evidence": evidence, "verified": verified, "outputs": s.outputs}
                            d.completed_at = time.time()
                    except Exception:
                        pass
                break
        self._recalc_progress()

    def fail_step(self, step_id: int, error: str = ""):
        for s in self.steps:
            if s.step_id == step_id:
                s.status = "FAILED"
                s.error = error
                s.completed_at = time.time()
                self.recovery_attempts += 1
                if s.delegation_id:
                    try:
                        from specialized_agents import DelegationStatus, agent_team_orchestrator
                        d = agent_team_orchestrator._delegations.get(s.delegation_id)
                        if d:
                            d.status = DelegationStatus.FAILED
                            d.error = error
                            d.completed_at = time.time()
                    except Exception:
                        pass
                break
        self._recalc_progress()

    def _recalc_progress(self):
        if not self.steps:
            return
        completed = sum(1 for s in self.steps if s.status == "COMPLETED")
        self.progress = completed / float(len(self.steps))

    def get_step(self, step_id: int) -> Optional[TaskStep]:
        """Retrieve a specific step by its unique step_id."""
        for s in self.steps:
            if s.step_id == step_id:
                return s
        return None

    def get_step_output(self, step_id: int) -> Dict[str, Any]:
        """Retrieve verified output data produced by a prior completed step."""
        step = self.get_step(step_id)
        return dict(step.outputs) if step else {}

    @property
    def completed_steps(self) -> List[TaskStep]:
        return [s for s in self.steps if s.status == "COMPLETED"]

    @property
    def pending_steps(self) -> List[TaskStep]:
        return [s for s in self.steps if s.status in ("PENDING", "CREATED", "READY")]

    @property
    def failed_steps(self) -> List[TaskStep]:
        return [s for s in self.steps if s.status == "FAILED"]

    def to_dict(self) -> Dict[str, Any]:
        delegations = []
        try:
            from specialized_agents import agent_team_orchestrator
            delegations = agent_team_orchestrator.get_delegations(self.task_id)
        except Exception:
            pass

        return {
            "task_id": self.task_id,
            "parent_task_id": self.parent_task_id,
            "correlation_id": self.correlation_id,
            "session_id": self.session_id,
            "original_request": self.original_request,
            "normalized_goal": self.normalized_goal,
            "current_objective": self.current_objective,
            "priority": self.priority.name if hasattr(self.priority, "name") else str(self.priority),
            "status": self.status.value if hasattr(self.status, "value") else str(self.status),
            "owner_agent": self.owner_agent,
            "progress": round(self.progress, 2),
            "current_application": self.current_application,
            "current_url": self.current_url,
            "active_tool": self.active_tool,
            "evidence": self.evidence,
            "observations": self.observations,
            "steps": [s.to_dict() for s in self.steps],
            "delegations": delegations,
            "verified": self.final_verification,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "error": self.error,
            "error_category": self.error_category,
        }


# Backward-compatible alias
TaskSession = CanonicalTask


_NON_PARALLEL_TOOLS: Set[str] = {
    "write_file",
    "create_file",
    "delete_file",
    "copy_file",
    "rename_file",
    "create_directory",
    "execute_terminal_command",
    "open_application",
    "close_application",
    "open_chrome",
    "open_url",
    "snap_window",
    "close_window",
    "minimize_window",
    "maximize_window",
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
    "browser_open_url",
    "browser_click_element",
    "browser_type_text",
    "system_power_action",
}


def _step_signature(step: TaskStep) -> str:
    """Canonical signature for duplicate-action prevention within a task."""
    try:
        args_str = json.dumps(step.arguments or {}, sort_keys=True, default=str)
    except Exception:
        args_str = str(step.arguments or {})
    return f"{step.tool_name}:{args_str}"


def _step_resource_key(step: TaskStep) -> Optional[str]:
    """Identify shared resource target so concurrent steps do not collide."""
    args = step.arguments or {}
    for key in ("path", "file_path", "url", "target_window", "app_name", "target"):
        val = args.get(key)
        if val:
            return f"{key}:{str(val).strip().lower()}"
    return None


class TaskOrchestrator:
    """Authoritative coordinator executing canonical task lifecycles across tools and agents."""

    def __init__(self, state_store: Optional[Any] = None):
        self._tasks: Dict[str, CanonicalTask] = {}
        self._active_task_id: Optional[str] = None
        self._lock = asyncio.Lock()
        self._gui_lock = asyncio.Lock()
        self._state_store = state_store
        self._recovery_errors: List[str] = []

    def attach_state_store(self, state_store: Any) -> None:
        """Attach a durable SpidyStateStore for task checkpoint persistence."""
        self._state_store = state_store

    def _checkpoint(self, task: CanonicalTask) -> None:
        if not self._state_store:
            return
        try:
            self._state_store.save_task_checkpoint({
                "task_id": task.task_id,
                "session_id": task.session_id,
                "original_request": task.original_request,
                "normalized_goal": task.normalized_goal,
                "current_objective": task.current_objective,
                "status": task.status.value if hasattr(task.status, "value") else str(task.status),
                "current_step_index": task.current_step_index,
                "current_step_id": task.current_step_id,
                "progress": task.progress,
                "plan": list(task.plan),
                "steps": [s.to_dict() for s in task.steps],
                "observations": list(task.observations),
                "evidence": list(task.evidence),
                "error": task.error,
                "error_category": task.error_category,
                "final_result_summary": task.final_result_summary,
                "metadata": dict(task.metadata),
                "created_at": task.created_at,
                "started_at": task.started_at,
                "completed_at": task.completed_at,
            })
        except Exception:
            pass

    def get_recoverable_tasks(self, limit: int = 10) -> List[Dict[str, Any]]:
        """List non-terminal task checkpoints persisted from prior sessions."""
        if not self._state_store:
            return []
        try:
            return self._state_store.list_task_checkpoints(limit=limit, active_only=True)
        except Exception:
            return []

    def restore_task_checkpoints(self, limit: int = 20) -> int:
        """Hydrate persisted task checkpoints and TaskStep lists into memory safely."""
        if not self._state_store:
            return 0
        count = 0
        self._recovery_errors = []
        try:
            rows = self._state_store.list_task_checkpoints(limit=limit, active_only=False)
            for row in rows:
                tid = row.get("task_id")
                if not tid:
                    self._recovery_errors.append("Malformed checkpoint record missing 'task_id'.")
                    continue
                if tid in self._tasks:
                    continue
                try:
                    st = TaskStatus(row.get("status", "CREATED"))
                    raw_steps = row.get("steps") or []
                    if not isinstance(raw_steps, list):
                        raise ValueError(f"Task '{tid}' has malformed 'steps' field (expected list).")
                    hydrated_steps = [TaskStep.from_dict(s) for s in raw_steps]

                    # Conservative recovery for interrupted RUNNING steps: never assume success or blindly re-run
                    had_interrupted_step = False
                    for step in hydrated_steps:
                        if step.status == "RUNNING":
                            step.status = "INTERRUPTED"
                            if not step.error:
                                step.error = "Step was interrupted while RUNNING during a previous session; outcome unknown."
                            had_interrupted_step = True

                    if st in (TaskStatus.RUNNING, TaskStatus.EXECUTING, TaskStatus.VERIFYING):
                        st = TaskStatus.BLOCKED if had_interrupted_step else TaskStatus.READY

                    task = CanonicalTask(
                        task_id=tid,
                        original_request=row.get("original_request", ""),
                        normalized_goal=row.get("normalized_goal", ""),
                        current_objective=row.get("current_objective", ""),
                        session_id=row.get("session_id", "default"),
                        status=st,
                        plan=list(row.get("plan") or []),
                        steps=hydrated_steps,
                        current_step_index=int(row.get("current_step_index", 0)),
                        current_step_id=row.get("current_step_id"),
                        progress=float(row.get("progress", 0.0)),
                        observations=list(row.get("observations") or []),
                        evidence=list(row.get("evidence") or []),
                        error=row.get("error"),
                        error_category=row.get("error_category"),
                        final_result_summary=row.get("final_result_summary", ""),
                        metadata=dict(row.get("metadata") or {}),
                        created_at=float(row.get("created_at", time.time())),
                        started_at=row.get("started_at"),
                        completed_at=row.get("completed_at"),
                    )
                    self._tasks[tid] = task
                    count += 1
                except Exception as row_err:
                    msg = f"Failed to restore checkpoint '{tid}': {row_err}"
                    self._recovery_errors.append(msg)
                    print(f"  [spidy:orchestrator] {msg}", flush=True)
        except Exception as exc:
            self._recovery_errors.append(f"Failed to list checkpoints: {exc}")
        return count

    # Backward-compatible alias
    @property
    def _sessions(self) -> Dict[str, CanonicalTask]:
        return self._tasks

    @property
    def _active_session_id(self) -> Optional[str]:
        return self._active_task_id

    @_active_session_id.setter
    def _active_session_id(self, val: Optional[str]):
        self._active_task_id = val

    def create_task(
        self,
        original_request: str,
        normalized_goal: Optional[str] = None,
        parent_task_id: Optional[str] = None,
        correlation_id: str = "",
        session_id: str = "default",
        priority: TaskPriority = TaskPriority.NORMAL,
        timeout_seconds: float = 60.0,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> CanonicalTask:
        """Create and register a new canonical task."""
        task_id = f"task_{int(time.time()*1000)}_{uuid.uuid4().hex[:4]}"
        task = CanonicalTask(
            task_id=task_id,
            original_request=original_request,
            normalized_goal=normalized_goal or original_request,
            parent_task_id=parent_task_id,
            correlation_id=correlation_id or f"corr_{int(time.time()*1000)}_{uuid.uuid4().hex[:4]}",
            session_id=session_id,
            priority=priority,
            timeout_seconds=timeout_seconds,
            metadata=dict(metadata or {}),
        )
        self._tasks[task_id] = task
        self._active_task_id = task_id
        self._checkpoint(task)

        voice_event_bus.emit(
            VoiceEventType.TASK_START,
            {"task_id": task_id, "goal": task.normalized_goal, "correlation_id": task.correlation_id},
            task_id=task_id,
        )
        return task

    # Backward-compatible session creation
    def create_session(
        self,
        user_request: str,
        normalized_goal: Optional[str] = None,
        priority: TaskPriority = TaskPriority.NORMAL,
    ) -> CanonicalTask:
        return self.create_task(
            original_request=user_request,
            normalized_goal=normalized_goal,
            priority=priority,
        )

    def get_task(self, task_id: str) -> Optional[CanonicalTask]:
        return self._tasks.get(task_id)

    get_session = get_task

    def get_active_task(self) -> Optional[CanonicalTask]:
        if self._active_task_id:
            task = self._tasks.get(self._active_task_id)
            if task and task.status.is_active():
                return task
        return None

    get_active_session = get_active_task

    def transition_task_state(self, task_id: str, new_status: TaskStatus | str, reason: str = "") -> TaskStatus:
        task = self.get_task(task_id)
        if not task:
            raise KeyError(f"Task '{task_id}' not found")
        res = task.transition_to(new_status, reason)
        self._checkpoint(task)
        return res

    async def _execute_single_step(
        self,
        step: TaskStep,
        task: CanonicalTask,
        step_executor: Optional[Callable[[TaskStep, CanonicalTask], Coroutine[Any, Any, Dict[str, Any]]]],
        t0: float,
    ) -> Dict[str, Any]:
        step.status = "RUNNING"
        step.started_at = time.time()
        task.current_step_id = step.step_id
        task.active_tool = step.tool_name

        # Duplicate-action prevention: skip if an identical step already COMPLETED in this task
        if not step.inputs.get("allow_duplicate"):
            sig = _step_signature(step)
            for prev in task.steps:
                if prev.step_id != step.step_id and prev.status == "COMPLETED" and _step_signature(prev) == sig:
                    obs = prev.observation or f"Deduplicated {step.tool_name}; reused completed result."
                    out = dict(prev.outputs or {})
                    out["deduplicated"] = True
                    task.complete_step(
                        step.step_id,
                        observation=obs,
                        evidence=prev.evidence,
                        verified=prev.verified,
                        output=out,
                    )
                    return {"success": True, "deduplicated": True, "res": out}

        attempt = 0
        step_success = False
        last_err = None
        final_res: Dict[str, Any] = {}

        async def _invoke_step() -> Dict[str, Any]:
            if step_executor:
                return await asyncio.wait_for(step_executor(step, task), timeout=remaining_budget)
            if step.delegation_id:
                from specialized_agents import agent_team_orchestrator
                return await asyncio.wait_for(
                    agent_team_orchestrator.execute_delegation(
                        step.delegation_id,
                        context={
                            "step": step.to_dict(),
                            "task_id": task.task_id,
                            "correlation_id": task.correlation_id,
                            "tool_name": step.tool_name,
                            "arguments": step.arguments,
                            "target": step.arguments.get("target") or step.arguments.get("app_name") or step.arguments.get("q") or "",
                        }
                    ),
                    timeout=remaining_budget,
                )
            from types import SimpleNamespace
            from tool_registry import tool_registry
            grants_map = task.metadata.get("permission_grants") if isinstance(task.metadata, dict) else None
            step_grant = grants_map.get(step.step_id) if isinstance(grants_map, dict) else None
            exec_ctx = SimpleNamespace(
                cancel_event=task.cancel_event,
                permission_granted=bool((step.arguments or {}).get("permission_granted", False)),
                permission_grant=step_grant,
            )
            return await asyncio.wait_for(
                tool_registry.execute(step.tool_name, step.arguments, context=exec_ctx),
                timeout=remaining_budget,
            )

        while attempt <= (step.max_retries if step.retry_safe else 0):
            attempt += 1
            step.retries_attempted = attempt - 1
            remaining_budget = max(0.001, task.timeout_seconds - (time.time() - t0))
            try:
                if step.tool_name in _NON_PARALLEL_TOOLS:
                    async with self._gui_lock:
                        res = await _invoke_step()
                else:
                    res = await _invoke_step()

                final_res = res or {}
                if final_res.get("permission_required") or final_res.get("requires_permission"):
                    return {"success": False, "permission_required": True, "res": final_res}

                if final_res.get("cancelled") or task.cancel_event.is_set():
                    step.status = "CANCELLED"
                    step.error = final_res.get("error") or "Step cancelled."
                    return {"success": False, "cancelled": True, "error": step.error, "res": final_res}

                if final_res.get("outcome") == "unknown":
                    step.retry_safe = False
                    step.status = "INTERRUPTED"
                    step.error = final_res.get("error") or "Action outcome unknown after connection loss; do not blindly retry."
                    task.error_category = "UNKNOWN_OUTCOME"
                    return {"success": False, "unknown_outcome": True, "error": step.error, "res": final_res}

                if final_res.get("success", True):
                    is_verified = bool(
                        final_res.get("verified", True) is not False
                        and final_res.get("status") != "EXECUTED_UNVERIFIED"
                    )
                    step_success = True
                    obs = final_res.get("message") or final_res.get("observation") or f"Executed {step.tool_name}"
                    ev = final_res.get("evidence") or ""
                    task.complete_step(step.step_id, observation=obs, evidence=ev, verified=is_verified, output=final_res)
                    return {"success": True, "verified": is_verified, "res": final_res}
                else:
                    last_err = final_res.get("error") or final_res.get("message") or "Verification failed or tool error"
            except asyncio.TimeoutError:
                last_err = f"Step timed out after {task.timeout_seconds}s execution budget"
                task.error_category = "TIMEOUT"
                break
            except Exception as ex:
                last_err = str(ex)

            if attempt <= (step.max_retries if step.retry_safe else 0):
                await asyncio.sleep(0.1)

        task.fail_step(step.step_id, error=str(last_err))
        return {"success": False, "error": last_err, "res": final_res}

    async def execute_task(
        self,
        task: CanonicalTask,
        step_executor: Optional[Callable[[TaskStep, CanonicalTask], Coroutine[Any, Any, Dict[str, Any]]]] = None,
        parallel_independent: bool = True,
        max_parallel_steps: int = 4,
        replan_fn: Optional[Callable[[CanonicalTask, TaskStep, str], Coroutine[Any, Any, Optional[Any]]]] = None,
        progress_cb: Optional[Callable[[Dict[str, Any]], Any]] = None,
    ) -> Dict[str, Any]:
        """Execute task steps with dependency enforcement, per-step checkpointing, and idempotent resume."""
        # Do not blindly re-execute tasks that have an interrupted RUNNING step
        interrupted_steps = [s for s in task.steps if s.status == "INTERRUPTED"]
        if interrupted_steps:
            first_int = interrupted_steps[0]
            task.error = first_int.error or f"Step {first_int.step_id} ({first_int.name}) was interrupted; manual confirmation or verification required before resume."
            task.error_category = "INTERRUPTED"
            if task.status != TaskStatus.BLOCKED:
                task.transition_to(TaskStatus.BLOCKED, task.error)
            self._checkpoint(task)
            return {
                "success": False,
                "status": "BLOCKED",
                "interrupted_step_id": first_int.step_id,
                "error": task.error,
                "task_id": task.task_id,
            }

        task.transition_to(TaskStatus.RUNNING, "Starting sequential task execution")
        self._checkpoint(task)

        t0 = time.time()
        completed_step_ids: Set[int] = {s.step_id for s in task.steps if s.status == "COMPLETED"}
        if task.steps:
            task.progress = len(completed_step_ids) / len(task.steps)

        async def _emit_progress(event_kind: str, step_obj: Optional[TaskStep] = None) -> None:
            if progress_cb is None:
                return
            completed_cnt = sum(1 for s in task.steps if s.status == "COMPLETED")
            total_cnt = len(task.steps)
            payload = {
                "event": event_kind,
                "task_id": task.task_id,
                "task_title": task.normalized_goal or task.original_request,
                "task_status": task.status.value if hasattr(task.status, "value") else str(task.status),
                "progress": round(task.progress, 3),
                "verified": bool(task.final_verification),
                "completed_steps": completed_cnt,
                "total_steps": total_cnt,
                "current_step": {
                    "step_id": step_obj.step_id,
                    "name": step_obj.name,
                    "status": step_obj.status,
                    "verified": step_obj.verified,
                } if step_obj is not None else None,
                "steps": [
                    {
                        "step_id": s.step_id,
                        "name": s.name,
                        "status": s.status,
                        "verified": s.verified,
                    }
                    for s in task.steps
                ],
            }
            try:
                out = progress_cb(payload)
                if asyncio.iscoroutine(out):
                    await out
            except Exception:
                pass

        def _cancel_remaining_steps() -> None:
            for rem in task.steps:
                if rem.status in ("PENDING", "CREATED", "READY", "RUNNING"):
                    rem.status = "CANCELLED"
                    rem.error = rem.error or "Cancelled by user."

        async def _try_replan(failed_step: TaskStep, err_msg: str) -> bool:
            if replan_fn is None or failed_step.tool_name in _NON_PARALLEL_TOOLS:
                return False
            # Never replan around permission denials or uncertain/interrupted external actions.
            err_cat = (getattr(failed_step, "error_category", "") or "").upper()
            if err_cat in ("PERMISSION_DENIED", "DENIED", "INTERRUPTED", "UNCERTAIN"):
                return False
            if failed_step.status in ("DENIED", "INTERRUPTED"):
                return False
            if "permission denied" in (err_msg or "").lower():
                return False
            try:
                new_plan = await replan_fn(task, failed_step, err_msg)
            except Exception:
                return False
            if not new_plan or not getattr(new_plan, "steps", None):
                return False

            completed_sigs: Dict[str, int] = {
                _step_signature(s): s.step_id for s in task.steps if s.status == "COMPLETED"
            }
            failed_step.status = "SKIPPED"
            failed_step.error = f"Replaced after failure: {err_msg}"
            max_id = max((s.step_id for s in task.steps), default=0)
            id_map: Dict[int, int] = {}
            kept_steps: List[Any] = []
            for ns in new_plan.steps:
                sig = _step_signature(ns)
                if sig in completed_sigs:
                    # Remap downstream dependencies to the already-completed step.
                    id_map[ns.step_id] = completed_sigs[sig]
                    continue
                max_id += 1
                id_map[ns.step_id] = max_id
                ns.step_id = max_id
                kept_steps.append(ns)
            if not kept_steps:
                return False
            for ns in kept_steps:
                ns.depends_on = [id_map[d] for d in ns.depends_on if d in id_map]
                ns.status = "PENDING"
                task.steps.append(ns)
            self._checkpoint(task)
            return True

        while True:
            # Check cancellation
            if task.cancel_event.is_set():
                _cancel_remaining_steps()
                task.transition_to(TaskStatus.CANCELLED, "Cancelled by user before step execution")
                self._checkpoint(task)
                return {"success": False, "status": "CANCELLED", "task_id": task.task_id}

            # Check timeout
            if (time.time() - t0) > task.timeout_seconds:
                task.error_category = "TIMEOUT"
                task.error = f"Task timed out after {task.timeout_seconds}s"
                task.transition_to(TaskStatus.FAILED, task.error)
                self._checkpoint(task)
                return {"success": False, "status": "FAILED", "error": task.error, "task_id": task.task_id}

            pending_steps = [s for s in task.steps if s.status in ("PENDING", "CREATED", "READY")]
            if not pending_steps:
                break

            # Find ready steps whose dependencies are all satisfied
            completed_or_skipped = completed_step_ids | {s.step_id for s in task.steps if s.status == "SKIPPED"}
            ready_steps = [s for s in pending_steps if all(d in completed_or_skipped for d in s.depends_on)]

            if not ready_steps:
                # No steps can make progress (unmet dependencies)
                blocked_step = pending_steps[0]
                unmet = [d for d in blocked_step.depends_on if d not in completed_or_skipped]
                blocked_step.status = "BLOCKED"
                blocked_step.error = f"Dependency step {unmet[0] if unmet else 'unknown'} was not satisfied"
                task.transition_to(TaskStatus.BLOCKED, f"Blocked on step {blocked_step.step_id} dependency {unmet[0] if unmet else 'unknown'}")
                self._checkpoint(task)
                return {"success": False, "status": "BLOCKED", "step_id": blocked_step.step_id, "task_id": task.task_id}

            # If parallel_independent is enabled, batch genuinely independent non-mutating steps
            # with non-conflicting resources, bounded by max_parallel_steps.
            batch: List[TaskStep] = []
            if parallel_independent and len(ready_steps) > 1:
                concurrent_roles = {"RESEARCH", "NEWS_INFO", "PLANNING", "VERIFICATION", "MARKET"}
                seen_resources: Set[str] = set()
                bg_ready: List[TaskStep] = []
                for s in ready_steps:
                    if s.tool_name in _NON_PARALLEL_TOOLS:
                        continue
                    is_concurrent = (s.owner_role in concurrent_roles) or (s.role in concurrent_roles)
                    if not is_concurrent:
                        continue
                    rk = _step_resource_key(s)
                    if rk and rk in seen_resources:
                        continue
                    if rk:
                        seen_resources.add(rk)
                    bg_ready.append(s)
                    if len(bg_ready) >= max(1, int(max_parallel_steps)):
                        break
                batch = bg_ready if len(bg_ready) > 1 else [ready_steps[0]]
            else:
                batch = [ready_steps[0]]

            if len(batch) == 1:
                step = batch[0]
                step_res = await self._execute_single_step(step, task, step_executor, t0)
                if step_res.get("cancelled") or task.cancel_event.is_set():
                    _cancel_remaining_steps()
                    task.transition_to(TaskStatus.CANCELLED, step_res.get("error") or "Cancelled during step execution")
                    self._checkpoint(task)
                    return {"success": False, "status": "CANCELLED", "step_id": step.step_id, "task_id": task.task_id}
                if step_res.get("unknown_outcome"):
                    task.error = f"Step {step.step_id} ({step.name}) has unknown outcome: {step_res.get('error')}"
                    task.transition_to(TaskStatus.BLOCKED, task.error)
                    self._checkpoint(task)
                    return {"success": False, "status": "BLOCKED", "unknown_outcome": True, "step_id": step.step_id, "error": task.error, "task_id": task.task_id}
                if step_res.get("permission_required"):
                    step.status = "PENDING"
                    task.transition_to(TaskStatus.WAITING, f"Waiting permission for {step.name}")
                    self._checkpoint(task)
                    return {"success": False, "status": "WAITING", "permission_required": True, "step_id": step.step_id, "task_id": task.task_id}
                if step_res.get("success"):
                    completed_step_ids.add(step.step_id)
                    task.current_step_index = len(completed_step_ids)
                    self._checkpoint(task)
                    await _emit_progress("step_completed", step)
                else:
                    last_err = step_res.get("error") or "Step execution failed"
                    if await _try_replan(step, last_err):
                        continue
                    task.error = f"Step {step.step_id} ({step.name}) failed: {last_err}"
                    if not task.error_category:
                        task.error_category = "TOOL_ERROR"
                    task.transition_to(TaskStatus.FAILED, task.error)
                    self._checkpoint(task)
                    return {"success": False, "status": "FAILED", "error": task.error, "task_id": task.task_id}
            else:
                sem = asyncio.Semaphore(max(1, int(max_parallel_steps)))

                async def _run_bounded(st: TaskStep) -> Dict[str, Any]:
                    async with sem:
                        return await self._execute_single_step(st, task, step_executor, t0)

                results = await asyncio.gather(*[_run_bounded(s) for s in batch])
                any_failed = False
                failed_step_obj: Optional[TaskStep] = None
                failed_err_msg = ""
                for s, step_res in zip(batch, results):
                    if step_res.get("cancelled") or task.cancel_event.is_set():
                        _cancel_remaining_steps()
                        task.transition_to(TaskStatus.CANCELLED, step_res.get("error") or "Cancelled during step execution")
                        self._checkpoint(task)
                        return {"success": False, "status": "CANCELLED", "step_id": s.step_id, "task_id": task.task_id}
                    if step_res.get("unknown_outcome"):
                        task.error = f"Step {s.step_id} ({s.name}) has unknown outcome: {step_res.get('error')}"
                        task.transition_to(TaskStatus.BLOCKED, task.error)
                        self._checkpoint(task)
                        return {"success": False, "status": "BLOCKED", "unknown_outcome": True, "step_id": s.step_id, "error": task.error, "task_id": task.task_id}
                    if step_res.get("permission_required"):
                        s.status = "PENDING"
                        task.transition_to(TaskStatus.WAITING, f"Waiting permission for {s.name}")
                        self._checkpoint(task)
                        return {"success": False, "status": "WAITING", "permission_required": True, "step_id": s.step_id, "task_id": task.task_id}
                    if step_res.get("success"):
                        completed_step_ids.add(s.step_id)
                    else:
                        any_failed = True
                        failed_step_obj = s
                        failed_err_msg = step_res.get("error") or "Step execution failed"
                        task.error = f"Step {s.step_id} ({s.name}) failed: {failed_err_msg}"

                task.current_step_index = len(completed_step_ids)
                if any_failed:
                    if failed_step_obj is not None and await _try_replan(failed_step_obj, failed_err_msg):
                        await _emit_progress("step_replanned", failed_step_obj)
                        continue
                    if not task.error_category:
                        task.error_category = "TOOL_ERROR"
                    task.transition_to(TaskStatus.FAILED, task.error)
                    self._checkpoint(task)
                    await _emit_progress("task_failed", failed_step_obj)
                    return {"success": False, "status": "FAILED", "error": task.error, "task_id": task.task_id}
                self._checkpoint(task)
                await _emit_progress("batch_completed", batch[-1])

        # All steps completed (honest verification: only True if all completed steps verified)
        completed_list = [s for s in task.steps if s.status == "COMPLETED"]
        verified_count = sum(1 for s in completed_list if s.verified)
        unverified_count = len(completed_list) - verified_count
        all_verified = bool(completed_list) and (unverified_count == 0)
        task.transition_to(TaskStatus.VERIFYING, "Verifying task outcome")
        task.final_verification = all_verified
        task.transition_to(
            TaskStatus.SUCCEEDED,
            "All steps executed and verified successfully"
            if all_verified
            else f"All steps executed ({verified_count} verified, {unverified_count} unverified)",
        )
        task.final_outcome = {
            "success": True,
            "verified": all_verified,
            "steps_completed": len(completed_list),
            "steps_verified": verified_count,
            "steps_unverified": unverified_count,
            "evidence": task.evidence,
        }
        self._checkpoint(task)
        await _emit_progress("task_completed")
        return {
            "success": True,
            "verified": all_verified,
            "status": "SUCCEEDED",
            "steps_completed": len(completed_list),
            "steps_verified": verified_count,
            "steps_unverified": unverified_count,
            "task_id": task.task_id,
            "evidence": task.evidence,
        }

    async def execute_tasks_concurrently(
        self,
        tasks: List[CanonicalTask],
        step_executor: Optional[Callable[[TaskStep, CanonicalTask], Coroutine[Any, Any, Dict[str, Any]]]] = None,
        max_concurrent_tasks: int = 3,
        parallel_independent: bool = True,
        max_parallel_steps: int = 4,
        replan_fn: Optional[Callable[[CanonicalTask, TaskStep, str], Coroutine[Any, Any, Optional[Any]]]] = None,
        progress_cb: Optional[Callable[[Dict[str, Any]], Any]] = None,
    ) -> Dict[str, Any]:
        """Execute multiple independent CanonicalTasks concurrently with failure isolation and serialized GUI lock."""
        if not tasks:
            return {"success": True, "tasks": {}, "completed_tasks": 0, "failed_tasks": 0}
        sem = asyncio.Semaphore(max(1, int(max_concurrent_tasks)))

        async def _run_one(t: CanonicalTask) -> Tuple[str, Dict[str, Any]]:
            async with sem:
                try:
                    res = await self.execute_task(
                        t,
                        step_executor=step_executor,
                        parallel_independent=parallel_independent,
                        max_parallel_steps=max_parallel_steps,
                        replan_fn=replan_fn,
                        progress_cb=progress_cb,
                    )
                    return t.task_id, res
                except Exception as exc:
                    t.error = str(exc)
                    if t.status.is_active():
                        try:
                            t.transition_to(TaskStatus.FAILED, str(exc))
                        except Exception:
                            pass
                    self._checkpoint(t)
                    return t.task_id, {"success": False, "status": "FAILED", "error": str(exc), "task_id": t.task_id}

        pairs = await asyncio.gather(*[_run_one(t) for t in tasks])
        results = dict(pairs)
        completed_tasks = sum(1 for r in results.values() if r.get("success"))
        failed_tasks = len(results) - completed_tasks
        return {
            "success": failed_tasks == 0,
            "completed_tasks": completed_tasks,
            "failed_tasks": failed_tasks,
            "tasks": results,
        }

    async def cancel_task(self, task_id: str, reason: str = "User request") -> bool:
        task = self.get_task(task_id)
        if not task or task.status.is_terminal():
            return False

        task.cancel_event.set()
        if task.asyncio_task and not task.asyncio_task.done():
            task.asyncio_task.cancel()

        try:
            from specialized_agents import agent_team_orchestrator
            agent_team_orchestrator.cancel_delegations_for_task(task.task_id)
        except Exception:
            pass

        try:
            from computer_use.freefall_worker import get_computer_control_worker
            worker = get_computer_control_worker()
            if worker.is_ready and worker.bridge is not None:
                await worker.bridge.cancel_active_operations(reason=reason)
        except Exception:
            pass

        task.transition_to(TaskStatus.CANCELLED, reason)
        self._checkpoint(task)
        voice_event_bus.emit(
            VoiceEventType.TASK_CANCELLED,
            {"task_id": task.task_id, "reason": reason},
            task_id=task.task_id,
        )
        return True

    async def cancel_all(self, reason: str = "User request") -> List[CanonicalTask]:
        """Cancel all active tasks immediately."""
        cancelled = []
        for task in list(self._tasks.values()):
            if task.status.is_active():
                await self.cancel_task(task.task_id, reason=reason)
                cancelled.append(task)
        return cancelled

    def get_status_summary(self) -> str:
        """Concise spoken status summary for conversational queries."""
        active = self.get_active_task()
        if not active:
            return "No active tasks. Ready for your command."

        pct = int(active.progress * 100)
        curr = active.current_objective or active.normalized_goal
        if pct > 0:
            return f"Working on {curr}, {pct}% complete."
        return f"Currently on it: {curr}."

    async def dispatch_from_queue(self) -> Optional[CanonicalTask]:
        """Check voice task queue and start the next valid queued task."""
        try:
            from task_manager import voice_task_queue
            v_task = voice_task_queue.pop_next()
            if not v_task:
                return None

            task = self.create_task(
                original_request=v_task.user_request,
                correlation_id=v_task.turn_metadata.get("correlation_id", ""),
                metadata={"from_voice_queue": True, **v_task.turn_metadata},
            )
            return task
        except Exception:
            return None


# Global authoritative singleton instance
task_orchestrator = TaskOrchestrator()
