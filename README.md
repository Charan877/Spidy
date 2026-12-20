# SPIDY

[![CI](https://github.com/Charan877/Spidy/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Charan877/Spidy/actions/workflows/ci.yml)
![Platform](https://img.shields.io/badge/platform-Windows%2010%2F11-0078D4)
![Python](https://img.shields.io/badge/python-3.11%2B-3776AB)
![UI](https://img.shields.io/badge/UI-PySide6-41CD52)

SPIDY is a native Windows AI desktop companion built with **Python** and **PySide6**.

It pairs a compact `148x50` floating Dynamic Island—hosting SPIDY's white spherical character with expressive eyes, floating hands, and no mouth—with a native desktop workspace, persistent memory, dependency-aware task execution, multi-provider LLM routing, and a DPAPI-protected Google Multi-Account Hub.

## Architecture

SPIDY keeps presentation, services, intelligence, persistence, and security strictly separated:

```text
src/spidy/
├── app.py                   # Application bootstrap & PySide6 launcher
├── core/                    # Config, typed EventBus, secret-redacting logging, AppState
├── security/                # Windows DPAPI secret storage, safe .env loader, redaction
├── persistence/             # SQLite (WAL) repositories — metadata & history only
├── memory/                  # Factual & episodic memory with secret refusal & temporal recall
├── tools/                   # Typed ToolRegistry, ApprovalGate, and built-in tools
├── intelligence/            # LLM providers, cooldown router, intent classifier, conversation loop
├── orchestration/           # DAG validator & parallel checkpointing TaskExecutor
├── integrations/google/     # Multi-account OAuth 2.0 PKCE hub, read-only Calendar & Gmail
├── voice/                   # Voice state & speech-normalization contracts
├── computer_use/            # Strategy selection & action-verification contracts
└── ui/                      # Native PySide6 character, Dynamic Island, Workspace, Qt bridge
```

## Implementation Status

| Subsystem | Status | Notes |
| :--- | :--- | :--- |
| Core, Config, Events & Logging | **Implemented & tested** | Unit-tested + `spidy --status` verified |
| Security (Windows DPAPI, Redaction, `.env`) | **Implemented & tested** | Verified on Windows 11 with real DPAPI round-trips |
| SQLite (WAL) Persistence | **Implemented & tested** | Metadata only; foreign-key cascades verified |
| Persistent Memory & Temporal Recall | **Implemented & tested** | Secret refusal, superseding updates, relative dates |
| Tool Execution & Approval Gating | **Implemented & tested** | `LOW`/`MEDIUM`/`HIGH`/`CRITICAL` gating, timeouts, `psutil` & clock tools |
| Parallel DAG Task Orchestrator | **Implemented & tested** | Cycle detection, concurrent overlap, checkpoint resume, failure skipping |
| Multi-Provider LLM Router & Conversation | **Implemented, not live-tested** | Groq, OpenRouter, Cloudflare Workers AI, Gemini, DeepSeek, Ollama; unit-tested with stub providers |
| Google Multi-Account Hub | **Implemented, not live-tested** | DPAPI isolation, PKCE, `.env`/JSON loading, read-only Calendar v3 & Gmail v1; live OAuth sign-in pending |
| Native PySide6 UI | **Implemented (offscreen tested)** | White spherical character, `148x50` Dynamic Island, Workspace, Qt EventBus bridge; interactive chat/Google panels planned |
| Voice Pipeline | **Contract only** | State enum & markdown-to-speech normalizer; mic capture, VAD, barge-in & TTS runtime planned |
| Computer Use | **Contract only** | Strategy selector & honest `ActionOutcome` model; Windows UIA, screen capture & Playwright runtime planned |

## Setup (Windows / PowerShell)

```powershell
git clone https://github.com/Charan877/Spidy.git
cd Spidy

python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"

Copy-Item .env.example .env
Copy-Item config\config.example.json config\config.json
```

Configure only the provider keys you want in `.env` (for example `GROQ_API_KEY`, `OPENROUTER_API_KEY`, or `CLOUDFLARE_API_TOKEN`). For Google Calendar and Gmail read-only access, follow [docs/google-setup.md](docs/google-setup.md).

## Running SPIDY

```powershell
# Print non-secret startup diagnostics
.\scripts\dev.ps1 --status

# Launch the native desktop companion
.\scripts\dev.ps1
```

## Testing & Linting

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
pytest -v
ruff check src tests
```

GitHub Actions CI runs on `windows-latest` across Python 3.11 and 3.12 via [.github/workflows/ci.yml](.github/workflows/ci.yml).

## Security & Privacy

- OAuth tokens and sensitive credentials are encrypted with **Windows DPAPI** under `data/tokens/`—never in SQLite or conversational memory.
- Memory and logging reject/redact detected API keys, OAuth secrets, and bearer tokens automatically.
- Actions above `LOW` risk require explicit approval from an attached `ApprovalGate`.
- `.env`, `config/config.json`, `credentials/`, `data/`, `*.db`, and `*.dpapi` are gitignored.

See [docs/security.md](docs/security.md) for details.

## Documentation

- [Architecture Overview](docs/architecture.md)
- [Development Guide](docs/development.md)
- [Security Architecture](docs/security.md)
- [Google Cloud OAuth Setup](docs/google-setup.md)
- [Contributing](CONTRIBUTING.md)

## Planned Milestones

1. Live validation of cloud LLM providers and Google OAuth Calendar/Gmail flows.
2. Interactive chat, memory, and Google Accounts controls inside `WorkspaceWindow`.
3. Live voice pipeline (`sounddevice`, VAD, barge-in, TTS).
4. Live Windows UIA, screen capture, and Playwright browser automation with independent verification.

## License

Licensed under the [Apache License 2.0](LICENSE).
