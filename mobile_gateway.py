"""
SPIDY Voice — Secure Mobile Companion Gateway
============================================
Provides secure remote pairing, authenticated mobile REST endpoints,
live WebSocket state streaming, and serves the mobile companion web app.

Security & Features:
1. 6-digit pairing code authorization with persistent token storage (mobile_tokens.json).
2. Live PC online/offline status detection with telemetry and battery/CPU health.
3. Real-time task inspection, submission, and remote cancellation.
4. Persistent reminder and alarm synchronization.
5. Permission request review and remote approval/rejection.
6. Responsive mobile client with voice and text interaction.
"""

import asyncio
import datetime
import json
import os
import secrets
import time
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Header, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse

CONFIG_DIR = os.path.dirname(os.path.abspath(__file__))
TOKENS_FILE = os.path.join(CONFIG_DIR, "mobile_tokens.json")
PAIRING_FILE = os.path.join(CONFIG_DIR, "mobile_pairing.json")


class MobileAuthManager:
    """Manages secure pairing codes and session tokens for Mobile Companion."""

    def __init__(self):
        self._tokens: Dict[str, Dict[str, Any]] = {}
        self._pairing_code = "080707"  # Fixed 6-character pairing code with leading zero
        self._failed_attempts: List[float] = []
        self._lockout_until: float = 0.0
        self._load_pairing_config()
        self._load_tokens()

    def _load_pairing_config(self):
        if os.path.exists(PAIRING_FILE):
            try:
                with open(PAIRING_FILE, "r", encoding="utf-8") as f:
                    cfg = json.load(f)
                    self._pairing_code = str(cfg.get("pairing_code", self._pairing_code))
            except Exception:
                pass
        else:
            try:
                with open(PAIRING_FILE, "w", encoding="utf-8") as f:
                    json.dump({"pairing_code": self._pairing_code, "note": "Use this 6-digit code to pair Mobile Companion"}, f, indent=2)
            except Exception:
                pass

    def _load_tokens(self):
        if os.path.exists(TOKENS_FILE):
            try:
                with open(TOKENS_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self._tokens = data.get("tokens", {})
            except Exception:
                self._tokens = {}

    def _save_tokens(self):
        try:
            with open(TOKENS_FILE, "w", encoding="utf-8") as f:
                json.dump({"tokens": self._tokens, "updated_at": time.time()}, f, indent=2)
        except Exception as e:
            print(f"  [spidy:mobile] Failed to save mobile tokens: {e}", flush=True)

    @property
    def pairing_code(self) -> str:
        return self._pairing_code

    def pair_device(self, code: str, client_name: str = "Mobile Client") -> Optional[str]:
        """Validate pairing code with rate limiting and issue a secure bearer token."""
        now = time.time()
        if now < self._lockout_until:
            return None

        # Clean recent failed attempts window (last 60s)
        self._failed_attempts = [t for t in self._failed_attempts if now - t < 60.0]

        # String comparison preserving leading zeros
        input_code = str(code).strip()
        if input_code != self._pairing_code:
            self._failed_attempts.append(now)
            if len(self._failed_attempts) >= 5:
                self._lockout_until = now + 30.0  # 30 second cooling off
            return None

        # Successful authorization resets attempts
        self._failed_attempts.clear()
        token = secrets.token_urlsafe(32)
        self._tokens[token] = {
            "client_name": client_name,
            "created_at": time.time(),
            "last_seen": time.time(),
        }
        self._save_tokens()
        return token

    def verify_token(self, token: Optional[str]) -> bool:
        """Check if bearer token is valid."""
        if not token:
            return False
        # Strip 'Bearer ' if present
        clean_token = token.replace("Bearer ", "").strip()
        if clean_token in self._tokens:
            self._tokens[clean_token]["last_seen"] = time.time()
            return True
        return False

    def revoke_token(self, token: str) -> bool:
        """Revoke a paired device token."""
        clean_token = token.replace("Bearer ", "").strip()
        if clean_token in self._tokens:
            del self._tokens[clean_token]
            self._save_tokens()
            return True
        return False


mobile_auth = MobileAuthManager()
mobile_router = APIRouter(prefix="/api/mobile", tags=["Mobile Companion"])

# Connected active mobile websockets
mobile_websockets: Dict[str, WebSocket] = {}

# Pending permission requests (e.g. for sensitive file deletion or dangerous execution)
pending_permissions: Dict[str, Dict[str, Any]] = {}


async def broadcast_mobile_event(event_type: str, data: Dict[str, Any]):
    """Broadcast real-time state event to all connected mobile clients."""
    msg = {"type": event_type, "timestamp": time.time(), "payload": data}
    for cid, ws in list(mobile_websockets.items()):
        try:
            await ws.send_json(msg)
        except Exception:
            mobile_websockets.pop(cid, None)


# =============================================================================
# REST ENDPOINTS
# =============================================================================

def get_platform_string() -> str:
    """Accurately identify platform and Windows 10 vs 11 using the Windows build number."""
    # Reuse cached environment profile if already probed by environment_service
    try:
        from environment_awareness import environment_service
        prof = getattr(environment_service, "_cached_profile", None)
        if prof and getattr(prof, "os_build", 0):
            return f"{prof.os_name} (Build {prof.os_build})"
    except Exception:
        pass

    import platform
    sys_name = platform.system()
    if sys_name == "Windows":
        try:
            import sys
            win_ver = sys.getwindowsversion()
            build_num = win_ver.build
            is_win11 = build_num >= 22000
            os_name = "Windows 11" if is_win11 else "Windows 10"
            return f"{os_name} (Build {build_num})"
        except Exception:
            return f"Windows {platform.release()}"
    return f"{sys_name} {platform.release()}"


@mobile_router.get("/status")
async def get_mobile_status():
    """Public heartbeat and host telemetry status for offline/online detection."""
    import psutil
    import socket
    import platform

    cpu_pct = 0.0
    mem_pct = 0.0
    batt_info = None

    try:
        cpu_pct = psutil.cpu_percent(interval=None)
        mem = psutil.virtual_memory()
        mem_pct = mem.percent
        batt = psutil.sensors_battery()
        if batt:
            batt_info = {
                "percent": batt.percent,
                "power_plugged": batt.power_plugged,
                "remaining_seconds": batt.secsleft if batt.secsleft != psutil.POWER_TIME_UNLIMITED else -1,
            }
    except Exception:
        pass

    # Read current agent status
    current_agent_state = "IDLE"
    current_agent_message = "Ready for instructions."
    try:
        from agent_controller import agent_controller
        # Check active session status
        if getattr(agent_controller, "_cancellation_events", None):
            active_count = len(agent_controller._cancellation_events)
            if active_count > 0:
                current_agent_state = "WORKING"
                current_agent_message = f"Executing autonomous task ({active_count} active)."
    except Exception:
        pass

    return {
        "online": True,
        "assistant_name": "SPIDY",
        "version": "4.2",
        "hostname": socket.gethostname(),
        "platform": get_platform_string(),
        "cpu_percent": cpu_pct,
        "memory_percent": mem_pct,
        "battery": batt_info,
        "agent_state": current_agent_state,
        "agent_message": current_agent_message,
        "timestamp": time.time(),
    }


@mobile_router.post("/auth/pair")
async def pair_mobile_device(req: Request):
    """Pair a mobile device using the 6-digit desktop pairing code."""
    try:
        body = await req.json()
    except Exception:
        body = {}

    code = str(body.get("code") or "").strip()
    client_name = str(body.get("client_name") or "Mobile Companion").strip()

    token = mobile_auth.pair_device(code, client_name)
    if not token:
        raise HTTPException(status_code=401, detail="Invalid pairing code. Please enter the code configured on your PC.")

    return {
        "success": True,
        "token": token,
        "client_name": client_name,
        "message": "Successfully paired with SPIDY desktop assistant.",
    }


@mobile_router.post("/auth/revoke")
async def revoke_mobile_device(req: Request, authorization: Optional[str] = Header(None)):
    """Revoke authorization for the mobile token."""
    token = authorization or ""
    try:
        body = await req.json()
        token = body.get("token", token)
    except Exception:
        pass

    revoked = mobile_auth.revoke_token(token)
    return {"success": revoked, "message": "Token revoked successfully." if revoked else "Token not found."}


@mobile_router.get("/tasks")
async def get_mobile_tasks(authorization: Optional[str] = Header(None)):
    """List current active and recent tasks."""
    if not mobile_auth.verify_token(authorization):
        raise HTTPException(status_code=401, detail="Unauthorized mobile client.")

    tasks = []
    try:
        from task_queue import task_queue
        tasks = task_queue.list_tasks(limit=10)
    except Exception:
        pass

    # Read agent controller status
    running_task = None
    try:
        from agent_controller import agent_controller
        if getattr(agent_controller, "_cancellation_events", None):
            for sid in agent_controller._cancellation_events.keys():
                running_task = {
                    "session_id": sid,
                    "state": "WORKING",
                    "status": "In Progress",
                }
                break
    except Exception:
        pass

    # Read active orchestrated session & multi-agent delegations
    active_orchestrated = None
    try:
        from task_orchestrator import task_orchestrator
        active = task_orchestrator.get_active_session()
        if active:
            active_orchestrated = active.to_dict()
    except Exception:
        pass

    return {
        "success": True,
        "running_task": running_task,
        "active_orchestrated": active_orchestrated,
        "tasks": tasks,
    }


@mobile_router.post("/task/submit")
async def submit_mobile_task(req: Request, authorization: Optional[str] = Header(None)):
    """Submit a text command or query from mobile to execute through SPIDY's autonomous engine."""
    if not mobile_auth.verify_token(authorization):
        raise HTTPException(status_code=401, detail="Unauthorized mobile client.")

    try:
        body = await req.json()
    except Exception:
        body = {}

    query = str(body.get("query") or body.get("command") or "").strip()
    if not query:
        raise HTTPException(status_code=400, detail="Query text cannot be empty.")

    # Execute task through agent_controller
    from agent_controller import agent_controller
    from tool_registry import tool_registry

    session_id = f"mobile_task_{int(time.time())}_{secrets.token_hex(3)}"

    # Notify all mobile clients task was submitted
    await broadcast_mobile_event("task_started", {"session_id": session_id, "query": query})

    try:
        # Run autonomous loop
        tools = tool_registry.get_budgeted_openai_tools(query)
        result = await agent_controller.run_autonomous_loop(
            session_id=session_id,
            user_request=query,
            context=None,
            system_prompt="You are SPIDY, an autonomous desktop AI assistant.",
            tools_schema=tools,
        )

        spoken = result.get("spoken_text") or result.get("visual_text") or "Task completed."
        is_success = result.get("state") != "FAILED"

        await broadcast_mobile_event("task_completed", {
            "session_id": session_id,
            "query": query,
            "success": is_success,
            "result": spoken,
        })

        return {
            "success": is_success,
            "session_id": session_id,
            "result": spoken,
            "response": spoken,
            "visual_text": result.get("visual_text"),
            "state": str(result.get("state", "SUCCESS")),
            "provider_used": result.get("provider_used") or result.get("model") or "DeepSeek",
            "fallback_occurred": result.get("fallback_occurred", False),
            "fallback_reason": result.get("fallback_reason"),
        }
    except Exception as exc:
        await broadcast_mobile_event("task_failed", {"session_id": session_id, "error": str(exc)})
        return {
            "success": False,
            "session_id": session_id,
            "error": str(exc),
            "response": f"Task execution failed: {exc}",
        }


@mobile_router.post("/task/cancel")
async def cancel_mobile_task(req: Request, authorization: Optional[str] = Header(None)):
    """Cancel currently executing autonomous task from mobile companion."""
    if not mobile_auth.verify_token(authorization):
        raise HTTPException(status_code=401, detail="Unauthorized mobile client.")

    try:
        body = await req.json()
        target_session = body.get("session_id", "")
    except Exception:
        target_session = ""

    from agent_controller import agent_controller
    cancelled = agent_controller.cancel_task(target_session)

    await broadcast_mobile_event("task_cancelled", {"session_id": target_session, "cancelled": cancelled})

    return {
        "success": cancelled,
        "message": "Task cancelled successfully." if cancelled else "No active task found to cancel.",
    }


@mobile_router.get("/reminders")
async def list_mobile_reminders(authorization: Optional[str] = Header(None)):
    """List all active reminders and alarms."""
    if not mobile_auth.verify_token(authorization):
        raise HTTPException(status_code=401, detail="Unauthorized mobile client.")

    from alarm_service import alarm_service
    return {
        "success": True,
        "alarms": alarm_service.get_active_alarms(),
        "reminders": alarm_service.get_active_reminders(),
    }


@mobile_router.post("/reminders")
async def create_mobile_reminder(req: Request, authorization: Optional[str] = Header(None)):
    """Create a new reminder or alarm from mobile."""
    if not mobile_auth.verify_token(authorization):
        raise HTTPException(status_code=401, detail="Unauthorized mobile client.")

    try:
        body = await req.json()
    except Exception:
        body = {}

    entry_type = str(body.get("type") or "reminder").lower()
    label = str(body.get("label") or "Reminder").strip()
    time_str = str(body.get("time_str") or "in 10 minutes").strip()
    recurrence = str(body.get("recurrence") or "none").strip()

    from alarm_service import alarm_service
    if entry_type == "alarm":
        res = alarm_service.create_alarm(time_str=time_str, label=label, open_clock_app=False, recurrence=recurrence)
    else:
        res = alarm_service.create_reminder(reminder_text=label, time_str=time_str, recurrence=recurrence)

    await broadcast_mobile_event("schedule_created", res)
    return res


@mobile_router.delete("/reminders/{entry_id}")
async def cancel_mobile_reminder(entry_id: str, authorization: Optional[str] = Header(None)):
    """Cancel a reminder or alarm by ID."""
    if not mobile_auth.verify_token(authorization):
        raise HTTPException(status_code=401, detail="Unauthorized mobile client.")

    from alarm_service import alarm_service
    if entry_id.startswith("rem_"):
        res = alarm_service.cancel_reminder(entry_id)
    else:
        res = alarm_service.cancel_alarm(entry_id)

    await broadcast_mobile_event("schedule_cancelled", {"id": entry_id})
    return res


@mobile_router.get("/permissions")
async def list_pending_permissions(authorization: Optional[str] = Header(None)):
    """List pending authorization requests requiring user approval."""
    if not mobile_auth.verify_token(authorization):
        raise HTTPException(status_code=401, detail="Unauthorized mobile client.")

    return {
        "success": True,
        "permissions": list(pending_permissions.values()),
    }


@mobile_router.post("/permissions/decide")
async def decide_pending_permission(req: Request, authorization: Optional[str] = Header(None)):
    """Approve or reject a pending permission decision."""
    if not mobile_auth.verify_token(authorization):
        raise HTTPException(status_code=401, detail="Unauthorized mobile client.")

    try:
        body = await req.json()
    except Exception:
        body = {}

    perm_id = str(body.get("permission_id") or "")
    decision = bool(body.get("approved", False))

    if perm_id in pending_permissions:
        item = pending_permissions.pop(perm_id)
        if "future" in item and not item["future"].done():
            item["future"].set_result(decision)
        return {"success": True, "permission_id": perm_id, "approved": decision}

    return {"success": False, "error": "Permission request not found or expired."}


# =============================================================================
# USER-MANAGEABLE PERSISTENT MEMORY ENDPOINTS (DeepSeek-Bot Behavior)
# =============================================================================

@mobile_router.get("/memory")
async def list_mobile_memory(authorization: Optional[str] = Header(None)):
    """List all persisted user facts, preferences, and project context."""
    if not mobile_auth.verify_token(authorization):
        raise HTTPException(status_code=401, detail="Unauthorized mobile client.")
    from memory_manager import memory_manager
    entries = memory_manager.persistent.list_all()
    return {"success": True, "count": len(entries), "memories": entries}


@mobile_router.post("/memory")
async def add_mobile_memory(req: Request, authorization: Optional[str] = Header(None)):
    """Explicitly save a durable user preference or fact."""
    if not mobile_auth.verify_token(authorization):
        raise HTTPException(status_code=401, detail="Unauthorized mobile client.")
    try:
        body = await req.json()
    except Exception:
        body = {}
    key = str(body.get("key", "")).strip()
    val = body.get("value")
    cat = str(body.get("category", "user_facts"))
    if not key or val is None:
        return {"success": False, "error": "Both 'key' and 'value' are required."}
    from memory_manager import memory_manager
    ok = memory_manager.remember(key, val, category=cat)
    return {"success": ok, "key": key}


@mobile_router.delete("/memory/{key}")
async def delete_mobile_memory(key: str, authorization: Optional[str] = Header(None)):
    """Forget / delete a specific durable memory entry."""
    if not mobile_auth.verify_token(authorization):
        raise HTTPException(status_code=401, detail="Unauthorized mobile client.")
    from memory_manager import memory_manager
    ok = memory_manager.forget(key)
    return {"success": ok, "key": key}


# =============================================================================
# WEBSOCKET STREAM
# =============================================================================

async def handle_mobile_websocket(ws: WebSocket):
    """Handle dedicated real-time WebSocket connection for Mobile Companion."""
    await ws.accept()
    client_id = f"mob_{int(time.time())}_{secrets.token_hex(3)}"
    mobile_websockets[client_id] = ws

    try:
        # Send initial connection handshake
        await ws.send_json({
            "type": "connection_established",
            "client_id": client_id,
            "timestamp": time.time(),
            "message": "Connected to SPIDY 4.2 Mobile Gateway",
        })

        while True:
            raw_text = await ws.receive_text()
            try:
                msg = json.loads(raw_text)
                action = msg.get("action")
                if action == "ping":
                    await ws.send_json({"type": "pong", "timestamp": time.time()})
                elif action == "get_status":
                    status = await get_mobile_status()
                    await ws.send_json({"type": "status_update", "payload": status})
            except Exception:
                pass
    except WebSocketDisconnect:
        pass
    finally:
        mobile_websockets.pop(client_id, None)


# =============================================================================
# MOBILE WEB APP HTML
# =============================================================================

MOBILE_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
  <title>SPIDY 4.2 — Mobile Companion</title>
  <meta name="theme-color" content="#0a0a0c">
  <meta name="apple-mobile-web-app-capable" content="yes">
  <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
  <style>
    :root {
      --bg: #08080a;
      --card-bg: rgba(22, 22, 26, 0.85);
      --card-border: rgba(255, 255, 255, 0.08);
      --accent: #3b82f6;
      --accent-glow: rgba(59, 130, 246, 0.35);
      --danger: #ef4444;
      --success: #10b981;
      --warning: #f59e0b;
      --text: #f3f4f6;
      --text-muted: #9ca3af;
      --radius: 16px;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; -webkit-tap-highlight-color: transparent; }
    body { background: var(--bg); color: var(--text); min-height: 100vh; display: flex; flex-direction: column; overflow-x: hidden; }

    /* Top Bar */
    header {
      position: sticky; top: 0; z-index: 50;
      backdrop-filter: blur(20px);
      background: rgba(8, 8, 10, 0.85);
      border-bottom: 1px solid var(--card-border);
      padding: 14px 20px;
      display: flex; justify-content: space-between; align-items: center;
    }
    .brand { display: flex; align-items: center; gap: 10px; font-weight: 700; font-size: 1.15rem; letter-spacing: 0.05em; }
    .brand-dot { width: 10px; height: 10px; border-radius: 50%; background: var(--accent); box-shadow: 0 0 10px var(--accent); }
    .status-pill {
      font-size: 0.75rem; font-weight: 600; padding: 4px 10px; border-radius: 999px;
      display: flex; align-items: center; gap: 6px; border: 1px solid transparent;
      transition: all 0.3s ease;
    }
    .status-pill.online { background: rgba(16, 185, 129, 0.15); color: #34d399; border-color: rgba(16, 185, 129, 0.3); }
    .status-pill.offline { background: rgba(239, 68, 68, 0.15); color: #f87171; border-color: rgba(239, 68, 68, 0.3); }
    .status-dot { width: 7px; height: 7px; border-radius: 50%; background: currentColor; }

    /* Navigation Tabs */
    .tabs { display: flex; border-bottom: 1px solid var(--card-border); background: rgba(15, 15, 18, 0.6); }
    .tab-btn {
      flex: 1; padding: 12px 6px; text-align: center; font-size: 0.82rem; font-weight: 600;
      color: var(--text-muted); border: none; background: transparent; cursor: pointer;
      border-bottom: 2px solid transparent; transition: all 0.2s;
    }
    .tab-btn.active { color: var(--text); border-bottom-color: var(--accent); }

    /* Main Container */
    main { flex: 1; padding: 18px; max-width: 600px; width: 100%; margin: 0 auto; display: flex; flex-direction: column; gap: 16px; }
    .tab-content { display: none; flex-direction: column; gap: 14px; height: 100%; }
    .tab-content.active { display: flex; }

    /* Cards */
    .card {
      background: var(--card-bg); border: 1px solid var(--card-border);
      border-radius: var(--radius); padding: 16px; backdrop-filter: blur(12px);
    }
    .card-title { font-size: 0.82rem; text-transform: uppercase; letter-spacing: 0.08em; color: var(--text-muted); margin-bottom: 10px; }

    /* Chat View */
    #chat-log { flex: 1; min-height: 280px; max-height: 420px; overflow-y: auto; display: flex; flex-direction: column; gap: 10px; padding: 4px; }
    .msg { max-width: 85%; padding: 10px 14px; border-radius: 14px; font-size: 0.9rem; line-height: 1.4; word-break: break-word; }
    .msg.user { align-self: flex-end; background: var(--accent); color: #fff; border-bottom-right-radius: 4px; }
    .msg.spidy { align-self: flex-start; background: rgba(255, 255, 255, 0.08); border: 1px solid var(--card-border); border-bottom-left-radius: 4px; }

    /* Chat Input Bar */
    .chat-input-bar { display: flex; gap: 8px; margin-top: auto; padding-top: 8px; }
    .chat-input {
      flex: 1; background: rgba(255, 255, 255, 0.06); border: 1px solid var(--card-border);
      border-radius: 999px; padding: 12px 18px; color: #fff; font-size: 0.92rem; outline: none;
    }
    .chat-input:focus { border-color: var(--accent); box-shadow: 0 0 10px var(--accent-glow); }
    .btn-circle {
      width: 44px; height: 44px; border-radius: 50%; border: none; cursor: pointer;
      display: flex; align-items: center; justify-content: center; transition: all 0.2s;
    }
    .btn-send { background: var(--accent); color: #fff; }
    .btn-mic { background: rgba(255, 255, 255, 0.1); color: #fff; }
    .btn-mic.recording { background: var(--danger); animation: pulse 1.5s infinite; }
    @keyframes pulse { 0% { box-shadow: 0 0 0 0 rgba(239, 68, 68, 0.7); } 70% { box-shadow: 0 0 0 12px rgba(239, 68, 68, 0); } 100% { box-shadow: 0 0 0 0 rgba(239, 68, 68, 0); } }

    /* Task View */
    .task-hero {
      text-align: center; padding: 24px 16px; border-radius: var(--radius);
      background: linear-gradient(180deg, rgba(59, 130, 246, 0.1) 0%, rgba(8, 8, 10, 0) 100%);
      border: 1px solid var(--card-border);
    }
    .task-status-text { font-size: 1.1rem; font-weight: 700; margin-bottom: 6px; }
    .task-detail { font-size: 0.85rem; color: var(--text-muted); margin-bottom: 16px; }
    .btn-cancel {
      background: rgba(239, 68, 68, 0.15); color: #f87171; border: 1px solid rgba(239, 68, 68, 0.3);
      padding: 10px 20px; border-radius: 999px; font-weight: 600; cursor: pointer; transition: all 0.2s;
    }
    .btn-cancel:hover { background: var(--danger); color: #fff; }

    /* Quick Action Chips */
    .chips-row { display: flex; gap: 8px; overflow-x: auto; padding: 4px 0; }
    .chip {
      background: rgba(255, 255, 255, 0.05); border: 1px solid var(--card-border);
      padding: 6px 12px; border-radius: 999px; font-size: 0.78rem; white-space: nowrap;
      cursor: pointer; color: var(--text-muted);
    }
    .chip:hover { color: #fff; border-color: var(--accent); }

    /* Reminders List */
    .rem-item {
      display: flex; justify-content: space-between; align-items: center;
      padding: 12px; background: rgba(255, 255, 255, 0.03); border-radius: 10px; margin-bottom: 8px;
    }
    .rem-info { display: flex; flex-direction: column; gap: 2px; }
    .rem-label { font-weight: 600; font-size: 0.92rem; }
    .rem-time { font-size: 0.78rem; color: var(--text-muted); }
    .rem-del { color: #f87171; background: none; border: none; font-size: 0.8rem; cursor: pointer; padding: 4px 8px; }

    /* Pairing Modal */
    #pair-modal {
      position: fixed; inset: 0; background: rgba(0, 0, 0, 0.85); backdrop-filter: blur(10px);
      z-index: 100; display: flex; align-items: center; justify-content: center; padding: 20px;
    }
    .modal-box {
      background: #141418; border: 1px solid var(--card-border); border-radius: 20px;
      padding: 26px; width: 100%; max-width: 360px; text-align: center;
    }
    .pin-input {
      letter-spacing: 0.4em; font-size: 1.6rem; text-align: center; font-weight: 700;
      width: 100%; padding: 12px; margin: 18px 0; background: rgba(255, 255, 255, 0.08);
      border: 1px solid var(--card-border); border-radius: 12px; color: #fff; outline: none;
    }
    .btn-pair {
      width: 100%; background: var(--accent); color: #fff; border: none; padding: 14px;
      border-radius: 12px; font-weight: 700; font-size: 0.95rem; cursor: pointer;
    }
  </style>
</head>
<body>
  <header>
    <div class="brand">
      <div class="brand-dot"></div>
      <span>SPIDY 4.2</span>
    </div>
    <div id="pc-status" class="status-pill offline">
      <div class="status-dot"></div>
      <span id="status-text">CONNECTING...</span>
    </div>
  </header>

  <nav class="tabs">
    <button class="tab-btn active" onclick="switchTab('chat')">Chat &amp; Action</button>
    <button class="tab-btn" onclick="switchTab('tasks')">Task Monitor</button>
    <button class="tab-btn" onclick="switchTab('reminders')">Reminders</button>
    <button class="tab-btn" onclick="switchTab('system')">System Health</button>
  </nav>

  <main>
    <!-- TAB 1: CHAT -->
    <div id="tab-chat" class="tab-content active">
      <div class="chips-row">
        <div class="chip" onclick="quickCmd('Open Chrome')">Open Chrome</div>
        <div class="chip" onclick="quickCmd('What is my current battery?')">Battery Status</div>
        <div class="chip" onclick="quickCmd('Remind me to study DBMS in 20 minutes')">Remind DBMS</div>
        <div class="chip" onclick="quickCmd('Move cursor to the center of screen')">Center Cursor</div>
      </div>
      <div class="card" style="flex: 1; display: flex; flex-direction: column;">
        <div id="chat-log">
          <div class="msg spidy">Hello! I am SPIDY. Your mobile companion is securely connected to your desktop. How can I assist you?</div>
        </div>
        <div class="chat-input-bar">
          <button id="btn-mic" class="btn-circle btn-mic" onclick="toggleSpeech()" title="Voice Input">🎤</button>
          <input id="chat-text" class="chat-input" placeholder="Ask SPIDY to do anything..." onkeypress="if(event.key==='Enter') sendChat()">
          <button class="btn-circle btn-send" onclick="sendChat()" title="Send">➤</button>
        </div>
      </div>
    </div>

    <!-- TAB 2: TASKS -->
    <div id="tab-tasks" class="tab-content">
      <div class="task-hero">
        <div class="card-title">CURRENT EXECUTION STATUS</div>
        <div id="hero-state" class="task-status-text">IDLE</div>
        <div id="hero-detail" class="task-detail">Standing by on your desktop.</div>
        <button id="btn-abort" class="btn-cancel" onclick="cancelCurrentTask()" style="display: none;">Cancel Task</button>
      </div>
      <div class="card">
        <div class="card-title">RECENT ACTIVITY</div>
        <div id="recent-tasks-list" style="font-size: 0.88rem; color: var(--text-muted);">No recent tasks.</div>
      </div>
    </div>

    <!-- TAB 3: REMINDERS -->
    <div id="tab-reminders" class="tab-content">
      <div class="card">
        <div class="card-title">QUICK REMINDER</div>
        <div style="display: flex; gap: 8px;">
          <input id="rem-text-input" class="chat-input" placeholder="e.g. Study Python">
          <input id="rem-time-input" class="chat-input" style="max-width: 130px;" placeholder="in 20m">
          <button class="btn-circle btn-send" onclick="createQuickReminder()">+</button>
        </div>
      </div>
      <div class="card">
        <div class="card-title">ACTIVE SCHEDULES &amp; ALARMS</div>
        <div id="reminders-container">Loading reminders...</div>
      </div>
    </div>

    <!-- TAB 4: SYSTEM -->
    <div id="tab-system" class="tab-content">
      <div class="card">
        <div class="card-title">DESKTOP HOST METRICS</div>
        <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 12px; font-size: 0.9rem;">
          <div><strong>Host:</strong> <span id="sys-host">--</span></div>
          <div><strong>OS:</strong> <span id="sys-os">--</span></div>
          <div><strong>CPU:</strong> <span id="sys-cpu">--%</span></div>
          <div><strong>RAM:</strong> <span id="sys-ram">--%</span></div>
          <div><strong>Battery:</strong> <span id="sys-batt">--%</span></div>
          <div><strong>Gateway:</strong> <span style="color: var(--success);">v4.2 Secured</span></div>
        </div>
      </div>
      <div class="card">
        <button class="btn-cancel" style="width: 100%; border-radius: 12px;" onclick="forgetPairing()">Disconnect &amp; Re-pair Device</button>
      </div>
    </div>
  </main>

  <!-- PAIRING MODAL -->
  <div id="pair-modal" style="display: none;">
    <div class="modal-box">
      <h3 style="margin-bottom: 6px;">Pair with Desktop</h3>
      <p style="font-size: 0.82rem; color: var(--text-muted);">Enter the 6-digit PIN from your PC console or mobile_pairing.json</p>
      <input id="pin-field" class="pin-input" type="text" maxlength="6" placeholder="000000">
      <button class="btn-pair" onclick="submitPairing()">Connect Companion</button>
      <div id="pair-error" style="color: #f87171; font-size: 0.8rem; margin-top: 10px; display: none;"></div>
    </div>
  </div>

  <script>
    let authToken = localStorage.getItem("spidy_mobile_token") || "";
    let ws = null;
    let pcIsOnline = false;
    let heartbeatTimer = null;

    function switchTab(name) {
      document.querySelectorAll(".tab-btn").forEach(b => b.classList.remove("active"));
      document.querySelectorAll(".tab-content").forEach(c => c.classList.remove("active"));
      event.target.classList.add("active");
      document.getElementById("tab-" + name).classList.add("active");
      if (name === "reminders") loadReminders();
    }

    // Check token on startup
    if (!authToken) {
      document.getElementById("pair-modal").style.display = "flex";
    }

    async function submitPairing() {
      const pin = document.getElementById("pin-field").value.trim();
      const errEl = document.getElementById("pair-error");
      errEl.style.display = "none";
      try {
        const res = await fetch("/api/mobile/auth/pair", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ code: pin, client_name: navigator.userAgent.substring(0, 30) })
        });
        const data = await res.json();
        if (data.success && data.token) {
          authToken = data.token;
          localStorage.setItem("spidy_mobile_token", authToken);
          document.getElementById("pair-modal").style.display = "none";
          initWebSocket();
          checkHeartbeat();
        } else {
          errEl.textContent = data.detail || "Pairing failed.";
          errEl.style.display = "block";
        }
      } catch (err) {
        errEl.textContent = "Server unreachable. Make sure PC server is running.";
        errEl.style.display = "block";
      }
    }

    function forgetPairing() {
      localStorage.removeItem("spidy_mobile_token");
      location.reload();
    }

    // Heartbeat for PC Online / Offline detection
    async function checkHeartbeat() {
      try {
        const res = await fetch("/api/mobile/status");
        if (res.ok) {
          const st = await res.json();
          setOnlineState(true, st);
        } else {
          setOnlineState(false);
        }
      } catch {
        setOnlineState(false);
      }
    }

    function setOnlineState(online, data) {
      pcIsOnline = online;
      const pill = document.getElementById("pc-status");
      const txt = document.getElementById("status-text");
      if (online) {
        pill.className = "status-pill online";
        txt.textContent = "PC ONLINE";
        if (data) {
          document.getElementById("sys-host").textContent = data.hostname || "--";
          document.getElementById("sys-os").textContent = data.platform || "--";
          document.getElementById("sys-cpu").textContent = (data.cpu_percent || 0).toFixed(1) + "%";
          document.getElementById("sys-ram").textContent = (data.memory_percent || 0).toFixed(1) + "%";
          document.getElementById("sys-batt").textContent = data.battery ? data.battery.percent + "%" : "Plugged in";
          document.getElementById("hero-state").textContent = data.agent_state || "IDLE";
          document.getElementById("hero-detail").textContent = data.agent_message || "Standing by.";
          document.getElementById("btn-abort").style.display = (data.agent_state === "WORKING") ? "inline-block" : "none";
        }
      } else {
        pill.className = "status-pill offline";
        txt.textContent = "PC OFFLINE";
        document.getElementById("hero-state").textContent = "DISCONNECTED";
        document.getElementById("hero-detail").textContent = "Your PC assistant is unreachable. Check network connection.";
        document.getElementById("btn-abort").style.display = "none";
      }
    }

    // Live WebSocket connection
    function initWebSocket() {
      if (!authToken) return;
      const proto = location.protocol === "https:" ? "wss:" : "ws:";
      ws = new WebSocket(`${proto}//${location.host}/ws/mobile?token=${encodeURIComponent(authToken)}`);
      ws.onopen = () => checkHeartbeat();
      ws.onmessage = (evt) => {
        try {
          const msg = JSON.parse(evt.data);
          if (msg.type === "task_started") {
            appendChat("spidy", `⚡ Working on: "${msg.payload.query}"`);
            document.getElementById("hero-state").textContent = "WORKING";
            document.getElementById("hero-detail").textContent = msg.payload.query;
            document.getElementById("btn-abort").style.display = "inline-block";
          } else if (msg.type === "task_completed") {
            appendChat("spidy", `✅ ${msg.payload.result}`);
            document.getElementById("hero-state").textContent = "SUCCESS";
            document.getElementById("hero-detail").textContent = "Completed.";
            document.getElementById("btn-abort").style.display = "none";
          } else if (msg.type === "schedule_event" || msg.type === "schedule_created") {
            loadReminders();
          }
        } catch {}
      };
      ws.onclose = () => {
        setTimeout(initWebSocket, 3000);
      };
    }

    // Chat Execution
    function appendChat(role, text) {
      const log = document.getElementById("chat-log");
      const d = document.createElement("div");
      d.className = "msg " + role;
      d.textContent = text;
      log.appendChild(d);
      log.scrollTop = log.scrollHeight;
    }

    async function sendChat() {
      const input = document.getElementById("chat-text");
      const query = input.value.trim();
      if (!query) return;
      input.value = "";
      appendChat("user", query);

      if (!pcIsOnline) {
        appendChat("spidy", "Cannot execute: PC is currently offline.");
        return;
      }

      try {
        const res = await fetch("/api/mobile/task/submit", {
          method: "POST",
          headers: { "Content-Type": "application/json", "Authorization": "Bearer " + authToken },
          body: JSON.stringify({ query: query })
        });
        const data = await res.json();
        if (data.success) {
          appendChat("spidy", data.result || "Done.");
        } else {
          appendChat("spidy", "Error: " + (data.error || "Execution failed."));
        }
      } catch (e) {
        appendChat("spidy", "Request failed: " + e.message);
      }
    }

    function quickCmd(text) {
      document.getElementById("chat-text").value = text;
      sendChat();
    }

    async function cancelCurrentTask() {
      try {
        const res = await fetch("/api/mobile/task/cancel", {
          method: "POST",
          headers: { "Content-Type": "application/json", "Authorization": "Bearer " + authToken }
        });
        const data = await res.json();
        appendChat("spidy", data.message || "Task cancelled.");
        document.getElementById("btn-abort").style.display = "none";
        document.getElementById("hero-state").textContent = "IDLE";
      } catch (e) {
        alert("Failed to cancel: " + e.message);
      }
    }

    // Reminders
    async function loadReminders() {
      const cont = document.getElementById("reminders-container");
      try {
        const res = await fetch("/api/mobile/reminders", {
          headers: { "Authorization": "Bearer " + authToken }
        });
        const data = await res.json();
        const items = [...(data.reminders || []), ...(data.alarms || [])];
        if (items.length === 0) {
          cont.innerHTML = "<div style='color: var(--text-muted); font-size: 0.88rem;'>No active reminders or alarms configured.</div>";
          return;
        }
        cont.innerHTML = items.map(it => `
          <div class="rem-item">
            <div class="rem-info">
              <span class="rem-label">${it.label || "Reminder"}</span>
              <span class="rem-time">${it.target_time_iso || ""} (in ${Math.round((it.remaining_seconds||0)/60)}m)</span>
            </div>
            <button class="rem-del" onclick="deleteReminder('${it.id || it.alarm_id}')">Cancel</button>
          </div>
        `).join("");
      } catch (e) {
        cont.innerHTML = "<div style='color: #f87171;'>Failed to load reminders.</div>";
      }
    }

    async function createQuickReminder() {
      const t = document.getElementById("rem-text-input").value.trim();
      const s = document.getElementById("rem-time-input").value.trim();
      if (!t || !s) return;
      try {
        await fetch("/api/mobile/reminders", {
          method: "POST",
          headers: { "Content-Type": "application/json", "Authorization": "Bearer " + authToken },
          body: JSON.stringify({ label: t, time_str: s, type: "reminder" })
        });
        document.getElementById("rem-text-input").value = "";
        document.getElementById("rem-time-input").value = "";
        loadReminders();
      } catch (e) {
        alert("Error: " + e.message);
      }
    }

    async function deleteReminder(id) {
      try {
        await fetch("/api/mobile/reminders/" + id, {
          method: "DELETE",
          headers: { "Authorization": "Bearer " + authToken }
        });
        loadReminders();
      } catch (e) {
        alert("Error deleting reminder: " + e.message);
      }
    }

    // Voice Input via Web Speech API
    let recognizer = null;
    let isRecording = false;
    function toggleSpeech() {
      const btn = document.getElementById("btn-mic");
      if (!('webkitSpeechRecognition' in window || 'SpeechRecognition' in window)) {
        alert("Web Speech API is not supported on this mobile browser. Type your command instead.");
        return;
      }
      if (isRecording) {
        if (recognizer) recognizer.stop();
        isRecording = false;
        btn.classList.remove("recording");
        return;
      }
      const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
      recognizer = new SpeechRecognition();
      recognizer.continuous = false;
      recognizer.interimResults = false;
      recognizer.lang = 'en-US';

      recognizer.onstart = () => {
        isRecording = true;
        btn.classList.add("recording");
      };
      recognizer.onresult = (evt) => {
        const transcript = evt.results[0][0].transcript;
        document.getElementById("chat-text").value = transcript;
        sendChat();
      };
      recognizer.onerror = () => {
        isRecording = false;
        btn.classList.remove("recording");
      };
      recognizer.onend = () => {
        isRecording = false;
        btn.classList.remove("recording");
      };
      recognizer.start();
    }

    // Start background polling
    setInterval(checkHeartbeat, 5000);
    checkHeartbeat();
    if (authToken) initWebSocket();
  </script>
</body>
</html>
"""


@mobile_router.get("/app", response_class=HTMLResponse)
async def serve_mobile_app():
    """Serve the responsive mobile companion single-page app."""
    return HTMLResponse(content=MOBILE_HTML, status_code=200)
