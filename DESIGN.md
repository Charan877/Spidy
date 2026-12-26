# SPIDY Voice & Desktop Companion — Design Specification (DESIGN.md)

> **Document Type:** Production Design System Specification  
> **Target Products:** SPIDY Desktop Companion (PySide6 / Windows 11) & Contextual Intelligence Surfaces  
> **Source Foundations:** Taste Skill, UI/UX Pro Max, Awesome Claude Design, Taste Skill Motion Guidance, DESIGN.md Extraction Standard  

---

## 1. Executive Summary & Design Read

**Design Read:**  
> *"SPIDY is an ambient, responsive desktop companion for Windows. It lives as a compact, living white mascot at the top-center of the screen, communicating through expressive facial animation, natural voice, and purpose-driven contextual surfaces. The visual language is obsidian-dark, minimal, and disciplined, featuring restrained cyan/blue accents and zero generic AI slop."*

### The Three Dials Configuration
In alignment with the **Taste Skill** dial architecture:
* **`DESIGN_VARIANCE: 5`** — Balanced, highly consistent design system. Predictable, symmetrical layouts with deliberate, focused focal points.
* **`MOTION_INTENSITY: 4`** — Calm, natural, physics-informed animation. Every motion has a conversational or operational purpose. Zero unmotivated spinning, erratic pulsing, or gratuitous glowing.
* **`VISUAL_DENSITY: 3`** — Airy, spacious, focused. Minimalist idle presence (no permanent chat boxes, no transcript logs). Information expands only on demand into dedicated contextual surfaces.

---

## 2. Resource Compatibility & Integration Audit

| Resource | Origin & Link | Compatibility Assessment | Adoption in SPIDY |
| :--- | :--- | :--- | :--- |
| **1. Taste Skill** | [Leonxlnx/taste-skill](https://github.com/Leonxlnx/taste-skill) | **Adopted Principles**<br>Anti-slop rules, dial configuration (`8/6/4` adjusted to `5/4/3`), anti-default palette discipline, single accent lock, and shape consistency. | Enforced in CSS and PySide6 styling. Banned generic purple gradients and floating glass boxes. |
| **2. UI/UX Pro Max** | [nextlevelbuilder/ui-ux-pro-max-skill](https://github.com/nextlevelbuilder/ui-ux-pro-max-skill) | **Adopted Tokens & Rules**<br>Token hierarchies, WCAG AA 4.5:1 contrast minimums, tactile button feedback (`:active` compression), visible focus rings, and explicit spacing units. | Applied across desktop surfaces and web interface. Added contrast enforcement and accessible focus indicators. |
| **3. Awesome Claude Design** | [VoltAgent/awesome-claude-design](https://github.com/VoltAgent/awesome-claude-design) | **Adopted Architecture**<br>Standardized `DESIGN.md` as the unified source of truth uniting tokens, component rules, and rationale for coding and design agents. | Created this canonical `DESIGN.md` specification file in project root. |
| **4. Taste Skill Motion Guidance** | Taste Skill Repo | **Adopted Motion Architecture**<br>Purposeful state communication: Listening (receptive breath), Thinking (rhythmic gaze float), Speaking (gentle cadence flutter), Completion (crisp settlement). Reduced-motion compliance. | Implemented in `spidy_character.py`, `dynamic_island.py`, and `@media (prefers-reduced-motion)`. |
| **5. DESIGN.md Chrome Extension** | [bergside/design-md-chrome](https://github.com/bergside/design-md-chrome) | **Adopted Workflow Concept**<br>Reference extraction protocol for documenting external design tokens into markdown without installing runtime browser extensions. | Documented as the reference extraction standard for future brand/component updates. |

---

## 3. SPIDY Visual Identity Constraints (Strict Core)

The desktop companion must strictly adhere to the following visual constraints:

1. **Character Concept:**
   - Small, cute, simple **white spherical character** (Head diameter: 42px in compact island mode, 72px in expanded mode).
   - **Readable, expressive face:** Two vertical pill eyes (`▍ ▍`) with smooth gaze tracking, emotional squash/stretch, and pupil dilation.
   - **Two floating hands:** Subtle 3D spherical white hands resting neatly on left and right sides.
   - **Strictly BANNED:** Absolutely NO humanoid torso, NO neck, NO collar, NO legs, NO mouth.
2. **Desktop Positioning:**
   - Fixed at **top-center** of the primary Windows monitor.
   - Snaps smoothly below the screen edge or top bezel.
3. **Presence & Footprint:**
   - **Tiny idle footprint:** Single compact Dynamic Island pill (160×44px).
   - **No permanent clutter:** No permanent chat panel, no transcript log, no lingering input field in compact idle state.
   - **Contextual workspace emergence:** Workspaces (Weather, News, File Drop, Permissions, Browser Vision) expand only when triggered by voice or user action, and dismiss cleanly when finished.
4. **Environment & Palette:**
   - Dark, minimal obsidian environment (`#090D16` to `#0F172A`).
   - Restrained single accent: Electric Cyan (`#38BDF8` / `#0284C7`).
   - High-contrast typography in crisp slate/white (`#F8FAFC`, `#E2E8F0`).

---

## 4. Design Tokens & Visual Foundations

### 4.1 Color Palette

```scss
// 1. Obsidian Canvas (Dark Minimalist Foundation)
--canvas-void:       #06080F; // Window background / desktop edge
--canvas-base:       #090D16; // Dynamic Island body
--canvas-surface:    rgba(15, 23, 42, 0.88); // Contextual Card background
--canvas-overlay:    rgba(30, 41, 59, 0.70); // Interactive element hover

// 2. Character Physical Shading (Procedural 3D White Sphere)
--char-highlight:    #FFFFFF; // Specular crest highlight
--char-base:         #F8FAFC; // Soft white matte base
--char-midtone:      #E2E8F0; // Directional sphere midtone
--char-shadow:       #CBD5E1; // Sphere rim shadow
--char-occlusion:    #94A3B8; // Deep bottom occlusion shadow

// 3. Primary Accent (Restrained Cyan Lock)
--accent-primary:    #38BDF8; // Core cyan accent (Grok/Spidy Blue)
--accent-hover:      #0284C7; // Hover / interactive press
--accent-muted:      rgba(56, 189, 248, 0.15); // Badge and chip background
--accent-border:     rgba(56, 189, 248, 0.35); // Active border outline

// 4. State Accents (Communicative Only — Never Decorative)
--state-idle:        #38BDF8; // Neutral calm cyan
--state-listening:   #00EBFF; // High-receptivity electric cyan
--state-thinking:    #A855F7; // Deliberate computational violet
--state-working:     #F59E0B; // Focused operational amber
--state-speaking:    #38BDF8; // Conversational voice cadence cyan
--state-success:     #22C55E; // Clean settlement green
--state-warning:     #F59E0B; // Soft caution amber
--state-error:       #EF4444; // Concerned alert red
--state-permission:  #F43F5E; // Critical human gate coral/rose
```

### 4.2 Typography Scale

* **Primary Font Family:** `'Segoe UI', -apple-system, BlinkMacSystemFont, 'Inter', sans-serif`
* **Monospace / Telemetry:** `'Cascadia Code', 'Consolas', monospace`

| Token | Size | Weight | Line Height | Usage |
| :--- | :--- | :--- | :--- | :--- |
| `text-display` | 18px | 700 (Bold) | 1.2 | Contextual Surface Main Headers |
| `text-title` | 14px | 600 (SemiBold) | 1.3 | Card titles, tool action summaries |
| `text-body` | 12px | 400 (Regular) | 1.45 | Conversational responses, explanations |
| `text-caption` | 10px | 500 (Medium) | 1.3 | Subtext, timestamps, system states |
| `text-badge` | 9px | 700 (Bold) | 1.0 | Status pills, category chips, tags (uppercase) |

*Rules:*
- No clipping descenders: Display headings use `leading-tight` with minimum 2px bottom padding.
- High contrast: Text on dark surfaces must always achieve WCAG AA `4.5:1` minimum (`#F8FAFC` on `#090D16` yields `16.2:1`).

### 4.3 Spacing Scale (4px Base Grid)

* `space-1`: 4px (micro gaps, badge padding)
* `space-2`: 8px (standard element spacing, button padding vertical)
* `space-3`: 12px (card inner margins, header padding)
* `space-4`: 16px (card padding, surface margins)
* `space-6`: 24px (contextual section separation)
* `space-8`: 32px (outer surface padding)

### 4.4 Shape Consistency Lock

* **Pills & Mascot Enclosure:** `border-radius: 9999px` (Dynamic Island, status pills, badge chips).
* **Contextual Surfaces & Panels:** `border-radius: 16px` (`SurfacePanel`, `ActivityDrawer`).
* **Interactive Cards:** `border-radius: 12px` (`PermissionCard`, `NewsCard`, `WeatherCard`).
* **Buttons & Form Inputs:** `border-radius: 8px` (`AllowBtn`, `DenyBtn`, `CommandInput`).

---

## 5. Purposeful Motion Architecture

Every animation in SPIDY communicates state and feedback. Unmotivated movement is prohibited.

| State | Purpose | Visual & Physical Choreography |
| :--- | :--- | :--- |
| **Idle / Presence** | Communicate life without distraction | Subtle vertical breathing oscillation: $\Delta y = \pm 1.2\text{px}$, period: $3.2\text{s}$. Periodic soft blinks (every $4\text{--}7\text{s}$). Hands float gently at rest. |
| **Listening** | Acknowledge user speech | Head tilts slightly forward ($+2^\circ$). Eyes widen slightly ($1.15\times$). Soft cyan acoustic aura expands outward. Hands lower slightly in attentive posture. |
| **Thinking** | Indicate ongoing cognitive retrieval | Eyes tilt diagonally ($12^\circ$), gazing thoughtfully upward. Subtle, rhythmic lateral hover ($\pm 2\text{px}$, period: $1.8\text{s}$). Zero rapid spinning. |
| **Speaking** | Align visual mascot with synthetic voice | Subtle vertical eye pulsation ($1.0\times \leftrightarrow 1.1\times$) synchronized with sentence prosody. Hands gesture slightly with natural cadence. |
| **Working / Tool Exec** | Convey background system operations | Subtle orbit of miniature satellite indicators. Dynamic island expands downward to show operational progress bar. |
| **Success / Finish** | Provide satisfying closure | Mascot gives a crisp upward hop ($3\text{px}$ squash-and-stretch), eyes curve into happy arches (`^ ^`), then gently settle. |
| **Permission Gate** | Alert user to high-consequence action | Coral/rose glow illuminates badge. Mascot looks directly at user with concerned, attentive gaze. Dynamic island smoothly expands to display confirmation card. |

### Reduced Motion Fallback (`prefers-reduced-motion`)
When Windows Accessibility settings enable **Turn off animations**:
- Oscillations and breathing loops are clamped to `0px`.
- Transitions switch from spring physics to crisp `0.1s` opacity cross-fades.
- Eye blinking transitions instantly between open/closed frames without intermediate morphing.

---

## 6. Contextual Surfaces & Layout Rules

1. **Compact Mode (Default State):**
   - Width: `160px` to `200px` (auto-adjusts to state label).
   - Height: `44px`.
   - Content: Character sphere on left, state badge + audio waveform on right.
   - No search bars, no chat history, no buttons.
2. **Contextual Workspace (Task-Active State):**
   - Width: `520px`.
   - Height: Dynamic (`180px` to `360px`), capped to prevent screen occlusion.
   - Emergence: Slides smoothly downward from behind the Dynamic Island.
   - Dismissal: Automatically collapses upon voice completion or explicit click outside.
3. **Button Contrast & Tactile Feedback:**
   - Buttons have explicit hover states (`background: rgba(255,255,255,0.12)`).
   - On `:active` (click), buttons apply tactile compression (`transform: scale(0.98)` or `-1px` translation).
   - Clear focus rings: `2px solid #38BDF8` with `2px` offset for keyboard navigation.

---

## 7. External Reference Extraction Workflow

For future design adaptations (using the **DESIGN.md Chrome Extension** methodology):
1. **Target Inspection:** Capture clean tokens from verified reference sites (typography, radius, primary accent, dark-mode neutrals).
2. **Token Normalization:** Map extracted values to SPIDY's token taxonomy (`canvas-void`, `char-base`, `accent-primary`, etc.).
3. **Mascot Preservation Rule:** Never override the 3D white character or top-center placement with third-party components.
4. **Validation:** Review extracted tokens against WCAG AA 4.5:1 before writing to `DESIGN.md`.
