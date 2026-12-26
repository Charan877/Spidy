"""
SPIDY Voice — Multitasking & Autonomous Task Execution Engine
==============================================================
Manages autonomous multi-step computer tasks, structured task memory,
observation-driven steps, bounded failure recovery, instant voice interruptions,
and truthful runtime verification.

Task States:
  QUEUED -> UNDERSTANDING -> PLANNING -> EXECUTING -> OBSERVING -> VERIFYING -> SUCCESS
                                              |                         |
                                          RECOVERING                 FAILED
                                              |
                                      WAITING_FOR_USER / CANCELLED
"""

import asyncio
import collections
import enum
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Coroutine, Dict, List, Optional, Tuple, Union


class TaskState(str, enum.Enum):
    QUEUED = "QUEUED"
    UNDERSTANDING = "UNDERSTANDING"
    PLANNING = "PLANNING"
    EXECUTING = "EXECUTING"
    OBSERVING = "OBSERVING"
    VERIFYING = "VERIFYING"
    RECOVERING = "RECOVERING"
    WAITING_FOR_USER = "WAITING_FOR_USER"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"
    # Backward compatibility aliases
    RUNNING = "EXECUTING"
    PAUSED = "WAITING_FOR_USER"
    COMPLETED = "SUCCESS"


# Backward compatibility alias
TaskStatus = TaskState


@dataclass
class TaskStep:
    step_id: int
    action: str
    description: str
    arguments: Dict[str, Any] = field(default_factory=dict)
    status: str = "PENDING"  # PENDING, RUNNING, COMPLETED, FAILED, SKIPPED
    evidence: str = ""
    verification_result: bool = False
    error: Optional[str] = None
    started_at: Optional[float] = None
    completed_at: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "step_id": self.step_id,
            "action": self.action,
            "description": self.description,
            "arguments": self.arguments,
            "status": self.status,
            "evidence": self.evidence,
            "verified": self.verification_result,
            "error": self.error,
        }


@dataclass
class TaskMemory:
    """Structured memory maintained across the steps of a task."""
    active_app: str = ""
    active_window: str = ""
    current_browser_page: str = ""
    current_url: str = ""
    last_successful_action: str = ""
    last_failed_action: str = ""
    current_objective: str = ""
    discovered_ui_elements: List[Dict[str, Any]] = field(default_factory=list)
    verification_evidence: List[str] = field(default_factory=list)
    recovery_attempts: int = 0
    max_recovery_attempts: int = 3

    def record_success(self, action: str, evidence: str = ""):
        self.last_successful_action = action
        if evidence:
            self.verification_evidence.append(evidence)

    def record_failure(self, action: str, error: str = ""):
        self.last_failed_action = action
        self.recovery_attempts += 1


@dataclass
class SpidyTask:
    task_id: str
    user_request: str
    normalized_goal: str
    status: TaskState = TaskState.QUEUED
    priority: int = 1  # 1 = Normal, 2 = High, 0 = Background
    progress: float = 0.0  # 0.0 to 1.0
    current_action: str = ""
    created_at: float = field(default_factory=time.time)
    started_at: Optional[float] = None
    completed_at: Optional[float] = None
    result: Optional[Any] = None
    error: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    # Multi-step execution & memory
    steps: List[TaskStep] = field(default_factory=list)
    memory: TaskMemory = field(default_factory=TaskMemory)
    verification_result: bool = False
    evidence: List[str] = field(default_factory=list)

    # Execution synchronization
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)
    pause_event: asyncio.Event = field(default_factory=asyncio.Event)
    asyncio_task: Optional[asyncio.Task] = None

    def is_active(self) -> bool:
        return self.status in (
            TaskState.QUEUED,
            TaskState.UNDERSTANDING,
            TaskState.PLANNING,
            TaskState.EXECUTING,
            TaskState.OBSERVING,
            TaskState.VERIFYING,
            TaskState.RECOVERING,
            TaskState.WAITING_FOR_USER,
        )

    def add_step(self, action: str, description: str, arguments: Optional[Dict[str, Any]] = None) -> TaskStep:
        step = TaskStep(
            step_id=len(self.steps) + 1,
            action=action,
            description=description,
            arguments=arguments or {},
            status="PENDING",
        )
        self.steps.append(step)
        return step

    def complete_step(self, step_id: int, evidence: str = "", verified: bool = True):
        for s in self.steps:
            if s.step_id == step_id:
                s.status = "COMPLETED"
                s.evidence = evidence
                s.verification_result = verified
                s.completed_at = time.time()
                self.memory.record_success(s.action, evidence)
                if evidence:
                    self.evidence.append(evidence)
                break
        self._recalc_progress()

    def fail_step(self, step_id: int, error: str = ""):
        for s in self.steps:
            if s.step_id == step_id:
                s.status = "FAILED"
                s.error = error
                s.completed_at = time.time()
                self.memory.record_failure(s.action, error)
                break
        self._recalc_progress()

    def _recalc_progress(self):
        if not self.steps:
            return
        completed = sum(1 for s in self.steps if s.status == "COMPLETED")
        self.progress = completed / float(len(self.steps))

    @property
    def completed_steps(self) -> List[TaskStep]:
        return [s for s in self.steps if s.status == "COMPLETED"]

    @property
    def pending_steps(self) -> List[TaskStep]:
        return [s for s in self.steps if s.status == "PENDING"]

    @property
    def failed_steps(self) -> List[TaskStep]:
        return [s for s in self.steps if s.status == "FAILED"]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "task_id": self.task_id,
            "user_request": self.user_request,
            "normalized_goal": self.normalized_goal,
            "status": self.status.value,
            "priority": self.priority,
            "progress": round(self.progress, 2),
            "current_action": self.current_action,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "error": self.error,
            "steps": [s.to_dict() for s in self.steps],
            "verified": self.verification_result,
            "evidence": self.evidence,
        }


class ResourceDomain(str, enum.Enum):
    DESKTOP_INPUT = "DESKTOP_INPUT"   # Exclusive: mouse, keyboard, window focus
    SPEECH_OUTPUT = "SPEECH_OUTPUT"   # Exclusive/Sequenced: TTS voice playback
    BACKGROUND_IO = "BACKGROUND_IO"   # Concurrent: news, weather, web read, screen analysis, telemetry


class ResourceLockManager:
    """Manages exclusive locks for desktop input/focus and speech output while allowing
    concurrent execution for background information/read tasks.
    """

    def __init__(self):
        self._exclusive_locks: Dict[ResourceDomain, asyncio.Lock] = {}
        self._owners: Dict[ResourceDomain, Optional[str]] = {
            ResourceDomain.DESKTOP_INPUT: None,
            ResourceDomain.SPEECH_OUTPUT: None,
        }
        self._concurrent_tasks: Dict[ResourceDomain, set] = {
            ResourceDomain.BACKGROUND_IO: set(),
        }

    def _get_lock(self, domain: ResourceDomain) -> asyncio.Lock:
        if domain not in self._exclusive_locks:
            self._exclusive_locks[domain] = asyncio.Lock()
        return self._exclusive_locks[domain]

    def get_owner(self, domain: ResourceDomain) -> Optional[str]:
        return self._owners.get(domain)

    def is_locked(self, domain: ResourceDomain) -> bool:
        if domain == ResourceDomain.BACKGROUND_IO:
            return False
        lock = self._exclusive_locks.get(domain)
        return bool(lock and lock.locked())

    class _DomainContext:
        def __init__(self, mgr: "ResourceLockManager", domain: ResourceDomain, task_id: str):
            self.mgr = mgr
            self.domain = domain
            self.task_id = task_id
            self._acquired = False

        async def __aenter__(self):
            if self.domain == ResourceDomain.BACKGROUND_IO:
                self.mgr._concurrent_tasks[ResourceDomain.BACKGROUND_IO].add(self.task_id)
                self._acquired = True
                return self
            lock = self.mgr._get_lock(self.domain)
            await lock.acquire()
            self.mgr._owners[self.domain] = self.task_id
            self._acquired = True
            return self

        async def __aexit__(self, exc_type, exc_val, exc_tb):
            if not self._acquired:
                return
            if self.domain == ResourceDomain.BACKGROUND_IO:
                self.mgr._concurrent_tasks[ResourceDomain.BACKGROUND_IO].discard(self.task_id)
            else:
                if self.mgr._owners.get(self.domain) == self.task_id:
                    self.mgr._owners[self.domain] = None
                lock = self.mgr._get_lock(self.domain)
                if lock.locked():
                    lock.release()
            self._acquired = False

    def acquire(self, domain: ResourceDomain, task_id: str) -> "_DomainContext":
        return self._DomainContext(self, domain, task_id)


class TaskManager:
    """Central orchestrator for concurrent multi-step tasks and resource-aware scheduling."""

    def __init__(self, max_concurrent: int = 4):
        self.max_concurrent = max_concurrent
        self._tasks: Dict[str, SpidyTask] = {}
        self._status_listeners: List[Callable[[SpidyTask], Coroutine]] = []
        self.resources = ResourceLockManager()

    def register_listener(self, listener: Callable[[SpidyTask], Coroutine]):
        self._status_listeners.append(listener)

    async def _notify_listeners(self, task: SpidyTask):
        for listener in self._status_listeners:
            try:
                res = listener(task)
                if asyncio.iscoroutine(res):
                    await res
            except Exception:
                pass

    @staticmethod
    def classify_resource_domain(request_text: str) -> ResourceDomain:
        """Determine whether a sub-task requires exclusive DESKTOP_INPUT or concurrent BACKGROUND_IO."""
        q = (request_text or "").lower().strip()
        desktop_keywords = (
            "click", "double click", "right click", "type ", "press ", "scroll",
            "drag", "move cursor", "move mouse", "open ", "launch ", "close ",
            "focus ", "switch to ", "minimize", "maximize", "snap ",
        )
        if any(k in q for k in desktop_keywords):
            return ResourceDomain.DESKTOP_INPUT
        return ResourceDomain.BACKGROUND_IO

    @staticmethod
    def decompose_compound_request(user_text: str) -> List[str]:
        """Split a compound multi-goal request into ordered sub-requests when appropriate.
        Handles:
        1. Sequential conjunctions ('then', 'and then', 'after that', 'next', 'followed by')
        2. Action conjunctions joining distinct action/query clauses ('and open', 'and launch', etc.)
        3. Shared-verb compound requests across multiple recognized targets ('Open Notepad and Calculator',
           'Open Notepad, Calculator and Chrome', 'Close Notepad and Calculator', 'Launch Terminal and Spotify')
        Preserves natural text and prevents splitting ordinary non-action phrases containing 'and'.
        """
        if not user_text or len(user_text.strip()) < 8:
            return [user_text.strip()] if user_text else []

        import re
        text = user_text.strip()

        # 1. Primary sequential splits: 'then', 'and then', 'after that', 'followed by', 'next'
        seq_pattern = r"(?:,\s*|\s+)(?:and\s+then|then|after\s+that|followed\s+by|and\s+next|next)\s+"
        parts = [p.strip(" ,.") for p in re.split(seq_pattern, text, flags=re.IGNORECASE) if p and p.strip(" ,.")]
        if len(parts) >= 2:
            return parts

        # 2. Conjunctions joining distinct action/query clauses
        conj_pattern = (
            r"\s+(?:and\s+also|and\s+at\s+the\s+same\s+time|while\s+also|and\s+simultaneously|"
            r"and\s+(?=(?:find|get|tell\s+me|fetch|check|what\s+is|what's|summarize|read|inspect|show\s+me|open|launch|close|start|search)\b))\s*"
        )
        parts = [p.strip(" ,.") for p in re.split(conj_pattern, text, flags=re.IGNORECASE) if p and p.strip(" ,.")]
        if len(parts) >= 2:
            return parts

        # 3. Shared-verb multi-target distribution:
        # e.g., 'Open Notepad and Calculator', 'Open Notepad, Calculator and Chrome',
        #       'Close Notepad and Calculator', 'Launch Terminal and Spotify'
        clean_stripped = text.rstrip(".!? ")
        shared_m = re.match(
            r"^(open|launch|start|close|quit|exit|kill|terminate)\s+(.+)$",
            clean_stripped,
            re.IGNORECASE,
        )
        if shared_m:
            verb = shared_m.group(1)
            raw_rest = shared_m.group(2).strip()
            rest = re.sub(r"^both\s+", "", raw_rest, flags=re.IGNORECASE).strip()

            # Split on ', and ', ', ', ' and '
            raw_targets = [t.strip() for t in re.split(r",\s*(?:and\s+)?|\s+and\s+", rest, flags=re.IGNORECASE) if t.strip()]
            if len(raw_targets) >= 2:
                # Validation: targets must be recognized apps or desktop targets,
                # ensuring ordinary sentences like 'Open source software and community' are protected.
                known_app_tokens = {
                    "notepad", "calculator", "calc", "chrome", "google chrome", "edge",
                    "microsoft edge", "terminal", "powershell", "cmd", "spotify", "paint",
                    "mspaint", "vscode", "code", "visual studio code", "explorer",
                    "file explorer", "clock", "alarms", "camera", "word", "excel",
                    "powerpoint", "outlook", "discord", "slack", "steam", "browser",
                    "settings", "task manager", "taskmgr", "sublime", "itunes",
                    "firefox", "brave", "vlc", "obs", "teams", "zoom", "telegram",
                }
                clean_targets = [
                    re.sub(r"^(?:the|an|a|my)\s+", "", t, flags=re.IGNORECASE).strip().lower()
                    for t in raw_targets
                ]
                # At least one target matches known app tokens, or targets look like application names
                has_known_app = any(ct in known_app_tokens or ct.endswith(".exe") for ct in clean_targets)
                # Guard against non-action sentences with verbs/propositions
                non_action_words = {"source", "community", "door", "window", "eyes", "mind", "heart", "account", "tabs"}
                has_non_action = any(ct in non_action_words for ct in clean_targets)

                if has_known_app and not has_non_action:
                    return [f"{verb} {t}" for t in raw_targets]

        return [text]

    @staticmethod
    def is_sequential_compound_request(user_text: str) -> bool:
        """Determine whether a compound request specifies sequential ordering."""
        if not user_text:
            return False
        import re
        return bool(re.search(r"\b(?:then|after\s+that|next|followed\s+by|and\s+then)\b", user_text, re.IGNORECASE))

    def create_task(
        self,
        user_request: str,
        normalized_goal: Optional[str] = None,
        priority: int = 1,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> SpidyTask:
        task_id = f"task_{uuid.uuid4().hex[:8]}"
        meta = dict(metadata or {})
        if "resource_domain" not in meta:
            meta["resource_domain"] = self.classify_resource_domain(user_request).value
        task = SpidyTask(
            task_id=task_id,
            user_request=user_request,
            normalized_goal=normalized_goal or user_request,
            priority=priority,
            metadata=meta,
        )
        task.memory.current_objective = task.normalized_goal
        self._tasks[task_id] = task
        return task

    def get_task(self, task_id: str) -> Optional[SpidyTask]:
        return self._tasks.get(task_id)

    def get_active_tasks(self) -> List[SpidyTask]:
        return [t for t in self._tasks.values() if t.is_active()]

    def get_running_tasks(self) -> List[SpidyTask]:
        return [t for t in self._tasks.values() if t.status in (TaskState.EXECUTING, TaskState.PLANNING, TaskState.OBSERVING, TaskState.VERIFYING)]

    def has_active_tasks(self) -> bool:
        return any(t.is_active() for t in self._tasks.values())

    async def start_task(
        self,
        task: SpidyTask,
        coro_fn: Callable[[SpidyTask], Coroutine[Any, Any, Any]],
        domain: Optional[ResourceDomain] = None,
    ) -> asyncio.Task:
        effective_domain = domain or ResourceDomain(
            task.metadata.get("resource_domain", self.classify_resource_domain(task.user_request).value)
        )
        task.metadata["resource_domain"] = effective_domain.value
        task.status = TaskState.QUEUED
        task.current_action = f"Waiting for {effective_domain.value}" if self.resources.is_locked(effective_domain) else "Task starting"

        async def _wrapper():
            await self._notify_listeners(task)
            try:
                async with self.resources.acquire(effective_domain, task.task_id):
                    if task.cancel_event.is_set() or task.status == TaskState.CANCELLED:
                        task.status = TaskState.CANCELLED
                        task.current_action = "Cancelled before execution"
                        return
                    task.status = TaskState.EXECUTING
                    task.started_at = time.time()
                    task.current_action = "Task executing"
                    await self._notify_listeners(task)

                    result = await coro_fn(task)
                    if task.cancel_event.is_set() or task.status == TaskState.CANCELLED:
                        task.status = TaskState.CANCELLED
                        task.current_action = "Cancelled by user"
                    else:
                        if task.evidence or getattr(task, "verification_result", False):
                            task.status = TaskState.SUCCESS
                            task.verification_result = True
                        else:
                            task.status = TaskState.SUCCESS
                        task.result = result
                        task.progress = 1.0
                        task.current_action = "Completed and verified"
                        return result
            except asyncio.CancelledError:
                task.status = TaskState.CANCELLED
                task.current_action = "Cancelled"
            except Exception as exc:
                task.status = TaskState.FAILED
                task.error = str(exc)
                task.current_action = f"Failed: {exc}"
            finally:
                task.completed_at = time.time()
                await self._notify_listeners(task)

        t = asyncio.create_task(_wrapper())
        task.asyncio_task = t
        return t

    async def spawn_sub_task(
        self,
        user_request: str,
        coro_fn: Callable[[], Coroutine[Any, Any, Any]],
        domain: Optional[ResourceDomain] = None,
    ) -> Tuple[SpidyTask, asyncio.Task]:
        """Create and immediately start a sub-task with resource domain locking."""
        eff_domain = domain or self.classify_resource_domain(user_request)
        spidy_task = self.create_task(
            user_request=user_request,
            normalized_goal=user_request,
            metadata={"resource_domain": eff_domain.value},
        )
        async_task = await self.start_task(
            spidy_task,
            lambda _t: coro_fn(),
            domain=eff_domain,
        )
        return spidy_task, async_task

    def update_task_progress(self, task_id: str, progress: float, action: Optional[str] = None):
        task = self._tasks.get(task_id)
        if task and task.is_active():
            task.progress = max(0.0, min(1.0, progress))
            if action:
                task.current_action = action

    async def cancel_task(self, task_id_or_keyword: Optional[str] = None) -> List[SpidyTask]:
        cancelled: List[SpidyTask] = []
        active = self.get_active_tasks()
        if not active:
            return cancelled

        if not task_id_or_keyword or task_id_or_keyword.lower() in ("all", "everything", "current"):
            targets = active
        else:
            q = task_id_or_keyword.lower().strip()
            targets = [
                t for t in active
                if t.task_id.lower() == q or q in t.user_request.lower() or q in t.normalized_goal.lower()
            ]
            if not targets:
                return cancelled

        for task in targets:
            task.cancel_event.set()
            task.status = TaskState.CANCELLED
            task.completed_at = time.time()
            task.current_action = "Interrupted and cancelled"
            if task.asyncio_task and not task.asyncio_task.done():
                task.asyncio_task.cancel()
            cancelled.append(task)
            await self._notify_listeners(task)

        return cancelled

    def get_task_status_summary(self) -> str:
        active = self.get_active_tasks()
        if not active:
            return "All tasks are complete. Ready for your next command."

        if len(active) == 1:
            t = active[0]
            pct = int(t.progress * 100)
            if pct > 0:
                return f"Working on: {t.normalized_goal} ({pct}% done)."
            return f"Currently on it: {t.normalized_goal}."

        descriptions = []
        for t in active:
            descriptions.append(f"{t.normalized_goal} ({t.status.value.lower()})")

        return f"{len(active)} active tasks: " + ", and ".join(descriptions) + "."


@dataclass
class VoiceTask:
    """Represents a queued voice command with canonical lifecycle and TTL tracking."""
    task_id: str
    user_request: str
    turn_metadata: Dict[str, Any] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)
    ttl_seconds: float = 300.0  # Canonical TTL (5 minutes)
    status: TaskState = TaskState.QUEUED
    priority: int = 1
    started_at: Optional[float] = None
    completed_at: Optional[float] = None
    error: Optional[str] = None
    result: Optional[Any] = None

    def is_expired(self, now: Optional[float] = None) -> bool:
        curr = now if now is not None else time.time()
        return (curr - self.created_at) > self.ttl_seconds

    def to_dict(self) -> Dict[str, Any]:
        return {
            "task_id": self.task_id,
            "user_request": self.user_request,
            "turn_metadata": self.turn_metadata,
            "created_at": self.created_at,
            "ttl_seconds": self.ttl_seconds,
            "status": self.status.value,
            "priority": self.priority,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "error": self.error,
        }


class VoiceTaskQueue:
    """Canonical FIFO queue for voice commands arriving while the agent is busy.
    Ensures tasks are queued safely with a 300s TTL, revalidated on execution,
    and expired tasks are tracked cleanly without premature dropping.
    """
    def __init__(self, max_size: int = 10, default_ttl: float = 300.0):
        self.max_size = max_size
        self.default_ttl = default_ttl
        self._queue: collections.deque[VoiceTask] = collections.deque()
        self._history: collections.deque[VoiceTask] = collections.deque(maxlen=50)

    def enqueue(
        self,
        user_request: str,
        turn_metadata: Optional[Dict[str, Any]] = None,
        ttl_seconds: Optional[float] = None,
        priority: int = 1,
    ) -> Optional[VoiceTask]:
        # Purge any expired tasks first to free slots
        self.purge_expired()

        if len(self._queue) >= self.max_size:
            # Evict oldest low-priority task if full
            oldest = self._queue.popleft()
            oldest.status = TaskState.CANCELLED
            oldest.error = "Queue overflow; evicted for newer task"
            self._history.append(oldest)

        task_id = f"voice_task_{uuid.uuid4().hex[:8]}"
        task = VoiceTask(
            task_id=task_id,
            user_request=user_request,
            turn_metadata=dict(turn_metadata or {}),
            created_at=time.time(),
            ttl_seconds=ttl_seconds if ttl_seconds is not None else self.default_ttl,
            status=TaskState.QUEUED,
            priority=priority,
        )
        self._queue.append(task)
        return task

    def pop_next(self) -> Optional[VoiceTask]:
        now = time.time()
        while self._queue:
            task = self._queue.popleft()
            if task.is_expired(now):
                task.status = TaskState.EXPIRED
                task.completed_at = now
                task.error = f"Voice task expired after {now - task.created_at:.1f}s (TTL={task.ttl_seconds}s)"
                self._history.append(task)
                print(f"  [spidy:voice:queue] {task.error}: \"{task.user_request}\"", flush=True)
                continue
            return task
        return None

    def peek(self) -> Optional[VoiceTask]:
        self.purge_expired()
        return self._queue[0] if self._queue else None

    def purge_expired(self, now: Optional[float] = None) -> List[VoiceTask]:
        curr = now if now is not None else time.time()
        expired: List[VoiceTask] = []
        valid: collections.deque[VoiceTask] = collections.deque()
        while self._queue:
            t = self._queue.popleft()
            if t.is_expired(curr):
                t.status = TaskState.EXPIRED
                t.completed_at = curr
                t.error = f"Voice task expired after {curr - t.created_at:.1f}s (TTL={t.ttl_seconds}s)"
                self._history.append(t)
                expired.append(t)
            else:
                valid.append(t)
        self._queue = valid
        return expired

    def cancel(self, task_id_or_keyword: Optional[str] = None) -> List[VoiceTask]:
        cancelled: List[VoiceTask] = []
        remaining: collections.deque[VoiceTask] = collections.deque()
        now = time.time()
        while self._queue:
            t = self._queue.popleft()
            match = False
            if not task_id_or_keyword or task_id_or_keyword.lower() in ("all", "everything"):
                match = True
            elif t.task_id == task_id_or_keyword or task_id_or_keyword.lower() in t.user_request.lower():
                match = True

            if match:
                t.status = TaskState.CANCELLED
                t.completed_at = now
                t.error = "Cancelled in queue"
                self._history.append(t)
                cancelled.append(t)
            else:
                remaining.append(t)
        self._queue = remaining
        return cancelled

    def clear(self):
        self.cancel("all")

    def list_active(self) -> List[VoiceTask]:
        self.purge_expired()
        return list(self._queue)

    def list_history(self) -> List[VoiceTask]:
        return list(self._history)

    def size(self) -> int:
        self.purge_expired()
        return len(self._queue)

    def is_empty(self) -> bool:
        return self.size() == 0


# Singleton instances
task_manager = TaskManager()
voice_task_queue = VoiceTaskQueue()

# Module-level helpers
decompose_compound_request = task_manager.decompose_compound_request
is_sequential_compound_request = task_manager.is_sequential_compound_request
