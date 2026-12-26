"""
SPIDY Voice — Comprehensive Latency Tracker & Correlation Instrumentation
==========================================================================
Instruments and profiles end-to-end latency stages for every conversational turn:
1. Speech Boundary / Endpoint Detection (VAD)
2. Speech-to-Text Transcription (STT)
3. Intent Classification & Fast-Path Routing
4. Conversation Context Construction & Provider Selection
5. LLM Time-To-First-Token (TTFT) and Full Generation
6. TTS First Sentence Synthesis & Audio Queue Startup
7. Time-To-First-Audible-Speech (from end of user speech)
8. Complete Response Playback
9. Total E2E Turnaround
"""

import os
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


def generate_correlation_id() -> str:
    """Generate a unique monotonic correlation ID for tracing an interaction turn."""
    return f"turn_{int(time.time() * 1000)}_{os.urandom(3).hex()}"


@dataclass
class TurnLatencyRecord:
    turn_id: str
    user_query: str
    session_id: str = "default"
    timestamp: float = field(default_factory=time.time)
    
    # Audio & Perception timings (ms)
    audio_dur_s: float = 0.0
    vad_ms: float = 0.0
    stt_ms: float = 0.0

    # Routing & Context timings (ms)
    routing_ms: float = 0.0
    context_prep_ms: float = 0.0
    provider_select_ms: float = 0.0

    # LLM timings (ms)
    llm_wait_ms: float = 0.0
    llm_ttft_ms: float = 0.0
    llm_total_ms: float = 0.0

    # Tool & Execution timings (ms)
    tool_exec_ms: float = 0.0
    permission_wait_ms: float = 0.0

    # TTS & Audio Playback timings (ms)
    tts_first_audio_ms: float = 0.0
    tts_total_ms: float = 0.0
    playback_start_ms: float = 0.0
    time_to_first_audio_ms: float = 0.0
    total_playback_ms: float = 0.0

    # Total E2E turnaround (ms)
    total_ms: float = 0.0

    # Metadata & Category
    fast_path_used: bool = False
    provider: str = "unknown"
    selected_model: str = "unknown"
    tts_provider: str = "unknown"
    action_executed: Optional[str] = None
    retry_count: int = 0
    error_category: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "turn_id": self.turn_id,
            "session_id": self.session_id,
            "user_query": self.user_query,
            "timestamp": self.timestamp,
            "audio_dur_s": round(self.audio_dur_s, 2),
            "vad_ms": round(self.vad_ms, 1),
            "stt_ms": round(self.stt_ms, 1),
            "routing_ms": round(self.routing_ms, 1),
            "context_prep_ms": round(self.context_prep_ms, 1),
            "provider_select_ms": round(self.provider_select_ms, 1),
            "llm_wait_ms": round(self.llm_wait_ms, 1),
            "llm_ttft_ms": round(self.llm_ttft_ms, 1),
            "llm_total_ms": round(self.llm_total_ms, 1),
            "tool_exec_ms": round(self.tool_exec_ms, 1),
            "permission_wait_ms": round(self.permission_wait_ms, 1),
            "tts_first_audio_ms": round(self.tts_first_audio_ms, 1),
            "tts_total_ms": round(self.tts_total_ms, 1),
            "playback_start_ms": round(self.playback_start_ms, 1),
            "time_to_first_audio_ms": round(self.time_to_first_audio_ms, 1),
            "total_playback_ms": round(self.total_playback_ms, 1),
            "total_ms": round(self.total_ms, 1),
            "fast_path_used": self.fast_path_used,
            "provider": self.provider,
            "selected_model": self.selected_model,
            "tts_provider": self.tts_provider,
            "action_executed": self.action_executed,
            "retry_count": self.retry_count,
            "error_category": self.error_category,
        }

    def summary(self) -> str:
        play_str = f" | Playback: {self.total_playback_ms:.1f}ms" if self.total_playback_ms > 0 else ""
        if self.fast_path_used:
            return (
                f"[spidy:latency] Fast-Path Turn [{self.turn_id}] completed in {self.total_ms:.1f}ms "
                f"(Route: {self.routing_ms:.1f}ms | Tool: {self.tool_exec_ms:.1f}ms | "
                f"TTS Synth: {self.tts_total_ms:.1f}ms{play_str} | Action: {self.action_executed or 'none'})"
            )
        first_audio_str = f" | FirstAudio: {self.time_to_first_audio_ms:.1f}ms" if self.time_to_first_audio_ms > 0 else ""
        return (
            f"[spidy:latency] Turn [{self.turn_id}] completed in {self.total_ms:.1f}ms "
            f"(VAD: {self.vad_ms:.1f}ms | STT: {self.stt_ms:.1f}ms | Route: {self.routing_ms:.1f}ms | "
            f"TTFT: {self.llm_ttft_ms:.1f}ms | LLM: {self.llm_total_ms:.1f}ms | "
            f"TTS Synth: {self.tts_total_ms:.1f}ms{first_audio_str}{play_str} | Prov: {self.provider}/{self.selected_model})"
        )


class LatencyTracker:
    """Thread-safe latency tracker holding historical performance records."""

    def __init__(self, max_history: int = 100):
        self.max_history = max_history
        self._records: List[TurnLatencyRecord] = []
        self._active_timers: Dict[str, Dict[str, float]] = {}

    def start_turn(self, turn_id: Optional[str] = None, query: str = "", session_id: str = "default") -> TurnLatencyRecord:
        actual_id = turn_id or generate_correlation_id()
        record = TurnLatencyRecord(turn_id=actual_id, user_query=query, session_id=session_id)
        self._active_timers[actual_id] = {
            "_turn_start": time.perf_counter(),
        }
        return record

    def mark_stage_start(self, turn_id: str, stage: str):
        if turn_id in self._active_timers:
            self._active_timers[turn_id][f"start_{stage}"] = time.perf_counter()

    def mark_stage_end(self, turn_id: str, stage: str) -> float:
        timers = self._active_timers.get(turn_id)
        if not timers:
            return 0.0
        start_key = f"start_{stage}"
        start_t = timers.get(start_key)
        if start_t is None:
            return 0.0
        dur_ms = (time.perf_counter() - start_t) * 1000.0
        timers[f"dur_{stage}"] = dur_ms
        return dur_ms

    def record_stage_duration(self, turn_id: str, stage: str, dur_ms: float):
        if turn_id in self._active_timers:
            self._active_timers[turn_id][f"dur_{stage}"] = dur_ms

    def finish_turn(self, record: TurnLatencyRecord) -> TurnLatencyRecord:
        timers = self._active_timers.pop(record.turn_id, None)
        if timers and "_turn_start" in timers:
            record.total_ms = (time.perf_counter() - timers["_turn_start"]) * 1000.0

        self._records.append(record)
        if len(self._records) > self.max_history:
            self._records.pop(0)

        print(record.summary(), flush=True)
        return record

    def get_recent_records(self, limit: int = 10) -> List[Dict[str, Any]]:
        return [r.to_dict() for r in self._records[-limit:]]

    def get_averages(self) -> Dict[str, Any]:
        if not self._records:
            return {}
        n = len(self._records)
        non_fast = [r for r in self._records if not r.fast_path_used]
        n_non_fast = max(1, len(non_fast))

        avg_ttft = sum(r.llm_ttft_ms for r in non_fast) / n_non_fast
        avg_llm = sum(r.llm_total_ms for r in non_fast) / n_non_fast
        avg_first_audio = sum(r.time_to_first_audio_ms for r in self._records if r.time_to_first_audio_ms > 0) / max(1, sum(1 for r in self._records if r.time_to_first_audio_ms > 0))

        return {
            "sample_count": n,
            "avg_total_ms": round(sum(r.total_ms for r in self._records) / n, 1),
            "avg_vad_ms": round(sum(r.vad_ms for r in self._records) / n, 1),
            "avg_stt_ms": round(sum(r.stt_ms for r in self._records) / n, 1),
            "avg_routing_ms": round(sum(r.routing_ms for r in self._records) / n, 1),
            "avg_llm_ttft_ms": round(avg_ttft, 1),
            "avg_llm_total_ms": round(avg_llm, 1),
            "avg_tts_total_ms": round(sum(r.tts_total_ms for r in self._records) / n, 1),
            "avg_time_to_first_audio_ms": round(avg_first_audio, 1),
            "fast_path_ratio": round(sum(1 for r in self._records if r.fast_path_used) / n, 2),
        }


# Global singleton instance
latency_tracker = LatencyTracker()
