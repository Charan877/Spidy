# SPIDY Voice — Cinematic Audio Control Surface Blueprint
**Design System:** daisyUI 5 & Tailwind CSS 4
**Architecture Root:** `D:\AI_Coding_Agent\SPIDY_VOICE`
**Reference Theme:** Obsidian Dark (`cyberpunk-noir` / `dim` palette with cyan `#00F0FF` and emerald `#10B981` accents)

---

## 1. Executive Summary & Aesthetic Direction

This blueprint details the frontend UI panel for SPIDY's real-time audio subsystem, unifying microphone capture, Voice Activity Detection (VAD), Neural TTS synthesis, PortAudio playback monitoring, and turn-by-turn latency telemetry into an interactive, glassmorphic control surface.

The visual identity is aligned with SPIDY's desktop companion aesthetic:
- **Surface Elevation:** Translucent bento-grid cards (`bg-base-200/60 backdrop-blur-xl border border-white/10 shadow-2xl`)
- **Active Accents:**
  - `primary`: Electric Cyan (`#00F0FF` / `color-mix(in srgb, var(--color-primary) 80%, black)`) — Audio routing & active signals
  - `accent`: Amber Glow (`#F59E0B`) — Working/Synthesizing state & volume range
  - `success`: Emerald Pulse (`#10B981`) — Confirmed user speech & active listening
  - `error`: Crimson Guard (`#EF4444`) — Interrupted state, hardware error, or clipping (>0.85 RMS)
  - `neutral`: Slate Obsidian (`#0F172A`) — Chassis backgrounds and control insets

---

## 2. Component Composition Matrix (daisyUI 5)

| Section | daisyUI 5 Components | Token Classes | Functional Role |
| :--- | :--- | :--- | :--- |
| **Header Bar** | `navbar`, `badge`, `status` | `bg-base-300/40`, `badge-success`, `status-dot` | Subsystem status, active session timer, and master mute toggle |
| **Microphone & VAD** | `card`, `radial-progress`, `badge` | `radial-progress text-primary`, `badge-outline` | Real-time RMS speech meter, SNR calculation, silence countdown |
| **TTS & Output** | `card`, `select`, `range`, `toggle` | `select-bordered`, `range-accent`, `toggle-primary` | Engine selection (Edge TTS / Kokoro), voice picker, speech rate |
| **Acoustic Guard** | `alert`, `toggle`, `tooltip` | `alert-info`, `toggle-warning`, `tooltip-bottom` | Echo suppression lock, acoustic barge-in switch, tail cooldown |
| **Latency Telemetry** | `timeline`, `steps`, `collapse` | `timeline timeline-vertical`, `step-primary`, `collapse-arrow` | Step-by-step latency breakdown (VAD $\rightarrow$ STT $\rightarrow$ Route $\rightarrow$ LLM $\rightarrow$ TTS $\rightarrow$ Playback) |
| **Quick Action Dock** | `dock`, `button`, `join` | `dock bg-base-300/80`, `btn-circle btn-primary` | Fast-path hardware test, flush buffer, mic reinit, test tone |

---

## 3. Component Details & Token Specs

### 3.1. Live Radial RMS VU Meter
```html
<div class="flex flex-col items-center justify-center p-4">
  <div class="relative flex items-center justify-center">
    <!-- Outer Glow Ambient Pulse -->
    <div class="absolute inset-0 rounded-full blur-xl bg-primary/20 animate-pulse"></div>
    <!-- DaisyUI Radial Progress (Responsive to PCM RMS amplitude 0..100) -->
    <div class="radial-progress text-primary font-mono text-xl shadow-lg border-4 border-base-300" 
         style="--value:42; --size:8rem; --thickness: 0.6rem;" 
         role="progressbar" 
         id="vad-rms-radial">
      42%
    </div>
  </div>
  <div class="mt-3 flex items-center gap-2">
    <span class="status status-success animate-ping"></span>
    <span class="text-xs font-semibold tracking-wider uppercase text-base-content/70">VAD Speech Confirmed</span>
  </div>
</div>
```

### 3.2. Hardware Gain & Output Volume Sliders
```html
<div class="space-y-4">
  <fieldset class="fieldset">
    <legend class="fieldset-legend text-xs font-medium text-base-content/80 flex justify-between">
      <span>Microphone Energy Sensitivity</span>
      <span class="font-mono text-primary text-xs" id="threshold-val">0.008 RMS</span>
    </legend>
    <input type="range" min="1" max="50" value="8" class="range range-xs range-primary" id="threshold-slider" />
    <div class="w-full flex justify-between text-[10px] px-1 text-base-content/50 font-mono">
      <span>Quiet (0.001)</span>
      <span>Default (0.008)</span>
      <span>Noisy (0.050)</span>
    </div>
  </fieldset>

  <fieldset class="fieldset">
    <legend class="fieldset-legend text-xs font-medium text-base-content/80 flex justify-between">
      <span>TTS Playback Volume</span>
      <span class="font-mono text-accent text-xs" id="volume-val">85%</span>
    </legend>
    <input type="range" min="0" max="100" value="85" class="range range-xs range-accent" id="volume-slider" />
  </fieldset>
</div>
```

### 3.3. Stage-by-Stage Latency Timeline
```html
<div class="collapse collapse-arrow bg-base-300/30 border border-white/5 rounded-box">
  <input type="checkbox" checked />
  <div class="collapse-title text-sm font-semibold flex items-center gap-2">
    <svg class="w-4 h-4 text-primary" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M13 10V3L4 14h7v7l9-11h-7z"/></svg>
    <span>Last Turn Latency Waterfall</span>
    <span class="badge badge-sm badge-neutral ml-auto font-mono text-accent" id="turn-total-badge">312.4ms E2E</span>
  </div>
  <div class="collapse-content">
    <ul class="timeline timeline-vertical timeline-compact text-xs font-mono">
      <li>
        <div class="timeline-start text-base-content/60">0ms</div>
        <div class="timeline-middle"><svg class="w-3.5 h-3.5 text-success" fill="currentColor" viewBox="0 0 20 20"><path fill-rule="evenodd" d="M10 18a8 8 0 100-16 8 8 0 000 16zm3.707-9.293a1 1 0 00-1.414-1.414L9 10.586 7.707 9.293a1 1 0 00-1.414 1.414l2 2a1 1 0 001.414 0l4-4z" clip-rule="evenodd"/></svg></div>
        <div class="timeline-end timeline-box bg-base-200/80 border-0 p-2">VAD Endpoint Lock <span class="text-primary font-bold">(800.0ms silence)</span></div>
        <hr class="bg-primary"/>
      </li>
      <li>
        <hr class="bg-primary"/>
        <div class="timeline-start text-base-content/60">+142ms</div>
        <div class="timeline-middle"><svg class="w-3.5 h-3.5 text-success" fill="currentColor" viewBox="0 0 20 20"><path fill-rule="evenodd" d="M10 18a8 8 0 100-16 8 8 0 000 16zm3.707-9.293a1 1 0 00-1.414-1.414L9 10.586 7.707 9.293a1 1 0 00-1.414 1.414l2 2a1 1 0 001.414 0l4-4z" clip-rule="evenodd"/></svg></div>
        <div class="timeline-end timeline-box bg-base-200/80 border-0 p-2">STT Transcription <span class="text-secondary font-bold">(142.1ms)</span></div>
        <hr class="bg-primary"/>
      </li>
      <li>
        <hr class="bg-primary"/>
        <div class="timeline-start text-base-content/60">+4ms</div>
        <div class="timeline-middle"><svg class="w-3.5 h-3.5 text-success" fill="currentColor" viewBox="0 0 20 20"><path fill-rule="evenodd" d="M10 18a8 8 0 100-16 8 8 0 000 16zm3.707-9.293a1 1 0 00-1.414-1.414L9 10.586 7.707 9.293a1 1 0 00-1.414 1.414l2 2a1 1 0 001.414 0l4-4z" clip-rule="evenodd"/></svg></div>
        <div class="timeline-end timeline-box bg-base-200/80 border-0 p-2">Intent Router <span class="text-info font-bold">(3.8ms fast-path)</span></div>
        <hr class="bg-primary"/>
      </li>
      <li>
        <hr class="bg-primary"/>
        <div class="timeline-start text-base-content/60">+166ms</div>
        <div class="timeline-middle"><svg class="w-3.5 h-3.5 text-accent" fill="currentColor" viewBox="0 0 20 20"><path fill-rule="evenodd" d="M10 18a8 8 0 100-16 8 8 0 000 16zm3.707-9.293a1 1 0 00-1.414-1.414L9 10.586 7.707 9.293a1 1 0 00-1.414 1.414l2 2a1 1 0 001.414 0l4-4z" clip-rule="evenodd"/></svg></div>
        <div class="timeline-end timeline-box bg-base-200/80 border-0 p-2">Neural TTS TTFB <span class="text-accent font-bold">(166.5ms)</span></div>
      </li>
    </ul>
  </div>
</div>
```

---

## 4. Integration Protocol with SPIDY Backend

1. **WebSocket Telemetry Stream:**
   Connects to `ws://127.0.0.1:8000/ws` and consumes `VoiceEventType` events:
   - `AUDIO_PLAYBACK_PROGRESS`: Updates live RMS radial meter and progress bar.
   - `SPEECH_CANDIDATE` / `SPEECH_CONFIRMED`: Flashes emerald badge on active user speech.
   - `AUDIO_PLAYBACK_INTERRUPTED`: Instantly triggers red pulse on barge-in indicator.
2. **REST Management Endpoints:**
   - `GET /audio/status`: Polled every 5s for device enumeration and health checks.
   - `POST /audio/reinitialize`: Triggered by "Reset Capture" button in the quick dock.
   - `POST /settings/audio`: Updates `energy_threshold`, `silence_timeout`, and preferred voice.
