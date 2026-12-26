"""
SPIDY Voice — Canonical Tool Contract & Registry
Defines the authoritative internal representation of SPIDY's capabilities.

Every tool specifies:
- What the capability does (description)
- When it should be used (when_to_use)
- Arguments accepted and required (parameters, required_parameters)
- What constitutes successful execution (success_criteria)
- What information is returned (returns)
- What failure information can be returned (failure_semantics)
- Whether the result can be independently verified by the runtime (is_verifiable)
- The execution handler callable linking schema directly to implementation
"""

import asyncio
import json
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional

import browser_tools
import computer_tools
import screen_capture
from browser_agent import browser_agent
from ui_automation import windows_ui_automation
from media_controller import media_controller
from windows_computer_control import windows_computer_control


@dataclass
class SpidyTool:
    """Canonical representation of an autonomous SPIDY capability."""

    name: str
    description: str
    when_to_use: str
    parameters: Dict[str, Any]
    required_parameters: List[str]
    success_criteria: str
    returns: str
    failure_semantics: str
    is_verifiable: bool
    handler: Callable[[Dict[str, Any], Optional[Any]], Awaitable[Dict[str, Any]]]
    aliases: List[str] = field(default_factory=list)

    def to_openai_tool(self) -> Dict[str, Any]:
        """Translate canonical tool to OpenAI-compatible schema."""
        enriched_desc = f"{self.description} WHEN TO USE: {self.when_to_use}"
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": enriched_desc,
                "parameters": {
                    "type": "object",
                    "properties": self.parameters,
                    "required": self.required_parameters,
                },
            },
        }

    def to_gemini_declaration(self) -> Dict[str, Any]:
        """Translate canonical tool to Gemini function declaration schema."""
        from llm_provider import normalize_gemini_schema
        enriched_desc = f"{self.description} WHEN TO USE: {self.when_to_use}"
        raw_schema = {
            "type": "object",
            "properties": self.parameters,
            "required": self.required_parameters,
        }
        return {
            "name": self.name,
            "description": enriched_desc,
            "parameters": normalize_gemini_schema(raw_schema),
        }

    def to_documentation(self) -> str:
        """Produce structured documentation of the capability for system prompts."""
        params_str = ", ".join(
            f"{k}{'*' if k in self.required_parameters else ''}"
            for k in self.parameters.keys()
        ) or "none"
        return (
            f"- `{self.name}({params_str})`: {self.description}\n"
            f"  * Triggers: {self.when_to_use}\n"
            f"  * Verification: {'Independently verified by desktop runtime' if self.is_verifiable else 'Standard execution confirmation'}"
        )


class ToolRegistry:
    """Central registry and execution dispatcher for all SPIDY capabilities."""

    def __init__(self):
        self._tools: Dict[str, SpidyTool] = {}
        self._aliases: Dict[str, str] = {}

    def register(self, tool: SpidyTool) -> None:
        """Register a canonical tool and its lookup aliases."""
        self._tools[tool.name] = tool
        self._aliases[tool.name.lower()] = tool.name
        for a in tool.aliases:
            self._aliases[a.lower()] = tool.name

    def get(self, name: str) -> Optional[SpidyTool]:
        """Look up tool by canonical name or alias."""
        canonical_name = self._aliases.get(name.lower(), name)
        return self._tools.get(canonical_name)

    def list_tools(self) -> List[SpidyTool]:
        """Return all registered tools."""
        return list(self._tools.values())

    def __len__(self) -> int:
        """Return count of registered tools."""
        return len(self._tools)

    def to_openai_tools(self) -> List[Dict[str, Any]]:
        """Export all tools as OpenAI-compatible function definitions."""
        return [t.to_openai_tool() for t in self._tools.values()]

    def get_budgeted_openai_tools(self, query: str = "", max_tools: int = 24) -> List[Dict[str, Any]]:
        """Return a budgeted subset of tools tailored to the user's intent to prevent token exhaustion (HTTP 413)."""
        q = (query or "").lower()
        matched: Dict[str, SpidyTool] = {}
        selected: Dict[str, SpidyTool] = {}
        core: Dict[str, SpidyTool] = {}

        # Core operational capabilities always available for autonomous action
        core_names = [
            "open_application", "close_application", "open_chrome", "open_edge", "search_web",
            "read_page", "open_url", "execute_terminal_command", "list_directory",
            "read_file", "write_file", "capture_screen", "get_screen_info",
        ]
        for name in core_names:
            t = self.get(name)
            if t:
                core[t.name] = t

        # Screen Vision & Desktop Inspection routing (highest priority so window tools never crowd out capture_screen)
        if any(w in q for w in ("screen", "display", "screenshot", "ocr", "looking at", "visible", "this window", "current app", "currently using", "what is on", "what's on")):
            for name in ("capture_screen", "get_desktop_context", "hybrid_inspect_target", "get_active_window"):
                t = self.get(name)
                if t:
                    matched[t.name] = t

        # Alarms, Reminders & Scheduling routing
        if any(w in q for w in ("alarm", "timer", "remind", "reminder", "wake", "schedule", "clock")):
            for name in ("create_reminder", "list_reminders", "cancel_reminder", "set_alarm", "cancel_alarm", "list_alarms"):
                t = self.get(name)
                if t:
                    matched[t.name] = t

        # Media & YouTube routing
        if any(w in q for w in ("play", "song", "youtube", "music", "video", "track", "pause", "resume", "media")):
            for name in ("play_youtube", "media_control"):
                t = self.get(name)
                if t:
                    selected[t.name] = t

        if "edge" in q:
            t = self.get("open_edge")
            if t:
                selected[t.name] = t

        # Domain keyword routing
        if any(w in q for w in ("file", "folder", "directory", "save", "delete", "copy", "rename", "search", "find")):
            for name in ("create_directory", "create_file", "rename_file", "copy_file", "search_files", "delete_file"):
                t = self.get(name)
                if t:
                    selected[t.name] = t

        if any(w in q for w in ("window", "focus", "switch", "minimize", "maximize", "restore", "snap", "center", "screen", "display")):
            for name in ("focus_application", "list_windows", "get_active_window", "minimize_window", "maximize_window", "restore_window", "snap_window", "close_window", "manage_window_action"):
                t = self.get(name)
                if t:
                    selected[t.name] = t

        if any(w in q for w in ("mouse", "click", "double", "right", "drag", "scroll", "move", "type", "press", "key", "hotkey", "shortcut")):
            for name in ("type_text", "press_key", "hotkey", "mouse_click", "mouse_double_click", "mouse_right_click", "mouse_move", "mouse_drag", "mouse_scroll"):
                t = self.get(name)
                if t:
                    selected[t.name] = t

        if any(w in q for w in ("where", "location", "city", "state", "country", "coordinates", "located")):
            t = self.get("get_user_location")
            if t:
                selected[t.name] = t

        if any(w in q for w in ("volume", "sound", "mute", "audio", "speaker", "loud")):
            for name in ("get_volume", "set_volume", "mute_audio", "unmute_audio"):
                t = self.get(name)
                if t:
                    selected[t.name] = t

        if any(w in q for w in ("clip", "clipboard", "copy", "paste")):
            for name in ("read_clipboard", "write_clipboard"):
                t = self.get(name)
                if t:
                    selected[t.name] = t

        if any(w in q for w in ("process", "task", "pid", "kill", "cpu", "memory", "ram")):
            for name in ("list_processes", "inspect_process", "get_cpu_usage", "get_memory_usage"):
                t = self.get(name)
                if t:
                    selected[t.name] = t

        if any(w in q for w in ("task", "status", "cancel", "progress", "doing", "background", "queue", "stop")):
            for name in ("task_status_summary", "task_cancel", "task_list"):
                t = self.get(name)
                if t:
                    selected[t.name] = t

        if any(w in q for w in ("install", "software", "program", "app", "find", "discover", "where")):
            for name in ("list_installed_apps", "list_running_apps", "discover_application"):
                t = self.get(name)
                if t:
                    selected[t.name] = t

        if any(w in q for w in ("web", "browser", "page", "website", "url", "navigate", "site", "form", "search")):
            for name in ("browser_navigate", "browser_inspect_elements", "browser_click_element", "browser_type_text", "browser_scroll", "browser_verify_state"):
                t = self.get(name)
                if t:
                    selected[t.name] = t

        if any(w in q for w in ("button", "control", "ui", "automation", "dialog", "click", "input", "element")):
            for name in ("ui_inspect_window", "ui_click_element", "ui_type_into_element"):
                t = self.get(name)
                if t:
                    selected[t.name] = t

        if any(w in q for w in ("weather", "temperature", "forecast", "climate", "rain", "sunny")):
            t = self.get("get_weather")
            if t:
                selected[t.name] = t

        if any(w in q for w in ("awake", "insomnia", "sleep", "freeze", "prevent_sleep")):
            for name in ("start_awake_session", "end_awake_session", "extend_awake_session", "get_awake_session_status", "freeze_background_apps", "resume_background_apps", "get_awake_session_recovery_warnings"):
                t = self.get(name)
                if t:
                    selected[t.name] = t

        # Agent Reach & Jarvis intelligence routing
        if any(w in q for w in ("research", "intel", "scout", "market", "transcript", "youtube", "github", "reddit", "twitter", "article", "read url", "read link", "jarvis")):
            for name in ("web_intelligence_search", "read_web_target", "get_video_transcript", "github_inspect_repo"):
                t = self.get(name)
                if t:
                    selected[t.name] = t

        # Assemble: domain-relevant tools take first priority, filled with core capabilities up to max_tools
        final_tools: Dict[str, SpidyTool] = {**matched}
        for name, t in selected.items():
            if len(final_tools) >= max_tools:
                break
            if name not in final_tools:
                final_tools[name] = t

        for name, t in core.items():
            if len(final_tools) >= max_tools:
                break
            if name not in final_tools:
                final_tools[name] = t

        tool_objs = list(final_tools.values())[:max_tools]
        return [t.to_openai_tool() for t in tool_objs]

    def to_gemini_declarations(self) -> List[Dict[str, Any]]:
        """Export all tools as Gemini function declarations."""
        return [t.to_gemini_declaration() for t in self._tools.values()]

    def get_capabilities_prompt(self, compact: bool = True) -> str:
        """Generate documentation of capabilities. If compact=True, produces a concise domain overview to save tokens."""
        if not compact:
            lines = [t.to_documentation() for t in self._tools.values()]
            return "\n".join(lines)
        return (
            "- Applications: open_application, close_application, focus_application, list_installed_apps, list_running_apps\n"
            "- Filesystem: create_file, read_file, write_file, delete_file, list_directory, search_files, copy_file, rename_file\n"
            "- Screen & Windows: capture_screen, get_screen_info, list_windows, get_active_window, minimize_window, maximize_window\n"
            "- Input Simulation: type_text, press_key, hotkey, mouse_click, mouse_move, mouse_scroll\n"
            "- System & Hardware: get_volume, set_volume, mute_audio, lock_screen, inspect_system, get_date, get_time\n"
            "- Web & Terminal: open_chrome, search_web, read_page, open_url, execute_terminal_command"
        )

    async def execute(
        self,
        name: str,
        arguments: Dict[str, Any],
        context: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Execute a tool through its registered handler and update context."""
        tool = self.get(name)
        if not tool:
            err_res = {
                "success": False,
                "verified": False,
                "error": f"Unknown capability '{name}'. Registered capabilities: {', '.join(self._tools.keys())}",
            }
            if context and hasattr(context, "update_from_tool"):
                context.update_from_tool(name, arguments, err_res)
            return err_res

        # Sanitize arguments: guard against malformed LLM tool arguments (e.g. {'': {}})
        if not isinstance(arguments, dict):
            clean_args = {}
        else:
            clean_args = {k: v for k, v in arguments.items() if isinstance(k, str) and k.strip()}

        # If tool requires no parameters, safely discard spurious empty arguments
        if not tool.required_parameters and not tool.parameters:
            clean_args = {}

        try:
            result = await tool.handler(clean_args, context)
            if context and hasattr(context, "update_from_tool"):
                context.update_from_tool(tool.name, clean_args, result)
            return result
        except Exception as exc:
            err_res = {
                "success": False,
                "verified": False,
                "error": f"Execution of capability '{tool.name}' encountered exception: {exc}",
            }
            if context and hasattr(context, "update_from_tool"):
                context.update_from_tool(tool.name, clean_args, err_res)
            return err_res

    def format_observation(self, name: str, result: Dict[str, Any]) -> str:
        """Generate a structured runtime observation string from execution result."""
        tool = self.get(name)
        canonical_name = tool.name if tool else name
        is_success = result.get("success", False)
        is_verified = result.get("verified", is_success)

        if canonical_name == "execute_terminal_command":
            shell_used = result.get("shell", "cmd")
            code = result.get("exit_code", -1)
            stdout = result.get("stdout", "")
            stderr = result.get("stderr", "")
            dur = result.get("duration_ms", 0)
            status_tag = "SUCCESS (Verified)" if is_success else "FAILED"
            out_snippet = f"\nSTDOUT:\n{stdout[:1500]}" if stdout else ""
            err_snippet = f"\nSTDERR:\n{stderr[:1500]}" if stderr else ""
            return f"[System Observation for execute_terminal_command]: {status_tag} [shell={shell_used}, exit_code={code}, duration={dur}ms].{out_snippet}{err_snippet}"

        if is_success and is_verified:
            msg = result.get("message") or f"{canonical_name} succeeded."
            retrieved_data = ""
            if "data" in result and isinstance(result["data"], dict) and "content" in result["data"]:
                snippet = result["data"]["content"][:1500]
                retrieved_data = f"\nRetrieved Data:\n{snippet}"
            elif "content" in result and isinstance(result["content"], str):
                snippet = result["content"][:1500]
                retrieved_data = f"\nRetrieved Data:\n{snippet}"
            return f"[System Observation for {canonical_name}]: SUCCESS (Verified). {msg}{retrieved_data}"
        elif result.get("executed") is True and not is_verified:
            msg = result.get("message") or result.get("error") or "Command was issued, but the outcome could not be verified."
            return f"[System Observation for {canonical_name}]: UNVERIFIED (Executed without independent confirmation). {msg}"
        else:
            err = result.get("error") or result.get("message") or "Operation failed or could not be verified on desktop."
            return f"[System Observation for {canonical_name}]: FAILED. {err}"


# ==============================================================================
# Canonical Tool Handlers
# ==============================================================================

async def _handle_open_chrome(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    url = args.get("url")
    return await browser_tools.open_chrome(url)


async def _handle_open_edge(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    url = args.get("url")
    return await browser_tools.open_edge(url)


async def _handle_open_application(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    app_name = args.get("app_name") or args.get("name") or "chrome"
    url = args.get("url")
    return await browser_tools.open_application(app_name, url)


async def _handle_search_web(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    query = (args.get("query") or args.get("payload") or "").strip()
    if not query:
        return {"success": False, "verified": False, "error": "Search query cannot be empty."}

    # Check if this is an F1/Formula 1 query needing authoritative session parsing
    import re as _re
    from sports_f1_intelligence import sports_f1_service
    from temporal_reasoning import temporal_engine

    if sports_f1_service.parse_requested_session(query).value != "Session" or _re.search(r"\b(formula\s*1|f1)\b", query, _re.IGNORECASE):
        report = await sports_f1_service.get_latest_f1_session_results(query=query)
        is_ok = bool(report.summary and report.status.value != "UNKNOWN")
        return {
            "success": is_ok,
            "verified": report.is_live_data,
            "message": report.summary,
            "data": report.to_dict(),
        }

    # Temporally anchor the query to current year if time-sensitive
    anchored_query, _ = temporal_engine.enrich_query_with_temporal_anchor(query)
    # Fast, structured HTTP search first (avoids 20s Playwright startup latency and returns real URLs/snippets)
    res = await browser_tools._search_http_fallback(anchored_query)
    if "error" not in res and str(res.get("content") or "").strip():
        title = res.get("title", "")
        content = res.get("content", "")[:1800]
        return {
            "success": True,
            "verified": True,
            "message": f"Search results for '{query}' (Source: {title}):\n{content}",
            "data": res,
        }
    res = await browser_tools.search_and_read(anchored_query)
    if "error" not in res and str(res.get("content") or "").strip():
        title = res.get("title", "")
        content = res.get("content", "")[:1500]
        return {
            "success": True,
            "verified": True,
            "message": f"Search results for '{query}' (Source: {title}):\n{content}",
            "data": res,
        }

    # High-reliability Agent Reach search fallback (Jarvis multi-channel intelligence)
    try:
        from agent_reach_service import agent_reach_service
        reach_res = await agent_reach_service.search_web(anchored_query, limit=3)
        if reach_res.get("ok") and reach_res.get("items"):
            first_item = reach_res["items"][0]
            title = first_item.get("title", "Web Result")
            url = first_item.get("url", "")
            snippet = (first_item.get("text") or "")[:1500]
            return {
                "success": True,
                "verified": True,
                "message": f"Search results for '{query}' via Agent Reach (Source: {title} - {url}):\n{snippet}",
                "data": reach_res,
            }
    except Exception:
        pass

    return {"success": False, "verified": False, "error": res.get("error", "Web search failed.")}


async def _handle_get_f1_results(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    from sports_f1_intelligence import sports_f1_service
    query = (args.get("query") or args.get("session") or "latest Formula 1 FP2 results").strip()
    report = await sports_f1_service.get_latest_f1_session_results(query=query)
    is_ok = bool(report.summary and report.status.value != "UNKNOWN")
    return {
        "success": is_ok,
        "verified": report.is_live_data,
        "message": report.summary,
        "data": report.to_dict(),
        "status": report.status.value,
        "session_type": report.session_type.value,
        "source": report.source_attribution,
        "url": report.source_url,
    }


async def _handle_read_page(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    url = (args.get("url") or args.get("payload") or "").strip()
    if not url:
        return {"success": False, "verified": False, "error": "URL parameter cannot be empty."}
    return await browser_tools.read_page(url)


async def _handle_open_url(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    url = (args.get("url") or args.get("payload") or "https://www.google.com").strip()
    res = await browser_tools.open_url(url)
    if isinstance(res, dict):
        return res
    return {
        "success": False,
        "executed": False,
        "verified": False,
        "verification_status": "failed",
        "error": f"Unexpected open_url return value for '{url}'.",
    }


async def _handle_capture_screen(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    import time as _time
    cancel_ev = getattr(context, "cancel_event", None) if context is not None else None
    if cancel_ev is not None and cancel_ev.is_set():
        return {
            "success": False,
            "verified": False,
            "cancelled": True,
            "error": "Screen capture cancelled.",
        }

    # Explicit permission check if caller passes permission_denied / permission_granted=False with explicit gate
    if context is not None and getattr(context, "screen_capture_denied", False):
        return {
            "success": False,
            "verified": False,
            "permission_required": True,
            "error": "Screen capture permission was denied.",
        }

    prov = getattr(context, "provider", None) if context else None
    if prov is None:
        try:
            import server
            prov = server.provider
        except Exception:
            prov = None

    question = str(args.get("question") or "").strip() or None
    max_age_sec = float(args.get("max_age_sec", 5.0))

    try:
        from screen_vision import screen_vision_service
        vision_res = await screen_vision_service.analyze_screen_human_async(question=question, llm_provider=prov)
    except Exception as exc:
        return {
            "success": False,
            "verified": False,
            "error": f"Screen capture failed: {exc}",
        }

    if vision_res is None:
        return {
            "success": False,
            "verified": False,
            "error": "Screen capture returned no evidence.",
        }

    captured_at = float(getattr(vision_res, "timestamp", 0.0) or 0.0)
    age_sec = _time.time() - captured_at if captured_at > 0 else 9999.0
    if age_sec > max_age_sec or age_sec < 0:
        return {
            "success": False,
            "verified": False,
            "stale": True,
            "captured_at": captured_at,
            "error": f"Captured screen evidence is stale (age={round(age_sec, 2)}s > {max_age_sec}s).",
        }

    summary = str(getattr(vision_res, "summary", "") or "").strip()
    ocr_text = str(getattr(vision_res, "extracted_text", "") or "").strip()
    app_name = str(getattr(vision_res, "application", "") or "").strip()
    win_title = str(getattr(vision_res, "window_title", "") or "").strip()
    open_wins = list(getattr(vision_res, "open_windows", []) or [])

    has_evidence = bool(summary or ocr_text or win_title or app_name)
    if not has_evidence:
        return {
            "success": False,
            "verified": False,
            "error": "Screen capture produced no verifiable visual, OCR, or window evidence.",
        }

    parts = []
    if app_name or win_title:
        parts.append(f"Active application: {app_name or 'Unknown'} (Window: '{win_title or 'Unknown'}').")
    if summary:
        parts.append(summary)
    if ocr_text:
        parts.append(f"Visible OCR text: {ocr_text[:1200]}")

    return {
        "success": True,
        "verified": True,
        "action": "capture_screen",
        "capture_id": getattr(vision_res, "capture_id", ""),
        "capture_scope": getattr(vision_res, "capture_scope", "foreground_window"),
        "window_hwnd": getattr(vision_res, "window_hwnd", None),
        "window_rect": list(vision_res.window_rect) if getattr(vision_res, "window_rect", None) else None,
        "application": app_name,
        "window_title": win_title,
        "summary": summary,
        "visual_description": str(getattr(vision_res, "visual_description", "") or "").strip(),
        "used_multimodal": bool(getattr(vision_res, "used_multimodal", False)),
        "extracted_text": ocr_text,
        "ocr_text": ocr_text,
        "open_windows": open_wins[:8],
        "captured_at": captured_at,
        "message": " ".join(parts).strip(),
    }


async def _handle_get_news(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    from live_information_manager import live_information_manager
    query = args.get("query") or args.get("topic") or "world news"
    res = await live_information_manager.fetch_news(query=query)
    is_ok = bool(res.stories or res.is_live)
    return {
        "success": is_ok,
        "verified": is_ok,
        "message": res.summary,
        "topic": res.topic,
        "stories": [s.to_dict() for s in res.stories],
        "freshness": res.freshness.value,
        "provider": res.provider_used,
        "error": res.error_message,
    }


async def _handle_get_weather(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    from current_info import current_info_service
    loc = args.get("location") or args.get("city") or ""
    res = await current_info_service.fetch_live_weather(loc)
    return {
        "success": res.is_live,
        "verified": res.is_live,
        "message": res.summary,
        "error": res.error_code,
        "weather": res.to_dict(),
    }


async def _handle_list_applications(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.list_applications()


async def _handle_close_application(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    app_name = args.get("app_name") or args.get("name") or ""
    force = bool(args.get("force", False))
    return await computer_tools.close_application(app_name, force=force)


async def _handle_list_directory(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    path = args.get("path")
    return await computer_tools.list_directory(path)


async def _handle_read_file(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    path = args.get("path") or ""
    max_lines = int(args.get("max_lines", 250))
    return await computer_tools.read_file(path, max_lines=max_lines)


async def _handle_write_file(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    path = args.get("path") or ""
    content = args.get("content", "")
    mode = args.get("mode", "write")
    return await computer_tools.write_file(path, content, mode=mode)


async def _handle_delete_file(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    path = args.get("path") or ""
    return await computer_tools.delete_file(path)


async def _handle_execute_terminal_command(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    command = args.get("command") or args.get("cmd") or ""
    shell = args.get("shell") or "cmd"
    timeout = int(args.get("timeout_seconds", 30))
    cwd = args.get("cwd")
    return await computer_tools.execute_terminal_command(command, shell=shell, timeout_seconds=timeout, cwd=cwd)


async def _handle_inspect_system(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.inspect_system()


async def _handle_inspect_port(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    port = int(args.get("port", 8340))
    return await computer_tools.inspect_port(port)


async def _handle_get_date(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.get_date()


async def _handle_get_time(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.get_time()


async def _handle_get_datetime(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.get_datetime()


async def _handle_get_os_info(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.get_os_info()


async def _handle_get_cpu_usage(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.get_cpu_usage()


async def _handle_get_memory_usage(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.get_memory_usage()


async def _handle_get_disk_info(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.get_disk_info()


async def _handle_get_battery_state(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.get_battery_state()


async def _handle_get_hostname(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.get_hostname()


async def _handle_diagnose_audio(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.diagnose_audio()


async def _handle_list_installed_apps(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.list_installed_apps(filter_query=args.get("filter", ""))


async def _handle_list_running_apps(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.list_running_apps()


async def _handle_focus_application(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    app_name = args.get("app_name") or args.get("title") or args.get("name", "")
    return await computer_tools.focus_application(app_name=app_name)


async def _handle_create_directory(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.create_directory(path=args.get("path", ""))


async def _handle_create_file(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    path = args.get("path") or args.get("file_path") or args.get("filepath") or ""
    return await computer_tools.create_file(path=path, content=args.get("content", ""))


async def _handle_rename_file(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.rename_file(old_path=args.get("old_path", ""), new_path=args.get("new_path", ""))


async def _handle_copy_file(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.copy_file(source=args.get("source", ""), destination=args.get("destination", ""))


async def _handle_search_files(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.search_files(
        query=args.get("query", ""),
        root_dir=args.get("root_dir", ""),
        extension=args.get("extension", ""),
        max_results=int(args.get("max_results", 20)),
    )


async def _handle_get_screen_info(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.get_screen_info()


async def _handle_list_windows(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.list_windows()


async def _handle_get_active_window(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.get_active_window()


async def _handle_minimize_window(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    target = args.get("target") or args.get("title") or args.get("name", "")
    return await computer_tools.minimize_window(target=target)


async def _handle_maximize_window(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    target = args.get("target") or args.get("title") or args.get("name", "")
    return await computer_tools.maximize_window(target=target)


async def _handle_restore_window(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    target = args.get("target") or args.get("title") or args.get("name", "")
    return await computer_tools.restore_window(target=target)


async def _handle_type_text(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.type_text(text=args.get("text", ""), interval=float(args.get("interval", 0.01)))


async def _handle_press_key(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.press_key(key=args.get("key", ""))


async def _handle_hotkey(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    keys = args.get("keys", [])
    if isinstance(keys, str):
        keys = [k.strip() for k in keys.split("+")]
    return await computer_tools.hotkey(keys=keys)


async def _handle_mouse_click(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.mouse_click(
        x=args.get("x"),
        y=args.get("y"),
        button=args.get("button", "left"),
        clicks=int(args.get("clicks", 1)),
    )


async def _handle_mouse_double_click(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.mouse_double_click(
        x=args.get("x"),
        y=args.get("y"),
        button=args.get("button", "left"),
    )


async def _handle_mouse_right_click(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.mouse_right_click(
        x=args.get("x"),
        y=args.get("y"),
    )


async def _handle_mouse_move(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    raw_x = args.get("x")
    raw_y = args.get("y")
    return await computer_tools.mouse_move(
        x=int(raw_x) if raw_x is not None else None,
        y=int(raw_y) if raw_y is not None else None,
        duration=float(args.get("duration", 0.2)),
    )


async def _handle_mouse_drag(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    raw_sx = args.get("start_x")
    raw_sy = args.get("start_y")
    return await computer_tools.mouse_drag(
        end_x=int(args.get("end_x", args.get("x", 500))),
        end_y=int(args.get("end_y", args.get("y", 500))),
        start_x=int(raw_sx) if raw_sx is not None else None,
        start_y=int(raw_sy) if raw_sy is not None else None,
        duration=float(args.get("duration", 0.3)),
        button=args.get("button", "left"),
    )


async def _handle_mouse_scroll(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    raw_x = args.get("x")
    raw_y = args.get("y")
    return await computer_tools.mouse_scroll(
        clicks=int(args.get("clicks", 0)),
        x=int(raw_x) if raw_x is not None else None,
        y=int(raw_y) if raw_y is not None else None,
    )


async def _handle_get_user_location(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    force_refresh = bool(args.get("force_refresh", False))
    return await computer_tools.get_user_location(force_refresh=force_refresh)


async def _handle_read_clipboard(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.read_clipboard()


async def _handle_write_clipboard(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.write_clipboard(text=args.get("text", ""))


async def _handle_get_volume(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.get_volume()


async def _handle_set_volume(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    if "delta" in args:
        return await computer_tools.adjust_volume(delta=int(args.get("delta", 10)))
    return await computer_tools.set_volume(level=int(args.get("level", 50)))


async def _handle_adjust_volume(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.adjust_volume(delta=int(args.get("delta", 10)))


async def _handle_mute_audio(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.mute_audio()


async def _handle_unmute_audio(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.unmute_audio()


async def _handle_get_brightness(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.get_brightness()


async def _handle_set_brightness(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    if "delta" in args:
        return await computer_tools.adjust_brightness(delta=int(args.get("delta", 15)))
    return await computer_tools.set_brightness(level=int(args.get("level", 50)))


async def _handle_adjust_brightness(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.adjust_brightness(delta=int(args.get("delta", 15)))


async def _handle_lock_screen(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.lock_screen()


async def _handle_system_power_action(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.system_power_action(action=args.get("action", ""))


async def _handle_list_processes(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.list_processes(filter_name=args.get("filter", ""), limit=int(args.get("limit", 30)))


async def _handle_inspect_process(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.inspect_process(pid=int(args.get("pid", 0)))


async def _handle_set_timer(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    from timer_service import timer_service
    dur = int(args.get("duration_seconds") or args.get("seconds") or 60)
    label = str(args.get("label") or "Timer")
    res = timer_service.create_timer(duration_seconds=dur, label=label)
    return {
        "success": res.get("success", False),
        "verified": res.get("success", False),
        "timer_id": res.get("timer_id"),
        "duration_seconds": dur,
        "label": label,
        "message": res.get("message") or res.get("error"),
    }


async def _handle_cancel_timer(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    from timer_service import timer_service
    timer_id = str(args.get("timer_id") or args.get("label") or "")
    res = timer_service.cancel_timer(timer_id)
    return {
        "success": res.get("success", False),
        "verified": res.get("success", False),
        "message": res.get("message") or res.get("error"),
    }


async def _handle_list_timers(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    from timer_service import timer_service
    active = timer_service.get_active_timers()
    return {
        "success": True,
        "verified": True,
        "active_timers": active,
        "count": len(active),
        "message": f"{len(active)} active timer(s)." if active else "No active timers.",
    }


async def _handle_set_alarm(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    from alarm_service import alarm_service
    time_str = str(args.get("time_str") or args.get("time") or args.get("target_time") or "6 AM")
    label = str(args.get("label") or "Alarm")
    res = alarm_service.create_alarm(time_str=time_str, label=label, open_clock_app=True)
    return {
        "success": res.get("success", False),
        "verified": res.get("verified", False),
        "alarm_id": res.get("alarm_id"),
        "display_time": res.get("display_time"),
        "target_time_iso": res.get("target_time_iso"),
        "remaining_seconds": res.get("remaining_seconds"),
        "message": res.get("message") or res.get("error"),
    }


async def _handle_cancel_alarm(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    from alarm_service import alarm_service
    ident = str(args.get("alarm_id") or args.get("label") or args.get("identifier") or "")
    res = alarm_service.cancel_alarm(ident if ident else None)
    return {
        "success": res.get("success", False),
        "verified": res.get("verified", False),
        "message": res.get("message") or res.get("error"),
    }


async def _handle_list_alarms(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    from alarm_service import alarm_service
    has_alarm, summary = alarm_service.is_alarm_configured()
    active = alarm_service.get_active_alarms()
    return {
        "success": True,
        "verified": True,
        "active_alarms": active,
        "count": len(active),
        "has_alarm": has_alarm,
        "message": summary,
    }


async def _handle_create_reminder(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    from alarm_service import alarm_service
    rem_text = str(args.get("reminder_text") or args.get("text") or args.get("label") or "Reminder")
    time_str = str(args.get("time_str") or args.get("time") or "in 10 minutes")
    recurrence = str(args.get("recurrence") or "none")
    res = alarm_service.create_reminder(reminder_text=rem_text, time_str=time_str, recurrence=recurrence)
    return {
        "success": res.get("success", False),
        "verified": res.get("verified", False),
        "reminder_id": res.get("reminder_id"),
        "label": res.get("label"),
        "display_time": res.get("display_time"),
        "target_time_iso": res.get("target_time_iso"),
        "remaining_seconds": res.get("remaining_seconds"),
        "recurrence": res.get("recurrence"),
        "message": res.get("message") or res.get("error"),
    }


async def _handle_cancel_reminder(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    from alarm_service import alarm_service
    ident = str(args.get("reminder_id") or args.get("target") or args.get("label") or args.get("identifier") or "")
    res = alarm_service.cancel_reminder(ident if ident else None)
    return {
        "success": res.get("success", False),
        "verified": res.get("verified", False),
        "message": res.get("message") or res.get("error"),
    }


async def _handle_list_reminders(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    from alarm_service import alarm_service
    has_rem, summary = alarm_service.is_reminder_configured()
    active = alarm_service.get_active_reminders()
    return {
        "success": True,
        "verified": True,
        "active_reminders": active,
        "count": len(active),
        "has_reminders": has_rem,
        "message": summary,
    }


async def _handle_check_camera_vision(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.check_camera_vision()


async def _handle_camera_start(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    reason = args.get("reason", "user_command")
    duration = float(args.get("duration_seconds", 30.0))
    return await computer_tools.camera_start(reason=reason, duration_seconds=duration)


async def _handle_camera_stop(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    reason = args.get("reason", "user_command")
    return await computer_tools.camera_stop(reason=reason)


async def _handle_camera_capture(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.camera_capture()


async def _handle_camera_analyze(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.camera_analyze()


async def _handle_snap_window(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    target = args.get("target", "")
    direction = args.get("direction", "left")
    return await computer_tools.snap_window(target=target, direction=direction)


async def _handle_close_window(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    target = args.get("target", "")
    return await computer_tools.close_window(target=target)


async def _handle_manage_window_action(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    target = args.get("target", "")
    action = args.get("action", "focus")
    return await computer_tools.manage_window_action(target=target, action=action)


async def _handle_discover_application(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    query = args.get("query", "")
    return await computer_tools.discover_application(query=query)


async def _handle_task_status_summary(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.task_status_summary()


async def _handle_task_cancel(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    target = args.get("target")
    return await computer_tools.task_cancel(target=target)


async def _handle_task_list(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.task_list()


async def _handle_browser_navigate(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    url = args.get("url", "")
    backend = args.get("backend")
    return await browser_agent.navigate(url, backend=backend)


async def _handle_obscura_status(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    from obscura_client import get_obscura_client
    client = get_obscura_client()
    status = client.get_status()
    return {
        "success": True,
        "verified": True,
        "status": status,
        "message": f"Obscura MCP backend is {'connected' if client.is_connected() else 'available' if client.is_available() else 'not installed'}.",
    }


async def _handle_obscura_call_tool(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    tool_name = args.get("tool_name", "")
    arguments = args.get("arguments") or {}
    timeout = float(args.get("timeout", 30.0))
    from obscura_client import get_obscura_client, ObscuraError
    client = get_obscura_client()
    if not client.is_available():
        return {
            "success": False,
            "verified": False,
            "error": "Obscura executable is not installed or available on this system.",
            "fallback_available": True,
        }
    try:
        res = await client.call_tool(tool_name, arguments=arguments, timeout=timeout)
        return {
            "success": True,
            "verified": True,
            "tool": tool_name,
            "text": res.get("text", ""),
            "raw": res.get("raw", {}),
        }
    except ObscuraError as exc:
        return {
            "success": False,
            "verified": False,
            "tool": tool_name,
            "error": str(exc),
        }
    except Exception as exc:
        return {
            "success": False,
            "verified": False,
            "tool": tool_name,
            "error": f"Unexpected execution failure: {exc}",
        }


async def _handle_obscura_read_page(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    url = args.get("url", "")
    max_chars = int(args.get("max_chars", 3000))
    import browser_tools
    return await browser_tools.read_page(url, max_chars=max_chars, prefer_obscura=True)


async def _handle_browser_inspect_elements(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    max_count = int(args.get("max_elements", 40))
    return await browser_agent.inspect_page_elements(max_elements=max_count)


async def _handle_browser_click_element(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    target = args.get("target") or args.get("selector") or args.get("text", "")
    return await browser_agent.click_element(target)


async def _handle_browser_type_text(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    target = args.get("target") or args.get("selector") or args.get("placeholder", "")
    text = args.get("text", "")
    submit = bool(args.get("submit", False))
    return await browser_agent.type_text(target, text, submit=submit)


async def _handle_browser_scroll(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    direction = args.get("direction", "down")
    amount = int(args.get("amount", 500))
    return await browser_agent.scroll(direction=direction, amount=amount)


async def _handle_browser_verify_state(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await browser_agent.verify_page_state(
        expected_url_substr=args.get("expected_url"),
        expected_title_substr=args.get("expected_title"),
        expected_text=args.get("expected_text"),
    )


async def _handle_ui_inspect_window(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    target = args.get("target_window")
    return await windows_ui_automation.inspect_window_elements(target_window=target)


async def _handle_get_desktop_context(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    from desktop_context import desktop_context_provider
    ctx = await desktop_context_provider.capture_context(
        include_uia=bool(args.get("include_uia", False)),
        include_screenshot=bool(args.get("include_screenshot", False)),
        include_ocr=bool(args.get("include_ocr", False)),
        max_uia_elements=int(args.get("max_uia_elements", 50)),
        target_window=args.get("target_window"),
    )
    ok = ctx.active_hwnd is not None
    return {
        "success": ok,
        "verified": ok,
        "action": "get_desktop_context",
        "context": ctx.to_dict(include_screenshot_bytes=False),
        "message": (
            f"Captured desktop context for '{ctx.window_title or ctx.app_name or 'desktop'}'."
            if ok
            else "Captured partial desktop context (no active foreground window)."
        ),
    }


async def _handle_hybrid_inspect_target(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    from computer_use.engine import hybrid_computer_use_engine
    cancel_ev = getattr(context, "cancel_event", None) if context is not None else None
    res = await hybrid_computer_use_engine.inspect_target(
        target=args.get("target", ""),
        include_uia=bool(args.get("include_uia", True)),
        include_ocr=bool(args.get("include_ocr", False)),
        browser_hint=args.get("browser_hint"),
        target_window=args.get("target_window"),
        cancel_event=cancel_ev,
    )
    return res.to_dict()


async def _handle_hybrid_click_target(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    from computer_use.engine import hybrid_computer_use_engine
    coords = None
    if args.get("x") is not None and args.get("y") is not None:
        coords = (int(args["x"]), int(args["y"]))
    cancel_ev = getattr(context, "cancel_event", None) if context is not None else None
    perm_granted = bool(args.get("permission_granted", False) or (getattr(context, "permission_granted", False) if context is not None else False))
    perm_grant = getattr(context, "permission_grant", None) if context is not None else None
    res = await hybrid_computer_use_engine.click_target(
        target=args.get("target", ""),
        coordinates=coords,
        button=args.get("button", "left"),
        clicks=int(args.get("clicks", 1)),
        target_window=args.get("target_window"),
        permission_granted=perm_granted,
        permission_grant=perm_grant,
        browser_hint=args.get("browser_hint"),
        cancel_event=cancel_ev,
    )
    return res.to_dict()


async def _handle_hybrid_type_target(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    from computer_use.engine import hybrid_computer_use_engine
    cancel_ev = getattr(context, "cancel_event", None) if context is not None else None
    perm_granted = bool(args.get("permission_granted", False) or (getattr(context, "permission_granted", False) if context is not None else False))
    perm_grant = getattr(context, "permission_grant", None) if context is not None else None
    res = await hybrid_computer_use_engine.type_target(
        target=args.get("target", ""),
        text=args.get("text", ""),
        press_enter=bool(args.get("press_enter", False)),
        target_window=args.get("target_window"),
        permission_granted=perm_granted,
        permission_grant=perm_grant,
        browser_hint=args.get("browser_hint"),
        allow_raw_input=bool(args.get("allow_raw_input", False)),
        cancel_event=cancel_ev,
    )
    return res.to_dict()


async def _handle_hybrid_scroll_target(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    from computer_use.engine import hybrid_computer_use_engine
    coords = None
    if args.get("x") is not None and args.get("y") is not None:
        coords = (int(args["x"]), int(args["y"]))
    cancel_ev = getattr(context, "cancel_event", None) if context is not None else None
    res = await hybrid_computer_use_engine.scroll_target(
        direction=args.get("direction", "down"),
        amount=int(args.get("amount", 3)),
        coordinates=coords,
        browser_hint=args.get("browser_hint"),
        cancel_event=cancel_ev,
    )
    return res.to_dict()


async def _handle_ui_click_element(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    name_or_id = args.get("name_or_id") or args.get("element_name", "")
    target = args.get("target_window")
    return await windows_ui_automation.click_element(name_or_id=name_or_id, target_window=target)


async def _handle_ui_type_into_element(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    name_or_id = args.get("name_or_id") or args.get("element_name", "")
    text = args.get("text", "")
    press_enter = bool(args.get("press_enter", False))
    target = args.get("target_window")
    return await windows_ui_automation.type_into_element(name_or_id=name_or_id, text=text, press_enter=press_enter, target_window=target)


async def _handle_play_youtube(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    query = args.get("query", "")
    return await media_controller.play_youtube(query)


async def _handle_media_control(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    action = (args.get("action") or "").lower().strip()
    if action in ("pause", "play", "play_pause", "toggle"):
        return await media_controller.toggle_play_pause()
    elif action in ("next", "skip", "next_track"):
        return await media_controller.next_track()
    elif action in ("previous", "prev", "previous_track"):
        return await media_controller.previous_track()
    elif action in ("stop", "halt"):
        return await media_controller.stop_media()
    elif action in ("skip_ad", "skip_ads", "skip_advertisement"):
        return await media_controller.skip_ad()
    elif action in ("close_video", "close_video_tab"):
        return await media_controller.close_video()
    elif action in ("fullscreen", "full_screen", "toggle_fullscreen"):
        return await media_controller.toggle_fullscreen()
    else:
        return await media_controller.toggle_play_pause()


async def _handle_skip_youtube_ad(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await media_controller.skip_ad()


async def _handle_close_tab(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    import browser_tools
    return await browser_tools.close_tab()


async def _handle_new_tab(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    import browser_tools
    url = args.get("url", "chrome://newtab")
    return await browser_tools.new_tab(url=url)


async def _handle_launch_app(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    app_name = args.get("app_name", "")
    return windows_computer_control.launch_application(app_name)


async def _handle_manage_window(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    action = args.get("action", "minimize")
    target_window = args.get("target_window")
    return windows_computer_control.set_window_state(action=action, window_title_substr=target_window)


async def _handle_locate_files(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    pattern = args.get("pattern", "")
    search_dir = args.get("search_dir")
    max_results = int(args.get("max_results", 10))
    return windows_computer_control.locate_files(pattern=pattern, search_dir=search_dir, max_results=max_results)


async def _handle_start_awake_session(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    duration_minutes = args.get("duration_minutes")
    if duration_minutes is not None:
        try:
            duration_minutes = int(duration_minutes)
        except Exception:
            duration_minutes = None
    reason = str(args.get("reason", "User requested awake session"))
    keep_display = bool(args.get("keep_display", True))
    return await computer_tools.start_awake_session(
        duration_minutes=duration_minutes,
        reason=reason,
        keep_display=keep_display,
    )


async def _handle_end_awake_session(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.end_awake_session()


async def _handle_extend_awake_session(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    additional_minutes = int(args.get("additional_minutes", 30))
    return await computer_tools.extend_awake_session(additional_minutes=additional_minutes)


async def _handle_get_awake_session_status(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.get_awake_session_status()


async def _handle_freeze_background_apps(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.freeze_background_apps()


async def _handle_resume_background_apps(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.resume_background_apps()


async def _handle_get_awake_session_recovery_warnings(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    return await computer_tools.get_awake_session_recovery_warnings()


# --- Agent Reach (Jarvis-grade multi-channel intelligence) Handlers ---

async def _handle_agent_reach_search(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    from agent_reach_service import agent_reach_service
    query = (args.get("query") or args.get("keyword") or "").strip()
    if not query:
        return {"success": False, "verified": False, "error": "Search query is required."}
    platform = (args.get("platform") or "web").lower().strip()
    limit = int(args.get("limit", 5))

    if platform == "github":
        res = await agent_reach_service.search_github(query, limit=limit)
    elif platform == "youtube":
        res = await agent_reach_service.search_youtube(query, limit=limit)
    elif platform == "reddit":
        res = await agent_reach_service.search_reddit(query, limit=limit)
    elif platform == "twitter":
        res = await agent_reach_service.search_twitter(query, limit=limit)
    else:
        res = await agent_reach_service.search_web(query, limit=limit)

    items = res.get("items", [])
    if res.get("ok"):
        return {
            "success": True,
            "verified": True,
            "count": len(items),
            "items": items,
            "message": f"Retrieved {len(items)} results for '{query}' on {platform}.",
        }
    return {
        "success": False,
        "verified": False,
        "error": res.get("error", "Agent Reach search failed."),
        "items": [],
    }


async def _handle_agent_reach_read(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    from agent_reach_service import agent_reach_service
    target = (args.get("target") or args.get("url") or "").strip()
    if not target:
        return {"success": False, "verified": False, "error": "Target URL is required."}
    res = await agent_reach_service.read_url(target)
    if res.get("ok"):
        items = res.get("items", [])
        first_text = items[0].get("text", "") if items else ""
        return {
            "success": True,
            "verified": True,
            "channel": res.get("channel", "web"),
            "items": items,
            "content": first_text[:4000],
            "message": f"Successfully extracted content from {target} via Agent Reach.",
        }
    return {
        "success": False,
        "verified": False,
        "error": res.get("error", "Agent Reach link reading failed."),
    }


async def _handle_youtube_transcript(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    from agent_reach_service import agent_reach_service
    target = (args.get("target") or args.get("url") or args.get("video_id") or "").strip()
    if not target:
        return {"success": False, "verified": False, "error": "YouTube target URL or ID is required."}
    lang = str(args.get("language") or "en,en-orig,zh-Hans,zh")
    res = await agent_reach_service.get_youtube_transcript(target, lang=lang)
    if res.get("ok"):
        items = res.get("items", [])
        sub_text = items[0].get("text", "") if items else ""
        return {
            "success": True,
            "verified": True,
            "transcript": sub_text,
            "length": len(sub_text),
            "message": f"Successfully retrieved YouTube transcript for {target} ({len(sub_text)} chars).",
        }
    return {
        "success": False,
        "verified": False,
        "error": res.get("error", "Failed to retrieve YouTube transcript."),
    }


async def _handle_github_inspect_repo(args: Dict[str, Any], context: Optional[Any] = None) -> Dict[str, Any]:
    from agent_reach_service import agent_reach_service
    target = (args.get("repo") or args.get("target") or "").strip()
    if not target:
        return {"success": False, "verified": False, "error": "Repository target (e.g. 'owner/repo' or URL) is required."}
    res = await agent_reach_service.read_github_target(target)
    if res.get("ok"):
        items = res.get("items", [])
        return {
            "success": True,
            "verified": True,
            "items": items,
            "message": f"Successfully inspected GitHub repository {target}.",
        }
    return {
        "success": False,
        "verified": False,
        "error": res.get("error", "Failed to inspect GitHub repository."),
    }


# ==============================================================================
# Global Canonical Tool Registry Initialization
# ==============================================================================

def create_default_registry(include_extensions: bool = False) -> ToolRegistry:
    """Build and populate the authoritative SPIDY tool registry."""
    registry = ToolRegistry()

    # 1. open_chrome
    registry.register(SpidyTool(
        name="open_chrome",
        description="Launch Google Chrome in a visible desktop window or focus an already active Chrome window.",
        when_to_use="USE THIS TOOL whenever the user explicitly requests to open, launch, view, start, or switch to Google Chrome or the browser. Do NOT merely promise to open it in text.",
        parameters={
            "url": {
                "type": "string",
                "description": "Optional website URL to open in Chrome (e.g. 'https://www.google.com')",
            }
        },
        required_parameters=[],
        success_criteria="Chrome process is running and a visible window title matching Chrome is detected by user32 desktop window enumeration.",
        returns="Dictionary containing 'success', 'verified', 'window_title', 'pid', and status message.",
        failure_semantics="Returns verified=False with clear error if Chrome executable is missing or no visible window appears on desktop.",
        is_verifiable=True,
        handler=_handle_open_chrome,
        aliases=["chrome", "launch_chrome"],
    ))

    # 1b. open_edge
    registry.register(SpidyTool(
        name="open_edge",
        description="Launch Microsoft Edge in a visible desktop window or focus an already active Edge window with optional URL.",
        when_to_use="USE THIS TOOL whenever the user explicitly requests to open, launch, or use Microsoft Edge or browse in Edge.",
        parameters={
            "url": {
                "type": "string",
                "description": "Optional website URL to open in Microsoft Edge (e.g. 'https://www.bing.com')",
            }
        },
        required_parameters=[],
        success_criteria="Microsoft Edge process is running and a visible window title matching Edge is detected by desktop window enumeration.",
        returns="Dictionary containing 'success', 'verified', 'window_title', 'pid', and status message.",
        failure_semantics="Returns verified=False with clear error if Edge executable is missing or launch fails.",
        is_verifiable=True,
        handler=_handle_open_edge,
        aliases=["edge", "launch_edge", "msedge"],
    ))

    # 2. open_application
    registry.register(SpidyTool(
        name="open_application",
        description="Launch or bring to focus a desktop application (Microsoft Edge, Notepad, Calculator, VS Code, or File Explorer) with optional URL.",
        when_to_use="USE THIS TOOL whenever the user asks to open, launch, or switch to applications like Microsoft Edge ('edge'), Notepad ('notepad'), Calculator ('calc'), VS Code ('vscode'), or File Explorer ('explorer'). Do NOT provide manual user instructions when this tool can execute it.",
        parameters={
            "app_name": {
                "type": "string",
                "description": "Name of the desktop application to open ('edge', 'msedge', 'chrome', 'notepad', 'calculator', 'calc', 'vscode', 'explorer').",
            },
            "url": {
                "type": "string",
                "description": "Optional URL if opening a browser like Microsoft Edge or Chrome.",
            },
        },
        required_parameters=["app_name"],
        success_criteria="Target process is launched and verified via desktop window enumeration or process verification.",
        returns="Dictionary containing 'success', 'verified', 'app', 'window_title', 'pid', and message.",
        failure_semantics="Returns verified=False with error if application executable is not found or unsupported.",
        is_verifiable=True,
        handler=_handle_open_application,
        aliases=["open_app", "launch_app", "app"],
    ))

    # 3. search_web
    registry.register(SpidyTool(
        name="search_web",
        description="Execute a live web search using browser automation, extract organic search results, and return verified snippet content.",
        when_to_use="USE THIS TOOL whenever the user requests web research, study materials, live facts, documentation, or current information. MANDATORY for all research questions requiring fresh external data.",
        parameters={
            "query": {
                "type": "string",
                "description": "The exact search terms to query on the web (e.g. 'OOP Java study material').",
            }
        },
        required_parameters=["query"],
        success_criteria="Live search results are retrieved from DuckDuckGo or web search engine and text snippets extracted.",
        returns="Dictionary containing 'success', 'verified', 'title', 'url', and 'content'.",
        failure_semantics="Returns verified=False with error message if search fails or network is unreachable.",
        is_verifiable=True,
        handler=_handle_search_web,
        aliases=["search", "web_search", "google_search", "duckduckgo_search"],
    ))

    # 4. read_page
    registry.register(SpidyTool(
        name="read_page",
        description="Visit a web URL and extract the main article/document text content for analysis.",
        when_to_use="USE THIS TOOL whenever the user provides a specific URL/website to read, visit, or summarize, or to read deeper into a search result.",
        parameters={
            "url": {
                "type": "string",
                "description": "Full web page URL to read (e.g. 'https://news.ycombinator.com').",
            }
        },
        required_parameters=["url"],
        success_criteria="Web page is retrieved and clean textual body content is extracted.",
        returns="Dictionary containing 'success', 'verified', 'title', 'url', and 'content'.",
        failure_semantics="Returns verified=False with HTTP or extraction error if page cannot be loaded.",
        is_verifiable=True,
        handler=_handle_read_page,
        aliases=["read", "read_url", "visit_page"],
    ))

    # 5. open_url
    registry.register(SpidyTool(
        name="open_url",
        description="Open any URL in the user's default system browser.",
        when_to_use="USE THIS TOOL when the user explicitly requests to open a specific link in their default web browser.",
        parameters={
            "url": {
                "type": "string",
                "description": "Full URL including https:// protocol.",
            }
        },
        required_parameters=["url"],
        success_criteria="Default OS browser process is triggered with the requested URL.",
        returns="Dictionary containing 'success', 'verified', and 'url'.",
        failure_semantics="Returns verified=False if URL format is invalid or browser launch fails.",
        is_verifiable=True,
        handler=_handle_open_url,
        aliases=["open", "browse"],
    ))

    # 6. capture_screen
    registry.register(SpidyTool(
        name="capture_screen",
        description="Capture and analyze the user's active desktop screen, foreground application, and visible OCR text.",
        when_to_use="USE THIS TOOL whenever the user asks 'what is on my screen', 'read the text on my screen', asks about visible buttons/windows, or asks to describe the current application.",
        parameters={
            "question": {"type": "string", "description": "Optional specific question about what is on the screen"},
        },
        required_parameters=[],
        success_criteria="Screenshot, active window, and OCR text captured and analyzed.",
        returns="Dictionary containing 'success', 'verified', 'application', 'window_title', 'extracted_text', 'summary', and 'message'.",
        failure_semantics="Returns success=False and verified=False if display cannot be captured or evidence is stale.",
        is_verifiable=True,
        handler=_handle_capture_screen,
        aliases=["screen", "screenshot", "inspect_screen", "read_screen"],
    ))

    # 7. get_news
    registry.register(SpidyTool(
        name="get_news",
        description="Retrieve breaking and current world news headlines from live news sources.",
        when_to_use="USE THIS TOOL whenever the user asks for news, world updates, or current events.",
        parameters={},
        required_parameters=[],
        success_criteria="Headlines are fetched from news aggregator or RSS feed.",
        returns="Dictionary containing 'success', 'verified', and news headlines 'message'.",
        failure_semantics="Returns fallback message if news feeds cannot be reached.",
        is_verifiable=True,
        handler=_handle_get_news,
        aliases=["news", "world_news"],
    ))

    # 7b. get_f1_results
    registry.register(SpidyTool(
        name="get_f1_results",
        description="Retrieve verified and temporally grounded Formula 1 Grand Prix session results (Practice, Qualifying, Sprint, Race) with authoritative status.",
        when_to_use="USE THIS TOOL whenever the user asks for Formula 1 / F1 results, FP1/FP2/FP3 practice standings, qualifying times, or race winners.",
        parameters={
            "query": {
                "type": "string",
                "description": "The session or query requested (e.g. 'latest Formula 1 FP2 results').",
            }
        },
        required_parameters=[],
        success_criteria="Authoritative F1 session status and classification are retrieved with current season temporal verification.",
        returns="Dictionary containing 'success', 'verified', 'status', 'session_type', 'message', and standings data.",
        failure_semantics="Returns honest diagnostic if session has not started, was cancelled, or data is unavailable.",
        is_verifiable=True,
        handler=_handle_get_f1_results,
        aliases=["f1_results", "f1_fp2", "formula1", "grand_prix_results", "f1_standings"],
    ))

    # 8. list_applications
    registry.register(SpidyTool(
        name="list_applications",
        description="Inspect and list all active desktop applications and interactive open windows currently running on the user's Windows computer.",
        when_to_use="USE THIS TOOL whenever the user asks what applications are open, wants to see running tasks, or to verify if a program is running.",
        parameters={},
        required_parameters=[],
        success_criteria="Windows desktop is enumerated and list of active applications and PIDs is returned.",
        returns="Dictionary containing 'success', 'verified', 'count', and 'applications' list.",
        failure_semantics="Returns verified=False with error if enumeration fails.",
        is_verifiable=True,
        handler=_handle_list_applications,
        aliases=["list_apps", "running_apps", "running_processes", "inspect_apps"],
    ))

    # 9. close_application
    registry.register(SpidyTool(
        name="close_application",
        description="Safely close or terminate a running desktop application by name or window title and verify its termination.",
        when_to_use="USE THIS TOOL whenever the user requests to close, exit, stop, or kill an application (e.g. 'Close Notepad', 'Exit Chrome').",
        parameters={
            "app_name": {
                "type": "string",
                "description": "Name or keyword of the application to close (e.g. 'notepad', 'chrome', 'calculator').",
            },
            "force": {
                "type": "boolean",
                "description": "Optional: forcibly kill the process if True (default: False).",
            },
        },
        required_parameters=["app_name"],
        success_criteria="Target process is terminated and verified that it is no longer running on the desktop.",
        returns="Dictionary containing 'success', 'verified', 'app_name', and 'closed_pids'.",
        failure_semantics="Returns verified=False if application is not found or cannot be closed.",
        is_verifiable=True,
        handler=_handle_close_application,
        aliases=["close_app", "kill_app", "stop_app", "exit_app"],
    ))

    # 10. list_directory
    registry.register(SpidyTool(
        name="list_directory",
        description="List files and subdirectories inside a specified folder on the computer, including sizes and modification timestamps.",
        when_to_use="USE THIS TOOL whenever the user asks to see files in a directory, inspect folder contents, or check project files.",
        parameters={
            "path": {
                "type": "string",
                "description": "Path of the folder to list (defaults to current working directory if omitted).",
            },
        },
        required_parameters=[],
        success_criteria="Directory contents are retrieved and formatted with file sizes and directory flags.",
        returns="Dictionary containing 'success', 'verified', 'path', 'count', and 'entries' list.",
        failure_semantics="Returns verified=False if directory does not exist or is inaccessible.",
        is_verifiable=True,
        handler=_handle_list_directory,
        aliases=["ls", "dir", "inspect_folder", "list_files"],
    ))

    # 11. read_file
    registry.register(SpidyTool(
        name="read_file",
        description="Read the textual contents of a file on the user's computer with line count and verification.",
        when_to_use="USE THIS TOOL whenever the user asks to read, inspect, check, or examine the contents of a file (e.g. code file, log, text document).",
        parameters={
            "path": {
                "type": "string",
                "description": "Relative or absolute path to the file to read.",
            },
            "max_lines": {
                "type": "integer",
                "description": "Optional maximum number of lines to display (default: 250).",
            },
        },
        required_parameters=["path"],
        success_criteria="File content is read and verified from disk.",
        returns="Dictionary containing 'success', 'verified', 'path', 'size_bytes', 'total_lines', and 'content'.",
        failure_semantics="Returns verified=False if file does not exist or cannot be read.",
        is_verifiable=True,
        handler=_handle_read_file,
        aliases=["cat", "view_file", "inspect_file"],
    ))

    # 12. write_file
    registry.register(SpidyTool(
        name="write_file",
        description="Create or modify a file on the computer with specified text content and verify its persistence.",
        when_to_use="USE THIS TOOL whenever the user asks to create a file, save content, write notes, or edit a file. Consequential action.",
        parameters={
            "path": {
                "type": "string",
                "description": "Relative or absolute path to the file to write.",
            },
            "content": {
                "type": "string",
                "description": "The exact text content to write into the file.",
            },
            "mode": {
                "type": "string",
                "description": "Write mode: 'write' to overwrite/create, or 'append' to append to existing file (default: 'write').",
            },
        },
        required_parameters=["path", "content"],
        success_criteria="File is written to disk and verified that file exists with matching non-zero size.",
        returns="Dictionary containing 'success', 'verified', 'path', 'mode', and 'total_size'.",
        failure_semantics="Returns verified=False if writing fails or permissions are denied.",
        is_verifiable=True,
        handler=_handle_write_file,
        aliases=["create_file", "modify_file", "save_file"],
    ))

    # 13. delete_file
    registry.register(SpidyTool(
        name="delete_file",
        description="Delete a file on the computer under explicit safety policy and verify its removal.",
        when_to_use="USE THIS TOOL only when the user explicitly requests to delete or remove a specific file. Consequential action requiring permission.",
        parameters={
            "path": {
                "type": "string",
                "description": "Relative or absolute path of the file to delete.",
            },
        },
        required_parameters=["path"],
        success_criteria="File is removed and verified that it no longer exists on disk.",
        returns="Dictionary containing 'success', 'verified', and 'path'.",
        failure_semantics="Returns verified=False if file cannot be removed or was a directory.",
        is_verifiable=True,
        handler=_handle_delete_file,
        aliases=["rm", "remove_file"],
    ))

    # 14. execute_terminal_command
    registry.register(SpidyTool(
        name="execute_terminal_command",
        description="Execute a controlled command in Windows PowerShell or cmd terminal, capturing shell, exit code, stdout, and stderr with strict timeout.",
        when_to_use="USE THIS TOOL whenever the user requests running a command line instruction, running a script, executing tests, or checking system CLI tools. Consequential action.",
        parameters={
            "command": {
                "type": "string",
                "description": "The command string to execute in the terminal.",
            },
            "shell": {
                "type": "string",
                "enum": ["cmd", "powershell"],
                "description": "Terminal shell to use: 'cmd' (Windows Command Prompt) or 'powershell' (Windows PowerShell). Default is 'cmd'.",
            },
            "timeout_seconds": {
                "type": "integer",
                "description": "Optional timeout in seconds (default: 30).",
            },
            "cwd": {
                "type": "string",
                "description": "Optional working directory path where the command should run.",
            },
        },
        required_parameters=["command"],
        success_criteria="Command process executes, finishes within timeout, and produces exit code and outputs.",
        returns="Dictionary containing 'success', 'verified', 'shell', 'command', 'exit_code', 'duration_ms', 'stdout', and 'stderr'.",
        failure_semantics="Returns verified=False if exit code is non-zero or process times out.",
        is_verifiable=True,
        handler=_handle_execute_terminal_command,
        aliases=["terminal", "run_command", "cmd", "powershell", "bash"],
    ))

    # 15. inspect_system
    registry.register(SpidyTool(
        name="inspect_system",
        description="Inspect computer hardware health, CPU usage %, memory usage, disk free space, battery level, and Windows version.",
        when_to_use="USE THIS TOOL whenever the user asks about system health, CPU/RAM usage, laptop battery, disk space, or computer specs.",
        parameters={},
        required_parameters=[],
        success_criteria="System metrics are sampled and formatted into structured health report.",
        returns="Dictionary containing 'success', 'verified', 'os', 'cpu_percent', 'memory_percent', 'disk_free_gb', and 'battery'.",
        failure_semantics="Returns verified=False if system metrics cannot be retrieved.",
        is_verifiable=True,
        handler=_handle_inspect_system,
        aliases=["system_info", "system_health", "inspect_pc", "system_status"],
    ))

    # 16. inspect_port
    registry.register(SpidyTool(
        name="inspect_port",
        description="Check whether a specific TCP network port is currently open, in use, or available on localhost.",
        when_to_use="USE THIS TOOL when checking if a local service, web server, or backend is listening on a given port (e.g. port 8340 or 3000).",
        parameters={
            "port": {
                "type": "integer",
                "description": "TCP port number to inspect (e.g. 8340, 8080, 3000).",
            },
        },
        required_parameters=["port"],
        success_criteria="Socket connection test determines if port is active/listening or free.",
        returns="Dictionary containing 'success', 'verified', 'port', and 'in_use' boolean.",
        failure_semantics="Returns verified=False if port number is invalid.",
        is_verifiable=True,
        handler=_handle_inspect_port,
        aliases=["check_port", "port_status"],
    ))

    # 17. get_date
    registry.register(SpidyTool(
        name="get_date",
        description="Get the current calendar date deterministically using the host system clock.",
        when_to_use="USE THIS TOOL whenever the user asks for today's date, the day of the week, or the current calendar date.",
        parameters={},
        required_parameters=[],
        success_criteria="Current date retrieved accurately from local clock.",
        returns="Dictionary containing 'success', 'verified', 'date', 'iso', 'day_of_week', and 'message'.",
        failure_semantics="Returns verified=False if clock access fails.",
        is_verifiable=True,
        handler=_handle_get_date,
        aliases=["date", "current_date", "today", "day"],
    ))

    # 18. get_time
    registry.register(SpidyTool(
        name="get_time",
        description="Get the current clock time deterministically using the host system clock.",
        when_to_use="USE THIS TOOL whenever the user asks for the current time, what time it is, or current clock hour.",
        parameters={},
        required_parameters=[],
        success_criteria="Current time retrieved accurately from local clock.",
        returns="Dictionary containing 'success', 'verified', 'time', 'time_24', 'timezone', and 'message'.",
        failure_semantics="Returns verified=False if clock access fails.",
        is_verifiable=True,
        handler=_handle_get_time,
        aliases=["time", "current_time", "clock"],
    ))

    # 19. get_datetime
    registry.register(SpidyTool(
        name="get_datetime",
        description="Get the combined current date and time deterministically.",
        when_to_use="USE THIS TOOL whenever the user asks for both current date and time together.",
        parameters={},
        required_parameters=[],
        success_criteria="Current date and time retrieved accurately.",
        returns="Dictionary containing 'success', 'verified', 'datetime', 'iso', and 'message'.",
        failure_semantics="Returns verified=False if clock access fails.",
        is_verifiable=True,
        handler=_handle_get_datetime,
        aliases=["datetime", "now"],
    ))

    # 20. get_os_info
    registry.register(SpidyTool(
        name="get_os_info",
        description="Get operating system name, Windows release, version, and architecture.",
        when_to_use="USE THIS TOOL whenever the user asks what OS, Windows version, or system architecture the computer is running.",
        parameters={},
        required_parameters=[],
        success_criteria="Operating system information queried accurately.",
        returns="Dictionary containing 'success', 'verified', 'os', 'release', 'version', 'architecture', and 'message'.",
        failure_semantics="Returns verified=False if OS query fails.",
        is_verifiable=True,
        handler=_handle_get_os_info,
        aliases=["os_info", "windows_version", "os"],
    ))

    # 21. get_cpu_usage
    registry.register(SpidyTool(
        name="get_cpu_usage",
        description="Get real-time CPU percentage utilization and core counts.",
        when_to_use="USE THIS TOOL whenever the user asks for CPU usage, processor load, or core counts.",
        parameters={},
        required_parameters=[],
        success_criteria="CPU utilization sampled accurately.",
        returns="Dictionary containing 'success', 'verified', 'cpu_percent', 'physical_cores', 'logical_cores', and 'message'.",
        failure_semantics="Returns verified=False if CPU sampling fails.",
        is_verifiable=True,
        handler=_handle_get_cpu_usage,
        aliases=["cpu_usage", "cpu", "processor_load"],
    ))

    # 22. get_memory_usage
    registry.register(SpidyTool(
        name="get_memory_usage",
        description="Get physical RAM utilization in gigabytes and percentage.",
        when_to_use="USE THIS TOOL whenever the user asks about memory usage, RAM consumption, or available memory.",
        parameters={},
        required_parameters=[],
        success_criteria="RAM metrics sampled accurately.",
        returns="Dictionary containing 'success', 'verified', 'total_gb', 'used_gb', 'free_gb', 'percent', and 'message'.",
        failure_semantics="Returns verified=False if memory metrics fail.",
        is_verifiable=True,
        handler=_handle_get_memory_usage,
        aliases=["memory_usage", "ram_usage", "ram", "memory"],
    ))

    # 23. get_disk_info
    registry.register(SpidyTool(
        name="get_disk_info",
        description="Get primary disk storage capacity and available free space in gigabytes.",
        when_to_use="USE THIS TOOL whenever the user asks about hard drive space, free storage, or disk capacity.",
        parameters={},
        required_parameters=[],
        success_criteria="Disk usage queried accurately.",
        returns="Dictionary containing 'success', 'verified', 'total_gb', 'used_gb', 'free_gb', 'percent', and 'message'.",
        failure_semantics="Returns verified=False if disk query fails.",
        is_verifiable=True,
        handler=_handle_get_disk_info,
        aliases=["disk_info", "disk_space", "free_storage", "disk"],
    ))

    # 24. get_battery_state
    registry.register(SpidyTool(
        name="get_battery_state",
        description="Get laptop battery percentage, charging state, and power status.",
        when_to_use="USE THIS TOOL whenever the user asks about battery level, battery health, or power status.",
        parameters={},
        required_parameters=[],
        success_criteria="Battery sensors queried accurately.",
        returns="Dictionary containing 'success', 'verified', 'has_battery', 'percent', 'power_plugged', and 'message'.",
        failure_semantics="Returns verified=False if battery query fails.",
        is_verifiable=True,
        handler=_handle_get_battery_state,
        aliases=["battery_state", "battery_status", "battery", "power"],
    ))

    # 25. get_hostname
    registry.register(SpidyTool(
        name="get_hostname",
        description="Get the computer hostname and current logged-in user account.",
        when_to_use="USE THIS TOOL whenever the user asks for the machine name, hostname, device name, or current user.",
        parameters={},
        required_parameters=[],
        success_criteria="Hostname and username queried accurately.",
        returns="Dictionary containing 'success', 'verified', 'hostname', 'username', and 'message'.",
        failure_semantics="Returns verified=False if query fails.",
        is_verifiable=True,
        handler=_handle_get_hostname,
        aliases=["hostname", "whoami", "computer_name", "device_name"],
    ))

    # 26. diagnose_audio
    registry.register(SpidyTool(
        name="diagnose_audio",
        description="Check health and hardware status of computer microphone, speakers, and speech recognition subsystem.",
        when_to_use="USE THIS TOOL whenever the user asks about microphone status, audio system health, or whether voice recording is functional.",
        parameters={},
        required_parameters=[],
        success_criteria="Microphone and speaker hardware status queried accurately.",
        returns="Dictionary containing 'success', 'verified', 'status', 'diagnostics', and 'message'.",
        failure_semantics="Returns verified=False if audio query fails.",
        is_verifiable=True,
        handler=_handle_diagnose_audio,
        aliases=["audio_status", "check_mic", "check_audio", "microphone_status"],
    ))

    # 27. list_installed_apps
    registry.register(SpidyTool(
        name="list_installed_apps",
        description="Discover installed applications and software on the Windows host via Start Menu and Registry.",
        when_to_use="USE THIS TOOL whenever the user asks what applications, programs, or software are installed on their computer.",
        parameters={
            "filter": {
                "type": "string",
                "description": "Optional substring to filter application names (e.g. 'code', 'chrome', 'office').",
            }
        },
        required_parameters=[],
        success_criteria="Installed applications enumerated from Start Menu and Windows Uninstall Registry.",
        returns="Dictionary containing 'success', 'verified', 'count', 'applications', and 'message'.",
        failure_semantics="Returns verified=False if app enumeration fails.",
        is_verifiable=True,
        handler=_handle_list_installed_apps,
        aliases=["installed_apps", "get_installed_apps", "list_software"],
    ))

    # 28. list_running_apps
    registry.register(SpidyTool(
        name="list_running_apps",
        description="List active desktop applications and interactive windows currently open.",
        when_to_use="USE THIS TOOL whenever the user asks what apps or windows are currently open or running.",
        parameters={},
        required_parameters=[],
        success_criteria="Visible desktop windows and active user applications enumerated.",
        returns="Dictionary containing 'success', 'verified', 'count', 'applications', and 'message'.",
        failure_semantics="Returns verified=False if window enumeration fails.",
        is_verifiable=True,
        handler=_handle_list_running_apps,
        aliases=["running_apps", "get_running_apps", "open_apps"],
    ))

    # 29. focus_application
    registry.register(SpidyTool(
        name="focus_application",
        description="Bring a desktop application window to the foreground and focus it.",
        when_to_use="USE THIS TOOL whenever the user asks to switch to, focus, or bring forward an already running window or app.",
        parameters={
            "app_name": {
                "type": "string",
                "description": "Name or title substring of the application to focus (e.g. 'Chrome', 'Visual Studio Code', 'Notepad').",
            }
        },
        required_parameters=["app_name"],
        success_criteria="Application window is restored and brought to foreground.",
        returns="Dictionary containing 'success', 'verified', 'hwnd', 'title', and 'message'.",
        failure_semantics="Returns verified=False if no matching window is found.",
        is_verifiable=True,
        handler=_handle_focus_application,
        aliases=["focus", "switch_to_app", "bring_to_front"],
    ))

    # 30. create_directory
    registry.register(SpidyTool(
        name="create_directory",
        description="Create a directory or folder hierarchy on the local filesystem.",
        when_to_use="USE THIS TOOL whenever the user asks to create a folder, directory, or folder structure.",
        parameters={
            "path": {
                "type": "string",
                "description": "Path of the directory to create (relative or absolute).",
            }
        },
        required_parameters=["path"],
        success_criteria="Directory exists on disk after creation.",
        returns="Dictionary containing 'success', 'verified', 'path', and 'message'.",
        failure_semantics="Returns verified=False if creation fails due to permissions or invalid path.",
        is_verifiable=True,
        handler=_handle_create_directory,
        aliases=["mkdir", "make_dir", "create_folder"],
    ))

    # 31. create_file
    registry.register(SpidyTool(
        name="create_file",
        description="Create a new file or write content to a file on the local filesystem.",
        when_to_use="USE THIS TOOL whenever the user asks to create a text file, note, script, or configuration file.",
        parameters={
            "path": {
                "type": "string",
                "description": "Path of the file to create.",
            },
            "content": {
                "type": "string",
                "description": "Content to write into the file (UTF-8 encoded).",
            },
        },
        required_parameters=["path"],
        success_criteria="File exists and byte size matches written content.",
        returns="Dictionary containing 'success', 'verified', 'path', 'bytes_written', and 'message'.",
        failure_semantics="Returns verified=False if writing fails.",
        is_verifiable=True,
        handler=_handle_create_file,
        aliases=["touch", "new_file", "save_file"],
    ))

    # 32. rename_file
    registry.register(SpidyTool(
        name="rename_file",
        description="Rename or move a file or directory on the filesystem.",
        when_to_use="USE THIS TOOL whenever the user asks to rename or move a file or directory.",
        parameters={
            "old_path": {
                "type": "string",
                "description": "Current path of the file or directory.",
            },
            "new_path": {
                "type": "string",
                "description": "Target new path or name.",
            },
        },
        required_parameters=["old_path", "new_path"],
        success_criteria="New path exists and old path no longer exists.",
        returns="Dictionary containing 'success', 'verified', 'old_path', 'new_path', and 'message'.",
        failure_semantics="Returns verified=False if source doesn't exist or destination is locked.",
        is_verifiable=True,
        handler=_handle_rename_file,
        aliases=["rename", "move_file", "mv"],
    ))

    # 33. copy_file
    registry.register(SpidyTool(
        name="copy_file",
        description="Copy a file or directory to another destination on the filesystem.",
        when_to_use="USE THIS TOOL whenever the user asks to copy or duplicate a file or folder.",
        parameters={
            "source": {
                "type": "string",
                "description": "Source file or directory path.",
            },
            "destination": {
                "type": "string",
                "description": "Target destination path.",
            },
        },
        required_parameters=["source", "destination"],
        success_criteria="Destination exists with identical contents.",
        returns="Dictionary containing 'success', 'verified', 'source', 'destination', and 'message'.",
        failure_semantics="Returns verified=False if copy fails.",
        is_verifiable=True,
        handler=_handle_copy_file,
        aliases=["copy", "cp", "duplicate_file"],
    ))

    # 34. search_files
    registry.register(SpidyTool(
        name="search_files",
        description="Search for files and directories matching a query name pattern across the computer.",
        when_to_use="USE THIS TOOL whenever the user asks to find, locate, or search for files by name, type, or extension.",
        parameters={
            "query": {
                "type": "string",
                "description": "File name substring to search for.",
            },
            "root_dir": {
                "type": "string",
                "description": "Directory to search from (defaults to current working directory or user folder).",
            },
            "extension": {
                "type": "string",
                "description": "Optional file extension filter (e.g. '.py', '.txt', '.pdf').",
            },
            "max_results": {
                "type": "integer",
                "description": "Maximum number of search results to return (default 20).",
            },
        },
        required_parameters=["query"],
        success_criteria="Filesystem searched and matching file paths returned.",
        returns="Dictionary containing 'success', 'verified', 'count', 'matches', and 'message'.",
        failure_semantics="Returns verified=False if search encounters critical error.",
        is_verifiable=True,
        handler=_handle_search_files,
        aliases=["find_file", "find_files", "locate_file", "search_directory"],
    ))

    # 35. get_screen_info
    registry.register(SpidyTool(
        name="get_screen_info",
        description="Get display screen resolution and mouse cursor coordinates.",
        when_to_use="USE THIS TOOL whenever the user asks for screen resolution, display dimensions, or cursor coordinates.",
        parameters={},
        required_parameters=[],
        success_criteria="Screen dimensions and cursor coordinates retrieved accurately.",
        returns="Dictionary containing 'success', 'verified', 'resolution', 'width', 'height', 'mouse_position', and 'message'.",
        failure_semantics="Returns verified=False if screen query fails.",
        is_verifiable=True,
        handler=_handle_get_screen_info,
        aliases=["screen_info", "screen_size", "display_info", "resolution"],
    ))

    # 36. list_windows
    registry.register(SpidyTool(
        name="list_windows",
        description="List all open desktop windows with title, process name, hwnd, and window state.",
        when_to_use="USE THIS TOOL whenever the user asks to see all open windows or their states (minimized/maximized).",
        parameters={},
        required_parameters=[],
        success_criteria="Open desktop windows enumerated with state.",
        returns="Dictionary containing 'success', 'verified', 'count', 'windows', and 'message'.",
        failure_semantics="Returns verified=False if window query fails.",
        is_verifiable=True,
        handler=_handle_list_windows,
        aliases=["get_windows", "windows_list"],
    ))

    # 37. get_active_window
    registry.register(SpidyTool(
        name="get_active_window",
        description="Get the currently active/focused foreground window title and process.",
        when_to_use="USE THIS TOOL whenever the user asks what window is currently focused or active.",
        parameters={},
        required_parameters=[],
        success_criteria="Foreground window queried accurately.",
        returns="Dictionary containing 'success', 'verified', 'hwnd', 'title', 'process', and 'message'.",
        failure_semantics="Returns verified=False if query fails.",
        is_verifiable=True,
        handler=_handle_get_active_window,
        aliases=["active_window", "foreground_window", "current_window"],
    ))

    # 38. minimize_window
    registry.register(SpidyTool(
        name="minimize_window",
        description="Minimize a target desktop window by title or process name.",
        when_to_use="USE THIS TOOL whenever the user asks to minimize a specific window or application.",
        parameters={
            "target": {
                "type": "string",
                "description": "Window title or process name substring to minimize.",
            }
        },
        required_parameters=["target"],
        success_criteria="Target window is set to iconic/minimized state.",
        returns="Dictionary containing 'success', 'verified', 'title', and 'message'.",
        failure_semantics="Returns verified=False if target window not found.",
        is_verifiable=True,
        handler=_handle_minimize_window,
        aliases=["minimize"],
    ))

    # 39. maximize_window
    registry.register(SpidyTool(
        name="maximize_window",
        description="Maximize a target desktop window by title or process name.",
        when_to_use="USE THIS TOOL whenever the user asks to maximize a specific window.",
        parameters={
            "target": {
                "type": "string",
                "description": "Window title or process name substring to maximize.",
            }
        },
        required_parameters=["target"],
        success_criteria="Target window is set to maximized state.",
        returns="Dictionary containing 'success', 'verified', 'title', and 'message'.",
        failure_semantics="Returns verified=False if target window not found.",
        is_verifiable=True,
        handler=_handle_maximize_window,
        aliases=["maximize"],
    ))

    # 40. restore_window
    registry.register(SpidyTool(
        name="restore_window",
        description="Restore a minimized or maximized window back to normal size.",
        when_to_use="USE THIS TOOL whenever the user asks to restore or un-minimize a window.",
        parameters={
            "target": {
                "type": "string",
                "description": "Window title or process name substring to restore.",
            }
        },
        required_parameters=["target"],
        success_criteria="Target window is restored to normal state.",
        returns="Dictionary containing 'success', 'verified', 'title', and 'message'.",
        failure_semantics="Returns verified=False if target window not found.",
        is_verifiable=True,
        handler=_handle_restore_window,
        aliases=["restore", "unminimize"],
    ))

    # 41. type_text
    registry.register(SpidyTool(
        name="type_text",
        description="Simulate keyboard keystrokes typing text directly into the focused application.",
        when_to_use="USE THIS TOOL whenever the user asks to type text, enter words, or write into an active input field or editor.",
        parameters={
            "text": {
                "type": "string",
                "description": "Text string to type.",
            },
            "interval": {
                "type": "number",
                "description": "Delay between keystrokes in seconds (default 0.01).",
            },
        },
        required_parameters=["text"],
        success_criteria="Keystrokes dispatched to operating system input buffer.",
        returns="Dictionary containing 'success', 'verified', 'characters_typed', and 'message'.",
        failure_semantics="Returns verified=False if input simulation fails.",
        is_verifiable=True,
        handler=_handle_type_text,
        aliases=["type", "send_keys", "write_keyboard"],
    ))

    # 42. press_key
    registry.register(SpidyTool(
        name="press_key",
        description="Press a single special keyboard key (e.g. 'enter', 'tab', 'escape', 'space', 'backspace').",
        when_to_use="USE THIS TOOL whenever the user asks to press a specific key like Enter, Escape, or Tab.",
        parameters={
            "key": {
                "type": "string",
                "description": "Key identifier to press (e.g. 'enter', 'esc', 'tab', 'space', 'backspace', 'down', 'up').",
            }
        },
        required_parameters=["key"],
        success_criteria="Key event dispatched to OS.",
        returns="Dictionary containing 'success', 'verified', 'key', and 'message'.",
        failure_semantics="Returns verified=False if key press fails.",
        is_verifiable=True,
        handler=_handle_press_key,
        aliases=["key_press", "press"],
    ))

    # 43. hotkey
    registry.register(SpidyTool(
        name="hotkey",
        description="Press a keyboard shortcut combination (e.g. ['ctrl', 'c'], ['alt', 'f4'], ['win', 'r']).",
        when_to_use="USE THIS TOOL whenever the user asks to trigger a keyboard shortcut or hotkey combination.",
        parameters={
            "keys": {
                "type": "array",
                "items": {"type": "string"},
                "description": "List of key names to press together in order (e.g. ['ctrl', 'c'], ['alt', 'tab']).",
            }
        },
        required_parameters=["keys"],
        success_criteria="Key combination dispatched to OS.",
        returns="Dictionary containing 'success', 'verified', 'shortcut', and 'message'.",
        failure_semantics="Returns verified=False if hotkey fails.",
        is_verifiable=True,
        handler=_handle_hotkey,
        aliases=["shortcut", "press_shortcut", "keyboard_shortcut"],
    ))

    # 44. mouse_click
    registry.register(SpidyTool(
        name="mouse_click",
        description="Simulate mouse button click at specific coordinates or current position.",
        when_to_use="USE THIS TOOL whenever the user asks to click the mouse or click a specific screen position.",
        parameters={
            "x": {
                "type": "integer",
                "description": "Optional X screen coordinate to click.",
            },
            "y": {
                "type": "integer",
                "description": "Optional Y screen coordinate to click.",
            },
            "button": {
                "type": "string",
                "description": "Mouse button: 'left', 'right', or 'middle' (default 'left').",
            },
            "clicks": {
                "type": "integer",
                "description": "Number of clicks: 1 for single-click, 2 for double-click (default 1).",
            },
        },
        required_parameters=[],
        success_criteria="Mouse click event dispatched to OS.",
        returns="Dictionary containing 'success', 'verified', 'button', 'clicks', and 'message'.",
        failure_semantics="Returns verified=False if click fails.",
        is_verifiable=True,
        handler=_handle_mouse_click,
        aliases=["click", "left_click", "right_click", "double_click"],
    ))

    # 45. mouse_move
    registry.register(SpidyTool(
        name="mouse_move",
        description="Move the mouse cursor smoothly to screen coordinates (X, Y).",
        when_to_use="USE THIS TOOL whenever the user asks to move the mouse pointer to a screen location.",
        parameters={
            "x": {
                "type": "integer",
                "description": "Target X screen coordinate.",
            },
            "y": {
                "type": "integer",
                "description": "Target Y screen coordinate.",
            },
            "duration": {
                "type": "number",
                "description": "Movement duration in seconds (default 0.2).",
            },
        },
        required_parameters=["x", "y"],
        success_criteria="Mouse cursor position verified at target coordinates.",
        returns="Dictionary containing 'success', 'verified', 'target', 'actual', and 'message'.",
        failure_semantics="Returns verified=False if move fails.",
        is_verifiable=True,
        handler=_handle_mouse_move,
        aliases=["move_mouse", "set_cursor"],
    ))

    # 46. mouse_scroll
    registry.register(SpidyTool(
        name="mouse_scroll",
        description="Scroll the mouse wheel up (positive) or down (negative).",
        when_to_use="USE THIS TOOL whenever the user asks to scroll up or down on the page or window.",
        parameters={
            "clicks": {
                "type": "integer",
                "description": "Number of scroll clicks. Positive for scroll up, negative for scroll down.",
            }
        },
        required_parameters=["clicks"],
        success_criteria="Scroll wheel event dispatched to OS.",
        returns="Dictionary containing 'success', 'verified', 'clicks', 'direction', and 'message'.",
        failure_semantics="Returns verified=False if scroll fails.",
        is_verifiable=True,
        handler=_handle_mouse_scroll,
        aliases=["scroll", "scroll_down", "scroll_up"],
    ))

    # 47. read_clipboard
    registry.register(SpidyTool(
        name="read_clipboard",
        description="Read the current textual content from the Windows clipboard.",
        when_to_use="USE THIS TOOL whenever the user asks what is in the clipboard, asks to paste or read copied text.",
        parameters={},
        required_parameters=[],
        success_criteria="Clipboard content read successfully.",
        returns="Dictionary containing 'success', 'verified', 'content', 'length', and 'message'.",
        failure_semantics="Returns verified=False if clipboard access fails.",
        is_verifiable=True,
        handler=_handle_read_clipboard,
        aliases=["get_clipboard", "clipboard_content", "paste_clipboard"],
    ))

    # 48. write_clipboard
    registry.register(SpidyTool(
        name="write_clipboard",
        description="Copy text directly into the Windows clipboard buffer.",
        when_to_use="USE THIS TOOL whenever the user asks to copy text, save something to clipboard, or store text for pasting.",
        parameters={
            "text": {
                "type": "string",
                "description": "Text content to copy into the clipboard.",
            }
        },
        required_parameters=["text"],
        success_criteria="Clipboard content matches written text.",
        returns="Dictionary containing 'success', 'verified', 'characters_copied', and 'message'.",
        failure_semantics="Returns verified=False if clipboard write fails.",
        is_verifiable=True,
        handler=_handle_write_clipboard,
        aliases=["copy_to_clipboard", "set_clipboard"],
    ))

    # 49. get_volume
    registry.register(SpidyTool(
        name="get_volume",
        description="Get the current master audio speaker volume level and mute status.",
        when_to_use="USE THIS TOOL whenever the user asks for the current speaker volume level or if audio is muted.",
        parameters={},
        required_parameters=[],
        success_criteria="Master audio endpoint volume and mute state queried accurately.",
        returns="Dictionary containing 'success', 'verified', 'volume_percent', 'is_muted', and 'message'.",
        failure_semantics="Returns verified=False if audio query fails.",
        is_verifiable=True,
        handler=_handle_get_volume,
        aliases=["volume", "speaker_volume", "sound_volume"],
    ))

    # 50. set_volume
    registry.register(SpidyTool(
        name="set_volume",
        description="Set the master audio speaker volume level (0-100%).",
        when_to_use="USE THIS TOOL whenever the user asks to change, raise, lower, or set the volume level.",
        parameters={
            "level": {
                "type": "integer",
                "description": "Volume percentage level from 0 to 100.",
            }
        },
        required_parameters=["level"],
        success_criteria="Master audio volume updated and verified.",
        returns="Dictionary containing 'success', 'verified', 'target_percent', 'actual_percent', and 'message'.",
        failure_semantics="Returns verified=False if volume update fails.",
        is_verifiable=True,
        handler=_handle_set_volume,
        aliases=["change_volume", "adjust_volume", "volume_up", "volume_down", "step_volume"],
    ))

    # 51. mute_audio
    registry.register(SpidyTool(
        name="mute_audio",
        description="Mute the master audio speaker output.",
        when_to_use="USE THIS TOOL whenever the user asks to mute the sound, volume, or speakers.",
        parameters={},
        required_parameters=[],
        success_criteria="Master audio output muted and verified.",
        returns="Dictionary containing 'success', 'verified', 'is_muted', and 'message'.",
        failure_semantics="Returns verified=False if mute fails.",
        is_verifiable=True,
        handler=_handle_mute_audio,
        aliases=["mute", "silence_audio"],
    ))

    # 52. unmute_audio
    registry.register(SpidyTool(
        name="unmute_audio",
        description="Unmute the master audio speaker output.",
        when_to_use="USE THIS TOOL whenever the user asks to unmute the sound or restore audio playback.",
        parameters={},
        required_parameters=[],
        success_criteria="Master audio output unmuted and verified.",
        returns="Dictionary containing 'success', 'verified', 'is_muted', and 'message'.",
        failure_semantics="Returns verified=False if unmute fails.",
        is_verifiable=True,
        handler=_handle_unmute_audio,
        aliases=["unmute"],
    ))

    # 52b. get_brightness
    registry.register(SpidyTool(
        name="get_brightness",
        description="Query the current Windows display/screen brightness level percentage (0-100%).",
        when_to_use="USE THIS TOOL whenever the user asks for screen or display brightness level.",
        parameters={},
        required_parameters=[],
        success_criteria="Display brightness retrieved and verified.",
        returns="Dictionary containing 'success', 'verified', 'brightness', and 'message'.",
        failure_semantics="Returns verified=False if brightness reading is unsupported.",
        is_verifiable=True,
        handler=_handle_get_brightness,
        aliases=["brightness", "screen_brightness", "display_brightness"],
    ))

    # 52c. set_brightness
    registry.register(SpidyTool(
        name="set_brightness",
        description="Set the display/screen brightness level to a specific percentage (0-100%).",
        when_to_use="USE THIS TOOL whenever the user asks to set, change, or specify screen or display brightness.",
        parameters={
            "level": {
                "type": "integer",
                "description": "Brightness percentage from 0 to 100.",
            }
        },
        required_parameters=["level"],
        success_criteria="Display brightness updated and verified via hardware read-back.",
        returns="Dictionary containing 'success', 'verified', 'target_brightness', 'actual_brightness', and 'message'.",
        failure_semantics="Returns verified=False if brightness setting fails or is unsupported.",
        is_verifiable=True,
        handler=_handle_set_brightness,
        aliases=["change_brightness", "dim_screen", "brighten_screen"],
    ))

    # 52d. adjust_brightness
    registry.register(SpidyTool(
        name="adjust_brightness",
        description="Adjust display/screen brightness relative to current level (e.g. +15 or -15).",
        when_to_use="USE THIS TOOL whenever the user asks to increase, raise, decrease, dim, or lower screen brightness.",
        parameters={
            "delta": {
                "type": "integer",
                "description": "Relative percentage delta (e.g. 15 to increase, -15 to decrease).",
            }
        },
        required_parameters=["delta"],
        success_criteria="Display brightness adjusted and verified via hardware read-back.",
        returns="Dictionary containing 'success', 'verified', 'delta', 'actual_brightness', and 'message'.",
        failure_semantics="Returns verified=False if brightness adjustment fails.",
        is_verifiable=True,
        handler=_handle_adjust_brightness,
        aliases=["brightness_up", "brightness_down", "increase_brightness", "decrease_brightness"],
    ))

    # 53. lock_screen
    registry.register(SpidyTool(
        name="lock_screen",
        description="Lock the Windows desktop session immediately.",
        when_to_use="USE THIS TOOL whenever the user asks to lock the screen, lock the PC, or lock their computer.",
        parameters={},
        required_parameters=[],
        success_criteria="LockWorkStation API called successfully.",
        returns="Dictionary containing 'success', 'verified', and 'message'.",
        failure_semantics="Returns verified=False if screen locking fails.",
        is_verifiable=True,
        handler=_handle_lock_screen,
        aliases=["lock_pc", "lock_workstation", "lock_computer"],
    ))

    # 54. system_power_action
    registry.register(SpidyTool(
        name="system_power_action",
        description="Execute a system power operation: 'sleep', 'restart', or 'shutdown'. Requires explicit permission.",
        when_to_use="USE THIS TOOL whenever the user asks to sleep, put the computer to sleep, restart, or shutdown the computer.",
        parameters={
            "action": {
                "type": "string",
                "description": "Power action to perform: 'sleep', 'restart', or 'shutdown'.",
            }
        },
        required_parameters=["action"],
        success_criteria="Power action dispatched to Windows subsystem.",
        returns="Dictionary containing 'success', 'verified', 'power_state', and 'message'.",
        failure_semantics="Returns verified=False if power action fails or invalid action specified.",
        is_verifiable=True,
        handler=_handle_system_power_action,
        aliases=["power_action", "shutdown_computer", "restart_computer", "sleep_computer"],
    ))

    # 55. list_processes
    registry.register(SpidyTool(
        name="list_processes",
        description="List running operating system processes with PID, executable name, memory usage, and status.",
        when_to_use="USE THIS TOOL whenever the user asks to inspect running processes or view active background processes.",
        parameters={
            "filter": {
                "type": "string",
                "description": "Optional substring filter on process executable name.",
            },
            "limit": {
                "type": "integer",
                "description": "Maximum number of processes to return (default 30).",
            },
        },
        required_parameters=[],
        success_criteria="Running processes enumerated and sorted by memory usage.",
        returns="Dictionary containing 'success', 'verified', 'total_matched', 'processes', and 'message'.",
        failure_semantics="Returns verified=False if process enumeration fails.",
        is_verifiable=True,
        handler=_handle_list_processes,
        aliases=["ps", "tasklist", "get_processes"],
    ))

    # 56. inspect_process
    registry.register(SpidyTool(
        name="inspect_process",
        description="Inspect detailed runtime information for a specific process ID (PID).",
        when_to_use="USE THIS TOOL whenever the user asks for details about a specific process or PID.",
        parameters={
            "pid": {
                "type": "integer",
                "description": "Process ID (PID) to inspect.",
            }
        },
        required_parameters=["pid"],
        success_criteria="Process attributes (name, memory, threads, cmdline, status) queried accurately.",
        returns="Dictionary containing 'success', 'verified', 'pid', 'name', 'executable', 'memory_mb', and 'message'.",
        failure_semantics="Returns verified=False if PID does not exist or access is denied.",
        is_verifiable=True,
        handler=_handle_inspect_process,
        aliases=["inspect_pid", "process_info"],
    ))

    # get_weather
    registry.register(SpidyTool(
        name="get_weather",
        description="Fetch live real-time weather information and forecast for a specific city or current location.",
        when_to_use="USE THIS TOOL whenever the user asks about the weather, temperature, forecast, or climate for any location.",
        parameters={
            "location": {
                "type": "string",
                "description": "City or location name to query weather for (e.g. 'Hyderabad', 'London', 'New York').",
            }
        },
        required_parameters=[],
        success_criteria="Live weather conditions and temperature retrieved.",
        returns="Dictionary containing 'success', 'verified', 'message', 'weather', and status.",
        failure_semantics="Returns verified=False with fallback explanation if network is offline.",
        is_verifiable=True,
        handler=_handle_get_weather,
        aliases=["weather", "fetch_weather", "check_weather"],
    ))

    if include_extensions:
        # 57. set_timer
        registry.register(SpidyTool(
            name="set_timer",
            description="Create an internal asynchronous countdown timer for a specified duration in seconds.",
            when_to_use="USE THIS TOOL whenever the user asks to set a timer, create a countdown, or remind them after a period of time.",
            parameters={
                "duration_seconds": {
                    "type": "integer",
                    "description": "Duration of timer in seconds (e.g. 300 for 5 minutes).",
                },
                "label": {
                    "type": "string",
                    "description": "Optional label or description for the timer.",
                },
            },
            required_parameters=["duration_seconds"],
            success_criteria="Asynchronous timer created and countdown started.",
            returns="Dictionary containing 'success', 'verified', 'timer_id', 'duration_seconds', and 'message'.",
            failure_semantics="Returns verified=False if duration <= 0.",
            is_verifiable=True,
            handler=_handle_set_timer,
            aliases=["timer", "create_timer", "countdown"],
        ))

        # 58. cancel_timer
        registry.register(SpidyTool(
            name="cancel_timer",
            description="Cancel an active countdown timer by timer ID or label.",
            when_to_use="USE THIS TOOL whenever the user asks to cancel or stop an active timer.",
            parameters={
                "timer_id": {
                    "type": "string",
                    "description": "Timer ID or label substring of the timer to cancel.",
                },
            },
            required_parameters=["timer_id"],
            success_criteria="Active timer cancelled successfully.",
            returns="Dictionary containing 'success', 'verified', and 'message'.",
            failure_semantics="Returns verified=False if no active timer matches.",
            is_verifiable=True,
            handler=_handle_cancel_timer,
            aliases=["stop_timer"],
        ))

        # 59. list_timers
        registry.register(SpidyTool(
            name="list_timers",
            description="List all active running countdown timers and their remaining time.",
            when_to_use="USE THIS TOOL whenever the user asks to check active timers or list timers.",
            parameters={},
            required_parameters=[],
            success_criteria="Active timers enumerated.",
            returns="Dictionary containing 'success', 'verified', 'active_timers', and 'count'.",
            failure_semantics="Returns verified=False on error.",
            is_verifiable=True,
            handler=_handle_list_timers,
            aliases=["get_timers", "check_timers"],
        ))

        # 59a. set_alarm
        registry.register(SpidyTool(
            name="set_alarm",
            description="Configure an alarm for a specific target time (e.g. 6 AM, 7:30 PM) and open the Windows Clock Alarm tab.",
            when_to_use="USE THIS TOOL whenever the user asks to set an alarm, wake them up, or configure an alarm.",
            parameters={
                "time_str": {
                    "type": "string",
                    "description": "Target alarm time (e.g. '6 AM', '6:30 AM', '18:00', '7:30 PM').",
                },
                "label": {
                    "type": "string",
                    "description": "Optional label or description for the alarm.",
                },
            },
            required_parameters=["time_str"],
            success_criteria="Alarm configured and scheduled with Windows Clock opened.",
            returns="Dictionary containing 'success', 'verified', 'alarm_id', 'display_time', and 'message'.",
            failure_semantics="Returns verified=False if time format cannot be parsed.",
            is_verifiable=True,
            handler=_handle_set_alarm,
            aliases=["alarm", "create_alarm", "wake_me_up"],
        ))

        # 59b. cancel_alarm
        registry.register(SpidyTool(
            name="cancel_alarm",
            description="Cancel an active scheduled alarm.",
            when_to_use="USE THIS TOOL whenever the user asks to cancel, turn off, or stop an alarm.",
            parameters={
                "alarm_id": {
                    "type": "string",
                    "description": "Optional alarm ID or label to cancel.",
                },
            },
            required_parameters=[],
            success_criteria="Alarm cancelled successfully.",
            returns="Dictionary containing 'success', 'verified', and 'message'.",
            failure_semantics="Returns verified=False if no active alarm matches.",
            is_verifiable=True,
            handler=_handle_cancel_alarm,
            aliases=["stop_alarm", "turn_off_alarm"],
        ))

        # 59c. list_alarms
        registry.register(SpidyTool(
            name="list_alarms",
            description="Check if an alarm is configured, query alarm status, or list all active alarms.",
            when_to_use="USE THIS TOOL whenever the user asks if an alarm is set, whether the alarm was configured, or to list alarms.",
            parameters={},
            required_parameters=[],
            success_criteria="Alarm status verified and enumerated.",
            returns="Dictionary containing 'success', 'verified', 'has_alarm', 'active_alarms', and 'message'.",
            failure_semantics="Returns verified=False on error.",
            is_verifiable=True,
            handler=_handle_list_alarms,
            aliases=["get_alarms", "check_alarm", "is_alarm_set"],
        ))

        # 59d. create_reminder
        registry.register(SpidyTool(
            name="create_reminder",
            description="Create a persistent scheduled reminder with natural language time or relative duration (e.g. 'in 20 minutes', 'tomorrow at 5 PM', 'every evening').",
            when_to_use="USE THIS TOOL whenever the user asks to be reminded of something, schedule a reminder, or set a recurring reminder.",
            parameters={
                "reminder_text": {
                    "type": "string",
                    "description": "What to remind the user about (e.g. 'study DBMS', 'call mom').",
                },
                "time_str": {
                    "type": "string",
                    "description": "When to trigger the reminder (e.g. 'in 20 minutes', 'tomorrow at 5 PM', '7 PM', 'every evening').",
                },
                "recurrence": {
                    "type": "string",
                    "description": "Optional recurrence frequency ('none' or 'daily').",
                    "enum": ["none", "daily"],
                },
            },
            required_parameters=["reminder_text", "time_str"],
            success_criteria="Reminder created, scheduled, and persisted locally to reminders_store.json.",
            returns="Dictionary containing 'success', 'verified', 'reminder_id', 'label', 'display_time', and 'message'.",
            failure_semantics="Returns verified=False if time format cannot be parsed.",
            is_verifiable=True,
            handler=_handle_create_reminder,
            aliases=["reminder", "set_reminder", "remind_me"],
        ))

        # 59e. cancel_reminder
        registry.register(SpidyTool(
            name="cancel_reminder",
            description="Cancel an active scheduled reminder by ID, label keyword, or the soonest reminder.",
            when_to_use="USE THIS TOOL whenever the user asks to cancel, remove, or delete a reminder.",
            parameters={
                "reminder_id": {
                    "type": "string",
                    "description": "Optional reminder ID or label keyword to cancel.",
                },
            },
            required_parameters=[],
            success_criteria="Reminder cancelled and removed from active schedule.",
            returns="Dictionary containing 'success', 'verified', and 'message'.",
            failure_semantics="Returns verified=False if no active reminder matches.",
            is_verifiable=True,
            handler=_handle_cancel_reminder,
            aliases=["stop_reminder", "delete_reminder", "remove_reminder"],
        ))

        # 59f. list_reminders
        registry.register(SpidyTool(
            name="list_reminders",
            description="Check if any reminders are configured, list all active reminders, and view their scheduled trigger times.",
            when_to_use="USE THIS TOOL whenever the user asks what reminders they have, whether a reminder is set, or to list reminders.",
            parameters={},
            required_parameters=[],
            success_criteria="Active reminders enumerated and reported.",
            returns="Dictionary containing 'success', 'verified', 'has_reminders', 'active_reminders', and 'message'.",
            failure_semantics="Returns verified=False on error.",
            is_verifiable=True,
            handler=_handle_list_reminders,
            aliases=["get_reminders", "check_reminders", "show_reminders"],
        ))

        # 60. check_camera_vision
        registry.register(SpidyTool(
            name="check_camera_vision",
            description="Inspect camera state, verify whether the user is present in front of the camera, and detect user gaze and gestures.",
            when_to_use="USE THIS TOOL whenever the user asks if you can see them, asks about the camera, or checks visual presence.",
            parameters={},
            required_parameters=[],
            success_criteria="Camera vision capability status retrieved.",
            returns="Dictionary containing 'success', 'state', 'user_present', 'presence_state', 'face_x', 'face_y', and 'last_gesture'.",
            failure_semantics="Returns verified=False on error.",
            is_verifiable=True,
            handler=_handle_check_camera_vision,
            aliases=["camera_status", "check_camera", "can_you_see_me", "see_user"],
        ))

        # 61. camera_start
        registry.register(SpidyTool(
            name="camera_start",
            description="Explicitly activate the local webcam session for visual tracking and perception. Camera is OFF by default.",
            when_to_use="USE THIS TOOL ONLY when the user explicitly requests to turn on the camera, look at them, or activate the webcam.",
            parameters={
                "reason": {"type": "string", "description": "Reason for activation", "default": "user_command"},
                "duration_seconds": {"type": "number", "description": "Session duration before auto-stop", "default": 30.0},
            },
            required_parameters=[],
            success_criteria="Camera session activated.",
            returns="Dictionary containing 'success', 'verified', 'state', 'lifecycle_state', and 'message'.",
            failure_semantics="Returns verified=False on device acquisition error.",
            is_verifiable=True,
            handler=_handle_camera_start,
            aliases=["turn_on_camera", "start_camera", "enable_camera", "look_at_me", "use_camera", "use_webcam"],
        ))

        # 62. camera_stop
        registry.register(SpidyTool(
            name="camera_stop",
            description="Explicitly deactivate the local webcam, terminate capture thread, release hardware, and return to CAMERA_OFF.",
            when_to_use="USE THIS TOOL whenever the user asks to turn off the camera, stop the camera, or disable webcam.",
            parameters={
                "reason": {"type": "string", "description": "Reason for deactivation", "default": "user_command"},
            },
            required_parameters=[],
            success_criteria="Camera stopped and device released.",
            returns="Dictionary containing 'success', 'verified', 'state', 'lifecycle_state', and 'message'.",
            failure_semantics="Returns verified=False on error.",
            is_verifiable=True,
            handler=_handle_camera_stop,
            aliases=["turn_off_camera", "stop_camera", "disable_camera", "close_camera"],
        ))

        # 63. camera_capture
        registry.register(SpidyTool(
            name="camera_capture",
            description="Explicitly capture a single photo or frame from the webcam with immediate hardware release.",
            when_to_use="USE THIS TOOL when the user asks to capture a photo or frame from the webcam.",
            parameters={},
            required_parameters=[],
            success_criteria="Single frame captured and camera released.",
            returns="Dictionary containing 'success', 'resolution', and 'message'.",
            failure_semantics="Returns verified=False on capture failure.",
            is_verifiable=True,
            handler=_handle_camera_capture,
            aliases=["capture_camera", "take_webcam_photo", "webcam_snapshot"],
        ))

        # 64. camera_analyze
        registry.register(SpidyTool(
            name="camera_analyze",
            description="Perform one-off visual perception analysis of what the webcam sees with automatic hardware release.",
            when_to_use="USE THIS TOOL when the user explicitly asks to analyze what the camera sees or inspect what the webcam sees.",
            parameters={},
            required_parameters=[],
            success_criteria="Vision analysis complete and camera released.",
            returns="Dictionary containing 'success', 'user_present', 'face_x', 'face_y', and 'message'.",
            failure_semantics="Returns verified=False on error.",
            is_verifiable=True,
            handler=_handle_camera_analyze,
            aliases=["analyze_camera", "analyze_webcam"],
        ))

        # 65. snap_window
        registry.register(SpidyTool(
            name="snap_window",
            description="Snap a window to the left half, right half, or center of the desktop.",
            when_to_use="USE THIS TOOL when the user asks to snap, dock, or position a window to the left, right, or center.",
            parameters={
                "target": {"type": "string", "description": "Window title or application name to snap."},
                "direction": {"type": "string", "description": "Snap direction: 'left', 'right', or 'center'."},
            },
            required_parameters=["target"],
            success_criteria="Window moved and resized to target desktop area.",
            returns="Dictionary containing 'success' and 'message'.",
            failure_semantics="Returns verified=False if window not found.",
            is_verifiable=True,
            handler=_handle_snap_window,
            aliases=["dock_window", "tile_window"],
        ))

        # 66. close_window
        registry.register(SpidyTool(
            name="close_window",
            description="Gracefully close a window on the desktop using standard window close event.",
            when_to_use="USE THIS TOOL when the user asks to close, dismiss, or exit a specific window.",
            parameters={
                "target": {"type": "string", "description": "Window title or application name to close."},
            },
            required_parameters=["target"],
            success_criteria="Close message sent to target window.",
            returns="Dictionary containing 'success' and 'message'.",
            failure_semantics="Returns verified=False if window not found.",
            is_verifiable=True,
            handler=_handle_close_window,
            aliases=["exit_window", "dismiss_window"],
        ))

        # 67. manage_window_action
        registry.register(SpidyTool(
            name="manage_window_action",
            description="Execute window control operation: focus, minimize, maximize, restore, snap_left, snap_right, center, close.",
            when_to_use="USE THIS TOOL for general window management and layout adjustments.",
            parameters={
                "target": {"type": "string", "description": "Window title or application name."},
                "action": {"type": "string", "description": "Action: 'focus', 'minimize', 'maximize', 'restore', 'snap_left', 'snap_right', 'center', 'close'."},
            },
            required_parameters=["target", "action"],
            success_criteria="Window state modified successfully.",
            returns="Dictionary containing 'success' and 'message'.",
            failure_semantics="Returns verified=False on error.",
            is_verifiable=True,
            handler=_handle_manage_window_action,
            aliases=["control_window"],
        ))

        # 68. discover_application
        registry.register(SpidyTool(
            name="discover_application",
            description="Discover installed path or execution vector for a desktop application via Registry, Start Menu, or PATH.",
            when_to_use="USE THIS TOOL to find where an application is installed or verify if an app exists.",
            parameters={
                "query": {"type": "string", "description": "Application name or query."},
            },
            required_parameters=["query"],
            success_criteria="Application path resolved.",
            returns="Dictionary containing 'success', 'path', and 'message'.",
            failure_semantics="Returns verified=False if app not found.",
            is_verifiable=True,
            handler=_handle_discover_application,
            aliases=["find_app", "lookup_application"],
        ))

        # 69. task_status_summary
        registry.register(SpidyTool(
            name="task_status_summary",
            description="Get real-time conversational status summary of running background tasks.",
            when_to_use="USE THIS TOOL when the user asks 'What are you doing?', 'How is the task going?', or requests task progress.",
            parameters={},
            required_parameters=[],
            success_criteria="Status summary retrieved.",
            returns="Dictionary containing 'summary', 'active_count', and 'tasks'.",
            failure_semantics="Returns verified=False on error.",
            is_verifiable=True,
            handler=_handle_task_status_summary,
            aliases=["get_task_status", "check_tasks", "what_are_you_doing"],
        ))

        # 70. task_cancel
        registry.register(SpidyTool(
            name="task_cancel",
            description="Cancel a running task by ID, keyword, or cancel all active tasks.",
            when_to_use="USE THIS TOOL when the user asks to cancel, abort, or stop a specific or active background task.",
            parameters={
                "target": {"type": "string", "description": "Task ID, keyword, or 'all' to cancel all tasks."},
            },
            required_parameters=[],
            success_criteria="Tasks cancelled.",
            returns="Dictionary containing 'success', 'cancelled_count', and 'cancelled_tasks'.",
            failure_semantics="Returns verified=False on error.",
            is_verifiable=True,
            handler=_handle_task_cancel,
            aliases=["cancel_task", "abort_task", "stop_task"],
        ))

        # 71. task_list
        registry.register(SpidyTool(
            name="task_list",
            description="List all tracked tasks with status, progress, and runtime.",
            when_to_use="USE THIS TOOL to view the full queue of current and recent tasks.",
            parameters={},
            required_parameters=[],
            success_criteria="Task list retrieved.",
            returns="Dictionary containing 'active_count', 'total_count', and 'active_tasks'.",
            failure_semantics="Returns verified=False on error.",
            is_verifiable=True,
            handler=_handle_task_list,
            aliases=["list_tasks", "show_tasks"],
        ))

        # 72. browser_navigate
        registry.register(SpidyTool(
            name="browser_navigate",
            description="Navigate the active browser to a specific URL and verify page load.",
            when_to_use="USE THIS TOOL to go to a web page or URL in the browser agent.",
            parameters={"url": {"type": "string", "description": "Destination URL"}},
            required_parameters=["url"],
            success_criteria="Page loaded with verified URL and title.",
            returns="Dictionary with 'success', 'title', 'url', 'verified'.",
            failure_semantics="Returns verified=False on navigation error.",
            is_verifiable=True,
            handler=_handle_browser_navigate,
            aliases=["navigate_to", "go_to_url"],
        ))

        # 73. browser_inspect_elements
        registry.register(SpidyTool(
            name="browser_inspect_elements",
            description="Inspect interactive elements (buttons, inputs, links, forms) on the current browser page.",
            when_to_use="USE THIS TOOL to observe available buttons and form controls before clicking or typing.",
            parameters={"max_elements": {"type": "integer", "description": "Maximum elements to inspect (default 40)"}},
            required_parameters=[],
            success_criteria="Page elements enumerated with valid selectors.",
            returns="Dictionary containing 'elements', 'element_count', and page metadata.",
            failure_semantics="Returns verified=False on error.",
            is_verifiable=True,
            handler=_handle_browser_inspect_elements,
            aliases=["inspect_web_elements", "get_page_controls"],
        ))

        # 74. browser_click_element
        registry.register(SpidyTool(
            name="browser_click_element",
            description="Click a button, link, or interactive control on the active web page.",
            when_to_use="USE THIS TOOL to click on web elements identified by selector or button text.",
            parameters={"target": {"type": "string", "description": "CSS selector or visible text of element"}},
            required_parameters=["target"],
            success_criteria="Element clicked and verified.",
            returns="Dictionary with 'success', 'current_url', 'current_title', 'verified'.",
            failure_semantics="Returns verified=False if element not found.",
            is_verifiable=True,
            handler=_handle_browser_click_element,
            aliases=["click_web_element", "web_click"],
        ))

        # 75. browser_type_text
        registry.register(SpidyTool(
            name="browser_type_text",
            description="Fill or type text into a web input field or search box.",
            when_to_use="USE THIS TOOL to fill out web forms or search inputs.",
            parameters={
                "target": {"type": "string", "description": "Input selector, name, or placeholder"},
                "text": {"type": "string", "description": "Text to type"},
                "submit": {"type": "boolean", "description": "Whether to press Enter after typing"},
            },
            required_parameters=["target", "text"],
            success_criteria="Text successfully typed into input field.",
            returns="Dictionary with 'success', 'target', 'text_entered', 'verified'.",
            failure_semantics="Returns verified=False if input field not found.",
            is_verifiable=True,
            handler=_handle_browser_type_text,
            aliases=["type_web_input", "fill_web_form"],
        ))

        # 76. browser_scroll
        registry.register(SpidyTool(
            name="browser_scroll",
            description="Scroll the active browser page up or down.",
            when_to_use="USE THIS TOOL when you need to scroll down to view more content on a web page.",
            parameters={
                "direction": {"type": "string", "enum": ["up", "down"], "description": "Scroll direction"},
                "amount": {"type": "integer", "description": "Scroll pixels (default 500)"},
            },
            required_parameters=[],
            success_criteria="Page scrolled.",
            returns="Dictionary with 'success', 'direction', 'amount', 'verified'.",
            failure_semantics="Returns verified=False on error.",
            is_verifiable=True,
            handler=_handle_browser_scroll,
            aliases=["scroll_web_page"],
        ))

        # 77. browser_verify_state
        registry.register(SpidyTool(
            name="browser_verify_state",
            description="Assert and verify that the web page matches expected conditions with runtime evidence.",
            when_to_use="USE THIS TOOL to verify that a web task has actually succeeded (e.g. expected page reached).",
            parameters={
                "expected_url": {"type": "string", "description": "Expected URL substring"},
                "expected_title": {"type": "string", "description": "Expected title substring"},
                "expected_text": {"type": "string", "description": "Expected text in page"},
            },
            required_parameters=[],
            success_criteria="Page matches expected criteria with evidence.",
            returns="Dictionary with 'success', 'verified', 'evidence'.",
            failure_semantics="Returns verified=False with discrepancy evidence if mismatch.",
            is_verifiable=True,
            handler=_handle_browser_verify_state,
            aliases=["verify_web_state"],
        ))

        # 78. ui_inspect_window
        registry.register(SpidyTool(
            name="ui_inspect_window",
            description="Inspect native Windows UI controls (buttons, inputs, tabs) via UI Automation.",
            when_to_use="USE THIS TOOL to discover controls in an active Windows application.",
            parameters={"target_window": {"type": "string", "description": "Optional window title"}},
            required_parameters=[],
            success_criteria="Window controls enumerated via UI Automation.",
            returns="Dictionary containing 'elements', 'element_count', and window metadata.",
            failure_semantics="Returns verified=False if window not found.",
            is_verifiable=True,
            handler=_handle_ui_inspect_window,
            aliases=["inspect_ui_controls", "get_window_controls"],
        ))

        # 78b. get_desktop_context
        registry.register(SpidyTool(
            name="get_desktop_context",
            description="Capture a unified, freshness-aware snapshot of the active Windows desktop (HWND, PID, bounds, DPI, and optional UIA/OCR/screenshot).",
            when_to_use="USE THIS TOOL when you need structured, timestamped desktop context before planning or verifying a desktop action.",
            parameters={
                "include_uia": {"type": "boolean", "description": "Also inspect UI Automation controls (default False)"},
                "include_screenshot": {"type": "boolean", "description": "Also capture screenshot bytes/metadata (default False)"},
                "include_ocr": {"type": "boolean", "description": "Also run OCR bounding-box extraction (default False)"},
                "max_uia_elements": {"type": "integer", "description": "Max UIA elements if include_uia=True (default 50)"},
                "target_window": {"type": "string", "description": "Optional target window title for UIA inspection"},
            },
            required_parameters=[],
            success_criteria="Desktop context snapshot captured with timestamp and foreground window identity.",
            returns="Dictionary containing 'success', 'verified', and 'context'.",
            failure_semantics="Returns partial context with collection_errors when foreground window is unavailable.",
            is_verifiable=True,
            handler=_handle_get_desktop_context,
            aliases=["desktop_context", "inspect_desktop_context"],
        ))

        # 78c. hybrid_inspect_target
        registry.register(SpidyTool(
            name="hybrid_inspect_target",
            description="Inspect the active browser page, native UIA controls, or OCR regions using automatic strategy selection.",
            when_to_use="USE THIS TOOL to inspect UI targets across browser or desktop applications cleanly.",
            parameters={
                "target": {"type": "string", "description": "Optional target name or selector"},
                "include_uia": {"type": "boolean", "description": "Inspect UIA controls (default True)"},
                "include_ocr": {"type": "boolean", "description": "Include OCR regions (default False)"},
                "browser_hint": {"type": "boolean", "description": "Optional hint forcing or excluding browser routing"},
                "target_window": {"type": "string", "description": "Optional target window title"},
            },
            required_parameters=[],
            success_criteria="Target elements inspected with verified strategy metadata.",
            returns="Serializable HybridActionResult dictionary.",
            failure_semantics="Returns verified=False if inspection failed or was cancelled.",
            is_verifiable=True,
            handler=_handle_hybrid_inspect_target,
        ))

        # 78d. hybrid_click_target
        registry.register(SpidyTool(
            name="hybrid_click_target",
            description="Click a target using Playwright, Windows UIA, OCR fallback, or validated coordinates.",
            when_to_use="USE THIS TOOL for reliable, strategy-selected clicking with safety and freshness checks.",
            parameters={
                "target": {"type": "string", "description": "Target element name, text, or selector"},
                "x": {"type": "integer", "description": "Optional screen X coordinate"},
                "y": {"type": "integer", "description": "Optional screen Y coordinate"},
                "button": {"type": "string", "description": "Mouse button (left/right/middle)"},
                "clicks": {"type": "integer", "description": "Click count (default 1)"},
                "target_window": {"type": "string", "description": "Optional target window title"},
                "browser_hint": {"type": "boolean", "description": "Optional browser routing hint"},
            },
            required_parameters=[],
            success_criteria="Target clicked and verified.",
            returns="Serializable HybridActionResult dictionary.",
            failure_semantics="Returns verified=False if target is ambiguous, stale, or requires permission.",
            is_verifiable=True,
            handler=_handle_hybrid_click_target,
        ))

        # 78e. hybrid_type_target
        registry.register(SpidyTool(
            name="hybrid_type_target",
            description="Type text into a browser or native Windows control using strategy selection.",
            when_to_use="USE THIS TOOL to enter text reliably via Playwright or UIA.",
            parameters={
                "target": {"type": "string", "description": "Target input field name, placeholder, or selector"},
                "text": {"type": "string", "description": "Text to enter"},
                "press_enter": {"type": "boolean", "description": "Press Enter after typing (default False)"},
                "target_window": {"type": "string", "description": "Optional target window title"},
                "browser_hint": {"type": "boolean", "description": "Optional browser routing hint"},
                "allow_raw_input": {"type": "boolean", "description": "Allow controlled raw keyboard fallback"},
            },
            required_parameters=["text"],
            success_criteria="Text entered and verified.",
            returns="Serializable HybridActionResult dictionary.",
            failure_semantics="Returns verified=False if target is ambiguous or unverified.",
            is_verifiable=True,
            handler=_handle_hybrid_type_target,
        ))

        # 78f. hybrid_scroll_target
        registry.register(SpidyTool(
            name="hybrid_scroll_target",
            description="Scroll the active browser page or desktop window safely.",
            when_to_use="USE THIS TOOL to scroll content in the active browser or window.",
            parameters={
                "direction": {"type": "string", "description": "up or down"},
                "amount": {"type": "integer", "description": "Scroll units (default 3)"},
                "x": {"type": "integer", "description": "Optional screen X coordinate"},
                "y": {"type": "integer", "description": "Optional screen Y coordinate"},
                "browser_hint": {"type": "boolean", "description": "Optional browser routing hint"},
            },
            required_parameters=[],
            success_criteria="Scroll executed and verified.",
            returns="Serializable HybridActionResult dictionary.",
            failure_semantics="Returns verified=False if context is invalid or scroll fails.",
            is_verifiable=True,
            handler=_handle_hybrid_scroll_target,
        ))

        # 79. ui_click_element
        registry.register(SpidyTool(
            name="ui_click_element",
            description="Click a native Windows UI control (button, tab, checkbox) by name or automation ID.",
            when_to_use="USE THIS TOOL to click a specific button or control in a Windows application.",
            parameters={
                "name_or_id": {"type": "string", "description": "Control name or automation ID"},
                "target_window": {"type": "string", "description": "Optional window title"},
            },
            required_parameters=["name_or_id"],
            success_criteria="Control located and invoked.",
            returns="Dictionary with 'success', 'element_name', 'coordinates', 'verified'.",
            failure_semantics="Returns verified=False if control not found.",
            is_verifiable=True,
            handler=_handle_ui_click_element,
            aliases=["click_ui_control"],
        ))

        # 80. ui_type_into_element
        registry.register(SpidyTool(
            name="ui_type_into_element",
            description="Focus and type text into a native Windows input/edit control via UI Automation.",
            when_to_use="USE THIS TOOL to enter text into a Windows application input box.",
            parameters={
                "name_or_id": {"type": "string", "description": "Control name or automation ID"},
                "text": {"type": "string", "description": "Text to enter"},
                "press_enter": {"type": "boolean", "description": "Whether to press Enter after typing"},
                "target_window": {"type": "string", "description": "Optional window title"},
            },
            required_parameters=["name_or_id", "text"],
            success_criteria="Text entered into Windows control.",
            returns="Dictionary with 'success', 'element', 'text_entered', 'verified'.",
            failure_semantics="Returns verified=False if control not found.",
            is_verifiable=True,
            handler=_handle_ui_type_into_element,
            aliases=["type_ui_control"],
        ))

        # 81. play_youtube
        registry.register(SpidyTool(
            name="play_youtube",
            description="Automate YouTube to search, select, navigate to, and play a target video or song with physical playback verification.",
            when_to_use="USE THIS TOOL whenever the user asks to play a song, video, artist, or music on YouTube or browser (e.g. 'play lofi', 'play something on youtube').",
            parameters={
                "query": {"type": "string", "description": "Song title, artist, topic, or search query to play on YouTube."},
            },
            required_parameters=["query"],
            success_criteria="Browser navigates to YouTube, selects video, and verifies HTML5 <video> currentTime > 0 and paused === false.",
            returns="Dictionary with 'success', 'verified', 'title', 'url', and 'evidence'.",
            failure_semantics="Returns verified=False if no video found or playback could not be verified.",
            is_verifiable=True,
            handler=_handle_play_youtube,
            aliases=["youtube_play", "play_song", "play_video"],
        ))

        # 82. media_control
        registry.register(SpidyTool(
            name="media_control",
            description="Control media playback (pause, resume/play, stop, next track, previous track) for browser video or desktop media players (Spotify, etc.).",
            when_to_use="USE THIS TOOL whenever the user asks to pause music, resume playback, skip to next song, previous song, or stop music.",
            parameters={
                "action": {
                    "type": "string",
                    "description": "Media action to perform: 'pause', 'play', 'toggle', 'next', 'previous', or 'stop'.",
                    "enum": ["pause", "play", "toggle", "next", "previous", "stop"],
                },
            },
            required_parameters=["action"],
            success_criteria="Playback transport action dispatched to browser video or Windows media session.",
            returns="Dictionary with 'success', 'verified', 'action', and 'message'.",
            failure_semantics="Returns verified=False if media action fails.",
            is_verifiable=True,
            handler=_handle_media_control,
            aliases=["playback_control", "music_control", "pause_music", "resume_music"],
        ))

        # 83. launch_app
        registry.register(SpidyTool(
            name="launch_app",
            description="Dynamically discover and launch any desktop application installed on Windows by natural name or path.",
            when_to_use="USE THIS TOOL whenever the user asks to open or launch an application (e.g. 'open Spotify', 'open Discord', 'open VS Code', 'open Calculator').",
            parameters={
                "app_name": {"type": "string", "description": "Natural name of the desktop application (e.g. 'Spotify', 'Discord', 'Chrome', 'Notepad', 'Calculator')."},
            },
            required_parameters=["app_name"],
            success_criteria="Target application resolved via Windows App Paths/Start Menu and process/window launched.",
            returns="Dictionary with 'success', 'verified', 'app_name', 'resolved_path', and 'message'.",
            failure_semantics="Returns verified=False if application cannot be resolved or launched.",
            is_verifiable=True,
            handler=_handle_launch_app,
            aliases=["run_app", "start_app", "open_desktop_app"],
        ))

        # 84. manage_window
        registry.register(SpidyTool(
            name="manage_window",
            description="Manage desktop window states: minimize, maximize, restore, close, or focus/switch to a window.",
            when_to_use="USE THIS TOOL whenever the user asks to minimize a window, maximize a window, close a window, or bring a window to focus.",
            parameters={
                "action": {
                    "type": "string",
                    "description": "Window action: 'minimize', 'maximize', 'restore', 'close', or 'focus'.",
                    "enum": ["minimize", "maximize", "restore", "close", "focus"],
                },
                "target_window": {
                    "type": "string",
                    "description": "Optional window title or substring (e.g. 'Chrome', 'Notepad'). If omitted, targets the active foreground window.",
                },
            },
            required_parameters=["action"],
            success_criteria="Window state changed according to action.",
            returns="Dictionary with 'success', 'verified', 'action', 'hwnd', and 'message'.",
            failure_semantics="Returns verified=False if target window not found.",
            is_verifiable=True,
            handler=_handle_manage_window,
            aliases=["window_control", "minimize_window", "maximize_window", "close_window"],
        ))

        # 85. locate_files
        registry.register(SpidyTool(
            name="locate_files",
            description="Search local file system to find files matching a name or pattern.",
            when_to_use="USE THIS TOOL whenever the user asks to find, search for, or locate files on their computer.",
            parameters={
                "pattern": {"type": "string", "description": "File name substring or extension to locate (e.g. 'budget.xlsx', 'report', '.pdf')."},
                "search_dir": {"type": "string", "description": "Optional directory to search in. Defaults to user profile / home directory."},
                "max_results": {"type": "integer", "description": "Maximum number of files to return (default 10)."},
            },
            required_parameters=["pattern"],
            success_criteria="File search traversed and matching file paths returned.",
            returns="Dictionary with 'success', 'verified', 'pattern', 'matches', 'count', and 'message'.",
            failure_semantics="Returns verified=False if search errors.",
            is_verifiable=True,
            handler=_handle_locate_files,
            aliases=["find_files", "search_files"],
        ))

        # 86. start_awake_session
        registry.register(SpidyTool(
            name="start_awake_session",
            description="Prevent Windows from sleeping or turning off the screen for a timed duration or indefinitely using Win32 thread execution states.",
            when_to_use="USE THIS TOOL whenever the user asks to keep the computer/laptop awake, prevent sleep, stay awake, or start an insomnia session.",
            parameters={
                "duration_minutes": {
                    "type": "integer",
                    "description": "Optional session duration in minutes (e.g. 15, 30, 60). Omit or set to null for indefinite awake session.",
                },
                "reason": {
                    "type": "string",
                    "description": "Reason for keeping the system awake (e.g. 'Long download', 'Presentation', 'User request').",
                },
                "keep_display": {
                    "type": "boolean",
                    "description": "Whether to also prevent the display/screen from turning off (default true).",
                },
            },
            required_parameters=[],
            success_criteria="Windows execution state set with ES_SYSTEM_REQUIRED and countdown monitor active.",
            returns="Dictionary with 'success', 'verified', 'session_id', 'duration_minutes', and 'message'.",
            failure_semantics="Returns verified=False if battery floor prohibits session or Win32 call fails.",
            is_verifiable=True,
            handler=_handle_start_awake_session,
            aliases=["keep_awake", "insomnia", "prevent_sleep", "stay_awake"],
        ))

        # 87. end_awake_session
        registry.register(SpidyTool(
            name="end_awake_session",
            description="End active awake session and restore default Windows power and sleep policies immediately.",
            when_to_use="USE THIS TOOL whenever the user asks to stop keeping the computer awake, allow sleep, cancel insomnia, or resume normal power saving.",
            parameters={},
            required_parameters=[],
            success_criteria="Windows execution state cleared to ES_CONTINUOUS and session journal cleared.",
            returns="Dictionary with 'success', 'verified', and 'message'.",
            failure_semantics="Returns verified=False if teardown fails.",
            is_verifiable=True,
            handler=_handle_end_awake_session,
            aliases=["stop_awake", "cancel_awake", "stop_insomnia", "allow_sleep"],
        ))

        # 88. extend_awake_session
        registry.register(SpidyTool(
            name="extend_awake_session",
            description="Extend the duration of an active awake session by a number of minutes.",
            when_to_use="USE THIS TOOL whenever the user asks to extend, lengthen, or add more time to the current awake session.",
            parameters={
                "additional_minutes": {
                    "type": "integer",
                    "description": "Minutes to add to the current session (default 30).",
                },
            },
            required_parameters=[],
            success_criteria="Active awake session expiration timestamp updated and verified.",
            returns="Dictionary with 'success', 'verified', 'remaining_minutes', and 'message'.",
            failure_semantics="Returns verified=False if no active session exists.",
            is_verifiable=True,
            handler=_handle_extend_awake_session,
            aliases=["extend_insomnia", "add_awake_time"],
        ))

        # 89. get_awake_session_status
        registry.register(SpidyTool(
            name="get_awake_session_status",
            description="Query the current state of awake/insomnia session, remaining time, battery level, and frozen processes.",
            when_to_use="USE THIS TOOL whenever the user asks if the laptop is staying awake, asks for insomnia status, or checks sleep prevention state.",
            parameters={},
            required_parameters=[],
            success_criteria="Awake session status, remaining time, and battery state returned.",
            returns="Dictionary with 'success', 'verified', 'is_active', 'remaining_seconds', 'battery', and 'message'.",
            failure_semantics="Returns verified=False if query fails.",
            is_verifiable=True,
            handler=_handle_get_awake_session_status,
            aliases=["awake_status", "insomnia_status", "check_sleep_guard"],
        ))

        # 90. freeze_background_apps
        registry.register(SpidyTool(
            name="freeze_background_apps",
            description="Suspend non-essential background processes using Win32 NtSuspendProcess to maximize battery life while awake.",
            when_to_use="USE THIS TOOL whenever the user asks to freeze background apps, throttle idle software, or maximize battery while keeping laptop awake.",
            parameters={},
            required_parameters=[],
            success_criteria="Non-essential user processes suspended while preserving SPIDY, IDEs, and critical apps.",
            returns="Dictionary with 'success', 'verified', 'suspended_count', 'suspended_apps', and 'message'.",
            failure_semantics="Returns verified=False if suspension encounters system errors.",
            is_verifiable=True,
            handler=_handle_freeze_background_apps,
            aliases=["suspend_background_apps", "freeze_apps"],
        ))

        # 91. resume_background_apps
        registry.register(SpidyTool(
            name="resume_background_apps",
            description="Resume all previously suspended background processes using Win32 NtResumeProcess.",
            when_to_use="USE THIS TOOL whenever the user asks to resume, unfreeze, or wake up suspended background apps.",
            parameters={},
            required_parameters=[],
            success_criteria="All previously suspended processes resumed and verified.",
            returns="Dictionary with 'success', 'verified', 'resumed_count', 'resumed_apps', and 'message'.",
            failure_semantics="Returns verified=False if process resumption encounters system errors.",
            is_verifiable=True,
            handler=_handle_resume_background_apps,
            aliases=["unfreeze_background_apps", "resume_apps"],
        ))

        # 92. skip_youtube_ad
        registry.register(SpidyTool(
            name="skip_youtube_ad",
            description="Inspect active YouTube video in browser via Playwright DOM / Windows UI Automation and click the Skip Ad button if skippable.",
            when_to_use="USE THIS TOOL whenever the user asks to skip ad, skip the advertisement, skip commercial, or skip it while a video/ad is playing.",
            parameters={},
            required_parameters=[],
            success_criteria="Ad skipped or verified whether ad is skippable or no ad is playing.",
            returns="Dictionary with 'success', 'verified', 'skipped', and 'message'.",
            failure_semantics="Returns verified=False if YouTube window not found or action fails.",
            is_verifiable=True,
            handler=_handle_skip_youtube_ad,
            aliases=["skip_ad", "skip_advertisement"],
        ))

        # 93. close_tab
        registry.register(SpidyTool(
            name="close_tab",
            description="Close the active browser tab in Google Chrome or Microsoft Edge using Ctrl+W.",
            when_to_use="USE THIS TOOL whenever the user asks to close the current tab, close this tab, or close the active tab in browser.",
            parameters={},
            required_parameters=[],
            success_criteria="Ctrl+W sent to the active browser window.",
            returns="Dictionary with 'success', 'verified', and 'message'.",
            failure_semantics="Returns verified=False if browser window cannot be found or focused.",
            is_verifiable=True,
            handler=_handle_close_tab,
            aliases=["close_current_tab", "close_browser_tab"],
        ))

        # 94. new_tab
        registry.register(SpidyTool(
            name="new_tab",
            description="Open a new tab in the existing browser window.",
            when_to_use="USE THIS TOOL whenever the user asks to open a new tab, open another tab, or launch a URL in a new tab.",
            parameters={
                "url": {"type": "string", "description": "URL to open in the new tab. Defaults to chrome://newtab."}
            },
            required_parameters=[],
            success_criteria="New tab opened in the existing browser window.",
            returns="Dictionary with 'success', 'verified', and 'message'.",
            failure_semantics="Returns verified=False if browser cannot be launched.",
            is_verifiable=True,
            handler=_handle_new_tab,
            aliases=["open_new_tab", "open_tab"],
        ))

        # 95. get_awake_session_recovery_warnings
        registry.register(SpidyTool(
            name="get_awake_session_recovery_warnings",
            description="Inspect Insomnia sleep guard journals for unclosed sessions, crash recovery warnings, or orphaned frozen processes.",
            when_to_use="USE THIS TOOL whenever the user asks about insomnia recovery warnings, crash recovery status, or unclosed sleep guard sessions.",
            parameters={},
            required_parameters=[],
            success_criteria="Recovery warnings and dirty session journal state inspected.",
            returns="Dictionary with 'success', 'verified', 'has_warnings', 'warnings', and 'message'.",
            failure_semantics="Returns verified=False if query fails.",
            is_verifiable=True,
            handler=_handle_get_awake_session_recovery_warnings,
            aliases=["awake_recovery_warnings", "insomnia_recovery_warnings"],
        ))

        # 96. mouse_double_click
        registry.register(SpidyTool(
            name="mouse_double_click",
            description="Double-click the mouse at specified screen coordinates or the current cursor position.",
            when_to_use="USE THIS TOOL whenever the user asks to double-click an icon, file, or screen coordinate.",
            parameters={
                "x": {"type": "integer", "description": "Optional X screen coordinate"},
                "y": {"type": "integer", "description": "Optional Y screen coordinate"},
                "button": {"type": "string", "description": "Mouse button ('left', 'right', 'middle')", "enum": ["left", "right", "middle"]},
            },
            required_parameters=[],
            success_criteria="Double-click dispatched within valid virtual screen bounds.",
            returns="Dictionary with 'success', 'verified', 'position', and 'message'.",
            failure_semantics="Returns verified=False if coordinates are out of virtual screen bounds.",
            is_verifiable=True,
            handler=_handle_mouse_double_click,
            aliases=["double_click"],
        ))

        # 97. mouse_right_click
        registry.register(SpidyTool(
            name="mouse_right_click",
            description="Right-click the mouse at specified screen coordinates or the current cursor position to open a context menu.",
            when_to_use="USE THIS TOOL whenever the user asks to right-click or open the context menu.",
            parameters={
                "x": {"type": "integer", "description": "Optional X screen coordinate"},
                "y": {"type": "integer", "description": "Optional Y screen coordinate"},
            },
            required_parameters=[],
            success_criteria="Right-click dispatched within valid virtual screen bounds.",
            returns="Dictionary with 'success', 'verified', 'position', and 'message'.",
            failure_semantics="Returns verified=False if coordinates are out of virtual screen bounds.",
            is_verifiable=True,
            handler=_handle_mouse_right_click,
            aliases=["right_click", "context_click"],
        ))

        # 98. mouse_drag
        registry.register(SpidyTool(
            name="mouse_drag",
            description="Drag the mouse from start coordinates (or current cursor) to destination coordinates.",
            when_to_use="USE THIS TOOL whenever the user asks to drag and drop or drag the mouse across the screen.",
            parameters={
                "end_x": {"type": "integer", "description": "Destination X coordinate"},
                "end_y": {"type": "integer", "description": "Destination Y coordinate"},
                "start_x": {"type": "integer", "description": "Optional starting X coordinate"},
                "start_y": {"type": "integer", "description": "Optional starting Y coordinate"},
                "duration": {"type": "number", "description": "Drag duration in seconds (default 0.3)"},
            },
            required_parameters=["end_x", "end_y"],
            success_criteria="Mouse dragged smoothly to destination within virtual screen bounds.",
            returns="Dictionary with 'success', 'verified', 'from', 'to', and 'message'.",
            failure_semantics="Returns verified=False if coordinates are out of virtual screen bounds.",
            is_verifiable=True,
            handler=_handle_mouse_drag,
            aliases=["drag_mouse"],
        ))

        # 99. get_user_location
        registry.register(SpidyTool(
            name="get_user_location",
            description="Determine the user's current geographical location (city, state, country) using Windows Location Services or verified IP geolocation with explicit confidence labeling.",
            when_to_use="USE THIS TOOL whenever the user asks 'Where am I?', 'What is my current location?', 'Which city or state am I in?', or asks for their geographical location.",
            parameters={
                "force_refresh": {"type": "boolean", "description": "Force a fresh location check instead of cached result."}
            },
            required_parameters=[],
            success_criteria="Location resolved with explicit source and confidence level ('high' for Windows Geolocation, 'approximate_ip' for IP geolocation).",
            returns="Dictionary with 'success', 'verified', 'city', 'state', 'country', 'confidence', 'source', 'is_exact', and 'message'.",
            failure_semantics="Returns verified=False with honest explanation if location cannot be determined.",
            is_verifiable=True,
            handler=_handle_get_user_location,
            aliases=["get_location", "where_am_i", "current_location"],
        ))

        # 100. obscura_status
        registry.register(SpidyTool(
            name="obscura_status",
            description="Check the connection, server information, and available browser tools for the Obscura MCP automation backend.",
            when_to_use="USE THIS TOOL to inspect Obscura browser automation readiness, server version, binary path, and supported tools.",
            parameters={},
            required_parameters=[],
            success_criteria="Status returned with availability and connection state.",
            returns="Dictionary with 'success', 'verified', 'status', and summary message.",
            failure_semantics="Returns status dictionary.",
            is_verifiable=True,
            handler=_handle_obscura_status,
            aliases=["get_obscura_status", "obscura_health"],
        ))

        # 101. obscura_call_tool
        registry.register(SpidyTool(
            name="obscura_call_tool",
            description="Execute any native Obscura MCP browser tool (e.g. browser_navigate, browser_snapshot, browser_markdown, browser_click, browser_type) directly.",
            when_to_use="USE THIS TOOL to invoke specialized Obscura MCP browser actions directly.",
            parameters={
                "tool_name": {"type": "string", "description": "The name of the Obscura MCP tool to call"},
                "arguments": {"type": "object", "description": "Arguments to pass to the tool"},
                "timeout": {"type": "number", "description": "Timeout in seconds (default 30.0)"},
            },
            required_parameters=["tool_name"],
            success_criteria="Obscura tool executed and result text returned.",
            returns="Dictionary with 'success', 'verified', 'tool', 'text', and raw response.",
            failure_semantics="Returns verified=False with error explanation if execution fails.",
            is_verifiable=True,
            handler=_handle_obscura_call_tool,
            aliases=["obscura_tool", "call_obscura"],
        ))

        # 102. obscura_read_page
        registry.register(SpidyTool(
            name="obscura_read_page",
            description="Read and extract markdown text content from a web page using the Obscura MCP backend with automatic Playwright and HTTP fallback.",
            when_to_use="USE THIS TOOL to read web pages, articles, or documentation using the headless Obscura scraper.",
            parameters={
                "url": {"type": "string", "description": "The URL of the web page to read"},
                "max_chars": {"type": "integer", "description": "Maximum characters to return (default 3000)"},
            },
            required_parameters=["url"],
            success_criteria="Web page content extracted cleanly.",
            returns="Dictionary with 'success', 'backend', 'title', 'url', and 'content'.",
            failure_semantics="Returns success=False on complete extraction failure.",
            is_verifiable=True,
            handler=_handle_obscura_read_page,
            aliases=["read_page_obscura", "scrape_obscura"],
        ))

    # 103. web_intelligence_search (Agent Reach - Jarvis multi-channel research)
    registry.register(SpidyTool(
        name="web_intelligence_search",
        description="Autonomous multi-channel intelligence search across Web, GitHub, YouTube, Reddit, or Twitter using Agent Reach.",
        when_to_use="USE THIS TOOL for autonomous research, scouting, company intelligence, topic exploration, or searching specific channels (web, github, youtube, reddit, twitter).",
        parameters={
            "query": {"type": "string", "description": "Search terms or question to research."},
            "platform": {"type": "string", "description": "Target intelligence platform ('web', 'github', 'youtube', 'reddit', 'twitter'). Defaults to 'web'."},
            "limit": {"type": "integer", "description": "Maximum items to retrieve (default 5)."},
        },
        required_parameters=["query"],
        success_criteria="Multi-channel intelligence extracted and formatted as structured items.",
        returns="Dictionary with success, verified, count, items, and summary message.",
        failure_semantics="Returns success=False if search times out or network is unreachable.",
        is_verifiable=True,
        handler=_handle_agent_reach_search,
        aliases=["reach_search", "market_research", "intelligence_search"],
    ))

    # 104. read_web_target (Agent Reach link reader)
    registry.register(SpidyTool(
        name="read_web_target",
        description="Deeply extract structured text and article content from any web page, link, documentation URL, or media post via Agent Reach.",
        when_to_use="USE THIS TOOL whenever given a link or URL to read, analyze, summarize, or extract text from.",
        parameters={
            "target": {"type": "string", "description": "Full URL or target link to read."},
        },
        required_parameters=["target"],
        success_criteria="Target content cleanly parsed into markdown text.",
        returns="Dictionary with success, verified, channel, content, and message.",
        failure_semantics="Returns success=False if target cannot be resolved.",
        is_verifiable=True,
        handler=_handle_agent_reach_read,
        aliases=["reach_read", "extract_article", "read_link"],
    ))

    # 105. get_video_transcript (Agent Reach YouTube subtitle/transcript extractor)
    registry.register(SpidyTool(
        name="get_video_transcript",
        description="Retrieve complete transcripts and subtitles from any YouTube video URL or ID without downloading video bytes.",
        when_to_use="USE THIS TOOL whenever the user wants to know what a YouTube video says, get a video transcript, or summarize a video.",
        parameters={
            "target": {"type": "string", "description": "YouTube video link or ID (e.g. 'https://www.youtube.com/watch?v=...')."},
            "language": {"type": "string", "description": "Preferred languages comma-separated (e.g. 'en,en-orig')."},
        },
        required_parameters=["target"],
        success_criteria="Full transcript string retrieved from video subtitles.",
        returns="Dictionary with success, verified, transcript, length, and message.",
        failure_semantics="Returns success=False if video lacks captions or is unavailable.",
        is_verifiable=True,
        handler=_handle_youtube_transcript,
        aliases=["youtube_transcript", "video_subtitles", "transcribe_video"],
    ))

    # 106. github_inspect_repo (Agent Reach GitHub intelligence)
    registry.register(SpidyTool(
        name="github_inspect_repo",
        description="Inspect a GitHub repository's README, stargazers, description, license, and structure.",
        when_to_use="USE THIS TOOL whenever researching an open-source project or repository on GitHub.",
        parameters={
            "repo": {"type": "string", "description": "Target repository in 'owner/repo' format or full GitHub URL."},
        },
        required_parameters=["repo"],
        success_criteria="Repository README and metadata retrieved.",
        returns="Dictionary with success, verified, items, and message.",
        failure_semantics="Returns success=False if repository is not found or private.",
        is_verifiable=True,
        handler=_handle_github_inspect_repo,
        aliases=["inspect_repo", "read_github", "github_repo"],
    ))

    # Stage 6C: Google Multi-Account Hub (read-only Calendar & Gmail + account preferences)
    def _handle_list_google_accounts(**kwargs) -> Dict[str, Any]:
        from google_hub import get_google_hub
        status = get_google_hub().get_status()
        accts = status.get("accounts", [])
        return {
            "success": True,
            "verified": True,
            "oauth_configured": bool(status.get("oauth_client", {}).get("configured")),
            "connected_count": status.get("connected_count", 0),
            "accounts": accts,
            "bindings": status.get("bindings", {}),
            "message": f"{len(accts)} Google account(s) connected." if accts else "No Google accounts are connected yet.",
        }

    def _handle_set_google_service_account(service: str, account: str, **kwargs) -> Dict[str, Any]:
        from google_hub import get_google_hub
        hub = get_google_hub()
        res = hub.resolve_account(service, account_hint=account)
        if not res.account or res.ambiguous:
            return {"success": False, "verified": False, "message": res.message}
        ok = hub.bind_service(service, res.account.account_id)
        return {
            "success": ok,
            "verified": ok,
            "service": service,
            "account": res.account.to_public_dict(),
            "message": f"Bound {service} to {res.account.email}." if ok else f"Could not bind {service}.",
        }

    async def _handle_get_upcoming_calendar_events(account: str = "", days: int = 7, max_results: int = 10, **kwargs) -> Dict[str, Any]:
        from google_hub import GoogleCalendarService, get_google_hub
        svc = GoogleCalendarService(get_google_hub())
        result = await svc.list_upcoming_events(account_hint=account or None, days=days, max_results=max_results)
        result["verified"] = bool(result.get("success"))
        return result

    async def _handle_search_gmail_messages(query: str = "", account: str = "", max_results: int = 10, **kwargs) -> Dict[str, Any]:
        from google_hub import GmailService, get_google_hub
        svc = GmailService(get_google_hub())
        result = await svc.search_messages(query=query, account_hint=account or None, max_results=max_results)
        result["verified"] = bool(result.get("success"))
        return result

    async def _handle_get_gmail_message(message_id: str, account: str = "", **kwargs) -> Dict[str, Any]:
        from google_hub import GmailService, get_google_hub
        svc = GmailService(get_google_hub())
        result = await svc.get_message_summary(message_id=message_id, account_hint=account or None)
        result["verified"] = bool(result.get("success"))
        return result

    registry.register(SpidyTool(
        name="list_google_accounts",
        description="List connected Google accounts, default account, per-service account bindings, and OAuth setup status.",
        when_to_use="USE THIS TOOL when the user asks which Google accounts are connected or configured.",
        parameters={},
        required_parameters=[],
        success_criteria="Connected account metadata and bindings returned without exposing tokens.",
        returns="Dictionary with success, oauth_configured, accounts, bindings, and message.",
        failure_semantics="Never exposes credentials.",
        is_verifiable=True,
        handler=_handle_list_google_accounts,
        aliases=["google_accounts", "list_connected_google_accounts"],
    ))

    registry.register(SpidyTool(
        name="set_google_service_account",
        description="Bind a Google service (e.g. calendar, gmail) to a specific connected Google account label or email.",
        when_to_use="USE THIS TOOL when the user specifies which Google account to prefer for a service.",
        parameters={
            "service": {"type": "string", "description": "Google service id ('calendar', 'gmail', 'drive', 'docs', 'youtube', 'contacts')."},
            "account": {"type": "string", "description": "Account label (e.g. 'work', 'personal') or email address."},
        },
        required_parameters=["service", "account"],
        success_criteria="Service binding saved persistently.",
        returns="Dictionary with success, service, account, and message.",
        failure_semantics="Returns success=False if the account hint is missing or ambiguous.",
        is_verifiable=True,
        handler=_handle_set_google_service_account,
        aliases=["bind_google_account", "use_google_account_for"],
    ))

    registry.register(SpidyTool(
        name="get_upcoming_calendar_events",
        description="Read upcoming meetings and events from the user's connected Google Calendar (read-only).",
        when_to_use="USE THIS TOOL when the user asks about upcoming meetings, schedule, or Google Calendar events.",
        parameters={
            "account": {"type": "string", "description": "Optional account label or email (e.g. 'work' or 'personal'). Leave blank to use binding/default."},
            "days": {"type": "integer", "description": "How many days ahead to check (default 7)."},
            "max_results": {"type": "integer", "description": "Maximum events to return (default 10)."},
        },
        required_parameters=[],
        success_criteria="Upcoming events fetched from Google Calendar API v3.",
        returns="Dictionary with success, events, account, selection_reason, and message.",
        failure_semantics="Returns ambiguous=True with candidates if multiple accounts match without a preference.",
        is_verifiable=True,
        handler=_handle_get_upcoming_calendar_events,
        aliases=["check_calendar", "upcoming_meetings", "list_calendar_events"],
    ))

    registry.register(SpidyTool(
        name="search_gmail_messages",
        description="Search emails in the user's connected Gmail account (read-only).",
        when_to_use="USE THIS TOOL when the user asks to find, check, or summarize emails in Gmail.",
        parameters={
            "query": {"type": "string", "description": "Gmail search query (e.g. 'from:boss invoice', 'is:unread')."},
            "account": {"type": "string", "description": "Optional account label or email. Leave blank to use binding/default."},
            "max_results": {"type": "integer", "description": "Maximum emails to return (default 10)."},
        },
        required_parameters=[],
        success_criteria="Matching email metadata and snippets fetched from Gmail API v1.",
        returns="Dictionary with success, messages, account, selection_reason, and message.",
        failure_semantics="Returns ambiguous=True with candidates if multiple accounts match without a preference.",
        is_verifiable=True,
        handler=_handle_search_gmail_messages,
        aliases=["search_email", "find_email", "check_gmail"],
    ))

    registry.register(SpidyTool(
        name="get_gmail_message",
        description="Read the full plain-text preview of a specific Gmail message by ID (read-only).",
        when_to_use="USE THIS TOOL after search_gmail_messages when the user asks to read or summarize a specific email.",
        parameters={
            "message_id": {"type": "string", "description": "Gmail message ID returned by search_gmail_messages."},
            "account": {"type": "string", "description": "Optional account label or email."},
        },
        required_parameters=["message_id"],
        success_criteria="Email subject, sender, and body preview loaded.",
        returns="Dictionary with success, message_data, account, and message.",
        failure_semantics="Returns success=False if message ID is invalid or scope is missing.",
        is_verifiable=True,
        handler=_handle_get_gmail_message,
        aliases=["read_email", "read_gmail_message"],
    ))

    return registry


# Singleton default registry
tool_registry: ToolRegistry = create_default_registry(include_extensions=True)
