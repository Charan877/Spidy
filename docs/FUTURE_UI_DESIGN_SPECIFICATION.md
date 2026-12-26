# SPIDY Windows Desktop Companion — Future UI Enhancement Roadmap
**Design Inspiration: Modern Cinematic News Tab & Motion References**

- **Project Root**: `D:\AI_Coding_Agent\SPIDY_VOICE`
- **Status**: PLANNED — NOT AUTHORIZED FOR CURRENT IMPLEMENTATION
- **Reference Date**: October 23, 2026
- **Current Development Phase**: Phase 1 Verification & Intro Glitch / Indicator Fixes Complete
- **Next Development Phase**: Multi-Agent Intelligence Architecture

---

## 1. PURPOSE & SCOPE

This specification permanently documents the visual design direction and future enhancement requirements for SPIDY Desktop Companion's **News Tab** and **Cinematic UI Motion/Animations**, inspired by user-provided references (screenshot and motion video).

> [!IMPORTANT]
> **STRICT EXECUTION BOUNDARY & SEQUENCING:**
> This document is an architectural planning specification only.
> **DO NOT** begin implementing these enhancements until:
> 1. Current UI glitch repairs and visual state indicators are completely stabilized and validated.
> 2. The **Multi-Agent Intelligence Phase** (Orchestrator, intent router, subagents for computer control, research, and media) has been fully implemented and verified.
> 3. Zero modifications are permitted in `D:\SPIDY_MOBILE_ANDROID`.

---

## 2. REFERENCE 1: NEWS TAB DASHBOARD DESIGN

**Source**: User-provided interface reference (modern dashboard aesthetic).

### Core Goals
- Adapt the clean, information-dense yet uncluttered dashboard visual hierarchy into a dedicated "News & Intel" tab in the SPIDY Desktop Companion.
- Match SPIDY's futuristic dark theme, neon/cyan accents, and glassmorphic styling without cloning external branding.

### Key Visual & Architectural Principles
1. **Cinematic Dark Theme**:
   - Deep obsidian/graphite container surfaces (`#0A0E17`, `#121824`) with semi-transparent acrylic/frosted glass backing (`QGraphicsBlurEffect` / Qt translucent canvas).
   - Dynamic accent borders utilizing SPIDY's palette (refined sapphire, pale gold, electric cyan, violet telemetry).
2. **Modular News & Feed Cards**:
   - Clean typographic hierarchy with high-contrast, legible typography.
   - Structured headline, publication source metadata, read-time chips, and succinct AI summaries.
   - Expandable / interactive card states allowing drill-down without shifting the main companion window.
3. **Information Organization**:
   - Topic/Category filtering pills (e.g., Tech, AI, Global News, Financial Intel, System Diagnostics).
   - Readability-first layout with smooth vertical and horizontal inertia-scrolling.
4. **Responsive Desktop Integration**:
   - Seamless docking alongside the compact Dynamic Island or expanded Companion view.
   - Graceful window resizing that preserves card proportions and prevents content clipping.

---

## 3. REFERENCE 2: USER-PROVIDED MOTION & VIDEO

**Source**: Motion reference video provided October 23, 2026.

### Core Goals
- Serve as visual reference for future UI motion choreography, dynamic transitions, and micro-interactions.
- Prioritize lightweight, GPU-accelerated Qt animation curves that maintain 60 FPS without spiking CPU overhead or lagging real-time audio threads.

### Planned Exploration
1. **Transition Choreography**:
   - Review spring/easing curves demonstrated in the reference.
   - Explore fluid morphing between compact Island status states and detailed dashboard views.
2. **Micro-Interactions**:
   - Subtle hover glow and border luminance on cards and action triggers.
   - Cohesive particle/specular accents matching SPIDY's 3D eye and head lighting.
3. **Verification Prerequisite**:
   - The reference video must be formally audited for exact frame-level motion parameters prior to drafting implementation PRs.

---

## 4. ARCHITECTURAL PRESERVATION CONSTRAINTS

When implementation authorization is granted in a future phase:

1. **Avatar Identity Preservation**:
   - SPIDY's spherical head geometry, dual pill-shaped eyes, shaders, gradients, lighting, and floating hands must remain completely preserved.
   - News and dashboard UI components must complement, not obstruct or compromise, the 3D character canvas.
2. **Thread Safety & Audio Isolation**:
   - All network fetching (RSS, news APIs, web scraping) and image caching must run strictly asynchronously off the Qt GUI thread.
   - UI animations must never block or degrade microphone capture, wake-word detection, or real-time TTS audio playback.
3. **Zero Android Scope Spillover**:
   - All desktop work remains strictly contained within `D:\AI_Coding_Agent\SPIDY_VOICE`.
   - `D:\SPIDY_MOBILE_ANDROID` must remain completely untouched.

---

## 5. ROADMAP TIMING

```
┌─────────────────────────────────────────────────────────┐
│ Phase 1: Desktop Stability & Visual Indicators          │
│ [DONE] Intro glitch resolved, 9 authoritative states,    │
│        Chrome lifecycle verified, 272/272 tests passing.│
└──────────────────────────┬──────────────────────────────┘
                           │
                           ▼
┌─────────────────────────────────────────────────────────┐
│ Phase 2: Multi-Agent Intelligence Engine               │
│ [NEXT] Orchestrator, Intent Router, Specialized Agents  │
│        (Computer Control, Deep Research, Media).        │
└──────────────────────────┬──────────────────────────────┘
                           │
                           ▼
┌─────────────────────────────────────────────────────────┐
│ Phase 3: Future UI Enhancement (News Tab & Motion)      │
│ [PLANNED] Reference analysis, prototype cards, motion   │
│           integration, and responsive layout polish.    │
└─────────────────────────────────────────────────────────┘
```
