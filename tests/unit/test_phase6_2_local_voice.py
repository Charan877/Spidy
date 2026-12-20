"""Phase 6.2 local voice engine behavioral tests."""

from __future__ import annotations

import struct
import threading
import time

from spidy.core.events import EventBus
from spidy.voice import (
    AudioCaptureController,
    AudioPlaybackController,
    EnergyVAD,
    VADEventKind,
    compute_pcm16_rms,
    normalize_for_speech,
    split_sentences,
    wrap_pcm16_as_wav,
)


def _pcm(amplitude: int, frames: int = 1600) -> bytes:
    val = max(-32768, min(32767, amplitude))
    return struct.pack(f"<{frames}h", *([val] * frames))


def test_normalizer_and_sentence_splitter():
    raw = "Check **this** [doc](https://example.com) and https://foo.bar ```x=1```. Next sentence."
    assert normalize_for_speech(raw) == (
        "Check this doc and link (code omitted) . Next sentence."
    )
    chunks = split_sentences(
        "First short sentence. Second short sentence. Third one.",
        max_chars=48,
    )
    assert len(chunks) == 2
    assert all(len(c) <= 48 for c in chunks)


def test_energy_vad_endpointing_echo_cooldown_and_barge_in():
    vad = EnergyVAD(
        base_threshold=0.02,
        barge_in_multiplier=2.0,
        silence_duration_s=0.5,
        echo_cooldown_s=0.4,
        min_speech_bytes=1600,
    )
    silence = _pcm(50, frames=1600)
    speech = _pcm(1000, frames=1600)  # RMS ~0.030 (>0.02 speech, <0.04 barge-in)
    loud = _pcm(12000, frames=1600)  # RMS ~0.366 (well above barge-in threshold)

    assert compute_pcm16_rms(silence) < 0.01
    assert compute_pcm16_rms(speech) > 0.02

    # Silence -> Speech start -> Silence past endpoint -> WAV emitted
    assert vad.process_chunk(silence, now=0.0).event == VADEventKind.NONE
    assert vad.process_chunk(speech, now=0.1).event == VADEventKind.SPEECH_START
    assert vad.process_chunk(silence, now=0.3).event == VADEventKind.NONE
    end = vad.process_chunk(silence, now=0.7)
    assert end.event == VADEventKind.SPEECH_END
    assert end.wav_bytes.startswith(b"RIFF")

    # Echo suppression during TTS playback + loud barge-in triggers after 2 hits
    vad.set_playback_active(True, now=1.0)
    assert vad.process_chunk(speech, now=1.1).event == VADEventKind.NONE
    assert vad.process_chunk(loud, now=1.2).event == VADEventKind.NONE
    assert vad.process_chunk(loud, now=1.3).event == VADEventKind.BARGE_IN

    # Post-playback cooldown suppresses lingering echo
    vad.set_playback_active(True, now=2.0)
    vad.set_playback_active(False, now=2.5)
    assert vad.process_chunk(speech, now=2.6).event == VADEventKind.NONE
    assert vad.process_chunk(speech, now=3.1).event == VADEventKind.SPEECH_START


def test_playback_controller_events_and_atomic_stop():
    bus = EventBus()
    events: list[str] = []
    amps: list[float] = []
    bus.subscribe("voice.speech_start", lambda _e: events.append("start"))
    bus.subscribe("voice.speech_end", lambda _e: events.append("end"))
    bus.subscribe("voice.playback_interrupted", lambda _e: events.append("interrupted"))
    bus.subscribe("voice.amplitude", lambda e: amps.append(float(e.payload["rms"])))

    played = threading.Event()

    def fake_sink(_wav, _chunk_frames, should_stop, on_amp):
        on_amp(0.25)
        if not should_stop():
            played.set()

    player = AudioPlaybackController(event_bus=bus, sink=fake_sink)
    try:
        assert player.enqueue(wrap_pcm16_as_wav(_pcm(2000, frames=800)))
        assert played.wait(timeout=2.0)
        time.sleep(0.05)
        assert "start" in events and "end" in events
        assert 0.25 in amps
    finally:
        player.shutdown()

    # Atomic stop discards queued audio when active
    gate = threading.Event()
    entered = threading.Event()
    calls = 0

    def slow_sink(_wav, _chunk_frames, should_stop, _on_amp):
        nonlocal calls
        calls += 1
        entered.set()
        while not should_stop() and not gate.is_set():
            time.sleep(0.01)

    p2 = AudioPlaybackController(event_bus=bus, sink=slow_sink)
    try:
        wav = wrap_pcm16_as_wav(_pcm(2000, frames=800))
        p2.enqueue(wav)
        p2.enqueue(wav)
        assert entered.wait(timeout=2.0)
        assert p2.stop() is True
        time.sleep(0.08)
        assert calls == 1
        assert "interrupted" in events
    finally:
        gate.set()
        p2.shutdown()


def test_capture_controller_bounded_queue_never_deadlocks():
    bus = EventBus()
    barge_in_hits = 0

    def on_barge() -> None:
        nonlocal barge_in_hits
        barge_in_hits += 1

    cap = AudioCaptureController(event_bus=bus, max_queue=30, on_barge_in=on_barge)
    # Push more than max_queue chunks before starting worker -> must drop oldest, never block!
    for _ in range(45):
        cap.push_pcm_chunk(_pcm(50, frames=400))
    assert cap.dropped_chunks == 15

    cap.start_worker_only()
    cap.set_playback_active(True)
    cap.push_pcm_chunk(_pcm(16000, frames=400))
    cap.push_pcm_chunk(_pcm(16000, frames=400))
    time.sleep(0.1)
    cap.stop()
    assert barge_in_hits >= 1
