"""SPIDY Phase B3 — Deterministic Interaction Strategy Selection."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple

from desktop_context import DesktopContext, OCRRegion
from ui_automation import DESTRUCTIVE_CONTROL_KEYWORDS, WindowsUIAutomation
from voice_permissions import RiskLevel, classify_risk


class InteractionStrategy(str, Enum):
    PLAYWRIGHT = "playwright"
    UIA = "uia"
    VISION_OCR = "vision_ocr"
    RAW_INPUT = "raw_input"
    UNAVAILABLE = "unavailable"


BROWSER_PROCESS_NAMES = {"chrome.exe", "msedge.exe", "chromium.exe", "firefox.exe", "brave.exe"}
AMBIGUOUS_TARGETS = {"it", "that", "this", "there", "button", "element", "thing", "one"}
SENSITIVE_TARGET_KEYWORDS = ("password", "passcode", "pin code", "secret", "cvv", "ssn")
_ACTION_PATTERNS = {
    "click": {"invoke", "toggle", "selectionitem", "expandcollapse", "legacyiaccessible"},
    "type": {"value", "setfocus", "text"},
}


@dataclass
class StrategyDecision:
    """Structured routing decision produced by InteractionStrategySelector."""

    strategy: InteractionStrategy
    target_description: str
    reason: str
    confidence: float
    required_context: List[str] = field(default_factory=list)
    required_permission_level: RiskLevel = RiskLevel.LOW_RISK
    fallback_eligible: bool = False
    fallback_strategy: Optional[InteractionStrategy] = None

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["strategy"] = self.strategy.value
        d["required_permission_level"] = self.required_permission_level.value
        d["fallback_strategy"] = self.fallback_strategy.value if self.fallback_strategy else None
        return d


class InteractionStrategySelector:
    """Selects the safest, most reliable computer-use strategy for a given action and DesktopContext."""

    @staticmethod
    def _looks_like_browser_target(target: str) -> bool:
        t = (target or "").strip()
        if not t:
            return False
        if t.startswith(("http://", "https://", "chrome://", "edge://")):
            return True
        if t.startswith(("#", ".", "//")) or ("[" in t and "]" in t):
            return True
        return False

    @staticmethod
    def _find_matching_uia_element(target: str, uia_elements: Optional[List[Dict[str, Any]]]) -> Optional[Dict[str, Any]]:
        matches = InteractionStrategySelector._find_all_matching_uia_elements(target, uia_elements)
        return matches[0] if len(matches) == 1 else None

    @staticmethod
    def _find_all_matching_uia_elements(target: str, uia_elements: Optional[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
        if not target or not uia_elements:
            return []
        q = target.lower().strip()
        exact: List[Dict[str, Any]] = []
        for el in uia_elements:
            name = str(el.get("name") or el.get("title") or "").lower().strip()
            auto_id = str(el.get("automation_id") or el.get("id") or "").lower().strip()
            if q == name or (auto_id and q == auto_id):
                exact.append(el)
        if exact:
            return exact
        partial: List[Dict[str, Any]] = []
        for el in uia_elements:
            name = str(el.get("name") or el.get("title") or "").lower().strip()
            auto_id = str(el.get("automation_id") or el.get("id") or "").lower().strip()
            if q in name or (auto_id and q in auto_id):
                partial.append(el)
        return partial

    @staticmethod
    def _is_sensitive_uia_element(el: Dict[str, Any]) -> bool:
        if el.get("is_password"):
            return True
        role = str(el.get("control_type") or el.get("role") or "").lower()
        if role in ("securetext", "password", "passwordbox"):
            return True
        ident = f"{el.get('name') or ''} {el.get('automation_id') or ''}".lower()
        return any(kw in ident for kw in SENSITIVE_TARGET_KEYWORDS)

    @staticmethod
    def _supports_action_pattern(el: Dict[str, Any], action: str) -> bool:
        patterns = el.get("patterns")
        if not isinstance(patterns, list) or not patterns:
            return True  # Pattern metadata absent; defer to adapter
        required = _ACTION_PATTERNS.get(action)
        if not required:
            return True
        el_patterns = {str(p).lower().strip() for p in patterns}
        return bool(el_patterns & required)

    @staticmethod
    def _find_matching_ocr_region(target: str, ocr_regions: Optional[List[OCRRegion]]) -> Optional[OCRRegion]:
        if not target or not ocr_regions:
            return None
        q = target.lower().strip()
        for reg in ocr_regions:
            txt = (reg.text or "").lower().strip()
            if not txt:
                continue
            if (q == txt or q in txt) and reg.bounding_rect[2] > 0 and reg.bounding_rect[3] > 0:
                if reg.confidence is None or reg.confidence >= 0.45:
                    return reg
        return None

    @staticmethod
    def _classify_action_risk(action: str, target: str) -> RiskLevel:
        t_low = (target or "").lower().strip()
        if any(kw in t_low for kw in DESTRUCTIVE_CONTROL_KEYWORDS):
            return RiskLevel.HIGH_RISK
        tool_map = {
            "click": "mouse_click",
            "type": "type_text",
            "scroll": "mouse_scroll",
            "inspect": "ui_inspect_window",
            "verify": "get_active_window",
        }
        return classify_risk(tool_map.get(action, action), {"target": target})

    def select_strategy(
        self,
        action: str,
        target: str = "",
        context: Optional[DesktopContext] = None,
        coordinates: Optional[Tuple[int, int]] = None,
        browser_hint: Optional[bool] = None,
        allow_raw_input: bool = False,
    ) -> StrategyDecision:
        """Deterministically choose Playwright, UIA, OCR/Vision, Raw Input, or Unavailable."""
        act = (action or "").lower().strip()
        tgt = (target or "").strip()
        risk = self._classify_action_risk(act, tgt)

        # Reject sensitive/password targets before routing
        if act in ("click", "type") and any(kw in tgt.lower() for kw in SENSITIVE_TARGET_KEYWORDS):
            return StrategyDecision(
                strategy=InteractionStrategy.UNAVAILABLE,
                target_description=tgt,
                reason="Target appears to be a password or sensitive field; interaction is blocked for security.",
                confidence=0.0,
                required_context=["security_block"],
                required_permission_level=RiskLevel.CRITICAL,
                fallback_eligible=False,
            )

        # Reject vague/ambiguous targets without coordinates
        if act in ("click", "type") and (
            (not tgt and coordinates is None)
            or (tgt.lower() in AMBIGUOUS_TARGETS and coordinates is None)
        ):
            return StrategyDecision(
                strategy=InteractionStrategy.UNAVAILABLE,
                target_description=tgt or "(empty)",
                reason=f"Target '{tgt or 'empty'}' is ambiguous or unspecified; clarification required.",
                confidence=0.0,
                required_context=["clarification"],
                required_permission_level=risk,
                fallback_eligible=False,
            )

        # 1. Playwright for browser workflows (explicit hint, URL/DOM selector, or active Playwright page in browser window)
        app_low = (context.app_name or "").lower() if context and context.app_name else ""
        in_browser_app = app_low in BROWSER_PROCESS_NAMES
        has_browser_ctx = bool(context and context.browser_url)
        if browser_hint is True or self._looks_like_browser_target(tgt) or (browser_hint is not False and has_browser_ctx and (in_browser_app or context.active_hwnd is None)):
            return StrategyDecision(
                strategy=InteractionStrategy.PLAYWRIGHT,
                target_description=tgt or (context.browser_url if context else "browser"),
                reason="Target or active session belongs to a Playwright-managed browser context.",
                confidence=0.92,
                required_context=["browser_session"],
                required_permission_level=risk,
                fallback_eligible=False,  # Browser DOM failure must NOT blindly fall back to raw clicks
            )

        # 2. Controlled Raw Input when explicit coordinates are provided for coordinate actions
        if coordinates is not None and act in ("click", "scroll"):
            x, y = int(coordinates[0]), int(coordinates[1])
            bounds = context.virtual_screen_bounds if context else None
            in_bounds = (
                WindowsUIAutomation.is_point_within_virtual_screen(x, y)
                if bounds is None
                else (bounds[0] <= x < bounds[0] + bounds[2] and bounds[1] <= y < bounds[1] + bounds[3])
            )
            if not in_bounds:
                return StrategyDecision(
                    strategy=InteractionStrategy.UNAVAILABLE,
                    target_description=f"({x}, {y})",
                    reason=f"Coordinates ({x}, {y}) are outside virtual screen bounds.",
                    confidence=0.0,
                    required_context=["virtual_bounds"],
                    required_permission_level=risk,
                    fallback_eligible=False,
                )
            if context is None or context.active_hwnd is None:
                return StrategyDecision(
                    strategy=InteractionStrategy.UNAVAILABLE,
                    target_description=f"({x}, {y})",
                    reason="Fresh DesktopContext with valid active HWND is required before raw coordinate input.",
                    confidence=0.0,
                    required_context=["fresh_context", "focus_lock"],
                    required_permission_level=risk,
                    fallback_eligible=False,
                )
            return StrategyDecision(
                strategy=InteractionStrategy.RAW_INPUT,
                target_description=tgt or f"({x}, {y})",
                reason="Explicit valid screen coordinates provided with active DesktopContext.",
                confidence=0.75,
                required_context=["fresh_context", "focus_lock", "virtual_bounds"],
                required_permission_level=risk,
                fallback_eligible=False,
            )

        # 3. Inspect / Verify default routing
        if act == "inspect":
            if context and context.uia_elements is not None and len(context.uia_elements) > 0:
                return StrategyDecision(
                    strategy=InteractionStrategy.UIA,
                    target_description=tgt or "active_window",
                    reason="Native UI Automation elements are available for the active window.",
                    confidence=0.9,
                    required_context=["uia_tree"],
                    required_permission_level=RiskLevel.LOW_RISK,
                    fallback_eligible=True,
                    fallback_strategy=InteractionStrategy.VISION_OCR,
                )
            if context and context.ocr_regions:
                return StrategyDecision(
                    strategy=InteractionStrategy.VISION_OCR,
                    target_description=tgt or "active_window",
                    reason="Using OCR regions because UIA controls are unavailable or empty.",
                    confidence=0.75,
                    required_context=["fresh_screenshot", "ocr_regions"],
                    required_permission_level=RiskLevel.LOW_RISK,
                    fallback_eligible=False,
                )
            return StrategyDecision(
                strategy=InteractionStrategy.UIA,
                target_description=tgt or "active_window",
                reason="Defaulting to UI Automation inspection for native Windows desktop.",
                confidence=0.85,
                required_context=["uia_tree"],
                required_permission_level=RiskLevel.LOW_RISK,
                fallback_eligible=True,
                fallback_strategy=InteractionStrategy.VISION_OCR,
            )

        # 4. Native UI Automation for accessible controls
        if context and context.uia_elements is not None:
            uia_matches = self._find_all_matching_uia_elements(tgt, context.uia_elements)
            if len(uia_matches) > 1:
                return StrategyDecision(
                    strategy=InteractionStrategy.UNAVAILABLE,
                    target_description=tgt,
                    reason=f"Target '{tgt}' matched {len(uia_matches)} UIA controls; clarification required.",
                    confidence=0.0,
                    required_context=["clarification"],
                    required_permission_level=risk,
                    fallback_eligible=False,
                )
            if len(uia_matches) == 1:
                matched_uia = uia_matches[0]
                if self._is_sensitive_uia_element(matched_uia):
                    return StrategyDecision(
                        strategy=InteractionStrategy.UNAVAILABLE,
                        target_description=tgt,
                        reason="Matched UIA control is a password or sensitive field; interaction is blocked.",
                        confidence=0.0,
                        required_context=["security_block"],
                        required_permission_level=RiskLevel.CRITICAL,
                        fallback_eligible=False,
                    )
                if matched_uia.get("enabled") is False or matched_uia.get("visible") is False:
                    return StrategyDecision(
                        strategy=InteractionStrategy.UNAVAILABLE,
                        target_description=tgt,
                        reason=f"Matched UIA control '{matched_uia.get('name') or tgt}' is disabled or not visible.",
                        confidence=0.0,
                        required_context=["control_ready"],
                        required_permission_level=risk,
                        fallback_eligible=False,
                    )
                if not self._supports_action_pattern(matched_uia, act):
                    return StrategyDecision(
                        strategy=InteractionStrategy.UNAVAILABLE,
                        target_description=tgt,
                        reason=f"Matched UIA control '{matched_uia.get('name') or tgt}' does not support '{act}' patterns.",
                        confidence=0.0,
                        required_context=["supported_pattern"],
                        required_permission_level=risk,
                        fallback_eligible=False,
                    )
                return StrategyDecision(
                    strategy=InteractionStrategy.UIA,
                    target_description=tgt,
                    reason=f"Matched native UIA control '{matched_uia.get('name') or tgt}'.",
                    confidence=0.92,
                    required_context=["uia_tree"],
                    required_permission_level=risk,
                    fallback_eligible=True,
                    fallback_strategy=InteractionStrategy.VISION_OCR,
                )

        # 5. OCR / Vision when UIA has no match and OCR context matches target
        if context and context.ocr_regions:
            matched_ocr = self._find_matching_ocr_region(tgt, context.ocr_regions)
            if matched_ocr is not None:
                return StrategyDecision(
                    strategy=InteractionStrategy.VISION_OCR,
                    target_description=tgt,
                    reason=f"Target '{tgt}' matched visually via fresh OCR bounding box.",
                    confidence=matched_ocr.confidence if matched_ocr.confidence is not None else 0.78,
                    required_context=["fresh_screenshot", "ocr_regions", "focus_lock"],
                    required_permission_level=risk,
                    fallback_eligible=False,
                )

        # 6. If UIA hasn't been inspected yet for a named native control, prefer UIA first with OCR fallback
        if tgt and (context is None or context.uia_elements is None):
            return StrategyDecision(
                strategy=InteractionStrategy.UIA,
                target_description=tgt,
                reason="Preferring native Windows UI Automation for named desktop control.",
                confidence=0.82,
                required_context=["uia_tree"],
                required_permission_level=risk,
                fallback_eligible=True,
                fallback_strategy=InteractionStrategy.VISION_OCR,
            )

        # 7. Controlled raw keyboard/scroll fallback only when explicitly permitted
        if allow_raw_input and act in ("type", "scroll") and context and context.active_hwnd:
            return StrategyDecision(
                strategy=InteractionStrategy.RAW_INPUT,
                target_description=tgt or act,
                reason="Controlled raw input fallback into verified active foreground window.",
                confidence=0.70,
                required_context=["fresh_context", "focus_lock"],
                required_permission_level=risk,
                fallback_eligible=False,
            )

        return StrategyDecision(
            strategy=InteractionStrategy.UNAVAILABLE,
            target_description=tgt or act,
            reason=f"Could not reliably resolve '{tgt or act}' via Playwright, UIA, or OCR.",
            confidence=0.0,
            required_context=["clarification"],
            required_permission_level=risk,
            fallback_eligible=False,
        )
