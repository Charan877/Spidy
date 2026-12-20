"""Typed, permission-gated tool execution framework with honest verification."""

from __future__ import annotations

import asyncio
import inspect
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol


class RiskLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


@dataclass(frozen=True)
class ToolResult:
    """Explicit outcome separating execution attempt from independent verification."""

    tool_name: str
    ok: bool
    attempted: bool = True
    verified: bool = False
    output: Any = None
    message: str = ""
    error: str = ""
    denied: bool = False


class ApprovalGate(Protocol):
    """Authority consulted before executing MEDIUM+ risk tools."""

    async def approve(self, tool_name: str, risk: RiskLevel, arguments: dict[str, Any]) -> bool: ...


ToolHandler = Callable[..., Any]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]
    required: list[str] = field(default_factory=list)
    risk: RiskLevel = RiskLevel.LOW
    handler: ToolHandler = field(default=lambda **_: None)
    timeout_seconds: float = 20.0

    def to_openai_schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": {
                    "type": "object",
                    "properties": self.parameters,
                    "required": list(self.required),
                },
            },
        }


class ToolRegistry:
    """Registers, validates, gates, and executes tools with error & timeout isolation."""

    def __init__(self, approval_gate: ApprovalGate | None = None) -> None:
        self._tools: dict[str, ToolSpec] = {}
        self.approval_gate = approval_gate

    def register(self, spec: ToolSpec) -> None:
        if not spec.name or not spec.name.strip():
            raise ValueError("Tool name cannot be empty.")
        self._tools[spec.name.strip()] = spec

    def get(self, name: str) -> ToolSpec | None:
        return self._tools.get(name)

    def names(self) -> list[str]:
        return sorted(self._tools.keys())

    def schemas(self, names: list[str] | None = None) -> list[dict[str, Any]]:
        selected = (
            [self._tools[n] for n in names if n in self._tools]
            if names
            else list(self._tools.values())
        )
        return [t.to_openai_schema() for t in selected]

    async def execute(self, name: str, arguments: dict[str, Any] | None = None) -> ToolResult:
        spec = self._tools.get(name)
        if spec is None:
            return ToolResult(
                tool_name=name,
                ok=False,
                attempted=False,
                verified=False,
                error=f"Unknown tool '{name}'.",
            )

        args = dict(arguments or {})
        missing = [req for req in spec.required if req not in args or args[req] is None]
        if missing:
            return ToolResult(
                tool_name=name,
                ok=False,
                attempted=False,
                verified=False,
                error=f"Missing required argument(s): {', '.join(missing)}",
            )

        # Enforce single approval authority for non-LOW risk tools
        if spec.risk != RiskLevel.LOW:
            if self.approval_gate is None:
                return ToolResult(
                    tool_name=name,
                    ok=False,
                    attempted=False,
                    verified=False,
                    denied=True,
                    error=(
                        f"Action '{name}' requires explicit approval ({spec.risk.value}), "
                        "but no approval gate is attached."
                    ),
                )
            approved = await self.approval_gate.approve(name, spec.risk, args)
            if not approved:
                return ToolResult(
                    tool_name=name,
                    ok=False,
                    attempted=False,
                    verified=False,
                    denied=True,
                    message=f"User denied '{name}'.",
                    error="Permission denied.",
                )

        try:
            call = spec.handler(**args)
            if inspect.isawaitable(call):
                res = await asyncio.wait_for(call, timeout=spec.timeout_seconds)
            else:
                res = await asyncio.wait_for(
                    asyncio.to_thread(lambda: call), timeout=spec.timeout_seconds
                )
        except TimeoutError:
            return ToolResult(
                tool_name=name,
                ok=False,
                attempted=True,
                verified=False,
                error=f"Tool '{name}' timed out after {spec.timeout_seconds:.1f}s.",
            )
        except Exception as exc:
            return ToolResult(
                tool_name=name,
                ok=False,
                attempted=True,
                verified=False,
                error=f"{type(exc).__name__}: {exc}",
            )

        if isinstance(res, ToolResult):
            return res
        if isinstance(res, dict):
            return ToolResult(
                tool_name=name,
                ok=bool(res.get("ok", True)),
                attempted=True,
                verified=bool(res.get("verified", False)),
                output=res.get("output", res),
                message=str(res.get("message", "")),
                error=str(res.get("error", "")),
            )
        return ToolResult(tool_name=name, ok=True, attempted=True, verified=False, output=res)
