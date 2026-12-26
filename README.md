# SPIDY Voice — Autonomous AI Voice Assistant

> Standalone desktop AI voice assistant with real-time speech input, OpenRouter LLM reasoning, ElevenLabs neural voice synthesis, Playwright browser automation, native Chrome control, screen inspection, and acoustic trigger capabilities.

**Origin & Attribution:**
This project is an adapted and customized distribution of the open-source voice assistant by **Julian Ivanov**:
[https://github.com/Julian-Ivanov/jarvis-voice-assistant](https://github.com/Julian-Ivanov/jarvis-voice-assistant) (licensed under MIT).

---

## Overview

**SPIDY Voice** is a standalone, local voice assistant interface designed to run on Windows. It combines browser-native speech recognition via Google Chrome with a local FastAPI backend, conversational intelligence via OpenRouter (using OpenAI-compatible provider abstraction), high-fidelity neural voice synthesis via ElevenLabs, automated browser interactions via Playwright, and desktop screen inspection.

> [!NOTE]
> SPIDY Voice is currently maintained as an independent project in `D:\AI_Coding_Agent\SPIDY_VOICE`. It is decoupled from the main **SPIDY — Autonomous Software Engineering** system, with planned future interface integration (see [SPIDY_VOICE_INTEGRATION.md](SPIDY_VOICE_INTEGRATION.md)).

---

## Key Capabilities

1. **Continuous Voice Interaction**: Speak naturally through your microphone into Chrome Web Speech API; SPIDY transcribes, processes, and speaks back in real time. Also includes interactive keyboard input for quiet environments.
2. **OpenRouter Provider Abstraction**: Powered by OpenRouter via a clean `LLMProvider` architecture with structured OpenAI tool-calling support. Securely reuses the existing OpenRouter key from the SPIDY project without duplicating or exposing secrets.
3. **Authoritative ElevenLabs Voice**: Configurable neural text-to-speech engine configured with authoritative Voice ID `ZF6FPAbjXT4488VcRRnw`.
4. **Calm, Sophisticated AI Persona**: Professional, articulate, intelligent, concise, and technologically sophisticated responses (1–3 sentences) without theatrical or cartoonish mannerisms.
5. **Concrete Action & Tool Execution**:
   - **Open Chrome**: Launches or activates Google Chrome.
   - **Search Web**: Performs live web research via Playwright and DuckDuckGo and provides spoken summaries.
   - **Open URL**: Opens any requested website in the default browser.
   - **Screen Inspection**: Captures the active display and reports open applications and content.
   - **World News**: Retrieves current headlines and world events.
6. **Real-Time State Indicators**: Clear UI states (`CONNECTED`, `LISTENING`, `THINKING`, `ACTING`, `SPEAKING`, `ERROR`).
7. **Acoustic Double-Clap Trigger**: Background audio listener that detects double-claps and launches the assistant workspace.
8. **Graceful Degradation**: Operates reliably even when optional third-party integrations (Obsidian, Spotify, weather) are unconfigured.

---

## Architecture

```
User (Voice / Text) ──► Web Speech API / Web UI (Browser)
                               │
                               ▼ WebSocket /ws (localhost:8340)
                       FastAPI Local Server
                               │
               ┌───────────────┼───────────────────┐
               ▼               ▼                   ▼
       OpenRouter Provider   Host Tools        Screen Perception
      (nemotron / free)     (Chrome, Browser) (Pillow ImageGrab)
               │               │
               └───────────────┼───────────────────┘
                               │
                               ▼
                        ElevenLabs TTS
                 (Voice: ZF6FPAbjXT4488VcRRnw)
                               │
                               ▼ Audio Stream
                         Chrome Speaker ──► User (Audio)
```

| Component | Technology | Role |
|-----------|-----------|------|
| **Speech Input** | Chrome Web Speech API + Input Bar | Client-side real-time speech-to-text |
| **Backend Server** | FastAPI, Uvicorn, WebSockets | Local coordination and session management |
| **LLM Provider** | `OpenRouterProvider` (`llm_provider.py`) | Intent parsing, conversation, and tool calling |
| **Voice Synthesis** | ElevenLabs TTS (`eleven_turbo_v2_5`) | Neural speech generation (`ZF6FPAbjXT4488VcRRnw`) |
| **Browser Driver** | Playwright (Chromium) | Dynamic search and web page reading |
| **Host Actions** | Process Manager / Webbrowser | Launch Chrome and system applications |
| **Screen Perception**| Pillow (`ImageGrab`) + Window Titles | Desktop screenshot inspection |
| **Acoustic Trigger**| `sounddevice` + `numpy` | Double-clap workspace launch |

---

## System Requirements (Windows)

- **Operating System**: Windows 10 or Windows 11 (64-bit)
- **Python**: Python 3.11.9 (Dedicated virtual environment included at `.venv`)
- **Web Browser**: Google Chrome (required for Web Speech API and mic access)
- **Microphone**: Working audio input device recognized by Windows

---

## Installation & Setup

### 1. Dedicated Python Virtual Environment

SPIDY Voice maintains an isolated virtual environment completely separate from other projects:

```powershell
cd D:\AI_Coding_Agent\SPIDY_VOICE

# Activate the local virtual environment
.\.venv\Scripts\Activate.ps1

# Install requirements if updating
pip install -r requirements.txt

# Ensure Playwright browser binaries are present
playwright install chromium
```

### 2. Configuration (`config.json`)

Create `config.json` in the root of `SPIDY_VOICE` (copied from `config.example.json`). This file is strictly excluded from Git:

```json
{
  "llm_provider": "openrouter",
  "openrouter_api_key": "",
  "openrouter_base_url": "https://openrouter.ai/api/v1",
  "openrouter_model": "nvidia/nemotron-3-ultra-550b-a55b:free",
  "elevenlabs_api_key": "",
  "elevenlabs_voice_id": "ZF6FPAbjXT4488VcRRnw",
  "port": 8340,
  "user_name": "User",
  "user_address": "Sir"
}
```

> [!TIP]
> **OpenRouter Key Sharing**: If `openrouter_api_key` is left blank, SPIDY Voice automatically and securely checks the existing `D:\AI_Coding_Agent\.env` environment configuration to reuse your existing key without duplicating secrets.

---

## Starting the Assistant

### Option 1: Start Server Manually
```powershell
cd D:\AI_Coding_Agent\SPIDY_VOICE
.\.venv\Scripts\python.exe server.py
```
Open **Google Chrome** to: `http://localhost:8340`

### Option 2: Acoustic Double-Clap Trigger
```powershell
cd D:\AI_Coding_Agent\SPIDY_VOICE
.\.venv\Scripts\python.exe scripts\clap-trigger.py
```

### Option 3: Startup Launcher Script
```powershell
cd D:\AI_Coding_Agent\SPIDY_VOICE
powershell -ExecutionPolicy Bypass -File .\scripts\launch-session.ps1
```

---

## Running the Automated Test Suite

```powershell
cd D:\AI_Coding_Agent\SPIDY_VOICE
.\.venv\Scripts\python.exe test_spidy_voice.py
```

Runs all 13 verification tests including configuration loading, provider initialization, tool calling, error handling, port conflicts, and branding.

---

## License & Attribution

- **Original Project**: [jarvis-voice-assistant](https://github.com/Julian-Ivanov/jarvis-voice-assistant) by Julian Ivanov (MIT License).
- **Adaptation**: Copyright (c) 2026 SPIDY Contributors (MIT License). See [LICENSE](LICENSE) for full legal text.
