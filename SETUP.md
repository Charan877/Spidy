# SPIDY Voice — Setup Guide

Comprehensive setup guide for configuring the standalone SPIDY Voice Assistant on Windows.

Adapted from the original project by [Julian Ivanov](https://github.com/Julian-Ivanov/jarvis-voice-assistant).

---

## Prerequisites Checklist

1. **Windows 10 / 11** (64-bit)
2. **Google Chrome** installed (required for the Web Speech API and voice recognition)
3. **Python 3.10+** (Python 3.11 recommended; dedicated virtual environment located at `.venv`)
4. **Microphone**: Working default recording device configured in Windows Sound Settings
5. **API Keys**:
   - **Anthropic API Key**: For Claude Haiku reasoning (`https://console.anthropic.com`)
   - **ElevenLabs API Key**: For high-quality voice synthesis (`https://elevenlabs.io`)

---

## Step-by-Step Setup

### 1. Environment & Package Installation

The project uses an isolated virtual environment located at `D:\AI_Coding_Agent\SPIDY_VOICE\.venv`:

```powershell
cd D:\AI_Coding_Agent\SPIDY_VOICE

# Install Python requirements into local venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# Install Playwright browser drivers
.\.venv\Scripts\python.exe -m playwright install chromium
```

### 2. Configuration Setup

Copy `config.example.json` to `config.json`:

```powershell
Copy-Item config.example.json config.json
```

Open `config.json` and configure your API keys and parameters:

```json
{
  "anthropic_api_key": "YOUR_ANTHROPIC_API_KEY",
  "elevenlabs_api_key": "YOUR_ELEVENLABS_API_KEY",
  "elevenlabs_voice_id": "ZF6FPAbjXT4488VcRRnw",
  "port": 8340,
  "user_name": "User",
  "user_address": "Sir",
  "city": "",
  "workspace_path": "D:\\AI_Coding_Agent\\SPIDY_VOICE",
  "spotify_track": "",
  "browser_url": "",
  "obsidian_inbox_path": "",
  "apps": []
}
```

> [!IMPORTANT]
> `config.json` contains your personal credentials and is ignored by Git. Never commit or share this file.

### 3. Voice Configuration (ElevenLabs)

The active voice is controlled by the `"elevenlabs_voice_id"` property in `config.json`.
- **Default Voice**: `ZF6FPAbjXT4488VcRRnw`
- To evaluate other voices, browse the [ElevenLabs Voice Library](https://elevenlabs.io/app/speech-synthesis/text-to-speech), copy the Voice ID, and update `config.json`. The server dynamically loads the configured Voice ID without requiring code modifications.

---

## Starting SPIDY Voice

### Option A: Direct Server Execution
```powershell
.\.venv\Scripts\python.exe server.py
```
Open Chrome and navigate to:
```
http://localhost:8340
```

### Option B: PowerShell Automation Launcher
```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\launch-session.ps1
```

### Option C: Acoustic Double-Clap Trigger
```powershell
.\.venv\Scripts\python.exe .\scripts\clap-trigger.py
```

---

## Troubleshooting

| Issue | Resolution |
|-------|------------|
| **No audio in Chrome** | Click anywhere on the browser window to enable Web Audio playback (Chrome Autoplay policy). |
| **Microphone not transcribing** | Ensure Chrome has permission to access your microphone under `chrome://settings/content/microphone`. |
| **Port 8340 occupied** | The server automatically scans for the next available port (e.g. 8341). You can also set a custom port in `config.json`. |
| **Playwright error during search** | Run `.\.venv\Scripts\python.exe -m playwright install chromium`. |
| **Missing API keys** | The server will start and serve the UI, displaying a friendly prompt indicating that keys need to be added to `config.json`. |
