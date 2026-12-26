"""SPIDY Unified Intent Router

Provides a single authoritative intent-classification boundary for incoming voice and text queries.
Routes deterministic fast paths (<15ms, zero LLM) and identifies requests requiring the complex
AutonomousAgentController or specialized perception surfaces.

Guarantees:
- Pure classification: ZERO tool execution during routing.
- Complete preservation of existing fast paths and regex semantics.
- Structured RoutingDecision with intent, route_type, parameters, and reason.
- Safe fallback for unknown and complex requests.
- Preservation of correlation ID and session metadata.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple


class RouteType(str, Enum):
    FAST_PATH = "fast_path"
    CANCEL = "cancel"
    STATUS_QUERY = "status_query"
    DIRECT_MEDIA = "direct_media"
    MULTITASK = "multitask"
    SURFACE_NAV = "surface_nav"
    LIVING_MEMORY = "living_memory"
    LOCATION = "location"
    OPERATING_MODE = "operating_mode"
    MARKET_DATA = "market_data"
    NEWS_INFO = "news_info"
    CAMERA_PERCEPTION = "camera_perception"
    SCREEN_VISION = "screen_vision"
    SYSTEM_TELEMETRY = "system_telemetry"
    BRIEFING = "briefing"
    COMPLEX_AGENT = "complex_agent"
    UNKNOWN = "unknown"


@dataclass
class RoutingDecision:
    intent: str
    route_type: RouteType
    parameters: Dict[str, Any] = field(default_factory=dict)
    reason: str = ""
    requires_llm: bool = False
    confidence: float = 1.0
    session_id: Optional[str] = None
    correlation_id: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "intent": self.intent,
            "route_type": self.route_type.value,
            "parameters": self.parameters,
            "reason": self.reason,
            "requires_llm": self.requires_llm,
            "confidence": self.confidence,
            "session_id": self.session_id,
            "correlation_id": self.correlation_id,
            "metadata": self.metadata,
        }


def clean_query(text: str) -> str:
    """Strips conversational wakewords and prefixes (e.g. 'hey spidy', 'computer')."""
    if not text:
        return ""
    return re.sub(
        r"^(?:hey\s+|hi\s+)?(?:friday|spidy|computer)\s*[,:]?\s*",
        "",
        text.strip(),
        flags=re.IGNORECASE,
    ).strip()


class IntentRouter:
    """Unified intent classification engine."""

    # Known fast-launch desktop applications
    KNOWN_FAST_APPS: Dict[str, Tuple[str, str]] = {
        "open notepad": ("notepad", "Notepad"),
        "launch notepad": ("notepad", "Notepad"),
        "open calculator": ("calc", "Calculator"),
        "launch calculator": ("calc", "Calculator"),
        "open calc": ("calc", "Calculator"),
        "open terminal": ("wt.exe", "Windows Terminal"),
        "launch terminal": ("wt.exe", "Windows Terminal"),
        "open cmd": ("cmd.exe", "Command Prompt"),
        "open chrome": ("chrome", "Google Chrome"),
        "launch chrome": ("chrome", "Google Chrome"),
        "open edge": ("msedge", "Microsoft Edge"),
        "launch edge": ("msedge", "Microsoft Edge"),
        "open spotify": ("spotify", "Spotify"),
        "launch spotify": ("spotify", "Spotify"),
        "open clock": ("clock", "Clock"),
        "launch clock": ("clock", "Clock"),
        "open the clock": ("clock", "Clock"),
        "open alarms": ("clock", "Clock"),
        "launch alarms": ("clock", "Clock"),
        "open timer": ("clock", "Clock"),
        "open windows clock": ("clock", "Clock"),
        "launch windows clock": ("clock", "Clock"),
    }

    # Media actions map
    DIRECT_MEDIA_MAP: Dict[str, str] = {
        "play": "play",
        "pause": "pause",
        "resume music": "play",
        "play music": "play",
        "pause music": "pause",
        "stop music": "stop",
        "next track": "next",
        "next song": "next",
        "previous track": "previous",
        "previous song": "previous",
        "mute music": "mute",
    }

    @staticmethod
    def _parse_awake_duration(text: str) -> Optional[int]:
        """Parse minutes from natural phrasing like '30 minutes', 'two hours', 'an hour'."""
        t = text.lower().strip()
        words_to_num = {
            "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
            "seven": 7, "eight": 8, "nine": 9, "ten": 10, "twelve": 12,
            "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "forty-five": 45,
            "fifty": 50, "sixty": 60, "ninety": 90,
        }
        if "half an hour" in t or "half hour" in t:
            return 30
        if "an hour" in t or "one hour" in t:
            return 60
        m_hr = re.search(r"\b(\d+|one|two|three|four|five|six|seven|eight|nine|ten|twelve)\s*(?:hours|hour|hrs|hr)\b", t)
        if m_hr:
            v = m_hr.group(1)
            val = int(v) if v.isdigit() else words_to_num.get(v, 1)
            return val * 60
        m_min = re.search(r"\b(\d+|fifteen|twenty|thirty|forty-five|forty|fifty|sixty|ninety)\s*(?:minutes|minute|mins|min|m)\b", t)
        if m_min:
            v = m_min.group(1)
            return int(v) if v.isdigit() else words_to_num.get(v, 30)
        m_num = re.search(r"\bfor\s+(\d+)\b", t)
        if m_num:
            return int(m_num.group(1))
        return None

    def route(
        self,
        query: str,
        session_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> RoutingDecision:
        """Classify incoming user query into a RoutingDecision without side effects."""
        meta = dict(metadata or {})
        correlation_id = meta.get("correlation_id") or meta.get("utterance_id")

        if not query or not query.strip():
            return RoutingDecision(
                intent="unknown",
                route_type=RouteType.UNKNOWN,
                reason="Empty or whitespace query",
                confidence=0.0,
                session_id=session_id,
                correlation_id=correlation_id,
                metadata=meta,
            )

        clean_q = clean_query(query)
        lower_q = clean_q.lower().strip()

        # Helper to construct decisions cleanly
        def decision(
            intent: str,
            route_type: RouteType,
            parameters: Optional[Dict[str, Any]] = None,
            reason: str = "",
            requires_llm: bool = False,
            confidence: float = 1.0,
        ) -> RoutingDecision:
            return RoutingDecision(
                intent=intent,
                route_type=route_type,
                parameters=parameters or {},
                reason=reason,
                requires_llm=requires_llm,
                confidence=confidence,
                session_id=session_id,
                correlation_id=correlation_id,
                metadata=meta,
            )

        # -------------------------------------------------------------
        # 0. Contextual Reference Resolution & Safety Guards
        # -------------------------------------------------------------
        resolved_q = clean_q
        ref_bindings: Dict[str, Any] = {}
        if session_id:
            try:
                from conversation_manager import conversation_manager
                resolved_q, ref_bindings = conversation_manager.resolve_references(session_id, clean_q)
            except Exception:
                pass

        # Consequential action safety guard:
        # If an action reference is ambiguous or uncertain, never execute consequential actions
        if ref_bindings.get("safe_to_execute") is False or ref_bindings.get("requires_clarification") is True:
            return decision(
                intent="clarification_needed",
                route_type=RouteType.COMPLEX_AGENT,
                parameters={
                    "query": clean_q,
                    "ambiguous_candidates": ref_bindings.get("candidates", []),
                    "requires_clarification": True,
                },
                reason="Consequential action requested on ambiguous or uncertain reference; requiring clarification.",
                requires_llm=True,
                confidence=0.5,
            )

        # Contextual weather follow-up (e.g. "What about in Paris?")
        if ref_bindings.get("intent") == "weather_followup":
            loc = ref_bindings.get("resolved_qualifier", "")
            return decision(
                intent="get_weather",
                route_type=RouteType.FAST_PATH,
                parameters={"location": loc},
                reason=f"Contextual weather follow-up resolved for location: {loc}",
            )

        # Contextual close application fast path
        if ref_bindings.get("intent") == "close_application" and ref_bindings.get("resolved_entity"):
            app_target = ref_bindings["resolved_entity"]
            return decision(
                intent="close_application",
                route_type=RouteType.FAST_PATH,
                parameters={"app_name": app_target, "app_target": app_target},
                reason=f"Contextual close application reference resolved: {app_target}",
            )

        # Contextual cancel task
        if ref_bindings.get("intent") == "cancel_task" and ref_bindings.get("resolved_task_id"):
            task_id = ref_bindings["resolved_task_id"]
            return decision(
                intent="cancel_task",
                route_type=RouteType.CANCEL,
                parameters={"target_keyword": task_id, "task_id": task_id},
                reason=f"Contextual task cancellation reference resolved: {task_id}",
            )

        # Contextual complete task
        if ref_bindings.get("intent") == "complete_task" and (ref_bindings.get("resolved_task_id") or ref_bindings.get("resolved_task_title")):
            t_target = ref_bindings.get("resolved_task_title") or ref_bindings.get("resolved_task_id")
            return decision(
                intent="complete_task",
                route_type=RouteType.FAST_PATH,
                parameters={"target": t_target, "task_id": ref_bindings.get("resolved_task_id")},
                reason=f"Contextual task completion reference resolved: {t_target}",
            )

        # Contextual reschedule task
        if ref_bindings.get("intent") == "reschedule_task" and (ref_bindings.get("resolved_task_id") or ref_bindings.get("resolved_task_title")):
            t_target = ref_bindings.get("resolved_task_title") or ref_bindings.get("resolved_task_id")
            new_time = ref_bindings.get("new_time", "")
            return decision(
                intent="reschedule_task",
                route_type=RouteType.FAST_PATH,
                parameters={"target": t_target, "new_time": new_time, "task_id": ref_bindings.get("resolved_task_id")},
                reason=f"Contextual task reschedule reference resolved: {t_target} to {new_time}",
            )

        # Contextual minimize/maximize window
        if ref_bindings.get("intent") in ("minimize_window", "maximize_window", "restore_window") and ref_bindings.get("resolved_entity"):
            act_name = ref_bindings["intent"]
            app_target = ref_bindings["resolved_entity"]
            return decision(
                intent=act_name,
                route_type=RouteType.FAST_PATH,
                parameters={"action": act_name.replace("_window", ""), "app_target": app_target},
                reason=f"Contextual window control reference resolved: {act_name} on {app_target}",
            )

        # If a pronoun or entity was resolved, update clean_q and lower_q so subsequent routing evaluates the grounded query
        if resolved_q != clean_q:
            clean_q = resolved_q
            lower_q = clean_q.lower().strip()

        # -------------------------------------------------------------
        # 1. Instant Cancellation & Interruption
        # -------------------------------------------------------------
        is_cancel_intent = (
            lower_q in (
                "stop", "cancel", "abort", "halt", "quiet", "shut up",
                "be quiet", "silence", "stop talking", "stop listening"
            )
            or bool(re.search(
                r"^(?:cancel|stop|abort|halt|kill)\s+(?:the\s+)?(?:current\s+|currently\s+running\s+)?(?:operation|task|action|job|process|work|execution)(?:\s+(?:that\s+is\s+)?(?:currently\s+)?running)?$",
                lower_q,
            ))
            or bool(re.match(r"^(?:cancel|stop|abort)\s+(?:the\s+)?(.+?)\s+task$", lower_q))
        )
        if is_cancel_intent:
            target_kw = None
            m_cancel = re.match(r"^(?:cancel|stop|abort)\s+(?:the\s+)?(.+?)\s+task$", lower_q)
            if m_cancel:
                target_kw = m_cancel.group(1).strip()
            return decision(
                intent="cancel_task",
                route_type=RouteType.CANCEL,
                parameters={"target_keyword": target_kw},
                reason="Instant cancellation or halt requested by user",
            )

        # -------------------------------------------------------------
        # 2. Task Status Inquiry
        # -------------------------------------------------------------
        if re.search(
            r"^(?:what\s+are\s+you\s+(?:doing|working\s+on)|how\s+is\s+the\s+task\s+going|task\s+status|status\s+of\s+(?:the\s+)?task|what(?:'s|\s+is)\s+running)\b",
            lower_q,
        ):
            return decision(
                intent="task_status",
                route_type=RouteType.STATUS_QUERY,
                reason="User requested active task execution status",
            )

        # -------------------------------------------------------------
        # 3. Compound Multitasking Decomposition Check
        # -------------------------------------------------------------
        # Check if the query decomposes into 2 or more discrete sub-tasks
        try:
            from task_manager import task_manager
            sub_requests = task_manager.decompose_compound_request(clean_q)
            if len(sub_requests) >= 2:
                is_sequential = task_manager.is_sequential_compound_request(clean_q)
                return decision(
                    intent="multitask_compound",
                    route_type=RouteType.MULTITASK,
                    parameters={
                        "sub_requests": sub_requests,
                        "execution_mode": "sequential" if is_sequential else "parallel",
                    },
                    reason=f"Compound request decomposed into {len(sub_requests)} sub-tasks ({'sequential' if is_sequential else 'parallel'})",
                )
        except Exception:
            pass

        # -------------------------------------------------------------
        # 4. Deterministic Host Audio & Volume Control Fast Paths
        # -------------------------------------------------------------
        if lower_q in ("volume up", "increase volume", "louder", "turn it up"):
            return decision(
                intent="volume_up",
                route_type=RouteType.FAST_PATH,
                parameters={"delta": 10},
                reason="Deterministic volume increase fast path",
            )
        if lower_q in ("volume down", "decrease volume", "lower volume", "quieter", "turn it down"):
            return decision(
                intent="volume_down",
                route_type=RouteType.FAST_PATH,
                parameters={"delta": -10},
                reason="Deterministic volume decrease fast path",
            )
        if lower_q in ("mute", "mute audio", "mute sound", "silence audio"):
            return decision(
                intent="mute_audio",
                route_type=RouteType.FAST_PATH,
                reason="Deterministic mute fast path",
            )
        if lower_q in ("unmute", "unmute audio", "unmute sound"):
            return decision(
                intent="unmute_audio",
                route_type=RouteType.FAST_PATH,
                reason="Deterministic unmute fast path",
            )
        m_vol = re.match(r"^(?:set\s+volume(?:\s+to)?|volume)\s+(\d{1,3})(?:\s*%)?$", lower_q)
        if m_vol:
            lvl = max(0, min(100, int(m_vol.group(1))))
            return decision(
                intent="set_volume",
                route_type=RouteType.FAST_PATH,
                parameters={"level": lvl},
                reason=f"Deterministic set volume to {lvl}%",
            )

        # -------------------------------------------------------------
        # 5. System Hardware Stats Fast Paths
        # -------------------------------------------------------------
        if lower_q in ("battery", "battery status", "battery level", "what is my battery", "how much battery"):
            return decision(
                intent="get_battery_state",
                route_type=RouteType.FAST_PATH,
                reason="Deterministic battery state fast path",
            )
        if lower_q in ("cpu", "cpu usage", "what is the cpu usage", "check cpu"):
            return decision(
                intent="get_cpu_usage",
                route_type=RouteType.FAST_PATH,
                reason="Deterministic CPU usage fast path",
            )
        if lower_q in ("ram", "memory", "ram usage", "memory usage", "how much ram"):
            return decision(
                intent="get_memory_usage",
                route_type=RouteType.FAST_PATH,
                reason="Deterministic RAM usage fast path",
            )
        if lower_q in ("time", "what time is it", "current time", "what's the time"):
            return decision(
                intent="get_time",
                route_type=RouteType.FAST_PATH,
                reason="Deterministic current time fast path",
            )
        if lower_q in ("date", "what's the date", "what is today's date", "today's date"):
            return decision(
                intent="get_date",
                route_type=RouteType.FAST_PATH,
                reason="Deterministic current date fast path",
            )

        # -------------------------------------------------------------
        # 6. Window Management Fast Paths
        # -------------------------------------------------------------
        if lower_q in ("minimize window", "minimize active window", "minimize this"):
            return decision(
                intent="minimize_window",
                route_type=RouteType.FAST_PATH,
                parameters={"target": "active"},
                reason="Deterministic window minimize fast path",
            )
        if lower_q in ("maximize window", "maximize active window", "maximize this"):
            return decision(
                intent="maximize_window",
                route_type=RouteType.FAST_PATH,
                parameters={"target": "active"},
                reason="Deterministic window maximize fast path",
            )
        if lower_q in ("restore window", "restore this window"):
            return decision(
                intent="restore_window",
                route_type=RouteType.FAST_PATH,
                parameters={"target": "active"},
                reason="Deterministic window restore fast path",
            )

        # -------------------------------------------------------------
        # 7. Browser Tab Control Fast Paths
        # -------------------------------------------------------------
        if lower_q in ("close tab", "close this tab", "close the tab", "close current tab", "close the current tab"):
            return decision(
                intent="close_tab",
                route_type=RouteType.FAST_PATH,
                reason="Deterministic browser tab close fast path",
            )
        if lower_q in ("new tab", "open a new tab", "open new tab", "open another tab"):
            return decision(
                intent="new_tab",
                route_type=RouteType.FAST_PATH,
                reason="Deterministic browser new tab fast path",
            )

        # -------------------------------------------------------------
        # 8. YouTube Ad Skipping & Direct Media Fast Paths
        # -------------------------------------------------------------
        if lower_q in (
            "skip ad", "skip the ad", "skip ads", "skip the advertisement",
            "skip advertisement", "skip it", "skip this", "skip commercial"
        ):
            return decision(
                intent="skip_ad",
                route_type=RouteType.FAST_PATH,
                reason="Deterministic YouTube ad skip fast path",
            )
        if lower_q in ("pause video", "pause the video", "pause playback", "resume video", "resume the video", "resume playback"):
            act = "pause" if "pause" in lower_q else "resume"
            return decision(
                intent="toggle_video_playback",
                route_type=RouteType.FAST_PATH,
                parameters={"action": act},
                reason=f"Deterministic video {act} fast path",
            )
        if lower_q in ("fullscreen", "full screen", "exit fullscreen", "toggle fullscreen"):
            return decision(
                intent="toggle_fullscreen",
                route_type=RouteType.FAST_PATH,
                reason="Deterministic video fullscreen toggle fast path",
            )
        if lower_q in ("next video", "skip video"):
            return decision(
                intent="next_video",
                route_type=RouteType.FAST_PATH,
                reason="Deterministic next video fast path",
            )
        if lower_q in ("close video", "close the video", "stop video"):
            return decision(
                intent="close_video",
                route_type=RouteType.FAST_PATH,
                reason="Deterministic close video fast path",
            )

        # -------------------------------------------------------------
        # 9. Known Fast-Launch Applications
        # -------------------------------------------------------------
        if lower_q in self.KNOWN_FAST_APPS:
            app_target, friendly_name = self.KNOWN_FAST_APPS[lower_q]
            return decision(
                intent="open_application",
                route_type=RouteType.FAST_PATH,
                parameters={"app_target": app_target, "friendly_name": friendly_name},
                reason=f"Deterministic fast launch for {friendly_name}",
            )

        # -------------------------------------------------------------
        # 10. Timer Fast Paths
        # -------------------------------------------------------------
        t_match = re.search(
            r"\b(?:(?:set|start|create|run)\s+(?:a\s+)?timer\s+(?:for\s+)?|timer\s+(?:for\s+)?|countdown\s+(?:for\s+)?)(\d+)\s*(s|sec|secs|second|seconds|m|min|mins|minute|minutes|h|hr|hrs|hour|hours)\b",
            lower_q,
        )
        if not t_match:
            t_match = re.search(
                r"\b(\d+)\s*[- ]?(s|sec|secs|second|seconds|m|min|mins|minute|minutes|h|hr|hrs|hour|hours)\s+(?:timer|countdown)\b",
                lower_q,
            )
        if t_match:
            val = int(t_match.group(1))
            unit = t_match.group(2).lower()
            if unit.startswith("s"):
                dur_secs = val
                spoken_unit = "second" if val == 1 else "seconds"
            elif unit.startswith("m"):
                dur_secs = val * 60
                spoken_unit = "minute" if val == 1 else "minutes"
            elif unit.startswith("h"):
                dur_secs = val * 3600
                spoken_unit = "hour" if val == 1 else "hours"
            else:
                dur_secs = val * 60
                spoken_unit = "minutes"
            return decision(
                intent="set_timer",
                route_type=RouteType.FAST_PATH,
                parameters={
                    "duration_seconds": dur_secs,
                    "label": f"{val} {spoken_unit} timer",
                    "display_value": val,
                    "display_unit": spoken_unit,
                },
                reason=f"Deterministic timer creation for {val} {spoken_unit}",
            )

        if re.search(r"\b(?:cancel\s+(?:the\s+)?timer|stop\s+(?:the\s+)?timer|abort\s+(?:the\s+)?timer)\b", lower_q):
            return decision(
                intent="cancel_timer",
                route_type=RouteType.FAST_PATH,
                parameters={"timer_id": ""},
                reason="Deterministic timer cancellation",
            )
        if re.search(r"\b(?:list\s+timers|show\s+timers|check\s+timers|active\s+timers|how\s+much\s+time\s+left\s+on\s+(?:the\s+)?timer)\b", lower_q):
            return decision(
                intent="list_timers",
                route_type=RouteType.FAST_PATH,
                reason="Deterministic active timers query",
            )

        # -------------------------------------------------------------
        # 11. Alarm Fast Paths
        # -------------------------------------------------------------
        a_match = re.search(
            r"\b(?:(?:set|create|start)\s+(?:an?\s+)?alarm\s+(?:for\s+|at\s+)?|wake\s+me\s+up\s+(?:at\s+|for\s+)?|alarm\s+(?:for\s+|at\s+)?)(.+)$",
            lower_q,
        )
        if a_match:
            time_spec = a_match.group(1).strip()
            return decision(
                intent="set_alarm",
                route_type=RouteType.FAST_PATH,
                parameters={"time_str": time_spec, "label": "Alarm", "open_clock_app": True},
                reason=f"Deterministic alarm creation for '{time_spec}'",
            )
        if re.search(
            r"\b(?:(?:tell\s+me\s+)?(?:whether|if)\s+(?:the\s+)?alarm\s+(?:was\s+|is\s+)?(?:successfully\s+)?(?:configured|set)|is\s+(?:the\s+|an\s+)?alarm\s+set|check\s+(?:the\s+)?alarm|list\s+alarms|active\s+alarms)\b",
            lower_q,
        ):
            return decision(
                intent="query_alarm",
                route_type=RouteType.FAST_PATH,
                reason="Deterministic alarm status query",
            )
        if re.search(r"\b(?:cancel\s+(?:the\s+)?alarm|stop\s+(?:the\s+)?alarm|abort\s+(?:the\s+)?alarm|turn\s+off\s+(?:the\s+)?alarm)\b", lower_q):
            return decision(
                intent="cancel_alarm",
                route_type=RouteType.FAST_PATH,
                reason="Deterministic alarm cancellation",
            )

        # -------------------------------------------------------------
        # 12. Reminder Fast Paths
        # -------------------------------------------------------------
        if re.search(r"\b(?:remind\s+me\b|set\s+a\s+reminder)\b", lower_q):
            # Parse reminder parameters if alarm_service parser is available
            label = clean_q
            time_spec = ""
            rec = None
            try:
                from alarm_service import parse_reminder_request
                label, time_spec, rec = parse_reminder_request(clean_q)
            except Exception:
                pass
            return decision(
                intent="set_reminder",
                route_type=RouteType.FAST_PATH,
                parameters={"label": label, "time_str": time_spec, "recurrence": rec},
                reason="Deterministic reminder creation",
            )
        if re.search(r"\b(?:what\s+reminders|list\s+reminders|check\s+reminders|active\s+reminders|show\s+reminders|my\s+reminders)\b", lower_q):
            return decision(
                intent="query_reminder",
                route_type=RouteType.FAST_PATH,
                reason="Deterministic reminder list query",
            )
        rem_c_m = re.search(r"\b(?:cancel|delete|remove|stop)\s+(?:my\s+|the\s+)?reminder(?:\s+for\s+(.+))?\b", lower_q)
        if rem_c_m:
            target = (rem_c_m.group(1) or "").strip()
            return decision(
                intent="cancel_reminder",
                route_type=RouteType.FAST_PATH,
                parameters={"target": target},
                reason=f"Deterministic reminder cancellation for target '{target}'",
            )

        # -------------------------------------------------------------
        # 12b. Agenda & Personal Task Fast Paths (Milestone 1)
        # -------------------------------------------------------------
        # Next Focus inquiry
        if re.search(
            r"\b(?:what\s+should\s+i\s+focus\s+on(?:\s+next)?|what(?:'s|\s+is)\s+my\s+next\s+task|next\s+priority|highest\s+priority\s+task|what(?:'s|\s+is)\s+most\s+urgent)\b",
            lower_q,
        ):
            return decision(
                intent="next_focus",
                route_type=RouteType.FAST_PATH,
                reason="Deterministic next focus / priority task inquiry",
            )

        # Task listing / agenda view
        if re.search(
            r"\b(?:list\s+tasks|what\s+are\s+my\s+tasks|show\s+(?:my\s+)?agenda|what(?:'s|\s+is)\s+pending|pending\s+tasks|my\s+agenda|show\s+tasks|view\s+tasks|view\s+agenda)\b",
            lower_q,
        ):
            return decision(
                intent="list_tasks",
                route_type=RouteType.FAST_PATH,
                reason="Deterministic task listing query",
            )

        # Task creation
        task_create_m = re.match(
            r"^(?:create|add|new)\s+(?:a\s+)?(?:personal\s+)?task\s+(.+)$",
            lower_q,
        )
        if task_create_m:
            raw_title = task_create_m.group(1).strip()
            priority = "NORMAL"
            if re.search(r"\b(?:urgent|asap|critical)\b", raw_title):
                priority = "URGENT"
            elif re.search(r"\b(?:high\s+priority|important)\b", raw_title):
                priority = "HIGH"
            elif re.search(r"\b(?:low\s+priority)\b", raw_title):
                priority = "LOW"

            clean_title = re.sub(
                r"\b(?:with\s+priority\s+(?:urgent|high|normal|low)|priority\s+(?:urgent|high|normal|low)|urgently|asap)\b",
                "",
                raw_title,
                flags=re.IGNORECASE,
            ).strip()

            due_time_str = None
            due_m = re.search(r"\b(?:due|by)\s+(.+)$", clean_title, re.IGNORECASE)
            if due_m:
                due_time_str = due_m.group(1).strip()
                clean_title = clean_title[:due_m.start()].strip()

            return decision(
                intent="create_task",
                route_type=RouteType.FAST_PATH,
                parameters={
                    "title": clean_title or raw_title,
                    "priority": priority,
                    "due_time_str": due_time_str,
                },
                reason=f"Deterministic task creation: '{clean_title or raw_title}' (priority: {priority})",
            )

        # Task completion
        task_done_m = re.match(
            r"^(?:complete|mark\s+complete|finish|mark\s+done)\s+(?:task\s+)?(.+)$",
            lower_q,
        )
        if task_done_m:
            target = task_done_m.group(1).strip()
            if target not in ("all", "it", "that", "this"):
                return decision(
                    intent="complete_task",
                    route_type=RouteType.FAST_PATH,
                    parameters={"target": target},
                    reason=f"Deterministic task completion for target '{target}'",
                )

        # Task reschedule
        task_resched_m = re.match(
            r"^(?:reschedule|move|postpone)\s+(?:task\s+)?(.+?)\s+(?:to|for)\s+(.+)$",
            lower_q,
        )
        if task_resched_m:
            target = task_resched_m.group(1).strip()
            new_time = task_resched_m.group(2).strip()
            if target not in ("it", "that", "this"):
                return decision(
                    intent="reschedule_task",
                    route_type=RouteType.FAST_PATH,
                    parameters={"target": target, "new_time": new_time},
                    reason=f"Deterministic task reschedule for target '{target}' to '{new_time}'",
                )

        # -------------------------------------------------------------
        # 12c. Daily Executive Briefing (Milestone 1)
        # -------------------------------------------------------------
        briefing_patterns = [
            r"\bmorning\s+briefing\b",
            r"\bdaily\s+briefing\b",
            r"\bexecutive\s+briefing\b",
            r"\bbrief\s+me\b",
            r"\bwhat(?:'s|\s+is)\s+happening\s+today\b",
            r"\bwhat\s+do\s+i\s+have\s+(?:today|planned)\b",
            r"\bwhat(?:'s|\s+is)\s+on\s+my\s+schedule\b",
            r"\btoday(?:'s)?\s+agenda\b",
        ]
        if any(re.search(pat, lower_q) for pat in briefing_patterns):
            return decision(
                intent="daily_briefing",
                route_type=RouteType.BRIEFING,
                reason="Daily executive briefing and personal agenda requested",
            )

        # -------------------------------------------------------------
        # 13. Insomnia & Awake Session Fast Paths
        # -------------------------------------------------------------
        is_awake_status = bool(
            re.search(r"\b(?:how much time is left|time left in (?:my |the )?(?:current )?(?:awake |insomnia |power )?session)\b", lower_q)
            or re.search(r"\b(?:show me (?:my )?(?:current )?(?:power|awake|insomnia)[-\s]session status)\b", lower_q)
            or lower_q in (
                "awake status", "insomnia status", "is insomnia active", "check awake session",
                "sleep guard status", "are you keeping the laptop awake", "is the laptop awake",
                "is my laptop staying awake", "power-session status", "power session status"
            )
        )
        if is_awake_status:
            return decision(
                intent="awake_session_status",
                route_type=RouteType.FAST_PATH,
                reason="Deterministic awake session status query",
            )

        is_awake_extend = bool(
            re.search(r"\bextend\s+(?:my\s+|the\s+)?(?:awake\s+|insomnia\s+|power\s+)?session\b", lower_q)
            or re.search(r"\badd\s+(?:more\s+)?time\s+to\s+(?:my\s+|the\s+)?(?:awake\s+|insomnia\s+|power\s+)?session\b", lower_q)
        )
        if is_awake_extend:
            mins = self._parse_awake_duration(lower_q) or 15
            return decision(
                intent="awake_session_extend",
                route_type=RouteType.FAST_PATH,
                parameters={"minutes": mins},
                reason=f"Deterministic awake session extension by {mins} minutes",
            )

        is_awake_end = bool(
            re.search(r"\b(?:end|stop|cancel|terminate|kill)\s+(?:the\s+|my\s+)?(?:awake\s+|insomnia\s+|power\s+)?session\b", lower_q)
            or lower_q in (
                "stop awake", "stop awake session", "end awake session", "cancel awake session",
                "stop insomnia", "disable insomnia", "insomnia off", "allow sleep", "enable sleep",
                "resume normal sleep", "stop keeping awake"
            )
        )
        if is_awake_end:
            return decision(
                intent="awake_session_end",
                route_type=RouteType.FAST_PATH,
                reason="Deterministic awake session termination",
            )

        is_awake_start = bool(
            re.search(r"\bkeep\s+(?:my\s+)?(?:laptop|computer|screen|pc|system)?\s*awake\b", lower_q)
            or re.search(r"\bprevent\s+(?:system\s+|laptop\s+)?sleep\b", lower_q)
            or re.search(r"\bstart\s+(?:an?\s+)?(?:awake|insomnia)\s+session\b", lower_q)
            or re.search(r"\bstay\s+awake\b", lower_q)
            or lower_q in ("insomnia on", "enable insomnia")
        )
        if is_awake_start:
            mins = self._parse_awake_duration(lower_q)
            return decision(
                intent="awake_session_start",
                route_type=RouteType.FAST_PATH,
                parameters={"minutes": mins},
                reason=f"Deterministic awake session initiation ({mins} minutes)" if mins else "Deterministic awake session initiation (indefinite)",
            )

        if lower_q in ("freeze background apps", "freeze background processes", "suspend background apps"):
            return decision(
                intent="freeze_background_apps",
                route_type=RouteType.FAST_PATH,
                reason="Deterministic background app suspension",
            )
        if lower_q in ("resume background apps", "resume background processes", "unfreeze background apps"):
            return decision(
                intent="resume_background_apps",
                route_type=RouteType.FAST_PATH,
                reason="Deterministic background app resumption",
            )

        # -------------------------------------------------------------
        # 14. Live Weather Fast Path (<500ms, 0 LLM calls)
        # -------------------------------------------------------------
        weather_m = re.search(
            r"\b(?:what(?:'s|\s+is)?\s+(?:the\s+)?(?:current\s+|today(?:'s)?\s+)?weather(?:\s+(?:in|for|at)\s+([a-zA-Z\s]+))?|"
            r"weather(?:\s+(?:in|for|at)\s+([a-zA-Z\s]+))?|"
            r"how(?:'s|\s+is)\s+the\s+weather(?:\s+(?:in|for|at)\s+([a-zA-Z\s]+))?|"
            r"forecast(?:\s+(?:in|for|at)\s+([a-zA-Z\s]+))?|"
            r"temperature(?:\s+(?:in|for|at)\s+([a-zA-Z\s]+))?)\b",
            clean_q,
            flags=re.IGNORECASE,
        )
        if weather_m or lower_q in ("weather", "current weather", "forecast", "what's the weather", "how's the weather", "temperature"):
            loc = ""
            if weather_m:
                loc = (weather_m.group(1) or weather_m.group(2) or weather_m.group(3) or weather_m.group(4) or weather_m.group(5) or "").strip()
            return decision(
                intent="get_weather",
                route_type=RouteType.FAST_PATH,
                parameters={"location": loc},
                reason=f"Deterministic live weather lookup for location '{loc}'" if loc else "Deterministic live weather lookup for default location",
            )

        # -------------------------------------------------------------
        # 15. Direct Media Commands (Play, Pause, Next, Previous)
        # -------------------------------------------------------------
        if lower_q in self.DIRECT_MEDIA_MAP:
            action = self.DIRECT_MEDIA_MAP[lower_q]
            return decision(
                intent="control_media",
                route_type=RouteType.DIRECT_MEDIA,
                parameters={"action": action},
                reason=f"Direct media action: {action}",
            )

        # -------------------------------------------------------------
        # 16. Surface Navigation
        # -------------------------------------------------------------
        if lower_q in ("close this", "close surface", "dismiss", "close window", "hide this"):
            return decision(
                intent="close_surface",
                route_type=RouteType.SURFACE_NAV,
                parameters={"surface_id": "active"},
                reason="Surface close navigation event",
            )
        if lower_q in ("go back", "previous surface", "back"):
            return decision(
                intent="back_surface",
                route_type=RouteType.SURFACE_NAV,
                parameters={"surface_id": "active"},
                reason="Surface back navigation event",
            )

        # -------------------------------------------------------------
        # 17. Living Memory Storage & Recall
        # -------------------------------------------------------------
        if lower_q.startswith("remember that ") or lower_q.startswith("remember i prefer ") or lower_q.startswith("remember my "):
            pref_text = clean_q
            for prefix in ("remember that i prefer ", "remember that i like ", "remember that ", "remember i prefer ", "remember my preference that ", "remember my "):
                if lower_q.startswith(prefix):
                    pref_text = clean_q[len(prefix):].strip()
                    break
            return decision(
                intent="remember_preference",
                route_type=RouteType.LIVING_MEMORY,
                parameters={"preference_text": pref_text, "category": "preference"},
                reason=f"Living memory store: '{pref_text}'",
            )

        if any(q in lower_q for q in (
            "what do you remember about my preference", "what do you remember about me",
            "what are my preferences", "what do you remember", "do you remember my preference"
        )):
            return decision(
                intent="recall_preference",
                route_type=RouteType.LIVING_MEMORY,
                parameters={"query": clean_q},
                reason="Living memory recall requested",
            )

        # -------------------------------------------------------------
        # 18. Accurate Geographical Location
        # -------------------------------------------------------------
        location_patterns = [
            "where am i", "where am i located", "where am i right now",
            "what is my location", "what's my location", "what is my current location",
            "what's my current location", "which city am i in", "which state am i in",
            "which city and state am i in", "tell me my location", "my current location"
        ]
        if any(p in lower_q for p in location_patterns):
            return decision(
                intent="get_user_location",
                route_type=RouteType.LOCATION,
                reason="Geographical user location resolution",
            )

        # -------------------------------------------------------------
        # 19. Operating Mode Switching
        # -------------------------------------------------------------
        mode_switch_match = re.search(
            r"(?:switch|change|set|enter)(?:\s+operating)?\s+mode\s+to\s+([a-zA-Z\s]+)|(?:switch|change|set|enter)\s+to\s+([a-zA-Z]+)\s+mode",
            lower_q,
        )
        if mode_switch_match:
            target_mode = (mode_switch_match.group(1) or mode_switch_match.group(2) or "").strip()
            return decision(
                intent="set_operating_mode",
                route_type=RouteType.OPERATING_MODE,
                parameters={"target_mode": target_mode},
                reason=f"Operating mode transition to '{target_mode}'",
            )

        # -------------------------------------------------------------
        # 20. Real-Time Market & Indices
        # -------------------------------------------------------------
        market_patterns = [
            "market update", "stock market", "market summary", "how is the market",
            "nifty", "sensex", "stock price", "stock updates", "share market"
        ]
        is_market_request = any(p in lower_q for p in market_patterns) or (
            "market" in lower_q and any(w in lower_q for w in ("update", "latest", "today", "status", "how", "indices", "stocks"))
        )
        if is_market_request:
            return decision(
                intent="get_market_data",
                route_type=RouteType.MARKET_DATA,
                reason="Real-time financial market indices surface requested",
            )

        # -------------------------------------------------------------
        # 21. Real-Time Current News / Intelligence Surface
        # -------------------------------------------------------------
        news_patterns = [
            "what's happening in the world", "what is happening in the world",
            "what's happening in the news", "what is happening in the news",
            "latest news", "breaking news", "current news", "today's news",
            "world news", "news headlines", "current events", "what happened today",
            "headlines", "head lines", "top stories", "today's headlines", "latest headlines"
        ]
        is_news_request = any(p in lower_q for p in news_patterns) or (
            any(k in lower_q for k in ("news", "headlines", "headline"))
            and any(w in lower_q for w in ("latest", "today", "current", "update", "tech", "technology", "india", "business", "world", "what", "tell", "show", "give", "top", "happening", "right now"))
        )
        if is_news_request:
            category = "top"
            if any(w in lower_q for w in ("tech", "technology", "ai", "software", "gadget")):
                category = "technology"
            elif any(w in lower_q for w in ("india", "nation", "delhi", "mumbai")):
                category = "india"
            elif any(w in lower_q for w in ("business", "market", "economy", "finance", "stock")):
                category = "business"
            elif any(w in lower_q for w in ("world", "global", "international")):
                category = "world"

            return decision(
                intent="get_news",
                route_type=RouteType.NEWS_INFO,
                parameters={"category": category, "query": clean_q},
                reason=f"Real-time news intelligence query ({category})",
            )

        # -------------------------------------------------------------
        # 22. Camera Perception & Privacy Guard
        # -------------------------------------------------------------
        cam_start_patterns = [
            "turn on the camera", "turn on camera", "use the camera", "use camera",
            "turn on webcam", "turn on the webcam", "use the webcam", "use webcam",
            "look at me", "start the camera", "start camera", "enable the camera", "enable camera"
        ]
        if any(p in lower_q for p in cam_start_patterns):
            return decision(
                intent="start_camera",
                route_type=RouteType.CAMERA_PERCEPTION,
                parameters={"action": "start", "duration_seconds": 30.0},
                reason="Explicit camera activation request",
            )

        cam_stop_patterns = [
            "turn off the camera", "turn off camera", "stop the camera", "stop camera",
            "close the camera", "disable the camera", "turn off webcam", "stop webcam",
            "turn the camera off", "shut down the camera"
        ]
        if any(p in lower_q for p in cam_stop_patterns):
            return decision(
                intent="stop_camera",
                route_type=RouteType.CAMERA_PERCEPTION,
                parameters={"action": "stop"},
                reason="Explicit camera deactivation request",
            )

        cam_analyze_patterns = [
            "analyze what the camera sees", "analyze what the webcam sees",
            "what does the camera see", "inspect what the camera sees"
        ]
        if any(p in lower_q for p in cam_analyze_patterns):
            return decision(
                intent="analyze_camera",
                route_type=RouteType.CAMERA_PERCEPTION,
                parameters={"action": "analyze"},
                reason="Camera frame analysis request",
            )

        cam_query_patterns = [
            "can you see me", "do you see me", "can you see through the camera",
            "can you see me from the camera", "are you able to see me",
            "check the camera", "check camera", "what do you see", "is the camera on",
            "is the camera working", "can spidy see me", "am i visible",
            "am i in front of the camera", "can you detect me"
        ]
        if any(p in lower_q for p in cam_query_patterns):
            return decision(
                intent="query_camera",
                route_type=RouteType.CAMERA_PERCEPTION,
                parameters={"action": "query"},
                reason="Camera visibility and presence inquiry",
            )

        # -------------------------------------------------------------
        # 23. Screen Reading / Computer Vision Surface
        # -------------------------------------------------------------
        screen_patterns = [
            "what is on my screen", "what's on my screen", "read my screen",
            "read the screen", "inspect screen", "describe my screen",
            "what does this error say", "explain what i'm looking at", "what am i looking at",
            "summarize this window", "summarize my screen", "summarize what is on my screen",
            "what is this window", "what is open on my screen", "explain this window"
        ]
        if any(p in lower_q for p in screen_patterns):
            return decision(
                intent="analyze_screen",
                route_type=RouteType.SCREEN_VISION,
                parameters={"query": clean_q},
                reason="Visual screen analysis surface requested",
                requires_llm=True,
            )

        # -------------------------------------------------------------
        # 24. System Telemetry Surface
        # -------------------------------------------------------------
        telemetry_patterns = [
            "system status", "system telemetry", "how much ram", "memory usage",
            "cpu usage", "battery level", "check battery", "disk space"
        ]
        if any(p in lower_q for p in telemetry_patterns):
            return decision(
                intent="system_telemetry",
                route_type=RouteType.SYSTEM_TELEMETRY,
                parameters={"query": clean_q},
                reason="System telemetry dashboard surface requested",
            )

        # -------------------------------------------------------------
        # 25. Deterministic Agent Controller Tool Intent (Host execution)
        # -------------------------------------------------------------
        try:
            from agent_controller import AutonomousAgentController
            det = AutonomousAgentController.match_deterministic_intent(clean_q)
            if det:
                tool_name, tool_args = det
                return decision(
                    intent=tool_name,
                    route_type=RouteType.FAST_PATH,
                    parameters=tool_args,
                    reason=f"Deterministic host action tool match: {tool_name}",
                )
        except Exception:
            pass

        # -------------------------------------------------------------
        # 26. Complex Fallback (Autonomous Agent Controller)
        # -------------------------------------------------------------
        return decision(
            intent="complex_agent",
            route_type=RouteType.COMPLEX_AGENT,
            parameters={"query": clean_q},
            reason="No deterministic fast-path matched; routing to Autonomous Agent Controller",
            requires_llm=True,
            confidence=0.8,
        )

    # Idiomatic alias for classification
    classify = route


# Global singleton router instance
intent_router = IntentRouter()
