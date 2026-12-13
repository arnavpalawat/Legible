# Legible Design System

> The definitive style reference for the Legible demo, extracted from the
> **deployed build** at `legibleperi.netlify.app` (`site/`) and the
> multi-screen React app (`web/src/`). The deployed demo is the canonical
> style — any new screen or component must match it.

---

## 1. Philosophy

**The brain is the product.** The deployed demo is built around a 10,086-point
WebGL brain network that stays on screen the whole time. Everything else — the
headline, the story steps, the agent-ready section — is text laid over or
beside it. The brain is not decoration: its regions light up with the scan's
predicted activity, and AI shopper runs animate as moving lights across its
sheets.

**Dark, quiet, one accent.** The page is near-black with off-white text and a
single orange accent. No chrome, no cards, no borders except one footer
hairline. Sections separate with vertical space (96–176px), not dividers.

**Scroll-driven narrative.** The page is a vertical story: a pinned hero (the
brain), then one-sentence chapters that scroll past it. Each chapter changes
what the brain shows. The visitor reads one idea at a time.

**Two visitors, one color system.** People are warm (orange accent). AI shoppers
are cool (but on the deployed demo, the accent carries both — the brain's
region tinting and signal firing rate encode the data, not a second hue).

---

## 2. Color

### Deployed demo (`site/`)

| Token | Value | Use |
|-------|-------|-----|
| `--bg` | `#141415` | Page background |
| `--card` | `#19191b` | Input box, raised surface |
| `--raised` | `#232325` | (reserved, one level up) |
| `--line` | `rgb(237 237 237 / .08)` | Footer border, focus-within glow |
| `--text` | `#ededed` | Primary text |
| `--text2` | `#a1a1a6` | Secondary text, links |
| `--muted` | `#85858b` | Labels, captions |
| `--accent` | `#ff8a3d` | Orange: the period in "Legible.", the progress bar, the scan button, brain region heat, drip cue |
| `--ok` | `#4cc38a` | Live-endpoint dot, successful runs |
| `--bad` | `#e5484d` | Failed runs |
| `--mixed` | `#e2a336` | Amber status |
| `--signal` | `#a78bfa` | (reserved, purple signal) |

### React app (`web/src/`) — for multi-screen views

| Token | Dark | Light | Use |
|-------|------|-------|-----|
| `--bg` | `#060606` | `#FFFFFF` | Page background |
| `--fg` | `#FEFEFE` | `#0A0A0A` | Text |
| `--raise` | `#0F0F0F` | `#F4F4F2` | One surface level |
| `--human` | `#FF9A3C` | `#C2410C` | People: gaze heat |
| `--agent` | `#3BE3FF` | `#0077A8` | AI shoppers: path lines, step dots |
| `--heat` | `#FF9A3C` | `#FF8A2A` | Gaze heatmap overlay |

### Rules

- **Dark mode is the default and the demo mode.** Light mode exists in the
  React app but the deployed demo is dark-only.
- Color only when it carries data. No decorative color.
- No gradients, no tinted cards, no purple accents (the React app's v1 purple
  is gone).
- Success = green (`#4cc38a`), failure = red (`#e5484d`). On the React app,
  success is the agent color (cyan), never a third green.
- "Both" = half amber / half cyan (React app only).

---

## 3. Typography

### Deployed demo

| Element | Size | Line height | Weight | Spacing | Font |
|---------|------|-------------|--------|---------|------|
| Hero mark | `clamp(88px, 17vw, 260px)` | 0.8 | 500 | -0.055em | System sans-serif |
| h1 | `clamp(44px, 7.2vw, 112px)` | 0.96 | 500 | -0.035em | System sans-serif |
| h2 | `clamp(32px, 4.4vw, 64px)` | 1.02 | 500 | -0.03em | System sans-serif |
| Step h2 | `clamp(26px, 3vw, 44px)` | 1.12 | 500 | -0.02em | System sans-serif |
| h3 | 18px | 24px | 500 | — | System sans-serif |
| Body | 15px | 24px | 400 | — | System sans-serif |
| Small | 13px | 20px | 400 | — | System sans-serif |
| Label | 12px | 16px | 400 | — | System monospace |
| Mono | — | — | 400 | tabular-nums | System monospace |

Font stacks:
- `--sans`: `ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif`
- `--mono`: `ui-monospace, "SF Mono", Menlo, Consolas, monospace`

### React app (multi-screen)

Same philosophy, but with self-hosted variable fonts:
- **Inter Variable** (optical sizing) for text
- **JetBrains Mono Variable** for technical content

Scale: 13 / 15 / 17 / 22 / 34 / 76 / 128px.

### Rules

- Tabular figures (`tabular-nums`) on all numbers in columns.
- `-webkit-font-smoothing: antialiased` everywhere.
- Headlines rely on tight negative tracking (-0.02em to -0.055em) and low line
  heights (0.8–1.12) for density.
- Weight 500 for all headings in the deployed demo. The React app uses 550–700.
- `max-width` on headlines: 14ch (hero), 20ch (steps).

---

## 4. Layout

### Deployed demo

```
padding-inline: clamp(24px, 4vw, 64px)      (--pad)
section padding-top: clamp(96px, 12vw, 176px)
section min-height: 90vh
```

**Pinned hero** (`.xv`): `height: 560vh` (or `100vh` when no brain data).
Inside: a `position: sticky; top: 0; height: 100vh` container. The brain
network canvas is `position: fixed; inset: 0` behind everything (`z-index: 0`).

**Story steps** (`.step`): `min-height: 100vh`, `margin-right: 50%` (text on
the left half, brain visible on the right). On mobile (≤880px): full width,
`align-content: end`.

**Agent-ready** (`.ready`): full-viewport centered grid, `text-align: center`.

**Footer**: `padding: 32px var(--pad); border-top: 1px solid var(--line)`.

### React app

```
max-width: 1200px + 2 × gutter
gutter: 20px → 40px (≥768px) → 48px (≥1280px)
```

Breakpoints: 768 / 880 / 1024 / 1280 / 1600px.

### Rules

- Sections separate with space, not borders (except footer).
- One surface level maximum.
- Left-aligned text in steps; center-aligned in the agent-ready section.
- No card chrome.

---

## 5. The Brain Network (hero visualization)

The signature visual. A WebGL canvas (`#net`, `position: fixed; inset: 0`)
renders ~10,000 points as a brain shape, with no library.

### Geometry

- 6 layers × 41 × 41 = 10,086 points.
- Shaped from ellipsoids: two hemispheres, two temporal lobes, cerebellum, stem.
- Each point belongs to a region group (fronto-parietal, lateral prefrontal,
  visual, orbitofrontal) or is ungrouped.

### Two shapes

1. **Brain**: points form the anatomical shape. Links connect nearest neighbors.
2. **Sheets**: the same points rearranged into 6 flat 41×41 grids. AI shopper
   runs animate as lights hopping across sheets.

### Scene states (driven by scroll)

| Scroll phase | Brain state |
|--------------|-------------|
| Hero (0–1 screen) | Whole brain, draggable, signals idle |
| Scan playback (1–5.6 screens) | Separates into 4 region groups, tinted by predicted activity, signals fire at rate proportional to z-score |
| Story steps | Held at moment matching the step's `when` value, or morphed into sheets for AI shopper chapter |
| Agent-ready | Re-formed, dimmed, background |

### Signals

700 pulses hop point-to-point. A region above its average fires more and
faster; below, less. On sheets, each moving light is one benchmark run — it
hops once per turn, stops short on failure (goes grey), crosses all sheets on
success.

### Region labels

Positioned absolutely (`right: var(--pad)`) with region name in bold and
activity value. Labels fade in/out with `opacity` transitions (500ms).

### Colors (WebGL)

- Base point: dark grey.
- Region tint: warm (high activity) → cool (low activity), driven by z-score.
- Signal sparks: `#ff8a3d` (accent) on brain; per-run color on sheets
  (green = success, grey = failure).

---

## 6. Motion & Animation

### Deployed demo

| Animation | Implementation | Duration | Easing |
|-----------|---------------|----------|--------|
| **Word reveal** | `.w > span` slides up from `translateY(112%)` | 1.1s per word, staggered 70ms | `cubic-bezier(.22, 1, .36, 1)` |
| **Fade up** | `.fade` → opacity 1, translateY(0) | 0.9s opacity, 1.1s transform | same, staggered `--d × 80ms` |
| **Drip cue** | `@keyframes drip` on the hero's vertical line | 1.8s infinite | `cubic-bezier(.65, 0, .35, 1)` |
| **Progress bar** | `.bar` scaleX(0→1) | Continuous, scroll-driven | — |
| **Gaze dot** | `.dot` follows cursor with opacity fade | 300ms opacity transition | same |
| **Brain separation** | Region groups translate outward | Scroll-driven (smooth) | `smooth = x*x*(3-2*x)` |
| **Signal pulses** | Point-to-point hopping at variable speed | Per-frame (rAF) | Linear interpolation |
| **Run lights** | Hop per turn, staggered start per run | Per-frame (rAF), ~0.45s per hop | Linear |

### React app

| Animation | Duration | Easing |
|-----------|----------|--------|
| `fade-in` | 420ms | `cubic-bezier(0.16, 1, 0.3, 1)` |
| `line-in` | 260ms | same |
| `dot-land` | 520ms | same |
| `ping` | 1.8s infinite | same |
| `caret` | 1s infinite | step |

### Rules

- Motion explains, never decorates.
- `prefers-reduced-motion: reduce` → all animations disabled, transforms reset,
  scroll-behavior auto, drip line static, gaze dot hidden, progress bar hidden.
- The brain's signal firing rate is data, not decoration.

---

## 7. Components

### Endpoint input (deployed demo)

```css
display: flex; align-items: center; gap: 12px 0;
padding: 12px 12px 12px 24px;
border: 1px solid var(--line); border-radius: 12px;
background: var(--card);
font: 15px/24px var(--mono);
```

Focus: `border-color: rgb(237 237 237 / .28)`.

Button inside: `h-40px px-16px rounded-8px bg-accent color-#141415 font-500`.

### Primary button (deployed demo)

```css
height: 48px; padding: 0 24px; border-radius: 10px;
background: var(--text); color: var(--bg);
font-weight: 500;
```

Hover: `background: #fff`. Active: `transform: scale(.98)`.

### Labels

```css
font: 12px/16px var(--mono); color: var(--muted);
```

### Small text

```css
font-size: 13px; line-height: 20px; color: var(--muted);
```

### React app components

(See §5 of the previous version for the full Tailwind component specs:
buttons, chips, cards, navigation, lists, terminals, stage.)

---

## 8. Screens (deployed demo)

### 1. Hero (pinned, 560vh)

- The word "Legible." in `clamp(88px, 17vw, 260px)` with the period in
  `--accent`.
- A "Scroll" cue with a dripping vertical line in the top-right corner.
- The brain network fills the viewport behind everything.

### 2. Story steps

One sentence per step, left half of the viewport. Each step has:
- A label line (monospace, muted): `"StoreName · predicted by the brain model"`
- A heading (the sentence)
- Optional note (small, muted)

The brain changes state to match each step as it scrolls into view.

### 3. Agent-ready

Centered, full-viewport section:
- "Make your store agent-ready" heading
- Endpoint input box with the store's MCP URL (editable store slug)
- "Copy address" and "How to connect an AI agent" links
- "Get Legible" CTA button linking to the Whop checkout

### 4. Scanning screen

Shown when `?scan=<id>` is active:
- Store hostname as heading
- Elapsed time (monospace, accent color) + stage description
- Note about scan duration
- Polls every 5s, redirects when done

### 5. Footer

One paragraph: the disclaimer about TRIBE, predictions vs measurements, the
brain illustration caveat, and AI shopper caveats. Store list links if
multiple stores. `font-size: 13px; color: var(--muted)`.

---

## 9. Accessibility

### Deployed demo

- `prefers-reduced-motion: reduce` fully respected: no animations, no
  transforms, no scroll-behavior smooth, drip/dot/bar hidden.
- Focus ring: `2px solid var(--accent); outline-offset: 2px`.
- Brain canvas has `role="img"` with a detailed `aria-label`.
- Scan status uses `aria-live="polite"`.
- `[hidden] { display: none !important }` enforced.

### React app

- Semantic HTML throughout.
- ARIA: combobox, listbox, slider, live regions.
- Focus ring: `2px solid var(--fg); outline-offset: 3px`.
- Tab trapping in modals.
- Forced-colors mode: outline color `Highlight`.

---

## 10. Honesty rules (non-negotiable)

- "Predicted brain-region activity" or "predicted by the brain model", never
  "we read your visitors' brains".
- "Predicted gaze (Foveacast)", never "eye-tracking".
- TRIBE only when real. If synthetic or missing: "The brain model did not run
  on real data for its scan, so the brain stays uncoloured."
- "The brain is an illustration: its points and signals are not real neurons,
  regions are placed approximately."
- No human 0–100 score displayed.
- No invented numbers.
- Agents never pay; the store MCP returns checkout links.
- "AI shopper results are benchmark runs."
- "The sheets of points beside them are a shape, not a view inside any AI
  model."

---

## 11. File reference

### Deployed demo (canonical)

| File | What it defines |
|------|-----------------|
| `site/` (index.html + src/app.ts) | The entire deployed app: CSS, HTML, WebGL shaders, JS logic, brain geometry, scroll-driven narrative, scan service integration — all in one file |

### React app (multi-screen)

| File | What it defines |
|------|-----------------|
| `web/src/index.css` | CSS custom properties, type scale, global resets, animations |
| `web/src/App.tsx` | Frame, header, store switcher, navigation, theme toggle |
| `web/src/components/ui.tsx` | `cx()`, `CopyButton`, `AffectsChip`, `Skeleton`, motion hooks |
| `web/src/components/Stage.tsx` | Dual-layer page viewer with split handle |
| `web/src/components/TribeChart.tsx` | Brain-region activity sparklines |
| `web/src/components/Terminal.tsx` | Agent step replay |
| `web/src/components/Crop.tsx` | Region crop with tone-colored outline |
| `web/src/components/CheckoutModal.tsx` | Whop embedded checkout |
| `web/src/screens/Overview.tsx` | Main report screen |
| `web/src/screens/PageView.tsx` | Side-by-side page view |
| `web/src/screens/Fixes.tsx` | Ranked fixes list |
| `web/src/screens/Runs.tsx` | Agent runs browser |
| `web/src/screens/AgentReady.tsx` | MCP setup + checkout |

### Design docs

| File | Content |
|------|---------|
| `web/design/direction-v2.md` | Design rationale (v2, the React app) |
| `web/design/direction.md` | Original design direction (v1) |
| `web/design/astra-log.md` | GPT-6.3-Astra design session log |
