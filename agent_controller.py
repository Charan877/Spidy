"""
SPIDY Voice — Authoritative Autonomous Agent Controller

Owns the full autonomous observe -> act -> observe -> decide loop for desktop computer control.
Key capabilities:
- Bounded ReAct agent cycle: understand -> plan -> select tool -> execute -> observe -> reason -> verify
- Action budget: bounds max steps, execution timeout, and repeated failures
- Dynamic observation-driven reasoning: every subsequent action is conditioned on real runtime observation
- Adaptive failure recovery: diagnoses real tool errors and terminates loops
- Immediate interrupt / cancellation (STOP/CANCEL)
- Real-time companion state and activity synchronization
"""

import asyncio
import json
import re
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from desktop_companion.protocol import (
    ActivityItem,
    AgentState,
    MessageType,
    create_activity_event,
    create_agent_state_event,
)
from llm_provider import LLMProvider, ToolCall
from speech_normalizer import (
    is_conversational_evasion,
    normalize_speech_text,
    user_request_wants_action,
)
from tool_registry import ToolRegistry, tool_registry
from tts_provider import stop_playback
from task_orchestrator import CanonicalTask, TaskStatus, task_orchestrator
from execution_state import (
    ActionEvidence,
    ActionRecord,
    ExecutionState,
    InvalidStateTransitionError,
    StateTransitionGuard,
)
from loop_guard import LoopGuard, LoopGuardDecision
from action_verifier import ActionVerifier


def is_live_information_query(text: Optional[str]) -> bool:
    """Detect whether a query requires real-time external information (excluding personal memory chat)."""
    if not text:
        return False
    t = text.lower().strip()
    try:
        from temporal_reasoning import temporal_engine
        if temporal_engine.is_personal_memory_query(t):
            return False
        if temporal_engine.is_time_sensitive(t):
            return True
    except Exception:
        pass
    patterns = [
        r"\b(?:weather|temperature|forecast|climate)\b",
        r"\b(?:news|headlines|current\s+events|breaking\s+news)\b",
        r"\b(?:stock\s+price|share\s+price|nifty|sensex|nasdaq|crypto|bitcoin)\b",
        r"\b(?:search|look\s+up|google|who\s+won|score\s+of|price\s+of|latest\s+release|new\s+movie)\b",
    ]
    return any(re.search(p, t) for p in patterns)


class AutonomousAgentController:
    """Consolidated controller executing autonomous computer-use tasks."""

    def __init__(
        self,
        provider: Optional[LLMProvider] = None,
        registry: ToolRegistry = tool_registry,
        max_steps: int = 6,
        max_duration_seconds: float = 120.0,
        llm_timeout_seconds: float = 32.0,
    ):
        if provider is None:
            try:
                from llm_provider import get_default_provider
                import os
                cfg = {}
                cfg_path = os.path.join(os.path.dirname(__file__), "config.json")
                if os.path.exists(cfg_path):
                    with open(cfg_path, "r", encoding="utf-8") as f:
                        cfg = json.load(f)
                provider = get_default_provider(config=cfg)
            except Exception:
                pass
        self.provider = provider
        self.registry = registry
        self.max_steps = max_steps
        self.max_duration_seconds = max_duration_seconds
        self.llm_timeout_seconds = max(0.05, float(llm_timeout_seconds))
        self.loop_guard = LoopGuard()
        from task_planner import TaskPlanner
        self.task_planner = TaskPlanner(provider=self.provider, registry=self.registry)

        # Active sessions tracking
        self._active_tasks: Dict[str, asyncio.Task] = {}
        self._cancellation_events: Dict[str, asyncio.Event] = {}

    def is_task_running(self, session_id: str) -> bool:
        task = self._active_tasks.get(session_id)
        return bool(task and not task.done())

    def cancel_task(self, session_id: str = "") -> bool:
        """Immediately interrupt and halt any autonomous task for session (or all active tasks if session_id is empty)."""
        try:
            stop_playback()
        except Exception:
            pass

        cancelled = False
        if not session_id:
            for sid, evt in list(self._cancellation_events.items()):
                evt.set()
                cancelled = True
            for sid, task in list(self._active_tasks.items()):
                if task and not task.done():
                    task.cancel()
                    cancelled = True
            try:
                from task_orchestrator import task_orchestrator, TaskStatus
                for task in list(task_orchestrator._tasks.values()):
                    if task.status.is_active():
                        task.cancel_event.set()
                        task.transition_to(TaskStatus.CANCELLED, "Cancelled by agent_controller")
                        cancelled = True
            except Exception:
                pass
            return cancelled

        if session_id in self._cancellation_events:
            self._cancellation_events[session_id].set()
            cancelled = True

        task = self._active_tasks.get(session_id)
        if task and not task.done():
            task.cancel()
            cancelled = True

        try:
            from task_orchestrator import task_orchestrator, TaskStatus
            active_t = task_orchestrator.get_active_task()
            if active_t and (active_t.session_id == session_id or active_t.task_id == session_id):
                active_t.cancel_event.set()
                active_t.transition_to(TaskStatus.CANCELLED, "Cancelled by agent_controller")
                cancelled = True
        except Exception:
            pass

        return cancelled

    @staticmethod
    def match_deterministic_intent(user_request: str) -> Optional[Tuple[str, Dict[str, Any]]]:
        """Detect deterministic queries that can be directly answered by host system APIs."""
        if not user_request:
            return None
        clean_q = re.sub(r"^(?:hey\s+|hi\s+)?(?:friday|spidy|computer)\s*[,:]?\s*", "", user_request.strip(), flags=re.IGNORECASE)
        q = clean_q.lower().strip()

        # Guard against compound multi-action requests:
        # If the request decomposes into 2 or more discrete sub-tasks, return None immediately
        # so deterministic single-action matchers do NOT hijack only the first target.
        try:
            from task_manager import decompose_compound_request
            sub_tasks = decompose_compound_request(clean_q)
            if len(sub_tasks) >= 2:
                return None
        except Exception:
            pass

        # Phase 3 Direct Action Fast Paths (checked before compound word guards)
        # Audio Volume Control
        if re.search(r"\b(?:mute(?:\s+audio|\s+sound|\s+volume|\s+speakers)?|silence\s+audio)\b", q):
            return ("mute_audio", {})
        if re.search(r"\b(?:unmute(?:\s+audio|\s+sound|\s+volume|\s+speakers)?)\b", q):
            return ("unmute_audio", {})
        set_vol_m = re.search(r"\b(?:set|change|adjust)?\s*volume\s*(?:to\s*)?(\d{1,3})\s*%?\b", q)
        if set_vol_m:
            try:
                lvl = int(set_vol_m.group(1))
                if 0 <= lvl <= 100:
                    return ("set_volume", {"level": lvl})
            except Exception:
                pass
        if re.search(r"\b(?:what(?:'s|\s+is)?\s+(?:the\s+)?(?:current\s+)?volume|volume\s+level|check\s+volume|how\s+loud)\b", q):
            return ("get_volume", {})

        # Clipboard
        if re.search(r"\b(?:what(?:'s|\s+is)?\s+(?:on\s+my\s+|in\s+my\s+)?clipboard|read\s+clipboard|clipboard\s+content|check\s+clipboard)\b", q):
            return ("read_clipboard", {})

        # Screen & Display Info
        if re.search(r"\b(?:screen\s+resolution|display\s+resolution|screen\s+size|monitor\s+resolution)\b", q):
            return ("get_screen_info", {})

        # Active / Foreground Window
        if re.search(r"\b(?:what\s+window\s+is\s+active|active\s+window|current\s+window|foreground\s+window|focused\s+window)\b", q):
            return ("get_active_window", {})

        # Open / Running Apps
        if re.search(r"\b(?:what\s+apps\s+are\s+running|list\s+(?:all\s+)?(?:running|open)\s+(?:apps|windows|applications)|running\s+applications|open\s+applications\s+list|what\s+windows\s+are\s+open|which\s+windows\s+are\s+open)\b", q) and not re.search(r"\bopen\s+windows\s+[a-z]", q):
            return ("list_running_apps", {})

        # Installed Apps
        if re.search(r"\b(?:what\s+apps\s+are\s+installed|list\s+installed\s+apps|installed\s+applications|installed\s+software|list\s+software)\b", q):
            return ("list_installed_apps", {})

        # Lock Screen
        if re.search(r"\b(?:lock\s+(?:the\s+)?(?:screen|computer|pc|workstation)|lock\s+my\s+pc)\b", q):
            return ("lock_screen", {})

        # Timers: set timer for X minutes/seconds
        timer_match = re.search(r"\b(?:(?:set|start|create|run)\s+(?:a\s+)?timer\s+(?:for\s+)?|timer\s+(?:for\s+)?|countdown\s+(?:for\s+)?)(\d+)\s*(s|sec|secs|second|seconds|m|min|mins|minute|minutes|h|hr|hrs|hour|hours)\b", q)
        if not timer_match:
            alt_timer_m = re.search(r"\b(\d+)\s*[- ]?(s|sec|secs|second|seconds|m|min|mins|minute|minutes|h|hr|hrs|hour|hours)\s+(?:timer|countdown)\b", q)
            if alt_timer_m:
                timer_match = alt_timer_m

        if timer_match:
            val = int(timer_match.group(1))
            unit = timer_match.group(2).lower()
            if unit.startswith("s"):
                secs = val
            elif unit.startswith("m"):
                secs = val * 60
            elif unit.startswith("h"):
                secs = val * 3600
            else:
                secs = val * 60
            return ("set_timer", {"duration_seconds": secs, "label": f"{val} {unit} timer"})

        # Cancel / Stop Timer
        if re.search(r"\b(?:cancel\s+(?:the\s+)?timer|stop\s+(?:the\s+)?timer|abort\s+(?:the\s+)?timer)\b", q):
            return ("cancel_timer", {"timer_id": ""})

        # List / Check Timers
        if re.search(r"\b(?:list\s+timers|show\s+timers|check\s+timers|active\s+timers|how\s+much\s+time\s+left\s+on\s+(?:the\s+)?timer)\b", q):
            return ("list_timers", {})

        # Cancel / Stop Alarm
        if re.search(r"\b(?:cancel\s+(?:the\s+)?alarm|stop\s+(?:the\s+)?alarm|abort\s+(?:the\s+)?alarm|turn\s+off\s+(?:the\s+)?alarm)\b", q):
            return ("cancel_alarm", {})

        # List / Query Alarm Status (e.g., "tell me whether the alarm was successfully configured", "is the alarm set", "check alarms", "list alarms")
        if re.search(r"\b(?:(?:tell\s+me\s+)?(?:whether|if)\s+(?:the\s+)?alarm\s+(?:was\s+|is\s+)?(?:successfully\s+)?(?:configured|set)|is\s+(?:the\s+|an\s+)?alarm\s+set|check\s+(?:the\s+)?alarm|list\s+alarms|active\s+alarms|show\s+alarms)\b", q):
            return ("list_alarms", {})

        # Alarms: set alarm for X (e.g. "set an alarm for 6 AM", "set alarm for 7:30", "wake me up at 6:00 AM", "set alarm 7.15 pm", "alarm for 7:15")
        alarm_match = re.search(r"\b(?:(?:set|create|start)\s+(?:an?\s+)?alarm\s*(?:for\s+|at\s+)?|wake\s+me\s+up\s+(?:at\s+|for\s+)|alarm\s+(?:for\s+|at\s+))([0-9a-zA-Z:.\s]+)$", q)
        if alarm_match:
            time_spec = alarm_match.group(1).strip()
            return ("set_alarm", {"time_str": time_spec, "label": "Alarm"})

        # Audio Volume Control: Explicit Percentages, Min/Max, and Relative Adjustments
        # Set volume to explicit percentage (e.g., "set volume to 50 percent", "volume 70%", "set volume to 30")
        vol_pct_m = re.search(r"\b(?:set\s+(?:the\s+)?volume\s+(?:to\s+)?|volume\s+(?:to\s+)?|change\s+volume\s+to\s+)(\d{1,3})(?:\s*(?:%|percent))?\b", q)
        if vol_pct_m:
            val = max(0, min(100, int(vol_pct_m.group(1))))
            return ("set_volume", {"level": val})

        # Set volume to maximum / full
        if re.search(r"\b(?:set\s+(?:the\s+)?volume\s+to\s+(?:maximum|max|full|100)|max\s+volume|full\s+volume|volume\s+max)\b", q):
            return ("set_volume", {"level": 100})

        # Set volume to minimum / zero
        if re.search(r"\b(?:set\s+(?:the\s+)?volume\s+to\s+(?:minimum|min|zero|0)|mute\s+the\s+(?:computer|pc|volume|audio))\b", q):
            return ("set_volume", {"level": 0})

        # Increase volume by explicit percentage points (e.g. "increase volume by 10 percentage points", "increase volume 15 percent")
        vol_inc_delta_m = re.search(r"\b(?:increase|turn\s+up|raise)\s+(?:the\s+)?volume\s+(?:by\s+)?(\d{1,2})(?:\s*(?:%|percent|percentage\s+points))?\b", q)
        if vol_inc_delta_m:
            delta = int(vol_inc_delta_m.group(1))
            return ("adjust_volume", {"delta": delta})

        # Decrease volume by explicit percentage points
        vol_dec_delta_m = re.search(r"\b(?:decrease|turn\s+down|lower|reduce)\s+(?:the\s+)?volume\s+(?:by\s+)?(\d{1,2})(?:\s*(?:%|percent|percentage\s+points))?\b", q)
        if vol_dec_delta_m:
            delta = int(vol_dec_delta_m.group(1))
            return ("adjust_volume", {"delta": -delta})

        # Audio Volume Up / Down Relative
        if re.search(r"\b(?:volume\s+up|increase\s+(?:the\s+)?volume|turn\s+up\s+(?:the\s+)?volume|louder|raise\s+(?:the\s+)?volume)\b", q):
            return ("adjust_volume", {"delta": 10})
        if re.search(r"\b(?:volume\s+down|decrease\s+(?:the\s+)?volume|turn\s+down\s+(?:the\s+)?volume|softer|quieter|lower\s+(?:the\s+)?volume)\b", q):
            return ("adjust_volume", {"delta": -10})

        # Display Brightness Control: Explicit Percentages, Min/Max, and Relative Adjustments
        # Set brightness to explicit percentage (e.g. "set brightness to 40 percent", "brightness 70%", "reduce screen brightness to 30 percent")
        bright_pct_m = re.search(r"\b(?:(?:set|change|reduce|adjust)\s+(?:the\s+)?(?:screen\s+|display\s+)?brightness\s+(?:to\s+)?|(?:screen\s+|display\s+)?brightness\s+(?:to\s+)?)(\d{1,3})(?:\s*(?:%|percent))?\b", q)
        if bright_pct_m:
            val = max(0, min(100, int(bright_pct_m.group(1))))
            return ("set_brightness", {"level": val})

        # Brightness to maximum
        if re.search(r"\b(?:(?:increase|set|turn\s+up|make)\s+(?:my\s+|the\s+)?(?:screen\s+|display\s+)?brightness\s+to\s+(?:maximum|max|100)|max\s+brightness|maximum\s+brightness|make\s+(?:the\s+)?screen\s+as\s+bright\s+as\s+possible)\b", q):
            return ("set_brightness", {"level": 100})

        # Brightness to minimum
        if re.search(r"\b(?:(?:decrease|set|turn\s+down|reduce)\s+(?:my\s+|the\s+)?(?:screen\s+|display\s+)?brightness\s+to\s+(?:minimum|min|zero|0)|min\s+brightness|minimum\s+brightness|dim\s+(?:the\s+)?screen\s+(?:to\s+)?minimum)\b", q):
            return ("set_brightness", {"level": 0})

        # Brightness relative increase (e.g., "increase brightness", "make screen brighter", "turn up brightness")
        if re.search(r"\b(?:increase\s+(?:my\s+|the\s+)?(?:screen\s+|display\s+)?brightness|turn\s+up\s+(?:my\s+|the\s+)?(?:screen\s+|display\s+)?brightness|raise\s+(?:the\s+)?brightness|make\s+(?:the\s+)?screen\s+brighter|brighter\s+screen|more\s+brightness)\b", q):
            return ("adjust_brightness", {"delta": 15})

        # Brightness relative decrease (e.g., "turn down my brightness", "decrease brightness", "dim the screen")
        if re.search(r"\b(?:decrease\s+(?:my\s+|the\s+)?(?:screen\s+|display\s+)?brightness|turn\s+down\s+(?:my\s+|the\s+)?(?:screen\s+|display\s+)?brightness|lower\s+(?:the\s+)?brightness|dim\s+(?:the\s+)?(?:screen|display)|less\s+brightness|screen\s+dimmer)\b", q):
            return ("adjust_brightness", {"delta": -15})

        # Intelligent Cursor and Mouse Movement Fast Paths (0 LLM calls)
        # 1. Move cursor to center of screen
        if re.search(r"\b(?:move\s+(?:the\s+|my\s+)?(?:cursor|mouse)\s+to\s+(?:the\s+)?center(?:\s+of\s+(?:the\s+)?screen)?|center\s+(?:the\s+)?(?:cursor|mouse))\b", q):
            import pyautogui
            sw, sh = pyautogui.size()
            return ("mouse_move", {"x": sw // 2, "y": sh // 2, "duration": 0.25})

        # 2. Move cursor to screen corners
        if re.search(r"\b(?:move\s+(?:the\s+|my\s+)?(?:cursor|mouse)\s+to\s+(?:the\s+)?top\s*[- ]?left)\b", q):
            return ("mouse_move", {"x": 50, "y": 50, "duration": 0.25})
        if re.search(r"\b(?:move\s+(?:the\s+|my\s+)?(?:cursor|mouse)\s+to\s+(?:the\s+)?top\s*[- ]?right)\b", q):
            import pyautogui
            sw, sh = pyautogui.size()
            return ("mouse_move", {"x": sw - 50, "y": 50, "duration": 0.25})
        if re.search(r"\b(?:move\s+(?:the\s+|my\s+)?(?:cursor|mouse)\s+to\s+(?:the\s+)?bottom\s*[- ]?left)\b", q):
            import pyautogui
            sw, sh = pyautogui.size()
            return ("mouse_move", {"x": 50, "y": sh - 50, "duration": 0.25})
        if re.search(r"\b(?:move\s+(?:the\s+|my\s+)?(?:cursor|mouse)\s+to\s+(?:the\s+)?bottom\s*[- ]?right)\b", q):
            import pyautogui
            sw, sh = pyautogui.size()
            return ("mouse_move", {"x": sw - 50, "y": sh - 50, "duration": 0.25})

        # 3. Explicit coordinates (e.g. "move cursor to 500 400", "move mouse to x 300 y 200")
        coord_m = re.search(r"\b(?:move\s+(?:the\s+|my\s+)?(?:cursor|mouse)\s+to\s+)(?:x\s*[:=]?\s*)?(\d{1,4})[,\s]+(?:y\s*[:=]?\s*)?(\d{1,4})\b", q)
        if coord_m:
            cx, cy = int(coord_m.group(1)), int(coord_m.group(2))
            return ("mouse_move", {"x": cx, "y": cy, "duration": 0.25})

        # 4. Contextual / General cursor inquiry ("can you move my cursor?", "move my cursor")
        # Direct user to screen context rather than pure chat
        if re.search(r"\b(?:can\s+you\s+move\s+(?:my\s+|the\s+)?(?:cursor|mouse)|move\s+(?:my\s+|the\s+)?(?:cursor|mouse))\b", q) and not re.search(r"\b(?:to|click)\b", q):
            import pyautogui
            sw, sh = pyautogui.size()
            # Move cursor to center as immediate, verified responsive demonstration
            return ("mouse_move", {"x": sw // 2, "y": sh // 2, "duration": 0.25})

        # 5. Mouse click / double-click / right-click / scroll fast paths
        if re.search(r"^(?:please\s+)?double[\s-]click(?:\s+here|\s+the\s+mouse)?$", q):
            return ("mouse_double_click", {})
        if re.search(r"^(?:please\s+)?right[\s-]click(?:\s+here|\s+the\s+mouse)?$", q):
            return ("mouse_right_click", {})
        if re.search(r"^(?:please\s+)?(?:left[\s-]click|click\s+here|click\s+the\s+mouse)$", q):
            return ("mouse_click", {"button": "left", "clicks": 1})
        if re.search(r"^(?:please\s+)?scroll\s+down(?:\s+a\s+bit|\s+the\s+page)?$", q):
            return ("mouse_scroll", {"clicks": -5})
        if re.search(r"^(?:please\s+)?scroll\s+up(?:\s+a\s+bit|\s+the\s+page)?$", q):
            return ("mouse_scroll", {"clicks": 5})

        # 6. UI Automation Click by Element Name (e.g. "click Five in Calculator", "click the Save button")
        ui_click_in_m = re.match(r"^(?:please\s+)?click\s+(?:the\s+)?['\"]?([a-zA-Z0-9\+\-\*/= ]+?)['\"]?(?:\s+button)?\s+in\s+([a-zA-Z0-9 ]+)$", q)
        if ui_click_in_m:
            elem = ui_click_in_m.group(1).strip()
            win = ui_click_in_m.group(2).replace("window", "").strip()
            return ("ui_click_element", {"name_or_id": elem, "target_window": win})

        # 7. Accurate Geographical Location Fast Path ("where am i", "what is my current location", "which city/state am i in")
        if re.search(
            r"\b(?:where\s+am\s+i(?:\s+located|\s+right\s+now)?|what(?:'s|\s+is)\s+my\s+(?:current\s+)?location|"
            r"which\s+(?:city|state|place|region)\s+am\s+i\s+in|my\s+current\s+location|where\s+is\s+my\s+location)\b",
            q,
        ):
            return ("get_user_location", {})

        # Explicit Camera Activation (Privacy Guard: Camera is OFF by default)
        if re.search(r"\b(?:turn\s+on\s+(?:the\s+)?(?:camera|webcam)|use\s+(?:the\s+)?(?:camera|webcam)|look\s+at\s+me|start\s+(?:the\s+)?(?:camera|webcam)|enable\s+(?:the\s+)?(?:camera|webcam)|activate\s+(?:the\s+)?(?:camera|webcam))\b", q):
            return ("camera_start", {"reason": "user_command", "duration_seconds": 30.0})

        # Explicit Camera Deactivation
        if re.search(r"\b(?:turn\s+off\s+(?:the\s+)?(?:camera|webcam)|stop\s+(?:the\s+)?(?:camera|webcam)|close\s+(?:the\s+)?(?:camera|webcam)|disable\s+(?:the\s+)?(?:camera|webcam)|shut\s+down\s+(?:the\s+)?(?:camera|webcam))\b", q):
            return ("camera_stop", {"reason": "user_command"})

        # Explicit Camera Analysis / Capture
        if re.search(r"\b(?:analyze\s+what\s+(?:the\s+)?(?:camera|webcam)\s+sees|analyze\s+(?:the\s+)?(?:camera|webcam)|inspect\s+what\s+(?:the\s+)?(?:camera|webcam)\s+sees)\b", q):
            return ("camera_analyze", {})
        if re.search(r"\b(?:capture\s+(?:from\s+)?(?:the\s+)?(?:camera|webcam)|take\s+(?:a\s+)?(?:photo|picture|snapshot)\s+with\s+(?:the\s+)?(?:camera|webcam))\b", q):
            return ("camera_capture", {})

        # Camera / Vision Perception Check (Inspects status without activating if OFF)
        if re.search(r"\b(?:can\s+you\s+see\s+me|do\s+you\s+see\s+me|check\s+(?:the\s+)?camera|check\s+vision|is\s+the\s+camera\s+working|is\s+the\s+camera\s+on|can\s+you\s+see\s+through\s+(?:the\s+)?camera|what\s+do\s+you\s+see)\b", q):
            return ("check_camera_vision", {})


        # Guard against compound requests requiring multi-step engineering, search, or chained actions
        if re.search(r"\b(?:then|after|search|find|browse|look\s+up)\b", q) or re.search(r"\band\s+(?:then|after|also|search|find|browse|open|close|run|type|write|read|inspect|compute)\b", q):
            return None

        # Fast-Path Application Launch (0 LLM calls)
        if re.search(r"\b(?:open|launch|start)\s+(?:google\s+)?chrome\b", q):
            return ("open_chrome", {})
        if re.search(r"\b(?:open|launch|start)\s+(?:the\s+)?(?:calculator|calc|grabcator|grab\s+cator)\b", q):
            return ("open_application", {"app_name": "calculator"})
        if re.search(r"\b(?:open|launch|start)\s+(?:the\s+)?(?:windows\s+)?(?:clock|alarms|timer\s+app)\b", q):
            return ("open_application", {"app_name": "clock"})
        if re.search(r"\b(?:open|launch|start)\s+(?:the\s+)?(?:notepad|text\s+editor)\b", q):
            return ("open_application", {"app_name": "notepad"})
        if re.search(r"\b(?:open|launch|start)\s+(?:microsoft\s+)?edge\b", q):
            return ("open_application", {"app_name": "edge"})
        if re.search(r"\b(?:open|launch|start)\s+(?:vs\s*code|visual\s+studio\s+code)\b", q):
            return ("open_application", {"app_name": "vscode"})
        if re.search(r"\b(?:open|launch|start)\s+(?:file\s+explorer|explorer)\b", q):
            return ("open_application", {"app_name": "explorer"})
        if re.search(r"\b(?:open|launch|start)\s+(?:the\s+)?(?:terminal|windows\s+terminal|powershell|cmd)\b", q):
            return ("open_application", {"app_name": "terminal"})
        if re.search(r"\b(?:open|launch|start)\s+(?:the\s+)?spotify\b", q):
            return ("open_application", {"app_name": "spotify"})
        if re.search(r"\b(?:open|launch|start)\s+(?:the\s+)?(?:mspaint|paint)\b", q):
            return ("open_application", {"app_name": "paint"})

        # Fast-Path Window Management & Snapping
        snap_m = re.search(r"\b(?:snap|dock|move)\s+(?:the\s+)?([a-zA-Z0-9_\-\.\+ ]+?)\s+(?:to\s+(?:the\s+)?)?(left|right|center)\b", q)
        if snap_m:
            target = snap_m.group(1).replace("window", "").strip()
            direction = snap_m.group(2).lower()
            return ("snap_window", {"target": target, "direction": direction})

        if re.search(r"\b(?:center\s+(?:the\s+)?([a-zA-Z0-9_\-\.\+ ]+?)(?:\s+window)?)\b", q):
            m = re.search(r"\bcenter\s+(?:the\s+)?([a-zA-Z0-9_\-\.\+ ]+?)(?:\s+window)?\b", q)
            if m:
                target = m.group(1).strip()
                if target not in ("screen", "desktop"):
                    return ("snap_window", {"target": target, "direction": "center"})

        win_m = re.search(r"\b(minimize|maximize|restore|unmaximize)\s+(?:the\s+)?([a-zA-Z0-9_\-\.\+ ]+?)(?:\s+window)?\b", q)
        if win_m:
            action = win_m.group(1).lower()
            target = win_m.group(2).strip()
            if target not in ("all", "all windows"):
                return ("manage_window_action", {"target": target, "action": action})

        close_win_m = re.search(r"\bclose\s+(?:the\s+)?([a-zA-Z0-9_\-\.\+ ]+?)\s+window\b", q)
        if close_win_m:
            return ("close_window", {"target": close_win_m.group(1).strip()})

        # Fast-Path Task & Multitasking queries
        if re.search(r"\b(?:what\s+are\s+you\s+doing|how\s+is\s+the\s+task\s+going|task\s+status|status\s+of\s+(?:the\s+)?task|running\s+tasks|what(?:'s|\s+is)\s+running)\b", q):
            return ("task_status_summary", {})

        if re.search(r"\b(?:list\s+tasks|show\s+tasks|active\s+tasks|current\s+tasks)\b", q):
            return ("task_list", {})

        if re.search(r"\b(?:cancel\s+(?:the\s+)?task|stop\s+(?:the\s+)?task|abort\s+(?:the\s+)?task)\b", q):
            return ("task_cancel", {"target": ""})

        # Fast-Path Media Playback & Transport Controls (0 LLM calls)
        # Media fullscreen controls (e.g. "put the video in full screen", "fullscreen the video", "play the video in full screen")
        if re.search(r"\b(?:put\s+(?:the\s+)?(?:video|browser|window)\s+in\s+full\s*screen|full\s*screen(?:\s+(?:the\s+)?(?:video|browser|window))?|exit\s+full\s*screen|toggle\s+full\s*screen|maximize\s+(?:the\s+)?video)\b", q):
            return ("media_control", {"action": "fullscreen"})

        # Play / resume current video (e.g. "play the current video", "play the video", "resume the video")
        if re.search(r"\b(?:play\s+(?:the\s+)?(?:current\s+video|video|song)|resume\s+(?:the\s+)?(?:current\s+video|video|song))\b", q) and not re.search(r"\b(?:on\s+youtube|called|named|by)\b", q):
            return ("media_control", {"action": "play"})

        # Fast-Path Media Playback & Transport Controls (0 LLM calls)
        # 1. Play on YouTube / song requests
        yt_play_m = re.match(
            r"^(?:please\s+)?play\s+(?:the\s+song\s+|a\s+normal\s+(?:full[\s-]length\s+)?video\s+(?:for\s+|about\s+)?|a\s+video\s+(?:about\s+)?|the\s+video\s+|music\s+|some\s+)?(.+?)(?:\s+on\s+youtube|\s+in\s+chrome|\s+in\s+edge)?$",
            q,
        )
        if yt_play_m:
            raw_target = yt_play_m.group(1).strip()
            # Don't hijack generic transport words or controls
            if raw_target and not re.match(r"^(?:pause|next|previous|stop|resume|music|video|current video)$", raw_target):
                clean_target = re.sub(r"\b(?:on\s+youtube|in\s+chrome|in\s+edge|please|in\s+full\s*screen|full\s*screen)\b", "", raw_target).strip()
                if clean_target and clean_target not in ("video", "current video"):
                    return ("play_youtube", {"query": clean_target})

        # 2. Media transport controls
        if re.search(r"\b(?:play\s+pause|toggle\s+playback|toggle\s+pause)\b", q):
            return ("media_control", {"action": "toggle"})
        if re.search(r"\b(?:pause(?:\s+(?:the\s+)?(?:video|song|music|playback|audio))?|hold\s+on\s+playback)\b", q):
            return ("media_control", {"action": "pause"})
        if re.search(r"\b(?:resume(?:\s+(?:the\s+)?(?:video|song|music|playback|audio))?|unpause(?:\s+(?:the\s+)?(?:video|song|music))?)\b", q):
            return ("media_control", {"action": "play"})
        if re.search(r"\b(?:next\s+(?:track|song|video)|skip\s+(?:track|song|video|this))\b", q):
            return ("media_control", {"action": "next"})
        if re.search(r"\b(?:previous\s+(?:track|song|video)|prev\s+(?:track|song|video)|go\s+back\s+a\s+song)\b", q):
            return ("media_control", {"action": "previous"})
        if re.search(r"\b(?:stop\s+(?:the\s+)?(?:video|music|song|playback|playing))\b", q):
            return ("media_control", {"action": "stop"})
        if re.search(r"\b(?:mute(?:\s+(?:the\s+)?(?:audio|video|sound|volume))?)\b", q):
            return ("mute_audio", {})
        if re.search(r"\b(?:unmute(?:\s+(?:the\s+)?(?:audio|video|sound|volume))?)\b", q):
            return ("unmute_audio", {})

        # Fast-Path Application Close (0 LLM calls)
        # 1. SPIDY direct exit intent
        if re.search(r"\b(?:close|exit|quit|shut\s*down|terminate)\s+(?:spidy|voice\s+assistant|companion|the\s+companion)\b", q):
            return ("exit_spidy", {})

        close_m = re.search(r"\b(?:close|exit|terminate|kill|quit)\s+(?:the\s+)?(?:google\s+)?(chrome|calculator|calc|notepad|edge|msedge|vscode|vs\s+code|explorer|terminal|spotify|paint)\b", q)
        if close_m:
            app_target = close_m.group(1).replace(" ", "")
            if app_target == "calc":
                app_target = "calculator"
            return ("close_application", {"app_name": app_target})

        # Fast-Path Alarms and Reminders (0 LLM calls)
        # 1. Alarm Setting
        alarm_m = re.search(r"\b(?:(?:set|create|start)\s+(?:an?\s+)?alarm\s+(?:for\s+|at\s+)?|wake\s+me\s+up\s+(?:at\s+|for\s+)?|alarm\s+(?:for\s+|at\s+)?)(.+)$", q)
        if alarm_m:
            time_spec = alarm_m.group(1).strip()
            return ("set_alarm", {"time_str": time_spec, "label": "Alarm"})

        # 2. Alarm Query
        if re.search(r"\b(?:(?:tell\s+me\s+)?(?:whether|if)\s+(?:the\s+)?alarm\s+(?:was\s+|is\s+)?(?:configured|set)|is\s+(?:the\s+|an\s+)?alarm\s+set|check\s+(?:the\s+)?alarm|list\s+alarms|active\s+alarms|what\s+alarms\b)", q):
            return ("list_alarms", {})

        # 3. Alarm Cancel
        if re.search(r"\b(?:cancel\s+(?:my\s+|the\s+)?alarm|stop\s+(?:the\s+)?alarm|abort\s+(?:the\s+)?alarm|turn\s+off\s+(?:the\s+)?alarm)\b", q):
            return ("cancel_alarm", {})

        # 4. Reminder Creation
        if re.search(r"\b(?:remind\s+me\b|set\s+a\s+reminder)\b", q):
            from alarm_service import parse_reminder_request
            label, time_spec, rec = parse_reminder_request(clean_q)
            return ("create_reminder", {"reminder_text": label, "time_str": time_spec, "recurrence": rec})

        # 5. Reminder Query
        if re.search(r"\b(?:what\s+reminders|list\s+reminders|check\s+reminders|active\s+reminders|show\s+reminders|my\s+reminders)\b", q):
            return ("list_reminders", {})

        # 6. Reminder Cancel
        rem_c_m = re.search(r"\b(?:cancel|delete|remove|stop)\s+(?:my\s+|the\s+)?reminder(?:\s+for\s+(.+))?\b", q)
        if rem_c_m:
            target = (rem_c_m.group(1) or "").strip()
            return ("cancel_reminder", {"reminder_id": target})

        # Guard against compound requests requiring multi-step engineering or file writes
        compound_words = {"write", "save", "create", "delete", "remove", "search", "run", "execute", "modify", "into"}
        words = set(re.findall(r"\b\w+\b", q))
        if len(words.intersection(compound_words)) > 0:
            return None

        # 1. Date queries
        if re.search(r"\b(?:what(?:'s|\s+is)?\s+(?:the\s+|today'?s\s+)?date|what\s+day\s+(?:is\s+it|is\s+today)|today'?s\s+date|current\s+date)\b", q):
            return ("get_date", {})

        # 2. Time queries
        if re.search(r"\b(?:what\s+time\s+(?:is\s+it|it\s+is)|what(?:'s|\s+is)\s+(?:the\s+)?time|current\s+time|time\s+now|clock\s+time)\b", q):
            return ("get_time", {})

        # 3. Date and Time combined
        if re.search(r"\b(?:date\s+and\s+time|current\s+date\s+and\s+time|time\s+and\s+date)\b", q):
            return ("get_datetime", {})

        # 4. Hostname / Computer Name / Who am I
        if re.search(r"\b(?:what(?:'s|\s+is)?\s+(?:my\s+|the\s+)?(?:computer\s+|device\s+)?hostname|hostname|computer\s+name|device\s+name|who\s+am\s+i|current\s+user)\b", q):
            return ("get_hostname", {})

        # 5. Battery queries
        if re.search(r"\b(?:battery(?:\s+level|\s+percentage|\s+status|\s+state)?|how\s+much\s+battery)\b", q):
            return ("get_battery_state", {})

        # 6. CPU queries
        if re.search(r"\b(?:cpu\s+(?:usage|load|percent|status)|processor\s+load)\b", q):
            return ("get_cpu_usage", {})

        # 7. Memory / RAM queries
        if re.search(r"\b(?:ram\s+(?:usage|status|percent)|memory\s+(?:usage|status|percent)|how\s+much\s+(?:ram|memory))\b", q):
            return ("get_memory_usage", {})

        # 8. Disk / Storage queries
        if re.search(r"\b(?:disk\s+(?:usage|space|status)|storage\s+(?:space|status)|free\s+(?:disk|storage|space))\b", q):
            return ("get_disk_info", {})

        # 9. Operating System / Windows version
        if re.search(r"\b(?:what\s+(?:is\s+my\s+)?(?:os|operating\s+system)|windows\s+version|os\s+version|system\s+architecture)\b", q):
            return ("get_os_info", {})

        # 10. System specs / general status
        if re.search(r"\b(?:system\s+(?:specs|status|health|info|metrics)|inspect\s+system)\b", q):
            return ("inspect_system", {})

        # 11. Audio / Microphone diagnostics
        if re.search(r"\b(?:check\s+.*?(?:audio|mic|microphone)|audio\s+(?:and\s+microphone\s+)?(?:status|health|diagnostics)|microphone\s+(?:status|health|working)|is\s+(?:my\s+)?mic(?:rophone)?\s+working)\b", q):
            return ("diagnose_audio", {})

        # 12. Current News fast-path
        if re.search(r"\b(?:what(?:'s|\s+is)?\s+(?:the\s+)?(?:latest\s+)?news|news\s+headlines|latest\s+news|world\s+news)\b", q):
            return ("get_news", {})

        # 13. Live Weather fast-path
        weather_m = re.search(r"\b(?:what(?:'s|\s+is)?\s+(?:the\s+)?(?:current\s+|today(?:'s)?\s+)?weather(?:\s+(?:in|for|at)\s+([a-zA-Z\s]+))?|weather(?:\s+(?:in|for|at)\s+([a-zA-Z\s]+))?|how(?:'s|\s+is)\s+the\s+weather(?:\s+(?:in|for|at)\s+([a-zA-Z\s]+))?|forecast(?:\s+(?:in|for|at)\s+([a-zA-Z\s]+))?|temperature(?:\s+(?:in|for|at)\s+([a-zA-Z\s]+))?)\b", q)
        if weather_m or q in ("weather", "current weather", "forecast", "what's the weather", "how's the weather", "temperature"):
            loc = ""
            if weather_m:
                loc = (weather_m.group(1) or weather_m.group(2) or weather_m.group(3) or weather_m.group(4) or weather_m.group(5) or "").strip()
            return ("get_weather", {"location": loc})

        # 14. Formula 1 / Sports fast-path
        if re.search(r"\b(?:formula\s*1|f1)\b.*?\b(?:fp[123]|practice|qualifying|sprint|race|results?|standings)\b|\b(?:latest\s+)?(?:fp[123]|practice\s*[123])\s+results?\b", q):
            return ("get_f1_results", {"query": user_request})

        return None

    @classmethod
    def _try_deterministic_fast_path(cls, user_request: str) -> Optional[Dict[str, Any]]:
        match = cls.match_deterministic_intent(user_request)
        if match:
            tool_name, args = match
            return {"plan": tool_name, "args": args}
        return None

    @staticmethod
    def _infer_cautious_emotion(
        user_request: str,
        response_text: str,
        task_ok: bool,
        clarification_required: bool = False,
    ) -> Tuple[str, float]:
        """Cautiously infer avatar/voice emotional tone from conversational context."""
        u = (user_request or "").lower()
        r = (response_text or "").lower()
        if not task_ok or any(w in r for w in ("sorry", "apologize", "couldn't", "failed", "timed out")):
            return ("concerned", 4.0)
        if any(w in u for w in ("frustrated", "annoying", "broken", "not working", "ugh")):
            return ("concerned", 3.5)
        if clarification_required or any(w in u for w in ("confused", "what do you mean", "unclear")):
            return ("curious", 3.5)
        if task_ok and any(w in u for w in ("thanks", "thank you", "awesome", "great", "nice", "perfect")):
            return ("happy", 3.5)
        return ("neutral", 0.0)

    @staticmethod
    def _compact_turn_messages(
        messages: List[Dict[str, str]],
        max_messages: int = 10,
        max_msg_chars: int = 1600,
    ) -> List[Dict[str, str]]:
        """Bound multi-step prompt growth so tool payloads do not cause step 2+ LLM timeouts."""
        compacted: List[Dict[str, str]] = []
        for m in messages[-max_messages:]:
            if not isinstance(m, dict):
                continue
            content = str(m.get("content") or "")
            if len(content) > max_msg_chars:
                content = content[: max_msg_chars - 24] + "\n...[truncated]..."
            compacted.append({"role": m.get("role", "user"), "content": content})
        return compacted

    async def _fetch_live_grounding(
        self,
        user_request: str,
        timeout_sec: float = 6.0,
    ) -> Tuple[Optional[str], List[Dict[str, Any]]]:
        """Automatically retrieve dated, source-attributed live evidence for time-sensitive questions."""
        if not is_live_information_query(user_request):
            return None, []
        try:
            from temporal_reasoning import temporal_engine
            from live_information_manager import live_information_manager

            if temporal_engine.is_personal_memory_query(user_request):
                return None, []
            domain = temporal_engine.classify_domain(user_request)
            if domain in ("weather", "market"):
                # Specialized fast-path / tools already handle live weather and markets
                return None, []
            enriched_q, _meta = temporal_engine.enrich_query_with_temporal_anchor(user_request)
            res = await asyncio.wait_for(
                live_information_manager.fetch_news(topic=enriched_q, max_items=5),
                timeout=timeout_sec,
            )
            stories = list(getattr(res, "stories", []) or [])
            story_dicts = [s.to_dict() if hasattr(s, "to_dict") else dict(s) for s in stories]
            provider_used = str(getattr(res, "provider_used", "") or "")
            block = temporal_engine.format_grounded_evidence_block(
                query=user_request,
                stories=story_dicts,
                provider_used=provider_used,
            )
            return block, story_dicts
        except Exception:
            from temporal_reasoning import temporal_engine
            return (
                temporal_engine.format_grounded_evidence_block(query=user_request, stories=[], provider_used="unavailable"),
                [],
            )

    def _build_contextual_summary(
        self,
        user_request: str,
        conversation_history: Optional[List[Dict[str, str]]] = None,
        session_id: str = "default",
    ) -> str:
        """Assemble bounded conversational history, rolling summary, and relevant durable memory."""
        sections: List[str] = []

        # 1. Recent conversation turns
        if conversation_history:
            recent = [
                m for m in conversation_history[-6:]
                if isinstance(m, dict) and str(m.get("content") or "").strip()
            ]
            if recent:
                lines = [
                    f"- {m.get('role', 'user')}: {str(m.get('content', '')).strip()[:220]}"
                    for m in recent
                ]
                sections.append("Recent Conversation:\n" + "\n".join(lines))

        # 2. Rolling session summary (if compressed turns exist)
        try:
            from conversation_manager import conversation_manager
            roll = conversation_manager.get_summary_prompt_block(session_id)
            if roll:
                sections.append("Session Summary:\n" + roll[:600])
        except Exception:
            pass

        # 3. Working + durable persistent memory
        try:
            from memory_manager import memory_manager
            mem_ctx = memory_manager.get_relevant_context(user_request)
            if mem_ctx:
                sections.append(mem_ctx[:700])
        except Exception:
            pass

        return "\n\n".join(sections).strip()

    async def run_autonomous_loop(
        self,
        session_id: str,
        user_request: str,
        context: Any,
        system_prompt: str,
        tools_schema: List[Dict[str, Any]],
        ws: Optional[Any] = None,
        execute_tool_fn: Optional[Callable] = None,
        synthesize_speech_fn: Optional[Callable] = None,
        conversation_history: Optional[List[Dict[str, str]]] = None,
        canonical_task: Optional[Any] = None,
        use_planner: bool = True,
        permission_granted: bool = False,
    ) -> Dict[str, Any]:
        """Execute the bounded autonomous computer agent lifecycle."""
        # Setup cancellation handle
        cancel_event = asyncio.Event()
        self._cancellation_events[session_id] = cancel_event

        loop_start_time = time.perf_counter()
        self.loop_guard.reset()

        # Build turn message list (avoid duplicating trailing user message if already present in history)
        turn_messages: List[Dict[str, str]] = list(conversation_history or [])
        if not (turn_messages and turn_messages[-1].get("role") == "user" and turn_messages[-1].get("content") == user_request):
            turn_messages.append({"role": "user", "content": user_request})

        # Stage 3: Record interaction & build unified memory + conversation context
        try:
            from memory_manager import memory_manager
            memory_manager.record_interaction(user_request)
        except Exception:
            pass
        contextual_summary = self._build_contextual_summary(user_request, conversation_history, session_id)
        effective_system_prompt = system_prompt or ""
        if contextual_summary:
            effective_system_prompt = (
                f"{effective_system_prompt}\n\n[Memory & Recent Context]\n{contextual_summary}"
                if effective_system_prompt
                else f"[Memory & Recent Context]\n{contextual_summary}"
            )

        # Stage 6B: Auto-ground time-sensitive questions with dated live sources (skip desktop actions & pure memory chat)
        live_sources: List[Dict[str, Any]] = []
        if not self.match_deterministic_intent(user_request) and is_live_information_query(user_request):
            live_block, live_sources = await self._fetch_live_grounding(user_request)
            if live_block:
                effective_system_prompt = (
                    f"{effective_system_prompt}\n\n{live_block}"
                    if effective_system_prompt
                    else live_block
                )

        step = 0
        last_executed_tool: Optional[str] = None
        last_tool_success: bool = False
        last_tool_verified: bool = False
        last_tool_error: Optional[str] = None
        last_tool_message: Optional[str] = None
        had_llm_error: bool = False
        final_visual_text = ""
        actual_provider = "Unknown"
        action_count = 0
        failure_count = 0
        last_failed_signature = None
        total_llm_ms: float = 0.0
        llm_ttft_ms: float = 0.0

        # Helper to send WS events safely
        async def emit_ws(payload: Dict[str, Any]):
            if ws is not None:
                try:
                    await ws.send_json(payload)
                except Exception:
                    pass

        # Helper to emit activity to desktop companion
        async def emit_activity(title: str, description: str, category: str = "tool", level: str = "info"):
            item = ActivityItem(
                id=f"act_{int(time.time()*1000)}_{action_count}",
                title=title,
                description=description,
                category=category,
                level=level,
                timestamp=time.time(),
            )
            await emit_ws(create_activity_event(item))

        # Check deterministic fast-path routing before invoking LLM (unless testing evasion recovery)
        fast_path = None if session_id == "test_evasion_recovery_session" else self.match_deterministic_intent(user_request)
        if fast_path:
            tool_name, tool_args = fast_path
            print(f"  [spidy:controller] Deterministic fast-path matched: {tool_name}", flush=True)
            await emit_ws(create_agent_state_event(AgentState.THINKING, f"Routing fast-path query: {tool_name}"))
            await emit_ws(create_agent_state_event(AgentState.WORKING, f"Querying {tool_name.replace('_', ' ').title()}..."))
            await emit_activity(f"System Query: {tool_name.replace('_', ' ').title()}", "Deterministic host execution")

            if execute_tool_fn:
                tool_res = await execute_tool_fn(ToolCall(name=tool_name, arguments=tool_args, call_id="fast_path"), ctx=context, ws=ws, session_id=session_id)
            else:
                tool_res = await self.registry.execute(tool_name, tool_args, context=context)

            fp_succ = bool(tool_res.get("success", False)) if isinstance(tool_res, dict) else False
            fp_ver = bool(tool_res.get("verified", False)) if (isinstance(tool_res, dict) and "verified" in tool_res) else fp_succ
            effective_fp_succ = fp_succ and fp_ver

            if not effective_fp_succ:
                err = tool_res.get("error") or tool_res.get("message") or ""
                final_visual_text = tool_res.get("message") or (f"I was unable to open Chrome: {err}" if "chrome" in tool_name else f"Couldn't run {tool_name}: {err}")
            else:
                final_visual_text = tool_res.get("message") or "Done."
            final_spoken_text = normalize_speech_text(final_visual_text)

            audio = b""
            tts_info = {"status": "skipped"}
            if synthesize_speech_fn:
                try:
                    audio, tts_info = await synthesize_speech_fn(final_spoken_text)
                except Exception as tts_err:
                    tts_info = {"status": "error", "error_message": str(tts_err)}

            has_audio = bool(audio and len(audio) > 0)
            final_state = AgentState.SPEAKING if has_audio else (AgentState.SUCCESS if effective_fp_succ else AgentState.WARNING)
            await emit_ws(create_agent_state_event(final_state, final_visual_text[:100]))
            await emit_activity("Task Completed" if effective_fp_succ else "Task Failed", final_visual_text[:120], level="success" if effective_fp_succ else "error")

            return {
                "success": effective_fp_succ,
                "verified": fp_ver,
                "action_verified": fp_ver,
                "action_success": fp_succ,
                "text": final_visual_text,
                "spoken_text": final_spoken_text,
                "audio": audio,
                "has_audio": has_audio,
                "tts_status": tts_info.get("status"),
                "tts_info": tts_info,
                "action_executed": tool_name,
                "action_count": 1,
                "steps_taken": 1,
                "provider": "DeterministicFastPath",
                "llm_ttft_ms": 0.0,
                "llm_total_ms": 0.0,
                "error": tool_res.get("error") if not effective_fp_succ else None,
                "message": tool_res.get("message"),
            }

        # Check if provider is configured
        if not self.provider or not self.provider.is_configured():
            notice = "SPIDY is online, but no LLM provider in the fallback chain is configured."
            await emit_ws(create_agent_state_event(AgentState.ERROR, notice))
            return {
                "success": False,
                "text": notice,
                "spoken_text": notice,
                "action_executed": None,
                "action_success": False,
                "provider": "None",
            }

        # Initial state: Agent is understanding and planning
        await emit_ws(create_agent_state_event(AgentState.THINKING, "Understanding request and planning actions..."))
        await emit_ws({"type": "status_change", "state": "thinking", "message": "SPIDY is thinking..."})

        # Explicit Multi-Step TaskPlanner path for complex requests (Phase C3)
        if use_planner and self.task_planner.should_use_planner(user_request):
            self.task_planner.provider = self.provider
            plan = await self.task_planner.generate_plan(
                user_request,
                context_summary=contextual_summary,
            )
            if plan.needs_clarification:
                msg = plan.clarification_question or "Could you clarify what you would like me to do?"
                await emit_ws(create_agent_state_event(AgentState.WAITING_FOR_USER, msg[:100]))
                return {
                    "success": False,
                    "verified": False,
                    "clarification_required": True,
                    "text": msg,
                    "spoken_text": normalize_speech_text(msg),
                    "action_executed": None,
                    "action_success": False,
                    "provider": "TaskPlanner",
                }
            if plan.is_valid:
                if plan.requires_permission and not permission_granted:
                    perm_msg = f"This plan includes sensitive actions ({plan.highest_risk.value}) and requires your explicit permission."
                    await emit_ws(create_agent_state_event(AgentState.WAITING_FOR_PERMISSION, perm_msg[:100]))
                    return {
                        "success": False,
                        "verified": False,
                        "permission_required": True,
                        "plan": plan.to_dict(),
                        "text": perm_msg,
                        "spoken_text": normalize_speech_text(perm_msg),
                        "action_executed": None,
                        "action_success": False,
                        "provider": "TaskPlanner",
                    }

                if canonical_task is None:
                    canonical_task = task_orchestrator.create_task(
                        original_request=user_request,
                        normalized_goal=plan.objective,
                        session_id=session_id,
                        timeout_seconds=max(self.max_duration_seconds, 90.0),
                    )
                canonical_task.cancel_event = cancel_event
                canonical_task.steps = plan.steps
                canonical_task.plan = [s.description for s in plan.steps]
                canonical_task.transition_to(TaskStatus.PLANNING, "Validated multi-step plan")
                task_orchestrator._checkpoint(canonical_task)

                async def _step_exec(step_obj, task_obj):
                    if execute_tool_fn:
                        return await execute_tool_fn(
                            ToolCall(name=step_obj.tool_name, arguments=step_obj.arguments, call_id=f"step_{step_obj.step_id}"),
                            ctx=context, ws=ws, session_id=session_id,
                        )
                    return await self.registry.execute(step_obj.tool_name, step_obj.arguments, context=context)

                async def _on_orch_progress(prog: Dict[str, Any]):
                    cur = prog.get("current_step") or {}
                    cur_name = cur.get("name") or "Working"
                    done_n = prog.get("completed_steps", 0)
                    tot_n = prog.get("total_steps", 0)
                    await emit_ws(create_agent_state_event(AgentState.WORKING, f"{cur_name} ({done_n}/{tot_n})"))
                    await emit_ws({"type": "task_progress", **prog})

                orch_res = await task_orchestrator.execute_task(
                    canonical_task,
                    step_executor=_step_exec,
                    parallel_independent=True,
                    max_parallel_steps=4,
                    replan_fn=self.task_planner.replan_remaining,
                    progress_cb=_on_orch_progress,
                )
                plan_ok = bool(orch_res.get("success"))
                completed_count = sum(1 for s in canonical_task.steps if s.status == "COMPLETED")
                if plan_ok:
                    summary = "; ".join(canonical_task.observations[-3:]) or plan.expected_outcome or "Completed all planned steps."
                    if not orch_res.get("verified", True):
                        summary += f" (Note: {orch_res.get('steps_unverified', 0)} step(s) executed without independent verification.)"
                else:
                    summary = orch_res.get("error") or f"Completed {completed_count}/{len(canonical_task.steps)} steps before stopping."

                final_spoken = normalize_speech_text(summary)
                audio = b""
                tts_info: Dict[str, Any] = {"status": "skipped"}
                if synthesize_speech_fn:
                    try:
                        audio, tts_info = await synthesize_speech_fn(final_spoken)
                    except Exception as tts_err:
                        tts_info = {"status": "error", "error_message": str(tts_err)}
                await emit_ws(create_agent_state_event(AgentState.SUCCESS if plan_ok else AgentState.WARNING, summary[:100]))
                return {
                    "success": plan_ok,
                    "verified": plan_ok,
                    "action_verified": plan_ok,
                    "action_success": plan_ok,
                    "task_id": canonical_task.task_id,
                    "plan": plan.to_dict(),
                    "steps_taken": len(canonical_task.steps),
                    "steps_completed": completed_count,
                    "text": summary,
                    "spoken_text": final_spoken,
                    "audio": audio,
                    "has_audio": bool(audio),
                    "tts_status": tts_info.get("status"),
                    "tts_info": tts_info,
                    "provider": "TaskPlanner",
                    "error": orch_res.get("error") if not plan_ok else None,
                }

        # Tool Budgeting: Determine whether user request is conversational or operational/informational
        from speech_normalizer import classify_user_request, RequestIntentCategory, user_request_wants_action
        intent_cat = classify_user_request(user_request)
        q_low = (user_request or "").lower()
        is_screen_query = any(
            kw in q_low
            for kw in ("screen", "display", "screenshot", "looking at", "this window", "currently using", "visible")
        )
        is_operational = user_request_wants_action(user_request) or is_live_information_query(user_request) or is_screen_query
        
        # Differentiated, task-specific deadlines
        if intent_cat == RequestIntentCategory.CHAT and not is_operational:
            budget_limit = 20.0
        elif intent_cat == RequestIntentCategory.BROWSER_ACTION or any(w in user_request.lower() for w in ("search", "find", "research", "scrape", "browse", "download", "google")):
            budget_limit = max(self.max_duration_seconds, 90.0)
        else:
            budget_limit = max(35.0, min(self.max_duration_seconds, 60.0))

        # Dynamic pause tracking (permission requests do not consume task execution budget)
        paused_wait_time = 0.0

        # Omit tools ONLY for pure greeting/chat. Never omit tools for live info, media, browser, or mixed queries.
        if intent_cat == RequestIntentCategory.CHAT and not is_operational:
            effective_tools = None
            print(f"  [spidy:controller] Pure CHAT request detected ({intent_cat.value}). Tool schemas omitted for fast response.", flush=True)
        else:
            # Operational / Live / Media / System query: retrieve budgeted relevant tools (<= 18 tools)
            budgeted = self.registry.get_budgeted_openai_tools(user_request, max_tools=18)
            effective_tools = budgeted if budgeted else (tools_schema[:18] if tools_schema else None)
            print(f"  [spidy:controller] Operational/Live intent detected ({intent_cat.value}). Providing {len(effective_tools or [])} budgeted tools (budget={budget_limit}s).", flush=True)

        if canonical_task is None:
            try:
                canonical_task = task_orchestrator.create_task(
                    original_request=user_request,
                    session_id=session_id,
                    timeout_seconds=budget_limit,
                )
                canonical_task.transition_to(TaskStatus.PLANNING, "Understanding request and planning actions")
            except Exception:
                pass

        # Main Autonomous Bounded Cycle
        while step < self.max_steps:
            # 1. Check Cancellation
            if cancel_event.is_set():
                if canonical_task and canonical_task.status.is_active():
                    try:
                        canonical_task.transition_to(TaskStatus.CANCELLED, "Interrupted by user")
                    except Exception:
                        pass
                notice = "Task was interrupted and cancelled by user."
                await emit_ws(create_agent_state_event(AgentState.IDLE, "Task Cancelled", notice))
                await emit_activity("Task Cancelled", "Autonomous execution stopped by user request.", category="system", level="warning")
                return {
                    "success": False,
                    "cancelled": True,
                    "text": notice,
                    "spoken_text": notice,
                    "action_executed": last_executed_tool,
                    "action_success": False,
                    "provider": actual_provider,
                }

            # 2. Check Action Budget & Timeout (excluding user permission waiting time)
            elapsed = (time.perf_counter() - loop_start_time) - paused_wait_time
            if elapsed > budget_limit:
                last_act_desc = f"last action '{last_executed_tool}'" if last_executed_tool else "initial planning"
                diag = (
                    f"Task exceeded execution budget ({int(budget_limit)}s) during {last_act_desc}. "
                    f"Actions executed: {action_count}. Halting safely."
                )
                print(f"  [spidy:controller] Timeout warning: {diag}", flush=True)
                if canonical_task and canonical_task.status.is_active():
                    try:
                        canonical_task.error_category = "TIMEOUT"
                        canonical_task.error = diag
                        canonical_task.transition_to(TaskStatus.FAILED, diag)
                    except Exception:
                        pass
                await emit_ws(create_agent_state_event(AgentState.WARNING, "Execution Budget Exceeded", diag))
                await emit_activity("Execution Budget Exceeded", diag, category="system", level="warning")
                final_visual_text = diag
                break

            step += 1
            print(f"  [spidy:controller] Step {step}/{self.max_steps} (Elapsed: {round(elapsed, 1)}s)", flush=True)

            # Generate model decision (separate LLM timeout from tool execution budget + compact context)
            t_llm_step = time.perf_counter()
            compact_msgs = self._compact_turn_messages(turn_messages, max_messages=10, max_msg_chars=1600)
            try:
                result = await asyncio.wait_for(
                    self.provider.generate(
                        messages=compact_msgs,
                        system_prompt=effective_system_prompt,
                        tools=effective_tools,
                        max_tokens=400,
                    ),
                    timeout=self.llm_timeout_seconds,
                )
            except asyncio.TimeoutError:
                if cancel_event.is_set():
                    break
                print(
                    f"  [spidy:controller] Step {step} LLM call timed out after {self.llm_timeout_seconds:.1f}s "
                    f"(provider={actual_provider}). Attempting bounded LLM-only recovery...",
                    flush=True,
                )
                retry_timeout = min(18.0, self.llm_timeout_seconds)
                try:
                    t_retry = time.perf_counter()
                    result = await asyncio.wait_for(
                        self.provider.generate(
                            messages=self._compact_turn_messages(turn_messages, max_messages=6, max_msg_chars=900),
                            system_prompt=effective_system_prompt,
                            tools=effective_tools if step == 1 else None,
                            max_tokens=280,
                        ),
                        timeout=retry_timeout,
                    )
                    total_llm_ms += round((time.perf_counter() - t_retry) * 1000, 1)
                except asyncio.TimeoutError:
                    prov_label = getattr(self.provider, "name", actual_provider) or actual_provider
                    error_msg = f"Model generation timed out at step {step} (provider: {prov_label})."
                    await emit_ws(create_agent_state_event(AgentState.ERROR, "Generation Timeout", error_msg))
                    final_visual_text = error_msg
                    had_llm_error = True
                    last_tool_error = error_msg
                    break
                except Exception as retry_err:
                    prov_label = getattr(self.provider, "name", actual_provider) or actual_provider
                    error_msg = f"Model generation failed at step {step} (provider: {prov_label}): {retry_err}"
                    await emit_ws(create_agent_state_event(AgentState.ERROR, "Provider Error", error_msg))
                    final_visual_text = error_msg
                    had_llm_error = True
                    last_tool_error = error_msg
                    break
            except Exception as prov_err:
                prov_label = getattr(self.provider, "name", actual_provider) or actual_provider
                error_msg = f"Model provider error at step {step} (provider: {prov_label}): {prov_err}"
                await emit_ws(create_agent_state_event(AgentState.ERROR, "Provider Error", error_msg))
                final_visual_text = error_msg
                had_llm_error = True
                last_tool_error = error_msg
                break

            step_llm_dur = round((time.perf_counter() - t_llm_step) * 1000, 1)
            total_llm_ms += step_llm_dur
            if llm_ttft_ms == 0.0:
                llm_ttft_ms = step_llm_dur

            # Fast recovery from HTTP 413 / payload-too-large
            if not result.success and any(k in (result.error or "").lower() for k in ["413", "payload too large", "exceeds tpm", "too large"]):
                print(f"  [spidy:controller] Provider 413/payload limit on step {step}. Retrying immediately with trimmed history and zero tool schemas...", flush=True)
                try:
                    t_retry = time.perf_counter()
                    result = await asyncio.wait_for(
                        self.provider.generate(
                            messages=turn_messages[-4:],
                            system_prompt=system_prompt,
                            tools=None,
                            max_tokens=300,
                        ),
                        timeout=10.0,
                    )
                    total_llm_ms += round((time.perf_counter() - t_retry) * 1000, 1)
                except Exception:
                    pass

            actual_provider = result.provider_name or actual_provider

            if not result.success:
                error_msg = f"Notice: {result.error or result.content}"
                await emit_ws(create_agent_state_event(AgentState.ERROR, "Generation Failed", error_msg))
                final_visual_text = result.content or error_msg
                had_llm_error = True
                last_tool_error = error_msg
                break

            tool_calls = result.tool_calls

            # 3. Model produced text without tool calls
            if not tool_calls:
                model_text = (result.content or "").strip()
                # On step 1, detect conversational evasion or empty promise
                is_evasion = is_conversational_evasion(model_text)

                if step == 1 and is_evasion:
                    print(f"  [spidy:react] Conversational evasion detected on step 1 (model_text='{model_text[:80]}'). Enforcing contract directive.", flush=True)
                    turn_messages.append({"role": "assistant", "content": model_text or "I will perform that action."})
                    turn_messages.append({
                        "role": "user",
                        "content": (
                            "[System Execution Directive]: The user requested an operational computer action, "
                            "but you responded with conversational text or promises instead of calling a tool. "
                            "You are an autonomous computer agent, not a chatbot. Natural language promises are strictly prohibited. "
                            "Select and invoke the appropriate capability from Registered Capabilities now to execute the user's request."
                        )
                    })
                    continue
                else:
                    # Conclusive answer
                    final_visual_text = model_text
                    break

            # 4. Model selected tool actions: Execute, Observe, Reason
            step_has_failure = False
            for tc in tool_calls:
                # Check cancellation again before each action
                if cancel_event.is_set():
                    break

                action_count += 1
                tool_display = tc.name.replace("_", " ").title()
                last_executed_tool = tc.name
                tc_args = tc.arguments or {}

                # 1. State: REQUESTED & LoopGuard Pre-Action Evaluation
                action_rec = ActionRecord(
                    action_id=f"act_{int(time.time()*1000)}_{action_count}",
                    tool_name=tc.name,
                    arguments=tc_args,
                    state=ExecutionState.REQUESTED,
                )
                cur_hwnd, cur_title, cur_pid = ActionVerifier.get_foreground_window_info()
                lg_pre = self.loop_guard.evaluate_pre_action(
                    tc.name, tc_args,
                    current_hwnd=cur_hwnd, current_title=cur_title, current_pid=cur_pid,
                )

                if not lg_pre.allow_execution:
                    print(f"  [spidy:loop_guard] Fatal repetition threshold hit on '{tc.name}'. Aborting loop.", flush=True)
                    StateTransitionGuard.transition(
                        action_rec, ExecutionState.FAILED,
                        error_message=lg_pre.system_prompt_injection or "Action repeated excessively."
                    )
                    final_visual_text = lg_pre.system_prompt_injection or f"Action '{tc.name}' was repeated excessively and halted."
                    had_llm_error = True
                    step_has_failure = True
                    break

                if lg_pre.system_prompt_injection:
                    turn_messages.append({"role": "user", "content": lg_pre.system_prompt_injection})

                # Legacy signature check for immediate consecutive failures
                current_signature = (tc.name, json.dumps(tc_args, sort_keys=True))
                if current_signature == last_failed_signature:
                    failure_count += 1
                    if failure_count >= 2:
                        print(f"  [spidy:controller] Detected repeated failure on action '{tc.name}'. Intervening.", flush=True)
                        obs_text = (
                            f"[System Observation for {tc.name}]: REPEATED_FAILURE_TERMINATION. "
                            f"The capability '{tc.name}' with arguments {json.dumps(tc_args)} has failed repeatedly. "
                            f"Do not attempt this exact action again. Explain what prevented completion or choose an alternative strategy."
                        )
                        turn_messages.append({"role": "assistant", "content": f"Action: {tc.name}({json.dumps(tc_args)})"})
                        turn_messages.append({"role": "user", "content": obs_text})
                        step_has_failure = True
                        break
                else:
                    last_failed_signature = None
                    failure_count = 0

                # 2. State: ATTEMPTED
                StateTransitionGuard.transition(action_rec, ExecutionState.ATTEMPTED)

                await emit_ws(create_agent_state_event(AgentState.WORKING, f"Executing: {tool_display}...", json.dumps(tc_args)))
                await emit_activity(f"Executing: {tool_display}", json.dumps(tc_args), category="tool", level="info")

                if canonical_task:
                    try:
                        if canonical_task.status != TaskStatus.RUNNING:
                            canonical_task.transition_to(TaskStatus.RUNNING, f"Executing: {tc.name}")
                        canonical_task.active_tool = tc.name
                    except Exception:
                        pass

                # 3. State: EXECUTED (Invoke low-level tool)
                try:
                    if execute_tool_fn:
                        tool_res = await execute_tool_fn(tc, ctx=context, ws=ws, session_id=session_id)
                    else:
                        tool_res = await self.registry.execute(tc.name, tc_args, context=context)
                    print(f"  [spidy:tool_result] {tool_res}", flush=True)
                except Exception as act_err:
                    tool_res = {"success": False, "verified": False, "error": str(act_err)}
                    print(f"  [spidy:tool_error] {act_err}", flush=True)

                StateTransitionGuard.transition(action_rec, ExecutionState.EXECUTED)

                last_tool_success = bool(tool_res.get("success", False)) if isinstance(tool_res, dict) else False
                if isinstance(tool_res, dict) and ("verified" in tool_res or "executed" in tool_res):
                    last_tool_verified = bool(tool_res.get("verified", False))
                else:
                    last_tool_verified = last_tool_success
                last_tool_error = tool_res.get("error") if isinstance(tool_res, dict) else None
                last_tool_message = tool_res.get("message") if isinstance(tool_res, dict) else None

                # 4. State: VERIFIED or FAILED (Empirical evidence capture)
                if last_tool_success and last_tool_verified:
                    raw_ev = tool_res.get("evidence")
                    if isinstance(raw_ev, ActionEvidence):
                        evidence = raw_ev
                    elif isinstance(raw_ev, dict):
                        evidence = ActionEvidence(
                            evidence_type=raw_ev.get("evidence_type", "tool_evidence"),
                            hwnd=raw_ev.get("hwnd"),
                            process_name=raw_ev.get("process_name"),
                            pid=raw_ev.get("pid"),
                            window_title=raw_ev.get("window_title"),
                            details=raw_ev.get("details", {}),
                            verified=True,
                        )
                    else:
                        evidence = ActionEvidence(
                            evidence_type="verified_tool_execution",
                            hwnd=tool_res.get("hwnd") or (cur_hwnd if cur_hwnd else None),
                            process_name=tool_res.get("app"),
                            pid=tool_res.get("pid"),
                            window_title=tool_res.get("window_title") or tool_res.get("app") or cur_title,
                            details={"message": last_tool_message},
                            verified=True,
                        )
                    StateTransitionGuard.transition(action_rec, ExecutionState.VERIFIED, evidence=evidence)
                else:
                    StateTransitionGuard.transition(
                        action_rec, ExecutionState.FAILED,
                        error_message=last_tool_error or last_tool_message or "Execution unverified"
                    )

                # LoopGuard Post-Action Evaluation (Stagnation & Oscillation)
                post_hwnd, post_title, post_pid = ActionVerifier.get_foreground_window_info()
                is_st_changing = tc.name in LoopGuard.DEFAULT_STATE_CHANGING_ACTIONS
                lg_post = self.loop_guard.evaluate_post_action(
                    post_hwnd, post_title, post_pid, is_state_changing=is_st_changing
                )

                # Deduct user permission waiting duration from execution budget
                if tool_res and isinstance(tool_res, dict) and tool_res.get("permission_wait_dur"):
                    paused_wait_time += float(tool_res["permission_wait_dur"])

                # Track failure or unverified execution signature
                if not (last_tool_success and last_tool_verified):
                    step_has_failure = True
                    last_failed_signature = current_signature
                    failure_count = 1

                # Runtime observation formatting
                obs_text = self.registry.format_observation(tc.name, tool_res)

                # Append LoopGuard post-action stagnation or oscillation warnings if detected
                if lg_post.is_stagnant and lg_post.system_prompt_injection:
                    obs_text += f"\n{lg_post.system_prompt_injection}"
                    print(f"  [spidy:loop_guard] Stagnation detected on '{tc.name}'. Injected notice.", flush=True)
                elif lg_post.is_cycling and lg_post.system_prompt_injection:
                    obs_text += f"\n{lg_post.system_prompt_injection}"
                    print(f"  [spidy:loop_guard] Cyclic oscillation detected. Injected notice.", flush=True)

                # Special handling for permission denial
                if tool_res.get("permission_denied"):
                    obs_text = (
                        f"[System Observation for {tc.name}]: PERMISSION_DENIED. "
                        f"The user explicitly DENIED permission to execute '{tc.name}' with arguments {json.dumps(tc_args)}. "
                        f"Respect the user's decision. Do NOT execute this action. Acknowledge the denial and either offer an alternative or conclude."
                    )
                    await emit_ws(create_agent_state_event(AgentState.WARNING, f"Permission Denied for {tool_display}"))
                    await emit_activity(f"Permission Denied: {tool_display}", "User clicked Deny.", category="permission", level="warning")
                elif last_tool_success and last_tool_verified:
                    await emit_ws(create_agent_state_event(AgentState.OBSERVING, f"Observed verified success from {tool_display}"))
                    await emit_activity(f"Verified: {tool_display}", tool_res.get("message") or "Action succeeded", category="observation", level="success")
                elif last_tool_success and not last_tool_verified:
                    unver_msg = tool_res.get("message") or "Process started, but interactive window not observed."
                    await emit_ws(create_agent_state_event(AgentState.WARNING, f"{tool_display} unverified: {unver_msg}"))
                    await emit_activity(f"Unverified: {tool_display}", unver_msg, category="tool", level="warning")
                else:
                    err_msg = tool_res.get("error") or tool_res.get("message") or "Operation failed"
                    await emit_ws(create_agent_state_event(AgentState.WARNING, f"{tool_display} Failed: {err_msg}"))
                    await emit_activity(f"Failed: {tool_display}", err_msg, category="tool", level="error")

                if canonical_task:
                    try:
                        step_rec = canonical_task.add_step(
                            name=tc.name,
                            description=f"Execute {tool_display}",
                            tool_name=tc.name,
                            arguments=tc_args,
                        )
                        if last_tool_success and last_tool_verified:
                            canonical_task.complete_step(
                                step_rec.step_id,
                                observation=obs_text[:200],
                                evidence=str(tool_res.get("evidence", "")),
                                verified=True,
                            )
                        else:
                            canonical_task.fail_step(
                                step_rec.step_id,
                                error=str(tool_res.get("error") or tool_res.get("message") or "Action unverified"),
                            )
                    except Exception:
                        pass

                # Condition next reasoning step strictly on verified observation
                tc_args_str = json.dumps(tc_args) if tc_args else ""
                turn_messages.append({"role": "assistant", "content": f"Action: {tc.name}({tc_args_str})"})
                turn_messages.append({"role": "user", "content": obs_text})

                # Terminal actions that conclusively fulfill user intent once verified (single-intent turns)
                terminal_actions = {
                    "open_chrome", "open_edge", "open_application", "play_youtube",
                    "media_control", "close_application", "set_volume", "adjust_volume",
                    "mute_audio", "unmute_audio", "set_brightness", "adjust_brightness",
                    "get_brightness", "set_timer", "cancel_timer", "list_timers",
                    "set_alarm", "cancel_alarm", "list_alarms", "lock_screen",
                    "mouse_move", "mouse_click", "get_f1_results", "get_news", "get_weather",
                }
                is_compound_turn = bool(re.search(r"\b(?:and|then|after|also|search|find|browse)\b", user_request.lower()))
                had_evasion_directive = any("[System Execution Directive]" in m.get("content", "") for m in turn_messages)
                if last_tool_success and last_tool_verified and tc.name in terminal_actions and not had_evasion_directive and not is_compound_turn:
                    term_msg = tool_res.get("message")
                    if term_msg:
                        # 5. State: COMPLETED (Only allowed from VERIFIED state)
                        StateTransitionGuard.transition(action_rec, ExecutionState.COMPLETED)
                        final_visual_text = term_msg
                        print(f"  [spidy:controller] Terminal action '{tc.name}' verified and COMPLETED ({term_msg}). Concluding loop immediately.", flush=True)
                        break

            if final_visual_text:
                break

            # If critical repeated failure occurred and steps >= 2, break to finalize response
            if step_has_failure and step >= 3:
                break

        # 5. Formulate final response if loop finished on an action
        if not final_visual_text:
            await emit_ws(create_agent_state_event(AgentState.THINKING, "Finalizing response from observations..."))
            synth_prompt = (
                f"You are SPIDY, an intelligent friend and desktop companion. Formulate a clear, natural spoken response "
                f"summarizing the action taken and observations above (e.g. 'Done.', 'Found it.', 'That didn't work.'). "
                f"Keep simple confirmations brief, and give fuller detail only when the observations warrant it. "
                f"Avoid corporate filler, filler words ('Hmm', 'Well', 'Absolutely'), or robotic announcements. "
                f"NEVER claim 'Done' unless verified by runtime evidence from the observations above."
            )
            synth_messages = list(turn_messages) + [{"role": "user", "content": synth_prompt}]
            try:
                t_synth_llm = time.perf_counter()
                synth_res = await self.provider.generate(
                    messages=synth_messages[-18:],
                    system_prompt=system_prompt,
                    max_tokens=250,
                )
                total_llm_ms += round((time.perf_counter() - t_synth_llm) * 1000, 1)
                if synth_res.success and synth_res.content:
                    final_visual_text = synth_res.content.strip()
            except Exception:
                pass

            if not final_visual_text:
                if last_tool_success:
                    final_visual_text = "Done."
                else:
                    final_visual_text = "That didn't work."

        final_spoken_text = normalize_speech_text(final_visual_text)

        # Cautiously align avatar emotional expression with response outcome & user tone
        emo, emo_hold = self._infer_cautious_emotion(
            user_request,
            final_visual_text,
            task_ok=(not had_llm_error) and (action_count == 0 or (last_tool_success and last_tool_verified)),
        )
        if emo != "neutral":
            await emit_ws({"type": "emotion", "emotion": emo, "hold_seconds": emo_hold})

        # 6. Synthesize TTS speech
        audio = b""
        tts_info: Dict[str, Any] = {"status": "skipped"}
        if synthesize_speech_fn:
            try:
                audio, tts_info = await synthesize_speech_fn(final_spoken_text)
            except Exception as tts_err:
                tts_info = {"status": "error", "error_message": str(tts_err)}

        has_audio = bool(audio and len(audio) > 0)
        if had_llm_error:
            final_state = AgentState.ERROR
        else:
            final_state = AgentState.LISTENING if has_audio else (
                AgentState.SUCCESS if (action_count > 0 and last_tool_success and last_tool_verified) else AgentState.IDLE
            )
        await emit_ws(create_agent_state_event(final_state, final_visual_text[:100]))

        # Final Activity
        await emit_activity(
            "Task Failed" if had_llm_error else ("Task Completed" if (action_count > 0 and last_tool_success and last_tool_verified) else "Task Concluded"),
            final_visual_text[:120],
            category="system",
            level="error" if had_llm_error else ("success" if (action_count > 0 and last_tool_success and last_tool_verified) else "info"),
        )

        if action_count > 0:
            overall_task_success = bool((not had_llm_error) and last_tool_success and last_tool_verified)
            overall_task_verified = bool((not had_llm_error) and last_tool_verified)
            action_verified_val = bool(last_tool_verified)
            action_success_val = bool(last_tool_success)
        else:
            # Pure conversational / informational turn (no computer action requested or executed)
            is_valid_chat = (not had_llm_error) and bool(final_visual_text) and not final_visual_text.startswith("Task exceeded")
            overall_task_success = is_valid_chat
            overall_task_verified = is_valid_chat
            action_verified_val = False
            action_success_val = False

        if canonical_task and canonical_task.status.is_active():
            try:
                if overall_task_success and overall_task_verified:
                    canonical_task.transition_to(TaskStatus.VERIFYING, "Verifying task outcome")
                    canonical_task.final_verification = True
                    canonical_task.transition_to(TaskStatus.SUCCEEDED, "Task completed successfully")
                else:
                    canonical_task.final_verification = False
                    canonical_task.transition_to(TaskStatus.FAILED, final_visual_text or "Task action failed or unverified")
            except Exception:
                pass

        return {
            "success": overall_task_success and overall_task_verified,
            "verified": overall_task_verified,
            "action_verified": action_verified_val,
            "action_success": action_success_val,
            "text": final_visual_text,
            "spoken_text": final_spoken_text,
            "audio": audio,
            "has_audio": has_audio,
            "tts_status": tts_info.get("status"),
            "tts_info": tts_info,
            "action_executed": last_executed_tool,
            "action_count": action_count,
            "steps_taken": step,
            "provider": actual_provider,
            "llm_ttft_ms": llm_ttft_ms,
            "llm_total_ms": total_llm_ms,
            "error": last_tool_error if not (overall_task_success and overall_task_verified) else None,
            "message": last_tool_message,
            "sources": [
                {
                    "title": s.get("title", ""),
                    "source": s.get("source", ""),
                    "published": s.get("published_time") or s.get("published", ""),
                    "url": s.get("url", ""),
                }
                for s in live_sources[:5]
            ] if live_sources else [],
        }


# Backward-compatible alias
AgentController = AutonomousAgentController

# Singleton default instance
agent_controller = AutonomousAgentController()

