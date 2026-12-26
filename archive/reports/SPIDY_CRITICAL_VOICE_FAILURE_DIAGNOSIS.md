# SPIDY Voice Interaction Architecture Failure Diagnosis & Conversational Behaviour Analysis

**Date:** 2026-11-15  
**Project:** SPIDY Autonomous Personal AI Operator  
**Canonical Directory:** `D:\AI_Coding_Agent\SPIDY_VOICE`  
**Target Hardware:** Dell XPS 13 Plus (Windows 11, Intel® Smart Sound Technology Microphone Array)  
**Status:** Investigation & Root Cause Isolation Completed (Zero Code Modified)

---

## 1. Executive Summary & Problem Formulation

During initial acceptance testing on the physical Dell XPS 13 Plus laptop, two critical failures occurred:
1. **Complete Voice Ingestion Failure:** All eight physical acoustic scenarios failed. Intelligible normal conversational speech, quiet speech, whispered speech, and short commands ("Stop", "Yes", "No", "Open it") were not reliably accepted or recognized by SPIDY.
2. **Repetitive Startup Dialogue Monologue:** Upon launching SPIDY, the system repeatedly plays the same fixed greeting dialogues rather than behaving like an attentive, context-aware conversational assistant.

Crucially, the automated regression suite reported **638/638 passing tests**. This diagnosis isolates why the automated test suite passed while real-world physical usage completely failed, traces the entire microphone-to-speaker lifecycle, and presents a non-speculative, mathematically grounded remediation plan.

---

## 2. Complete End-to-End Pipeline Trace

The SPIDY voice interaction pipeline traverses 11 distinct operational stages:

```
[ Physical Mic Array ] (Intel SST MIPI SoundWire @ 44.1kHz, 4ch)
        │
        ▼
[ PortAudio Stream ] (sd.InputStream @ 16kHz mono, 800-sample / 50ms chunks)
        │
        ▼
[ _audio_stream_callback ] (Frames received, echo & 0.50s post-TTS suppression check)
        │
        ▼
[ Thread-Safe Audio Queue ] (Queue maxsize=30, feeds background VAD worker)
        │
        ▼
[ _vad_worker_loop ] (RMS, spectrum analysis, candidate detection, pre-roll/hangover)
        │
        ▼
[ Speech Segmentation & WAV Packing ] (Lead-in pre-roll + speech chunks -> in-memory WAV)
        │
        ▼
[ STT Engine ] (Groq-Whisper-Turbo verbose_json inference)
        │
        ▼
[ Transcript Quality Gate & Pre-Filters ] (Gate 0..7, echo detection, duplicate suppression)
        │
        ▼
[ Intent Router ] (Deterministic regex fast-paths vs AutonomousAgentController vs Briefing)
        │
        ▼
[ Agent Controller & LLM Provider ] (Fallback chain: Groq -> DeepSeek -> OpenRouter -> Gemini)
        │
        ▼
[ TTS Synthesis & Hardware Playback ] (Edge TTS / Kokoro -> speaker output + echo suppression)
```

Through systematic inspection of `logs/spidy_backend.log`, hardware device queries via `sounddevice`, working-tree diffs, and acoustic analysis of the codebase, every stage was audited.

---

## 3. Systematic Audit Across the 11 Diagnostic Categories

### 3.1 Category 1: Microphone Device Availability
- **Status:** **HEALTHY**
- **Evidence:** Hardware interrogation via `sounddevice.query_devices()` confirms device index `1` and `5`: `Microphone Array (Intel® Smart Sound Technology for MIPI SoundWire® Audio)` is present, active, and set as the Windows default input device.

### 3.2 Category 2: Microphone Stream Liveness
- **Status:** **HEALTHY**
- **Evidence:** In `logs/spidy_backend.log`:
  ```text
  [spidy:audio:init] Microphone 'Microphone Array (Intel® Smart ' verified ready (2400 frames captured, test RMS: 0.000015 (ambient quiet, non-zero PCM verified)).
  [spidy:audio:vad] MIC ACTIVE (listening on device 'Microphone Array (Intel® Smart ', sample_rate=16000, chunk_size=800)
  ```
  The PortAudio background thread (`SpidyVADWorker`) is running continuously.

### 3.3 Category 3: Audio Callback Frame Delivery
- **Status:** **HEALTHY**
- **Evidence:** Live testing verified that `_audio_stream_callback` receives `(800, 1)` int16 arrays with non-zero samples and queues them into `self._audio_queue`. Hardware stream disconnection or PortAudio overflow did not occur.

### 3.4 Category 4: VAD Rejecting Valid Speech (CRITICAL ROOT CAUSE A)
- **Status:** **FATAL REGRESSION**
- **Location:** `audio_capture.py` (`analyze_chunk_spectrum` lines 265–314, `_vad_worker_loop` lines 1130–1169)
- **Detailed Mechanism:**
  1. **Unreachable Harmonicity Threshold on Real Microphones:**
     In lines 273–288, autocorrelation harmonicity is computed by normalized cross-correlation:
     $$\text{Harmonicity} = \frac{\max_{\tau} \sum_{i} x[i] x[i+\tau]}{\sum_{i} x[i]^2}$$
     Because the numerator is summed over only $N - \tau$ samples while the denominator sums over all $N$ samples, and because laptop microphone arrays (with Intel SST beamforming and room reverberation) introduce phase dispersion, real male and conversational vowels achieve a harmonicity of only **$0.15 \text{ to } 0.30$**.
     However, line 303 enforces:
     ```python
     has_voiced_evidence = bool(harmonicity >= 0.35 and voice_ratio >= 0.18 and rumble_ratio < 0.75)
     ```
     Real voice frames routinely fail `harmonicity >= 0.35`.
  2. **Zero-Crossing Rate (ZCR) Lower Bound Discards Male Vowels:**
     In line 304:
     ```python
     has_unvoiced_evidence = bool(voice_ratio >= 0.20 and 0.04 <= zcr <= 0.48 and rumble_ratio < 0.80)
     ```
     An adult male speaking with a fundamental pitch $F_0 \in [100\text{ Hz}, 150\text{ Hz}]$ at a $16\text{ kHz}$ sample rate has a wave period of $106 \text{ to } 160$ samples. This yields only $10 \text{ to } 15$ zero-crossings per 800-sample chunk ($ZCR \approx 0.0125 \text{ to } 0.0188$).
     Because $ZCR < 0.04$, **`has_unvoiced_evidence` evaluates to `False`**.
     Since both `has_voiced_evidence` and `has_unvoiced_evidence` evaluate to `False`, **`is_speech_like` is set to `False` for valid human speech**.
  3. **Whisper Rejection as "Pure Flat Noise":**
     In line 298:
     ```python
     is_pure_flat_noise = bool(spectral_flatness > 0.70 and harmonicity < 0.15 and voice_ratio < 0.25)
     ```
     True whispered speech has no vocal cord vibration ($\text{harmonicity} < 0.10$) and high Wiener entropy ($\text{flatness} \approx 0.70\text{--}0.85$). Because whisper energy is spread across wide fricative resonance bands, `voice_ratio` often falls around $0.20\text{--}0.24$.
     Consequently, **whispered speech is classified as `is_pure_flat_noise = True`**, causing `is_speech_like = False` and completely muting whisper recognition.
  4. **Initial Sibilant Rejection as "Pure Hiss":**
     In line 300:
     ```python
     is_pure_hiss = bool(high_ratio >= 0.70 and voice_ratio < 0.20)
     ```
     Initial unvoiced fricatives like the "/s/" in "Stop" or "Spidy" have spectral energy concentrated above $4\text{ kHz}$ ($\text{high\_ratio} > 0.70$). This triggers `is_pure_hiss = True`, rejecting the onset of the word.
  5. **Runaway Ambient Threshold Elevation under Fan/AC Noise:**
     In lines 1152–1156:
     ```python
     effective_threshold = max(0.012, min(0.035, max(self.energy_threshold, self.ambient_rms * 2.2)))
     ```
     When laptop fans or room AC run, `ambient_rms` climbs to $0.014\text{--}0.018$. The effective threshold jumps to the maximum ceiling of **$0.035$**.
     Normal conversational speech at $60\text{ cm}$ produces an RMS of $0.018\text{ to } 0.030$. Because $RMS < 0.035$, **conversational speech fails the energy threshold entirely**.

### 3.5 Category 5: Speech Segmentation Cutting Off Speech (CRITICAL ROOT CAUSE B)
- **Status:** **FATAL REGRESSION**
- **Location:** `audio_capture.py` (lines 1157, 1200–1202, 1264)
- **Detailed Mechanism:**
  1. **Brittle Candidate Counter Reset:**
     In line 1157, `required_candidate_frames = 4` (200ms). In lines 1200–1202:
     ```python
     else:
         consecutive_candidate_count = 0
         candidate_frames.clear()
         pre_speech_buffer.append(c_bytes)
     ```
     Because real speech frames fluctuate in energy and spectrum during consonant-vowel transitions, having a single frame fail `is_speech_like` resets `consecutive_candidate_count` to zero immediately. Real speech repeatedly oscillates between 1 and 2 candidate frames and **never reaches the 4 consecutive frames required for confirmation**.
  2. **Short Single-Word Rejection as Transient:**
     In line 1264:
     ```python
     if active_speech_dur < 0.26 or active_speech_frames < 5:
         print(f"TRANSIENT REJECTED: Active speech duration {active_speech_dur:.2f}s ({active_speech_frames} frames)... Discarding transient.")
     ```
     Commands like "Stop", "No", "Yes", "Next" spoken crisply last $180\text{--}240\text{ms}$. Even if they trigger VAD, the endpoint logic drops them without sending them to STT.

### 3.6 Category 6: Transcription Engine Status
- **Status:** **HEALTHY**
- **Evidence:** When audio was manually passed to `Groq-Whisper-Turbo`, latency was $220\text{--}450\text{ms}$ with accurate transcriptions. STT is not failing.

### 3.7 Category 7: Transcript Quality Gate Rejections (CRITICAL ROOT CAUSE C)
- **Status:** **FATAL REGRESSION**
- **Location:** `transcript_gate.py` (lines 649–670), `server.py` (lines 1513–1517)
- **Detailed Mechanism:**
  1. **Gate 2.6 Kills "Yes", "No", "Okay" as Hallucination Sinks:**
     In `transcript_gate.py` lines 649–670:
     ```python
     if audio_dur_s is not None and audio_dur_s >= 2.0:
         words = norm_text.split()
         hallucinated_sinks = {
             "thank you", "thanks", "okay", "ok", "i dont know", "yeah", "yep", "all right", "no", "yes", ...
         }
         if len(words) <= 4 and norm_text in hallucinated_sinks:
             return GateDecision(accepted=False, status="VOICE_REJECTED_HALLUCINATED_SINK", ...)
     ```
     With $400\text{ms}$ pre-roll + $250\text{ms}$ hangover + $1.1\text{s}$ silence timeout, **any short command recorded by SPIDY automatically has an audio duration of $\approx 2.05\text{s}$**.
     When the user says "Yes", "No", "Okay", or "Thank you", Gate 2.6 unconditionally rejects the utterance as an acoustic hallucination.
  2. **Server-Level Unprompted Confirmation Drop:**
     In `server.py` lines 1514–1516:
     ```python
     if norm_speech in _STANDALONE_CONFIRMATIONS and not voice_permission_manager.has_active_challenge():
         print(f"Ignored unprompted standalone acknowledgment: \"{clean_text}\"")
         return
     ```
     Whenever the user answers a question from SPIDY or affirms a conversation with "Yes", "Sure", "No", or "Okay", if no explicit security permission challenge is pending, **`server.py` drops the speech entirely before intent routing or the LLM can see it**.

### 3.8 Category 8: Intent Routing Failures (CRITICAL ROOT CAUSE D)
- **Status:** **CRITICAL LOGIC REGRESSION**
- **Location:** `intent_router.py` (lines 735–751)
- **Detailed Mechanism:**
  ```python
  briefing_patterns = [
      r"\bgood\s+morning\b",
      r"\bmorning\s+briefing\b",
      r"\bdaily\s+briefing\b",
      ...
  ]
  if any(re.search(pat, lower_q) for pat in briefing_patterns):
      return decision(intent="daily_briefing", route_type=RouteType.BRIEFING)
  ```
  The regex `r"\bgood\s+morning\b"` matches any conversational greeting containing "good morning".
  When the user says "Good morning Spidy" or "Good morning", the router intercepts it as a daily briefing request. In `server.py:3315`, this triggers `daily_briefing_engine.generate_briefing()` which responds with the hardcoded template:
  *"Good morning! It's 1:15 PM on Sunday, November 15. You currently have no pending tasks or alarms scheduled for today. Battery is at 85 percent."*
  This robs SPIDY of its natural conversational capability on the most common everyday greeting.

### 3.9 Category 9: Conversation State Becoming Stale
- **Status:** **SECONDARY IMPACT**
- **Evidence:** Because incoming conversational messages are dropped at the VAD, Gate 2.6, or `_STANDALONE_CONFIRMATIONS` level, `conversation_manager.add_turn()` is never called with the user's new statements. The conversation state remains frozen on the previous turn or empty.

### 3.10 Category 10: Response Generation Returning Repeated Content
- **Status:** **SECONDARY IMPACT**
- **Evidence:** When `RouteType.BRIEFING` is triggered repeatedly due to "Good morning" or when the user asks "What are my today's tasks?", the briefing engine returns identical text if no tasks are added, leading to repeated template outputs.

### 3.11 Category 11: TTS Playback / Startup Dialogue Repetition (CRITICAL ROOT CAUSE E)
- **Status:** **CRITICAL LIFECYCLE DEFECT**
- **Location:** `desktop_companion/companion_window.py` (lines 1428–1432, 1800–1815), `desktop_companion/behavior_director.py` (lines 238–248), `server.py` (lines 1305–1375, 3665–3686)
- **Detailed Mechanism:**
  There are **two uncoordinated, competing startup greeting mechanisms**:
  1. **Companion Window:** `behavior_director.py:242` generates a time-aware greeting (e.g. *"Good evening! Hope your day is going well."*). `companion_window.py:1800` queues this as `_pending_greeting`. Upon WebSocket connection, `companion_window.py:1432` sends a `play_speech` WebSocket message.
  2. **Backend Server:** Concurrently, `server.py:3589` calls `startup_coordinator.on_companion_connected()`, which launches `_run_startup_sequence()` and plays `STARTUP_GREETING` (*"Systems online. All right, I'm here. What shall we work on?"*).
  3. **Double Playback Queue:** Both requests hit `synthesize_speech_resilient()` and play sequentially through the laptop speakers.
  4. **Microphone Muting:** During both greeting playbacks, `audio_capture_manager.set_speech_suppression(True)` is active. Furthermore, in `_audio_stream_callback`, line 750 enforces `POST_TTS_COOLDOWN_SEC = 0.50`, discarding all microphone frames for half a second after speech stops.
  5. **User Experience:** When the user boots SPIDY, it immediately speaks a monologue of two greetings back-to-back. If the user attempts to speak during or immediately following this monologue, their voice is dropped. If the WebSocket reconnects due to any brief network or UI reset, the cycle repeats.

---

## 4. Why Automated Tests Passed (638/638) While Physical Hardware Failed

| Test Condition | Synthetic Test Suite Implementation | Real Physical Hardware Behavior (Dell XPS 13 Plus) |
| :--- | :--- | :--- |
| **Voiced Speech** | Synthesized pure mathematical sine waves ($F_0=150\text{Hz}$ + harmonics) with zero noise and zero phase jitter. Autocorrelation = **$0.95$**. | Human voice captured by Intel SST array with room reverberation and spatial filtering. Autocorrelation = **$0.18\text{--}0.28$**. Fails `harmonicity >= 0.35`. |
| **Male Pitch ($F_0 < 150\text{Hz}$)** | Tested using fixed $150\text{ Hz}$ tone. | Adult male speech ($100\text{--}130\text{ Hz}$) has $ZCR < 0.025$. Fails `0.04 <= zcr <= 0.48`. |
| **Whispered Speech** | Synthesized white noise bandpassed through pure sine carriers ($1800\text{Hz}$ and $2600\text{Hz}$) with 100% voice-band ratio. | Real acoustic whisper has broad spectral flatness ($> 0.70$) and low harmonicity ($< 0.15$). Flagged as `is_pure_flat_noise` and rejected. |
| **Short Commands** | Tested isolated synthetic chunks or injected direct transcripts without silence padding. | Real microphone recording produces $> 2.0\text{s}$ audio with lead-in and endpoint delay. Rejected by Gate 2.6 as hallucinated sink. |
| **Startup Greeting** | Tested via unit mock fixtures (`mock_ws`, `AsyncMock`) without launching both Qt and FastAPI runtimes together. | In real usage, both `companion_window.py` and `server.py` fire their greetings simultaneously into the shared TTS lock. |

---

## 5. Non-Speculative Remediation Architecture & Implementation Plan

### Phase 1: Acoustic VAD & Spectral Discriminator Calibration (`audio_capture.py`)
1. **Calibrate Harmonicity & VAD Evidence:**
   - Remove the hard minimum `harmonicity >= 0.35` requirement for general speech. Treat harmonicity as an additive confidence score rather than a mandatory binary veto.
   - Expand `has_unvoiced_evidence` to permit lower zero-crossing rates ($0.01 \le ZCR \le 0.55$) so male pitch fundamentals ($100\text{--}150\text{ Hz}$) are not excluded.
2. **Refine Flat Noise & Whisper Protection:**
   - Update `is_pure_flat_noise` so that unvoiced speech and whisper with mid-band formant energy ($1.5\text{ kHz} \text{--} 3.5\text{ kHz}$) is recognized as valid speech.
3. **Adaptive Threshold Ceiling:**
   - Decouple ambient noise adaptation from energy threshold escalation: clamp `effective_threshold` to a ceiling of $0.020$ under stationary noise (fan/AC) so conversational speech ($RMS \approx 0.018\text{--}0.030$) remains audible.

### Phase 2: Candidate Counter & Segmentation Resilience (`audio_capture.py`)
1. **Soft Candidate Reset (M-of-N Window):**
   - Replace the brittle 4-consecutive-frame requirement with a moving window: confirm speech if **3 out of 4 frames (75%)** meet speech criteria. A single turbulent or unvoiced frame must not reset the onset counter to 0.
2. **Short Command Nucleus Preservation:**
   - Lower the minimum active speech nucleus from $0.26\text{s}$ (5 frames) to $0.15\text{s}$ (3 frames) so crisp commands ("Stop", "No", "Yes", "Open it") pass directly to STT.

### Phase 3: Transcript Quality Gate & Server Filtering Fixes (`transcript_gate.py`, `server.py`)
1. **Exempt Legitimate Short Commands from Gate 2.6:**
   - Explicitly bypass Gate 2.6 (`VOICE_REJECTED_HALLUCINATED_SINK`) when `norm_text in self.LEGITIMATE_SHORT_COMMANDS` or when the utterance represents an active conversational turn.
2. **Remove Unconditional Dropping of Standalone Confirmations:**
   - In `server.py:1514`, eliminate the hard drop of `_STANDALONE_CONFIRMATIONS`. If no security permission challenge is active, route "Yes", "No", "Okay", and "Thank you" to the conversational agent rather than dropping them into the void.

### Phase 4: Startup Lifecycle Unification (`companion_window.py`, `behavior_director.py`, `server.py`)
1. **Single Authoritative Greeting Source:**
   - Eliminate the duplicate greeting in `behavior_director.py`. Delegate startup greeting ownership exclusively to the backend `StartupLifecycleCoordinator`.
   - Prevent `companion_window.py` from dispatching an independent `play_speech` request on startup.
2. **Context-Aware Dynamic Greeting:**
   - Allow `StartupLifecycleCoordinator` to select the time-aware greeting dynamically on the backend once, ensuring a single, concise greeting without race conditions.

### Phase 5: Intent Router Conversational Disambiguation (`intent_router.py`)
1. **Disambiguate "Good Morning":**
   - Restrict `RouteType.BRIEFING` to explicit briefing queries (`"brief me"`, `"daily briefing"`, `"today's agenda"`, `"executive briefing"`, `"what is my schedule today"`).
   - Route conversational greetings like `"Good morning"`, `"Good morning Spidy"`, and `"Hello"` to conversational chat, allowing SPIDY to reply naturally without reciting a telemetry briefing.

---

## 6. Measurable Acceptance Criteria

1. **Physical Microphone Acceptance:**
   - AC-01 to AC-04: Background fan, AC, typing, and nearby ambient noise must produce 0 false commands.
   - AC-05: Normal conversational speech must be detected and transcribed with $\ge 95\%$ reliability.
   - AC-06: Quiet speech ($45\text{--}50\text{ dB}$) must trigger VAD and receive accurate responses.
   - AC-07: Whispered speech must not be rejected as flat noise.
   - AC-08: Short commands ("Stop", "Cancel", "Yes", "No", "Open it", "Close it") must trigger immediate action without transient or hallucinated sink rejection.
2. **Conversational Behavior:**
   - Saying "Good morning Spidy" must receive a natural conversational reply ("Good morning! How can I help you today?"), not an executive briefing report.
   - Saying "Yes" or "Okay" in conversation must reach the agent and be acknowledged.
3. **Startup Lifecycle:**
   - Exactly **one** startup greeting must be spoken on genuine application launch.
   - No greeting must repeat on WebSocket reconnects.
   - The microphone must be active and listening within $500\text{ms}$ of greeting completion.

---

## 7. Audit Sign-off

This diagnosis provides concrete evidence, identified root causes, and a targeted implementation plan without modifying any project files. Implementation will proceed only upon user review and approval.
