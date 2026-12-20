"""Built-in safe Phase 2 core tools."""

from __future__ import annotations

import datetime

import psutil

from spidy.memory.service import MemoryRejectedError, MemoryService

from .registry import RiskLevel, ToolRegistry, ToolResult, ToolSpec


def register_core_tools(registry: ToolRegistry, memory: MemoryService) -> None:
    """Register read-only system and memory tools into the registry."""

    def _current_datetime() -> ToolResult:
        now = datetime.datetime.now().astimezone()
        return ToolResult(
            tool_name="get_current_datetime",
            ok=True,
            verified=True,
            output={
                "iso": now.isoformat(),
                "date": now.date().isoformat(),
                "weekday": now.strftime("%A"),
            },
            message=f"It is {now.strftime('%A, %B %d, %Y at %I:%M %p')}.",
        )

    def _system_summary() -> ToolResult:
        cpu = psutil.cpu_percent(interval=0.1)
        mem = psutil.virtual_memory()
        disk = psutil.disk_usage("/")
        return ToolResult(
            tool_name="get_system_summary",
            ok=True,
            verified=True,
            output={
                "cpu_percent": round(cpu, 1),
                "ram_percent": round(mem.percent, 1),
                "ram_used_gb": round(mem.used / (1024**3), 2),
                "ram_total_gb": round(mem.total / (1024**3), 2),
                "disk_free_gb": round(disk.free / (1024**3), 2),
            },
            message=(
                f"CPU {cpu:.1f}%, RAM {mem.percent:.1f}%, "
                f"Disk free {disk.free / (1024**3):.1f} GB."
            ),
        )

    def _remember_fact(key: str, value: str, category: str = "user_facts") -> ToolResult:
        try:
            memory.remember_fact(key=key, value=value, category=category)
        except (ValueError, MemoryRejectedError) as exc:
            return ToolResult(tool_name="remember_fact", ok=False, verified=False, error=str(exc))
        saved = memory.get_fact(key)
        return ToolResult(
            tool_name="remember_fact",
            ok=saved is not None,
            verified=saved is not None,
            output=saved,
            message=f"Remembered {key}." if saved else "Could not verify saved memory.",
        )

    def _recall_memory(query: str = "") -> ToolResult:
        facts = memory.list_facts(limit=12)
        events = memory.recall_events(query=query, limit=8)
        return ToolResult(
            tool_name="recall_memory",
            ok=True,
            verified=True,
            output={"facts": facts, "events": events},
            message=f"Retrieved {len(facts)} fact(s) and {len(events)} recent event(s).",
        )

    registry.register(
        ToolSpec(
            name="get_current_datetime",
            description="Get the current local date, day of week, and time from the host clock.",
            parameters={},
            risk=RiskLevel.LOW,
            handler=_current_datetime,
        )
    )
    registry.register(
        ToolSpec(
            name="get_system_summary",
            description="Read current CPU, RAM, and disk free space statistics.",
            parameters={},
            risk=RiskLevel.LOW,
            handler=_system_summary,
        )
    )
    registry.register(
        ToolSpec(
            name="remember_fact",
            description="Store a non-secret user preference or fact in persistent memory.",
            parameters={
                "key": {"type": "string", "description": "Short key such as 'preferred_editor'."},
                "value": {
                    "type": "string",
                    "description": "Value to remember (never store secrets).",
                },
                "category": {"type": "string", "description": "Optional category name."},
            },
            required=["key", "value"],
            risk=RiskLevel.LOW,
            handler=_remember_fact,
        )
    )
    registry.register(
        ToolSpec(
            name="recall_memory",
            description=(
                "Search persistent facts and episodic events, "
                "supporting relative dates like 'yesterday'."
            ),
            parameters={
                "query": {"type": "string", "description": "Keyword or relative time phrase."},
            },
            risk=RiskLevel.LOW,
            handler=_recall_memory,
        )
    )
