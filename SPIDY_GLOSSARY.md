# SPIDY — Project Glossary & Technical Terminology

> **Clear, Practical Definitions for Software Engineers & Learners**  
> This glossary explains technical terms used across SPIDY's architecture and source code. Each entry includes a simple English explanation and a concrete example of how it is used in the SPIDY project.

---

### 1. General Software & Web Terms

#### Backend
- **What it means:** The behind-the-scenes server that handles heavy computation, database access, AI model calls, and business logic. It has no user interface of its own.
- **In SPIDY:** `server.py` is the backend. It runs as a FastAPI web service on port 8340 and manages the AI models, tools, and audio generation.

#### Frontend
- **What it means:** The visual user interface (UI) that a human sees and interacts with on screen.
- **In SPIDY:** `desktop_companion/` is the frontend. It is a PySide6 desktop window displaying the Dynamic Island capsule, floating 3D avatar, and Bento Activity Drawer.

#### API (Application Programming Interface)
- **What it means:** A formal set of rules and endpoints allowing two different software programs to talk to each other.
- **In SPIDY:** FastAPI exposes REST endpoints (like `/health` and `/api/status`) and a WebSocket endpoint (`/ws`) that the desktop companion connects to.

#### WebSocket
- **What it means:** A permanent, two-way communication channel between a client and a server over a single network connection. Unlike standard HTTP requests that close immediately after getting a response, a WebSocket stays open continuously.
- **In SPIDY:** The desktop companion connects to `ws://127.0.0.1:8340/ws`. This allows the backend to instantly tell the desktop companion to turn Amber (WORKING) or Sky Blue (SPEAKING) the millisecond an event occurs.

#### Virtual Environment (`.venv`)
- **What it means:** An isolated directory on your computer containing a specific copy of Python and all required external libraries for one particular project.
- **In SPIDY:** The `.\.venv\` folder contains PySide6, FastAPI, sounddevice, Kokoro, onnxruntime, and pytest. It ensures SPIDY's libraries never conflict with other Python projects on your machine.

---

### 2. AI, Voice & Audio Terms

#### Agent
- **What it means:** An autonomous software system that perceives its environment (user messages, open windows), reasons about the best course of action using AI, and executes multi-step tools to achieve a goal.
- **In SPIDY:** `agent_controller.py` acts as the agent. When you say "Search the web for news on AI", it decides to call the web search tool, summarize the findings, and speak the answer.

#### Intent Recognition
- **What it means:** The process of taking raw user speech or text and figuring out what the user actually wants to accomplish.
- **In SPIDY:** If you say "Could you please bring up Google Chrome?", intent recognition parses that your intent is `open_application` with the target `chrome`.

#### Speech Recognition (Speech-to-Text / STT)
- **What it means:** Converting spoken human sound waves into written text strings.
- **In SPIDY:** Handled either through local Whisper transcription or the browser's speech recognition engine via `audio_capture.py` and `speech_normalizer.py`.

#### Text-to-Speech (TTS)
- **What it means:** Converting written sentences into realistic human voice audio.
- **In SPIDY:** Handled primarily by the local **Kokoro-82M ONNX** engine (`tts_provider.py`), which generates 24,000 Hz neural speech in under 200 milliseconds.

#### Acoustic Cushion Padding
- **What it means:** Appending a brief mathematical period of pure zero-amplitude silence to the end of a generated audio file.
- **In SPIDY:** `prosody_engine.py` appends 100 milliseconds of silent audio to every sentence. This allows the computer speaker cone to come to a natural physical rest before the audio device closes, completely eliminating end-of-sentence pops and crackles.

#### Barge-In Interruption
- **What it means:** The ability of a user to interrupt an AI while it is speaking, causing it to immediately stop audio playback and listen.
- **In SPIDY:** If SPIDY is speaking and you talk or click the avatar, `stop_playback()` flushes the sound buffer in under **15.7 milliseconds**, transitioning SPIDY back to the listening state with zero lag.

---

### 3. Concurrency, Execution & UI Terms

#### Event Loop
- **What it means:** An infinite programmatic loop that waits for events (like mouse clicks, network messages, or timer ticks) and dispatches them to the appropriate functions.
- **In SPIDY:** Both `asyncio` (in the FastAPI backend) and Qt's `QApplication.exec()` (in the companion) run event loops to process events smoothly without blocking.

#### Asynchronous Execution (`async` / `await`)
- **What it means:** A programming style where slow operations (like calling a cloud model or downloading a webpage) can pause and wait in the background without freezing the entire application.
- **In SPIDY:** When `server.py` calls the LLM, it uses `await llm.generate_response()`. While waiting for the reply, the server can still handle user clicks and permission confirmations.

#### State Machine
- **What it means:** A computational model consisting of a predefined set of states (e.g., IDLE, LISTENING, THINKING, WORKING, SPEAKING) and the valid transitions between them.
- **In SPIDY:** `protocol.py` defines `AgentState`. SPIDY can never be both IDLE and SPEAKING at the same time; the state machine guarantees predictable visual transitions.

#### UI Thread vs. Worker Thread
- **What it means:** The **UI Thread** is responsible for rendering pixels on screen. If a slow task runs on the UI thread, the window freezes. A **Worker Thread** runs heavy computations in the background.
- **In SPIDY:** Heavy tasks (like compiling code or searching the web) run in background worker tasks or the backend server process, keeping the desktop companion running smoothly at 60 FPS.

#### Animation Controller
- **What it means:** A class that calculates smooth, fluid motion over time using mathematical easing curves (like cubic bezier or ease-in-out).
- **In SPIDY:** `desktop_companion/animation_engine.py` and `desktop_companion/dynamic_island.py` use `QPropertyAnimation` with `OutCubic` easing to morph the island smoothly.

#### Procedural Rendering
- **What it means:** Generating visual graphics mathematically in real time using code, rather than loading pre-rendered pictures or 3D model files.
- **In SPIDY:** `desktop_companion/spidy_character.py` draws SPIDY's head using radial lighting gradients, pill eyes using rounded rectangle formulas, and floating hands using 3D vector math.

#### Gaze Tracking & Micro-Saccades
- **What it means:** Simulating natural eye movement. Human eyes do not stay perfectly still; they make tiny rapid involuntary movements called saccades.
- **In SPIDY:** `desktop_companion/eye_controller.py` generates natural micro-saccades and blinks every 3.5 to 5 seconds, making SPIDY feel alive rather than like a frozen icon.

---

### 4. Computer Control & Architecture Terms

#### Application Resolver
- **What it means:** A subsystem that takes a colloquial application name (like "Chrome" or "Notepad") and finds the exact executable file path on the operating system.
- **In SPIDY:** `windows_computer_control.py` searches the Windows Registry (`HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths`) and Start Menu directories to locate application `.exe` files.

#### Task Queue / Task Orchestrator
- **What it means:** A system that organizes multiple work items in sequence and executes them one by one or in controlled parallel threads.
- **In SPIDY:** `task_orchestrator.py` manages multi-step requests (e.g., "Open Chrome, then search for weather, then summarize it").

#### Permission Gating
- **What it means:** A security barrier that prevents an autonomous agent from executing potentially dangerous commands (like file deletion or shell execution) without human authorization.
- **In SPIDY:** `voice_permissions.py` intercepts consequential tool calls and renders a Coral Rose card with Allow / Deny buttons and voice prompts (`"Say Yes to allow or No to cancel"`).

#### Dynamic Island
- **What it means:** A compact, interactive physical UI capsule anchored at the top of the screen that dynamically expands to reveal contextual controls, progress bars, or telemetry when needed, then collapses back into a subtle pill.
- **In SPIDY:** `desktop_companion/dynamic_island.py` is the obsidian capsule ($160 \times 44\text{ px}$) where the avatar lives. It morphs into a working progress bar or notification panel and houses the 5-stage startup intro.

#### Bento Grid UI
- **What it means:** A modern user interface design style inspired by Japanese bento boxes, organizing information into modular, rounded, high-contrast rectangular compartments.
- **In SPIDY:** Both the expanded Dynamic Island and the Activity Console use Bento cards to display telemetry pills (`🎙️ Whisper`, `🔊 Kokoro`, `⚡ Fastpath`) and quick-action chips (`💡 Capabilities`, `📊 Status`, `📸 Vision`).

#### Execution Budget
- **What it means:** A dynamic, task-differentiated maximum runtime allocation given to an AI agent to complete a specific task before safely halting.
- **In SPIDY:** General chat is allocated 20 seconds, computer operations 35–60 seconds, and multi-step web browsing 90–120 seconds, avoiding premature timeout halting on legitimate multi-step operations.

#### Permission Clock Pausing
- **What it means:** The practice of freezing or deducting the elapsed waiting time during a human-in-the-loop authorization challenge from the overall task execution budget.
- **In SPIDY:** While SPIDY asks `"Deleting files requires your permission. Should I go ahead?"`, the task timeout timer pauses until the user responds (`"Yes"` or `"No"`), ensuring user decision time never triggers a false timeout.

#### Defense-in-Depth
- **What it means:** A security architecture that implements multiple redundant layers of protection so that even if one safety layer is bypassed, subsequent layers prevent harm.
- **In SPIDY:** Even if an LLM is tricked into generating a destructive tool call, low-level validators (`is_protected_system_path` and `is_forbidden_system_command` in `computer_tools.py`) reject operations on Windows system files or drive-wiping commands at the physical Python execution boundary.

#### SSRF (Server-Side Request Forgery)
- **What it means:** An exploit where an attacker forces a backend server to make unauthorized network requests to internal, private, or loopback network addresses (such as `127.0.0.1` or AWS metadata `169.254.169.254`).
- **In SPIDY:** `live_information_manager.py` checks all fetched URLs against `is_safe_url()`, rejecting private/internal IP ranges, non-HTTP schemes, and loopback endpoints.

#### UWP Protocol URI Scheme (`ms-clock:`)
- **What it means:** A registered Windows operating system protocol handler that allows desktop programs to launch native Universal Windows Platform apps directly without knowing their executable path.
- **In SPIDY:** `alarm_service.py` launches the native Windows Clock app directly using `ms-clock:alarm`, opening the alarm dashboard instantly across any Windows 10 or 11 system.

#### Natural Language Time Parsing
- **What it means:** Parsing human spoken time descriptions (like "tomorrow at 8:00 AM", "6 AM", or "in 15 minutes") into a concrete calendar `datetime` object and second offset.
- **In SPIDY:** `alarm_service.py` provides `parse_alarm_target_time()` using regex and date arithmetic, supporting 12-hour/24-hour formats and relative dates deterministically.

---

### 5. Quality Assurance & Testing Terms

#### Unit Test
- **What it means:** A test that verifies a single, isolated function or class in code, without needing the rest of the application running.
- **In SPIDY:** `test_02_activity_item_serialization` in `test_desktop_companion.py` tests that `ActivityItem.to_dict()` produces valid JSON.

#### Integration Test
- **What it means:** A test that verifies how multiple different components work together (e.g., frontend talking to backend over a WebSocket).
- **In SPIDY:** `test_cinematic_startup_intro.py` verifies that the Dynamic Island, character avatar, and animation timers transition through all 5 intro stages cohesively.

#### Regression Test
- **What it means:** A test run after making code changes to guarantee that previously working features were not accidentally broken.
- **In SPIDY:** The 191-test pytest suite in `tests/` verifies that all companion visual invariants, alarms, task orchestrations, security boundaries, and acoustic audio anti-crackle cushions remain completely intact.
