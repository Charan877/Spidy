"""Minimal regression tests for SPIDY_VOICE AudioPlaybackManager honesty & interruption."""

from __future__ import annotations

import math
import struct
import time
from unittest.mock import patch

from audio_playback_manager import AudioChunk, AudioPlaybackManager, PlaybackState
from voice_event_bus import VoiceEventType, voice_event_bus


def _make_pcm(duration: float = 0.08, sample_rate: int = 24000) -> bytes:
    n = max(1, int(sample_rate * duration))
    return b"".join(
        struct.pack("<h", int(math.sin(2.0 * math.pi * 440.0 * i / sample_rate) * 6000))
        for i in range(n)
    )


def test_failed_backends_never_emit_playback_started() -> None:
    mgr = AudioPlaybackManager()
    events: list[VoiceEventType] = []
    notes: list[dict] = []

    def _on_start(ev):
        events.append(ev.event_type)

    voice_event_bus.subscribe(VoiceEventType.AUDIO_PLAYBACK_STARTED, _on_start)
    mgr.register_listener(notes.append)
    try:
        chunk = AudioChunk(chunk_id="c-fail", pcm_data=_make_pcm(), sample_rate=24000)
        with (
            patch.object(mgr, "_play_qt_multimedia_streaming", side_effect=RuntimeError("qt down")),
            patch.object(mgr, "_play_sounddevice_streaming", side_effect=RuntimeError("sd down")),
            patch.object(mgr, "_play_winsound_fallback", side_effect=RuntimeError("ws down")),
        ):
            mgr._play_chunk(chunk)
    finally:
        voice_event_bus.unsubscribe(VoiceEventType.AUDIO_PLAYBACK_STARTED, _on_start)

    assert VoiceEventType.AUDIO_PLAYBACK_STARTED not in events
    assert mgr.state == PlaybackState.IDLE
    assert any(n.get("event") == "error" for n in notes)


def test_qt_primary_success_emits_started_and_uses_real_callback() -> None:
    mgr = AudioPlaybackManager()
    notes: list[dict] = []
    mgr.register_listener(notes.append)

    def _fake_qt(chunk, on_started):
        on_started(True)
        time.sleep(0.01)

    chunk = AudioChunk(chunk_id="c-ok", pcm_data=_make_pcm(), sample_rate=24000)
    with patch.object(mgr, "_play_qt_multimedia_streaming", side_effect=_fake_qt):
        mgr._play_chunk(chunk)

    assert any(n.get("event") == "started" and n.get("has_amplitude") is True for n in notes)
    assert mgr.state == PlaybackState.PLAYING


def test_winsound_fallback_reports_no_fake_amplitude() -> None:
    mgr = AudioPlaybackManager()
    notes: list[dict] = []
    mgr.register_listener(notes.append)

    def _fake_ws(chunk, on_started):
        on_started(False)

    chunk = AudioChunk(chunk_id="c-ws", pcm_data=_make_pcm(), sample_rate=24000)
    with (
        patch.object(mgr, "_play_qt_multimedia_streaming", side_effect=RuntimeError("qt down")),
        patch.object(mgr, "_play_sounddevice_streaming", side_effect=RuntimeError("sd down")),
        patch.object(mgr, "_play_winsound_fallback", side_effect=_fake_ws),
    ):
        mgr._play_chunk(chunk)

    assert any(n.get("event") == "started" and n.get("has_amplitude") is False for n in notes)


def test_shutdown_stops_cleanly() -> None:
    mgr = AudioPlaybackManager()
    mgr.shutdown(timeout=1.0)
    assert mgr.state == PlaybackState.IDLE
