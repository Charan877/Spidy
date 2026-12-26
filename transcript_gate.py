"""
SPIDY Voice — Transcript Quality Gate & Audio Validation Layer

Enforces the critical boundary:
MICROPHONE -> AUDIO QUALITY CHECK -> VAD -> SPEECH SEGMENT -> STT -> TRANSCRIPT QUALITY GATE -> COMMAND DISPATCH -> AGENT

Key Capabilities:
1. Audio segment quality validation (RMS, peak amplitude, duration, SNR, silence ratio)
2. Assistant echo detection via short-lived normalized speech memory
3. Isolated filler/fragment rejection without blocking compound commands
4. Busy-state protection with legitimate interruption preservation ("stop", "cancel", "abort", "pause")
5. Duplicate / progressive transcript suppression
6. Post-command stabilization cooldown
7. Structured, human-readable diagnostics logging
"""

import collections
import io
import math
import re
import time
import wave
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple

import numpy as np

from contextual_correction import contextual_corrector


@dataclass
class AudioQualityMetrics:
    duration_s: float = 0.0
    rms: float = 0.0
    peak: float = 0.0
    snr_db: float = 0.0
    silence_ratio: float = 0.0
    clipping_ratio: float = 0.0
    speech_density: float = 1.0
    noise_floor: float = 0.0
    is_valid: bool = True
    rejection_reason: Optional[str] = None


@dataclass
class GateDecision:
    accepted: bool
    status: str  # e.g. "VOICE_ACCEPTED", "VOICE_REJECTED_ECHO", "VOICE_INTERRUPTION_ACCEPTED"
    reason: str
    cleaned_text: str
    is_interruption: bool = False
    metadata: Dict[str, Any] = field(default_factory=dict)


def classify_mid_task_utterance(text: str) -> str:
    """Classifies spoken utterance during an active task."""
    clean = text.lower().strip()
    if re.search(r"\b(?:stop|cancel|abort|halt|quiet|silence|wait|hold\s+on)\b", clean):
        return "INTERRUPTION"
    if re.search(r"\b(?:pause|resume|retry|skip|speed\s+up|slow\s+down)\b", clean):
        return "TASK_CONTROL"
    if re.search(r"\b(?:what\s+are\s+you\s+doing|how\s+is\s+the\s+task|task\s+status|status|what\s+time|what\s+date|weather|cpu|battery|ram)\b", clean):
        return "INFORMATION_QUERY"
    if re.search(r"\b(?:and\s+also|then\s+also|after\s+that|next|continue)\b", clean):
        return "FOLLOW_UP"
    if re.search(r"\b(?:thanks|thank\s+you|awesome|cool|got\s+it|nice|haha)\b", clean):
        return "CONVERSATION"
    return "NEW_TASK"


def analyze_audio_segment(
    audio_bytes: bytes,
    sample_rate: Optional[int] = None,
    ambient_rms: float = 0.001,
    min_duration_s: float = 0.20,
    max_duration_s: float = 25.0,
    min_rms: float = 0.0018,
    min_snr_db: float = 2.0,
) -> AudioQualityMetrics:
    """Analyze raw audio segment (WAV or 16-bit PCM) before sending to STT.
    Calculates RMS, peak amplitude, duration, SNR, clipping, and speech density.
    """
    if not audio_bytes or len(audio_bytes) < 32:
        return AudioQualityMetrics(
            is_valid=False, rejection_reason="Audio segment empty or too short"
        )

    try:
        if audio_bytes.startswith(b"RIFF") and len(audio_bytes) >= 44:
            with io.BytesIO(audio_bytes) as bio:
                with wave.open(bio, "rb") as wf:
                    channels = wf.getnchannels()
                    sampwidth = wf.getsampwidth()
                    framerate = wf.getframerate()
                    nframes = wf.getnframes()
                    raw_frames = wf.readframes(nframes)
            duration_s = nframes / float(framerate) if framerate > 0 else 0.0
            if sampwidth == 2:
                arr = np.frombuffer(raw_frames, dtype=np.int16).astype(np.float32) / 32768.0
            elif sampwidth == 4:
                arr = np.frombuffer(raw_frames, dtype=np.int32).astype(np.float32) / 2147483648.0
            elif sampwidth == 1:
                arr = (np.frombuffer(raw_frames, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
            else:
                arr = np.frombuffer(raw_frames, dtype=np.int16).astype(np.float32) / 32768.0
        else:
            # Assume 16-bit PCM
            rate = sample_rate or 16000
            framerate = rate
            arr = np.frombuffer(audio_bytes, dtype=np.int16).astype(np.float32) / 32768.0
            duration_s = len(arr) / float(rate)

        if duration_s < min_duration_s:
            return AudioQualityMetrics(
                duration_s=duration_s,
                is_valid=False,
                rejection_reason=f"Duration too short ({duration_s:.2f}s < {min_duration_s:.2f}s)",
            )
        if duration_s > max_duration_s:
            return AudioQualityMetrics(
                duration_s=duration_s,
                is_valid=False,
                rejection_reason=f"Duration exceeds maximum ({duration_s:.2f}s > {max_duration_s:.2f}s)",
            )

        if len(arr) == 0:
            return AudioQualityMetrics(
                duration_s=duration_s,
                is_valid=False,
                rejection_reason="No audio frames decoded",
            )

        rms = float(np.sqrt(np.mean(arr**2)))
        peak = float(np.max(np.abs(arr)))

        # Estimate silence ratio and speech density based on ambient RMS
        frame_chunk = int(framerate * 0.05)  # 50ms windows
        if frame_chunk > 0 and len(arr) >= frame_chunk:
            num_chunks = len(arr) // frame_chunk
            chunk_energies = [
                float(np.sqrt(np.mean(arr[i * frame_chunk : (i + 1) * frame_chunk] ** 2)))
                for i in range(num_chunks)
            ]
            silent_chunks = sum(1 for e in chunk_energies if e < max(min_rms, ambient_rms * 1.5))
            silence_ratio = silent_chunks / float(num_chunks)
            speech_density = 1.0 - silence_ratio
        else:
            silence_ratio = 0.0
            speech_density = 1.0

        # Calculate clipping ratio
        clipping_ratio = float(np.mean(np.abs(arr) > 0.985)) if len(arr) > 0 else 0.0

        # Calculate SNR
        amb = max(ambient_rms, 1e-6)
        snr_db = 20.0 * math.log10(max(rms, 1e-6) / amb)

        # Quality checks
        if rms < min_rms:
            return AudioQualityMetrics(
                duration_s=duration_s,
                rms=rms,
                peak=peak,
                snr_db=snr_db,
                silence_ratio=silence_ratio,
                clipping_ratio=clipping_ratio,
                speech_density=speech_density,
                noise_floor=ambient_rms,
                is_valid=False,
                rejection_reason=f"Near-silent segment (RMS {rms:.5f} < {min_rms:.5f})",
            )

        # Zero-Crossing Rate check for non-vocal transients, clicks, and sharp noise
        zcr = float(np.mean(np.abs(np.diff(np.sign(arr))) > 0)) if len(arr) > 1 else 0.0
        if zcr > 0.45:
            return AudioQualityMetrics(
                duration_s=duration_s,
                rms=rms,
                peak=peak,
                snr_db=snr_db,
                silence_ratio=silence_ratio,
                clipping_ratio=clipping_ratio,
                speech_density=speech_density,
                noise_floor=ambient_rms,
                is_valid=False,
                rejection_reason=f"Excessive zero-crossing rate ({zcr:.3f} > 0.450) indicating non-vocal transient/noise",
            )

        # Spectral voice-band analysis on the decoded audio array
        n_samples = len(arr)
        if n_samples >= 128:
            fft_mag = np.abs(np.fft.rfft(arr))
            freqs = np.fft.rfftfreq(n_samples, 1.0 / float(framerate or 16000))
            total_e = float(np.sum(fft_mag**2)) + 1e-12
            rumble_e = float(np.sum(fft_mag[freqs < 120.0]**2)) / total_e
            high_e = float(np.sum(fft_mag[freqs > 4000.0]**2)) / total_e
            voice_e = float(np.sum(fft_mag[(freqs >= 200.0) & (freqs <= 3800.0)]**2)) / total_e

            if rumble_e > 0.85:
                return AudioQualityMetrics(
                    duration_s=duration_s,
                    rms=rms,
                    peak=peak,
                    snr_db=snr_db,
                    silence_ratio=silence_ratio,
                    clipping_ratio=clipping_ratio,
                    speech_density=speech_density,
                    noise_floor=ambient_rms,
                    is_valid=False,
                    rejection_reason=f"Dominant low-frequency mechanical rumble ({rumble_e:.1%} < 120Hz)",
                )

            if high_e > 0.70 and voice_e < 0.20:
                return AudioQualityMetrics(
                    duration_s=duration_s,
                    rms=rms,
                    peak=peak,
                    snr_db=snr_db,
                    silence_ratio=silence_ratio,
                    clipping_ratio=clipping_ratio,
                    speech_density=speech_density,
                    noise_floor=ambient_rms,
                    is_valid=False,
                    rejection_reason=f"Dominant high-frequency non-vocal squeal/noise ({high_e:.1%} > 4000Hz)",
                )

        # Active speech duration check: filter out 1.0s+ segments with only a brief click
        active_speech_s = duration_s * speech_density
        if duration_s >= 0.8 and (speech_density < 0.20 or active_speech_s < 0.20):
            return AudioQualityMetrics(
                duration_s=duration_s,
                rms=rms,
                peak=peak,
                snr_db=snr_db,
                silence_ratio=silence_ratio,
                clipping_ratio=clipping_ratio,
                speech_density=speech_density,
                noise_floor=ambient_rms,
                is_valid=False,
                rejection_reason=f"Isolated acoustic transient without sustained speech (active={active_speech_s:.2f}s, density={speech_density:.0%})",
            )

        if snr_db < min_snr_db and silence_ratio > 0.8:
            return AudioQualityMetrics(
                duration_s=duration_s,
                rms=rms,
                peak=peak,
                snr_db=snr_db,
                silence_ratio=silence_ratio,
                clipping_ratio=clipping_ratio,
                speech_density=speech_density,
                noise_floor=ambient_rms,
                is_valid=False,
                rejection_reason=f"Insufficient SNR ({snr_db:.1f} dB < {min_snr_db:.1f} dB) and mostly silence ({silence_ratio:.0%})",
            )

        return AudioQualityMetrics(
            duration_s=duration_s,
            rms=rms,
            peak=peak,
            snr_db=snr_db,
            silence_ratio=silence_ratio,
            clipping_ratio=clipping_ratio,
            speech_density=speech_density,
            noise_floor=ambient_rms,
            is_valid=True,
        )
    except Exception as exc:
        return AudioQualityMetrics(
            is_valid=False, rejection_reason=f"Audio analysis error: {exc}"
        )


class TranscriptQualityGate:
    """Centralized validation layer between Speech-To-Text and AgentController."""

    # Words that are pure fillers or isolated noise triggers when spoken alone (never real words/greetings)
    ISOLATED_FILLERS: Set[str] = {
        "uh", "um", "ah", "er", "hmm", "hm", "mhm", "woo", "whoa",
        "these things", "watch", "thank you for watching", "thanks for watching",
        "subtitles by", "watching", "you are playing", "youre playing",
        "today s top order today s headphones", "today s top order", "today s headphones",
        "today's top order, today's headphones", "today's top order", "today's headphones",
        "i didn t catch them", "i didnt catch them", "i didn't catch them",
        "well that ll be a question", "well thatll be a question", "well, that'll be a question",
        "like and subscribe", "subscribe to the channel", "see you in the next video",
        "don't forget to subscribe", "dont forget to subscribe", "don t forget to subscribe", "music", "applause",
        "today i m going to subscribe", "today im going to subscribe", "today i am going to subscribe",
        "today, i'm going to subscribe", "today i'm going to subscribe",
        "i m going to subscribe", "im going to subscribe", "i am going to subscribe", "i'm going to subscribe",
        "going to subscribe", "subscribe", "subscribed", "subscribing",
        "subscribe to the channel", "subscribe to my channel", "subscribe to our channel",
        "please subscribe", "please like and subscribe",
        "thank you for listening", "thanks for listening",
    }

    # Video/outro training set hallucinations frequently produced by Whisper on low energy/murmur
    HALLUCINATION_PATTERNS = re.compile(
        r"^(?:today\s+(?:i\s*['’]?\s*m|i\s+am)\s+going\s+to\s+subscribe|"
        r"(?:please\s+)?(?:like\s+and\s+)?subscribe(?:\s+to\s+(?:the|my|our)\s+channel)?|"
        r"thank(?:s|\s+you)\s+for\s+(?:watching|listening)(?:\s+(?:this\s+video|to\s+the\s+podcast))?|"
        r"see\s+you\s+in\s+the\s+next\s+video|"
        r"don\s*['’]?\s*t\s+forget\s+to\s+subscribe)\b",
        re.IGNORECASE,
    )

    # Common Whisper phonetic transcription variants for "Spidy"
    ASSISTANT_NAME_PATTERN = re.compile(
        r"\b(?:spuddy|spady|spadi|speedy|spidey|spider)\b",
        re.IGNORECASE,
    )

    # Valid conversational greetings, acknowledgments, and polite queries
    VALID_CONVERSATIONAL_WORDS: Set[str] = {
        "hi", "hello", "hey", "spidy", "spidey", "spuddy", "spady", "spadi", "speedy",
        "good morning", "good afternoon", "good evening", "good night", "good day",
        "how are you", "how are you doing", "hows it going", "how is it going",
        "whats up", "what is up", "thanks", "thank you", "welcome", "youre welcome",
        "yes", "no", "yeah", "yep", "nope", "nah", "sure", "ok", "okay", "alright", "all right",
        "stop", "cancel", "bye", "goodbye", "see you", "see ya", "cool", "great", "awesome",
        "perfect", "fine", "nice", "pardon", "repeat", "pardon me", "excuse me",
    }

    # Conversational intent regex pattern
    CONVERSATIONAL_INTENT_PATTERN = re.compile(
        r"^(?:(?:hi|hello|hey|yo|greetings|dear)\b(?:\s+(?:spidy|there|friend|buddy))?|"
        r"good\s+(?:morning|afternoon|evening|night|day)(?:\s+spidy)?|"
        r"how\s+(?:are\s+you|are\s+you\s+doing|is\s+it\s+going|do\s+you\s+do)|"
        r"(?:what\s+is\s+up|whats\s+up)|"
        r"(?:thanks|thank\s+you)(?:\s+spidy|\s+very\s+much|\s+a\s+lot)?|"
        r"(?:bye|goodbye|see\s+you|see\s+ya)(?:\s+spidy|\s+later)?|"
        r"(?:yes|no|yeah|yep|nope|nah|sure|ok|okay|alright|all\s+right|fine|cool|awesome|great|perfect))\b",
        re.IGNORECASE,
    )

    # Commands that must ALWAYS be accepted, even if brief or during busy state
    INTERRUPTION_COMMANDS: Set[str] = {
        "stop", "cancel", "abort", "pause", "halt", "quiet", "shut up",
        "stop listening", "stop talking", "be quiet", "silence",
    }

    # Legitimate short commands that must NEVER be rejected as noise or filler
    LEGITIMATE_SHORT_COMMANDS: Set[str] = {
        "stop", "cancel", "chrome", "pause", "yes", "no", "abort", "quiet", "halt",
        "mute", "unmute", "resume", "continue", "status", "help", "calc", "notepad", "spotify",
        "edge", "terminal", "time", "date", "cpu", "ram", "battery", "undo", "back",
        "restart", "reload", "refresh", "ok", "okay", "open it", "open this", "close it", "close this", "do it",
        "go ahead", "proceed", "confirm", "allow", "deny",
        "hi", "hello", "hey", "thanks", "thank you", "bye", "goodbye",
        "good morning", "good afternoon", "good evening", "how are you",
        # Media & playback short commands (P1)
        "skip", "skip it", "skip this", "skip ad", "skip the ad", "skip ads", "skip the ads",
        "skip advertisement", "skip the advertisement", "skip ad please",
        "next", "next video", "next track", "next song",
        "previous", "prev", "previous video", "previous track", "previous song",
        "play", "play it", "play this", "play video", "play music",
        "fullscreen", "full screen", "exit fullscreen", "toggle fullscreen",
        "close video", "close the video", "close tab", "close this tab",
    }

    # Dangling sentence endings that indicate cut-off or incomplete speech (articles, conjunctions, possessive adjectives, prepositions)
    INCOMPLETE_ENDINGS = re.compile(
        r"\b(?:the|a|an|and|or|into|onto|than|my|your|their|our|with|of|to|for|at|by|from|about)\s*$",
        re.IGNORECASE,
    )

    # Dangling transitive verbs with no object
    DANGLING_TRANSITIVE_VERBS = re.compile(
        r"^(?:please\s+)?(?:open|launch|search|search\s+for|find|google|go\s+to|tell\s+me\s+about|what\s+is\s+the|how\s+to|click\s+on|type|press)\s*$",
        re.IGNORECASE,
    )

    # Action indicators that validate a phrase as an intentional command even if it starts with filler
    COMMAND_VERB_PATTERNS = re.compile(
        r"\b(open|close|launch|start|run|kill|terminate|search|find|google|browse|"
        r"show|check|get|create|make|write|read|delete|remove|move|copy|paste|"
        r"click|press|type|scroll|switch|maximize|minimize|restore|set|turn|"
        r"play|pause|volume|mute|unmute|skip|next|prev|previous|fullscreen|what|where|who|when|how|why|can you|"
        r"could you|would you|please open|please search|help|tell me|explain|"
        r"summarize|describe|status|info|battery|cpu|memory|ram|disk|time|date)\b",
        re.IGNORECASE,
    )

    # Ambiguous physical/intransitive verbs that require a target object or assistant address
    AMBIGUOUS_PHYSICAL_VERBS = {
        "sit", "stand", "look", "wait", "hold", "back", "see", "come", "go"
    }

    # Direct address, actionable command, or direct inquiry patterns required in idle state
    DIRECT_ADDRESS_OR_COMMAND_PATTERNS = re.compile(
        r"^(?:(?:hey\s+|hi\s+|ok\s+|okay\s+|dear\s+)?spidy\b|"
        r"(?:please\s+)?(?:open|close|launch|start|run|kill|terminate|search|find|google|browse|"
        r"show|check|get|create|make|write|read|delete|remove|move|copy|paste|"
        r"click|press|type|scroll|switch|maximize|minimize|restore|set|turn|"
        r"play|pause|volume|mute|unmute|skip|next|prev|previous|fullscreen|"
        r"tell\s+me|explain|summarize|describe|calculate|remind\s+me|set\s+a\s+timer|set\s+an\s+alarm|"
        r"take\s+a\s+screenshot|inspect\s+screen|read\s+screen)|"
        r"(?:what\s+(?:is|are|was|were|time|date|day)|who\s+(?:is|are|was)|where\s+(?:is|are)|"
        r"how\s+(?:are|is|do|can|much|many)|can\s+you|could\s+you|would\s+you|will\s+you)|"
        r"(?:good\s+(?:morning|afternoon|evening|night|day)|hello|hi\b|hey\b))\b",
        re.IGNORECASE,
    )

    # Patterns for status, telemetry, or conversational queries allowed while busy
    QUERY_OR_STATUS_PATTERNS = re.compile(
        r"\b(status|progress|what are you doing|how is the task|how are you|cpu|ram|battery|"
        r"memory|time|date|pause|resume|cancel|stop|help|tasks|running tasks|list tasks)\b",
        re.IGNORECASE,
    )

    def __init__(
        self,
        echo_window_sec: float = 6.0,
        echo_similarity_threshold: float = 0.70,
        duplicate_window_sec: float = 2.5,
        command_cooldown_sec: float = 0.5,
    ):
        self.echo_window_sec = echo_window_sec
        self.echo_similarity_threshold = echo_similarity_threshold
        self.duplicate_window_sec = duplicate_window_sec
        self.command_cooldown_sec = command_cooldown_sec

        # Recent assistant speech history: [(normalized_text, timestamp)]
        self._assistant_speech_history: collections.deque = collections.deque(maxlen=10)

        # Recent accepted commands: [(cleaned_text, timestamp)]
        self._accepted_commands_history: collections.deque = collections.deque(maxlen=10)

        # Last accepted command timestamp
        self.last_accepted_time: float = 0.0

        # Active Conversation Window tracking (12.0 seconds)
        self.active_conversation_until: float = 0.0
        self.ACTIVE_CONVERSATION_TIMEOUT_SEC: float = 12.0

        # Pending incomplete prefix buffer for seamless multi-part speech stitching
        self._pending_incomplete_prefix: Optional[Tuple[str, float]] = None

        # Last rejected info
        self.last_rejection: Optional[GateDecision] = None

    def is_in_active_conversation(self, now: Optional[float] = None) -> bool:
        """Check if SPIDY is currently within the active conversation window."""
        ts = now if now is not None else time.time()
        return bool(ts < getattr(self, "active_conversation_until", 0.0))

    def extend_active_conversation(self, now: Optional[float] = None, duration_sec: Optional[float] = None):
        """Extend the active conversation window following an accepted intentional interaction."""
        ts = now if now is not None else time.time()
        timeout = duration_sec if duration_sec is not None else getattr(self, "ACTIVE_CONVERSATION_TIMEOUT_SEC", 12.0)
        self.active_conversation_until = ts + timeout

    def reset_active_conversation(self):
        """Immediately reset/expire the active conversation window."""
        self.active_conversation_until = 0.0

    analyze_audio_segment = staticmethod(analyze_audio_segment)

    def record_assistant_speech(self, text: str, now: Optional[float] = None, timestamp: Optional[float] = None):
        """Record spoken assistant response into recent speech memory to detect self-echo."""
        if not text or not text.strip():
            return
        norm = self._normalize_for_matching(text)
        if norm:
            ts = timestamp if timestamp is not None else (now if now is not None else time.time())
            self._assistant_speech_history.append((norm, ts))

    def clear_echo_history(self):
        """Clear recent assistant speech memory."""
        self._assistant_speech_history.clear()

    def reset(self):
        """Reset internal command history, echo history, cooldowns, and rejection states."""
        self._accepted_commands_history.clear()
        self._assistant_speech_history.clear()
        self._pending_incomplete_prefix = None
        self.last_accepted_time = 0.0
        self.last_rejection = None

    reset_history = reset

    @staticmethod
    def _normalize_for_matching(text: str) -> str:
        """Strip punctuation and casing for robust phonetic/textual matching."""
        s = text.lower()
        s = re.sub(r"[^\w\s]", " ", s)
        s = re.sub(r"\s+", " ", s).strip()
        return s

    @staticmethod
    def _compute_similarity(s1: str, s2: str) -> float:
        """Token-based Jaccard and substring containment similarity with suffix/echo detection."""
        if not s1 or not s2:
            return 0.0
        if s1 == s2:
            return 1.0

        # Direct substring containment: if heard phrase was spoken by the assistant (e.g. "thank you", "all right")
        if s1 in s2:
            return 1.0

        tokens1 = set(s1.split())
        tokens2 = set(s2.split())
        if not tokens1 or not tokens2:
            return 0.0

        # If all words in a short phrase were in the assistant speech
        if tokens1.issubset(tokens2) and len(tokens1) <= 4:
            return 1.0

        # Overlap ratio relative to heard phrase: if 50%+ of heard words were in assistant speech
        overlap_ratio = len(tokens1.intersection(tokens2)) / float(len(tokens1))
        if overlap_ratio >= 0.50:
            return max(0.85, overlap_ratio)

        if s2 in s1:
            len_ratio = len(s2) / float(len(s1))
            if len_ratio > 0.4:
                return max(0.85, len_ratio)

        intersection = tokens1.intersection(tokens2)
        union = tokens1.union(tokens2)
        return len(intersection) / float(len(union))

    @classmethod
    def normalize_assistant_name(cls, text: str) -> str:
        """Contextually normalize common Whisper phonetic mis-transcriptions of the assistant name."""
        if not text:
            return text
        return cls.ASSISTANT_NAME_PATTERN.sub("Spidy", text)

    def evaluate_transcript(
        self,
        raw_transcript: str,
        is_agent_busy: bool = False,
        now: Optional[float] = None,
        is_waiting_for_permission: bool = False,
        allow_mid_task_routing: bool = False,
        current_time: Optional[float] = None,
        audio_dur_s: Optional[float] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> GateDecision:
        """Evaluate raw STT transcript through all quality and security gates.

        Returns GateDecision with accepted=True/False and status reason.
        """
        ts = current_time if current_time is not None else (now if now is not None else time.time())
        current_time = ts
        raw = (raw_transcript or "").strip()
        raw = self.normalize_assistant_name(raw)
        corrected, was_corrected = contextual_corrector.correct(raw)
        raw = corrected

        # Gate 0: STT Provider Confidence & Hallucination Check (Joint acoustic/probabilistic evaluation)
        if metadata:
            no_speech_prob = metadata.get("no_speech_prob")
            avg_logprob = metadata.get("avg_logprob")
            compression_ratio = metadata.get("compression_ratio")
            # Never block legitimate interruption commands ("stop", "cancel", "pause") via probabilistic gate
            norm_raw = self._normalize_for_matching(raw)
            if norm_raw not in self.INTERRUPTION_COMMANDS:
                tokens_count = len(norm_raw.split())
                logprob_threshold = -0.70 if tokens_count <= 2 else -1.00
                if avg_logprob is not None and float(avg_logprob) < logprob_threshold:
                    dec = GateDecision(
                        accepted=False,
                        status="VOICE_REJECTED_LOW_CONFIDENCE",
                        reason=f"Whisper confidence check failed (avg_logprob={float(avg_logprob):.2f} < {logprob_threshold:.2f} indicates low confidence / hallucination)",
                        cleaned_text=raw,
                        metadata={"avg_logprob": float(avg_logprob)},
                    )
                    self.last_rejection = dec
                    return dec
                if no_speech_prob is not None and float(no_speech_prob) > 0.40:
                    dec = GateDecision(
                        accepted=False,
                        status="VOICE_REJECTED_LOW_CONFIDENCE",
                        reason=f"Whisper confidence check failed (no_speech_prob={float(no_speech_prob):.2f} > 0.40 indicates non-speech audio)",
                        cleaned_text=raw,
                        metadata={"no_speech_prob": float(no_speech_prob)},
                    )
                    self.last_rejection = dec
                    return dec
                if compression_ratio is not None and float(compression_ratio) > 2.40:
                    dec = GateDecision(
                        accepted=False,
                        status="VOICE_REJECTED_LOW_CONFIDENCE",
                        reason=f"Whisper repetition check failed (compression_ratio={float(compression_ratio):.2f} > 2.40 indicates loop hallucination)",
                        cleaned_text=raw,
                        metadata={"compression_ratio": float(compression_ratio)},
                    )
                    self.last_rejection = dec
                    return dec

        # Gate 1: Non-empty & minimum character length
        if not raw or len(raw) < 2:
            dec = GateDecision(
                accepted=False,
                status="VOICE_REJECTED_TOO_SHORT",
                reason="Transcript too short or empty",
                cleaned_text=raw,
            )
            self.last_rejection = dec
            return dec

        text = raw
        norm_text = self._normalize_for_matching(text)

        # Multi-Part Speech Stitching: Stitch recent incomplete prefix with incoming utterance
        # Guard: Do not stitch isolated fillers (uh, um, ah, er) into pending command prefix
        if self._pending_incomplete_prefix is not None and norm_text not in self.ISOLATED_FILLERS:
            prefix_text, prefix_ts = self._pending_incomplete_prefix
            if (current_time - prefix_ts) < 3.5:
                stitched_raw = f"{prefix_text} {text}".strip()
                stitched_norm = self._normalize_for_matching(stitched_raw)
                # Check if stitched phrase resolves dangling ending
                is_still_dangling = bool(
                    self.DANGLING_TRANSITIVE_VERBS.match(stitched_norm)
                    or (len(stitched_norm.split()) > 1 and self.INCOMPLETE_ENDINGS.search(stitched_norm))
                )
                if not is_still_dangling:
                    print(f"  [spidy:gate] Stitched multi-part utterance: \"{prefix_text}\" + \"{text}\" -> \"{stitched_raw}\"", flush=True)
                    text = stitched_raw
                    norm_text = stitched_norm
                    self._pending_incomplete_prefix = None
            else:
                self._pending_incomplete_prefix = None

        # Gate 1.5: Voice-First Permission Authorization Check
        # Standalone "Yes" / "No" while in WAITING_FOR_PERMISSION must resolve permissions, not be discarded as filler
        if is_waiting_for_permission:
            perm_words = {
                "yes", "yeah", "yep", "sure", "ok", "okay", "go ahead", "allow it",
                "allow", "do it", "proceed", "confirm", "confirmed", "authorized",
                "approve", "approved", "continue", "please do", "carry on", "accept",
                "no", "nope", "nah", "dont", "do not", "cancel", "deny", "denied",
                "stop", "abort", "not now", "reject", "rejected", "disallow",
            }
            tokens = set(norm_text.split())
            if norm_text in perm_words or tokens.intersection(perm_words):
                self.last_accepted_time = current_time
                self._accepted_commands_history.append((norm_text, current_time))
                return GateDecision(
                    accepted=True,
                    status="VOICE_PERMISSION_ACCEPTED",
                    reason=f"Spoken authorization response: '{text}'",
                    cleaned_text=text,
                    metadata={"permission_intent": "ALLOW" if tokens.intersection({"yes", "yeah", "yep", "sure", "ok", "okay", "allow", "proceed", "confirm"}) else "DENY"},
                )

        # Gate 2: Interruption Command check (ALWAYS allowed, even if agent is busy!)
        if norm_text in self.INTERRUPTION_COMMANDS:
            self.last_accepted_time = current_time
            self._accepted_commands_history.append((norm_text, current_time))
            return GateDecision(
                accepted=True,
                status="VOICE_INTERRUPTION_ACCEPTED",
                reason=f"Legitimate interruption command: '{text}'",
                cleaned_text=text,
                is_interruption=True,
            )

        # Gate 2.5: Isolated Filler / Spurious Hallucination Rejection
        # Check if the entire transcript is an isolated filler word or Whisper training hallucination
        if norm_text not in self.LEGITIMATE_SHORT_COMMANDS:
            is_hallucination = bool(self.HALLUCINATION_PATTERNS.search(norm_text))
            if norm_text in self.ISOLATED_FILLERS or is_hallucination:
                dec = GateDecision(
                    accepted=False,
                    status="VOICE_REJECTED_ISOLATED_FILLER",
                    reason=f"Spurious hallucination or isolated filler fragment with no actionable context: '{text}'",
                    cleaned_text=text,
                )
                self.last_rejection = dec
                try:
                    from runtime_identity import telemetry
                    telemetry.log("BACKGROUND_NOISE_REJECTED", {"text": text, "status": dec.status, "reason": dec.reason})
                except Exception:
                    pass
                return dec

        # Gate 2.6: Audio Duration vs. Word Density Check (Whisper Outro/Hallucination Sink Rejection)
        # If an audio segment is >= 3.0s, but STT yielded <= 3 words that match classic Whisper outro/silence sinks
        # ("Thank you.", "Thank you.", "okay", "I don't know.", "Yeah.", "All right."):
        # A human speaking 1-2 words finishes in < 1.2s. 3.0+ seconds of audio yielding only 1-2 words indicates
        # Whisper hallucinating an outro or acknowledgment during ambient noise or speaker playback.
        # Check for unprompted farewell hallucination sink (e.g. 'Bye.' out of nowhere on ambient noise)
        FAREWELL_PHRASES = {"bye", "goodbye", "bye bye", "cya", "see you later", "see ya", "see you"}
        if norm_text in FAREWELL_PHRASES:
            has_recent_convo = bool(self._accepted_commands_history and (current_time - self.last_accepted_time) <= 20.0)
            if not has_recent_convo and not is_agent_busy:
                dec = GateDecision(
                    accepted=False,
                    status="VOICE_REJECTED_UNPROMPTED_FAREWELL",
                    reason=f"Unprompted farewell '{text}' on {audio_dur_s or 0.0:.2f}s audio without active conversation rejected as acoustic hallucination",
                    cleaned_text=text,
                )
                self.last_rejection = dec
                return dec

        if audio_dur_s is not None and audio_dur_s >= 3.0:
            words = norm_text.split()
            hallucinated_sinks = {
                "thank you", "thanks", "okay", "ok", "i dont know", "i don t know",
                "i don't know", "yeah", "yep", "all right", "alright", "no", "yes",
                "bye", "goodbye", "you",
            }
            if len(words) <= 4 and norm_text in hallucinated_sinks:
                # If high-confidence STT metadata is present proving actual human speech, allow short commands
                has_strong_speech_evidence = False
                if metadata:
                    nsp = metadata.get("no_speech_prob")
                    alp = metadata.get("avg_logprob")
                    if nsp is not None and alp is not None:
                        has_strong_speech_evidence = (float(nsp) < 0.20 and float(alp) > -0.60)

                if not has_strong_speech_evidence:
                    dec = GateDecision(
                        accepted=False,
                        status="VOICE_REJECTED_HALLUCINATED_SINK",
                        reason=f"Audio duration ({audio_dur_s:.2f}s) with only {len(words)} word(s) '{text}' indicates Whisper hallucination sink on ambient noise/music",
                        cleaned_text=text,
                    )
                    self.last_rejection = dec
                    try:
                        from runtime_identity import telemetry
                        telemetry.log("BACKGROUND_NOISE_REJECTED", {"text": text, "status": dec.status, "reason": dec.reason, "audio_dur_s": audio_dur_s})
                    except Exception:
                        pass
                    return dec

        # Gate 3: Assistant Echo Detection (Did SPIDY just speak this?)
        for asst_text, ts in list(self._assistant_speech_history):
            time_diff = current_time - ts
            if 0 <= time_diff <= self.echo_window_sec:
                sim = self._compute_similarity(norm_text, asst_text)
                if sim >= self.echo_similarity_threshold:
                    dec = GateDecision(
                        accepted=False,
                        status="VOICE_REJECTED_ECHO",
                        reason=f"Matches recent assistant speech ({sim:.0%} match to '{asst_text[:40]}...', {time_diff:.1f}s ago)",
                        cleaned_text=text,
                        metadata={"similarity": sim, "echo_text": asst_text, "time_diff": time_diff},
                    )
                    self.last_rejection = dec
                    try:
                        from runtime_identity import telemetry
                        telemetry.log("ASSISTANT_ECHO_REJECTED", {"text": text, "echo_text": asst_text, "similarity": sim})
                    except Exception:
                        pass
                    return dec

        # Gate 4: Duplicate / Progressive Transcript Suppression
        # e.g. "open" -> "open Chrome" -> "open Chrome please" within duplicate window
        for prev_cmd, prev_ts in list(self._accepted_commands_history):
            time_diff = current_time - prev_ts
            if 0 <= time_diff <= self.duplicate_window_sec:
                if norm_text == prev_cmd:
                    dec = GateDecision(
                        accepted=False,
                        status="VOICE_REJECTED_DUPLICATE",
                        reason=f"Exact duplicate of recently accepted command within {time_diff:.1f}s",
                        cleaned_text=text,
                    )
                    self.last_rejection = dec
                    return dec
                # Progressive prefix check (e.g. earlier accepted command was a prefix or same start)
                if (norm_text.startswith(prev_cmd) or prev_cmd.startswith(norm_text)) and time_diff < 1.0:
                    dec = GateDecision(
                        accepted=False,
                        status="VOICE_REJECTED_DUPLICATE",
                        reason=f"Progressive partial transcript of '{prev_cmd}' within {time_diff:.1f}s",
                        cleaned_text=text,
                    )
                    self.last_rejection = dec
                    return dec

        # Gate 5: Dangling / Incomplete Utterance Rejection
        # Never execute from incomplete or dangling speech (e.g. "open", "search for", "and then", "what is the")
        is_question = text.strip().endswith("?") or any(
            norm_text.startswith(qw + " ") for qw in ("what", "did", "can", "could", "would", "will", "is", "are", "was", "were", "why", "where", "who", "how", "which")
        )
        if norm_text not in self.LEGITIMATE_SHORT_COMMANDS and not (is_question and len(norm_text.split()) >= 3):
            if self.DANGLING_TRANSITIVE_VERBS.match(norm_text) or (len(norm_text.split()) > 1 and self.INCOMPLETE_ENDINGS.search(norm_text)):
                self._pending_incomplete_prefix = (text, current_time)
                dec = GateDecision(
                    accepted=False,
                    status="VOICE_REJECTED_INCOMPLETE_UTTERANCE",
                    reason=f"Incomplete or cut-off speech detected with dangling ending or missing object: '{text}'",
                    cleaned_text=text,
                )
                self.last_rejection = dec
                try:
                    from runtime_identity import telemetry
                    telemetry.log("INCOMPLETE_SPEECH_REJECTED", {"text": text, "status": dec.status, "reason": dec.reason})
                except Exception:
                    pass
                return dec

        # Gate 6: Command Cooldown (prevent residual audio from creating accidental 2nd command)
        if self.last_accepted_time > 0 and (current_time - self.last_accepted_time) < self.command_cooldown_sec:
            dec = GateDecision(
                accepted=False,
                status="VOICE_REJECTED_COOLDOWN",
                reason=f"Command received during stabilization cooldown ({current_time - self.last_accepted_time:.2f}s < {self.command_cooldown_sec}s)",
                cleaned_text=text,
            )
            self.last_rejection = dec
            return dec

        # Gate 7: Busy State Protection & Mid-Task Speech Handling
        if is_agent_busy:
            if allow_mid_task_routing:
                category = classify_mid_task_utterance(norm_text)
                if category == "INTERRUPTION":
                    self.last_accepted_time = current_time
                    self._accepted_commands_history.append((norm_text, current_time))
                    return GateDecision(
                        accepted=True,
                        status="VOICE_INTERRUPTION_ACCEPTED",
                        reason=f"Legitimate mid-task interruption: '{text}'",
                        cleaned_text=text,
                        is_interruption=True,
                        metadata={"mid_task_category": category},
                    )
                elif category in ("INFORMATION_QUERY", "TASK_CONTROL") or bool(self.QUERY_OR_STATUS_PATTERNS.search(norm_text)):
                    self.last_accepted_time = current_time
                    self._accepted_commands_history.append((norm_text, current_time))
                    return GateDecision(
                        accepted=True,
                        status=f"VOICE_MID_TASK_{category}_ACCEPTED",
                        reason=f"Accepted mid-task {category.lower()} utterance: '{text}'",
                        cleaned_text=text,
                        metadata={"mid_task_category": category},
                    )
                else:
                    # New task or unclassified statement while busy is blocked from creating duplicate task
                    dec = GateDecision(
                        accepted=False,
                        status="VOICE_REJECTED_BUSY",
                        reason="Agent is currently busy processing another task; concurrent task queued for execution",
                        cleaned_text=text,
                    )
                    self.last_rejection = dec
                    return dec
            else:
                is_query_or_status = bool(self.QUERY_OR_STATUS_PATTERNS.search(norm_text))
                if not is_query_or_status and norm_text not in self.LEGITIMATE_SHORT_COMMANDS:
                    dec = GateDecision(
                        accepted=False,
                        status="VOICE_REJECTED_BUSY",
                        reason="Agent is currently busy processing another task; non-query voice queued for execution",
                        cleaned_text=text,
                    )
                    self.last_rejection = dec
                    return dec

        # Gate 8: Meaningful Language, Addressivity & Noise Filtering
        tokens = norm_text.split()
        in_conversation = self.is_in_active_conversation(current_time)

        # Entity words that designate direct command targets or objects
        entity_words = {
            "chrome", "notepad", "calculator", "terminal", "powershell",
            "code", "spotify", "explorer", "weather", "date", "time", "youtube",
            "volume", "audio", "battery", "cpu", "ram", "memory", "screen",
            "window", "system", "task", "tasks", "alarm", "timer", "reminder"
        }
        has_entity = any(t in entity_words for t in tokens)
        has_assistant_name = any(t in {"spidy", "spidey", "spuddy", "spady", "speedy"} for t in tokens)

        if len(tokens) <= 2:
            # Short 1-2 word utterances:
            # 1. Exact match against LEGITIMATE_SHORT_COMMANDS
            is_legit_short = (norm_text in self.LEGITIMATE_SHORT_COMMANDS)

            # 2. Command action verbs: disambiguate physical/passive verbs
            has_action = False
            action_match = self.COMMAND_VERB_PATTERNS.search(norm_text)
            if action_match:
                matched_verb = action_match.group(1).lower()
                if matched_verb in self.AMBIGUOUS_PHYSICAL_VERBS:
                    # Ambiguous physical verbs (sit, stand, look, wait, hold, back, see)
                    # require an explicit entity, assistant address, or active conversation context
                    if has_entity or has_assistant_name:
                        has_action = True
                elif matched_verb in {"what", "who", "where", "when", "why", "how"}:
                    # Short question words in cold idle state require an entity target or assistant name
                    # In active conversation, questions like "What's that?" or "Why?" are accepted
                    if in_conversation or has_entity or has_assistant_name:
                        has_action = True
                else:
                    has_action = True

            # 3. Conversational greetings, politeness, acknowledgments, and assistant calls
            is_conversational = (
                norm_text in self.VALID_CONVERSATIONAL_WORDS
                or any(t in {"hi", "hello", "hey", "thanks", "yes", "no", "bye", "spidy"} for t in tokens)
                or bool(self.CONVERSATIONAL_INTENT_PATTERN.search(norm_text))
            )

            # 4. In active conversation, accept conversational follow-up questions
            if in_conversation and (is_conversational or has_action or is_legit_short or norm_text.endswith("?")):
                pass
            elif not (is_legit_short or has_action or has_entity or is_conversational):
                dec = GateDecision(
                    accepted=False,
                    status="VOICE_REJECTED_LOW_CONFIDENCE",
                    reason=f"Short 1-2 word phrase without recognizable conversational or command intent: '{text}'",
                    cleaned_text=text,
                )
                self.last_rejection = dec
                try:
                    from runtime_identity import telemetry
                    telemetry.log("BACKGROUND_NOISE_REJECTED", {"text": text, "status": dec.status, "reason": dec.reason})
                except Exception:
                    pass
                return dec
        else:
            # Multi-word utterances (3+ words)
            # In active conversation: accept natural conversational queries and follow-ups hands-free
            if in_conversation:
                pass
            else:
                # In Cold / Idle state: require evidence of intentional interaction
                is_direct_address_or_command = bool(self.DIRECT_ADDRESS_OR_COMMAND_PATTERNS.search(norm_text))
                has_action_verb = bool(self.COMMAND_VERB_PATTERNS.search(norm_text))
                is_greeting = bool(re.match(r"^(?:(?:hi|hello|hey|yo|greetings|dear)\b(?:\s+(?:spidy|there|friend|buddy))?|good\s+(?:morning|afternoon|evening|night|day))\b", norm_text, re.IGNORECASE))
                is_direct_interaction = (
                    has_assistant_name
                    or is_direct_address_or_command
                    or (has_action_verb and has_entity)
                    or is_greeting
                    or is_waiting_for_permission
                )

                if not is_direct_interaction:
                    dec = GateDecision(
                        accepted=False,
                        status="VOICE_REJECTED_UNADDRESSED_AMBIENT",
                        reason=f"Multi-word phrase in idle state lacks assistant address or command intent: '{text}'",
                        cleaned_text=text,
                    )
                    self.last_rejection = dec
                    try:
                        from runtime_identity import telemetry
                        telemetry.log("AMBIENT_SPEECH_REJECTED", {"text": text, "status": dec.status, "reason": dec.reason})
                    except Exception:
                        pass
                    return dec

        # All checks passed!
        self._pending_incomplete_prefix = None
        self.last_accepted_time = current_time
        self.extend_active_conversation(current_time)
        self._accepted_commands_history.append((norm_text, current_time))

        return GateDecision(
            accepted=True,
            status="VOICE_ACCEPTED",
            reason="Passed all quality and context gates",
            cleaned_text=text,
        )

    # API Alias
    validate_transcript = evaluate_transcript


# Singleton instance
transcript_quality_gate = TranscriptQualityGate()
