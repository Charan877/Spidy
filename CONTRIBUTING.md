# Contributing to SPIDY

Thanks for contributing to SPIDY.

## Guidelines
1. Keep presentation (`src/spidy/ui/`) decoupled from persistence, `.env`, and external APIs via `EventBus` and `ui/bridge.py`.
2. Never commit `.env`, `config/config.json`, `credentials/`, `*.db`, `*.dpapi`, or real secrets.
3. Keep SPIDY's visual identity consistent: white spherical character, expressive eyes, floating hands, mouth-free design.
4. Add behavioral unit or UI tests for every change and distinguish verified behavior from mocked external calls.
5. Run `ruff check src tests` and `pytest -v` (with `QT_QPA_PLATFORM=offscreen` for headless runs) before opening a pull request.
