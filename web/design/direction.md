# Legible — design direction

## 1. Concept: The paired view

**Legible should look like an instrument for inspecting a store, not a dashboard for monitoring a business.** Its signature is a pair of perfectly aligned views of the same page: warm for what we predict about people, cool for what we observed AI shoppers doing. The two views share a position, a selection and, ultimately, a single list of things to change. I would spend the visual boldness on that paired view—the actual store imagery, the synchronized inspection interaction and the juxtaposition of evidence—and keep everything surrounding it exceptionally quiet.

The moment I want a judge to remember is when the presenter moves over a button on the human view, the corresponding button lights up on the AI shopper view, and a fix takes them directly to that same location.

Not a score. Not another analytics dashboard. A way of looking at a store that didn't exist before.

---

## 2. Color system

### Direction

A cool, slate-based working surface in dark mode, with a slightly blue-tinted white canvas in light mode. The dark theme should resemble a well-designed image inspection tool rather than a developer terminal.

Warm and cool are **semantic identities**, not decorative colors. They remain consistent across navigation, evidence, visualizations and selection states.

There is one independent interaction accent: iris.

### Core tokens

These are the nine authored color tokens. Everything else—secondary text, borders, selection fills, hover surfaces—is derived from these using CSS color mixing.

| Token | Dark | Light | Role | Text contrast, dark / light |
|---|---|---|---|---:|
| `canvas` | `#10151D` | `#EFF3F8` | App background | — |
| `surface` | `#1B2330` | `#FFFFFF` | Working surfaces, inspectors, menus | — |
| `ink` | `#F3F6FB` | `#182233` | Headings, body, primary values | 14.6:1 / 14.3:1 |
| `human` | `#FFA37D` | `#A43E12` | Human predictions and human evidence | 8.1:1 / 5.8:1 |
| `shopper` | `#73CDFB` | `#05658C` | AI shopper observations and paths | 8.9:1 / 5.8:1 |
| `success` | `#57D7A4` | `#08754F` | Clicked on successful runs | 8.8:1 / 5.1:1 |
| `failure` | `#FF808E` | `#B52040` | Clicked on failed runs | 6.6:1 / 5.8:1 |
| `mixed` | `#F4CD60` | `#865B00` | Clicked on both kinds of runs | 10.3:1 / 5.4:1 |
| `accent` | `#B6A4FF` | `#5941BA` | Selected navigation, primary actions, focus | 7.3:1 / 6.5:1 |

Contrast ratios are approximate WCAG relative-luminance ratios against the less favorable of the two base backgrounds in each mode. All seven foreground colors clear 4.5:1 on both base backgrounds.

### Derived colors

| Derived token | Composition | Use |
|---|---|---|
| Secondary text | 75% ink, 25% surface | Descriptions, metadata, supporting values |
| Quiet text | 65% ink, 35% surface | Nonessential captions only |
| Divider | 14% ink, 86% surface | Separating adjacent information |
| Hover surface | 6% ink, 94% surface | Interactive row hover |
| Human tint | 9% human, 91% surface | Human badge or evidence background |
| Shopper tint | 9% shopper, 91% surface | AI shopper badge or evidence background |
| Selection tint | 12% accent, 88% surface | Selected fix and run |

Primary buttons use the solid accent with `canvas` as the foreground, not white text in both themes.

### Rules for using color

**Human and AI shopper are identities. Success and failure are outcomes. Do not mix those systems.**

- Human headings, evidence markers and prediction traces are warm.
- AI shopper headings, observed behavior and benchmark graphics are cool.
- Green, red and amber appear principally on click annotations and associated outcome labels.
- Iris tells the user what they can operate or what is currently selected.
- No green success ring dominating the overview. Every store already succeeded on both channels; emphasizing this wastes the most valuable space.

The actual Foveacast image stays unchanged. It is not recolored to match the palette.

On screenshots, overlay colors need protection from unpredictable underlying image colors. Click outlines get a contrasting outer keyline, and their text labels sit on opaque surfaces. The color contrast checks above do not substitute for checking screenshot annotations in situ.

---

## 3. Typography

I'm choosing a type system that is particularly good at reading mixed-case labels, long explanatory text and dense columns of numbers.

### Families

| Family | Exact npm package | Role |
|---|---|---|
| **Source Sans 3 Variable** | `@fontsource-variable/source-sans-3` | Entire interface, headings, values, prose, navigation |
| **IBM Plex Mono** | `@fontsource/ibm-plex-mono` | MCP endpoint, tool names, technical identifiers and URLs in run details |

Source Sans 3 has open forms and a generous x-height without making the application look oversized. It also makes the explanatory language around predictions easy to read on a projector.

I would not add a separate display face. The store screenshots are already expressive. A third type personality competes with them.

### Type scale

| Style | Size | Weight | Line height | Tracking | Use |
|---|---:|---:|---:|---:|---|
| Page title | 36px | 650 | 42px | -0.9px | Overview headline and screen titles |
| Primary value | 32px | 650 | 36px | -0.6px | Important benchmark values |
| Section title | 24px | 650 | 30px | -0.4px | Fix titles, major subsections |
| Pane title | 20px | 650 | 26px | -0.2px | Humans, AI shoppers |
| Lead | 18px | 400 | 26px | 0 | Screen introductions |
| Body | 16px | 400 | 24px | 0 | Recommendations and explanations |
| Control | 15px | 600 | 20px | 0 | Buttons, tabs, row actions |
| Data | 15px | 500 | 22px | 0 | Tables and supporting metrics |
| Annotation | 14px | 450 | 20px | 0 | Evidence, chart captions, legends |
| Technical | 14px | 400 | 21px | 0 | IBM Plex Mono only |
| Compact | 13px | 550 | 18px | +0.1px | Nonessential map and chart labels |

Additional rules:

- Tabular numerals for comparisons, costs and run metrics.
- Proportional numerals in prose.
- No uppercase transformation for headings or metadata.
- No body text below 16px for recommendations.
- Allow technical URLs to wrap in the detail inspector; never truncate the meaningful end of a checkout link without a way to reveal it.
- Predictions and methodology caveats are readable text, not low-contrast legal fine print.

---

## 4. Application architecture and layout

### Decision: five persistent tabs, not one long report

A long report sounds attractive until the user starts scrolling a store page that is itself over 22,000 pixels tall.

There are two distinct kinds of navigation:

1. Moving between questions about the store.
2. Moving through the store itself.

Those must not compete.

I would use a fixed-height app header with five persistent destinations. Each destination has its own URL and remembers its relevant state.

| Tab | Question it answers |
|---|---|
| **Overview** | What happened, and what should I fix first? |
| **Page view** | Where are people predicted to look, and where did AI shoppers click? |
| **Fixes** | What should I change? |
| **Agent runs** | What did the AI shoppers actually do? |
| **Agent-ready** | How can my store provide checkout links to AI shoppers? |

The store switcher is always visible. Switching stores retains the current tab, which is particularly valuable during the demo.

For example, the presenter can switch from GlowUp Fitness to DesignForge Pro while staying in Page view. The audience immediately sees that the viewer works on radically different store lengths.

### App shell at 1440px

```text
┌──────────────────────────────────────────────────────────────────────────────────────────────────────────┐
│                                                                                                          │
│  ◧ Legible     │  GlowUp Fitness       ⌄       Overview    Page view    Fixes    Agent runs    Agent-ready   ◐ │
│                                                ━━━━━━━━                                                  │
└──────────────────────────────────────────────────────────────────────────────────────────────────────────┘

        glowup-fitness.whop.site  ↗

        Page title
        A short explanation of what the owner can do here.

        ┌──────────────────────────────────────────────────────────────────────────────────────────┐
        │                                                                                          │
        │                                  Active workspace                                        │
        │                                                                                          │
        └──────────────────────────────────────────────────────────────────────────────────────────┘
```

The wordmark gets a small custom mark made from two offset page outlines sharing a central edge. The same outline geometry becomes the paired-view inspection brackets.

No sidebar. The section count does not justify sacrificing horizontal space from the most important visual in the product.

### Geometry

| Property | At 1440px |
|---|---:|
| Header height | 72px |
| Main content width | 1296px |
| Outer margins | 72px |
| Grid | 12 columns |
| Column width | 86px |
| Grid gutter | 24px |
| Standard vertical section gap | 32px |
| Related block gap | 16px |
| Standard content padding | 24px |
| Standard control height | 40px |
| Primary action height | 44px |
| Large working surface radius | 12px |
| Control radius | 8px |
| Small badge radius | 5px |

**Spacing scale:** 4, 8, 12, 16, 20, 24, 32, 40, 48, 64px.

At 1920px, the content grows to a maximum width of 1680px. More of the page is visible in the viewer, and the primary data can breathe without stretching paragraphs across the screen.

At 1024px, margins reduce to 24px and grid gaps to 16px. The overview's fix inspector moves below the paired view. The Page view remains genuinely side by side.

The header remains visible across all screens.

---

# Screen 1 — Overview

## The story in the first viewport

The store owner opens Legible and immediately gets:

- Their store.
- The distinction between the two visitors.
- A real visual example of each.
- The first recommendation.
- A direct route to inspect the page.

No welcome carousel. No tutorial. No introductory wall of methodology.

### Wireframe

```text
┌────────────────────────────────────────────────────────────────────────────────────────────────────────┐
│ ◧ Legible    │ GlowUp Fitness   ⌄      Overview     Page view     Fixes     Agent runs     Agent-ready    ◐ │
│                                         ━━━━━━━━                                                       │
└────────────────────────────────────────────────────────────────────────────────────────────────────────┘

       glowup-fitness.whop.site  ↗

       Your store has two kinds of visitors
       Compare predictions for people with AI shopper runs. Start with one ranked list of fixes.

       ┌───────────────────────────────────────────────────────────────┐     ┌───────────────────────────────┐
       │                                                               │     │                               │
       │  ◉ Humans (predicted)           ⌖ AI shoppers                  │     │  Fix this first               │
       │                                                               │     │                               │
       │  Predicted gaze (Foveacast)     Browser clicks                 │     │  [ Humans ]                   │
       │  ┌──────────────────────────┐   ┌──────────────────────────┐  │     │                               │
       │  │                          │   │                          │  │     │  Small Touch Targets          │
       │  │    REAL GAZE IMAGE       │   │    STORE SCREENSHOT      │  │     │                               │
       │  │                          │   │                          │  │     │  Increase the size of the      │
       │  │       ░▒▓▓▒░             │   │    ┌───────────────┐     │  │     │  3 undersized interactive     │
       │  │     ░▒▓████▓▒░           │   │    │    Buy Now    │     │  │     │  elements.                    │
       │  │                          │   │    └───────────────┘     │  │     │                               │
       │  └──────────────────────────┘   └──────────────────────────┘  │     │  Smaller targets can be       │
       │                                                               │     │  harder to tap on mobile.     │
       │  A prediction for an average     8 of 8 runs succeeded         │     │                               │
       │  viewer, not a measurement       2.5 median turns              │     │  Page structure check         │
       │  of your visitors.                                              │     │  3 undersized elements        │
       │                                  Browser        MCP            │     │                               │
       │  2 findings                      51,750         10,821         │     │  [ Review fixes (2)         ] │
       │                                  Mean tokens per run           │     │                               │
       │  View regional predictions       MCP: local server, pre-deploy  │     │  No finding shared by humans  │
       │                                                               │     │  and agents on this page yet. │
       │             [ Compare the page side by side ]                 │     │                               │
       └───────────────────────────────────────────────────────────────┘     └───────────────────────────────┘
```

The wireframes use GlowUp Fitness's supplied data. The image labels and block characters represent actual image placements, not text that would appear in the interface.

### Composition

The paired overview occupies eight grid columns (856px). The top fix occupies four (416px).

The left is one continuous working surface with two panes, not two separate floating cards. A quiet central seam reinforces that these are two readings of the same object.

The right is an editorial recommendation inspector, with stronger typography and no competing chart.

### The important design decision: don't default to two hero-section screenshots

If the only placeable clicks are near the bottom of the page, two previews of the top of the store will make the AI shopper pane look empty.

Instead:

- When there are placeable clicks, both overview previews use the same crop centered on the first placeable click in page order, clamped to the image boundaries.
- The crop includes nearby elements where possible, rather than tightly zooming into the clicked button.
- When there are no placeable clicks, both previews begin at the top of the page.
- The overview's Page view action opens at that same location.
- Entering Page view independently from the main navigation begins at the top, unless a previous position exists.

For GlowUp Fitness, the owner sees the actual purchasing area with both observed click boxes instead of an apparently empty hero.

That single decision makes the overview communicate the difference between the visitors without an explanation.

### Human detail

The regional prediction link expands a full-width section below the main overview.

It is available only when `human.tribe` is non-null and contains usable region data.

I would use **vertically aligned small-multiple line charts**, one per supplied region, with:

- The exact region name.
- A shared time axis using `tribe.seconds`.
- A common vertical scale across the supplied series.
- A reference line at zero.
- A linked time cursor.
- The supplied stimulus and caption, always visible alongside the charts.

No illustration of a brain. No region-to-emotion mapping. No synthetic summary of the signals.

The reduced excerpt contains two region series; the UI renders however many valid series the loaded report actually contains.

---

# Screen 2 — Page view

This is the product's signature screen and should get the most implementation and testing time.

### Wireframe

```text
┌────────────────────────────────────────────────────────────────────────────────────────────────────────┐
│ ◧ Legible    │ GlowUp Fitness   ⌄      Overview     Page view     Fixes     Agent runs     Agent-ready    ◐ │
│                                                      ━━━━━━━━━                                          │
└────────────────────────────────────────────────────────────────────────────────────────────────────────┘

       glowup-fitness.whop.site  ↗

       How each visitor sees your page
       Compare predicted gaze (Foveacast) with where AI shoppers clicked in browser runs.

       ┌───────────────────────────────────────────┬───────────────────────────────────────────┬──────────┐
       │ ◉ Humans (predicted)                      │ ⌖ AI shoppers                              │ Page map │
       │ Predicted gaze (Foveacast)                │ Browser clicks                            │          │
       ├───────────────────────────────────────────┼───────────────────────────────────────────┤          │
       │                                           │                                           │  ┌────┐  │
       │ ┌───────────────────────────────────────┐ │ ┌───────────────────────────────────────┐ │  │    │  │
       │ │                                       │ │ │                                       │ │  │ ── │  │
       │ │          REAL STORE IMAGE             │ │ │          REAL STORE IMAGE             │ │  │    │  │
       │ │             + GAZE                    │ │ │                                       │ │  │    │  │
       │ │                                       │ │ │                                       │ │  ├────┤  │
       │ │    ╭─────────────────────────────╮    │ │ │    ╭─────────────────────────────╮    │ │  │    │  │
       │ │    │                             │    │ │ │    │                             │    │ │  │    │  │
       │ │    │     ░▒▓▓▓▒░                 │    │ │ │    │     ┌─────────────────┐     │    │ │  │ ── │  │
       │ │    │   ░▒▓██████▓▒░              │    │ │ │    │     │     Buy Now     │     │    │ │  │    │  │
       │ │    │     ░▒▓▓▓▒░                 │    │ │ │    │     └─────────────────┘     │    │ │  ├────┤  │
       │ │    ╰─────────────────────────────╯    │ │ │    ╰─────────────────────────────╯    │ │  │    │  │
       │ │                                       │ │ │                                       │ │  │ ●● │  │
       │ │                                       │ │ │                                       │ │  │    │  │
       │ └───────────────────────────────────────┘ │ └───────────────────────────────────────┘ │  └────┘  │
       ├───────────────────────────────────────────┴───────────────────────────────────────────┴──────────┤
       │ A prediction for an average viewer.       □ Successful runs   ◇ Failed runs   ◩ Both              │
       └──────────────────────────────────────────────────────────────────────────────────────────────────┘

       [ Jump to a click  ⌄ ]      [ Show fixes  ⌄ ]                            [ Fit width ] [ Inspect ]
```

The two panes have equal widths, equal vertical geometry and one scroll position.

The page map is functional navigation, not ornament. Detailed behavior is specified in section 5.

### Visual hierarchy

The store content should occupy most of the screen. The top navigation and headline establish context, but disappear into the background visually once inspection begins.

The viewer is a single framed instrument rather than three cards placed next to each other.

At 1440×900, target approximately:

- 592px per image pane.
- 16px separation between image panes.
- An 80px map rail, with a 16px gap before it.
- Approximately 500–560px of visible image height, depending on the contextual controls.
- No need to scroll the outer application while inspecting the images.

The image controls sit outside the screenshots so they never obstruct a CTA.

---

# Screen 3 — Fixes

The fixes screen is a prioritized work list. Not a severity dashboard.

### Wireframe

```text
┌────────────────────────────────────────────────────────────────────────────────────────────────────────┐
│ ◧ Legible    │ GlowUp Fitness   ⌄      Overview     Page view     Fixes     Agent runs     Agent-ready    ◐ │
│                                                                    ━━━━━                                │
└────────────────────────────────────────────────────────────────────────────────────────────────────────┘

       glowup-fitness.whop.site  ↗

       What to fix first
       One ranked list of changes for people and AI shoppers, with the evidence behind each.

       [ All fixes (2) ]     [ Humans ]     [ AI shoppers ]     [ Both ]

       ┌──────────────────────────────────────────────────────────────┬───────────────────────────────────┐
       │                                                              │                                   │
       │  ▍ Small Touch Targets                            [ Humans ] │  Small Touch Targets              │
       │    Increase the size of the 3 undersized                     │                                   │
       │    interactive elements.                                     │  What to change                   │
       │                                                              │  Increase the size of the 3       │
       │    Page structure check                                      │  undersized interactive elements. │
       │                                                              │                                   │
       ├──────────────────────────────────────────────────────────────┤  Where                            │
       │                                                              │  No specific page location was    │
       │    Microcopy Blindness                            [ Humans ] │  recorded for this fix.           │
       │    Label each action with what it does                       │                                   │
       │    and what it's for.                                        │  Why                              │
       │                                                              │  Smaller targets can be harder    │
       │    Predicted gaze (Foveacast)              Section 0         │  to tap on mobile.                │
       │                                                              │                                   │
       ├──────────────────────────────────────────────────────────────┤  Evidence                         │
       │                                                              │                                   │
       │  No finding shared by humans and agents on this page yet.    │  ◉ Humans                         │
       │                                                              │  Page structure check:            │
       │                                                              │  3 undersized interactive         │
       │                                                              │  elements.                        │
       │                                                              │                                   │
       └──────────────────────────────────────────────────────────────┴───────────────────────────────────┘
```

### The interaction

The left side is an ordered, expandable list. The right side is a persistent evidence inspector.

Selecting a row:

- Expands that row just enough to reveal its actionable summary.
- Displays the full reasoning in the inspector.
- Retains the user's place in the list.
- Offers **Show on page** when the report contains a usable location.

This is not a collection of colored severity cards. The ranking itself is the primary indication of importance.

The initial order comes from the report's ranking, respecting priority and preserving the supplied ordering for ties. The UI does not invent its own importance calculation.

### Recommendation structure

Every recommendation has the same information architecture:

1. **What to change** — imperative, specific instruction.
2. **Where** — named section or actual page location when available.
3. **Why** — explanation of the issue.
4. **Evidence** — separated by source and visitor type.

The source prefix is visible even in the collapsed list.

For example, selecting the second supplied GlowUp Fitness finding would show:

> **Microcopy Blindness**  
> Humans
>
> **What to change**  
> Label each action with what it does and what it's for, e.g. the plan name on each buy button.
>
> **Where**  
> Section 0
>
> **Evidence**  
> **Predicted gaze (Foveacast):** Microcopy Blindness  
> `small_elements=1, 3s_mean=0.0346`
>
> **Show on page**

The raw evidence detail is accessible without making internal variable names the primary explanation.

### Two data-integrity decisions

**First:** some `fix` fields are empty. In those cases, the design uses a short, source-backed action extracted from `detail`, rather than rendering an empty recommendation or inventing one.

For the first supplied finding, increasing the size of the undersized elements is directly supported by the detail.

**Second:** I would not repeat the source's claim that 44×44px is a universal WCAG minimum. The interface should describe this as the threshold used by the page structure check, not turn a heuristic finding into an unconditional standards violation.

Similarly, prediction-based detail must not be promoted into a factual assertion about what actual visitors saw.

### Shared findings

The **Both** filter is real and supported, but it displays an empty state for all four supplied stores.

The exact supplied `no_shared_text` appears below the list when `shared_count` is zero. It is not hidden behind the filter.

One ranked list does not imply one finding shared by both audiences.

---

# Screen 4 — Agent runs

This screen should make the actual benchmark result obvious: both methods completed the tasks, but their resource requirements differed.

### Wireframe

```text
┌────────────────────────────────────────────────────────────────────────────────────────────────────────┐
│ ◧ Legible    │ GlowUp Fitness   ⌄      Overview     Page view     Fixes     Agent runs     Agent-ready    ◐ │
│                                                                              ━━━━━━━━━━                  │
└────────────────────────────────────────────────────────────────────────────────────────────────────────┘

       glowup-fitness.whop.site  ↗

       How AI shoppers reached checkout
       Compare browser and MCP runs, then inspect the steps behind each result.

       GlowUp Fitness                                                    claude-sonnet-5-5
                                                                         MCP: local server, pre-deploy

       ┌────────────────────────────┬────────────────────────────────────┬───────────────────────────────────┐
       │                            │ Browser                            │ MCP                               │
       │                            │                                    │ local server, pre-deploy          │
       ├────────────────────────────┼────────────────────────────────────┼───────────────────────────────────┤
       │ Median turns               │ 3.5        ━━━━━━━━━━━━━━━━━       │ 2.0        ━━━━━━━━━              │
       │ Mean tokens per run        │ 51,750     ━━━━━━━━━━━━━━━━━       │ 10,821     ━━━━                   │
       │ Median time                │ 11.85s     ━━━━━━━━━━━━━━━━━       │ 6.36s      ━━━━━━━━━              │
       │ Total cost                 │ $0.1082    ━━━━━━━━━━━━━━━━━       │ $0.0487    ━━━━━━━━               │
       │ Successful runs            │ 4 of 4                             │ 4 of 4                            │
       └────────────────────────────┴────────────────────────────────────┴───────────────────────────────────┘

       Run history                                    [ All channels ⌄ ]     [ All tasks ⌄ ]

       ┌─────────────────────────────────────────────┬─────────────────────────────────────────────────────┐
       │                                             │                                                     │
       │ ▍ Cheapest program              Browser     │  Cheapest program                         Browser   │
       │   3 turns                39,028 tokens      │                                                     │
       │                                             │  "I'm new to working out and want the cheapest     │
       │   Cheapest program              MCP         │   GlowUp Fitness program. Get me its checkout link."│
       │   2 turns                10,727 tokens      │                                                     │
       │                                             │  Successful          11.31s        39,028 tokens    │
       │   Remaining runs from the loaded report     │                                                     │
       │                                             │  1  Open page                                       │
       │                                             │     browser_navigate                                │
       │                                             │     https://glowup-fitness.whop.site/               │
       │                                             │                                                     │
       │                                             │  2  Read page                                       │
       │                                             │     browser_snapshot                                │
       │                                             │     https://glowup-fitness.whop.site/               │
       │                                             │                                                     │
       │                                             │  3  Open page                                       │
       │                                             │     browser_navigate                                │
       │                                             │     Checkout URL from the recorded step             │
       └─────────────────────────────────────────────┴─────────────────────────────────────────────────────┘
```

The wireframe abbreviates long URLs and omits unprovided run records; the implementation renders the actual values from the full report, never explanatory placeholder rows.

### Chart design

The benchmark is a table with embedded comparison bars.

Each metric uses its own honest zero-based scale comparing the two channels within that row. Browser is neutral; MCP uses the cool AI shopper hue.

There is no circular success gauge. Successful runs occupy the final row, with both counts shown.

This composition puts the resources consumed at the center of the story.

### Benchmark scope

The default scope is always the selected store.

An expandable **Across all stores** comparison uses `index.json → bench.overall` and is clearly separated from the current-store benchmark.

| Metric | Browser | MCP — local server, pre-deploy |
|---|---:|---:|
| Median turns | 4.5 | 2.0 |
| Mean tokens per run | 78,862 | 11,785 |
| Median time | 14.25s | 6.0s |
| Total cost | $1.0189 | $0.3075 |
| Successful runs | 22 of 22 | 22 of 22 |

I would not manufacture percentage improvements or estimated savings. The side-by-side numbers already make the result compelling.

The model is identified using the recorded model string. A **Benchmark details** disclosure provides the relevant channel provenance and benchmark limitations from the index.

The report's friction measures are not featured. The benchmark notes make clear why those values are difficult to interpret.

### Run inspector

Each run includes:

- Task name and exact prompt.
- Channel, with the MCP benchmark label where applicable.
- Recorded outcome.
- Turns, tokens, time and cost.
- Returned checkout link, where present.
- Ordered steps.

Each step includes its recorded number, label, tool, clicked text when recorded, and URL after the step when recorded.

A step without clicked text must not acquire a fabricated click. A successful direct navigation is still a successful navigation.

This is particularly important because CodeMentor Elite's runs would otherwise appear to be missing behavior.

---

# Screen 5 — Agent-ready

This is the point at which the product shifts from inspection to setup.

### Wireframe

```text
┌────────────────────────────────────────────────────────────────────────────────────────────────────────┐
│ ◧ Legible    │ GlowUp Fitness   ⌄      Overview     Page view     Fixes     Agent runs     Agent-ready    ◐ │
│                                                                                             ━━━━━━━━━━━  │
└────────────────────────────────────────────────────────────────────────────────────────────────────────┘

       glowup-fitness.whop.site  ↗

       Make your store agent-ready
       Give AI shoppers a way to find your products and get checkout links. They never pay.

       ┌──────────────────────────────────────────────────────────────┐     ┌────────────────────────────────┐
       │                                                              │     │                                │
       │  Your store's MCP URL                                        │     │  Get Legible                   │
       │                                                              │     │                                │
       │  Use this endpoint with an MCP-compatible AI shopper.         │     │  $19 / month                   │
       │                                                              │     │                                │
       │  ┌────────────────────────────────────────────────────────┐  │     │  [ Get Legible, $19/mo      ] │
       │  │ https://legibleperi.netlify.app/mcp/                   │  │     │                                │
       │  │ glowup-fitness.whop.site                     [ Copy ] │  │     │  Checkout with Whop            │
       │  └────────────────────────────────────────────────────────┘  │     │                                │
       │                                                              │     └────────────────────────────────┘
       └──────────────────────────────────────────────────────────────┘

       Checkout links AI shoppers received
       Returned by create_checkout_link in the benchmark.
       MCP: local server, pre-deploy

       ┌──────────────────────────────────────────────────────────────────────────────────────────────────┐
       │                                                                                                  │
       │  Cheapest program                                                           2 of 2 runs succeeded │
       │  https://whop.com/checkout/plan_sB4o2dIUETeHb                              [ Copy ]   [ Open ]   │
       │  Show task prompt                                                                                │
       │                                                                                                  │
       ├──────────────────────────────────────────────────────────────────────────────────────────────────┤
       │                                                                                                  │
       │  Progressive program                                                        2 of 2 runs succeeded │
       │  https://whop.com/checkout/plan_bR5Q7boMUp7Ob                              [ Copy ]   [ Open ]   │
       │  Show task prompt                                                                                │
       │                                                                                                  │
       └──────────────────────────────────────────────────────────────────────────────────────────────────┘
```

### Why this composition

The primary object on the page is **the store owner's own MCP URL**.

The product's subscription is a separate, modest purchase panel. It should never look as though purchasing Legible is one of the benchmark shopper actions.

The deployed endpoint and the local benchmark results are explicitly distinguished. The page must not suggest that the recorded benchmark verified the deployed Netlify endpoint.

### Checkout behavior

The subscription action opens a centered Whop checkout modal.

```text
                     ┌────────────────────────────────────────────┐
                     │  Get Legible                            ×   │
                     │  $19 / month                               │
                     │                                            │
                     │  ┌──────────────────────────────────────┐  │
                     │  │                                      │  │
                     │  │          Whop Elements               │  │
                     │  │          CheckoutElement             │  │
                     │  │                                      │  │
                     │  └──────────────────────────────────────┘  │
                     │                                            │
                     │  Open checkout on Whop                     │
                     └────────────────────────────────────────────┘
```

- Use the supplied `WhopElements`, `Checkout` and `CheckoutElement` integration.
- Initialize Whop once rather than reloading it on every render.
- Use `legible.plan_id` as the public checkout plan.
- Render the actual price from `legible.price`, formatted for the requested compact purchase button.
- Match the embedded appearance to the active theme, using the specified dark appearance for dark mode.
- Keep the external checkout fallback available during loading and failure.
- Support Escape, keyboard focus containment and focus restoration.
- Never place a secret in the frontend.

The fallback resolves to the supplied:

https://whop.com/checkout/plan_HMWGCXGFB4syP

---

## 5. The paired page viewer — detailed interaction design

This is where I would invest the greatest share of engineering effort.

### 5.1 One physical scroll container

The most important implementation decision:

**Do not build two scrollable image panes and synchronize their scroll events.**

That approach produces drift, feedback loops, trackpad jitter and unpleasant behavior during resizing.

Instead, there is one vertically scrolling comparison document. Inside it, the two image columns share the same coordinate system.

```text
                  ONE SCROLLING DOCUMENT

            Human column             AI shopper column
          ┌──────────────────┬──────────────────────────┐
          │                  │                          │
          │                  │                          │
          │──────────────────│──────────────────────────│  Same source Y
 viewport │                  │                          │
          │                  │                          │
          │──────────────────│──────────────────────────│  Same source Y
          │                  │                          │
          │                  │                          │
          │                  │                          │
          └──────────────────┴──────────────────────────┘
                                      │
                              One shared page map
```

Both columns always have identical image content widths.

For a given rendered image width:

- `scale = renderedWidth / images.width`
- Rendered height is `images.height × scale`.
- Every section and click bounding box is transformed using that exact scale.
- The source-page scroll coordinate is the shared scroll offset divided by the scale.

All calculations originate from the report's original image dimensions. Positions are not percentages of the browser viewport.

The image, hover, click, selection and fix layers therefore inhabit the same source coordinate system.

### 5.2 The paired section highlight

When the pointer enters either pane, its location is converted back into the screenshot's original coordinates.

A section is highlighted in both panes at precisely the same source bounding box.

The highlight consists of:

- A thin warm outline on the human side.
- A thin cool outline on the AI shopper side.
- Short corner brackets, derived from the Legible mark.
- A restrained translucent fill.
- The section's name in a shared inspection strip.

```text
       Humans                                 AI shoppers

       ┌─                                  ─┐ ┌─                                  ─┐
       │                                     │ │                                     │
          Same section, original gaze image       Same section, original screenshot
       │                                     │ │                                     │
       └─                                  ─┘ └─                                  ─┘

                    Train with a plan built for your week.
```

The viewer should not dim the rest of the page dramatically. The user needs the surrounding context to understand where the element lives.

#### Handling overlapping sections

The supplied section data contains overlapping parent and child boxes. A naïve first-match implementation would select a large container almost everywhere.

Selection therefore uses:

1. Find all section boxes containing the pointer.
2. Prefer the smallest relevant containing section.
3. Resolve equivalent candidates consistently using source order.
4. Allow the broader parent section to be selected through the section navigator.

A section index is never assumed to be the same as its array position.

A hovered section is a geometry-based selection, not an assessment of how well that section performs.

### 5.3 Click annotations

AI shopper click boxes must remain visible even when the screenshot has a complicated background.

| Run outcome for that element | Visual treatment | Legend |
|---|---|---|
| Successful runs only | Green solid outline, check marker | Successful runs |
| Failed runs only | Red dashed outline, cross marker | Failed runs |
| Both | Amber double-corner outline, split marker | Both |

The markers and line styles make the distinction available without relying on color alone.

A click annotation can be selected:

```text
┌─────────────────────────────────────────┐
│ Buy Now                                 │
│                                         │
│ Observed in 2 runs                      │
│ 2 clicks on successful runs             │
│ 0 clicks on failed runs                 │
│                                         │
│ [ View matching runs ]                  │
└─────────────────────────────────────────┘
```

Those values come from the supplied click record.

The count of runs derives from the recorded run IDs, while click counts come from the click fields. The two are not assumed to be equal.

**View matching runs** takes the user to Agent runs with the relevant run IDs selected.

This is an important evidence chain:

**Page element → observed clicks → actual run → recorded steps.**

And the wording deliberately avoids suggesting that a click caused a successful or failed outcome.

### 5.4 The page map

I would use a **section map**, not simply a tiny copy of the screenshot.

A scaled-down screenshot of DesignForge Pro constrained by the viewer height would become too narrow to interpret reliably. A section map remains usable regardless of aspect ratio.

```text
                 Page map

                   Top
                ┌─────────┐
                │ ─────── │  Section boundary
                │         │
                │    ●    │  Placeable click
                │         │
                │ ▪       │  Located fix
                │ ┌─────┐ │
                │ │     │ │  Current viewport
                │ └─────┘ │
                │         │
                │ ─────── │
                │    ●    │
                │         │
                │ ▪       │
                │         │
                └─────────┘
                 Bottom
```

The full height of the rail represents the full page.

Its visual layers are:

- Quiet section boundaries calculated from the real bounding boxes.
- Click markers in the outcome colors.
- Located fix markers in iris.
- A draggable viewport window.
- A keyboard-accessible section navigator.

No invented page progress or arbitrary subdivisions.

#### Map interactions

- Click anywhere to center the view at that source-page position.
- Drag the viewport window to scrub continuously.
- Hover over a marker to see its real name.
- Select a click marker to jump to and inspect it.
- Select a fix marker to jump to the corresponding fix location.
- Use Home, End, Page Up and Page Down for familiar keyboard navigation.
- Use the section menu to jump to named report sections.

For very short viewport windows on long pages, keep the drawn window proportional but provide a larger invisible drag target.

Overlapping markers are grouped spatially, exposing the actual underlying records when selected. The map never fabricates an extra section or finding.

### 5.5 What happens when a user clicks a fix

Suppose the user is viewing the supplied Microcopy Blindness finding.

1. They select **Show on page**.
2. The Page view tab opens.
3. The shared scroll container moves to the supplied `bbox`, with room for surrounding page context.
4. Both panes show the location.
5. A persistent iris selection outline identifies the fix independently of either audience color.
6. A compact inspection bar shows the fix title, audience badge and **Back to fixes**.
7. Hover can still inspect other sections without destroying the selected fix.

The selected fix remains pinned until dismissed or replaced.

If there is no bounding box but there is a uniquely resolvable section reference, the interface may navigate to that section and label it as a section-level location.

If there is neither, the inspector says:

> No specific page location was recorded for this fix.

There is no disabled-looking fake location button, and no attempt to guess coordinates from a recommendation title.

### 5.6 Making DesignForge Pro practical

The 22,817px source height is not just a navigation issue. It is also an image-decoding and memory issue.

I would implement the viewer in two stages.

#### Correct baseline

- Two scaled image layers using their known intrinsic dimensions.
- Shared scroll geometry.
- Only the currently selected store's full-resolution assets loaded.
- Layers reserved at their correct aspect ratio before loading completes.
- No duplicate full-size canvas copies.
- Click and section overlays rendered only near the visible source range.

#### Production optimization

At build time, generate matched image strips from the existing screenshot and gaze assets for very tall pages.

This is a static asset transformation, not a backend.

The viewer then:

- Loads strips near the current viewport.
- Keeps the neighboring strips ready.
- Preserves the full document's geometry through known dimensions.
- Releases distant decoded strips.
- Uses matching source boundaries for the human and AI shopper sides.
- Retains whole-image fallback if the generated assets are unavailable.

This avoids keeping multiple enormous decoded images and their canvas copies alive on a demo laptop.

The map, selection and source coordinates are independent of whether an image is delivered in one piece or many.

### 5.7 Zoom

Default: **Fit width**.

**Inspect** enables a larger shared image scale for inspecting small text and partially visible buttons.

Both panes retain the same source anchor during this transition. Horizontal panning, when required, is also shared.

Changing the window size preserves the current source-page location rather than throwing the user back to the beginning.

### 5.8 The four real viewer states

| Store | Human pane | AI shopper pane |
|---|---|---|
| GlowUp Fitness | Actual predicted gaze image, regional predictions available separately | Both recorded Buy Now locations annotated green |
| CodeMentor Elite | Actual predicted gaze image | Unmodified screenshot with the direct-navigation explanation |
| CryptoVault Signals | Actual predicted gaze image | Unmodified screenshot with the missing-position explanation |
| DesignForge Pro | Actual predicted gaze image with long-page navigation | The three recorded click locations and their supplied outcomes |

CodeMentor and CryptoVault must look intentionally different. A lack of saved coordinates is not the same thing as a lack of clicking.

---

## 6. Exact interface copy

### Screen headlines and subheads

| Screen | Headline | Subhead |
|---|---|---|
| Overview | **Your store has two kinds of visitors** | Compare predictions for people with AI shopper runs. Start with one ranked list of fixes. |
| Page view | **How each visitor sees your page** | Compare predicted gaze (Foveacast) with where AI shoppers clicked in browser runs. |
| Fixes | **What to fix first** | One ranked list of changes for people and AI shoppers, with the evidence behind each. |
| Agent runs | **How AI shoppers reached checkout** | Compare browser and MCP runs, then inspect the steps behind each result. |
| Agent-ready | **Make your store agent-ready** | Give AI shoppers a way to find your products and get checkout links. They never pay. |

### Core visitor labels

**Human pane**

> Humans (predicted)

> Predicted gaze (Foveacast)

> A prediction for an average viewer, not a measurement of your visitors.

When the report supplies a gaze window, it can be displayed as a separate data label, for example:

> Prediction window: 3s

**AI shopper pane**

> AI shoppers

> Browser clicks

> Boxes show where AI shoppers clicked. Colors indicate whether the runs succeeded or failed.

**MCP explanation**

> MCP lets AI shoppers request product information and checkout links from your store.

> AI shoppers never pay. They receive checkout links only.

### Regional predictions

The disclosure heading is:

> Predicted brain-region activity

The supporting text uses the supplied values, not a shortened interpretation:

> **Stimulus:** video only: full-page screenshot panned along the scroll log, silent audio, no text

> Predicted activity of these cortical regions for an average viewer over the scroll (TRIBE v2, z-scored over this scroll, 0 = its average). A model prediction, not a brain measurement.

The `human.tribe.stimulus` and `human.tribe.caption` values are rendered from the report whenever these charts appear.

The region names also come directly from the report, including the supplied:

- fronto-parietal (FEF, IPS, TPJ)
- visual cortex (V1-V4, MT)

No replacement names, interpretation labels or psychological commentary.

### Evidence vocabulary

| Source | Visible prefix | Explanatory copy |
|---|---|---|
| Structural rule | **Page structure check:** | A rule about the page, not a measurement of people. |
| Human model | **Predicted gaze (Foveacast):** | A model prediction for an average viewer. |
| Agent behavior | **Observed in {N} runs:** | What AI shoppers did in the recorded runs. |

For a single recorded run, use the grammatically correct singular.

Where an evidence string already includes the production method, normalize its presentation without duplicating the prefix. Preserve the actual evidence and numeric values.

I would not surface the supplied gaze caption verbatim because it contains wording excluded by the brief. The approved prediction copy above replaces it.

### Empty states

These states complete the interface. None should appear as an empty bordered box with an unexplained dash.

| Condition | Exact copy |
|---|---|
| No human scan | **No human prediction is available for this store.** |
| No usable gaze image | **Predicted gaze (Foveacast) is unavailable for this page.** |
| No TRIBE data | **No regional prediction is available for this store.** |
| No placeable clicks and no click steps | **AI shoppers didn’t click on this page.** |
| CodeMentor direct-navigation explanation | **They read the page and opened the plan page directly.** |
| Click steps exist, no positions saved | **AI shoppers clicked, but the page positions weren’t saved.** |
| Supporting action for missing positions | **View the recorded steps** |
| No shared finding | **No finding shared by humans and agents on this page yet.** |
| No findings at all | **No fixes were reported for this store.** |
| No findings for an audience filter | **No fixes were reported for this visitor type.** |
| No location for a fix | **No specific page location was recorded for this fix.** |
| No section data | **Section highlighting isn’t available for this page.** |
| No runs | **No AI shopper runs were recorded for this store.** |
| No runs after filtering | **No runs match these filters.** |
| No benchmark comparison | **A channel comparison isn’t available for this store.** |
| No steps in a run | **No steps were saved for this run.** |
| No checkout link returned | **No checkout link was recorded for this run.** |
| No benchmark checkout links | **No MCP checkout links were recorded for this store.** |
| No MCP endpoint | **An MCP URL isn’t available for this store.** |
| No indexed stores | **No store reports are available.** |

The shared-finding text is sourced from `no_shared_text`, rather than hardcoded independently in several places.

The direct-navigation explanation is used only when supported by the recorded steps. The generic no-click state does not assume why the agent avoided clicking.

### Loading and error states

| Block | Loading | Error |
|---|---|---|
| Store index | Loading stores… | We couldn’t load the store list. |
| Report | Loading this store’s report… | We couldn’t load this store’s report. |
| Human preview | Loading predicted gaze (Foveacast)… | The prediction image couldn’t be loaded. |
| Screenshot | Loading the store page… | The store screenshot couldn’t be loaded. |
| Fixes | Loading fixes… | We couldn’t load the fixes. |
| Runs | Loading agent runs… | We couldn’t load the recorded runs. |
| Checkout links | Loading checkout links… | We couldn’t load the checkout links. |
| Whop modal | Loading Whop checkout… | Checkout couldn’t be loaded here. Open it on Whop instead. |

Images reserve their actual geometry during loading. Text blocks use quiet, static skeleton shapes without invented figures or simulated results.

A failed gaze image does not prevent reviewing AI shopper clicks. A failed screenshot does not prevent reading fixes or runs.

Where appropriate, errors offer **Try again**.

### Action labels

- Compare the page side by side
- Review fixes
- Show on page
- Back to fixes
- Jump to a click
- View matching runs
- View regional predictions
- Benchmark details
- Copy MCP URL
- Copy checkout link
- Copied
- Get Legible, $19/mo
- Open checkout on Whop

No vague “Explore insights,” “Unlock potential,” or “Optimize now” language.

---

## 7. Motion specification

Motion should communicate either **correspondence, position or state change**.

Nothing moves merely because a screen has loaded.

| Interaction | Trigger | Motion | Timing | Easing |
|---|---|---|---:|---|
| Active navigation | Select another tab | Underline moves to selected destination | 160ms | `cubic-bezier(.2,.8,.2,1)` |
| Metric introduction | First report render for a store | Final numeral glyphs settle vertically into their slots | 320ms | `cubic-bezier(.2,.75,.25,1)` |
| Linked section hover | Enter another section | Both outlines and fills appear together | 90ms | Ease-out |
| Section exit | Leave the section | Highlight clears | 100ms | Ease-out |
| Click selection | Select annotated element | Outline strengthens, inspector appears | 120ms | Ease-out |
| Fix expansion | Select a different fix | Row expands to its natural content height | 180ms | `cubic-bezier(.2,0,0,1)` |
| Inspector content | Change selected fix or run | Short opacity transition | 100ms | Ease-out |
| Jump to nearby location | Choose a fix, click or section | Shared document scrolls to source coordinates | 240ms | `cubic-bezier(.2,.8,.2,1)` |
| Jump across a long page | Select a distant map position | Reposition directly; briefly emphasize destination outline | 160ms | Ease-out |
| Map scrubbing | Drag viewport window | Immediate, pointer-linked update | No easing | Direct manipulation |
| Benchmark disclosure | Expand details | Reveal relevant content | 160ms | Ease-out |
| Copy feedback | Copy succeeds | Button label changes to Copied | 120ms | Ease-out |
| Checkout modal | Open purchase panel | Backdrop appears, panel scales from 98% | 160ms | `cubic-bezier(.2,.8,.2,1)` |

### Two important refinements

**The linked highlights never travel across the screen.** They change position immediately, then gain opacity. An animated box sliding from one page element to another would briefly imply that intervening content was selected.

**The numeric count-up uses the final data glyphs.** It has the visual cadence of a short odometer settling into place, but it does not display fabricated intermediate performance figures. The accessible text is the final JSON-backed value from the first render.

It plays once per store report load, not every time a tab is revisited.

### Reduced motion

With `prefers-reduced-motion: reduce`:

- Numbers are immediately final.
- Scroll jumps are immediate.
- Selection indicators change without movement.
- Expandable content opens without height animation.
- The modal opens without scaling.
- Map interaction remains direct.

Keyboard focus remains visible in both modes. The interaction does not rely on animation to explain what changed.

---

## 8. Data and scientific integrity

I would make these explicit acceptance criteria for the implementation, rather than relying on individual components to get the language right.

### What the frontend is allowed to derive

- A formatted display name from a task identifier.
- An audience filter count from the loaded findings.
- A click's placement from its bounding box.
- Matching runs from supplied run IDs.
- A date or time display from recorded timestamps.
- Currency and numeric formatting.
- The compact subscription price from the provided Legible price.
- The navigation state and visual geometry of the report.

### What it must not derive

- A score for people.
- An overall visitor score.
- A shared finding from apparently similar but independently reported issues.
- A behavioral explanation that is not present in the evidence.
- An emotional interpretation of any cortical prediction.
- A missing click position from nearby DOM or section data.
- Revenue impact, conversion uplift or estimated business savings.
- A successful deployed-endpoint result from a pre-deployment benchmark.
- Agent-generated payment activity from an ordinary checkout link.

### Presentation constraints

- `agent.summary.agent_score` is never surfaced.
- No absent regional series are manufactured for visual consistency.
- No click dots are fabricated to fill an otherwise empty map.
- Human scan data is never described as recorded visitor behavior.
- The source's `tribe_status` is not rendered as a claim about measured brain activity.
- If the internal model must be referenced, it is called **the open model**.
- Claude is described through the actual recorded runs.
- Every visible MCP benchmark comparison carries the supplied **local server, pre-deploy** qualification.

I would also ensure a store change clears store-specific selections before the newly fetched report becomes interactive. A slow network response must never leave GlowUp Fitness evidence visible under a DesignForge Pro heading.

---

## 9. Self-review and revisions

I reviewed this direction against the brief as if it were an initial design critique. These are the changes I would make to keep the result from drifting into a generic dashboard.

| Initial instinct | Problem | Revised decision |
|---|---|---|
| Three equal overview cards | Looks like a standard analytics template; hides the main story | One connected two-pane visual and a structurally different recommendation inspector |
| A large successful-runs percentage | All stores succeed, so the largest number would communicate the least useful distinction | Show run counts quietly; give tokens, time and cost meaningful space |
| Green as the main accent | Conflicts with the click outcome semantics and resembles a generic AI tool | Iris for interaction, green only for successful outcomes |
| Open both previews at the top | GlowUp's observed clicks would be invisible in the overview | Use a shared, real click-centered crop where possible |
| Two synchronized scrollbars | Allows alignment drift and creates interaction friction | One scrolling document with two columns |
| A tiny screenshot minimap | Unreadable on the longest store | A proportional section map with real event and fix locations |
| Brain illustration and large activity graphic | Competes with the product story and invites overinterpretation | Optional named-region small multiples with the full supplied stimulus and caption |
| One floating card per fix | Turns a short work list into an unnecessarily long page | Ordered master-detail list with one persistent evidence inspector |
| A highlighted Both category | Sets an expectation the present data cannot fulfill | Capable of showing shared findings, with the exact empty state plainly visible |
| Animated count from zero | Briefly displays values that are not report results | Short final-glyph settling animation |
| Animated scroll across the entire DesignForge page | Becomes a spectacle rather than useful navigation | Immediate distant relocation with a short destination emphasis |
| A large upgrade banner | Makes the report look like a sales funnel | The store's own MCP URL leads; subscription is a distinct secondary panel |

### Against the explicit visual avoid list

- **No cream, terracotta or serif editorial styling.**
- **No near-black and neon-green identity.**
- **No identical cards with identical shadows.** Working surfaces have different structures appropriate to their task.
- **No gradient washes.** The supplied imagery provides the color and texture.
- **No letter-spaced uppercase eyebrows.**
- **No decorative sequences of numbered features.** Only actual ordered steps and source-backed rankings.
- **No monospace blanket treatment.** It is reserved for genuine technical content.
- **No decorative arrows everywhere.** External navigation and functional controls have icons where useful.
- **No accented word in a headline.**
- **No universal entrance animation.**
- **No pseudo-scientific visual theatrics.**

---

## 10. How I would demonstrate it to the judges

I would build the opening of the demo around three interactions.

### First: open GlowUp Fitness

The audience sees the two matching store previews and the top recommendation at once.

> “Your store now has two kinds of visitors. Legible shows what we predict for people, what AI shoppers actually did, and what to change first.”

### Second: open Page view

Hover the paired purchasing area. Select one of the green click boxes. Open its matching runs.

> “These are the same page coordinates. On the left is predicted gaze (Foveacast). On the right are actual browser clicks. We can follow a click all the way back to the recorded run.”

### Third: switch to DesignForge Pro

Stay in Page view. Use the page map to jump across the exceptionally tall store, then open a located fix.

> “The same inspection works on a much longer page. Every finding with a location can take you back to its evidence.”

Then show the benchmark comparison and the store-specific MCP setup.

That sequence demonstrates the distinctive interface, the care taken with evidence, the breadth of the data and the practical next action without requiring a conceptual explanation of the entire architecture.

---

**My recommendation is to commit to this direction.** The product's strongest asset is not its collection of metrics; it's that it can put two genuinely different kinds of evidence into the same spatial frame and turn them into one practical work list. Every major layout and interaction decision should protect that idea.