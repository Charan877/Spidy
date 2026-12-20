# SPIDY

SPIDY is a native Windows desktop AI companion built with **PySide6**.

> **Branch notice (`rebuild/native-desktop`):** This branch hosts the modular native desktop rebuild. The legacy web-dashboard branch remains untouched on `main`.

## Product Identity
SPIDY is a white spherical desktop companion with expressive eyes, floating hands, and a mouth-free design, living inside a compact floating Dynamic Island paired with a unified Developer Workspace.

## Current Status — Phase 1 (Foundation)
| Phase | Status | Scope |
| :--- | :--- | :--- |
| **Phase 1 — Foundation** | Implemented | `pyproject.toml`, `core/`, `security/` (Windows DPAPI + redaction + `.env` loader), `persistence/` (SQLite WAL repositories), unit tests |
| Phase 2 — Core Engine | Planned | Persistent memory, LLM fallback chain (Groq, OpenRouter, Cloudflare Workers AI, Gemini, Ollama), planner & orchestrator, domain-split tools |
| Phase 3 — Google Hub | Planned | Multi-account OAuth 2.0 PKCE, DPAPI token store, read-only Calendar & Gmail |
| Phase 4 — Voice & Computer Use | Planned | Audio capture, VAD, barge-in, TTS, DesktopContext, UIA, native worker supervisor |
| Phase 5 — Native PySide6 UI | Planned | White spherical SPIDY character, Dynamic Island, Developer Workspace |
| Phase 6 — Polish & Release | Planned | CI, Windows packaging, legacy web cleanup |

## Quick Start (Windows / PowerShell)
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
Copy-Item .env.example .env
Copy-Item config\config.example.json config\config.json
```

Run tests:
```powershell
pytest -v
```

## Documentation
- [Architecture Overview](docs/architecture.md)
- [Google Cloud OAuth Setup](docs/google-setup.md)

## Security
- Never commit `.env`, `config/config.json`, `credentials/`, `*.db`, or `*.dpapi` files.
- OAuth tokens and sensitive credentials are encrypted with **Windows DPAPI** outside SQLite and conversational memory.
- Logging and memory pipelines redact detected API keys and bearer tokens automatically.

## License
See [LICENSE](LICENSE).
