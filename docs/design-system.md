# Legible Design System

> The definitive style reference for the Legible UI, extracted from Arnav Shah's
> implementation (`web/src/`). Every color, type size, spacing value, component
> pattern and motion decision in one place.

---

## 1. Philosophy

**Monochrome with intent.** The interface is black and white. Color appears only
when it carries data, and it always means the same thing.

**Two visitors, two colors.** Every screen puts two perspectives side by side on
the same store page: people (amber) and AI shoppers (cyan). This is the
product's signature — not a score, not a dashboard, but a way of looking at a
store that didn't exist before.

**Instrument, not dashboard.** Legible looks like a tool for inspecting a store,
not a business-monitoring panel. The paired view — warm for what we predict
about people, cool for what we observed AI shoppers doing — is where boldness
goes. Everything surrounding it is exceptionally quiet.

**North star:** [boat.dev](https://boat.dev). Stark, near-monochrome, big plain
headlines, short copy, and small live "product moments" (terminal vignettes)
that show the product instead of describing it.

---

## 2. Color

### Tokens

| Token | Dark (`#060606` bg) | Light (`#FFFFFF` bg) | Use |
|-------|---------------------|----------------------|-----|
| `bg` | `#060606` | `#FFFFFF` | Page background |
| `fg` | `#FEFEFE` | `#0A0A0A` | Text, primary actions |
| `raise` | `#0F0F0F` | `#F4F4F2` | The one surface level: terminals, stage, cards |
| `human` | `#FF9A3C` | `#C2410C` | People: gaze heat, human evidence, "People" chip |
| `agent` | `#3BE3FF` | `#0077A8` | AI shoppers: path lines, step dots, "AI shoppers" chip |
| `heat` | `#FF9A3C` | `#FF8A2A` | Gaze heatmap overlay |

### Derived tokens (CSS `color-mix`)

| Token | Formula | Use |
|-------|---------|-----|
| `fg-2` | 62–64% fg in bg | Secondary text |
| `fg-3` | 50–52% fg in bg | Captions, inactive nav |
| `line` | 11% fg in bg | Hairlines, borders |
| `line-2` | 20% fg in bg | Stronger borders, scrollbar |
| `hover` | 6% fg in bg | Hover surfaces |
| `human-soft` | 16% human in transparent | People chip background |
| `agent-soft` | 16% agent in transparent | AI shopper chip background |

### Rules

- No purple, no gradients, no tinted cards.
- "Both" is half amber / half cyan (split circle), never a third color.
- Success is the agent color (it is the agent's outcome), never green.
- Color only when it carries meaning — decorative color is prohibited.

---

## 3. Typography

### Fonts

| Family | Variable? | Use | Source |
|--------|-----------|-----|--------|
| **Inter Variable** | Yes, optical sizing | All readable text | Self-hosted (Fontsource) |
| **JetBrains Mono Variable** | Yes | Technical: URLs, tool calls, run IDs, step numbers, terminals | Self-hosted (Fontsource) |

Both are self-hosted. Nothing loads from the network at demo time.

### Type scale

| Token | Size | Line height | Letter spacing | Use |
|-------|------|-------------|----------------|-----|
| `text-num` | 128px | 0.86 | -0.06em | Hero numbers (count-up metrics) |
| `text-h1` | 76px | 0.98 | -0.05em | Page titles |
| `text-h2` | 34px | 38px | -0.035em | Section headings |
| `text-h3` | 22px | 28px | -0.02em | Subsection headings |
| `text-body` | 17px | 27px | — | Body copy |
| `text-ui` | 15px | 22px | — | UI controls, buttons |
| `text-cap` | 13px | 18px | — | Chips, labels |
| `text-mono` | 13px | 20px | — | Monospace content |

### Weight scale

500 · 550 · 600 · 650 · 700

Headlines use 600+. Body uses 400 (default). Chips and labels use 550.

### Rules

- Tabular figures (`font-variant-numeric: tabular-nums`) everywhere numbers sit
  in a column or count up.
- OpenType features: `cv11`, `ss01`, `ss03` enabled.
- Optical sizing: `font-optical-sizing: auto` — the display optical size does
  the work at headline sizes.

---

## 4. Spacing & Layout

### Container

```
max-width: 1200px + 2 × gutter
gutter:    20px (mobile) → 40px (≥768px) → 48px (≥1280px)
           max-width widens to 1360px + 2 × gutter at ≥1600px
```

### Section rhythm

- Sections separate with **96–128px vertical space**, not borders.
- Hairlines only where they encode a boundary (stage frame, terminals).
- **One surface level maximum** (`.raise`). No stacked cards.
- Left-aligned. No center-aligned body text.

### Responsive breakpoints

| Name | Width | Notes |
|------|-------|-------|
| (default) | 0+ | Mobile-first |
| `md` | 768px | Two-column layouts begin |
| `lg` | 1024px | Full horizontal layouts |
| `xl` | 1280px | Wider gutters |
| `2xl` | 1600px | Max-width widens |

### Border radius

| Context | Radius |
|---------|--------|
| Modals, dialogs | `14px` |
| Cards, terminals, containers | `10px` |
| Images, crops | `8px` |
| Buttons, pills, chips, tabs | `full` (9999px) |

---

## 5. Components

### Buttons

**Primary** (CTA):
```
h-12  rounded-full  bg-fg  px-7  text-ui  font-[600]  text-bg
```

**Secondary** (outline):
```
h-10  rounded-full  px-5  text-ui  font-[550]  text-fg  ring-1 ring-line-2  hover:bg-hover
```

**Icon** (toolbar):
```
size-9  rounded-full  grid place-items-center  text-fg-2  hover:bg-hover hover:text-fg
```

**Small control** (filters, toggles):
```
h-8  rounded-full  px-3  font-mono text-mono  text-fg-2  ring-1 ring-line-2  hover:bg-hover
```

### Chips

```
h-7  rounded-full  px-3  text-cap  font-[550]  whitespace-nowrap
```

Conditional coloring by `affects`:
- People → `bg-human-soft text-human`
- AI shoppers → `bg-agent-soft text-agent`
- Both → `bg-hover text-fg`

### Cards / Containers

```
rounded-[10px]  bg-raise  ring-1 ring-line
```

No shadow. One level only. Never nest a `.raise` inside another `.raise`.

### Navigation

**Header**: `h-16` sticky, `backdrop-blur-xl bg-bg/85`.

**Tabs**: `h-9 rounded-full px-3.5 text-ui font-[500]`.
Active: `bg-fg text-bg`. Inactive: `text-fg-3 hover:text-fg`.

**Store switcher**: combobox, `rounded-full font-mono text-mono`, dropdown with
`shadow-[0_20px_60px_rgba(0,0,0,.45)]`.

### Lists

- Rows separated by `border-t border-line`.
- Row padding: `py-5`.
- Grid alignment: `grid-cols-[auto_1fr]` or `grid-cols-[2.2ch_minmax(0,1fr)]`.

---

## 6. The Stage (hero visualization)

The signature visual: a full-page screenshot with two layers the user can
compare by dragging a split handle.

**Left side**: predicted gaze heatmap (amber heat).
**Right side**: AI shopper path (cyan dots and lines).

### Dimensions

```
height: clamp(380px, calc(100vh - 372px), 620px)
aspect ratio: page dimensions (default 1280 × 2000)
```

### Interaction

- Draggable handle at split position (3–97% range).
- Keyboard: ArrowLeft/Right (±5%), Home/End.
- Hint: "drag to compare" for 4s, disappears after first interaction.
- Replay button re-runs the animation.

### Animation (5.2s total)

1. Gaze fades in (0–14%)
2. AI path draws (12–82%)
3. Stage pans to focal element (12–82%)
4. Step dots land with staggered bounce
5. Hold final state

---

## 7. Terminal (agent step replay)

Replays agent benchmark runs as terminal output.

### Structure

```
┌─ Header: title (left) | model badge (right) ──────────┐
│                                                         │
│  $ [step #] [tool] [arg]                               │
│  $ [step #] [tool] [arg]█                              │
│                                                         │
├─ Footer: status · tokens · duration · cost ────────────┤
└─────────────────────────────────────────────────────────┘
```

### Timing

- **Beat**: 520ms per step.
- **Delay**: 400ms before first step.
- Blinking caret during playback (`@keyframes caret { 50% { opacity: 0 } }`).
- Result line appears after all steps: success/failure + checkout link.

---

## 8. TRIBE Chart (brain-region activity)

### Layout

```
grid-cols-[minmax(0,15rem)_1fr_4.5rem]
row height: 64px
x-axis: shared time (seconds)
y-axis: z-score (0 = this scroll's average)
```

Lines in `var(--human)` (amber). Dashed center at `var(--line-2)`. Hover shows
vertical indicator + value readout. Expandable value table below.

---

## 9. Screens

### Overview

The owner's story, in the order they ask:

1. Am I losing sales, and where? → headline + count-up metrics
2. What exactly do I change? → stage (gaze + AI path)
3. Does it work? → before/after proof (if tested)
4. Does it help people too? → side-by-side evidence
5. What else to fix? → ranked list
6. How do AI shoppers check out? → MCP numbers, terminal race, $19/mo CTA

### Page View

The page twice, side by side, at the same scale. People on the left, AI
shopper on the right. Hover a region on one side and it lights on the other.
TRIBE chart below (when real scan exists).

### Fixes

Ranked by severity × who it affects × evidence strength (measured > predicted > rule).
Each fix: picture first (crop or diagram), one-line title, chips, one sentence
of evidence, the rest in an expander.

### Agent Runs

Two lanes: browser and MCP. Every run is a row of step dots on a shared axis
("2 vs 4.5" is a length you can see). Click a run to replay in the terminal.
Stats grid: steps, tokens, time, cost — MCP vs browser.

### Agent-Ready

MCP URL at hero size, copyable. The real `claude mcp add` command. Tool
sequence diagram. Checkout links with copy buttons. Pay with Bilt section (if
available). "Get Legible" CTA with embedded Whop checkout.

---

## 10. Motion

One orchestrated moment per screen, all of it explaining something:

| Animation | Keyframes | Duration | Easing |
|-----------|-----------|----------|--------|
| `fade-in` | opacity 0 → 1 | 420ms | `cubic-bezier(0.16, 1, 0.3, 1)` |
| `line-in` | opacity 0, translateY(4px) → end | 260ms | same |
| `dot-land` | scale(0.4) → scale(1.12) → scale(1) | 520ms | same |
| `ping` | scale(1) opacity 0.7 → scale(2.4) opacity 0 | 1.8s | same, infinite |
| `caret` | opacity 1 → 0 → 1 | 1s | step | infinite |

### Rules

- Motion explains, never decorates.
- `prefers-reduced-motion: reduce` → everything renders in end state immediately.
- No continuous background animation. No parallax. No particle effects.

---

## 11. Shadows

| Context | Value |
|---------|-------|
| Stage handle | `0 0 0 1px rgba(0,0,0,.2), 0 6px 24px rgba(0,0,0,.45)` |
| Dropdown menu | `0 20px 60px rgba(0,0,0,.45)` |
| Modal | `shadow-2xl` (Tailwind) |
| Gaze path line | `0px 1px` subtle |
| Everything else | None. No decorative shadows. |

---

## 12. Icons

Inline SVG, 16px default. Stroke: 1.5px, `round` cap and join.

Glyphs: chevron, check, close, copy, external, sun, moon, play, replay, plus.

No icon library. Each glyph is a `<path>` in the component file.

---

## 13. Accessibility

- All interactive elements use semantic HTML (`<button>`, `<a>`, `<nav>`,
  `<details>`/`<summary>`) or appropriate ARIA roles.
- Combobox: `role="combobox"`, `aria-expanded`, `aria-haspopup`.
- Stage slider: `role="slider"`, `aria-valuemin/max/now`, keyboard nav.
- Modals: tab-trapped, `Escape` to close.
- Focus ring: `2px solid var(--fg)`, `3px` offset.
- `aria-live="polite"` on status regions.
- `aria-hidden="true"` on decorative elements.
- Forced-colors mode: outline color `Highlight`.
- Scrollbar: `thin`, `var(--line-2)` on transparent, `stable` gutter in modals.

---

## 14. Honesty rules (non-negotiable)

- "Predicted gaze (Foveacast)", never "eye-tracking".
- TRIBE only when real, as "predicted brain-region activity".
- No human 0–100 score displayed.
- No invented numbers: every figure is read from the data JSON.
- Agents never pay; the store MCP returns checkout links.
- The open model is "the open model".
- Technical finding titles (TRIBE regions) get a plain headline; originals live
  under "Evidence and details" on the Fixes screen.

---

## 15. File reference

| File | What it defines |
|------|-----------------|
| `web/src/index.css` | CSS custom properties, type scale, global resets |
| `web/src/components/ui.tsx` | Shared utilities: `cx()`, `CopyButton`, `AffectsChip`, `Skeleton`, motion hooks |
| `web/src/components/Stage.tsx` | Dual-layer page viewer with split handle |
| `web/src/components/TribeChart.tsx` | Brain-region activity sparklines |
| `web/src/components/Terminal.tsx` | Agent step replay |
| `web/src/components/Crop.tsx` | Region crop with tone-colored outline |
| `web/src/components/FixVisual.tsx` | Fix visualization (crop, diagram, tap target) |
| `web/src/components/GetLegible.tsx` | CTA with pricing |
| `web/src/components/CheckoutModal.tsx` | Whop embedded checkout |
| `web/design/direction-v2.md` | Design rationale (v2) |
| `web/design/direction.md` | Original design direction (v1) |
| `web/design/astra-log.md` | GPT-6.3-Astra design session log |
