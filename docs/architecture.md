# SPIDY Desktop — Architecture Overview

## Design Principles
1. **Native Desktop First:** PySide6 owns the companion character, Dynamic Island, and Developer Workspace. No web dashboard wrapper.
2. **Strict Dependency Direction:** Presentation (`ui/`) depends on application services (`services/`), never directly on SQLite, `.env`, or OAuth tokens.
3. **Credential Separation:** Secrets and OAuth refresh tokens are encrypted via Windows DPAPI (`security/dpapi.py`) outside SQLite and conversational memory.
4. **Honest State & Verification:** Providers, APIs, permissions, and computer-use actions report actual verified outcomes rather than optimistic guesses.

## Package Layout (`src/spidy/`)
- `core/`: Configuration, typed internal event bus, secret-redacting logging, authoritative state snapshots.
- `security/`: Windows DPAPI secret storage, safe `.env` loader, secret detection and redaction.
- `persistence/`: SQLite (WAL) repositories for memories, tasks, and non-secret Google account metadata.
- `memory/` *(Phase 2)*: Persistent episodic & factual memory, temporal recall.
- `intelligence/` *(Phase 2)*: LLM fallback chain, temporal grounding, search, agent controller.
- `orchestration/` *(Phase 2)*: Explicit planner, DAG task orchestrator, checkpoint recovery.
- `integrations/google/` *(Phase 3)*: Multi-account OAuth 2.0 PKCE hub, read-only Calendar & Gmail.
- `voice/` *(Phase 4)*: Audio capture, VAD, acoustic barge-in, speech normalization, TTS.
- `computer_use/` *(Phase 4)*: Desktop context, strategy selection, UIA, honest verification, native worker supervisor.
- `ui/` *(Phase 5)*: White spherical SPIDY character (expressive eyes, floating hands, no mouth), Dynamic Island, Developer Workspace.
