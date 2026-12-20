"""Single unified audio playback controller with atomic stop and amplitude events."""

from __future__ import annotations

import io
import queue
import threading
import wave
from collections.abc import Callable

from spidy.core.events import EventBus

from .vad import compute_pcm16_rms

AudioSink = Callable[[bytes, int, Callable[[], bool], Callable[[float], None]], None]


def _default_sounddevice_sink(
    wav_bytes: bytes,
    chunk_frames: int,
    should_stop: Callable[[], bool],
    on_amplitude: Callable[[float], None],
) -> None:
    """Play WAV bytes through sounddevice OutputStream while reporting chunk RMS amplitude."""
    import numpy as np
    import sounddevice as sd

    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        sample_rate = wf.getframerate()
        channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        if sampwidth != 2:
            raise ValueError(f"Only 16-bit PCM WAV is supported (got {sampwidth * 8}-bit).")
        with sd.OutputStream(
            samplerate=sample_rate,
            channels=channels,
            dtype="int16",
        ) as stream:
            while not should_stop():
                raw = wf.readframes(chunk_frames)
                if not raw:
                    break
                on_amplitude(compute_pcm16_rms(raw))
                arr = np.frombuffer(raw, dtype=np.int16)
                if channels > 1:
                    arr = arr.reshape(-1, channels)
                stream.write(arr)


class AudioPlaybackController:
    """Thread-safe sequential WAV player emitting EventBus voice lifecycle events."""

    def __init__(
        self,
        event_bus: EventBus | None = None,
        sink: AudioSink | None = None,
        max_queue: int = 16,
        chunk_frames: int = 1024,
        on_playback_state: Callable[[bool], None] | None = None,
    ) -> None:
        self.event_bus = event_bus or EventBus()
        self._sink: AudioSink = sink or _default_sounddevice_sink
        self._queue: queue.Queue[tuple[int, bytes] | None] = queue.Queue(maxsize=max_queue)
        self._chunk_frames = chunk_frames
        self._on_playback_state = on_playback_state
        self._lock = threading.Lock()
        self._generation = 0
        self._is_playing = False
        self._stop_worker = False
        self._thread = threading.Thread(
            target=self._loop,
            name="spidy-audio-playback",
            daemon=True,
        )
        self._thread.start()

    @property
    def is_playing(self) -> bool:
        with self._lock:
            return self._is_playing

    def enqueue(self, wav_bytes: bytes) -> bool:
        """Queue WAV audio bytes for playback without blocking the caller."""
        if not wav_bytes:
            return False
        with self._lock:
            gen = self._generation
        try:
            self._queue.put_nowait((gen, wav_bytes))
            return True
        except queue.Full:
            return False

    def stop(self) -> bool:
        """Atomically interrupt active playback and discard all queued stale audio."""
        with self._lock:
            was_active = self._is_playing or not self._queue.empty()
            self._generation += 1
        while True:
            try:
                item = self._queue.get_nowait()
                if item is None:
                    self._queue.put_nowait(None)
                    break
            except queue.Empty:
                break
        if was_active:
            self.event_bus.publish("voice.playback_interrupted", {})
        return was_active

    def shutdown(self, timeout: float = 2.0) -> None:
        self.stop()
        with self._lock:
            self._stop_worker = True
        try:
            self._queue.put_nowait(None)
        except queue.Full:
            pass
        if self._thread.is_alive():
            self._thread.join(timeout=timeout)

    def _loop(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                break
            gen, wav_bytes = item
            with self._lock:
                if gen != self._generation or self._stop_worker:
                    continue
                self._is_playing = True
            if self._on_playback_state:
                self._on_playback_state(True)
            self.event_bus.publish("voice.speech_start", {})

            def _should_stop(expected_gen: int = gen) -> bool:
                with self._lock:
                    return expected_gen != self._generation or self._stop_worker

            def _emit_amp(amp: float) -> None:
                self.event_bus.publish("voice.amplitude", {"rms": round(amp, 4)})

            try:
                self._sink(wav_bytes, self._chunk_frames, _should_stop, _emit_amp)
            except Exception as exc:
                self.event_bus.publish("voice.playback_error", {"error": str(exc)[:180]})
            finally:
                with self._lock:
                    interrupted = gen != self._generation
                    self._is_playing = False
                if self._on_playback_state:
                    self._on_playback_state(False)
                if not interrupted:
                    self.event_bus.publish("voice.amplitude", {"rms": 0.0})
                    self.event_bus.publish("voice.speech_end", {})
