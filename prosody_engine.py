"""
SPIDY Voice — Conversational Prosody Engine & Audio Normalization Layer
=======================================================================
Transforms raw assistant responses into expressive, natural, adult female conversational prosody.

Pipeline:
Response Analyzer -> Delivery Profile Selection -> Sentence Segmentation ->
Prosody Planner -> Text Cadence Preparation -> Kokoro Neural TTS ->
Audio Normalization (RMS Leveling, Pop Elimination, Silence Trimming) -> Playback

Delivery Profiles:
- NEUTRAL: Standard clear, intelligent assistant cadence
- ACKNOWLEDGEMENT: Crisp, cheerful, conversational ("Got it", "Sure thing")
- QUESTION: Engaging, natural curiosity and upward inflection
- SUCCESS: Bright, energetic, confident ("Done! Chrome is open.")
- WARNING: Measured, composed, alert
- ERROR: Sympathetic, calm, clear ("Unfortunately, that didn't work.")
- THINKING: Reflective, steady ("Let me check that for you...")
- PROGRESS: Active, reassuring ("Downloading the report now...")
- URGENT: Fast, direct, focused ("Stopping all tasks immediately.")
- GREETING: Warm, friendly, welcoming ("Good morning! How can I help?")
"""

import enum
import io
import math
import re
import wave
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import numpy as np


class DeliveryProfile(enum.Enum):
    NEUTRAL = "NEUTRAL"
    ACKNOWLEDGEMENT = "ACKNOWLEDGEMENT"
    QUESTION = "QUESTION"
    SUCCESS = "SUCCESS"
    WARNING = "WARNING"
    ERROR = "ERROR"
    THINKING = "THINKING"
    PROGRESS = "PROGRESS"
    URGENT = "URGENT"
    GREETING = "GREETING"
    # Expressive emotional deliveries of the SAME SPIDY voice
    HAPPY = "HAPPY"
    EXCITED = "EXCITED"
    CURIOUS = "CURIOUS"
    EMPATHETIC = "EMPATHETIC"
    SAD = "SAD"
    CONFIDENT = "CONFIDENT"
    SERIOUS = "SERIOUS"
    PLAYFUL = "PLAYFUL"
    EXHAUSTED = "EXHAUSTED"
    FRUSTRATED = "FRUSTRATED"
    CONFUSED = "CONFUSED"
    SURPRISED = "SURPRISED"
    WORRIED = "WORRIED"
    CALM = "CALM"
    MOTIVATED = "MOTIVATED"


@dataclass
class SentencePlan:
    """Prepared sentence chunk with targeted prosody parameters."""
    text: str
    clean_spoken_text: str
    profile: DeliveryProfile
    target_speed: float
    pause_after_ms: int
    pitch_mod: float = 1.0
    pitch_hz: str = "+1Hz"
    volume: str = "+0%"


class ProsodyEngine:
    """
    Analyzes response text and applies controlled conversational prosody for Kokoro TTS.
    """

    # Distinct, natural speech-rate modulation (never cartoonish)
    PROFILE_SPEEDS: Dict[DeliveryProfile, float] = {
        DeliveryProfile.NEUTRAL: 1.00,
        DeliveryProfile.ACKNOWLEDGEMENT: 1.05,
        DeliveryProfile.QUESTION: 1.02,
        DeliveryProfile.SUCCESS: 1.05,
        DeliveryProfile.WARNING: 0.95,
        DeliveryProfile.ERROR: 0.93,
        DeliveryProfile.THINKING: 0.95,
        DeliveryProfile.PROGRESS: 1.02,
        DeliveryProfile.URGENT: 1.12,
        DeliveryProfile.GREETING: 1.04,
        DeliveryProfile.HAPPY: 1.07,
        DeliveryProfile.EXCITED: 1.14,
        DeliveryProfile.CURIOUS: 1.03,
        DeliveryProfile.EMPATHETIC: 0.92,
        DeliveryProfile.SAD: 0.86,
        DeliveryProfile.CONFIDENT: 1.01,
        DeliveryProfile.SERIOUS: 0.93,
        DeliveryProfile.PLAYFUL: 1.09,
        DeliveryProfile.EXHAUSTED: 0.82,
        DeliveryProfile.FRUSTRATED: 1.06,
        DeliveryProfile.CONFUSED: 0.94,
        DeliveryProfile.SURPRISED: 1.12,
        DeliveryProfile.WORRIED: 0.96,
        DeliveryProfile.CALM: 0.91,
        DeliveryProfile.MOTIVATED: 1.08,
    }

    # Meaningful pitch contour offsets (Hz) bounded to [-8Hz, +11Hz] — same SPIDY voice
    PROFILE_PITCHES: Dict[DeliveryProfile, str] = {
        DeliveryProfile.NEUTRAL: "+1Hz",
        DeliveryProfile.ACKNOWLEDGEMENT: "+3Hz",
        DeliveryProfile.QUESTION: "+6Hz",
        DeliveryProfile.SUCCESS: "+5Hz",
        DeliveryProfile.WARNING: "-2Hz",
        DeliveryProfile.ERROR: "-3Hz",
        DeliveryProfile.THINKING: "+1Hz",
        DeliveryProfile.PROGRESS: "+2Hz",
        DeliveryProfile.URGENT: "+3Hz",
        DeliveryProfile.GREETING: "+5Hz",
        DeliveryProfile.HAPPY: "+6Hz",
        DeliveryProfile.EXCITED: "+10Hz",
        DeliveryProfile.CURIOUS: "+7Hz",
        DeliveryProfile.EMPATHETIC: "-1Hz",
        DeliveryProfile.SAD: "-6Hz",
        DeliveryProfile.CONFIDENT: "-2Hz",
        DeliveryProfile.SERIOUS: "-5Hz",
        DeliveryProfile.PLAYFUL: "+8Hz",
        DeliveryProfile.EXHAUSTED: "-8Hz",
        DeliveryProfile.FRUSTRATED: "-4Hz",
        DeliveryProfile.CONFUSED: "+3Hz",
        DeliveryProfile.SURPRISED: "+11Hz",
        DeliveryProfile.WORRIED: "+2Hz",
        DeliveryProfile.CALM: "-2Hz",
        DeliveryProfile.MOTIVATED: "+5Hz",
    }

    # Real acoustic energy / volume modulation supported by Edge TTS
    PROFILE_VOLUMES: Dict[DeliveryProfile, str] = {
        DeliveryProfile.NEUTRAL: "+0%",
        DeliveryProfile.ACKNOWLEDGEMENT: "+2%",
        DeliveryProfile.QUESTION: "+2%",
        DeliveryProfile.SUCCESS: "+6%",
        DeliveryProfile.WARNING: "+4%",
        DeliveryProfile.ERROR: "-4%",
        DeliveryProfile.THINKING: "-4%",
        DeliveryProfile.PROGRESS: "+0%",
        DeliveryProfile.URGENT: "+10%",
        DeliveryProfile.GREETING: "+4%",
        DeliveryProfile.HAPPY: "+6%",
        DeliveryProfile.EXCITED: "+12%",
        DeliveryProfile.CURIOUS: "+2%",
        DeliveryProfile.EMPATHETIC: "-10%",
        DeliveryProfile.SAD: "-16%",
        DeliveryProfile.CONFIDENT: "+6%",
        DeliveryProfile.SERIOUS: "+2%",
        DeliveryProfile.PLAYFUL: "+5%",
        DeliveryProfile.EXHAUSTED: "-22%",
        DeliveryProfile.FRUSTRATED: "+8%",
        DeliveryProfile.CONFUSED: "-4%",
        DeliveryProfile.SURPRISED: "+10%",
        DeliveryProfile.WORRIED: "-8%",
        DeliveryProfile.CALM: "-8%",
        DeliveryProfile.MOTIVATED: "+10%",
    }

    # Inter-sentence breath pause durations (ms) per profile
    PROFILE_PAUSES_MS: Dict[DeliveryProfile, int] = {
        DeliveryProfile.NEUTRAL: 130,
        DeliveryProfile.ACKNOWLEDGEMENT: 95,
        DeliveryProfile.QUESTION: 150,
        DeliveryProfile.SUCCESS: 115,
        DeliveryProfile.WARNING: 180,
        DeliveryProfile.ERROR: 190,
        DeliveryProfile.THINKING: 195,
        DeliveryProfile.PROGRESS: 110,
        DeliveryProfile.URGENT: 70,
        DeliveryProfile.GREETING: 125,
        DeliveryProfile.HAPPY: 110,
        DeliveryProfile.EXCITED: 85,
        DeliveryProfile.CURIOUS: 145,
        DeliveryProfile.EMPATHETIC: 200,
        DeliveryProfile.SAD: 240,
        DeliveryProfile.CONFIDENT: 135,
        DeliveryProfile.SERIOUS: 185,
        DeliveryProfile.PLAYFUL: 100,
        DeliveryProfile.EXHAUSTED: 290,
        DeliveryProfile.FRUSTRATED: 115,
        DeliveryProfile.CONFUSED: 210,
        DeliveryProfile.SURPRISED: 90,
        DeliveryProfile.WORRIED: 190,
        DeliveryProfile.CALM: 215,
        DeliveryProfile.MOTIVATED: 95,
    }

    def __init__(self, default_voice: str = "af_heart"):
        self.default_voice = default_voice
        self.active_profile: DeliveryProfile = DeliveryProfile.NEUTRAL
        self.active_intensity: float = 0.0
        # Ephemeral bounded turn trajectory (in-memory only, never persisted)
        self._recent_emotions: List[Tuple[DeliveryProfile, float]] = []
        self._max_history: int = 4

    def reset_emotion(self, *, clear_history: bool = False) -> None:
        """Recover cleanly to NEUTRAL delivery (optionally clearing session trajectory)."""
        self.active_profile = DeliveryProfile.NEUTRAL
        self.active_intensity = 0.0
        if clear_history:
            self._recent_emotions.clear()

    def _scale_toward_neutral(self, prof: DeliveryProfile, intensity: float) -> Tuple[float, str, str]:
        """Blend target prosody smoothly toward NEUTRAL based on intensity [0.0..1.0]."""
        w = max(0.0, min(1.0, float(intensity)))
        n_spd = self.PROFILE_SPEEDS[DeliveryProfile.NEUTRAL]
        t_spd = self.PROFILE_SPEEDS.get(prof, n_spd)
        spd = round(n_spd + (t_spd - n_spd) * w, 3)

        def _parse_hz(v: str) -> int:
            return int(v.replace("Hz", "").replace("+", ""))

        def _parse_pct(v: str) -> int:
            return int(v.replace("%", "").replace("+", ""))

        n_hz = _parse_hz(self.PROFILE_PITCHES[DeliveryProfile.NEUTRAL])
        t_hz = _parse_hz(self.PROFILE_PITCHES.get(prof, "+1Hz"))
        hz = int(round(n_hz + (t_hz - n_hz) * w))
        pch = f"+{hz}Hz" if hz >= 0 else f"{hz}Hz"

        n_vol = _parse_pct(self.PROFILE_VOLUMES[DeliveryProfile.NEUTRAL])
        t_vol = _parse_pct(self.PROFILE_VOLUMES.get(prof, "+0%"))
        vol = int(round(n_vol + (t_vol - n_vol) * w))
        vol_str = f"+{vol}%" if vol >= 0 else f"{vol}%"
        return spd, pch, vol_str

    def infer_conversational_intent(
        self,
        user_text: str = "",
        assistant_text: str = "",
        context: Optional[Dict[str, Any]] = None,
    ) -> Tuple[DeliveryProfile, float]:
        """Determine (profile, intensity) from recent trajectory, user text, and reply."""
        combined_ctx = dict(context) if context else {}
        if user_text and "user_text" not in combined_ctx:
            combined_ctx["user_text"] = user_text

        u = (user_text or "").strip().lower()
        target = self.classify_response_emotion(assistant_text or user_text, combined_ctx)

        # Situational disappointment / recovery cues beyond isolated keywords
        if u and re.search(r"\b(?:failed (?:an|my|the) (?:exam|test|interview)|didn't get (?:the job|in)|got rejected|bombed (?:my|the))\b", u):
            if re.search(r"\b(?:another (?:chance|opportunity|try)|want to prepare|next time|try again|retake)\b", u):
                target = DeliveryProfile.MOTIVATED
            else:
                target = DeliveryProfile.EMPATHETIC
        elif u and re.search(r"\b(?:another (?:chance|opportunity|try)|want to prepare|ready to prepare|let's prepare|next time)\b", u):
            if self._recent_emotions and self._recent_emotions[-1][0] in (DeliveryProfile.EMPATHETIC, DeliveryProfile.SAD):
                target = DeliveryProfile.MOTIVATED
        elif u and re.search(r"\b(?:finally worked|fixed it|we did it|it works now|phew|what a relief)\b", u):
            if self._recent_emotions and self._recent_emotions[-1][0] in (DeliveryProfile.CALM, DeliveryProfile.FRUSTRATED, DeliveryProfile.WORRIED):
                target = DeliveryProfile.HAPPY
        elif u and re.search(r"\b(?:just kidding|only joking|jk\b|i'm teasing|haha)\b", u):
            target = DeliveryProfile.PLAYFUL

        if target == DeliveryProfile.NEUTRAL:
            self.active_profile = DeliveryProfile.NEUTRAL
            self.active_intensity = 0.0
            return DeliveryProfile.NEUTRAL, 0.0

        # Gradual transition damping: avoid abrupt emotional whiplash
        prev_prof = self._recent_emotions[-1][0] if self._recent_emotions else DeliveryProfile.NEUTRAL
        if prev_prof == target:
            intensity = 0.88
        elif prev_prof == DeliveryProfile.NEUTRAL:
            intensity = 0.72
        else:
            # Cross-emotion transition starts slightly restrained and natural
            intensity = 0.62

        self._recent_emotions.append((target, intensity))
        if len(self._recent_emotions) > self._max_history:
            self._recent_emotions.pop(0)
        self.active_profile = target
        self.active_intensity = intensity
        return target, intensity

    def get_response_tone_guidance(self, user_text: str = "") -> str:
        """Return a concise single-line tone hint for the LLM (empty when neutral)."""
        u = (user_text or "").strip().lower()
        if not u:
            return ""
        if re.search(r"\b(?:failed (?:an|my|the) (?:exam|test|interview)|got rejected|disappointed)\b", u):
            return "Respond gently and empathetically, without diagnosing or being overly dramatic."
        if re.search(r"\b(?:another (?:chance|opportunity|try)|want to prepare|ready to try again)\b", u):
            return "Respond with calm encouragement and practical, focused next steps."
        if re.search(r"\b(?:exhausted|tired|burnt out|drained|long day)\b", u):
            return "Keep your response brief, calm, and low-energy; avoid overwhelming detail."
        if re.search(r"\b(?:confused|lost|don't understand|unclear)\b", u):
            return "Explain patiently, step by step, in plain language."
        if re.search(r"\b(?:frustrated|stuck|keeps failing|still broken)\b", u):
            return "Stay calm, patient, and solution-focused without mirroring frustration."
        if re.search(r"\b(?:just kidding|only joking|jk\b)\b", u):
            return "Match the light-hearted tone warmly while staying helpful."
        return ""

    def classify_response_emotion(self, text: str, context: Optional[Dict[str, Any]] = None) -> DeliveryProfile:
        """Infer whole-response emotional intention using contextual scoring."""
        if not text:
            return DeliveryProfile.NEUTRAL

        if context and "profile" in context:
            p_val = context["profile"]
            if isinstance(p_val, DeliveryProfile):
                return p_val
            if isinstance(p_val, str) and p_val.upper() in DeliveryProfile.__members__:
                return DeliveryProfile[p_val.upper()]

        s = text.strip().lower()
        scores: Dict[DeliveryProfile, float] = {}

        def _bump(prof: DeliveryProfile, pts: float) -> None:
            scores[prof] = scores.get(prof, 0.0) + pts

        # Negation-aware guard so "I'm not happy about that error" never reads HAPPY
        has_negation = bool(re.search(r"\b(?:not|never|couldn't|can't|won't|didn't|unable|unfortunately|no luck)\b", s))

        # Excitement: strong positive energy + exclamation / breakthrough phrasing
        if re.search(r"\b(?:amazing|awesome|brilliant|incredible|fantastic|breakthrough|nailed it|woohoo|love that|finally worked)\b", s) and not has_negation:
            _bump(DeliveryProfile.EXCITED, 2.2)
        if s.count("!") >= 2 and not has_negation:
            _bump(DeliveryProfile.EXCITED, 1.0)

        # Happiness: warm, upbeat conversational tone
        if re.search(r"\b(?:happy|glad|great news|wonderful|pleased|delighted|enjoy|lovely|good to hear|nice work)\b", s) and not has_negation:
            _bump(DeliveryProfile.HAPPY, 2.0)

        # Playfulness: light banter, humor, teasing warmth
        if re.search(r"\b(?:haha|heh|kidding|joking|plot twist|sneaky|no pressure|fun fact|tiny problem|easy peasy)\b", s):
            _bump(DeliveryProfile.PLAYFUL, 2.1)

        # Empathy: gentle, reassuring support
        if re.search(r"\b(?:i hear you|that sounds (?:tough|hard|frustrating|stressful)|take your time|don't worry|it's okay|we'll figure it out|i'm here for you|totally understand)\b", s):
            _bump(DeliveryProfile.EMPATHETIC, 2.6)

        # Sadness: softer, restrained disappointment or loss
        if re.search(r"\b(?:sorry to hear|unfortunate|disappointing|miss(?:ed)? it|lost|sadly|heartbreaking|tough break|that hurts)\b", s):
            _bump(DeliveryProfile.SAD, 2.2)

        # Curiosity: genuinely interested, exploratory inquiry
        if re.search(r"\b(?:curious|interesting|wonder(?:ing)?|tell me more|how did that|what do you think|intriguing|explore)\b", s):
            _bump(DeliveryProfile.CURIOUS, 1.9)
        if s.endswith("?") and len(s) > 20:
            _bump(DeliveryProfile.CURIOUS, 0.9)

        # Confidence: clear, assured, decisive delivery
        if re.search(r"\b(?:verified|confirmed|certainly|absolutely|definitely|i've got this|all set|everything checks out|ready to go)\b", s) and not has_negation:
            _bump(DeliveryProfile.CONFIDENT, 1.9)

        # Serious explanation: structured analytical / safety / architectural reasoning
        if re.search(r"\b(?:important|critical|security|risk|architecture|because|therefore|however|trade-?off|root cause|carefully|warning)\b", s):
            _bump(DeliveryProfile.SERIOUS, 1.8)
        if len(s) >= 180 and s.count(".") >= 2 and not re.search(r"!$", s):
            _bump(DeliveryProfile.SERIOUS, 0.8)

        # Exhausted: low energy, tired, drained
        if re.search(r"\b(?:exhausted|tired|worn out|drained|burnt out|burned out|running on empty|so sleepy|need rest)\b", s):
            _bump(DeliveryProfile.EXHAUSTED, 2.6)

        # Frustrated: tension over repeated failures/blockers (restrained, never aggressive)
        if re.search(r"\b(?:frustrated|frustrating|stuck again|keeps failing|still broken|annoying|ugh)\b", s):
            _bump(DeliveryProfile.FRUSTRATED, 2.1)

        # Confused: uncertain, puzzling, needs clarity
        if re.search(r"\b(?:confused|unclear|not sure why|doesn't make sense|puzzling|weird behavior|wait what)\b", s):
            _bump(DeliveryProfile.CONFUSED, 2.1)

        # Surprised: unexpected discovery or reaction
        if re.search(r"\b(?:whoa|wow|unexpected|surprised|didn't expect|no way|hold on)\b", s):
            _bump(DeliveryProfile.SURPRISED, 2.1)

        # Worried: concern about potential issue or loss
        if re.search(r"\b(?:worried|concerned|afraid|might break|hope we didn't|careful there|nervous)\b", s):
            _bump(DeliveryProfile.WORRIED, 2.1)

        # Calm: steady, soothing, reassuring composure
        if re.search(r"\b(?:calmly|take a breath|slow down|no rush|steady|all calm|peaceful|let's take it step by step)\b", s):
            _bump(DeliveryProfile.CALM, 2.2)

        # Motivated: encouraging forward momentum
        if re.search(r"\b(?:let's do this|you've got this|keep going|great momentum|on a roll|ready to build|let's ship it)\b", s):
            _bump(DeliveryProfile.MOTIVATED, 2.2)

        # If caller supplied user_text, respond empathetically without mirroring negative tension
        if context and context.get("user_text"):
            u = str(context["user_text"]).strip().lower()
            if re.search(r"\b(?:frustrated|annoyed|stuck|keeps failing|hate this|broken)\b", u):
                # Calm & helpful response rather than becoming frustrated too
                scores.pop(DeliveryProfile.FRUSTRATED, None)
                _bump(DeliveryProfile.CALM, 1.8)
                _bump(DeliveryProfile.EMPATHETIC, 1.6)
            elif re.search(r"\b(?:exhausted|tired|sleepy|drained|burnt out|long day)\b", u):
                # Avoid overly energetic delivery when user is tired
                scores.pop(DeliveryProfile.EXCITED, None)
                scores.pop(DeliveryProfile.PLAYFUL, None)
                _bump(DeliveryProfile.CALM, 1.7)
            elif re.search(r"\b(?:confused|lost|don't understand|unclear)\b", u):
                _bump(DeliveryProfile.CALM, 1.4)
                _bump(DeliveryProfile.CONFIDENT, 1.1)

        if not scores:
            return self.classify_profile(text, context)

        best_prof, best_score = max(scores.items(), key=lambda kv: kv[1])
        if best_score < 1.2:
            return self.classify_profile(text, context)
        return best_prof

    def classify_profile(self, text: str, context: Optional[Dict[str, Any]] = None) -> DeliveryProfile:
        """Classify text intent into a subtle delivery profile."""
        if not text:
            return DeliveryProfile.NEUTRAL

        s = text.strip().lower()

        # Check explicit context hint if provided
        if context and "profile" in context:
            p_val = context["profile"]
            if isinstance(p_val, DeliveryProfile):
                return p_val
            if isinstance(p_val, str) and p_val.upper() in DeliveryProfile.__members__:
                return DeliveryProfile[p_val.upper()]

        # 1. Urgent / Stop
        if re.search(r"\b(?:stopping|cancelled|canceled|aborted|halting|emergency|immediate)\b", s):
            return DeliveryProfile.URGENT

        # 2. Greetings
        if re.search(r"\b(?:hello|hi\b|hey\b|good\s+(?:morning|afternoon|evening|day)|welcome)\b", s):
            return DeliveryProfile.GREETING

        # 3. Questions (ends with ? or interrogative)
        if s.endswith("?") or re.match(r"^(?:would you|do you|can you|should i|is there|shall we|are you|how (?:is|are|about)|what (?:is|are|do))\b", s):
            return DeliveryProfile.QUESTION

        # 4. Acknowledgements (short affirmations)
        if re.search(r"\b(?:sure|sure thing|got it|on it|will do|right away|understood|okay|all right|give me a second)\b", s):
            return DeliveryProfile.ACKNOWLEDGEMENT

        # 5. Success confirmations
        if re.search(r"\b(?:done|success|successfully|finished|completed|opened|launched|ready)\b", s) and not re.search(r"\b(?:not|couldn't|failed|unable)\b", s):
            return DeliveryProfile.SUCCESS

        # 6. Errors & failures
        if re.search(r"\b(?:failed|error|couldn't|cannot|unable|not found|unfortunately|sorry|denied)\b", s):
            return DeliveryProfile.ERROR

        # 7. Warnings
        if re.search(r"\b(?:warning|careful|caution|notice|note that|heads up|be aware)\b", s):
            return DeliveryProfile.WARNING

        # 8. Progress notices
        if re.search(r"\b(?:working on|downloading|processing|inspecting|analyzing|searching for|launching|starting)\b", s):
            return DeliveryProfile.PROGRESS

        # 9. Thinking / Checking
        if re.search(r"\b(?:let me (?:see|check|think|look)|checking|one moment)\b", s):
            return DeliveryProfile.THINKING

        return DeliveryProfile.NEUTRAL

    def expand_acronyms_for_tts(self, text: str) -> str:
        """Expand common acronyms for natural phonetic delivery."""
        acronyms = {
            r"\bUI\b": "user interface",
            r"\bGUI\b": "gooey",
            r"\bOS\b": "O S",
            r"\bCPU\b": "C P U",
            r"\bRAM\b": "R A M",
            r"\bGPU\b": "G P U",
            r"\bPID\b": "P I D",
            r"\bURL\b": "U R L",
            r"\bAPI\b": "A P I",
            r"\bSSD\b": "S S D",
            r"\bHDD\b": "hard drive",
            r"\bKB\b": "kilobytes",
            r"\bMB\b": "megabytes",
            r"\bGB\b": "gigabytes",
            r"\bTB\b": "terabytes",
            r"\bWiFi\b": "wi-fi",
            r"\bCLI\b": "command line",
        }
        res = text
        for pat, repl in acronyms.items():
            res = re.sub(pat, repl, res)
        return res

    def apply_prosody(self, text: str, context: Optional[Dict[str, Any]] = None) -> Tuple[str, DeliveryProfile, float]:
        """Apply prosody rules to a text segment. Returns (prepared_text, profile, speed)."""
        profile = self.classify_profile(text, context)
        prepared = self.prepare_tts_text(text, profile)
        speed = self.PROFILE_SPEEDS.get(profile, 1.0)
        return prepared, profile, speed

    def segment_sentences(self, text: str) -> List[str]:
        """Split spoken text into natural conversational sentence chunks."""
        if not text:
            return []

        # Clean whitespace
        t = re.sub(r"\s+", " ", text.strip())

        # Don't split on abbreviations (e.g., e.g., i.e., Mr., Mrs., Dr., vs., etc.)
        t = re.sub(r"\b([A-Za-z])\.([A-Za-z])\.", r"\1_\2_", t)
        t = re.sub(r"\b(vs|etc|dr|mr|mrs|ms|prof)\.", r"\1<dot>", t, flags=re.IGNORECASE)

        # Split on sentence terminals followed by space or capital
        raw_chunks = re.split(r'(?<=[.!?])\s+', t)

        sentences = []
        for c in raw_chunks:
            c = c.replace("_", ".").replace("<dot>", ".")
            c = c.strip()
            if c:
                sentences.append(c)

        return sentences

    def prepare_tts_text(self, sentence: str, profile: DeliveryProfile) -> str:
        """
        Prepares text for natural neural Kokoro TTS delivery:
        - Expands shorthand abbreviations
        - Replaces mechanical symbols
        - Adjusts cadence punctuation
        """
        s = sentence.strip()

        # Remove markdown bold/italics markers if any leaked through
        s = re.sub(r"[*_]{1,3}([^*_]+)[*_]{1,3}", r"\1", s)
        s = re.sub(r"`([^`]+)`", r"\1", s)

        # Replace dashes and colons with gentle commas for natural pause
        s = re.sub(r"\s*—\s*", ", ", s)
        s = re.sub(r"\s*--\s*", ", ", s)
        s = re.sub(r":\s+", ", ", s)

        # Expand common computer acronyms for natural spoken pronunciation
        acronyms = {
            r"\bUI\b": "user interface",
            r"\bGUI\b": "gooey",
            r"\bOS\b": "O S",
            r"\bCPU\b": "C P U",
            r"\bRAM\b": "ram",
            r"\bGPU\b": "G P U",
            r"\bPID\b": "P I D",
            r"\bURL\b": "U R L",
            r"\bAPI\b": "A P I",
            r"\bSSD\b": "S S D",
            r"\bHDD\b": "hard drive",
            r"\bKB\b": "kilobytes",
            r"\bMB\b": "megabytes",
            r"\bGB\b": "gigabytes",
            r"\bTB\b": "terabytes",
            r"\bWiFi\b": "wi-fi",
            r"\bCLI\b": "command line",
        }
        for pat, repl in acronyms.items():
            s = re.sub(pat, repl, s)

        # Clean multiple punctuation
        s = re.sub(r"\.{2,}", "...", s)
        s = re.sub(r"!{2,}", "!", s)
        s = re.sub(r"\?{2,}", "?", s)

        # If question profile but lacks question mark, ensure natural inflection
        if profile == DeliveryProfile.QUESTION and not s.endswith("?"):
            s += "?"

        return s

    def plan_speech(self, text: str, context: Optional[Dict[str, Any]] = None) -> List[SentencePlan]:
        """Convert a complete response into cohesive, emotionally aware sentence plans."""
        sentences = self.segment_sentences(text)
        if not sentences:
            self.active_profile = DeliveryProfile.NEUTRAL
            return []

        ctx = dict(context) if context else {}
        user_txt = str(ctx.get("user_text") or "")
        response_prof, intensity = self.infer_conversational_intent(user_txt, text, ctx)
        if intensity <= 0.0:
            intensity = 1.0

        plans: List[SentencePlan] = []
        for idx, s in enumerate(sentences):
            local_prof = self.classify_profile(s, ctx)
            # Keep the whole-response emotional intention coherent across sentence
            # boundaries; only an explicit URGENT stop/safety cue may override it.
            if local_prof == DeliveryProfile.URGENT:
                prof = local_prof
            elif response_prof != DeliveryProfile.NEUTRAL:
                prof = response_prof
            else:
                prof = local_prof
            clean_s = self.prepare_tts_text(s, prof)
            target_speed, pitch_hz, volume = self._scale_toward_neutral(prof, intensity)
            pause_after = self.PROFILE_PAUSES_MS.get(prof, 130)

            # If last sentence in response, slightly relax pause
            if idx == len(sentences) - 1:
                pause_after = 50

            plans.append(SentencePlan(
                text=s,
                clean_spoken_text=clean_s,
                profile=prof,
                target_speed=target_speed,
                pause_after_ms=pause_after,
                pitch_hz=pitch_hz,
                volume=volume,
            ))

        return plans


# ---------------------------------------------------------------------------
# Audio Normalization Engine
# ---------------------------------------------------------------------------

def normalize_audio_pcm(
    pcm_samples: np.ndarray,
    sample_rate: int = 24000,
    target_rms_db: float = -18.0,
    trim_silence: bool = True,
    apply_envelope: bool = True,
    pad_trailing_ms: float = 120.0,
) -> np.ndarray:
    """
    Applies high-fidelity audio normalization to Kokoro neural TTS output:
    1. Preserves natural acoustic decay & trailing phonemes (no abrupt tail cuts)
    2. Envelope soft ramp attack (5ms) and silky release (25ms) to eliminate clicks/pops
    3. Target RMS volume leveling measured on active speech region
    4. Soft-knee peak limiting to prevent clipping distortion
    5. Trailing acoustic cushion padding (120ms) to ensure complete Windows audio driver flushing
    """
    if len(pcm_samples) == 0:
        return pcm_samples

    samples = pcm_samples.astype(np.float32)

    # 1. Non-destructive silence trimming:
    # Trim leading silence to minimize latency while keeping 35ms natural pre-voicing attack
    if trim_silence and len(samples) > int(sample_rate * 0.1):
        abs_s = np.abs(samples)
        non_silent = np.where(abs_s > 0.003)[0]
        if len(non_silent) > 0:
            start_idx = max(0, non_silent[0] - int(sample_rate * 0.035))  # 35ms lead-in
            # Keep at least 250ms lead-out after last sample > 0.003 to preserve natural vocal decay
            end_idx = min(len(samples), non_silent[-1] + int(sample_rate * 0.250))
            samples = samples[start_idx:end_idx]

    if len(samples) == 0:
        return pcm_samples

    # 2. Envelope cosine fade-in (5ms) to guarantee zero DC offset / click at start
    if apply_envelope and len(samples) > int(sample_rate * 0.02):
        fade_in_len = int(sample_rate * 0.005)  # 5ms
        fade_in = 0.5 * (1.0 - np.cos(np.linspace(0, np.pi, fade_in_len)))
        samples[:fade_in_len] *= fade_in

        # Soft cosine fade-out at the end of active samples (25ms) for silk-smooth release
        fade_out_len = min(int(sample_rate * 0.025), len(samples) // 4)
        fade_out = 0.5 * (1.0 + np.cos(np.linspace(0, np.pi, fade_out_len)))
        samples[-fade_out_len:] *= fade_out

    # 3. RMS Volume Leveling (measured on active speech region)
    abs_active = np.abs(samples)
    active_samples = samples[abs_active > 0.005]
    if len(active_samples) > int(sample_rate * 0.05):
        current_rms = float(np.sqrt(np.mean(active_samples ** 2)))
    else:
        current_rms = float(np.sqrt(np.mean(samples ** 2)))

    if current_rms > 1e-4:
        target_rms = 10.0 ** (target_rms_db / 20.0)
        gain = target_rms / current_rms
        # Bound gain between 0.7x and 2.0x to avoid noise amplification
        gain = float(np.clip(gain, 0.7, 2.0))
        samples *= gain

    # 4. Soft-knee peak limiter (-0.5 dBFS ceiling = 0.944)
    ceiling = 0.944
    peak = float(np.max(np.abs(samples)))
    if peak > ceiling:
        samples = np.tanh(samples / ceiling) * ceiling

    samples = np.clip(samples, -1.0, 1.0)

    # 5. Acoustic cushion padding (120ms clean silence):
    # Prevents Windows audio driver / PortAudio / WinMM buffer truncation or speaker cone pops
    if pad_trailing_ms > 0:
        pad_len = int(sample_rate * (pad_trailing_ms / 1000.0))
        padding = np.zeros(pad_len, dtype=np.float32)
        samples = np.concatenate([samples, padding])

    return samples


def wav_bytes_from_samples(samples: np.ndarray, sample_rate: int = 24000) -> bytes:
    """Convert float32 samples [-1.0, 1.0] to standard 16-bit PCM WAV bytes."""
    pcm16 = (samples * 32767.0).astype(np.int16)
    bio = io.BytesIO()
    with wave.open(bio, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm16.tobytes())
    return bio.getvalue()
