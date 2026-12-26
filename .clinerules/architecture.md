# SPIDY Architecture Rules

## 1. Client-Server Desktop Architecture
- **Desktop Client**: PySide6 Windows application (`desktop_companion/`). Contains the Dynamic Island, Spidy Character Core, and dynamic UI surfaces.
- **Backend Server**: FastAPI (`server.py`) running on `localhost:8340`. Orchestrates LLM reasoning (`OpenRouterProvider`), ElevenLabs neural TTS, Playwright automation, and screen capture.
- **Communication**: Bi-directional WebSockets (`/ws`) and REST HTTP endpoints (`/health`, `/shutdown`).
- **Browser Frontend**: Alternative browser debugging interface (`frontend/`).

## 2. Component Boundaries
- Keep UI rendering (PySide6) strictly separated from backend intelligence and tool execution (FastAPI).
- UI updates must occur on the main Qt thread.
- Background tasks (LLM queries, audio capture, TTS synthesis) run asynchronously or in worker threads.
