# Development Guide (Windows)

## Prerequisites
- Windows 10/11
- Python 3.11+
- PowerShell 5.1+

## Setup
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
Copy-Item .env.example .env
Copy-Item config\config.example.json config\config.json
```

## Running Tests & Linting
```powershell
$env:QT_QPA_PLATFORM = "offscreen"
pytest -v
ruff check src tests
```

## Running SPIDY
```powershell
# Launch native PySide6 desktop companion
spidy

# Print non-secret startup diagnostics only
spidy --status
```

## Package Layout
- `src/spidy/core/` — Configuration, event bus, secret-redacting logging, runtime state.
- `src/spidy/security/` — Windows DPAPI, `.env` loader, redaction.
- `src/spidy/persistence/` — SQLite WAL database & repositories (metadata only).
- `src/spidy/memory/` — Factual and episodic memory service.
- `src/spidy/tools/` — Typed tool execution and approval gating.
- `src/spidy/intelligence/` — Multi-provider LLM router, intent classifier, conversation engine.
- `src/spidy/orchestration/` — DAG validator and parallel task executor.
- `src/spidy/integrations/google/` — Multi-account Google OAuth 2.0 PKCE hub, read-only Calendar & Gmail.
- `src/spidy/voice/` — Audio/voice state and pipeline interfaces.
- `src/spidy/computer_use/` — Desktop context, strategy selection, and honest verification contracts.
- `src/spidy/ui/` — Native PySide6 character, Dynamic Island, Developer Workspace, and Qt bridge.
