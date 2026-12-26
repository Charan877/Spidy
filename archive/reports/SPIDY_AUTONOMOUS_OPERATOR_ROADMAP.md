# SPIDY Autonomous Operator Transformation Roadmap
**Document Version:** 1.0.0  
**Target Environment:** Dell XPS 13 Plus (Windows 11 x64, High-DPI 2880×1800, Python 3.12/3.13)  
**Project Root:** `D:\AI_Coding_Agent\SPIDY_VOICE`  
**Companion Audit:** `D:\AI_Coding_Agent\SPIDY_VOICE\SPIDY_CORE_INTELLIGENCE_AUDIT.md`  

---

## 1. Executive Summary & Transformation Thesis

The companion architectural audit confirmed that SPIDY's current cognitive limitations are architectural, not superficial:
1. **Conversational Hijacking:** 452 lines of static regex heuristics in `agent_controller.py` intercept user intent and emit canned strings, bypassing the LLM.
2. **Terminal Action Short-Circuit:** 25 tools terminate the ReAct loop prematurely, returning raw debug output directly to speech synthesis.
3. **Ephemeral Working Memory:** Conversation state, turn history, and working summaries reside in process memory (`conversation_manager.py`), evaporating completely upon application restart.
4. **Passive Fact Storage:** Long-term memory (`memory_manager.py`) requires explicit prefix commands (`"remember that..."`) and matches via naive Python set intersections without embeddings or semantic indexing.
5. **Phantom Tool Verification:** Computer automation tools (`computer_tools.py`) report `verified: True` purely because `pyautogui` did not throw an exception, without validating desktop state via Windows UI Automation (UIA) or screen capture.
6. **Fragile Task Orchestration:** The dual-orchestrator architecture (`task_manager.py` vs `task_orchestrator.py`) enforces an arbitrary 6-step ceiling, selects tools statically via keyword budgets, lacks pause/resume capabilities, and loses running state on interruptions.

This roadmap specifies the migration to transform SPIDY from a reactive, template-driven voice assistant into a resilient, **Autonomous Desktop Operator**. 

---

## 2. Target Operating Architecture

```
                                  [ User Voice / Input ]
                                             │
                                             ▼
                          [ Layer 1: Acoustic VAD & Capture ]
                                             │
                                             ▼
                       [ Layer 2: Fast Intent & Router Guard ]
                          ├── Short Patter / Greetings (Ollama / Small LLM)
                          └── Complex Intent / Desktop Tasks
                                             │
                                             ▼
┌──────────────────────────────────────────────────────────────────────────────────┐
│                   Layer 3: Autonomous Cognition & Dialogue Hub                   │
│                                                                                  │
│   ┌──────────────────────────┐               ┌───────────────────────────────┐   │
│   │ Dynamic Dialogue Engine  │               │ Hierarchical Memory Engine    │   │
│   │ • No hardcoded templates │ ◄───────────► │ • Working Memory (SQLite)     │   │
│   │ • Voice-adapted synthesis│               │ • Episodic Memory (ChromaDB)  │   │
│   │ • Streaming TTS chunking │               │ • Semantic Preference Store   │   │
│   └────────────┬─────────────┘               └───────────────┬───────────────┘   │
└────────────────┼─────────────────────────────────────────────┼───────────────────┘
                 │ (Delegates Multi-Step Task)                 │
                 ▼                                             │
┌──────────────────────────────────────────────────────────────▼───────────────────┐
│              Layer 4: Persistent Task Orchestrator & Execution Engine            │
│                                                                                  │
│   ┌───────────────────────────┐             ┌────────────────────────────────┐   │
│   │ Checkpointed Task Ledger  │             │ Dynamic Tool Registry (MCP)    │   │
│   │ • SQLite persistent state │ ──────────► │ • Semantic Tool Search         │   │
│   │ • Pause / Resume / Cancel │             │ • Tiered Access & Sandboxing   │   │
│   │ • Budget & Step Tracking  │             │ • Runtime Tool Introspection   │   │
│   └─────────────┬─────────────┘             └────────────────┬───────────────┘   │
└─────────────────┼────────────────────────────────────────────┼───────────────────┘
                  │                                            │
                  ▼                                            ▼
┌──────────────────────────────────────────────────────────────────────────────────┐
│              Layer 5: Truthful Multi-Modal Verification Subsystem                │
│                                                                                  │
│   ┌───────────────────────────────┐         ┌────────────────────────────────┐   │
│   │ Windows UIA Element Tree      │         │ Vision / OCR Ground Truth      │   │
│   │ • Process / HWND verification │         │ • Post-action state assertion  │   │
│   │ • Bounding rects & text inspect         │ • Diff-based mutation checks   │   │
│   └───────────────────────────────┘         └────────────────────────────────┘   │
└──────────────────────────────────────────────────────────────────────────────────┘
                 │                                             │
                 ▼                                             ▼
[ Desktop UI / Browser / System ]            [ Dynamic Island UI Notification ]
```

### 2.1 Core Architectural Principles
1. **LLM Sovereignty:** Zero hardcoded responses for user-facing interaction. Every response is synthesized by the LLM with appropriate conversational grounding, personality, and brevity constraints.
2. **Unified Persistence:** All conversational turns, task states, checkpoints, and episodic memories must survive application restarts and host reboots.
3. **Closed-Loop Ground Truth:** No action is marked completed unless independent sensory verification (UIA element inspection, DOM tree state, or visual diff) confirms the intended side effect.
4. **Resilient Interruption:** User interruptions suspend tasks into a recoverable checkpoint rather than terminating them. The user can switch topics, inspect progress, or resume paused workflows seamlessly.
5. **Acoustic and UI Invariance:** Upgrades to cognitive layers must strictly preserve the existing acoustic VAD pipeline (`audio_capture.py`) and PySide6 Dynamic Island UI contracts (`IslandWindow`).

---

## 3. Phased Implementation Milestones

```
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ M1: Conversational Grounding & Dynamic Response Synthesis                              │
│ • Remove 452 lines of regex templates • Eliminate terminal action bypass • Voice TTS   │
└───────────────────────────────────────────┬────────────────────────────────────────────┘
                                            ▼
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ M2: Hierarchical Persistent Memory & Semantic Recall                                   │
│ • SQLite session persistence • ChromaDB episodic memory • Automatic fact extraction    │
└───────────────────────────────────────────┬────────────────────────────────────────────┘
                                            ▼
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ M3: Autonomous Task Orchestration & Dynamic Tool Registry                              │
│ • Unified Task Ledger • Semantic tool retrieval • Checkpoint & Resume • Background jobs│
└───────────────────────────────────────────┬────────────────────────────────────────────┘
                                            ▼
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ M4: Truthful Multi-Modal Desktop Verification                                          │
│ • Windows UIA inspection • Browser DOM assertions • Visual state change verification   │
└───────────────────────────────────────────┬────────────────────────────────────────────┘
                                            ▼
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ M5: End-to-End System Hardening & Scenario Verification                                │
│ • All 10 scenario benchmarks • Dell XPS 13 Plus physical validation • Zero-drift checks│
└────────────────────────────────────────────────────────────────────────────────────────┘
```

---

## Milestone 1: Conversational Grounding & Dynamic Response Synthesis

### 1.1 Objective
Eliminate robotic, canned, and repetitive responses by deprecating regex pattern matchers in `agent_controller.py`, removing terminal action bypasses, and establishing natural voice synthesis grounded in dialogue context.

### 1.2 Target Files
- `agent_controller.py`
- `server.py`
- `conversation_manager.py`
- `tests/test_conversational_grounding.py` (New)

### 1.3 Implementation Scope
1. **Deprecate Hardcoded Regex Handlers:**
   - Remove the 452 lines of pattern matches in `agent_controller.py:141-593` (e.g., `_handle_weather`, `_handle_time`, `_handle_greeting`, `_handle_media`).
   - Route simple queries (weather, time, greetings) as standard ReAct turns or lightweight single-turn LLM calls with function calling.
2. **Eliminate Terminal Action Bypasses:**
   - Refactor `agent_controller.py:1028-1044` (`terminal_actions` set).
   - Ensure tool execution outputs (e.g., `"Google Chrome opened"`, `"Note saved"`) are fed back into the LLM as observation messages, allowing the model to summarize outcomes naturally based on persona context.
3. **Adaptive Voice Persona & Brevity Prompting:**
   - Redesign `server.py:650-710` system prompt.
   - Replace rigid `"Be concise, 1-2 sentences"` with dynamic prompt framing:
     - Voice interactions prioritize spoken clarity and natural cadence (avoiding markdown asterisks, raw URLs, and bracketed citations).
     - Text interactions allow detailed lists and structured formatting.
4. **Dynamic Island Surface Coordination:**
   - When a tool produces rich data (weather forecasts, calendar agendas), publish the rich payload to the Dynamic Island surface via WebSocket while synthesizing a natural 1-sentence audio accompaniment for TTS.

### 1.4 Acceptance Criteria
- [ ] No hardcoded strings like `"Done."`, `"Hmm, that didn't work."`, or `"Google Chrome opened and verified successfully."` are ever spoken by TTS.
- [ ] Casual greetings ("hello", "hey spidy", "good morning") produce varied, natural responses without triggering the executive briefing engine.
- [ ] Conversational tone adapts dynamically between quick status acknowledgments and explanatory dialogue.
- [ ] 100% of existing tool invocations loop back through the LLM for natural language response generation.

---

## Milestone 2: Hierarchical Persistent Memory & Semantic Recall

### 2.1 Objective
Replace ephemeral in-memory dialogue stores and naive keyword dictionaries with a durable, three-tier memory architecture (Working, Episodic, Semantic) that preserves context across restarts.

### 2.2 Target Files
- `memory_manager.py`
- `conversation_manager.py`
- `server.py`
- `tests/test_persistent_memory_recall.py` (New)

### 2.3 Implementation Scope
1. **Tier 1: SQLite Working Session Store:**
   - Create a persistent SQLite schema `spidy_conversations.db` storing:
     - `sessions` (`session_id`, `created_at`, `status`, `metadata`)
     - `turns` (`turn_id`, `session_id`, `speaker`, `raw_text`, `clean_text`, `timestamp`, `audio_path`)
     - `summaries` (`session_id`, `summary_text`, `active_goals`, `pending_questions`, `updated_at`)
   - Replace the in-memory dicts in `conversation_manager.py:263` (`_turns`, `_states`, `_summaries`).
2. **Tier 2: Vector Episodic Memory Store:**
   - Implement local vector retrieval using `ChromaDB` or `sqlite-vec` with `sentence-transformers` (e.g., `all-MiniLM-L6-v2`) running locally via ONNX Runtime to avoid cloud latency.
   - Index past dialogue turns, task retrospectives, and research summaries into semantic collections.
3. **Tier 3: Structured Profile & Knowledge Graph:**
   - Enhance `memory_manager.py` to support automatic entity and fact extraction from dialogue (e.g., "User is preparing a report on Quantum Computing", "User prefers Firefox for personal browsing").
   - Add conflict resolution: when user states a new preference, update existing keys and store previous values in an audit history rather than clobbering or ignoring them.
4. **Automatic Memory Injection Pipeline:**
   - In `server.py:build_augmented_prompt()`, run a parallel search:
     - Exact profile lookups (user preferences, system settings).
     - Top-3 relevant episodic memories retrieved via cosine similarity ($score > 0.75$).
     - Active working memory summary.
   - Inject these elements cleanly into the LLM context under `<memory_context>`.

### 2.4 Acceptance Criteria
- [ ] Restarting the SPIDY application completely preserves the active conversation thread and summaries.
- [ ] SPIDY recalls facts stated 5 sessions prior without explicit keyword matching.
- [ ] User preferences stated in natural dialogue ("I switched to Firefox") automatically update the memory store without requiring `"remember that..."`.
- [ ] Conflicting facts are resolved with explicit versioning and recency prioritization.

---

## Milestone 3: Autonomous Task Orchestration & Dynamic Tool Registry

### 3.1 Objective
Unify SPIDY's fragmented task managers into an enterprise-grade execution engine capable of long-horizon planning, dynamic tool discovery, checkpointing, pause/resume, and background delegation.

### 3.2 Target Files
- `task_orchestrator.py`
- `task_manager.py` (Deprecated / Consolidated)
- `agent_controller.py`
- `tool_registry.py`
- `tests/test_autonomous_task_orchestration.py` (New)

### 3.3 Implementation Scope
1. **Consolidate Task Execution Architecture:**
   - Deprecate `task_manager.py` (`SpidyTask`) and standardize on `task_orchestrator.py` (`CanonicalTask`).
   - Build a persistent **Task Ledger** in SQLite:
     - `tasks` (`id`, `goal`, `state`, `created_at`, `updated_at`, `checkpoint_blob`, `priority`)
     - `task_steps` (`step_id`, `task_id`, `action_name`, `parameters`, `observation`, `status`, `duration_ms`)
2. **Semantic Dynamic Tool Retrieval (Tool-RAG):**
   - Eliminate hardcoded keyword routing (`TOOL_BUDGETS`) in `agent_controller.py`.
   - Embed all tool schemas in `tool_registry.py`.
   - Dynamically inject the top-8 most relevant tools for each intermediate step based on the current sub-goal, while always keeping core meta-tools (`search_tools`, `ask_user`, `complete_task`, `pause_task`) pinned in context.
3. **Checkpoint, Pause & Resume Engine:**
   - When user interrupts via voice ("hold on", "wait", "switch to something else"), transition task state to `PAUSED` and serialize the execution stack into `checkpoint_blob`.
   - On resumption ("continue with the research"), deserialize the checkpoint, re-validate the desktop/system state, and resume from the last pending step without repeating completed actions.
4. **Hierarchical Sub-Goal Planner:**
   - Replace the flat ReAct loop (`max_steps = 6`) with a two-tiered planning model:
     - **Planner:** Generates a structured execution DAG (Directed Acyclic Graph) of sub-tasks.
     - **Actor:** Executes individual sub-tasks with adaptive retry budgets (up to 15 actions per sub-task).
   - Tasks execute asynchronously in the background, emitting non-blocking status updates to the Dynamic Island.

### 3.4 Acceptance Criteria
- [ ] Multi-step tasks requiring >6 actions execute to completion without artificial step abortion.
- [ ] Tasks can be interrupted by voice, paused, and resumed later without losing intermediate data.
- [ ] Tools outside the initial keyword budget can be dynamically discovered and utilized mid-task.
- [ ] Long-running operations run in background threads without blocking voice interaction or UI animations.

---

## Milestone 4: Truthful Multi-Modal Desktop Verification

### 4.1 Objective
Eliminate phantom tool verification by grounding desktop operations in real-world system inspection using Windows UI Automation (UIA), browser DOM verification, and visual state assertions.

### 4.2 Target Files
- `computer_tools.py`
- `browser_tools.py`
- `tool_registry.py`
- `tests/test_truthful_verification.py` (New)

### 4.3 Implementation Scope
1. **Windows UI Automation (UIA) Integration:**
   - Implement `UIAVerifier` using `pywinauto` or `comtypes.client` to inspect Windows desktop state directly:
     - `verify_window_focused(title_pattern, process_name) -> bool`
     - `verify_element_exists(automation_id, control_type) -> bool`
     - `verify_text_present(target_text, window_handle) -> bool`
   - Bind `computer_tools.py` actions (`type_text`, `press_key`, `mouse_click`) to pre- and post-condition assertions.
2. **Browser DOM State Verification:**
   - Extend `browser_tools.py` to inspect actual browser DOM states via Playwright / Chrome DevTools Protocol:
     - Validate navigation URL completion ($status = 200$, DOM readyState = `"complete"`).
     - Assert element visibility, input field values, and DOM mutations following click/fill actions.
3. **Visual Assertion & Screenshot Differencing:**
   - For legacy applications lacking UIA accessibility nodes, take localized screenshots before and after actions.
   - Compute structural similarity or run local OCR (`tesseract` or ONNX OCR) to confirm visual change (e.g., verifying that a modal opened or text was entered).
4. **Truthful Error Diagnostics:**
   - When an action fails verification (e.g., button clicked but dialog did not appear), return precise diagnostic telemetry to the ReAct loop:
     - `"Action failed: Element 'Submit' was clicked, but window 'Confirmation' did not appear within 3.0s. Active window remains 'Checkout Form'."`

### 4.4 Acceptance Criteria
- [ ] No action returns `verified: True` based solely on unhandled exception absence.
- [ ] Failed desktop clicks or typing actions are caught immediately by post-condition verifiers and retried or escalated.
- [ ] Browser navigations and form submissions are verified against actual DOM ready state and response codes.
- [ ] System accurately reports failures to the user rather than claiming false success.

---

## Milestone 5: End-to-End System Hardening & Scenario Verification

### 5.1 Objective
Integrate all upgraded subsystems, validate system performance against the 10 real-world scenarios evaluated in the audit, and confirm zero regression across acoustic VAD, physical microphone input, and Dynamic Island UI on the Dell XPS 13 Plus.

### 5.2 Target Files
- `tests/test_e2e_scenarios.py` (New)
- `tests/test_xps_physical_voice_suite.py` (New)
- `SPIDY_AUTONOMOUS_OPERATOR_VERIFICATION_REPORT.md` (New deliverable upon execution)

### 5.3 Implementation Scope
1. **End-to-End Scenario Verification Protocol:**
   - Formally test each of the 10 scenarios with automated integration tests:
     - **Scenario 1 (Casual Chat):** Multi-turn natural dialogue with zero canned phrases.
     - **Scenario 2 (Cross-Session Memory):** Fact preservation and recall across cold application reboots.
     - **Scenario 3 (Autonomous Research):** Multi-source web search, extraction, and synthesis into local markdown.
     - **Scenario 4 (Multi-Step Automation):** Navigating travel/calendar UI, extracting data, and writing structured output.
     - **Scenario 5 (Proactive Assistance):** Event-triggered notification via Dynamic Island based on local file/calendar mutation.
     - **Scenario 6 (System Control):** Verified process and window management via UIA.
     - **Scenario 7 (Task Interruption):** Mid-task voice interruption, pause, unrelated conversational turn, and verified resumption.
     - **Scenario 8 (Ambiguity Clarification):** Proactive clarification question asked when target is ambiguous, followed by correct execution.
     - **Scenario 9 (Background Execution):** Execution of long tasks while voice queries remain responsive.
     - **Scenario 10 (Multi-Modal Understanding):** Screenshot inspection and reasoning over active screen state.
2. **Dell XPS 13 Plus Hardware & Voice Invariance Testing:**
   - Re-run the full physical microphone test battery (quiet room, fan noise, typing, whisper, short commands).
   - Validate that acoustic VAD thresholds in `audio_capture.py` remain intact and Whisper hallucination filters continue rejecting acoustic noise.
3. **Dynamic Island Visual & HiDPI Audit:**
   - Verify layout, transparency, animations, and non-blocking notifications on the XPS 13 Plus 2880×1800 display at 200% scale.

### 5.4 Acceptance Criteria
- [ ] All 10 scenario benchmarks pass with verified ground-truth execution.
- [ ] Zero regressions in physical microphone capture, acoustic VAD, and speech recognition.
- [ ] Zero regressions in PySide6 Dynamic Island UI geometry, animations, or WebSocket updates.
- [ ] Complete test suite passing cleanly with documented metrics and zero flaky tests.

---

## 4. Technical Risk Matrix & Mitigation Strategy

| Risk Category | Technical Hazard | Probability | Impact | Mitigation Strategy |
| :--- | :--- | :--- | :--- | :--- |
| **Acoustic Regression** | LLM latency or memory query stalls cause frame drops in `audio_capture.py`. | Medium | Critical | Isolate audio capture and VAD in a high-priority background thread; use lock-free ring buffers for PCM ingestion. |
| **UI Thread Lock** | Long-running task operations or UIA queries block the PySide6 event loop. | High | High | Run all task execution, UIA assertions, and vector searches on `asyncio` worker threads; dispatch UI events via Qt signals. |
| **Hallucinated Planning** | Autonomous planner creates runaway sub-task loops or infinite retries. | Medium | High | Enforce strict DAG depth limits (max 5 sub-tasks), step limits per sub-task (max 15), and total timeout budgets with circuit breakers. |
| **Memory Drift / Bloat** | Unconstrained episodic vector store degrades retrieval performance over time. | Low | Medium | Implement memory compaction, top-K threshold gating ($score > 0.75$), and periodic archival of expired working context. |
| **HiDPI Coordinate Jitter** | Screen scaling (200% on XPS 13 Plus) causes offset errors during visual verification. | Medium | High | Always query logical vs physical DPI scale factors via `ctypes.windll.user32.GetDpiForWindow` before computing bounding boxes. |

---

## 5. Verification Matrix by Milestone

```
┌───────────┬────────────────────────────────────────────┬─────────────────────────────┬──────────────────────────┐
│ Milestone │ Automated Test Suites                      │ Hardware / OS Validation    │ Acceptance Sign-Off      │
├───────────┼────────────────────────────────────────────┼─────────────────────────────┼──────────────────────────┤
│ **M1**    │ `tests/test_conversational_grounding.py`   │ Realtek Mic + Edge TTS      │ Zero canned regex replies│
│ **M2**    │ `tests/test_persistent_memory_recall.py`   │ Cold process reboot cycles  │ 100% fact retention      │
│ **M3**    │ `tests/test_autonomous_task_orchestration` │ Multi-window desktop tasks  │ Pause/Resume verified    │
│ **M4**    │ `tests/test_truthful_verification.py`      │ Win32 UIA + Chrome DOM      │ Zero unverified passes   │
│ **M5**    │ `tests/test_e2e_scenarios.py` (All 10)     │ Dell XPS 13 Plus Physical   │ All 10 Scenarios PASS    │
└───────────┴────────────────────────────────────────────┴─────────────────────────────┴──────────────────────────┘
```

---

## 6. Execution Governance & Approval Gate

This roadmap provides the comprehensive blueprint for evolving SPIDY into an autonomous desktop operator while safeguarding the voice and UI stabilization achievements.

> [!IMPORTANT]
> **Strict Governance Rules:**
> 1. No implementation code will be written until the user formally approves this roadmap and authorizes the commencement of Milestone 1.
> 2. All implementation work must proceed sequentially through the milestones without jumping ahead.
> 3. Every milestone requires automated test validation and user sign-off before advancing to the next.
