# SPIDY — MULTI-AGENT INTELLIGENCE ARCHITECTURE SPECIFICATION
**Document Type:** Architectural Assessment, Target Design, & Incremental Implementation Roadmap  
**Target Root:** `D:\AI_Coding_Agent\SPIDY_VOICE`  
**Status:** ARCHITECTURE DESIGN ONLY (Awaiting User Authorization for Implementation)  
**Reference Baseline:** 291 / 291 Tests Passing (Phase 1 Audit Clean)  
**Date:** October 24, 2026  

---

## 1. EXECUTIVE SUMMARY

The objective of SPIDY Phase 2 is to evolve the desktop companion from a monolithic ReAct controller with ad-hoc fast-path switches into a robust, observable **Multi-Agent Intelligence Architecture** without breaking its existing 291-test baseline, real-time voice pipeline, or PySide6 desktop presence.

### Core Audit Discoveries
1. **Existing Foundations Already in Place**: SPIDY already possesses the skeleton of an agent delegation system in `task_orchestrator.py` (`TaskSession`, `OrchestratedStep`) and `specialized_agents.py` (`AgentRole`, `SpecializedAgent`, `SubtaskDelegation`, `AgentTeamOrchestrator`). However, in the current runtime path (`server.py` $\rightarrow$ `agent_controller.py`), these specialized agents are bypassed in favor of a monolithic ReAct prompt sending 40+ tool schemas indiscriminately to a single LLM call.
2. **Competing Control Loops & Scattered Intent Logic**: Intent classification and fast-path execution are fragmented across three separate layers: `server.py` (`try_fast_path` and 10 inline early-return blocks), `agent_controller.py` (`match_deterministic_intent` and `_try_deterministic_fast_path`), and `transcript_gate.py` (`classify_mid_task_utterance`). Task status is similarly tracked across four disjoint objects (`TaskManager`, `TaskOrchestrator`, `AutonomousAgentController._active_tasks`, and `server._active_voice_task`).
3. **The Target Design**: A unified, lightweight, in-process multi-agent architecture centered on:
   - **Unified Intent Router (`intent_router.py`)**: A single authoritative classification stage separating deterministic fast paths (<15ms, zero LLM) from agent-delegated workflows.
   - **Chief Orchestrator (`task_orchestrator.py`)**: Authoritative owner of the canonical `TaskSession` lifecycle (`RECEIVED` $\rightarrow$ `CLASSIFIED` $\rightarrow$ `PLANNED` $\rightarrow$ `QUEUED` $\rightarrow$ `RUNNING` $\rightarrow$ `VERIFYING` $\rightarrow$ `COMPLETED`).
   - **Scoped Logical Agents (`specialized_agents.py`)**: Four focused logical agents (`ResearchAgent`, `ComputerControlAgent`, `MediaPlaybackAgent`, and `ContextMemoryAgent`) running with least-privilege tool subsets, specialized system prompts, and designated model tiers.
   - **Resource Ownership Arbitration**: Strict serialization locks for physical actuators (Microphone, Desktop Keyboard/Mouse, Host Speaker TTS) while allowing non-interfering background research concurrency.
   - **Ground-Truth Verification & Observability**: Strict distinction between action execution and physical verification, paired with end-to-end trace correlation and exactly-once latency finalization.

---

## 2. PART 1 — MAP OF THE EXISTING ARCHITECTURE

```mermaid
flowchart TD
    subgraph AudioCapturePipeline ["Audio & Speech Pipeline"]
        MIC[Microphone Capture] --> VAD[Silero / WebRTC VAD]
        VAD --> SEG[Speech Segmentation]
        SEG --> STT[Groq Whisper Turbo STT]
        STT --> CORR[Phonetic Correction]
        CORR --> GATE[Transcript Quality Gate]
    end

    subgraph ServerIngestion ["Server Ingestion Layer (server.py)"]
        GATE --> DEDUP[Utterance & Text Deduplication]
        DEDUP --> PERM[Voice Permission Challenge]
        PERM --> Q_CHECK{Agent Busy?}
        Q_CHECK -- Yes --> VTQ[VoiceTaskQueue 300s TTL]
        Q_CHECK -- No --> DISPATCH[process_message Entrypoint]
    end

    subgraph FragmentedRouting ["Fragmented Routing & Intent Resolution"]
        DISPATCH --> FP1[server.py: try_fast_path]
        FP1 -- Miss --> FP2[server.py: inline early returns]
        FP2 -- Miss --> MONO[agent_controller.py: run_autonomous_loop]
        MONO --> ALL_TOOLS[Monolithic SPIDY_TOOLS 40+ Schemas]
    end

    subgraph ExistingDormantDelegation ["Dormant Agent Abstractions"]
        TORCH[task_orchestrator.py: TaskOrchestrator]
        SAGENTS[specialized_agents.py: AgentTeamOrchestrator]
    end

    subgraph PresentationLayer ["Desktop Companion (PySide6)"]
        DISPATCH --> WS[WebSocket Event Stream]
        WS --> WIN[CompanionWindow & DynamicIsland]
        WIN --> STATES[9 Visual State Indicators]
    end

    style FragmentedRouting fill:#ffe6e6,stroke:#ff6666
    style ExistingDormantDelegation fill:#fff2cc,stroke:#d6b656
```

### Component Details

| Component Name & Source | Current Responsibilities | Invocation Path | Inputs & Outputs | Dependencies | Existing Tests | Confirmed Limitations |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Audio Capture**<br>`audio_capture.py` | PyAudio mic streaming, energy/VAD segmentation, speech suppression during TTS, echo prevention. | Dedicated daemon thread started on server launch (`audio_capture_manager.start()`). | **In:** 16kHz PCM audio.<br>**Out:** WAV bytes segment, duration, RMS. | `pyaudio`, `webrtcvad`, `torch` (optional Silero), `transcript_gate`. | `test_audio_feedback_and_deduplication.py`, `test_phase4_voice_stt.py` | Single microphone input stream; thread boundary requires safe asyncio event loop marshaling. |
| **Transcript Gate**<br>`transcript_gate.py` | Quality checks: length, Whisper hallucination sink rejection, echo similarity, progressive dedup, dangling speech. | Called synchronously inside `audio_capture.py` and `server.py`. | **In:** Raw text, audio duration, agent state.<br>**Out:** `GateDecision(accepted, status, reason)`. | `contextual_correction.py`, `runtime_identity.py`. | `test_speech_recognition_hardening.py`, `test_spidy_security_and_rss.py` | Hallucination duration threshold ($\ge 3.0\text{s}$) leaves short noise bursts ($<1.5\text{s}$) to be caught downstream. |
| **Voice Task Queue**<br>`task_manager.py` | Bounded FIFO queue (`max_size=10`), canonical 300.0s TTL, purge expired tasks, cancellation. | Invoked when `is_busy=True` in `server._on_speech_detected_callback`. | **In:** Command text, metadata, priority.<br>**Out:** `VoiceTask` object. | `collections.deque`, `dataclasses`. | `test_voice_task_queue.py`, `test_voice_pipeline_reliability.py` | Bounded to single-task FIFO; does not distinguish background tasks from serialized foreground tasks. |
| **Server & Fast-Paths**<br>`server.py` | WebSocket hub, `try_fast_path` execution, session context, TTS orchestration, early returns. | FastAPI routes (`/ws`, `/api/*`) and audio capture callback. | **In:** Transcripts, WebSocket JSON payloads.<br>**Out:** Spoken answers, audio MP3/WAV, UI events. | `fastapi`, `httpx`, `computer_tools`, `live_information_manager`, `tts_provider`. | `test_spidy_voice.py`, `test_weather_fastpath_and_latency.py` | Monolithic (3,250+ lines). Mixes socket networking, routing, tool execution, and latency tracking. |
| **Agent Controller**<br>`agent_controller.py` | Autonomous multi-step ReAct loop (up to 6 iterations), fallback LLM chain, prompt assembly. | Invoked by `server.process_message` when fast paths miss. | **In:** User query, conversation history, context.<br>**Out:** Final text answer, executed tool results. | `llm_provider`, `tool_registry`, `voice_event_bus`. | `test_agent_controller.py`, `test_autonomous_task_execution_and_alarms.py` | Monolithic tool schema (all 40+ tools loaded at once). Duplicates fast-path regexes from `server.py`. |
| **Task Orchestrator**<br>`task_orchestrator.py` | Goal tracking, step breakdown (`OrchestratedStep`), observations, verification status. | Dormant in primary flow; exercised in unit tests and status queries. | **In:** Goal description, priority.<br>**Out:** `TaskSession` state dictionary. | `voice_event_bus`, `specialized_agents`. | `test_orchestrator_delegations.py` | Not currently wired as the primary entry point in `server.py`. |
| **Specialized Agents**<br>`specialized_agents.py` | Agent role definitions (`CHIEF`, `RESEARCH`, `CODING`, `VERIFICATION`, `PLANNING`, `NEWS_INFO`, `DEVICE_CONTROL`). | Dormant in primary flow; exercised in unit tests. | **In:** Delegation objective, parent task ID.<br>**Out:** Subtask result dictionary. | `voice_event_bus`. | `test_specialized_agents.py` | Internal execution methods contain hardcoded stub dictionaries instead of invoking real tools/LLMs. |
| **Live Information**<br>`live_information_manager.py` | Google News RSS, BBC RSS, NPR fallback, port 443/53 connectivity check, memory caching. | Called directly by `server.py` in `is_news_request` block. | **In:** Category, query string, max items.<br>**Out:** `LiveInformationResult`. | `httpx`, `xml.etree.ElementTree`. | `test_voice_multitask_vision_news_location.py`, `test_spidy_security_and_rss.py` | Does not filter RSS articles by publication date/year. |
| **Tool Registry**<br>`tool_registry.py` | Central registry for 40+ computer, window, browser, vision, file, and system capabilities. | Executed by `agent_controller` and deterministic handlers. | **In:** Tool name, argument dict.<br>**Out:** Result dictionary (`success`, `message`). | `browser_tools`, `computer_tools`, `screen_vision`. | `test_real_browser_and_media_control.py` | Tools are not partitioned by capability tier or security risk. |
| **TTS Provider Manager**<br>`tts_provider.py` | Pipelined audio generation, sentence coalescing, Edge TTS streaming, Kokoro ONNX offline fallback. | Invoked by `server.synthesize_speech_resilient`. | **In:** Clean text, voice preference.<br>**Out:** Raw audio bytes, latency metadata. | `edge_tts`, `kokoro_onnx`, `sounddevice`. | `test_audio_playback_pipeline.py`, `test_phase3_3_kokoro.py` | Host speaker is a shared physical resource; concurrent synthesis playback causes collision without lock. |
| **Desktop Companion UI**<br>`desktop_companion/` | PySide6 window, OpenGL 3D character, Dynamic Island, halo glow indicators, visual state machine. | WebSocket client connected to `ws://localhost:8340/ws`. | **In:** WebSocket JSON messages (`agent_state`, etc.).<br>**Out:** Centered window rendering, animations. | `PySide6`, `OpenGL`. | `test_companion_positioning_and_centering.py`, `test_visual_state_indicators.py` | Assumes serialized state updates (`WORKING`, `QUEUED`, etc.); cannot display multiple concurrent agent sub-states. |

### Architectural Friction Identified
1. **Duplicate Intent Matching**:
   - `server.py:1432` has `try_fast_path(...)` with regexes for volume, battery, cpu, ram, time, date, window, timer, alarm, reminder, insomnia, weather.
   - `server.py:1974-2455` has another series of intent `if` statements for media, cancellation, task status, multitasking, memory, location, modes, market, news.
   - `agent_controller.py:121` has `match_deterministic_intent(...)` which repeats almost the identical regex patterns.
2. **Competing Task Representations**:
   - Four separate modules maintain independent ideas of "active task": `server._active_voice_task`, `agent_controller._active_tasks`, `task_manager.task_manager._active_tasks`, and `task_orchestrator.task_orchestrator._active_session_id`.
3. **Monolithic Tool Bloat**:
   - Every LLM invocation in `agent_controller` receives the entire `SPIDY_TOOLS` list (40+ tool schemas), inflating token consumption and degrading latency.

---

## 3. PART 2 — DETERMINATION OF EXISTING AGENTS & CLASSIFICATION

| Capability | Current State | Audit Classification | Architecture Disposition |
| :--- | :--- | :--- | :--- |
| **Central Orchestrator** | `task_orchestrator.TaskOrchestrator` & `agent_controller.AutonomousAgentController` exist, but runtime uses a monolithic ReAct loop in `agent_controller`. | **Partially Implemented** | **Consolidate into Logical Chief Orchestrator** inside the main process. Unify task session ownership. |
| **Intent Routing** | Fragmented across `server.try_fast_path`, `server.process_message`, and `agent_controller.match_deterministic_intent`. | **Implemented but Incompletely Verified (Fragmented)** | **Extract into Logical Intent Router (`intent_router.py`)**. Authoritative single stage before LLM. |
| **Planning & Reasoning** | `agent_controller` executes multi-step ReAct. `specialized_agents.AgentRole.PLANNING` exists as a stub. | **Partially Implemented** | **Integrate Planning into Chief Orchestrator**. Use lightweight planning prompt for multi-step goals. |
| **Computer & App Control** | `browser_tools.py`, `computer_tools.py`, `windows_computer_control.py` are robust, verified, and protected with permission gates. | **Implemented & Verified** | **Wrap as Logical `ComputerControlAgent`**. Scoped tools (`open_application`, `focus_window`, etc.). |
| **Research & Live Info** | `live_information_manager.py` provides verified Google News RSS, BBC RSS, and weather. `search_web` tool works via browser. | **Implemented & Verified** | **Wrap as Logical `ResearchAgent`**. Scoped tools (`fetch_news`, `search_web`, `read_page`). |
| **Media & Playback** | `media_controller.py` and `computer_tools.control_media` provide verified volume, play/pause, YouTube ad skipping. | **Implemented & Verified** | **Wrap as Logical `MediaPlaybackAgent`**. Scoped deterministic media tools. |
| **Memory & Context** | `memory_manager.py` (JSON persistence) and `conversation_manager.py` (reference resolution) are implemented and verified. | **Implemented & Verified** | **Wrap as Logical `ContextMemoryAgent`**. Scoped memory remember/recall tools. |
| **Delegation & Verification**| `specialized_agents.py` has delegation classes; `verify_window_present` and ground-truth checks exist in tools. | **Partially Implemented** | **Connect Delegation directly to Real Agents & Tool Executor**. Ground truth required before completion. |

### Process Model Evaluation: In-Process Logical Agents vs. Multi-Process
* **Recommendation: Logical Agents within the Existing Asyncio Process.**
* **Justification**:
  1. *Zero IPC Overhead*: Spawning separate Python processes for each agent would multiply memory footprint ($5\times$ PySide6/PyAudio/Torch environments), complicate shared Windows handles, and degrade voice latency.
  2. *Resource Contention*: The microphone, Windows display screen, active foreground window, and host audio speakers are physical host singletons that cannot be multiplexed by independent OS processes without complex inter-process locks.
  3. *Native Async Concurrency*: Python's `asyncio` natively supports cooperative multi-tasking (e.g. running an async HTTP news fetch while streaming an LLM answer) with zero cross-process serialization cost.

---

## 4. PART 3 — TARGET ARCHITECTURE DESIGN

```mermaid
flowchart TD
    USER_VOICE([User Speech / Text]) --> INTAKE[Intake & Transcription]
    INTAKE --> ROUTER[Unified Intent Router]

    subgraph FastPathRouting ["Zero-LLM Fast Paths (<15ms)"]
        ROUTER -- Deterministic Match --> FAST_EXEC[Direct Execution Engine]
        FAST_EXEC --> TTS_QUICK[Quick TTS Response]
    end

    subgraph OrchestratorScope ["Chief Orchestrator (task_orchestrator.py)"]
        ROUTER -- Non-Deterministic / Multi-Step --> CHIEF[Chief Orchestrator]
        CHIEF --> LIFECYCLE[TaskSession State Machine]
        LIFECYCLE --> ARBITER[Resource Arbiter]
    end

    subgraph LogicalSpecialists ["Scoped Logical Agents (specialized_agents.py)"]
        ARBITER --> AG_RES[Research & Info Agent]
        ARBITER --> AG_DEV[Computer Control Agent]
        ARBITER --> AG_MED[Media Playback Agent]
        ARBITER --> AG_MEM[Context & Memory Agent]
    end

    subgraph VerificationObservability ["Ground-Truth Verification & Metrics"]
        AG_DEV --> VERIFY[Physical Ground-Truth Verifier]
        AG_RES --> VERIFY
        VERIFY --> METRICS[Exactly-Once Latency & Trace Finalizer]
    end

    METRICS --> SYNTH[Resilient TTS Manager]
    SYNTH --> COMPANION[Desktop Companion Dynamic Island]

    style FastPathRouting fill:#e6ffec,stroke:#52c41a
    style OrchestratorScope fill:#e6f7ff,stroke:#1890ff
    style LogicalSpecialists fill:#f9f0ff,stroke:#722ed1
    style VerificationObservability fill:#fffbe6,stroke:#faad14
```

### A. Chief Orchestrator (`task_orchestrator.py`)
* **Role**: Authoritative lifecycle manager for all non-deterministic requests.
* **Responsibilities**:
  1. Creates a single `TaskSession` with a canonical `task_id` and monotonic `trace_id`.
  2. Synthesizes high-level plan steps using lightweight reasoning.
  3. Delegates individual steps to the appropriate specialized agent.
  4. Monitors step timeouts, retries, and cancellation events.
  5. Aggregates step observations into a concise final conversational spoken summary.
  6. Finalizes task telemetry and latency metrics exactly once.

### B. Unified Intent Router (`intent_router.py`)
* **Role**: Consolidated, single-pass classifier separating fast paths from agent tasks.
* **Categories**:
  1. `DETERMINISTIC_FAST_PATH`: Volume, battery, cpu, ram, time, date, timer, alarm, app launch, weather ($<15\text{ms}$, zero LLM).
  2. `INTERRUPTION`: "Stop", "cancel", "shut up", "be quiet" (triggers instant abort across all agents).
  3. `MID_TASK_QUERY`: "What are you doing?", "Task status" (returns concurrent progress summary without interrupting work).
  4. `SPECIALIZED_DELEGATION`: Direct single-agent queries (e.g. "What's in the news?", "Play music").
  5. `AUTONOMOUS_COMPLEX`: Multi-step, exploratory, or computer-use goals requiring Chief planning.

### C. Scoped Logical Agent Interfaces

```python
class AgentRole(str, Enum):
    CHIEF = "CHIEF"
    RESEARCH = "RESEARCH"
    COMPUTER_CONTROL = "COMPUTER_CONTROL"
    MEDIA_PLAYBACK = "MEDIA_PLAYBACK"
    CONTEXT_MEMORY = "CONTEXT_MEMORY"

@dataclass
class AgentRequest:
    task_id: str
    delegation_id: str
    trace_id: str
    role: AgentRole
    objective: str
    parameters: Dict[str, Any]
    timeout_seconds: float = 30.0
    cancel_token: asyncio.Event = field(default_factory=asyncio.Event)

@dataclass
class AgentResponse:
    delegation_id: str
    role: AgentRole
    success: bool
    summary: str
    data: Dict[str, Any] = field(default_factory=dict)
    evidence: Optional[str] = None
    error: Optional[str] = None
    duration_ms: float = 0.0

class BaseLogicalAgent(ABC):
    role: AgentRole
    allowed_tools: Set[str]
    model_tier: str  # "fast", "reasoning", "deterministic"

    @abstractmethod
    async def execute(self, request: AgentRequest) -> AgentResponse:
        pass
```

1. **`ResearchAgent`**:
   - *Tools*: `fetch_news`, `search_web`, `read_page`, `fetch_weather`, `fetch_market_quote`.
   - *Model*: Fast tier (Groq `qwen3.8-27b` / `llama-3.3-70b`).
   - *Scope*: Zero physical desktop interaction. Safe for concurrent background execution.
2. **`ComputerControlAgent`**:
   - *Tools*: `open_application`, `close_application`, `focus_window`, `minimize_window`, `maximize_window`, `click_element`, `type_text`.
   - *Model*: Chief/Reasoning tier (Groq / DeepSeek / Gemini).
   - *Scope*: Serialized physical desktop actuator. Protected by permission checks for destructive actions.
3. **`MediaPlaybackAgent`**:
   - *Tools*: `adjust_volume`, `mute_audio`, `toggle_play_pause`, `next_track`, `previous_track`, `skip_ad`.
   - *Model*: Deterministic (<5ms execution).
   - *Scope*: System audio/media control.
4. **`ContextMemoryAgent`**:
   - *Tools*: `remember_preference`, `recall_preference`, `resolve_reference`, `get_session_context`.
   - *Model*: Deterministic / Semantic embedding lookup.
   - *Scope*: User preferences and working memory store.

### D. Canonical Task Lifecycle

The unified lifecycle replaces the fragmented flags:

$$\text{RECEIVED} \longrightarrow \text{CLASSIFIED} \longrightarrow \begin{cases} \text{FAST\_PATH} \longrightarrow \text{COMPLETED} \\ \text{PLANNED} \longrightarrow \text{QUEUED} \longrightarrow \text{RUNNING} \longrightarrow \text{VERIFYING} \longrightarrow \text{COMPLETED} \end{cases}$$

```mermaid
stateDiagram-v2
    [*] --> RECEIVED
    RECEIVED --> CLASSIFIED: Intent Router
    
    CLASSIFIED --> EXECUTING_FAST: Deterministic Fast-Path
    EXECUTING_FAST --> COMPLETED: <15ms
    
    CLASSIFIED --> PLANNED: Complex Goal
    PLANNED --> QUEUED: Resource Busy / Wait Queue
    QUEUED --> RUNNING: Resource Acquired
    
    RUNNING --> WAITING_PERMISSION: High-Risk Action
    WAITING_PERMISSION --> RUNNING: User Voice/UI Approve
    WAITING_PERMISSION --> CANCELLED: User Deny / Timeout
    
    RUNNING --> VERIFYING: Actions Completed
    VERIFYING --> COMPLETED: Physical Ground Truth Confirmed
    VERIFYING --> RECOVERING: Ground Truth Mismatch
    RECOVERING --> RUNNING: Alternate Strategy
    RECOVERING --> FAILED: Max Retries (3) Exceeded
    
    RUNNING --> CANCELLED: Voice Interruption ("Stop")
    QUEUED --> EXPIRED: TTL (300s) Exceeded
    
    COMPLETED --> [*]
    FAILED --> [*]
    CANCELLED --> [*]
    EXPIRED --> [*]
```

### E. Concurrency & Resource Ownership Model

To prevent agents from colliding on hardware and host singletons, the architecture defines **Resource Leases**:

| Resource | Scope | Owner Strategy | Concurrency Rule |
| :--- | :--- | :--- | :--- |
| **Microphone (Audio Capture)** | Hardware Input | `audio_capture_manager` | **Strictly Serialized**. Continuous listening with speech suppression active during speaker playback. |
| **Speaker (Audio Playback)** | Hardware Output | `_tts_playback_lock` & Generation ID | **Strictly Serialized**. Only one agent speaks at a time. Background agents queue or defer verbal reporting until foreground speech concludes. |
| **Desktop UI (Mouse/Keyboard)** | Windows Actuator | `UIInteractionLock` (`asyncio.Lock`) | **Strictly Serialized**. Only one agent may focus windows, click, or type at any instant. |
| **Web / RSS Research** | Network IO | Independent Async HTTP sessions | **Fully Concurrent**. Up to 4 background research queries may run in parallel with foreground conversation. |
| **Shared Conversation Context** | Memory Data | `conversation_manager` copy-on-write | **Thread-Safe Snapshot**. Agents receive immutable turn snapshots; only Chief commits final turn records. |

### F. Verification Layer & Ground-Truth Assurance

Every computer action follows a four-stage audit trail:
1. `REQUESTED`: Tool call emitted by agent.
2. `ATTEMPTED`: Subprocess/API dispatched.
3. `COMPLETED`: Return code received from Windows API.
4. `VERIFIED`: Independent physical ground truth asserted (e.g. `assert_window(title="Google Chrome")` verifying HWND presence in OS process table).

```python
@dataclass
class ActionVerification:
    action_name: str
    target: str
    requested_at: float
    completed_at: float
    verified: bool
    evidence_type: str  # "HWND_MATCH", "PROCESS_PID", "DOM_TITLE", "FILE_EXISTS"
    evidence_payload: Dict[str, Any]
```

### G. Observability & Trace Correlation

Every user turn generates a trace ID (`trace_<timestamp>_<hex>`) passed through all sub-steps:
`[Trace: trace_01] Utterance "Check Tesla news and open Notepad"`  
$\rightarrow$ `[Trace: trace_01] Intent: COMPOUND (Research + ComputerControl)`  
$\rightarrow$ `[Trace: trace_01] Step 1: ResearchAgent (fetch_news "Tesla")`  
$\rightarrow$ `[Trace: trace_01] Step 2: ComputerControlAgent (open_application "notepad")`  
$\rightarrow$ `[Trace: trace_01] Verification: HWND notepad.exe found (PID 14220)`  
$\rightarrow$ `[Trace: trace_01] TTS: EdgeTTS synthesized in 820ms, played in 2400ms`  
$\rightarrow$ `[Trace: trace_01] Latency Finalized: Total 3450ms (exactly-once logged)`.

---

## 5. PART 4 — ADDRESSING KNOWN PHASE 1 FINDINGS

The implementation roadmap directly incorporates solutions for the five confirmed Phase 1 findings:

1. **Current Calendar Date Injection**:
   - *Root Cause in Phase 1*: `server.py:681` only replaced `{time}` with `time.strftime("%H:%M")`, omitting date and year.
   - *Target Solution*: In Stage 1, update system prompt assembly to pass `{current_date: "Friday, October 24, 2026", current_year: 2026}`. In `live_information_manager.py`, add timestamp filtering asserting that news articles match requested temporal bounds.
2. **Exactly-Once Latency Finalization**:
   - *Root Cause in Phase 1*: Non-news early returns in `process_message` (`market`, `location`, `memory`) exited without calling `latency_tracker.finish_turn(turn_rec)`.
   - *Target Solution*: Move latency finalization into a context manager (`async with latency_tracker.track_turn(...)`) so every exit path (success, early return, failure, cancellation) automatically finalizes metrics.
3. **Short-Audio Whisper Outro Hallucinations**:
   - *Root Cause in Phase 1*: Gate 2.6 checked `audio_dur_s >= 3.0s`, allowing short noise bursts ($<1.5\text{s}$) to reach Whisper and produce `"Thank you."`.
   - *Target Solution*: Extend Gate 2.6 to include short-segment sink rejection: if transcript is an isolated sink token (`"thank you"`, `"thanks"`) and `media_active=True` or `rms < 0.04`, reject before dispatch.
4. **Preservation of Queued-Task Deduplication Bypass**:
   - *Phase 1 Accomplishment*: Popped queued tasks pass `from_queue=True` and generate a fresh execution ID.
   - *Target Solution*: The new Chief Orchestrator inherits this exact logic; unit tests in `test_voice_pipeline_reliability.py` remain permanently active.
5. **Preservation of Desktop Positioning & Visual States**:
   - *Phase 1 Accomplishment*: Authoritative `sizeHint()`, centering geometry, and drag anchor preservation.
   - *Target Solution*: Desktop companion protocols remain untouched; state updates map cleanly from `TaskSessionStatus` to the 9 visual indicators.

---

## 6. PART 5 — INCREMENTAL IMPLEMENTATION ROADMAP

```mermaid
gantt
    title SPIDY Phase 2: Multi-Agent Intelligence Roadmap
    dateFormat  X
    axisFormat Stage %x
    
    section Stage 1: Router & Latency
    Consolidate Intent Router & Fix Phase 1 Findings :0, 2
    
    section Stage 2: Chief Orchestrator
    Wire TaskSession Lifecycle & Trace IDs :2, 4
    
    section Stage 3: Logical Agents
    Implement Scoped Agents (Research, Control, Media, Memory) :4, 7
    
    section Stage 4: Concurrency & Locks
    Hardware Arbiter & Background Research Concurrency :7, 9
    
    section Stage 5: Verification & End-to-End
    Physical Ground-Truth & Multi-Turn Integration :9, 11
```

### Stage 1: Unified Intent Router & Observability Finalization
* **Objective**: Consolidate scattered regexes into `intent_router.py`. Wrap `latency_tracker` in a guaranteed context manager. Inject current calendar date.
* **Files Reused**: `server.py`, `agent_controller.py`, `latency_tracker.py`.
* **Files Changed/Added**:
  - Add: `intent_router.py`.
  - Modify: `server.py` (delegate routing to `intent_router`, use `track_turn` context manager).
  - Modify: `agent_controller.py` (remove duplicated fast-path regexes).
* **New Interfaces**: `IntentRouter.classify(text: str) -> IntentClassification`.
* **Required Tests**: `tests/test_intent_router.py` (fast paths, mid-task queries, complex goals).
* **Green Regressions**: All 291 current tests must remain 100% green.
* **Acceptance Criteria**: All fast paths execute in $<15\text{ms}$; 100% of early-return paths emit latency records; calendar date appears in LLM prompts.
* **Rollback Strategy**: Revert `server.py` to direct `try_fast_path` calls if routing regressions occur.

### Stage 2: Chief Orchestrator & TaskSession Wiring
* **Objective**: Connect `task_orchestrator.TaskOrchestrator` as the primary execution engine for non-fast-path requests, tracking `TaskSession` with unique trace IDs.
* **Files Reused**: `task_orchestrator.py`, `voice_event_bus.py`, `task_manager.py`.
* **Files Changed/Added**:
  - Modify: `task_orchestrator.py` (add state transitions, trace correlation).
  - Modify: `server.py` (pass complex requests to `task_orchestrator.execute_goal`).
* **New Interfaces**: `TaskOrchestrator.execute_goal(task_id: str, request: str, context: Dict) -> TaskResult`.
* **Required Tests**: `tests/test_task_orchestrator_lifecycle.py` (received $\rightarrow$ planned $\rightarrow$ running $\rightarrow$ completed).
* **Green Regressions**: 291 existing tests + Stage 1 tests.
* **Acceptance Criteria**: Spoken status ("What are you doing?") reflects live `TaskSession` progress; WebSocket emits canonical task states.
* **Rollback Strategy**: `server.py` retains toggle to invoke legacy `agent_controller.run_autonomous_loop`.

### Stage 3: Scoped Logical Specialists Implementation
* **Objective**: Replace stub dictionaries in `specialized_agents.py` with real scoped implementations: `ResearchAgent`, `ComputerControlAgent`, `MediaPlaybackAgent`, `ContextMemoryAgent`.
* **Files Reused**: `live_information_manager.py`, `computer_tools.py`, `browser_tools.py`, `media_controller.py`, `memory_manager.py`.
* **Files Changed/Added**:
  - Modify: `specialized_agents.py` (implement `execute()` for each role calling real tools).
  - Modify: `agent_controller.py` (delegate tool execution to role-scoped agent).
* **New Interfaces**: `BaseLogicalAgent.execute(request: AgentRequest) -> AgentResponse`.
* **Required Tests**: `tests/test_specialized_agent_execution.py` (unit test each agent with mocked tools).
* **Green Regressions**: 291 existing tests + Stages 1-2 tests.
* **Acceptance Criteria**: `ResearchAgent` prompt includes only research tools; `ComputerControlAgent` prompt includes only desktop tools; LLM token overhead per turn drops $\ge 40\%$.
* **Rollback Strategy**: Agents fall back to full `tool_registry.execute` if role-scoped execution fails.

### Stage 4: Concurrency & Hardware Resource Arbitration
* **Objective**: Implement `ResourceArbiter` with `UIInteractionLock` and playback queue, enabling safe background research while user speaks with companion.
* **Files Reused**: `server.py`, `audio_capture.py`, `tts_provider.py`.
* **Files Changed/Added**:
  - Add: `resource_arbiter.py`.
  - Modify: `server.py` (acquire locks before physical mouse/TTS operations).
* **New Interfaces**: `ResourceArbiter.acquire_ui_lock()`, `ResourceArbiter.queue_speech()`.
* **Required Tests**: `tests/test_concurrency_and_arbitration.py` (concurrent research + voice chat, zero audio overlap).
* **Green Regressions**: All previous tests remain green.
* **Acceptance Criteria**: Background research runs during foreground conversation; companion never stutters, overlaps speech, or drops voice segments.
* **Rollback Strategy**: Force serialized execution mode via configuration flag (`CONCURRENCY_MODE=serialized`).

### Stage 5: Physical Ground-Truth Verification & End-to-End Hardening
* **Objective**: Enforce physical assertion checks before marking computer-control tasks complete. Finalize multi-agent telemetry and error reporting.
* **Files Reused**: `computer_tools.py`, `windows_computer_control.py`.
* **Files Changed/Added**:
  - Modify: `task_orchestrator.py` (verification stage).
  - Modify: `tool_registry.py` (register verification assertions for window/process/file).
* **New Interfaces**: `ActionVerification.assert_ground_truth() -> bool`.
* **Required Tests**: `tests/test_ground_truth_verification.py`.
* **Green Regressions**: All 291 existing tests + Stages 1-4 tests.
* **Acceptance Criteria**: Application launch tasks do not report success without verified OS HWND/PID; failed actions trigger automated recovery retry.
* **Rollback Strategy**: Verification failures log warnings without terminating tasks if verification timeout occurs.

---

## 7. PART 6 — COMPREHENSIVE TESTING STRATEGY

```mermaid
flowchart LR
    subgraph UnitTests ["Deterministic Unit Tests (Mocked IO)"]
        T_ROUTER[Intent Router Tests]
        T_LIFECYCLE[TaskSession State Machine Tests]
        T_AGENTS[Scoped Agent Execution Tests]
        T_METRICS[Latency & Trace Finalization Tests]
    end

    subgraph ConcurrencyTests ["Concurrency & Resource Tests"]
        T_ARBITER[Resource Arbiter Lock Tests]
        T_OVERLAP[Zero-Audio Overlap Tests]
        T_BG[Background Research Non-Interference]
    end

    subgraph IntegrationTests ["Integration & Verification Tests"]
        T_E2E[Multi-Agent Delegation Flow]
        T_VERIFY[HWND Ground-Truth Assertions]
        T_PERM[Voice-First Permission Gate]
    end

    subgraph LiveChecks ["Manual / Hardware Verification"]
        LIVE_DESK[Visual Companion Centering & Halo]
        LIVE_CHROME[Real Chrome Open/Close Lifecycle]
    end

    UnitTests --> ConcurrencyTests --> IntegrationTests --> LiveChecks
```

1. **Unit Test Matrix (Deterministic Mocks, Zero Network/Hardware)**:
   - `test_intent_router.py`: Tests 50 query variants ensuring fast paths bypass LLMs, cancellations trigger instantly, and goals route to Chief.
   - `test_task_session_lifecycle.py`: Tests state machine transitions from `RECEIVED` to `COMPLETED` and asserts valid state transitions.
   - `test_agent_scoping.py`: Asserts that `ResearchAgent` cannot see or call `delete_file` or `type_text`.
   - `test_exactly_once_metrics.py`: Simulates 20 early returns and exceptions, asserting that `latency_tracker` records exactly one completion record per turn.
2. **Concurrency & Resource Collision Tests**:
   - `test_resource_arbiter.py`: Spawns 3 concurrent sub-agent speech requests and asserts they acquire `_tts_playback_lock` sequentially without audio interleaving.
   - `test_ui_lock_serialization`: Spawns simultaneous window actions and asserts that mouse/keyboard actions execute serially.
3. **Integration & Ground-Truth Tests**:
   - `test_verification_failure_recovery`: Mocks an application launch failure and tests that the Orchestrator marks the step `FAILED`, increments `recovery_attempts`, and tries an alternate path.
4. **Live Desktop Manual Verification**:
   - Visual verification of Dynamic Island states on the native Windows desktop (centered placement, amber working ring, cyan thinking ring, green success flash).
   - Real Chrome open $\rightarrow$ verify HWND $\rightarrow$ graceful close lifecycle.

---

## 8. RISKS, TRADE-OFFS, & REJECTED ALTERNATIVES

| Considered Alternative | Trade-off / Defect | Rejection Rationale |
| :--- | :--- | :--- |
| **Separate OS Processes per Agent (Multi-Processing)** | Heavy memory footprint ($5\times$ venvs), IPC serialization latency, complex Windows handle sharing. | **Rejected**. Voice latency budget is $<500\text{ms}$. In-process `asyncio` logical agents provide isolation with zero IPC overhead. |
| **Heavy External Agent Framework (CrewAI / AutoGen / LangChain)** | Incompatible with low-latency desktop voice loops; adds hundreds of transitive dependencies; breaks clean Windows PySide6 integration. | **Rejected**. SPIDY requires a lightweight, native, zero-dependency async architecture that preserves its verified 291-test suite. |
| **Single Monolithic Prompt (Status Quo)** | 40+ tool schemas inflate prompt to 3,000+ tokens; slows Groq TTFT to $>450\text{ms}$; increases hallucination of wrong tool parameters. | **Rejected**. Scoping tools by logical agent reduces token overhead by $\ge 40\%$ and improves reliability. |
| **Fully Parallel Desktop Concurrency** | Two agents attempting to click or type simultaneously on the same screen cause race conditions and corrupted user input. | **Rejected**. Desktop actuators must remain strictly serialized via `UIInteractionLock`. Concurrency is restricted to network/research IO. |

---

## 9. EXPLICIT LIST OF FILES TO CHANGE IN FUTURE PHASES

| File Path | Nature of Change | Future Phase / Stage |
| :--- | :--- | :--- |
| `intent_router.py` | **New File**: Centralized intent router consolidating fast-path regexes. | Stage 1 |
| `server.py` | **Modified**: Delegate routing to `intent_router.py`; wrap turn processing in `latency_tracker.track_turn` context manager; pass complex goals to `task_orchestrator`. | Stages 1 & 2 |
| `agent_controller.py` | **Modified**: Remove duplicated fast-path code; delegate execution to specialized agents instead of monolithic ReAct loop. | Stages 1 & 3 |
| `task_orchestrator.py` | **Modified**: Wire canonical `TaskSession` lifecycle into runtime; link trace IDs; implement verification stage. | Stages 2 & 5 |
| `specialized_agents.py` | **Modified**: Replace stub execution dictionaries with real scoped agents (`ResearchAgent`, `ComputerControlAgent`, etc.). | Stage 3 |
| `resource_arbiter.py` | **New File**: Resource ownership locks (`UIInteractionLock`, TTS queue) for safe concurrency. | Stage 4 |
| `live_information_manager.py` | **Modified**: Add publication date/year filtering on RSS results. | Stage 1 |
| `transcript_gate.py` | **Modified**: Add short-segment Whisper sink rejection in Gate 2.6. | Stage 1 |
| `tests/test_intent_router.py` | **New Test Suite**: Comprehensive intent routing unit tests. | Stage 1 |
| `tests/test_specialized_agents.py` | **Modified / Expanded**: Test real agent execution with mocked tool backends. | Stage 3 |
| `tests/test_concurrency_and_arbitration.py` | **New Test Suite**: Verify zero audio/desktop collisions under concurrent execution. | Stage 4 |

---

## 10. CONCLUSION & ARCHITECTURAL READINESS

SPIDY is architecturally primed for this evolution. The modular foundations (`VoiceTaskQueue`, `live_information_manager`, `tts_provider`, `companion_window`, `tool_registry`) are verified and stable with 291 green tests. Transitioning to logical scoped agents coordinated by a Chief Orchestrator will reduce token bloat, eliminate competing control loops, and enforce physical ground truth without disturbing SPIDY's responsive voice interaction.

---
*End of Multi-Agent Intelligence Architecture Specification.*
