# SPIDY — Developer Learning Roadmap

> **Welcome to the SPIDY Learning Journey!**  
> Building an autonomous AI companion is one of the most rewarding software engineering projects you can undertake. This roadmap is organized into 8 progressive stages. Each stage takes a complex concept and breaks it down into simple, practical steps with hands-on exercises using your actual project files.

---

## Roadmap Overview

```
Stage 1: Foundations ──► Stage 2: Voice Input ──► Stage 3: AI & Reasoning ──► Stage 4: Task Execution
       │                                                                                │
       ▼                                                                                ▼
Stage 8: Debugging  ◄── Stage 7: WebSockets  ◄── Stage 6: 3D Avatar    ◄── Stage 5: Neural Speech
```

---

## Stage 1: Project Foundations & Startup Architecture

### 1. What You Will Learn
- How the project is laid out on disk.
- How the Python virtual environment (`.venv`) isolates dependencies.
- Why SPIDY uses a **two-terminal startup workflow** (Backend + Companion UI).

### 2. Why It Matters
Before you write or modify code, you must know where things live. If you run commands in the wrong folder or without the virtual environment, Python will complain that packages like `fastapi` or `PySide6` are missing.

### 3. Files to Inspect
- `server.py` (lines 1–50) — Notice the imports and how FastAPI is instantiated.
- `desktop_companion/main.py` (lines 1–45) — Notice how PySide6 starts the Qt event loop.
- `config.json` — Inspect the default settings and voice options.

### 4. Concepts Explained Simply
- **Virtual Environment (`.venv`):** Think of this as a private sandbox for SPIDY's Python libraries. Instead of cluttering your entire Windows machine with packages, they stay neatly inside `.venv`.
- **Two-Process Architecture:** Why not run everything in one terminal? Because running heavy AI and server tasks in the same process as the user interface can cause the UI to stutter or freeze. Running them as two separate programs guarantees that the desktop avatar always remains smooth at 60 FPS.

### 5. Practical Exercise
Open two terminals in `D:\AI_Coding_Agent\SPIDY_VOICE`:
1. In Terminal 1, run: `.\.venv\Scripts\python.exe server.py`
2. In Terminal 2, run: `.\.venv\Scripts\python.exe -m desktop_companion.main`
3. Watch the terminal logs as both processes boot.

### 6. How to Verify You Understood It
- Terminal 1 outputs: `Uvicorn running on http://127.0.0.1:8340`.
- Terminal 2 opens the floating obsidian capsule on your screen with the 5-stage intro.

### 7. Common Mistakes to Avoid
- **Mistake:** Running `python server.py` instead of `.\.venv\Scripts\python.exe server.py`. (Your system Python might not have all the required libraries installed).
- **Mistake:** Closing Terminal 1 while using the companion. (If the backend closes, the companion will show "DISCONNECTED").

---

## Stage 2: How SPIDY Receives Commands (Voice & Text Input)

### 1. What You Will Learn
- How microphone audio is captured.
- How speech is turned into text (Speech-to-Text).
- How the companion window sends your typed or spoken words to the backend.

### 2. Why It Matters
If SPIDY mishears what you say, everything that happens afterwards will be wrong. Understanding the input pipeline lets you diagnose microphone issues and improve transcription accuracy.

### 3. Files to Inspect
- `audio_capture.py` — How audio is read from your Windows microphone.
- `speech_normalizer.py` — How messy transcripts are cleaned up.
- `desktop_companion/companion_window.py` (Search `_on_user_message`) — How text from the input box or Quick Action chips is sent to the server.

### 4. Concepts Explained Simply
- **Audio Buffers:** Sound reaches your computer as a continuous wave. The microphone slices this wave into tiny chunks (buffers) of numbers thousands of times every second.
- **Transcript Normalization:** If you say "uh... open chrome please", the normalizer strips out the "uh..." and extracts the clear intent: "open chrome".

### 5. Practical Exercise
1. Launch SPIDY using the two terminals.
2. In the companion window, click the dynamic island or press the expand toggle to open the Activity Console.
3. Click the Bento Quick Action chip labeled **💡 Capabilities**.
4. Observe the terminal logs in Terminal 1 to see the exact JSON message arriving from the companion.

### 6. How to Verify You Understood It
In Terminal 1, you will see a log line:  
`[spidy:server] Received user message: What can you do?`

### 7. Common Mistakes to Avoid
- Thinking voice transcription happens directly inside the PySide6 UI window. (The UI only forwards user text or audio events; the processing happens in the backend or browser layer).

---

## Stage 3: How SPIDY Thinks (Intent Processing & The AI Layer)

### 1. What You Will Learn
- How SPIDY decides what to do with your message.
- The difference between **Fastpath Matching** and **LLM Deep Reasoning**.
- How the free-tier fallback chain (Groq $\to$ OpenRouter $\to$ Gemini $\to$ Ollama) protects you from downtime.

### 2. Why It Matters
AI models can take 1–3 seconds to reply. For simple commands like "open Chrome", waiting 3 seconds feels sluggish. SPIDY's hybrid engine executes obvious commands instantly and reserves the AI model for complex conversations.

### 3. Files to Inspect
- `agent_controller.py` — The brain of the assistant. Look at `handle_user_request()`.
- `llm_provider.py` — Inspect the `LLMProvider` class and the fallback order.

### 4. Concepts Explained Simply
- **Fastpath Routing:** If your command starts with "open", "launch", or "close", SPIDY skips calling the cloud AI model and directly triggers the Windows tool in under 100 milliseconds.
- **Fallback Chain:** If Groq's API is temporarily overloaded, SPIDY doesn't crash or show an error. It quietly passes your request to OpenRouter or Gemini within a fraction of a second.

### 5. Practical Exercise
Open `llm_provider.py` and inspect how `generate_response()` catches exceptions:
```python
# Notice how each provider is wrapped in a try/except block.
# If one fails, the loop moves to the next provider automatically!
```
Now type into the companion input: `"Explain quantum computing in one simple sentence."` Watch which provider responds in the Terminal 1 console.

### 6. How to Verify You Understood It
Terminal 1 will print:  
`[spidy:llm] Provider: groq | Model: qwen/qwen3.8-27b | Latency: 420ms`

### 7. Common Mistakes to Avoid
- Hardcoding API keys directly into Python files. (Always use `.env` or system environment variables so your private keys are never exposed on GitHub).

---

## Stage 4: How SPIDY Executes Tasks (Windows Computer Control & Tools)

### 1. What You Will Learn
- How Python actually talks to Windows to find and launch programs.
- How headless browser automation works using Playwright.
- Why safety permissions (Allow/Deny) are essential for autonomous agents.

### 2. Why It Matters
A true AI assistant must do more than talk—it must take real action on your computer (such as setting alarms, launching software, or searching the web). But giving an AI operating system access without robust guardrails and reliable timeout handling causes failures and security risks.

### 3. Files to Inspect
- `alarm_service.py` — Look at `parse_alarm_target_time()` and `set_alarm()`.
- `agent_controller.py` — Look at `_execute_task_agent_core()` and the paused permission clock calculation (`paused_wait_time`).
- `computer_tools.py` — Look at `is_protected_system_path()` and `is_forbidden_system_command()`.
- `windows_controller.py` — Look at `open_application()` and `find_window_by_name()` (notice the Rainmeter `.ini` filtering).
- `voice_permissions.py` — Look at how consequential actions are intercepted before execution.

### 4. Concepts Explained Simply
- **Natural Language Time Parsing:** Converts colloquial spoken times (`"6 AM"`, `"tomorrow at 8:00 AM"`) into precise target `datetime` objects and second offsets.
- **Paused Permission Clock:** If SPIDY needs user confirmation, the countdown budget pauses during the waiting state. The user has up to 30 seconds to answer without that time consuming the task's execution budget.
- **Defense-in-Depth:** Even if an LLM is prompted to delete files or run terminal commands, safety validators (`is_protected_system_path`, `is_forbidden_system_command`) physically intercept the attempt before the OS API is ever called.

### 5. Practical Exercise
1. Run the autonomous task execution and alarm verification test suite:
   ```powershell
   $env:PYTHONPATH="."
   .\.venv\Scripts\python.exe -m pytest tests/test_autonomous_task_execution_and_alarms.py -v
   ```
2. Run the security defense-in-depth test suite:
   ```powershell
   $env:PYTHONPATH="."
   .\.venv\Scripts\python.exe -m pytest tests/test_spidy_security_and_rss.py -k "DefenseInDepth" -v
   ```

### 6. How to Verify You Understood It
- Both test runs pass completely (10/10 tests). You will see how alarms trigger within milliseconds and how protected system paths (`C:\Windows\System32`) and destructive commands (`format C:`) are safely blocked.

### 7. Common Mistakes to Avoid
- Hardcoding a single flat 15-second timeout across all tasks. Chat takes 20s, computer tools take 35–60s, and multi-step browser tasks require 90–120s.
- Counting user think time against task timeouts. Always pause or deduct user permission wait duration.

---

## Stage 5: How SPIDY Speaks (Neural TTS & The Anti-Crackle Engine)

### 1. What You Will Learn
- How text is converted into human-like speech using the local **Kokoro-82M** ONNX model.
- Why audio crackles happen at sentence endings and how our 100ms cushion solved it.
- How instant interruption (<50ms barge-in) works.

### 2. Why It Matters
Robotic, crackly, or delayed voices ruin the illusion of talking to a real companion. Kokoro gives SPIDY a studio-grade neural voice running 100% locally on your CPU.

### 3. Files to Inspect
- `tts_provider.py` — Look at `KokoroTTSProvider` and the `warmup()` method.
- `prosody_engine.py` — Look at `normalize_audio_pcm()` and the trailing cushion calculation.
- `test_audio_playback_pipeline.py` — The 8 acoustic regression tests.

### 4. Concepts Explained Simply
- **ONNX Runtime:** A high-speed execution engine that lets neural networks run directly on ordinary computer processors (CPUs) without needing an expensive graphics card.
- **Trailing Silence Cushion:** When an audio stream ends abruptly, the speaker cone snaps back to rest, producing a noticeable "pop" or "crackle". Adding 100 milliseconds of pure zero-volume silence allows the speaker cone to settle smoothly.

### 5. Practical Exercise
Run the standalone audio pipeline verification suite:
```powershell
.\.venv\Scripts\python.exe test_audio_playback_pipeline.py
```
Listen to how crisp and clean the speech synthesis is, and observe Test 7 testing barge-in interruption in under 16ms!

### 6. How to Verify You Understood It
All 8 acoustic tests pass, and Test 1 confirms:
`Sample Rate: 24000 Hz | Trailing 100ms cushion max: 0.0`

### 7. Common Mistakes to Avoid
- Assuming cloud TTS is always better. Local neural models like Kokoro-82M eliminate network delay, work completely offline, and cost zero dollars.

---

## Stage 6: How SPIDY's Avatar Works (PySide6 & 3D Procedural Math)

### 1. What You Will Learn
- How SPIDY's 3D head and floating hands are drawn mathematically using `QPainter`.
- How the Apple-style Dynamic Island smoothly morphs between compact and expanded states.
- Why the avatar's geometric proportions must remain strictly immutable.

### 2. Why It Matters
Instead of loading heavy 3D game engines (like Unity or Unreal), SPIDY achieves a 60 FPS futuristic look using lightweight 2D vector mathematics with directional sphere lighting.

### 3. Files to Inspect
- `desktop_companion/spidy_character.py` — Look at `_draw_3d_head`, `_draw_pill_eyes`, and `_draw_3d_hand`.
- `desktop_companion/dynamic_island.py` — Look at `STATE_GEOMETRY` and `transition_to_state()`.
- `desktop_companion/eye_controller.py` — Look at how micro-saccades and natural blinks are calculated.

### 4. Concepts Explained Simply
- **Procedural Shading:** Instead of using an image file, SPIDY's head is drawn using a radial gradient with 5 lighting stops: highlight, white, midtone, shadow, and occlusion. This gives it depth and volume without any image loading time.
- **Geometric Invariance:** SPIDY's head radius ($15.5\text{ px}$ compact), vertical pill eyes ($2.4 \times 7.0\text{ px}$, spacing $4.8\text{ px}$), and clean lower head (zero mouth) define its unique visual identity.

### 5. Practical Exercise
Run the visual invariance script:
```powershell
.\.venv\Scripts\python.exe scratch\verify_visual_redesign.py
```
Open the generated images in `character_preview/` (e.g. `verified_compact_idle.png`, `verified_working_amber_state.png`).

### 6. How to Verify You Understood It
The script outputs:  
`[verify] -> PASS: Avatar geometry invariants strictly intact (hr=15.5/21.0, hand=3.2/4.2, zero mouth, pure procedural pill eyes).`

### 7. Common Mistakes to Avoid
- Adding a mouth or cyan pupil dots to SPIDY. (SPIDY's design is minimalist and expressive through eye squints, head tilts, and floating hand gestures).

---

## Stage 7: How the Components Communicate (WebSockets & State Machine)

### 1. What You Will Learn
- How real-time WebSockets keep the desktop window in sync with the backend.
- The lifecycle of an agent state: `IDLE` $\to$ `LISTENING` $\to$ `THINKING` $\to$ `WORKING` $\to$ `SPEAKING`.
- How the companion automatically reconnects if the backend server restarts.

### 2. Why It Matters
A companion that gets out of sync will show "Listening" when it is actually done, or will freeze if the network drops. SPIDY's state machine ensures rock-solid synchronization.

### 3. Files to Inspect
- `desktop_companion/protocol.py` — Look at `AgentState` enum and `ActivityItem`.
- `desktop_companion/ws_client.py` — Look at `_schedule_reconnect()` and exponential backoff.

### 4. Concepts Explained Simply
- **WebSocket:** Unlike a standard web page that asks for data once and closes, a WebSocket opens a continuous two-way telephone call between the backend and the companion window.
- **Exponential Backoff:** If the connection drops, the companion doesn't bombard your CPU by reconnecting 1,000 times a second. It waits 1 second, then 2 seconds, then 4 seconds, up to 8 seconds, preserving your battery and memory.

### 5. Practical Exercise
1. Start both Terminal 1 and Terminal 2.
2. In Terminal 1, press `Ctrl + C` to stop the backend.
3. Look at the desktop companion—its tray icon and island turn muted slate gray (`DISCONNECTED`), and it begins quietly listening for the server to return.
4. Restart Terminal 1. Within 2 seconds, the companion reconnects automatically without needing a restart!

### 6. How to Verify You Understood It
Terminal 2 logs:  
`[spidy:ws] WebSocket reconnected successfully.`

### 7. Common Mistakes to Avoid
- Modifying `protocol.py` on the frontend without updating `server.py` on the backend. (Both sides must agree on the exact JSON schema).

---

## Stage 8: How to Debug SPIDY (Logs, Tests & Safe Development)

### 1. What You Will Learn
- How to diagnose issues by reading terminal logs.
- How to run automated regression tests before committing changes.
- The 9-step professional engineering workflow for safe feature development.

### 2. Why It Matters
Senior engineers don't guess—they verify with evidence. Learning how to run targeted tests and inspect logs allows you to fix bugs in minutes instead of hours of trial and error.

### 3. Files to Inspect
- `tests/test_cinematic_startup_intro.py` — Intro animation timing tests.
- `test_interactive_living_companion.py` — Presence and gesture tests.
- `test_desktop_companion.py` — Window and drawer tests.

### 4. Concepts Explained Simply
- **Regression Test:** A test that proves old features didn't break when you added new code. Whenever you fix a bug, running regression tests ensures you didn't accidentally break something else.

### 5. The 9-Step Professional Engineering Process
Whenever you want to add a feature or fix a bug:
1. **Explain the problem** in simple English.
2. **Inspect how it currently works** before editing.
3. **Identify the exact files** involved.
4. **Design the solution** and check for side effects.
5. **Check the risks** (could this break avatar geometry or voice playback?).
6. **Make the smallest necessary change**.
7. **Run the test suite** to verify.
8. **Explain what changed** and how it works.
9. **Reflect on what you learned**.

### 6. Practical Exercise
Run the full pytest suite:
```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_cinematic_startup_intro.py test_interactive_living_companion.py test_desktop_companion.py
```

### 7. How to Verify You Understood It
You will see `35 passed` in your console. You now know how to verify the entire system with one command!
