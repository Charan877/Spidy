"""
SPIDY Voice — Voice-First Permission System

Provides hands-free, voice-authoritative permission validation for consequential desktop actions.
When a tool requests permission:
1. SPIDY enters WAITING_FOR_PERMISSION state.
2. SPIDY verbally asks the user: "Opening {action} requires your permission. Should I continue?"
3. Microphone enters dedicated Voice Permission Listening Mode.
4. User speaks naturally: "Yes", "Go ahead", "Allow it", "Do it", "Proceed", or "No", "Don't", "Cancel".
5. Decision is parsed strictly and safely without requiring mouse interaction.
"""

from enum import Enum
import re
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Set, Tuple

from desktop_companion.protocol import PermissionRequest, PermissionResponse


class RiskLevel(str, Enum):
    LOW_RISK = "LOW_RISK"
    MEDIUM_RISK = "MEDIUM_RISK"
    HIGH_RISK = "HIGH_RISK"
    CRITICAL = "CRITICAL"


def classify_risk(tool_name: str, args: Optional[Dict[str, Any]] = None) -> RiskLevel:
    """Classify risk level of a tool call to determine permission necessity."""
    t = (tool_name or "").lower().strip()
    args = args or {}

    # Critical Actions
    if t in ("system_power_action", "format_drive"):
        return RiskLevel.CRITICAL

    # High Risk Actions
    if t in ("delete_file", "execute_terminal_command", "run_command", "camera_start"):
        cmd = str(args.get("command", "")).lower()
        if any(tok in cmd for tok in ("format ", "shutdown", "del /s", "remove-item -recurse", "rm -rf")):
            return RiskLevel.CRITICAL
        return RiskLevel.HIGH_RISK
    if t == "close_application" and args.get("force"):
        return RiskLevel.HIGH_RISK
    if t == "write_file":
        path = str(args.get("path", "")).lower()
        if "system32" in path or "windows" in path or ".env" in path:
            return RiskLevel.HIGH_RISK
        return RiskLevel.MEDIUM_RISK

    # Medium Risk Actions
    if t in ("open_application", "open_chrome", "open_url", "snap_window", "close_window"):
        return RiskLevel.MEDIUM_RISK

    # Low Risk Actions
    return RiskLevel.LOW_RISK


class PermissionIntent(str, Enum):
    APPROVE = "APPROVE"
    REJECT = "REJECT"
    DEFER = "DEFER"
    CLARIFY = "CLARIFY"
    CANCEL = "CANCEL"
    AMBIGUOUS = "AMBIGUOUS"
    UNRELATED = "UNRELATED"


@dataclass
class PermissionIntentResult:
    intent: PermissionIntent
    confidence: float
    reason: str = ""


_CLARIFY_PATTERNS = (
    "what are you going to do",
    "what exactly are you going to do",
    "what will you do",
    "why do you need",
    "explain first",
    "explain what",
    "tell me what",
    "what does that do",
    "which app",
    "what is this for",
)
_DEFER_PATTERNS = (
    "not now",
    "wait",
    "wait a second",
    "wait a moment",
    "hold on",
    "give me a moment",
    "give me a second",
    "one moment",
    "hang on",
    "later",
)
_CANCEL_PATTERNS = (
    "cancel",
    "abort",
    "stop",
    "never mind",
    "nevermind",
    "forget it",
)
_REJECT_PATTERNS = (
    "no",
    "nope",
    "nah",
    "dont",
    "do not",
    "dont do that",
    "do not do that",
    "i dont want that",
    "i do not want that",
    "deny",
    "denied",
    "reject",
    "disallow",
)
_APPROVE_PATTERNS = (
    "yes",
    "yeah",
    "yep",
    "sure",
    "ok",
    "okay",
    "go ahead",
    "do it",
    "thats fine",
    "that is fine",
    "fine",
    "you can proceed",
    "please proceed",
    "proceed",
    "please continue",
    "continue",
    "allow",
    "allow it",
    "approve",
    "approved",
    "confirm",
    "confirmed",
    "go for it",
    "sounds good",
    "please do",
    "carry on",
)
_AMBIGUOUS_HINTS = ("maybe", "perhaps", "might", "not sure", "i guess", "kind of", "sort of", "probably")


def classify_permission_intent(text: str, risk_level: RiskLevel = RiskLevel.MEDIUM_RISK) -> PermissionIntentResult:
    """Classify natural spoken response to a pending permission challenge without fragile whitelists."""
    if not text or not text.strip():
        return PermissionIntentResult(PermissionIntent.UNRELATED, 0.0, "empty_text")

    clean = text.lower().strip().replace("'", "")
    clean = re.sub(r"[^\w\s]", " ", clean)
    clean = re.sub(r"\s+", " ", clean).strip()
    if not clean:
        return PermissionIntentResult(PermissionIntent.UNRELATED, 0.0, "empty_after_norm")

    words = set(clean.split())

    has_ambig_hedge = any(h in clean for h in _AMBIGUOUS_HINTS)
    has_clarify = any(p in clean for p in _CLARIFY_PATTERNS) or (
        text.strip().endswith("?") and any(w in words for w in ("what", "why", "how", "which", "explain"))
    )
    if has_clarify:
        return PermissionIntentResult(PermissionIntent.CLARIFY, 0.90, "clarification_question")

    has_defer = any(re.search(rf"\b{re.escape(p)}\b", clean) for p in _DEFER_PATTERNS)
    if has_defer:
        return PermissionIntentResult(PermissionIntent.DEFER, 0.90, "postponement_request")

    has_cancel = any(re.search(rf"\b{re.escape(p)}\b", clean) for p in _CANCEL_PATTERNS)
    has_reject = any(re.search(rf"\b{re.escape(p)}\b", clean) for p in _REJECT_PATTERNS)
    has_approve = any(re.search(rf"\b{re.escape(p)}\b", clean) for p in _APPROVE_PATTERNS)

    if has_approve and (has_reject or has_cancel):
        return PermissionIntentResult(PermissionIntent.AMBIGUOUS, 0.40, "conflicting_signals")

    if has_cancel:
        return PermissionIntentResult(PermissionIntent.CANCEL, 0.92, "explicit_cancel")
    if has_reject:
        return PermissionIntentResult(PermissionIntent.REJECT, 0.92, "explicit_reject")

    if has_ambig_hedge:
        return PermissionIntentResult(PermissionIntent.AMBIGUOUS, 0.45, "hedged_response")

    if has_approve:
        if risk_level in (RiskLevel.HIGH_RISK, RiskLevel.CRITICAL) and len(clean.split()) > 8:
            return PermissionIntentResult(PermissionIntent.AMBIGUOUS, 0.55, "high_risk_requires_direct_confirm")
        return PermissionIntentResult(PermissionIntent.APPROVE, 0.92, "natural_approval")

    if len(words) <= 3:
        return PermissionIntentResult(PermissionIntent.AMBIGUOUS, 0.35, "unclear_short_reply")
    return PermissionIntentResult(PermissionIntent.UNRELATED, 0.20, "unrelated_speech")


def parse_spoken_permission(text: str) -> Optional[str]:
    """Parse spoken response for permission intent.
    Returns 'ALLOW', 'DENY', or None if defer/clarify/ambiguous/unrelated.
    """
    res = classify_permission_intent(text)
    if res.intent == PermissionIntent.APPROVE:
        return "ALLOW"
    if res.intent in (PermissionIntent.REJECT, PermissionIntent.CANCEL):
        return "DENY"
    return None


@dataclass
class PermissionGrant:
    """Explicit, scoped, expiring permission grant issued by SPIDY."""

    grant_id: str
    action: str
    target: str = ""
    risk_level: RiskLevel = RiskLevel.MEDIUM_RISK
    approved: bool = False
    created_at: float = 0.0
    expires_at: float = 0.0
    cancelled: bool = False
    used: bool = False


def validate_permission_grant(
    grant: Optional[PermissionGrant],
    action: str,
    target: str = "",
    required_risk: RiskLevel = RiskLevel.MEDIUM_RISK,
    now: Optional[float] = None,
) -> Tuple[bool, str]:
    """Validate that a permission grant is present, approved, unexpired, matching, and unused."""
    if grant is None:
        return False, "Missing permission response; explicit approval is required."
    if grant.cancelled:
        return False, "Permission grant was cancelled."
    if not grant.approved:
        return False, "Permission was denied by user."
    if grant.used:
        return False, "Permission grant was already consumed; duplicate execution blocked."
    cur = time.time() if now is None else float(now)
    if grant.expires_at > 0 and cur > grant.expires_at:
        return False, "Permission grant has expired."
    if grant.action and action and grant.action.lower().strip() != action.lower().strip():
        return False, f"Permission grant action '{grant.action}' does not match '{action}'."
    if grant.target and target and grant.target.lower().strip() != target.lower().strip():
        return False, f"Permission grant target '{grant.target}' does not match '{target}'."
    return True, "Permission grant validated."


@dataclass
class ActiveVoicePermission:
    request: PermissionRequest
    prompt_spoken: str
    created_at: float
    timeout_sec: float = 30.0

    @property
    def is_expired(self) -> bool:
        return (time.time() - self.created_at) > self.timeout_sec


def format_natural_permission_prompt(
    action: str,
    arguments: Optional[Dict[str, Any]] = None,
    risk_level: str = "MEDIUM_RISK",
    fallback_description: str = "",
) -> Tuple[str, str]:
    """Build natural, context-aware (spoken_prompt, display_description) without weakening risk/policy."""
    act = (action or "").strip().lower()
    args = arguments if isinstance(arguments, dict) else {}
    try:
        if act == "open_application":
            app = str(args.get("app_name") or "that app").strip()
            return (f"I can open {app} for you. Should I go ahead?", f"Open {app}")
        if act == "close_application":
            app = str(args.get("app_name") or "that app").strip()
            force_note = " (force close — unsaved work may be lost)" if args.get("force") else ""
            return (
                f"Hey, I can close {app}{force_note}. Should I go ahead?",
                f"Close {app}{force_note}",
            )
        if act in ("open_chrome", "open_url"):
            url = str(args.get("url") or "that page").strip()
            short_url = url[:60] + ("..." if len(url) > 60 else "")
            return (f"I'm ready to open {short_url} in your browser. Okay to proceed?", f"Open {short_url}")
        if act == "write_file":
            path = str(args.get("path") or "that location").strip()
            return (
                f"I've prepared the file content. Can I save it to {path}?",
                f"Save file to {path}",
            )
        if act == "delete_file":
            path = str(args.get("path") or "that file").strip()
            return (
                f"Careful — this will permanently delete {path}. Do you want me to delete it?",
                f"Permanently delete {path}",
            )
        if act == "execute_terminal_command":
            cmd = str(args.get("command") or "").strip()
            short_cmd = cmd[:64] + ("..." if len(cmd) > 64 else "")
            if short_cmd:
                return (
                    f"I need to run `{short_cmd}` in the terminal to finish this. Is that okay?",
                    f"Run command: {short_cmd}",
                )
            return ("I need to run a terminal command to finish this. Is that okay?", "Run terminal command")
        if act == "system_power_action":
            op = str(args.get("action") or "power action").strip()
            return (
                f"This will trigger a system {op}, which affects your current session. Should I continue?",
                f"System {op} (affects active session)",
            )
        if act == "camera_start":
            return ("I need to turn on your camera for this check. Is that alright?", "Start camera")
    except Exception:
        pass

    label = (action or "this action").replace("_", " ").strip()
    desc = fallback_description.strip() or f"Run {label}"
    return (f"I'm ready to {label}. Want me to go ahead?", desc)


class VoicePermissionManager:
    """Manages the lifecycle of voice-first permission challenges."""

    def __init__(self, timeout_sec: float = 60.0):
        self.timeout_sec = timeout_sec
        self._active: Optional[ActiveVoicePermission] = None

    def extend_deadline(self, extra_sec: float = 30.0):
        if self._active is not None:
            elapsed = max(0.0, time.time() - self._active.created_at)
            new_timeout = max(self._active.timeout_sec, elapsed) + float(extra_sec)
            self._active.timeout_sec = min(180.0, new_timeout)

    def remaining_seconds(self) -> float:
        if self._active is None:
            return 0.0
        return max(0.0, (self._active.created_at + self._active.timeout_sec) - time.time())

    def evaluate_voice_intent(self, text: str) -> Optional[Tuple[PermissionIntentResult, PermissionRequest]]:
        """Evaluate natural spoken response against an active permission challenge."""
        req = self.get_active_challenge()
        if not req:
            return None
        res = classify_permission_intent(text, risk_level=req.risk_level)
        return res, req

    def start_challenge(self, req: PermissionRequest) -> str:
        """Register active permission challenge and return the natural verbal question for SPIDY to speak."""
        spoken, natural_desc = format_natural_permission_prompt(
            action=req.action,
            arguments=getattr(req, "arguments", None),
            risk_level=getattr(req, "risk_level", "MEDIUM_RISK"),
            fallback_description=getattr(req, "description", "") or "",
        )
        if not getattr(req, "description", ""):
            req.description = natural_desc

        self._active = ActiveVoicePermission(
            request=req,
            prompt_spoken=spoken,
            created_at=time.time(),
            timeout_sec=self.timeout_sec,
        )
        return spoken

    def get_active_challenge(self) -> Optional[PermissionRequest]:
        if self._active:
            if self._active.is_expired:
                self._active = None
                return None
            return self._active.request
        return None

    def has_active_challenge(self) -> bool:
        return self.get_active_challenge() is not None

    def evaluate_voice_input(self, text: str) -> Optional[Tuple[str, PermissionRequest]]:
        """Evaluate spoken input against active permission challenge.
        Returns (decision, request) if resolved ('ALLOW' or 'DENY'), else None.
        """
        req = self.get_active_challenge()
        if not req:
            return None

        decision = parse_spoken_permission(text)
        if decision:
            self._active = None
            return (decision, req)

        return None

    def clear(self):
        self._active = None


# Singleton instance
voice_permission_manager = VoicePermissionManager()
