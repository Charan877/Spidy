"""
SPIDY Voice — Text-to-Speech (TTS) Provider & Resilient Fallback Layer

Features:
- Primary neural TTS: ElevenLabs streaming API with optimize_streaming_latency=3
- Circuit-breaker for persistent 401/auth/abuse errors with automatic 30-minute cooldown
- Local host fallback: Native Windows TTS (pyttsx3) generating offline WAV audio without external network
- Thread-safe non-blocking synthesis via asyncio.to_thread
- Structured metadata payload tracking status, provider, latency, model, and fallback state
"""

import asyncio
import io
import os
import queue
import re
import tempfile
import threading
import time
import wave
from typing import Any, Callable, Dict, List, Optional, Tuple

import httpx

try:
    import numpy as np
    HAS_NUMPY = True
except ImportError:
    HAS_NUMPY = False

try:
    import sounddevice as sd
    HAS_SOUNDDEVICE = True
except ImportError:
    HAS_SOUNDDEVICE = False

try:
    import kokoro_onnx
    HAS_KOKORO_LIB = True
except ImportError:
    HAS_KOKORO_LIB = False

try:
    import pyttsx3
    HAS_PYTTSX3 = True
except ImportError:
    HAS_PYTTSX3 = False

try:
    import winsound
    HAS_WINSOUND = True
except ImportError:
    HAS_WINSOUND = False

try:
    import edge_tts
    HAS_EDGE_TTS = True
except ImportError:
    HAS_EDGE_TTS = False


class EdgeTTSProvider:
    """Microsoft Edge Neural TTS provider delivering free, high-fidelity neural speech
    with dedicated support for Indic languages (Telugu, Indian English) and zero cloud subscription keys.
    """

    TELUGU_FEMALE = "te-IN-ShrutiNeural"
    TELUGU_MALE = "te-IN-MohanNeural"
    INDIAN_ENGLISH_FEMALE = "en-IN-NeerjaNeural"
    INDIAN_ENGLISH_MALE = "en-IN-PrabhatNeural"
    # AvaNeural: Youthful, Natural, Expressive, Clear — User preferred SPIDY voice
    US_ENGLISH_FEMALE = "en-US-AvaNeural"
    US_ENGLISH_CONVERSATIONAL = "en-US-AvaNeural"
    # BrianNeural: Approachable, Casual, Sincere — warm male voice
    US_ENGLISH_MALE = "en-US-BrianNeural"

    def __init__(self, default_voice: Optional[str] = None):
        self.default_voice = default_voice or self.US_ENGLISH_FEMALE
        self._lock = asyncio.Lock()

    def is_available(self) -> bool:
        return HAS_EDGE_TTS

    @staticmethod
    def detect_telugu_script(text: str) -> bool:
        """Detect whether text contains Telugu Unicode codepoints (\\u0C00-\\u0C7F)."""
        if not text:
            return False
        return bool(re.search(r"[\u0C00-\u0C7F]", text))

    @staticmethod
    def detect_language(text: str) -> str:
        """Language detection router: 'te-IN', 'en-IN', or 'en-US'."""
        if EdgeTTSProvider.detect_telugu_script(text):
            return "te-IN"
        t_low = (text or "").lower()
        if any(w in t_low for w in ("namaskaram", "namaste", "bagunnara", "cheppandi", "telugu")):
            return "te-IN"
        return "en-US"

    @classmethod
    def get_voice_for_text(cls, text: str, gender: str = "female", lang_preference: Optional[str] = None) -> str:
        """Resolve the optimal neural voice based on script detection, language preference, and gender."""
        is_telugu = cls.detect_telugu_script(text) or (lang_preference == "te-IN")
        if is_telugu:
            return cls.TELUGU_MALE if gender == "male" else cls.TELUGU_FEMALE
        if lang_preference == "en-IN":
            return cls.INDIAN_ENGLISH_MALE if gender == "male" else cls.INDIAN_ENGLISH_FEMALE
        return cls.US_ENGLISH_FEMALE

    async def synthesize(
        self,
        text: str,
        voice: Optional[str] = None,
        speed: Optional[float] = None,
        pitch: Optional[str] = None,
        volume: Optional[str] = None,
    ) -> Tuple[bytes, Dict[str, Any]]:
        info: Dict[str, Any] = {
            "status": "ok",
            "provider": "edge_tts",
            "voice_id": voice or self.default_voice,
            "format": "audio/mpeg",
            "latency_ms": 0.0,
            "tts_state": "edge_tts",
        }
        if not text or not text.strip():
            info["status"] = "empty_text"
            return b"", info

        if not self.is_available():
            info["status"] = "not_available"
            info["error_message"] = "edge-tts library is not installed"
            return b"", info

        # Auto-select voice if not specified
        target_voice = voice
        if not target_voice:
            if self.detect_telugu_script(text):
                target_voice = self.TELUGU_FEMALE
            else:
                target_voice = self.default_voice

        info["voice_id"] = target_voice

        rate_str = "+0%"
        if speed is not None and speed != 1.0:
            pct = int(round((speed - 1.0) * 100))
            rate_str = f"+{pct}%" if pct >= 0 else f"{pct}%"

        # Subtle +1Hz baseline warmth for natural companion delivery (never squeaky)
        pitch_str = pitch if pitch is not None else ("+1Hz" if "AvaNeural" in str(target_voice) else "+0Hz")
        volume_str = volume if volume is not None else "+0%"

        t0 = time.perf_counter()
        last_exc: Optional[Exception] = None
        for attempt in range(2):
            try:
                communicate = edge_tts.Communicate(
                    text, target_voice, rate=rate_str, pitch=pitch_str, volume=volume_str
                )
                audio_chunks = []
                async for chunk in communicate.stream():
                    if chunk["type"] == "audio":
                        audio_chunks.append(chunk["data"])

                audio_data = b"".join(audio_chunks)
                info["latency_ms"] = round((time.perf_counter() - t0) * 1000, 1)

                if audio_data:
                    return audio_data, info
                last_exc = RuntimeError("No audio data received from edge-tts")
            except Exception as exc:
                last_exc = exc
            if attempt == 0:
                await asyncio.sleep(0.15)

        info["status"] = "failed"
        info["error_type"] = type(last_exc).__name__ if last_exc else "EmptyAudio"
        info["error_message"] = str(last_exc) if last_exc else "No audio data received from edge-tts"
        info["latency_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        return b"", info


class ElevenLabsTTSProvider:
    """ElevenLabs Cloud TTS provider with streaming latency optimization and circuit-breaker."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        voice_id: str = "ZF6FPAbjXT4488VcRRnw",
        cooldown_seconds: float = 1800.0,
    ):
        self.api_key = (api_key or "").strip()
        self.voice_id = (voice_id or "ZF6FPAbjXT4488VcRRnw").strip()
        self.cooldown_seconds = cooldown_seconds
        self.unavailable_until: float = 0.0
        self.cooldown_reason: str = ""
        self._http_client: Optional[httpx.AsyncClient] = None

    def is_configured(self) -> bool:
        return bool(self.api_key and not self.api_key.startswith("YOUR_"))

    def is_in_cooldown(self) -> Tuple[bool, float, str]:
        now = time.time()
        if now < self.unavailable_until:
            return True, self.unavailable_until - now, self.cooldown_reason
        return False, 0.0, ""

    def enter_cooldown(self, reason: str, duration: Optional[float] = None):
        dur = duration if duration is not None else self.cooldown_seconds
        self.unavailable_until = time.time() + dur
        self.cooldown_reason = reason
        print(f"  [spidy:tts] ElevenLabs entered circuit-breaker cooldown for {int(dur)}s: {reason}", flush=True)

    def clear_cooldown(self):
        self.unavailable_until = 0.0
        self.cooldown_reason = ""

    async def get_http_client(self) -> httpx.AsyncClient:
        if self._http_client is None or self._http_client.is_closed:
            self._http_client = httpx.AsyncClient(timeout=20.0)
        return self._http_client

    async def synthesize(self, text: str) -> Tuple[bytes, Dict[str, Any]]:
        info: Dict[str, Any] = {
            "status": "ok",
            "provider": "elevenlabs",
            "model_id": None,
            "voice_id": self.voice_id,
            "latency_ms": 0.0,
            "status_code": None,
            "error_type": None,
            "error_message": None,
            "tts_state": "elevenlabs",
        }

        if not text or not text.strip():
            info["status"] = "empty_text"
            return b"", info

        if not self.is_configured():
            info["status"] = "not_configured"
            info["error_message"] = "ElevenLabs API key not configured"
            return b"", info

        in_cd, remaining, reason = self.is_in_cooldown()
        if in_cd:
            info["status"] = "circuit_breaker_active"
            info["error_type"] = "in_cooldown"
            info["error_message"] = f"ElevenLabs in cooldown ({int(remaining)}s remaining: {reason})"
            return b"", info

        client = await self.get_http_client()
        url = f"https://api.elevenlabs.io/v1/text-to-speech/{self.voice_id}/stream?optimize_streaming_latency=3&output_format=mp3_44100_128"
        t0 = time.perf_counter()

        models_to_try = ["eleven_flash_v2_5", "eleven_turbo_v2_5"]
        audio_parts: List[bytes] = []

        # Split text if very long (> 1500 chars)
        chunks = [text.strip()]
        if len(text) > 1500:
            sentences = re.split(r'(?<=[.!?])\s+', text)
            current = ""
            chunks = []
            for s in sentences:
                if len(current) + len(s) > 1500 and current:
                    chunks.append(current.strip())
                    current = s
                else:
                    current = (current + " " + s).strip()
            if current:
                chunks.append(current.strip())

        for chunk in chunks:
            resp = None
            for model_id in models_to_try:
                try:
                    resp = await client.post(
                        url,
                        headers={
                            "xi-api-key": self.api_key,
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
                    break
                except httpx.TimeoutException:
                    info["status"] = "timeout"
                    info["error_type"] = "timeout"
                    info["error_message"] = "ElevenLabs request timed out after 20s"
                    break
                except Exception as net_err:
                    info["status"] = "failed"
                    info["error_type"] = "network_error"
                    info["error_message"] = str(net_err)
                    break

            if resp is not None:
                info["status_code"] = resp.status_code
                if resp.status_code == 200 and len(resp.content) > 0:
                    audio_parts.append(resp.content)
                    self.clear_cooldown()
                else:
                    info["status"] = "failed"
                    raw_msg = resp.text[:200]
                    raw_type = "api_error"
                    try:
                        err_json = resp.json()
                        detail = err_json.get("detail", {})
                        if isinstance(detail, dict):
                            raw_type = detail.get("status") or detail.get("type", "api_error")
                            raw_msg = detail.get("message", resp.text[:200])
                    except Exception:
                        pass

                    info["error_type"] = raw_type
                    info["error_message"] = raw_msg

                    # Trigger circuit-breaker on 401 Unauthorized or abuse filters
                    if resp.status_code in (401, 403) or "detected_unusual_activity" in str(raw_type) or "abuse" in raw_msg.lower():
                        reason = f"HTTP {resp.status_code} ({raw_type}): {raw_msg[:80]}"
                        self.enter_cooldown(reason, duration=self.cooldown_seconds)
                    break
            else:
                break

        elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
        info["latency_ms"] = elapsed_ms
        joined_audio = b"".join(audio_parts)

        if not joined_audio and info["status"] == "ok":
            info["status"] = "failed"
            if not info["error_message"]:
                info["error_message"] = "No audio bytes returned from ElevenLabs"

        return joined_audio, info


class NativeTTSProvider:
    """Local offline Windows speech synthesis provider using pyttsx3."""

    def __init__(self, rate: int = 175, volume: float = 1.0):
        self.rate = rate
        self.volume = volume
        self._lock = asyncio.Lock()

    def is_available(self) -> bool:
        return HAS_PYTTSX3

    def _synthesize_sync(self, text: str) -> Tuple[bytes, Dict[str, Any]]:
        if not HAS_PYTTSX3:
            return b"", {"status": "pyttsx3_missing", "error": "pyttsx3 is not installed"}

        temp_path = os.path.join(tempfile.gettempdir(), f"spidy_native_{int(time.time()*1000)}.wav")
        selected_voice_name = "default"
        try:
            engine = pyttsx3.init()
            engine.setProperty("rate", self.rate)
            engine.setProperty("volume", self.volume)

            # Try selecting a natural female voice if available (prefer Microsoft Zira)
            voices = engine.getProperty("voices")
            if voices:
                for v in voices:
                    v_name = getattr(v, "name", "").lower()
                    if any(fav in v_name for fav in ("zira", "jenny", "aria", "eva", "female")):
                        engine.setProperty("voice", v.id)
                        selected_voice_name = getattr(v, "name", v.id)
                        break

            engine.save_to_file(text, temp_path)
            engine.runAndWait()

            if os.path.exists(temp_path):
                with open(temp_path, "rb") as f:
                    audio_data = f.read()
                try:
                    os.remove(temp_path)
                except Exception:
                    pass
                return audio_data, {
                    "status": "ok",
                    "provider": "native_pyttsx3",
                    "format": "audio/wav",
                    "voice": selected_voice_name,
                }
            else:
                return b"", {"status": "failed", "error": "WAV file was not generated by pyttsx3"}
        except Exception as exc:
            try:
                if os.path.exists(temp_path):
                    os.remove(temp_path)
            except Exception:
                pass
            return b"", {"status": "error", "error": str(exc)}

    async def synthesize(self, text: str) -> Tuple[bytes, Dict[str, Any]]:
        info: Dict[str, Any] = {
            "status": "ok",
            "provider": "native_pyttsx3",
            "latency_ms": 0.0,
            "tts_state": "fallback",
        }
        if not text or not text.strip():
            info["status"] = "empty_text"
            return b"", info

        if not self.is_available():
            info["status"] = "not_available"
            info["error_message"] = "pyttsx3 library not available"
            return b"", info

        t0 = time.perf_counter()
        async with self._lock:
            audio_bytes, res_info = await asyncio.to_thread(self._synthesize_sync, text)

        info["latency_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        info.update(res_info)
        return audio_bytes, info


_SHARED_KOKORO_INSTANCE = None
_SHARED_KOKORO_VOICES: List[str] = []


class KokoroTTSProvider:
    """Local offline neural speech synthesis provider using Kokoro-82M ONNX.
    Features:
    - Zero cloud dependency, 100% private local neural inference
    - Configurable natural female/male voices (default: af_bella / af_heart)
    - Automatic INT8 quantization acceleration on CPU
    - 24 kHz high-fidelity 16-bit PCM WAV generation
    - Persistent warm singleton lifecycle (never reloads ONNX from disk on subsequent turns)
    """

    def __init__(
        self,
        model_path: Optional[str] = None,
        voices_path: Optional[str] = None,
        default_voice: str = "af_heart",
        default_speed: float = 1.0,
    ):
        base_dir = os.path.dirname(os.path.abspath(__file__))
        models_dir = os.path.join(base_dir, "models")

        int8_path = os.path.join(models_dir, "kokoro-v1.0.int8.onnx")
        fp32_path = os.path.join(models_dir, "kokoro-v1.0.onnx")

        if model_path and os.path.exists(model_path):
            self.model_path = model_path
        elif os.path.exists(int8_path):
            self.model_path = int8_path
        elif os.path.exists(fp32_path):
            self.model_path = fp32_path
        else:
            self.model_path = int8_path

        self.voices_path = voices_path or os.path.join(models_dir, "voices-v1.0.bin")
        self.default_voice = default_voice
        self.default_speed = default_speed
        self._kokoro = _SHARED_KOKORO_INSTANCE
        self._lock = asyncio.Lock()
        self._available_voices: List[str] = list(_SHARED_KOKORO_VOICES)
        self._init_error: Optional[str] = None
        self._is_initialized = (_SHARED_KOKORO_INSTANCE is not None)

    def is_available(self) -> bool:
        return (
            HAS_KOKORO_LIB
            and HAS_NUMPY
            and os.path.exists(self.model_path)
            and os.path.exists(self.voices_path)
        )

    def _ensure_loaded_sync(self):
        global _SHARED_KOKORO_INSTANCE, _SHARED_KOKORO_VOICES
        if _SHARED_KOKORO_INSTANCE is not None:
            self._kokoro = _SHARED_KOKORO_INSTANCE
            self._available_voices = _SHARED_KOKORO_VOICES
            self._is_initialized = True
            return

        if not self.is_available():
            raise RuntimeError(
                f"Kokoro dependencies or model assets not available (model: {self.model_path}, voices: {self.voices_path})"
            )
        from kokoro_onnx import Kokoro
        _SHARED_KOKORO_INSTANCE = Kokoro(self.model_path, self.voices_path)
        try:
            import onnxruntime as rt
            opts = rt.SessionOptions()
            opts.intra_op_num_threads = min(8, max(2, os.cpu_count() or 4))
            opts.execution_mode = rt.ExecutionMode.ORT_SEQUENTIAL
            opts.graph_optimization_level = rt.GraphOptimizationLevel.ORT_ENABLE_ALL
            _SHARED_KOKORO_INSTANCE._session = rt.InferenceSession(
                self.model_path,
                sess_options=opts,
                providers=["CPUExecutionProvider"],
            )
        except Exception:
            pass
        _SHARED_KOKORO_VOICES = _SHARED_KOKORO_INSTANCE.get_voices()
        self._kokoro = _SHARED_KOKORO_INSTANCE
        self._available_voices = _SHARED_KOKORO_VOICES
        self._is_initialized = True
        print(
            f"  [spidy:tts] Kokoro-82M neural TTS initialized singleton ({len(self._available_voices)} voices, model: {os.path.basename(self.model_path)})",
            flush=True,
        )

    def warmup_sync(self):
        """Warm up Kokoro inference with a short priming syllable to prevent first-turn latency."""
        try:
            self._ensure_loaded_sync()
            if self._kokoro is not None:
                self._kokoro.create("Hi", voice=self.default_voice, speed=1.0, lang="en-us")
                print("  [spidy:tts] Kokoro neural model warmed up and ready for 0-latency inference.", flush=True)
        except Exception as e:
            print(f"  [spidy:tts] Kokoro warmup notice: {e}", flush=True)

    async def warmup(self):
        await asyncio.to_thread(self.warmup_sync)

    def get_available_voices(self) -> List[str]:
        if not self._is_initialized:
            try:
                self._ensure_loaded_sync()
            except Exception:
                return []
        return list(self._available_voices)

    def _determine_language(self, voice: str) -> str:
        v = (voice or "").lower()
        if v.startswith("bf_") or v.startswith("bm_"):
            return "en-gb"
        if v.startswith("jf_") or v.startswith("jm_"):
            return "ja"
        if v.startswith("zf_") or v.startswith("zm_"):
            return "zh"
        if v.startswith("ef_") or v.startswith("em_"):
            return "es"
        if v.startswith("ff_") or v.startswith("fm_"):
            return "fr"
        if v.startswith("hf_") or v.startswith("hm_"):
            return "hi"
        if v.startswith("if_") or v.startswith("im_"):
            return "it"
        if v.startswith("pf_") or v.startswith("pm_"):
            return "pt-br"
        return "en-us"

    def _synthesize_sync(
        self, text: str, voice: Optional[str] = None, speed: Optional[float] = None
    ) -> Tuple[bytes, Dict[str, Any]]:
        self._ensure_loaded_sync()
        target_voice = voice or self.default_voice
        target_speed = speed if speed is not None else self.default_speed
        lang = self._determine_language(target_voice)

        t0 = time.perf_counter()
        samples, sample_rate = self._kokoro.create(
            text,
            voice=target_voice,
            speed=target_speed,
            lang=lang,
        )
        synth_ms = round((time.perf_counter() - t0) * 1000, 1)
        duration_s = round(len(samples) / sample_rate, 2)
        rtf = round((synth_ms / 1000.0) / duration_s, 3) if duration_s > 0 else 0.0

        try:
            from prosody_engine import normalize_audio_pcm, wav_bytes_from_samples
            samples = normalize_audio_pcm(samples, sample_rate=sample_rate)
            wav_bytes = wav_bytes_from_samples(samples, sample_rate=sample_rate)
        except Exception:
            samples = np.clip(samples, -1.0, 1.0)
            pcm_data = (samples * 32767.0).astype(np.int16)
            wav_io = io.BytesIO()
            with wave.open(wav_io, "wb") as wav_file:
                wav_file.setnchannels(1)
                wav_file.setsampwidth(2)
                wav_file.setframerate(sample_rate)
                wav_file.writeframes(pcm_data.tobytes())
            wav_bytes = wav_io.getvalue()

        return wav_bytes, {
            "status": "ok",
            "provider": "kokoro",
            "model_id": os.path.basename(self.model_path),
            "voice_id": target_voice,
            "format": "audio/wav",
            "sample_rate": sample_rate,
            "duration_s": duration_s,
            "latency_ms": synth_ms,
            "rtf": rtf,
            "tts_state": "kokoro",
        }

    async def synthesize(
        self, text: str, voice: Optional[str] = None, speed: Optional[float] = None
    ) -> Tuple[bytes, Dict[str, Any]]:
        info: Dict[str, Any] = {
            "status": "ok",
            "provider": "kokoro",
            "latency_ms": 0.0,
            "tts_state": "kokoro",
            "voice_id": voice or self.default_voice,
        }
        if not text or not text.strip():
            info["status"] = "empty_text"
            return b"", info

        if not self.is_available():
            info["status"] = "not_available"
            info["error_message"] = f"Kokoro model assets or dependencies not available ({self.model_path})"
            return b"", info

        t0 = time.perf_counter()
        try:
            async with self._lock:
                audio_bytes, res_info = await asyncio.to_thread(self._synthesize_sync, text, voice, speed)
            res_info["latency_ms"] = round((time.perf_counter() - t0) * 1000, 1)
            return audio_bytes, res_info
        except Exception as exc:
            info["status"] = "failed"
            info["error_type"] = type(exc).__name__
            info["error_message"] = str(exc)
            info["latency_ms"] = round((time.perf_counter() - t0) * 1000, 1)
            return b"", info


def _emit_playback_bus_event(event_name: str, payload: Optional[Dict[str, Any]] = None) -> None:
    """Safely publish playback lifecycle & real RMS amplitude events to voice_event_bus."""
    try:
        from voice_event_bus import VoiceEventType, voice_event_bus
        evt_type = getattr(VoiceEventType, event_name, None)
        if evt_type is not None:
            voice_event_bus.emit(evt_type, payload or {}, source="tts_provider")
    except Exception:
        pass


def _play_wav_streaming_with_amplitude(
    audio_bytes: bytes,
    stop_event: Optional[threading.Event],
    chunk_id: str,
    text: str = "",
) -> Dict[str, Any]:
    """Stream WAV PCM through sounddevice in 20ms blocks, publishing real RMS amplitude."""
    with io.BytesIO(audio_bytes) as bio:
        with wave.open(bio, "rb") as wf:
            channels = wf.getnchannels()
            sample_rate = wf.getframerate()
            sample_width = wf.getsampwidth()
            pcm_data = wf.readframes(wf.getnframes())

    if not pcm_data or sample_width != 2 or sample_rate <= 0:
        raise ValueError("Unsupported WAV format for streaming RMS playback")

    bytes_per_sec = sample_rate * channels * sample_width
    duration_sec = len(pcm_data) / float(bytes_per_sec) if bytes_per_sec > 0 else 0.0

    raw_int16 = np.frombuffer(pcm_data, dtype=np.int16)
    if channels > 1:
        raw_int16 = raw_int16.reshape(-1, channels)

    total_frames = len(raw_int16)
    block_size = max(1, int(sample_rate * 0.02))  # 20ms block
    frames_played = 0
    block_idx = 0
    interrupted = False

    _emit_playback_bus_event(
        "AUDIO_PLAYBACK_STARTED",
        {
            "chunk_id": chunk_id,
            "duration": round(duration_sec, 3),
            "sample_rate": sample_rate,
            "text": text,
            "has_amplitude": True,
        },
    )

    t0 = time.perf_counter()
    stream = sd.OutputStream(
        samplerate=sample_rate,
        channels=channels,
        dtype="int16",
        blocksize=block_size,
    )
    try:
        with stream:
            while frames_played < total_frames:
                if stop_event is not None and stop_event.is_set():
                    interrupted = True
                    break
                end_frame = min(frames_played + block_size, total_frames)
                block = raw_int16[frames_played:end_frame]
                stream.write(block)

                float_block = block.astype(np.float32) / 32768.0
                rms = float(np.sqrt(np.mean(float_block ** 2))) if len(float_block) > 0 else 0.0
                amp = min(1.0, max(0.0, rms * 3.8))

                frames_played = end_frame
                block_idx += 1
                if (block_idx % 2) == 0 or frames_played >= total_frames:
                    pos_sec = frames_played / float(sample_rate)
                    _emit_playback_bus_event(
                        "AUDIO_PLAYBACK_PROGRESS",
                        {
                            "chunk_id": chunk_id,
                            "position_sec": round(pos_sec, 3),
                            "duration_sec": round(duration_sec, 3),
                            "amplitude": round(amp, 3),
                        },
                    )
            if not interrupted:
                time.sleep(0.04)
    finally:
        if interrupted:
            _emit_playback_bus_event("AUDIO_PLAYBACK_INTERRUPTED", {"chunk_id": chunk_id})
        else:
            _emit_playback_bus_event("AUDIO_PLAYBACK_ENDED", {"chunk_id": chunk_id})

    duration_ms = round((time.perf_counter() - t0) * 1000, 1)
    return {
        "status": "interrupted" if interrupted else "played",
        "success": not interrupted,
        "provider": "sounddevice_stream",
        "duration_ms": duration_ms,
        "amplitude_streamed": True,
    }


def play_audio_on_host_sync(
    audio_bytes: bytes,
    audio_format: str = "wav",
    stop_event: Optional[threading.Event] = None,
    text: str = "",
) -> Dict[str, Any]:
    """Synchronously play audio bytes through host Windows speakers with real RMS streaming when supported."""
    if not audio_bytes:
        return {"status": "empty", "success": False, "error": "No audio data to play"}

    if stop_event is not None and stop_event.is_set():
        return {"status": "interrupted", "success": False, "error": "Playback cancelled before start"}

    chunk_id = f"tts_{int(time.time() * 1000)}_{os.urandom(2).hex()}"
    t0 = time.perf_counter()
    try:
        # 0. Primary: PySide6 QtMultimedia QAudioSink for WAV (bypasses broken PortAudio MME)
        is_wav = audio_bytes.startswith(b"RIFF") or audio_format.lower() == "wav"
        if is_wav and HAS_NUMPY:
            try:
                from audio_playback_manager import AudioChunk, audio_playback_manager
                with wave.open(io.BytesIO(audio_bytes), "rb") as wf:
                    ch = wf.getnchannels()
                    sw = wf.getsampwidth()
                    sr = wf.getframerate()
                    pcm = wf.readframes(wf.getnframes())
                if sw == 2 and pcm:
                    chunk = AudioChunk(
                        chunk_id=chunk_id,
                        pcm_data=pcm,
                        sample_rate=sr,
                        channels=ch,
                        sample_width=sw,
                        text=text,
                    )
                    started_qt = False

                    def _on_qt_started(has_amp: bool = True):
                        nonlocal started_qt
                        if not started_qt:
                            started_qt = True
                            _emit_playback_bus_event(
                                "AUDIO_PLAYBACK_STARTED",
                                {"chunk_id": chunk_id, "text": text, "has_amplitude": has_amp},
                            )

                    audio_playback_manager._stop_event.clear()
                    sync_done = threading.Event()
                    if stop_event is not None:
                        def _sync_stop():
                            while not sync_done.is_set():
                                if stop_event.is_set():
                                    audio_playback_manager._stop_event.set()
                                    return
                                sync_done.wait(timeout=0.02)
                        threading.Thread(target=_sync_stop, daemon=True).start()
                    try:
                        audio_playback_manager._play_qt_multimedia_streaming(chunk, _on_qt_started)
                    finally:
                        sync_done.set()
                    interrupted_qt = stop_event is not None and stop_event.is_set()
                    if started_qt:
                        _emit_playback_bus_event(
                            "AUDIO_PLAYBACK_INTERRUPTED" if interrupted_qt else "AUDIO_PLAYBACK_ENDED",
                            {"chunk_id": chunk_id},
                        )
                    duration_ms = round((time.perf_counter() - t0) * 1000, 1)
                    return {
                        "status": "interrupted" if interrupted_qt else "played",
                        "success": not interrupted_qt,
                        "provider": "qt_multimedia",
                        "duration_ms": duration_ms,
                        "amplitude_streamed": True,
                    }
            except Exception as qt_err:
                print(f"  [spidy:tts] QtMultimedia WAV fallback ({qt_err})", flush=True)

        # 1. Stream WAV PCM via sounddevice for real 20ms RMS amplitude envelopes
        if is_wav and HAS_SOUNDDEVICE and HAS_NUMPY:
            try:
                return _play_wav_streaming_with_amplitude(audio_bytes, stop_event, chunk_id, text=text)
            except Exception as sd_err:
                print(f"  [spidy:tts] sounddevice streaming fallback ({sd_err}); using winsound", flush=True)

        # 2. Direct in-memory WAV fallback via winsound (lifecycle events without fake amplitude)
        if is_wav and HAS_WINSOUND:
            _emit_playback_bus_event(
                "AUDIO_PLAYBACK_STARTED",
                {"chunk_id": chunk_id, "text": text, "has_amplitude": False},
            )
            try:
                winsound.PlaySound(audio_bytes, winsound.SND_MEMORY)
            finally:
                evt = "AUDIO_PLAYBACK_INTERRUPTED" if (stop_event is not None and stop_event.is_set()) else "AUDIO_PLAYBACK_ENDED"
                _emit_playback_bus_event(evt, {"chunk_id": chunk_id})
            duration_ms = round((time.perf_counter() - t0) * 1000, 1)
            return {"status": "played", "success": True, "provider": "winsound", "duration_ms": duration_ms, "amplitude_streamed": False}

        # 3. General audio playback via unique temporary file and thread-local Windows MCI polling (MP3, etc.)
        uid = f"{int(time.time() * 1000)}_{os.urandom(3).hex()}"
        temp_ext = ".wav" if audio_bytes.startswith(b"RIFF") else ".mp3"
        temp_file = os.path.join(tempfile.gettempdir(), f"spidy_play_{uid}{temp_ext}")
        with open(temp_file, "wb") as f:
            f.write(audio_bytes)
        interrupted = False
        _emit_playback_bus_event(
            "AUDIO_PLAYBACK_STARTED",
            {"chunk_id": chunk_id, "text": text, "has_amplitude": False},
        )
        try:
            if temp_ext == ".wav" and HAS_WINSOUND:
                winsound.PlaySound(temp_file, winsound.SND_FILENAME)
            else:
                import ctypes
                alias = f"spidy_audio_{uid}"
                winmm = ctypes.windll.winmm
                rc = winmm.mciSendStringW(f'open "{temp_file}" type mpegvideo alias {alias}', None, 0, None)
                if rc == 0:
                    try:
                        winmm.mciSendStringW(f"play {alias}", None, 0, None)
                        status_buf = ctypes.create_unicode_buffer(64)
                        max_wait_s = 120.0
                        poll_start = time.perf_counter()
                        while (time.perf_counter() - poll_start) < max_wait_s:
                            if stop_event is not None and stop_event.is_set():
                                winmm.mciSendStringW(f"stop {alias}", None, 0, None)
                                interrupted = True
                                break
                            status_buf.value = ""
                            s_rc = winmm.mciSendStringW(f"status {alias} mode", status_buf, 64, None)
                            mode = (status_buf.value or "").strip().lower()
                            if s_rc != 0 or mode not in ("playing", "seeking"):
                                break
                            time.sleep(0.025)
                    finally:
                        winmm.mciSendStringW(f"close {alias}", None, 0, None)
        finally:
            _emit_playback_bus_event(
                "AUDIO_PLAYBACK_INTERRUPTED" if interrupted else "AUDIO_PLAYBACK_ENDED",
                {"chunk_id": chunk_id},
            )
            try:
                os.remove(temp_file)
            except Exception:
                pass

        duration_ms = round((time.perf_counter() - t0) * 1000, 1)
        return {"status": "interrupted" if interrupted else "played", "success": not interrupted, "provider": "mci", "duration_ms": duration_ms, "amplitude_streamed": False}
    except Exception as exc:
        return {"status": "playback_error", "success": False, "error": str(exc)}


async def play_audio_on_host(audio_bytes: bytes, audio_format: str = "wav") -> Dict[str, Any]:
    """Asynchronously play audio bytes through host Windows speakers without blocking."""
    return await asyncio.to_thread(play_audio_on_host_sync, audio_bytes, audio_format)


class PipelinedAudioPlayer:
    """Producer-consumer audio playback queue that completely eliminates speech gaps.
    Chunks are queued with monotonic generation IDs so stale utterances never interleave
    or cut off active speech, while supporting instant cancellation (<15ms).
    """

    def __init__(self):
        self._queue: queue.Queue = queue.Queue()
        self._stop_event: threading.Event = threading.Event()
        self._is_playing: bool = False
        self._worker_thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._generation_id: int = 0

    @property
    def generation_id(self) -> int:
        return self._generation_id

    def next_generation(self) -> int:
        with self._lock:
            self._generation_id += 1
            self._stop_event.clear()
            return self._generation_id

    def _ensure_worker(self):
        with self._lock:
            if self._worker_thread is None or not self._worker_thread.is_alive():
                self._stop_event.clear()
                self._worker_thread = threading.Thread(
                    target=self._worker_loop, daemon=True, name="SpidyPipelinedAudioWorker"
                )
                self._worker_thread.start()

    def enqueue(
        self,
        audio_bytes: bytes,
        audio_format: str = "wav",
        on_start: Optional[Callable[[], Any]] = None,
        generation_id: Optional[int] = None,
        text: str = "",
    ) -> threading.Event:
        """Enqueue audio chunk for sequential playback. Returns an Event set when this chunk finishes."""
        self._ensure_worker()
        done_event = threading.Event()
        gen_id = self._generation_id if generation_id is None else generation_id
        self._queue.put((audio_bytes, audio_format, done_event, on_start, gen_id, text))
        return done_event

    def is_playing(self) -> bool:
        return self._is_playing or not self._queue.empty()

    def stop(self) -> bool:
        """Immediately purge pending audio and signal active hardware playback to stop (<15ms)."""
        with self._lock:
            self._generation_id += 1
            self._stop_event.set()

        # Purge queue and release any waiting coroutines immediately
        while not self._queue.empty():
            try:
                item = self._queue.get_nowait()
                if item and len(item) >= 3:
                    item[2].set()
                self._queue.task_done()
            except Exception:
                break

        # Stop active PortAudio / winsound playback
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

        self._is_playing = False
        self._stop_event.clear()
        return True

    def _worker_loop(self):
        while True:
            try:
                item = self._queue.get(timeout=1.0)
            except queue.Empty:
                self._is_playing = False
                continue

            audio_bytes = item[0]
            audio_format = item[1]
            done_event = item[2]
            on_start = item[3] if len(item) > 3 else None
            item_gen_id = item[4] if len(item) > 4 else self._generation_id
            chunk_text = item[5] if len(item) > 5 else ""

            if self._stop_event.is_set() or item_gen_id < self._generation_id:
                done_event.set()
                self._queue.task_done()
                if self._queue.empty():
                    self._stop_event.clear()
                continue

            self._is_playing = True
            if on_start:
                try:
                    on_start()
                except Exception:
                    pass
            try:
                play_audio_on_host_sync(audio_bytes, audio_format, stop_event=self._stop_event, text=chunk_text)
            except Exception:
                pass
            finally:
                self._is_playing = False
                if self._queue.empty():
                    self._stop_event.clear()
                done_event.set()
                self._queue.task_done()


_pipelined_player = PipelinedAudioPlayer()


def get_audio_player() -> PipelinedAudioPlayer:
    return _pipelined_player


def stop_playback() -> bool:
    """Immediately halt any active Windows audio playback across pipelined queue and OS drivers."""
    try:
        try:
            from audio_playback_manager import audio_playback_manager
            audio_playback_manager.interrupt()
        except Exception:
            pass
        _pipelined_player.stop()
        if HAS_WINSOUND:
            winsound.PlaySound(None, winsound.SND_PURGE)
        return True
    except Exception:
        return False


def split_sentences(text: str) -> List[str]:
    """Split spoken text into distinct sentence chunks for incremental low-latency synthesis, preserving Indic punctuation."""
    if not text:
        return []
    chunks = re.split(r'(?<=[.!?\u0964])\s+', text.strip())
    return [c.strip() for c in chunks if c.strip()]


def coalesce_sentences(sentences: List[str], max_chars: int = 420) -> List[str]:
    """Coalesce short adjacent sentences into smooth breath groups up to max_chars.
    Prevents mid-response network WebSocket re-handshakes and prosody discontinuities
    while still allowing multi-paragraph streaming for very long responses.
    """
    if not sentences:
        return []
    coalesced: List[str] = []
    current = ""
    for s in sentences:
        s_clean = s.strip()
        if not s_clean:
            continue
        if not current:
            current = s_clean
        elif len(current) + 1 + len(s_clean) <= max_chars:
            current = f"{current} {s_clean}"
        else:
            coalesced.append(current)
            current = s_clean
    if current:
        coalesced.append(current)
    return coalesced


class ResilientTTSManager:
    """Manages primary local neural TTS (Kokoro-82M), cloud neural TTS (ElevenLabs with circuit-breaker),
    Edge Neural TTS, and local native Windows TTS fallback (pyttsx3) with audible host speaker playback.
    """

    def __init__(
        self,
        elevenlabs_provider: Optional[ElevenLabsTTSProvider] = None,
        native_provider: Optional[NativeTTSProvider] = None,
        kokoro_provider: Optional[KokoroTTSProvider] = None,
        edge_provider: Optional[EdgeTTSProvider] = None,
        auto_play: bool = True,
        preferred_provider: Optional[str] = None,
    ):
        if kokoro_provider is not None:
            self.kokoro: Optional[KokoroTTSProvider] = kokoro_provider
            self.preferred_provider = preferred_provider or "kokoro"
            self.edge: Optional[EdgeTTSProvider] = edge_provider or EdgeTTSProvider()
        elif preferred_provider is not None:
            self.kokoro = KokoroTTSProvider()
            self.preferred_provider = preferred_provider
            self.edge = edge_provider or EdgeTTSProvider()
        elif elevenlabs_provider is not None and kokoro_provider is None:
            # Legacy initialization (Phase 2 & 3 tests) where only ElevenLabs & Native were configured
            self.kokoro = None
            self.preferred_provider = "elevenlabs"
            self.edge = edge_provider  # None for legacy test mocks
        else:
            self.kokoro = KokoroTTSProvider()
            self.preferred_provider = "kokoro"
            self.edge = edge_provider or EdgeTTSProvider()

        self.elevenlabs = elevenlabs_provider or ElevenLabsTTSProvider()
        self.native = native_provider or NativeTTSProvider()
        self.auto_play = auto_play
        self.last_provider_used = "none"
        self.last_playback_status = "idle"
        try:
            from prosody_engine import ProsodyEngine
            self.prosody = ProsodyEngine(default_voice=self.kokoro.default_voice if self.kokoro else "af_heart")
        except Exception:
            self.prosody = None

    async def synthesize(
        self,
        text: str,
        voice: Optional[str] = None,
        speed: Optional[float] = None,
        pitch: Optional[str] = None,
        volume: Optional[str] = None,
    ) -> Tuple[bytes, Dict[str, Any]]:
        # 0. Language-aware Indic routing (Telugu script or explicit Indian voice)
        is_telugu = EdgeTTSProvider.detect_telugu_script(text)
        is_indic_voice = bool(voice and (voice.startswith("te-IN-") or voice.startswith("en-IN-")))
        if (is_telugu or is_indic_voice) and self.edge is not None and self.edge.is_available():
            target_v = voice or (EdgeTTSProvider.TELUGU_FEMALE if is_telugu else EdgeTTSProvider.INDIAN_ENGLISH_FEMALE)
            audio, info = await self.edge.synthesize(text, voice=target_v, speed=speed, pitch=pitch, volume=volume)
            if audio and info.get("status") == "ok":
                info["tts_state"] = "edge_tts"
                self.last_provider_used = "edge_tts"
                return audio, info
            else:
                print(f"  [spidy:tts] Edge TTS failed for Indic text ({info.get('error_message')}). Engaging fallback...", flush=True)

        # 0b. Fast neural Edge TTS if preferred and available
        if self.preferred_provider in ("edge", "edge_tts") and self.edge is not None and self.edge.is_available():
            target_v = voice or EdgeTTSProvider.US_ENGLISH_FEMALE
            audio, info = await self.edge.synthesize(text, voice=target_v, speed=speed, pitch=pitch, volume=volume)
            if audio and info.get("status") == "ok":
                info["tts_state"] = "edge_tts"
                self.last_provider_used = "edge_tts"
                return audio, info

        # 1. Primary: Local Neural Kokoro TTS (if preferred and available)
        if self.preferred_provider == "kokoro" and self.kokoro is not None and self.kokoro.is_available():
            audio, info = await self.kokoro.synthesize(text, voice=voice, speed=speed)
            if audio and info.get("status") == "ok":
                info["tts_state"] = "kokoro"
                self.last_provider_used = "kokoro"
                return audio, info
            else:
                err_msg = info.get("error_message", "Unknown error")
                print(f"  [spidy:tts] Kokoro synthesis failed ({err_msg}). Engaging cloud/native fallback...", flush=True)

        # 2. Secondary: Cloud ElevenLabs TTS (if configured and not in circuit-breaker cooldown)
        if self.elevenlabs.is_configured():
            in_cd, remaining, reason = self.elevenlabs.is_in_cooldown()
            if not in_cd:
                audio, info = await self.elevenlabs.synthesize(text)
                if audio and info.get("status") == "ok":
                    info["tts_state"] = "elevenlabs"
                    self.last_provider_used = "elevenlabs"
                    return audio, info
                else:
                    print(f"  [spidy:tts] ElevenLabs failed ({info.get('error_message')}). Engaging fallback...", flush=True)

        # If preferred was not kokoro (e.g. elevenlabs) but elevenlabs failed, try kokoro before edge/native
        if self.preferred_provider != "kokoro" and self.kokoro is not None and self.kokoro.is_available():
            audio, info = await self.kokoro.synthesize(text, voice=voice, speed=speed)
            if audio and info.get("status") == "ok":
                info["fallback_used"] = True
                info["tts_state"] = "kokoro"
                self.last_provider_used = "kokoro"
                return audio, info

        # 3. Tertiary: Local / Free Neural Edge TTS (High-fidelity neural fallback before robotic SAPI)
        if self.edge is not None and self.edge.is_available():
            edge_v = voice or EdgeTTSProvider.US_ENGLISH_FEMALE
            edge_audio, edge_info = await self.edge.synthesize(text, voice=edge_v, speed=speed, pitch=pitch)
            if edge_audio and edge_info.get("status") == "ok":
                edge_info["fallback_used"] = True
                edge_info["tts_state"] = "edge_tts"
                self.last_provider_used = "edge_tts"
                return edge_audio, edge_info

        # 4. Quaternary: Local Native Windows TTS (Microsoft Zira / SAPI pyttsx3)
        if self.native.is_available():
            native_audio, native_info = await self.native.synthesize(text)
            if native_audio and native_info.get("status") == "ok":
                native_info["fallback_used"] = True
                native_info["tts_state"] = "fallback"
                self.last_provider_used = "native_pyttsx3"
                return native_audio, native_info

        # 5. No audio available
        self.last_provider_used = "none"
        return b"", {
            "status": "unavailable",
            "provider": "none",
            "tts_state": "disabled",
            "error_message": "All TTS providers (Kokoro, ElevenLabs, Edge, Native) were unavailable",
        }

    def split_sentences(self, text: str) -> List[str]:
        """Split spoken text into distinct sentence chunks for incremental low-latency streaming."""
        if not text:
            return []
        if self.prosody is not None and not EdgeTTSProvider.detect_telugu_script(text):
            return self.prosody.segment_sentences(text)
        return split_sentences(text)

    @staticmethod
    def coalesce_sentences(sentences: List[str], max_chars: int = 420) -> List[str]:
        """Coalesce short sentences into continuous breath blocks to prevent mid-sentence audio seams."""
        return coalesce_sentences(sentences, max_chars=max_chars)

    async def synthesize_and_play(
        self,
        text: str,
        play_on_host: Optional[bool] = None,
        voice: Optional[str] = None,
        on_first_audio_start: Optional[Callable[[], Any]] = None,
        wait_for_playback: bool = False,
        context: Optional[Dict[str, Any]] = None,
    ) -> Tuple[bytes, Dict[str, Any]]:
        """Synthesize speech with coalesced sentence blocks, generation sequencing, and host speaker pipelining."""
        should_play = self.auto_play if play_on_host is None else play_on_host

        plans = (
            self.prosody.plan_speech(text, context=context)
            if (self.prosody and not EdgeTTSProvider.detect_telugu_script(text))
            else None
        )
        if plans:
            raw_sentences = [p.clean_spoken_text for p in plans if p.clean_spoken_text.strip()]
        else:
            raw_sentences = self.split_sentences(text)

        if not raw_sentences:
            return b"", {"status": "empty_text", "provider": "none"}

        # Coalesce short sentences while preserving per-chunk emotional speed, pitch & volume
        sentences = coalesce_sentences(raw_sentences, max_chars=420)
        if plans:
            primary_speed = float(plans[0].target_speed)
            primary_pitch: Optional[str] = plans[0].pitch_hz
            primary_volume: Optional[str] = getattr(plans[0], "volume", "+0%")
            primary_emotion: str = plans[0].profile.value
            speeds = [float(plans[min(i, len(plans) - 1)].target_speed) for i in range(len(sentences))]
            pitches = [plans[min(i, len(plans) - 1)].pitch_hz for i in range(len(sentences))]
            volumes = [getattr(plans[min(i, len(plans) - 1)], "volume", "+0%") for i in range(len(sentences))]
        else:
            primary_pitch = None
            primary_volume = "+0%"
            primary_emotion = "NEUTRAL"
            speeds = [1.0] * len(sentences)
            pitches = [None] * len(sentences)
            volumes = [None] * len(sentences)

        # If playback is disabled, synthesize and return combined audio without playing
        if not should_play:
            if len(sentences) == 1:
                a, i_out = await self.synthesize(sentences[0], voice=voice, speed=speeds[0], pitch=pitches[0], volume=volumes[0])
                i_out["emotion"] = primary_emotion
                return a, i_out
            audio_chunks: List[bytes] = []
            info: Dict[str, Any] = {}
            for s, spd, pch, vol in zip(sentences, speeds, pitches, volumes):
                chunk_audio, chunk_info = await self.synthesize(s, voice=voice, speed=spd, pitch=pch, volume=vol)
                if chunk_audio:
                    audio_chunks.append(chunk_audio)
                    info = chunk_info
            info["emotion"] = primary_emotion
            return b"".join(audio_chunks), info

        gen_id = _pipelined_player.next_generation()

        # If single coalesced utterance with playback
        if len(sentences) == 1:
            t_synth_start = time.perf_counter()
            audio, info = await self.synthesize(sentences[0], voice=voice, speed=speeds[0], pitch=pitches[0], volume=volumes[0])
            synth_ms = round((time.perf_counter() - t_synth_start) * 1000, 1)
            info["synthesis_ms"] = synth_ms
            info["latency_ms"] = synth_ms
            if audio and len(audio) > 0 and gen_id == _pipelined_player.generation_id:
                fmt = "wav" if (info.get("provider") in ("kokoro", "native_pyttsx3") or audio.startswith(b"RIFF")) else "mp3"
                t_play_start = time.perf_counter()
                done_evt = _pipelined_player.enqueue(
                    audio, fmt, on_start=on_first_audio_start, generation_id=gen_id, text=sentences[0]
                )
                if wait_for_playback:
                    await asyncio.to_thread(done_evt.wait)
                else:
                    await asyncio.to_thread(done_evt.wait, 0.05)
                play_ms = round((time.perf_counter() - t_play_start) * 1000, 1)
                was_interrupted = gen_id != _pipelined_player.generation_id
                if was_interrupted and self.prosody:
                    self.prosody.reset_emotion()
                status_str = "interrupted" if was_interrupted else "played"
                info["emotion"] = primary_emotion
                info["playback"] = {"status": status_str, "success": not was_interrupted, "interrupted": was_interrupted, "provider": "pipelined", "duration_ms": play_ms}
                info["playback_ms"] = play_ms
                self.last_playback_status = status_str
            return audio, info

        # Multi-block pipelined synthesis (for long responses > 420 chars):
        audio_chunks = []
        primary_info = {}
        last_done_event = None
        t_synth_start = time.perf_counter()

        for idx, (sentence, spd, pch, vol) in enumerate(zip(sentences, speeds, pitches, volumes)):
            if gen_id != _pipelined_player.generation_id:
                if self.prosody:
                    self.prosody.reset_emotion()
                break
            chunk_audio, chunk_info = await self.synthesize(sentence, voice=voice, speed=spd, pitch=pch, volume=vol)
            if gen_id != _pipelined_player.generation_id:
                if self.prosody:
                    self.prosody.reset_emotion()
                break
            if chunk_audio and len(chunk_audio) > 0:
                audio_chunks.append(chunk_audio)
                if not primary_info:
                    primary_info = dict(chunk_info)
                fmt = "wav" if (chunk_info.get("provider") in ("kokoro", "native_pyttsx3") or chunk_audio.startswith(b"RIFF")) else "mp3"
                chunk_on_start = on_first_audio_start if idx == 0 else None
                last_done_event = _pipelined_player.enqueue(
                    chunk_audio, fmt, on_start=chunk_on_start, generation_id=gen_id, text=sentence
                )

        synth_ms = round((time.perf_counter() - t_synth_start) * 1000, 1)
        primary_info["synthesis_ms"] = synth_ms
        primary_info["latency_ms"] = synth_ms

        t_play_start = time.perf_counter()
        if last_done_event is not None:
            if wait_for_playback:
                await asyncio.to_thread(last_done_event.wait)
            else:
                await asyncio.to_thread(last_done_event.wait, 0.05)
        play_ms = round((time.perf_counter() - t_play_start) * 1000, 1)
        was_interrupted = gen_id != _pipelined_player.generation_id
        status_str = "interrupted" if was_interrupted else "played"
        primary_info["playback_ms"] = play_ms
        primary_info["playback"] = {"status": status_str, "success": not was_interrupted, "interrupted": was_interrupted, "provider": "pipelined", "duration_ms": play_ms}

        combined_audio = b"".join(audio_chunks)
        primary_info["streaming_chunks"] = len(sentences)
        primary_info["pipelined"] = True
        self.last_playback_status = status_str
        return combined_audio, primary_info

    def get_diagnostics(self) -> Dict[str, Any]:
        in_cd, rem, reason = self.elevenlabs.is_in_cooldown()
        kokoro_avail = self.kokoro.is_available() if self.kokoro is not None else False
        kokoro_voice = self.kokoro.default_voice if self.kokoro is not None else "none"
        kokoro_model = os.path.basename(self.kokoro.model_path) if (self.kokoro is not None and self.kokoro.model_path) else "none"
        return {
            "kokoro_available": kokoro_avail,
            "kokoro_default_voice": kokoro_voice,
            "kokoro_model": kokoro_model,
            "edge_available": self.edge.is_available() if self.edge is not None else False,
            "elevenlabs_configured": self.elevenlabs.is_configured(),
            "elevenlabs_in_cooldown": in_cd,
            "elevenlabs_cooldown_remaining": round(rem, 1),
            "elevenlabs_cooldown_reason": reason,
            "native_available": self.native.is_available(),
            "preferred_provider": self.preferred_provider,
            "auto_play": self.auto_play,
            "last_provider": self.last_provider_used,
            "last_playback": self.last_playback_status,
        }
