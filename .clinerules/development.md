# SPIDY Development & Runtime Rules

## 1. Virtual Environment
- **Python Path**: `D:\AI_Coding_Agent\SPIDY_VOICE\.venv\Scripts\python.exe`
- Always run scripts, backend servers, and test suites within this isolated virtual environment.

## 2. Startup & Backend Adoption
- **Companion Launcher**: `python desktop_companion/main.py`
- **Backend Lifecycle**: The companion checks `http://localhost:8340/health`. If offline, it spawns `server.py` as a managed subprocess. If already active, it adopts the existing backend.
- **Avoid Duplicates**: Never spawn parallel backend servers on port `8340`.

## 3. Testing Standards
- Run tests via pytest inside `.venv`:
  ```powershell
  .\.venv\Scripts\pytest tests/
  ```
- Verify changes with relevant test suites and live checks before marking tasks complete.
