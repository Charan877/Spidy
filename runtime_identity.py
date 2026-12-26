"""
SPIDY 2.1 — Authoritative Runtime Identity & Diagnostic Telemetry
Provides immutable runtime build identity, process tracking, and telemetry event logging.
"""

import os
import sys
import time
from typing import Any, Dict, List, Optional
from collections import deque

SPIDY_VERSION = "4.0.1"
BUILD_ID = "2026.10.08.2000-SPIDY-4.0.1-RUNTIME-STABILIZATION"
PROCESS_ID = os.getpid()
SOURCE_ROOT = os.path.dirname(os.path.abspath(__file__))
START_TIME = time.time()


class DiagnosticTelemetry:
    """Structured in-memory diagnostic telemetry ring buffer for real-time observability."""

    EVENT_TYPES = {
        "VOICE_SEGMENT_STARTED",
        "VOICE_SEGMENT_EXTENDED",
        "VOICE_ENDPOINT_CANDIDATE",
        "VOICE_ENDPOINT_REJECTED",
        "VOICE_ENDPOINT_CONFIRMED",
        "STT_STARTED",
        "STT_COMPLETED",
        "TRANSCRIPT_REJECTED",
        "TRANSCRIPT_ACCEPTED",
        "ASSISTANT_ECHO_REJECTED",
        "BACKGROUND_NOISE_REJECTED",
        "USER_INTERRUPT_CONFIRMED",
        "PEEK_STARTED",
        "PEEK_COMPLETED",
        "PEEK_SUPPRESSED",
        "COMPANION_IDLE",
        "COMPANION_ACTIVE",
        "TTS_STARTED",
        "TTS_FIRST_AUDIO",
        "TTS_COMPLETED",
        "TASK_STARTED",
        "TASK_VERIFIED",
        "PERMISSION_REQUESTED",
        "PERMISSION_RESOLVED",
    }

    def __init__(self, maxlen: int = 200):
        self._events: deque = deque(maxlen=maxlen)

    def log(self, event_type: str, data: Optional[Dict[str, Any]] = None):
        entry = {
            "timestamp": time.time(),
            "event": event_type,
            "data": data or {},
        }
        self._events.append(entry)
        if event_type in ("PEEK_STARTED", "PEEK_COMPLETED", "ASSISTANT_ECHO_REJECTED", "BACKGROUND_NOISE_REJECTED", "USER_INTERRUPT_CONFIRMED"):
            d_str = f" | {data}" if data else ""
            print(f"[spidy:telemetry] {event_type}{d_str}", flush=True)

    def clear(self):
        self._events.clear()

    def get_recent(self, limit: int = 50) -> List[Dict[str, Any]]:
        return list(self._events)[-limit:]

    def get_recent_events(self, limit: int = 50) -> List[Dict[str, Any]]:
        return list(self._events)[-limit:]


telemetry = DiagnosticTelemetry()


def get_runtime_diagnostics(server_pid: Optional[int] = None) -> Dict[str, Any]:
    """Returns authoritative system and process identity dictionary."""
    return {
        "version": SPIDY_VERSION,
        "spidy_version": SPIDY_VERSION,
        "build_id": BUILD_ID,
        "process_id": PROCESS_ID,
        "server_process_id": server_pid or PROCESS_ID,
        "source_root": SOURCE_ROOT,
        "start_time": START_TIME,
        "uptime_sec": round(time.time() - START_TIME, 2),
        "python_executable": sys.executable,
        "platform": sys.platform,
    }
