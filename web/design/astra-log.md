

---

## 1. Design direction

_2026-12-12 08:40 UTC, model `gpt-6.3-astra`, reasoning effort high_

### Prompt

````
# Design brief: Legible store report (web app)

## The product
Legible is "Lighthouse for agentic commerce". A store on Whop (creators selling memberships, courses, software, signals groups) now has two kinds of visitors: people, and AI shoppers (agents like Claude that shop on a person's behalf). Legible shows the store owner how each kind of visitor sees their page, and gives them ONE ranked list of fixes for both.

The UI must tell this story in about 10 seconds:
"Your store has two kinds of visitors now: people and AI shoppers. Here's how each sees your page, and one ranked list of fixes for both."

Audience: a Whop store owner (small creator team, no designer, not technical). Secondary audience: hackathon judges watching a 3-minute demo video and a live demo on a 1440px laptop and a projector.

## Screens (one app, a store switcher across 4 stores)
1. Store overview: the store URL, then tiles for AI shoppers (success, median turns, tokens; browser vs MCP), "Humans (predicted)" (what we predicted for people: predicted gaze, and brain-region activity only where real), and the top fix.
2. Side-by-side ("How each visitor sees your page"): the full-page screenshot twice. Human side shows the predicted-gaze heatmap (an image we already have: the screenshot with a heatmap blended in). AI-shopper side shows where agents clicked (green box = clicked on successful runs, red = on failed runs, amber = both). Both sides line up by page section; hovering a section highlights it on both sides. Pages are tall (1,827px to 22,817px at 1280px width), so this needs a synchronized scroll/minimap design, not two giant images.
3. Fixes: ranked list, each with an "affects Humans / AI shoppers / Both" badge and per-side evidence. Must feel actionable (what to change, where on the page, why). Clicking a fix that has a page location should show it on the page.
4. Agent runs, browser vs MCP: a clean comparison of turns, tokens, time and cost, plus a drill-down into one run's steps (each step: tool, clicked text, URL after).
5. "Make your store agent-ready": the store's own MCP URL with a copy button; the checkout links AI shoppers got from that store's MCP (via its `create_checkout_link` tool) in the benchmark; and a "Get Legible, $19/mo" button that opens Whop's embedded checkout (Whop Elements `<Checkout plan>` + `<CheckoutElement/>`) in a modal/panel, with the plain link https://whop.com/checkout/plan_HMWGCXGFB4syP as fallback.

## Real data (excerpt of web/public/data/glowup-fitness/report.json; the app loads /data/index.json and /data/<slug>/report.json)
```json
{
 "schema": "legible-web/1",
 "store": {
  "slug": "glowup-fitness",
  "name": "GlowUp Fitness",
  "url": "https://glowup-fitness.whop.site/",
  "host": "glowup-fitness.whop.site",
  "mcp_url": "https://legibleperi.netlify.app/mcp/glowup-fitness.whop.site"
 },
 "images": {
  "screenshot": "screenshot.jpg",
  "width": 1280,
  "height": 2041,
  "gaze": "gaze.jpg",
  "gaze_window": "3s"
 },
 "sections": [
  {
   "idx": 0,
   "name": "Section 0",
   "bbox": {
    "x": 0,
    "y": 0,
    "w": 1280,
    "h": 81
   }
  },
  {
   "idx": 1,
   "name": "top",
   "bbox": {
    "x": 64,
    "y": 81,
    "w": 1152,
    "h": 790.640625
   }
  },
  {
   "idx": 2,
   "name": "Section 2",
   "bbox": {
    "x": 0,
    "y": 81,
    "w": 1280,
    "h": 1874.828125
   }
  },
  {
   "idx": 3,
   "name": "Train with a plan built for your week.",
   "bbox": {
    "x": 104,
    "y": 234.90625,
    "w": 516.28125,
    "h": 434.8125
   }
  }
 ],
 "human": {
  "has_scan": true,
  "scanned_at": "2026-12-12T07:49:08.590742+00:00",
  "gaze_caption": "Predicted gaze (Foveacast), not eye-tracking",
  "tribe": {
   "seconds": [
    5.0,
    6.0,
    7.0,
    8.0,
    9.0,
    10.0,
    11.0,
    12.0,
    13.0,
    14.0,
    15.0,
    16.0,
    17.0
   ],
   "regions": [
    {
     "name": "fronto-parietal (FEF, IPS, TPJ)",
     "values": [
      0.6241,
      0.3357,
      -0.0906,
      -0.451,
      -0.6079,
      -0.5499,
      -0.3689,
      -0.1803,
      -0.041,
      0.0791,
      0.239,
      0.4344,
      0.5772
     ]
    },
    {
     "name": "visual cortex (V1-V4, MT)",
     "values": [
      1.2958,
      1.142,
      0.879,
      0.5789,
      0.3112,
      0.1143,
      -0.0187,
      -0.1352,
      -0.2982,
      -0.5453,
      -0.8546,
      -1.146,
      -1.3232
     ]
    }
   ],
   "stimulus": "video only: full-page screenshot panned along the scroll log, silent audio, no text",
   "caption": "Predicted activity of these cortical regions for an average viewer over the scroll (TRIBE v2, z-scored over this scroll, 0 = its average). A model prediction, not a brain measurement."
  },
  "tribe_status": "real",
  "n_findings": 2
 },
 "agent": {
  "summary": {
   "succeeded": 8,
   "runs": 8,
   "median_turns": 2.5,
   "agent_score": 100.0,
   "agent_score_from": "mcp:claude-sonnet-5-5"
  },
  "clicks": [
   {
    "text": "Buy Now",
    "bbox": {
     "x": 145,
     "y": 1746.83,
     "w": 442,
     "h": 56
    },
    "n_clicks": 2,
    "on_success": 2,
    "on_failure": 0,
    "outcome": "success",
    "section_idx": 7,
    "runs": [
     "glowup-fitness/cheapest-program:browser:claude-sonnet-5-5:r0",
     "glowup-fitness/cheapest-program:browser:claude-sonnet-5-5:r1"
    ]
   },
   {
    "text": "Buy Now",
    "bbox": {
     "x": 692,
     "y": 1747.83,
     "w": 444,
     "h": 56
    },
    "n_clicks": 2,
    "on_success": 2,
    "on_failure": 0,
    "outcome": "success",
    "section_idx": 8,
    "runs": [
     "glowup-fitness/progressive-program:browser:claude-sonnet-5-5:r0",
     "glowup-fitness/progressive-program:browser:claude-sonnet-5-5:r1"
    ]
   }
  ],
  "click_steps": 1,
  "runs": [
   {
    "id": "glowup-fitness/cheapest-program:browser:claude-sonnet-5-5:r0",
    "task_id": "glowup-fitness/cheapest-program",
    "task": "cheapest-program",
    "prompt": "I'm new to working out and want the cheapest GlowUp Fitness program. Get me its checkout link.",


[... prompt truncated in log ...]
````

### Response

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


---

## 2E. Code: Agent runs

_2026-12-12 08:45 UTC, model `gpt-6.3-astra`, reasoning effort high_

### Prompt

````
## YOUR TASK: the Agent runs screen
Write `web/src/screens/Runs.tsx` (default export, no props). Implement your direction's Screen 4:
- ScreenHeader "How AI shoppers reached checkout" / your subhead; aside: model string (from report.bench.browser?.model).
- Comparison table with embedded bars for THIS store (`report.bench.browser`, `report.bench.mcp`): rows Median turns, Mean tokens per run, Median time, Total cost ({runs} runs), Successful runs ("{successes} of {runs}"). Each numeric row: per-row zero-based scale (bar length = value / max of the two), browser bar neutral (ink-3), MCP bar `shopper`. Values with Odometer (animate={firstView}), tabular nums. Column headers: "Browser" and "MCP". If either channel is null: "A channel comparison isn't available for this store."
- A Disclosure "Across all stores" with the same table from `index.bench.overall`, and a Disclosure "Benchmark details" listing `index.bench.notes` (verbatim, as a list) and "Source: {index.bench.source}".
- Run history master-detail: left list of `report.agent.runs` (filters: channel segmented control All/Browser/MCP; task select using storeTaskName). If `useApp().runIds` is set, show only those runs with a dismissible chip "Showing {n} runs that clicked this element" (clear -> setRunIds(null)). Each row: task name, channel tag (MCP in shopper color, Browser neutral), "r{repeat+1}", turns, tokens (fmtTokens), outcome ("Reached checkout" when success, else "Failed: {failure}"). Selected row accent bar.
- Right inspector for the selected run: task name + channel; the exact prompt in quotes (it's what the AI shopper was asked); outcome; turns, tokens, time (fmtSeconds), cost; checkout link (ExternalLink + CopyButton) or "No checkout link was recorded for this run."; then the ordered steps (this IS a sequence: numbered): each step shows `label`, the tool name in font-mono (`tool`), clicked text when non-empty ("Clicked “…”"), and `url_after` when non-empty (font-mono, wraps, ink-2). MCP steps: label is the MCP tool name; show "Store MCP" tag. Steps list scrolls inside the inspector if long (some runs have 17 steps). "No steps were saved for this run." when empty.
- Line at the bottom of the inspector for MCP runs: "AI shoppers never pay. The store's MCP returns a checkout link; the person completes payment."
- No percentages of improvement, no "x times faster" claims; just the numbers side by side.


## Shared design tokens (Tailwind v4 `@theme`, defined in web/src/index.css; every file uses these class names)
Colors (CSS variables switch between dark and light; values from your direction, derived ones via color-mix):
`canvas`, `surface`, `ink`, `ink-2` (secondary text, 75% ink), `ink-3` (quiet text, 65% ink), `line` (divider, 14% ink), `hover` (6% ink), `human`, `human-tint`, `shopper`, `shopper-tint`, `success`, `failure`, `mixed`, `accent`, `accent-tint` (12% accent), `on-accent` (= canvas).
So classes like `bg-canvas bg-surface text-ink text-ink-2 border-line bg-hover text-human bg-human-tint text-shopper bg-shopper-tint text-success text-failure text-mixed bg-accent text-on-accent bg-accent-tint ring-accent outline-accent`.
Fonts: `font-sans` (Source Sans 3 Variable), `font-mono` (IBM Plex Mono).
Type scale utilities (each sets size + line-height + tracking; weight is separate, e.g. `font-[650]`):
`text-title` 36/42 -0.9px, `text-value` 32/36 -0.6px, `text-section` 24/30 -0.4px, `text-pane` 20/26 -0.2px, `text-lead` 18/26, `text-body` 16/24, `text-control` 15/20, `text-data` 15/22, `text-annot` 14/20, `text-tech` 14/21, `text-compact` 13/18 +0.1px.
Radii: `rounded-surface` 12px, `rounded-control` 8px, `rounded-badge` 5px.
Easing: `ease-snap` = cubic-bezier(.2,.8,.2,1), `ease-expand` = cubic-bezier(.2,0,0,1). `tabular-nums` for numbers.
Layout: content container class `.shell` = max-width 1296px (1680px at >=1800px viewport), margin-inline auto, padding-inline 72px (24px under 1280px).

## Shared UI primitives (web/src/components/ui.tsx; import what you need)
```ts
export function Odometer(props: { value: string; animate: boolean; className?: string }): JSX.Element
  // renders the FINAL string; when animate, each digit glyph settles vertically into its slot (320ms), no fake intermediate numbers; aria-label = value; reduced-motion => static
export function AudienceBadge(props: { affects: Affects; size?: "sm" | "md" }): JSX.Element | null
  // "Humans" warm, "AI shoppers" cool, "Both" split warm/cool; null for ""
export function SideLabel(props: { side: "human" | "agent"; children?: ReactNode }): JSX.Element
  // small dot/glyph in side color + text ("Humans (predicted)" / "AI shoppers" by default)
export function EvidenceLine(props: { text: string; side: "human" | "agent" }): JSX.Element
  // splits at the first ": " -> styled prefix (font-[600], side color) + plain rest
export function CopyButton(props: { text: string; label?: string; className?: string }): JSX.Element
  // label default "Copy"; shows "Copied" for 1.6s; aria-live polite
export function ExternalLink(props: { href: string; children: ReactNode; className?: string }): JSX.Element
  // target _blank rel noopener noreferrer + small external glyph
export function Empty(props: { title: string; children?: ReactNode; action?: ReactNode; className?: string }): JSX.Element
  // quiet, intentional empty state (no dashed box with a dash)
export function Skeleton(props: { className?: string }): JSX.Element // static quiet block, no shimmer
export function ScreenHeader(props: { title: string; subtitle: string; aside?: ReactNode }): JSX.Element
  // store host link line (from useApp().report.store), h1 title, subtitle; aside on the right
export function Disclosure(props: { summary: ReactNode; children: ReactNode; defaultOpen?: boolean }): JSX.Element
  // button + region, height animation 160ms ease-snap, reduced-motion aware
export const Icon: { copy; check; external; close; sun; moon; chevron; human; shopper; map; target; arrowLeft } // each: (p: { className?: stri

[... prompt truncated in log ...]
````

### Response

=== FILE: web/src/screens/Runs.tsx ===
```tsx
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import {
  CopyButton,
  Disclosure,
  Empty,
  ExternalLink,
  Icon,
  Odometer,
  ScreenHeader,
  cx,
  storeTaskName,
} from "../components/ui";
import { fmtSeconds, fmtTokens, fmtTurns, ratio } from "../data";
import { useApp } from "../state";
import type { ChannelTotals, Run, Step } from "../types";

type Channel = Run["channel"];
type ChannelFilter = "all" | Channel;

const channels = [
  { value: "all", label: "All" },
  { value: "browser", label: "Browser" },
  { value: "mcp", label: "MCP" },
] as const;

const numberFormat = new Intl.NumberFormat("en-US", {
  maximumFractionDigits: 2,
});

const fmtCost = (value: number) => `$${value.toFixed(4)}`;

const focusRing =
  "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent";

type Metric = {
  key: "median_turns" | "mean_tokens" | "median_seconds" | "cost_usd";
  label: string;
  format: (value: number) => string;
};

function Comparison({
  browser,
  mcp,
  scope,
}: {
  browser: ChannelTotals | null;
  mcp: ChannelTotals | null;
  scope: string;
}) {
  const { firstView } = useApp();

  if (!browser || !mcp) {
    return <Empty title="A channel comparison isn't available for this store." />;
  }

  const equalRuns = browser.runs === mcp.runs;
  const metrics: Metric[] = [
    { key: "median_turns", label: "Median turns", format: (n) => n.toFixed(1) },
    { key: "mean_tokens", label: "Mean tokens per run", format: (n) => numberFormat.format(n) },
    { key: "median_seconds", label: "Median time", format: (n) => `${n.toFixed(2)}s` },
    {
      key: "cost_usd",
      label: equalRuns ? `Total cost (${browser.runs} runs)` : "Total cost",
      format: fmtCost,
    },
  ];

  const columns = [
    { channel: "browser", label: "Browser", data: browser },
    { channel: "mcp", label: "MCP", data: mcp },
  ] as const;

  return (
    <div className="overflow-hidden rounded-surface border border-line bg-surface">
      <table className="w-full table-fixed border-collapse text-left text-data tabular-nums">
        <caption className="sr-only">
          {scope}: browser and MCP benchmark comparison. Each bar is scaled from zero
          to the larger value in its row.
        </caption>
        <colgroup>
          <col className="w-[34%] sm:w-[28%] lg:w-1/4" />
          <col />
          <col />
        </colgroup>
        <thead>
          <tr className="border-b border-line">
            <th
              scope="col"
              className="px-3 py-4 font-[600] text-ink-2 [overflow-wrap:anywhere] sm:px-5 lg:px-6"
            >
              {scope}
            </th>
            {columns.map(({ channel, label }) => (
              <th
                key={channel}
                scope="col"
                className={cx(
                  "border-l border-line px-3 py-4 text-body font-[650] sm:px-5 lg:px-6",
                  channel === "mcp" ? "text-shopper" : "text-ink",
                )}
              >
                {label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {metrics.map(({ key, label, format }) => {
            const max = Math.max(browser[key], mcp[key]);
            return (
              <tr key={key} className="border-b border-line">
                <th
                  scope="row"
                  className="px-3 py-3.5 font-[500] text-ink-2 sm:px-5 lg:px-6"
                >
                  {label}
                </th>
                {columns.map(({ channel, data }) => (
                  <td
                    key={channel}
                    className="border-l border-line px-3 py-3.5 sm:px-5 lg:px-6"
                  >
                    <div className="grid min-w-0 gap-2 sm:grid-cols-[5.5rem_minmax(0,1fr)] sm:items-center lg:grid-cols-[6rem_minmax(0,1fr)] lg:gap-5">
                      <Odometer
                        value={format(data[key])}
                        animate={firstView}
                        className="text-body font-[600] text-ink tabular-nums"
                      />
                      <div aria-hidden="true" className="h-1.5 w-full rounded-full bg-hover">
                        <div
                          className={cx(
                            "h-full rounded-full",
                            channel === "mcp" ? "bg-shopper" : "bg-ink-3",
                          )}
                          style={{ width: `${ratio(data[key], max) * 100}%` }}
                        />
                      </div>
                    </div>
                    {key === "cost_usd" && !equalRuns && (
                      <span className="mt-1 block text-annot text-ink-2">
                        ({data.runs} runs)
                      </span>
                    )}
                  </td>
                ))}
              </tr>
            );
          })}
          <tr>
            <th scope="row" className="px-3 py-4 font-[500] text-ink-2 sm:px-5 lg:px-6">
              Successful runs
            </th>
            {columns.map(({ channel, data }) => (
              <td key={channel} className="border-l border-line px-3 py-4 sm:px-5 lg:px-6">
                <Odometer
                  value={`${data.successes} of ${data.runs}`}
                  animate={firstView}
                  className="text-body font-[600] text-ink tabular-nums"
                />
              </td>
            ))}
          </tr>
        </tbody>
      </table>
    </div>
  );
}

function ChannelTag({ channel }: { channel: Channel }) {
  return (
    <span
      className={cx(
        "inline-flex shrink-0 items-center rounded-badge px-2 py-0.5 text-compact font-[600]",
        channel === "mcp" ? "bg-shopper-tint text-shopper" : "bg-hover text-ink-2",
      )}
    >
      {channel === "mcp" ? "MCP" : "Browser"}
    </span>
  );
}

function Outcome({ run }: { run: Run }) {
  return (
    <span
      className={cx(
        "text-annot font-[550] [overflow-wrap:anywhere]",
        run.success ? "text-success" : "text-failure",
      )}
    >
      {run.success ? "Reached checkout" : run.failure ? `Failed: ${run.failure}` : "Failed"}
    </span>
  );
}

function RunStep({ step }: { step: Step }) {
  const isMcp = step.channel === "mcp";
  const sameToolLabel = step.label === step.tool;

  return (
    <li
      value={step.n}
      className="py-3 pl-2 text-data marker:font-[600] marker:text-ink-3"
    >
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        {sameToolLabel ? (
          <code className="font-mono text-tech font-[500] text-ink">{step.tool}</code>
        ) : (
          <span className="text-body font-[600] text-ink">{step.label}</span>
        )}
        {isMcp && (
          <span className="rounded-badge bg-shopper-tint px-2 py-0.5 text-compact font-[600] text-shopper">
            Store MCP
          </span>
        )}
      </div>
      {!sameToolLabel && (
        <code className="mt-0.5 block font-mono text-tech text-ink-2">{step.tool}</code>
      )}
      {step.clicked?.trim() && (
        <p className="mt-1 whitespace-pre-wrap text-data text-ink">
          Clicked “{step.clicked}”
        </p>
      )}
      {step.url_after?.trim() && (
        <p className="mt-1 font-mono text-tech text-ink-2 [overflow-wrap:anywhere]">
          {step.url_after}
        </p>
      )}
    </li>
  );
}

function RunInspector({ run }: { run: Run }) {
  const stats = [
    { label: "Turns", value: fmtTurns(run.turns) },
    { label: "Tokens", value: numberFormat.format(run.tokens) },
    { label: "Time", value: fmtSeconds(run.seconds) },
    { label: "Cost", value: fmtCost(run.cost_usd) },
  ];

  return (
    <article
      id="run-inspector"
      aria-labelledby="run-inspector-title"
      className="min-w-0 p-4 [overflow-wrap:anywhere] motion-safe:transition-opacity motion-safe:duration-100 motion-safe:ease-out motion-safe:starting:opacity-0 sm:p-6 md:min-h-[30rem]"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h3 id="run-inspector-title" className="text-pane font-[650] text-ink">
          {storeTaskName(run.task)}
        </h3>
        <ChannelTag channel={run.channel} />
      </div>

      <blockquote className="mt-4 max-w-[72ch] whitespace-pre-wrap text-body text-ink">
        “{run.prompt}”
      </blockquote>

      <div className="mt-4">
        <Outcome run={run} />
        <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-3 sm:grid-cols-4">
          {stats.map(({ label, value }) => (
            <div key={label}>
              <dt className="text-annot text-ink-2">{label}</dt>
              <dd className="mt-0.5 text-body font-[600] text-ink tabular-nums">{value}</dd>
            </div>
          ))}
        </dl>
      </div>

      <div className="mt-5 border-y border-line py-4">
        {run.checkout?.trim() ? (
          <>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h4 className="text-control font-[600] text-ink">Checkout link</h4>
              <CopyButton text={run.checkout} label="Copy checkout link" />
            </div>
            <ExternalLink
              href={run.checkout}
              className={cx(
                "mt-2 inline-flex max-w-full items-start gap-1.5 rounded-badge text-accent hover:underline",
                focusRing,
              )}
            >
              <span className="min-w-0 font-mono text-tech [overflow-wrap:anywhere]">
                {run.checkout}
              </span>
            </ExternalLink>
          </>
        ) : (
          <p className="text-data text-ink-2">No checkout link was recorded for this run.</p>
        )}
      </div>

      <h4 className="mt-5 text-body font-[600] text-ink">Steps</h4>
      {run.steps.length > 0 ? (
        <ol
          aria-label="Recorded steps"
          tabIndex={0}
          className={cx(
            "mt-1 max-h-[min(44vh,26rem)] list-outside list-decimal divide-y divide-line overflow-y-auto rounded-badge pr-3 pl-7 tabular-nums",
            focusRing,
          )}
        >
          {run.steps.map((step) => (
            <RunStep key={step.n} step={step} />
          ))}
        </ol>
      ) : (
        <p className="mt-2 text-data text-ink-2">No steps were saved for this run.</p>
      )}

      {run.channel === "mcp" && (
        <p className="mt-4 border-t border-line pt-4 text-data text-ink-2">
          AI shoppers never pay. The store's MCP returns a checkout link; the person completes payment.
        </p>
      )}
    </article>
  );
}

function RunHistory({ runs }: { runs: Run[] }) {
  const { runIds, setRunIds } = useApp();
  const [channel, setChannel] = useState<ChannelFilter>("all");
  const [task, setTask] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const selectedRef = useRef<HTMLLabelElement>(null);

  const tasks = Array.from(new Set(runs.map((run) => run.task)));
  const matchingIds = runIds === null ? null : new Set(runIds);
  const visible = runs.filter(
    (run) =>
      (!matchingIds || matchingIds.has(run.id)) &&
      (channel === "all" || run.channel === channel) &&
      (!task || run.task === task),
  );
  const selected = visible.find((run) => run.id === selectedId) ?? visible[0];

  useEffect(() => {
    if (runIds === null) return;
    headingRef.current?.focus({ preventScroll: true });
    headingRef.current?.scrollIntoView({ block: "start" });
  }, [runIds]);

  // Keep the selection in view without moving the surrounding document.
  useLayoutEffect(() => {
    const list = listRef.current;
    const row = selectedRef.current;
    if (!list || !row) return;
    const top = row.offsetTop;
    const bottom = top + row.offsetHeight;
    if (top < list.scrollTop) list.scrollTop = top;
    else if (bottom > list.scrollTop + list.clientHeight) {
      list.scrollTop = bottom - list.clientHeight;
    }
  }, [selected?.id, channel, task, runIds]);

  return (
    <section aria-labelledby="run-history-title" className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <h2
          id="run-history-title"
          ref={headingRef}
          tabIndex={-1}
          className="scroll-mt-24 text-section font-[650] text-ink outline-none"
        >
          Run history
        </h2>
        {runs.length > 0 && (
          <div className="flex max-w-full flex-wrap items-center gap-3">
            <div
              role="radiogroup"
              aria-label="Channel"
              className="inline-flex rounded-control border border-line bg-surface p-1"
            >
              {channels.map(({ value, label }) => (
                <label key={value} className="relative cursor-pointer">
                  <input
                    type="radio"
                    name="run-channel"
                    value={value}
                    checked={channel === value}
                    onChange={() => setChannel(value)}
                    className="peer sr-only"
                  />
                  <span className="block rounded-badge px-3 py-1.5 text-control font-[600] text-ink-2 hover:bg-hover peer-checked:bg-accent-tint peer-checked:text-accent peer-focus-visible:outline-2 peer-focus-visible:outline-accent">
                    {label}
                  </span>
                </label>
              ))}
            </div>
            <select
              aria-label="Task"
              value={task}
              onChange={(event) => setTask(event.target.value)}
              className={cx(
                "h-10 max-w-full min-w-0 cursor-pointer rounded-control border border-line bg-surface px-3 text-control font-[600] text-ink hover:border-ink-3",
                focusRing,
              )}
            >
              <option value="">All tasks</option>
              {tasks.map((name) => (
                <option key={name} value={name}>{storeTaskName(name)}</option>
              ))}
            </select>
          </div>
        )}
      </div>

      {runIds !== null && (
        <button
          type="button"
          onClick={() => {
            if (selected) setSelectedId(selected.id);
            setRunIds(null);
            headingRef.current?.focus({ preventScroll: true });
          }}
          className={cx(
            "inline-flex max-w-full items-center gap-3 rounded-control bg-accent-tint px-3 py-2 text-left text-control font-[550] text-accent",
            focusRing,
          )}
        >
          <span>
            Showing {visible.length} {visible.length === 1 ? "run" : "runs"} that clicked this element
          </span>
          <span className="sr-only">Clear element filter</span>
          <Icon.close className="shrink-0" />
        </button>
      )}

      {!selected ? (
        <div role="status" className="rounded-surface border border-line bg-surface">
          <Empty
            title={
              runs.length === 0
                ? "No AI shopper runs were recorded for this store."
                : "No runs match these filters."
            }
          />
        </div>
      ) : (
        <div className="grid min-w-0 overflow-hidden rounded-surface border border-line bg-surface md:grid-cols-[minmax(17rem,2fr)_minmax(0,3fr)]">
          <div className="relative min-w-0 border-b border-line md:border-r md:border-b-0">
            <div
              ref={listRef}
              role="radiogroup"
              aria-label="Recorded runs"
              className="relative max-h-80 divide-y divide-line overflow-y-auto md:absolute md:inset-0 md:max-h-none"
            >
              {visible.map((run) => {
                const active = run.id === selected.id;
                return (
                  <label
                    key={run.id}
                    ref={active ? selectedRef : undefined}
                    className="relative block cursor-pointer"
                  >
                    <input
                      type="radio"
                      name="selected-run"
                      value={run.id}
                      checked={active}
                      onChange={() => setSelectedId(run.id)}
                      aria-controls="run-inspector"
                      className="peer sr-only"
                    />
                    <span className="block border-l-[3px] border-transparent px-4 py-4 hover:bg-hover peer-checked:border-accent peer-checked:bg-accent-tint peer-focus-visible:outline-2 peer-focus-visible:-outline-offset-2 peer-focus-visible:outline-accent lg:px-5">
                      <span className="flex items-start justify-between gap-3">
                        <span className="min-w-0 text-body font-[600] text-ink [overflow-wrap:anywhere]">
                          {storeTaskName(run.task)}
                        </span>
                        <ChannelTag channel={run.channel} />
                      </span>
                      <span className="mt-1.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-data text-ink-2 tabular-nums">
                        <span className="text-ink-3">r{run.repeat + 1}</span>
                        <span>{fmtTurns(run.turns)} {run.turns === 1 ? "turn" : "turns"}</span>
                        <span>{fmtTokens(run.tokens)} tokens</span>
                      </span>
                      <span className="mt-1 block"><Outcome run={run} /></span>
                    </span>
                  </label>
                );
              })}
            </div>
          </div>
          <RunInspector key={selected.id} run={selected} />
        </div>
      )}
    </section>
  );
}

export default function Runs() {
  const { report, index } = useApp();
  if (!report) return null;

  const { browser, mcp } = report.bench;
  const model = browser?.model;

  return (
    <div className="shell space-y-8 pb-12">
      <ScreenHeader
        title="How AI shoppers reached checkout"
        subtitle="Compare browser and MCP runs, then inspect the steps behind each result."
        aside={
          model ? (
            <span className="font-mono text-tech text-ink-2 [overflow-wrap:anywhere]">
              {model}
            </span>
          ) : undefined
        }
      />

      <section aria-label="Channel comparison" className="space-y-4">
        <Comparison browser={browser} mcp={mcp} scope={report.store.name} />
        <Disclosure summary="Across all stores">
          <Comparison
            browser={index.bench.overall.browser}
            mcp={index.bench.overall.mcp}
            scope="All stores"
          />
        </Disclosure>
        <Disclosure summary="Benchmark details">
          <div className="max-w-[85ch] space-y-4 text-body text-ink-2 [overflow-wrap:anywhere]">
            <ul className="list-disc space-y-2 pl-5 marker:text-ink-3">
              {index.bench.notes.map((note, i) => (
                <li key={i} className="whitespace-pre-wrap">{note}</li>
              ))}
            </ul>
            <p><span className="font-[600] text-ink">Source:</span> {index.bench.source}</p>
          </div>
        </Disclosure>
      </section>

      <RunHistory key={report.store.slug} runs={report.agent.runs} />
    </div>
  );
}
```


---

## 2F. Code: Agent-ready + Whop checkout modal

_2026-12-12 08:45 UTC, model `gpt-6.3-astra`, reasoning effort high_

### Prompt

````
## YOUR TASK: the Agent-ready screen and the Whop checkout modal
Write `web/src/screens/AgentReady.tsx` (default export, no props) and `web/src/components/CheckoutModal.tsx`.

AgentReady, per your direction's Screen 5:
- ScreenHeader "Make your store agent-ready" / "Give AI shoppers a way to find your products and get checkout links. They never pay."
- 8+4 composition. Left: "Your store's MCP URL" surface: one sentence ("Connect any MCP-compatible AI shopper to this endpoint. It can read your catalog, plans and policies, and returns a checkout link for the buyer."), the URL `report.store.mcp_url` in font-mono in a field-like box with CopyButton ("Copy MCP URL"), then a short list of what the endpoint offers, written from the tool names seen in this store's MCP runs (collect distinct `step.tool` of runs with channel "mcp", e.g. search_products, create_checkout_link; render each in font-mono with a one-line plain description ONLY for these known names: search_products = "Returns the store overview: products, plans and prices.", create_checkout_link = "Returns a Whop checkout link for a plan. It never pays.", list_plans = "Lists a product's plans.", get_policies = "Returns the store's policies."; unknown names just the name).
- Right: the "Get Legible" purchase panel: "Get Legible", "Weekly scans of your store for people and AI shoppers, and your store's MCP." (no other promises), price from `report.legible.price` ("$19 / month"), primary button "Get Legible, $19/mo" opening `<CheckoutModal>`, and a secondary text link "Open checkout on Whop" (ExternalLink to `report.legible.checkout`). Small line: "Checkout by Whop."
- Below, full width: "Checkout links AI shoppers received" + "Returned by your store MCP's create_checkout_link in the benchmark." Then one row per `report.checkout_links`: task name (storeTaskName), "{successes} of {runs} runs succeeded", the link in font-mono, CopyButton ("Copy checkout link"), ExternalLink "Open", and a Disclosure "Show task prompt" with the prompt in quotes. Empty: "No MCP checkout links were recorded for this store."
- A quiet note: "AI shoppers never pay. They receive checkout links only."

CheckoutModal: `export default function CheckoutModal(props: { open: boolean; onClose: () => void; planId: string; fallbackUrl: string; price: string; theme: "dark" | "light" })`.
- Centered dialog (role="dialog", aria-modal, labelled), backdrop, panel scales from 98% in 160ms ease-snap, Escape and backdrop click close, focus trap, focus restored to the opener on close. Width ~560px, max-height 90vh, inner scroll.
- Header "Get Legible" + price + close button. Body: Whop Elements: `loadWhop()` called once lazily (module-level cache) the first time the modal opens; `<WhopElements elements={load} appearance={{ theme: { appearance: theme } }}><Checkout plan={planId}><CheckoutElement onReady onError /></Checkout></WhopElements>`. Mount the Whop tree only while open.
- States: loading ("Loading Whop checkout…" with a quiet skeleton, until onReady), error ("Checkout couldn't be loaded here. Open it on Whop instead." + the fallback link as a button), and a 15s timeout that shows the fallback hint without unmounting the element. The fallback link "Open checkout on Whop" is ALWAYS visible in the footer.
- Never put any secret in the frontend; only the public plan id.


## Shared design tokens (Tailwind v4 `@theme`, defined in web/src/index.css; every file uses these class names)
Colors (CSS variables switch between dark and light; values from your direction, derived ones via color-mix):
`canvas`, `surface`, `ink`, `ink-2` (secondary text, 75% ink), `ink-3` (quiet text, 65% ink), `line` (divider, 14% ink), `hover` (6% ink), `human`, `human-tint`, `shopper`, `shopper-tint`, `success`, `failure`, `mixed`, `accent`, `accent-tint` (12% accent), `on-accent` (= canvas).
So classes like `bg-canvas bg-surface text-ink text-ink-2 border-line bg-hover text-human bg-human-tint text-shopper bg-shopper-tint text-success text-failure text-mixed bg-accent text-on-accent bg-accent-tint ring-accent outline-accent`.
Fonts: `font-sans` (Source Sans 3 Variable), `font-mono` (IBM Plex Mono).
Type scale utilities (each sets size + line-height + tracking; weight is separate, e.g. `font-[650]`):
`text-title` 36/42 -0.9px, `text-value` 32/36 -0.6px, `text-section` 24/30 -0.4px, `text-pane` 20/26 -0.2px, `text-lead` 18/26, `text-body` 16/24, `text-control` 15/20, `text-data` 15/22, `text-annot` 14/20, `text-tech` 14/21, `text-compact` 13/18 +0.1px.
Radii: `rounded-surface` 12px, `rounded-control` 8px, `rounded-badge` 5px.
Easing: `ease-snap` = cubic-bezier(.2,.8,.2,1), `ease-expand` = cubic-bezier(.2,0,0,1). `tabular-nums` for numbers.
Layout: content container class `.shell` = max-width 1296px (1680px at >=1800px viewport), margin-inline auto, padding-inline 72px (24px under 1280px).

## Shared UI primitives (web/src/components/ui.tsx; import what you need)
```ts
export function Odometer(props: { value: string; animate: boolean; className?: string }): JSX.Element
  // renders the FINAL string; when animate, each digit glyph settles vertically into its slot (320ms), no fake intermediate numbers; aria-label = value; reduced-motion => static
export function AudienceBadge(props: { affects: Affects; size?: "sm" | "md" }): JSX.Element | null
  // "Humans" warm, "AI shoppers" cool, "Both" split warm/cool; null for ""
export function SideLabel(props: { side: "human" | "agent"; children?: ReactNode }): JSX.Element
  // small dot/glyph in side color + text ("Humans (predicted)" / "AI shoppers" by default)
export function EvidenceLine(props: { text: string; side: "human" | "agent" }): JSX.Element
  // splits at the first ": " -> styled prefix (font-[600], side color) + plain rest
export function CopyButton(props: { text: string; label?: string; className?: string }): JSX.Element
  // label default "Copy"; shows "Copied" for 1.6s; aria-live polite
export function ExternalLink(props: { href: string; children: React

[... prompt truncated in log ...]
````

### Response

=== FILE: web/src/screens/AgentReady.tsx ===
```tsx
import { useState } from "react";
import CheckoutModal from "../components/CheckoutModal";
import {
  CopyButton,
  Disclosure,
  Empty,
  ExternalLink,
  ScreenHeader,
  storeTaskName,
} from "../components/ui";
import { useApp } from "../state";
import type { CheckoutLink, Report, Run } from "../types";

const TOOL_DESCRIPTIONS = new Map<string, string>([
  ["search_products", "Returns the store overview: products, plans and prices."],
  ["create_checkout_link", "Returns a Whop checkout link for a plan. It never pays."],
  ["list_plans", "Lists a product's plans."],
  ["get_policies", "Returns the store's policies."],
]);

function recordedMcpTools(runs: Run[]): string[] {
  const tools = new Set<string>();

  for (const run of runs) {
    if (run.channel !== "mcp") continue;

    for (const step of run.steps) {
      if (step.tool.trim()) tools.add(step.tool);
    }
  }

  return Array.from(tools);
}

function McpEndpoint({ url, runs }: { url: string; runs: Run[] }) {
  const tools = recordedMcpTools(runs);

  return (
    <section
      aria-labelledby="mcp-endpoint-title"
      className="min-w-0 rounded-surface border border-line bg-surface p-5 sm:p-6 lg:col-span-8"
    >
      <h2
        id="mcp-endpoint-title"
        className="text-section font-[650] text-ink"
      >
        Your store's MCP URL
      </h2>

      {url.trim() ? (
        <>
          <p className="mt-2 max-w-[72ch] text-body text-ink-2">
            Connect any MCP-compatible AI shopper to this endpoint. It can read
            your catalog, plans and policies, and returns a checkout link for the
            buyer.
          </p>

          <div className="mt-5 flex min-w-0 flex-col items-start gap-3 rounded-control border border-line bg-canvas p-3 sm:flex-row sm:items-center sm:gap-4 sm:pl-4">
            <code
              dir="ltr"
              className="min-w-0 flex-1 select-all font-mono text-tech text-ink [overflow-wrap:anywhere]"
            >
              {url}
            </code>

            <CopyButton
              text={url}
              label="Copy MCP URL"
              className="min-h-10 shrink-0 whitespace-nowrap"
            />
          </div>
        </>
      ) : (
        <Empty
          title="An MCP URL isn’t available for this store."
          className="mt-4"
        />
      )}

      {tools.length > 0 && (
        <ul
          aria-label="Tools observed in this store's MCP runs"
          className="mt-5 space-y-3 border-t border-line pt-5"
        >
          {tools.map((tool) => {
            const description = TOOL_DESCRIPTIONS.get(tool);

            return (
              <li
                key={tool}
                className="grid min-w-0 gap-1 sm:grid-cols-[12rem_minmax(0,1fr)] sm:items-baseline sm:gap-4"
              >
                <code className="min-w-0 font-mono text-tech text-shopper [overflow-wrap:anywhere]">
                  {tool}
                </code>

                {description && (
                  <span className="text-data text-ink-2">
                    {description}
                  </span>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

function PurchasePanel({
  legible,
  theme,
}: {
  legible: Report["legible"];
  theme: "dark" | "light";
}) {
  const [checkoutOpen, setCheckoutOpen] = useState(false);

  // Preserve the supplied amount and currency; only abbreviate the billing period.
  const compactPrice = legible.price
    .trim()
    .replace(/\s*\/\s*(?:month|mo)$/i, "/mo");

  return (
    <aside
      aria-labelledby="get-legible-title"
      className="flex min-w-0 flex-col rounded-surface border border-line bg-surface p-5 sm:p-6 lg:col-span-4"
    >
      <h2
        id="get-legible-title"
        className="text-section font-[650] text-ink"
      >
        Get Legible
      </h2>

      <p className="mt-2 max-w-[48ch] text-body text-ink-2">
        Weekly scans of your store for people and AI shoppers, and your store's
        MCP.
      </p>

      <p className="mt-5 text-value font-[650] text-ink tabular-nums">
        {legible.price}
      </p>

      <div className="mt-auto pt-6">
        <button
          type="button"
          aria-haspopup="dialog"
          aria-expanded={checkoutOpen}
          onClick={(event) => {
            // Pointer activation does not focus buttons in every browser.
            event.currentTarget.focus({ preventScroll: true });
            setCheckoutOpen(true);
          }}
          className="inline-flex min-h-11 w-full cursor-pointer items-center justify-center rounded-control bg-accent px-4 py-3 text-control font-[600] text-on-accent tabular-nums transition-colors duration-150 hover:bg-accent/90 focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-accent motion-reduce:transition-none"
        >
          Get Legible, {compactPrice}
        </button>

        <div className="mt-2 flex justify-center">
          <ExternalLink
            href={legible.checkout}
            className="inline-flex min-h-10 items-center gap-1.5 rounded-control px-2 text-control font-[600] text-accent hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
          >
            Open checkout on Whop
          </ExternalLink>
        </div>

        <p className="mt-1 text-center text-annot font-[450] text-ink-3">
          Checkout by Whop.
        </p>
      </div>

      <CheckoutModal
        open={checkoutOpen}
        onClose={() => setCheckoutOpen(false)}
        planId={legible.plan_id}
        fallbackUrl={legible.checkout}
        price={legible.price}
        theme={theme}
      />
    </aside>
  );
}

function CheckoutLinkRow({ entry }: { entry: CheckoutLink }) {
  return (
    <li className="min-w-0 px-5 py-5 sm:px-6">
      <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1">
        <h3 className="min-w-0 text-pane font-[600] text-ink [overflow-wrap:anywhere]">
          {storeTaskName(entry.task)}
        </h3>

        <p className="shrink-0 text-data font-[500] text-ink-2 tabular-nums">
          {entry.successes} of {entry.runs} runs succeeded
        </p>
      </div>

      <div className="mt-2 flex min-w-0 flex-col items-start gap-3 md:flex-row md:items-center md:gap-6">
        <code
          dir="ltr"
          className="min-w-0 flex-1 select-all font-mono text-tech text-ink-2 [overflow-wrap:anywhere]"
        >
          {entry.link}
        </code>

        <div className="flex shrink-0 flex-wrap items-center gap-3">
          <CopyButton
            text={entry.link}
            label="Copy checkout link"
            className="min-h-10 whitespace-nowrap"
          />

          <ExternalLink
            href={entry.link}
            className="inline-flex min-h-10 items-center gap-1.5 rounded-control px-2 text-control font-[600] text-accent hover:bg-hover focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
          >
            Open
          </ExternalLink>
        </div>
      </div>

      <div className="mt-2">
        <Disclosure summary="Show task prompt">
          <blockquote className="mt-2 max-w-[80ch] border-l-2 border-line py-1 pl-4 text-body whitespace-pre-wrap text-ink-2 [overflow-wrap:anywhere]">
            “{entry.prompt}”
          </blockquote>
        </Disclosure>
      </div>
    </li>
  );
}

function RecordedCheckoutLinks({ links }: { links: CheckoutLink[] }) {
  return (
    <section
      aria-labelledby="recorded-checkout-links-title"
      className="min-w-0"
    >
      <h2
        id="recorded-checkout-links-title"
        className="text-section font-[650] text-ink"
      >
        Checkout links AI shoppers received
      </h2>

      <p className="mt-1 text-body text-ink-2">
        Returned by your store MCP's{" "}
        <code className="font-mono text-tech text-ink [overflow-wrap:anywhere]">
          create_checkout_link
        </code>{" "}
        in the benchmark.
      </p>

      <div className="mt-4 min-w-0 rounded-surface border border-line bg-surface">
        {links.length > 0 ? (
          <ul className="divide-y divide-line">
            {links.map((entry, index) => (
              <CheckoutLinkRow
                key={`${entry.task}:${entry.link}:${index}`}
                entry={entry}
              />
            ))}
          </ul>
        ) : (
          <Empty
            title="No MCP checkout links were recorded for this store."
            className="p-6"
          />
        )}
      </div>

      <p className="mt-4 text-annot font-[450] text-ink-3">
        AI shoppers never pay. They receive checkout links only.
      </p>
    </section>
  );
}

export default function AgentReady() {
  const { report, theme } = useApp();

  if (!report) return null;

  return (
    <div className="shell space-y-8 pt-8 pb-12">
      <ScreenHeader
        title="Make your store agent-ready"
        subtitle="Give AI shoppers a way to find your products and get checkout links. They never pay."
      />

      <div className="grid min-w-0 grid-cols-1 gap-4 lg:grid-cols-12 xl:gap-6">
        <McpEndpoint
          url={report.store.mcp_url}
          runs={report.agent.runs}
        />

        <PurchasePanel
          key={report.store.slug}
          legible={report.legible}
          theme={theme}
        />
      </div>

      <RecordedCheckoutLinks
        key={report.store.slug}
        links={report.checkout_links}
      />
    </div>
  );
}
```

=== FILE: web/src/components/CheckoutModal.tsx ===
```tsx
import {
  Component,
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";
import { loadWhop } from "@whop/elements";
import {
  Checkout,
  CheckoutElement,
  WhopElements,
} from "@whop/elements-react";
import { ExternalLink, Icon, Skeleton, cx } from "./ui";

type Theme = "dark" | "light";

type CheckoutStatus = "loading" | "slow" | "ready" | "error";

type WhopLoad = ReturnType<typeof loadWhop>;

const FALLBACK_DELAY_MS = 15_000;

// Cache the initialization, not the checkout session. Each opening mounts
// a fresh checkout tree with the same lazily initialized Whop instance.
let whopInitialization: Promise<{ elements: WhopLoad }> | undefined;

async function initializeWhop(): Promise<{ elements: WhopLoad }> {
  const elements = loadWhop();

  // Catch SDK initialization failures before mounting the provider, while
  // preserving the original loadWhop() return value expected by WhopElements.
  await elements;

  return { elements };
}

function getWhop() {
  whopInitialization ??= initializeWhop();
  return whopInitialization;
}

class WhopErrorBoundary extends Component<
  {
    children: ReactNode;
    onError: () => void;
  },
  { failed: boolean }
> {
  override state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  override componentDidCatch() {
    this.props.onError();
  }

  override render() {
    return this.state.failed ? null : this.props.children;
  }
}

function CheckoutLoading({
  slow,
  fallbackUrl,
}: {
  slow: boolean;
  fallbackUrl: string;
}) {
  return (
    <div className="space-y-5">
      <div
        role="status"
        aria-live="polite"
        aria-atomic="true"
        className="space-y-2"
      >
        <p className="text-body text-ink-2">
          Loading Whop checkout…
        </p>

        {slow && (
          <ExternalLink
            href={fallbackUrl}
            className="inline-flex min-h-10 items-center gap-1.5 rounded-control text-control font-[600] text-accent hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
          >
            Open it on Whop instead.
          </ExternalLink>
        )}
      </div>

      <div aria-hidden="true" className="space-y-5">
        <div className="space-y-2">
          <Skeleton className="h-4 w-1/3 rounded-badge" />
          <Skeleton className="h-11 w-full rounded-control" />
        </div>

        <div className="space-y-2">
          <Skeleton className="h-4 w-1/4 rounded-badge" />
          <Skeleton className="h-11 w-full rounded-control" />

          <div className="grid grid-cols-2 gap-3">
            <Skeleton className="h-11 rounded-control" />
            <Skeleton className="h-11 rounded-control" />
          </div>
        </div>

        <Skeleton className="h-11 w-full rounded-control" />
      </div>
    </div>
  );
}

function CheckoutError({ fallbackUrl }: { fallbackUrl: string }) {
  return (
    <div className="flex flex-col items-start gap-5 py-4">
      <p role="alert" className="max-w-[42ch] text-body text-ink">
        Checkout couldn't be loaded here. Open it on Whop instead.
      </p>

      <ExternalLink
        href={fallbackUrl}
        className="inline-flex min-h-11 items-center justify-center gap-2 rounded-control bg-accent px-4 py-3 text-control font-[600] text-on-accent! transition-colors duration-150 hover:bg-accent/90 focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-accent motion-reduce:transition-none"
      >
        Open checkout on Whop
      </ExternalLink>
    </div>
  );
}

function CheckoutBody({
  planId,
  fallbackUrl,
  theme,
}: {
  planId: string;
  fallbackUrl: string;
  theme: Theme;
}) {
  const [status, setStatus] = useState<CheckoutStatus>("loading");
  const [load, setLoad] = useState<WhopLoad | null>(null);

  const appearance = useMemo(
    () => ({ theme: { appearance: theme } }),
    [theme],
  );

  const handleReady = useCallback(() => {
    setStatus((current) => (current === "error" ? current : "ready"));
  }, []);

  const handleError = useCallback(() => {
    setStatus("error");
  }, []);

  useEffect(() => {
    let live = true;

    getWhop().then(
      ({ elements }) => {
        if (live) setLoad(() => elements);
      },
      () => {
        if (live) handleError();
      },
    );

    return () => {
      live = false;
    };
  }, [handleError]);

  useEffect(() => {
    if (status !== "loading") return;

    const timer = window.setTimeout(() => {
      setStatus((current) => (current === "loading" ? "slow" : current));
    }, FALLBACK_DELAY_MS);

    return () => window.clearTimeout(timer);
  }, [status]);

  if (status === "error") {
    return <CheckoutError fallbackUrl={fallbackUrl} />;
  }

  const pending = status === "loading" || status === "slow";

  return (
    <div className={cx("relative min-w-0", pending && "overflow-hidden")}>
      {pending && (
        <CheckoutLoading
          slow={status === "slow"}
          fallbackUrl={fallbackUrl}
        />
      )}

      {load !== null && (
        <div
          aria-hidden={pending ? true : undefined}
          className={cx(
            "min-w-0",
            // Keep the real checkout mounted and at its available width while
            // it initializes. A slow response must not restart the session.
            pending && "invisible absolute inset-x-0 top-0",
          )}
        >
          <WhopErrorBoundary onError={handleError}>
            <WhopElements elements={load} appearance={appearance}>
              <Checkout plan={planId}>
                <CheckoutElement
                  onReady={handleReady}
                  onError={handleError}
                />
              </Checkout>
            </WhopElements>
          </WhopErrorBoundary>
        </div>
      )}
    </div>
  );
}

export default function CheckoutModal(props: {
  open: boolean;
  onClose: () => void;
  planId: string;
  fallbackUrl: string;
  price: string;
  theme: "dark" | "light";
}) {
  const { open, onClose, planId, fallbackUrl, price, theme } = props;

  const dialogRef = useRef<HTMLDialogElement>(null);
  const closeButtonRef = useRef<HTMLButtonElement>(null);
  const footerRef = useRef<HTMLElement>(null);
  const backdropPress = useRef(false);

  const titleId = useId();
  const priceId = useId();

  useLayoutEffect(() => {
    if (!open) return;

    const dialog = dialogRef.current;
    if (!dialog) return;

    const opener =
      document.activeElement instanceof HTMLElement
        ? document.activeElement
        : null;

    const root = document.documentElement;
    const previousOverflow = root.style.overflow;
    const previousPadding = root.style.paddingRight;
    const scrollbarWidth = window.innerWidth - root.clientWidth;

    // Avoid moving the underlying workspace when its scrollbar disappears.
    if (scrollbarWidth > 0) {
      const currentPadding = Number.parseFloat(
        window.getComputedStyle(root).paddingRight,
      );

      root.style.paddingRight = `${currentPadding + scrollbarWidth}px`;
    }

    root.style.overflow = "hidden";

    // showModal places the dialog in the browser's top layer and makes the
    // rest of the document inert, including content outside the React root.
    if (!dialog.open) dialog.showModal();

    closeButtonRef.current?.focus({ preventScroll: true });

    return () => {
      if (dialog.open) dialog.close();

      root.style.overflow = previousOverflow;
      root.style.paddingRight = previousPadding;
      backdropPress.current = false;

      if (opener?.isConnected) {
        opener.focus({ preventScroll: true });
      }
    };
  }, [open]);

  function handleKeyDown(event: KeyboardEvent<HTMLDialogElement>) {
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      onClose();
      return;
    }

    if (event.key !== "Tab") return;

    // The header close button and persistent footer link are the stable
    // boundaries, even while Whop changes its own focusable iframe contents.
    const first = closeButtonRef.current;
    const last = footerRef.current?.querySelector<HTMLAnchorElement>("a[href]");

    if (!first || !last) return;

    const active = document.activeElement;

    if (event.shiftKey && (active === first || active === dialogRef.current)) {
      event.preventDefault();
      last.focus({ preventScroll: true });
    } else if (!event.shiftKey && active === last) {
      event.preventDefault();
      first.focus({ preventScroll: true });
    } else if (!event.shiftKey && active === dialogRef.current) {
      event.preventDefault();
      first.focus({ preventScroll: true });
    }
  }

  if (!open) return null;

  return createPortal(
    <dialog
      ref={dialogRef}
      role="dialog"
      aria-modal="true"
      aria-labelledby={titleId}
      aria-describedby={priceId}
      onKeyDown={handleKeyDown}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      onPointerDown={(event) => {
        backdropPress.current = event.target === event.currentTarget;
      }}
      onPointerCancel={() => {
        backdropPress.current = false;
      }}
      onClick={(event) => {
        // Requiring both ends of the press to be outside prevents a drag
        // that starts inside the checkout from dismissing it accidentally.
        const dismiss =
          backdropPress.current && event.target === event.currentTarget;

        backdropPress.current = false;

        if (dismiss) onClose();
      }}
      className="fixed inset-0 m-auto max-h-[90vh] w-[560px] max-w-[calc(100%_-_2rem)] overflow-hidden rounded-surface border-0 bg-surface p-0 text-ink shadow-2xl outline-none backdrop:bg-black/50 motion-safe:transition-transform motion-safe:duration-[160ms] motion-safe:ease-snap motion-safe:starting:scale-[0.98] motion-safe:backdrop:transition-colors motion-safe:backdrop:duration-[160ms] motion-safe:backdrop:ease-snap motion-safe:starting:backdrop:bg-black/0"
    >
      <div className="flex max-h-[90vh] min-w-0 flex-col rounded-surface border border-line bg-surface supports-[height:100dvh]:max-h-[90dvh]">
        <header className="flex shrink-0 items-start justify-between gap-4 border-b border-line px-5 py-4 sm:px-6 sm:py-5">
          <div className="min-w-0">
            <h2
              id={titleId}
              className="text-section font-[650] text-ink"
            >
              Get Legible
            </h2>

            <p
              id={priceId}
              className="mt-1 text-lead font-[500] text-ink-2 tabular-nums"
            >
              {price}
            </p>
          </div>

          <button
            ref={closeButtonRef}
            type="button"
            aria-label="Close checkout"
            onClick={onClose}
            className="-mr-2 inline-flex size-10 shrink-0 cursor-pointer items-center justify-center rounded-control text-ink-2 transition-colors duration-150 hover:bg-hover hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent motion-reduce:transition-none"
          >
            <Icon.close className="size-5" />
          </button>
        </header>

        <div className="min-h-0 min-w-0 flex-1 overflow-x-hidden overflow-y-auto overscroll-contain p-5 sm:p-6">
          <CheckoutBody
            key={planId}
            planId={planId}
            fallbackUrl={fallbackUrl}
            theme={theme}
          />
        </div>

        <footer
          ref={footerRef}
          className="flex shrink-0 items-center justify-center border-t border-line px-5 py-3 sm:px-6"
        >
          <ExternalLink
            href={fallbackUrl}
            className="inline-flex min-h-10 items-center gap-1.5 rounded-control px-2 text-control font-[600] text-accent hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
          >
            Open checkout on Whop
          </ExternalLink>
        </footer>
      </div>
    </dialog>,
    document.body,
  );
}
```


---

## 2D. Code: Fixes

_2026-12-12 08:46 UTC, model `gpt-6.3-astra`, reasoning effort high_

### Prompt

````
## YOUR TASK: the Fixes screen
Write `web/src/screens/Fixes.tsx` (default export, no props). Implement your direction's Screen 3 with my corrections:
- ScreenHeader "What to fix first" / your subhead.
- Filter segmented control: "All fixes ({n})", "Humans ({n})", "AI shoppers ({n})", "Both ({n})" (counts computed from `report.fixes[].affects`; "Both" counts only affects === "Both"). Keyboard accessible (radiogroup).
- Master-detail: left ordered list (rank number = position in report.fixes + 1, title, AudienceBadge, one-line action or "What the check says" first sentence truncated with CSS line-clamp, the evidence source prefixes as small side-colored labels, and "Where: {where}" when present). Selected row has an accent bar and accent-tint background and expands (180ms ease-expand) to show the full action text. Selection = `useApp().fixId` (default: first fix); arrow keys move selection.
- Right: a sticky persistent inspector for the selected fix: title (text-section), AudienceBadge, severity as plain text ("Severity: warning"), priority ("Priority {n} of 100" is NOT allowed; just "Rank {r} of {n}"), blocks "What to change" (fix) + "Why" (detail), or "What the check says" (detail) when fix is empty; "Where": `where` or "No specific page location was recorded for this fix."; "Evidence": grouped by side with SideLabel headers and EvidenceLine rows; a line explaining each claim type present in `claims` ("heuristic" -> "Page structure check: a rule about the page, not a measurement of people.", "prediction" -> "Predicted: a model's prediction for an average viewer.", "behavior" -> "Observed: what AI shoppers did in the recorded runs.", "intervention" -> "Tested by editing the page."); `verified` line if present ("Checked by rerun: ..."). Primary button "Show on page" ONLY when bbox != null -> setFocus({kind:"fix", fixId}); go("page").
- Always, below the list: `report.no_shared_text` when `shared_count === 0` (plain, not an alert). Filter with zero results: "No fixes were reported for this visitor type." No fixes at all: "No fixes were reported for this store."
- Inspector content cross-fades 100ms on selection change. Reduced motion respected.


## Shared design tokens (Tailwind v4 `@theme`, defined in web/src/index.css; every file uses these class names)
Colors (CSS variables switch between dark and light; values from your direction, derived ones via color-mix):
`canvas`, `surface`, `ink`, `ink-2` (secondary text, 75% ink), `ink-3` (quiet text, 65% ink), `line` (divider, 14% ink), `hover` (6% ink), `human`, `human-tint`, `shopper`, `shopper-tint`, `success`, `failure`, `mixed`, `accent`, `accent-tint` (12% accent), `on-accent` (= canvas).
So classes like `bg-canvas bg-surface text-ink text-ink-2 border-line bg-hover text-human bg-human-tint text-shopper bg-shopper-tint text-success text-failure text-mixed bg-accent text-on-accent bg-accent-tint ring-accent outline-accent`.
Fonts: `font-sans` (Source Sans 3 Variable), `font-mono` (IBM Plex Mono).
Type scale utilities (each sets size + line-height + tracking; weight is separate, e.g. `font-[650]`):
`text-title` 36/42 -0.9px, `text-value` 32/36 -0.6px, `text-section` 24/30 -0.4px, `text-pane` 20/26 -0.2px, `text-lead` 18/26, `text-body` 16/24, `text-control` 15/20, `text-data` 15/22, `text-annot` 14/20, `text-tech` 14/21, `text-compact` 13/18 +0.1px.
Radii: `rounded-surface` 12px, `rounded-control` 8px, `rounded-badge` 5px.
Easing: `ease-snap` = cubic-bezier(.2,.8,.2,1), `ease-expand` = cubic-bezier(.2,0,0,1). `tabular-nums` for numbers.
Layout: content container class `.shell` = max-width 1296px (1680px at >=1800px viewport), margin-inline auto, padding-inline 72px (24px under 1280px).

## Shared UI primitives (web/src/components/ui.tsx; import what you need)
```ts
export function Odometer(props: { value: string; animate: boolean; className?: string }): JSX.Element
  // renders the FINAL string; when animate, each digit glyph settles vertically into its slot (320ms), no fake intermediate numbers; aria-label = value; reduced-motion => static
export function AudienceBadge(props: { affects: Affects; size?: "sm" | "md" }): JSX.Element | null
  // "Humans" warm, "AI shoppers" cool, "Both" split warm/cool; null for ""
export function SideLabel(props: { side: "human" | "agent"; children?: ReactNode }): JSX.Element
  // small dot/glyph in side color + text ("Humans (predicted)" / "AI shoppers" by default)
export function EvidenceLine(props: { text: string; side: "human" | "agent" }): JSX.Element
  // splits at the first ": " -> styled prefix (font-[600], side color) + plain rest
export function CopyButton(props: { text: string; label?: string; className?: string }): JSX.Element
  // label default "Copy"; shows "Copied" for 1.6s; aria-live polite
export function ExternalLink(props: { href: string; children: ReactNode; className?: string }): JSX.Element
  // target _blank rel noopener noreferrer + small external glyph
export function Empty(props: { title: string; children?: ReactNode; action?: ReactNode; className?: string }): JSX.Element
  // quiet, intentional empty state (no dashed box with a dash)
export function Skeleton(props: { className?: string }): JSX.Element // static quiet block, no shimmer
export function ScreenHeader(props: { title: string; subtitle: string; aside?: ReactNode }): JSX.Element
  // store host link line (from useApp().report.store), h1 title, subtitle; aside on the right
export function Disclosure(props: { summary: ReactNode; children: ReactNode; defaultOpen?: boolean }): JSX.Element
  // button + region, height animation 160ms ease-snap, reduced-motion aware
export const Icon: { copy; check; external; close; sun; moon; chevron; human; shopper; map; target; arrowLeft } // each: (p: { className?: string }) => JSX.Element, 16px, currentColor, aria-hidden
export function cx(...c: (string | false | null | undefined)[]): string
export function useReducedMotion(): boolean
export function storeTaskName(task: string): string // "c

[... prompt truncated in log ...]
````

### Response

=== FILE: web/src/screens/Fixes.tsx ===
```tsx
import {
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
} from "react";
import {
  AudienceBadge,
  Empty,
  EvidenceLine,
  Icon,
  ScreenHeader,
  SideLabel,
  cx,
  useReducedMotion,
} from "../components/ui";
import { useApp } from "../state";
import type { Fix, Report } from "../types";

const filters = ["All fixes", "Humans", "AI shoppers", "Both"] as const;
const sides = ["human", "agent"] as const;

type Filter = (typeof filters)[number];
type RankedFix = { fix: Fix; rank: number };

const claimExplanations = [
  [
    "heuristic",
    "Page structure check: a rule about the page, not a measurement of people.",
  ],
  ["prediction", "Predicted: a model's prediction for an average viewer."],
  ["behavior", "Observed: what AI shoppers did in the recorded runs."],
  ["intervention", "Tested by editing the page."],
] as const;

function matchesFilter(fix: Fix, filter: Filter): boolean {
  return filter === "All fixes" || fix.affects === filter;
}

function FilterControl({
  fixes,
  value,
  onChange,
}: {
  fixes: Fix[];
  value: Filter;
  onChange: (filter: Filter) => void;
}) {
  const name = useId();

  return (
    <div
      role="radiogroup"
      aria-label="Filter fixes by visitor type"
      className="grid w-full grid-cols-2 gap-1 rounded-surface border border-line bg-surface p-1 sm:inline-flex sm:w-auto"
    >
      {filters.map((filter) => {
        const count = fixes.filter((fix) => matchesFilter(fix, filter)).length;

        return (
          <label key={filter} className="relative cursor-pointer">
            <input
              type="radio"
              name={name}
              value={filter}
              checked={value === filter}
              onChange={() => onChange(filter)}
              className="peer sr-only"
            />
            <span
              className={cx(
                "flex min-h-10 items-center justify-center gap-1 rounded-control px-3",
                "text-control font-[600] whitespace-nowrap tabular-nums sm:px-4",
                "peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-accent",
                "motion-safe:transition-colors motion-safe:duration-100",
                value === filter
                  ? "bg-accent-tint text-accent"
                  : "text-ink-2 hover:bg-hover hover:text-ink",
              )}
            >
              {filter} ({count})
            </span>
          </label>
        );
      })}
    </div>
  );
}

function SourceLabels({ fix }: { fix: Fix }) {
  return (
    <>
      {sides.map((side) => {
        const prefixes = new Set<string>();

        for (const line of fix.evidence[side] ?? []) {
          const separator = line.indexOf(": ");
          if (separator > 0) prefixes.add(line.slice(0, separator));
        }

        return Array.from(prefixes).map((prefix) => (
          <span
            key={`${side}:${prefix}`}
            className={cx(
              "text-annot font-[600]",
              side === "human" ? "text-human" : "text-shopper",
            )}
          >
            {prefix}
          </span>
        ));
      })}
    </>
  );
}

function RowSummary({ fix, selected }: { fix: Fix; selected: boolean }) {
  const hasAction = Boolean(fix.fix.trim());
  const fullText = hasAction ? fix.fix : fix.detail;
  const preview = hasAction
    ? fix.fix
    : fix.detail.split(/(?<=[.!?])\s+/, 1)[0];

  if (!fullText) return null;

  const checkLabel = !hasAction && (
    <span className="font-[600]">What the check says: </span>
  );

  return (
    <span
      className={cx(
        "relative mt-1 grid text-body text-ink-2 [overflow-wrap:anywhere]",
        "motion-safe:transition-[grid-template-rows] motion-safe:duration-[180ms] motion-safe:ease-expand",
        selected
          ? "grid-rows-[minmax(1lh,1fr)]"
          : "grid-rows-[minmax(1lh,0fr)]",
      )}
    >
      {/* Keep the natural height available throughout the closing transition. */}
      <span
        aria-hidden={!selected}
        className={cx(
          "min-h-0 overflow-hidden whitespace-pre-wrap",
          "motion-safe:transition-[visibility] motion-safe:duration-0",
          !selected && "invisible motion-safe:delay-[180ms]",
        )}
      >
        {checkLabel}
        {fullText}
      </span>
      <span
        aria-hidden={selected}
        className={cx(
          "absolute inset-x-0 top-0 line-clamp-1",
          "motion-safe:transition-[visibility] motion-safe:duration-0",
          selected ? "invisible" : "motion-safe:delay-[180ms]",
        )}
      >
        {checkLabel}
        {preview}
      </span>
    </span>
  );
}

function FixList({
  items,
  selectedId,
  inspectorId,
}: {
  items: RankedFix[];
  selectedId: string;
  inspectorId: string;
}) {
  const { setFixId } = useApp();
  const buttons = useRef<(HTMLButtonElement | null)[]>([]);

  function handleKeyDown(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;

    let next: number;
    switch (event.key) {
      case "ArrowDown":
      case "ArrowRight":
        next = Math.min(index + 1, items.length - 1);
        break;
      case "ArrowUp":
      case "ArrowLeft":
        next = Math.max(index - 1, 0);
        break;
      case "Home":
        next = 0;
        break;
      case "End":
        next = items.length - 1;
        break;
      default:
        return;
    }

    event.preventDefault();
    if (next === index) return;

    setFixId(items[next].fix.id);
    const button = buttons.current[next];
    button?.focus({ preventScroll: true });
    button?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }

  return (
    <ol
      role="list"
      aria-label="Ranked fixes"
      className="divide-y divide-line"
    >
      {items.map(({ fix, rank }, index) => {
        const selected = fix.id === selectedId;

        return (
          <li key={fix.id} value={rank}>
            <button
              ref={(node) => {
                buttons.current[index] = node;
              }}
              type="button"
              aria-current={selected ? "true" : undefined}
              aria-controls={inspectorId}
              tabIndex={selected ? 0 : -1}
              onClick={() => setFixId(fix.id)}
              onKeyDown={(event) => handleKeyDown(event, index)}
              className={cx(
                "relative grid w-full cursor-pointer grid-cols-[2rem_minmax(0,1fr)] gap-2",
                "scroll-mt-24 scroll-mb-6 px-4 py-5 text-left sm:gap-3 sm:px-6 sm:py-6",
                "focus-visible:z-10 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent",
                "motion-safe:transition-colors motion-safe:duration-100",
                selected ? "bg-accent-tint" : "hover:bg-hover",
              )}
            >
              {selected && (
                <span
                  aria-hidden="true"
                  className="absolute inset-y-0 left-0 w-1 bg-accent"
                />
              )}

              <span
                className={cx(
                  "text-pane font-[600] tabular-nums",
                  selected ? "text-accent" : "text-ink-3",
                )}
              >
                <span className="sr-only">Rank </span>
                {rank}
              </span>

              <span className="min-w-0 [overflow-wrap:anywhere]">
                <span className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1">
                  <span className="min-w-0 flex-1 basis-40 text-pane font-[650] text-ink">
                    {fix.title}
                  </span>
                  <AudienceBadge affects={fix.affects} size="sm" />
                </span>

                <RowSummary fix={fix} selected={selected} />

                <span className="mt-3 flex flex-wrap items-baseline gap-x-4 gap-y-1 empty:hidden">
                  <SourceLabels fix={fix} />
                  {fix.where && (
                    <span className="text-annot font-[450] text-ink-2 sm:ml-auto">
                      Where: {fix.where}
                    </span>
                  )}
                </span>
              </span>
            </button>
          </li>
        );
      })}
    </ol>
  );
}

function Evidence({ fix }: { fix: Fix }) {
  const explanations = claimExplanations.filter(([claim]) =>
    fix.claims.includes(claim),
  );
  const groups = sides.filter((side) => (fix.evidence[side]?.length ?? 0) > 0);

  if (!groups.length && !explanations.length && !fix.verified) return null;

  return (
    <section className="space-y-4 border-t border-line pt-5">
      <h3 className="text-body font-[650] text-ink">Evidence</h3>

      {groups.map((side) => (
        <div key={side} className="space-y-2">
          <SideLabel side={side} />
          <ul className="space-y-2 text-annot font-[450] text-ink-2">
            {fix.evidence[side]?.map((text, index) => (
              <li key={`${side}:${index}`}>
                <EvidenceLine text={text} side={side} />
              </li>
            ))}
          </ul>
        </div>
      ))}

      {explanations.length > 0 && (
        <div className="space-y-2 text-annot font-[450] text-ink-2">
          {explanations.map(([claim, explanation]) => (
            <p key={claim}>{explanation}</p>
          ))}
        </div>
      )}

      {fix.verified && (
        <p className="text-annot font-[450] text-ink-2">
          <span className="font-[600] text-ink">Checked by rerun:</span>{" "}
          {fix.verified}
        </p>
      )}
    </section>
  );
}

function InspectorContent({
  item,
  total,
}: {
  item: RankedFix;
  total: number;
}) {
  const { setFocus, go } = useApp();
  const { fix, rank } = item;
  const hasAction = Boolean(fix.fix.trim());

  return (
    <div className="space-y-5 p-5 [overflow-wrap:anywhere] sm:p-6">
      <header className="space-y-3">
        <h2 className="text-section font-[650] text-ink">{fix.title}</h2>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-annot font-[450] text-ink-2">
          <AudienceBadge affects={fix.affects} />
          <span className="tabular-nums">
            Rank {rank} of {total}
          </span>
          {fix.severity && <span>Severity: {fix.severity}</span>}
        </div>
      </header>

      <section className="space-y-1">
        <h3 className="text-body font-[650] text-ink">
          {hasAction ? "What to change" : "What the check says"}
        </h3>
        <p className="text-body whitespace-pre-wrap text-ink">
          {hasAction ? fix.fix : fix.detail}
        </p>
      </section>

      <section className="space-y-1">
        <h3 className="text-body font-[650] text-ink">Where</h3>
        <p className="text-body whitespace-pre-wrap text-ink-2">
          {fix.where || "No specific page location was recorded for this fix."}
        </p>
      </section>

      {hasAction && (
        <section className="space-y-1">
          <h3 className="text-body font-[650] text-ink">Why</h3>
          <p className="text-body whitespace-pre-wrap text-ink-2">
            {fix.detail}
          </p>
        </section>
      )}

      <Evidence fix={fix} />

      {fix.bbox != null && (
        <button
          type="button"
          onClick={() => {
            setFocus({ kind: "fix", fixId: fix.id });
            go("page");
          }}
          className={cx(
            "flex min-h-11 w-full cursor-pointer items-center justify-center gap-2",
            "rounded-control bg-accent px-4 py-3 text-control font-[600] text-on-accent",
            "hover:brightness-105 active:brightness-95",
            "focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-accent",
            "motion-safe:transition-[filter] motion-safe:duration-100",
          )}
        >
          <Icon.target />
          Show on page
        </button>
      )}
    </div>
  );
}

function Inspector({
  item,
  total,
  id,
}: {
  item: RankedFix;
  total: number;
  id: string;
}) {
  const reducedMotion = useReducedMotion();
  const previous = useRef(item);
  const pane = useRef<HTMLElement>(null);
  const incoming = useRef<HTMLDivElement>(null);
  const outgoing = useRef<HTMLDivElement>(null);
  const [leaving, setLeaving] = useState<RankedFix | null>(null);

  useLayoutEffect(() => {
    if (previous.current.fix.id === item.fix.id) return;

    setLeaving(reducedMotion ? null : previous.current);
    previous.current = item;
    if (pane.current) pane.current.scrollTop = 0;
  }, [item, reducedMotion]);

  useLayoutEffect(() => {
    if (!leaving) return;

    const from = outgoing.current;
    const to = incoming.current;

    if (reducedMotion || !from?.animate || !to?.animate) {
      setLeaving(null);
      return;
    }

    // Only the incoming inspector is interactive or exposed to assistive tech.
    from.inert = true;
    const timing = { duration: 100, easing: "ease-out" };
    const fadeOut = from.animate([{ opacity: 1 }, { opacity: 0 }], timing);
    const fadeIn = to.animate([{ opacity: 0 }, { opacity: 1 }], timing);

    fadeOut.onfinish = () => setLeaving(null);

    return () => {
      fadeOut.onfinish = null;
      fadeOut.cancel();
      fadeIn.cancel();
    };
  }, [leaving, reducedMotion]);

  return (
    <aside
      ref={pane}
      id={id}
      aria-label={`Fix details: ${item.fix.title}`}
      tabIndex={0}
      className={cx(
        "relative min-w-0 scroll-mt-24 self-start border-t border-line",
        "md:sticky md:top-24 md:max-h-[calc(100dvh-7.5rem)] md:overflow-y-auto md:border-t-0",
        "focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent",
      )}
    >
      <div ref={incoming}>
        <InspectorContent item={item} total={total} />
      </div>
      {leaving && !reducedMotion && (
        <div
          ref={outgoing}
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 overflow-hidden"
        >
          <InspectorContent item={leaving} total={total} />
        </div>
      )}
    </aside>
  );
}

function FixWorkspace({ report }: { report: Report }) {
  const { fixId, setFixId } = useApp();
  const [filter, setFilter] = useState<Filter>("All fixes");
  const inspectorId = useId();

  // Assign ranks before filtering so an audience view never renumbers fixes.
  const ranked = useMemo(
    () => report.fixes.map((fix, index) => ({ fix, rank: index + 1 })),
    [report.fixes],
  );
  const visible = ranked.filter(({ fix }) => matchesFilter(fix, filter));
  const selected = visible.find(({ fix }) => fix.id === fixId) ?? visible[0];
  const selectedId = selected?.fix.id;

  useEffect(() => {
    // An empty filter preserves the last selection for the return to All fixes.
    if (selectedId != null && selectedId !== fixId) setFixId(selectedId);
    if (!ranked.length && fixId != null) setFixId(null);
  }, [fixId, ranked.length, selectedId, setFixId]);

  return (
    <div className="shell pb-12">
      <ScreenHeader
        title="What to fix first"
        subtitle="One ranked list of changes for people and AI shoppers, with the evidence behind each."
      />

      <div className="mt-6">
        <FilterControl fixes={report.fixes} value={filter} onChange={setFilter} />
      </div>

      <div
        className={cx(
          "mt-4 grid overflow-clip rounded-surface border border-line bg-surface",
          selected && "md:grid-cols-[minmax(0,3fr)_minmax(20rem,2fr)]",
        )}
      >
        <div className={cx("min-w-0", selected && "md:border-r md:border-line")}>
          {selected ? (
            <FixList
              items={visible}
              selectedId={selected.fix.id}
              inspectorId={inspectorId}
            />
          ) : (
            <div role="status">
              <Empty
                className="p-8"
                title={
                  ranked.length
                    ? "No fixes were reported for this visitor type."
                    : "No fixes were reported for this store."
                }
              />
            </div>
          )}

          {report.shared_count === 0 && (
            <p className="border-t border-line px-4 py-5 text-body text-ink-2 sm:px-6">
              {report.no_shared_text}
            </p>
          )}
        </div>

        {selected && (
          <Inspector id={inspectorId} item={selected} total={ranked.length} />
        )}
      </div>
    </div>
  );
}

export default function Fixes() {
  const { report } = useApp();

  return report ? (
    <FixWorkspace key={report.store.slug} report={report} />
  ) : null;
}
```


---

## 2B. Code: Overview + TribeChart

_2026-12-12 08:46 UTC, model `gpt-6.3-astra`, reasoning effort high_

### Prompt

````
## YOUR TASK: the Overview screen
Write `web/src/screens/Overview.tsx` (default export, no props) and `web/src/components/TribeChart.tsx`.

Overview, per your direction's Screen 1: ScreenHeader ("Your store has two kinds of visitors" / your subhead). Then the 8+4 column composition:
- Left: one connected working surface with two panes (Humans (predicted) | AI shoppers) and a quiet central seam. Each pane shows a crop preview of the real page image (gaze image left, screenshot right) at the SAME source crop: centered on the first placeable click in page order (smallest y), clamped to the image; if no clicks, the top of the page. Implement the crop with a fixed-height (e.g. 300px) overflow-hidden box containing the full-width image translated by -cropY*scale; draw the click boxes on the right crop (outcome color, solid/dashed/double per your spec) and nothing invented on the left. Below the human preview: "Predicted gaze (Foveacast)", your caveat line, `{human.n_findings} findings` (singular when 1), and, ONLY when `report.human.tribe` is non-null, a "View regional predictions" Disclosure that renders `<TribeChart tribe={report.human.tribe} />` full width below the surface. Below the shopper preview: per-store numbers from `report.bench`: "{successes} of {runs} runs succeeded" per channel, then the tokens comparison as two big values with Odometer (Browser `mean_tokens` vs MCP `mean_tokens`, labelled "Mean tokens per run"), plus a compact row for median turns and median time per channel. Click empty states: if `agent.clicks` is empty and `agent.click_steps` === 0 say "AI shoppers didn't click on this page." + "They read the page and opened the plan page directly." ONLY if every browser run's steps contain no Click step and a step's url_after leaves the store host (check from report.agent.runs); if click_steps > 0 say "AI shoppers clicked, but the page positions weren't saved." with a "View the recorded steps" button (go("runs")). Primary action at the bottom of the surface: "Compare the page side by side" -> sets focus to {kind:"y", y: cropY} and go("page").
- Right (4 cols): the "Fix this first" inspector for `report.fixes[0]`: AudienceBadge, title (text-section), What to change / What the check says (see corrections), evidence lines (EvidenceLine per side), "Review fixes ({n})" -> setFixId(fixes[0].id); go("fixes"). Then the shared-finding line: if `report.shared_count === 0` show `report.no_shared_text` plainly. If no fixes: "No fixes were reported for this store."
- Under everything, a quiet full-width strip "Across all four stores" using `index.bench.overall`: browser vs MCP mean tokens, median seconds, total cost, median turns, each with the run counts and the model. Numbers from the data only.
- Numbers use Odometer with `animate={firstView}`.

TribeChart: small multiples, one row per `tribe.regions[i]` (exact `name`), shared x axis `tribe.seconds` (label "Seconds into the scroll"), common y scale across regions with a zero reference line, linked hover cursor across all rows showing the values at that second (2 decimals, labelled "z"). Pure SVG, responsive width (ResizeObserver), warm `human` stroke. Always render above/below it: "Predicted brain-region activity" heading, `tribe.caption` and "Stimulus: {tribe.stimulus}". No emotion words, no brain illustration.


## Shared design tokens (Tailwind v4 `@theme`, defined in web/src/index.css; every file uses these class names)
Colors (CSS variables switch between dark and light; values from your direction, derived ones via color-mix):
`canvas`, `surface`, `ink`, `ink-2` (secondary text, 75% ink), `ink-3` (quiet text, 65% ink), `line` (divider, 14% ink), `hover` (6% ink), `human`, `human-tint`, `shopper`, `shopper-tint`, `success`, `failure`, `mixed`, `accent`, `accent-tint` (12% accent), `on-accent` (= canvas).
So classes like `bg-canvas bg-surface text-ink text-ink-2 border-line bg-hover text-human bg-human-tint text-shopper bg-shopper-tint text-success text-failure text-mixed bg-accent text-on-accent bg-accent-tint ring-accent outline-accent`.
Fonts: `font-sans` (Source Sans 3 Variable), `font-mono` (IBM Plex Mono).
Type scale utilities (each sets size + line-height + tracking; weight is separate, e.g. `font-[650]`):
`text-title` 36/42 -0.9px, `text-value` 32/36 -0.6px, `text-section` 24/30 -0.4px, `text-pane` 20/26 -0.2px, `text-lead` 18/26, `text-body` 16/24, `text-control` 15/20, `text-data` 15/22, `text-annot` 14/20, `text-tech` 14/21, `text-compact` 13/18 +0.1px.
Radii: `rounded-surface` 12px, `rounded-control` 8px, `rounded-badge` 5px.
Easing: `ease-snap` = cubic-bezier(.2,.8,.2,1), `ease-expand` = cubic-bezier(.2,0,0,1). `tabular-nums` for numbers.
Layout: content container class `.shell` = max-width 1296px (1680px at >=1800px viewport), margin-inline auto, padding-inline 72px (24px under 1280px).

## Shared UI primitives (web/src/components/ui.tsx; import what you need)
```ts
export function Odometer(props: { value: string; animate: boolean; className?: string }): JSX.Element
  // renders the FINAL string; when animate, each digit glyph settles vertically into its slot (320ms), no fake intermediate numbers; aria-label = value; reduced-motion => static
export function AudienceBadge(props: { affects: Affects; size?: "sm" | "md" }): JSX.Element | null
  // "Humans" warm, "AI shoppers" cool, "Both" split warm/cool; null for ""
export function SideLabel(props: { side: "human" | "agent"; children?: ReactNode }): JSX.Element
  // small dot/glyph in side color + text ("Humans (predicted)" / "AI shoppers" by default)
export function EvidenceLine(props: { text: string; side: "human" | "agent" }): JSX.Element
  // splits at the first ": " -> styled prefix (font-[600], side color) + plain rest
export function CopyButton(props: { text: string; label?: string; className?: string }): JSX.Element
  // label default "Copy"; shows "Copied" for 1.6s; aria-live polite
export function ExternalLink(props: { href: string; children: ReactNode; classN

[... prompt truncated in log ...]
````

### Response

=== FILE: web/src/screens/Overview.tsx ===
```tsx
import { useLayoutEffect, useRef, useState } from "react";
import { assetUrl, fmtTurns } from "../data";
import { useApp } from "../state";
import type { Click, Report, StoreChannel } from "../types";
import { TribeChart } from "../components/TribeChart";
import {
  AudienceBadge,
  Disclosure,
  Empty,
  EvidenceLine,
  Icon,
  Odometer,
  ScreenHeader,
  SideLabel,
  Skeleton,
  cx,
} from "../components/ui";

const PREVIEW_HEIGHT = 300;
const channels = ["browser", "mcp"] as const;
const channelNames = { browser: "Browser", mcp: "MCP" };
const tokenFormat = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 });
const timeFormat = new Intl.NumberFormat("en-US", {
  minimumFractionDigits: 1,
  maximumFractionDigits: 2,
});

const focusRing = "focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-accent";
const textButton = cx(
  "inline-flex min-h-10 items-center rounded-control text-control font-[600] text-accent",
  "hover:underline underline-offset-4",
  focusRing,
);

const outcomes = {
  success: { label: "Successful runs", color: "text-success", border: "border-2 border-solid" },
  failure: { label: "Failed runs", color: "text-failure", border: "border-2 border-dashed" },
  mixed: { label: "Both", color: "text-mixed", border: "border-4 border-double" },
} as const;

function Metric({ value, className }: { value: number | string; className?: string }) {
  const { firstView } = useApp();
  return (
    <Odometer
      value={String(value)}
      animate={firstView}
      className={cx("tabular-nums", className)}
    />
  );
}

function openedPlanDirectly(report: Report): boolean {
  const runs = report.agent.runs.filter((run) => run.channel === "browser");
  const host = report.store.host.toLowerCase();

  return runs.length > 0 && runs.every(({ steps }) => {
    const clicked = steps.some((step) =>
      /^click\b/i.test(step.label.trim()) ||
      /(?:^|[._-])click(?:$|[._-])/i.test(step.tool) ||
      Boolean(step.clicked?.trim()),
    );
    if (clicked) return false;

    return steps.some(({ url_after }) => {
      if (!url_after) return false;
      try {
        const url = new URL(url_after);
        return (url.protocol === "https:" || url.protocol === "http:") &&
          url.host.toLowerCase() !== host;
      } catch {
        return false;
      }
    });
  });
}

function OutcomeMark({ outcome }: { outcome: Click["outcome"] }) {
  if (outcome === "success") return <Icon.check className="size-3.5" />;
  if (outcome === "failure") return <Icon.close className="size-3.5" />;
  return (
    <svg aria-hidden="true" viewBox="0 0 16 16" className="size-3.5" fill="currentColor">
      <circle cx="8" cy="8" r="5.5" fill="none" stroke="currentColor" strokeWidth="1.5" />
      <path d="M8 2.5a5.5 5.5 0 0 0 0 11Z" />
    </svg>
  );
}

function ClickBox({ click, scale, cropY }: { click: Click; scale: number; cropY: number }) {
  const { bbox, outcome } = click;
  const style = outcomes[outcome];
  const top = (bbox.y - cropY) * scale;
  const height = bbox.h * scale;
  if (top >= PREVIEW_HEIGHT || top + height <= 0) return null;

  return (
    <div
      className={cx(
        "pointer-events-none absolute rounded-[3px] border-current",
        "shadow-[0_0_0_1px_var(--color-surface),inset_0_0_0_1px_var(--color-surface)]",
        style.color,
        style.border,
      )}
      style={{ left: bbox.x * scale, top, width: bbox.w * scale, height }}
    >
      <span className="sr-only">{click.text}: {style.label}</span>
      <span
        aria-hidden="true"
        className="absolute right-0 grid size-5 translate-x-1/3 place-items-center rounded-full bg-surface"
        style={{ top: Math.max(-10, -top) }}
      >
        <OutcomeMark outcome={outcome} />
      </span>
    </div>
  );
}

interface PreviewProps {
  report: Report;
  side: "human" | "agent";
  scale: number;
  cropY: number;
  clicks: Click[];
}

function Preview({ report, side, scale, cropY, clicks }: PreviewProps) {
  const [status, setStatus] = useState<"loading" | "ready" | "error">("loading");
  const [attempt, setAttempt] = useState(0);
  const human = side === "human";
  const { images, store } = report;
  const file = human ? images.gaze : images.screenshot;
  const usable = file && images.width && images.height && (!human || report.human.has_scan);

  const unavailable = human
    ? !report.human.has_scan
      ? "No human prediction is available for this store."
      : "Predicted gaze (Foveacast) is unavailable for this page."
    : "The store screenshot couldn’t be loaded.";

  return (
    <div
      className="relative isolate overflow-hidden rounded-control bg-canvas ring-1 ring-inset ring-line"
      style={{ height: PREVIEW_HEIGHT }}
    >
      {!usable || !file || status === "error" ? (
        <div className="grid h-full place-items-center px-5 text-center">
          <Empty
            title={status === "error" && human ? "The prediction image couldn’t be loaded." : unavailable}
            action={status === "error" ? (
              <button
                type="button"
                className={textButton}
                onClick={() => {
                  setStatus("loading");
                  setAttempt((value) => value + 1);
                }}
              >
                Try again
              </button>
            ) : undefined}
          />
        </div>
      ) : (
        <>
          {(status === "loading" || scale === 0) && (
            <div role="status" className="absolute inset-0">
              <Skeleton className="h-full w-full" />
              <span className="sr-only">
                {human ? "Loading predicted gaze (Foveacast)…" : "Loading the store page…"}
              </span>
            </div>
          )}
          <img
            key={attempt}
            src={assetUrl(store.slug, file)}
            alt={human
              ? `Predicted gaze (Foveacast) on ${store.name}’s page`
              : `${store.name}’s store page`}
            decoding="async"
            draggable={false}
            onLoad={() => setStatus("ready")}
            onError={() => setStatus("error")}
            className={cx(
              "absolute inset-x-0 top-0 block w-full max-w-none select-none",
              (status !== "ready" || scale === 0) && "invisible",
            )}
            style={{
              height: (images.height ?? 0) * scale,
              transform: `translateY(${-cropY * scale}px)`,
            }}
          />
          {!human && status === "ready" && scale > 0 && clicks.map((click, i) => (
            <ClickBox key={i} click={click} scale={scale} cropY={cropY} />
          ))}
        </>
      )}
    </div>
  );
}

function ClickSummary({ report }: { report: Report }) {
  const { go, setRunIds } = useApp();
  const { clicks, click_steps } = report.agent;

  if (!clicks.length) {
    return (
      <div className="text-annot text-ink-2">
        {click_steps > 0 ? (
          <>
            <p>AI shoppers clicked, but the page positions weren't saved.</p>
            <button
              type="button"
              className={textButton}
              onClick={() => { setRunIds(null); go("runs"); }}
            >
              View the recorded steps
            </button>
          </>
        ) : (
          <>
            <p>AI shoppers didn't click on this page.</p>
            {openedPlanDirectly(report) && (
              <p className="mt-1">They read the page and opened the plan page directly.</p>
            )}
          </>
        )}
      </div>
    );
  }

  const present = new Set(clicks.map((click) => click.outcome));
  return (
    <div className="flex flex-wrap gap-x-3 gap-y-1 text-annot text-ink-2">
      {(["success", "failure", "mixed"] as const).filter((key) => present.has(key)).map((key) => (
        <span key={key} className="inline-flex items-center gap-1">
          <span className={outcomes[key].color}><OutcomeMark outcome={key} /></span>
          {outcomes[key].label}
        </span>
      ))}
    </div>
  );
}

function StoreComparison({ bench }: { bench: Report["bench"] }) {
  const available = channels.flatMap((channel) => {
    const data = bench[channel];
    return data ? [{ channel, data }] : [];
  });

  return (
    <div className="mt-4 border-t border-line pt-4">
      {available.length < 2 && (
        <p className="mb-3 text-annot text-ink-2">A channel comparison isn’t available for this store.</p>
      )}
      {available.length > 0 && (
        <div className="grid grid-cols-2 gap-x-4 gap-y-2">
          {available.map(({ channel, data }) => (
            <div key={channel}>
              <h3 className="text-data font-[600] text-ink">{channelNames[channel]}</h3>
              <p className="text-annot text-ink-2">
                <Metric value={data.successes} /> of <Metric value={data.runs} />{" "}
                {data.runs === 1 ? "run" : "runs"} succeeded
              </p>
            </div>
          ))}
          <p className="col-span-full mt-1 text-annot font-[550] text-ink-2">Mean tokens per run</p>
          {available.map(({ channel, data }) => (
            <ChannelValues key={channel} label={channelNames[channel]} data={data} />
          ))}
        </div>
      )}
    </div>
  );
}

function ChannelValues({ label, data }: { label: string; data: StoreChannel }) {
  return (
    <div className="min-w-0">
      <span className="sr-only">{label}, mean tokens per run: </span>
      <Metric value={tokenFormat.format(data.mean_tokens)} className="text-value font-[650] text-ink" />
      <p className="mt-2 flex flex-wrap gap-x-1 text-annot text-ink-2">
        <span>Median: <Metric value={fmtTurns(data.median_turns)} /> turns</span>
        <span aria-hidden="true">·</span>
        <span><span className="sr-only">Median time: </span><Metric value={`${timeFormat.format(data.median_seconds)}s`} /></span>
      </p>
    </div>
  );
}

function PairedSurface({ report }: { report: Report }) {
  const { go, setFocus } = useApp();
  const measure = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  const { human, images, agent } = report;
  const pageWidth = images.width ?? 0;
  const pageHeight = images.height ?? 0;

  useLayoutEffect(() => {
    const node = measure.current;
    if (!node) return;
    const update = () => setWidth(node.getBoundingClientRect().width);
    update();
    const observer = new ResizeObserver(update);
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  const scale = pageWidth > 0 ? width / pageWidth : 0;
  const placeable = agent.clicks.filter(({ bbox: b }) =>
    [b.x, b.y, b.w, b.h].every(Number.isFinite) &&
    b.w > 0 && b.h > 0 && b.x < pageWidth && b.y < pageHeight &&
    b.x + b.w > 0 && b.y + b.h > 0,
  );
  const first = placeable.reduce<Click | undefined>(
    (best, click) => !best || click.bbox.y < best.bbox.y ? click : best,
    undefined,
  );
  const visibleHeight = scale > 0 ? PREVIEW_HEIGHT / scale : 0;
  const cropY = first && scale > 0
    ? Math.max(0, Math.min(
        first.bbox.y + first.bbox.h / 2 - visibleHeight / 2,
        pageHeight - visibleHeight,
      ))
    : 0;
  const preview = { report, scale, cropY, clicks: placeable };

  return (
    <section aria-label="Visitor comparison" className="min-w-0 rounded-surface border border-line bg-surface">
      <div className="p-4 sm:p-5">
        <div className="relative grid gap-6 md:grid-cols-2 md:gap-8">
          <div aria-hidden="true" className="absolute inset-y-0 left-1/2 hidden w-px bg-line md:block" />
          <section ref={measure} className="min-w-0">
            <h2 className="mb-4 text-pane font-[650]"><SideLabel side="human" /></h2>
            <Preview {...preview} side="human" />
            <h3 className="mt-4 text-body font-[600] text-human">Predicted gaze (Foveacast)</h3>
            {human.has_scan && (
              <>
                <p className="mt-1 max-w-[36ch] text-body text-ink-2">
                  A prediction for an average viewer, not a measurement of your visitors.
                </p>
                <p className="mt-4 text-data font-[550]">
                  <Metric value={human.n_findings} /> {human.n_findings === 1 ? "finding" : "findings"}
                </p>
              </>
            )}
          </section>
          <section className="min-w-0 border-t border-line pt-5 md:border-0 md:pt-0">
            <h2 className="mb-4 text-pane font-[650]"><SideLabel side="agent" /></h2>
            <Preview {...preview} side="agent" />
            <h3 className="mt-4 mb-1 text-body font-[600] text-shopper">Browser clicks</h3>
            <ClickSummary report={report} />
            <StoreComparison bench={report.bench} />
          </section>
        </div>
        {human.tribe !== null && (
          <div className="mt-4 w-full border-t border-line pt-3">
            <Disclosure summary="View regional predictions">
              <TribeChart tribe={human.tribe} />
            </Disclosure>
          </div>
        )}
      </div>
      <div className="flex justify-center border-t border-line px-4 py-4">
        <button
          type="button"
          className={cx(
            "inline-flex min-h-11 w-full items-center justify-center rounded-control bg-accent px-5 py-2",
            "text-control font-[600] text-on-accent hover:brightness-105 sm:w-auto",
            focusRing,
          )}
          onClick={() => { setFocus({ kind: "y", y: cropY }); go("page"); }}
        >
          Compare the page side by side
        </button>
      </div>
    </section>
  );
}

function FirstFix({ report }: { report: Report }) {
  const { go, setFixId } = useApp();
  const { fixes, shared_count, no_shared_text } = report;
  const first = fixes[0];
  const hasAction = Boolean(first?.fix.trim());
  const hasEvidence = first && (first.evidence.human?.length || first.evidence.agent?.length);

  return (
    <aside aria-labelledby="first-fix-title" className="min-w-0 rounded-surface border border-line bg-surface p-5 sm:p-6">
      <h2 id="first-fix-title" className="text-pane font-[650]">Fix this first</h2>
      {!first ? (
        <p className="mt-4 text-body text-ink-2">No fixes were reported for this store.</p>
      ) : (
        <>
          <div className="mt-5 flex flex-wrap items-center gap-3">
            <span className="text-annot font-[550] text-ink-2">
              Rank <Metric value={fixes.indexOf(first) + 1} />
            </span>
            <AudienceBadge affects={first.affects} />
          </div>
          <h3 className="mt-3 text-section font-[650] [overflow-wrap:anywhere]">{first.title}</h3>
          <dl className="mt-5 space-y-4 [overflow-wrap:anywhere]">
            <div>
              <dt className="text-data font-[600]">{hasAction ? "What to change" : "What the check says"}</dt>
              <dd className="mt-1 whitespace-pre-line text-body text-ink-2">{hasAction ? first.fix : first.detail}</dd>
            </div>
            {hasAction && first.detail && (
              <div>
                <dt className="text-data font-[600]">Why</dt>
                <dd className="mt-1 whitespace-pre-line text-body text-ink-2">{first.detail}</dd>
              </div>
            )}
          </dl>
          {Boolean(hasEvidence) && (
            <div className="mt-5 space-y-2 border-t border-line pt-4 [overflow-wrap:anywhere]">
              <h4 className="text-data font-[600]">Evidence</h4>
              {(["human", "agent"] as const).map((side) =>
                first.evidence[side]?.map((text, index) => (
                  <EvidenceLine key={`${side}-${index}`} side={side} text={text} />
                )),
              )}
            </div>
          )}
          <button
            type="button"
            className={cx(
              "mt-6 min-h-10 w-full rounded-control border border-line px-4 py-2",
              "text-control font-[600] text-accent hover:bg-hover",
              focusRing,
            )}
            onClick={() => { setFixId(first.id); go("fixes"); }}
          >
            Review fixes (<Metric value={fixes.length} />)
          </button>
        </>
      )}
      {shared_count === 0 && no_shared_text && (
        <p className="mt-4 text-annot text-ink-2">{no_shared_text}</p>
      )}
    </aside>
  );
}

function OverallBench() {
  const { index } = useApp();
  return (
    <section aria-labelledby="overall-heading" className="border-y border-line py-5">
      <h2 id="overall-heading" className="text-pane font-[600]">Across all four stores</h2>
      <div className="mt-4 divide-y divide-line">
        {channels.map((channel) => {
          const data = index.bench.overall[channel];
          const metrics = [
            { label: "Mean tokens per run", value: tokenFormat.format(data.mean_tokens) },
            { label: "Median time", value: `${timeFormat.format(data.median_seconds)}s` },
            { label: <>Total cost (<Metric value={data.runs} /> {data.runs === 1 ? "run" : "runs"})</>, value: `$${data.cost_usd.toFixed(4)}` },
            { label: "Median turns", value: fmtTurns(data.median_turns) },
          ];
          return (
            <div key={channel} className="grid items-center gap-4 py-4 first:pt-0 last:pb-0 lg:grid-cols-[minmax(220px,1.3fr)_4fr]">
              <div>
                <h3 className="text-data font-[600]">{channelNames[channel]}</h3>
                <p className="font-mono text-tech text-ink-2 [overflow-wrap:anywhere]">{data.model}</p>
              </div>
              <dl className="grid grid-cols-2 gap-4 sm:grid-cols-4">
                {metrics.map(({ label, value }, i) => (
                  <div key={i}>
                    <dt className="text-annot text-ink-2">{label}</dt>
                    <dd className="mt-1 text-lead font-[600]"><Metric value={value} /></dd>
                  </div>
                ))}
              </dl>
            </div>
          );
        })}
      </div>
    </section>
  );
}

export default function Overview() {
  const { report } = useApp();
  if (!report) return null;

  return (
    <div className="space-y-8 text-ink">
      <ScreenHeader
        title="Your store has two kinds of visitors"
        subtitle="Compare predictions for people with AI shopper runs. Start with one ranked list of fixes."
      />
      <div className="grid items-start gap-4 xl:grid-cols-12 xl:gap-6">
        <div className="min-w-0 xl:col-span-8">
          <PairedSurface key={report.store.slug} report={report} />
        </div>
        <div className="min-w-0 xl:col-span-4">
          <FirstFix report={report} />
        </div>
      </div>
      <OverallBench />
    </div>
  );
}
```

=== FILE: web/src/components/TribeChart.tsx ===
```tsx
import {
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import type { KeyboardEvent, PointerEvent } from "react";
import type { Report } from "../types";
import { cx } from "./ui";

type Tribe = NonNullable<Report["human"]["tribe"]>;

interface TribeChartProps {
  tribe: Tribe;
}

const PLOT_HEIGHT = 96;
const VERTICAL_PADDING = 8;
const AXIS_HEIGHT = 32;
const LEFT = 32;
const RIGHT = 16;
const TICK_GAP = 60;

interface Sample {
  index: number;
  second: number;
  x: number;
}

interface Trace {
  name: string;
  values: number[];
  path: string;
  isolated: { x: number; y: number }[];
}

interface ChartGeometry {
  samples: Sample[];
  ticks: Sample[];
  traces: Trace[];
  zeroY: number;
  y: (value: number) => number;
  left: number;
  right: number;
}

function formatZ(value: number): string {
  const formatted = value.toFixed(2);
  return formatted === "-0.00" ? "0.00" : formatted;
}

/** Keep tick labels on actual samples, including both ends of the recording. */
function selectTicks(samples: Sample[]): Sample[] {
  if (samples.length < 2) return samples;

  const first = samples[0];
  const last = samples[samples.length - 1];
  const ticks = [first];

  for (let i = 1; i < samples.length - 1; i += 1) {
    const sample = samples[i];
    const previous = ticks[ticks.length - 1];
    const labelSpace = Math.max(
      TICK_GAP,
      (String(previous.second).length + String(sample.second).length) * 4 + 16,
    );
    const endSpace = Math.max(
      TICK_GAP,
      (String(last.second).length + String(sample.second).length) * 4 + 16,
    );

    if (sample.x - previous.x >= labelSpace && last.x - sample.x >= endSpace) {
      ticks.push(sample);
    }
  }

  if (last.x - first.x >= TICK_GAP) ticks.push(last);
  return ticks;
}

function buildGeometry(tribe: Tribe, width: number): ChartGeometry | null {
  const { regions, seconds } = tribe;
  if (width <= LEFT + RIGHT || !regions.length || !seconds.length) return null;

  // Keep each sample's original index when looking up the corresponding region value.
  const times = seconds
    .map((second, index) => ({ second, index }))
    .filter(({ second }) => Number.isFinite(second))
    .sort((a, b) => a.second - b.second || a.index - b.index);

  if (!times.length) return null;

  const left = LEFT;
  const right = width - RIGHT;
  const start = times[0].second;
  const duration = times[times.length - 1].second - start;
  const samples = times.map(({ index, second }) => ({
    index,
    second,
    x: duration > 0
      ? left + ((second - start) / duration) * (right - left)
      : (left + right) / 2,
  }));

  // Use one symmetric domain for every row. Zero stays in the same position
  // even when a particular region has values on only one side of its average.
  let extent = 0;
  let hasValues = false;
  for (const region of regions) {
    for (const { index } of samples) {
      const value = region.values[index];
      if (!Number.isFinite(value)) continue;
      hasValues = true;
      extent = Math.max(extent, Math.abs(value));
    }
  }
  if (!hasValues) return null;

  const zeroY = PLOT_HEIGHT / 2;
  const halfRange = zeroY - VERTICAL_PADDING;
  const y = (value: number) => extent > 0
    ? zeroY - (value / extent) * halfRange
    : zeroY;

  const traces = regions.map(({ name, values }): Trace => {
    const commands: string[] = [];
    const isolated: Trace["isolated"] = [];
    let segmentLength = 0;
    let lastPoint: { x: number; y: number } | null = null;

    const endSegment = () => {
      if (segmentLength === 1 && lastPoint) isolated.push(lastPoint);
      segmentLength = 0;
      lastPoint = null;
    };

    for (const sample of samples) {
      const value = values[sample.index];
      if (!Number.isFinite(value)) {
        // A gap in the supplied series is not an interpolated observation.
        endSegment();
        continue;
      }
      const point = { x: sample.x, y: y(value) };
      commands.push(`${segmentLength === 0 ? "M" : "L"}${point.x},${point.y}`);
      lastPoint = point;
      segmentLength += 1;
    }
    endSegment();

    return { name, values, path: commands.join(" "), isolated };
  });

  return { samples, traces, zeroY, y, left, right, ticks: selectTicks(samples) };
}

function nearestSample(samples: Sample[], x: number): number {
  let low = 0;
  let high = samples.length - 1;

  while (low < high) {
    const middle = Math.floor((low + high) / 2);
    if (samples[middle].x < x) low = middle + 1;
    else high = middle;
  }

  if (low === 0) return 0;
  return x - samples[low - 1].x <= samples[low].x - x ? low - 1 : low;
}

interface RowProps {
  trace: Trace;
  geometry: ChartGeometry;
  width: number;
  active: Sample | null;
}

function RegionRow({ trace, geometry, width, active }: RowProps) {
  const { left, right, zeroY, y, ticks } = geometry;
  const value = active ? trace.values[active.index] : undefined;
  const hasValue = value !== undefined && Number.isFinite(value);

  return (
    <div className="py-3 first:pt-0">
      <div className="mb-1 flex min-h-6 items-baseline justify-between gap-3">
        <span className="min-w-0 text-data font-[550] text-ink [overflow-wrap:anywhere]">
          {trace.name}
        </span>
        <span className="shrink-0 text-data font-[600] tabular-nums text-human">
          {active && hasValue && value !== undefined ? `${formatZ(value)} z` : null}
        </span>
      </div>

      <svg
        aria-hidden="true"
        width={width}
        height={PLOT_HEIGHT}
        viewBox={`0 0 ${width} ${PLOT_HEIGHT}`}
        className="block w-full overflow-visible"
        fill="none"
      >
        {ticks.map((tick) => (
          <line
            key={tick.index}
            x1={tick.x}
            x2={tick.x}
            y1={VERTICAL_PADDING}
            y2={PLOT_HEIGHT - VERTICAL_PADDING}
            stroke="currentColor"
            className="text-line"
            strokeDasharray="2 5"
          />
        ))}

        <line
          x1={left}
          x2={right}
          y1={zeroY}
          y2={zeroY}
          stroke="currentColor"
          className="text-ink-3"
          strokeOpacity={0.55}
        />
        <text
          x={left - 8}
          y={zeroY}
          textAnchor="end"
          dominantBaseline="central"
          className="fill-current text-compact tabular-nums text-ink-3"
        >
          0
        </text>

        {trace.path && (
          <path
            d={trace.path}
            className="text-human"
            stroke="currentColor"
            strokeWidth={1.8}
            strokeLinecap="round"
            strokeLinejoin="round"
            vectorEffect="non-scaling-stroke"
          />
        )}
        {trace.isolated.map((point, i) => (
          <circle
            key={i}
            cx={point.x}
            cy={point.y}
            r={2.5}
            className="fill-current text-human"
          />
        ))}

        {active && (
          <>
            <line
              x1={active.x}
              x2={active.x}
              y1={0}
              y2={PLOT_HEIGHT}
              stroke="currentColor"
              className="text-ink-2"
              strokeWidth={1}
            />
            {hasValue && value !== undefined && (
              <circle
                cx={active.x}
                cy={y(value)}
                r={4}
                className="fill-human stroke-surface"
                strokeWidth={2}
              />
            )}
          </>
        )}
      </svg>
    </div>
  );
}

function TimeAxis({
  geometry,
  width,
}: {
  geometry: ChartGeometry;
  width: number;
}) {
  const { left, right, ticks } = geometry;

  return (
    <div aria-hidden="true">
      <svg
        width={width}
        height={AXIS_HEIGHT}
        viewBox={`0 0 ${width} ${AXIS_HEIGHT}`}
        className="block w-full overflow-visible"
      >
        <line x1={left} x2={right} y1={1} y2={1} stroke="currentColor" className="text-line" />
        {ticks.map((tick) => {
          const anchor = tick.x === left ? "start" : tick.x === right ? "end" : "middle";
          return (
            <g key={tick.index}>
              <line
                x1={tick.x}
                x2={tick.x}
                y1={1}
                y2={6}
                stroke="currentColor"
                className="text-ink-3"
              />
              <text
                x={tick.x}
                y={23}
                textAnchor={anchor}
                className="fill-current text-compact tabular-nums text-ink-2"
              >
                {tick.second}
              </text>
            </g>
          );
        })}
      </svg>
      <p className="text-center text-annot text-ink-2">Seconds into the scroll</p>
    </div>
  );
}

export function TribeChart({ tribe }: TribeChartProps) {
  const headingId = useId();
  const descriptionId = useId();
  const instructionsId = useId();
  const container = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  const [cursor, setCursor] = useState(0);
  const [hovered, setHovered] = useState(false);
  const [focused, setFocused] = useState(false);
  const [touchSelected, setTouchSelected] = useState(false);

  useLayoutEffect(() => {
    const node = container.current;
    if (!node) return;
    const update = () => setWidth(node.getBoundingClientRect().width);
    update();
    const observer = new ResizeObserver(update);
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  const geometry = useMemo(() => buildGeometry(tribe, width), [tribe, width]);
  const samples = geometry?.samples;
  const currentIndex = samples ? Math.min(cursor, samples.length - 1) : 0;
  const current = samples?.[currentIndex] ?? null;
  const active = hovered || focused || touchSelected ? current : null;

  const inspect = (event: PointerEvent<HTMLDivElement>) => {
    if (!samples) return;
    const rect = event.currentTarget.getBoundingClientRect();
    if (!rect.width) return;
    const x = ((event.clientX - rect.left) / rect.width) * width;
    setCursor(nearestSample(samples, x));
    if (event.pointerType === "touch") setTouchSelected(true);
    else setHovered(true);
  };

  const handleKey = (event: KeyboardEvent<HTMLDivElement>) => {
    if (!samples) return;
    let next = currentIndex;
    switch (event.key) {
      case "ArrowLeft":
      case "ArrowDown":
        next -= 1;
        break;
      case "ArrowRight":
      case "ArrowUp":
        next += 1;
        break;
      case "Home":
        next = 0;
        break;
      case "End":
        next = samples.length - 1;
        break;
      default:
        return;
    }
    event.preventDefault();
    setCursor(Math.max(0, Math.min(samples.length - 1, next)));
  };

  const valueText = current && geometry
    ? [
        `${current.second} seconds into the scroll`,
        ...geometry.traces.flatMap(({ name, values }) => {
          const value = values[current.index];
          return Number.isFinite(value) ? [`${name}: ${formatZ(value)} z`] : [];
        }),
      ].join(". ")
    : undefined;

  return (
    <section aria-labelledby={headingId} className="w-full min-w-0 pt-5 pb-2">
      <h3 id={headingId} className="text-pane font-[650] text-ink">
        Predicted brain-region activity
      </h3>
      <div id={descriptionId} className="mt-2 space-y-2 text-annot text-ink-2">
        <p>{tribe.caption}</p>
        <p><span className="font-[600] text-ink">Stimulus:</span> {tribe.stimulus}</p>
      </div>

      <div ref={container} className="mt-5 w-full min-w-0">
        {geometry && samples && current ? (
          <>
            <div className="mb-3 flex min-h-6 flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
              <p className="text-annot text-ink-2">Predicted activity (z)</p>
              <span aria-hidden="true" className="text-data font-[600] tabular-nums text-ink">
                {active ? `${active.second}s` : null}
              </span>
            </div>
            <p id={instructionsId} className="sr-only">
              Use the arrow keys to move between recorded times. Home and End move to the
              beginning and end of the scroll.
            </p>
            <div
              role="slider"
              tabIndex={0}
              aria-label="Seconds into the scroll"
              aria-describedby={`${descriptionId} ${instructionsId}`}
              aria-orientation="horizontal"
              aria-valuemin={samples[0].second}
              aria-valuemax={samples[samples.length - 1].second}
              aria-valuenow={current.second}
              aria-valuetext={valueText}
              className={cx(
                "w-full min-w-0 cursor-crosshair touch-pan-y rounded-control select-none",
                "focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-accent",
              )}
              onKeyDown={handleKey}
              onFocus={() => setFocused(true)}
              onBlur={() => { setFocused(false); setTouchSelected(false); }}
              onPointerDown={inspect}
              onPointerMove={inspect}
              onPointerLeave={() => setHovered(false)}
              onPointerCancel={() => { setHovered(false); setTouchSelected(false); }}
            >
              <div aria-hidden="true" className="divide-y divide-line">
                {geometry.traces.map((trace, index) => (
                  <RegionRow
                    key={`${trace.name}-${index}`}
                    trace={trace}
                    geometry={geometry}
                    width={width}
                    active={active}
                  />
                ))}
              </div>
              <TimeAxis geometry={geometry} width={width} />
            </div>
          </>
        ) : width > LEFT + RIGHT ? (
          <p className="text-body text-ink-2">No regional prediction is available for this store.</p>
        ) : null}
      </div>
    </section>
  );
}

export default TribeChart;
```


---

## 2A. Code: foundation (index.css, ui.tsx, LegibleMark, App shell)

_2026-12-12 08:46 UTC, model `gpt-6.3-astra`, reasoning effort high_

### Prompt

````
## YOUR TASK: the foundation
Write these files:
1. `web/src/index.css`: Tailwind v4 import, font imports, `@custom-variant dark`, the `@theme` tokens listed above (with dark/light CSS variables on :root / .dark), the `.shell` container, base styles (body bg-canvas text-ink font-sans, antialiasing, `font-feature-settings` for tabular numbers where used, focus-visible ring in accent, selection color, scrollbar styling that suits both themes), keyframes for the Odometer digit settle, and `@media (prefers-reduced-motion: reduce)` overrides.
2. `web/src/components/ui.tsx`: every primitive in the shared API above, exactly those names and signatures.
3. `web/src/components/LegibleMark.tsx`: the small custom mark (two offset page outlines sharing a central edge; left edge warm `human`, right cool `shopper`), `export default function LegibleMark(props: { size?: number; className?: string })`.
4. `web/src/App.tsx`: default export. Loads `useIndex()`; picks the initial store with `initialSlug(index)`; loads `useReport(slug)`; wraps everything in `<AppProvider index report reportError slug setSlugRaw>`. Renders the 72px header from your direction: mark + "Legible" wordmark, a store switcher (custom accessible listbox/menu showing store name + host; Escape closes; arrow keys), the five tabs (from `TABS`, with the 160ms sliding underline, `aria-current`), and the theme toggle (sun/moon). Below: the active screen. Lazy screens are fine but simplest is static imports: `import Overview from "./screens/Overview"; import PageView from "./screens/PageView"; import Fixes from "./screens/Fixes"; import Runs from "./screens/Runs"; import AgentReady from "./screens/AgentReady";`. Loading states (index loading, report loading: keep the header, show the screen skeleton with your exact copy) and error states (your exact copy + "Try again" that reloads). When switching stores, the old report must not stay visible under the new store name: while `report?.store.slug !== slug` show the loading state. Also a slim footer inside .shell: "Legible predicts how an average viewer sees a page and measures what AI shoppers do in benchmark runs. Predictions are not measurements of your visitors." plus "Built for EEG/HACK 2026".
Also add a tiny `web/public/favicon.svg` version of the mark.


## Shared design tokens (Tailwind v4 `@theme`, defined in web/src/index.css; every file uses these class names)
Colors (CSS variables switch between dark and light; values from your direction, derived ones via color-mix):
`canvas`, `surface`, `ink`, `ink-2` (secondary text, 75% ink), `ink-3` (quiet text, 65% ink), `line` (divider, 14% ink), `hover` (6% ink), `human`, `human-tint`, `shopper`, `shopper-tint`, `success`, `failure`, `mixed`, `accent`, `accent-tint` (12% accent), `on-accent` (= canvas).
So classes like `bg-canvas bg-surface text-ink text-ink-2 border-line bg-hover text-human bg-human-tint text-shopper bg-shopper-tint text-success text-failure text-mixed bg-accent text-on-accent bg-accent-tint ring-accent outline-accent`.
Fonts: `font-sans` (Source Sans 3 Variable), `font-mono` (IBM Plex Mono).
Type scale utilities (each sets size + line-height + tracking; weight is separate, e.g. `font-[650]`):
`text-title` 36/42 -0.9px, `text-value` 32/36 -0.6px, `text-section` 24/30 -0.4px, `text-pane` 20/26 -0.2px, `text-lead` 18/26, `text-body` 16/24, `text-control` 15/20, `text-data` 15/22, `text-annot` 14/20, `text-tech` 14/21, `text-compact` 13/18 +0.1px.
Radii: `rounded-surface` 12px, `rounded-control` 8px, `rounded-badge` 5px.
Easing: `ease-snap` = cubic-bezier(.2,.8,.2,1), `ease-expand` = cubic-bezier(.2,0,0,1). `tabular-nums` for numbers.
Layout: content container class `.shell` = max-width 1296px (1680px at >=1800px viewport), margin-inline auto, padding-inline 72px (24px under 1280px).

## Shared UI primitives (web/src/components/ui.tsx; import what you need)
```ts
export function Odometer(props: { value: string; animate: boolean; className?: string }): JSX.Element
  // renders the FINAL string; when animate, each digit glyph settles vertically into its slot (320ms), no fake intermediate numbers; aria-label = value; reduced-motion => static
export function AudienceBadge(props: { affects: Affects; size?: "sm" | "md" }): JSX.Element | null
  // "Humans" warm, "AI shoppers" cool, "Both" split warm/cool; null for ""
export function SideLabel(props: { side: "human" | "agent"; children?: ReactNode }): JSX.Element
  // small dot/glyph in side color + text ("Humans (predicted)" / "AI shoppers" by default)
export function EvidenceLine(props: { text: string; side: "human" | "agent" }): JSX.Element
  // splits at the first ": " -> styled prefix (font-[600], side color) + plain rest
export function CopyButton(props: { text: string; label?: string; className?: string }): JSX.Element
  // label default "Copy"; shows "Copied" for 1.6s; aria-live polite
export function ExternalLink(props: { href: string; children: ReactNode; className?: string }): JSX.Element
  // target _blank rel noopener noreferrer + small external glyph
export function Empty(props: { title: string; children?: ReactNode; action?: ReactNode; className?: string }): JSX.Element
  // quiet, intentional empty state (no dashed box with a dash)
export function Skeleton(props: { className?: string }): JSX.Element // static quiet block, no shimmer
export function ScreenHeader(props: { title: string; subtitle: string; aside?: ReactNode }): JSX.Element
  // store host link line (from useApp().report.store), h1 title, subtitle; aside on the right
export function Disclosure(props: { summary: ReactNode; children: ReactNode; defaultOpen?: boolean }): JSX.Element
  // button + region, height animation 160ms ease-snap, reduced-motion aware
export const Icon: { copy; check; external; close; sun; moon; chevron; human; shopper; map; target; arrowLeft } // each: (p: { className?: string }) => JSX.Element, 16px, currentColor, aria-hidden
export function cx(...c: (string | false | null | undefined)[]):

[... prompt truncated in log ...]
````

### Response

=== FILE: web/src/index.css ===
```css
@import "tailwindcss";
@import "@fontsource-variable/source-sans-3/index.css";
@import "@fontsource/ibm-plex-mono/400.css";
@import "@fontsource/ibm-plex-mono/500.css";

@custom-variant dark (&:where(.dark, .dark *));

/* Authored colors. All other interface colors derive from these nine. */
:root {
  color-scheme: light;

  --canvas: #eff3f8;
  --surface: #ffffff;
  --ink: #182233;
  --human: #a43e12;
  --shopper: #05658c;
  --success: #08754f;
  --failure: #b52040;
  --mixed: #865b00;
  --accent: #5941ba;
}

.dark {
  color-scheme: dark;

  --canvas: #10151d;
  --surface: #1b2330;
  --ink: #f3f6fb;
  --human: #ffa37d;
  --shopper: #73cdfb;
  --success: #57d7a4;
  --failure: #ff808e;
  --mixed: #f4cd60;
  --accent: #b6a4ff;
}

:root,
.dark {
  --ink-2: color-mix(in srgb, var(--ink) 75%, var(--surface));
  --ink-3: color-mix(in srgb, var(--ink) 65%, var(--surface));
  --line: color-mix(in srgb, var(--ink) 14%, var(--surface));
  --hover: color-mix(in srgb, var(--ink) 6%, var(--surface));
  --human-tint: color-mix(in srgb, var(--human) 9%, var(--surface));
  --shopper-tint: color-mix(in srgb, var(--shopper) 9%, var(--surface));
  --accent-tint: color-mix(in srgb, var(--accent) 12%, var(--surface));
  --on-accent: var(--canvas);

  --scrollbar-thumb: color-mix(in srgb, var(--ink) 24%, var(--surface));
  --scrollbar-hover: color-mix(in srgb, var(--ink) 38%, var(--surface));
}

@theme static {
  --color-canvas: var(--canvas);
  --color-surface: var(--surface);
  --color-ink: var(--ink);
  --color-ink-2: var(--ink-2);
  --color-ink-3: var(--ink-3);
  --color-line: var(--line);
  --color-hover: var(--hover);
  --color-human: var(--human);
  --color-human-tint: var(--human-tint);
  --color-shopper: var(--shopper);
  --color-shopper-tint: var(--shopper-tint);
  --color-success: var(--success);
  --color-failure: var(--failure);
  --color-mixed: var(--mixed);
  --color-accent: var(--accent);
  --color-accent-tint: var(--accent-tint);
  --color-on-accent: var(--on-accent);

  --font-sans:
    "Source Sans 3 Variable", -apple-system, BlinkMacSystemFont, "Segoe UI",
    sans-serif;
  --font-mono:
    "IBM Plex Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;

  --text-title: 36px;
  --text-title--line-height: 42px;
  --text-title--letter-spacing: -0.9px;

  --text-value: 32px;
  --text-value--line-height: 36px;
  --text-value--letter-spacing: -0.6px;

  --text-section: 24px;
  --text-section--line-height: 30px;
  --text-section--letter-spacing: -0.4px;

  --text-pane: 20px;
  --text-pane--line-height: 26px;
  --text-pane--letter-spacing: -0.2px;

  --text-lead: 18px;
  --text-lead--line-height: 26px;
  --text-lead--letter-spacing: 0px;

  --text-body: 16px;
  --text-body--line-height: 24px;
  --text-body--letter-spacing: 0px;

  --text-control: 15px;
  --text-control--line-height: 20px;
  --text-control--letter-spacing: 0px;

  --text-data: 15px;
  --text-data--line-height: 22px;
  --text-data--letter-spacing: 0px;

  --text-annot: 14px;
  --text-annot--line-height: 20px;
  --text-annot--letter-spacing: 0px;

  --text-tech: 14px;
  --text-tech--line-height: 21px;
  --text-tech--letter-spacing: 0px;

  --text-compact: 13px;
  --text-compact--line-height: 18px;
  --text-compact--letter-spacing: 0.1px;

  --radius-surface: 12px;
  --radius-control: 8px;
  --radius-badge: 5px;

  --ease-snap: cubic-bezier(0.2, 0.8, 0.2, 1);
  --ease-expand: cubic-bezier(0.2, 0, 0, 1);
}

@layer base {
  html {
    min-width: 320px;
    background-color: var(--canvas);
    scroll-padding-top: 88px;
    -webkit-text-size-adjust: 100%;
    text-size-adjust: 100%;
  }

  body {
    @apply bg-canvas font-sans text-body text-ink antialiased;

    min-height: 100dvh;
    margin: 0;
    font-synthesis: none;
    font-kerning: normal;
  }

  #root {
    min-height: 100dvh;
    isolation: isolate;
  }

  button,
  input,
  select,
  textarea {
    font: inherit;
    color: inherit;
  }

  button:not(:disabled),
  [role="button"]:not([aria-disabled="true"]),
  [role="option"]:not([aria-disabled="true"]),
  select:not(:disabled),
  summary {
    cursor: pointer;
  }

  button:disabled,
  [aria-disabled="true"] {
    cursor: default;
  }

  a {
    text-underline-offset: 3px;
    text-decoration-thickness: 1px;
  }

  :focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: 3px;
  }

  :focus:not(:focus-visible) {
    outline: none;
  }

  ::selection {
    color: var(--ink);
    background-color: color-mix(in srgb, var(--accent) 32%, var(--surface));
  }

  *,
  *::before,
  *::after {
    border-color: var(--line);
  }

  * {
    scrollbar-width: thin;
    scrollbar-color: var(--scrollbar-thumb) transparent;
  }

  *::-webkit-scrollbar {
    width: 10px;
    height: 10px;
  }

  *::-webkit-scrollbar-track,
  *::-webkit-scrollbar-corner {
    background: transparent;
  }

  *::-webkit-scrollbar-thumb {
    border: 2px solid transparent;
    border-radius: 999px;
    background-color: var(--scrollbar-thumb);
    background-clip: padding-box;
  }

  *::-webkit-scrollbar-thumb:hover {
    background-color: var(--scrollbar-hover);
  }

  .tabular-nums {
    font-variant-numeric: tabular-nums;
    font-feature-settings: "tnum" 1;
  }
}

@layer components {
  /*
   * The maximum width describes the content, not its gutters.
   * A 1440px viewport therefore has 1296px of working space.
   */
  .shell {
    --shell-gutter: 72px;

    box-sizing: content-box;
    width: calc(100% - 2 * var(--shell-gutter));
    max-width: 1296px;
    margin-inline: auto;
    padding-inline: var(--shell-gutter);
  }

  @media (width < 1280px) {
    .shell {
      --shell-gutter: 24px;
    }
  }

  @media (width >= 1800px) {
    .shell {
      max-width: 1680px;
    }
  }

  .odometer-slot {
    display: inline-block;
    vertical-align: baseline;
    clip-path: inset(0 -0.08em);
  }

  .odometer-digit {
    display: inline-block;
    vertical-align: baseline;
    animation: odometer-settle 320ms cubic-bezier(0.2, 0.75, 0.25, 1) both;
  }

  .copy-feedback {
    animation: copy-feedback 120ms ease-out both;
  }

  .nav-scroll {
    scrollbar-width: none;
  }

  .nav-scroll::-webkit-scrollbar {
    display: none;
  }
}

@keyframes odometer-settle {
  from {
    opacity: 0.35;
    transform: translateY(0.52em);
  }

  78% {
    opacity: 1;
    transform: translateY(-0.025em);
  }

  to {
    opacity: 1;
    transform: translateY(0);
  }
}

@keyframes copy-feedback {
  from {
    opacity: 0.55;
  }

  to {
    opacity: 1;
  }
}

@media (prefers-reduced-motion: reduce) {
  *,
  *::before,
  *::after {
    animation: none !important;
    transition-duration: 0s !important;
    transition-delay: 0s !important;
    scroll-behavior: auto !important;
  }

  .odometer-digit {
    opacity: 1;
    transform: none;
  }
}

@media (forced-colors: active) {
  :focus-visible {
    outline-color: Highlight;
  }

  ::selection {
    color: HighlightText;
    background-color: Highlight;
  }
}
```

=== FILE: web/src/components/ui.tsx ===
```tsx
import {
  useEffect,
  useId,
  useRef,
  useState,
  useSyncExternalStore,
  type JSX,
  type ReactNode,
} from "react";
import { useApp } from "../state";
import type { Affects } from "../types";

export function cx(...c: (string | false | null | undefined)[]): string {
  return c.filter(Boolean).join(" ");
}

const motionQuery =
  typeof window !== "undefined" && typeof window.matchMedia === "function"
    ? window.matchMedia("(prefers-reduced-motion: reduce)")
    : null;

function subscribeToMotion(notify: () => void): () => void {
  if (!motionQuery) return () => {};

  motionQuery.addEventListener("change", notify);
  return () => motionQuery.removeEventListener("change", notify);
}

function readMotionPreference(): boolean {
  return motionQuery?.matches ?? false;
}

export function useReducedMotion(): boolean {
  return useSyncExternalStore(
    subscribeToMotion,
    readMotionPreference,
    () => true,
  );
}

export function storeTaskName(task: string): string {
  const name = task.trim().replace(/[-_]+/g, " ");
  return name.charAt(0).toUpperCase() + name.slice(1);
}

type IconProps = { className?: string };

function glyph(children: ReactNode): (p: IconProps) => JSX.Element {
  return function Glyph({ className }: IconProps): JSX.Element {
    return (
      <svg
        xmlns="http://www.w3.org/2000/svg"
        width="16"
        height="16"
        viewBox="0 0 16 16"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
        strokeLinejoin="round"
        aria-hidden="true"
        focusable="false"
        className={cx("shrink-0", className)}
      >
        {children}
      </svg>
    );
  };
}

export const Icon = {
  copy: glyph(
    <>
      <rect x="5.5" y="5.5" width="8" height="8.5" rx="1.5" />
      <path d="M10.5 3.5V3A1.5 1.5 0 0 0 9 1.5H3A1.5 1.5 0 0 0 1.5 3v6A1.5 1.5 0 0 0 3 10.5h.5" />
    </>,
  ),
  check: glyph(<path d="m2.5 8.25 3.5 3.5 7.5-7.5" />),
  external: glyph(
    <>
      <path d="M6.25 3H3.5A1.5 1.5 0 0 0 2 4.5v8A1.5 1.5 0 0 0 3.5 14h8a1.5 1.5 0 0 0 1.5-1.5V9.75" />
      <path d="M9 2h5v5M14 2 7 9" />
    </>,
  ),
  close: glyph(<path d="m3.5 3.5 9 9m0-9-9 9" />),
  sun: glyph(
    <>
      <circle cx="8" cy="8" r="3.1" />
      <path d="M8 1v1.25M8 13.75V15M1 8h1.25M13.75 8H15M3.05 3.05l.9.9m8.1 8.1.9.9m0-9.9-.9.9m-8.1 8.1-.9.9" />
    </>,
  ),
  moon: glyph(
    <path d="M13.9 9.5A6.2 6.2 0 0 1 6.5 2.1a6.15 6.15 0 1 0 7.4 7.4Z" />,
  ),
  chevron: glyph(<path d="m3.5 6 4.5 4.5L12.5 6" />),
  human: glyph(
    <>
      <path d="M1.25 8S3.8 3.5 8 3.5 14.75 8 14.75 8 12.2 12.5 8 12.5 1.25 8 1.25 8Z" />
      <circle cx="8" cy="8" r="2.1" />
    </>,
  ),
  shopper: glyph(
    <>
      <path d="m2.5 2 10.9 5.2-4.35 1.85L7.2 13.4 2.5 2Z" />
      <path d="m9.05 9.05 4.45 4.45" />
    </>,
  ),
  map: glyph(
    <>
      <path d="m1.75 3.5 4-1.5 4.5 1.5 4-1.5v10.5l-4 1.5-4.5-1.5-4 1.5Z" />
      <path d="M5.75 2v10.5m4.5-9V14" />
    </>,
  ),
  target: glyph(
    <>
      <circle cx="8" cy="8" r="4.75" />
      <circle cx="8" cy="8" r="1.25" />
      <path d="M8 1v2.25M8 12.75V15M1 8h2.25M12.75 8H15" />
    </>,
  ),
  arrowLeft: glyph(<path d="M14 8H2m5-5L2 8l5 5" />),
};

export function Odometer(props: {
  value: string;
  animate: boolean;
  className?: string;
}): JSX.Element {
  const { value, animate, className } = props;
  const reducedMotion = useReducedMotion();
  const settle = animate && !reducedMotion;

  return (
    <span
      role="img"
      aria-label={value}
      className={cx("inline-block whitespace-nowrap tabular-nums", className)}
    >
      <span aria-hidden="true">
        {settle
          ? Array.from(value).map((character, index) =>
              /\d/.test(character) ? (
                <span className="odometer-slot" key={index}>
                  <span className="odometer-digit">{character}</span>
                </span>
              ) : (
                character
              ),
            )
          : value}
      </span>
    </span>
  );
}

export function AudienceBadge(props: {
  affects: Affects;
  size?: "sm" | "md";
}): JSX.Element | null {
  const { affects, size = "md" } = props;

  if (!affects) return null;

  const both = affects === "Both";

  return (
    <span
      className={cx(
        "relative isolate inline-flex shrink-0 items-center justify-center",
        "gap-1.5 overflow-hidden rounded-badge whitespace-nowrap font-[600]",
        size === "sm"
          ? "px-2 py-0.5 text-compact"
          : "px-2.5 py-1 text-annot",
        affects === "Humans" && "bg-human-tint text-human",
        affects === "AI shoppers" && "bg-shopper-tint text-shopper",
        both && "text-ink",
      )}
    >
      {both && (
        <>
          <span
            aria-hidden="true"
            className="absolute inset-y-0 left-0 -z-10 w-1/2 bg-human-tint"
          />
          <span
            aria-hidden="true"
            className="absolute inset-y-0 right-0 -z-10 w-1/2 bg-shopper-tint"
          />
          <span
            aria-hidden="true"
            className="flex size-2 shrink-0 overflow-hidden rounded-full"
          >
            <span className="w-1/2 bg-human" />
            <span className="w-1/2 bg-shopper" />
          </span>
        </>
      )}
      {affects}
    </span>
  );
}

export function SideLabel(props: {
  side: "human" | "agent";
  children?: ReactNode;
}): JSX.Element {
  const { side, children } = props;
  const human = side === "human";
  const Symbol = human ? Icon.human : Icon.shopper;

  return (
    <span
      className={cx(
        "inline-flex items-center gap-2 font-[600]",
        human ? "text-human" : "text-shopper",
      )}
    >
      <Symbol />
      {children ?? (human ? "Humans (predicted)" : "AI shoppers")}
    </span>
  );
}

export function EvidenceLine(props: {
  text: string;
  side: "human" | "agent";
}): JSX.Element {
  const { text, side } = props;
  const separator = text.indexOf(": ");

  return (
    <p className="text-annot font-[450] whitespace-pre-wrap text-ink-2 [overflow-wrap:anywhere]">
      {separator < 0 ? (
        text
      ) : (
        <>
          <span
            className={cx(
              "font-[600]",
              side === "human" ? "text-human" : "text-shopper",
            )}
          >
            {text.slice(0, separator + 1)}
          </span>
          {text.slice(separator + 1)}
        </>
      )}
    </p>
  );
}

export function CopyButton(props: {
  text: string;
  label?: string;
  className?: string;
}): JSX.Element {
  const { text, label = "Copy", className } = props;
  const [status, setStatus] = useState<"idle" | "copied" | "failed">("idle");
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const request = useRef(0);

  useEffect(() => {
    setStatus("idle");

    return () => {
      request.current += 1;
      if (timer.current !== null) clearTimeout(timer.current);
    };
  }, [text]);

  async function copy(): Promise<void> {
    const current = ++request.current;

    if (timer.current !== null) clearTimeout(timer.current);

    try {
      await navigator.clipboard.writeText(text);
      if (current !== request.current) return;
      setStatus("copied");
    } catch {
      if (current !== request.current) return;
      setStatus("failed");
    }

    timer.current = setTimeout(() => {
      if (current === request.current) setStatus("idle");
    }, 1600);
  }

  const message =
    status === "copied" ? "Copied" : status === "failed" ? "Couldn’t copy" : label;

  return (
    <button
      type="button"
      onClick={() => void copy()}
      className={cx(
        "inline-flex min-h-10 shrink-0 items-center justify-center gap-2",
        "rounded-control border border-line px-3 py-2 text-control font-[600]",
        "transition-colors duration-120 ease-out hover:bg-hover",
        status === "copied" ? "text-accent" : "text-ink",
        className,
      )}
    >
      {status === "copied" ? <Icon.check /> : <Icon.copy />}
      <span aria-live="polite" aria-atomic="true">
        <span key={status} className="copy-feedback">
          {message}
        </span>
      </span>
    </button>
  );
}

export function ExternalLink(props: {
  href: string;
  children: ReactNode;
  className?: string;
}): JSX.Element {
  const { href, children, className } = props;

  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      className={cx(
        "inline-flex max-w-full items-center gap-1.5 rounded-sm",
        "transition-colors duration-120 hover:text-accent hover:underline",
        className,
      )}
    >
      <span className="min-w-0 [overflow-wrap:anywhere]">{children}</span>
      <Icon.external className="size-3.5" />
      <span className="sr-only"> (opens in a new tab)</span>
    </a>
  );
}

export function Empty(props: {
  title: string;
  children?: ReactNode;
  action?: ReactNode;
  className?: string;
}): JSX.Element {
  const { title, children, action, className } = props;

  return (
    <div
      className={cx(
        "flex flex-col items-start justify-center gap-2 py-8",
        className,
      )}
    >
      <p className="text-body font-[600] text-ink">{title}</p>
      {children != null && (
        <div className="max-w-prose text-body text-ink-2">{children}</div>
      )}
      {action != null && <div className="mt-2">{action}</div>}
    </div>
  );
}

export function Skeleton(props: { className?: string }): JSX.Element {
  return (
    <div
      aria-hidden="true"
      className={cx("rounded-control bg-hover", props.className)}
    />
  );
}

export function ScreenHeader(props: {
  title: string;
  subtitle: string;
  aside?: ReactNode;
}): JSX.Element {
  const { title, subtitle, aside } = props;
  const { report } = useApp();
  const store = report?.store;

  return (
    <header className="mb-6 flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
      <div className="min-w-0">
        {store && (
          <div className="mb-3 flex min-h-5 items-center">
            <ExternalLink
              href={store.url}
              className="text-annot font-[500] text-ink-2"
            >
              {store.host}
            </ExternalLink>
          </div>
        )}
        <h1 className="text-title font-[650] text-balance text-ink">
          {title}
        </h1>
        <p className="mt-1.5 max-w-[78ch] text-lead text-pretty text-ink-2">
          {subtitle}
        </p>
      </div>
      {aside != null && (
        <div className="flex min-w-0 flex-wrap items-center gap-3 lg:shrink-0">
          {aside}
        </div>
      )}
    </header>
  );
}

export function Disclosure(props: {
  summary: ReactNode;
  children: ReactNode;
  defaultOpen?: boolean;
}): JSX.Element {
  const { summary, children, defaultOpen = false } = props;
  const [open, setOpen] = useState(defaultOpen);
  const id = useId();

  return (
    <div className="min-w-0">
      <button
        type="button"
        id={`${id}-button`}
        aria-expanded={open}
        aria-controls={`${id}-region`}
        onClick={() => setOpen((current) => !current)}
        className={cx(
          "inline-flex min-h-10 max-w-full items-center gap-2 rounded-control",
          "text-left text-control font-[600] text-accent hover:underline",
        )}
      >
        <Icon.chevron
          className={cx(
            "transition-transform duration-160 ease-snap",
            open && "rotate-180",
          )}
        />
        {summary}
      </button>
      <div
        id={`${id}-region`}
        role="region"
        aria-labelledby={`${id}-button`}
        aria-hidden={!open}
        ref={(element) => {
          if (element) element.inert = !open;
        }}
        className={cx(
          "grid transition-[grid-template-rows] duration-160 ease-snap",
          open ? "grid-rows-[1fr]" : "grid-rows-[0fr]",
        )}
      >
        <div className="min-h-0 min-w-0 overflow-hidden">
          <div className="pt-3 pb-1">{children}</div>
        </div>
      </div>
    </div>
  );
}
```

=== FILE: web/src/components/LegibleMark.tsx ===
```tsx
export default function LegibleMark(props: {
  size?: number;
  className?: string;
}) {
  const { size = 32, className } = props;

  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      width={size}
      height={size}
      viewBox="0 0 32 32"
      fill="none"
      stroke="currentColor"
      strokeWidth="2.25"
      strokeLinecap="butt"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
      className={className}
    >
      {/* The outlines meet at the central edge without doubling its weight. */}
      <path
        className="text-human"
        d="M16 24H5.5A2.5 2.5 0 0 1 3 21.5v-15A2.5 2.5 0 0 1 5.5 4h8A2.5 2.5 0 0 1 16 6.5V16"
      />
      <path
        className="text-shopper"
        d="M16 8h10.5A2.5 2.5 0 0 1 29 10.5v15a2.5 2.5 0 0 1-2.5 2.5h-8a2.5 2.5 0 0 1-2.5-2.5V16"
      />
    </svg>
  );
}
```

=== FILE: web/src/App.tsx ===
```tsx
import {
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
} from "react";
import { useIndex, useReport } from "./data";
import {
  AppProvider,
  initialSlug,
  TABS,
  useApp,
  type AppState,
} from "./state";
import type { Index } from "./types";
import LegibleMark from "./components/LegibleMark";
import { cx, Empty, Icon, Skeleton } from "./components/ui";
import Overview from "./screens/Overview";
import PageView from "./screens/PageView";
import Fixes from "./screens/Fixes";
import Runs from "./screens/Runs";
import AgentReady from "./screens/AgentReady";

const SCREENS = {
  overview: Overview,
  page: PageView,
  fixes: Fixes,
  runs: Runs,
  ready: AgentReady,
};

function StoreSwitcher() {
  const { index, slug, setSlug } = useApp();
  const { stores } = index;
  const selected = Math.max(0, stores.findIndex((store) => store.slug === slug));
  const store = stores[selected];
  const [active, setActive] = useState<number | null>(null);
  const root = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const list = useRef<HTMLUListElement>(null);
  const id = useId();
  const open = active !== null;

  useEffect(() => {
    setActive(null);
  }, [slug]);

  useEffect(() => {
    if (!open) return;

    function outside(event: PointerEvent) {
      if (event.target instanceof Node && !root.current?.contains(event.target)) {
        setActive(null);
      }
    }

    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [open]);

  useLayoutEffect(() => {
    if (active === null) return;

    const menu = list.current;
    const option = menu?.children[active];

    if (!menu || !(option instanceof HTMLElement)) return;

    const top = option.offsetTop;
    const bottom = top + option.offsetHeight;

    if (top < menu.scrollTop) menu.scrollTop = top;
    else if (bottom > menu.scrollTop + menu.clientHeight) {
      menu.scrollTop = bottom - menu.clientHeight;
    }
  }, [active]);

  function choose(position: number) {
    const next = stores[position];
    if (!next) return;

    setActive(null);
    button.current?.focus({ preventScroll: true });

    if (next.slug !== slug) setSlug(next.slug);
  }

  function onKeyDown(event: KeyboardEvent<HTMLButtonElement>) {
    switch (event.key) {
      case "ArrowDown":
      case "ArrowUp": {
        event.preventDefault();
        const direction = event.key === "ArrowDown" ? 1 : -1;
        setActive((current) =>
          current === null
            ? selected
            : (current + direction + stores.length) % stores.length,
        );
        break;
      }
      case "Home":
      case "End":
        event.preventDefault();
        setActive(event.key === "Home" ? 0 : stores.length - 1);
        break;
      case "Enter":
      case " ":
        event.preventDefault();
        if (active === null) setActive(selected);
        else choose(active);
        break;
      case "Escape":
        if (open) {
          event.preventDefault();
          event.stopPropagation();
          setActive(null);
        }
        break;
      case "Tab":
        setActive(null);
        break;
      default:
        if (
          event.key.length === 1 &&
          !event.altKey &&
          !event.ctrlKey &&
          !event.metaKey
        ) {
          const character = event.key.toLocaleLowerCase();
          const start = active ?? selected;
          for (let offset = 1; offset <= stores.length; offset += 1) {
            const position = (start + offset) % stores.length;
            if (stores[position].name.toLocaleLowerCase().startsWith(character)) {
              event.preventDefault();
              setActive(position);
              break;
            }
          }
        }
    }
  }

  return (
    <div ref={root} className="min-w-0 lg:relative lg:max-w-72">
      <button
        ref={button}
        type="button"
        role="combobox"
        aria-label={`Store: ${store.name}, ${store.host}`}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        aria-activedescendant={active === null ? undefined : `${id}-${active}`}
        title={store.host}
        onKeyDown={onKeyDown}
        onBlur={() => setActive(null)}
        onClick={(event) => {
          event.currentTarget.focus({ preventScroll: true });
          setActive(open ? null : selected);
        }}
        className={cx(
          "inline-flex h-9 max-w-full items-center gap-2 rounded-control px-2",
          "text-control font-[600] text-ink transition-colors duration-120",
          "hover:bg-hover lg:h-10 lg:gap-4 lg:px-3 lg:text-body",
          open && "bg-hover",
        )}
      >
        <span className="truncate">{store.name}</span>
        <Icon.chevron
          className={cx(
            "text-ink-2 transition-transform duration-160 ease-snap",
            open && "rotate-180",
          )}
        />
      </button>

      {open && (
        <ul
          ref={list}
          role="listbox"
          id={id}
          aria-label="Stores"
          onMouseDown={(event) => event.preventDefault()}
          className={cx(
            "absolute inset-x-6 top-10 z-50 max-h-[min(24rem,calc(100dvh-6rem))]",
            "overflow-y-auto overscroll-contain rounded-surface border border-line",
            "bg-surface p-1.5 shadow-xl shadow-black/10",
            "lg:inset-x-auto lg:top-[calc(100%+8px)] lg:left-0 lg:w-80",
          )}
        >
          {stores.map((item, position) => (
            <li
              key={item.slug}
              id={`${id}-${position}`}
              role="option"
              aria-selected={position === selected}
              onPointerMove={(event) => {
                if (event.pointerType !== "touch" && active !== position) {
                  setActive(position);
                }
              }}
              onClick={() => choose(position)}
              className={cx(
                "flex items-center justify-between gap-4 rounded-control px-3 py-2.5",
                active === position && "bg-accent-tint",
              )}
            >
              <div className="min-w-0">
                <div className="text-control font-[600] text-ink">
                  {item.name}
                </div>
                <div className="mt-0.5 text-annot text-ink-2 [overflow-wrap:anywhere]">
                  {item.host}
                </div>
              </div>
              {position === selected && <Icon.check className="text-accent" />}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Navigation({ app }: { app?: AppState }) {
  const nav = useRef<HTMLElement>(null);
  const [line, setLine] = useState<{ left: number; width: number } | null>(null);
  const tab = app?.tab;

  useLayoutEffect(() => {
    const container = nav.current;
    const current = container?.querySelector<HTMLElement>('[aria-current="page"]');
    if (!container || !current) return;

    function measure() {
      if (!container || !current) return;

      const left = current.offsetLeft;
      const width = current.offsetWidth;
      setLine((previous) =>
        previous?.left === left && previous.width === width
          ? previous
          : { left, width },
      );

      if (left < container.scrollLeft) {
        container.scrollLeft = left;
      } else if (left + width > container.scrollLeft + container.clientWidth) {
        container.scrollLeft = left + width - container.clientWidth;
      }
    }

    measure();

    const observer = new ResizeObserver(measure);
    observer.observe(container);
    container.querySelectorAll("a").forEach((link) => observer.observe(link));
    return () => observer.disconnect();
  }, [tab]);

  const itemClass =
    "inline-flex h-full shrink-0 items-center whitespace-nowrap text-control font-[600]";

  return (
    <nav
      ref={nav}
      aria-label="Store report"
      className={cx(
        "nav-scroll relative col-span-full row-start-2 flex h-full min-w-0",
        "items-center gap-5 overflow-x-auto overscroll-x-contain",
        "lg:col-span-1 lg:col-start-3 lg:row-start-1 lg:gap-6 xl:gap-8",
      )}
    >
      {TABS.map(({ id, label }) =>
        app ? (
          <a
            key={id}
            href={`#/${app.slug}/${id}`}
            aria-current={app.tab === id ? "page" : undefined}
            onClick={(event) => {
              if (
                event.button !== 0 ||
                event.metaKey ||
                event.ctrlKey ||
                event.shiftKey ||
                event.altKey
              ) return;
              event.preventDefault();
              app.go(id);
            }}
            className={cx(
              itemClass,
              "transition-colors duration-120 focus-visible:outline-offset-[-3px]",
              app.tab === id ? "text-accent" : "text-ink-2 hover:text-ink",
            )}
          >
            {label}
          </a>
        ) : (
          <span key={id} aria-disabled="true" className={cx(itemClass, "text-ink-3")}>
            {label}
          </span>
        ),
      )}
      {app && line && (
        <span
          aria-hidden="true"
          className={cx(
            "pointer-events-none absolute bottom-0 left-0 h-[3px] rounded-t-full",
            "bg-accent transition-[transform,width] duration-160 ease-snap",
          )}
          style={{ width: line.width, transform: `translateX(${line.left}px)` }}
        />
      )}
    </nav>
  );
}

function ThemeToggle({ app }: { app?: AppState }) {
  const [initialDark, setInitialDark] = useState(() =>
    document.documentElement.classList.contains("dark"),
  );
  const dark = app ? app.theme === "dark" : initialDark;
  const label = dark ? "Switch to light theme" : "Switch to dark theme";

  function toggle() {
    if (app) {
      app.toggleTheme();
      return;
    }

    // The index may still be loading, before AppProvider can mount.
    const next = !initialDark;
    document.documentElement.classList.toggle("dark", next);
    setInitialDark(next);
    try {
      localStorage.setItem("legible-theme", next ? "dark" : "light");
    } catch {
      // Theme switching remains available when storage is unavailable.
    }
  }

  return (
    <button
      type="button"
      onClick={toggle}
      aria-label={label}
      title={label}
      className={cx(
        "col-start-3 row-start-1 grid size-9 place-items-center rounded-control",
        "text-ink-2 transition-colors duration-120 hover:bg-hover hover:text-ink",
        "lg:col-start-4 lg:size-10",
      )}
    >
      {dark ? <Icon.sun className="size-5" /> : <Icon.moon className="size-5" />}
    </button>
  );
}

function Frame({ app, children }: { app?: AppState; children: ReactNode }) {
  return (
    <div className="flex min-h-dvh flex-col">
      <button
        type="button"
        onClick={() => document.getElementById("main-content")?.focus()}
        className="sr-only focus:fixed focus:top-3 focus:left-6 focus:z-[60] focus:not-sr-only focus:rounded-control focus:bg-accent focus:px-4 focus:py-2 focus:text-on-accent"
      >
        Skip to content
      </button>

      <header className="sticky top-0 z-40 h-[72px] bg-canvas shadow-[inset_0_-1px_0_var(--line)]">
        <div className="shell relative grid h-full grid-cols-[auto_minmax(0,1fr)_auto] grid-rows-[40px_32px] items-center gap-x-2 lg:grid-cols-[auto_minmax(0,1fr)_auto_auto] lg:grid-rows-[72px] lg:gap-x-5 xl:gap-x-8">
          <div className="flex shrink-0 items-center gap-2 border-r border-line pr-3 lg:pr-6">
            <LegibleMark size={30} className="size-6 shrink-0 lg:size-[30px]" />
            <span className="text-pane font-[700] tracking-[-0.6px] text-ink lg:text-section">
              Legible
            </span>
          </div>
          {app ? <StoreSwitcher /> : <Skeleton className="h-5 w-36 max-w-full" />}
          <Navigation app={app} />
          <ThemeToggle app={app} />
        </div>
      </header>

      <main id="main-content" tabIndex={-1} className="min-w-0 flex-1 py-8 outline-none">
        <div className="shell">{children}</div>
      </main>

      <footer className="shell">
        <div className="flex flex-col gap-3 border-t border-line py-5 text-annot font-[450] text-ink-2 lg:flex-row lg:items-start lg:justify-between lg:gap-8">
          <p className="max-w-[94ch]">
            Legible predicts how an average viewer sees a page and measures what
            AI shoppers do in benchmark runs. Predictions are not measurements of
            your visitors.
          </p>
          <p className="shrink-0 whitespace-nowrap text-ink-3">
            Built for EEG/HACK 2026
          </p>
        </div>
      </footer>
    </div>
  );
}

function Loading({ message }: { message: string }) {
  return (
    <div role="status" aria-live="polite">
      <p className="text-annot font-[500] text-ink-2">{message}</p>
      <div aria-hidden="true" className="mt-4 space-y-3">
        <Skeleton className="h-9 w-[min(28rem,80%)]" />
        <Skeleton className="h-5 w-[min(40rem,95%)]" />
        <div className="mt-8 grid gap-4 lg:grid-cols-12 xl:gap-6">
          <div className="rounded-surface bg-surface p-6 lg:col-span-8">
            <div className="grid grid-cols-2 gap-6 divide-x divide-line">
              {[false, true].map((right) => (
                <div key={String(right)} className={right ? "pl-6" : "pr-6"}>
                  <Skeleton className="h-6 w-2/3" />
                  <Skeleton className="mt-5 h-52 w-full" />
                  <Skeleton className="mt-5 h-4 w-3/4" />
                </div>
              ))}
            </div>
          </div>
          <div className="space-y-5 rounded-surface bg-surface p-6 lg:col-span-4">
            <Skeleton className="h-6 w-1/2" />
            <Skeleton className="h-7 w-3/4" />
            <Skeleton className="h-4 w-full" />
            <Skeleton className="h-4 w-4/5" />
          </div>
        </div>
      </div>
    </div>
  );
}

function LoadError({ message }: { message: string }) {
  return (
    <div role="alert">
      <Empty
        title={message}
        action={
          <button
            type="button"
            onClick={() => window.location.reload()}
            className="min-h-10 rounded-control bg-accent px-4 py-2 text-control font-[600] text-on-accent hover:opacity-90"
          >
            Try again
          </button>
        }
      />
    </div>
  );
}

function Workspace() {
  const app = useApp();
  const { slug, report, reportError, tab, setFixId, setFocus, setRunIds } = app;
  const previousSlug = useRef(slug);
  const Screen = SCREENS[tab];

  useLayoutEffect(() => {
    if (previousSlug.current === slug) return;
    previousSlug.current = slug;

    // Hash navigation can change stores without going through setSlug().
    setFixId(null);
    setFocus(null);
    setRunIds(null);
    window.scrollTo({ top: 0 });
  }, [slug, setFixId, setFocus, setRunIds]);

  return (
    <Frame app={app}>
      {reportError !== null ? (
        <LoadError message="We couldn’t load this store’s report." />
      ) : report?.store.slug !== slug ? (
        <Loading message="Loading this store’s report…" />
      ) : (
        <Screen key={slug} />
      )}
    </Frame>
  );
}

function IndexedApp({ index }: { index: Index }) {
  const [slug, setSlugRaw] = useState(() => initialSlug(index));
  const { data, error } = useReport(slug);
  const [requestedSlug, setRequestedSlug] = useState(slug);

  // useReport resets in an effect. Suppress the preceding request's error
  // during the render between changing the slug and starting that effect.
  useEffect(() => setRequestedSlug(slug), [slug]);

  const report = data?.store.slug === slug ? data : null;
  const reportError = requestedSlug === slug ? error : null;

  return (
    <AppProvider
      index={index}
      report={report}
      reportError={reportError}
      slug={slug}
      setSlugRaw={setSlugRaw}
    >
      <Workspace />
    </AppProvider>
  );
}

export default function App() {
  const { data: index, error } = useIndex();

  if (error !== null) {
    return (
      <Frame>
        <LoadError message="We couldn’t load the store list." />
      </Frame>
    );
  }

  if (!index) {
    return (
      <Frame>
        <Loading message="Loading stores…" />
      </Frame>
    );
  }

  if (index.stores.length === 0) {
    return (
      <Frame>
        <Empty title="No store reports are available." />
      </Frame>
    );
  }

  return <IndexedApp index={index} />;
}
```

=== FILE: web/public/favicon.svg ===
```svg
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" fill="none" stroke-width="2.5" stroke-linejoin="round">
  <style>
    .h{stroke:#a43e12}
    .s{stroke:#05658c}
    @media(prefers-color-scheme:dark){
      .h{stroke:#ffa37d}
      .s{stroke:#73cdfb}
    }
  </style>
  <path class="h" d="M16 24H5.5A2.5 2.5 0 0 1 3 21.5v-15A2.5 2.5 0 0 1 5.5 4h8A2.5 2.5 0 0 1 16 6.5V16"/>
  <path class="s" d="M16 8h10.5A2.5 2.5 0 0 1 29 10.5v15a2.5 2.5 0 0 1-2.5 2.5h-8a2.5 2.5 0 0 1-2.5-2.5V16"/>
</svg>
```
