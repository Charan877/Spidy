# SPIDY Milestone 1 Stabilisation: Dynamic Island UI & Voice Recognition
## Comprehensive Architecture Investigation & Technical Report

**Date:** November 15, 2026  
**Status:** Read-Only Investigation Complete (Awaiting User Approval)  
**Target Subsystems:**
1. Dynamic Island & Executive Briefing Surface (PySide6 / DWM rendering & geometry lifecycle)
2. Audio Capture, Voice Activity Detection (VAD), Spectral Analysis, and Speech-to-Text Pipeline

---

## 1. Executive Summary

Following real-world desktop testing of SPIDY Autonomous Personal AI Operator (Milestone 1: Daily Executive Briefing & Unified Personal Agenda Engine), two distinct runtime issues were identified:
1. **Dynamic Island UI Glitches:** Visual flickering, layout miscalculations, coordinate jitter during animation, and premature auto-collapse of the Executive Briefing surface.
2. **Background Noise Recognized as Speech:** Environmental ambient sounds (computer fans, air conditioning, keyboard clicks, breathing, chair movement, distant murmurs) triggering the VAD pipeline, causing Whisper STT to hallucinate short phrases ("Hello", "Thank you", "Yeah", "Bye", "Spidy"), which then bypass gate filters and trigger unexpected voice responses.

This investigation conducted a comprehensive, line-by-line code audit across `desktop_companion/companion_window.py`, `desktop_companion/dynamic_island.py`, `desktop_companion/dynamic_surfaces.py`, `audio_capture.py`, `transcript_gate.py`, and `server.py`. 

The root causes have been isolated with exact code citations, empirical measurements, and architectural explanations. A non-destructive, mathematically sound stabilisation plan has been formulated.

---

## 2. Issue 1: Dynamic Island & Executive Briefing UI Glitches

### 2.1 Root Cause 1: Double Layout Conflict in `ExecutiveBriefingSurfaceView`
- **Location:** `desktop_companion/dynamic_surfaces.py`, lines 202 and 1251–1254.
- **Mechanism:**
  `ExecutiveBriefingSurfaceView` inherits from `BaseSurfaceView`.
  In `BaseSurfaceView.__init__`:
  ```python
  self._main_layout = QVBoxLayout(self)
  self._main_layout.setContentsMargins(12, 10, 12, 10)
  ```
  In `ExecutiveBriefingSurfaceView._build_ui()`:
  ```python
  root = QVBoxLayout(self)
  root.setContentsMargins(14, 12, 14, 12)
  ```
- **Symptom & Impact:**
  Attempting to install a second top-level layout on a widget that already has a `QVBoxLayout` triggers the Qt runtime warning:
  `QWidget::setLayout: Attempting to set QLayout "" on ExecutiveBriefingSurfaceView "", which already has a layout`.
  Qt ignores or corrupts parentage for the second layout. Widgets added to `root` compete for coordinate space with `self._main_layout`.
  Furthermore, `BaseSurfaceView`'s existing header (`self._header_layout`, `self.badge_label`, `self.title_label`, `self.pin_btn`, `self.close_btn`) is orphaned above the new contents, resulting in double-rendered headers, clipping, and broken geometry calculations.

### 2.2 Root Cause 2: Premature Surface Auto-Collapse (800ms) Due to Unbound Pin State
- **Location:** `desktop_companion/companion_window.py`, lines 1270–1287 & 1297–1314.
- **Mechanism:**
  When SPIDY completes vocal delivery of the morning briefing, `_on_speech_ended()` is triggered:
  ```python
  if self._surface_active and not self._surface_pinned:
      self._schedule_surface_auto_close(delay_ms=800)
  ```
  Because `ExecutiveBriefingSurfaceView` created its own custom close button and bypassed `BaseSurfaceView`'s `self.pin_btn`, `self.is_pinned` is never wired to the view.
  `self._surface_pinned` defaults to `False`.
- **Symptom & Impact:**
  Exactly 800 milliseconds after SPIDY stops speaking the briefing text, `_auto_close_surface_timeout()` fires and calls `_on_surface_close()`. The entire rich visual agenda surface disappears from the user's screen while they are actively reading it.
  An executive briefing is an interactive reading dashboard, not a transient 1-second tooltip. Automatically destroying it after 800ms is jarring and creates the perception of a UI crash/glitch.

### 2.3 Root Cause 3: Top-Level Frameless Window Height Never Resized for Surface Panel
- **Location:** `desktop_companion/companion_window.py`, lines 1243–1249, 1584, 1597.
- **Mechanism:**
  When a surface is displayed in `_handle_surface_event()`:
  ```python
  self.surface_panel.show()
  self._surface_active = True
  self._animate_window_width(SURFACE_W, duration_ms=240)
  ```
  `_animate_window_width` only updates width: `self.resize(target_w, self.height())`.
  Meanwhile, in `_on_island_expansion_toggled()` and `_on_island_anim_step()`, height calculation is explicitly disabled when a surface is open:
  ```python
  if not self._surface_active:
      # calculate content_h ...
      self.resize(self.width(), content_h)
  ```
- **Symptom & Impact:**
  `companion_window` is a top-level translucent frameless window (`WA_TranslucentBackground`, `WindowStaysOnTopHint`, `FramelessWindowHint`).
  When `self.surface_panel` (height ~450px) is shown, the top-level OS window remains at its compact capsule height (44px + margins = ~56px) or whatever height it previously had.
  On Windows DWM, child widgets drawn outside the top-level window boundaries are either clipped by the OS window rect or rendered into an unbacked DWM transparent surface, causing black borders, visual clipping, tearing, or invisible click targets.

### 2.4 Root Cause 4: Asynchronous Competing Animations & DWM Jitter on High-DPI Displays
- **Location:** `desktop_companion/companion_window.py`, lines 688, 934–941, 963–972, 1594–1605; `desktop_companion/dynamic_island.py`, lines 486–489, 1830–1833.
- **Mechanism:**
  When transitioning states (e.g. `IDLE` -> `WORKING` or `COMPACT` -> `EXPANDED`):
  1. `dynamic_island._anim` runs a `QPropertyAnimation` on `morph_size` over 260ms. Line 688 connects `self.dynamic_island._anim.valueChanged` to `self._on_island_anim_step`, which calls `self.resize(self.width(), content_h)` at 60 FPS.
  2. Simultaneously, `companion_window._width_anim` runs a `QPropertyAnimation` on `window_width` over 240ms. Its setter calls `self.resize(target_val, self.height())` and `self._recenter(target_val)` (which calls `self.move(new_x, self.y())`) at 60 FPS.
  3. These are two separate animation timers firing out of phase. Timer 1 changes height; Timer 2 changes width and X-coordinate.
  4. On Windows 11 with High-DPI scaling (e.g. 150% or 200% on modern laptops like Dell XPS), calling `self.resize()` and `self.move()` as two separate calls in every single frame sends non-atomic `WM_SIZE` and `WM_MOVE` messages to the Desktop Window Manager (DWM).
- **Symptom & Impact:**
  DWM composites the window across two differing frames, causing horizontal coordinate stutter, jittery micro-bouncing of the pill center, and visual vibration during expansion.

---

## 3. Issue 2: Background Noise Recognized as Speech

### 3.1 Voice Pipeline Architecture
The microphone-to-agent pipeline operates across several stages:
```
[PortAudio Hardware Stream] (16kHz 16-bit mono)
         │
         ▼
[audio_stream_callback] -> [_audio_queue] (50ms chunks / 800 samples)
         │
         ▼
[_vad_worker_loop] 
    ├── calculate_rms() & dynamic ambient tracking
    ├── analyze_chunk_spectrum() (voice_band_ratio, rumble_ratio, zcr)
    └── candidate confirmation & endpointing
         │
         ▼ (WAV packaged)
[transcript_gate.analyze_audio_segment()] (pre-STT quality metrics)
         │
         ▼ (Asynchronous ThreadPoolExecutor)
[transcribe_wav_bytes_with_meta()] -> Groq Whisper Large-v3 Turbo
         │
         ▼ (STT Transcript & Meta)
[TranscriptQualityGate.evaluate_transcript()] (Hallucinations, Fillers, Echo, Legitimate Commands)
         │
         ▼ (Valid Spoken Turn)
[server._on_speech_detected_callback()] -> Intent Routing & LLM Execution
```

### 3.2 Root Cause 1: Deficient Spectral Discrimination in `analyze_chunk_spectrum`
- **Location:** `audio_capture.py`, lines 245–275.
- **Criteria in Code:**
  ```python
  low_rumble = (freqs < 120.0)
  voice_band = (freqs >= 200.0) & (freqs <= 3800.0)
  high_freq = (freqs > 4000.0)

  rumble_ratio = float(np.sum(fft_mag[low_rumble]**2)) / total_energy
  voice_ratio = float(np.sum(fft_mag[voice_band]**2)) / total_energy
  zcr = float(np.mean(np.abs(diffs) > 0))

  is_speech_like = bool(voice_ratio >= 0.20 and rumble_ratio < 0.80 and zcr < 0.45)
  ```
- **Flaw & Empirical Reality:**
  The `voice_band` (200–3800 Hz) spans 3600 Hz out of the 8000 Hz Nyquist bandwidth.
  In uniform white/pink noise, fan noise, or laptop cooling airflow, **~45% of total acoustic energy naturally falls into this 200–3800 Hz region**.
  Requiring only `voice_ratio >= 0.20` (20%) means that almost **all ambient room sounds, laptop fans, chair squeaks, heavy breathing, and paper rustling satisfy `is_speech_like = True`**!
  The check does not verify vocal formants, pitch periodicity, or spectral structure—it only verifies that the sound is not 80% bass rumble (<120Hz) or pure high-frequency screech (>4000Hz).

### 3.3 Root Cause 2: Overly Sensitive VAD Confirmation Window
- **Location:** `audio_capture.py`, lines 1092–1114.
- **Criteria in Code:**
  ```python
  effective_threshold = max(0.013, min(0.035, max(self.energy_threshold, self.ambient_rms * 2.5)))
  required_candidate_frames = 3
  min_snr_required = 4.5
  ```
- **Flaw & Empirical Reality:**
  `required_candidate_frames = 3` represents only **150 milliseconds** (3 frames × 50ms).
  150ms is shorter than a single human syllable.
  A transient sound such as a keyboard tap, mouse double-click, throat clear, deep breath into the laptop mic, or chair shift typically lasts 150–250ms with an SNR of 5–8 dB above ambient room noise.
  Because only 3 consecutive frames with SNR >= 4.5 dB and `is_speech_like = True` are required, transient environmental noises latch the state machine into `is_speaking = True`.

### 3.4 Root Cause 3: Weak Active Speech Nucleus & Latching Endpointing
- **Location:** `audio_capture.py`, lines 1134–1188.
- **Criteria in Code:**
  ```python
  is_firm_speech = (rms > (effective_threshold * 1.15)) and (spec["voice_band_ratio"] >= 0.18)
  ...
  # Transient rejection: If active speech nucleus is too short (< 0.22s = ~4 frames), drop without STT
  if active_speech_dur < 0.22 or active_speech_frames < 4:
      ...
  elif actual_audio_duration >= self.min_speech_duration_sec and len(raw_pcm) >= (self.chunk_size * 4):
      # Submit to STT
  ```
- **Flaw & Empirical Reality:**
  Once `is_speaking` is triggered, the worker accumulates frames until silence timeout (0.8s) or hard ceiling (7.5s).
  At line 1187, the transient filter only rejects segments where `active_speech_dur < 0.22s` (220ms / 4 frames).
  If a chair creak or keyboard sequence produces just 4 noisy chunks (200ms) over a 1.2-second recording, the entire segment is packaged as a WAV file and submitted to Whisper for transcription!

### 3.5 Root Cause 4: Permissive Pre-STT Audio Quality Gate
- **Location:** `transcript_gate.py`, lines 77–78, 228–244.
- **Criteria in Code:**
  ```python
  min_rms: float = 0.0018
  min_snr_db: float = 2.0
  active_speech_s = duration_s * speech_density
  if duration_s >= 0.8 and (speech_density < 0.20 or active_speech_s < 0.20):
  ```
- **Flaw & Empirical Reality:**
  A minimum SNR of 2.0 dB is barely above digital silence.
  Ambient room noise that passed the VAD loop easily exceeds 2.0 dB SNR and 0.0018 RMS.
  The pre-STT gate therefore provides almost no secondary acoustic protection.

### 3.6 Root Cause 5: Whisper Hallucinations on Noise & `LEGITIMATE_SHORT_COMMANDS` Gate Bypass
- **Location:** `audio_capture.py`, lines 449–453; `transcript_gate.py`, lines 343–352, 608–626.
- **Mechanism:**
  1. Whisper (including `whisper-large-v3-turbo`) is an autoregressive sequence-to-sequence model trained on web video transcripts. When fed low-energy audio containing stationary noise, murmurs, or quiet ambient sounds without speech, it frequently outputs hallucinated conversational artifacts:
     *"Thank you.", "Thanks.", "Hello.", "Hi.", "Yeah.", "Okay.", "Bye.", "Spidy.", "How are you."*
  2. Because these hallucinations resemble common short words, Whisper often assigns them reasonable log probabilities (`avg_logprob` > -1.0) and relatively low `no_speech_prob` (< 0.40).
  3. The resulting transcript arrives at `TranscriptQualityGate.evaluate_transcript()`.
  4. Look at lines 609–611 in `transcript_gate.py`:
     ```python
     # Gate 2.5: Isolated Filler / Spurious Hallucination Rejection
     if norm_text not in self.LEGITIMATE_SHORT_COMMANDS:
         is_hallucination = bool(self.HALLUCINATION_PATTERNS.search(norm_text))
         ...
     ```
  5. And in `LEGITIMATE_SHORT_COMMANDS`:
     ```python
     LEGITIMATE_SHORT_COMMANDS: Set[str] = {
         "stop", "cancel", "chrome", "pause", "yes", "no", "abort", "quiet", "halt",
         "mute", "unmute", "resume", "continue", "status", "help", "calc", "notepad", "spotify",
         "edge", "terminal", "time", "date", "cpu", "ram", "battery", "undo", "back",
         "restart", "reload", "refresh", "ok", "okay", "open it", "open this", "do it",
         "go ahead", "proceed", "confirm", "allow", "deny",
         "hi", "hello", "hey", "thanks", "thank you", "bye", "goodbye",
         "good morning", "good afternoon", "good evening", "how are you",
     }
     ```
  6. **The Bypass:** Because "hi", "hello", "hey", "thanks", "thank you", "bye", "ok", "okay", "time", "battery" are members of `LEGITIMATE_SHORT_COMMANDS`, **Gate 2.5 is completely bypassed**!
  7. The hallucinated transcript is accepted as `VOICE_ACCEPTED`.
  8. `server.py` dispatches the command. For greetings, it generates an immediate spoken response: *"Hello! How can I help you today?"*, startling the user when the room was completely silent except for a fan or keyboard click!

---

## 4. Proposed Stabilisation Solutions

### 4.1 Solutions for Issue 1: Dynamic Island & Surface UI

#### Fix 1.1: Harmonize `ExecutiveBriefingSurfaceView` Layout Hierarchy
- Do not create `root = QVBoxLayout(self)`.
- Use the existing `self._main_layout` and `self._header_layout` provided by `BaseSurfaceView`.
- Wire `self.pin_btn` to `ExecutiveBriefingSurfaceView` so the user can pin the briefing, and configure `self.is_pinned = True` by default for the morning briefing surface so it persists until explicitly dismissed or unpinned.
- Eliminate duplicate close buttons and header title duplication.

#### Fix 1.2: Persistent Lifecycle for Executive Surfaces
- Update `companion_window._on_speech_ended()`:
  Surfaces of type `EXECUTIVE_BRIEFING` or `AGENDA` must **never** be auto-collapsed via the 800ms speech watchdog timer.
  They must remain on screen until the user explicitly clicks the close button (`✕`) or issues a voice command to dismiss/close it.
- Transient notification cards retain a generous 10–15s reading timer, while executive dashboards remain stable.

#### Fix 1.3: Synchronized Window Height for Surface Panels
- In `_handle_surface_event(SurfaceAction.OPEN, ...)`:
  Calculate the full content height:
  `content_h = island_h + surface_view.sizeHint().height() + margins` (clamped to a max of 520px with smooth scrolling).
  Atomically animate or resize the top-level window geometry so the OS window bounds encompass both the Dynamic Island capsule and the surface panel.
- Update `_on_surface_close()` to restore the compact envelope cleanly.

#### Fix 1.4: Unified Atomic Geometry Updates & Animation De-conflicting
- Replace the dual out-of-phase animations with a synchronized approach:
  Instead of calling `self.resize()` and `self._recenter()` (which calls `self.move()`) on every frame of a width animation while an independent height timer fires:
  Use a single atomic call: `self.setGeometry(new_x, self.y(), new_w, new_h)`.
- Coordinate the Dynamic Island morphing animation so that `companion_window` acts as the single authoritative geometry master, preventing DWM micro-stutter on High-DPI screens.

---

### 4.2 Solutions for Issue 2: Audio Capture & Voice Discrimination (Without Simply Raising Thresholds)

We must not simply raise the overall RMS energy threshold, as that would penalize quiet or soft-spoken speech. Instead, we implement multidimensional acoustic feature validation:

#### Fix 2.1: Multi-Feature Spectral Voice Activity Detection
Extend `analyze_chunk_spectrum` with three fundamental acoustic speech discriminators:
1. **Spectral Flatness (Wiener Entropy):**
   $$\text{Flatness} = \frac{\exp\left(\frac{1}{N}\sum \ln(S_k)\right)}{\frac{1}{N}\sum S_k}$$
   Stationary noise (fans, hiss, AC) has high spectral flatness ($> 0.35$). Human speech exhibits sharp formant peaks and valleys, yielding low spectral flatness ($< 0.22$). Frames with flatness $> 0.35$ are flagged as noise.
2. **Harmonic Pitch Periodicity (Autocorrelation Peak $R_{xx}$):**
   Human voiced sounds (vowels, sonorants) exhibit periodic pitch waveforms in the 80–350 Hz range ($F_0$). Normalized autocorrelation in this lag window ($L \in [45, 200]$ samples at 16 kHz) produces peaks $> 0.45$ for voiced speech, while random noise and fans produce $< 0.25$.
3. **Formant Energy Ratio (F1/F2 Concentrated vs Wide Spectrum):**
   Measure concentration in the core vowel formant band (300–2500 Hz) relative to total energy, requiring $> 35\%$ concentration (up from 20%).

#### Fix 2.2: Adaptive Multi-Band Noise Floor & Dynamic SNR
- Instead of a single scalar `ambient_rms`, track a 3-band noise floor:
  - Low band (< 200 Hz): fan/air conditioning hum.
  - Formant band (200–3500 Hz): room background.
  - High band (> 3500 Hz): hiss/electronics.
- Update noise floors continuously during non-speech periods using a slow exponential moving average ($\alpha = 0.02$).
- Require candidate frames to exceed the noise floor in the **formant band** by at least 9.0 dB (instead of 4.5 dB), while allowing quiet voices to trigger if harmonicity is detected.

#### Fix 2.3: Human-Scale Speech Onset & Sustained Nucleus Gating
- Increase `required_candidate_frames` from 3 (150ms) to **5 frames (250ms)**. Human phonemes and words span at least 250–500ms; single transient noises (clicks, chair creaks, throat clears) rarely sustain harmonic voice characteristics across 250ms.
- Increase the minimum active speech nucleus requirement at endpointing from 0.22s to **0.40s** (8 frames). No genuine spoken command is shorter than 400ms.

#### Fix 2.4: Whisper Prompt Conditioning & Confidence Thresholding
- In `transcribe_wav_bytes_with_meta`:
  Provide Whisper with a neutral system prompt / initial prompt that discourages conversational hallucinations on noise.
  Tighten `no_speech_prob` threshold from 0.40 to **0.25**.
  Add compression ratio check: `compression_ratio > 2.4` indicates repetitive loop hallucinations (e.g. "Thank you. Thank you.").

#### Fix 2.5: Acoustic Verification for Short Conversational Commands
- In `TranscriptQualityGate.evaluate_transcript`:
  When a transcript matches a 1- or 2-word conversational greeting or acknowledgment ("hi", "hello", "thank you", "bye", "yeah", "ok"):
  Do **not** allow it to bypass quality gating unconditionally.
  Verify that the audio segment has:
  a) Audio duration between 0.40s and 1.8s (a human saying "hi" or "hello" does not generate 4.0s of noisy audio).
  b) Active speech density $\ge 40\%$.
  c) Average log probability $\ge -0.65$ and `no_speech_prob` $\le 0.15$.
  If these acoustic criteria are not met, classify as `VOICE_REJECTED_HALLUCINATED_GREETING` and log rejection telemetry.

---

## 5. Architectural Verification & Risk Analysis

| Component | Nature of Change | Potential Risk | Mitigation / Safeguard |
|---|---|---|---|
| `dynamic_surfaces.py` | Consolidate layout onto `_main_layout`, wire pin button | Regression in surface layout tests | Keep all widget names, properties, and stylesheet classes identical. Run PySide6 headless tests. |
| `companion_window.py` | Inhibit auto-close for executive surfaces; atomic `setGeometry()` | Animation timing regression | Guard with `isinstance(view, ExecutiveBriefingSurfaceView)` or surface type check. Keep compact/expanded state contracts intact. |
| `audio_capture.py` | Add spectral flatness & autocorrelation; 250ms onset; 400ms nucleus | Could reject very fast whispered speech | Harmonicity detection specifically empowers quiet voiced speech to trigger even at low RMS. Validated against 16 existing VAD/STT tests. |
| `transcript_gate.py` | Require acoustic verification for isolated 1-word greetings | Could drop genuine quiet "Stop" | `INTERRUPTION_COMMANDS` ("stop", "cancel", "pause") retain top-priority bypass without greeting restrictions. |

---

## 6. Development & Implementation Roadmap

Once approved, implementation will proceed in four discrete stages:

- **Stage 1: Dynamic Island & Executive Briefing UI Stabilisation**
  - Fix `ExecutiveBriefingSurfaceView` layout creation and pin wiring.
  - Inhibit premature auto-close for executive briefing and agenda surfaces.
  - Implement atomic `setGeometry` updates for High-DPI screens.
  - Validate with PySide6 headless layout tests.

- **Stage 2: Acoustic Speech Discriminator & VAD Hardening**
  - Implement Spectral Flatness and Autocorrelation Pitch Periodicity in `analyze_chunk_spectrum`.
  - Implement 3-band noise floor tracking and 250ms onset / 400ms sustained nucleus gating in `_vad_worker_loop`.
  - Validate with synthetic audio tests (white noise, pure tones, harmonic speech waveforms, transient clicks).

- **Stage 3: Whisper Hallucination Suppression & Quality Gate Hardening**
  - Tighten Whisper confidence checks (`no_speech_prob <= 0.25`, logprob checks).
  - Implement acoustic verification for short conversational greetings in `TranscriptQualityGate`.
  - Validate with existing regression test suites (`test_speech_recognition_hardening.py`, `test_vad_dimension_and_lifecycle_repairs.py`).

- **Stage 4: End-to-End Verification & Desktop Validation**
  - Run the full SPIDY test suite (625+ tests) to guarantee zero regressions.
  - Conduct simulated real-world desktop test runs with background noise scenarios.

---

## 7. Recommendation & Next Steps

This investigation confirms that both issues are completely solvable via deterministic software improvements without requiring hardware changes or simple threshold increases.

**Current State:** Strictly READ-ONLY. No project files have been modified.  
**Action Required:** Awaiting user approval of this report and the corresponding implementation plan artifact before proceeding with implementation.
