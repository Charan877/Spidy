# SPIDY

SPIDY is a native Windows desktop AI companion built with **PySide6**.

> **Branch notice (`rebuild/native-desktop`):** This branch contains the rebuilt native Windows desktop application. The legacy web-dashboard branch remains untouched on `main` until final review.

## Identity
SPIDY uses a white spherical character with expressive eyes, floating hands, and no mouth, living inside a compact `148x50` floating Dynamic Island paired with a native Developer Workspace.

## Current Capabilities (`rebuild/native-desktop`)
| Subsystem | Package | Status |
| :--- | :--- | :--- |
| Core, Config, Events & Logging | `src/spidy/core/` | Implemented & unit-tested |
| Security (Windows DPAPI, Redaction, `.env`) | `src/spidy/security/` | Implemented & tested on Windows |
| SQLite (WAL) Persistence | `src/spidy/persistence/` | Implemented & unit-tested |
| Persistent Memory & Temporal Recall | `src/spidy/memory/` | Implemented & unit-tested |
| Tool Execution & Approval Gating | `src/spidy/tools/` | Implemented & unit-tested |
| Multi-Provider LLM Router & Conversation | `src/spidy/intelligence/` | Implemented (unit-tested; live probes pending) |
| Parallel DAG Task Orchestrator | `src/spidy/orchestration/` | Implemented & unit-tested |
| Google Multi-Account Hub (read-only Calendar & Gmail) | `src/spidy/integrations/google/` | Implemented (local DPAPI/mocked tests; live OAuth pending) |
| Voice & Computer-Use Contracts | `src/spidy/voice/`, `src/spidy/computer_use/` | Foundation contracts implemented |
| Native PySide6 UI (Character, Dynamic Island, Workspace) | `src/spidy/ui/` | Implemented & offscreen UI-tested |

## Quick Start (Windows / PowerShell)
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
Copy-Item .env.example .env
Copy-Item config\config.example.json config\config.json

# Print startup diagnostics
.\scripts\dev.ps1 --status

# Launch native desktop companion
.\scripts\dev.ps1
```

## Testing & CI
```powershell
$env:QT_QPA_PLATFORM = "offscreen"
pytest -v
ruff check src tests
```
GitHub Actions CI runs on `windows-latest` (Python 3.11 and 3.12) via `.github/workflows/ci.yml`.

## Documentation
- [Architecture Overview](docs/architecture.md)
- [Development Guide](docs/development.md)
- [Security Architecture](docs/security.md)
- [Google Cloud OAuth Setup](docs/google-setup.md)
- [Contributing](CONTRIBUTING.md)

## License
See [LICENSE](LICENSE).
