"""
SPIDY Voice — Real Windows Hardware Audio Capture, VAD & STT Layer

Features:
- Authoritative Windows microphone lifecycle management (startup test, stream verification)
- Non-blocking continuous Voice Activity Detection (VAD) with RMS energy thresholding
- Speech segment aggregation and silence debouncing
- Speech-to-text transcription via SpeechRecognition
- Comprehensive audio subsystem diagnostics (Microphone, Speaker, STT, Stream Health)
- Deterministic microphone reinitialization mechanism
- Thread-safe non-blocking audio capture integrated with asyncio
"""

import asyncio
import collections
from enum import Enum
import io
import math
import os
import queue
import re
import struct
import threading
import time
import wave
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

import numpy as np


class SpeechState(str, Enum):
    """Explicit voice interaction state machine representing speech session lifecycle."""
    IDLE = "IDLE"
    LISTENING = "LISTENING"
    SPEECH_DETECTED = "SPEECH_DETECTED"
    SPEECH_CONTINUING = "SPEECH_CONTINUING"
    ENDPOINT_CANDIDATE = "ENDPOINT_CANDIDATE"
    TRANSCRIBING = "TRANSCRIBING"
    UNDERSTANDING = "UNDERSTANDING"
    EXECUTING = "EXECUTING"
    SPEAKING = "SPEAKING"
    WAITING_FOR_USER = "WAITING_FOR_USER"
    ERROR = "ERROR"
    BACK_TO_LISTENING = "BACK_TO_LISTENING"


CONTINUATION_TRAILING_WORDS = {
    "and", "then", "or", "also", "plus", "with", "but", "so", "because",
    "to", "for", "if", "when", "while", "as", "about", "into", "onto",
    "can", "could", "would", "please", "open", "launch", "start",
    "search", "find", "check", "tell", "show", "give", "write",
    "the", "a", "an", "this", "that", "my", "your", "by", "of", "from",
    "in", "on", "at", "like", "how", "what", "where", "which",
}

try:
    import sounddevice as sd
    HAS_SOUNDDEVICE = True
except ImportError:
    HAS_SOUNDDEVICE = False

try:
    import speech_recognition as sr
    HAS_SPEECH_RECOGNITION = True
except ImportError:
    HAS_SPEECH_RECOGNITION = False


def get_audio_devices() -> Dict[str, Any]:
    """Enumerate and query available audio input and output devices."""
    if not HAS_SOUNDDEVICE:
        return {"available": False, "error": "sounddevice library is not installed"}

    try:
        devices = sd.query_devices()
        default_in, default_out = sd.default.device
        input_devs = []
        output_devs = []

        for idx, d in enumerate(devices):
            d_info = {
                "index": idx,
                "name": d.get("name", ""),
                "hostapi": d.get("hostapi", 0),
                "channels": d.get("max_input_channels", 0) or d.get("max_output_channels", 0),
                "sample_rate": d.get("default_samplerate", 16000),
            }
            if d.get("max_input_channels", 0) > 0:
                d_info["is_default"] = (idx == default_in)
                input_devs.append(d_info)
            if d.get("max_output_channels", 0) > 0:
                d_info["is_default"] = (idx == default_out)
                output_devs.append(d_info)

        return {
            "available": True,
            "inputs": input_devs,
            "outputs": output_devs,
            "default_input": default_in,
            "default_output": default_out,
        }
    except Exception as exc:
        return {"available": False, "error": str(exc)}


def get_microphone_info() -> Dict[str, Any]:
    """Retrieve details about the default system microphone."""
    if not HAS_SOUNDDEVICE:
        return {"available": False, "error": "sounddevice not available"}

    try:
        dev = sd.query_devices(kind="input")
        return {
            "available": True,
            "name": dev.get("name", "Default Microphone"),
            "channels": dev.get("max_input_channels", 1),
            "sample_rate": int(dev.get("default_samplerate", 16000)),
        }
    except Exception as exc:
        return {"available": False, "error": str(exc)}


def diagnose_audio_system() -> Dict[str, Any]:
    """Comprehensive diagnostic health check of microphone, speaker, STT, and TTS subsystems."""
    mic_info = get_microphone_info()

    # Check speakers
    speaker_info = {"available": False}
    if HAS_SOUNDDEVICE:
        try:
            spk = sd.query_devices(kind="output")
            speaker_info = {
                "available": True,
                "name": spk.get("name", "Default Speaker"),
                "sample_rate": int(spk.get("default_samplerate", 44100)),
            }
        except Exception as exc:
            speaker_info["error"] = str(exc)

    return {
        "status": "healthy" if (mic_info.get("available") and speaker_info.get("available")) else "degraded",
        "microphone": mic_info,
        "speaker": speaker_info,
        "stt_engine": {
            "available": HAS_SPEECH_RECOGNITION,
            "engine": "SpeechRecognition (Google Cloud / Sphinx ready)" if HAS_SPEECH_RECOGNITION else "missing",
        },
        "sounddevice": HAS_SOUNDDEVICE,
        "numpy": True,
        "timestamp": time.time(),
    }


def calculate_rms(audio_chunk: Any) -> float:
    """Calculate the Root Mean Square (RMS) energy level of an audio chunk.
    Safely handles 1D arrays, 2D multichannel arrays (e.g. from sounddevice),
    bytes/bytearrays, empty collections, and non-finite values (NaN/inf).
    """
    if audio_chunk is None:
        return 0.0
    if isinstance(audio_chunk, (bytes, bytearray)):
        if len(audio_chunk) < 2:
            return 0.0
        arr = np.frombuffer(audio_chunk, dtype=np.int16)
    elif isinstance(audio_chunk, np.ndarray):
        arr = audio_chunk.squeeze()
        if arr.ndim > 1:
            arr = arr[:, 0] if arr.shape[1] > 0 else arr.flatten()
    else:
        try:
            arr = np.asarray(audio_chunk, dtype=np.int16).squeeze()
            if arr.ndim > 1:
                arr = arr.flatten()
        except Exception:
            return 0.0

    if arr.size == 0:
        return 0.0

    data = arr.astype(np.float32) / 32768.0 if arr.dtype == np.int16 else arr.astype(np.float32)
    if not np.all(np.isfinite(data)):
        data = np.nan_to_num(data, nan=0.0, posinf=1.0, neginf=-1.0)

    if data.size == 0:
        return 0.0

    mean_sq = float(np.mean(data**2))
    if mean_sq <= 0.0 or not math.isfinite(mean_sq):
        return 0.0
    return float(np.sqrt(mean_sq))


def analyze_chunk_spectrum(arr_i16: Any, sample_rate: int = 16000) -> Dict[str, Any]:
    """Fast spectral analysis for real-time speech vs non-speech discrimination.
    Robustly flattens multi-dimensional inputs (e.g. (800, 1) sounddevice buffers)
    to a 1D time-domain array, eliminating array-dimension indexing mismatches
    and avoiding empty-slice warnings.
    """
    default_res = {
        "voice_band_ratio": 1.0,
        "zcr": 0.0,
        "rumble_ratio": 0.0,
        "high_ratio": 0.0,
        "spectral_flatness": 0.0,
        "harmonicity": 0.0,
        "is_speech_like": True,
    }
    if arr_i16 is None:
        return default_res

    if isinstance(arr_i16, (bytes, bytearray)):
        if len(arr_i16) < 128:
            return default_res
        data = np.frombuffer(arr_i16, dtype=np.int16).astype(np.float32) / 32768.0
    elif isinstance(arr_i16, np.ndarray):
        flat = arr_i16.squeeze()
        if flat.ndim == 0:
            return default_res
        if flat.ndim > 1:
            flat = flat[:, 0] if flat.shape[1] > 0 else flat.flatten()
        data = flat.astype(np.float32) / 32768.0 if flat.dtype == np.int16 else flat.astype(np.float32)
    else:
        try:
            arr = np.asarray(arr_i16, dtype=np.float32).squeeze()
            if arr.ndim == 0 or arr.ndim > 1:
                arr = arr.flatten()
            data = arr
        except Exception:
            return default_res

    # Ensure strictly 1D and sufficient samples for FFT
    if data.ndim != 1:
        data = data.flatten()

    if data.size < 64:
        return default_res

    # Guard against NaN/inf
    if not np.all(np.isfinite(data)):
        data = np.nan_to_num(data, nan=0.0, posinf=1.0, neginf=-1.0)

    # 1D Zero-Crossing Rate along axis 0
    diffs = np.diff(np.sign(data))
    zcr = float(np.mean(np.abs(diffs) > 0)) if diffs.size > 0 else 0.0

    n = len(data)
    fft_mag = np.abs(np.fft.rfft(data))
    freqs = np.fft.rfftfreq(n, 1.0 / float(sample_rate or 16000))
    total_energy = float(np.sum(fft_mag**2)) + 1e-12

    low_rumble = (freqs <= 125.0)
    voice_band = (freqs >= 150.0) & (freqs <= 3800.0)
    high_freq = (freqs > 4000.0)

    rumble_ratio = float(np.sum(fft_mag[low_rumble]**2)) / total_energy
    voice_ratio = float(np.sum(fft_mag[voice_band]**2)) / total_energy
    high_ratio = float(np.sum(fft_mag[high_freq]**2)) / total_energy

    # Clamp ratios to valid [0.0, 1.0] interval
    rumble_ratio = max(0.0, min(1.0, rumble_ratio))
    voice_ratio = max(0.0, min(1.0, voice_ratio))
    high_ratio = max(0.0, min(1.0, high_ratio))
    zcr = max(0.0, min(1.0, zcr))

    # 1. Spectral Flatness (Wiener entropy) - feature only, not an unconditional rejection rule
    power_spec = (fft_mag**2) + 1e-12
    log_power = np.log(power_spec)
    geom_mean = float(np.exp(np.mean(log_power)))
    arith_mean = float(np.mean(power_spec))
    spectral_flatness = float(geom_mean / (arith_mean + 1e-12))
    spectral_flatness = max(0.0, min(1.0, spectral_flatness))

    # 2. Harmonic Pitch Periodicity via Pearson-Normalized Autocorrelation
    # Human voice pitch F0 in [75 Hz, 360 Hz]. At sr=16kHz, lag is [44, 213] samples.
    harmonicity = 0.0
    if n >= 256:
        data_dm = data - np.mean(data)
        lag_min = max(20, int(sample_rate / 380.0))
        lag_max = min(n // 2, int(sample_rate / 75.0))
        if lag_max > lag_min:
            corrs = []
            for lag in range(lag_min, lag_max + 1, 2):
                x1 = data_dm[:-lag]
                x2 = data_dm[lag:]
                denom = math.sqrt(float(np.sum(x1**2)) * float(np.sum(x2**2))) + 1e-9
                c = float(np.sum(x1 * x2)) / denom
                corrs.append(c)
            if corrs:
                harmonicity = max(0.0, min(1.0, max(corrs)))

    # Multi-feature speech discrimination:
    # Voiced speech: harmonic pitch peak (>= 0.18) with reasonable voice band ratio (>= 0.15) and low rumble (< 0.75)
    # Unvoiced speech & whisper: voice band ratio (>= 0.15), natural ZCR (0.04 to 0.48), low rumble (< 0.50), non-flat (< 0.55)
    # Rejection criteria:
    # - Pure mechanical desk bump / electrical hum: rumble >= 85%
    # - Pure high-frequency squeal: high_freq >= 80% and voice_band < 15%
    # - Pure sharp clicks / harsh transients: ZCR >= 0.50 with negligible voice/harmonicity
    # - Pure broadband flat noise (white/pink noise): high flatness (> 0.50), near-zero harmonicity (< 0.05), high freq spread dominant over voice band
    is_pure_flat_noise = bool(
        (spectral_flatness > 0.50 and harmonicity < 0.05 and high_ratio >= voice_ratio and high_ratio >= 0.45)
        or (spectral_flatness > 0.75 and harmonicity < 0.12 and voice_ratio < 0.25)
    )
    is_pure_rumble = bool(rumble_ratio >= 0.85)
    is_pure_hiss = bool(high_ratio >= 0.80 and voice_ratio < 0.15)
    is_sharp_click = bool(zcr >= 0.50 and harmonicity < 0.05 and voice_ratio < 0.25)

    has_voiced_evidence = bool(harmonicity >= 0.20 and voice_ratio >= 0.18 and rumble_ratio < 0.60)
    has_unvoiced_evidence = bool(voice_ratio >= 0.20 and 0.01 <= zcr <= 0.65 and rumble_ratio < 0.35 and spectral_flatness < 0.65)
    has_spectral_evidence = has_voiced_evidence or has_unvoiced_evidence

    # Empty/flat chunk check
    has_signal = bool(total_energy > 1e-9 and np.any(np.abs(data) > 1e-5))

    is_speech_like = bool(
        has_signal
        and not (is_pure_flat_noise or is_pure_rumble or is_pure_hiss or is_sharp_click)
        and has_spectral_evidence
    )

    rejection_reason = None
    if not has_signal:
        rejection_reason = "no_signal"
    elif is_pure_rumble:
        rejection_reason = "pure_rumble"
    elif is_pure_hiss:
        rejection_reason = "pure_hiss"
    elif is_sharp_click:
        rejection_reason = "sharp_click"
    elif is_pure_flat_noise:
        rejection_reason = "pure_flat_noise"
    elif not has_spectral_evidence:
        rejection_reason = "insufficient_harmonicity_or_unvoiced"

    return {
        "voice_band_ratio": voice_ratio,
        "rumble_ratio": rumble_ratio,
        "high_ratio": high_ratio,
        "zcr": zcr,
        "spectral_flatness": spectral_flatness,
        "harmonicity": harmonicity,
        "is_speech_like": is_speech_like,
        "rejection_reason": rejection_reason,
    }


class AudioRecorder:
    """Synchronous audio recorder with energy-based VAD."""

    def __init__(
        self,
        sample_rate: int = 16000,
        channels: int = 1,
        chunk_duration_ms: int = 50,
        silence_timeout_sec: float = 0.8,
        min_speech_duration_sec: float = 0.3,
        energy_threshold: float = 0.015,
        device_index: Optional[int] = None,
    ):
        self.sample_rate = sample_rate
        self.channels = channels
        self.chunk_size = int(sample_rate * (chunk_duration_ms / 1000.0))
        self.silence_timeout_sec = silence_timeout_sec
        self.min_speech_duration_sec = min_speech_duration_sec
        self.energy_threshold = energy_threshold
        self.device_index = device_index

    def record_until_silence(
        self,
        max_duration_sec: float = 15.0,
        stop_event: Optional[asyncio.Event] = None,
    ) -> Optional[bytes]:
        """Record audio until speech is followed by silence or max_duration is reached."""
        if not HAS_SOUNDDEVICE:
            return None

        recorded_chunks = []
        is_speaking = False
        silence_start_time = None
        speech_start_time = None
        start_time = time.time()

        try:
            with sd.InputStream(
                samplerate=self.sample_rate,
                channels=self.channels,
                dtype="int16",
                blocksize=self.chunk_size,
                device=self.device_index,
            ) as stream:
                while True:
                    if stop_event and stop_event.is_set():
                        break

                    now = time.time()
                    if (now - start_time) > max_duration_sec:
                        break

                    data, _ = stream.read(self.chunk_size)
                    rms = calculate_rms(data)

                    if rms > self.energy_threshold:
                        if not is_speaking:
                            is_speaking = True
                            speech_start_time = now
                        silence_start_time = None
                        recorded_chunks.append(data.tobytes())
                    else:
                        if is_speaking:
                            recorded_chunks.append(data.tobytes())
                            if silence_start_time is None:
                                silence_start_time = now
                            elif (now - silence_start_time) >= self.silence_timeout_sec:
                                # Silence threshold satisfied; speech ended
                                break
                        else:
                            # Keep sliding ring buffer of recent ambient audio (last 3 chunks)
                            recorded_chunks.append(data.tobytes())
                            if len(recorded_chunks) > 4:
                                recorded_chunks.pop(0)

                # Validate minimum speech duration
                if is_speaking and speech_start_time:
                    total_speech = now - speech_start_time
                    if total_speech < self.min_speech_duration_sec:
                        return None
                elif not is_speaking:
                    return None

                # Package raw PCM into WAV format
                raw_pcm = b"".join(recorded_chunks)
                wav_io = io.BytesIO()
                with wave.open(wav_io, "wb") as wf:
                    wf.setnchannels(self.channels)
                    wf.setsampwidth(2)  # 16-bit
                    wf.setframerate(self.sample_rate)
                    wf.writeframes(raw_pcm)

                return wav_io.getvalue()
        except Exception as exc:
            print(f"  [spidy:audio] Recording error: {exc}", flush=True)
            return None


_cached_groq_stt_client: Optional[Any] = None
_cached_groq_stt_key: Optional[str] = None
_groq_client_lock = threading.Lock()


def get_groq_stt_client(api_key: str) -> Any:
    """Return a thread-safe persistent OpenAI client for Groq Whisper transcription."""
    global _cached_groq_stt_client, _cached_groq_stt_key
    with _groq_client_lock:
        if _cached_groq_stt_client is None or _cached_groq_stt_key != api_key:
            from openai import OpenAI
            _cached_groq_stt_client = OpenAI(
                api_key=api_key,
                base_url="https://api.groq.com/openai/v1",
                timeout=6.0,
                max_retries=1,
            )
            _cached_groq_stt_key = api_key
        return _cached_groq_stt_client


def transcribe_wav_bytes_with_meta(wav_bytes: bytes, utterance_id: str = "") -> Tuple[Optional[str], Dict[str, Any]]:
    """Transcribe in-memory WAV audio bytes returning both transcript and confidence metadata.
    1. Primary: Groq Whisper Turbo (reusing connection pool) -> fast (<250ms) & high accuracy
    2. Secondary: Google Speech Recognition (offline-ready / no key required) -> resilient fallback
    """
    if not wav_bytes:
        return None, {}

    duration_sec = 0.0
    try:
        with io.BytesIO(wav_bytes) as bio:
            with wave.open(bio, "rb") as wf:
                duration_sec = wf.getnframes() / float(wf.getframerate())
    except Exception:
        pass

    groq_key = (os.environ.get("GROQ_API_KEY") or "").strip()
    if not groq_key or groq_key.startswith("YOUR_"):
        try:
            from llm_provider import load_secret_from_parent_env
            groq_key = (load_secret_from_parent_env("GROQ_API_KEY") or "").strip()
        except Exception:
            pass

    if groq_key and not groq_key.startswith("YOUR_"):
        t0 = time.perf_counter()
        try:
            print(f"  [spidy:stt:start] STT START (id={utterance_id}, engine=Groq-Whisper-Turbo, duration={duration_sec:.2f}s, bytes={len(wav_bytes)})", flush=True)
            client = get_groq_stt_client(groq_key)
            res = client.audio.transcriptions.create(
                model="whisper-large-v3-turbo",
                file=("speech.wav", wav_bytes, "audio/wav"),
                language="en",
                temperature=0.0,
                response_format="verbose_json",
                prompt="SPIDY desktop assistant voice commands and interaction.",
            )
            transcript = (getattr(res, "text", "") or "").strip()
            elapsed_ms = (time.perf_counter() - t0) * 1000

            # Inspect segment confidence metadata for hallucination detection
            is_hallucination = False
            avg_logprob = None
            no_speech_prob = None
            compression_ratio = None
            if hasattr(res, "segments") and res.segments:
                seg_logprobs = [getattr(s, "avg_logprob", None) for s in res.segments if getattr(s, "avg_logprob", None) is not None]
                seg_no_speech = [getattr(s, "no_speech_prob", None) for s in res.segments if getattr(s, "no_speech_prob", None) is not None]
                seg_compression = [getattr(s, "compression_ratio", None) for s in res.segments if getattr(s, "compression_ratio", None) is not None]
                if seg_logprobs:
                    avg_logprob = sum(seg_logprobs) / len(seg_logprobs)
                if seg_no_speech:
                    no_speech_prob = max(seg_no_speech)
                if seg_compression:
                    compression_ratio = max(seg_compression)

                # Flag low-confidence hallucinations on silence/non-speech
                # Evaluated jointly: only flag if no_speech_prob is high AND logprob indicates low model confidence
                if no_speech_prob is not None and no_speech_prob > 0.45 and (avg_logprob is None or avg_logprob < -0.85):
                    is_hallucination = True
                elif avg_logprob is not None and avg_logprob < -1.15:
                    is_hallucination = True
                elif compression_ratio is not None and compression_ratio > 2.4:
                    is_hallucination = True

            meta = {
                "stt_engine": "Groq-Whisper-Turbo",
                "no_speech_prob": no_speech_prob,
                "avg_logprob": avg_logprob,
                "compression_ratio": compression_ratio,
                "stt_latency_ms": elapsed_ms,
            }

            if is_hallucination:
                print(f"  [spidy:stt:gate] REJECTED_LOW_CONFIDENCE (id={utterance_id}, latency={elapsed_ms:.1f}ms, no_speech_prob={no_speech_prob}, avg_logprob={avg_logprob}): \"{transcript}\"", flush=True)
                return None, meta

            if transcript:
                meta_info = f", no_speech_prob={no_speech_prob:.2f}" if no_speech_prob is not None else ""
                print(f"  [spidy:stt:result] STT RESULT (id={utterance_id}, latency={elapsed_ms:.1f}ms{meta_info}): \"{transcript}\"", flush=True)
                return transcript, meta
            else:
                print(f"  [spidy:stt:result] STT EMPTY RESULT (id={utterance_id}, latency={elapsed_ms:.1f}ms)", flush=True)
                return None, meta
        except Exception as groq_err:
            print(f"  [spidy:stt] Groq Whisper notice ({groq_err}), attempting Google STT fallback...", flush=True)

    # 2. Google Speech Recognition fallback
    if HAS_SPEECH_RECOGNITION:
        t0 = time.perf_counter()
        try:
            print(f"  [spidy:stt:start] STT START (id={utterance_id}, engine=Google-Speech-Recognition, duration={duration_sec:.2f}s, bytes={len(wav_bytes)})", flush=True)
            recognizer = sr.Recognizer()
            wav_io = io.BytesIO(wav_bytes)
            with sr.AudioFile(wav_io) as source:
                audio = recognizer.record(source)

            transcript = recognizer.recognize_google(audio)
            elapsed_ms = (time.perf_counter() - t0) * 1000
            meta = {
                "stt_engine": "Google-Speech-Recognition",
                "stt_latency_ms": elapsed_ms,
            }
            if transcript and transcript.strip():
                clean_t = transcript.strip()
                print(f"  [spidy:stt:result] STT RESULT (id={utterance_id}, latency={elapsed_ms:.1f}ms): \"{clean_t}\"", flush=True)
                return clean_t, meta
            else:
                print(f"  [spidy:stt:result] STT EMPTY RESULT (id={utterance_id}, latency={elapsed_ms:.1f}ms)", flush=True)
                return None, meta
        except sr.UnknownValueError:
            print(f"  [spidy:stt:result] STT EMPTY RESULT (id={utterance_id}, audio was not intelligible)", flush=True)
            return None, {"stt_engine": "Google-Speech-Recognition", "error": "unintelligible"}
        except Exception as exc:
            print(f"  [spidy:stt:error] STT ERROR (id={utterance_id}): {exc}", flush=True)
            return None, {"stt_engine": "Google-Speech-Recognition", "error": str(exc)}

    return None, {}


_last_stt_metadata: Dict[str, Any] = {}


def transcribe_wav_bytes(wav_bytes: bytes) -> Optional[str]:
    """Transcribe in-memory WAV audio bytes returning transcript text."""
    global _last_stt_metadata
    text, meta = transcribe_wav_bytes_with_meta(wav_bytes)
    _last_stt_metadata = meta or {}
    return text


class AudioCaptureManager:
    """Authoritative Windows hardware audio capture and persistent VAD manager.

    Maintains a single, persistent PortAudio input stream open continuously
    throughout the application lifetime. Feeds incoming frames to an independent
    threaded VAD worker, supports speech suppression (echo protection during TTS),
    debounces transcripts, and executes bounded reconnects upon device interruption.
    """

    STATE_IDLE = SpeechState.IDLE.value
    STATE_LISTENING = SpeechState.LISTENING.value
    STATE_SPEECH_DETECTED = SpeechState.SPEECH_DETECTED.value
    STATE_SPEECH_CONTINUING = SpeechState.SPEECH_CONTINUING.value
    STATE_ENDPOINT_CANDIDATE = SpeechState.ENDPOINT_CANDIDATE.value
    STATE_TRANSCRIBING = SpeechState.TRANSCRIBING.value
    STATE_UNDERSTANDING = SpeechState.UNDERSTANDING.value
    STATE_EXECUTING = SpeechState.EXECUTING.value
    STATE_SPEAKING = SpeechState.SPEAKING.value
    STATE_WAITING_FOR_USER = SpeechState.WAITING_FOR_USER.value
    STATE_BACK_TO_LISTENING = SpeechState.BACK_TO_LISTENING.value
    STATE_PROCESSING = "PROCESSING"
    STATE_INITIALIZING = "AUDIO_INITIALIZING"
    STATE_READY = "AUDIO_READY"
    STATE_ERROR = "AUDIO_ERROR"
    STATE_RECONNECTING = "AUDIO_RECONNECTING"

    def __init__(
        self,
        sample_rate: int = 16000,
        channels: int = 1,
        chunk_duration_ms: int = 50,
        silence_timeout_sec: float = 1.05,
        continuation_timeout_sec: float = 1.70,
        min_speech_duration_sec: float = 0.3,
        energy_threshold: float = 0.005,
        device_index: Optional[int] = None,
    ):
        self.sample_rate = sample_rate
        self.channels = channels
        self.chunk_duration_ms = chunk_duration_ms
        self.chunk_size = int(sample_rate * (chunk_duration_ms / 1000.0))
        self.silence_timeout_sec = silence_timeout_sec
        self.continuation_timeout_sec = continuation_timeout_sec
        self.min_speech_duration_sec = min_speech_duration_sec
        self.energy_threshold = energy_threshold
        self.ambient_rms: float = 0.0005
        self.device_index = device_index

        # Lifecycle state & Voice interaction state machine
        self.state: str = self.STATE_INITIALIZING
        self.speech_state: SpeechState = SpeechState.IDLE
        self.device_name: str = ""
        self.frames_received: int = 0
        self.last_frame_time: float = 0.0
        self.last_rms: float = 0.0
        self.error_message: Optional[str] = None
        self.last_speech_time: float = 0.0
        self.last_speech_duration: float = 0.0
        self.last_transcript: str = ""
        self.last_transcript_time: float = 0.0

        # Echo suppression flag (True during TTS playback)
        self.suppress_listening: bool = False
        self.allow_acoustic_barge_in: bool = True
        self._speech_reset_requested: bool = False
        self._last_suppression_release_time: float = 0.0
        self._barge_in_cb: Optional[Callable[[], Any]] = None
        self._barge_in_counter: int = 0
        self._barge_in_requested: bool = False

        # Persistent stream & queue
        self._stream: Optional[sd.InputStream] = None
        self._audio_queue: queue.Queue = queue.Queue(maxsize=30)
        self._vad_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._async_loop: Optional[asyncio.AbstractEventLoop] = None
        import concurrent.futures
        self._stt_executor = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="SpidySTTWorker")
        self._transcript_lock = threading.Lock()
        self._recent_transcripts: collections.deque = collections.deque(maxlen=16)

        # Callbacks
        self._on_speech_detected: Optional[Callable[[str], Any]] = None
        self._on_state_change: Optional[Callable[[str], Any]] = None

        # Structured VAD diagnostic counters
        self.vad_rejection_counts: Dict[str, int] = {
            "pure_flat_noise": 0,
            "pure_rumble": 0,
            "pure_hiss": 0,
            "sharp_click": 0,
            "insufficient_harmonicity_or_unvoiced": 0,
            "transient_too_short": 0,
            "density_too_low": 0,
        }

        # Reconnect state
        self._reconnect_attempts: int = 0
        self._max_reconnect_attempts: int = 4

        # Backwards compatible recorder helper
        self._recorder = AudioRecorder(
            sample_rate=self.sample_rate,
            channels=self.channels,
            chunk_duration_ms=self.chunk_duration_ms,
            silence_timeout_sec=self.silence_timeout_sec,
            min_speech_duration_sec=self.min_speech_duration_sec,
            energy_threshold=self.energy_threshold,
            device_index=self.device_index,
        )

    def initialize(self) -> bool:
        """Initialize audio subsystem and verify live microphone frames arriving safely."""
        if not HAS_SOUNDDEVICE:
            self.state = self.STATE_ERROR
            self.error_message = "sounddevice library is not installed"
            print(f"[spidy:audio:init] Initialization failed: {self.error_message}", flush=True)
            return False

        try:
            # 1. Query input device
            dev_info = sd.query_devices(kind="input")
            self.device_name = dev_info.get("name", "Default Microphone")

            # 2. Test reading frames to verify physical microphone stream safely
            test_chunk = int(self.sample_rate * (self.chunk_duration_ms / 1000.0))
            total_frames = 0
            max_rms = 0.0
            has_nonzero_signal = False
            with sd.InputStream(
                samplerate=self.sample_rate,
                channels=self.channels,
                dtype="int16",
                blocksize=test_chunk,
                device=self.device_index,
            ) as stream:
                for _ in range(3):
                    data, overflow = stream.read(test_chunk)
                    total_frames += len(data)
                    arr = np.frombuffer(data, dtype=np.int16) if isinstance(data, (bytes, bytearray)) else np.asarray(data, dtype=np.int16)
                    if np.any(arr != 0):
                        has_nonzero_signal = True
                    c_rms = calculate_rms(data)
                    if c_rms > max_rms:
                        max_rms = c_rms
                self.frames_received += total_frames
                self.last_rms = max_rms
                self.last_frame_time = time.time()

            self.state = self.STATE_READY
            self.error_message = None
            if not has_nonzero_signal:
                rms_note = "test RMS: 0.0000 (all digital zeros - microphone may be muted or offline)"
            elif max_rms > 0.0001:
                rms_note = f"test RMS: {max_rms:.4f} (signal active)"
            else:
                rms_note = f"test RMS: {max_rms:.6f} (ambient quiet, non-zero PCM verified)"
            print(f"[spidy:audio:init] Microphone '{self.device_name}' verified ready ({total_frames} frames captured, {rms_note}).", flush=True)
            return True
        except Exception as exc:
            self.state = self.STATE_ERROR
            self.error_message = str(exc)
            print(f"[spidy:audio:init] Microphone stream initialization failed: {exc}", flush=True)
            return False

    def calculate_pcm_duration(self, raw_pcm_bytes: bytes) -> float:
        """Calculate exact audio duration in seconds from raw PCM byte count, channels, and sample rate.
        For 16-bit mono @ 16 kHz: 32,000 bytes/second.
        """
        if not raw_pcm_bytes:
            return 0.0
        bytes_per_sample = 2  # 16-bit
        total_samples = len(raw_pcm_bytes) // (self.channels * bytes_per_sample)
        return total_samples / float(self.sample_rate)

    def is_ready(self) -> bool:
        return self.state in (self.STATE_READY, self.STATE_LISTENING, self.STATE_SPEECH_DETECTED, self.STATE_PROCESSING, self.STATE_SPEAKING, "ready", "listening", "transcribing")

    def is_listening(self) -> bool:
        return self.state in (self.STATE_LISTENING, self.STATE_SPEECH_DETECTED, self.STATE_PROCESSING, "listening", "transcribing") and bool(self._stream and self._stream.active)

    def _audio_stream_callback(self, indata, frames, time_info, status):
        """High-priority PortAudio input stream callback."""
        if status:
            pass
        self.frames_received += frames
        now = time.time()
        self.last_frame_time = now

        # Echo suppression: do not enqueue incoming audio while TTS playback is active
        # or during the post-playback tail cooldown (0.50s) to prevent acoustic speaker feedback.
        POST_TTS_COOLDOWN_SEC = 0.50
        in_release_cooldown = (now - self._last_suppression_release_time) < POST_TTS_COOLDOWN_SEC
        if self.suppress_listening or in_release_cooldown:
            if self.suppress_listening and self.allow_acoustic_barge_in:
                rms = calculate_rms(indata)
                threshold = max(0.055, self.ambient_rms * 8.0)
                if rms > threshold:
                    self._barge_in_counter += 1
                    if self._barge_in_counter >= 6:
                        self._barge_in_counter = 0
                        self._barge_in_requested = True
                else:
                    self._barge_in_counter = max(0, self._barge_in_counter - 1)
            return

        try:
            if self._audio_queue.full():
                try:
                    self._audio_queue.get_nowait()
                except queue.Empty:
                    pass
            if hasattr(indata, "ndim") and indata.ndim > 1:
                chunk_data = indata[:, 0].copy()
            elif hasattr(indata, "copy"):
                chunk_data = indata.copy()
            else:
                chunk_data = bytes(indata)
            self._audio_queue.put_nowait(chunk_data)
        except Exception:
            pass

    def set_barge_in_callback(self, cb: Optional[Callable[[], Any]]):
        """Register a callback invoked immediately when firm user interruption is detected during playback."""
        self._barge_in_cb = cb

    def flush_buffers(self):
        """Drain audio queue and reset speech segmentation buffers."""
        self._speech_reset_requested = True
        while not self._audio_queue.empty():
            try:
                self._audio_queue.get_nowait()
            except queue.Empty:
                break

    def start_listening(
        self,
        on_speech_detected: Optional[Callable[[str], Any]] = None,
        on_state_change: Optional[Callable[[str], Any]] = None,
    ) -> bool:
        """Open persistent microphone capture stream and launch threaded VAD worker."""
        self.flush_buffers()
        if on_speech_detected is not None:
            self._on_speech_detected = on_speech_detected
        if on_state_change is not None:
            self._on_state_change = on_state_change

        try:
            self._async_loop = asyncio.get_running_loop()
        except RuntimeError:
            pass

        # If persistent stream is already running, avoid restarting
        if self._stream and self._stream.active and self._vad_thread and self._vad_thread.is_alive():
            self.state = self.STATE_LISTENING
            return True

        if not HAS_SOUNDDEVICE:
            self.state = self.STATE_ERROR
            return False

        if not self.device_name:
            if not self.initialize():
                return False

        try:
            self.flush_buffers()
            self._stop_event.clear()
            self._stream = sd.InputStream(
                samplerate=self.sample_rate,
                channels=self.channels,
                dtype="int16",
                blocksize=self.chunk_size,
                device=self.device_index,
                callback=self._audio_stream_callback,
            )
            self._stream.start()

            # Start background threaded VAD worker
            self._vad_thread = threading.Thread(
                target=self._vad_worker_loop,
                name="SpidyVADWorker",
                daemon=True,
            )
            self._vad_thread.start()

            self.state = self.STATE_LISTENING
            self._notify_state(self.STATE_LISTENING)
            print(f"[spidy:audio] Persistent microphone capture started on '{self.device_name}' (sample_rate={self.sample_rate}, chunk={self.chunk_size}).", flush=True)
            return True
        except Exception as exc:
            self.state = self.STATE_ERROR
            self.error_message = str(exc)
            print(f"[spidy:audio] Failed to start persistent microphone stream: {exc}", flush=True)
            return False

    def stop_listening(self):
        """Halt continuous microphone capture and close PortAudio stream cleanly."""
        self._stop_event.set()
        if self._stream:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None

        if self._vad_thread and self._vad_thread.is_alive():
            self._vad_thread.join(timeout=1.0)
            self._vad_thread = None

        # Drain any residual frames
        while not self._audio_queue.empty():
            try:
                self._audio_queue.get_nowait()
            except queue.Empty:
                break

        self.state = self.STATE_READY
        print("[spidy:audio] Continuous microphone listening stopped cleanly.", flush=True)

    def shutdown(self):
        """Complete shutdown of audio capture, PortAudio streams, and STT executors."""
        self.stop_listening()
        try:
            if hasattr(self, "_stt_executor") and self._stt_executor:
                self._stt_executor.shutdown(wait=False, cancel_futures=True)
        except Exception:
            pass

    def set_speech_suppression(self, suppress: bool):
        """Suppress VAD speech detection during TTS playback to prevent self-output echo."""
        self.suppress_listening = suppress
        self._speech_reset_requested = True
        self._barge_in_counter = 0
        self._barge_in_requested = False

        # Drain audio queue to discard any residual frames
        while not self._audio_queue.empty():
            try:
                self._audio_queue.get_nowait()
            except queue.Empty:
                break

        if suppress:
            self.state = self.STATE_SPEAKING
            self._notify_state(self.STATE_SPEAKING)
        else:
            self._last_suppression_release_time = time.time()
            if self._stream and self._stream.active:
                self.state = self.STATE_LISTENING
                self._notify_state(self.STATE_LISTENING)
            else:
                self.state = self.STATE_READY
                self._notify_state(self.STATE_READY)

    def is_speech_suppressed(self) -> bool:
        """Query whether speech recognition is currently suppressed (e.g. during TTS)."""
        return self.suppress_listening

    def get_vad_diagnostics(self) -> Dict[str, Any]:
        """Return diagnostic metrics and rejection statistics for observability."""
        return {
            "state": self.state,
            "speech_state": self.speech_state.value if hasattr(self.speech_state, "value") else str(self.speech_state),
            "ambient_rms": self.ambient_rms,
            "last_rms": self.last_rms,
            "device_name": self.device_name,
            "rejections": dict(self.vad_rejection_counts),
        }

    def reinitialize(self) -> Dict[str, Any]:
        """Deterministic restart and reinitialization of microphone capture without server restarts."""
        print("[spidy:audio] Reinitializing microphone capture system...", flush=True)
        self.stop_listening()
        self.frames_received = 0
        self.last_frame_time = 0.0
        success = self.initialize()
        if success:
            self.start_listening(self._on_speech_detected, self._on_state_change)
        return {
            "success": success,
            "state": self.state,
            "device_name": self.device_name,
            "error": self.error_message,
        }

    def _notify_state(self, new_state: str):
        """Notify external listener or companion of audio state transition."""
        if not self._on_state_change:
            return
        try:
            if self._async_loop and self._async_loop.is_running():
                if asyncio.iscoroutinefunction(self._on_state_change):
                    asyncio.run_coroutine_threadsafe(self._on_state_change(new_state), self._async_loop)
                else:
                    self._async_loop.call_soon_threadsafe(self._on_state_change, new_state)
            else:
                self._on_state_change(new_state)
        except Exception:
            pass

    def _dispatch_speech(self, transcript: str, metadata: Optional[Dict[str, Any]] = None):
        """Dispatch recognized speech transcript and turn metadata to the agent message pipeline."""
        if not self._on_speech_detected:
            return
        meta = metadata or {}
        import inspect
        try:
            sig = inspect.signature(self._on_speech_detected)
            takes_meta = len(sig.parameters) >= 2
        except Exception:
            takes_meta = False

        try:
            if self._async_loop and self._async_loop.is_running():
                if asyncio.iscoroutinefunction(self._on_speech_detected):
                    coro = self._on_speech_detected(transcript, meta) if takes_meta else self._on_speech_detected(transcript)
                    asyncio.run_coroutine_threadsafe(coro, self._async_loop)
                else:
                    fn = (lambda: self._on_speech_detected(transcript, meta)) if takes_meta else (lambda: self._on_speech_detected(transcript))
                    self._async_loop.call_soon_threadsafe(fn)
            else:
                if takes_meta:
                    self._on_speech_detected(transcript, meta)
                else:
                    self._on_speech_detected(transcript)
        except Exception as exc:
            print(f"  [spidy:audio] Failed to dispatch speech transcript: {exc}", flush=True)

    def _process_and_dispatch_segment(self, wav_bytes: bytes, total_speech: float, utterance_id: str, vad_ms: float, active_speech_dur: float = 0.0):
        """Execute speech recognition and dispatch transcript asynchronously off the VAD frame loop."""
        self.speech_state = SpeechState.TRANSCRIBING
        self.state = self.STATE_PROCESSING
        self._notify_state(self.STATE_PROCESSING)

        t_stt_0 = time.perf_counter()
        raw_res = transcribe_wav_bytes(wav_bytes)
        if isinstance(raw_res, tuple):
            transcript, stt_meta = raw_res
        else:
            transcript = raw_res
            stt_meta = dict(_last_stt_metadata)
        stt_ms = (time.perf_counter() - t_stt_0) * 1000.0

        if transcript and transcript.strip():
            clean_text = transcript.strip()
            now_ts = time.time()
            norm_clean = re.sub(r"[^\w\s]", "", clean_text.lower()).strip()

            # Thread-safe strict deduplication: suppress identical / subset repeats within 3.5s window
            with self._transcript_lock:
                for prev_norm, prev_ts in list(self._recent_transcripts):
                    time_diff = now_ts - prev_ts
                    if 0 <= time_diff <= 3.5:
                        if norm_clean == prev_norm or (len(norm_clean) > 8 and norm_clean in prev_norm) or (len(prev_norm) > 8 and prev_norm in norm_clean):
                            print(f"  [spidy:mic:dedup] Suppressed duplicate utterance within {time_diff:.1f}s: \"{clean_text}\" (id={utterance_id})", flush=True)
                            return

                self._recent_transcripts.append((norm_clean, now_ts))
                self.last_transcript = clean_text
                self.last_transcript_time = now_ts
                self.last_speech_time = now_ts

            self.speech_state = SpeechState.UNDERSTANDING
            print(f"  [spidy:mic] Dispatching Recognized Speech ({utterance_id}): \"{clean_text}\"", flush=True)

            meta = {
                "utterance_id": utterance_id,
                "vad_ms": vad_ms,
                "stt_ms": stt_ms,
                "audio_dur_s": total_speech,
                "active_dur_s": active_speech_dur or total_speech,
                **stt_meta,
            }
            try:
                from voice_event_bus import voice_event_bus, VoiceEventType
                voice_event_bus.emit(VoiceEventType.USER_UTTERANCE_FINAL, {"text": clean_text, **meta}, utterance_id=utterance_id)
            except Exception:
                pass
            self._dispatch_speech(clean_text, meta)
        else:
            print(f"  [spidy:audio:vad] Segment ({utterance_id}) yielded no intelligible transcript.", flush=True)
            if not self.suppress_listening:
                self.speech_state = SpeechState.LISTENING
                self.state = self.STATE_LISTENING
                self._notify_state(self.STATE_LISTENING)

    def _vad_worker_loop(self):
        """Dedicated background thread continuously processing frames from the persistent audio queue."""
        pre_speech_buffer: collections.deque = collections.deque(maxlen=8)
        recorded_chunks: List[bytes] = []
        candidate_frames: List[bytes] = []
        consecutive_candidate_count: int = 0
        onset_grace_frames: int = 0
        active_speech_frames: int = 0
        hangover_frames: int = 0
        is_speaking = False
        silence_start_time = None
        speech_start_time = None
        last_continuation_log = 0.0
        consecutive_worker_errors = 0
        last_error_log_time = 0.0

        print(f"  [spidy:audio:vad] MIC ACTIVE (listening on device '{self.device_name}', sample_rate={self.sample_rate}, chunk_size={self.chunk_size})", flush=True)

        POST_TTS_TAIL_COOLDOWN_SEC = 0.50

        while not self._stop_event.is_set():
            if self._barge_in_requested:
                self._barge_in_requested = False
                print("  [spidy:audio:vad] SMART BARGE-IN: User speech interruption verified. Halting TTS immediately...", flush=True)
                if self._barge_in_cb:
                    try:
                        self._barge_in_cb()
                    except Exception:
                        pass
                self.suppress_listening = False
                self._last_suppression_release_time = 0.0
                self._speech_reset_requested = True
                self.speech_state = SpeechState.LISTENING
                self.state = self.STATE_LISTENING
                self._notify_state(self.STATE_LISTENING)
                try:
                    from reaction_engine import reaction_engine, MascotReaction
                    reaction_engine.trigger_reaction(MascotReaction.INTERRUPTED)
                except Exception:
                    pass

            now_ts = time.time()
            in_release_cooldown = (now_ts - self._last_suppression_release_time) < POST_TTS_TAIL_COOLDOWN_SEC
            if self.suppress_listening or self._speech_reset_requested or in_release_cooldown:
                self._speech_reset_requested = False
                is_speaking = False
                hangover_frames = 0
                consecutive_candidate_count = 0
                candidate_frames.clear()
                recorded_chunks.clear()
                pre_speech_buffer.clear()
                silence_start_time = None
                speech_start_time = None
                # Drain queue during post-TTS tail
                while not self._audio_queue.empty():
                    try:
                        self._audio_queue.get_nowait()
                    except queue.Empty:
                        break

            try:
                try:
                    chunk = self._audio_queue.get(timeout=0.1)
                except queue.Empty:
                    if self.suppress_listening or self._speech_reset_requested or in_release_cooldown:
                        self._speech_reset_requested = False
                        is_speaking = False
                        hangover_frames = 0
                        consecutive_candidate_count = 0
                        candidate_frames.clear()
                        recorded_chunks.clear()
                        pre_speech_buffer.clear()
                        silence_start_time = None
                        speech_start_time = None
                    # Stream liveness check
                    if self._stream and not self._stream.active and not self._stop_event.is_set():
                        self._handle_stream_failure("PortAudio stream stopped unexpectedly")
                    continue

                # Echo protection: if speech suppression active or in release cooldown, discard audio and reset speech tracking
                if self.suppress_listening or self._speech_reset_requested or in_release_cooldown:
                    self._speech_reset_requested = False
                    is_speaking = False
                    hangover_frames = 0
                    consecutive_candidate_count = 0
                    candidate_frames.clear()
                    recorded_chunks.clear()
                    pre_speech_buffer.clear()
                    silence_start_time = None
                    speech_start_time = None
                    continue

                rms = calculate_rms(chunk)
                self.last_rms = rms
                consecutive_worker_errors = 0

                c_bytes = chunk.tobytes() if hasattr(chunk, "tobytes") else (bytes(chunk) if isinstance(chunk, (bytes, bytearray)) else bytes(chunk))
                now = time.time()

                spec = analyze_chunk_spectrum(chunk, self.sample_rate)

                # Dynamic ambient noise tracking when not speaking and no candidate speech frames
                # Asymmetric and gradual adaptation: resist sudden transients or vocal harmonics
                if not is_speaking and consecutive_candidate_count == 0 and rms < 0.030:
                    is_quiet_ambient = (rms < max(0.015, self.ambient_rms * 1.4)) and (spec.get("harmonicity", 0.0) < 0.25)
                    if is_quiet_ambient:
                        if rms < self.ambient_rms:
                            # Gradual downward tracking to quiet floor
                            raw_ambient = 0.94 * self.ambient_rms + 0.06 * rms
                        else:
                            # Highly conservative upward tracking: resist learning speech/transients as noise
                            raw_ambient = 0.995 * self.ambient_rms + 0.005 * rms
                        self.ambient_rms = max(0.00005, min(0.012, raw_ambient))

                # Check if desktop media or YouTube playback is active to elevate thresholds against laptop speaker leakage
                is_media_active = False
                try:
                    from media_controller import media_controller
                    is_media_active = getattr(media_controller, "is_playing_media", False)
                except Exception:
                    pass

                # Check active conversation window state from transcript gate if available
                is_in_conversation = False
                try:
                    from transcript_gate import transcript_quality_gate
                    is_in_conversation = transcript_quality_gate.is_in_active_conversation(now)
                except Exception:
                    pass

                if is_media_active:
                    effective_threshold = max(0.012, min(0.040, max(self.energy_threshold * 1.6, self.ambient_rms * 3.5)))
                    required_candidate_frames = 4
                    min_snr_required = 4.5
                elif is_in_conversation:
                    effective_threshold = max(0.0024, min(0.016, max(self.energy_threshold * 0.48, self.ambient_rms * 2.6)))
                    required_candidate_frames = 2  # responsive in active conversation
                    min_snr_required = 3.0
                else:
                    effective_threshold = max(0.0028, min(0.018, max(self.energy_threshold * 0.55, self.ambient_rms * 3.0)))
                    required_candidate_frames = 3  # ~150ms onset confirmation in idle state
                    min_snr_required = 3.5

                if not is_speaking:
                    snr_db = 20.0 * math.log10((rms + 1e-9) / (self.ambient_rms + 1e-9)) if self.ambient_rms > 0 else 0.0
                    # Pitch periodicity supports speech detection but is NOT mandatory for all frames (preserves whisper & unvoiced consonants)
                    has_harmonic_boost = (spec.get("harmonicity", 0.0) >= 0.25)
                    is_candidate = (rms > effective_threshold and snr_db >= min_snr_required and spec["is_speech_like"])
                    if not is_candidate and has_harmonic_boost and rms > (effective_threshold * 0.80) and snr_db >= 2.5:
                        # Harmonic voice detection allows softer voiced speech to pass even at lower SNR
                        is_candidate = True

                    if is_candidate:
                        consecutive_candidate_count += 1
                        onset_grace_frames = 0
                        candidate_frames.append(c_bytes)
                        if consecutive_candidate_count >= 2:
                            print(f"  [spidy:audio:vad:candidate] SPEECH CANDIDATE DETECTED (count={consecutive_candidate_count}/{required_candidate_frames}, rms={rms:.4f}, snr={snr_db:.1f}dB, voice_ratio={spec['voice_band_ratio']:.2f}, media_active={is_media_active})", flush=True)
                        try:
                            from runtime_identity import telemetry
                            telemetry.log("SPEECH_CANDIDATE", {"frame_count": consecutive_candidate_count, "rms": rms, "snr_db": snr_db, "voice_ratio": spec['voice_band_ratio']})
                        except Exception:
                            pass

                        if consecutive_candidate_count >= required_candidate_frames:
                            is_speaking = True
                            hangover_frames = 5
                            active_speech_frames = len(candidate_frames)
                            speech_start_time = now - (len(candidate_frames) * (self.chunk_duration_ms / 1000.0))
                            last_continuation_log = now
                            # Prepend pre-speech buffer + confirmed candidate frames (preserving pre-speech unvoiced onset)
                            recorded_chunks = list(pre_speech_buffer) + candidate_frames
                            candidate_frames = []
                            consecutive_candidate_count = 0
                            onset_grace_frames = 0
                            print(f"  [spidy:audio:vad:confirmed] SPEECH CONFIRMED BY VAD (rms={rms:.4f} > {effective_threshold:.4f}, snr={snr_db:.1f}dB, lead_in={len(recorded_chunks)} chunks, voice_ratio={spec['voice_band_ratio']:.2f})", flush=True)
                            try:
                                from runtime_identity import telemetry
                                telemetry.log("SPEECH_CONFIRMED", {"rms": rms, "snr_db": snr_db, "lead_in": len(recorded_chunks)})
                            except Exception:
                                pass
                            self.speech_state = SpeechState.SPEECH_DETECTED
                            self.state = self.STATE_SPEECH_DETECTED
                            self._notify_state(self.STATE_SPEECH_DETECTED)
                    else:
                        rej = spec.get("rejection_reason")
                        if rej and rej in self.vad_rejection_counts:
                            self.vad_rejection_counts[rej] += 1
                        if consecutive_candidate_count > 0 and onset_grace_frames == 0:
                            # 1 frame grace during speech onset before resetting candidate buffer (M-of-N window)
                            onset_grace_frames = 1
                            candidate_frames.append(c_bytes)
                        else:
                            consecutive_candidate_count = 0
                            onset_grace_frames = 0
                            candidate_frames.clear()
                            pre_speech_buffer.append(c_bytes)
                else:
                    # Already in confirmed speech
                    recorded_chunks.append(c_bytes)
                    chunk_dur_s = self.chunk_duration_ms / 1000.0
                    total_accumulated_frames = len(recorded_chunks)
                    audio_dur_so_far = total_accumulated_frames * chunk_dur_s

                    # Firm speech or unvoiced consonant continuation (true lower hysteresis threshold)
                    is_firm_speech = (rms > (effective_threshold * 0.72)) and (spec["voice_band_ratio"] >= 0.16 or spec.get("harmonicity", 0.0) >= 0.30)
                    if is_firm_speech:
                        hangover_frames = 5
                        active_speech_frames += 1
                        if self.speech_state == SpeechState.ENDPOINT_CANDIDATE:
                            print(f"  [spidy:audio:vad] Speech resumed within candidate window; appending seamlessly.", flush=True)
                        self.speech_state = SpeechState.SPEECH_CONTINUING
                        silence_start_time = None

                        if (now - last_continuation_log) >= 1.0:
                            print(f"  [spidy:audio:vad] SPEECH CONTINUING (duration={audio_dur_so_far:.1f}s, frames={total_accumulated_frames}, active_frames={active_speech_frames}, rms={rms:.4f})", flush=True)
                            last_continuation_log = now
                    else:
                        if hangover_frames > 0:
                            hangover_frames -= 1
                            active_speech_frames += 1
                            silence_start_time = None
                        else:
                            if self.speech_state != SpeechState.ENDPOINT_CANDIDATE:
                                self.speech_state = SpeechState.ENDPOINT_CANDIDATE

                            if silence_start_time is None:
                                silence_start_time = now

                    silence_elapsed = (now - silence_start_time) if silence_start_time else 0.0
                    # Tighter silence threshold: 0.8s standard, max 1.1s for longer speech. Hard ceiling at 7.5s (prevents runaway segments)
                    effective_limit = 1.10 if audio_dur_so_far > 2.5 else 0.80
                    force_endpoint = audio_dur_so_far >= 7.5

                    if (silence_start_time and silence_elapsed >= effective_limit) or force_endpoint:
                        # Speech completed and confirmed at endpoint
                        # Atomically detach recorded chunks with unique utterance_id
                        utterance_id = f"utt_{int(now * 1000)}_{os.urandom(3).hex()}"
                        raw_pcm = b"".join(recorded_chunks)
                        total_frames = len(recorded_chunks)
                        recorded_chunks.clear()
                        candidate_frames.clear()
                        pre_speech_buffer.clear()
                        is_speaking = False
                        hangover_frames = 0
                        silence_start_time = None
                        speech_start_time = None

                        # Enforce duration is strictly derived from actual PCM audio buffer and format
                        actual_audio_duration = self.calculate_pcm_duration(raw_pcm)
                        active_speech_dur = active_speech_frames * (self.chunk_duration_ms / 1000.0)
                        self.last_speech_duration = actual_audio_duration
                        total_speech = actual_audio_duration

                        reason_suffix = " (hit 7.5s ceiling)" if force_endpoint else ""
                        print(f"  [spidy:audio:vad:endpoint] SPEECH ENDED{reason_suffix} (duration={actual_audio_duration:.2f}s, active_speech={active_speech_dur:.2f}s, frames={total_frames})", flush=True)

                        # Transient rejection: If active speech nucleus is too short (< 0.15s = ~3 frames), drop without STT
                        # Allows short single-word commands like "Yes", "No", "Stop" (150-350ms) while dropping sub-100ms clicks
                        density = (active_speech_dur / actual_audio_duration) if actual_audio_duration > 0 else 0.0
                        if active_speech_dur < 0.15 or active_speech_frames < 3:
                            self.vad_rejection_counts["transient_too_short"] += 1
                            print(f"  [spidy:audio:vad:endpoint] TRANSIENT REJECTED: Active speech duration {active_speech_dur:.2f}s ({active_speech_frames} frames) below minimum threshold (0.15s). Discarding transient.", flush=True)
                        elif actual_audio_duration < 3.0 and density < 0.25:
                            self.vad_rejection_counts["density_too_low"] += 1
                            print(f"  [spidy:audio:vad:endpoint] TRANSIENT REJECTED: Low speech density ({density:.0%}, active={active_speech_dur:.2f}s / {actual_audio_duration:.2f}s) in short segment. Discarding noise transient.", flush=True)
                        elif actual_audio_duration >= 0.20 and len(raw_pcm) >= (self.chunk_size * 2):
                            wav_io = io.BytesIO()
                            with wave.open(wav_io, "wb") as wf:
                                wf.setnchannels(self.channels)
                                wf.setsampwidth(2)
                                wf.setframerate(self.sample_rate)
                                wf.writeframes(raw_pcm)
                            wav_bytes = wav_io.getvalue()

                            print(f"  [spidy:audio:vad:segment] SPEECH SEGMENT READY ({len(wav_bytes)} bytes, duration={actual_audio_duration:.2f}s, active_speech={active_speech_dur:.2f}s, id={utterance_id})", flush=True)

                            # Audio Quality Gate before STT
                            try:
                                from transcript_gate import analyze_audio_segment
                                audio_quality = analyze_audio_segment(
                                    wav_bytes,
                                    ambient_rms=self.ambient_rms,
                                    min_duration_s=self.min_speech_duration_sec,
                                )
                            except Exception:
                                audio_quality = None

                            if audio_quality and not audio_quality.is_valid:
                                print(f"  [spidy:audio:gate] VOICE_REJECTED_NOISE: {audio_quality.rejection_reason} (rms={audio_quality.rms:.4f}, snr={audio_quality.snr_db:.1f}dB)", flush=True)
                                if not self.suppress_listening:
                                    self.speech_state = SpeechState.LISTENING
                                    self.state = self.STATE_LISTENING
                                    self._notify_state(self.STATE_LISTENING)
                            else:
                                vad_ms = round(silence_elapsed * 1000.0, 1)
                                # Submit STT asynchronously so persistent VAD worker never blocks on network I/O
                                self._stt_executor.submit(
                                    self._process_and_dispatch_segment,
                                    wav_bytes,
                                    actual_audio_duration,
                                    utterance_id,
                                    vad_ms,
                                    active_speech_dur,
                                )

            except Exception as exc:
                if not self._stop_event.is_set():
                    consecutive_worker_errors += 1
                    now_err = time.time()
                    if consecutive_worker_errors <= 3 or (now_err - last_error_log_time) >= 10.0:
                        last_error_log_time = now_err
                        print(f"  [spidy:audio:vad] Worker error (count={consecutive_worker_errors}): {exc}", flush=True)
                    time.sleep(0.05)

        self.state = self.STATE_READY

    def _handle_stream_failure(self, reason: str):
        """Bounded reconnect attempt when physical microphone stream errors."""
        self.state = self.STATE_RECONNECTING
        self.error_message = reason
        self._notify_state(self.STATE_RECONNECTING)
        print(f"[spidy:audio:reconnect] Attempting stream recovery: {reason}", flush=True)

        for attempt in range(1, self._max_reconnect_attempts + 1):
            if self._stop_event.is_set():
                break
            wait_s = min(2.0 ** attempt, 8.0)
            print(f"[spidy:audio:reconnect] Backoff {wait_s}s (attempt {attempt}/{self._max_reconnect_attempts})...", flush=True)
            time.sleep(wait_s)
            try:
                if self._stream:
                    try:
                        self._stream.stop()
                        self._stream.close()
                    except Exception:
                        pass
                self._stream = sd.InputStream(
                    samplerate=self.sample_rate,
                    channels=self.channels,
                    dtype="int16",
                    blocksize=self.chunk_size,
                    device=self.device_index,
                    callback=self._audio_stream_callback,
                )
                self._stream.start()
                self.state = self.STATE_LISTENING
                self.error_message = None
                self._notify_state(self.STATE_LISTENING)
                print("[spidy:audio:reconnect] Stream recovered successfully.", flush=True)
                return
            except Exception as e:
                self.error_message = str(e)
                print(f"[spidy:audio:reconnect] Attempt {attempt} failed: {e}", flush=True)

        self.state = self.STATE_ERROR
        self._notify_state(self.STATE_ERROR)

    def get_diagnostics(self) -> Dict[str, Any]:
        """Comprehensive audio capture diagnostics."""
        diag = diagnose_audio_system()
        stream_active = bool(self._stream and self._stream.active)
        diag.update({
            "capture_state": self.state,
            "device_name": self.device_name,
            "sample_rate": self.sample_rate,
            "channels": self.channels,
            "frames_received": self.frames_received,
            "last_frame_time": self.last_frame_time,
            "last_rms": round(self.last_rms, 4),
            "energy_threshold": self.energy_threshold,
            "is_listening": self.is_listening(),
            "stream_active": stream_active,
            "suppress_listening": self.suppress_listening,
            "error_message": self.error_message,
            "last_speech_time": self.last_speech_time,
            "last_transcript": self.last_transcript,
        })
        return diag


class DesktopMicrophoneBridge:
    """Backward-compatible bridge delegating to AudioCaptureManager or direct AudioRecorder."""

    def __init__(
        self,
        on_speech_detected: Optional[Callable[[str], Any]] = None,
        on_state_change: Optional[Callable[[str], Any]] = None,
    ):
        self.on_speech_detected = on_speech_detected
        self.on_state_change = on_state_change
        self.manager = AudioCaptureManager()
        self.recorder = self.manager._recorder

    def start(self):
        self.manager.start_listening(
            on_speech_detected=self.on_speech_detected,
            on_state_change=self.on_state_change,
        )

    def stop(self):
        self.manager.stop_listening()

    @property
    def _running(self) -> bool:
        return self.manager.is_listening()


# Default singleton instance
audio_capture_manager = AudioCaptureManager()
