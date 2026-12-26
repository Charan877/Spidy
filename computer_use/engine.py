"""SPIDY Phase B3 — Unified Hybrid Computer-Use Engine."""

from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from action_verifier import ActionVerifier
from computer_use.strategy import (
    InteractionStrategy,
    InteractionStrategySelector,
    StrategyDecision,
)
from desktop_context import DesktopContext, DesktopContextProvider, desktop_context_provider
from execution_state import ActionEvidence, ActionRecord, ExecutionState, StateTransitionGuard
from loop_guard import LoopGuard
from voice_permissions import PermissionGrant, RiskLevel, validate_permission_grant


@dataclass
class HybridActionResult:
    """Concise, JSON-serializable outcome returned by HybridComputerUseEngine."""

    success: bool
    verified: bool
    action: str
    strategy_used: str
    reason: str
    executed: bool = False
    outcome: str = "failed"  # accepted | executed | verified | failed | cancelled | unknown
    status: str = "FAILED"   # REJECTED | CANCELLED | FAILED | EXECUTED_UNVERIFIED | VERIFIED
    verification_status: str = "unverified"
    verification_method: str = "none"
    evidence: Optional[Dict[str, Any]] = None
    fallback_attempted: bool = False
    fallback_reason: Optional[str] = None
    requires_permission: bool = False
    permission_level: str = RiskLevel.LOW_RISK.value
    requires_clarification: bool = False
    cancelled: bool = False
    error: Optional[str] = None
    details: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class HybridComputerUseEngine:
    """Unified entry point orchestrating DesktopContext, StrategySelector, adapters, and verification."""

    def __init__(
        self,
        context_provider: Optional[DesktopContextProvider] = None,
        selector: Optional[InteractionStrategySelector] = None,
        uia_adapter: Optional[Any] = None,
        native_action_fn: Optional[Callable[..., Any]] = None,
        browser_adapter: Optional[Any] = None,
        raw_input_adapter: Optional[Any] = None,
        foreground_fn: Optional[Callable[[], Tuple[int, str, int]]] = None,
        window_valid_fn: Optional[Callable[[int], bool]] = None,
        clock: Callable[[], float] = time.time,
        max_context_age_sec: float = 2.0,
    ):
        self.context_provider = context_provider or desktop_context_provider
        self.selector = selector or InteractionStrategySelector()
        self._uia_adapter = uia_adapter
        self._native_action_fn = native_action_fn
        self._browser_adapter = browser_adapter
        self._raw_input_adapter = raw_input_adapter
        self._foreground_fn = foreground_fn
        self._window_valid_fn = window_valid_fn
        self._clock = clock
        self.max_context_age_sec = max_context_age_sec
        self.loop_guard = LoopGuard(warn_threshold=3, strong_warn_threshold=5, abort_threshold=8)

    def _get_uia(self) -> Any:
        if self._uia_adapter is not None:
            return self._uia_adapter
        from ui_automation import windows_ui_automation
        return windows_ui_automation

    def _get_browser(self) -> Any:
        if self._browser_adapter is not None:
            return self._browser_adapter
        from browser_agent import browser_agent
        return browser_agent

    def _get_raw_input(self) -> Any:
        if self._raw_input_adapter is not None:
            return self._raw_input_adapter
        import computer_tools
        return computer_tools

    def _get_native_action_fn(self) -> Optional[Callable[..., Any]]:
        if self._native_action_fn is not None:
            return self._native_action_fn
        try:
            from computer_use.freefall_worker import get_computer_control_worker
            worker = get_computer_control_worker()
            if worker.is_ready and worker.bridge is not None:
                return worker.bridge.send_command_batch
        except Exception:
            pass
        return None

    async def _execute_native_uia_wire(
        self,
        action_name: str,
        wire_line: str,
        ctx: DesktopContext,
        rec: ActionRecord,
        cancel_event: Optional[asyncio.Event],
        verify_fn: Optional[Callable[[], Any]],
        element_ref: Optional[Dict[str, Any]] = None,
    ) -> Optional[HybridActionResult]:
        """Dispatch a native UIA wire command and require independent postcondition verification.

        Returns None ONLY when no native backend is available before dispatch.
        Once dispatched, never silently falls back to another input backend.
        """
        action_fn = self._get_native_action_fn()
        if action_fn is None:
            return None
        cmd_payload: Dict[str, Any] = {"line": wire_line}
        if element_ref is not None:
            cmd_payload["element"] = element_ref
        wire_res = action_fn([cmd_payload], cancel_event=cancel_event)
        if asyncio.iscoroutine(wire_res):
            wire_res = await wire_res
        if isinstance(wire_res, dict) and wire_res.get("cancelled"):
            return HybridActionResult(
                success=False, verified=False, executed=False, outcome="cancelled", status="CANCELLED",
                action=action_name, strategy_used=InteractionStrategy.UIA.value,
                reason=wire_res.get("error") or "Action cancelled or user took over.",
                cancelled=True, verification_status="cancelled",
                error=wire_res.get("error"), details=wire_res,
            )
        if isinstance(wire_res, dict) and wire_res.get("outcome") == "unknown":
            return HybridActionResult(
                success=False, verified=False, executed=False, outcome="unknown", status="EXECUTED_UNVERIFIED",
                action=action_name, strategy_used=InteractionStrategy.UIA.value,
                reason=wire_res.get("error") or "Connection lost; outcome unknown.",
                verification_status="unknown",
                error=wire_res.get("error"), details=wire_res,
            )
        if isinstance(wire_res, dict) and wire_res.get("ok"):
            StateTransitionGuard.transition(rec, ExecutionState.EXECUTED)
            v_ok = False
            v_ev: Dict[str, Any] = {}
            v_reason = "Native UIA action executed, but independent postcondition verification was unavailable or did not confirm."
            v_status = "EXECUTED_UNVERIFIED"
            v_ver_status = "unverified"
            v_method = "none"
            if verify_fn is not None:
                v_res = verify_fn()
                if asyncio.iscoroutine(v_res):
                    v_res = await v_res
                if isinstance(v_res, dict):
                    v_ok = bool(v_res.get("verified"))
                    v_ev = dict(v_res)
                    if v_res.get("reason"):
                        v_reason = str(v_res["reason"])
                    if v_res.get("status"):
                        v_status = str(v_res["status"])
                    if v_res.get("verification_status"):
                        v_ver_status = str(v_res["verification_status"])
                    if v_res.get("verification_method"):
                        v_method = str(v_res["verification_method"])
                else:
                    v_ok = bool(v_res)
            if v_ok:
                ev = ActionEvidence(evidence_type="uia_postcondition", hwnd=ctx.active_hwnd, window_title=ctx.window_title, verified=True, details=v_ev)
                StateTransitionGuard.transition(rec, ExecutionState.VERIFIED, evidence=ev)
                return HybridActionResult(
                    success=True, verified=True, executed=True, outcome="verified", status="VERIFIED",
                    action=action_name, strategy_used=InteractionStrategy.UIA.value,
                    reason=v_reason if v_ev.get("reason") else "Native UIA action executed and independently verified.",
                    verification_status="verified", verification_method=v_method if v_method != "none" else "postcondition",
                    evidence=ev.to_dict(), details=wire_res,
                )
            if v_status == "FAILED":
                StateTransitionGuard.transition(rec, ExecutionState.FAILED, error_message=v_reason)
                return HybridActionResult(
                    success=False, verified=False, executed=True, outcome="failed", status="FAILED",
                    action=action_name, strategy_used=InteractionStrategy.UIA.value,
                    reason=v_reason, verification_status="failed", verification_method=v_method,
                    evidence=v_ev or None, error=v_reason, details=wire_res,
                )
            return HybridActionResult(
                success=False, verified=False, executed=True, outcome="executed", status="EXECUTED_UNVERIFIED",
                action=action_name, strategy_used=InteractionStrategy.UIA.value,
                reason=v_reason, verification_status=v_ver_status, verification_method=v_method,
                evidence=v_ev or None, error=v_reason, details=wire_res,
            )
        err_msg = (wire_res.get("error") if isinstance(wire_res, dict) else None) or "Native UIA command failed."
        StateTransitionGuard.transition(rec, ExecutionState.FAILED, error_message=err_msg)
        return HybridActionResult(
            success=False,
            verified=False,
            executed=bool(wire_res.get("executed", False)) if isinstance(wire_res, dict) else False,
            outcome="failed",
            status="FAILED",
            action=action_name,
            strategy_used=InteractionStrategy.UIA.value,
            reason=err_msg,
            verification_status="failed",
            error=err_msg,
            details=wire_res if isinstance(wire_res, dict) else {},
        )

    async def _read_uia_element_snapshot(
        self,
        hwnd: Optional[int],
        target: str,
        role_hint: str = "",
    ) -> Dict[str, Any]:
        """Safely query WindowsUIAutomation readback if available (never raises)."""
        try:
            uia = self._get_uia()
            read_fn = getattr(uia, "read_element_state", None)
            if callable(read_fn):
                res = read_fn(hwnd=hwnd, name_or_id=target, role_hint=role_hint)
                if asyncio.iscoroutine(res):
                    res = await res
                if isinstance(res, dict):
                    return res
        except Exception:
            pass
        return {}

    async def _build_default_uia_verifier(
        self,
        action_name: str,
        target: str,
        pre_ctx: DesktopContext,
        matched_el: Optional[Dict[str, Any]],
        expected_text: Optional[str] = None,
        target_window: Optional[str] = None,
    ) -> Callable[[], Any]:
        """Build an independent UIA postcondition verifier for click_target / type_target."""
        role_hint = str((matched_el or {}).get("role") or (matched_el or {}).get("type") or "")
        pre_snap = await self._read_uia_element_snapshot(pre_ctx.active_hwnd, target, role_hint=role_hint)
        pre_hwnd = pre_ctx.active_hwnd
        pre_title = pre_ctx.window_title or ""
        pre_count = len(pre_ctx.uia_elements) if isinstance(pre_ctx.uia_elements, list) else 0
        pre_toggle = pre_snap.get("toggle_state", (matched_el or {}).get("toggle_state"))
        pre_selected = pre_snap.get("is_selected", (matched_el or {}).get("is_selected"))
        pre_focused = pre_snap.get("has_keyboard_focus", (matched_el or {}).get("has_keyboard_focus"))

        async def _verify() -> Dict[str, Any]:
            # 1. Check foreground / window validity if foreground provider is wired
            if self._foreground_fn is not None and pre_hwnd is not None:
                focus_ok, focus_msg = pre_ctx.validate_focus(
                    foreground_provider=self._foreground_fn,
                    window_valid_fn=self._window_valid_fn,
                )
                if not focus_ok and action_name == "type_target":
                    return {
                        "verified": False,
                        "status": "FAILED",
                        "verification_status": "failed",
                        "verification_method": "focus_guard",
                        "reason": f"Target window changed or lost focus during typing: {focus_msg}",
                    }

            # 2. Re-query UIA tree via DesktopContextProvider + direct UIA pattern readback
            post_ctx = await self.context_provider.capture_context(
                include_uia=True,
                include_screenshot=False,
                include_ocr=False,
                target_window=target_window,
            )
            post_hwnd = post_ctx.active_hwnd
            post_title = post_ctx.window_title or ""
            post_el = self.selector._find_matching_uia_element(target, post_ctx.uia_elements)
            post_snap = await self._read_uia_element_snapshot(
                post_hwnd or pre_hwnd, target, role_hint=role_hint
            )

            window_changed = bool(
                (pre_hwnd is not None and post_hwnd is not None and post_hwnd != pre_hwnd)
                or (pre_title and post_title and post_title != pre_title)
            )

            # Password / sensitive field protection: never read back secret text
            if (matched_el or {}).get("is_password") or post_snap.get("is_password"):
                return {
                    "verified": False,
                    "status": "EXECUTED_UNVERIFIED",
                    "verification_status": "unsupported",
                    "verification_method": "password_protected",
                    "reason": "Action executed on password-protected field; readback suppressed for security.",
                }

            # 3. Verify type_target via ValuePattern / TextPattern readback
            if action_name == "type_target":
                if window_changed:
                    return {
                        "verified": False,
                        "status": "FAILED",
                        "verification_status": "failed",
                        "verification_method": "focus_guard",
                        "reason": "Target window changed during typing; cannot confirm text reached intended control.",
                    }
                if post_el is None and not post_snap.get("found"):
                    return {
                        "verified": False,
                        "status": "FAILED",
                        "verification_status": "failed",
                        "verification_method": "uia_requery",
                        "reason": f"Target UIA element '{target}' disappeared or became stale after typing.",
                    }
                actual_text = None
                method = "uia_readback"
                if post_snap.get("text") is not None:
                    actual_text = str(post_snap["text"])
                    method = "uia_text_pattern"
                elif post_snap.get("value") is not None:
                    actual_text = str(post_snap["value"])
                    method = "uia_value_pattern"
                elif isinstance(post_el, dict) and post_el.get("value") is not None:
                    actual_text = str(post_el["value"])
                    method = "uia_value_pattern"

                if actual_text is None:
                    return {
                        "verified": False,
                        "status": "EXECUTED_UNVERIFIED",
                        "verification_status": "unsupported",
                        "verification_method": "none",
                        "reason": "Typing executed, but control does not expose ValuePattern or TextPattern readback.",
                    }
                exp = expected_text or ""
                if exp in actual_text:
                    return {
                        "verified": True,
                        "status": "VERIFIED",
                        "verification_status": "verified",
                        "verification_method": method,
                        "reason": "Typed text independently verified via UIA readback.",
                        "expected_len": len(exp),
                        "actual_len": len(actual_text),
                    }
                return {
                    "verified": False,
                    "status": "FAILED",
                    "verification_status": "failed",
                    "verification_method": method,
                    "reason": "UIA readback completed, but expected text was not found in target control.",
                    "expected_len": len(exp),
                    "actual_len": len(actual_text),
                }

            # 4. Verify click_target via observable UIA / window / focus / toggle / selection change
            if window_changed:
                return {
                    "verified": True,
                    "status": "VERIFIED",
                    "verification_status": "verified",
                    "verification_method": "window_transition",
                    "reason": "Click produced a verified window or dialog transition.",
                }
            if post_el is None and not post_snap.get("found"):
                return {
                    "verified": False,
                    "status": "FAILED",
                    "verification_status": "failed",
                    "verification_method": "uia_requery",
                    "reason": f"Target UIA element '{target}' is stale or missing after click.",
                }

            post_toggle = post_snap.get("toggle_state", (post_el or {}).get("toggle_state"))
            post_selected = post_snap.get("is_selected", (post_el or {}).get("is_selected"))
            post_focused = post_snap.get("has_keyboard_focus", (post_el or {}).get("has_keyboard_focus"))
            post_count = len(post_ctx.uia_elements) if isinstance(post_ctx.uia_elements, list) else 0

            if pre_toggle is not None and post_toggle is not None and post_toggle != pre_toggle:
                return {
                    "verified": True,
                    "status": "VERIFIED",
                    "verification_status": "verified",
                    "verification_method": "uia_toggle_pattern",
                    "reason": f"Click toggled element state ({pre_toggle} -> {post_toggle}).",
                }
            if post_selected is True and pre_selected is not True:
                return {
                    "verified": True,
                    "status": "VERIFIED",
                    "verification_status": "verified",
                    "verification_method": "uia_selection_pattern",
                    "reason": "Click selected target element.",
                }
            if post_focused is True and pre_focused is not True:
                return {
                    "verified": True,
                    "status": "VERIFIED",
                    "verification_status": "verified",
                    "verification_method": "uia_focus",
                    "reason": "Click transferred keyboard focus to target element.",
                }
            if pre_count > 0 and post_count != pre_count:
                return {
                    "verified": True,
                    "status": "VERIFIED",
                    "verification_status": "verified",
                    "verification_method": "uia_tree_change",
                    "reason": f"Click updated UIA element tree ({pre_count} -> {post_count} elements).",
                }

            return {
                "verified": False,
                "status": "EXECUTED_UNVERIFIED",
                "verification_status": "unverified",
                "verification_method": "uia_requery",
                "reason": "Click executed and target element still exists, but no observable state change was detected.",
            }

        return _verify

    def _is_cancelled(self, cancel_event: Optional[asyncio.Event]) -> bool:
        return bool(cancel_event is not None and cancel_event.is_set())

    def _check_permission(
        self,
        decision: StrategyDecision,
        permission_granted: bool,
        permission_grant: Optional[PermissionGrant] = None,
        action: str = "",
        target: str = "",
    ) -> Optional[HybridActionResult]:
        if permission_grant is not None:
            ok, msg = validate_permission_grant(
                permission_grant,
                action=action,
                target=target,
                required_risk=decision.required_permission_level,
                now=self._clock(),
            )
            if not ok:
                return HybridActionResult(
                    success=False,
                    verified=False,
                    action="permission_gate",
                    strategy_used=decision.strategy.value,
                    reason=msg,
                    outcome="cancelled" if permission_grant.cancelled else "failed",
                    status="CANCELLED" if permission_grant.cancelled else "REJECTED",
                    requires_permission=True,
                    permission_level=decision.required_permission_level.value,
                    error=msg,
                )
            permission_grant.used = True
            return None

        if decision.required_permission_level in (RiskLevel.MEDIUM_RISK, RiskLevel.HIGH_RISK, RiskLevel.CRITICAL) and not permission_granted:
            return HybridActionResult(
                success=False,
                verified=False,
                action="permission_gate",
                strategy_used=decision.strategy.value,
                reason=f"Action on '{decision.target_description}' requires explicit {decision.required_permission_level.value} permission.",
                outcome="failed",
                status="REJECTED",
                requires_permission=True,
                permission_level=decision.required_permission_level.value,
                error="Permission required before executing sensitive action.",
            )
        return None

    async def _ensure_fresh_context(
        self,
        context: Optional[DesktopContext],
        include_uia: bool = False,
        include_screenshot: bool = False,
        include_ocr: bool = False,
        target_window: Optional[str] = None,
        require_focus_match: bool = True,
    ) -> Tuple[DesktopContext, bool]:
        """Return a fresh, focus-validated DesktopContext, reinspecting if stale or focus drifted."""
        reinspected = False
        now = self._clock()
        if context is None:
            ctx = await self.context_provider.capture_context(
                include_uia=include_uia,
                include_screenshot=include_screenshot,
                include_ocr=include_ocr,
                target_window=target_window,
            )
            return ctx, True

        needs_refresh = not context.is_fresh(max_age_sec=self.max_context_age_sec, now=now)
        if include_screenshot and not context.is_screenshot_fresh(max_age_sec=self.max_context_age_sec, now=now):
            needs_refresh = True
        if include_ocr and not context.ocr_regions:
            needs_refresh = True
        if include_uia and context.uia_elements is None:
            needs_refresh = True
        if not needs_refresh and require_focus_match and context.active_hwnd:
            focus_ok, _ = context.validate_focus(
                foreground_provider=self._foreground_fn,
                window_valid_fn=self._window_valid_fn,
            )
            if not focus_ok:
                needs_refresh = True

        if needs_refresh:
            reinspected = True
            ctx = await self.context_provider.capture_context(
                include_uia=include_uia or (context.uia_elements is not None),
                include_screenshot=include_screenshot,
                include_ocr=include_ocr,
                target_window=target_window,
            )
            return ctx, reinspected
        return context, False

    def _check_loop_guard(self, tool_name: str, params: Dict[str, Any], ctx: DesktopContext) -> Optional[HybridActionResult]:
        lg = self.loop_guard.evaluate_pre_action(
            tool_name=tool_name,
            params=params,
            current_hwnd=ctx.active_hwnd,
            current_title=ctx.window_title,
            current_pid=ctx.pid,
        )
        if not lg.allow_execution:
            return HybridActionResult(
                success=False,
                verified=False,
                action=tool_name,
                strategy_used=InteractionStrategy.UNAVAILABLE.value,
                reason="Aborted repeated/stagnant action loop via LoopGuard.",
                error=lg.system_prompt_injection or "LoopGuard abort threshold reached.",
            )
        return None

    async def inspect_target(
        self,
        target: str = "",
        context: Optional[DesktopContext] = None,
        include_uia: bool = True,
        include_ocr: bool = False,
        browser_hint: Optional[bool] = None,
        target_window: Optional[str] = None,
        cancel_event: Optional[asyncio.Event] = None,
    ) -> HybridActionResult:
        if self._is_cancelled(cancel_event):
            return HybridActionResult(
                success=False, verified=False, action="inspect_target",
                strategy_used=InteractionStrategy.UNAVAILABLE.value,
                reason="Cancelled before inspection.", cancelled=True, outcome="cancelled", status="CANCELLED", error="Task cancelled.",
            )

        ctx, _ = await self._ensure_fresh_context(
            context, include_uia=include_uia, include_screenshot=include_ocr, include_ocr=include_ocr,
            target_window=target_window, require_focus_match=False,
        )
        decision = self.selector.select_strategy("inspect", target=target, context=ctx, browser_hint=browser_hint)

        if decision.strategy == InteractionStrategy.PLAYWRIGHT:
            res = await self._get_browser().inspect_page_elements(max_elements=40)
            ok = bool(res.get("success") and res.get("verified"))
            return HybridActionResult(
                success=ok, verified=ok, action="inspect_target",
                strategy_used=InteractionStrategy.PLAYWRIGHT.value,
                reason=decision.reason,
                error=res.get("error") if not ok else None,
                details={"element_count": res.get("element_count", 0), "page_title": res.get("page_title"), "page_url": res.get("page_url"), "elements": (res.get("elements") or [])[:15]},
            )

        if decision.strategy == InteractionStrategy.VISION_OCR or (include_ocr and ctx.ocr_regions):
            return HybridActionResult(
                success=True, verified=True, action="inspect_target",
                strategy_used=InteractionStrategy.VISION_OCR.value,
                reason=decision.reason,
                details={"ocr_text": ctx.ocr_text, "ocr_region_count": len(ctx.ocr_regions), "window_title": ctx.window_title},
            )

        ok = ctx.active_hwnd is not None and (ctx.uia_elements is not None)
        return HybridActionResult(
            success=ok, verified=ok, action="inspect_target",
            strategy_used=InteractionStrategy.UIA.value,
            reason=decision.reason,
            error=None if ok else "; ".join(ctx.collection_errors) or "Window controls unavailable.",
            details={"window_title": ctx.window_title, "app_name": ctx.app_name, "uia_element_count": len(ctx.uia_elements or []), "elements": (ctx.uia_elements or [])[:20]},
        )

    async def click_target(
        self,
        target: str = "",
        coordinates: Optional[Tuple[int, int]] = None,
        button: str = "left",
        clicks: int = 1,
        target_window: Optional[str] = None,
        context: Optional[DesktopContext] = None,
        permission_granted: bool = False,
        permission_grant: Optional[PermissionGrant] = None,
        browser_hint: Optional[bool] = None,
        cancel_event: Optional[asyncio.Event] = None,
        verify_fn: Optional[Callable[[], Any]] = None,
    ) -> HybridActionResult:
        if self._is_cancelled(cancel_event):
            return HybridActionResult(
                success=False, verified=False, action="click_target",
                strategy_used=InteractionStrategy.UNAVAILABLE.value,
                reason="Cancelled before click.", cancelled=True, outcome="cancelled", status="CANCELLED", error="Task cancelled.",
            )

        # If coordinates are given with a stale or focus-drifted context, refresh or reject
        if coordinates is not None and context is not None:
            valid_now, msg = context.is_valid_for_action(
                max_age_sec=self.max_context_age_sec,
                now=self._clock(),
                foreground_provider=self._foreground_fn,
                window_valid_fn=self._window_valid_fn,
                require_fresh_screenshot=False,
            )
            if not valid_now:
                return HybridActionResult(
                    success=False, verified=False, action="click_target",
                    strategy_used=InteractionStrategy.UNAVAILABLE.value,
                    reason=msg, error=msg,
                )

        ctx, _ = await self._ensure_fresh_context(
            context, include_uia=(coordinates is None and browser_hint is not True),
            include_screenshot=False, include_ocr=False, target_window=target_window,
        )
        decision = self.selector.select_strategy(
            "click", target=target, context=ctx, coordinates=coordinates, browser_hint=browser_hint,
        )

        if decision.strategy == InteractionStrategy.UNAVAILABLE:
            return HybridActionResult(
                success=False, verified=False, action="click_target",
                strategy_used=InteractionStrategy.UNAVAILABLE.value,
                reason=decision.reason, requires_clarification=True, error=decision.reason,
            )

        perm_block = self._check_permission(
            decision,
            permission_granted,
            permission_grant=permission_grant,
            action="click",
            target=target,
        )
        if perm_block is not None:
            return perm_block

        loop_block = self._check_loop_guard("hybrid_click_target", {"target": target, "coordinates": coordinates, "strategy": decision.strategy.value}, ctx)
        if loop_block is not None:
            return loop_block

        rec = ActionRecord(action_id=f"act_{uuid.uuid4().hex[:8]}", tool_name="hybrid_click_target", arguments={"target": target, "strategy": decision.strategy.value})
        StateTransitionGuard.transition(rec, ExecutionState.ATTEMPTED)

        # Execute selected strategy
        if decision.strategy == InteractionStrategy.PLAYWRIGHT:
            try:
                res = await self._get_browser().click_element(target)
            except Exception as exc:
                StateTransitionGuard.transition(rec, ExecutionState.FAILED, error_message=str(exc))
                return HybridActionResult(
                    success=False, verified=False, action="click_target",
                    strategy_used=InteractionStrategy.PLAYWRIGHT.value,
                    reason="Playwright click raised an exception; raw coordinate fallback suppressed.",
                    executed=False, verification_status="failed", verification_method="playwright_dom",
                    error=str(exc),
                )
            ok = bool(res.get("success") and res.get("verified"))
            StateTransitionGuard.transition(rec, ExecutionState.EXECUTED)
            StateTransitionGuard.transition(rec, ExecutionState.VERIFIED if ok else ExecutionState.FAILED, evidence=ActionEvidence(evidence_type="browser_dom", verified=ok))
            # Rule: Failed browser interaction does NOT blindly fall back to raw clicks
            return HybridActionResult(
                success=ok, verified=ok, action="click_target",
                strategy_used=InteractionStrategy.PLAYWRIGHT.value,
                reason=decision.reason if ok else "Playwright DOM click failed; raw coordinate fallback suppressed.",
                executed=bool(res.get("success", False)),
                verification_status="verified" if ok else "failed",
                verification_method="playwright_dom",
                evidence=rec.evidence.to_dict() if rec.evidence else None,
                error=res.get("error") if not ok else None,
                details=res,
            )

        if decision.strategy == InteractionStrategy.UIA:
            if self._foreground_fn is not None and ctx.active_hwnd is not None:
                focus_ok, focus_msg = ctx.validate_focus(
                    foreground_provider=self._foreground_fn,
                    window_valid_fn=self._window_valid_fn,
                )
                if not focus_ok:
                    StateTransitionGuard.transition(rec, ExecutionState.FAILED, error_message=focus_msg)
                    return HybridActionResult(
                        success=False, verified=False, action="click_target",
                        strategy_used=InteractionStrategy.UIA.value,
                        reason=focus_msg, executed=False,
                        verification_status="failed", verification_method="focus_guard",
                        error=focus_msg,
                    )
            if self._get_native_action_fn() is not None:
                matched_el = self.selector._find_matching_uia_element(target, ctx.uia_elements)
                elem_n = matched_el.get("n") if isinstance(matched_el, dict) else None
                if elem_n is not None:
                    el_ref = {"table": matched_el["table"], "n": int(elem_n)} if matched_el.get("table") else None
                    eff_verify = verify_fn or await self._build_default_uia_verifier(
                        "click_target", target, ctx, matched_el, target_window=target_window
                    )
                    native_res = await self._execute_native_uia_wire(
                        "click_target", f"press #{int(elem_n)}", ctx, rec, cancel_event, eff_verify, element_ref=el_ref
                    )
                    if native_res is not None:
                        return native_res
            try:
                res = await self._get_uia().click_element(name_or_id=target, target_window=target_window, button=button, clicks=clicks, allow_destructive=permission_granted or (permission_grant is not None and permission_grant.approved))
            except Exception as exc:
                res = {"success": False, "verified": False, "error": f"UIA adapter exception: {exc}"}
            StateTransitionGuard.transition(rec, ExecutionState.EXECUTED)
            if res.get("success") and res.get("verified"):
                ev = ActionEvidence(evidence_type="uia_click", hwnd=res.get("foreground_hwnd"), window_title=ctx.window_title, verified=True)
                StateTransitionGuard.transition(rec, ExecutionState.VERIFIED, evidence=ev)
                return HybridActionResult(
                    success=True, verified=True, action="click_target",
                    strategy_used=InteractionStrategy.UIA.value,
                    reason=decision.reason, evidence=ev.to_dict(), details=res,
                )

            # Controlled UIA -> OCR fallback (at most 1 fallback attempt)
            if decision.fallback_eligible and not self._is_cancelled(cancel_event):
                ocr_ctx, _ = await self._ensure_fresh_context(None, include_uia=False, include_screenshot=True, include_ocr=True, target_window=target_window)
                ocr_match = self.selector._find_matching_ocr_region(target, ocr_ctx.ocr_regions)
                if ocr_match is not None:
                    rx, ry, rw, rh = ocr_match.bounding_rect
                    cx, cy = rx + rw // 2, ry + rh // 2
                    valid_focus, focus_msg = ocr_ctx.is_valid_for_action(
                        max_age_sec=self.max_context_age_sec, now=self._clock(),
                        foreground_provider=self._foreground_fn, window_valid_fn=self._window_valid_fn,
                        require_fresh_screenshot=True,
                    )
                    if valid_focus:
                        raw_res = await self._get_raw_input().mouse_click(x=cx, y=cy, button=button, clicks=clicks)
                        ok_raw = bool(raw_res.get("success") and raw_res.get("verified"))
                        return HybridActionResult(
                            success=ok_raw, verified=ok_raw, action="click_target",
                            strategy_used=InteractionStrategy.VISION_OCR.value,
                            reason="UIA could not locate control; resolved via fresh OCR bounding box.",
                            fallback_attempted=True,
                            fallback_reason=res.get("error") or "UIA element not found",
                            error=raw_res.get("error") if not ok_raw else None,
                            details=raw_res,
                        )

            StateTransitionGuard.transition(rec, ExecutionState.FAILED, error_message=res.get("error"))
            return HybridActionResult(
                success=False, verified=False, action="click_target",
                strategy_used=InteractionStrategy.UIA.value,
                reason="UIA failed and OCR could not confidently locate the target.",
                fallback_attempted=decision.fallback_eligible,
                fallback_reason=res.get("error"),
                requires_clarification=True,
                error=res.get("error") or "Element not found.",
            )

        if decision.strategy == InteractionStrategy.VISION_OCR:
            ocr_match = self.selector._find_matching_ocr_region(target, ctx.ocr_regions)
            valid_focus, focus_msg = ctx.is_valid_for_action(
                max_age_sec=self.max_context_age_sec, now=self._clock(),
                foreground_provider=self._foreground_fn, window_valid_fn=self._window_valid_fn,
                require_fresh_screenshot=True,
            )
            if not valid_focus or ocr_match is None:
                return HybridActionResult(
                    success=False, verified=False, action="click_target",
                    strategy_used=InteractionStrategy.VISION_OCR.value,
                    reason=focus_msg if not valid_focus else "OCR target no longer matched.",
                    error=focus_msg if not valid_focus else "OCR target missing.",
                )
            rx, ry, rw, rh = ocr_match.bounding_rect
            raw_res = await self._get_raw_input().mouse_click(
                x=rx + rw // 2, y=ry + rh // 2, button=button, clicks=clicks,
                expected_hwnd=ctx.active_hwnd, verify_fn=verify_fn,
            )
            ok_raw = bool(raw_res.get("success") and raw_res.get("verified"))
            executed = bool(raw_res.get("executed", True))
            return HybridActionResult(
                success=ok_raw, verified=ok_raw, action="click_target",
                strategy_used=InteractionStrategy.VISION_OCR.value,
                reason=decision.reason,
                executed=executed,
                verification_status=raw_res.get("verification_status", "verified" if ok_raw else "unverified"),
                verification_method=raw_res.get("verification_method", "none"),
                error=raw_res.get("error") if not ok_raw else None,
                details=raw_res,
            )

        # RAW_INPUT (controlled coordinate click)
        cx, cy = int(coordinates[0]), int(coordinates[1])
        raw_res = await self._get_raw_input().mouse_click(
            x=cx, y=cy, button=button, clicks=clicks,
            expected_hwnd=ctx.active_hwnd, verify_fn=verify_fn,
        )
        ok_raw = bool(raw_res.get("success") and raw_res.get("verified"))
        executed = bool(raw_res.get("executed", True))
        return HybridActionResult(
            success=ok_raw, verified=ok_raw, action="click_target",
            strategy_used=InteractionStrategy.RAW_INPUT.value,
            reason=decision.reason,
            executed=executed,
            verification_status=raw_res.get("verification_status", "verified" if ok_raw else "unverified"),
            verification_method=raw_res.get("verification_method", "none"),
            error=raw_res.get("error") if not ok_raw else None,
            details=raw_res,
        )

    async def type_target(
        self,
        target: str = "",
        text: str = "",
        press_enter: bool = False,
        target_window: Optional[str] = None,
        context: Optional[DesktopContext] = None,
        permission_granted: bool = False,
        permission_grant: Optional[PermissionGrant] = None,
        browser_hint: Optional[bool] = None,
        allow_raw_input: bool = False,
        cancel_event: Optional[asyncio.Event] = None,
        verify_fn: Optional[Callable[[], Any]] = None,
    ) -> HybridActionResult:
        if self._is_cancelled(cancel_event):
            return HybridActionResult(
                success=False, verified=False, action="type_target",
                strategy_used=InteractionStrategy.UNAVAILABLE.value,
                reason="Cancelled before typing.", cancelled=True, outcome="cancelled", status="CANCELLED", error="Task cancelled.",
            )

        ctx, _ = await self._ensure_fresh_context(
            context, include_uia=(browser_hint is not True), include_screenshot=False, include_ocr=False, target_window=target_window,
        )
        decision = self.selector.select_strategy(
            "type", target=target, context=ctx, browser_hint=browser_hint, allow_raw_input=allow_raw_input,
        )
        if decision.strategy == InteractionStrategy.UNAVAILABLE:
            return HybridActionResult(
                success=False, verified=False, action="type_target",
                strategy_used=InteractionStrategy.UNAVAILABLE.value,
                reason=decision.reason, requires_clarification=True, error=decision.reason,
            )

        perm_block = self._check_permission(
            decision,
            permission_granted,
            permission_grant=permission_grant,
            action="type",
            target=target,
        )
        if perm_block is not None:
            return perm_block

        loop_block = self._check_loop_guard("hybrid_type_target", {"target": target, "strategy": decision.strategy.value}, ctx)
        if loop_block is not None:
            return loop_block

        if decision.strategy == InteractionStrategy.PLAYWRIGHT:
            res = await self._get_browser().type_text(target, text, submit=press_enter)
            ok = bool(res.get("success") and res.get("verified"))
            return HybridActionResult(
                success=ok, verified=ok, action="type_target",
                strategy_used=InteractionStrategy.PLAYWRIGHT.value,
                reason=decision.reason, executed=bool(res.get("success", False)),
                verification_status="verified" if ok else "failed",
                verification_method="playwright_dom",
                error=res.get("error") if not ok else None, details=res,
            )

        if decision.strategy == InteractionStrategy.UIA:
            if self._foreground_fn is not None and ctx.active_hwnd is not None:
                focus_ok, focus_msg = ctx.validate_focus(
                    foreground_provider=self._foreground_fn,
                    window_valid_fn=self._window_valid_fn,
                )
                if not focus_ok:
                    return HybridActionResult(
                        success=False, verified=False, action="type_target",
                        strategy_used=InteractionStrategy.UIA.value,
                        reason=focus_msg, executed=False,
                        verification_status="failed", verification_method="focus_guard",
                        error=focus_msg,
                    )
            if self._get_native_action_fn() is not None:
                matched_el = self.selector._find_matching_uia_element(target, ctx.uia_elements)
                elem_n = matched_el.get("n") if isinstance(matched_el, dict) else None
                if elem_n is not None:
                    import json as _json
                    el_ref = {"table": matched_el["table"], "n": int(elem_n)} if matched_el.get("table") else None
                    rec_t = ActionRecord(action_id=f"act_{uuid.uuid4().hex[:8]}", tool_name="hybrid_type_target", arguments={"target": target, "strategy": decision.strategy.value})
                    StateTransitionGuard.transition(rec_t, ExecutionState.ATTEMPTED)
                    eff_verify = verify_fn or await self._build_default_uia_verifier(
                        "type_target", target, ctx, matched_el, expected_text=text, target_window=target_window
                    )
                    native_res = await self._execute_native_uia_wire(
                        "type_target", f"type #{int(elem_n)} {_json.dumps(text)}", ctx, rec_t, cancel_event, eff_verify, element_ref=el_ref
                    )
                    if native_res is not None:
                        return native_res
            res = await self._get_uia().type_into_element(name_or_id=target, text=text, press_enter=press_enter, target_window=target_window)
            executed = bool(res.get("success", False))
            ok = bool(executed and res.get("verified"))
            status = "VERIFIED" if ok else "FAILED"
            ver_status = "verified" if ok else "failed"
            ver_method = str(res.get("verification_method") or "uia_state")
            reason_msg = decision.reason
            if executed and not ok:
                matched_el = self.selector._find_matching_uia_element(target, ctx.uia_elements)
                eff_verify = verify_fn or await self._build_default_uia_verifier(
                    "type_target", target, ctx, matched_el, expected_text=text, target_window=target_window
                )
                v = eff_verify()
                if asyncio.iscoroutine(v):
                    v = await v
                if isinstance(v, dict):
                    ok = bool(v.get("verified", False))
                    status = str(v.get("status") or ("VERIFIED" if ok else "FAILED"))
                    ver_status = str(v.get("verification_status") or ("verified" if ok else "failed"))
                    ver_method = str(v.get("verification_method") or ver_method)
                    reason_msg = str(v.get("reason") or reason_msg)
            return HybridActionResult(
                success=ok, verified=ok, action="type_target",
                strategy_used=InteractionStrategy.UIA.value,
                reason=reason_msg, executed=executed,
                outcome="verified" if ok else ("executed" if status == "EXECUTED_UNVERIFIED" else "failed"),
                status=status,
                verification_status=ver_status,
                verification_method=ver_method,
                error=None if ok else (res.get("error") or reason_msg), details=res,
            )

        raw_res = await self._get_raw_input().type_text(
            text=text, target_window=target_window, expected_hwnd=ctx.active_hwnd, verify_fn=verify_fn,
        )
        ok_raw = bool(raw_res.get("success") and raw_res.get("verified"))
        return HybridActionResult(
            success=ok_raw, verified=ok_raw, action="type_target",
            strategy_used=InteractionStrategy.RAW_INPUT.value,
            reason=decision.reason,
            executed=bool(raw_res.get("executed", True)),
            verification_status=raw_res.get("verification_status", "verified" if ok_raw else "unverified"),
            verification_method=raw_res.get("verification_method", "none"),
            error=raw_res.get("error") if not ok_raw else None, details=raw_res,
        )

    async def scroll_target(
        self,
        direction: str = "down",
        amount: int = 3,
        coordinates: Optional[Tuple[int, int]] = None,
        context: Optional[DesktopContext] = None,
        browser_hint: Optional[bool] = None,
        cancel_event: Optional[asyncio.Event] = None,
        verify_fn: Optional[Callable[[], Any]] = None,
    ) -> HybridActionResult:
        if self._is_cancelled(cancel_event):
            return HybridActionResult(
                success=False, verified=False, action="scroll_target",
                strategy_used=InteractionStrategy.UNAVAILABLE.value,
                reason="Cancelled before scroll.", cancelled=True, error="Task cancelled.",
            )

        ctx, _ = await self._ensure_fresh_context(context, include_uia=False, include_screenshot=False, include_ocr=False)
        decision = self.selector.select_strategy(
            "scroll", target=direction, context=ctx, coordinates=coordinates, browser_hint=browser_hint, allow_raw_input=True,
        )
        if decision.strategy == InteractionStrategy.UNAVAILABLE:
            return HybridActionResult(
                success=False, verified=False, action="scroll_target",
                strategy_used=InteractionStrategy.UNAVAILABLE.value,
                reason=decision.reason, error=decision.reason,
            )

        if decision.strategy == InteractionStrategy.PLAYWRIGHT:
            res = await self._get_browser().scroll(direction=direction, amount=abs(int(amount)) * 100)
            ok = bool(res.get("success") and res.get("verified"))
            return HybridActionResult(
                success=ok, verified=ok, action="scroll_target",
                strategy_used=InteractionStrategy.PLAYWRIGHT.value,
                reason=decision.reason, error=res.get("error") if not ok else None, details=res,
            )

        clicks = -abs(int(amount)) if direction.lower() == "down" else abs(int(amount))
        cx, cy = (int(coordinates[0]), int(coordinates[1])) if coordinates else (None, None)
        raw_res = await self._get_raw_input().mouse_scroll(
            clicks=clicks, x=cx, y=cy, expected_hwnd=ctx.active_hwnd, verify_fn=verify_fn,
        )
        ok_raw = bool(raw_res.get("success") and raw_res.get("verified"))
        return HybridActionResult(
            success=ok_raw, verified=ok_raw, action="scroll_target",
            strategy_used=InteractionStrategy.RAW_INPUT.value,
            reason=decision.reason,
            executed=bool(raw_res.get("executed", True)),
            verification_status=raw_res.get("verification_status", "verified" if ok_raw else "unverified"),
            verification_method=raw_res.get("verification_method", "none"),
            error=raw_res.get("error") if not ok_raw else None, details=raw_res,
        )

    async def verify_target(
        self,
        expected_window: Optional[str] = None,
        expected_url: Optional[str] = None,
        expected_text: Optional[str] = None,
        context: Optional[DesktopContext] = None,
    ) -> HybridActionResult:
        if expected_url or (context and context.browser_url and not expected_window):
            res = await self._get_browser().verify_page_state(
                expected_url_substr=expected_url, expected_text=expected_text,
            )
            ok = bool(res.get("success") and res.get("verified"))
            return HybridActionResult(
                success=ok, verified=ok, action="verify_target",
                strategy_used=InteractionStrategy.PLAYWRIGHT.value,
                reason="Verified browser page state." if ok else "Browser state verification failed.",
                error=res.get("error") if not ok else None, details=res,
            )

        if expected_window:
            ok, ev, msg = await ActionVerifier.verify_window_active([expected_window], timeout_sec=1.5)
            return HybridActionResult(
                success=ok, verified=ok, action="verify_target",
                strategy_used=InteractionStrategy.UIA.value,
                reason=msg or "",
                evidence=ev.to_dict() if ev else None,
                error=None if ok else msg,
            )

        ctx, _ = await self._ensure_fresh_context(context, include_uia=False)
        ok = ctx.active_hwnd is not None
        return HybridActionResult(
            success=ok, verified=ok, action="verify_target",
            strategy_used=InteractionStrategy.UIA.value,
            reason=f"Active window verified: '{ctx.window_title}'." if ok else "No active window verified.",
            details=ctx.to_dict(include_screenshot_bytes=False),
        )


hybrid_computer_use_engine = HybridComputerUseEngine()
