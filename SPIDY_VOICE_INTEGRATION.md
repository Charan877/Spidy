# SPIDY Voice Integration Specification (Future Architecture)

> Architectural blueprint for future interface-based integration between **SPIDY Voice** and **SPIDY — Autonomous Software Engineering**.
>
> **Notice**: This document outlines planned integration boundaries and protocols. No integration code is implemented in the current standalone release.

---

## 1. Architectural Philosophy

The integration between **SPIDY Voice** and the **SPIDY Autonomous Software Engineering System** must remain **interface-driven, loosely coupled, and decoupled at the process/network level**. 

Neither project should become an internal dependency or monolithic package inside the other. Instead:
- **SPIDY Autonomous Software Engineering** acts as the primary engineering engine (orchestrator, project planner, code generation, verification gates, runtime isolation).
- **SPIDY Voice** acts as an intelligent multimodal client (speech-to-text, audio rendering, voice synthesis, ambient awareness, local desktop automation).

---

## 2. Target End-to-End Pipeline

```
       [User Speech]
             │
             ▼
  ┌─────────────────────────────────────────────────────────┐
  │                   SPIDY Voice Client                    │
  │  1. Audio Capture (Chrome Web Speech API / mic)         │
  │  2. Text Transcription                                  │
  │  3. Intent Pre-Classification                           │
  └──────────────────────────┬──────────────────────────────┘
                             │
                             ▼ REST / WebSocket Bridge
  ┌─────────────────────────────────────────────────────────┐
  │         SPIDY Autonomous Engineering System             │
  │                     (Port 8501)                         │
  │  - Command & Prompt Ingestion (`/api/build`, `/api/chat`) │
  │  - Multi-Agent Pipeline (Planner, Coder, Tester, Runner)│
  │  - Real-Time Build State & Event Broadcasts (`/ws`)     │
  └──────────────────────────┬──────────────────────────────┘
                             │
                             ▼ Structured Event Stream
  ┌─────────────────────────────────────────────────────────┐
  │                   SPIDY Voice Client                    │
  │  1. Status Parsing (Phase, Gate Results, Verdicts)      │
  │  2. Natural Summary Formulation                         │
  │  3. Neural TTS (ElevenLabs `ZF6FPAbjXT4488VcRRnw`)       │
  │  4. Audio Delivery via Client Interface                 │
  └──────────────────────────┬──────────────────────────────┘
                             │
                             ▼
     [Spoken Voice Update to User]
```

---

## 3. Integration Boundaries & Contracts

### A. Command & Requirement Ingestion
- **Protocol**: HTTP `POST /api/build` or `POST /api/chat`
- **Payload**:
  ```json
  {
    "goal": "Build a real-time Markdown editor with preview",
    "language": "TypeScript",
    "client": "spidy-voice",
    "voice_session_id": "v-8340-001"
  }
  ```
- **Voice Client Responsibility**: Capture speech, extract programming requirement, and transmit cleanly without extraneous conversational tags.

### B. Event Streaming & Telemetry Bridge
- **Protocol**: WebSocket `ws://127.0.0.1:8501/ws`
- **Events Subscribed**:
  - `PHASE_TRANSITION` (`DISCOVER` -> `BUILD` -> `RUN` -> `TEST` -> `VERIFY` -> `COMPLETE`)
  - `GATE_EVALUATION` (`Generation Gate`, `Architecture Compliance Gate`, `Health Verification`)
  - `RECOVERY_EVENT` (`RECOVERING`, `RETRYING (Attempt 1/3)`)
  - `TERMINATION_EVENT` (`COMPLETED`, `FAILED`, `INTERRUPTED`)
- **Voice Response Strategy**: Rather than speaking every granular log line, SPIDY Voice summarizes key milestones (e.g. *"Code generation complete. Launching server process on port 9000."*).

### C. Voice Synthesis (TTS)
- **Engine**: ElevenLabs API with authoritative voice ID (`ZF6FPAbjXT4488VcRRnw`).
- **Buffering**: Chunked sentence boundary streaming to eliminate latency before audio begins playing.
- **Audio Output**: Web Audio / HTML5 Audio in the browser interface.

### D. State Reconciliation & Control Actions
- **Voice Control Commands**:
  - *"SPIDY stop build"* -> Maps to `POST /api/stop` (graceful user interruption with `USER_CANCELLED`).
  - *"SPIDY status"* -> Queries `GET /api/state` and speaks current phase, progress percent, and runtime health.
  - *"SPIDY open preview"* -> Queries `runtime_url` from SPIDY state and opens the verified application in the browser.

---

## 4. Security & Isolation Requirements

1. **Process Isolation**: The voice server (port 8340) and engineering server (port 8501) run in distinct operating system processes with separate virtual environments (`SPIDY_VOICE\.venv` vs `D:\AI_Coding_Agent\.venv`).
2. **Port Conflict Safeguards**: Port 8500-8502 are strictly reserved for the SPIDY Control Server. SPIDY Voice defaults to port 8340 and will never claim 8500-8502.
3. **Secret Encapsulation**: Neither service exposes raw API keys. SPIDY Voice securely loads its OpenRouter provider configuration and ElevenLabs keys without secret duplication.

---

## 5. Phased Integration Roadmap

- **Phase 1 (Complete)**: Standalone installation, adaptation, identity creation, and ElevenLabs voice configuration in `SPIDY_VOICE`.
- **Phase 2 (Future)**: Lightweight HTTP/WebSocket adapter client in SPIDY Voice connecting to SPIDY Server API (`http://127.0.0.1:8501`).
- **Phase 3 (Future)**: Bidirectional audio status notifications during autonomous software builds.
- **Phase 4 (Future)**: Voice-driven approval for complex project architectures and interactive clarification queries.
