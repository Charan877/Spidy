"""Adaptive RMS Voice Activity Detection (VAD), endpointing, and barge-in state machine."""

from __future__ import annotations

import io
import math
import struct
import time
import wave
from dataclasses import dataclass
from enum import StrEnum


class VADEventKind(StrEnum):
    NONE = "none"
    SPEECH_START = "speech_start"
    SPEECH_END = "speech_end"
    BARGE_IN = "barge_in"


@dataclass(frozen=True)
class VADDecision:
    event: VADEventKind
    rms: float
    in_speech: bool
    wav_bytes: bytes = b""


def compute_pcm16_rms(pcm_bytes: bytes) -> float:
    """Compute normalized RMS energy (0.0 to 1.0) of 16-bit signed mono PCM bytes."""
    count = len(pcm_bytes) // 2
    if count == 0:
        return 0.0
    samples = struct.unpack(f"<{count}h", pcm_bytes[: count * 2])
    sum_sq = sum(s * s for s in samples)
    return math.sqrt(sum_sq / count) / 32768.0


def wrap_pcm16_as_wav(pcm_bytes: bytes, sample_rate: int = 16000) -> bytes:
    """Wrap raw 16-bit mono PCM bytes into an in-memory WAV buffer (zero disk writes)."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


class EnergyVAD:
    """Stateful RMS VAD with adaptive noise floor, echo cooldown, and barge-in detection."""

    def __init__(
        self,
        sample_rate: int = 16000,
        base_threshold: float = 0.015,
        barge_in_multiplier: float = 2.2,
        silence_duration_s: float = 0.7,
        echo_cooldown_s: float = 0.5,
        min_speech_bytes: int = 3200,
        allow_barge_in: bool = True,
    ) -> None:
        self.sample_rate = sample_rate
        self.base_threshold = base_threshold
        self.barge_in_multiplier = barge_in_multiplier
        self.silence_duration_s = silence_duration_s
        self.echo_cooldown_s = echo_cooldown_s
        self.min_speech_bytes = min_speech_bytes
        self.allow_barge_in = allow_barge_in

        self._noise_floor = 0.004
        self._in_speech = False
        self._buffer = bytearray()
        self._last_voice_ts = 0.0
        self._playback_active = False
        self._playback_ended_ts = 0.0
        self._barge_in_hits = 0

    def set_playback_active(self, active: bool, now: float | None = None) -> None:
        ts = time.monotonic() if now is None else now
        if active and not self._playback_active:
            self._in_speech = False
            self._buffer.clear()
            self._barge_in_hits = 0
        elif self._playback_active and not active:
            self._playback_ended_ts = ts
            self._barge_in_hits = 0
        self._playback_active = active

    def reset(self) -> None:
        self._in_speech = False
        self._buffer.clear()
        self._barge_in_hits = 0

    def _effective_threshold(self) -> float:
        return max(self.base_threshold, self._noise_floor * 2.5)

    def process_chunk(self, pcm_bytes: bytes, now: float | None = None) -> VADDecision:
        ts = time.monotonic() if now is None else now
        rms = compute_pcm16_rms(pcm_bytes)
        threshold = self._effective_threshold()

        # During TTS playback: suppress normal echo, detect intentional loud barge-in
        if self._playback_active:
            if self.allow_barge_in and rms >= threshold * self.barge_in_multiplier:
                self._barge_in_hits += 1
                if self._barge_in_hits >= 2:
                    self._barge_in_hits = 0
                    self._playback_active = False
                    self._in_speech = True
                    self._buffer = bytearray(pcm_bytes)
                    self._last_voice_ts = ts
                    return VADDecision(VADEventKind.BARGE_IN, rms, True)
            else:
                self._barge_in_hits = 0
            return VADDecision(VADEventKind.NONE, rms, False)

        # Post-playback acoustic echo tail cooldown
        if self._playback_ended_ts > 0 and (ts - self._playback_ended_ts) < self.echo_cooldown_s:
            return VADDecision(VADEventKind.NONE, rms, False)

        is_voice = rms >= threshold
        if not self._in_speech:
            if is_voice:
                self._in_speech = True
                self._buffer = bytearray(pcm_bytes)
                self._last_voice_ts = ts
                return VADDecision(VADEventKind.SPEECH_START, rms, True)
            # Slow exponential update of ambient noise floor during silence
            self._noise_floor = (0.95 * self._noise_floor) + (0.05 * rms)
            return VADDecision(VADEventKind.NONE, rms, False)

        # Currently inside an utterance
        self._buffer.extend(pcm_bytes)
        if is_voice:
            self._last_voice_ts = ts
            return VADDecision(VADEventKind.NONE, rms, True)

        if (ts - self._last_voice_ts) >= self.silence_duration_s:
            raw = bytes(self._buffer)
            self._buffer.clear()
            self._in_speech = False
            if len(raw) >= self.min_speech_bytes:
                return VADDecision(
                    VADEventKind.SPEECH_END,
                    rms,
                    False,
                    wav_bytes=wrap_pcm16_as_wav(raw, self.sample_rate),
                )
        return VADDecision(VADEventKind.NONE, rms, True)
