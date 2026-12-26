"""
SPIDY 4.0 — Authoritative Audio Playback Manager & Sync Timeline
================================================================
Responsibilities:
1. Owns the single authoritative audio playback timeline clock.
2. Gapless audio chunk queue with background synthesis pre-buffering.
3. Real-time PCM amplitude envelope extraction (RMS/peak) on 20ms blocks.
4. Broadcasts playback timeline events to voice_event_bus and WebSocket:
   - AUDIO_PLAYBACK_STARTED (exact start ms)
   - AUDIO_PLAYBACK_PROGRESS (position in ms / %, real-time amplitude 0.0..1.0)
   - AUDIO_PLAYBACK_ENDED (exact completion ms)
   - AUDIO_PLAYBACK_INTERRUPTED (instant <15ms barge-in flush)
5. Driving mascot avatar mouth & physical speaking reactions directly from real soundwaves.
"""

import asyncio
from dataclasses import dataclass, field
from enum import Enum
import io
import math
import os
import queue
import struct
import tempfile
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple
import wave

import numpy as np

try:
    import sounddevice as sd
    HAS_SOUNDDEVICE = True
except ImportError:
    HAS_SOUNDDEVICE = False

try:
    import winsound
    HAS_WINSOUND = True
except ImportError:
    HAS_WINSOUND = False

from voice_event_bus import VoiceEventType, voice_event_bus


class PlaybackState(str, Enum):
    IDLE = "IDLE"
    BUFFERING = "BUFFERING"
    PLAYING = "PLAYING"
    PAUSED = "PAUSED"
    ENDED = "ENDED"
    INTERRUPTED = "INTERRUPTED"


@dataclass
class AudioChunk:
    chunk_id: str
    pcm_data: bytes
    sample_rate: int = 24000
    channels: int = 1
    sample_width: int = 2
    duration_sec: float = 0.0
    text: str = ""
    created_at: float = field(default_factory=time.time)

    def __post_init__(self):
        if self.duration_sec == 0.0 and self.pcm_data:
            bytes_per_sec = self.sample_rate * self.channels * self.sample_width
            if bytes_per_sec > 0:
                self.duration_sec = len(self.pcm_data) / float(bytes_per_sec)


class AudioPlaybackManager:
    """Authoritative audio timeline coordinator and gapless playback driver."""

    def __init__(self, default_sample_rate: int = 24000):
        self.default_sample_rate = default_sample_rate
        self.state: PlaybackState = PlaybackState.IDLE

        # Authoritative playback clock properties
        self.current_chunk_id: Optional[str] = None
        self.playback_start_time: float = 0.0
        self.playback_end_time: float = 0.0
        self.current_duration_sec: float = 0.0
        self.playback_position_sec: float = 0.0
        self.current_rms_amplitude: float = 0.0  # Normalized 0.0 to 1.0

        # Queue & synchronization
        self._chunk_queue: queue.Queue = queue.Queue()
        self._stop_event: threading.Event = threading.Event()
        self._playback_thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()

        # Telemetry & subscribers
        self._listeners: List[Callable[[Dict[str, Any]], Any]] = []
        self._is_active = False

    @staticmethod
    def compute_block_amplitude(block: np.ndarray) -> float:
        """Compute normalized RMS amplitude for an audio block."""
        if len(block) == 0:
            return 0.0
        float_block = block.astype(np.float32) / 32768.0
        rms = float(np.sqrt(np.mean(float_block**2)))
        return min(1.0, max(0.0, rms * 3.8))

    _compute_block_amplitude = compute_block_amplitude

    def register_listener(self, listener: Callable[[Dict[str, Any]], Any]):
        with self._lock:
            if listener not in self._listeners:
                self._listeners.append(listener)

    def _notify(self, payload: Dict[str, Any]):
        for cb in list(self._listeners):
            try:
                cb(payload)
            except Exception:
                pass

    def enqueue_chunk(
        self,
        pcm_bytes_or_wav: bytes,
        sample_rate: int = 24000,
        channels: int = 1,
        text: str = "",
    ) -> str:
        """Enqueue an audio chunk (raw PCM or WAV) for gapless sequential playback."""
        chunk_id = f"chunk_{int(time.time() * 1000)}_{os.urandom(3).hex()}"

        pcm_data = pcm_bytes_or_wav
        sr = sample_rate
        ch = channels

        # Unpack WAV container if present
        if pcm_bytes_or_wav.startswith(b"RIFF"):
            try:
                with io.BytesIO(pcm_bytes_or_wav) as bio:
                    with wave.open(bio, "rb") as wf:
                        ch = wf.getnchannels()
                        sr = wf.getframerate()
                        pcm_data = wf.readframes(wf.getnframes())
            except Exception as e:
                print(f"  [audio_playback] Warning unpacking WAV: {e}", flush=True)

        chunk = AudioChunk(
            chunk_id=chunk_id,
            pcm_data=pcm_data,
            sample_rate=sr,
            channels=ch,
            text=text,
        )

        with self._lock:
            self._chunk_queue.put(chunk)
            self._ensure_worker()

        voice_event_bus.emit(
            VoiceEventType.AUDIO_PLAYBACK_REQUESTED,
            {"chunk_id": chunk_id, "duration": chunk.duration_sec, "text": text},
        )
        return chunk_id

    def is_playing(self) -> bool:
        return self.state == PlaybackState.PLAYING or not self._chunk_queue.empty()

    def interrupt(self) -> bool:
        """Instant (<15ms) barge-in interruption. Flushes queue and halts hardware."""
        if self.state == PlaybackState.IDLE and self._chunk_queue.empty():
            return True

        self._stop_event.set()

        # Flush queue
        flushed_count = 0
        while not self._chunk_queue.empty():
            try:
                self._chunk_queue.get_nowait()
                flushed_count += 1
                self._chunk_queue.task_done()
            except Exception:
                break

        # Stop active PortAudio or winsound playback
        try:
            if HAS_SOUNDDEVICE:
                sd.stop()
        except Exception:
            pass

        try:
            if HAS_WINSOUND:
                winsound.PlaySound(None, winsound.SND_PURGE)
        except Exception:
            pass

        self.state = PlaybackState.IDLE
        self.current_rms_amplitude = 0.0
        self._stop_event.clear()

        voice_event_bus.emit(
            VoiceEventType.AUDIO_PLAYBACK_INTERRUPTED,
            {"chunk_id": self.current_chunk_id, "flushed_chunks": flushed_count},
        )
        self._notify({"event": "interrupted", "chunk_id": self.current_chunk_id})
        return True

    def _ensure_worker(self):
        if self._playback_thread is None or not self._playback_thread.is_alive():
            self._stop_event.clear()
            self._playback_thread = threading.Thread(
                target=self._worker_loop,
                daemon=True,
                name="SpidyAuthoritativeAudioPlayer",
            )
            self._playback_thread.start()

    def _worker_loop(self):
        while not self._stop_event.is_set():
            try:
                chunk: AudioChunk = self._chunk_queue.get(timeout=0.2)
            except queue.Empty:
                if self.state == PlaybackState.PLAYING:
                    self.state = PlaybackState.IDLE
                    self.current_rms_amplitude = 0.0
                    voice_event_bus.emit(VoiceEventType.AUDIO_PLAYBACK_ENDED)
                    self._notify({"event": "ended", "chunk_id": self.current_chunk_id})
                continue

            if self._stop_event.is_set():
                self._chunk_queue.task_done()
                continue

            # Play this chunk
            self._play_chunk(chunk)
            self._chunk_queue.task_done()

        self.state = PlaybackState.IDLE
        self.current_rms_amplitude = 0.0

    def _play_chunk(self, chunk: AudioChunk):
        if not chunk.pcm_data:
            return

        self.state = PlaybackState.BUFFERING
        self.current_chunk_id = chunk.chunk_id
        self.current_duration_sec = chunk.duration_sec
        self.playback_position_sec = 0.0
        started = False

        def _mark_started(has_amplitude: bool = True):
            nonlocal started
            if started:
                return
            started = True
            self.state = PlaybackState.PLAYING
            self.playback_start_time = time.time()
            voice_event_bus.emit(
                VoiceEventType.AUDIO_PLAYBACK_STARTED,
                {
                    "chunk_id": chunk.chunk_id,
                    "duration": chunk.duration_sec,
                    "sample_rate": chunk.sample_rate,
                    "text": chunk.text,
                    "has_amplitude": has_amplitude,
                },
            )
            self._notify({
                "event": "started",
                "chunk_id": chunk.chunk_id,
                "duration": chunk.duration_sec,
                "text": chunk.text,
                "has_amplitude": has_amplitude,
            })

        errors: List[str] = []

        # 1. Primary: PySide6 QtMultimedia QAudioSink (push mode, thread-safe, real RMS)
        try:
            self._play_qt_multimedia_streaming(chunk, _mark_started)
            return
        except Exception as qt_err:
            if started:
                self._notify({"event": "error", "chunk_id": chunk.chunk_id, "error": str(qt_err)})
                return
            errors.append(f"qt_multimedia: {qt_err}")

        # 2. Secondary: PortAudio streaming via sounddevice
        if HAS_SOUNDDEVICE:
            try:
                self._play_sounddevice_streaming(chunk, _mark_started)
                return
            except Exception as e:
                if started:
                    self._notify({"event": "error", "chunk_id": chunk.chunk_id, "error": str(e)})
                    return
                errors.append(f"sounddevice: {e}")

        # 3. Fallback: Windows stdlib winsound (no fake sinusoidal amplitude)
        if HAS_WINSOUND:
            try:
                self._play_winsound_fallback(chunk, _mark_started)
                return
            except Exception as ws_err:
                errors.append(f"winsound: {ws_err}")

        self.state = PlaybackState.IDLE
        self.current_rms_amplitude = 0.0
        self._notify({
            "event": "error",
            "chunk_id": chunk.chunk_id,
            "error": "; ".join(errors) or "No audio output backend available.",
        })

    def _play_qt_multimedia_streaming(
        self,
        chunk: AudioChunk,
        on_started: Callable[[bool], None],
    ):
        from PySide6.QtMultimedia import QAudio, QAudioFormat, QAudioSink, QMediaDevices

        dev = QMediaDevices.defaultAudioOutput()
        if dev.isNull():
            raise RuntimeError("No default Windows audio output device available.")

        fmt = QAudioFormat()
        fmt.setSampleRate(chunk.sample_rate)
        fmt.setChannelCount(chunk.channels)
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        if not dev.isFormatSupported(fmt):
            raise RuntimeError(
                f"Device '{dev.description()}' does not support "
                f"{chunk.sample_rate} Hz {chunk.channels}-ch Int16."
            )

        sink = QAudioSink(dev, fmt)
        io_dev = sink.start()
        err = sink.error()
        if io_dev is None or getattr(err, "name", str(err)) != "NoError":
            sink.stop()
            raise RuntimeError(f"QAudioSink failed to open '{dev.description()}': {err}")

        frame_bytes = max(1, chunk.channels * chunk.sample_width)
        block_size = max(frame_bytes, int(chunk.sample_rate * 0.02) * frame_bytes)
        all_pcm = chunk.pcm_data
        total = len(all_pcm)
        offset = 0
        started_notified = False
        interrupted = False
        bytes_per_sec = max(1, chunk.sample_rate * frame_bytes)
        blocks_emitted = 0

        try:
            while offset < total and not self._stop_event.is_set():
                block_bytes = all_pcm[offset : offset + block_size]
                written = 0
                while written < len(block_bytes) and not self._stop_event.is_set():
                    cur_err = sink.error()
                    if getattr(cur_err, "name", str(cur_err)) != "NoError":
                        raise RuntimeError(f"QAudioSink playback error: {cur_err}")
                    w = int(io_dev.write(block_bytes[written:]))
                    if w < 0:
                        raise RuntimeError(f"QAudioSink write failed: {sink.error()}")
                    if w > 0:
                        written += w
                        if not started_notified:
                            started_notified = True
                            on_started(True)
                    else:
                        time.sleep(0.01)

                if self._stop_event.is_set():
                    interrupted = True
                    break

                arr = np.frombuffer(block_bytes, dtype=np.int16)
                self.current_rms_amplitude = self.compute_block_amplitude(arr)
                offset += len(block_bytes)
                self.playback_position_sec = offset / float(bytes_per_sec)
                blocks_emitted += 1

                if blocks_emitted % 2 == 0:
                    payload = {
                        "chunk_id": chunk.chunk_id,
                        "position_sec": round(self.playback_position_sec, 3),
                        "duration_sec": round(chunk.duration_sec, 3),
                        "amplitude": round(self.current_rms_amplitude, 3),
                    }
                    voice_event_bus.emit(VoiceEventType.AUDIO_PLAYBACK_PROGRESS, payload)
                    self._notify({"event": "progress", **payload})

            if not interrupted and started_notified:
                drain_deadline = time.monotonic() + min(1.5, (total / bytes_per_sec) + 0.15)
                while time.monotonic() < drain_deadline:
                    if self._stop_event.is_set():
                        interrupted = True
                        break
                    if sink.state() == QAudio.State.IdleState:
                        break
                    time.sleep(0.015)
        finally:
            if interrupted:
                sink.reset()
            else:
                sink.stop()
            self.current_rms_amplitude = 0.0
            self.playback_end_time = time.time()

    def _play_sounddevice_streaming(
        self,
        chunk: AudioChunk,
        on_started: Optional[Callable[[bool], None]] = None,
    ):
        raw_int16 = np.frombuffer(chunk.pcm_data, dtype=np.int16)
        if chunk.channels > 1:
            raw_int16 = raw_int16.reshape(-1, chunk.channels)

        total_frames = len(raw_int16)
        frames_played = 0
        block_size = int(chunk.sample_rate * 0.02)  # 20ms block

        stream = sd.OutputStream(
            samplerate=chunk.sample_rate,
            channels=chunk.channels,
            dtype="int16",
            blocksize=block_size,
        )

        with stream:
            if on_started:
                on_started(True)
            while frames_played < total_frames and not self._stop_event.is_set():
                end_frame = min(frames_played + block_size, total_frames)
                block = raw_int16[frames_played:end_frame]
                stream.write(block)

                float_block = block.astype(np.float32) / 32768.0
                rms = float(np.sqrt(np.mean(float_block**2))) if len(float_block) > 0 else 0.0
                self.current_rms_amplitude = min(1.0, max(0.0, rms * 3.8))
                frames_played = end_frame
                self.playback_position_sec = frames_played / float(chunk.sample_rate)

                if (frames_played % (block_size * 2)) == 0:
                    payload = {
                        "chunk_id": chunk.chunk_id,
                        "position_sec": round(self.playback_position_sec, 3),
                        "duration_sec": round(chunk.duration_sec, 3),
                        "amplitude": round(self.current_rms_amplitude, 3),
                    }
                    voice_event_bus.emit(VoiceEventType.AUDIO_PLAYBACK_PROGRESS, payload)
                    self._notify({"event": "progress", **payload})

            if not self._stop_event.is_set():
                time.sleep(0.08)

        self.current_rms_amplitude = 0.0
        self.playback_end_time = time.time()

    def _play_winsound_fallback(
        self,
        chunk: AudioChunk,
        on_started: Optional[Callable[[bool], None]] = None,
    ):
        if not HAS_WINSOUND:
            raise RuntimeError("winsound is not available.")

        wav_io = io.BytesIO()
        with wave.open(wav_io, "wb") as wf:
            wf.setnchannels(chunk.channels)
            wf.setsampwidth(chunk.sample_width)
            wf.setframerate(chunk.sample_rate)
            wf.writeframes(chunk.pcm_data)
        wav_bytes = wav_io.getvalue()

        tmp_path = ""
        try:
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
                tmp_path = tmp.name
                tmp.write(wav_bytes)
            winsound.PlaySound(tmp_path, winsound.SND_FILENAME | winsound.SND_ASYNC)
            if on_started:
                on_started(False)

            deadline = time.monotonic() + max(0.05, chunk.duration_sec + 0.05)
            while time.monotonic() < deadline:
                if self._stop_event.is_set():
                    winsound.PlaySound(None, 0)
                    break
                time.sleep(0.02)
        except Exception:
            winsound.PlaySound(None, 0)
            raise
        finally:
            if tmp_path:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
            self.current_rms_amplitude = 0.0
            self.playback_end_time = time.time()

    def shutdown(self, timeout: float = 2.0):
        """Stop active playback and join the background worker cleanly."""
        self.interrupt()
        self._stop_event.set()
        if self._playback_thread is not None and self._playback_thread.is_alive():
            self._playback_thread.join(timeout=timeout)


# Global singleton instance
audio_playback_manager = AudioPlaybackManager()
