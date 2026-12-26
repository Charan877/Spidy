"""
SPIDY Voice — Internal Asynchronous Timer Service
================================================
Provides non-blocking, asynchronous desktop timers and countdown alarms.
Replaces shell Start-Sleep (which times out after 30s) with a persistent,
resilient, asyncio-backed timer system.

Features:
1. create_timer(duration_seconds, label): Non-blocking async timer.
2. cancel_timer(timer_id): Cancel an active countdown.
3. list_timers(): Enumerate active and completed timers.
4. Audible verbal alert and companion notification on completion.
"""

import asyncio
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional


@dataclass
class TimerEntry:
    timer_id: str
    label: str
    duration_seconds: int
    created_at: float
    target_time: float
    status: str = "RUNNING"  # "RUNNING", "COMPLETED", "CANCELLED"
    task: Optional[asyncio.Task] = None

    def remaining_seconds(self) -> int:
        if self.status != "RUNNING":
            return 0
        rem = self.target_time - time.time()
        return max(0, int(rem))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "timer_id": self.timer_id,
            "label": self.label,
            "duration_seconds": self.duration_seconds,
            "remaining_seconds": self.remaining_seconds(),
            "status": self.status,
            "created_at": self.created_at,
            "target_time": self.target_time,
        }


class TimerService:
    """Singleton service managing background countdown timers."""

    def __init__(self):
        self._timers: Dict[str, TimerEntry] = {}
        self._on_timer_completed: Optional[Callable[[TimerEntry], Any]] = None

    def set_completion_callback(self, cb: Callable[[TimerEntry], Any]):
        """Set callback invoked when any timer expires."""
        self._on_timer_completed = cb

    def create_timer(
        self,
        duration_seconds: int,
        label: str = "Timer",
    ) -> Dict[str, Any]:
        """Create and start a new asynchronous countdown timer."""
        if duration_seconds <= 0:
            return {"success": False, "error": "Timer duration must be greater than 0 seconds."}

        timer_id = f"timer_{int(time.time())}_{uuid.uuid4().hex[:4]}"
        now = time.time()
        target = now + duration_seconds

        entry = TimerEntry(
            timer_id=timer_id,
            label=label or "Timer",
            duration_seconds=duration_seconds,
            created_at=now,
            target_time=target,
            status="RUNNING",
        )

        async def _countdown():
            try:
                await asyncio.sleep(duration_seconds)
                entry.status = "COMPLETED"
                print(f"  [spidy:timer] Timer '{entry.label}' completed ({entry.duration_seconds}s)!", flush=True)
                if self._on_timer_completed:
                    try:
                        res = self._on_timer_completed(entry)
                        if asyncio.iscoroutine(res):
                            await res
                    except Exception as cb_err:
                        print(f"  [spidy:timer] Completion callback error: {cb_err}", flush=True)
            except asyncio.CancelledError:
                entry.status = "CANCELLED"
                print(f"  [spidy:timer] Timer '{entry.label}' was cancelled.", flush=True)

        try:
            loop = asyncio.get_running_loop()
            entry.task = loop.create_task(_countdown())
        except RuntimeError:
            # If no running loop in current thread, task will be scheduled by caller
            pass

        self._timers[timer_id] = entry
        print(f"  [spidy:timer] Started timer '{label}' for {duration_seconds} seconds (ID: {timer_id})", flush=True)
        return {
            "success": True,
            "timer_id": timer_id,
            "label": label,
            "duration_seconds": duration_seconds,
            "message": f"Timer set for {self._format_duration(duration_seconds)} ({label}).",
        }

    def cancel_timer(self, timer_id: str) -> Dict[str, Any]:
        """Cancel an active countdown timer."""
        entry = self._timers.get(timer_id)
        if not entry:
            # Check if user passed label or partial id
            for tid, t in self._timers.items():
                if timer_id.lower() in t.label.lower() and t.status == "RUNNING":
                    entry = t
                    timer_id = tid
                    break

        if not entry or entry.status != "RUNNING":
            return {"success": False, "error": f"No active timer found with identifier '{timer_id}'."}

        if entry.task and not entry.task.done():
            entry.task.cancel()
        entry.status = "CANCELLED"
        return {
            "success": True,
            "timer_id": timer_id,
            "label": entry.label,
            "message": f"Timer '{entry.label}' cancelled.",
        }

    def list_timers(self) -> List[Dict[str, Any]]:
        """Return list of all timers and remaining times."""
        return [t.to_dict() for t in self._timers.values()]

    def get_active_timers(self) -> List[Dict[str, Any]]:
        """Return list of currently running timers."""
        return [t.to_dict() for t in self._timers.values() if t.status == "RUNNING"]

    @staticmethod
    def _format_duration(seconds: int) -> str:
        if seconds < 60:
            return f"{seconds} seconds"
        mins = seconds // 60
        rem_sec = seconds % 60
        if rem_sec == 0:
            return f"{mins} minute{'s' if mins != 1 else ''}"
        return f"{mins}m {rem_sec}s"


# Singleton instance
timer_service = TimerService()
