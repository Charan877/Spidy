"""Non-blocking local microphone capture feeding EnergyVAD via a bounded queue."""

from __future__ import annotations

import queue
import threading
from collections.abc import Callable
from typing import Any

from spidy.core.events import EventBus

from .vad import EnergyVAD, VADEventKind


class AudioCaptureController:
    """Captures 16 kHz mono int16 PCM in memory with drop-oldest overflow safety."""

    def __init__(
        self,
        event_bus: EventBus | None = None,
        vad: EnergyVAD | None = None,
        sample_rate: int = 16000,
        block_size: int = 1024,
        max_queue: int = 30,
        on_utterance: Callable[[bytes], None] | None = None,
        on_barge_in: Callable[[], None] | None = None,
    ) -> None:
        self.event_bus = event_bus or EventBus()
        self.vad = vad or EnergyVAD(sample_rate=sample_rate)
        self.sample_rate = sample_rate
        self.block_size = block_size
        self.on_utterance = on_utterance
        self.on_barge_in = on_barge_in

        self._queue: queue.Queue[bytes | None] = queue.Queue(maxsize=max_queue)
        self._running = False
        self._worker: threading.Thread | None = None
        self._stream: Any = None
        self.dropped_chunks = 0

    def push_pcm_chunk(self, pcm_bytes: bytes) -> None:
        """Enqueue a raw PCM chunk without blocking; drops oldest on backpressure."""
        if not pcm_bytes:
            return
        try:
            self._queue.put_nowait(pcm_bytes)
        except queue.Full:
            try:
                self._queue.get_nowait()
                self.dropped_chunks += 1
            except queue.Empty:
                pass
            try:
                self._queue.put_nowait(pcm_bytes)
            except queue.Full:
                self.dropped_chunks += 1

    def set_playback_active(self, active: bool) -> None:
        self.vad.set_playback_active(active)

    def start_worker_only(self) -> None:
        """Start the VAD consumer thread without opening hardware (useful for tests)."""
        if self._running:
            return
        self._running = True
        self._worker = threading.Thread(
            target=self._consume_loop,
            name="spidy-vad-worker",
            daemon=True,
        )
        self._worker.start()

    def start(self) -> None:
        """Open default Windows microphone via sounddevice and start VAD worker."""
        import sounddevice as sd

        self.start_worker_only()

        def _callback(indata: Any, _frames: int, _time_info: Any, _status: Any) -> None:
            self.push_pcm_chunk(bytes(indata))

        self._stream = sd.RawInputStream(
            samplerate=self.sample_rate,
            blocksize=self.block_size,
            channels=1,
            dtype="int16",
            callback=_callback,
        )
        self._stream.start()

    def stop(self, timeout: float = 2.0) -> None:
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            finally:
                self._stream = None
        if self._running:
            self._running = False
            try:
                self._queue.put_nowait(None)
            except queue.Full:
                pass
            if self._worker is not None and self._worker.is_alive():
                self._worker.join(timeout=timeout)
            self._worker = None
        self.vad.reset()

    def _consume_loop(self) -> None:
        while True:
            chunk = self._queue.get()
            if chunk is None:
                break
            decision = self.vad.process_chunk(chunk)
            if decision.event == VADEventKind.BARGE_IN:
                self.event_bus.publish("voice.barge_in", {"rms": round(decision.rms, 4)})
                if self.on_barge_in:
                    self.on_barge_in()
            elif decision.event == VADEventKind.SPEECH_START:
                self.event_bus.publish("voice.user_speech_start", {"rms": round(decision.rms, 4)})
            elif decision.event == VADEventKind.SPEECH_END and decision.wav_bytes:
                self.event_bus.publish(
                    "voice.user_speech_end",
                    {"wav_size": len(decision.wav_bytes)},
                )
                if self.on_utterance:
                    self.on_utterance(decision.wav_bytes)
