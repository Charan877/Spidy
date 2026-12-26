# CLAUDE.md

This workspace is **SPIDY Voice** — an autonomous AI voice assistant with voice interaction, browser automation, screen vision, and acoustic trigger capabilities.

Adapted from the open-source project by Julian Ivanov: https://github.com/Julian-Ivanov/jarvis-voice-assistant

---

## Workspace Structure

```
.
├── LICENSE                    # MIT License (upstream attribution)
├── README.md                  # Comprehensive project documentation
├── SETUP.md                   # Setup guide and instructions
├── SPIDY_VOICE_INTEGRATION.md # Future integration architecture
├── config.example.json        # Template configuration
├── config.json                # Local configuration (gitignored)
├── requirements.txt           # Python dependencies
├── server.py                  # FastAPI backend server
├── browser_tools.py           # Playwright browser automation
├── screen_capture.py          # Screenshot capture + Claude Vision
├── frontend/
│   ├── index.html             # SPIDY Web UI
│   ├── main.js                # Speech Recognition + WebSocket + Audio
│   └── style.css              # Dark theme with interactive Orb
└── scripts/
    ├── clap-trigger.py        # Acoustic double-clap detector
    └── launch-session.ps1     # Workspace session launcher
```

---

## Quick Commands

- **Run Server**: `.\.venv\Scripts\python.exe server.py`
- **Install Requirements**: `.\.venv\Scripts\python.exe -m pip install -r requirements.txt`
- **Install Browser**: `.\.venv\Scripts\python.exe -m playwright install chromium`
- **Run Clap Trigger**: `.\.venv\Scripts\python.exe .\scripts\clap-trigger.py`
- **Launch Session**: `powershell -ExecutionPolicy Bypass -File .\scripts\launch-session.ps1`
