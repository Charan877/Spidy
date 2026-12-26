# SPIDY V1 Task Checklist

## Milestones & Status

### Milestone 1: Core Voice & Backend Architecture
- [x] FastAPI backend server (`server.py`)
- [x] OpenRouter LLM provider abstraction (`llm_provider.py`)
- [x] ElevenLabs neural TTS integration (`tts_provider.py`)
- [x] Playwright browser automation (`browser_tools.py`)

### Milestone 2: PySide6 Desktop Companion
- [x] PySide6 Desktop application entry point (`desktop_companion/main.py`)
- [x] Dynamic Island UI & Presence States (`dynamic_island.py`)
- [x] Spidy Character Core (`spidy_character.py`)
- [x] WebSocket client (`desktop_companion/ws_client.py`) & backend adoption logic

### Milestone 3: Runtime MCP Client & Tool Integration
- [x] Official Model Context Protocol SDK v2.3.0 Client Manager (`mcp_client.py`)
- [x] Stdio transport, session initialization, tool discovery, and invocation (`tests/test_mcp_v2_integration.py`)

### Milestone 4: V1 Reliability & Security Hardening
- [x] Protected system path validation against path traversal and credential access (`computer_tools.py`)
- [x] Destructive terminal command blocking (`computer_tools.py`, `tests/test_security_hardening.py`)
- [x] Consequential tool authorization and WebSocket permission gating (`server.py`, `voice_permissions.py`)

### Milestone 5: Backend Lifecycle & Microphone Reliability
- [x] Backend lifecycle port release and graceful shutdown (`tests/test_backend_lifecycle.py`)
- [x] Audio device enumeration and microphone recovery validation (`tests/test_microphone_reliability.py`)

## Verification Status
- Focused microphone and device enumeration tests passed (`2/2 passed`).
- Comprehensive audio and VAD test suite passed (`48/48 passed`).
- Backend lifecycle tests passed (`3/3 passed`).

## Known Issues & Notes
- Ensure port `8340` is cleanly released on exit to prevent orphan processes.

