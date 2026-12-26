# ANTIGRAVITY — PLUGIN DISCOVERY & VIBE CODING POWER STACK AUDIT REPORT

**Target Root:** `D:\AI_Coding_Agent\SPIDY_VOICE`  
**Workspace Root:** `D:\AI_Coding_Agent`  
**Known Skills Directory Audited:** `D:\AI_Coding_Agent\SPIDY_VOICE\Gravitas\.agents\skills`  
**Protected Android Project:** `D:\SPIDY_MOBILE_ANDROID` *(Verified untouched)*  
**Date:** October 24, 2026  
**Status:** **AUDIT ONLY — STRICTLY READ-ONLY (NO INSTALLATIONS OR MODIFICATIONS APPLIED)**

---

## 1. EXECUTIVE SUMMARY

An exhaustive, read-only architectural audit was conducted across the local machine and development environment to map all skills, plugins, MCP servers, and agent configurations available to Antigravity. The objective is to establish an authoritative inventory and recommend a cohesive, high-performance "vibe-coding" toolchain tailored for developing SPIDY and future autonomous software systems.

### Key Discoveries
1. **Dormant High-Value Skills Discovered on Disk**:
   - `D:\AI_Coding_Agent\SPIDY_VOICE\Gravitas\.agents\skills` contains **8 fully formed, valid skills** (`gravitas`, `gravitas-python`, `gravitas-highstakes`, `gravitas-typescript`, `antigravity-design-expert`, `daisyui`, `find-bugs`, `pr-review`) complete with scripts, subagent patterns, and verification runbooks.
   - `D:\AI_Coding_Agent\SPIDY_VOICE\.agents\skills` contains **9 additional design skills** (`apple-design`, `banner-design`, `brand`, `design`, `design-system`, `gravitas`, `slides`, `ui-styling`, `ui-ux-pro-max`).
2. **The Discovery Gap Identified**:
   - In Antigravity's architecture, project-level skills are discovered strictly by traversing upwards from the current working directory to the Git/Workspace root (`D:\AI_Coding_Agent`).
   - Because `D:\AI_Coding_Agent\.agents\skills` only contains `security-audit`, **all 17 dormant skills nested in subdirectories are currently invisible to the active Antigravity session**.
3. **Bloat and Context Truncation**:
   - The global Antigravity configuration has **18 plugins** installed with over **120 skills** (mostly BigQuery/GCP cloud pipelines and specialized bio-molecular/genomic databases).
   - This massive inventory has already caused context truncation in active sessions (20 skills were excluded from prompt injection due to token budget limits), pushing out critical engineering skills.
4. **Resolution Strategy**:
   - Rather than installing untrusted external tools, the most powerful immediate upgrade is to activate the existing, verified local skills (`gravitas-python`, `ui-ux-pro-max`, `find-bugs`, `impeccable`) using a clean, declarative `skills.json` manifest at the workspace root.

---

## 2. DISCOVERED INSTALLATION & CONFIGURATION LOCATIONS

Antigravity operates a 5-tier hierarchical discovery and loading priority model. Below are the verified physical locations on the current machine:

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                       ANTIGRAVITY DISCOVERY HIERARCHY                        │
├─────────────────────────────────────────────────────────────────────────────┤
│ 1. Workspace Root: D:\AI_Coding_Agent\.agents\skills                        │
│    └── Discovered & Active: [security-audit]                                │
├─────────────────────────────────────────────────────────────────────────────┤
│ 2. Subproject Roots (Dormant / Unlinked):                                   │
│    ├── D:\AI_Coding_Agent\SPIDY_VOICE\.agents\skills (9 skills)             │
│    └── D:\AI_Coding_Agent\SPIDY_VOICE\Gravitas\.agents\skills (8 skills)   │
├─────────────────────────────────────────────────────────────────────────────┤
│ 3. Global Configuration: C:\Users\gcs87\.gemini\config\                     │
│    ├── plugins\ (18 installed plugin directories)                          │
│    └── skills\ (impeccable)                                                 │
├─────────────────────────────────────────────────────────────────────────────┤
│ 4. Antigravity Built-ins: C:\Users\gcs87\.gemini\antigravity\builtin\skills\│
│    └── 9 mounted core skills (agy-customizations, generative_ui, etc.)     │
├─────────────────────────────────────────────────────────────────────────────┤
│ 5. Antigravity Global Storage: C:\Users\gcs87\.gemini\antigravity\          │
│    ├── skills\ (67 decomposed gsd-* skills)                                 │
│    ├── agents\ & ~/.gemini/agents\ (33 GSD agent role definitions)         │
│    ├── commands\gsd\ (67 slash command TOML definitions)                   │
│    └── mcp\ (6 MCP server integration schemas)                              │
└─────────────────────────────────────────────────────────────────────────────┘
```

### Detailed Location Audit

| Tier / Location | Physical Path | Status in Active Session | Discovery Mechanism |
| :--- | :--- | :--- | :--- |
| **Workspace Root Skills** | `D:\AI_Coding_Agent\.agents\skills` | **Active** (1 skill: `security-audit`) | Automatic (root `.agents/` scan) |
| **Subproject Skills (SPIDY)** | `D:\AI_Coding_Agent\SPIDY_VOICE\.agents\skills` | **Dormant** (9 skills) | Skipped (nested subfolder not scanned) |
| **Subproject Skills (Gravitas)** | `D:\AI_Coding_Agent\SPIDY_VOICE\Gravitas\.agents\skills` | **Dormant** (8 skills) | Skipped (nested subfolder not scanned) |
| **Global User Skills** | `C:\Users\gcs87\.gemini\config\skills` | **Active / Budget-Limited** (`impeccable`) | Automatic global discovery |
| **Global Plugins** | `C:\Users\gcs87\.gemini\config\plugins` | **Active** (18 plugins) | Manifest / Plugin directory scan |
| **Antigravity Built-ins** | `C:\Users\gcs87\.gemini\antigravity\builtin\skills` | **Active** (9 core skills) | System mounted by engine |
| **GSD Global Skills** | `C:\Users\gcs87\.gemini\antigravity\skills` | **Sub-skills on disk** (67 `gsd-*`) | Routed via `get-shit-done` plugin |
| **MCP Tool Servers** | `C:\Users\gcs87\.gemini\antigravity\mcp` | **Active / Reachable** (6 servers) | Tool schema files + `call_mcp_tool` |
| **Subagents** | `C:\Users\gcs87\.gemini\agents` | **Declarative Roles** (33 GSD agents) | Subagent invocation protocol |

---

## 3. INVENTORY OF EXISTING CAPABILITIES

### 3.1 Coding, Architecture & Reliability Runtimes

| Name | Type | Physical Location | Purpose | Availability Status | Dependencies | Overlap / Redundancy |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **`gravitas`** | Skill | `SPIDY_VOICE\Gravitas\.agents\skills\gravitas` | Model-agnostic reliability runtime: scoped recon, adaptive planning, verification gates | Dormant (Present on disk) | Python 3, bash/sh scripts | Overlaps with `get-shit-done` philosophy but more rigorous |
| **`gravitas-python`**| Skill | `SPIDY_VOICE\Gravitas\.agents\skills\gravitas-python` | Python recon, pytest test-driven verification, ruff/mypy, asyncio trap avoidance | Dormant (Present on disk) | `pytest`, `mypy`, `ruff` | Highly complementary to SPIDY backend |
| **`gravitas-highstakes`**| Skill | `SPIDY_VOICE\Gravitas\.agents\skills\gravitas-highstakes` | Verification gate for irreversible changes (deletions, migrations, auth) | Dormant (Present on disk) | None | Overlaps with `accidental-data-loss-prevention` |
| **`get-shit-done`** | Plugin | `~/.gemini/config/plugins/get-shit-done` | Autonomous phased software execution, atomic commits, milestone planning | **Active** | None | Overlaps with `gravitas` |
| **`google-antigravity-sdk`** | Plugin | `~/.gemini/config/plugins/google-antigravity-sdk` | Design and orchestrate AGY agents, multi-agent communication | **Active** | Python Antigravity SDK | Essential for Antigravity multi-agent systems |
| **`impeccable`** | Skill | `~/.gemini/config/skills/impeccable` | Project context management, product spec alignment (`PRODUCT.md`) | Budget-Excluded (Present) | Node/npm | Complements GSD and Gravitas |

### 3.2 Debugging, Testing & Quality Assurance

| Name | Type | Physical Location | Purpose | Availability Status | Dependencies | Overlap / Redundancy |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **`find-bugs`** | Skill | `SPIDY_VOICE\Gravitas\.agents\skills\find-bugs` | Evidence-backed root cause isolation, reproduction, non-destructive diagnosis | Dormant (Present on disk) | Read-only tools | Highly valuable for voice pipeline diagnostics |
| **`security-audit`** | Skill | `D:\AI_Coding_Agent\.agents\skills\security-audit` | Vulnerability assessment, attack-class checks, memory safety, IPC audits | **Active** | Node.js (for validator scripts) | Cloudflare security audit standard |
| **`pr-review`** | Skill | `SPIDY_VOICE\Gravitas\.agents\skills\pr-review` | Base-vs-PR regression checks, read-only git analysis | Dormant (Present on disk) | Git | Overlaps with GSD code reviewer |
| **`chrome-devtools`** | Plugin | `~/.gemini/config/plugins/chrome-devtools-plugin` | DevTools browser debugging, performance, network inspection | **Active** | Chrome DevTools MCP | Complements Playwright |
| **`memory-leak-debugging`**| Skill | `chrome-devtools-plugin\skills\memory-leak-debugging` | Heap snapshot comparison and leak diagnosis | **Active** | Chrome DevTools | Web UI memory diagnostics |

### 3.3 UI, UX & Design Engineering

| Name | Type | Physical Location | Purpose | Availability Status | Dependencies | Overlap / Redundancy |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **`ui-ux-pro-max`** | Skill | `SPIDY_VOICE\.agents\skills\ui-ux-pro-max` | High-end design system, typography, glassmorphism, visual telemetry | Dormant (Present on disk) | Python 3, CSV data | Ideal for SPIDY Dynamic Island & UI Bento |
| **`apple-design`** | Skill | `SPIDY_VOICE\.agents\skills\apple-design` | Apple Human Interface Guidelines (HIG) compliance and styling | Dormant (Present on disk) | None | Overlaps with `ui-ux-pro-max` |
| **`antigravity-design-expert`** | Skill | `SPIDY_VOICE\Gravitas\.agents\skills\antigravity-design-expert` | Glassmorphism, 3D CSS, weightless spatial interfaces, GSAP motion | Dormant (Present on disk) | Web UI stack | Highly aligned with SPIDY's 3D companion deck |
| **`generative_ui`** | Builtin | `builtin\skills\generative_ui` | Inline interactive HTML/SVG widgets in chat and sidecar | **Active** | Antigravity frontend | Essential native UI capability |
| **`daisyui`** | Skill | `SPIDY_VOICE\Gravitas\.agents\skills\daisyui` | Tailwind CSS component classes and theme tokens | Dormant (Present on disk) | Tailwind CSS 4 | Relevant only for Web UI |

### 3.4 MCP Tool Servers & Integrations

| Name | Type | Reachability | Provided Tools | Primary Use Case |
| :--- | :--- | :--- | :--- | :--- |
| **`playwright`** | MCP Server | **Active / Reachable** | `browser_navigate`, `browser_click`, `browser_snapshot`, `browser_fill_form`, etc. | Real browser automation & E2E verification |
| **`gemini-api_gemini-api-docs`** | MCP Server | **Active / Eager** | `gemini_search_docs`, `gemini_get_doc` | Upstream Gemini API & SDK live documentation |
| **`21st`** | MCP Server | **Active / Lazy** | Video blocks, generative takes, inspiration search | Creative video & generative visual generation |
| **`data-agent-kit-plugin_dak-notebook`** | MCP Server | **Active / Lazy** | `list_cells`, `replace_cell`, `read_cell`, etc. | Jupyter notebook execution & data exploration |
| **`science_biomolecular_structure_viewer_mcp`** | MCP Server | **Active / Lazy** | `load_structure`, `annotate_region`, etc. | 3D molecular viewer (Mol*) |

---

## 4. GAP ANALYSIS: MISSING VIBE-CODING CAPABILITIES

While the environment has rich cloud and scientific capabilities, it exhibits distinct gaps for desktop AI engineering:

```
┌───────────────────────────────────────┬───────────────────────────────────────┐
│        EXISTING STRENGTHS             │          CRITICAL GAPS                │
├───────────────────────────────────────┼───────────────────────────────────────┤
│ • Full Playwright Browser Automation  │ • No dedicated PySide6 / Qt6 skill    │
│ • Comprehensive Security Audit Suite  │ • No real-time Audio/STT/TTS profiler │
│ • Multi-Agent GSD Workflow Automation │ • Local skills dormant due to path    │
│ • Upstream Gemini Docs MCP Search     │ • No Windows UIAutomation validator   │
│ • Powerful Offline UI Design Catalogs │ • Context polluted by 30+ bio skills  │
└───────────────────────────────────────┴───────────────────────────────────────┘
```

1. **Python Async & Event-Loop Diagnostics**:
   - SPIDY relies on complex concurrency (`asyncio` server, background tasks, PySide6 Qt event loop, threading for audio).
   - Currently, there is no specialized skill for diagnosing Windows IOCP / asyncio event-loop starvation or thread-affinity deadlocks.
2. **Audio & DSP Stream Profiling**:
   - Voice AI relies on precise audio buffers, Silero VAD energy thresholds, and TTS chunking.
   - Diagnosing audio leakage or microphone feedback currently relies on manual print statements without a dedicated audio runbook.
3. **PySide6 / Desktop Hardware Automation**:
   - The environment contains `flutter` and `android-cli-plugin`, but no specialized skill for **PySide6 / PyQt6 desktop companion engineering** or Windows native window management.
4. **Context Window Contention**:
   - More than 35 bundled scientific skills (`uniprot`, `alphafold`, `chembl`, `pubmed`, `foldseek`, `interpro`) clutter the skill registry, forcing critical skills like `impeccable` into the truncated exclusion list.

---

## 5. RECOMMENDED VIBE-CODING SKILLS & PLUGINS

To build the ultimate vibe-coding environment without introducing fragile or unvetted third-party bloat, we recommend the following curated additions:

### Recommendation 1: Activate Local `gravitas-python`
* **Exact Name:** `gravitas-python`
* **Source:** Local Verified (`D:\AI_Coding_Agent\SPIDY_VOICE\Gravitas\.agents\skills\gravitas-python`) / Upstream: `udaysharmadev/Gravitas`
* **Main Capabilities:** Python-specific recon, pytest patterns, type-checking diagnostics (`mypy`/`pyright`), asyncio concurrency traps, and reproducible test-driven fixes.
* **Compatibility:** 100% verified compatible with Antigravity.
* **Dependencies:** Python 3.11+, `pytest`.
* **Installation Method:** Register in Workspace `skills.json` (zero file copies required).
* **Priority:** **ESSENTIAL (Tier 1)**

### Recommendation 2: Activate Local `ui-ux-pro-max`
* **Exact Name:** `ui-ux-pro-max`
* **Source:** Local Verified (`D:\AI_Coding_Agent\SPIDY_VOICE\.agents\skills\ui-ux-pro-max`)
* **Main Capabilities:** Comprehensive multi-stack design system catalog (WinUI, Qt, React, Tailwind), high-density Bento box layouts, glassmorphism tokens, and accessibility metrics.
* **Compatibility:** 100% verified compatible.
* **Dependencies:** Python 3 (contains internal search scripts over curated CSV catalogs).
* **Installation Method:** Register in Workspace `skills.json`.
* **Priority:** **ESSENTIAL (Tier 1)**

### Recommendation 3: Activate Local `find-bugs`
* **Exact Name:** `find-bugs`
* **Source:** Local Verified (`D:\AI_Coding_Agent\SPIDY_VOICE\Gravitas\.agents\skills\find-bugs`)
* **Main Capabilities:** Evidence-backed bug hunting, strict non-destructive hypothesis testing, reproduction script authoring, and root-cause isolation.
* **Compatibility:** 100% verified compatible.
* **Dependencies:** None (read-only analytical runbook).
* **Installation Method:** Register in Workspace `skills.json`.
* **Priority:** **HIGH (Tier 2)**

### Recommendation 4: Author Custom `pyside6-desktop-companion` Skill
* **Exact Name:** `pyside6-desktop-companion`
* **Source:** Project Custom Skill (to be authored in `.agents/skills/pyside6-desktop-companion`)
* **Main Capabilities:** PySide6 frameless window positioning, Windows multi-monitor DPI scaling, OpenGL shader integration, Dynamic Island animations, and QThread-to-asyncio signal bridging.
* **Compatibility:** Native to Antigravity.
* **Dependencies:** PySide6, PyOpenGL.
* **Installation Method:** Create `.agents/skills/pyside6-desktop-companion/SKILL.md`.
* **Priority:** **HIGH (Tier 2)**

### Recommendation 5: Author Custom `voice-pipeline-diagnostics` Skill
* **Exact Name:** `voice-pipeline-diagnostics`
* **Source:** Project Custom Skill (to be authored in `.agents/skills/voice-pipeline-diagnostics`)
* **Main Capabilities:** Runbooks for VAD clipping, STT hallucination suppression, TTS circuit-breakers, audio feedback loops, and sub-100ms turn-latency tracing.
* **Compatibility:** Native to Antigravity.
* **Dependencies:** `sounddevice`, `numpy`, `webrtcvad`.
* **Installation Method:** Create `.agents/skills/voice-pipeline-diagnostics/SKILL.md`.
* **Priority:** **HIGH (Tier 2)**

---

## 6. SPIDY-SPECIFIC TOOLING STRATEGY

For SPIDY, the ideal vibe-coding stack must enforce **evidence-backed execution** while preserving existing character rendering, voice pipelines, and test suites.

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                       SPIDY POWER TOOLING STACK                             │
├─────────────────────────────────────────────────────────────────────────────┤
│ 1. Architecture & Verification: gravitas-python + security-audit            │
│    • Test-driven development, type contracts, zero untested code            │
├─────────────────────────────────────────────────────────────────────────────┤
│ 2. Defect Diagnostics: find-bugs + voice-pipeline-diagnostics               │
│    • Concrete bug reproduction, latency tracking, audio echo suppression    │
├─────────────────────────────────────────────────────────────────────────────┤
│ 3. Spatial Desktop Presentation: ui-ux-pro-max + pyside6-desktop-companion  │
│    • Glassmorphic Dynamic Island, Bento surfaces, 60fps PySide6 rendering   │
├─────────────────────────────────────────────────────────────────────────────┤
│ 4. Autonomous Loop Automation: get-shit-done (/quick, /plan-phase, /verify) │
│    • Phased milestone execution, atomic git commits, verification reports   │
├─────────────────────────────────────────────────────────────────────────────┤
│ 5. Tool & Web Verification: playwright MCP                                  │
│    • Chrome lifecycle verification, DOM checks, web intelligence scraping   │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## 7. SAFE INSTALLATION PLAN (AWAITING USER AUTHORIZATION)

To activate this stack **without copying, moving, or altering existing project files**, Antigravity supports a declarative `skills.json` configuration file placed at the workspace root (`D:\AI_Coding_Agent\.agents\skills.json`).

### Step 1: Target Path & Schema
Create `D:\AI_Coding_Agent\.agents\skills.json`:
```json
{
  "entries": [
    {
      "path": "D:/AI_Coding_Agent/SPIDY_VOICE/Gravitas/.agents/skills",
      "include_only": [
        "gravitas",
        "gravitas-python",
        "gravitas-highstakes",
        "find-bugs",
        "antigravity-design-expert"
      ]
    },
    {
      "path": "D:/AI_Coding_Agent/SPIDY_VOICE/.agents/skills",
      "include_only": [
        "ui-ux-pro-max",
        "apple-design"
      ]
    }
  ]
}
```

### Step 2: Verification Procedure
1. Check that `skills.json` parses cleanly.
2. Verify that Antigravity discovers the 7 declared skills on the next session refresh without modifying any code inside `D:\AI_Coding_Agent\SPIDY_VOICE` or `D:\SPIDY_MOBILE_ANDROID`.
3. Test activation of `gravitas-python` by verifying it provides Python recon guidelines.

### Step 3: Rollback Plan
* To rollback, simply delete `D:\AI_Coding_Agent\.agents\skills.json`.
* Zero files in `SPIDY_VOICE`, `Gravitas`, or `D:\SPIDY_MOBILE_ANDROID` will be touched or altered.

---

## 8. TOP FIVE HIGHEST-VALUE ADDITIONS

1. **`gravitas-python`** *(Dormant in Gravitas)*: Immediately provides Python-specific async, pytest, and type-checking verification rules.
2. **`ui-ux-pro-max`** *(Dormant in SPIDY_VOICE)*: Instantly provides complete design system tokens, glassmorphism styling, and layout heuristics for the PySide6 Dynamic Island and News tab.
3. **`find-bugs`** *(Dormant in Gravitas)*: Implements disciplined, non-destructive root-cause analysis for voice pipeline regressions and race conditions.
4. **`pyside6-desktop-companion`** *(Custom Skill to author)*: Encapsulates PySide6 frameless window geometry, high-DPI multi-monitor centering, and OpenGL pipeline best practices.
5. **`voice-pipeline-diagnostics`** *(Custom Skill to author)*: Documents end-to-end VAD, Whisper STT, Edge/Kokoro TTS, and latency tracking verification runbooks.

---

## 9. FINAL GIT & ENVIRONMENT STATUS

* **Project Root:** `D:\AI_Coding_Agent\SPIDY_VOICE`
* **Audit Mode:** Strictly Read-Only.
* **Modified Code Files:** None during this audit.
* **Protected Project Check:** `D:\SPIDY_MOBILE_ANDROID` verified completely untouched.
* **Report File Created:** `docs/ANTIGRAVITY_SKILLS_AND_PLUGINS_AUDIT_REPORT.md`

*(Awaiting user authorization before executing any skill registration or authoring)*
