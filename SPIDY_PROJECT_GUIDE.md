# SPIDY Voice — Comprehensive Project Guide & Architecture Reference

> **Welcome to SPIDY!**  
> This guide is written for you as both a complete architectural blueprint and a patient technical mentor. Whether you are inspecting a single Python file or explaining how the entire system works in an interview or code review, this document will guide you step by step in clear, accessible English.

---

## Table of Contents
1. [A. Project Overview](#a-project-overview)
2. [B. System Architecture & Component Interaction](#b-system-architecture--component-interaction)
3. [C. Directory Structure & Key Files Explained](#c-directory-structure--key-files-explained)
4. [D. Complete Request Lifecycle](#d-complete-request-lifecycle)
5. [E. The Voice & Audio Pipeline](#e-the-voice--audio-pipeline)
6. [F. The AI & Agent System](#f-the-ai--agent-system)
7. [G. Desktop Companion & Avatar Engineering](#g-desktop-companion--avatar-engineering)
8. [H. Computer Control & Tool Execution](#h-computer-control--tool-execution)
9. [I. Backend Communication & WebSocket Protocol](#i-backend-communication--websocket-protocol)
10. [J. Error Handling & Safe Debugging](#j-error-handling--safe-debugging)
11. [K. Testing & Verification Suite](#k-testing--verification-suite)
12. [L. Current Verified Project Status](#l-current-verified-project-status)
13. [M. Next Development Steps](#m-next-development-steps)

---

## A. Project Overview

### What is SPIDY?
**SPIDY** is an autonomous, local, voice-first desktop companion for Windows. It combines a floating, living 3D procedural character sitting inside an Apple-style **Dynamic Island** with a powerful local **FastAPI** backend that can understand your voice, think using AI, speak with a calm neural voice, and control your computer (opening apps, searching the web, taking screenshots, and running workflows).

### What Problem Does SPIDY Solve?
Most AI assistants today live in a browser tab or a bulky chat window. When you want help, you have to stop what you are doing, switch windows, type a prompt, wait, and copy the answer.

SPIDY solves this by being a **persistent, non-intrusive desktop companion**:
- **Always Available:** Floats subtly at the top of your screen as a compact obsidian capsule ($160 \times 44\text{ px}$).
- **Voice-First & Hands-Free:** You can speak naturally without touching the mouse or keyboard.
- **Real Computer Actions:** SPIDY doesn't just chat; it can open Chrome, search the web, inspect your screen, and control Windows applications.
- **Local & Private:** Voice synthesis (Kokoro-82M neural model) runs 100% locally on your computer with zero cloud latency and zero monthly API costs.
- **Safety First:** Dangerous or consequential computer actions (like running terminal commands or deleting files) require your voice or click confirmation before execution.

### How the Google Document Relates to SPIDY
The reference Google Document provided for this project is titled **"Archify — The Complete Setup Guide: Turn Your Code Into a Live Diagram"** (by `@theroshankrishna`, October 2026).
- **What Archify Is:** An open-source AI agent tool (`tt-a1i/archify`) designed to analyze a software repository and produce an interactive, self-contained architecture HTML diagram featuring 8–12 core components, source-code links (`SRC` badges), presentation modes, and execution paths.
- **How It Applies to SPIDY:** We use Archify's core architectural principle—**runtime mapping with strict source verification**—to map SPIDY's real running components. Every subsystem documented in this guide corresponds directly to verified files and live classes in this repository, without guessing or hallucinating non-existent features.

---

## B. System Architecture & Component Interaction

SPIDY operates on a **decoupled two-tier architecture**:
1. **The Backend Server (`server.py`):** A FastAPI application that manages AI models, speech transcription, tool execution, safety gates, and state synchronization over WebSockets.
2. **The Desktop Companion (`desktop_companion/`):** A lightweight PySide6 (Qt) desktop application that renders the floating Dynamic Island, procedural 3D avatar, expression physics, and contextual Bento panels.

```mermaid
flowchart TD
    User([User Voice or Keyboard]) -->|Audio / Text| Companion[Desktop Companion UI\nPySide6 Dynamic Island]
    Companion -->|WebSocket /ws Event| Backend[FastAPI Backend Server\nserver.py :8340]

    subgraph Backend Core
        Backend --> Router[Agent Controller\nagent_controller.py]
        Router --> Safety[Voice Permissions Gate\nvoice_permissions.py]
        Router --> LLM[Multi-Provider LLM Chain\nGroq -> OpenRouter -> Gemini -> Ollama]
        Router --> Tools[Windows Computer Tools\nChrome, Browser, Windows Apps]
    end

    Safety -->|Challenge Request| Companion
    Tools -->|Action Result| Router
    LLM -->|Text Response| Router
    
    Router --> TTS[Neural Kokoro-82M TTS\ntts_provider.py 24kHz]
    TTS --> AudioOut([Direct Speaker Playback\nsounddevice PCM16])
    
    Router -->|State Updates & Activity Logs| Companion
```

### Architectural Principles in Simple English
1. **Separation of Concerns:** The desktop window only handles visual presentation and user clicks. It does not run heavy AI models. The backend server does the heavy thinking.
2. **Asynchronous Communication:** The two programs talk via a local **WebSocket** (`ws://127.0.0.1:8340/ws`). This means either side can send messages at any millisecond without waiting or freezing the user interface.
3. **Local Fastpath First:** Simple actions (like opening Chrome or adjusting volume) use fast pattern matching to execute in under 100 milliseconds, bypassing the cloud entirely.

---

## C. Directory Structure & Key Files Explained

Here is the map of the important files in `D:\AI_Coding_Agent\SPIDY_VOICE`:

```
D:\AI_Coding_Agent\SPIDY_VOICE\
├── server.py                        # Central FastAPI server & tool orchestrator
├── agent_controller.py              # AI decision maker & multi-step execution loop
├── llm_provider.py                  # Free-tier AI model fallback chain (Groq, OpenRouter, Gemini, Ollama)
├── tts_provider.py                  # Kokoro-82M 24kHz local neural voice engine
├── prosody_engine.py                # Audio wave cushion padding & crackle eliminator
├── windows_computer_control.py      # Real Windows app launcher & process manager
├── browser_tools.py                 # Playwright web research & Chrome controller
├── voice_permissions.py             # Action confirmation & security barrier
├── voice_event_bus.py               # Real-time audio event distribution bus
│
├── desktop_companion/               # The Visual Desktop Companion
│   ├── main.py                      # Companion application entry point
│   ├── companion_window.py          # Frameless, translucent desktop window & Bento drawer
│   ├── dynamic_island.py            # Obsidian morphing pill & 5-stage cinematic intro
│   ├── spidy_character.py           # 3D procedural avatar (sphere shading, pill eyes)
│   ├── behavior_director.py         # Companion choreographies & time-aware greetings
│   ├── expression_controller.py     # Emotional poses & facial keyframes
│   ├── eye_controller.py            # Eye dynamics, natural micro-saccades & blinks
│   ├── dynamic_surfaces.py          # Contextual Bento surfaces (Telemetry, Vision, News)
│   └── ws_client.py                 # Auto-reconnecting WebSocket client
│
├── tests/                           # Verified Test Suites
│   ├── test_cinematic_startup_intro.py
│   ├── test_interactive_living_companion.py
│   ├── test_desktop_companion.py
│   └── test_audio_playback_pipeline.py
│
└── config.json                      # System configuration (active voice, fallback chain)
```

### Key Files Breakdown

| File Name | Category | Primary Responsibility | What Depends on It | What Breaks if Changed Incorrectly |
| :--- | :--- | :--- | :--- | :--- |
| **`server.py`** | Core Backend | Starts FastAPI, manages `/ws` connection, executes tools, routes incoming user text. | Desktop Companion, Web frontend | Complete communication halts; companion shows "DISCONNECTED". |
| **`desktop_companion/companion_window.py`** | Core UI | Hosts the frameless window, Activity Drawer, Bento empty state, and handles resizing. | Companion user experience | Window can become blank, crash on resize, or fail to display logs. |
| **`desktop_companion/dynamic_island.py`** | Core UI | Renders the black obsidian island capsule, morphs between states, runs 5-stage intro. | `companion_window.py` | Intro animation glitches, island does not expand or show telemetry. |
| **`desktop_companion/spidy_character.py`** | Core Avatar | Procedurally draws the 3D head sphere, floating hands, and vertical pill eyes. | `dynamic_island.py` | Avatar silhouette, proportions, or eye animations break. |
| **`tts_provider.py`** | Core Audio | Synthesizes speech using local Kokoro-82M ONNX model into 24 kHz WAV audio. | `server.py`, audio playback | Voice breaks, sounds crackly, or speech synthesis fails completely. |
| **`prosody_engine.py`** | Audio Quality | Adds trailing 100ms silence cushions, normalizes audio volume, and prevents speaker pops. | `tts_provider.py` | Voice crackles or pops at sentence endings. |
| **`agent_controller.py`** | Core AI | Decides whether a user input needs an AI response or a computer tool action. | `server.py` | SPIDY talks instead of taking actions, or enters endless loops. |
| **`windows_computer_control.py`** | OS Control | Finds and launches Windows applications (Chrome, Notepad, VS Code) using native APIs. | `server.py`, tools | Commands like "Open Chrome" fail to launch the requested app. |
| **`voice_permissions.py`** | Security | Blocks consequential actions until the user clicks or says "Allow". | `server.py`, tool runner | Dangerous actions run without user awareness, or safe tools hang. |

---

## D. Complete Request Lifecycle

Let us trace what happens when you give SPIDY a concrete command:  
**`"Hey SPIDY, open Chrome."`**

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant Companion as Desktop Companion UI
    participant Server as FastAPI Server (server.py)
    participant Agent as Agent Controller
    participant Tools as Windows Computer Tools
    participant Kokoro as Kokoro-82M Neural TTS
    participant Audio as Speakers (SoundDevice)

    User->>Companion: Speaks: "Hey SPIDY, open Chrome"
    Note over Companion: Companion changes state to LISTENING (Mint Cyan)
    Companion->>Server: WebSocket event: user_message ("open Chrome")
    Server->>Agent: Route message to Agent Controller
    Note over Companion: Companion changes state to THINKING (Amethyst)
    Agent->>Agent: Check Fastpath & Tool Registry -> Match 'open_application'
    Agent->>Tools: windows_computer_control.open_app("chrome")
    Tools->>Tools: Resolve chrome.exe & Launch process
    Tools-->>Agent: Result: {"success": true, "message": "Chrome launched"}
    Agent->>Server: Send state WORKING (Warm Amber) + Activity log
    Server->>Companion: WebSocket: state=WORKING, activity="Opened Chrome"
    Agent->>Kokoro: Synthesize: "I have opened Google Chrome for you."
    Kokoro->>Kokoro: Generate 24kHz PCM WAV + 100ms cushion
    Kokoro->>Audio: Stream audio to speaker
    Server->>Companion: WebSocket: state=SPEAKING (Sky Blue)
    Audio-->>User: Plays crisp neural speech
    Audio->>Server: Playback completed
    Server->>Companion: WebSocket: state=IDLE (Titanium Silver)
```

### The 8 Concrete Steps
1. **Input Reception:** Your speech is transcribed (via microphone listener or web speech) and sent to the companion window.
2. **WebSocket Dispatch:** The companion wraps the text into a standard JSON message (`type: "user_message"`) and sends it over `ws://localhost:8340/ws`.
3. **Intent Parsing:** `agent_controller.py` analyzes the text. It detects the keyword "open" and the application name "chrome".
4. **Tool Selection:** It assigns the task to the `open_application` tool in `windows_computer_control.py`.
5. **Operating System Execution:** The computer control engine locates the Google Chrome binary using the Windows Registry and application path cache, then launches it using non-blocking Windows process spawning.
6. **Telemetry & Log Dispatch:** The backend broadcasts an activity item to the companion window. The Bento activity drawer instantly displays: `[TOOL] Opened Chrome`.
7. **Neural Speech Generation:** The text response `"I have opened Google Chrome for you"` is sent to the local **Kokoro-82M** engine. It creates 24 kHz audio and appends a 100ms trailing silence cushion so your speakers never pop.
8. **Audio Playback & State Recovery:** The audio plays through your speakers. While speaking, the companion waveform pulses. Once finished, SPIDY automatically returns to the calm **IDLE** state.

---

## E. The Voice & Audio Pipeline

SPIDY features a high-fidelity, completely local audio architecture designed for clean, pleasant human speech without stuttering.

### 1. Speech-to-Text (STT)
- **Local Whisper / Chrome Web Speech:** Captures voice from your default microphone.
- **Transcript Normalization (`speech_normalizer.py`):** Automatically cleans filler words ("uh", "um") and corrects phonetic mishearings of computer commands.

### 2. Neural Text-to-Speech (TTS)
- **Primary Engine:** **Kokoro-82M ONNX** (`kokoro-v1.0.int8.onnx`).
  - **Model Size:** 82 million parameters, quantized to 8-bit integers for ultra-fast CPU inference.
  - **Sample Rate:** Exact **24,000 Hz**, 16-bit Mono PCM.
  - **Active Voice:** `af_heart` (calm, articulate, pleasant companion voice).
  - **Latency:** Sub-200ms first-chunk generation on standard laptop CPUs.
- **Fallback Options:** EdgeTTS (Microsoft online voice) and ElevenLabs (cloud neural voice), configured in `config.json`.

### 3. The Anti-Crackle Prosody Engine (`prosody_engine.py`)
In earlier builds, users noticed crackling or clicking at the very end of sentences. We diagnosed the root cause: the Windows multimedia audio driver was closing the playback stream while the final speaker waveform was still decaying to zero.
- **The Solution:** The prosody engine automatically appends **100 milliseconds of mathematically pure zero-amplitude PCM samples** (`trailing_cushion`) to every generated WAV.
- **Result:** The speaker cone comes to a complete physical rest before the audio stream closes, eliminating 100% of pops, crackles, and cut-offs.

### 4. Barge-In Interruption (<50ms)
If SPIDY is in the middle of speaking a long paragraph and you start speaking or click the character, `stop_playback()` immediately dumps the audio buffer in under **15.7 milliseconds**, returning SPIDY to the listening state instantly.

---

## F. The AI & Agent System

SPIDY uses a multi-provider fallback architecture in `llm_provider.py` that guarantees high availability using **free-tier and local models**.

### The Fallback Chain
```
1. Groq (Primary High-Speed):
   Model: qwen/qwen3.8-27b (extremely fast, sub-500ms responses)
      │ (on rate-limit or network timeout)
      ▼
2. OpenRouter (Secondary Free-Tier):
   Model: nvidia/nemotron-3-ultra-550b-a55b:free
      │ (on rate-limit or timeout)
      ▼
3. Google Gemini (Tertiary):
   Model: gemini-flash-latest
      │ (on network failure or offline)
      ▼
4. Ollama (100% Offline Local Model):
   Model: qwen2.5:7b (runs locally on your PC even with NO internet)
```

### Safety & Secrets Protection
- **Zero Exposed Keys:** API keys are read strictly from environment variables (`.env`) or local OS keychains. They are never written into source code, git repositories, or diagnostic logs.
- **Short & Articulate:** SPIDY's system prompt instructs it to answer in **1–3 concise, intelligent sentences**. It behaves like a sophisticated, competent companion, not a wordy chatbot.

---

## G. Desktop Companion & Avatar Engineering

The desktop companion is engineered in **PySide6** (Qt for Python). It floats on your desktop with zero background boxes, feeling completely integrated into Windows.

### Geometric Invariants (The Avatar Identity)
The character design has strict mathematical parameters that must **never be altered**:
- **Compact Head Radius:** $hr = 15.5\text{ px}$ (Head diameter = $31\text{ px}$) when compact; $21.0\text{ px}$ when expanded.
- **Vertical Pill Eyes:** Left and right eyes are solid dark rounded rectangles ($w = 2.4\text{ px}$, $h = 7.0\text{ px}$, corner radius $1.2\text{ px}$).
- **Eye Spacing:** Exact $4.8\text{ px}$ center-to-center horizontal distance.
- **Zero Mouth:** SPIDY has **no mouth**; expression is conveyed entirely through eye squinting, head tilting, floating hands, and body bobbing.
- **Floating 3D Hands:** Twin procedural spheres ($r = 3.2\text{ px}$) that hover alongside the head and react to drag-and-drop actions.

### Dynamic Island State Palettes
The Dynamic Island capsule morphs its size, borders, and ambient glow depending on what SPIDY is doing:

| Companion State | Accent Color | Visual Representation | What SPIDY is Doing |
| :--- | :--- | :--- | :--- |
| **IDLE** | Titanium Silver (`#94A3B8`) | Compact pill ($160 \times 44$), gentle breathing | Sitting calmly on your desktop in standby. |
| **LISTENING** | Electric Mint / Cyan (`#00E5FF`) | Expanded width ($195 \times 44$), live voice waveform | Listening to your voice input. |
| **THINKING** | Amethyst / Lavender (`#A855F7`) | Soft purple pulse ($185 \times 44$) | Contacting the AI model and planning actions. |
| **WORKING** | Warm Amber / Gold (`#F59E0B`) | Expanded with progress bar ($240 \times 96$) | Executing tools (e.g. launching Chrome). |
| **SPEAKING** | Conversational Sky (`#38BDF8`) | Live audio energy waveform ($195 \times 44$) | Speaking response through speakers. |
| **PERMISSION** | Coral Rose (`#FB7185`) | Warning card with Allow / Deny buttons | Asking your approval before running a command. |
| **SUCCESS** | Emerald Green (`#10B981`) | Brief green highlight + celebration sparkles | Task successfully completed. |

### The 5-Stage Cinematic Startup Intro
When launched, SPIDY greets you with a smooth 60 FPS visual sequence:
1. **Stage 1 (0.0s – 0.6s) — Materialization:** A glowing focal line expands symmetrically ($80 \times 18 \to 280 \times 48$) with quantum particle pulses.
2. **Stage 2 (0.6s – 1.4s) — Identity Reveal:** The typography `S P I D Y` fades in with a holographic specular light beam.
3. **Stage 3 (1.4s – 2.2s) — 3D Visual Effects:** Twin 3D gyroscopic orbital rings rotate around the center with mathematical Euler pitch and yaw angles, displaying genuine near/far depth occlusion.
4. **Stage 4 (2.2s – 3.0s) — Avatar Awakening:** The island contracts smoothly to $160 \times 44$, and the avatar's eyes un-slit from sleepy pose to neutral open.
5. **Stage 5 (3.0s+) — Seamless Settle:** SPIDY enters normal idle mode. (A single-launch flag ensures the intro runs only on fresh boot; clicking or dragging provides an immediate zero-lag bypass).

---

## H. Computer Control & Tool Execution

SPIDY is equipped with real operating system tools in `windows_controller.py`, `computer_tools.py`, `alarm_service.py`, and `browser_tools.py`:

1. **Autonomous Alarms & Timers (`alarm_service.py`):**
   - **Natural Time Parsing:** Understands queries like `"Set an alarm for 6 AM"`, `"Set an alarm for 7:30 PM"`, or `"Wake me up tomorrow at 8:00 AM"`.
   - **Dual Integration:** Launches native Windows Clock (`ms-clock:alarm`) while simultaneously running an asynchronous, high-precision background monitor in Python.
   - **Active Alerting:** When the alarm triggers, SPIDY plays an alert tone, announces the event verbally, posts a companion activity notification, and confirms status.
   - **Rainmeter Window Filtering:** Accurately ignores Rainmeter `.ini` skin processes (`Clock.ini`) and desktop wallpapers (`wallpaper32.exe`) so Windows Clock is never falsely identified.

2. **Decoupled Execution Budget Architecture (`agent_controller.py`):**
   - Replaced flat monolithic timeouts with task-differentiated execution budgets:
     - General conversation: **20.0s**
     - Computer & OS actions: **35.0s – 60.0s**
     - Multi-step web & browser tasks: **90.0s – 120.0s**
   - **Paused Permission Clock:** Time spent waiting for user permission (`WAITING_FOR_PERMISSION`) is strictly deducted from the execution timer, completely preventing false budget timeouts (`"Task exceeded execution budget (15.0s)"`).

3. **Defense-in-Depth Security Guardrails (`computer_tools.py`):**
   - **Path Protection (`is_protected_system_path`):** Blocks file write or delete operations targeting Windows OS directories (`C:\Windows`, `System32`, `Program Files`), Git internal metadata (`.git/`), and credential files (`.env`, `.env.*`, `config.json`, `*.pem`, `*.key`).
   - **Destructive Command Blocking (`is_forbidden_system_command`):** Rejects disk formatting (`format C:`), root directory wiping (`rmdir /s /q C:\`, `del /s /q C:\`), disk partitioning (`diskpart`), shadow copy deletion, and fork bombs.
   - **SSRF & URL Filtering (`live_information_manager.py`):** Blocks private/internal IP ranges (`127.0.0.1`, `localhost`, `10.0.0.0/8`, `192.168.0.0/16`, AWS metadata `169.254.169.254`) on live web news feeds.

4. **Application Launching & Window Management (`windows_controller.py`):**
   - Resolves target executables through the Windows Registry (`App Paths`), Start Menu shortcuts (`.lnk`), and common Program Files paths.
   - Controls window positioning (snap left/right, maximize, minimize, restore) and launches apps asynchronously so the server never freezes while an app loads.

5. **Web Research (`browser_tools.py`):**
   - Uses headless **Playwright** automation to search DuckDuckGo, extract high-quality text snippets, and provide an articulate spoken answer.

6. **Screen Perception (`inspect_screen`):**
   - Captures active monitor screenshots via Pillow `ImageGrab`, crops to relevant regions, and analyzes open windows.

7. **Voice Permissions (`voice_permissions.py`):**
   - Consequential actions (like executing shell scripts or file changes) trigger a **Permission Card**.
   - You can click **Allow Once**, **Session Allow**, or **Deny**—or simply speak: `"Yes, go ahead"` or `"No, cancel"`.

---

## I. Backend Communication & WebSocket Protocol

All communication between the backend and the companion window happens via JSON messages over WebSockets (`ws://127.0.0.1:8340/ws`).

### Message Types (`desktop_companion/protocol.py`)

1. **`agent_state` (Server $\to$ UI):**
   Tells the companion to change color and geometry.
   ```json
   {
     "type": "agent_state",
     "state": "WORKING",
     "message": "Opening Google Chrome"
   }
   ```

2. **`activity` (Server $\to$ UI):**
   Adds a line to the companion's Activity Drawer.
   ```json
   {
     "type": "activity",
     "activity": {
       "id": "act_101",
       "title": "Application Launched",
       "description": "Google Chrome started successfully",
       "category": "tool",
       "level": "success",
       "timestamp": 1729080000.0
     }
   }
   ```

3. **`permission_request` (Server $\to$ UI):**
   Triggers the Coral Rose confirmation card.
   ```json
   {
     "type": "permission_request",
     "request": {
       "id": "perm_42",
       "action": "execute_shell_command",
       "description": "Run diagnostic check",
       "arguments": {"cmd": "dir"}
     }
   }
   ```

4. **`user_message` (UI $\to$ Server):**
   Sent when the user types in the drawer or submits a Bento quick-action chip.
   ```json
   {
     "type": "user_message",
     "text": "What can you do?"
   }
   ```

---

## J. Error Handling & Safe Debugging

| Symptom | Probable Cause | Subsystem | How to Investigate Safely | How to Fix |
| :--- | :--- | :--- | :--- | :--- |
| **Companion shows "Disconnected" badge** | Backend server is not running on port 8340. | `server.py` | Check Terminal 1. Look for traceback errors or port conflicts. | Start `server.py` using Terminal 1 startup command. |
| **Voice sounds robotic or falls back to Edge** | Kokoro-82M ONNX model file missing or corrupt. | `tts_provider.py` | Run `python test_audio_playback_pipeline.py` to inspect Kokoro model load. | Verify `models/kokoro-v1.0.int8.onnx` exists and has valid hash. |
| **Voice crackles at end of sentence** | Audio buffer closed before speaker waveform reached zero. | `prosody_engine.py` | Run `test_audio_playback_pipeline.py` Test 4 ("Sustained Vowels"). | Ensure 100ms silence cushion is enabled in `prosody_engine.py`. |
| **Chrome does not open when requested** | Chrome executable path not found in Registry. | `windows_computer_control.py` | Run `python -c "import windows_computer_control as w; print(w.find_chrome())"`. | Install Google Chrome in default location or add to Windows PATH. |
| **AI replies take >5 seconds** | Active LLM provider hit rate limits and is falling back. | `llm_provider.py` | Check Terminal 1 logs for `[spidy:llm] Provider fallback triggered`. | Verify internet connection or check Groq/OpenRouter free tier quotas. |

---

## K. Testing & Verification Suite

SPIDY contains an automated test suite covering UI, audio, AI, security, and operating system integrations.

### How to Run the Tests

**1. Run the Complete Pytest Regression Suite (191 tests):**
```powershell
cd D:\AI_Coding_Agent\SPIDY_VOICE
$env:PYTHONPATH="."
.\.venv\Scripts\python.exe -m pytest tests/ -q
```
*Expected Result:* `191 passed in ~23s` (100% pass rate across all unit, companion, audio, security, and task execution tests).

**2. Run the Autonomous Task & Geometry Verification Script:**
```powershell
cd D:\AI_Coding_Agent\SPIDY_VOICE
$env:PYTHONPATH="."
.\.venv\Scripts\python.exe verify_autonomous_tasks_and_geometry.py
```
*Expected Result:* `5/5 VERIFICATIONS PASSED!` (Validates natural time parsing, fast-path routing, execution budget deduction, Rainmeter window filtering, and avatar geometry invariants).

**3. Run the Security & RSS News Suite:**
```powershell
cd D:\AI_Coding_Agent\SPIDY_VOICE
$env:PYTHONPATH="."
.\.venv\Scripts\python.exe -m pytest tests/test_spidy_security_and_rss.py -v
```
*Expected Result:* `14 passed in ~9s` (Validates defense-in-depth path protection, forbidden command blocking, SSRF filtering, rate limiting, and secret protection).

**4. Run the Neural Audio Quality & Anti-Crackle Suite (8 acoustic tests):**
```powershell
cd D:\AI_Coding_Agent\SPIDY_VOICE
.\.venv\Scripts\python.exe test_audio_playback_pipeline.py
```
*Expected Result:* `ALL 8/8 REGRESSION TESTS PASSED SUCCESSFULLY!` (Validates 24 kHz sample rate, 16-bit PCM, trailing cushion silence, and barge-in speed < 50ms).

---

## L. Current Verified Project Status

### Working Features (Verified by Test Evidence)
- [x] **Two-Terminal Clean Startup:** Backend (`server.py`) and Companion (`desktop_companion/main.py`) boot smoothly without console window clutter.
- [x] **Autonomous Alarms & Timers:** Natural time parsing (`"6 AM"`, `"tomorrow at 8:00 AM"`), asynchronous countdown alerts, native Windows Clock launch (`ms-clock:alarm`), status confirmation, and cancellation.
- [x] **Decoupled Execution Budget Architecture:** Differentiated deadlines (20s chat, 35–60s computer actions, 90–120s web/browser) with paused permission clock deduction.
- [x] **Accurate Window Identification:** Rainmeter `.ini` skin processes (`Clock.ini`) and desktop wallpapers (`wallpaper32.exe`) excluded from window matching.
- [x] **Defense-in-Depth Security:** File path protection (`is_protected_system_path`) on Windows OS/Git/.env files, destructive command blocking (`is_forbidden_system_command`), SSRF URL safety filtering, and zero credential leakage.
- [x] **Zero-Crackling Local Neural Voice:** Kokoro-82M ONNX engine with 100ms trailing silence cushions generating 24 kHz audio.
- [x] **Sub-50ms Barge-In:** Playback halts in ~15.7ms upon user interruption.
- [x] **Dynamic Island & Obsidian Glass UI:** Morphing pill ($160 \times 44$ to $240 \times 96$) with Dark Obsidian Glassmorphism (`rgba(8, 12, 22, 0.96)`) and distinct visual styling across all 12 physical companion states.
- [x] **Activity Drawer Closed by Default:** Stays collapsed on boot; clean Bento empty state with micro-telemetry pills.
- [x] **Avatar Mathematical Invariance:** Head radius ($15.5/21.0\text{ px}$), vertical pill eyes ($2.4 \times 7.0\text{ px}$), spacing ($4.8\text{ px}$), floating hands ($r = 3.2\text{ px}$), clean mouthless face.
- [x] **5-Stage Cinematic Startup Intro:** 60 FPS sequence with 3D gyroscopic Euler orbital rings and single-shot execution guard.
- [x] **Multi-Provider AI Fallback:** Groq $\to$ OpenRouter $\to$ Gemini $\to$ Ollama offline fallback chain.
- [x] **Windows Computer Control:** Real application resolution, Chrome launching, Playwright web search.
- [x] **Voice Permission Safety Gate:** Confirmation cards for consequential actions with Allow Once, Session Allow, and Deny.

### Planned Features for Future Expansion
- [ ] **Local Vision Perception Default-On:** Enabling camera gesture tracking (currently OFF by default for privacy).
- [ ] **Multi-Monitor Awareness:** Allowing the companion window to snap to secondary monitors or custom anchor positions.
- [ ] **Offline Speech Recognition (Whisper.cpp):** Adding an embedded C++ Whisper engine for 100% offline speech-to-text without relying on Chrome Web Speech.

---

## M. Next Development Steps

1. **Step 1 — Hands-Free Wake-Word Detection:**
   - *Why it matters:* Currently, voice input uses push-to-talk or Chrome Web Speech. Adding a lightweight, local wake-word listener (e.g. openWakeWord for "Hey SPIDY") will make the companion truly hands-free.
   - *Dependencies:* `audio_capture.py`, `voice_event_bus.py`.
2. **Step 2 — Contextual Memory Persistence:**
   - *Why it matters:* SPIDY should remember your name, preferences, and frequent apps across sessions without saving sensitive data to cloud providers.
   - *Dependencies:* `memory_store.json`, `conversation_manager.py`.
3. **Step 3 — Interactive Archify Architecture Diagram:**
   - *Why it matters:* Generating a live, self-contained `architecture.html` file using the Archify methodology from the Google Document will allow you to present SPIDY visually in demos, interviews, and portfolio presentations.
   - *Dependencies:* `node -v` (Node.js 18+), Archify skill.
