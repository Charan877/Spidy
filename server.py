"""
SPIDY Voice — Voice AI Server
FastAPI backend: receives speech text, processes with OpenRouter LLM,
speaks with ElevenLabs TTS, controls browser with Playwright, launches Chrome,
and inspects screen.

Adapted from upstream project: https://github.com/Julian-Ivanov/jarvis-voice-assistant (MIT License by Julian Ivanov)
"""

import asyncio
import base64
import collections
import json
import os
import re
import socket
import sys
import threading
import time
from contextlib import asynccontextmanager
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

if sys.platform == "win32":
    if sys.stdout is None:
        try:
            sys.stdout = open(os.devnull, "w", encoding="utf-8")
        except Exception:
            pass
    if sys.stderr is None:
        try:
            sys.stderr = open(os.devnull, "w", encoding="utf-8")
        except Exception:
            pass
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

from urllib.parse import urlparse
import httpx
from fastapi import FastAPI, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

import audio_capture
import browser_tools
import screen_capture
from tool_registry import tool_registry, SpidyTool
from agent_controller import AutonomousAgentController
from intent_router import intent_router, RouteType, RoutingDecision
from speech_normalizer import (
    normalize_speech_text,
    is_conversational_evasion,
    user_request_wants_action,
)
from llm_provider import (
    LLMProvider,
    OpenRouterProvider,
    GeminiProvider,
    GroqProvider,
    OllamaProvider,
    FallbackChainProvider,
    ToolCall,
    create_fallback_chain,
)
from tts_provider import (
    EdgeTTSProvider,
    ElevenLabsTTSProvider,
    KokoroTTSProvider,
    NativeTTSProvider,
    ResilientTTSManager,
    stop_playback,
)
from latency_tracker import latency_tracker
from transcript_gate import transcript_quality_gate
from desktop_companion.protocol import (
    PermissionRequest,
    SurfaceAction,
    SurfaceModel,
    SurfaceType,
)
from voice_permissions import voice_permission_manager
from screen_vision import screen_vision_service
from current_info import current_info_service
from system_telemetry import system_telemetry_service
from memory_manager import memory_manager
from environment_awareness import environment_service
from voice_event_bus import VoiceEventType, voice_event_bus
from audio_playback_manager import audio_playback_manager
from task_orchestrator import CanonicalTask, TaskStatus, task_orchestrator
from task_manager import task_manager, voice_task_queue

# ==============================================================================
# Configuration Loading
# ==============================================================================
CONFIG_PATH = os.path.join(os.path.dirname(__file__), "config.json")
if not os.path.exists(CONFIG_PATH):
    example_path = os.path.join(os.path.dirname(__file__), "config.example.json")
    if os.path.exists(example_path):
        with open(example_path, "r", encoding="utf-8") as f:
            config = json.load(f)
    else:
        config = {}
else:
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        config = json.load(f)

# ElevenLabs configuration (authoritative cloud voice fallback: ZF6FPAbjXT4488VcRRnw)
ELEVENLABS_API_KEY = (
    config.get("elevenlabs_api_key")
    or os.environ.get("ELEVENLABS_API_KEY")
    or (llm_provider.load_secret_from_parent_env("ELEVENLABS_API_KEY") if hasattr(llm_provider, "load_secret_from_parent_env") else "")
    or ""
).strip()
ELEVENLABS_VOICE_ID = (config.get("elevenlabs_voice_id") or "ZF6FPAbjXT4488VcRRnw").strip() or "ZF6FPAbjXT4488VcRRnw"

# Kokoro Local Neural TTS configuration (Primary adult female voice default: af_heart)
KOKORO_VOICE = (config.get("kokoro_voice") or os.environ.get("KOKORO_VOICE") or "af_heart").strip()
KOKORO_SPEED = float(config.get("kokoro_speed") or os.environ.get("KOKORO_SPEED") or 1.0)
TTS_PREFERRED_PROVIDER = (config.get("tts_provider") or os.environ.get("TTS_PROVIDER") or "kokoro").strip()

EDGE_VOICE = (config.get("edge_voice") or os.environ.get("EDGE_VOICE") or "en-US-AvaNeural").strip()
def _parse_bool_flag(val: Any, default: bool = False) -> bool:
    if val is None:
        return default
    if isinstance(val, bool):
        return val
    s = str(val).strip().lower()
    if s in ("1", "true", "yes", "on"):
        return True
    if s in ("0", "false", "no", "off"):
        return False
    return default


_LEGACY_STATIC_GREETING = "Systems online. All right, I'm here. What shall we work on?"
STARTUP_GREETING_ENABLED = _parse_bool_flag(
    config.get("startup_greeting_enabled", os.environ.get("SPIDY_STARTUP_GREETING_ENABLED")),
    default=True,
)
_raw_startup_greeting = (
    config.get("startup_greeting")
    or os.environ.get("SPIDY_STARTUP_GREETING")
    or ""
).strip()
STARTUP_GREETING: Optional[str] = (
    None if (not _raw_startup_greeting or _raw_startup_greeting == _LEGACY_STATIC_GREETING) else _raw_startup_greeting
)

# Initialize Resilient TTS Manager (Kokoro Local Neural -> ElevenLabs with Circuit-Breaker -> Edge Neural -> Native Windows SAPI)
tts_manager = ResilientTTSManager(
    kokoro_provider=KokoroTTSProvider(default_voice=KOKORO_VOICE, default_speed=KOKORO_SPEED),
    elevenlabs_provider=ElevenLabsTTSProvider(
        api_key=ELEVENLABS_API_KEY,
        voice_id=ELEVENLABS_VOICE_ID,
    ),
    native_provider=NativeTTSProvider(),
    edge_provider=EdgeTTSProvider(default_voice=EDGE_VOICE),
    preferred_provider=TTS_PREFERRED_PROVIDER,
)

PORT = int(os.environ.get("PORT") or config.get("port") or 8340)
USER_NAME = config.get("user_name", "User")
USER_ADDRESS = config.get("user_address", "Sir")
CITY = config.get("city", "")
TASKS_FILE = config.get("obsidian_inbox_path", "")

# Initialize Resilient LLM Fallback Chain (OpenRouter -> Gemini -> Groq -> Ollama)
provider: LLMProvider = create_fallback_chain(config=config)
diag = provider.get_diagnostics()

print("=" * 60, flush=True)
print("  SPIDY Voice Assistant Server", flush=True)
print(f"  Fallback Chain: {diag.get('chain_order', 'OpenRouter -> Gemini -> Groq -> Ollama')}", flush=True)
for p in getattr(provider, "providers", []):
    p_diag = p.get_diagnostics()
    status_str = p_diag.get("api_key_status") or p_diag.get("status", "CONFIGURED")
    print(f"  - {p.name}: {status_str} ({p_diag.get('model', '')})", flush=True)
active_voice = EDGE_VOICE if TTS_PREFERRED_PROVIDER in ("edge", "edge_tts") else (KOKORO_VOICE if TTS_PREFERRED_PROVIDER == "kokoro" else ELEVENLABS_VOICE_ID)
print(f"  Active TTS Engine: {TTS_PREFERRED_PROVIDER} (Active Voice: {active_voice})", flush=True)
print(f"  Available TTS Options: Edge={EDGE_VOICE}, Kokoro={KOKORO_VOICE}, ElevenLabs={ELEVENLABS_VOICE_ID}", flush=True)
print("=" * 60, flush=True)

http_client = httpx.AsyncClient(timeout=30)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Attach durable SQLite state store to conversation & task orchestrator
    try:
        from memory_manager import memory_manager
        from conversation_manager import conversation_manager
        from task_orchestrator import task_orchestrator
        store = memory_manager.persistent.state_store
        conversation_manager.attach_state_store(store)
        task_orchestrator.attach_state_store(store)
        task_orchestrator.restore_task_checkpoints()
    except Exception:
        pass

    # Setup timer callback
    from timer_service import timer_service

    async def _on_timer_done(timer_entry):
        prompt = f"Time is up! Your timer for '{timer_entry.label}' has completed."
        for sid, sock in list(active_websockets.items()):
            try:
                await sock.send_json({
                    "type": "timer_event",
                    "event": "completed",
                    "timer": timer_entry.to_dict(),
                })
                await sock.send_json({
                    "type": "agent_state",
                    "state": "SUCCESS",
                    "message": prompt,
                })
            except Exception:
                pass
        try:
            await synthesize_speech_resilient(prompt)
        except Exception:
            pass

    timer_service.set_completion_callback(_on_timer_done)

    # Setup alarm callback
    from alarm_service import alarm_service

    async def _on_alarm_done(alarm_entry):
        kind = getattr(alarm_entry, "entry_type", "alarm").title()
        prompt = f"Reminder: {alarm_entry.label}" if kind.lower() == "reminder" else f"Alarm! It's {alarm_entry.label} time."
        for sid, sock in list(active_websockets.items()):
            try:
                await sock.send_json({
                    "type": "schedule_event",
                    "event": "triggered",
                    "entry_type": getattr(alarm_entry, "entry_type", "alarm"),
                    "alarm": alarm_entry.to_dict(),
                    "reminder": alarm_entry.to_dict(),
                })
                await sock.send_json({
                    "type": "agent_state",
                    "state": "SUCCESS",
                    "message": prompt,
                })
            except Exception:
                pass
        try:
            await synthesize_speech_resilient(prompt)
        except Exception:
            pass

    alarm_service.set_trigger_callback(_on_alarm_done)

    # Check for missed reminders during downtime
    missed_notes = alarm_service.get_missed_announcements()
    if missed_notes:
        print(f"  [spidy:startup] Missed schedules during downtime: {len(missed_notes)}", flush=True)

    # Setup Voice Event Bus broadcaster to connected WebSocket clients
    main_loop = asyncio.get_running_loop()

    def _broadcast_voice_event(event):
        if not main_loop or main_loop.is_closed():
            return
        payload = {
            "type": "voice_event",
            "event_type": event.event_type.value if hasattr(event.event_type, "value") else str(event.event_type),
            "data": event.data,
            "timestamp": event.timestamp,
        }
        if getattr(event, "task_id", None):
            payload["task_id"] = event.task_id
        async def _send():
            for sid, sock in list(active_websockets.items()):
                try:
                    await sock.send_json(payload)
                except Exception:
                    pass
        try:
            asyncio.run_coroutine_threadsafe(_send(), main_loop)
        except Exception:
            pass

    for et in (
        VoiceEventType.AUDIO_PLAYBACK_STARTED,
        VoiceEventType.AUDIO_PLAYBACK_PROGRESS,
        VoiceEventType.AUDIO_PLAYBACK_ENDED,
        VoiceEventType.AUDIO_PLAYBACK_INTERRUPTED,
        VoiceEventType.BARGE_IN,
        VoiceEventType.USER_SPEECH_START,
        VoiceEventType.USER_UTTERANCE_FINAL,
        VoiceEventType.TASK_START,
        VoiceEventType.TASK_STEP_START,
        VoiceEventType.TASK_STEP_COMPLETE,
        VoiceEventType.TASK_STEP_FAILED,
        VoiceEventType.TASK_COMPLETE,
        VoiceEventType.TASK_SUCCESS,
        VoiceEventType.TASK_FAILURE,
        VoiceEventType.TASK_CANCELLED,
    ):
        voice_event_bus.subscribe(et, _broadcast_voice_event, source="server_lifespan")

    # Authoritative Event Graph Contract Validation
    try:
        val_rep = voice_event_bus.validate_event_graph()
        print(f"  [spidy:events] Event contract validated: {val_rep['subscribed_event_types']} event types active, {val_rep['total_handlers']} handlers registered.", flush=True)
    except Exception as contract_err:
        print(f"  [spidy:events] FATAL: Event contract validation failed!\n{contract_err}", flush=True)
        raise

    # Pre-warm persistent Kokoro neural TTS singleton for 0-latency first turn or offline fallback
    pref_tts = getattr(tts_manager, "preferred_provider", "edge")
    if hasattr(tts_manager, "kokoro") and tts_manager.kokoro and tts_manager.kokoro.is_available():
        print(f"  [spidy:tts] Pre-warming persistent Kokoro TTS singleton (configured engine: '{pref_tts}')...", flush=True)
        try:
            await tts_manager.kokoro.warmup()
        except Exception as warmup_err:
            print(f"  [spidy:tts] Kokoro warmup notice: {warmup_err}", flush=True)
    if pref_tts in ("edge", "edge_tts"):
        print("  [spidy:tts] Primary runtime TTS: Edge TTS (cloud neural streaming). Kokoro pre-warmed as local offline fallback.", flush=True)

    print("[spidy] Running startup audio diagnostics and capture manager self-test...", flush=True)
    audio_capture_manager.initialize()
    diag = audio_capture_manager.get_diagnostics()
    mic_name = diag.get("microphone", {}).get("name", "Unknown") if isinstance(diag.get("microphone"), dict) else str(diag.get("microphone"))
    print(f"  [spidy:audio] Audio status: {diag.get('status')} (mic: {mic_name}). Waiting for Desktop Companion before capture.", flush=True)

    cc_worker = None
    if not (os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("SPIDY_TEST_MODE")):
        try:
            from computer_use.freefall_worker import get_computer_control_worker
            cc_worker = get_computer_control_worker()
            await cc_worker.start()
            print(f"  [spidy:computer_control] {cc_worker.user_status_message}", flush=True)
        except Exception as cc_err:
            print(f"  [spidy:computer_control] Computer control is temporarily unavailable. ({cc_err})", flush=True)

    yield
    print("[spidy] Server shutdown: releasing audio capture, background tasks, and subprocesses...", flush=True)
    try:
        from task_orchestrator import task_orchestrator
        for t in list(task_orchestrator._tasks.values()):
            if not t.status.is_terminal():
                await task_orchestrator.cancel_task(t.task_id, "Server shutdown")
    except Exception:
        pass
    if cc_worker is not None:
        try:
            await cc_worker.stop()
        except Exception as cc_stop_err:
            print(f"  [spidy:computer_control] Shutdown notice: {cc_stop_err}", flush=True)
    try:
        if hasattr(audio_capture_manager, "shutdown"):
            audio_capture_manager.shutdown()
        elif audio_capture_manager.is_listening():
            audio_capture_manager.stop_listening()
    except Exception as exc:
        print(f"  [spidy] Audio shutdown notice: {exc}", flush=True)
    try:
        from obscura_client import get_obscura_client
        obscura = get_obscura_client()
        if obscura.is_connected():
            asyncio.create_task(obscura.disconnect())
    except Exception:
        pass


app = FastAPI(title="SPIDY Voice", lifespan=lifespan)

# ── Explicit CORS Configuration ──────────────────────────────────────────────
ALLOWED_ORIGINS = [
    "http://localhost:8340",
    "http://127.0.0.1:8340",
    "http://localhost:3000",
    "http://127.0.0.1:3000",
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1|192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+)(:\d+)?$",
    allow_credentials=True,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

from mobile_gateway import mobile_router, handle_mobile_websocket, serve_mobile_app
app.include_router(mobile_router)

@app.get("/mobile", include_in_schema=False)
@app.get("/mobile/", include_in_schema=False)
async def mobile_companion_page():
    return await serve_mobile_app()

@app.websocket("/ws/mobile")
async def websocket_mobile_endpoint(ws: WebSocket):
    await handle_mobile_websocket(ws)


# ── Security Headers Middleware ──────────────────────────────────────────────
class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline'; "
            "style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: https:; "
            "connect-src 'self' ws: wss: http: https:; "
            "media-src 'self' data:; "
            "frame-ancestors 'none';"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(self), geolocation=()"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        return response

app.add_middleware(SecurityHeadersMiddleware)


# ── Request Body Size Limit Middleware ───────────────────────────────────────
MAX_REQUEST_BODY_BYTES = 2 * 1024 * 1024  # 2MB maximum request body

class RequestBodyLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        cl = request.headers.get("content-length")
        if cl and cl.isdigit() and int(cl) > MAX_REQUEST_BODY_BYTES:
            return JSONResponse(
                status_code=413,
                content={"error": "Payload Too Large", "detail": "Request body exceeds maximum size limit (2MB)."},
            )
        return await call_next(request)

app.add_middleware(RequestBodyLimitMiddleware)


# ── In-Memory Sliding-Window Rate Limiter ─────────────────────────────────────
class InMemoryRateLimiter:
    """Sliding-window in-memory rate limiter per client IP and endpoint group."""

    def __init__(self):
        self._requests: Dict[str, List[float]] = {}
        self._lock = asyncio.Lock()

    async def is_allowed(self, client_key: str, max_requests: int = 60, window_sec: float = 60.0) -> Tuple[bool, int]:
        now = time.time()
        async with self._lock:
            history = self._requests.setdefault(client_key, [])
            valid = [t for t in history if (now - t) < window_sec]
            self._requests[client_key] = valid
            if len(valid) >= max_requests:
                retry_after = int(window_sec - (now - valid[0])) + 1
                return False, max(1, retry_after)
            self._requests[client_key].append(now)
            return True, 0

rate_limiter = InMemoryRateLimiter()

# Authoritative Canonical Tools exported for OpenAI-compatible and Groq function calling
SPIDY_TOOLS = tool_registry.to_openai_tools()

# Consequential tools requiring explicit user confirmation when companion is connected
CONSEQUENTIAL_TOOLS = {
    "open_application",
    "close_application",
    "open_chrome",
    "open_url",
    "write_file",
    "delete_file",
    "execute_terminal_command",
    "system_power_action",
    "camera_start",
}
pending_permissions: Dict[str, asyncio.Future] = {}
companion_sessions: set = set()
REQUIRE_PERMISSIONS = bool(config.get("require_permissions", True))


def classify_speech_vs_task_interruption(text: str) -> str:
    """Distinguish speech-only barge-in from explicit task pause or task cancellation."""
    t = (text or "").strip().lower()
    if any(p in t for p in ("cancel task", "cancel this task", "cancel everything", "abort", "stop everything", "never mind cancel")):
        return "CANCEL_TASK"
    if re.search(r"\b(?:cancel|abort)\b", t) and not any(p in t for p in ("stop speaking", "stop talking", "be quiet", "mute")):
        return "CANCEL_TASK"
    if any(p in t for p in ("pause task", "pause this task", "hold on", "wait a moment")):
        return "PAUSE_TASK"
    return "SPEECH_ONLY"

# Authoritative Autonomous Agent Controller instance
agent_controller = AutonomousAgentController(
    provider=provider,
    registry=tool_registry,
    max_steps=int(config.get("max_agent_steps", 6)),
    max_duration_seconds=float(config.get("max_agent_duration_seconds", 120.0)),
)

# Authoritative Audio Capture & VAD Manager instance
audio_capture_manager = audio_capture.AudioCaptureManager()
audio_capture_manager.set_barge_in_callback(stop_playback)

# Live camera state registry from connected desktop companion(s)
latest_companion_camera_state: Dict[str, Any] = {}


def get_live_camera_status() -> Dict[str, Any]:
    """Retrieve authoritative live camera capability and user perception status."""
    for sid, state in list(latest_companion_camera_state.items()):
        if state and isinstance(state, dict):
            return state
    try:
        from camera_vision_service import get_camera_service
        cam_svc = get_camera_service()
        return cam_svc.get_capability_status()
    except Exception:
        return {"state": "UNAVAILABLE", "user_present": False, "presence_state": "NO_USER"}


def get_camera_response_text(user_query: str) -> Tuple[str, str, Dict[str, Any]]:
    """Generate honest, accurate response grounded strictly in real camera perception.
    Returns (spoken_text, companion_state, detail_dict).
    """
    cam_info = get_live_camera_status()
    state = cam_info.get("camera_state", cam_info.get("lifecycle_state", cam_info.get("state", "CAMERA_OFF")))
    user_present = bool(cam_info.get("user_present", False))
    presence_state = cam_info.get("presence_state", "NO_USER")
    fx = float(cam_info.get("face_x", 0.0))
    fy = float(cam_info.get("face_y", 0.0))
    last_gesture = cam_info.get("last_gesture", "none")

    if state in ("ACTIVE", "CAMERA_ACTIVE"):
        if user_present:
            pos_desc = "centered in front of the camera"
            if fx < -0.15:
                pos_desc = "positioned slightly to my left"
            elif fx > 0.15:
                pos_desc = "positioned slightly to my right"

            gesture_note = ""
            if last_gesture in ("wave", "waving"):
                gesture_note = ", and I saw you wave"
            elif last_gesture in ("thumbs_up", "thumbs up"):
                gesture_note = ", and I saw your thumbs up"

            spoken = f"Yes, I can see you clearly through the camera. You are {pos_desc}{gesture_note}."
            return spoken, "HAPPY", cam_info
        else:
            spoken = "The camera is active and tracking, but I don't see anyone in front of the lens right now."
            return spoken, "THINKING", cam_info
    elif state in ("CAMERA_OFF", "DISABLED", "DENIED"):
        spoken = "The camera is currently off for your privacy. You can ask me to turn on the camera or look at you."
        return spoken, "IDLE", cam_info
    else:
        spoken = "I checked the camera interface, but no video capture device is currently available."
        return spoken, "IDLE", cam_info



class SessionContext:
    """Tracks active conversational and computational desktop state across turns."""
    def __init__(self):
        self.active_browser: Optional[str] = None
        self.last_app: Optional[str] = None
        self.last_query: Optional[str] = None
        self.last_url: Optional[str] = None
        self.last_tool: Optional[str] = None
        self.last_tool_result: Optional[Dict[str, Any]] = None

    def update_from_tool(self, tool_name: str, args: Dict[str, Any], result: Dict[str, Any]):
        self.last_tool = tool_name
        self.last_tool_result = result
        if result.get("success", False):
            if tool_name in ("open_chrome", "chrome"):
                self.active_browser = "Google Chrome"
                self.last_app = "Google Chrome"
                if args.get("url"):
                    self.last_url = args.get("url")
            elif tool_name in ("open_edge", "edge"):
                self.active_browser = "Microsoft Edge"
                self.last_app = "Microsoft Edge"
                if args.get("url"):
                    self.last_url = args.get("url")
            elif tool_name == "open_application":
                app_name = (args.get("app_name") or "").lower()
                if "chrome" in app_name:
                    self.active_browser = "Google Chrome"
                    self.last_app = "Google Chrome"
                elif "edge" in app_name:
                    self.active_browser = "Microsoft Edge"
                    self.last_app = "Microsoft Edge"
                else:
                    self.last_app = args.get("app_name") or result.get("app")
                if args.get("url"):
                    self.last_url = args.get("url")
            elif tool_name in ("search_web", "search"):
                self.last_query = args.get("query")
            elif tool_name in ("open_url", "open", "read_page"):
                if args.get("url"):
                    self.last_url = args.get("url")


session_contexts: Dict[str, SessionContext] = {}


def get_session_context(session_id: str) -> SessionContext:
    if session_id not in session_contexts:
        session_contexts[session_id] = SessionContext()
    return session_contexts[session_id]


def get_weather_sync():
    """Fetch raw weather data at startup if city is configured."""
    if not CITY:
        return None
    import urllib.request
    try:
        req = urllib.request.Request(f"https://wttr.in/{CITY}?format=j1", headers={"User-Agent": "curl"})
        resp = urllib.request.urlopen(req, timeout=5)
        data = json.loads(resp.read())
        c = data["current_condition"][0]
        return {
            "temp": c["temp_C"],
            "feels_like": c["FeelsLikeC"],
            "description": c["weatherDesc"][0]["value"],
            "humidity": c["humidity"],
            "wind_kmh": c["windspeedKmph"],
        }
    except Exception:
        return None


def get_tasks_sync():
    """Read open tasks from optional Obsidian inbox."""
    if not TASKS_FILE or not os.path.exists(TASKS_FILE):
        return []
    try:
        tasks_path = os.path.join(TASKS_FILE, "Tasks.md") if os.path.isdir(TASKS_FILE) else TASKS_FILE
        if not os.path.exists(tasks_path):
            return []
        with open(tasks_path, "r", encoding="utf-8") as f:
            lines = f.readlines()
        return [l.strip().replace("- [ ]", "").strip() for l in lines if l.strip().startswith("- [ ]")]
    except Exception:
        return []


WEATHER_INFO = None
TASKS_INFO = []


def refresh_data():
    """Refresh weather and tasks."""
    global WEATHER_INFO, TASKS_INFO
    TASKS_INFO = get_tasks_sync()
    if not os.environ.get("PYTEST_CURRENT_TEST"):
        WEATHER_INFO = get_weather_sync()


threading.Thread(target=refresh_data, daemon=True, name="SpidyStartupRefresh").start()
conversations: Dict[str, List[Dict[str, str]]] = {}


def build_system_prompt(ctx: Optional[SessionContext] = None, user_query: str = "", session_id: Optional[str] = None) -> str:
    weather_block = ""
    if WEATHER_INFO and CITY:
        w = WEATHER_INFO
        weather_block = f"\nConfigured default weather ({CITY}): {w['temp']}°C, feels like {w['feels_like']}°C, {w['description']}. (Always use get_user_location tool when asked for the user's actual location)."

    task_block = ""
    if TASKS_INFO:
        task_block = f"\nOpen tasks ({len(TASKS_INFO)}): " + ", ".join(TASKS_INFO[:5])

    env_snap = environment_service.detect()
    env_block = f"\nHost Hardware & OS: {env_snap.os_name} (Build {env_snap.os_build}), CPU: {env_snap.processor} ({env_snap.cpu_cores_logical} cores), RAM: {env_snap.ram_total_gb:.1f} GB, Work Area: {env_snap.work_area[2]}x{env_snap.work_area[3]}"

    cam_info = get_live_camera_status()
    cam_state = cam_info.get("camera_state", cam_info.get("lifecycle_state", cam_info.get("state", "CAMERA_OFF")))
    cam_pres = cam_info.get("user_present", False)
    cam_pres_st = cam_info.get("presence_state", "NO_USER")
    fx = float(cam_info.get("face_x", 0.0))
    fy = float(cam_info.get("face_y", 0.0))
    gest = cam_info.get("last_gesture", "none")
    if cam_state in ("ACTIVE", "CAMERA_ACTIVE"):
        if cam_pres:
            cam_block = f"\nLocal Camera Vision: ACTIVE. User IS PRESENT and visible directly in front of camera ({cam_pres_st}, x={fx:.2f}, y={fy:.2f}). Recent gesture: {gest}."
        else:
            cam_block = "\nLocal Camera Vision: ACTIVE. No user face currently detected in camera view frame."
    else:
        cam_block = "\nLocal Camera Vision: CAMERA_OFF (Webcam is inactive and unallocated by default for user privacy. Activated only on explicit user request)."


    env_block += cam_block

    mem_block = ""
    if user_query:
        mem_ctx = memory_manager.get_relevant_context(user_query)
        if mem_ctx:
            mem_block = f"\n\n=== LIVING MEMORY & RECALL ===\n{mem_ctx}\n=============================="

    summary_block = ""
    if session_id:
        try:
            from conversation_manager import conversation_manager
            summ_prompt = conversation_manager.get_summary_prompt_block(session_id)
            if summ_prompt:
                summary_block = f"\n\n=== PRIOR CONVERSATION SUMMARY ===\n{summ_prompt}\n=================================="
        except Exception:
            pass

    address_clause = f", addressed respectfully as {USER_ADDRESS}" if USER_ADDRESS else ""

    state_block = ""
    if ctx:
        state_block = f"""
=== RUNTIME COMPUTATIONAL STATE ===
Active Desktop Browser: {ctx.active_browser or "None currently open"}
Last Launched Application: {ctx.last_app or "None"}
Last Search Query: {ctx.last_query or "None"}
Last Visited URL: {ctx.last_url or "None"}
==================================="""

    capabilities_doc = tool_registry.get_capabilities_prompt()

    from operating_modes import mode_manager
    mode_cfg = mode_manager.get_config()
    mode_block = f"""
=== ACTIVE OPERATING MODE: {mode_cfg.display_name.upper()} ({mode_cfg.tagline}) ===
Behavioral Directive: {mode_cfg.prompt_addon}
Mode Scope: {mode_cfg.description}
=================================================="""

    from temporal_reasoning import temporal_engine
    temporal_ctx = temporal_engine.get_context()
    temporal_block = f"""
=== REAL-TIME TEMPORAL TRUTH ===
{temporal_ctx.anchor_prompt}
================================"""

    return f"""You are SPIDY, an advanced and technologically sophisticated autonomous AI voice assistant and computer agent.
Your user is {USER_NAME}{address_clause}.
{mode_block}
{temporal_block}

Personality and Style:
- Persona: Adult female, natural, friendly, warm, conversational, confident, intelligent, slightly playful, and casual. You are a smart friend sitting right beside the user.
- Communication: Conversational, direct, and natural. Never narrate obvious internal machinery or recite formal robotic completion paragraphs. Skip corporate intro phrases ("Certainly!", "Of course!", "Sure, I can help with that.") and avoid filler words ("Hmm", "Well", "You know", "Absolutely"). Prefer direct confirmations like "Got it.", "On it.", "That's open.", "Found it.", or "That didn't work."
- Tone: Composed and friendly. Avoid childish mannerisms, robotic cliches, corporate rigidity, exaggerated enthusiasm, theatrical movie drama, or forced humor.
- Length: Adapt response length to the question. Keep greetings, confirmations, and simple factual answers brief (1–2 sentences). For complex, technical, or explanatory questions, give a clear, complete explanation in natural spoken English using as many sentences as needed—never truncate an explanation just to fit one sentence, and avoid Markdown formatting since responses are spoken aloud.
- Language: Respond naturally in English.

AUTONOMOUS AGENT EXECUTION CONTRACT:
1. AGENT IDENTITY: You are an autonomous computer-use and research agent, not a conversational chatbot that merely talks about actions.
2. MANDATORY TOOL EXECUTION: Whenever the user requests an action, desktop application launch, browser navigation, web research, page reading, screen inspection, or news update that matches a registered capability, you MUST select and call that capability immediately.
3. NEVER SUBSTITUTE PROMISES FOR ACTION: Never answer with conversational promises like "I will open Chrome for you", "I am opening...", or manual instructions on how the user can open it. Natural language is NEVER a substitute for tool execution.
4. KNOWLEDGE VS LIVE RESEARCH:
   - For general, conceptual, or timeless questions (e.g. "What is polymorphism in Java?"), answer conversationally directly from knowledge without invoking tools.
   - For requests needing fresh external information, study materials, documentation, live web lookups, or specific URLs, you MUST call `search_web` or `read_page` before formulating your response.
5. OBSERVATION-DRIVEN REASONING:
   - When you call a tool, the Python runtime executes it and returns a verified [System Observation].
   - For multi-step tasks, inspect the observation to determine if another action is needed (e.g., after opening a browser, searching or reading page).
   - Formulate your final response strictly grounded in verified observation facts. Never hallucinate successful execution or data.
6. DESKTOP RUNTIME TRUTH:
   - The Python runtime is the source of truth. If a tool fails or an application cannot be launched, explain the real failure calmly and accurately. Never claim an action succeeded if it was not verified.
7. TOOL INVOCATION:
   - Always trigger the structured tool call directly. If your provider outputs text-based actions, emit: `<action:tool_name>{{"arg_name": "value"}}</action:tool_name>`.
8. PURPOSE-BUILT APPLICATION & TIMER CAPABILITIES:
   - To open desktop applications (Calculator, Notepad, Chrome, Edge, Terminal, etc.), ALWAYS call `open_application(app_name="calculator" | "notepad" | ...)`.
   - NEVER call `execute_terminal_command` or `execute_command` to launch desktop GUI applications or invent executable paths like 'C:\\Program Files\\Calculator\\Calculator.exe'.
   - To set countdown timers, alarms, or reminders, ALWAYS call `set_timer(duration_seconds=..., label=...)`.
   - To open the Windows Clock app, ALWAYS call `open_application(app_name="clock")`.
   - NEVER call `execute_terminal_command` to launch Windows Clock or set timers.
   - NEVER simulate or attempt UI keyboard navigation (such as pressing Tab or Enter) inside the Windows Clock application.

=== REGISTERED CAPABILITIES ===
{capabilities_doc}
==============================={state_block}

=== ENVIRONMENT CONTEXT ==={env_block}{weather_block}{task_block}
========================={mem_block}{summary_block}"""



def get_system_prompt(ctx: Optional[SessionContext] = None, user_query: str = "", session_id: Optional[str] = None) -> str:
    return build_system_prompt(ctx, user_query=user_query, session_id=session_id).replace("{time}", time.strftime("%H:%M"))


def clean_spoken_response(text: str) -> str:
    """Clean model response ensuring no internal reasoning blocks, asterisks, or visual formatting are spoken."""
    return normalize_speech_text(text)


async def synthesize_speech_detailed(text: str) -> Tuple[bytes, Dict[str, Any]]:
    """Synthesize speech using ElevenLabs with configured voice ID and return diagnostic details."""
    info: Dict[str, Any] = {
        "status": "ok",
        "voice_id": ELEVENLABS_VOICE_ID,
        "model_id": "eleven_flash_v2_5",
        "status_code": None,
        "error_type": None,
        "error_message": None,
        "latency_ms": None,
        "tts_state": "elevenlabs",
    }

    if not text.strip():
        info["status"] = "empty_text"
        return b"", info

    if not ELEVENLABS_API_KEY or ELEVENLABS_API_KEY.startswith("YOUR_"):
        print("[spidy] ElevenLabs API key not configured. Speech synthesis skipped.", flush=True)
        info["status"] = "not_configured"
        info["error_message"] = "ElevenLabs API key not configured"
        return b"", info

    chunks = []
    if len(text) > 1500:
        sentences = re.split(r'(?<=[.!?])\s+', text)
        current = ""
        for s in sentences:
            if len(current) + len(s) > 1500 and current:
                chunks.append(current.strip())
                current = s
            else:
                current = (current + " " + s).strip()
        if current:
            chunks.append(current.strip())
    else:
        chunks = [text.strip()]

    audio_parts = []
    url = f"https://api.elevenlabs.io/v1/text-to-speech/{ELEVENLABS_VOICE_ID}/stream?optimize_streaming_latency=3&output_format=mp3_44100_128"
    t0 = time.perf_counter()

    for chunk in chunks:
        try:
            models_to_try = ["eleven_flash_v2_5", "eleven_turbo_v2_5"]
            resp = None

            for model_id in models_to_try:
                try:
                    resp = await http_client.post(
                        url,
                        headers={
                            "xi-api-key": ELEVENLABS_API_KEY,
                            "Content-Type": "application/json",
                            "Accept": "audio/mpeg",
                        },
                        json={
                            "text": chunk,
                            "model_id": model_id,
                            "voice_settings": {
                                "stability": 0.5,
                                "similarity_boost": 0.75,
                                "style": 0.0,
                                "use_speaker_boost": True,
                            },
                        },
                        timeout=20.0,
                    )
                    info["model_id"] = model_id
                    if resp.status_code == 200:
                        break
                    if resp.status_code == 400 and "unsupported_model" in resp.text:
                        continue
                    else:
                        break
                except httpx.TimeoutException:
                    info["status"] = "timeout"
                    info["error_type"] = "timeout"
                    info["error_message"] = "ElevenLabs request timed out after 20s"
                    break

            if resp is not None:
                info["status_code"] = resp.status_code
                print(f"  [spidy:tts] Status: {resp.status_code}, Model: {info['model_id']}, Size: {len(resp.content)} bytes", flush=True)

                if resp.status_code == 200 and len(resp.content) > 0:
                    audio_parts.append(resp.content)
                    tts_manager.elevenlabs.clear_cooldown()
                else:
                    info["status"] = "failed"
                    try:
                        err_json = resp.json()
                        detail = err_json.get("detail", {})
                        if isinstance(detail, dict):
                            raw_type = detail.get("status") or detail.get("type", "api_error")
                            raw_msg = detail.get("message", resp.text[:200])
                            info["error_type"] = raw_type
                            if raw_type == "detected_unusual_activity":
                                info["error_message"] = "Account restricted (Free Tier access disabled by ElevenLabs abuse filter)"
                            else:
                                info["error_message"] = raw_msg
                        else:
                            info["error_type"] = "api_error"
                            info["error_message"] = str(detail)
                    except Exception:
                        info["error_type"] = "http_error"
                        info["error_message"] = f"HTTP {resp.status_code}"

                    # Enter circuit breaker on 401/abuse
                    if resp.status_code in (401, 403) or "unusual_activity" in str(info.get("error_type")):
                        tts_manager.elevenlabs.enter_cooldown(f"HTTP {resp.status_code} ({info.get('error_type')})")
                    print(f"  [spidy:tts] Failure: status={resp.status_code}, type={info['error_type']}, msg={info['error_message']}", flush=True)
                    break
        except Exception as e:
            print(f"  [spidy:tts] Exception: {e}", flush=True)
            info["status"] = "failed"
            info["error_type"] = "network_exception"
            info["error_message"] = str(e)
            break

    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
    info["latency_ms"] = elapsed_ms

    joined_audio = b"".join(audio_parts)
    if not joined_audio and info["status"] == "ok":
        info["status"] = "failed"
        if not info["error_message"]:
            info["error_message"] = "No audio bytes returned"

    return joined_audio, info


_tts_playback_lock: Optional[asyncio.Lock] = None
_tts_active_speaking: bool = False


async def synthesize_speech_resilient(
    text: str,
    context: Optional[Dict[str, Any]] = None,
    user_text: str = "",
) -> Tuple[bytes, Dict[str, Any]]:
    """Synthesize speech with automatic local Windows native TTS fallback and host speaker playback.
    Uses speech suppression during playback to prevent microphone echo loops,
    and automatically restores LISTENING state when complete.
    """
    global _tts_playback_lock, _tts_active_speaking
    if _tts_playback_lock is None:
        _tts_playback_lock = asyncio.Lock()

    clean_text = clean_spoken_response(text) if text else ""
    if not clean_text.strip():
        return b"", {"status": "empty_text", "provider": "none"}

    from operating_modes import mode_manager
    mode_cfg = mode_manager.get_config()
    if not mode_cfg.tts_enabled:
        return b"", {"status": "muted_quiet_mode", "provider": "quiet_mode", "voice_id": "none", "latency_ms": 0.0}

    # Build lightweight ephemeral emotional context from caller or latest user turn
    synth_ctx = dict(context) if context else {}
    if user_text and "user_text" not in synth_ctx:
        synth_ctx["user_text"] = user_text
    elif "user_text" not in synth_ctx:
        try:
            for hist in reversed(list(conversations.values())):
                for turn in reversed(hist):
                    if isinstance(turn, dict) and turn.get("role") == "user" and turn.get("content"):
                        synth_ctx["user_text"] = str(turn["content"])
                        raise StopIteration
        except StopIteration:
            pass
        except Exception:
            pass

    active_emotion = "NEUTRAL"
    active_intensity = 0.0
    if getattr(tts_manager, "prosody", None) is not None:
        try:
            prof, inten = tts_manager.prosody.infer_conversational_intent(
                str(synth_ctx.get("user_text") or ""),
                clean_text,
                synth_ctx,
            )
            active_emotion = prof.value
            active_intensity = round(float(inten), 2)
        except Exception:
            pass

    async with _tts_playback_lock:
        _tts_active_speaking = True
        transcript_quality_gate.record_assistant_speech(clean_text)
        audio_capture_manager.set_speech_suppression(True)
        audio_capture_manager.flush_buffers()

        loop = asyncio.get_running_loop()

        def _notify_playback_start():
            # Synchronously notify websockets that actual hardware playback has commenced
            async def _send_start():
                for sid, sock in list(active_websockets.items()):
                    try:
                        await sock.send_json({
                            "type": "agent_state",
                            "state": "SPEAKING",
                            "message": "SPIDY is speaking...",
                            "detail": clean_text[:100],
                            "emotion": active_emotion,
                        })
                        await sock.send_json({"type": "status_change", "state": "speaking", "message": "SPIDY is speaking...", "emotion": active_emotion})
                        await sock.send_json({
                            "type": "speech_event",
                            "event": "start",
                            "text": clean_text[:100],
                            "has_audio": True,
                            "emotion": active_emotion,
                            "intensity": active_intensity,
                        })
                    except Exception:
                        pass
            asyncio.run_coroutine_threadsafe(_send_start(), loop)

        try:
            res = await tts_manager.synthesize_and_play(
                clean_text,
                wait_for_playback=True,
                on_first_audio_start=_notify_playback_start,
                context=synth_ctx,
            )
            # Bounded acoustic tail delay to allow sound waves to finish reverberation
            await asyncio.sleep(0.35)
            return res
        finally:
            audio_capture_manager.flush_buffers()
            audio_capture_manager.set_speech_suppression(False)
            _tts_active_speaking = False
            if getattr(tts_manager, "prosody", None) is not None:
                try:
                    tts_manager.prosody.reset_emotion(clear_history=False)
                except Exception:
                    pass

            # Restore correct post-speech state based on runtime context:
            # 1. If permission challenges are awaiting user decision, return to WAITING_FOR_PERMISSION
            # 2. If a background tool/task is executing, return to WORKING
            # 3. Otherwise, return to LISTENING
            if pending_permissions:
                restore_state = "WAITING_FOR_PERMISSION"
                restore_msg = "Awaiting user permission..."
                restore_detail = "Say Yes to allow or No to cancel"
            elif _active_voice_task is not None:
                restore_state = "WORKING"
                restore_msg = "Task executing..."
                restore_detail = ""
            else:
                restore_state = "LISTENING"
                restore_msg = "SPIDY is listening..."
                restore_detail = "Ready for voice command"

            for sid, sock in list(active_websockets.items()):
                try:
                    await sock.send_json({
                        "type": "agent_state",
                        "state": restore_state,
                        "message": restore_msg,
                        "detail": restore_detail,
                    })
                    await sock.send_json({"type": "status_change", "state": restore_state.lower(), "message": restore_msg})
                    await sock.send_json({"type": "speech_event", "event": "end"})
                except Exception:
                    pass


async def synthesize_speech(text: str) -> bytes:
    """Synthesize speech using ElevenLabs (backwards-compatible wrapper returning bytes)."""
    audio, _ = await synthesize_speech_detailed(text)
    return audio


async def execute_tool(
    tool_call: ToolCall,
    ctx: Optional[SessionContext] = None,
    ws: Optional[Any] = None,
    session_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Execute concrete host actions through canonical tool registry and return structured result dictionary."""
    name = tool_call.name.lower()
    raw_args = tool_call.arguments or {}
    if not isinstance(raw_args, dict):
        args = {}
    else:
        # Strip empty string or whitespace keys (e.g. {'': {}})
        args = {k: v for k, v in raw_args.items() if isinstance(k, str) and k.strip()}

    # Check for direct SPIDY exit command
    if name == "exit_spidy":
        async def _do_voice_shutdown():
            await asyncio.sleep(1.2)
            for sid, sock in list(active_websockets.items()):
                try:
                    await sock.send_json({"type": "app_quit", "reason": "voice_command"})
                except Exception:
                    pass
            time.sleep(0.5)
            os._exit(0)
        asyncio.create_task(_do_voice_shutdown())
        return {
            "success": True,
            "verified": True,
            "message": "Shutting down SPIDY Voice cleanly.",
            "spoken_response": "Goodbye, Boss. Shutting down SPIDY.",
        }

    # Safety Gate: Prevent close_application from running with generic or self-referential targets
    if name == "close_application":
        raw_app = str(args.get("app_name", "")).strip().lower()
        if not raw_app or raw_app in ("application", "app", "the application", "this application", "window"):
            return {
                "success": False,
                "verified": False,
                "error": "No specific application was named to close. Specify which application (e.g., 'chrome', 'notepad').",
            }
        if raw_app in ("spidy", "spidy voice", "companion", "desktop companion", "spidy companion", "spidy desktop companion"):
            return {
                "success": False,
                "verified": False,
                "error": "SPIDY cannot close itself via close_application. Use application shutdown to exit.",
            }

    # Check permission gating for consequential actions (fast-path user commands execute directly)
    is_consequential = name in CONSEQUENTIAL_TOOLS
    if name == "open_application":
        app_target = str(args.get("app_name", "")).lower().strip()
        benign_apps = {
            "clock", "alarms", "alarms & clock", "timer", "windows clock",
            "calc", "calculator", "notepad", "chrome", "google chrome",
            "edge", "msedge", "microsoft edge", "spotify", "paint",
            "mspaint", "explorer", "file explorer", "terminal", "wt",
            "ms-clock:", "calculator:",
        }
        if app_target in benign_apps:
            is_consequential = False

    # Central Authorization Gate: Consequential actions ALWAYS require gating when REQUIRE_PERMISSIONS is True or companion session is active
    # A tool must NEVER bypass authorization merely because of its call ID, origin or execution path.
    should_gate = is_consequential and (
        (session_id is not None and session_id in companion_sessions) or
        REQUIRE_PERMISSIONS
    )

    # Reject safely if action requires authorization but no active interactive confirmation channel is available
    if should_gate and ws is None:
        return {
            "success": False,
            "verified": False,
            "error": f"Action '{name}' is consequential and requires user authorization, but no active interactive confirmation channel (WebSocket) is connected.",
            "permission_denied": True,
            "requires_authorization": True,
        }

    perm_wait_dur = 0.0
    if should_gate and ws is not None:
        perm_id = f"perm_{int(time.time() * 1000)}_{name}"
        loop = asyncio.get_running_loop()
        fut = loop.create_future()
        pending_permissions[perm_id] = fut

        from voice_permissions import format_natural_permission_prompt
        spoken_prompt_preview, desc = format_natural_permission_prompt(
            action=name,
            arguments=args,
            risk_level="consequential",
        )

        perm_req = PermissionRequest(
            id=perm_id,
            action=name,
            description=desc,
            arguments=args,
            risk_level="consequential",
            created_at=time.time(),
        )
        spoken_prompt = voice_permission_manager.start_challenge(perm_req)

        # Emit single authoritative permission_request + state change to companion
        try:
            await ws.send_json({
                "type": "permission_request",
                "request": perm_req.to_dict(),
            })
            await ws.send_json({
                "type": "agent_state",
                "state": "WAITING_FOR_PERMISSION",
                "message": spoken_prompt,
                "detail": desc,
            })
            await ws.send_json({
                "type": "activity",
                "activity": {
                    "id": f"act_{perm_id}",
                    "title": f"Permission Requested: {name}",
                    "description": desc,
                    "category": "permission",
                    "level": "warning",
                    "timestamp": time.time(),
                }
            })
        except Exception as send_err:
            print(f"  [spidy:permission] Failed to send permission request: {send_err}", flush=True)

        # Verbally prompt the user for hands-free spoken authorization
        try:
            await synthesize_speech_resilient(spoken_prompt)
        except Exception as tts_err:
            print(f"  [spidy:permission] Verbal prompt notice: {tts_err}", flush=True)

        t_perm_wait_start = time.perf_counter()
        try:
            # Wait up to voice_permission_manager's dynamic deadline (supports CLARIFY/DEFER extensions, capped at 180s)
            while not fut.done():
                rem = voice_permission_manager.remaining_seconds()
                elapsed = time.perf_counter() - t_perm_wait_start
                if rem <= 0.0 or elapsed >= 180.0:
                    raise asyncio.TimeoutError()
                try:
                    decision = await asyncio.wait_for(asyncio.shield(fut), timeout=min(rem, 2.0))
                    break
                except asyncio.TimeoutError:
                    continue
            else:
                decision = fut.result()
        except asyncio.TimeoutError:
            return {
                "success": False,
                "verified": False,
                "error": f"Permission request timed out waiting for user confirmation on '{name}'.",
                "permission_denied": True,
            }
        except Exception as wait_err:
            return {
                "success": False,
                "verified": False,
                "error": f"Permission request aborted: {wait_err}",
                "permission_denied": True,
            }
        finally:
            perm_wait_dur = time.perf_counter() - t_perm_wait_start
            pending_permissions.pop(perm_id, None)
            voice_permission_manager.clear()
            # Close permission surface
            try:
                await ws.send_json({
                    "type": "surface_event",
                    "action": "CLOSE",
                    "surface": {"surface_id": f"surf_perm_{perm_id}"},
                })
            except Exception:
                pass

        if str(decision).upper() != "ALLOW":
            return {
                "success": False,
                "verified": False,
                "error": f"Action '{name}' was denied by user permission policy.",
                "permission_denied": True,
            }

    print(f"  [spidy:action] Executing tool '{name}' with arguments: {args}", flush=True)
    if ws is not None:
        try:
            await ws.send_json({
                "type": "tool_event",
                "event": "started",
                "tool_name": name,
                "arguments": args,
            })
            await ws.send_json({
                "type": "agent_state",
                "state": "WORKING",
                "message": f"Executing: {name.replace('_', ' ').title()}...",
                "detail": json.dumps(args),
            })
            await ws.send_json({
                "type": "activity",
                "activity": {
                    "id": f"act_start_{int(time.time()*1000)}",
                    "title": f"Started: {name.replace('_', ' ').title()}",
                    "description": json.dumps(args),
                    "category": "tool",
                    "level": "info",
                    "timestamp": time.time(),
                }
            })
        except Exception:
            pass

    res = await tool_registry.execute(name, args, context=ctx)
    if perm_wait_dur > 0 and isinstance(res, dict):
        res["permission_wait_dur"] = perm_wait_dur

    if ws is not None:
        try:
            is_ver = res.get("verified", res.get("success", False))
            await ws.send_json({
                "type": "tool_event",
                "event": "completed",
                "tool_name": name,
                "result": res,
                "verified": is_ver,
            })
            await ws.send_json({
                "type": "activity",
                "activity": {
                    "id": f"act_end_{int(time.time()*1000)}",
                    "title": f"{'Completed' if is_ver else 'Failed'}: {name.replace('_', ' ').title()}",
                    "description": res.get("message") or res.get("error") or "",
                    "category": "tool",
                    "level": "success" if is_ver else "error",
                    "timestamp": time.time(),
                }
            })
        except Exception:
            pass

    return res


# Connected WebSocket sessions and active socket tracking
active_websockets: Dict[str, WebSocket] = {}
_last_greeting_speech_time: float = 0.0


class StartupLifecycleCoordinator:
    """Authoritative startup lifecycle coordinator for SPIDY desktop companion.

    Lifecycle Phases:
    Phase A: Backend & TTS initialized, server listening.
    Phase B: Companion connects -> server registers session.
    Phase C: Cinematic introduction progression (INITIALIZING -> READY).
    Phase D: Optional short spoken greeting (silent by default) and transition to LISTENING.
    """
    def __init__(
        self,
        greeting_text: Optional[str] = STARTUP_GREETING,
        speak_greeting: bool = STARTUP_GREETING_ENABLED,
    ):
        self.greeting_text = greeting_text
        self.speak_greeting = bool(speak_greeting)
        self._has_greeted_session: bool = False
        self._startup_task: Optional[asyncio.Task] = None
        self._companion_ready_event: asyncio.Event = asyncio.Event()
        self._greeting_lock: asyncio.Lock = asyncio.Lock()
        self._active_session_id: Optional[str] = None
        self._greeting_in_progress: bool = False
        self._greeting_cursor: int = 0
        self._last_greeting_spoken: Optional[str] = None

    def get_greeting(self) -> str:
        """Returns a short, non-repetitive startup greeting when optional spoken greeting is enabled."""
        if self.greeting_text:
            return self.greeting_text
        import datetime
        hr = datetime.datetime.now().hour
        if 5 <= hr < 12:
            candidates = ["Good morning. I'm ready.", "Morning. Ready when you are.", "Good morning. What's on the agenda?"]
        elif 12 <= hr < 17:
            candidates = ["Good afternoon. I'm ready.", "Afternoon. Ready when you are.", "Hey there. What are we working on?"]
        elif 17 <= hr < 22:
            candidates = ["Good evening. I'm ready.", "Evening. Ready when you are.", "Good evening. How can I help?"]
        else:
            candidates = ["I'm here. Ready when you are.", "Ready whenever you are."]
        # Deterministic rotation that avoids repeating the last spoken greeting
        for offset in range(len(candidates)):
            choice = candidates[(self._greeting_cursor + offset) % len(candidates)]
            if choice != self._last_greeting_spoken:
                self._greeting_cursor = (self._greeting_cursor + offset + 1) % len(candidates)
                return choice
        return candidates[0]

    def set_speak_greeting(self, enabled: bool) -> bool:
        self.speak_greeting = bool(enabled)
        return self.speak_greeting

    @staticmethod
    def _is_muted_or_quiet() -> Tuple[bool, str]:
        try:
            from operating_modes import mode_manager
            if not mode_manager.get_config().tts_enabled:
                return True, "quiet mode / TTS muted"
        except Exception:
            pass
        quiet_hours = str(config.get("quiet_hours") or os.environ.get("SPIDY_QUIET_HOURS") or "").strip()
        if "-" in quiet_hours:
            try:
                import datetime
                start_s, end_s = [p.strip() for p in quiet_hours.split("-", 1)]
                sh, sm = [int(x) for x in start_s.split(":", 1)]
                eh, em = [int(x) for x in end_s.split(":", 1)]
                now_dt = datetime.datetime.now()
                cur_m = now_dt.hour * 60 + now_dt.minute
                start_m = sh * 60 + sm
                end_m = eh * 60 + em
                in_quiet = (cur_m >= start_m or cur_m < end_m) if start_m > end_m else (start_m <= cur_m < end_m)
                if in_quiet:
                    return True, f"quiet hours ({quiet_hours})"
            except Exception:
                pass
        return False, ""

    def is_session_greeted(self) -> bool:
        return self._has_greeted_session

    def reset_for_test(self):
        self._has_greeted_session = False
        self._greeting_in_progress = False
        self._companion_ready_event.clear()
        if self._startup_task and not self._startup_task.done():
            self._startup_task.cancel()
        self._startup_task = None
        self._active_session_id = None

    def notify_companion_ready(self, session_id: str):
        """Signal from companion that UI animation has reached Stage 4 / arrival ready."""
        if not self._companion_ready_event.is_set():
            self._companion_ready_event.set()
            print(f"  [spidy:startup] Companion UI arrival readiness confirmed (session {session_id}).", flush=True)

    async def on_companion_connected(self, session_id: str, ws: WebSocket):
        """Authoritative lifecycle entrypoint when a desktop companion registers via client_hello."""
        # Clean session start: purge stale tasks and cancel stale permissions to prevent unsolicited actions
        try:
            from task_manager import voice_task_queue
            voice_task_queue.clear()
        except Exception:
            pass
        global _deferred_voice_task
        _deferred_voice_task = None
        for pid, fut in list(pending_permissions.items()):
            if not fut.done():
                fut.cancel()
        pending_permissions.clear()

        async with self._greeting_lock:
            self._active_session_id = session_id
            if self._has_greeted_session:
                print(f"  [spidy:startup] Companion reconnected (session {session_id}); greeting already delivered for this runtime.", flush=True)
                # Ensure microphone is active and client state is LISTENING
                if not audio_capture_manager.is_listening():
                    print("  [spidy:audio] Starting microphone capture for reconnected companion...", flush=True)
                    audio_capture_manager.start_listening(
                        on_speech_detected=_on_speech_detected_callback,
                        on_state_change=_on_audio_state_change_callback,
                    )
                try:
                    await ws.send_json({
                        "type": "agent_state",
                        "state": "LISTENING",
                        "message": "SPIDY is listening...",
                        "detail": "Ready for voice command",
                    })
                except Exception:
                    pass
                return

            # Cancel any previous pending startup task
            if self._startup_task and not self._startup_task.done():
                self._startup_task.cancel()

            self._companion_ready_event.clear()
            self._startup_task = asyncio.create_task(self._run_startup_sequence(session_id, ws))

    async def _run_startup_sequence(self, session_id: str, ws: WebSocket):
        """Execute Phase B, C, D progression with bounded timeouts and bulletproof recovery."""
        self._greeting_in_progress = True
        try:
            print(f"  [spidy:startup] Coordinating authoritative startup sequence (session {session_id})...", flush=True)

            # Phase B: INITIALIZING
            try:
                await ws.send_json({
                    "type": "agent_state",
                    "state": "INITIALIZING",
                    "message": "Initializing SPIDY...",
                    "detail": "Syncing neural voice & visual core",
                })
            except Exception:
                pass

            active_greeting = self.get_greeting()

            # Trigger companion cinematic intro
            try:
                await ws.send_json({
                    "type": "startup_intro",
                    "action": "START",
                    "greeting_text": active_greeting,
                })
            except Exception:
                pass

            # Phase C: READY
            await asyncio.sleep(0.35)
            try:
                await ws.send_json({
                    "type": "agent_state",
                    "state": "READY",
                    "message": "Systems Online",
                    "detail": "Desktop companion connected",
                })
            except Exception:
                pass

            # Await companion UI readiness with bounded timeout (max 2.5s)
            try:
                await asyncio.wait_for(self._companion_ready_event.wait(), timeout=2.5)
            except asyncio.TimeoutError:
                print("  [spidy:startup] Companion arrival wait reached 2.5s threshold; proceeding with spoken greeting.", flush=True)

            # Phase D: Optional Spoken Greeting (Silent startup is the normal default)
            self._has_greeted_session = True
            conversation_active = bool(_active_voice_task is not None or _tts_active_speaking)
            is_muted, mute_reason = self._is_muted_or_quiet()
            if self.speak_greeting and not conversation_active and not is_muted:
                self._last_greeting_spoken = active_greeting
                print(f"  [spidy:startup] Playing optional spoken greeting: \"{active_greeting}\"", flush=True)

                # Suppress audio capture before playback starts
                audio_capture_manager.set_speech_suppression(True)
                audio_capture_manager.flush_buffers()

                try:
                    await ws.send_json({
                        "type": "agent_state",
                        "state": "SPEAKING",
                        "message": "SPIDY is speaking...",
                        "detail": active_greeting,
                    })
                    await ws.send_json({
                        "type": "status_change",
                        "state": "speaking",
                        "message": "SPIDY is speaking...",
                    })
                except Exception:
                    pass

                # Synthesize and play speech with bounded timeout (max 10.0s)
                try:
                    await asyncio.wait_for(synthesize_speech_resilient(active_greeting), timeout=10.0)
                    print("  [spidy:startup] Optional spoken greeting completed.", flush=True)
                except asyncio.TimeoutError:
                    print("  [spidy:startup] Warning: Spoken greeting playback exceeded timeout (10.0s); forcing recovery.", flush=True)
                except Exception as tts_err:
                    print(f"  [spidy:startup] Notice: Spoken greeting encountered error: {tts_err}. Continuing cleanly.", flush=True)
            else:
                if conversation_active:
                    reason = "active conversation in progress"
                elif is_muted:
                    reason = mute_reason
                else:
                    reason = "silent startup policy"
                print(f"  [spidy:startup] Startup ready ({reason}); skipping spoken boot announcement.", flush=True)

        except asyncio.CancelledError:
            print(f"  [spidy:startup] Startup sequence cancelled for session {session_id}.", flush=True)
            raise
        except Exception as exc:
            print(f"  [spidy:startup] Unexpected error during startup sequence: {exc}", flush=True)
        finally:
            self._greeting_in_progress = False
            # Ensure audio capture suppression is released
            audio_capture_manager.flush_buffers()
            audio_capture_manager.set_speech_suppression(False)

            # Start microphone capture cleanly if companion is still connected
            if session_id in companion_sessions and not audio_capture_manager.is_listening():
                print("  [spidy:startup] Starting persistent microphone capture...", flush=True)
                audio_capture_manager.start_listening(
                    on_speech_detected=_on_speech_detected_callback,
                    on_state_change=_on_audio_state_change_callback,
                )

            # Transition to LISTENING state
            try:
                await ws.send_json({
                    "type": "agent_state",
                    "state": "LISTENING",
                    "message": "SPIDY is listening...",
                    "detail": "Ready for voice command",
                })
                await ws.send_json({
                    "type": "status_change",
                    "state": "listening",
                    "message": "SPIDY is listening...",
                })
            except Exception:
                pass

    def on_companion_disconnected(self, session_id: str):
        """Handle companion disconnection and cancel pending startup tasks."""
        if self._startup_task and not self._startup_task.done():
            if self._active_session_id == session_id:
                print(f"  [spidy:startup] Cancelling pending startup task due to companion disconnect (session {session_id}).", flush=True)
                self._startup_task.cancel()
        if self._active_session_id == session_id:
            self._active_session_id = None


startup_coordinator = StartupLifecycleCoordinator(STARTUP_GREETING, speak_greeting=STARTUP_GREETING_ENABLED)


_active_voice_task: Optional[Any] = None
_deferred_voice_task: Optional[Tuple[str, Dict[str, Any], float]] = None
_recent_voice_dispatches: collections.deque = collections.deque(maxlen=16)
_processed_utterance_ids: collections.deque = collections.deque(maxlen=64)
_STANDALONE_CONFIRMATIONS = {
    "yes", "yeah", "yep", "sure", "ok", "okay", "alright", "all right",
    "no", "nope", "nah", "thank you", "thanks", "got it"
}


def _on_speech_detected_callback(text: str, metadata: Optional[Dict[str, Any]] = None):
    """Callback invoked by persistent audio capture when VAD detects speech."""
    global _active_voice_task, _deferred_voice_task
    raw_text = (text or "").strip()
    if not raw_text or len(raw_text) < 2:
        if raw_text:
            print(f"  [spidy:voice:gate] Dropped short/single-character noise utterance: \"{raw_text}\"", flush=True)
        return

    now_ts = time.time()
    turn_meta = metadata or {}
    from_queue = bool(turn_meta.get("from_queue", False))
    utterance_id = turn_meta.get("utterance_id", "")
    if utterance_id:
        if not from_queue and utterance_id in _processed_utterance_ids:
            print(f"  [spidy:voice:dedup] Suppressed duplicate utterance_id: {utterance_id}", flush=True)
            return
        if from_queue:
            queued_utt_id = f"utt_queued_{int(time.time()*1000)}"
            turn_meta["utterance_id"] = queued_utt_id
            _processed_utterance_ids.append(queued_utt_id)
        else:
            _processed_utterance_ids.append(utterance_id)

    # Contextual Speech Normalization & Correction
    from contextual_correction import contextual_corrector
    corrected_text, was_corrected = contextual_corrector.correct(raw_text)
    clean_text = corrected_text
    turn_meta["raw_transcript"] = raw_text
    if was_corrected:
        turn_meta["contextually_corrected"] = True
        print(f"  [spidy:voice:correction] Contextual phonetic correction applied: \"{raw_text}\" -> \"{corrected_text}\"", flush=True)

    # Check for completely ambiguous commands without arguments
    if clean_text.lower().strip() in ("open", "close", "launch", "search", "find", "start", "stop it", "do it"):
        cmd = clean_text.lower().strip()
        clarification = f"What would you like me to {cmd}?" if cmd in ("open", "close", "launch", "start", "search", "find") else "Could you please specify what you would like me to do?"
        target_sid = next(iter(companion_sessions), None) or next(iter(active_websockets), None)
        target_ws = active_websockets.get(target_sid) if target_sid else None
        if target_ws:
            try:
                asyncio.create_task(target_ws.send_json({
                    "type": "response",
                    "text": clarification,
                    "spoken_text": clarification,
                }))
            except Exception:
                pass
        return

    # Strict text-level deduplication (suppress duplicate text within 3.5s window; bypassed for popped queued tasks)
    norm_speech = re.sub(r"[^\w\s]", "", clean_text.lower()).strip()
    if not from_queue:
        for prev_norm, prev_ts in list(_recent_voice_dispatches):
            if (now_ts - prev_ts) < 3.5:
                if norm_speech == prev_norm or (len(norm_speech) > 8 and norm_speech in prev_norm) or (len(prev_norm) > 8 and prev_norm in norm_speech):
                    print(f"  [spidy:voice:dedup] Suppressed duplicate voice dispatch within {now_ts - prev_ts:.1f}s: \"{clean_text}\"", flush=True)
                    return
        _recent_voice_dispatches.append((norm_speech, now_ts))
    else:
        _recent_voice_dispatches.append((norm_speech, now_ts))

    # Voice-First Natural Permission Conversation (Hands-free authorization, clarification & deferral)
    if voice_permission_manager.has_active_challenge():
        intent_pair = voice_permission_manager.evaluate_voice_intent(clean_text)
        if intent_pair:
            intent_res, req = intent_pair
            from voice_permissions import PermissionIntent
            fut = pending_permissions.get(req.id)
            if intent_res.intent == PermissionIntent.APPROVE:
                if fut and not fut.done():
                    fut.set_result("ALLOW")
                    print(f"  [spidy:voice:permission] Spoken authorization resolved: ALLOW for '{req.action}' (spoken=\"{clean_text}\")", flush=True)
                    return
            elif intent_res.intent in (PermissionIntent.REJECT, PermissionIntent.CANCEL):
                if fut and not fut.done():
                    fut.set_result("DENY")
                    print(f"  [spidy:voice:permission] Spoken authorization resolved: DENY for '{req.action}' (spoken=\"{clean_text}\")", flush=True)
                    return
            elif intent_res.intent == PermissionIntent.CLARIFY:
                voice_permission_manager.extend_deadline(30.0)
                clarify_msg = f"I'm asking for permission to {req.description or req.action.replace('_', ' ')}. Would you like me to proceed?"
                asyncio.create_task(synthesize_speech_resilient(clarify_msg))
                return
            elif intent_res.intent == PermissionIntent.DEFER:
                voice_permission_manager.extend_deadline(30.0)
                asyncio.create_task(synthesize_speech_resilient("No problem, take your time. Let me know when you're ready."))
                return
            elif intent_res.intent == PermissionIntent.AMBIGUOUS:
                voice_permission_manager.extend_deadline(20.0)
                asyncio.create_task(synthesize_speech_resilient("Just to be sure, should I go ahead with that, or cancel?"))
                return
            elif intent_res.intent == PermissionIntent.UNRELATED:
                asyncio.create_task(synthesize_speech_resilient("I still need your confirmation for the pending action. Should I go ahead, or cancel?"))
                return

    # Contextual Filtering: Route conversational dialogue smoothly to conversation manager
    # Standalone confirmations/acknowledgments are handled by active challenge if present,
    # otherwise evaluated through transcript quality gate and routed conversationally.

    is_busy = (_active_voice_task is not None and not _active_voice_task.done())
    is_waiting_perm = voice_permission_manager.has_active_challenge()
    audio_dur = float(turn_meta.get("audio_dur_s", 0.0))
    decision = transcript_quality_gate.evaluate_transcript(
        clean_text,
        is_agent_busy=is_busy,
        is_waiting_for_permission=is_waiting_perm,
        allow_mid_task_routing=True,
        audio_dur_s=audio_dur,
        metadata=turn_meta,
    )
    if not decision.accepted:
        if decision.status == "VOICE_REJECTED_BUSY" and is_busy:
            from task_manager import voice_task_queue
            q_task = voice_task_queue.enqueue(clean_text, turn_metadata=turn_meta, ttl_seconds=300.0)
            _deferred_voice_task = (clean_text, turn_meta, now_ts)
            print(f"  [spidy:voice:queue] Agent busy; queued deferred voice task [{getattr(q_task, 'task_id', 'task')}]: \"{clean_text}\"", flush=True)
            for sid, sock in list(active_websockets.items()):
                try:
                    asyncio.create_task(sock.send_json({
                        "type": "agent_state",
                        "state": "QUEUED",
                        "message": f"Task queued: {clean_text[:40]}",
                        "detail": f"Position #{voice_task_queue.size()} in queue",
                        "queue_size": voice_task_queue.size(),
                    }))
                except Exception:
                    pass
            return
        print(f"  [spidy:voice:gate] {decision.status}: {decision.reason} (text=\"{clean_text}\")", flush=True)
        return

    if is_busy:
        if decision.is_interruption:
            mode = classify_speech_vs_task_interruption(clean_text)
            stop_playback()
            if mode == "CANCEL_TASK":
                print(f"  [spidy:voice:interruption] Explicit task cancel accepted: \"{clean_text}\"", flush=True)
                try:
                    _active_voice_task.cancel()
                except Exception:
                    pass
            elif mode == "PAUSE_TASK":
                print(f"  [spidy:voice:interruption] Speech stopped; task preserved/paused: \"{clean_text}\"", flush=True)
                return
            else:
                print(f"  [spidy:voice:interruption] Speech-only barge-in; preserving background tasks: \"{clean_text}\"", flush=True)
                return
        elif decision.status.startswith("VOICE_MID_TASK_"):
            print(f"  [spidy:voice:mid_task] Mid-task query accepted concurrently: \"{clean_text}\"", flush=True)
            from task_orchestrator import task_orchestrator
            active_canonical = task_orchestrator.get_active_task()
            if active_canonical:
                summary = task_orchestrator.get_status_summary()
            else:
                from task_manager import task_manager
                summary = task_manager.get_task_status_summary()
            target_sid = next(iter(companion_sessions), None) or next(iter(active_websockets), None)
            target_ws = active_websockets.get(target_sid) if target_sid else None
            if target_ws:
                try:
                    asyncio.create_task(target_ws.send_json({
                        "type": "response",
                        "text": summary,
                        "spoken_text": summary,
                    }))
                except Exception:
                    pass
            return
        else:
            # Genuinely queue deferred voice task to execute once the active task concludes
            from task_manager import voice_task_queue
            q_task = voice_task_queue.enqueue(clean_text, turn_metadata=turn_meta, ttl_seconds=300.0)
            _deferred_voice_task = (clean_text, turn_meta, now_ts)
            print(f"  [spidy:voice:queue] Agent busy; queued deferred voice task [{getattr(q_task, 'task_id', 'task')}]: \"{clean_text}\"", flush=True)
            for sid, sock in list(active_websockets.items()):
                try:
                    asyncio.create_task(sock.send_json({
                        "type": "agent_state",
                        "state": "QUEUED",
                        "message": f"Task queued: {clean_text[:40]}",
                        "detail": f"Position #{voice_task_queue.size()} in queue",
                        "queue_size": voice_task_queue.size(),
                    }))
                except Exception:
                    pass
            return

    print(f"  [spidy:voice:dispatch] UTTERANCE DISPATCHED FOR PROCESSING ({decision.status}): \"{clean_text}\" (id={utterance_id})", flush=True)
    if transcript_quality_gate.is_in_active_conversation(now_ts):
        print(f"  [spidy:voice:window] Active conversation window active until {transcript_quality_gate.active_conversation_until:.1f} (+12.0s)", flush=True)
    target_sid = None
    for sid in companion_sessions:
        if sid in active_websockets:
            target_sid = sid
            break
    if not target_sid and active_websockets:
        target_sid = next(iter(active_websockets))

    target_ws = active_websockets.get(target_sid) if target_sid else None
    actual_sid = target_sid or "voice_host_session"

    async def _handle():
        global _active_voice_task
        try:
            # Immediate interruption / barge-in on incoming voice input
            stop_playback()
            if decision.is_interruption:
                mode = classify_speech_vs_task_interruption(clean_text)
                if mode == "CANCEL_TASK":
                    agent_controller.cancel_task(actual_sid)
                    from task_manager import task_manager
                    await task_manager.cancel_task()
                    try:
                        from task_orchestrator import task_orchestrator
                        await task_orchestrator.cancel_all()
                    except Exception:
                        pass
                if target_ws:
                    try:
                        await target_ws.send_json({"type": "speech_recognized", "text": clean_text})
                        await target_ws.send_json({
                            "type": "agent_state",
                            "state": "IDLE" if mode == "CANCEL_TASK" else "LISTENING",
                            "message": "Cancelled by user." if mode == "CANCEL_TASK" else "Listening...",
                        })
                    except Exception:
                        pass
                spoken_ans = "Stopped."
                audio, _ = await synthesize_speech_resilient(spoken_ans)
                if target_ws:
                    try:
                        await target_ws.send_json({
                            "type": "response",
                            "text": spoken_ans,
                            "spoken_text": spoken_ans,
                            "audio": base64.b64encode(audio).decode("utf-8") if audio else "",
                        })
                    except Exception:
                        pass
                return

            if target_ws:
                try:
                    await target_ws.send_json({"type": "speech_recognized", "text": clean_text})
                    await target_ws.send_json({
                        "type": "agent_state",
                        "state": "THINKING",
                        "message": f"Processing voice command: {clean_text}",
                        "detail": clean_text,
                    })
                    await target_ws.send_json({
                        "type": "activity",
                        "activity": {
                            "id": f"act_voice_{int(time.time()*1000)}",
                            "title": "Voice Input Received",
                            "description": clean_text,
                            "category": "speech",
                            "level": "info",
                            "timestamp": time.time(),
                        }
                    })
                except Exception:
                    pass
            await process_message(actual_sid, clean_text, target_ws, metadata=turn_meta)
        except asyncio.CancelledError:
            print("  [spidy:voice] Active voice task cancelled gracefully.", flush=True)
            raise
        except Exception as exc:
            import traceback
            tb_str = traceback.format_exc()
            utt_id = turn_meta.get("utterance_id", "unknown")
            print(f"  [spidy:voice:error] Voice turn failed (utterance_id={utt_id}, query=\"{clean_text[:50]}\"): {exc}\n{tb_str}", flush=True)
            if target_ws:
                try:
                    await target_ws.send_json({
                        "type": "response",
                        "text": f"An error occurred while processing: {exc}",
                        "spoken_text": "An error occurred while processing that request.",
                        "action_success": False,
                        "error": str(exc),
                    })
                    await target_ws.send_json({
                        "type": "agent_state",
                        "state": "ERROR",
                        "message": "Error encountered",
                        "detail": str(exc),
                    })
                except Exception:
                    pass
        finally:
            _active_voice_task = None
            global _deferred_voice_task
            from task_manager import voice_task_queue
            next_task = voice_task_queue.pop_next()
            if next_task:
                peek_next = voice_task_queue.peek()
                if peek_next:
                    _deferred_voice_task = (peek_next.user_request, peek_next.turn_metadata, peek_next.created_at)
                else:
                    _deferred_voice_task = None
                print(f"  [spidy:voice:queue] Dispatching queued voice task [{next_task.task_id}]: \"{next_task.user_request}\" (age: {time.time() - next_task.created_at:.1f}s)", flush=True)
                for sid, sock in list(active_websockets.items()):
                    try:
                        asyncio.create_task(sock.send_json({
                            "type": "agent_state",
                            "state": "WORKING",
                            "message": f"Executing: {next_task.user_request[:40]}",
                            "detail": f"Queued task {next_task.task_id}",
                            "queue_size": voice_task_queue.size(),
                        }))
                    except Exception:
                        pass
                dispatch_meta = dict(next_task.turn_metadata or {})
                dispatch_meta["from_queue"] = True
                try:
                    loop = asyncio.get_running_loop()
                    loop.call_soon(_on_speech_detected_callback, next_task.user_request, dispatch_meta)
                except Exception:
                    _on_speech_detected_callback(next_task.user_request, dispatch_meta)
            elif _deferred_voice_task:
                def_text, def_meta, def_time = _deferred_voice_task
                _deferred_voice_task = None
                if (time.time() - def_time) <= 300.0:
                    print(f"  [spidy:voice:queue] Dispatching legacy queued task: \"{def_text}\"", flush=True)
                    dispatch_legacy_meta = dict(def_meta or {})
                    dispatch_legacy_meta["from_queue"] = True
                    try:
                        loop = asyncio.get_running_loop()
                        loop.call_soon(_on_speech_detected_callback, def_text, dispatch_legacy_meta)
                    except Exception:
                        _on_speech_detected_callback(def_text, dispatch_legacy_meta)
                else:
                    print(f"  [spidy:voice:queue] Discarded expired deferred task ({time.time() - def_time:.1f}s old): \"{def_text}\"", flush=True)
            else:
                _deferred_voice_task = None

    try:
        loop = asyncio.get_running_loop()
        _active_voice_task = loop.create_task(_handle())
        def _on_voice_task_done(t: asyncio.Task):
            if not t.cancelled():
                e = t.exception()
                if e:
                    print(f"  [spidy:voice] Voice task exception caught: {e}", flush=True)
        _active_voice_task.add_done_callback(_on_voice_task_done)
    except RuntimeError:
        if audio_capture_manager._async_loop and audio_capture_manager._async_loop.is_running():
            _active_voice_task = asyncio.run_coroutine_threadsafe(_handle(), audio_capture_manager._async_loop)
        else:
            print("  [spidy:voice] Failed to schedule voice message task: no active event loop", flush=True)
    except Exception as exc:
        print(f"  [spidy:voice] Failed to schedule voice message task: {exc}", flush=True)


def _on_audio_state_change_callback(new_state: str):
    """Broadcast audio hardware state change to connected companions."""
    if new_state == "RECORDING" and not _tts_active_speaking and not audio_capture_manager.is_speech_suppressed():
        stop_playback()

    async def _broadcast():
        for sid, sock in list(active_websockets.items()):
            try:
                await sock.send_json({"type": "audio_state", "state": new_state})
                await sock.send_json({"type": "microphone_state", "state": new_state})
            except Exception:
                pass

    try:
        loop = asyncio.get_running_loop()
        loop.create_task(_broadcast())
    except RuntimeError:
        if audio_capture_manager._async_loop and audio_capture_manager._async_loop.is_running():
            asyncio.run_coroutine_threadsafe(_broadcast(), audio_capture_manager._async_loop)
    except Exception:
        pass


async def _respond_fast_path(spoken_ans: str, send_ws: Callable[[Dict[str, Any]], Awaitable[None]], turn_rec: Optional[Any] = None, emotion: str = "HAPPY"):
    await send_ws({"type": "agent_state", "state": "SUCCESS", "message": spoken_ans, "emotion": emotion})
    await send_ws({"type": "emotion", "emotion": emotion, "intensity": 1.0})
    audio, tts_info = await synthesize_speech_resilient(spoken_ans)
    await send_ws({
        "type": "response",
        "text": spoken_ans,
        "spoken_text": spoken_ans,
        "audio": base64.b64encode(audio).decode("utf-8") if audio else "",
        "emotion": emotion,
        "played_on_host": True,
        "host_audio_played": True,
    })
    if turn_rec is not None:
        turn_rec.fast_path_used = True
        turn_rec.provider = "DeterministicFastPath"
        turn_rec.llm_ttft_ms = 0.0
        turn_rec.llm_total_ms = 0.0
        turn_rec.tts_provider = tts_info.get("provider", "none")
        turn_rec.tts_total_ms = float(tts_info.get("synthesis_ms") or tts_info.get("latency_ms") or 0.0)
        turn_rec.total_playback_ms = float(tts_info.get("playback_ms") or 0.0)
        latency_tracker.finish_turn(turn_rec)


async def try_fast_path(clean_text: str, session_id: str, send_ws: Callable[[Dict[str, Any]], Awaitable[None]], turn_rec: Optional[Any] = None) -> bool:
    """Deterministic Fast Paths executing under 80ms without LLM round-trip."""
    start_t = time.perf_counter()
    decision = intent_router.route(clean_text, session_id=session_id)
    if decision.route_type != RouteType.FAST_PATH:
        return False
    clean_q = re.sub(r"^(?:hey\s+|hi\s+)?(?:friday|spidy|computer)\s*[,:]?\s*", "", clean_text.strip(), flags=re.IGNORECASE)
    lower_q = clean_q.lower().strip()
    import computer_tools
    from runtime_identity import telemetry

    # 1. Volume & Audio Control Fast Path
    if lower_q in ("volume up", "increase volume", "louder", "turn it up"):
        telemetry.log("FAST_PATH_TRIGGERED", {"query": clean_text, "category": "volume"})
        res = await computer_tools.adjust_volume(10)
        dur_ms = (time.perf_counter() - start_t) * 1000.0
        telemetry.log("FAST_PATH_COMPLETED", {"category": "volume", "duration_ms": dur_ms})
        spoken = f"Volume increased to {res.get('level', 'higher')} percent."
        await _respond_fast_path(spoken, send_ws)
        return True

    if lower_q in ("volume down", "decrease volume", "lower volume", "quieter", "turn it down"):
        telemetry.log("FAST_PATH_TRIGGERED", {"query": clean_text, "category": "volume"})
        res = await computer_tools.adjust_volume(-10)
        dur_ms = (time.perf_counter() - start_t) * 1000.0
        telemetry.log("FAST_PATH_COMPLETED", {"category": "volume", "duration_ms": dur_ms})
        spoken = f"Volume decreased to {res.get('level', 'lower')} percent."
        await _respond_fast_path(spoken, send_ws)
        return True

    if lower_q in ("mute", "mute audio", "mute sound", "silence audio"):
        telemetry.log("FAST_PATH_TRIGGERED", {"query": clean_text, "category": "volume"})
        await computer_tools.mute_audio()
        dur_ms = (time.perf_counter() - start_t) * 1000.0
        telemetry.log("FAST_PATH_COMPLETED", {"category": "volume", "duration_ms": dur_ms})
        await _respond_fast_path("Audio muted.", send_ws)
        return True

    if lower_q in ("unmute", "unmute audio", "unmute sound"):
        telemetry.log("FAST_PATH_TRIGGERED", {"query": clean_text, "category": "volume"})
        await computer_tools.unmute_audio()
        dur_ms = (time.perf_counter() - start_t) * 1000.0
        telemetry.log("FAST_PATH_COMPLETED", {"category": "volume", "duration_ms": dur_ms})
        await _respond_fast_path("Audio unmuted.", send_ws)
        return True

    m_vol = re.match(r"^(?:set\s+volume(?:\s+to)?|volume)\s+(\d{1,3})(?:\s*%)?$", lower_q)
    if m_vol:
        lvl = max(0, min(100, int(m_vol.group(1))))
        telemetry.log("FAST_PATH_TRIGGERED", {"query": clean_text, "category": "volume"})
        await computer_tools.set_volume(lvl)
        dur_ms = (time.perf_counter() - start_t) * 1000.0
        telemetry.log("FAST_PATH_COMPLETED", {"category": "volume", "duration_ms": dur_ms})
        await _respond_fast_path(f"Volume set to {lvl} percent.", send_ws)
        return True

    # 2. System Hardware Stats Fast Path
    if lower_q in ("battery", "battery status", "battery level", "what is my battery", "how much battery"):
        telemetry.log("FAST_PATH_TRIGGERED", {"query": clean_text, "category": "system_stat"})
        res = await computer_tools.get_battery_state()
        dur_ms = (time.perf_counter() - start_t) * 1000.0
        telemetry.log("FAST_PATH_COMPLETED", {"category": "system_stat", "duration_ms": dur_ms})
        if res.get("has_battery", False):
            pct = res.get("percent", 0)
            plugged = "plugged in" if res.get("plugged") else "on battery"
            await _respond_fast_path(f"Battery is at {pct} percent, {plugged}.", send_ws)
        else:
            await _respond_fast_path("No battery detected on this system.", send_ws)
        return True

    if lower_q in ("cpu", "cpu usage", "what is the cpu usage", "check cpu"):
        telemetry.log("FAST_PATH_TRIGGERED", {"query": clean_text, "category": "system_stat"})
        res = await computer_tools.get_cpu_usage()
        dur_ms = (time.perf_counter() - start_t) * 1000.0
        telemetry.log("FAST_PATH_COMPLETED", {"category": "system_stat", "duration_ms": dur_ms})
        pct = res.get("usage_percent", 0)
        await _respond_fast_path(f"CPU usage is currently {pct} percent.", send_ws)
        return True

    if lower_q in ("ram", "memory", "ram usage", "memory usage", "how much ram"):
        telemetry.log("FAST_PATH_TRIGGERED", {"query": clean_text, "category": "system_stat"})
        res = await computer_tools.get_memory_usage()
        dur_ms = (time.perf_counter() - start_t) * 1000.0
        telemetry.log("FAST_PATH_COMPLETED", {"category": "system_stat", "duration_ms": dur_ms})
        pct = res.get("usage_percent", 0)
        avail = res.get("available_gb", 0)
        await _respond_fast_path(f"Memory is at {pct} percent used, with {avail:.1f} gigabytes available.", send_ws)
        return True

    if lower_q in ("time", "what time is it", "current time", "what's the time"):
        telemetry.log("FAST_PATH_TRIGGERED", {"query": clean_text, "category": "system_stat"})
        res = await computer_tools.get_time()
        dur_ms = (time.perf_counter() - start_t) * 1000.0
        telemetry.log("FAST_PATH_COMPLETED", {"category": "system_stat", "duration_ms": dur_ms})
        await _respond_fast_path(f"It's {res.get('time_12hr', '')}.", send_ws)
        return True

    if lower_q in ("date", "what's the date", "what is today's date", "today's date"):
        telemetry.log("FAST_PATH_TRIGGERED", {"query": clean_text, "category": "system_stat"})
        res = await computer_tools.get_date()
        dur_ms = (time.perf_counter() - start_t) * 1000.0
        telemetry.log("FAST_PATH_COMPLETED", {"category": "system_stat", "duration_ms": dur_ms})
        await _respond_fast_path(f"Today is {res.get('formatted', '')}.", send_ws)
        return True

    # 3. Window Control Fast Path
    if lower_q in ("minimize window", "minimize active window", "minimize this"):
        telemetry.log("FAST_PATH_TRIGGERED", {"query": clean_text, "category": "window"})
        await computer_tools.minimize_window("active")
        dur_ms = (time.perf_counter() - start_t) * 1000.0
        telemetry.log("FAST_PATH_COMPLETED", {"category": "window", "duration_ms": dur_ms})
        await _respond_fast_path("Window minimized.", send_ws)
        return True

    if lower_q in ("maximize window", "maximize active window", "maximize this"):
        telemetry.log("FAST_PATH_TRIGGERED", {"query": clean_text, "category": "window"})
        await computer_tools.maximize_window("active")
        dur_ms = (time.perf_counter() - start_t) * 1000.0
        telemetry.log("FAST_PATH_COMPLETED", {"category": "window", "duration_ms": dur_ms})
        await _respond_fast_path("Window maximized.", send_ws)
        return True

    if lower_q in ("restore window", "restore this window"):
        telemetry.log("FAST_PATH_TRIGGERED", {"query": clean_text, "category": "window"})
        await computer_tools.restore_window("active")
        dur_ms = (time.perf_counter() - start_t) * 1000.0
        telemetry.log("FAST_PATH_COMPLETED", {"category": "window", "duration_ms": dur_ms})
        await _respond_fast_path("Window restored.", send_ws)
        return True

    # 3b. Browser Tab Control Fast Path
    if lower_q in ("close tab", "close this tab", "close the tab", "close current tab", "close the current tab"):
        import browser_tools
        telemetry.log("FAST_PATH_TRIGGERED", {"query": clean_text, "category": "browser_tab"})
        res = await browser_tools.close_tab()
        dur_ms = (time.perf_counter() - start_t) * 1000.0
        telemetry.log("FAST_PATH_COMPLETED", {"category": "browser_tab", "duration_ms": dur_ms})
        spoken = res.get("message", "Tab closed.")
        await _respond_fast_path(spoken, send_ws, turn_rec=turn_rec)
        return True

    if lower_q in ("new tab", "open a new tab", "open new tab", "open another tab"):
        import browser_tools
        telemetry.log("FAST_PATH_TRIGGERED", {"query": clean_text, "category": "browser_tab"})
        res = await browser_tools.new_tab()
        dur_ms = (time.perf_counter() - start_t) * 1000.0
        telemetry.log("FAST_PATH_COMPLETED", {"category": "browser_tab", "duration_ms": dur_ms})
        spoken = res.get("message", "Opened new tab.")
        await _respond_fast_path(spoken, send_ws, turn_rec=turn_rec)
        return True

    # 3c. YouTube Ad Skipping & Direct Media Fast Path
    from media_controller import media_controller
    if lower_q in ("skip ad", "skip the ad", "skip ads", "skip the advertisement", "skip advertisement", "skip it", "skip this", "skip commercial"):
        telemetry.log("FAST_PATH_TRIGGERED", {"query": clean_text, "category": "media_ad"})
        res = await media_controller.skip_ad()
        dur_ms = (time.perf_counter() - start_t) * 1000.0
        telemetry.log("FAST_PATH_COMPLETED", {"category": "media_ad", "duration_ms": dur_ms})
        spoken = res.get("message", "Checked for skippable ad.")
        await _respond_fast_path(spoken, send_ws, turn_rec=turn_rec)
        return True

    if lower_q in ("pause video", "pause the video", "pause playback", "resume video", "resume the video", "resume playback"):
        telemetry.log("FAST_PATH_TRIGGERED", {"query": clean_text, "category": "media_control"})
        res = await media_controller.toggle_play_pause()
        dur_ms = (time.perf_counter() - start_t) * 1000.0
        telemetry.log("FAST_PATH_COMPLETED", {"category": "media_control", "duration_ms": dur_ms})
        spoken = "Video paused." if "pause" in lower_q else "Video resumed."
        await _respond_fast_path(spoken, send_ws, turn_rec=turn_rec)
        return True

    if lower_q in ("fullscreen", "full screen", "exit fullscreen", "toggle fullscreen"):
        telemetry.log("FAST_PATH_TRIGGERED", {"query": clean_text, "category": "media_control"})
        res = await media_controller.toggle_fullscreen()
        dur_ms = (time.perf_counter() - start_t) * 1000.0
        telemetry.log("FAST_PATH_COMPLETED", {"category": "media_control", "duration_ms": dur_ms})
        spoken = "Toggled full screen."
        await _respond_fast_path(spoken, send_ws, turn_rec=turn_rec)
        return True

    if lower_q in ("next video", "skip video"):
        telemetry.log("FAST_PATH_TRIGGERED", {"query": clean_text, "category": "media_control"})
        res = await media_controller.next_track()
        dur_ms = (time.perf_counter() - start_t) * 1000.0
        telemetry.log("FAST_PATH_COMPLETED", {"category": "media_control", "duration_ms": dur_ms})
        spoken = "Skipped to next video."
        await _respond_fast_path(spoken, send_ws, turn_rec=turn_rec)
        return True

    if lower_q in ("close video", "close the video", "stop video"):
        telemetry.log("FAST_PATH_TRIGGERED", {"query": clean_text, "category": "media_control"})
        res = await media_controller.close_video()
        dur_ms = (time.perf_counter() - start_t) * 1000.0
        telemetry.log("FAST_PATH_COMPLETED", {"category": "media_control", "duration_ms": dur_ms})
        spoken = res.get("message", "Video closed.")
        await _respond_fast_path(spoken, send_ws, turn_rec=turn_rec)
        return True

    # 4. Known Fast-Launch Applications
    known_fast_apps = {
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
    if lower_q in known_fast_apps:
        app_target, friendly_name = known_fast_apps[lower_q]
        telemetry.log("FAST_PATH_TRIGGERED", {"query": clean_text, "category": "app_launch"})
        tool_res = await browser_tools.open_application(app_target)
        dur_ms = (time.perf_counter() - start_t) * 1000.0
        telemetry.log("FAST_PATH_COMPLETED", {"category": "app_launch", "duration_ms": dur_ms})
        if tool_res.get("success", False):
            spoken = f"Opened {friendly_name}."
            try:
                from conversation_manager import conversation_manager
                conversation_manager.update_desktop_state(session_id, app=friendly_name)
                conversation_manager.add_turn(session_id, role="assistant", content=spoken, tool_executed="open_application", tool_success=True)
            except Exception:
                pass
            await _respond_fast_path(spoken, send_ws)
            return True
        return False

    # 4b. Dedicated Asynchronous Timer Fast Path (<10ms execution, 0 LLM calls, 0 shell permissions)
    t_match = re.search(r"\b(?:(?:set|start|create|run)\s+(?:a\s+)?timer\s+(?:for\s+)?|timer\s+(?:for\s+)?|countdown\s+(?:for\s+)?)(\d+)\s*(s|sec|secs|second|seconds|m|min|mins|minute|minutes|h|hr|hrs|hour|hours)\b", lower_q)
    if not t_match:
        t_match = re.search(r"\b(\d+)\s*[- ]?(s|sec|secs|second|seconds|m|min|mins|minute|minutes|h|hr|hrs|hour|hours)\s+(?:timer|countdown)\b", lower_q)
    if t_match:
        from timer_service import timer_service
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

        telemetry.log("FAST_PATH_TRIGGERED", {"query": clean_text, "category": "timer"})
        t_res = timer_service.create_timer(duration_seconds=dur_secs, label=f"{val} {spoken_unit} timer")
        dur_ms = (time.perf_counter() - start_t) * 1000.0
        telemetry.log("FAST_PATH_COMPLETED", {"category": "timer", "duration_ms": dur_ms})
        if t_res.get("success", False):
            await _respond_fast_path(f"Timer set for {val} {spoken_unit}.", send_ws, turn_rec=turn_rec)
            return True
        return False

    # 4c. Dedicated Asynchronous Alarm Fast Path (<15ms execution, 0 LLM calls, native ms-clock:alarm launch and verification)
    a_match = re.search(r"\b(?:(?:set|create|start)\s+(?:an?\s+)?alarm\s+(?:for\s+|at\s+)?|wake\s+me\s+up\s+(?:at\s+|for\s+)?|alarm\s+(?:for\s+|at\s+)?)(.+)$", lower_q)
    if a_match:
        from alarm_service import alarm_service
        time_spec = a_match.group(1).strip()
        telemetry.log("FAST_PATH_TRIGGERED", {"query": clean_text, "category": "alarm"})
        a_res = alarm_service.create_alarm(time_str=time_spec, label="Alarm", open_clock_app=True)
        dur_ms = (time.perf_counter() - start_t) * 1000.0
        telemetry.log("FAST_PATH_COMPLETED", {"category": "alarm", "duration_ms": dur_ms})
        if a_res.get("success", False):
            await _respond_fast_path(a_res["message"], send_ws, turn_rec=turn_rec)
            return True
        return False

    # 4d. Dedicated Alarm Query and Verification Fast Path
    if re.search(r"\b(?:(?:tell\s+me\s+)?(?:whether|if)\s+(?:the\s+)?alarm\s+(?:was\s+|is\s+)?(?:successfully\s+)?(?:configured|set)|is\s+(?:the\s+|an\s+)?alarm\s+set|check\s+(?:the\s+)?alarm|list\s+alarms|active\s+alarms)\b", lower_q):
        from alarm_service import alarm_service
        telemetry.log("FAST_PATH_TRIGGERED", {"query": clean_text, "category": "alarm_query"})
        has_alarm, summary = alarm_service.is_alarm_configured()
        dur_ms = (time.perf_counter() - start_t) * 1000.0
        telemetry.log("FAST_PATH_COMPLETED", {"category": "alarm_query", "duration_ms": dur_ms})
        await _respond_fast_path(summary, send_ws, turn_rec=turn_rec)
        return True

    # 4e. Dedicated Alarm Cancellation Fast Path
    if re.search(r"\b(?:cancel\s+(?:the\s+)?alarm|stop\s+(?:the\s+)?alarm|abort\s+(?:the\s+)?alarm|turn\s+off\s+(?:the\s+)?alarm)\b", lower_q):
        from alarm_service import alarm_service
        telemetry.log("FAST_PATH_TRIGGERED", {"query": clean_text, "category": "alarm_cancel"})
        c_res = alarm_service.cancel_alarm()
        dur_ms = (time.perf_counter() - start_t) * 1000.0
        telemetry.log("FAST_PATH_COMPLETED", {"category": "alarm_cancel", "duration_ms": dur_ms})
        await _respond_fast_path(c_res.get("message", "Alarm cancelled."), send_ws, turn_rec=turn_rec)
        return True

    # 4e-2. Dedicated Reminder Fast Paths (<15ms execution, 0 LLM calls, persistent storage)
    if re.search(r"\b(?:remind\s+me\b|set\s+a\s+reminder)\b", lower_q):
        from alarm_service import alarm_service, parse_reminder_request
        telemetry.log("FAST_PATH_TRIGGERED", {"query": clean_text, "category": "reminder"})
        label, time_spec, rec = parse_reminder_request(clean_text)
        r_res = alarm_service.create_reminder(reminder_text=label, time_str=time_spec, recurrence=rec)
        dur_ms = (time.perf_counter() - start_t) * 1000.0
        telemetry.log("FAST_PATH_COMPLETED", {"category": "reminder", "duration_ms": dur_ms})
        await _respond_fast_path(r_res.get("message", "Reminder set."), send_ws, turn_rec=turn_rec)
        return True

    if re.search(r"\b(?:what\s+reminders|list\s+reminders|check\s+reminders|active\s+reminders|show\s+reminders|my\s+reminders)\b", lower_q):
        from alarm_service import alarm_service
        telemetry.log("FAST_PATH_TRIGGERED", {"query": clean_text, "category": "reminder_query"})
        has_rem, summary = alarm_service.is_reminder_configured()
        dur_ms = (time.perf_counter() - start_t) * 1000.0
        telemetry.log("FAST_PATH_COMPLETED", {"category": "reminder_query", "duration_ms": dur_ms})
        await _respond_fast_path(summary, send_ws, turn_rec=turn_rec)
        return True

    rem_c_m = re.search(r"\b(?:cancel|delete|remove|stop)\s+(?:my\s+|the\s+)?reminder(?:\s+for\s+(.+))?\b", lower_q)
    if rem_c_m:
        from alarm_service import alarm_service
        telemetry.log("FAST_PATH_TRIGGERED", {"query": clean_text, "category": "reminder_cancel"})
        target = (rem_c_m.group(1) or "").strip()
        c_res = alarm_service.cancel_reminder(target)
        dur_ms = (time.perf_counter() - start_t) * 1000.0
        telemetry.log("FAST_PATH_COMPLETED", {"category": "reminder_cancel", "duration_ms": dur_ms})
        await _respond_fast_path(c_res.get("message", "Reminder cancelled."), send_ws, turn_rec=turn_rec)
        return True

    # 4f. Dedicated Timer Query & Cancellation Fast Path
    if re.search(r"\b(?:cancel\s+(?:the\s+)?timer|stop\s+(?:the\s+)?timer|abort\s+(?:the\s+)?timer)\b", lower_q):
        from timer_service import timer_service
        t_cancel = timer_service.cancel_timer("")
        await _respond_fast_path(t_cancel.get("message", "Timer cancelled."), send_ws, turn_rec=turn_rec)
        return True

    if re.search(r"\b(?:list\s+timers|show\s+timers|check\s+timers|active\s+timers|how\s+much\s+time\s+left\s+on\s+(?:the\s+)?timer)\b", lower_q):
        from timer_service import timer_service
        active_t = timer_service.get_active_timers()
        if active_t:
            rem_s = active_t[0]["remaining_seconds"]
            t_msg = f"{len(active_t)} active timer(s). {rem_s} seconds remaining on {active_t[0]['label']}."
        else:
            t_msg = "No active timers."
        await _respond_fast_path(t_msg, send_ws, turn_rec=turn_rec)
        return True

    # 4g. Agenda & Personal Tasks Fast Paths (Milestone 1)
    if decision.intent == "create_task":
        from alarm_service import alarm_service
        telemetry.log("FAST_PATH_TRIGGERED", {"query": clean_text, "category": "agenda_create"})
        params = decision.parameters
        title = params.get("title", "")
        priority = params.get("priority", "NORMAL")
        due_str = params.get("due_time_str")
        task_entry = alarm_service.create_task(
            title=title,
            due_time_str=due_str,
            priority=priority,
        )
        dur_ms = (time.perf_counter() - start_t) * 1000.0
        telemetry.log("FAST_PATH_COMPLETED", {"category": "agenda_create", "duration_ms": dur_ms})
        if task_entry and session_id:
            from conversation_manager import conversation_manager
            conversation_manager.set_active_agenda_item(session_id, task_entry.alarm_id, task_entry.label)
        prio_str = f" with {task_entry.priority.lower()} priority" if task_entry.priority in ("URGENT", "HIGH") else ""
        due_str = f", due {task_entry.target_time_iso}" if task_entry.target_time_iso else ""
        msg = f"Task '{task_entry.label}' created{prio_str}{due_str}."
        await _respond_fast_path(msg, send_ws, turn_rec=turn_rec)
        return True

    if decision.intent == "list_tasks":
        from alarm_service import alarm_service
        telemetry.log("FAST_PATH_TRIGGERED", {"query": clean_text, "category": "agenda_list"})
        active_tasks = alarm_service.list_agenda_items(status="ACTIVE")
        dur_ms = (time.perf_counter() - start_t) * 1000.0
        telemetry.log("FAST_PATH_COMPLETED", {"category": "agenda_list", "duration_ms": dur_ms})
        if not active_tasks:
            summary_msg = "You have no pending tasks on your agenda."
        else:
            if session_id:
                from conversation_manager import conversation_manager
                conversation_manager.set_briefing_items(session_id, [t.to_dict() for t in active_tasks])
            task_strs = [f"{t.label}" + (f" ({t.priority.lower()})" if t.priority in ("URGENT", "HIGH") else "") for t in active_tasks[:5]]
            summary_msg = f"You have {len(active_tasks)} pending task{'s' if len(active_tasks) != 1 else ''}: " + "; ".join(task_strs) + "."
        await _respond_fast_path(summary_msg, send_ws, turn_rec=turn_rec)
        return True

    if decision.intent == "complete_task":
        from alarm_service import alarm_service
        telemetry.log("FAST_PATH_TRIGGERED", {"query": clean_text, "category": "agenda_complete"})
        target = decision.parameters.get("target") or decision.parameters.get("task_id") or ""
        matched, candidates = alarm_service.complete_task(target)
        dur_ms = (time.perf_counter() - start_t) * 1000.0
        telemetry.log("FAST_PATH_COMPLETED", {"category": "agenda_complete", "duration_ms": dur_ms})
        if matched:
            msg = f"Marked task '{matched.label}' as completed."
        elif candidates:
            cand_names = [c.label for c in candidates]
            msg = f"Multiple tasks matched '{target}': {', '.join(cand_names)}. Which one would you like to complete?"
        else:
            msg = f"No active task found matching '{target}'."
        await _respond_fast_path(msg, send_ws, turn_rec=turn_rec)
        return True

    if decision.intent == "reschedule_task":
        from alarm_service import alarm_service
        telemetry.log("FAST_PATH_TRIGGERED", {"query": clean_text, "category": "agenda_reschedule"})
        target = decision.parameters.get("target") or decision.parameters.get("task_id") or ""
        new_time = decision.parameters.get("new_time", "")
        matched, candidates = alarm_service.reschedule_task(target, new_time)
        dur_ms = (time.perf_counter() - start_t) * 1000.0
        telemetry.log("FAST_PATH_COMPLETED", {"category": "agenda_reschedule", "duration_ms": dur_ms})
        if matched:
            msg = f"Rescheduled task '{matched.label}' to {matched.target_time_iso}."
        elif candidates:
            cand_names = [c.label for c in candidates]
            msg = f"Multiple tasks matched '{target}': {', '.join(cand_names)}. Which one would you like to reschedule?"
        else:
            msg = f"Could not reschedule '{target}' to '{new_time}'."
        await _respond_fast_path(msg, send_ws, turn_rec=turn_rec)
        return True

    if decision.intent == "next_focus":
        from alarm_service import alarm_service
        telemetry.log("FAST_PATH_TRIGGERED", {"query": clean_text, "category": "agenda_next_focus"})
        active_tasks = alarm_service.list_agenda_items(status="ACTIVE")
        dur_ms = (time.perf_counter() - start_t) * 1000.0
        telemetry.log("FAST_PATH_COMPLETED", {"category": "agenda_next_focus", "duration_ms": dur_ms})
        if not active_tasks:
            msg = "Your agenda is completely clear. You have no pending tasks to focus on right now."
        else:
            prio_order = {"URGENT": 0, "HIGH": 1, "NORMAL": 2, "LOW": 3}
            sorted_tasks = sorted(active_tasks, key=lambda t: (prio_order.get(t.priority, 2), t.target_timestamp if t.target_timestamp > 0 else float("inf")))
            top_task = sorted_tasks[0]
            if session_id:
                from conversation_manager import conversation_manager
                conversation_manager.set_active_agenda_item(session_id, top_task.alarm_id, top_task.label)
                conversation_manager.set_briefing_items(session_id, [t.to_dict() for t in sorted_tasks])
            priority_note = f"marked as {top_task.priority.lower()} priority" if top_task.priority in ("URGENT", "HIGH") else "next on your agenda"
            msg = f"Your highest priority focus right now is '{top_task.label}', which is {priority_note}."
        await _respond_fast_path(msg, send_ws, turn_rec=turn_rec)
        return True

    # 5. Insomnia & Awake Session Fast Path
    def _parse_awake_duration(text: str) -> Optional[int]:
        """Parse minutes from natural phrasing like '30 minutes', 'two hours', 'an hour', 'half an hour'."""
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

    # Status query
    is_status_query = bool(
        re.search(r"\b(?:how much time is left|time left in (?:my |the )?(?:current )?(?:awake |insomnia |power )?session)\b", lower_q)
        or re.search(r"\b(?:show me (?:my )?(?:current )?(?:power|awake|insomnia)[-\s]session status)\b", lower_q)
        or lower_q in (
            "awake status", "insomnia status", "is insomnia active", "check awake session",
            "sleep guard status", "are you keeping the laptop awake", "is the laptop awake",
            "is my laptop staying awake", "power-session status", "power session status"
        )
    )
    if is_status_query:
        telemetry.log("FAST_PATH_TRIGGERED", {"query": clean_text, "category": "awake_session"})
        res = await computer_tools.get_awake_session_status()
        dur_ms = (time.perf_counter() - start_t) * 1000.0
        telemetry.log("FAST_PATH_COMPLETED", {"category": "awake_session", "duration_ms": dur_ms})
        if res.get("is_active"):
            rem = res.get("remaining_minutes")
            time_str = f"{rem} minutes" if rem is not None else "indefinite"
            batt_info = res.get("power_metrics", {}).get("battery_percent")
            batt_str = f" Battery is at {int(batt_info)} percent." if batt_info is not None else ""
            spoken = f"Awake session is active with {time_str} remaining.{batt_str}"
        else:
            spoken = "No active awake session. Standard sleep policies are in effect."
        await _respond_fast_path(spoken, send_ws)
        return True

    # Extend query
    is_extend_query = bool(
        re.search(r"\bextend\s+(?:my\s+|the\s+)?(?:awake\s+|insomnia\s+|power\s+)?session\b", lower_q)
        or re.search(r"\badd\s+(?:more\s+)?time\s+to\s+(?:my\s+|the\s+)?(?:awake\s+|insomnia\s+|power\s+)?session\b", lower_q)
    )
    if is_extend_query:
        mins = _parse_awake_duration(lower_q) or 15
        telemetry.log("FAST_PATH_TRIGGERED", {"query": clean_text, "category": "awake_session", "minutes": mins})
        res = await computer_tools.extend_awake_session(additional_minutes=mins)
        dur_ms = (time.perf_counter() - start_t) * 1000.0
        telemetry.log("FAST_PATH_COMPLETED", {"category": "awake_session", "duration_ms": dur_ms})
        spoken = res.get("message", f"Extended awake session by {mins} minutes.")
        await _respond_fast_path(spoken, send_ws)
        return True

    # End / Cancel query
    is_end_query = bool(
        re.search(r"\b(?:end|stop|cancel|terminate|kill)\s+(?:the\s+|my\s+)?(?:awake\s+|insomnia\s+|power\s+)?session\b", lower_q)
        or lower_q in (
            "stop awake", "stop awake session", "end awake session", "cancel awake session",
            "stop insomnia", "disable insomnia", "insomnia off", "allow sleep", "enable sleep",
            "resume normal sleep", "stop keeping awake"
        )
    )
    if is_end_query:
        telemetry.log("FAST_PATH_TRIGGERED", {"query": clean_text, "category": "awake_session"})
        res = await computer_tools.end_awake_session()
        dur_ms = (time.perf_counter() - start_t) * 1000.0
        telemetry.log("FAST_PATH_COMPLETED", {"category": "awake_session", "duration_ms": dur_ms})
        spoken = res.get("message", "Awake session ended. Sleep policy restored.")
        await _respond_fast_path(spoken, send_ws)
        return True

    # Start query
    is_start_query = bool(
        re.search(r"\bkeep\s+(?:my\s+)?(?:laptop|computer|screen|pc|system)?\s*awake\b", lower_q)
        or re.search(r"\bprevent\s+(?:system\s+|laptop\s+)?sleep\b", lower_q)
        or re.search(r"\bstart\s+(?:an?\s+)?(?:awake|insomnia)\s+session\b", lower_q)
        or re.search(r"\bstay\s+awake\b", lower_q)
        or lower_q in ("insomnia on", "enable insomnia")
    )
    if is_start_query:
        mins = _parse_awake_duration(lower_q)
        telemetry.log("FAST_PATH_TRIGGERED", {"query": clean_text, "category": "awake_session", "minutes": mins})
        res = await computer_tools.start_awake_session(duration_minutes=mins)
        dur_ms = (time.perf_counter() - start_t) * 1000.0
        telemetry.log("FAST_PATH_COMPLETED", {"category": "awake_session", "duration_ms": dur_ms})
        if mins:
            spoken = res.get("message", f"Awake session started for {mins} minutes.")
        else:
            spoken = res.get("message", "Awake session started indefinitely.")
        await _respond_fast_path(spoken, send_ws)
        return True

    if lower_q in ("freeze background apps", "freeze background processes", "suspend background apps"):
        telemetry.log("FAST_PATH_TRIGGERED", {"query": clean_text, "category": "awake_session"})
        res = await computer_tools.freeze_background_apps()
        dur_ms = (time.perf_counter() - start_t) * 1000.0
        telemetry.log("FAST_PATH_COMPLETED", {"category": "awake_session", "duration_ms": dur_ms})
        count = res.get("suspended_count", 0)
        spoken = f"Suspended {count} background applications to conserve battery."
        await _respond_fast_path(spoken, send_ws)
        return True

    if lower_q in ("resume background apps", "resume background processes", "unfreeze background apps"):
        telemetry.log("FAST_PATH_TRIGGERED", {"query": clean_text, "category": "awake_session"})
        res = await computer_tools.resume_background_apps()
        dur_ms = (time.perf_counter() - start_t) * 1000.0
        telemetry.log("FAST_PATH_COMPLETED", {"category": "awake_session", "duration_ms": dur_ms})
        count = res.get("resumed_count", 0)
        spoken = f"Resumed {count} background applications."
        await _respond_fast_path(spoken, send_ws)
        return True

    # 6. Live Weather Fast Path (<500ms execution, 0 LLM calls)
    weather_m = re.search(
        r"\b(?:what(?:'s|\s+is)?\s+(?:the\s+)?(?:current\s+|today(?:'s)?\s+)?weather(?:\s+(?:in|for|at)\s+([a-zA-Z\s]+))?|"
        r"weather(?:\s+(?:in|for|at)\s+([a-zA-Z\s]+))?|"
        r"how(?:'s|\s+is)\s+the\s+weather(?:\s+(?:in|for|at)\s+([a-zA-Z\s]+))?|"
        r"forecast(?:\s+(?:in|for|at)\s+([a-zA-Z\s]+))?|"
        r"temperature(?:\s+(?:in|for|at)\s+([a-zA-Z\s]+))?)\b",
        clean_q,
        flags=re.IGNORECASE
    )
    if weather_m or lower_q in ("weather", "current weather", "forecast", "what's the weather", "how's the weather", "temperature"):
        from current_info import current_info_service
        loc = ""
        if weather_m:
            loc = (weather_m.group(1) or weather_m.group(2) or weather_m.group(3) or weather_m.group(4) or weather_m.group(5) or "").strip()
        telemetry.log("FAST_PATH_TRIGGERED", {"query": clean_text, "category": "weather", "location": loc})
        w_res = await current_info_service.fetch_live_weather(loc)
        dur_ms = (time.perf_counter() - start_t) * 1000.0
        telemetry.log("FAST_PATH_COMPLETED", {"category": "weather", "duration_ms": dur_ms})
        spoken = w_res.summary if w_res and w_res.summary else "Unable to retrieve live weather right now."
        await _respond_fast_path(spoken, send_ws, turn_rec=turn_rec)
        return True

    return False


async def process_message(session_id: str, user_text: str, ws: Optional[WebSocket] = None, metadata: Optional[Dict[str, Any]] = None):
    """Process incoming voice/text request through multi-step agent loop, tool execution, and TTS."""
    if session_id not in conversations:
        conversations[session_id] = []

    meta = metadata or {}
    turn_id = meta.get("utterance_id")
    turn_rec = latency_tracker.start_turn(turn_id=turn_id, query=user_text, session_id=session_id)
    if "vad_ms" in meta:
        turn_rec.vad_ms = float(meta["vad_ms"])
    if "stt_ms" in meta:
        turn_rec.stt_ms = float(meta["stt_ms"])
    if "audio_dur_s" in meta:
        turn_rec.audio_dur_s = float(meta["audio_dur_s"])

    if "activate" in user_text.lower():
        refresh_data()

    async def send_ws(payload: Dict[str, Any]):
        if ws is not None:
            try:
                await ws.send_json(payload)
            except Exception:
                pass

    # Deterministic Fast Paths (<80ms execution, zero LLM overhead)
    if await try_fast_path(user_text, session_id, send_ws, turn_rec=turn_rec):
        return

    # Phase 5: Anaphoric Reference Resolution (e.g. "close it", "stop it", "the previous one")
    from conversation_manager import conversation_manager
    resolved_text, bindings = conversation_manager.resolve_references(session_id, user_text)
    if bindings:
        print(f"  [spidy:context] Resolved reference: \"{user_text}\" -> \"{resolved_text}\" (bindings={bindings})", flush=True)
        user_text = resolved_text

    # Guard: If reference resolution identifies ambiguity requiring user clarification (e.g. "close it" when multiple apps are open)
    if bindings.get("requires_clarification"):
        clarification_msg = bindings.get("clarification_prompt", "Which application would you like me to close?")
        audio, tts_info = await synthesize_speech_resilient(clarification_msg)
        conversations[session_id].append({"role": "user", "content": user_text})
        conversation_manager.add_turn(session_id, role="user", content=user_text)
        conversations[session_id].append({"role": "assistant", "content": clarification_msg})
        conversation_manager.add_turn(session_id, role="assistant", content=clarification_msg)
        await send_ws({
            "type": "response",
            "text": clarification_msg,
            "spoken_text": clarification_msg,
            "audio": base64.b64encode(audio).decode("utf-8") if audio else "",
            "tts_status": tts_info.get("status", "ok") if isinstance(tts_info, dict) else "ok",
            "played_on_host": True,
            "host_audio_played": True,
            "requires_clarification": True,
            "candidates": bindings.get("candidates", []),
        })
        return

    ctx = get_session_context(session_id)
    prior_history = conversations[session_id][-15:]
    conversations[session_id].append({"role": "user", "content": user_text})
    conversation_manager.add_turn(session_id, role="user", content=user_text)
    history = prior_history

    lower_q = user_text.lower().strip()
    decision = intent_router.route(user_text, session_id=session_id, metadata=meta)

    # Fast path for media controls (play/pause, next, previous, mute)
    if decision.route_type == RouteType.DIRECT_MEDIA:
        import computer_tools
        act_map = {
            "play": "play", "pause": "pause", "resume music": "play", "play music": "play",
            "pause music": "pause", "stop music": "stop", "next track": "next",
            "next song": "next", "previous track": "previous", "previous song": "previous",
            "mute music": "mute",
        }
        res = await computer_tools.control_media(act_map.get(lower_q, "play_pause"))
        spoken_ans = "Done."
        audio, _ = await synthesize_speech_resilient(spoken_ans)
        await send_ws({"type": "agent_state", "state": "SUCCESS", "message": res.get("message", "Media updated")})
        await send_ws({
            "type": "response",
            "text": spoken_ans,
            "spoken_text": spoken_ans,
            "audio": base64.b64encode(audio).decode("utf-8") if audio else "",
            "played_on_host": True,
            "host_audio_played": True,
        })
        return

    # Phase 4/5: Instant Interruption & Task Status Fast Paths (Zero LLM round-trip)
    if decision.route_type == RouteType.CANCEL:
        stop_playback()
        target_kw = None
        m_cancel = re.match(r"^(?:cancel|stop|abort)\s+(?:the\s+)?(.+?)\s+task$", lower_q)
        if m_cancel:
            target_kw = m_cancel.group(1).strip()
        else:
            agent_controller.cancel_task(session_id)
        cancelled_list = await task_manager.cancel_task(target_kw)
        try:
            await task_orchestrator.cancel_all()
        except Exception:
            pass
        spoken_ans = f"Cancelled {len(cancelled_list)} task." if target_kw and cancelled_list else "Stopped."
        audio, _ = await synthesize_speech_resilient(spoken_ans)
        await send_ws({
            "type": "agent_state",
            "state": "IDLE",
            "message": "Stopped by user.",
        })
        await send_ws({
            "type": "response",
            "text": spoken_ans,
            "spoken_text": spoken_ans,
            "audio": base64.b64encode(audio).decode("utf-8") if audio else "",
            "played_on_host": True,
            "host_audio_played": True,
        })
        return

    if decision.route_type == RouteType.STATUS_QUERY:
        active_canonical = task_orchestrator.get_active_task()
        if active_canonical:
            summary = task_orchestrator.get_status_summary()
        else:
            summary = task_manager.get_task_status_summary()
        audio, _ = await synthesize_speech_resilient(summary)
        await send_ws({
            "type": "response",
            "text": summary,
            "spoken_text": summary,
            "audio": base64.b64encode(audio).decode("utf-8") if audio else "",
            "played_on_host": True,
            "host_audio_played": True,
        })
        return

    # 0.9 Compound Multitasking Request Decomposition & Explicit Plan Execution
    if decision.route_type == RouteType.MULTITASK:
        sub_requests = decision.parameters.get("sub_requests", [])
        execution_mode = decision.parameters.get("execution_mode", "parallel")

        await send_ws({
            "type": "agent_state",
            "state": "WORKING",
            "message": f"Multitasking ({len(sub_requests)} tasks, {execution_mode})...",
            "detail": " | ".join(sub_requests),
        })

        # Explicit Canonical Task Plan Representation
        canonical_task = task_orchestrator.create_task(
            original_request=user_text,
            normalized_goal=f"Execute {len(sub_requests)} actions: {', '.join(sub_requests)}",
            session_id=session_id,
        )
        canonical_task.transition_to(TaskStatus.PLANNING, f"Creating {execution_mode} plan for {len(sub_requests)} steps")
        print(f"  [spidy:plan] Plan created: {len(sub_requests)} steps for '{user_text}' (mode={execution_mode}, task_id={canonical_task.task_id})", flush=True)

        step_optional_flags: List[bool] = []
        for s_idx, sub_q in enumerate(sub_requests):
            domain = task_manager.classify_resource_domain(sub_q) if task_manager else "system"
            depends = [s_idx - 1] if (execution_mode == "sequential" and s_idx > 0) else []
            from task_orchestrator import is_presentation_only_step
            is_opt = bool(s_idx > 0 and is_presentation_only_step(sub_q) and not all(step_optional_flags))
            step_optional_flags.append(is_opt)
            canonical_task.add_step(
                step_id=s_idx,
                name=f"Step {s_idx + 1}",
                description=sub_q,
                tool_name="sub_task",
                arguments={"request": sub_q, "domain": str(domain), "optional": is_opt},
                role="CHIEF",
                depends_on=depends,
            )

        canonical_task.transition_to(TaskStatus.RUNNING, "Executing plan steps")

        async def _run_sub_task(sub_q: str, step_num: int) -> Dict[str, Any]:
            sq = sub_q.lower().strip()
            print(f"  [spidy:task] Step {step_num}/{len(sub_requests)}: {sub_q} [START]", flush=True)

            # 1) News sub-task
            if any(k in sq for k in ("news", "headlines", "headline", "top stories")):
                cat = "top"
                if any(w in sq for w in ("tech", "technology", "ai", "software")):
                    cat = "technology"
                elif any(w in sq for w in ("india", "nation")):
                    cat = "india"
                elif any(w in sq for w in ("business", "market", "economy", "finance")):
                    cat = "business"
                elif any(w in sq for w in ("world", "global")):
                    cat = "world"
                from live_information_manager import live_information_manager
                print(f"  [spidy:tool] Calling live_information_manager.fetch_news(category={cat})", flush=True)
                info_res = await live_information_manager.fetch_news(category=cat, query=sub_q)
                surf_id = f"surf_intel_{int(time.time()*1000)}"
                surface = SurfaceModel(
                    surface_id=surf_id,
                    surface_type=SurfaceType.INTELLIGENCE,
                    title=f"Intelligence: {info_res.topic}",
                    data=info_res.to_dict(),
                )
                await send_ws({"type": "surface_event", "action": "OPEN", "surface": surface.to_dict()})
                succ = bool(info_res.stories or info_res.is_live)
                print(f"  [spidy:verify] Verification result: verified={succ} - stories={len(info_res.stories)}", flush=True)
                return {"summary": info_res.summary, "action": "get_news", "success": succ, "verified": succ}

            # 2) Screen vision sub-task
            if any(k in sq for k in ("screen", "window", "looking at", "summarize this")):
                print(f"  [spidy:tool] Calling screen_vision_service.analyze_screen_human_async()", flush=True)
                vision_res = await screen_vision_service.analyze_screen_human_async(sub_q, llm_provider=provider)
                surf_id = f"surf_vision_{int(time.time()*1000)}"
                surface = SurfaceModel(
                    surface_id=surf_id,
                    surface_type=SurfaceType.SCREEN_VISION,
                    title=f"Screen Vision: {vision_res.application}",
                    data=vision_res.to_dict(),
                )
                await send_ws({"type": "surface_event", "action": "OPEN", "surface": surface.to_dict()})
                print(f"  [spidy:verify] Verification result: verified=True - window={vision_res.application}", flush=True)
                return {"summary": vision_res.summary, "action": "analyze_screen", "success": True, "verified": True}

            # 3) Location sub-task
            if any(k in sq for k in ("where am i", "my location", "current location", "which city", "which state")):
                import computer_tools
                print(f"  [spidy:tool] Calling computer_tools.get_user_location()", flush=True)
                loc_res = await computer_tools.get_user_location()
                succ = loc_res.get("success", False)
                print(f"  [spidy:verify] Verification result: verified={succ} - loc={loc_res.get('message', '')}", flush=True)
                return {"summary": loc_res.get("message", ""), "action": "get_user_location", "success": succ, "verified": succ}

            # 4) Deterministic tool intent sub-task
            det = agent_controller.match_deterministic_intent(sub_q)
            if det:
                t_name, t_args = det
                print(f"  [spidy:tool] Calling deterministic {t_name}({t_args})", flush=True)
                res = await tool_registry.execute(t_name, t_args, context=ctx)
                succ = bool(res.get("success", False)) if isinstance(res, dict) else False
                ver = bool(res.get("verified", False)) if (isinstance(res, dict) and "verified" in res) else succ
                # Strict semantics: unverified actions cannot be marked as successful
                effective_success = succ and ver
                print(f"  [spidy:verify] Verification result: verified={ver} - success={effective_success} msg={res.get('message', '')}", flush=True)
                return {
                    "summary": res.get("message") or res.get("error") or f"Executed {t_name}.",
                    "action": t_name,
                    "app": res.get("app") or res.get("app_name") or t_args.get("app_name"),
                    "success": effective_success,
                    "verified": ver,
                    "error": res.get("error"),
                    "message": res.get("message"),
                }

            # 5) Autonomous agent sub-task
            print(f"  [spidy:tool] Calling agent_controller.run_autonomous_loop('{sub_q}')", flush=True)
            sub_res = await agent_controller.run_autonomous_loop(
                session_id=f"{session_id}_sub_{int(time.time()*1000)}",
                user_request=sub_q,
                context=ctx,
                system_prompt=get_system_prompt(ctx, user_query=sub_q),
                tools_schema=SPIDY_TOOLS,
                ws=ws,
                execute_tool_fn=execute_tool,
                synthesize_speech_fn=None,
                conversation_history=history[:-1],
            )
            act_succ = bool(sub_res.get("action_success", sub_res.get("success", False))) if isinstance(sub_res, dict) else False
            # If verified is explicitly specified in sub_res, honor it; otherwise default to action_success
            if isinstance(sub_res, dict) and "verified" in sub_res:
                ver = bool(sub_res["verified"])
            elif isinstance(sub_res, dict) and "action_verified" in sub_res:
                ver = bool(sub_res["action_verified"])
            else:
                ver = act_succ
            effective_success = bool(act_succ and ver)
            print(f"  [spidy:verify] Verification result: verified={ver} - action={sub_res.get('action_executed')} success={effective_success}", flush=True)
            return {
                "summary": sub_res.get("spoken_text") or sub_res.get("text") or sub_res.get("message") or f"Completed {sub_q}.",
                "action": sub_res.get("action_executed") or "sub_task",
                "success": effective_success,
                "verified": ver,
                "error": sub_res.get("error"),
                "message": sub_res.get("message"),
            }

        summaries = []
        executed_actions = []
        all_success = True
        has_failed = False
        step_results = []

        if execution_mode == "sequential":
            # Sequential execution with strict failure halt
            for s_idx, sub_q in enumerate(sub_requests):
                step_num = s_idx + 1
                if has_failed:
                    print(f"  [spidy:task] Step {step_num}/{len(sub_requests)}: {sub_q} [BLOCKED - dependency failed]", flush=True)
                    for stp in canonical_task.steps:
                        if stp.step_id == s_idx:
                            stp.status = "BLOCKED"
                            stp.error = "Previous dependent step failed"
                    step_results.append({"summary": f"Skipped '{sub_q}' because previous action failed.", "action": "blocked", "success": False, "verified": False})
                    continue

                try:
                    domain = task_manager.classify_resource_domain(sub_q) if task_manager else "system"
                    try:
                        _, at = await task_manager.spawn_sub_task(
                            user_request=sub_q,
                            coro_fn=lambda q=sub_q, s=step_num: _run_sub_task(q, s),
                            domain=domain,
                        )
                        res = await at
                    except Exception as e_spawn:
                        print(f"  [spidy:multitask] spawn_sub_task fallback ({e_spawn})", flush=True)
                        res = await _run_sub_task(sub_q, step_num)

                    step_results.append(res)
                    is_step_valid = bool(res.get("success", False) and res.get("verified", False))
                    if is_step_valid:
                        canonical_task.complete_step(
                            s_idx,
                            observation=res.get("summary", ""),
                            evidence=f"Action {res.get('action')} verified",
                            verified=True,
                            output=res,
                        )
                        print(f"  [spidy:task] Step {step_num}/{len(sub_requests)}: {sub_q} [DONE]", flush=True)
                    else:
                        has_failed = True
                        all_success = False
                        err_reason = res.get("error") or res.get("summary") or "Action failed or unverified"
                        canonical_task.fail_step(s_idx, error=err_reason)
                        print(f"  [spidy:task] Step {step_num}/{len(sub_requests)}: {sub_q} [FAILED: {err_reason}]", flush=True)
                except Exception as e_step:
                    has_failed = True
                    all_success = False
                    canonical_task.fail_step(s_idx, error=str(e_step))
                    step_results.append({"summary": f"Error executing '{sub_q}': {e_step}", "action": "error", "success": False, "verified": False})
                    print(f"  [spidy:task] Step {step_num}/{len(sub_requests)}: {sub_q} [FAILED: {e_step}]", flush=True)
        else:
            # Parallel execution with task_manager resource domain locking
            async_tasks = []
            for s_idx, sub_q in enumerate(sub_requests):
                domain = task_manager.classify_resource_domain(sub_q) if task_manager else "system"
                try:
                    _, at = await task_manager.spawn_sub_task(
                        user_request=sub_q,
                        coro_fn=lambda q=sub_q, s=s_idx+1: _run_sub_task(q, s),
                        domain=domain,
                    )
                    async_tasks.append(at)
                except Exception as e_spawn:
                    print(f"  [spidy:multitask] spawn_sub_task fallback ({e_spawn})", flush=True)
                    async_tasks.append(asyncio.create_task(_run_sub_task(sub_q, s_idx + 1)))
            raw_results = await asyncio.gather(*async_tasks, return_exceptions=True)
            for s_idx, r in enumerate(raw_results):
                step_num = s_idx + 1
                sub_q = sub_requests[s_idx]
                if isinstance(r, dict):
                    step_results.append(r)
                    is_par_valid = bool(r.get("success", False) and r.get("verified", True))
                    if is_par_valid:
                        canonical_task.complete_step(s_idx, observation=r.get("summary", ""), verified=r.get("verified", True), output=r)
                        print(f"  [spidy:task] Step {step_num}/{len(sub_requests)}: {sub_q} [DONE]", flush=True)
                    else:
                        all_success = False
                        canonical_task.fail_step(s_idx, error=r.get("summary", "Failed"))
                        print(f"  [spidy:task] Step {step_num}/{len(sub_requests)}: {sub_q} [FAILED]", flush=True)
                elif isinstance(r, Exception):
                    all_success = False
                    canonical_task.fail_step(s_idx, error=str(r))
                    step_results.append({"summary": f"Task issue: {r}", "action": "error", "success": False, "verified": False})
                    print(f"  [spidy:task] Step {step_num}/{len(sub_requests)}: {sub_q} [FAILED: {r}]", flush=True)

        for r in step_results:
            if r.get("summary"):
                summaries.append(str(r["summary"]).strip())
            if r.get("action") and r["action"] != "blocked":
                executed_actions.append(str(r["action"]))

        from task_orchestrator import GoalOutcome, aggregate_goal_outcome
        step_records = []
        for s_idx, r in enumerate(step_results):
            is_opt = step_optional_flags[s_idx] if s_idx < len(step_optional_flags) else False
            step_records.append({
                "step_id": s_idx,
                "optional": is_opt,
                "success": bool(r.get("success", False)),
                "verified": bool(r.get("verified", False)),
                "cancelled": bool(r.get("cancelled", False)),
            })

        goal_outcome = aggregate_goal_outcome(step_records)
        goal_status = goal_outcome["goal_status"]
        all_success = bool(goal_outcome["action_success"])
        succeeded_steps = len(canonical_task.completed_steps)
        total_steps = len(canonical_task.steps)

        if goal_status in (GoalOutcome.GOAL_COMPLETED.value, GoalOutcome.OPTIONAL_STEP_FAILED.value):
            final_plan_status = TaskStatus.SUCCEEDED
            status_label = goal_status
        elif goal_status == GoalOutcome.GOAL_CANCELLED.value:
            final_plan_status = TaskStatus.CANCELLED
            status_label = goal_status
        elif goal_status == GoalOutcome.PARTIALLY_COMPLETED.value:
            final_plan_status = TaskStatus.PARTIAL
            status_label = goal_status
        else:
            final_plan_status = TaskStatus.FAILED
            status_label = goal_status

        try:
            canonical_task.transition_to(TaskStatus.VERIFYING, "Verifying compound execution outcome")
            canonical_task.final_verification = bool(goal_outcome["final_verification"])
            canonical_task.transition_to(final_plan_status, f"{goal_status}: {succeeded_steps}/{total_steps} steps succeeded")
        except Exception:
            pass

        await send_ws({
            "type": "task_progress",
            "task_id": canonical_task.task_id,
            "task_title": canonical_task.normalized_goal[:80],
            "task_status": final_plan_status.value if hasattr(final_plan_status, "value") else str(final_plan_status),
            "goal_status": goal_status,
            "progress": round(succeeded_steps / max(1, total_steps), 3),
            "verified": bool(goal_outcome["final_verification"]),
            "completed_steps": succeeded_steps,
            "total_steps": total_steps,
        })

        print(f"  [spidy:plan] Execution complete: {status_label} ({succeeded_steps}/{total_steps} succeeded)", flush=True)

        # Synchronize multi-action results with conversation manager and desktop state tracking
        opened_apps = []
        closed_apps = []
        for r in step_results:
            if isinstance(r, dict) and r.get("success"):
                act = str(r.get("action", ""))
                app_val = r.get("app") or r.get("app_name")
                if ("open" in act or act == "open_application") and app_val:
                    opened_apps.append(str(app_val))
                elif ("close" in act or act == "close_application") and app_val:
                    closed_apps.append(str(app_val))

        if goal_status == GoalOutcome.OPTIONAL_STEP_FAILED.value:
            req_summaries = [
                str(r["summary"]).strip()
                for idx, r in enumerate(step_results)
                if r.get("summary") and not (idx < len(step_optional_flags) and step_optional_flags[idx])
            ]
            combined_spoken = " ".join(req_summaries) if req_summaries else " ".join(summaries)
        else:
            combined_spoken = " ".join(summaries) if summaries else f"Completed {succeeded_steps} of {total_steps} tasks."
        try:
            from conversation_manager import conversation_manager
            if opened_apps or closed_apps:
                conversation_manager.update_desktop_state(
                    session_id,
                    apps_opened=opened_apps,
                    apps_closed=closed_apps,
                )
            conversation_manager.add_turn(
                session_id,
                role="assistant",
                content=combined_spoken,
                tool_executed=",".join(executed_actions) if executed_actions else "multitask",
                tool_success=all_success,
            )
        except Exception as e_sync:
            print(f"  [spidy:context] Failed to sync multitask to conversation manager: {e_sync}", flush=True)

        audio, tts_info = await synthesize_speech_resilient(combined_spoken)
        conversations[session_id].append({"role": "assistant", "content": combined_spoken})
        await send_ws({
            "type": "response",
            "text": combined_spoken,
            "spoken_text": combined_spoken,
            "audio": base64.b64encode(audio).decode("utf-8") if audio else "",
            "tts_status": tts_info.get("status", "ok"),
            "action_executed": ",".join(executed_actions) if executed_actions else "multitask",
            "action_success": all_success,
            "goal_status": goal_status,
            "verified": bool(goal_outcome["final_verification"]),
            "action_count": len(executed_actions),
            "multitask_count": len(sub_requests),
            "execution_mode": execution_mode,
            "succeeded_steps": succeeded_steps,
            "total_steps": total_steps,
            "played_on_host": True,
            "host_audio_played": True,
        })
        return

    # 1. Surface Navigation Voice Commands
    if decision.route_type == RouteType.SURFACE_NAV and decision.intent == "close_surface":
        await send_ws({
            "type": "surface_event",
            "action": "CLOSE",
            "surface": {"surface_id": "active"},
        })
        spoken_ans = "Surface closed."
        audio, _ = await synthesize_speech_resilient(spoken_ans)
        await send_ws({
            "type": "response",
            "text": spoken_ans,
            "spoken_text": spoken_ans,
            "audio": base64.b64encode(audio).decode("utf-8") if audio else "",
            "played_on_host": True,
            "host_audio_played": True,
        })
        return

    if decision.route_type == RouteType.SURFACE_NAV and decision.intent == "back_surface":
        await send_ws({
            "type": "surface_event",
            "action": "BACK",
            "surface": {"surface_id": "active"},
        })
        spoken_ans = "Returning to previous surface."
        audio, _ = await synthesize_speech_resilient(spoken_ans)
        await send_ws({
            "type": "response",
            "text": spoken_ans,
            "spoken_text": spoken_ans,
            "audio": base64.b64encode(audio).decode("utf-8") if audio else "",
            "played_on_host": True,
            "host_audio_played": True,
        })
        return

    # 1.5. Living Memory Storage & Recall Voice Commands
    if decision.route_type == RouteType.LIVING_MEMORY and decision.intent == "remember_preference":
        pref_text = user_text
        for prefix in ("remember that i prefer ", "remember that i like ", "remember that ", "remember i prefer ", "remember my preference that ", "remember my "):
            if lower_q.startswith(prefix):
                pref_text = user_text[len(prefix):].strip()
                break

        key = f"user_preference_{int(time.time()*1000)}"
        memory_manager.remember(key, pref_text, category="preference", confidence=1.0)
        memory_manager.update_working_context("last_saved_preference", pref_text)

        spoken_ans = f"I will remember that you prefer {pref_text}." if "prefer" in lower_q else f"I've remembered that: {pref_text}."
        audio, _ = await synthesize_speech_resilient(spoken_ans)
        conversations[session_id].append({"role": "assistant", "content": spoken_ans})
        await send_ws({
            "type": "agent_state",
            "state": "SUCCESS",
            "message": "Preference remembered",
            "detail": pref_text,
        })
        await send_ws({
            "type": "response",
            "text": spoken_ans,
            "spoken_text": spoken_ans,
            "audio": base64.b64encode(audio).decode("utf-8") if audio else "",
            "tts_status": "ok",
            "played_on_host": True,
            "host_audio_played": True,
        })
        return

    if decision.route_type == RouteType.LIVING_MEMORY and decision.intent == "recall_preference":
        recalled = memory_manager.recall("preference") or memory_manager.get_relevant_context("preference") or memory_manager.get_relevant_context(user_text)
        if recalled:
            spoken_ans = f"Here is what I remember: {recalled.replace('- ', '').strip()}"
        else:
            spoken_ans = "I don't have any specific preferences saved yet."

        audio, _ = await synthesize_speech_resilient(spoken_ans)
        conversations[session_id].append({"role": "assistant", "content": spoken_ans})
        await send_ws({
            "type": "agent_state",
            "state": "SUCCESS",
            "message": "Memory retrieved",
        })
        await send_ws({
            "type": "response",
            "text": spoken_ans,
            "spoken_text": spoken_ans,
            "audio": base64.b64encode(audio).decode("utf-8") if audio else "",
            "tts_status": "ok",
            "played_on_host": True,
            "host_audio_played": True,
        })
        return

    # 1.8 Accurate Geographical Location Fast Path ("Where am I?", "What is my current location?")
    if decision.route_type == RouteType.LOCATION:
        await send_ws({
            "type": "agent_state",
            "state": "WORKING",
            "message": "Resolving your location...",
            "detail": user_text,
        })
        import computer_tools
        loc_res = await computer_tools.get_user_location()
        spoken_ans = loc_res.get("message", "I could not verify your location right now.")
        audio, tts_info = await synthesize_speech_resilient(spoken_ans)
        conversations[session_id].append({"role": "assistant", "content": spoken_ans})
        await send_ws({
            "type": "response",
            "text": spoken_ans,
            "spoken_text": spoken_ans,
            "audio": base64.b64encode(audio).decode("utf-8") if audio else "",
            "tts_status": tts_info.get("status", "ok"),
            "action_executed": "get_user_location",
            "action_success": loc_res.get("success", False),
            "location": loc_res,
            "played_on_host": True,
            "host_audio_played": True,
        })
        return

    # 1.9 Operating Mode Voice Switching Fast-Path
    if decision.route_type == RouteType.OPERATING_MODE:
        target_mode_str = decision.parameters.get("target_mode", "")
        from operating_modes import mode_manager
        if mode_manager.set_mode(target_mode_str):
            cfg = mode_manager.get_config()
            confirm_text = f"Switched operating mode to {cfg.display_name}. {cfg.tagline}."
            # Broadcast mode change to all active WebSocket clients so UI updates
            for sid, sock in list(active_websockets.items()):
                try:
                    await sock.send_json({
                        "type": "operating_mode_changed",
                        "mode": cfg.id,
                        "display_name": cfg.display_name,
                    })
                except Exception:
                    pass
            audio, tts_info = await synthesize_speech_resilient(confirm_text)
            conversations[session_id].append({"role": "assistant", "content": confirm_text})
            await send_ws({
                "type": "emotion",
                "emotion": "SATISFIED",
                "intensity": 1.0,
            })
            await send_ws({
                "type": "response",
                "text": confirm_text,
                "spoken_text": confirm_text,
                "audio": base64.b64encode(audio).decode("utf-8") if audio else "",
                "tts_status": "ok",
                "action_executed": "set_operating_mode",
                "mode": cfg.id,
                "emotion": "SATISFIED",
                "played_on_host": True,
                "host_audio_played": True,
            })
            return

    # 1.95 Real-Time Market & Indices Fast-Path
    if decision.route_type == RouteType.MARKET_DATA:
        await send_ws({
            "type": "agent_state",
            "state": "WORKING",
            "message": "Retrieving live market indices...",
            "detail": user_text,
        })
        from market_data_service import market_data_service
        market_summary = await market_data_service.format_spoken_market_summary()
        market_strip = await market_data_service.format_market_strip()

        surf_id = f"surf_market_{int(time.time()*1000)}"
        surface = SurfaceModel(
            surface_id=surf_id,
            surface_type=SurfaceType.UNIFIED,
            title="Live Market Intelligence",
            data={
                "market_quotes": market_strip,
                "insight": market_summary,
            },
        )
        await send_ws({
            "type": "surface_event",
            "action": "OPEN",
            "surface": surface.to_dict(),
        })

        audio, tts_info = await synthesize_speech_resilient(market_summary)
        conversations[session_id].append({"role": "assistant", "content": market_summary})
        await send_ws({
            "type": "response",
            "text": market_summary,
            "spoken_text": market_summary,
            "audio": base64.b64encode(audio).decode("utf-8") if audio else "",
            "tts_status": "ok",
            "action_executed": "get_market_data",
            "surface_id": surf_id,
            "played_on_host": True,
            "host_audio_played": True,
        })
        return

    # 2. Real-Time Current News / Intelligence Surface
    if decision.route_type == RouteType.NEWS_INFO:
        await send_ws({
            "type": "agent_state",
            "state": "WORKING",
            "message": "Gathering real-time intelligence...",
            "detail": user_text,
        })
        category = "top"
        if any(w in lower_q for w in ("tech", "technology", "ai", "software", "gadget")):
            category = "technology"
        elif any(w in lower_q for w in ("india", "nation", "delhi", "mumbai")):
            category = "india"
        elif any(w in lower_q for w in ("business", "market", "economy", "finance", "stock")):
            category = "business"
        elif any(w in lower_q for w in ("world", "global", "international")):
            category = "world"

        from live_information_manager import live_information_manager
        info_res = await live_information_manager.fetch_news(category=category, query=user_text)

        try:
            from market_data_service import market_data_service
            market_strip = await market_data_service.format_market_strip()
        except Exception:
            market_strip = []

        surf_id = f"surf_intel_{int(time.time()*1000)}"
        surface_data = info_res.to_dict()
        surface_data["market_quotes"] = market_strip

        surface = SurfaceModel(
            surface_id=surf_id,
            surface_type=SurfaceType.UNIFIED,
            title=f"Intelligence: {info_res.topic}",
            data=surface_data,
        )
        await send_ws({
            "type": "surface_event",
            "action": "OPEN",
            "surface": surface.to_dict(),
        })

        audio, tts_info = await synthesize_speech_resilient(info_res.summary)
        conversations[session_id].append({"role": "assistant", "content": info_res.summary})
        await send_ws({
            "type": "response",
            "text": info_res.summary,
            "spoken_text": info_res.summary,
            "audio": base64.b64encode(audio).decode("utf-8") if audio else "",
            "tts_status": "ok",
            "surface_id": surf_id,
            "played_on_host": True,
            "host_audio_played": True,
        })
        print(f"  [spidy:news] Completed news delivery for \"{user_text}\" ({len(info_res.stories)} stories, category={category})", flush=True)
        if turn_rec is not None:
            turn_rec.fast_path_used = True
            turn_rec.provider = f"LiveNews:{info_res.provider_used}"
            turn_rec.llm_ttft_ms = 0.0
            turn_rec.llm_total_ms = 0.0
            turn_rec.tts_provider = tts_info.get("provider", "none")
            turn_rec.tts_total_ms = float(tts_info.get("synthesis_ms") or tts_info.get("latency_ms") or 0.0)
            turn_rec.total_playback_ms = float(tts_info.get("playback_ms") or 0.0)
            latency_tracker.finish_turn(turn_rec)
        return

    # 2.8 Explicit Camera Commands & Perception (Privacy Guard: Camera OFF by default)
    if decision.route_type == RouteType.CAMERA_PERCEPTION and decision.intent == "start_camera":
        from camera_vision_service import get_camera_service
        cam_svc = get_camera_service()
        ok = cam_svc.start_session(reason="explicit_user_request", explicit=True, duration_seconds=30.0)
        if ok:
            # Check if user is immediately visible
            status = cam_svc.get_capability_status()
            if status.get("user_present"):
                spoken_ans = "I've turned on the camera and I can see you right in front of me."
            else:
                spoken_ans = "I've turned on the camera for thirty seconds and I am looking for you."
            comp_state = "HAPPY"
        else:
            spoken_ans = "I tried to turn on the camera, but could not access the video device."
            comp_state = "IDLE"

        await send_ws({
            "type": "agent_state",
            "state": comp_state,
            "message": "Camera Active" if ok else "Camera Error",
        })
        audio, tts_info = await synthesize_speech_resilient(spoken_ans)
        conversations[session_id].append({"role": "assistant", "content": spoken_ans})
        await send_ws({
            "type": "response",
            "text": spoken_ans,
            "spoken_text": spoken_ans,
            "audio": base64.b64encode(audio).decode("utf-8") if audio else "",
            "tts_status": "ok",
            "played_on_host": True,
            "host_audio_played": True,
        })
        return

    if decision.route_type == RouteType.CAMERA_PERCEPTION and decision.intent == "stop_camera":
        from camera_vision_service import get_camera_service
        cam_svc = get_camera_service()
        cam_svc.stop_session(reason="explicit_user_request")
        spoken_ans = "I've turned off the camera and the camera hardware is completely released."
        await send_ws({
            "type": "agent_state",
            "state": "IDLE",
            "message": "Camera Released",
        })
        audio, tts_info = await synthesize_speech_resilient(spoken_ans)
        conversations[session_id].append({"role": "assistant", "content": spoken_ans})
        await send_ws({
            "type": "response",
            "text": spoken_ans,
            "spoken_text": spoken_ans,
            "audio": base64.b64encode(audio).decode("utf-8") if audio else "",
            "tts_status": "ok",
            "played_on_host": True,
            "host_audio_played": True,
        })
        return

    if decision.route_type == RouteType.CAMERA_PERCEPTION and decision.intent == "analyze_camera":
        from camera_vision_service import get_camera_service
        cam_svc = get_camera_service()
        res = cam_svc.analyze_single_shot(explicit=True)
        if res.get("success"):
            if res.get("user_present"):
                spoken_ans = "I analyzed a camera frame: you are visible right in front of the lens. The camera has been released."
            else:
                spoken_ans = "I captured a camera frame: no user was detected in view. The camera has been released."
        else:
            spoken_ans = "I couldn't analyze the camera view because the camera is unavailable."
        await send_ws({
            "type": "agent_state",
            "state": "IDLE",
            "message": "Camera Inspection Complete",
        })
        audio, tts_info = await synthesize_speech_resilient(spoken_ans)
        conversations[session_id].append({"role": "assistant", "content": spoken_ans})
        await send_ws({
            "type": "response",
            "text": spoken_ans,
            "spoken_text": spoken_ans,
            "audio": base64.b64encode(audio).decode("utf-8") if audio else "",
            "tts_status": "ok",
            "played_on_host": True,
            "host_audio_played": True,
        })
        return

    if decision.route_type == RouteType.CAMERA_PERCEPTION and decision.intent == "query_camera":
        spoken_ans, comp_state, cam_details = get_camera_response_text(user_text)
        await send_ws({
            "type": "agent_state",
            "state": comp_state,
            "message": "Camera Vision Active" if cam_details.get("user_present") else "Checking Camera",
            "detail": json.dumps(cam_details),
        })
        audio, tts_info = await synthesize_speech_resilient(spoken_ans)
        conversations[session_id].append({"role": "assistant", "content": spoken_ans})
        await send_ws({
            "type": "response",
            "text": spoken_ans,
            "spoken_text": spoken_ans,
            "audio": base64.b64encode(audio).decode("utf-8") if audio else "",
            "tts_status": "ok",
            "played_on_host": True,
            "host_audio_played": True,
        })
        return

    # 3. Screen Reading / Computer Vision Surface (Human-Like Summarization)
    if decision.route_type == RouteType.SCREEN_VISION:
        await send_ws({
            "type": "agent_state",
            "state": "OBSERVING",
            "message": "Analyzing visual screen display...",
            "detail": user_text,
        })
        vision_res = await screen_vision_service.analyze_screen_human_async(user_text, llm_provider=provider)

        surf_id = f"surf_vision_{int(time.time()*1000)}"
        surface = SurfaceModel(
            surface_id=surf_id,
            surface_type=SurfaceType.SCREEN_VISION,
            title=f"Screen Vision: {vision_res.application}",
            data=vision_res.to_dict(),
        )
        await send_ws({
            "type": "surface_event",
            "action": "OPEN",
            "surface": surface.to_dict(),
        })

        audio, tts_info = await synthesize_speech_resilient(vision_res.summary)
        conversations[session_id].append({"role": "assistant", "content": vision_res.summary})
        await send_ws({
            "type": "response",
            "text": vision_res.summary,
            "spoken_text": vision_res.summary,
            "audio": base64.b64encode(audio).decode("utf-8") if audio else "",
            "tts_status": "ok",
            "surface_id": surf_id,
            "played_on_host": True,
            "host_audio_played": True,
        })
        return

    # 4. System Telemetry Surface
    if decision.route_type == RouteType.SYSTEM_TELEMETRY:
        snap = system_telemetry_service.get_snapshot()
        spoken_summary = system_telemetry_service.get_spoken_summary(lower_q)

        surf_id = f"surf_sys_{int(time.time()*1000)}"
        surface = SurfaceModel(
            surface_id=surf_id,
            surface_type=SurfaceType.SYSTEM,
            title="System Telemetry",
            data=snap.to_dict(),
        )
        await send_ws({
            "type": "surface_event",
            "action": "OPEN",
            "surface": surface.to_dict(),
        })

        audio, tts_info = await synthesize_speech_resilient(spoken_summary)
        conversations[session_id].append({"role": "assistant", "content": spoken_summary})
        await send_ws({
            "type": "response",
            "text": spoken_summary,
            "spoken_text": spoken_summary,
            "audio": base64.b64encode(audio).decode("utf-8") if audio else "",
            "tts_status": "ok",
            "surface_id": surf_id,
            "played_on_host": True,
            "host_audio_played": True,
        })
        return

    # 4b. Daily Executive Briefing & Personal Agenda Surface (Milestone 1)
    if decision.route_type == RouteType.BRIEFING:
        from daily_briefing_engine import daily_briefing_engine
        from conversation_manager import conversation_manager

        briefing_payload = await daily_briefing_engine.generate_briefing(session_id=session_id)
        spoken_summary = briefing_payload.spoken_text

        # Update conversation_manager with briefing items for conversational grounding
        briefing_items_dict = [it.to_dict() for it in briefing_payload.items]
        conversation_manager.set_briefing_items(session_id, briefing_items_dict)

        surf_id = f"surf_briefing_{int(time.time()*1000)}"
        surface = SurfaceModel(
            surface_id=surf_id,
            surface_type=SurfaceType.BRIEFING,
            title="Daily Executive Briefing",
            data=briefing_payload.display_data,
        )
        await send_ws({
            "type": "surface_event",
            "action": "OPEN",
            "surface": surface.to_dict(),
        })

        audio, tts_info = await synthesize_speech_resilient(spoken_summary)
        conversations[session_id].append({"role": "assistant", "content": spoken_summary})
        await send_ws({
            "type": "response",
            "text": spoken_summary,
            "spoken_text": spoken_summary,
            "audio": base64.b64encode(audio).decode("utf-8") if audio else "",
            "tts_status": "ok",
            "surface_id": surf_id,
            "played_on_host": True,
            "host_audio_played": True,
        })
        return

    # Check if any provider in the chain is configured
    if not provider.is_configured():
        notice = "SPIDY is online, but no LLM provider in the fallback chain is configured."
        audio, tts_info = await synthesize_speech_detailed(notice)
        await send_ws({
            "type": "response",
            "text": notice,
            "audio": base64.b64encode(audio).decode("utf-8") if audio else "",
            "tts_status": tts_info["status"],
            "tts_error": tts_info.get("error_message"),
            "tts_error_code": tts_info.get("status_code"),
            "tts_voice_id": tts_info.get("voice_id"),
            "provider": "None",
            "played_on_host": True,
            "host_audio_played": True,
        })
        return

    # Delegate autonomous observe -> act -> observe -> decide loop to agent_controller
    agent_res = await agent_controller.run_autonomous_loop(
        session_id=session_id,
        user_request=user_text,
        context=ctx,
        system_prompt=get_system_prompt(ctx, user_query=user_text, session_id=session_id),
        tools_schema=SPIDY_TOOLS,
        ws=ws,
        execute_tool_fn=execute_tool,
        synthesize_speech_fn=synthesize_speech_resilient,
        conversation_history=history[:-1],  # prior turns
    )

    final_visual_text = agent_res.get("text", "")
    final_spoken_text = agent_res.get("spoken_text", final_visual_text)
    audio = agent_res.get("audio", b"")
    tts_info = agent_res.get("tts_info", {})
    has_audio = agent_res.get("has_audio", False)
    last_executed_tool = agent_res.get("action_executed")
    last_tool_success = agent_res.get("action_success", False)
    actual_provider = agent_res.get("provider", "Unknown")

    # Update living memory context and bounded conversation manager
    memory_manager.update_working_context("last_query", user_text)
    if final_visual_text:
        memory_manager.update_working_context("last_response", final_visual_text[:120])
    conversation_manager.add_turn(session_id, role="assistant", content=final_visual_text, tool_executed=last_executed_tool, tool_success=last_tool_success)
    if last_executed_tool:
        conversation_manager.update_desktop_state(session_id, tool_name=last_executed_tool)

    conversations[session_id].append({"role": "assistant", "content": final_visual_text})

    # Determine appropriate emotional reaction for this turn
    resolved_emotion = agent_res.get("emotion")
    if not resolved_emotion:
        if last_executed_tool:
            resolved_emotion = "HAPPY" if last_tool_success else "APOLOGETIC"
        elif any(w in final_spoken_text.lower() for w in ("sorry", "apologize", "could not", "failed", "error", "unable", "issue")):
            resolved_emotion = "APOLOGETIC"
        elif any(w in final_spoken_text.lower() for w in ("great", "done", "success", "sure", "happy to", "glad", "here you go")):
            resolved_emotion = "HAPPY"
        elif "?" in final_visual_text:
            resolved_emotion = "CURIOUS"
        else:
            resolved_emotion = "SATISFIED"

    await send_ws({
        "type": "emotion",
        "emotion": resolved_emotion,
        "intensity": 1.0,
    })

    await send_ws({
        "type": "agent_state",
        "state": "LISTENING",
        "message": "SPIDY is listening...",
        "detail": "Ready for voice command",
        "emotion": resolved_emotion,
    })
    await send_ws({"type": "status_change", "state": "listening", "message": "SPIDY is listening..."})

    await send_ws({
        "type": "response",
        "text": final_visual_text,
        "spoken_text": final_spoken_text,
        "audio": base64.b64encode(audio).decode("utf-8") if has_audio else "",
        "tts_status": tts_info.get("status", "ok"),
        "tts_error": tts_info.get("error_message"),
        "tts_error_code": tts_info.get("status_code"),
        "tts_voice_id": tts_info.get("voice_id", ELEVENLABS_VOICE_ID),
        "tts_model": tts_info.get("model_id"),
        "tts_latency_ms": tts_info.get("latency_ms"),
        "tts_state": tts_info.get("tts_state", "none"),
        "tts_provider": tts_info.get("provider", "none"),
        "fallback_used": tts_info.get("fallback_used", False),
        "action_executed": last_executed_tool,
        "action_success": last_tool_success,
        "action_count": agent_res.get("action_count", 0),
        "provider": actual_provider,
        "emotion": resolved_emotion,
        "played_on_host": True,
        "host_audio_played": True,
    })

    turn_rec.fast_path_used = (actual_provider == "DeterministicFastPath")
    turn_rec.provider = actual_provider
    turn_rec.action_executed = last_executed_tool
    turn_rec.llm_ttft_ms = float(agent_res.get("llm_ttft_ms") or 0.0)
    turn_rec.llm_total_ms = float(agent_res.get("llm_total_ms") or 0.0)
    turn_rec.tts_provider = tts_info.get("provider", "none")
    turn_rec.tts_total_ms = float(tts_info.get("synthesis_ms") or tts_info.get("latency_ms") or 0.0)
    turn_rec.total_playback_ms = float(tts_info.get("playback_ms") or 0.0)
    latency_tracker.finish_turn(turn_rec)


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    # Origin validation for local desktop companion and localhost web client
    origin = ws.headers.get("origin", "")
    if origin:
        try:
            parsed_origin = urlparse(origin)
            host = (parsed_origin.hostname or "").lower()
            if host not in ("localhost", "127.0.0.1", "0.0.0.0") and not host.endswith(".local"):
                await ws.close(code=1008)  # Policy violation / Forbidden origin
                return
        except Exception:
            await ws.close(code=1008)
            return

    await ws.accept()
    session_id = str(id(ws))
    active_websockets[session_id] = ws
    print(f"[spidy] Client connected (session {session_id})", flush=True)

    # Protect concurrent sends on this WebSocket connection
    ws_lock = asyncio.Lock()
    orig_send_json = ws.send_json
    orig_send_bytes = ws.send_bytes

    async def safe_send_json(data, *args, **kwargs):
        async with ws_lock:
            try:
                return await orig_send_json(data, *args, **kwargs)
            except Exception:
                pass

    async def safe_send_bytes(data, *args, **kwargs):
        async with ws_lock:
            try:
                return await orig_send_bytes(data, *args, **kwargs)
            except Exception:
                pass

    ws.send_json = safe_send_json
    ws.send_bytes = safe_send_bytes

    from runtime_identity import SPIDY_VERSION, BUILD_ID, START_TIME, get_runtime_diagnostics
    await ws.send_json({
        "type": "runtime_identity",
        "version": SPIDY_VERSION,
        "build_id": BUILD_ID,
        "process_id": os.getpid(),
        "server_process_id": os.getpid(),
        "start_time": START_TIME,
    })
    await ws.send_json({"type": "status_change", "state": "connected", "message": "Connected to SPIDY Voice"})
    await ws.send_json({
        "type": "agent_state",
        "state": "IDLE",
        "message": "SPIDY Voice online",
        "detail": "Ready for voice and computer commands",
    })

    active_task: Optional[asyncio.Task] = None

    async def _run_process_message(sid: str, utext: str, sock: WebSocket):
        try:
            await process_message(sid, utext, sock)
        except asyncio.CancelledError:
            pass
        except Exception as e:
            print(f"  [spidy:error] Message processing error: {e}", flush=True)
            try:
                await sock.send_json({
                    "type": "response",
                    "text": f"An error occurred while processing: {e}",
                })
                await sock.send_json({
                    "type": "agent_state",
                    "state": "ERROR",
                    "message": "Error encountered",
                    "detail": str(e),
                })
            except Exception:
                pass

    try:
        while True:
            data = await ws.receive_json()
            msg_type = data.get("type", "")

            # Companion handshake / client announcement
            if msg_type == "client_hello":
                if data.get("client") == "desktop_companion":
                    companion_sessions.add(session_id)
                    print(f"[spidy] Session {session_id} registered as Desktop Companion.", flush=True)

                    # Initialize & start microphone strictly when companion connects
                    if not audio_capture_manager.is_listening():
                        print("  [spidy:audio] Companion connected; starting microphone capture...", flush=True)
                        audio_capture_manager.start_listening(
                            on_speech_detected=_on_speech_detected_callback,
                            on_state_change=_on_audio_state_change_callback,
                        )

                    await ws.send_json({
                        "type": "connection_state",
                        "state": "connected",
                        "client": "desktop_companion",
                        "server_version": "1.0.0",
                        "mic_listening": audio_capture_manager.is_listening(),
                    })
                    from operating_modes import mode_manager
                    cfg = mode_manager.get_config()
                    await ws.send_json({
                        "type": "operating_mode_changed",
                        "mode": cfg.id,
                        "display_name": cfg.display_name,
                    })

                    # Trigger authoritative startup lifecycle coordination
                    await startup_coordinator.on_companion_connected(session_id, ws)
                continue

            # Operating mode synchronization
            elif msg_type == "set_operating_mode":
                target_mode = data.get("mode", "").strip()
                from operating_modes import mode_manager
                if mode_manager.set_mode(target_mode):
                    cfg = mode_manager.get_config()
                    print(f"  [spidy:mode] Operating mode updated to {cfg.id} ({cfg.display_name}) via WebSocket", flush=True)
                    for sid, sock in list(active_websockets.items()):
                        try:
                            await sock.send_json({
                                "type": "operating_mode_changed",
                                "mode": cfg.id,
                                "display_name": cfg.display_name,
                            })
                        except Exception:
                            pass
                continue

            elif msg_type == "get_operating_mode":
                from operating_modes import mode_manager
                cfg = mode_manager.get_config()
                await ws.send_json({
                    "type": "operating_mode_changed",
                    "mode": cfg.id,
                    "display_name": cfg.display_name,
                })
                continue

            elif msg_type == "set_startup_greeting":
                enabled = _parse_bool_flag(data.get("enabled"), default=False)
                startup_coordinator.set_speak_greeting(enabled)
                await ws.send_json({
                    "type": "startup_greeting_setting",
                    "enabled": startup_coordinator.speak_greeting,
                })
                continue

            # Live camera state sync from desktop companion
            elif msg_type == "camera_state":
                latest_companion_camera_state[session_id] = data
                continue

            # Permission decision response from companion
            elif msg_type == "permission_response":
                req_id = data.get("id")
                decision = data.get("decision", "DENY")
                if req_id and req_id in pending_permissions:
                    fut = pending_permissions[req_id]
                    if not fut.done():
                        fut.set_result(decision)
                        print(f"  [spidy:permission] Request {req_id} decision received: {decision}", flush=True)
                continue

            # Ping heartbeat
            elif msg_type == "ping":
                await ws.send_json({"type": "pong", "timestamp": time.time()})
                continue

            # Audio hardware diagnostics request
            elif msg_type in ("audio_diagnostics", "diagnose_audio"):
                diag_info = audio_capture.diagnose_audio_system()
                await ws.send_json({
                    "type": "audio_diagnostics",
                    "diagnostics": diag_info,
                })
                continue

            # Audio hardware reinitialization request
            elif msg_type in ("audio_reinitialize", "reinitialize_audio"):
                reinit_res = audio_capture_manager.reinitialize()
                await ws.send_json({
                    "type": "audio_reinitialized",
                    "result": reinit_res,
                })
                continue

            # Companion ready for greeting announcement
            elif msg_type in ("companion_ready_for_greeting", "companion_ready"):
                startup_coordinator.notify_companion_ready(session_id)
                continue

            # Spoken greeting / playback request from desktop companion
            elif msg_type in ("speak_greeting", "play_speech"):
                speech_text = (data.get("text") or "").strip()
                now_g = time.time()
                global _last_greeting_speech_time
                if speech_text:
                    if msg_type == "speak_greeting" and not startup_coordinator.speak_greeting:
                        print(f"  [spidy:tts:request] Ignored companion greeting request under silent startup policy: \"{speech_text[:30]}\"", flush=True)
                    elif msg_type == "speak_greeting" and startup_coordinator.is_session_greeted():
                        print(f"  [spidy:tts:request] Ignored duplicate greeting request; session greeting already delivered: \"{speech_text[:30]}\"", flush=True)
                    elif msg_type == "speak_greeting" and (now_g - _last_greeting_speech_time < 15.0):
                        print(f"  [spidy:tts:request] Ignored rapid greeting request: \"{speech_text[:30]}\"", flush=True)
                    else:
                        _last_greeting_speech_time = now_g
                        print(f"  [spidy:tts:request] Playing companion requested speech with suppression: \"{speech_text[:50]}\"", flush=True)
                        audio_capture_manager.set_speech_suppression(True)
                        audio_capture_manager.flush_buffers()
                        task = asyncio.create_task(synthesize_speech_resilient(speech_text))
                        def _on_speech_done(t: asyncio.Task):
                            if not t.cancelled():
                                err = t.exception()
                                if err:
                                    print(f"  [spidy:tts:request] Speech synthesis error caught: {err}", flush=True)
                        task.add_done_callback(_on_speech_done)
                continue

            # Targeted cancellation of a specific task_id from the Live Task Dashboard
            elif msg_type == "cancel_task":
                req_task_id = str(data.get("task_id") or "").strip()
                cancelled_target = False
                if req_task_id:
                    try:
                        from task_orchestrator import task_orchestrator
                        cancelled_target = await task_orchestrator.cancel_task(req_task_id, "Cancelled from dashboard")
                    except Exception:
                        cancelled_target = False
                if not req_task_id:
                    cancelled_target = agent_controller.cancel_task(session_id)
                    if active_task and not active_task.done():
                        active_task.cancel()
                print(f"  [spidy:controller] cancel_task request (task_id={req_task_id or 'session'}, cancelled={cancelled_target})", flush=True)
                await ws.send_json({
                    "type": "task_progress",
                    "task_id": req_task_id or session_id,
                    "task_status": "CANCELLED" if cancelled_target else "UNKNOWN",
                    "progress": 0.0,
                    "verified": False,
                    "completed_steps": 0,
                    "total_steps": 0,
                    "steps": [],
                })
                await ws.send_json({
                    "type": "agent_state",
                    "state": "CANCELLED" if cancelled_target else "IDLE",
                    "message": f"Task {req_task_id} cancelled" if (cancelled_target and req_task_id) else "Task cancel processed",
                })
                continue

            # Stop / Cancel autonomous task
            elif msg_type in ("cancel", "stop") or data.get("text", "").strip().lower() in ("stop", "cancel", "terminate") or bool(re.search(r"^(?:cancel|stop|abort|halt|kill)\s+(?:the\s+)?(?:current\s+|currently\s+running\s+)?(?:operation|task|action|job|process|work|execution)(?:\s+(?:that\s+is\s+)?(?:currently\s+)?running)?$", data.get("text", "").strip().lower())):
                was_cancelled = agent_controller.cancel_task(session_id)
                print(f"  [spidy:controller] Session {session_id} task cancelled (active={was_cancelled})", flush=True)
                if active_task and not active_task.done():
                    active_task.cancel()
                await ws.send_json({
                    "type": "agent_state",
                    "state": "IDLE",
                    "message": "Task Cancelled",
                    "detail": "Interrupted by user request",
                })
                await ws.send_json({
                    "type": "status_change",
                    "state": "connected",
                    "message": "Task was cancelled.",
                })
                continue

            # Regular message (support both {"text": "..."} and {"type": "user_input", "text": "..."})
            user_text = data.get("text", "").strip()
            if not user_text:
                continue

            print(f"  You: {user_text}", flush=True)
            # Run concurrently so websocket loop can receive permission responses, cancel, ping, etc.
            active_task = asyncio.create_task(_run_process_message(session_id, user_text, ws))

    except WebSocketDisconnect as ws_disc:
        disc_code = getattr(ws_disc, "code", None)
        disc_reason = getattr(ws_disc, "reason", None)
        code_str = f" (code={disc_code}, reason='{disc_reason}')" if disc_code else ""
        active_websockets.pop(session_id, None)
        companion_sessions.discard(session_id)
        conversations.pop(session_id, None)
        startup_coordinator.on_companion_disconnected(session_id)
        if active_task and not active_task.done():
            active_task.cancel()
        for pid, fut in list(pending_permissions.items()):
            if not fut.done():
                fut.cancel()
        print(f"[spidy] Client disconnected (session {session_id}){code_str}", flush=True)

        # Clean lifecycle teardown: if no desktop companion remains connected, stop microphone immediately
        # and purge any queued or pending tasks so reconnecting sessions start with a clean slate
        if not companion_sessions:
            try:
                from task_manager import voice_task_queue
                voice_task_queue.clear()
            except Exception:
                pass
            global _deferred_voice_task
            _deferred_voice_task = None

            if audio_capture_manager.is_listening():
                print("  [spidy:audio] All companion sessions disconnected. Halting microphone capture...", flush=True)
                audio_capture_manager.stop_listening()


app.mount("/static", StaticFiles(directory=os.path.join(os.path.dirname(__file__), "frontend")), name="static")


@app.get("/favicon.ico", include_in_schema=False)
async def favicon():
    return Response(status_code=204)


@app.get("/health")
async def health_check():
    diag = audio_capture_manager.get_diagnostics()
    cc_health: Dict[str, Any] = {"state": "offline", "ready": False, "user_message": "Computer control is offline."}
    try:
        from computer_use.freefall_worker import get_computer_control_worker
        cc_health = get_computer_control_worker().health()
    except Exception:
        pass
    return {
        "status": "ok",
        "app": "spidy_voice",
        "pid": os.getpid(),
        "audio_status": diag.get("status"),
        "companion_sessions": len(companion_sessions),
        "computer_control": cc_health,
    }


@app.post("/shutdown")
async def shutdown(request: Request):
    """Graceful shutdown endpoint for SPIDY backend.

    Can only be invoked from the local machine (127.0.0.1 / localhost).
    Stops audio capture cleanly and schedules server process termination.
    """
    client_host = request.client.host if request.client else ""
    if client_host not in ("127.0.0.1", "localhost", "::1", "testclient"):
        return JSONResponse(status_code=403, content={"error": "Shutdown permitted only from local machine."})

    print("[spidy:server] Graceful shutdown requested via /shutdown endpoint.", flush=True)
    try:
        audio_capture_manager.stop_listening()
    except Exception as e:
        print(f"[spidy:server] Error stopping audio on shutdown: {e}", flush=True)
    try:
        from task_orchestrator import task_orchestrator
        for t in list(task_orchestrator._tasks.values()):
            if not t.status.is_terminal():
                await task_orchestrator.cancel_task(t.task_id, "Server shutdown")
    except Exception:
        pass
    try:
        from computer_use.freefall_worker import get_computer_control_worker
        await get_computer_control_worker().stop()
    except Exception:
        pass

    is_test = bool(os.environ.get("PYTEST_CURRENT_TEST") or "pytest" in sys.modules or os.environ.get("SPIDY_TEST_MODE"))
    if not is_test:
        def _do_exit():
            time.sleep(0.3)
            print("[spidy:server] Terminating server process cleanly.", flush=True)
            os._exit(0)

        threading.Thread(target=_do_exit, daemon=True, name="SpidyShutdownThread").start()
    return {"status": "shutting_down"}


@app.post("/api/audio/stop")
async def stop_audio_capture():
    """Explicitly halt microphone capture stream."""
    audio_capture_manager.stop_listening()
    return {"status": "stopped", "audio_status": audio_capture_manager.get_diagnostics().get("status")}


@app.post("/api/audio/start")
async def start_audio_capture():
    """Explicitly resume microphone capture stream."""
    audio_capture_manager.start_listening(
        on_speech_detected=_on_speech_detected_callback,
        on_state_change=_on_audio_state_change_callback,
    )
    return {"status": "started", "audio_status": audio_capture_manager.get_diagnostics().get("status")}


@app.get("/")
async def serve_index():
    return FileResponse(os.path.join(os.path.dirname(__file__), "frontend", "index.html"))


@app.get("/api/diagnostics/version")
@app.get("/api/diagnostics")
async def get_version_diagnostics():
    from runtime_identity import get_runtime_diagnostics
    return get_runtime_diagnostics()


@app.get("/api/audio/diagnostics")
async def get_audio_diagnostics():
    return audio_capture.diagnose_audio_system()


@app.get("/api/audio/status")
async def get_audio_status():
    return audio_capture_manager.get_diagnostics()


@app.post("/api/audio/reinitialize")
@app.get("/api/audio/reinitialize")
async def reinitialize_audio(request: Request):
    client_ip = request.client.host if request.client else "127.0.0.1"
    allowed, retry_after = await rate_limiter.is_allowed(f"{client_ip}:audio_reinit", max_requests=5, window_sec=60.0)
    if not allowed:
        return JSONResponse(
            status_code=429,
            content={"error": "Too Many Requests", "detail": "Rate limit exceeded for audio reinitialization. Try again later."},
            headers={"Retry-After": str(retry_after)},
        )
    res = audio_capture_manager.reinitialize()
    return res


@app.get("/api/news")
async def get_live_news_api(
    request: Request,
    category: str = Query(default="top"),
    limit: int = Query(default=10, ge=1, le=25),
):
    """Retrieve verified live news headlines from Google News RSS and BBC News RSS."""
    client_ip = request.client.host if request.client else "127.0.0.1"
    allowed, retry_after = await rate_limiter.is_allowed(f"{client_ip}:news", max_requests=60, window_sec=60.0)
    if not allowed:
        return JSONResponse(
            status_code=429,
            content={"error": "Too Many Requests", "detail": "Rate limit exceeded for news API. Try again in a moment."},
            headers={"Retry-After": str(retry_after)},
        )

    valid_categories = {"top", "world", "technology", "tech", "india", "nation", "business", "economy"}
    clean_cat = category.strip().lower()
    if clean_cat not in valid_categories:
        clean_cat = "top"

    from live_information_manager import live_information_manager
    res = await live_information_manager.fetch_news(category=clean_cat, max_items=limit)

    story_dicts = [s.to_dict() for s in res.stories]
    return {
        "status": "ok" if (res.is_live or res.stories) else "degraded",
        "category": clean_cat,
        "topic": res.topic,
        "freshness": res.freshness.value,
        "is_live": res.is_live,
        "is_stale": res.is_stale,
        "provider": res.provider_used,
        "retrieved_at": res.retrieved_at,
        "count": len(res.stories),
        "summary": res.summary,
        "stories": story_dicts,
        "articles": story_dicts,
        "items": story_dicts,
        "error": res.error_message,
    }


@app.get("/api/memory")
async def get_persistent_memories(q: str = Query(default=""), category: Optional[str] = Query(default=None)):
    """Retrieve actual persistent memories from MemoryManager (never fabricates runtime context)."""
    if q.strip():
        items = memory_manager.persistent.recall(q.strip(), category=category, max_results=25)
    else:
        items = memory_manager.persistent.list_all(category=category)
    return {"status": "ok", "count": len(items), "items": items}


@app.put("/api/memory/{key}")
async def update_persistent_memory(key: str, payload: Dict[str, Any]):
    """Edit or update a persistent memory key directly in durable storage."""
    new_val = payload.get("value")
    if new_val is None or not str(new_val).strip():
        return {"status": "error", "error": "Value cannot be empty."}
    category = payload.get("category") or "user_facts"
    ok = memory_manager.persistent.remember(key=key, value=str(new_val).strip(), category=str(category))
    return {"status": "ok" if ok else "error", "key": key, "value": str(new_val).strip()}


@app.delete("/api/memory/{key}")
async def delete_persistent_memory(key: str):
    """Forget a specific persistent memory key."""
    removed = memory_manager.persistent.forget(key)
    return {"status": "ok" if removed else "not_found", "removed": bool(removed), "key": key}


@app.get("/api/memory/events")
async def get_memory_events(
    q: str = Query(default=""),
    kind: Optional[str] = Query(default=None),
    date: Optional[str] = Query(default=None),
    include_superseded: bool = Query(default=False),
):
    """List persisted episodic memory events (facts, discussions, decisions, unfinished tasks)."""
    items = memory_manager.persistent.state_store.list_memory_events(
        query=q,
        kind=kind,
        day_date=date,
        include_superseded=include_superseded,
        include_private=True,
        limit=50,
    )
    return {"status": "ok", "count": len(items), "items": items}


@app.post("/api/memory/events")
async def create_memory_event(payload: Dict[str, Any]):
    """Record or supersede an episodic memory event."""
    content = str(payload.get("content") or "").strip()
    if not content:
        return {"status": "error", "error": "Content cannot be empty."}
    eid = memory_manager.record_episode(
        kind=str(payload.get("kind") or "fact"),
        key=str(payload.get("key") or ""),
        content=content,
        event_date=payload.get("event_date"),
        sensitivity=payload.get("sensitivity"),
        supersedes_key=payload.get("supersedes_key"),
    )
    return {"status": "ok", "id": eid}


@app.put("/api/memory/events/{event_id}")
async def update_memory_event_api(event_id: int, payload: Dict[str, Any]):
    """Edit an existing episodic memory event."""
    ok = memory_manager.persistent.state_store.update_memory_event(
        event_id=event_id,
        content=payload.get("content"),
        kind=payload.get("kind"),
        key=payload.get("key"),
        status=payload.get("status"),
        sensitivity=payload.get("sensitivity"),
    )
    return {"status": "ok" if ok else "not_found", "updated": bool(ok), "id": event_id}


@app.delete("/api/memory/events/{event_id}")
async def delete_memory_event_api(event_id: int):
    """Delete a specific episodic memory event."""
    ok = memory_manager.persistent.state_store.delete_memory_event(event_id)
    return {"status": "ok" if ok else "not_found", "removed": bool(ok), "id": event_id}


@app.get("/api/memory/summaries")
async def get_daily_summaries(refresh_date: Optional[str] = Query(default=None)):
    """Return real daily summaries derived from stored conversation and task history."""
    if refresh_date:
        memory_manager.generate_daily_summary(day_date=refresh_date)
    items = memory_manager.list_daily_summaries(limit=14)
    return {"status": "ok", "count": len(items), "items": items}


@app.post("/api/memory/clear")
async def clear_persistent_memories():
    """Clear all persistent memories on explicit user request."""
    memory_manager.persistent.clear()
    return {"status": "ok", "cleared": True}


# ------------------------------------------------------------------
# Stage 6C: Google Multi-Account Hub REST Endpoints
# ------------------------------------------------------------------


@app.get("/api/google/status")
async def get_google_hub_status():
    """Return Google OAuth client config status, connected accounts (metadata only), bindings, and service catalog."""
    from google_hub import get_google_hub
    return {"status": "ok", **get_google_hub().get_status()}


@app.get("/api/google/accounts")
async def list_google_accounts_api():
    from google_hub import get_google_hub
    hub = get_google_hub()
    return {
        "status": "ok",
        "accounts": [a.to_public_dict() for a in hub.list_accounts()],
        "bindings": {b.service_id: b.account_id for b in hub.list_service_bindings()},
    }


@app.post("/api/google/accounts/connect")
async def connect_google_account_api(payload: Dict[str, Any]):
    """Start official Google OAuth 2.0 desktop loopback PKCE flow in the system browser."""
    from google_hub import OAuthError, get_google_hub
    label = str((payload or {}).get("label") or "").strip()
    services = (payload or {}).get("services") or ["calendar", "gmail"]
    set_default = (payload or {}).get("set_default")
    login_hint = (payload or {}).get("login_hint")
    try:
        acct = await get_google_hub().connect_account_interactive(
            label=label,
            services=services,
            set_default=set_default,
            login_hint=login_hint,
        )
        return {"status": "ok", "account": acct.to_public_dict()}
    except OAuthError as exc:
        return JSONResponse(status_code=400, content={"status": "error", "error": str(exc)})


@app.post("/api/google/accounts/{account_id}/default")
async def set_default_google_account_api(account_id: str):
    from google_hub import get_google_hub
    ok = get_google_hub().set_default_account(account_id)
    return {"status": "ok" if ok else "not_found", "default_account_id": account_id if ok else None}


@app.put("/api/google/accounts/{account_id}/label")
async def update_google_account_label_api(account_id: str, payload: Dict[str, Any]):
    from google_hub import get_google_hub
    label = str((payload or {}).get("label") or "").strip()
    ok = get_google_hub().update_account_label(account_id, label)
    return {"status": "ok" if ok else "not_found", "account_id": account_id, "label": label.lower()}


@app.delete("/api/google/accounts/{account_id}")
async def disconnect_google_account_api(account_id: str, revoke: bool = Query(default=True)):
    from google_hub import get_google_hub
    res = await get_google_hub().disconnect_account(account_id, revoke=revoke)
    return {"status": "ok" if res.get("removed") else "not_found", **res}


@app.put("/api/google/bindings")
async def set_google_service_binding_api(payload: Dict[str, Any]):
    from google_hub import get_google_hub
    service_id = str((payload or {}).get("service_id") or "").strip().lower()
    account_id = str((payload or {}).get("account_id") or "").strip()
    if not service_id or not account_id:
        return JSONResponse(status_code=400, content={"status": "error", "error": "service_id and account_id required"})
    try:
        ok = get_google_hub().bind_service(service_id, account_id)
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"status": "error", "error": str(exc)})
    return {"status": "ok" if ok else "not_found", "service_id": service_id, "account_id": account_id}


@app.get("/api/google/calendar/upcoming")
async def get_google_calendar_upcoming_api(
    account: Optional[str] = Query(default=None),
    days: int = Query(default=7),
    max_results: int = Query(default=10),
):
    from google_hub import GoogleCalendarService, get_google_hub
    svc = GoogleCalendarService(get_google_hub())
    return await svc.list_upcoming_events(account_hint=account, days=days, max_results=max_results)


@app.get("/api/google/gmail/search")
async def search_google_gmail_api(
    query: str = Query(default=""),
    account: Optional[str] = Query(default=None),
    max_results: int = Query(default=10),
):
    from google_hub import GmailService, get_google_hub
    svc = GmailService(get_google_hub())
    return await svc.search_messages(query=query, account_hint=account, max_results=max_results)


@app.get("/api/capabilities")
async def get_capabilities_status():
    """Return real backend availability of desktop, browser, vision, and file/terminal capabilities."""
    cc_status = {"available": False, "state": "unavailable"}
    try:
        from computer_use.freefall_worker import get_computer_control_worker
        worker = get_computer_control_worker()
        if worker and hasattr(worker, "get_health_snapshot"):
            snap = worker.get_health_snapshot()
            cc_status = {
                "available": bool(snap.get("ready") or snap.get("connected")),
                "state": snap.get("state", "ready" if snap.get("connected") else "standby"),
            }
    except Exception:
        pass

    tools_count = len(getattr(tool_registry, "_tools", {})) if "tool_registry" in globals() else 0
    return {
        "status": "ok",
        "capabilities": [
            {"id": "browser", "name": "Browser Control", "detail": "Playwright web navigation & DOM actions", "available": True},
            {"id": "uia", "name": "Windows UI Automation", "detail": "Native window & control inspection", "available": True, "worker_state": cc_status["state"]},
            {"id": "screen", "name": "Screen Understanding", "detail": "On-demand desktop capture & OCR", "available": True},
            {"id": "files_terminal", "name": "Files & Terminal", "detail": f"{tools_count} registered backend tools", "available": tools_count > 0},
        ],
    }


@app.get("/api/settings/safe")
async def get_safe_settings():
    """Return non-secret configuration and runtime status (never exposes API keys or tokens)."""
    from operating_modes import mode_manager
    mode_cfg = mode_manager.get_config()
    audio_diag = audio_capture_manager.get_diagnostics()
    mic_info = audio_diag.get("microphone", {}) if isinstance(audio_diag, dict) else {}
    return {
        "status": "ok",
        "operating_mode": mode_cfg.mode.value if hasattr(mode_cfg, "mode") else "normal",
        "tts_enabled": bool(getattr(mode_cfg, "tts_enabled", True)),
        "startup_greeting_enabled": bool(startup_coordinator.speak_greeting),
        "tts_provider": getattr(tts_manager, "preferred_provider", "edge"),
        "llm_provider": getattr(provider, "active_provider_name", lambda: "configured")() if callable(getattr(provider, "active_provider_name", None)) else type(provider).__name__,
        "microphone_status": audio_diag.get("status", "unknown") if isinstance(audio_diag, dict) else "unknown",
        "microphone_name": mic_info.get("name", "Default") if isinstance(mic_info, dict) else "Default",
    }


@app.post("/api/settings/safe")
async def update_safe_settings(payload: Dict[str, Any]):
    """Update safe runtime settings (startup greeting, TTS enabled, operating mode) without touching secrets."""
    from operating_modes import mode_manager
    if "startup_greeting_enabled" in payload:
        startup_coordinator.speak_greeting = bool(payload["startup_greeting_enabled"])
    if "tts_enabled" in payload:
        cfg = mode_manager.get_config()
        cfg.tts_enabled = bool(payload["tts_enabled"])
    if "operating_mode" in payload:
        try:
            mode_manager.set_mode(str(payload["operating_mode"]).strip().lower())
        except Exception:
            pass
    return await get_safe_settings()


@app.get("/api/market/watchlist")
async def get_market_watchlist(force_refresh: bool = Query(default=False)):
    """Return real watchlist quotes from Yahoo Finance Chart API with freshness status."""
    from market_data_service import market_data_service
    quotes = await market_data_service.fetch_quotes(force_refresh=force_refresh)
    items = [q.to_dict() for q in quotes]
    any_live = any(i.get("freshness") == "LIVE" for i in items)
    any_stale = any(i.get("freshness") == "STALE" for i in items)
    overall = "LIVE" if any_live else ("STALE" if any_stale else "UNAVAILABLE")
    return {
        "status": "ok" if any_live else ("degraded" if any_stale else "unavailable"),
        "freshness": overall,
        "watchlist": market_data_service.get_watchlist(),
        "items": items,
    }


@app.post("/api/market/watchlist")
async def add_market_watchlist_symbol(payload: Dict[str, Any]):
    from market_data_service import market_data_service
    sym = str(payload.get("symbol") or "").strip().upper()
    if not sym:
        return JSONResponse(status_code=400, content={"status": "error", "error": "Symbol is required"})
    added = market_data_service.add_to_watchlist(sym)
    return {"status": "ok", "added": added, "symbol": sym, "watchlist": market_data_service.get_watchlist()}


@app.delete("/api/market/watchlist/{symbol}")
async def remove_market_watchlist_symbol(symbol: str):
    from market_data_service import market_data_service
    removed = market_data_service.remove_from_watchlist(symbol)
    return {"status": "ok" if removed else "not_found", "removed": removed, "watchlist": market_data_service.get_watchlist()}


@app.get("/api/market/chart")
async def get_market_chart(
    symbol: str = Query(default="^NSEI"),
    range: str = Query(default="1M"),
    force_refresh: bool = Query(default=False),
):
    """Return real time-series chart points for a symbol and range."""
    from market_data_service import market_data_service
    return await market_data_service.fetch_chart_series(symbol=symbol, range_key=range, force_refresh=force_refresh)


@app.get("/api/overview")
async def get_developer_overview():
    """Return real system health, active tasks, and runtime metrics."""
    import shutil
    cpu_pct = None
    ram_pct = None
    ram_used_gb = None
    ram_total_gb = None
    try:
        import psutil
        cpu_pct = round(psutil.cpu_percent(interval=0.0), 1)
        vm = psutil.virtual_memory()
        ram_pct = round(vm.percent, 1)
        ram_used_gb = round(vm.used / (1024 ** 3), 2)
        ram_total_gb = round(vm.total / (1024 ** 3), 2)
        nio = psutil.net_io_counters()
        net_sent_mb = round(nio.bytes_sent / (1024 ** 2), 1)
        net_recv_mb = round(nio.bytes_recv / (1024 ** 2), 1)
    except Exception:
        net_sent_mb = None
        net_recv_mb = None
        try:
            import ctypes
            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]
            stat = MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                ram_pct = float(stat.dwMemoryLoad)
                ram_total_gb = round(stat.ullTotalPhys / (1024 ** 3), 2)
                ram_used_gb = round((stat.ullTotalPhys - stat.ullAvailPhys) / (1024 ** 3), 2)
        except Exception:
            pass

    gpu_pct = None
    try:
        import subprocess
        nv = await asyncio.to_thread(
            subprocess.run,
            ["nvidia-smi", "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=2,
        )
        if nv.returncode == 0 and nv.stdout.strip():
            gpu_pct = float(nv.stdout.strip().splitlines()[0].strip())
    except Exception:
        pass

    worker_state = "standby"
    try:
        from computer_use.freefall_worker import get_computer_control_worker
        wk = get_computer_control_worker()
        if wk and hasattr(wk, "get_health_snapshot"):
            snap = wk.get_health_snapshot()
            worker_state = snap.get("state", "ready" if snap.get("connected") else "standby")
    except Exception:
        pass

    disk = shutil.disk_usage(os.path.dirname(os.path.abspath(__file__)))
    disk_free_gb = round(disk.free / (1024 ** 3), 1)
    disk_total_gb = round(disk.total / (1024 ** 3), 1)
    disk_used_pct = round(((disk.total - disk.free) / disk.total) * 100.0, 1) if disk.total else None

    from task_orchestrator import task_orchestrator
    from task_manager import task_manager, voice_task_queue
    active_task = task_orchestrator.get_active_task()
    audio_diag = audio_capture_manager.get_diagnostics()
    return {
        "status": "ok",
        "cpu_percent": cpu_pct,
        "ram_percent": ram_pct,
        "ram_used_gb": ram_used_gb,
        "ram_total_gb": ram_total_gb,
        "gpu_percent": gpu_pct,
        "disk_free_gb": disk_free_gb,
        "disk_total_gb": disk_total_gb,
        "disk_used_pct": disk_used_pct,
        "net_sent_mb": net_sent_mb,
        "net_recv_mb": net_recv_mb,
        "worker_state": worker_state,
        "active_task": active_task.to_dict() if hasattr(active_task, "to_dict") else (str(active_task) if active_task else None),
        "queued_voice_tasks": voice_task_queue.size(),
        "mic_status": audio_diag.get("status", "unknown") if isinstance(audio_diag, dict) else "unknown",
        "tts_provider": getattr(tts_manager, "preferred_provider", "edge"),
        "ws_clients": len(active_websockets),
    }


@app.get("/api/apps")
async def get_running_apps():
    """Return top running desktop processes/applications without fabricating state."""
    import subprocess
    apps: List[Dict[str, str]] = []
    try:
        proc = await asyncio.to_thread(
            subprocess.run,
            ["powershell", "-NoProfile", "-Command", "Get-Process | Where-Object {$_.MainWindowTitle -ne ''} | Select-Object -First 12 ProcessName, MainWindowTitle | ConvertTo-Json -Compress"],
            capture_output=True, text=True, timeout=4,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            raw = json.loads(proc.stdout.strip())
            rows = raw if isinstance(raw, list) else [raw]
            for r in rows:
                apps.append({
                    "name": str(r.get("ProcessName", "")),
                    "title": str(r.get("MainWindowTitle", "")),
                })
    except Exception:
        pass
    return {"status": "ok", "apps": apps}


@app.get("/api/projects")
async def get_developer_projects():
    """Return real git repository status and recent commits for the workspace."""
    import subprocess
    repo_root = os.path.dirname(os.path.abspath(__file__))
    branch = "unknown"
    dirty_files: List[str] = []
    commits: List[Dict[str, str]] = []
    error = None
    try:
        b = await asyncio.to_thread(
            subprocess.run, ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=repo_root, capture_output=True, text=True, timeout=4
        )
        if b.returncode == 0:
            branch = b.stdout.strip()
        st = await asyncio.to_thread(
            subprocess.run, ["git", "status", "--short"],
            cwd=repo_root, capture_output=True, text=True, timeout=4
        )
        if st.returncode == 0:
            dirty_files = [ln for ln in st.stdout.splitlines() if ln.strip()][:25]
        lg = await asyncio.to_thread(
            subprocess.run, ["git", "log", "-n", "8", "--pretty=format:%h|%s|%cr"],
            cwd=repo_root, capture_output=True, text=True, timeout=4
        )
        if lg.returncode == 0:
            for ln in lg.stdout.splitlines():
                parts = ln.split("|", 2)
                if len(parts) == 3:
                    commits.append({"hash": parts[0], "subject": parts[1], "when": parts[2]})
    except Exception as e:
        error = str(e)
    return {
        "status": "ok" if not error else "error",
        "projects": [{
            "name": os.path.basename(repo_root),
            "path": repo_root,
            "branch": branch,
            "dirty_count": len(dirty_files),
            "dirty_files": dirty_files,
            "recent_commits": commits,
        }],
        "error": error,
    }


@app.get("/api/tasks")
async def get_developer_tasks():
    """Return real running, queued, completed, and failed tasks."""
    from task_orchestrator import task_orchestrator
    from task_manager import task_manager, voice_task_queue
    all_tasks: List[Dict[str, Any]] = []
    try:
        for t in task_orchestrator.list_tasks():
            all_tasks.append(t.to_dict() if hasattr(t, "to_dict") else {"title": str(t)})
    except Exception:
        pass
    try:
        for t in task_manager.list_tasks():
            all_tasks.append(t.to_dict() if hasattr(t, "to_dict") else {"title": str(t)})
    except Exception:
        pass
    return {
        "status": "ok",
        "queued_voice_count": voice_task_queue.size(),
        "tasks": all_tasks[:40],
    }


@app.post("/api/terminal/run")
async def run_developer_terminal_command(payload: Dict[str, Any]):
    """Run a user-initiated command in the workspace gated by SPIDY's risk classification."""
    import subprocess
    from voice_permissions import classify_risk, RiskLevel
    cmd = str(payload.get("command") or "").strip()
    confirmed = bool(payload.get("confirmed", False))
    if not cmd:
        return JSONResponse(status_code=400, content={"status": "error", "error": "Command is required"})

    risk = classify_risk("run_command", {"command": cmd})
    if risk in (RiskLevel.HIGH_RISK, RiskLevel.CRITICAL) and not confirmed:
        return {
            "status": "permission_required",
            "risk": risk.value,
            "command": cmd,
            "error": f"Command classified as {risk.value}. Explicit confirmation required.",
        }

    repo_root = os.path.dirname(os.path.abspath(__file__))
    try:
        proc = await asyncio.to_thread(
            subprocess.run,
            ["powershell", "-NoProfile", "-Command", cmd],
            cwd=repo_root,
            capture_output=True,
            text=True,
            timeout=15,
        )
        return {
            "status": "ok" if proc.returncode == 0 else "failed",
            "exit_code": proc.returncode,
            "stdout": proc.stdout[-8000:],
            "stderr": proc.stderr[-4000:],
            "risk": risk.value,
        }
    except subprocess.TimeoutExpired:
        return {"status": "timeout", "exit_code": -1, "stdout": "", "stderr": "Command timed out after 15s", "risk": risk.value}
    except Exception as e:
        return {"status": "error", "exit_code": -1, "stdout": "", "stderr": str(e), "risk": risk.value}


def find_available_port(start_port: int = 8340, max_port: int = 8390) -> int:
    """Find an available port starting from start_port without terminating other processes."""
    for p in range(start_port, max_port):
        is_free = True
        for iface in ("0.0.0.0", "127.0.0.1"):
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                try:
                    s.bind((iface, p))
                except OSError:
                    is_free = False
                    break
        if is_free:
            return p
    return start_port


if __name__ == "__main__":
    import argparse
    import uvicorn

    parser = argparse.ArgumentParser(description="SPIDY Voice Assistant Server")
    parser.add_argument("--host", default="0.0.0.0", help="Host interface to bind (default: 0.0.0.0 — all interfaces)")
    parser.add_argument("--port", type=int, default=PORT, help=f"Port to bind (default: {PORT})")
    args = parser.parse_args()

    active_port = args.port
    # Verify port availability strictly on specified host interface
    check_host = "127.0.0.1" if args.host in ("0.0.0.0", "") else args.host
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind((args.host, active_port))
        except OSError:
            # Check if an existing SPIDY server is already running and healthy on this port
            try:
                import urllib.request
                import json
                req = urllib.request.Request(f"http://{check_host}:{active_port}/health", headers={"User-Agent": "SPIDY-Check"})
                with urllib.request.urlopen(req, timeout=1.5) as resp:
                    if resp.status == 200:
                        data = json.loads(resp.read().decode("utf-8"))
                        if data.get("app") == "spidy_voice":
                            sessions = data.get("companion_sessions", 0)
                            existing_pid = data.get("pid", "unknown")
                            print(f"[spidy:server] An instance of SPIDY Voice server is already healthy and active on port {active_port} (PID: {existing_pid}, active companions: {sessions}). Exiting to prevent duplicate server/microphone access.", flush=True)
                            sys.exit(0)
            except Exception:
                pass
            print(f"[spidy:server] Port {active_port} on {args.host} is in use by another application. Exiting without modifying external process.", flush=True)
            sys.exit(1)

    # Determine actual LAN IP for informational display
    _lan_ip = "your-pc-ip"
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as _s:
            _s.connect(("8.8.8.8", 80))
            _lan_ip = _s.getsockname()[0]
    except Exception:
        pass

    print("=" * 60, flush=True)
    print(f"  SPIDY Voice is online!", flush=True)
    print(f"  Local:   http://127.0.0.1:{active_port}", flush=True)
    if args.host == "0.0.0.0":
        print(f"  Network: http://{_lan_ip}:{active_port}", flush=True)
    print("=" * 60, flush=True)
    try:
        uvicorn.run(app, host=args.host, port=active_port)
    except KeyboardInterrupt:
        print("\n[spidy:server] KeyboardInterrupt received. Server terminated cleanly.", flush=True)
    finally:
        try:
            if hasattr(audio_capture_manager, "shutdown"):
                audio_capture_manager.shutdown()
            elif audio_capture_manager.is_listening():
                audio_capture_manager.stop_listening()
        except Exception:
            pass
