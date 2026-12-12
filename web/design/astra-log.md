# gpt-6.3-astra design log

Every prompt sent to gpt-6.3-astra (OpenAI Responses API, reasoning effort high) while building `web/`, and its
full response, in order. Written by `web/design/astra.py`; the API key is read from the environment and never logged.
Prompts longer than 6000 characters are truncated here. Screenshots sent with the critique prompts are not embedded.

Entries: 1 design direction; 2A-2F code generation (tokens and shell, Overview, Page view, Fixes, Agent runs,
Agent-ready and checkout); 3 critique round 1; 4 critique round 2. The engineer's fixes after each critique are
in the git history (`git log -- web/`).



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


---

## 2C. Code: Page view (paired viewer + section map)

_2026-12-12 08:48 UTC, model `gpt-6.3-astra`, reasoning effort high_

### Prompt

````
## YOUR TASK: the Page view (the signature screen)
Write `web/src/screens/PageView.tsx` (default export, no props) plus whatever helpers you need under `web/src/components/viewer/` (e.g. `PairedViewer.tsx`, `SectionMap.tsx`, `geometry.ts`). Implement your direction's Screen 2 and section 5 exactly:
- ScreenHeader "How each visitor sees your page" / your subhead.
- One framed instrument: header row (Humans (predicted) + "Predicted gaze (Foveacast)" | AI shoppers + "Browser clicks" | "Page map"), then ONE vertically scrolling container (height: fill the viewport below the header, min 480px; e.g. `calc(100vh - 300px)`) holding two equal columns that share one coordinate system, plus the map rail (80px) outside the scroll container on the right, then a legend/footer row (caveat line left; outcome legend right: solid green check "Successful runs", dashed red cross "Failed runs", amber double "Both").
- scale = columnWidth / report.images.width; image height = images.height * scale; boxes = bbox * scale. Reserve geometry before the image loads (aspect-ratio box, skeleton bg). If gaze image missing, left column shows the screenshot dimmed with "Predicted gaze (Foveacast) is unavailable for this page."
- Section hover: pointer position in either column -> source coords -> smallest containing section (ties: source order). Highlight that section in BOTH columns instantly (no travel), warm outline + corner brackets left, cool right, faint fill; show its name in an inspection strip in the header row. Sections are `report.sections` (bbox in source px; they overlap: parents and children).
- Click annotations (right column only) from `report.agent.clicks`: outline by outcome (success solid green + check marker, failure dashed red + cross, mixed amber double), with an outer keyline for contrast and an opaque label chip ("Buy Now ×2"). Clicking one opens a small popover: text, "Observed in {runs.length} runs", "{on_success} clicks on successful runs", "{on_failure} clicks on failed runs", button "View matching runs" -> setRunIds(click.runs); go("runs"). Escape closes.
- If no placeable clicks: an overlay note pinned at the top of the AI shopper column with the same two empty states as the overview (no clicks + direct navigation explanation only when supported by steps; or "AI shoppers clicked, but the page positions weren't saved." + "View the recorded steps").
- Focus handling from `useApp().focus`: on mount and when it changes: kind "fix" -> find the fix; if bbox, scroll so the bbox sits ~25% from the top (smooth 240ms if near, instant + 160ms emphasis if > 3 viewports away) and pin an iris (accent) outline with corner brackets on both columns plus a compact bar above the viewer: AudienceBadge, fix title, "Back to fixes" (go("fixes")) and a close button (setFocus(null)). If no bbox: show "No specific page location was recorded for this fix." in that bar. kind "click" -> scroll to that click and open its popover. kind "y" -> scroll to that y.
- Toolbar under the header (outside the images): "Jump to a click" menu (lists clicks by text and y; disabled-looking only if none, with the reason in a tooltip/title), "Show fixes" menu (lists located fixes by rank + title -> setFocus({kind:"fix"})), and Fit width / Inspect toggle (Inspect = 1.6x scale with shared horizontal scroll, preserving the source anchor).
- Section map rail: full height = full page. Draw section boundaries (top edge of top-level-ish sections, quiet), click markers (outcome colors), located-fix markers (accent), and the viewport window (draggable, with a larger invisible hit area when tiny). Click anywhere = center there. Keyboard: the scroll container is focusable; Home/End/PageUp/PageDown work natively; the map has role="scrollbar" with aria-valuenow etc.
- Performance: only render click/section overlay elements whose source y-range intersects the visible source range +/- one viewport. Use requestAnimationFrame for scroll-driven state. Must be smooth on designforge-pro (1280x22817, 90 sections, image files are half-res: scale by report.images.width).
- Resize: preserve the current source y.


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
e

[... prompt truncated in log ...]
````

### Response

=== FILE: web/src/screens/PageView.tsx ===
```tsx
import { ScreenHeader } from "../components/ui";
import PairedViewer from "../components/viewer/PairedViewer";
import { useApp } from "../state";

export default function PageView() {
  const { report, slug } = useApp();

  if (!report || report.store.slug !== slug) return null;

  return (
    <div className="min-w-0 space-y-5">
      <ScreenHeader
        title="How each visitor sees your page"
        subtitle="Compare predicted gaze (Foveacast) with where AI shoppers clicked in browser runs."
      />

      <PairedViewer key={slug} report={report} />
    </div>
  );
}
```

=== FILE: web/src/components/viewer/geometry.ts ===
```tsx
import type { Box, Click, Fix, Report, Section, Step } from "../../types";

export const PANE_GAP = 16;
export const PANE_INSET = 8;
export const INSPECT_ZOOM = 1.6;

export type LocatedClick = Click & {
  index: number;
};

export type LocatedFix = Fix & {
  bbox: Box;
  rank: number;
};

export interface PageModel {
  width: number;
  height: number;
  sections: Section[];
  boundaries: number[];
  clicks: LocatedClick[];
  fixes: LocatedFix[];
}

export interface Viewport {
  width: number;
  height: number;
  pane: number;
  scale: number;
  top: number;
  left: number;
}

export interface SourceRange {
  start: number;
  end: number;
}

export const EMPTY_VIEWPORT: Viewport = {
  width: 0,
  height: 0,
  pane: 0,
  scale: 0,
  top: 0,
  left: 0,
};

export function clamp(value: number, min: number, max: number) {
  return Math.max(min, Math.min(value, Math.max(min, max)));
}

export function usableBox(
  box: Box | null | undefined,
  width: number,
  height: number,
): box is Box {
  return (
    !!box &&
    Number.isFinite(box.x) &&
    Number.isFinite(box.y) &&
    Number.isFinite(box.w) &&
    Number.isFinite(box.h) &&
    box.w > 0 &&
    box.h > 0 &&
    box.x < width &&
    box.y < height &&
    box.x + box.w > 0 &&
    box.y + box.h > 0
  );
}

function containsBox(parent: Box, child: Box) {
  return (
    parent.x <= child.x &&
    parent.y <= child.y &&
    parent.x + parent.w >= child.x + child.w &&
    parent.y + parent.h >= child.y + child.h &&
    parent.w * parent.h > child.w * child.h
  );
}

/**
 * Keep the outer section structure on the rail, including the first level
 * below a document-sized wrapper. Nested controls remain in the navigator.
 */
function sectionBoundaries(
  sections: Section[],
  width: number,
  height: number,
) {
  const structural = sections.filter(({ bbox }) => {
    if (bbox.w >= width * 0.95 && bbox.h >= height * 0.95) return false;

    return !sections.some(({ bbox: parent }) => {
      if (parent.w >= width * 0.95 && parent.h >= height * 0.95) {
        return false;
      }

      return containsBox(parent, bbox);
    });
  });

  return [...new Set(structural.map(({ bbox }) => bbox.y))]
    .filter((y) => y > 0 && y < height)
    .sort((a, b) => a - b);
}

export function createPageModel(report: Report): PageModel | null {
  const { width, height } = report.images;

  if (
    !width ||
    !height ||
    !Number.isFinite(width) ||
    !Number.isFinite(height) ||
    width <= 0 ||
    height <= 0
  ) {
    return null;
  }

  const sections = report.sections.filter(({ bbox }) =>
    usableBox(bbox, width, height),
  );

  // Keep original indices: PageFocus.index addresses report.agent.clicks,
  // not the filtered or page-ordered list.
  const clicks = report.agent.clicks
    .map((click, index) => ({ ...click, index }))
    .filter(({ bbox }) => usableBox(bbox, width, height))
    .sort((a, b) => a.bbox.y - b.bbox.y || a.index - b.index);

  const fixes: LocatedFix[] = [];

  report.fixes.forEach((fix, index) => {
    if (usableBox(fix.bbox, width, height)) {
      fixes.push({ ...fix, bbox: fix.bbox, rank: index + 1 });
    }
  });

  return {
    width,
    height,
    sections,
    boundaries: sectionBoundaries(sections, width, height),
    clicks,
    fixes,
  };
}

export function measureViewport(
  width: number,
  height: number,
  sourceWidth: number,
  inspect: boolean,
): Viewport {
  const pane = Math.max(1, (width - PANE_GAP - 2 * PANE_INSET) / 2);
  const scale = (pane / sourceWidth) * (inspect ? INSPECT_ZOOM : 1);

  return { width, height, pane, scale, top: 0, left: 0 };
}

export function sourceRange(view: Viewport, overscan = 0): SourceRange {
  if (!view.scale) return { start: 0, end: 0 };

  return {
    start: Math.max(0, (view.top - view.height * overscan) / view.scale),
    end: (view.top + view.height * (1 + overscan)) / view.scale,
  };
}

export function intersectsRange(box: Box, range: SourceRange) {
  return box.y + box.h >= range.start && box.y <= range.end;
}

export function isVisible(box: Box, view: Viewport) {
  return (
    intersectsRange(box, sourceRange(view)) &&
    (box.x + box.w) * view.scale >= view.left &&
    box.x * view.scale <= view.left + view.pane
  );
}

export function scaledBox(box: Box, scale: number) {
  return {
    left: box.x * scale,
    top: box.y * scale,
    width: box.w * scale,
    height: box.h * scale,
  };
}

export function sourcePoint(
  localX: number,
  localY: number,
  view: Viewport,
  page: PageModel,
) {
  if (
    !view.scale ||
    localY < 0 ||
    localY >= view.height ||
    localX < PANE_INSET
  ) {
    return null;
  }

  const firstX = localX - PANE_INSET;
  const secondX = firstX - view.pane - PANE_GAP;

  const x =
    firstX >= 0 && firstX < view.pane
      ? firstX
      : secondX >= 0 && secondX < view.pane
        ? secondX
        : null;

  if (x === null) return null;

  const sourceX = (x + view.left) / view.scale;
  const sourceY = (localY + view.top) / view.scale;

  if (sourceX >= page.width || sourceY >= page.height) return null;

  return { x: sourceX, y: sourceY };
}

/**
 * Strictly smaller replaces the current candidate. Equal-area candidates
 * retain their source order, independently of the section's supplied idx.
 */
export function sectionAt(
  sections: Section[],
  x: number,
  y: number,
): Section | null {
  let result: Section | null = null;
  let smallest = Infinity;

  for (const section of sections) {
    const box = section.bbox;

    if (
      x < box.x ||
      y < box.y ||
      x > box.x + box.w ||
      y > box.y + box.h
    ) {
      continue;
    }

    const area = box.w * box.h;

    if (area < smallest) {
      smallest = area;
      result = section;
    }
  }

  return result;
}

export function clickLabel(click: Click) {
  return click.text.trim() || "Browser click";
}

export function hasRecordedClicks(report: Report) {
  return (
    report.agent.click_steps > 0 ||
    report.agent.clicks.length > 0 ||
    report.agent.runs.some(
      (run) =>
        run.channel === "browser" &&
        run.steps.some(
          (step) =>
            step.channel === "browser" &&
            (Boolean(step.clicked.trim()) ||
              /(?:^|_)click(?:$|_)/i.test(step.tool)),
        ),
    )
  );
}

function isPageRead(step: Step) {
  return (
    /(?:^|_)(snapshot|read_page)(?:$|_)/i.test(step.tool) ||
    /^read (?:the )?page\b/i.test(step.label)
  );
}

function isDirectPlanNavigation(step: Step, checkout: string) {
  if (!/(?:^|_)(navigate|open_url)(?:$|_)/i.test(step.tool)) {
    return false;
  }

  const destination = step.url_after.trim();

  if (!destination) return false;

  return (
    (Boolean(checkout.trim()) && destination === checkout.trim()) ||
    /(?:\/checkout\/|\/plans?\/|\/plan_[a-z0-9]+)/i.test(destination) ||
    /\bopen (?:the )?plan page\b/i.test(step.label)
  );
}

/**
 * Do not explain an absence of clicks from the run outcome alone.
 * Require an actual read followed by a direct plan navigation.
 */
export function hasDirectPlanNavigation(report: Report) {
  if (hasRecordedClicks(report)) return false;

  return report.agent.runs.some((run) => {
    if (run.channel !== "browser") return false;

    let read = false;

    for (const step of run.steps) {
      if (step.channel !== "browser") continue;
      if (isPageRead(step)) read = true;
      if (read && isDirectPlanNavigation(step, run.checkout)) return true;
    }

    return false;
  });
}

export function noClicksMessage(report: Report) {
  return hasRecordedClicks(report)
    ? "AI shoppers clicked, but the page positions weren’t saved."
    : "AI shoppers didn’t click on this page.";
}
```

=== FILE: web/src/components/viewer/useViewport.ts ===
```tsx
import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import type { Box, Report } from "../../types";
import { useReducedMotion } from "../ui";
import {
  clamp,
  EMPTY_VIEWPORT,
  measureViewport,
  type PageModel,
  type Viewport,
} from "./geometry";

interface SavedPosition {
  y: number;
  centerX: number;
}

// A tab revisit can restore its page position without putting scroll
// coordinates in the route or retaining old report objects indefinitely.
const positions = new WeakMap<Report, SavedPosition>();

export interface JumpOptions {
  box?: Box;
  align?: number;
  direct?: boolean;
}

export type JumpTo = (sourceY: number, options?: JumpOptions) => void;

/**
 * Evaluate cubic-bezier(.2,.8,.2,1) on the time axis, rather than using
 * the curve parameter as elapsed time.
 */
function snapEase(progress: number) {
  let low = 0;
  let high = 1;

  for (let i = 0; i < 13; i += 1) {
    const t = (low + high) / 2;
    const p = 1 - t;
    const x = 3 * p * p * t * 0.2 + 3 * p * t * t * 0.2 + t * t * t;

    if (x < progress) low = t;
    else high = t;
  }

  const t = (low + high) / 2;
  const p = 1 - t;

  return 3 * p * p * t * 0.8 + 3 * p * t * t + t * t * t;
}

export function useViewport(
  report: Report,
  page: PageModel,
  inspect: boolean,
) {
  const scroller = useRef<HTMLDivElement>(null);
  const [view, setView] = useState<Viewport>(EMPTY_VIEWPORT);
  const [emphasis, setEmphasis] = useState(0);

  const current = useRef<Viewport>(EMPTY_VIEWPORT);
  const previousZoom = useRef(inspect);
  const scrollFrame = useRef<number | null>(null);
  const animationFrame = useRef<number | null>(null);
  const reduceMotion = useReducedMotion();

  const cancelJump = useCallback(() => {
    if (animationFrame.current !== null) {
      cancelAnimationFrame(animationFrame.current);
      animationFrame.current = null;
    }
  }, []);

  const commit = useCallback(
    (next: Viewport) => {
      current.current = next;

      if (next.scale) {
        positions.set(report, {
          y: next.top / next.scale,
          centerX: (next.left + next.pane / 2) / next.scale,
        });
      }

      setView(next);
    },
    [report],
  );

  const readScroll = useCallback(() => {
    const element = scroller.current;
    const previous = current.current;

    if (!element || !previous.scale) return;

    const top = Math.max(0, element.scrollTop);
    const left = Math.max(0, element.scrollLeft);

    if (top === previous.top && left === previous.left) return;

    commit({ ...previous, top, left });
  }, [commit]);

  const scheduleRead = useCallback(() => {
    if (scrollFrame.current !== null) return;

    scrollFrame.current = requestAnimationFrame(() => {
      scrollFrame.current = null;
      readScroll();
    });
  }, [readScroll]);

  useLayoutEffect(() => {
    const element = scroller.current;
    if (!element) return;

    function measure() {
      if (!element) return;

      const width = element.clientWidth;
      const height = element.clientHeight;

      if (!width || !height) return;

      const previous = current.current;
      const zoomChanged = inspect !== previousZoom.current;
      const next = measureViewport(width, height, page.width, inspect);

      if (
        previous.width === next.width &&
        previous.height === next.height &&
        previous.scale === next.scale
      ) {
        return;
      }

      if (previous.scale !== next.scale) cancelJump();

      const saved = positions.get(report);

      // Resize keeps the top source coordinate. Zoom keeps the source
      // point at the center of the existing viewport under that center.
      const sourceY = previous.scale
        ? (previous.top + (zoomChanged ? previous.height / 2 : 0)) /
          previous.scale
        : (saved?.y ?? 0);

      const centerX = previous.scale
        ? (previous.left + previous.pane / 2) / previous.scale
        : (saved?.centerX ?? page.width / 2);

      next.top = clamp(
        sourceY * next.scale - (zoomChanged ? height / 2 : 0),
        0,
        page.height * next.scale - height,
      );

      next.left = clamp(
        centerX * next.scale - next.pane / 2,
        0,
        page.width * next.scale - next.pane,
      );

      previousZoom.current = inspect;

      // An old scroll event must not overwrite the new source anchor
      // before React has committed the resized document geometry.
      if (scrollFrame.current !== null) {
        cancelAnimationFrame(scrollFrame.current);
        scrollFrame.current = null;
      }

      commit(next);
    }

    measure();

    const observer = new ResizeObserver(measure);
    observer.observe(element);

    return () => observer.disconnect();
  }, [cancelJump, commit, inspect, page, report]);

  useLayoutEffect(() => {
    const element = scroller.current;
    const next = current.current;

    if (!element || !next.scale) return;

    // The document has its new physical height/width at this point.
    // Setting scroll offsets before that commit would clamp them against
    // the previous document, especially when entering Inspect.
    element.scrollTop = next.top;
    element.scrollLeft = next.left;

    readScroll();
  }, [view.width, view.height, view.scale, readScroll]);

  useEffect(() => {
    const element = scroller.current;
    if (!element) return;

    element.addEventListener("scroll", scheduleRead, { passive: true });
    element.addEventListener("wheel", cancelJump, { passive: true });
    element.addEventListener("touchstart", cancelJump, { passive: true });
    element.addEventListener("pointerdown", cancelJump);
    element.addEventListener("keydown", cancelJump);

    return () => {
      element.removeEventListener("scroll", scheduleRead);
      element.removeEventListener("wheel", cancelJump);
      element.removeEventListener("touchstart", cancelJump);
      element.removeEventListener("pointerdown", cancelJump);
      element.removeEventListener("keydown", cancelJump);

      cancelJump();

      if (scrollFrame.current !== null) {
        cancelAnimationFrame(scrollFrame.current);
        scrollFrame.current = null;
      }
    };
  }, [cancelJump, scheduleRead]);

  const jump = useCallback<JumpTo>(
    (sourceY, options = {}) => {
      const element = scroller.current;
      const viewport = current.current;

      if (!element || !viewport.scale || !Number.isFinite(sourceY)) {
        return;
      }

      cancelJump();

      const { box, align = 0.25, direct = false } = options;
      const startTop = element.scrollTop;
      const startLeft = element.scrollLeft;

      const targetTop = clamp(
        sourceY * viewport.scale - viewport.height * align,
        0,
        page.height * viewport.scale - viewport.height,
      );

      let targetLeft = startLeft;

      if (box) {
        const left = box.x * viewport.scale;
        const right = (box.x + box.w) * viewport.scale;

        if (left < startLeft || right > startLeft + viewport.pane) {
          targetLeft = clamp(
            ((box.x + box.w / 2) * viewport.scale) - viewport.pane / 2,
            0,
            page.width * viewport.scale - viewport.pane,
          );
        }
      }

      const distance = Math.abs(targetTop - startTop);
      const far = distance > viewport.height * 3;

      function write(top: number, left: number) {
        if (!element) return;
        element.scrollTop = top;
        element.scrollLeft = left;
        readScroll();
      }

      if (
        direct ||
        reduceMotion ||
        far ||
        (distance < 1 && Math.abs(targetLeft - startLeft) < 1)
      ) {
        write(targetTop, targetLeft);

        if (far && !direct && !reduceMotion) {
          setEmphasis((value) => value + 1);
        }

        return;
      }

      const began = performance.now();

      function tick(now: number) {
        const progress = clamp((now - began) / 240, 0, 1);
        const eased = progress === 1 ? 1 : snapEase(progress);

        write(
          startTop + (targetTop - startTop) * eased,
          startLeft + (targetLeft - startLeft) * eased,
        );

        if (progress < 1) {
          animationFrame.current = requestAnimationFrame(tick);
        } else {
          animationFrame.current = null;
        }
      }

      animationFrame.current = requestAnimationFrame(tick);
    },
    [cancelJump, page, readScroll, reduceMotion],
  );

  return {
    scroller,
    view,
    ready: view.scale > 0,
    jump,
    cancelJump,
    emphasis,
  };
}
```

=== FILE: web/src/components/viewer/ViewerMenu.tsx ===
```tsx
import {
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type CSSProperties,
  type KeyboardEvent,
  type ReactNode,
} from "react";
import { cx, Icon } from "../ui";

export interface ViewerMenuItem {
  key: string;
  label: string;
  prefix?: ReactNode;
  detail?: ReactNode;
  selected?: boolean;
  onSelect: () => void;
}

interface ViewerMenuProps {
  label: string;
  items: ViewerMenuItem[];
  children?: ReactNode;
  emptyReason?: string;
  title?: string;
  className?: string;
  buttonClassName?: string;
  placement?: "below" | "left";
  style?: CSSProperties;
  showChevron?: boolean;
}

export const controlFocus =
  "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent";

export const controlButton = cx(
  "inline-flex min-h-10 items-center justify-center gap-2 rounded-control",
  "border border-line bg-surface px-3 text-control font-[600] text-ink",
  "transition-colors duration-100 hover:bg-hover motion-reduce:transition-none",
  controlFocus,
);

export default function ViewerMenu({
  label,
  items,
  children,
  emptyReason,
  title,
  className,
  buttonClassName,
  placement = "below",
  style,
  showChevron = true,
}: ViewerMenuProps) {
  const id = useId();
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const buttons = useRef<Array<HTMLButtonElement | null>>([]);

  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const [position, setPosition] = useState<CSSProperties>({});
  const typeahead = useRef({ text: "", time: 0 });
  const disabled = items.length === 0;

  const close = useCallback((restoreFocus = false) => {
    setOpen(false);

    if (restoreFocus) {
      trigger.current?.focus({ preventScroll: true });
    }
  }, []);

  function show(last = false) {
    if (disabled) return;

    const selected = items.findIndex((item) => item.selected);

    setActive(last ? items.length - 1 : Math.max(0, selected));
    setOpen(true);
  }

  useLayoutEffect(() => {
    if (!open) return;

    function place() {
      const button = trigger.current;
      const menu = panel.current;
      const wrapper = root.current;

      if (!button || !menu || !wrapper) return;

      const anchor = button.getBoundingClientRect();
      const bounds = wrapper.getBoundingClientRect();
      const margin = 12;
      const gap = 8;
      const width = Math.min(360, window.innerWidth - margin * 2);

      let maxHeight = Math.min(360, window.innerHeight - margin * 2);
      let x = anchor.left;
      let y = anchor.bottom + gap;

      if (placement === "left") {
        x = anchor.left - width - gap;
        y = anchor.top + anchor.height / 2 - menu.scrollHeight / 2;
      } else {
        const below = window.innerHeight - anchor.bottom - gap - margin;
        const above = anchor.top - gap - margin;

        if (below < 160 && above > below) {
          maxHeight = Math.min(maxHeight, above);
          y = anchor.top - gap - Math.min(menu.scrollHeight, maxHeight);
        } else {
          maxHeight = Math.min(maxHeight, Math.max(120, below));
        }
      }

      x = Math.max(margin, Math.min(x, window.innerWidth - width - margin));
      y = Math.max(
        margin,
        Math.min(
          y,
          window.innerHeight - Math.min(menu.scrollHeight, maxHeight) - margin,
        ),
      );

      setPosition({
        width,
        maxHeight,
        left: x - bounds.left,
        top: y - bounds.top,
      });
    }

    place();
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);

    return () => {
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
    };
  }, [open, placement]);

  useLayoutEffect(() => {
    if (!open) return;

    const item = buttons.current[active];
    const menu = panel.current;

    if (!item || !menu) return;

    item.focus({ preventScroll: true });

    if (item.offsetTop < menu.scrollTop) {
      menu.scrollTop = item.offsetTop;
    } else if (
      item.offsetTop + item.offsetHeight >
      menu.scrollTop + menu.clientHeight
    ) {
      menu.scrollTop = item.offsetTop + item.offsetHeight - menu.clientHeight;
    }
  }, [open, active, position]);

  useEffect(() => {
    if (!open) return;

    function outside(event: PointerEvent) {
      if (
        event.target instanceof Node &&
        !root.current?.contains(event.target)
      ) {
        close();
      }
    }

    function escape(event: globalThis.KeyboardEvent) {
      if (event.key !== "Escape") return;

      event.preventDefault();
      event.stopPropagation();
      close(true);
    }

    document.addEventListener("pointerdown", outside, true);
    document.addEventListener("keydown", escape, true);

    return () => {
      document.removeEventListener("pointerdown", outside, true);
      document.removeEventListener("keydown", escape, true);
    };
  }, [close, open]);

  function onMenuKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    switch (event.key) {
      case "ArrowDown":
        event.preventDefault();
        setActive((i) => (i + 1) % items.length);
        break;

      case "ArrowUp":
        event.preventDefault();
        setActive((i) => (i - 1 + items.length) % items.length);
        break;

      case "Home":
        event.preventDefault();
        setActive(0);
        break;

      case "End":
        event.preventDefault();
        setActive(items.length - 1);
        break;

      case "Tab":
        // Put the trigger back in the natural tab sequence before the
        // browser performs its default forward/backward focus movement.
        close(true);
        break;

      default: {
        if (
          event.key.length !== 1 ||
          event.key === " " ||
          event.ctrlKey ||
          event.metaKey ||
          event.altKey
        ) {
          return;
        }

        event.preventDefault();

        const now = performance.now();
        const previous = typeahead.current;
        const text =
          (now - previous.time < 600 ? previous.text : "") +
          event.key.toLocaleLowerCase();

        typeahead.current = { text, time: now };

        for (let offset = 1; offset <= items.length; offset += 1) {
          const index = (active + offset) % items.length;

          if (items[index].label.toLocaleLowerCase().startsWith(text)) {
            setActive(index);
            break;
          }
        }
      }
    }
  }

  return (
    <div
      ref={root}
      className={cx("relative min-w-0", open && "z-50", className)}
      style={style}
      onBlur={(event) => {
        if (
          event.relatedTarget instanceof Node &&
          !event.currentTarget.contains(event.relatedTarget)
        ) {
          close();
        }
      }}
    >
      <button
        ref={trigger}
        type="button"
        aria-label={label}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        aria-disabled={disabled || undefined}
        aria-describedby={disabled && emptyReason ? `${id}-reason` : undefined}
        title={disabled ? emptyReason : title}
        className={cx(
          buttonClassName ?? controlButton,
          disabled && "cursor-not-allowed text-ink-3 opacity-70 hover:bg-surface",
          open && "bg-hover",
        )}
        onClick={() => {
          if (open) close();
          else show();
        }}
        onKeyDown={(event) => {
          if (event.key === "ArrowDown" || event.key === "ArrowUp") {
            event.preventDefault();
            show(event.key === "ArrowUp");
          }
        }}
      >
        {children ?? label}
        {showChevron && (
          <Icon.chevron
            className={cx(
              "shrink-0 text-ink-3 transition-transform duration-100 motion-reduce:transition-none",
              open && "rotate-180",
            )}
          />
        )}
      </button>

      {disabled && emptyReason && (
        <span id={`${id}-reason`} className="sr-only">
          {emptyReason}
        </span>
      )}

      {open && !disabled && (
        <div
          ref={panel}
          id={id}
          role="menu"
          aria-label={label}
          onKeyDown={onMenuKeyDown}
          className={cx(
            "absolute z-50 overflow-y-auto overscroll-contain rounded-control",
            "border border-line bg-surface p-1 text-ink shadow-xl shadow-canvas/35",
          )}
          style={position}
        >
          {items.map((item, index) => (
            <button
              key={item.key}
              ref={(element) => {
                buttons.current[index] = element;
              }}
              type="button"
              role="menuitem"
              tabIndex={index === active ? 0 : -1}
              aria-current={item.selected || undefined}
              className={cx(
                "flex min-h-10 w-full items-start gap-3 rounded-badge px-3 py-2.5",
                "text-left text-control font-[500] outline-none",
                "hover:bg-hover focus-visible:bg-accent-tint",
                "focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent",
                item.selected && "bg-accent-tint text-accent",
              )}
              onClick={() => {
                close(true);
                item.onSelect();
              }}
            >
              {item.prefix !== undefined && (
                <span className="mt-px shrink-0 tabular-nums">
                  {item.prefix}
                </span>
              )}

              <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">
                {item.label}
              </span>

              {item.detail !== undefined && (
                <span className="shrink-0 text-annot text-ink-2 tabular-nums">
                  {item.detail}
                </span>
              )}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
```

=== FILE: web/src/components/viewer/ViewerControls.tsx ===
```tsx
import type { Fix, Report, Section } from "../../types";
import {
  AudienceBadge,
  cx,
  Icon,
  SideLabel,
} from "../ui";
import {
  clickLabel,
  noClicksMessage,
  type LocatedClick,
  type LocatedFix,
  type PageModel,
  type Viewport,
  PANE_GAP,
  PANE_INSET,
} from "./geometry";
import ViewerMenu, {
  controlButton,
  controlFocus,
} from "./ViewerMenu";
import { OutcomeMark } from "./Annotations";

interface ToolbarProps {
  report: Report;
  page: PageModel;
  inspect: boolean;
  onInspect: (inspect: boolean) => void;
  section: Section | null;
  selectedSection: Section | null;
  selectedFix: Fix | null;
  selectedClick: number | null;
  onSection: (section: Section) => void;
  onClearSection: () => void;
  onClick: (click: LocatedClick) => void;
  onFix: (fix: LocatedFix) => void;
}

export function ViewerToolbar({
  report,
  page,
  inspect,
  onInspect,
  section,
  selectedSection,
  selectedFix,
  selectedClick,
  onSection,
  onClearSection,
  onClick,
  onFix,
}: ToolbarProps) {
  const sectionAvailable = page.sections.length > 0;

  return (
    <div
      role="group"
      aria-label="Page inspection controls"
      className={cx(
        "flex flex-wrap items-center gap-2 border-b border-line px-3 py-2",
        "lg:flex-nowrap lg:gap-3",
      )}
    >
      <ViewerMenu
        label="Jump to a click"
        className="shrink-0"
        emptyReason={noClicksMessage(report)}
        items={page.clicks.map((click) => ({
          key: String(click.index),
          label: clickLabel(click),
          selected: click.index === selectedClick,
          prefix: <OutcomeMark outcome={click.outcome} />,
          detail: `y ${click.bbox.y}px`,
          onSelect: () => onClick(click),
        }))}
      />

      <ViewerMenu
        label="Show fixes"
        className="shrink-0"
        emptyReason={
          report.fixes.length
            ? "No specific page location was recorded for these fixes."
            : "No fixes were reported for this store."
        }
        items={page.fixes.map((fix) => ({
          key: fix.id,
          label: fix.title,
          selected: fix.id === selectedFix?.id,
          prefix: (
            <span className="font-[600] text-accent">{fix.rank}</span>
          ),
          onSelect: () => onFix(fix),
        }))}
      />

      <div className="order-last flex min-w-0 basis-full items-center gap-1 lg:order-none lg:flex-1 lg:basis-auto">
        {sectionAvailable ? (
          <>
            <ViewerMenu
              label="Jump to a section"
              title={section?.name ?? "Jump to a section"}
              className="min-w-0 flex-1"
              buttonClassName={cx(
                "flex min-h-10 w-full min-w-0 items-center gap-2 rounded-control",
                "px-3 text-control hover:bg-hover",
                controlFocus,
              )}
              items={page.sections.map((entry, index) => ({
                key: `${entry.idx}-${index}`,
                label: entry.name,
                selected: entry === selectedSection,
                detail: `y ${entry.bbox.y}px`,
                onSelect: () => onSection(entry),
              }))}
            >
              <Icon.target className="shrink-0 text-ink-3" />

              <span
                className={cx(
                  "min-w-0 flex-1 truncate text-left",
                  section ? "font-[600] text-ink" : "font-[500] text-ink-2",
                )}
              >
                {section?.name ?? "Jump to a section"}
              </span>
            </ViewerMenu>

            {selectedSection && (
              <button
                type="button"
                aria-label="Clear selected section"
                title="Clear selected section"
                onClick={onClearSection}
                className={cx(
                  "grid size-9 shrink-0 place-items-center rounded-control text-ink-2 hover:bg-hover hover:text-ink",
                  controlFocus,
                )}
              >
                <Icon.close />
              </button>
            )}
          </>
        ) : (
          <span className="px-3 text-annot text-ink-2">
            Section highlighting isn’t available for this page.
          </span>
        )}
      </div>

      <div
        role="group"
        aria-label="Image scale"
        className="ml-auto flex shrink-0 items-center rounded-control border border-line bg-canvas p-0.5"
      >
        {(["Fit width", "Inspect"] as const).map((label) => {
          const active = inspect === (label === "Inspect");

          return (
            <button
              key={label}
              type="button"
              aria-pressed={active}
              title={
                label === "Inspect"
                  ? "Enlarge both views and pan them together"
                  : "Fit both views to their columns"
              }
              className={cx(
                "min-h-[34px] rounded-[6px] px-3 text-control font-[600]",
                "transition-colors duration-100 motion-reduce:transition-none",
                controlFocus,
                active
                  ? "bg-accent-tint text-accent"
                  : "text-ink-2 hover:bg-hover hover:text-ink",
              )}
              onClick={() => onInspect(label === "Inspect")}
            >
              {label}
            </button>
          );
        })}
      </div>
    </div>
  );
}

interface FixBarProps {
  fix: Fix;
  located: boolean;
  onBack: () => void;
  onClose: () => void;
}

export function FixBar({ fix, located, onBack, onClose }: FixBarProps) {
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-2 border-b border-line bg-accent-tint px-4 py-2">
      <Icon.target className="shrink-0 text-accent" />

      <AudienceBadge affects={fix.affects} size="sm" />

      <div className="min-w-0 flex-1 basis-48" aria-live="polite">
        <p className="text-control font-[650] text-ink [overflow-wrap:anywhere]">
          {fix.title}
        </p>

        {!located && (
          <p className="mt-0.5 text-annot text-ink-2">
            No specific page location was recorded for this fix.
          </p>
        )}
      </div>

      <button
        type="button"
        className={cx(
          controlButton,
          "min-h-9 border-transparent bg-transparent text-accent",
        )}
        onClick={onBack}
      >
        <Icon.arrowLeft />
        Back to fixes
      </button>

      <button
        type="button"
        aria-label="Close fix inspection"
        title="Close fix inspection"
        className={cx(
          "grid size-9 shrink-0 place-items-center rounded-control text-ink-2 hover:bg-hover hover:text-ink",
          controlFocus,
        )}
        onClick={onClose}
      >
        <Icon.close />
      </button>
    </div>
  );
}

export function PaneHeadings({ view }: { view: Viewport }) {
  return (
    <div className="grid grid-cols-[minmax(0,1fr)_80px] border-b border-line">
      <div
        className="grid min-w-0 grid-cols-2"
        style={{
          width: view.width || undefined,
          paddingInline: PANE_INSET,
          columnGap: PANE_GAP,
        }}
      >
        <div className="min-w-0 px-3 py-3">
          <div className="text-pane font-[650] text-human">
            <SideLabel side="human" />
          </div>
          <p className="mt-0.5 text-annot font-[450] text-ink-2">
            Predicted gaze (Foveacast)
          </p>
        </div>

        <div className="relative min-w-0 px-3 py-3">
          <span
            aria-hidden="true"
            className="absolute inset-y-0 -left-2 w-px bg-line"
          />
          <div className="text-pane font-[650] text-shopper">
            <SideLabel side="agent" />
          </div>
          <p className="mt-0.5 text-annot font-[450] text-ink-2">
            Browser clicks
          </p>
        </div>
      </div>

      <div className="flex flex-col items-center justify-center gap-1 border-l border-line px-1 text-compact font-[600] text-ink-2">
        <Icon.map />
        <span>Page map</span>
      </div>
    </div>
  );
}

export function ViewerFooter() {
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-5 gap-y-2 border-t border-line px-4 py-3">
      <p className="text-annot font-[450] text-ink-2">
        A prediction for an average viewer, not a measurement of your visitors.
      </p>

      <ul
        aria-label="Browser click outcomes"
        title="Boxes show where AI shoppers clicked. Colors indicate whether the runs succeeded or failed."
        className="flex flex-wrap items-center gap-x-5 gap-y-2 text-annot font-[500] text-ink-2"
      >
        <li className="flex items-center gap-2">
          <OutcomeMark outcome="success" />
          Successful runs
        </li>
        <li className="flex items-center gap-2">
          <OutcomeMark outcome="failure" />
          Failed runs
        </li>
        <li className="flex items-center gap-2">
          <OutcomeMark outcome="mixed" />
          Both
        </li>
      </ul>
    </div>
  );
}
```

=== FILE: web/src/components/viewer/Annotations.tsx ===
```tsx
import {
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  type CSSProperties,
  type RefObject,
} from "react";
import type { Box, Click } from "../../types";
import { cx, Icon, useReducedMotion } from "../ui";
import {
  clamp,
  clickLabel,
  isVisible,
  PANE_GAP,
  PANE_INSET,
  scaledBox,
  type LocatedClick,
  type Viewport,
} from "./geometry";
import { controlFocus } from "./ViewerMenu";

type Outcome = Click["outcome"];

export const outcomeColor: Record<Outcome, string> = {
  success: "text-success",
  failure: "text-failure",
  mixed: "text-mixed",
};

export const outcomeBackground: Record<Outcome, string> = {
  success: "bg-success",
  failure: "bg-failure",
  mixed: "bg-mixed",
};

const outcomeStroke: Record<Outcome, string> = {
  success: "border-2 border-solid",
  failure: "border-2 border-dashed",
  mixed: "border-[4px] border-double",
};

const outcomeName: Record<Outcome, string> = {
  success: "Successful runs",
  failure: "Failed runs",
  mixed: "Both successful and failed runs",
};

export function OutcomeMark({ outcome }: { outcome: Outcome }) {
  return (
    <span
      aria-hidden="true"
      className={cx(
        "inline-grid size-[18px] shrink-0 place-items-center rounded-[4px] border-current bg-surface",
        outcomeColor[outcome],
        outcomeStroke[outcome],
      )}
    >
      {outcome === "success" && <Icon.check className="size-3" />}
      {outcome === "failure" && <Icon.close className="size-3" />}

      {outcome === "mixed" && (
        <svg
          viewBox="0 0 12 12"
          className="size-2.5"
          fill="none"
          aria-hidden="true"
        >
          <path
            d="M2 10 10 2M2 2h3M2 2v3M10 10H7m3 0V7"
            stroke="currentColor"
            strokeWidth="1.5"
            strokeLinecap="round"
          />
        </svg>
      )}
    </span>
  );
}

function useDestinationEmphasis(
  ref: RefObject<HTMLElement>,
  emphasis: number,
  active: boolean,
) {
  const reduced = useReducedMotion();

  useLayoutEffect(() => {
    const element = ref.current;

    if (!element || !emphasis || !active || reduced || !element.animate) {
      return;
    }

    const animation = element.animate(
      [
        { outline: "5px solid currentColor", outlineOffset: "3px" },
        { outline: "0px solid transparent", outlineOffset: "3px" },
      ],
      { duration: 160, easing: "ease-out" },
    );

    return () => animation.cancel();
  }, [active, emphasis, reduced, ref]);
}

interface HighlightProps {
  box: Box;
  scale: number;
  kind: "human" | "agent" | "fix";
  emphasis?: number;
}

export function Highlight({
  box,
  scale,
  kind,
  emphasis = 0,
}: HighlightProps) {
  const element = useRef<HTMLDivElement>(null);
  const reduced = useReducedMotion();
  const geometry = scaledBox(box, scale);

  const bracket = Math.max(
    0,
    Math.min(18, geometry.width / 3, geometry.height / 3),
  );

  const pinned = kind === "fix";

  useDestinationEmphasis(element, emphasis, true);

  useLayoutEffect(() => {
    const target = element.current;

    if (!target || reduced || !target.animate) return;

    const animation = target.animate(
      [{ opacity: 0.35 }, { opacity: 1 }],
      { duration: 90, easing: "ease-out" },
    );

    return () => animation.cancel();
  }, [box, reduced]);

  return (
    <div
      ref={element}
      aria-hidden="true"
      className={cx(
        "pointer-events-none absolute border-current",
        pinned ? "z-20 border-2" : "z-10 border",
        kind === "human" && "text-human",
        kind === "agent" && "text-shopper",
        pinned && "text-accent",
      )}
      style={{
        ...geometry,
        backgroundColor: pinned
          ? "color-mix(in srgb, currentColor 12%, transparent)"
          : "color-mix(in srgb, currentColor 7%, transparent)",
        boxShadow: pinned
          ? "0 0 0 1px var(--color-surface), inset 0 0 0 1px var(--color-surface)"
          : "0 0 0 1px color-mix(in srgb, var(--color-surface) 60%, transparent)",
      }}
    >
      {[
        "-left-px -top-px border-t-[3px] border-l-[3px]",
        "-right-px -top-px border-t-[3px] border-r-[3px]",
        "-bottom-px -left-px border-b-[3px] border-l-[3px]",
        "-right-px -bottom-px border-r-[3px] border-b-[3px]",
      ].map((corner) => (
        <span
          key={corner}
          className={cx("absolute border-current", corner)}
          style={{ width: bracket, height: bracket }}
        />
      ))}
    </div>
  );
}

interface ClickAnnotationProps {
  click: LocatedClick;
  view: Viewport;
  selected: boolean;
  emphasis: number;
  onSelect: (click: LocatedClick) => void;
}

export function ClickAnnotation({
  click,
  view,
  selected,
  emphasis,
  onSelect,
}: ClickAnnotationProps) {
  const button = useRef<HTMLButtonElement>(null);
  const geometry = scaledBox(click.bbox, view.scale);
  const label = clickLabel(click);
  const chipWidth = Math.max(0, Math.min(248, view.pane - 16));

  const chipLeft = clamp(
    geometry.left,
    view.left + 4,
    view.left + view.pane - chipWidth - 4,
  );

  const above = geometry.top >= 32;
  const visible = isVisible(click.bbox, view);

  useDestinationEmphasis(button, emphasis, selected);

  return (
    <button
      ref={button}
      type="button"
      data-click-index={click.index}
      aria-label={`${label} ×${click.n_clicks}. ${outcomeName[click.outcome]}.`}
      aria-haspopup="dialog"
      aria-expanded={selected}
      title={label}
      tabIndex={visible ? 0 : -1}
      className={cx(
        "group absolute cursor-pointer rounded-[4px] border-current bg-transparent",
        "transition-shadow duration-[120ms] ease-out motion-reduce:transition-none",
        "focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-accent",
        outcomeStroke[click.outcome],
        outcomeColor[click.outcome],
        selected ? "z-40" : "z-30 hover:z-40 focus-visible:z-40",
      )}
      style={{
        ...geometry,
        boxShadow: selected
          ? "0 0 0 2px var(--color-surface), 0 0 0 4px currentColor, inset 0 0 0 1px var(--color-surface)"
          : "0 0 0 2px var(--color-surface), inset 0 0 0 1px var(--color-surface)",
      }}
      onClick={() => onSelect(click)}
    >
      <span className="absolute -inset-1.5" aria-hidden="true" />

      <span
        aria-hidden="true"
        className={cx(
          "absolute inline-flex w-max items-center gap-1.5 rounded-badge",
          "border border-current bg-surface px-2 py-1 text-annot font-[600]",
          "shadow-sm ring-1 ring-surface group-hover:ring-2 group-hover:ring-current",
        )}
        style={{
          left: chipLeft - geometry.left - 2,
          maxWidth: chipWidth,
          ...(above
            ? { bottom: "calc(100% + 5px)" }
            : { top: "calc(100% + 5px)" }),
        }}
      >
        <OutcomeMark outcome={click.outcome} />

        <span className="min-w-0 truncate text-ink">{label}</span>

        <span className="shrink-0 tabular-nums">
          ×{click.n_clicks}
        </span>
      </span>
    </button>
  );
}

interface ClickPopoverProps {
  click: LocatedClick;
  view: Viewport;
  onClose: (restoreFocus: boolean) => void;
  onRuns: () => void;
}

export function ClickPopover({
  click,
  view,
  onClose,
  onRuns,
}: ClickPopoverProps) {
  const popup = useRef<HTMLDivElement>(null);
  const titleId = useId();
  const reduced = useReducedMotion();
  const latestClose = useRef(onClose);

  useLayoutEffect(() => {
    latestClose.current = onClose;
  }, [onClose]);

  useLayoutEffect(() => {
    const element = popup.current;
    if (!element) return;

    element.focus({ preventScroll: true });

    if (reduced || !element.animate) return;

    const animation = element.animate(
      [{ opacity: 0 }, { opacity: 1 }],
      { duration: 120, easing: "ease-out" },
    );

    return () => animation.cancel();
  }, [click.index, reduced]);

  useEffect(() => {
    function outside(event: PointerEvent) {
      const target = event.target;

      if (!(target instanceof Element)) return;
      if (popup.current?.contains(target)) return;
      if (target.closest("[data-click-index]")) return;

      latestClose.current(false);
    }

    function escape(event: KeyboardEvent) {
      if (event.key !== "Escape" || event.defaultPrevented) return;

      event.preventDefault();
      latestClose.current(true);
    }

    document.addEventListener("pointerdown", outside, true);
    document.addEventListener("keydown", escape);

    return () => {
      document.removeEventListener("pointerdown", outside, true);
      document.removeEventListener("keydown", escape);
    };
  }, []);

  const width = Math.min(320, Math.max(1, view.pane - 16));
  const box = scaledBox(click.bbox, view.scale);

  const paneStart = PANE_INSET + view.pane + PANE_GAP;

  const left = paneStart + clamp(
    box.left - view.left + box.width / 2 - width / 2,
    8,
    view.pane - width - 8,
  );

  const below = box.top + box.height - view.top + 12;
  const above = box.top - view.top - 12;

  const position: CSSProperties =
    view.height - below >= 218 || below < view.height / 2
      ? { top: clamp(below, 8, view.height - 218) }
      : { bottom: Math.max(8, view.height - above) };

  const runs = click.runs.length;

  return (
    <div
      ref={popup}
      role="dialog"
      aria-modal="false"
      aria-labelledby={titleId}
      tabIndex={-1}
      className={cx(
        "absolute z-40 overflow-y-auto overscroll-contain rounded-surface",
        "border border-line bg-surface p-4 text-ink shadow-xl shadow-canvas/45",
        "outline-none focus-visible:ring-2 focus-visible:ring-accent",
      )}
      style={{
        ...position,
        left,
        width,
        maxHeight: Math.max(0, view.height - 16),
      }}
    >
      <div className="flex items-start gap-2">
        <span className="mt-1">
          <OutcomeMark outcome={click.outcome} />
        </span>

        <h3
          id={titleId}
          className="min-w-0 flex-1 text-lead font-[650] [overflow-wrap:anywhere]"
        >
          {clickLabel(click)}
        </h3>

        <button
          type="button"
          aria-label="Close click details"
          className={cx(
            "-mr-1 -mt-1 grid size-8 shrink-0 place-items-center rounded-badge",
            "text-ink-2 hover:bg-hover hover:text-ink",
            controlFocus,
          )}
          onClick={() => onClose(true)}
        >
          <Icon.close />
        </button>
      </div>

      <p className="mt-3 text-control font-[600] tabular-nums">
        Observed in {runs} {runs === 1 ? "run" : "runs"}
      </p>

      <div className="mt-1 space-y-0.5 text-data font-[450] text-ink-2 tabular-nums">
        <p>
          {click.on_success} {click.on_success === 1 ? "click" : "clicks"} on
          successful runs
        </p>
        <p>
          {click.on_failure} {click.on_failure === 1 ? "click" : "clicks"} on
          failed runs
        </p>
      </div>

      <button
        type="button"
        className={cx(
          "mt-4 inline-flex min-h-10 w-full items-center justify-center",
          "rounded-control bg-accent px-3 text-control font-[600] text-on-accent",
          "hover:opacity-90",
          controlFocus,
        )}
        onClick={onRuns}
      >
        View matching runs
      </button>
    </div>
  );
}
```

=== FILE: web/src/components/viewer/SectionMap.tsx ===
```tsx
import {
  useLayoutEffect,
  useMemo,
  useRef,
  type KeyboardEvent,
  type PointerEvent,
} from "react";
import { cx, useReducedMotion } from "../ui";
import {
  clamp,
  clickLabel,
  type LocatedClick,
  type LocatedFix,
  type PageModel,
  type Viewport,
} from "./geometry";
import { outcomeBackground, OutcomeMark } from "./Annotations";
import ViewerMenu, { controlFocus } from "./ViewerMenu";
import type { JumpTo } from "./useViewport";

type Marker =
  | { kind: "click"; y: number; record: LocatedClick }
  | { kind: "fix"; y: number; record: LocatedFix };

interface MarkerGroup {
  start: number;
  end: number;
  markers: Marker[];
}

interface SectionMapProps {
  page: PageModel;
  view: Viewport;
  scrollId: string;
  jump: JumpTo;
  emphasis: number;
  onClick: (click: LocatedClick) => void;
  onFix: (fix: LocatedFix) => void;
}

function groupMarkers(markers: Marker[], height: number, sourceHeight: number) {
  const groups: MarkerGroup[] = [];

  for (const marker of [...markers].sort((a, b) => a.y - b.y)) {
    const y = clamp((marker.y / sourceHeight) * height, 0, height);
    const last = groups[groups.length - 1];

    if (last && y - last.end < 24) {
      last.end = y;
      last.markers.push(marker);
    } else {
      groups.push({ start: y, end: y, markers: [marker] });
    }
  }

  return groups;
}

function markerLabel(marker: Marker) {
  return marker.kind === "click"
    ? clickLabel(marker.record)
    : marker.record.title;
}

function markerKey(marker: Marker) {
  return marker.kind === "click"
    ? `click-${marker.record.index}`
    : `fix-${marker.record.id}`;
}

function MarkerGlyph({ marker }: { marker: Marker }) {
  return (
    <span
      aria-hidden="true"
      className={cx(
        "absolute left-1/2 top-1/2 size-2.5 -translate-x-1/2 -translate-y-1/2",
        "ring-2 ring-surface",
        marker.kind === "fix"
          ? "rounded-[2px] bg-accent"
          : cx("rounded-full", outcomeBackground[marker.record.outcome]),
      )}
    />
  );
}

interface MarkerLaneProps {
  groups: MarkerGroup[];
  lane: "click" | "fix";
  pageHeight: number;
  height: number;
  onSelect: (marker: Marker) => void;
}

function MarkerLane({
  groups,
  lane,
  pageHeight,
  height,
  onSelect,
}: MarkerLaneProps) {
  return (
    <>
      {groups.map((group) => {
        const first = group.markers[0];
        const start = Math.max(0, group.start - 12);
        const end = Math.min(height, group.end + 12);
        const style = {
          top: start,
          height: Math.max(1, end - start),
          left: lane === "fix" ? 12 : 44,
          width: 24,
        };

        const title = group.markers.map(markerLabel).join("\n");

        const glyphs = group.markers.map((marker) => (
          <span
            key={markerKey(marker)}
            className="pointer-events-none absolute inset-x-0"
            style={{
              top: clamp(
                (marker.y / pageHeight) * height - start,
                0,
                end - start,
              ),
            }}
          >
            <MarkerGlyph marker={marker} />
          </span>
        ));

        if (group.markers.length === 1) {
          return (
            <button
              key={markerKey(first)}
              type="button"
              title={title}
              aria-label={
                first.kind === "fix"
                  ? `Show fix: ${title}`
                  : `Inspect click: ${title}`
              }
              onClick={() => onSelect(first)}
              style={style}
              className={cx(
                "absolute z-20 rounded-badge hover:bg-hover",
                controlFocus,
              )}
            >
              {glyphs}
            </button>
          );
        }

        return (
          <ViewerMenu
            key={markerKey(first)}
            label={lane === "fix" ? "Choose a fix" : "Choose a click"}
            title={title}
            placement="left"
            className="absolute z-20"
            style={style}
            showChevron={false}
            buttonClassName={cx(
              "relative block size-full rounded-badge hover:bg-hover",
              controlFocus,
            )}
            items={group.markers.map((marker) => ({
              key: markerKey(marker),
              label: markerLabel(marker),
              prefix:
                marker.kind === "fix" ? (
                  <span className="font-[600] text-accent">
                    {marker.record.rank}
                  </span>
                ) : (
                  <OutcomeMark outcome={marker.record.outcome} />
                ),
              detail: `y ${marker.record.bbox.y}px`,
              onSelect: () => onSelect(marker),
            }))}
          >
            {glyphs}
          </ViewerMenu>
        );
      })}
    </>
  );
}

interface Drag {
  pointerId: number;
  offset: number;
  start: number;
  moved: boolean;
}

export default function SectionMap({
  page,
  view,
  scrollId,
  jump,
  emphasis,
  onClick,
  onFix,
}: SectionMapProps) {
  const track = useRef<HTMLDivElement>(null);
  const thumb = useRef<HTMLDivElement>(null);
  const drag = useRef<Drag | null>(null);
  const reduced = useReducedMotion();

  const height = view.height;
  const viewportHeight = view.scale ? view.height / view.scale : 0;
  const maxSourceY = Math.max(0, page.height - viewportHeight);
  const sourceTop = view.scale
    ? clamp(view.top / view.scale, 0, maxSourceY)
    : 0;

  const thumbTop = (sourceTop / page.height) * height;
  const thumbHeight = Math.min(
    height,
    (viewportHeight / page.height) * height,
  );

  const clickGroups = useMemo(
    () =>
      groupMarkers(
        page.clicks.map((record) => ({
          kind: "click" as const,
          y: record.bbox.y + record.bbox.h / 2,
          record,
        })),
        height,
        page.height,
      ),
    [height, page],
  );

  const fixGroups = useMemo(
    () =>
      groupMarkers(
        page.fixes.map((record) => ({
          kind: "fix" as const,
          y: record.bbox.y + record.bbox.h / 2,
          record,
        })),
        height,
        page.height,
      ),
    [height, page],
  );

  useLayoutEffect(() => {
    const element = thumb.current;

    if (!element || !emphasis || reduced || !element.animate) return;

    const animation = element.animate(
      [
        { boxShadow: "0 0 0 4px var(--color-accent)" },
        { boxShadow: "0 0 0 0px transparent" },
      ],
      { duration: 160, easing: "ease-out" },
    );

    return () => animation.cancel();
  }, [emphasis, reduced]);

  function getY(event: PointerEvent<HTMLDivElement>) {
    const bounds = event.currentTarget.getBoundingClientRect();

    return clamp(event.clientY - bounds.top, 0, bounds.height);
  }

  function scrub(y: number, offset: number) {
    if (!height) return;

    jump(((y - offset) / height) * page.height, {
      align: 0,
      direct: true,
    });
  }

  function onPointerDown(event: PointerEvent<HTMLDivElement>) {
    if (event.button !== 0 || !event.isPrimary || !height) return;

    event.preventDefault();
    event.currentTarget.focus({ preventScroll: true });
    event.currentTarget.setPointerCapture(event.pointerId);

    const y = getY(event);
    const center = thumbTop + thumbHeight / 2;
    const hitHeight = Math.max(32, thumbHeight);
    const onThumb = Math.abs(y - center) <= hitHeight / 2;

    drag.current = {
      pointerId: event.pointerId,
      offset: onThumb ? y - thumbTop : thumbHeight / 2,
      start: y,
      moved: false,
    };
  }

  function onPointerMove(event: PointerEvent<HTMLDivElement>) {
    const operation = drag.current;

    if (!operation || operation.pointerId !== event.pointerId) return;

    const y = getY(event);

    if (!operation.moved && Math.abs(y - operation.start) < 2) return;

    operation.moved = true;
    scrub(y, operation.offset);
  }

  function onPointerUp(event: PointerEvent<HTMLDivElement>) {
    const operation = drag.current;

    if (!operation || operation.pointerId !== event.pointerId) return;

    const y = getY(event);

    if (operation.moved) {
      scrub(y, operation.offset);
    } else if (height) {
      jump((y / height) * page.height, { align: 0.5 });
    }

    drag.current = null;

    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
  }

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (!view.scale) return;

    const line = 40 / view.scale;
    let next: number;

    switch (event.key) {
      case "Home":
        next = 0;
        break;
      case "End":
        next = maxSourceY;
        break;
      case "PageUp":
        next = sourceTop - viewportHeight;
        break;
      case "PageDown":
        next = sourceTop + viewportHeight;
        break;
      case "ArrowUp":
        next = sourceTop - line;
        break;
      case "ArrowDown":
        next = sourceTop + line;
        break;
      default:
        return;
    }

    event.preventDefault();

    jump(clamp(next, 0, maxSourceY), { align: 0, direct: true });
  }

  function select(marker: Marker) {
    if (marker.kind === "click") onClick(marker.record);
    else onFix(marker.record);
  }

  return (
    <aside
      aria-label="Page map"
      className="relative w-20 shrink-0 border-l border-line bg-surface"
    >
      <div
        className="relative"
        style={{ height: height || "100%" }}
      >
        <div
          ref={track}
          role="scrollbar"
          tabIndex={0}
          aria-label="Page position"
          aria-controls={scrollId}
          aria-orientation="vertical"
          aria-valuemin={0}
          aria-valuemax={Math.round(maxSourceY)}
          aria-valuenow={Math.round(sourceTop)}
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerCancel={() => {
            drag.current = null;
          }}
          onLostPointerCapture={() => {
            drag.current = null;
          }}
          onKeyDown={onKeyDown}
          className={cx(
            "absolute inset-0 cursor-crosshair touch-none select-none",
            "focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent",
            "active:cursor-grabbing",
          )}
        >
          <div
            aria-hidden="true"
            className="pointer-events-none absolute inset-y-0 left-3 right-3 border-x border-line bg-canvas"
          >
            {page.boundaries.map((y) => (
              <span
                key={y}
                className="absolute inset-x-1 h-px bg-line"
                style={{ top: `${(y / page.height) * 100}%` }}
              />
            ))}

            <div
              ref={thumb}
              className="absolute -inset-x-px border border-accent bg-accent-tint"
              style={{ top: thumbTop, height: thumbHeight }}
            >
              <div
                className="absolute inset-x-0 top-1/2 -translate-y-1/2"
                style={{ height: Math.max(32, thumbHeight) }}
              />
            </div>
          </div>
        </div>

        <MarkerLane
          groups={fixGroups}
          lane="fix"
          height={height}
          pageHeight={page.height}
          onSelect={select}
        />

        <MarkerLane
          groups={clickGroups}
          lane="click"
          height={height}
          pageHeight={page.height}
          onSelect={select}
        />
      </div>
    </aside>
  );
}
```

=== FILE: web/src/components/viewer/PageLayers.tsx ===
```tsx
import {
  memo,
  useCallback,
  useState,
  type ReactNode,
} from "react";
import { assetUrl } from "../../data";
import type { Box, Report, Section } from "../../types";
import { cx, Skeleton } from "../ui";
import { ClickAnnotation, Highlight } from "./Annotations";
import {
  hasDirectPlanNavigation,
  hasRecordedClicks,
  intersectsRange,
  noClicksMessage,
  PANE_GAP,
  PANE_INSET,
  sourceRange,
  type LocatedClick,
  type PageModel,
  type Viewport,
} from "./geometry";
import { controlFocus } from "./ViewerMenu";

type AssetStatus = "loading" | "ready" | "error";

interface PageImageProps {
  src: string;
  alt: string;
  width: number;
  height: number;
  dimmed?: boolean;
  onStatus: (status: AssetStatus) => void;
}

const PageImage = memo(function PageImage({
  src,
  alt,
  width,
  height,
  dimmed = false,
  onStatus,
}: PageImageProps) {
  return (
    <img
      src={src}
      alt={alt}
      width={width}
      height={height}
      draggable={false}
      decoding="async"
      loading="eager"
      onLoad={() => onStatus("ready")}
      onError={() => onStatus("error")}
      className={cx(
        "pointer-events-none absolute inset-0 block size-full select-none",
        dimmed && "opacity-30",
      )}
    />
  );
});

interface ImageState {
  status: AssetStatus;
  attempt: number;
  onStatus: (status: AssetStatus) => void;
  retry: () => void;
}

function useImageState(): ImageState {
  const [status, setStatus] = useState<AssetStatus>("loading");
  const [attempt, setAttempt] = useState(0);

  const retry = useCallback(() => {
    setStatus("loading");
    setAttempt((value) => value + 1);
  }, []);

  return { status, attempt, onStatus: setStatus, retry };
}

export function usePageAssets(report: Report) {
  const gaze = useImageState();
  const screenshot = useImageState();

  return {
    gaze,
    screenshot,
    gazeAvailable: Boolean(report.images.gaze) && gaze.status !== "error",
    screenshotAvailable:
      Boolean(report.images.screenshot) && screenshot.status !== "error",
  };
}

export type PageAssets = ReturnType<typeof usePageAssets>;

interface PageLayersProps {
  report: Report;
  page: PageModel;
  view: Viewport;
  assets: PageAssets;
  section: Section | null;
  fixBox: Box | null;
  selectedClick: number | null;
  emphasis: number;
  onClick: (click: LocatedClick) => void;
}

/**
 * The only scrolling element belongs to PairedViewer.
 *
 * Its inner document is wider in Inspect mode. This sticky group stays
 * horizontally registered to the viewport while both clipped image layers
 * consume the same native scrollLeft. There are no pane scroll listeners,
 * independent scrolling elements, or scroll-position feedback loops.
 */
export function PageLayers({
  report,
  page,
  view,
  assets,
  section,
  fixBox,
  selectedClick,
  emphasis,
  onClick,
}: PageLayersProps) {
  const imageWidth = page.width * view.scale;
  const imageHeight = page.height * view.scale;
  const extraWidth = Math.max(0, imageWidth - view.pane);
  const range = sourceRange(view, 1);

  const activeSection =
    section && intersectsRange(section.bbox, range) ? section : null;

  const activeFix =
    fixBox && intersectsRange(fixBox, range) ? fixBox : null;

  const clicks = page.clicks.filter(({ bbox }) =>
    intersectsRange(bbox, range),
  );

  const slug = report.store.slug;
  const gazeFile = report.images.gaze;
  const screenshotFile = report.images.screenshot;

  const screenshotSource = screenshotFile
    ? assetUrl(slug, screenshotFile)
    : null;

  const gazeSource = gazeFile ? assetUrl(slug, gazeFile) : null;

  function pane(side: "human" | "agent") {
    const human = side === "human";
    const showGaze = human && assets.gazeAvailable && gazeSource;

    return (
      <div
        className="relative isolate overflow-clip bg-canvas"
        style={{ width: view.pane, height: imageHeight }}
      >
        <div
          className="absolute left-0 top-0"
          style={{
            width: imageWidth,
            height: imageHeight,
            aspectRatio: `${page.width} / ${page.height}`,
            transform: view.left
              ? `translate3d(${-view.left}px, 0, 0)`
              : undefined,
          }}
        >
          <Skeleton className="absolute inset-0 size-full rounded-none bg-hover" />

          {showGaze ? (
            <PageImage
              key={`gaze-${assets.gaze.attempt}`}
              src={gazeSource}
              alt={`Predicted gaze (Foveacast) for ${report.store.name}`}
              width={page.width}
              height={page.height}
              onStatus={assets.gaze.onStatus}
            />
          ) : screenshotSource && assets.screenshotAvailable ? (
            <PageImage
              key={`page-${assets.screenshot.attempt}`}
              src={screenshotSource}
              alt={human ? "" : `${report.store.name} store page`}
              width={page.width}
              height={page.height}
              dimmed={human}
              onStatus={assets.screenshot.onStatus}
            />
          ) : null}

          {activeSection && (
            <Highlight
              box={activeSection.bbox}
              scale={view.scale}
              kind={side}
              emphasis={activeFix ? 0 : emphasis}
            />
          )}

          {activeFix && (
            <Highlight
              box={activeFix}
              scale={view.scale}
              kind="fix"
              emphasis={emphasis}
            />
          )}

          {!human &&
            clicks.map((click) => (
              <ClickAnnotation
                key={click.index}
                click={click}
                view={view}
                selected={selectedClick === click.index}
                emphasis={emphasis}
                onSelect={onClick}
              />
            ))}
        </div>
      </div>
    );
  }

  return (
    <div
      className="relative"
      style={{
        width: view.width + extraWidth,
        height: imageHeight,
        minHeight: "100%",
      }}
    >
      <div
        className="sticky left-0 flex items-start"
        style={{
          width: view.width,
          height: imageHeight,
          paddingInline: PANE_INSET,
          gap: PANE_GAP,
        }}
      >
        {pane("human")}

        <span
          aria-hidden="true"
          className="pointer-events-none absolute inset-y-0 w-px bg-line"
          style={{ left: PANE_INSET + view.pane + PANE_GAP / 2 }}
        />

        {pane("agent")}
      </div>
    </div>
  );
}

function Note({
  children,
  side,
}: {
  children: ReactNode;
  side: "human" | "agent";
}) {
  return (
    <div
      className={cx(
        "pointer-events-auto rounded-control border border-line bg-surface",
        "px-4 py-3 text-annot text-ink shadow-sm shadow-canvas/30",
        "border-l-[3px]",
        side === "human" ? "border-l-human" : "border-l-shopper",
      )}
    >
      {children}
    </div>
  );
}

function Retry({ onClick }: { onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cx(
        "mt-2 rounded-badge text-control font-[600] text-accent hover:underline",
        controlFocus,
      )}
    >
      Try again
    </button>
  );
}

export function NoClicksNote({
  report,
  onSteps,
}: {
  report: Report;
  onSteps: () => void;
}) {
  const recorded = hasRecordedClicks(report);
  const direct = !recorded && hasDirectPlanNavigation(report);

  return (
    <Note side="agent">
      <p className="text-control font-[600]">
        {noClicksMessage(report)}
      </p>

      {direct && (
        <p className="mt-1 text-ink-2">
          They read the page and opened the plan page directly.
        </p>
      )}

      {recorded && (
        <button
          type="button"
          className={cx(
            "mt-2 rounded-badge text-control font-[600] text-accent hover:underline",
            controlFocus,
          )}
          onClick={onSteps}
        >
          View the recorded steps
        </button>
      )}
    </Note>
  );
}

interface PageNoticesProps {
  report: Report;
  view: Viewport;
  page: PageModel;
  assets: PageAssets;
  onSteps: () => void;
}

export function PageNotices({
  report,
  view,
  page,
  assets,
  onSteps,
}: PageNoticesProps) {
  const humanLoading =
    assets.gazeAvailable && assets.gaze.status === "loading";

  const pageLoading =
    assets.screenshotAvailable && assets.screenshot.status === "loading";

  return (
    <div
      className="pointer-events-none absolute left-0 top-0 z-20 grid grid-cols-2"
      style={{
        width: view.width,
        paddingInline: PANE_INSET,
        gap: PANE_GAP,
      }}
    >
      <div className="min-w-0 space-y-2 p-3">
        {humanLoading && (
          <span role="status" className="sr-only">
            Loading predicted gaze (Foveacast)…
          </span>
        )}

        {!assets.gazeAvailable && (
          <Note side="human">
            <p className="text-control font-[600]">
              Predicted gaze (Foveacast) is unavailable for this page.
            </p>

            {report.images.gaze && assets.gaze.status === "error" && (
              <>
                <p className="mt-1 text-ink-2">
                  The prediction image couldn’t be loaded.
                </p>
                <Retry onClick={assets.gaze.retry} />
              </>
            )}
          </Note>
        )}
      </div>

      <div className="min-w-0 space-y-2 p-3">
        {pageLoading && (
          <span role="status" className="sr-only">
            Loading the store page…
          </span>
        )}

        {!assets.screenshotAvailable && (
          <Note side="agent">
            <p className="text-control font-[600]">
              The store screenshot couldn’t be loaded.
            </p>

            {report.images.screenshot && (
              <Retry onClick={assets.screenshot.retry} />
            )}
          </Note>
        )}

        {!page.clicks.length && (
          <NoClicksNote report={report} onSteps={onSteps} />
        )}
      </div>
    </div>
  );
}
```

=== FILE: web/src/components/viewer/PairedViewer.tsx ===
```tsx
import {
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type PointerEvent,
  type RefObject,
} from "react";
import { useApp } from "../../state";
import type { Report, Section } from "../../types";
import { cx, Empty, Skeleton } from "../ui";
import {
  createPageModel,
  isVisible,
  sectionAt,
  sourcePoint,
  type LocatedClick,
  type LocatedFix,
  type PageModel,
  type Viewport,
} from "./geometry";
import { useViewport } from "./useViewport";
import SectionMap from "./SectionMap";
import { ClickPopover } from "./Annotations";
import {
  NoClicksNote,
  PageLayers,
  PageNotices,
  usePageAssets,
} from "./PageLayers";
import {
  FixBar,
  PaneHeadings,
  ViewerFooter,
  ViewerToolbar,
} from "./ViewerControls";

interface ViewerProps {
  report: Report;
}

interface InstrumentProps extends ViewerProps {
  page: PageModel;
}

/**
 * Measure the actual space left by the shell, screen header, controls and
 * footer. The viewer keeps its minimum useful height on short displays.
 */
function useInstrumentHeight(
  body: RefObject<HTMLDivElement>,
  header: RefObject<HTMLDivElement>,
  footer: RefObject<HTMLDivElement>,
) {
  useLayoutEffect(() => {
    const element = body.current;
    const heading = header.current;
    const legend = footer.current;

    if (!element || !heading || !legend) return;

    let frame: number | null = null;

    function measure() {
      frame = null;
      if (!element || !legend) return;

      const top = element.getBoundingClientRect().top + window.scrollY;
      const available =
        window.innerHeight - top - legend.getBoundingClientRect().height - 18;

      const height = `${Math.max(480, Math.floor(available))}px`;

      if (element.style.height !== height) {
        element.style.height = height;
      }
    }

    function schedule() {
      if (frame === null) frame = requestAnimationFrame(measure);
    }

    measure();

    const observer = new ResizeObserver(schedule);
    observer.observe(heading);
    observer.observe(legend);

    const screen = element.parentElement?.parentElement;
    if (screen) observer.observe(screen);

    window.addEventListener("resize", schedule);
    document.fonts?.addEventListener("loadingdone", schedule);

    return () => {
      if (frame !== null) cancelAnimationFrame(frame);

      observer.disconnect();
      window.removeEventListener("resize", schedule);
      document.fonts?.removeEventListener("loadingdone", schedule);
    };
  }, [body, footer, header]);
}

function useSectionInspection(
  scroller: RefObject<HTMLDivElement>,
  page: PageModel,
  view: Viewport,
) {
  const pointer = useRef<{ x: number; y: number } | null>(null);
  const [hovered, setHovered] = useState<Section | null>(null);
  const [selected, setSelected] = useState<Section | null>(null);

  const inspect = useCallback(() => {
    const element = scroller.current;
    const cursor = pointer.current;

    if (!element || !cursor || !view.scale) {
      setHovered(null);
      return;
    }

    const bounds = element.getBoundingClientRect();

    const point = sourcePoint(
      cursor.x - bounds.left,
      cursor.y - bounds.top,
      view,
      page,
    );

    const next = point
      ? sectionAt(page.sections, point.x, point.y)
      : null;

    setHovered((previous) => (previous === next ? previous : next));
  }, [page, scroller, view]);

  // A stationary pointer can inspect a different section after scrolling.
  useLayoutEffect(() => {
    if (pointer.current) inspect();
  }, [inspect]);

  useEffect(() => {
    function moved() {
      if (pointer.current) inspect();
    }

    window.addEventListener("scroll", moved, { passive: true });

    return () => window.removeEventListener("scroll", moved);
  }, [inspect]);

  function onPointerMove(event: PointerEvent<HTMLDivElement>) {
    if (event.pointerType === "touch") return;

    pointer.current = { x: event.clientX, y: event.clientY };
    inspect();
  }

  function onPointerLeave() {
    pointer.current = null;
    setHovered(null);
  }

  function select(section: Section | null) {
    pointer.current = null;
    setHovered(null);
    setSelected(section);
  }

  return {
    section: hovered ?? selected,
    selected,
    select,
    onPointerMove,
    onPointerLeave,
  };
}

function MissingGeometry({ report }: ViewerProps) {
  const { focus, setFocus, setFixId, setRunIds, go } = useApp();

  const fix =
    focus?.kind === "fix"
      ? report.fixes.find((item) => item.id === focus.fixId)
      : null;

  return (
    <section
      aria-label="Paired page viewer"
      className="rounded-surface border border-line bg-surface"
    >
      {fix && (
        <FixBar
          fix={fix}
          located={false}
          onClose={() => setFocus(null)}
          onBack={() => {
            setFixId(fix.id);
            go("fixes");
          }}
        />
      )}

      <div className="grid min-h-[480px] grid-cols-2 divide-x divide-line">
        <div className="p-6">
          <Empty title="Predicted gaze (Foveacast) is unavailable for this page." />
        </div>

        <div className="space-y-4 p-6">
          <Empty title="The store screenshot couldn’t be loaded." />

          <NoClicksNote
            report={report}
            onSteps={() => {
              setRunIds(null);
              go("runs");
            }}
          />
        </div>
      </div>

      <ViewerFooter />
    </section>
  );
}

function Instrument({ report, page }: InstrumentProps) {
  const { focus, setFocus, setFixId, setRunIds, go } = useApp();

  const scrollId = useId();
  const instructionsId = useId();

  const header = useRef<HTMLDivElement>(null);
  const body = useRef<HTMLDivElement>(null);
  const footer = useRef<HTMLDivElement>(null);

  const [inspect, setInspect] = useState(false);
  const [openClick, setOpenClick] = useState<number | null>(null);

  useInstrumentHeight(body, header, footer);

  const {
    view,
    scroller,
    ready,
    jump,
    cancelJump,
    emphasis,
  } = useViewport(report, page, inspect);

  const inspection = useSectionInspection(scroller, page, view);
  const assets = usePageAssets(report);

  const selectedFix =
    focus?.kind === "fix"
      ? report.fixes.find((fix) => fix.id === focus.fixId) ?? null
      : null;

  const locatedFix = selectedFix
    ? page.fixes.find((fix) => fix.id === selectedFix.id) ?? null
    : null;

  const selectedClick =
    openClick === null
      ? null
      : page.clicks.find((click) => click.index === openClick) ?? null;

  // A focus request is consumed on entry or when a new request object is
  // supplied. Scroll and resize renders must never replay that request.
  useLayoutEffect(() => {
    if (!ready || !focus) return;

    cancelJump();

    if (focus.kind === "fix") {
      setOpenClick(null);

      const target = page.fixes.find((fix) => fix.id === focus.fixId);

      if (target) {
        jump(target.bbox.y, { box: target.bbox });
      }

      return;
    }

    if (focus.kind === "click") {
      const target = page.clicks.find((click) => click.index === focus.index);

      setOpenClick(target?.index ?? null);

      if (target) {
        jump(target.bbox.y, { box: target.bbox });
      }

      return;
    }

    setOpenClick(null);
    jump(focus.y, { align: 0 });
  }, [cancelJump, focus, jump, page, ready]);

  const closeClick = useCallback(
    (restoreFocus: boolean) => {
      const index = openClick;

      setOpenClick(null);

      if (focus?.kind === "click") setFocus(null);

      if (restoreFocus) {
        const element = scroller.current;

        const annotation =
          index === null
            ? null
            : element?.querySelector<HTMLButtonElement>(
                `[data-click-index="${index}"]`,
              );

        (annotation ?? element)?.focus({ preventScroll: true });
      }
    },
    [focus, openClick, scroller, setFocus],
  );

  useEffect(() => {
    if (openClick === null) return;

    function onEscape(event: KeyboardEvent) {
      if (event.key !== "Escape" || event.defaultPrevented) return;

      event.preventDefault();
      closeClick(true);
    }

    // Also handles a click selected during a jump, before its popover
    // has entered the visible source range.
    document.addEventListener("keydown", onEscape);

    return () => document.removeEventListener("keydown", onEscape);
  }, [closeClick, openClick]);

  function jumpToClick(click: LocatedClick) {
    inspection.select(null);

    if (focus?.kind === "fix") {
      // Inspecting a click does not discard the pinned recommendation.
      setOpenClick(click.index);
      jump(click.bbox.y, { box: click.bbox });
    } else {
      setFocus({ kind: "click", index: click.index });
    }
  }

  function selectAnnotation(click: LocatedClick) {
    cancelJump();

    if (openClick === click.index) {
      closeClick(true);
      return;
    }

    if (focus?.kind === "click") setFocus(null);

    setOpenClick(click.index);
  }

  function jumpToFix(fix: LocatedFix) {
    inspection.select(null);
    setOpenClick(null);
    setFixId(fix.id);
    setFocus({ kind: "fix", fixId: fix.id });
  }

  function jumpToSection(section: Section) {
    closeClick(false);
    inspection.select(section);
    jump(section.bbox.y, { box: section.bbox });
  }

  return (
    <section
      aria-label="Paired page viewer"
      className="relative min-w-0 rounded-surface border border-line bg-surface text-ink"
    >
      <div ref={header}>
        {selectedFix && (
          <FixBar
            fix={selectedFix}
            located={Boolean(locatedFix)}
            onBack={() => {
              setFixId(selectedFix.id);
              go("fixes");
            }}
            onClose={() => {
              cancelJump();
              setFocus(null);
              scroller.current?.focus({ preventScroll: true });
            }}
          />
        )}

        <ViewerToolbar
          report={report}
          page={page}
          inspect={inspect}
          onInspect={setInspect}
          section={inspection.section}
          selectedSection={inspection.selected}
          selectedFix={selectedFix}
          selectedClick={openClick}
          onSection={jumpToSection}
          onClearSection={() => inspection.select(null)}
          onClick={jumpToClick}
          onFix={jumpToFix}
        />

        <PaneHeadings view={view} />
      </div>

      <div
        ref={body}
        className="relative grid min-h-[480px] grid-cols-[minmax(0,1fr)_80px]"
        style={{ height: "calc(100dvh - 360px)" }}
      >
        <div className="relative min-h-0 min-w-0 bg-canvas">
          <p id={instructionsId} className="sr-only">
            Scroll both page views together. Use Home, End, Page Up and Page
            Down to move through the page. Use the section, click and fix
            controls to inspect recorded locations.
            {inspect && " Scroll horizontally to pan both enlarged views."}
          </p>

          <div
            id={scrollId}
            ref={scroller}
            role="region"
            aria-label="Predicted gaze and browser clicks"
            aria-describedby={instructionsId}
            tabIndex={0}
            onPointerMove={inspection.onPointerMove}
            onPointerLeave={inspection.onPointerLeave}
            onPointerCancel={inspection.onPointerLeave}
            className={cx(
              "absolute inset-0 overflow-y-scroll overscroll-contain scroll-auto",
              "[overflow-anchor:none] [scrollbar-width:thin]",
              "focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent",
              inspect ? "overflow-x-auto" : "overflow-x-hidden",
            )}
          >
            {ready ? (
              <PageLayers
                report={report}
                page={page}
                view={view}
                assets={assets}
                section={inspection.section}
                fixBox={locatedFix?.bbox ?? null}
                selectedClick={openClick}
                emphasis={emphasis}
                onClick={selectAnnotation}
              />
            ) : (
              <div className="grid h-full grid-cols-2 gap-4 px-2">
                <Skeleton className="size-full rounded-none" />
                <Skeleton className="size-full rounded-none" />
              </div>
            )}
          </div>

          {ready && (
            <PageNotices
              report={report}
              page={page}
              view={view}
              assets={assets}
              onSteps={() => {
                setRunIds(null);
                go("runs");
              }}
            />
          )}

          {selectedClick && isVisible(selectedClick.bbox, view) && (
            <ClickPopover
              key={selectedClick.index}
              click={selectedClick}
              view={view}
              onClose={closeClick}
              onRuns={() => {
                setRunIds(selectedClick.runs);
                go("runs");
              }}
            />
          )}
        </div>

        <SectionMap
          page={page}
          view={view}
          scrollId={scrollId}
          jump={jump}
          emphasis={emphasis}
          onClick={jumpToClick}
          onFix={jumpToFix}
        />
      </div>

      <div ref={footer}>
        <ViewerFooter />
      </div>
    </section>
  );
}

export default function PairedViewer({ report }: ViewerProps) {
  const page = useMemo(() => createPageModel(report), [report]);

  if (!page) return <MissingGeometry report={report} />;

  return <Instrument report={report} page={page} />;
}
```


---

## 3. Critique round 1 (astra as the Vert CTO judge)

_2026-12-12 08:54 UTC, model `gpt-6.3-astra`, reasoning effort high_

Screenshots attached: `glowup-fitness_overview.png`, `glowup_tribe.png`, `glowup_page_click.png`, `designforge-pro_page.png`, `cryptovault-signals_page.png`, `codementor-elite_overview.png`, `glowup-fitness_fixes.png`, `designforge-pro_fixes.png`, `glowup-fitness_runs.png`, `glowup-fitness_ready.png`, `modal.png`

### Prompt

````
You are now the judge, not the designer: the co-founder and CTO of Vert, judging the Best UI/UX track ("the project with the best-designed, most intuitive experience wins"). You are picky, you have seen a hundred hackathon dashboards, and you mark down anything that looks templated, inconsistent, cramped, unbalanced or confusing. You also know the product's hard rules (wording about predictions, no invented data).

Attached are screenshots of the current build at 1440x900 (dark mode), in this order:
1. GlowUp Fitness, Overview (viewport)
2. GlowUp Fitness, Overview scrolled to the expanded "regional predictions" (TRIBE) charts
3. GlowUp Fitness, Page view with a click annotation popover open
4. DesignForge Pro, Page view (22,817px tall page)
5. CryptoVault Signals, Page view (clicks not placeable)
6. CodeMentor Elite, Overview
7. GlowUp Fitness, Fixes
8. DesignForge Pro, Fixes
9. GlowUp Fitness, Agent runs
10. GlowUp Fitness, Agent-ready
11. The Whop checkout modal (real embed)

The product story must land in ~10 seconds: "Your store has two kinds of visitors now: people and AI shoppers. Here's how each sees your page, and one ranked list of fixes for both."

Give me:
A. Your verdict in 3 sentences: would this win, and what is the single biggest thing holding it back?
B. A ranked list of the 12 most important concrete problems (visual hierarchy, spacing, alignment, typography, color, consistency between screens, empty space, density, affordances, copy, motion opportunities, the 10-second story). For each: which screenshot(s), what exactly is wrong (be specific: element, approximate px, color), and the exact fix (CSS/Tailwind-level or layout-level, specific values). Rank by impact on the judge's score.
C. Anything that violates the wording/honesty rules or looks like invented data.
D. The one "signature moment" improvement that would make a judge remember this product, feasible in under an hour of front-end work with the existing data.
Be blunt. Do not praise what works except in one line.
````

### Response

# A. Verdict

**No — I would shortlist Legible, but I would not give it Best UI/UX in its current state.** The side-by-side comparison of predicted human gaze and recorded AI shopper clicks is the one genuinely distinctive design idea here. The single biggest thing holding it back is that **you have given the product's most interesting insight, its recommended action, and its underlying technical machinery almost equal visual importance** — so I have to work out what matters instead of the interface telling me.

# B. The 12 problems costing you the most points

Ranked by how much fixing each would improve my impression as a judge, not by implementation difficulty.

All pixel measurements and sampled colors below are approximate, based on the supplied screenshots. Proposed dimensions and colors are design specifications, not additional product data.

---

## 1. The Overview tells me the product story in text, but the layout tells me a different story

**Screenshots: 1, 6 · Impact: Critical**

### What's wrong

Reading screenshot 1 in visual order, I get:

1. Your store has two kinds of visitors.
2. Two screenshots of a website.
3. Small Touch Targets.
4. **51,750** and **10,811**.
5. Something about brain regions.

That is not the intended story.

The token counts are approximately 30px, bold, bright white. They're among the most visually prominent pieces of information anywhere on the page. Meanwhile, the actual human-side result, `2 findings`, is approximately 14px and floating in a large empty area.

The headline also withholds the most important words: **people and AI shoppers**. I have to read the subtitle or column headings to finish the thought.

Screenshot 6 makes the problem worse. The human column effectively ends at y=725, while the AI column continues to y=860. It looks as if the human analysis is missing something.

You are presenting an engineering benchmark as the conclusion of a merchant-facing experience.

### Exact fix

Change the Overview headline to:

> **Your store has two kinds of visitors: people and AI shoppers**

Subtitle:

> Compare predicted gaze with AI shopper runs. Get one ranked list of fixes for both.

Keep the headline at `text-[34px] leading-[42px] font-semibold tracking-[-0.025em]`. At this desktop width, there is sufficient horizontal space.

Then completely remove the following from the Overview's primary comparison:

- Mean tokens per run.
- Median turns.
- Median duration.
- The Browser/MCP performance breakdown.

Those already have a dedicated home in Agent runs.

Replace the bottom of each comparison column with an aligned summary:

| People | AI shoppers |
|---|---|
| Predicted gaze (Foveacast) | Browser clicks |
| A prediction for an average viewer, not a measurement of your visitors. | Click and outcome summary derived from browser runs. |
| **2 findings →** | **4 of 4 browser runs succeeded →** |

The values in this example are from screenshot 1. Use the actual current-store values and retain the appropriate no-click explanation for screenshot 6.

Make the summaries participate in a shared row layout:

```tsx
<div className="grid grid-cols-2 gap-x-8">
  {/* Each column uses the same internal structure */}
  <section className="flex flex-col">
    <VisitorHeading />
    <PagePreview />
    <div className="mt-4 flex flex-1 flex-col gap-1">
      <EvidenceLabel />
      <EvidenceExplanation />
      <div className="mt-auto pt-4">
        <SummaryLink />
      </div>
    </div>
  </section>
</div>
```

- Preview height: `300–316px`.
- Summary label: `16px/22px`, semibold.
- Explanation: `14px/21px`.
- Summary link: `15px/22px`, semibold.
- Bottom padding: `20px`.
- Preserve the vertical divider.

This should reclaim roughly 110–140px of primary-card height on desktop.

**My first impression should be: two perspectives, one store, one next action. Not two perspectives and a token benchmark.**

---

## 2. Your most important button looks like a secondary action

**Screenshots: 1, 6, compared with 3 and 10 · Impact: Critical**

### What's wrong

`Review fixes (2)` is a 40px-high transparent button with a faint gray border and purple text, sitting at approximately x=977, y=624.

Meanwhile:

- `View matching runs` in screenshot 3 is a filled lavender button.
- `Get Legible, $19/mo` in screenshot 10 is a filled lavender button.
- The primary action that delivers the product's central promise is outlined.

This creates an accidental hierarchy: paying for Legible and inspecting individual benchmark runs look more important than using Legible.

The surrounding card also spends too much space on administrative labels:

- Fix this first
- Rank 1
- Humans
- Small Touch Targets
- What the check says
- Evidence
- Page structure check
- Small Touch Targets again

It takes approximately 390px of vertical travel to get from the card's opening label to its button.

### Exact fix

Restructure the right-hand card as an action card, not a finding-detail panel.

For screenshot 1, using its existing finding and count:

> **Fix this first**　　　　　　　　　`People`
>
> **Increase small touch targets**
>
> 3 interactive elements are smaller than the size used by this check. Increase their tap areas.
>
> `Page structure check`
>
> **Review all fixes (2) →**

Use the actual finding's recommendation. If recommendations are not structured separately, introduce a presentation-only title mapping for known finding types rather than generating new claims.

Remove:

- `Rank 1` — already communicated by “Fix this first.”
- The `What the check says` heading.
- The raw evidence value.
- The bottom “No finding shared…” sentence.

Move detailed evidence into Fixes.

Use the same primary button component everywhere:

```tsx
className="
  inline-flex h-11 w-full items-center justify-center gap-2
  rounded-lg bg-[#B5A2FF] px-5
  text-[15px] font-semibold text-[#11131B]
  transition-colors duration-150
  hover:bg-[#C4B5FF]
  focus-visible:outline-2
  focus-visible:outline-offset-4
  focus-visible:outline-[#B5A2FF]
"
```

Card specifications:

- Padding: `24px`.
- Eyebrow: `14px/20px`, medium, muted.
- Action title: `24px/30px`, semibold.
- Recommendation: `16px/24px`.
- Source: `13px/20px`.
- Button margin-top: `24px`.

If there are additional ranked fixes available, put a compact list of their existing titles immediately beneath the primary recommendation, within the same card. Show up to two additional titles, linked to their actual findings, without inventing empty slots.

**Give the recommendation the same visual authority you currently give the checkout button.**

---

## 3. The Fixes screen makes five findings feel like a large amount of work

**Screenshots: 7, 8 · Impact: Critical**

### What's wrong

This is supposed to be the payoff screen. It currently looks like a generic issue tracker.

In screenshot 8:

- The selected row is approximately 159px tall.
- Subsequent rows are approximately 135px tall.
- The fifth finding is cut off at 900px viewport height.
- The same title and recommendation are repeated on both sides.
- `Choice Overload` appears twice, almost indistinguishably.
- The selected row is a huge solid lavender-gray rectangle, approximately `#30344D`.

In screenshot 7, there are only two findings, but the list/detail container extends to y=781. The left column becomes a blank slab.

The underlying problem is that **the list is trying to be a detail view, and the detail view is repeating the list**.

### Exact fix

Turn this into a compact ranked navigator on the left and an actionable recommendation on the right.

Change the desktop split from approximately 60/40 to **44/56**:

```tsx
<div className="
  grid items-start overflow-hidden rounded-xl
  border border-white/10
  lg:grid-cols-[44%_56%]
">
```

Each list row should contain:

- Rank.
- Finding title.
- Audience badge.
- Evidence source.
- Actual location, if available.

No recommendation paragraph in the list.

Example using screenshot 8's actual data:

```text
1   Choice overload                         People
    Page structure check · Section 2

2   Small touch targets                     People
    Page structure check

3   Choice overload                         People
    Page structure check · Section 0

4   AI shoppers take the long way to checkout
    Observed in 2 runs                   AI shoppers
```

Use:

```tsx
className="
  relative grid min-h-[84px]
  grid-cols-[24px_minmax(0,1fr)]
  gap-3 border-b border-white/10
  px-5 py-4
"
```

- Title: `16px/22px`, semibold.
- Metadata: `14px/20px`.
- Rank: `16px`, tabular numerals.
- Selected background: `bg-[#B5A2FF]/[0.075]`.
- Selected left indicator: `3px`, solid lavender.
- Hover: `bg-white/[0.035]`.
- Avoid truncating the actual title; allow two lines if necessary.

The right panel gets the full recommendation, reason, location, and evidence.

Put the primary action there too:

- `View on page →` when a valid location exists.
- `View matching runs →` when run evidence exists.
- Don't render either when the supporting linkage is missing.

Let each panel size to its content rather than stretching the list into a large empty bordered area.

At the provided width, all five DesignForge findings should be scannable without scrolling through a wall of recommendations.

---

## 4. You visually conflate predictions, structural checks, and observations

**Screenshots: 1, 6, 7, 8 · Impact: Very high**

### What's wrong

This is the most consequential issue for a neuroscience-aware judge.

On Overview, the orange eye, orange heading, orange heatmap, orange `Humans` badge, and orange `Page structure check` all live in the same semantic category.

But they represent different things:

- Foveacast is a prediction.
- A structural check is a rule applied to page content.
- A browser click is an observation from a benchmark run.

In screenshot 1, the visual composition strongly suggests that the human gaze model identified the undersized touch targets.

The evidence says otherwise.

You eventually explain this in the bottom-right corner of screenshot 7 in small gray text. That is too late.

### Exact fix

Separate **who a fix is for** from **how the finding was produced**.

Use two distinct visual systems:

| Meaning | Treatment |
|---|---|
| People | Orange audience label, `#FF9C73` |
| AI shoppers | Cyan audience label, `#66D2FF` |
| Predicted gaze | Eye icon + explicit `Predicted gaze` |
| Page structure check | Neutral ruler/scan icon + neutral label |
| Recorded browser run | Cursor icon + `Observed in … runs` |
| Successful run | Green check, `#4ADEA6` |
| Failed run | Red cross, `#FB7185` |
| Interactive action / selection | Lavender, `#B5A2FF` |

A structural check should be neutral even if its audience is people.

For example:

```tsx
<span className="inline-flex items-center gap-1.5 text-sm text-[#B9C2CF]">
  <ScanLine className="size-4" />
  Page structure check
</span>
```

And separately:

```tsx
<span className="
  rounded-md bg-[#FF9C73]/10 px-2 py-1
  text-[13px] font-medium text-[#FF9C73]
">
  People
</span>
```

Replace `Humans (predicted)` with:

> **People**  
> Predicted gaze · Foveacast

And:

> **AI shoppers**  
> Recorded browser clicks

This removes the slightly awkward implication that the humans themselves are predicted.

**The interface should make the provenance of evidence obvious before the user reads a disclaimer.**

---

## 5. Page view uses 367px of the screen before showing me the page

**Screenshots: 3, 4, 5 · Impact: Very high**

### What's wrong

At a 900px-tall viewport:

- Global navigation ends at y=72.
- Main content begins around y=108.
- Page title and subtitle extend to y=203.
- Viewer toolbar begins at y=234.
- Visitor column headings end at y=367.
- The viewer ends at y=848.

That leaves roughly **481px of actual page comparison**.

In other words, almost half the screen is consumed before the main interaction becomes visible.

This is particularly painful in screenshot 4. The product is asking me to inspect a 22,817px-tall page through a relatively short letterbox.

The toolbar also has an enormous flexible `Jump to a section` field — approximately 800px — without a clearly visible input boundary. Its dropdown chevron is so far from its label that it looks unrelated.

### Exact fix

Give Page view a dedicated inspection layout. It does not need to repeat the full marketing-style header used on Overview.

Recommended vertical allocation:

| Element | Proposed height |
|---|---:|
| Global navigation | 64px |
| Page heading and store URL | 68px |
| Viewer toolbar | 52px |
| Visitor headers | 60px |
| Viewer footer | 40px |
| Bottom clearance | 16px |

That leaves approximately 600px for the page itself at this viewport.

Use:

```tsx
<main className="flex h-[calc(100dvh-64px)] flex-col">
  <header className="flex h-[68px] shrink-0 items-center justify-between">
    {/* Compact title and store domain */}
  </header>

  <section className="
    mb-4 grid min-h-0 flex-1
    grid-rows-[52px_60px_minmax(0,1fr)_40px]
    overflow-hidden rounded-xl
    border border-white/10
  ">
    {/* Toolbar, headings, viewer, footer */}
  </section>
</main>
```

Title:

> **Compare your page**

Use `26px/32px`. Move the domain to the right. The visitor headers already explain the comparison, so remove the redundant introductory paragraph.

Toolbar order:

```text
[ Jump to section ⌄ ]  [ Browser clicks ⌄ ]  [ Fixes ⌄ ]      [ Fit width | Inspect ]
```

- Section selector: `240–300px`.
- Other controls: content width.
- Control height: `36px`, with sufficient surrounding space.
- Gap: `8px`.
- All three selectors use the same border, background, padding, and chevron placement.

Give `Inspect` an actual icon, such as a magnifying glass, and a tooltip explaining what it does.

The inspection surface should feel like a purpose-built tool, not a card embedded in a dashboard.

---

## 6. The page map is too abstract to be useful on the page that needs it most

**Screenshots: 3, 4, 5 · Impact: High**

### What's wrong

Screenshot 4 is the stress test, and the page map fails it.

The rail is approximately 80px wide, with a 54px-wide dark strip containing:

- Thin horizontal lines.
- Small lavender squares.
- A green dot.
- A tiny lavender viewport rectangle at the top.

There is no visible relationship between those marks and the actual content of the page. I cannot tell whether a lavender square represents a fix, a section, a click, or something selected.

A miniature scrollbar is not a page map.

### Exact fix

Replace the near-empty rail with a **real thumbnail minimap of the existing store capture**.

Use the captured page image already being displayed:

```tsx
<div className="relative h-full w-[88px] overflow-hidden bg-[#10151D]">
  <img
    src={pageCapture}
    alt=""
    className="absolute inset-0 h-full w-full object-fill opacity-50"
  />

  <ViewportIndicator />
  <RecordedMarkers />
</div>
```

The thumbnail is intentionally compressed vertically; it provides visual landmarks, not readable content. If the page capture is already tiled, use the corresponding downsampled representation rather than decoding another giant full-resolution image.

Overlay:

- A translucent lavender viewport rectangle with a `1.5px` border.
- Dark scrims above and below the visible region.
- Fix markers on the left edge.
- Browser-click markers on the right edge.
- A larger invisible hit area for small markers.

Use different marker **shapes** as well as colors:

- Diamond: fix.
- Circle: recorded click.
- Rectangle: visible region.

On hover or keyboard focus, show the actual recorded section or finding label.

Navigation should operate entirely on actual capture coordinates:

```ts
const viewportTop = scrollY / captureHeight;
const viewportHeight = visibleCaptureHeight / captureHeight;
```

Clamp positioning when the viewport is near the bottom. If the visual indicator becomes very small, increase its invisible interaction target rather than exaggerating the visible portion of the page.

Clicking the map should move both visitor panes to the same capture position.

For a long page, this is one of the highest-return ways to make Legible feel deliberately engineered.

---

## 7. The product treats different missing-data states as variations of the same broken screen

**Screenshots: 5, 6, 7 · Impact: High**

### What's wrong

These are three genuinely different situations:

- Screenshot 5: clicks happened, but their locations cannot be placed.
- Screenshot 6: the agents didn't click on the page.
- Screenshot 7: a finding exists, but no specific location was recorded.

The interface doesn't establish a consistent vocabulary or visual pattern for them.

Screenshot 5 is the worst. Two controls appear disabled, a large message obscures the top of the captured storefront, and the bottom-right legend still advertises three categories of click markers that aren't visible.

It looks as if the feature failed to load.

Screenshot 7 similarly gives a missing location its own full `Where` section, which gives absence more visual importance than evidence.

### Exact fix

Create state-specific render paths rather than conditionally inserting explanatory paragraphs into the normal layout.

| State | Display | Remove |
|---|---|---|
| Clicks with valid coordinates | Recorded click annotations | Nothing |
| Clicks without valid coordinates | `Clicks recorded · Positions unavailable` and `View recorded steps →` | Click-jump selector, map click markers, click legend |
| No page clicks | `No browser clicks on this page` and the verified run explanation | Click-jump selector and click legend |
| Fix without location | `Location not recorded` as muted metadata | Empty `Where` section and location action |
| No shared findings | Existing `Both (0)` filter count | Repeated no-shared-findings paragraph |

For screenshot 5, put the unavailable-position message in the AI column header or a dedicated strip **above** the screenshot, not over it.

```tsx
<div className="
  flex min-h-12 items-center justify-between gap-4
  border-b border-sky-300/15
  bg-sky-300/[0.06] px-4 py-2
">
```

Use a neutral information icon rather than a warning triangle. The underlying runs are still usable.

Do not display a disabled `Show fixes` selector if no location-linked fixes are available. If fixes exist but cannot be placed, expose a direct link to the ranked list instead.

An unavailable coordinate is a limitation of the evidence, not an empty storefront.

---

## 8. The click popover hides the very thing I am trying to understand

**Screenshot: 3 · Impact: High**

### What's wrong

The popover occupies approximately x=698–1017 and y=500–700.

It obscures the first pricing plan's text, a substantial portion of the second plan, and the selected click's own annotation label.

There are also too many competing annotation treatments:

- Green button outlines.
- Dark green-outlined floating labels.
- Checkboxes.
- Multipliers.
- A popover check icon.
- The bottom legend.

The large blurred black shadow under the popover makes it feel like a generic component-library dropdown sitting on top of a screenshot, rather than part of a calibrated inspection tool.

The content is repetitive:

> Observed in 2 runs  
> 2 clicks on successful runs  
> 0 clicks on failed runs

These are different quantities, but the current presentation makes the distinction harder to parse.

### Exact fix

Reduce the annotation itself to:

```text
✓ Buy Now ×2
```

Use only one outline per target, with one compact label.

- Outline: `2px solid #4ADEA6`.
- Label height: `24px`.
- Label font: `12px/16px`, semibold.
- Selected target: `3px` outline plus a subtle outer contrast ring.
- Unselected annotations: reduce prominence while the popover is open.

Popover:

```tsx
className="
  w-[272px] rounded-xl
  border border-white/15
  bg-[#1D2532] p-4
  shadow-[0_8px_24px_rgba(0,0,0,0.28)]
"
```

Use collision-aware positioning that avoids the target label and stays inside the viewer. Prefer an available side or above-target location with a `12px` offset.

Content using screenshot 3:

> **Buy Now**
>
> Observed in 2 runs
>
> Clicks in successful runs　　 **2**  
> Clicks in failed runs　　　　 **0**
>
> **View matching runs →**

Use `tabular-nums` for the values and a two-column layout.

Do not convert those into a success percentage: the data describes clicks associated with run outcomes, not the causal effectiveness of that button.

Animate the popover with `opacity` and a `4px` translation over `140ms`. Respect reduced-motion preferences. Escape closes it and returns focus to the annotation.

---

## 9. The regional prediction charts look like unfinished debugging output

**Screenshot: 2 · Impact: High, particularly with the neuroscience judges**

### What's wrong

The expanded area has several problems at once:

- Approximately 440px of unused horizontal space on the right.
- Repeated orange line charts with almost no visible scale.
- Only a zero label is visible on each vertical axis.
- No visible horizontal-axis context in the captured portion.
- Region names in inconsistent scientific shorthand.
- Dense methodology text immediately above the charts.
- A long uninterrupted stack of thin lines and dividers.

The lines look visually similar enough that a judge could mistake them for decorative placeholder charts.

Worse, the layout makes it hard to determine what the lines actually mean.

### Exact fix

Move the disclosure out of the left-hand comparison card. Make it a separate **full-width section below the entire Overview grid**.

```tsx
<section className="col-span-full rounded-xl border border-white/10">
  <RegionalPredictionDisclosure />
</section>
```

Collapsed label:

> **Explore predicted brain-region activity**  
> TRIBE v2 · Model predictions, not brain measurements

Expanded structure:

- Header and concise explanation.
- Charts.
- `How these predictions were generated` disclosure containing the stimulus and processing details.

At desktop width, use a two-column small-multiples grid:

```tsx
<div className="grid grid-cols-1 gap-x-8 gap-y-6 lg:grid-cols-2">
```

Each chart:

- Plot height: `136–156px`.
- Title: `15px/22px`, semibold.
- Anatomical abbreviation: muted secondary text.
- Line: `2px`, orange.
- Zero baseline: `1px`, higher contrast than the grid.
- Other gridlines: `white/8`.
- Actual data-derived vertical tick values.
- Horizontal labels derived from the real scroll or stimulus timeline.
- A shared scale where appropriate for the standardized data.

Keep the scientific caveat visible:

> Model-predicted activity for an average viewer, standardized within this scroll. These are not brain measurements.

If the source provides a common timeline, add a synchronized vertical cursor across the charts on hover or keyboard inspection.

Do **not** add interpretations such as:

- “Attention increased.”
- “Decision-making peaked.”
- “The viewer became frustrated.”
- “Purchase intent dropped.”

The supplied regional predictions do not, on their own, establish those conclusions.

Also, retain `Stimulus` information, but clarify whether “no text” means no separate text input to the model, if that is what the pipeline actually does. As written, it sounds like the visible web page contained no text.

---

## 10. Agent runs is a spreadsheet with decorations, and the interesting part starts below the fold

**Screenshot: 9 · Impact: Medium–high**

### What's wrong

The page opens with a table approximately 1,296px wide and 327px tall.

Every Browser bar is full width and gray. Every MCP bar is shorter and cyan. The meaning of the comparison scale is not explained.

The visual presentation also creates a semantic problem: elsewhere cyan means AI shoppers, but here it appears to mean MCP, even though Browser runs are also AI shopper runs.

Then there are two disclosure links sitting alone in approximately 140px of vertical space.

`Run history` doesn't appear until y=717. I can see one row and almost none of the actual execution trace.

For a screen called Agent runs, the agents' actions are barely visible.

### Exact fix

Lead with the evidence a merchant can understand:

```text
Browser                         MCP
4 of 4 runs succeeded           4 of 4 runs succeeded
```

Use actual data for the selected store. Make the technical comparison secondary.

Restructure the table into a compact comparison:

| Metric | Browser | MCP |
|---|---:|---:|
| Successful runs | 4 of 4 | 4 of 4 |
| Median time | 11.85s | 8.66s |
| Median turns | 3.5 | 2.0 |
| Mean tokens per run | 51,750 | 10,811 |
| Total cost | $0.1082 | $0.0445 |

These are the values shown in screenshot 9.

- Row height: `40–44px`.
- Header: `44px`.
- Numbers: `15px`, semibold, `tabular-nums`.
- Remove the bars, or use a single explicitly explained shared comparison graphic per metric.
- Keep both channel names neutral; use cyan for the broader AI shopper category.

Combine `Across all stores` and `Benchmark details` into one secondary action row directly underneath:

```tsx
<div className="flex min-h-12 items-center gap-6 border-t border-white/10">
```

Move the model identifier from its floating position at the right of the page subtitle into Benchmark details.

Aim to bring `Run history` up to approximately y=550–590.

The actual run detail should prioritize:

1. Task.
2. Recorded outcome.
3. Ordered recorded steps.
4. Checkout link, if returned.
5. Token and cost details.

Use an ordered trace with real recorded events, not a synthetic sequence assembled from the expected task.

---

## 11. The Agent-ready screen confuses the thing I already have with the thing you want me to buy

**Screenshot: 10 · Impact: Medium–high**

### What's wrong

The left panel tells me:

> Your store's MCP URL

It gives me an endpoint and a copy button.

The right panel tells me:

> Get Legible  
> Weekly scans of your store for people and AI shoppers, and your store's MCP.

So do I already have an MCP endpoint, or am I paying to obtain one?

I also see:

- `Get Legible, $19/mo`
- `Open checkout on Whop`
- `Checkout by Whop.`

Three checkout-related elements stacked beneath the same price.

Meanwhile, the actual evidence that the endpoint returned checkout links is pushed below the commercial card. The left panel's tool names are rendered as cyan monospace text, which makes them look like clickable links even though their apparent purpose is documentation.

### Exact fix

Rename the page heading:

> **Connect your store to AI shoppers**

Subtitle:

> AI shoppers can request product information and checkout links. The buyer completes payment.

Use that only to the extent supported by the implemented endpoint.

Organize the page as:

1. Current endpoint and its actual availability.
2. Recorded checkout-link results.
3. Subscription offer.

If you retain the two-column layout, keep the subscription card on the right, but give it less visual weight than endpoint status until the user understands the functionality.

Add a truthful endpoint status based on existing configuration:

- Demo endpoint, if it is a demo.
- Active endpoint, if formally verified active.
- Preview, if that is what it is.
- No invented green `Connected` badge.

Use plain-language tool labels with technical identifiers secondary:

```text
Find products
search_products

Create a checkout link
create_checkout_link
```

Monospace identifiers: `13px`, muted gray, not cyan.

Commercial card:

> **Legible subscription**  
> [Verified subscription inclusions]  
> **$19 / month**  
> **Subscribe with Whop →**

Use the real configured price. Remove the duplicate visible external checkout link from the main card if the embedded flow works; retain it as a fallback inside the modal.

And establish precisely what changes after subscribing. If that distinction is not implemented, don't paper over it with persuasive copy.

---

## 12. The checkout modal feels like a modal containing another modal

**Screenshots: 10, 11 · Impact: Medium**

### What's wrong

The modal is approximately 560px wide and 810px high.

Before I reach the email field, I have seen:

- Get Legible.
- $19 / month.
- Momentum Labs.
- Details.
- Subscribe to Legible.
- A product description.
- $19.00.
- Per month.

The payment form starts around y=369.

There is also a permanent 65px footer containing an external checkout link, consuming useful vertical space.

The visual switch from Legible's blue-gray surface (`#1C2431`) to the embedded near-black payment section (`#101010`) creates another visible nested-container boundary.

Most importantly, **Momentum Labs appears without explanation**. I clicked on Legible, and now a different merchant name is asking for my card.

That is a trust issue, not just a visual issue.

### Exact fix

Do not try to override the payment provider's internal styling or hide required merchant information.

Simplify everything Legible controls around the real embed.

Outer modal:

```tsx
className="
  flex max-h-[92dvh] w-[560px]
  max-w-[calc(100vw-32px)] flex-col
  overflow-hidden rounded-2xl
  border border-white/10 bg-[#171C25]
  shadow-[0_24px_80px_rgba(0,0,0,0.45)]
"
```

- Header height: `56px`.
- Header text: `Checkout`, `18px/24px`.
- Close button: `40 × 40px` hit area.
- Remove the outer price repetition.
- Use the embed's own product and price presentation.
- Reduce outer horizontal padding to `16px`, if supported by the integration.
- Keep the payment region independently scrollable if required.
- Move the external checkout fallback into a compact secondary footer or the provider's load-error state.

If Momentum Labs is the verified merchant for Legible, make the relationship clear before the transition, using the actual merchant identity. If the provider supports configuring a correct customer-facing merchant name, configure it.

Add:

- Focus trapping.
- Escape-to-dismiss where the payment flow permits it.
- Focus restoration.
- Body scroll locking.
- An actual loading state for the embed.
- A genuine failure fallback, rather than an indefinitely blank iframe.

I would not penalize you for using a real third-party checkout. I would penalize you for failing to manage the transition into it.

---

# C. Wording, honesty, and anything that looks invented

**This section matters more than polishing the chart colors.** A neuroscience judge discovering an unsupported claim may stop trusting the rest of the product.

I have screenshots, not the underlying JSON, benchmark logs, model configuration, or exact scientific wording specification. I can identify visible overclaims and suspicious presentation, but I cannot certify that a particular stored value is fabricated.

## C1. Visible wording I would change before submission

| Screenshot | Current wording | Problem | Replacement |
|---|---|---|---|
| 3, 4, 5 | “How each visitor sees your page” | Implies knowledge of actual people and their perception. Browser clicks also aren't a measurement of AI perception. | **“Compare predicted gaze and AI shopper clicks”** |
| 1, 3–6 | “Humans (predicted)” | The gaze is predicted, not the humans. | **“People”** with `Predicted gaze · Foveacast` immediately underneath. |
| 1, 6, 7, 8 | “44×44px minimum recommended by WCAG” | Misstates the accessibility standard. WCAG 2.2's AA target-size criterion is 24×24 CSS pixels, subject to exceptions; 44×44 is associated with the enhanced AAA criterion, also with exceptions. | **“These interactive elements are smaller than the target size used by this check.”** If the threshold is provided in the source data, show it accurately and identify the appropriate criterion. |
| 1, 6, 7, 8 | “This makes them hard to tap on mobile.” | States an experienced usability outcome as fact. The check measures size. | **“Smaller targets can be harder to tap on mobile.”** |
| 8 | “Research shows more than 5-6 options causes decision paralysis.” | Unsupported numerical threshold and universal causal claim. Choice overload is context-dependent. | **“Displaying many choices together can make comparison harder. Consider grouping related options or highlighting their differences.”** |
| 8 | “Section 'Section 2' has 76 interactive elements.” | Redundant, generated-sounding language. Also risks equating interactive elements with distinct choices. | **“The page structure check found 76 interactive elements in Section 2.”** |
| 7 | “Microcopy Blindness” | Sounds like a measured behavioral or perceptual diagnosis. A gaze prediction alone does not prove someone overlooked or misunderstood text. | Use the recommendation as the title: **“Make action labels more specific.”** |
| 8 | “Choice Overload” | Presents a psychological outcome as if it occurred. | **“Simplify plan comparison”** or the existing recommendation's action, with the structural evidence underneath. |
| 6 | “They read the page and opened the plan page directly.” | “Read” can imply comprehension or an observed action not established by a page load. | **“Browser runs opened the plan page directly without clicking on this page.”** Only if the trace confirms that sequence. |
| 1, 6, 7 | “No finding shared by humans and agents on this page yet.” | Suggests human participants supplied findings and that more observations are forthcoming. | Remove it. If needed: **“No fixes apply to both groups.”** |
| 10 | “They never pay.” | A sweeping statement about AI shoppers in general. | **“This integration returns checkout links; it does not complete payments.”** |
| 11 | “See your store the way humans and AI shoppers do” | The embedded product description overstates both types of evidence. | If configurable: **“Compare predicted gaze with AI shopper benchmark runs.”** |

### The WCAG claim is especially damaging

This isn't merely a wording preference. It's a technically checkable standards claim that an experienced accessibility-conscious judge could immediately challenge.

Also, handle singularization properly. Screenshot 8 says:

> 1 interactive elements are smaller…

That is a visible templating bug in a ranked recommendation.

Use `Intl.PluralRules` or a straightforward pluralization helper for every count-dependent sentence.

---

## C2. Evidence that looks like an internal experiment rather than a trustworthy product

### Raw snake_case evidence

**Screenshots: 1, 6, 7, 8**

```text
undersized_elements=3
interactive_count=76
price_elements=8
```

This looks like a JSON dump accidentally exposed to the UI.

Render the same underlying data in human-readable form:

| Existing technical value | Presentation |
|---|---|
| `undersized_elements=3` | 3 undersized interactive elements |
| `interactive_count=76` | 76 interactive elements |
| `price_elements=8` | 8 price elements |

Do not silently turn `price_elements` into “8 confusing prices.” The latter is an interpretation that the count does not establish.

Keep the original raw key/value available inside technical details if useful.

### Section 0

**Screenshots: 7, 8**

`Section 0` looks like a zero-indexed array leaking into the interface.

Prefer an existing captured section heading if present. If there is no recorded heading, use the supplied section identifier consistently and label it as such. Do not invent a section title or change the numbering without knowing the indexing convention and updating all references consistently.

### Rank and severity

**Screenshots: 7, 8**

The screen repeatedly announces ranks and `Severity: warning`, but I cannot see why one recommendation outranks another.

Expose a `How fixes are ranked` disclosure using the actual ranking logic if it exists.

Do not add invented confidence scores, priority scores, or impact percentages to make the ranking feel more scientific.

---

## C3. Numbers and claims I would explicitly audit against the JSON

These are **not allegations of fabrication**. They are the places I would check before presenting to judges.

| Data | Screenshots | What needs verification |
|---|---|---|
| `claude-sonnet-5-5` | 9 | Confirm that this is the exact recorded model identifier, not an improvised model name, internal placeholder, or incorrectly formatted alias. |
| 51,750 vs. 10,811 tokens | 1, 2, 9 | Same store, selected runs, mean calculation, and token accounting definition. |
| 3.5 vs. 2.0 median turns | 1, 9 | Ensure aggregation is correct. Fractional medians are legitimate; inconsistent formatting is the visible problem. |
| $0.1082 vs. $0.0445 | 9 | Verify pricing source and whether costs are measured or estimated. Label estimates accordingly. |
| `4 of 4`, `6 of 6`, `2 of 2` | 1, 6, 9, 10 | Make denominators explicit: store-wide, channel-specific, or task-specific. |
| `Observed in 2 runs` and click counts | 3 | Ensure distinct runs and total clicks are independently computed; one run may contain multiple clicks. |
| Smooth TRIBE lines | 2 | Ensure each plotted point is sourced from the model output, with no aesthetically generated intermediate values presented as observations. |
| `$19/month` | 10, 11 | Ensure the displayed plan follows the real Whop configuration. |
| “Weekly scans” | 10 | Confirm that the scheduled-scanning service is actually provided or clearly described as a future offering. |
| Published MCP endpoint | 10 | Confirm that the endpoint, tool availability, and catalog scope match the claims. |

### One subtle honesty issue: the heatmap itself

In screenshots 1 and 3, there is a conspicuous bright streak near the bottom of the page capture. In screenshot 6, there is a strong vertical band.

They may be entirely legitimate model outputs. Nevertheless, inspect the overlay-to-capture transform carefully:

- Source image dimensions.
- Crop offsets.
- Scroll offsets.
- Aspect-ratio scaling.
- Edge padding.
- Normalization.
- Whether the visualization is composited before or after cropping.

A visibly misregistered heatmap will undermine the entire scientific proposition, even if the prediction data underneath is correct.

And do not independently normalize every viewport crop just to make it look more dramatic. That would make intensity visually incomparable as the user scrolls.

---

# D. The signature moment: **“Compare this spot”**

If I could assign the team one feature with less than an hour remaining, it would be this.

Not an animated brain. Not a score. Not another chart.

**When I select an actual AI shopper click, show me the exact corresponding location on the predicted-gaze view at the same time.**

Right now, you have two adjacent screenshots. Make them feel like one instrument.

## What the judge experiences

On GlowUp Fitness, I select one of the recorded `Buy Now` annotations.

Immediately:

1. The selected button receives a precise green outline in the AI shopper pane.
2. The exact corresponding rectangle is outlined on the predicted-gaze pane in orange.
3. Everything outside the selected region dims slightly in both panes.
4. A synchronized, subtle focus animation connects the two selections visually.
5. A compact evidence strip appears beneath the comparison.

Using the click evidence already visible in screenshot 3:

```text
┌────────────────────────────────┬────────────────────────────────┐
│  👁  People                    │  ↖  AI shoppers                │
│  Predicted gaze               │  Recorded browser clicks       │
│                                │                                │
│      [ Existing heatmap ]      │      [ Existing capture ]      │
│                                │                                │
│   ╭──────────────────────╮     │   ╭──────────────────────╮     │
│   │       Buy Now        │     │   │       Buy Now        │     │
│   ╰──────────────────────╯     │   ╰──────────────────────╯     │
│       Orange outline           │       Green outline            │
├────────────────────────────────┴────────────────────────────────┤
│ Buy Now                                      View matching runs →│
│ Predicted gaze at this location  ·  Clicked in 2 recorded runs   │
└─────────────────────────────────────────────────────────────────┘
```

The existing prediction disclaimer remains visible.

The first time the judge interacts with this, the product's differentiator becomes self-evident.

### Critical scientific constraint

The orange outline identifies **the corresponding location**, not a detected human fixation.

Do not label it:

- “Humans missed this.”
- “Low human attention.”
- “AI found what humans couldn't.”
- “Only AI noticed this button.”
- “Attention mismatch.”

Those conclusions would require additional justified analysis.

You don't need those claims. The spatial comparison itself is the experience.

## How to implement it in under an hour

You already appear to have:

- Two aligned capture panes.
- Browser click coordinates.
- Click target bounds or equivalent rendered annotation geometry.
- A heatmap overlay.
- Selected-click state.
- Matching-run navigation.

Reuse the same normalized target rectangle in both panes. Do not try to infer a second rectangle from the heatmap.

Assuming the existing annotation geometry is expressed in source-capture coordinates, the shared presentation helper can be as simple as:

```tsx
type CaptureRect = {
  x: number;
  y: number;
  width: number;
  height: number;
};

type CaptureSize = {
  width: number;
  height: number;
};

function getRelativeRect(
  rect: CaptureRect,
  capture: CaptureSize,
): React.CSSProperties {
  return {
    left: `${(rect.x / capture.width) * 100}%`,
    top: `${(rect.y / capture.height) * 100}%`,
    width: `${(rect.width / capture.width) * 100}%`,
    height: `${(rect.height / capture.height) * 100}%`,
  };
}
```

The rectangle must be positioned relative to the same full-capture coordinate plane as the rendered image. If the current viewer already transforms coordinates for cropped or zoomed captures, reuse that transform instead.

```tsx
function ComparisonSpotlight({
  rect,
  capture,
  side,
}: {
  rect: CaptureRect;
  capture: CaptureSize;
  side: "people" | "agent";
}) {
  return (
    <div
      aria-hidden="true"
      style={getRelativeRect(rect, capture)}
      className={[
        "pointer-events-none absolute z-10 rounded-md",
        "outline-2 outline-offset-2",
        "shadow-[0_0_0_9999px_rgba(5,9,16,0.22)]",
        "motion-safe:animate-spotlight-in",
        side === "people"
          ? "outline-[#FF9C73]"
          : "outline-[#4ADEA6]",
      ].join(" ")}
    />
  );
}
```

Tailwind CSS v4:

```css
@theme {
  --animate-spotlight-in:
    spotlight-in 220ms cubic-bezier(0.2, 0.8, 0.2, 1);

  @keyframes spotlight-in {
    from {
      opacity: 0;
      transform: scale(1.04);
    }

    to {
      opacity: 1;
      transform: scale(1);
    }
  }
}
```

Render it only when the click has verified position data and the captures share the same coordinate system. Clip the shadow to each pane's viewer viewport.

If selected annotations already have an outline, replace that outline during comparison rather than stacking another on top of it.

For reduced-motion users, show the final state immediately.

### Time budget

| Work | Estimated time |
|---|---:|
| Reuse existing selected-click and rectangle state | 5 min |
| Render corresponding highlight in the human pane | 10 min |
| Add synchronized spotlight styling | 10 min |
| Replace obstructive popover with compact evidence strip | 15 min |
| Test scrolling, zoom, dismissal, and missing coordinates | 15 min |
| **Total** | **55 min** |

This estimate assumes the two panes already share a reliable coordinate mapping, as the screenshots suggest.

If you have time for one additional flourish, make this interaction accessible from the Overview preview as well. An existing recorded click can open Page view with that same target selected. Preserve the selection using a real annotation identifier, not a hardcoded store-specific example.

---

# What I would actually ship before judging

If the deadline is close, I would not distribute effort evenly across these twelve issues.

| Priority | Change | Reason |
|---|---|---|
| **P0** | Remove unsupported scientific, behavioral, and WCAG claims | Prevent a credibility failure. |
| **P0** | Remove token metrics from Overview | Make the story understandable immediately. |
| **P0** | Make Review fixes the primary CTA | Establish the intended next action. |
| **P0** | Implement Compare this spot | Give the judge something memorable to interact with. |
| **P1** | Compact the Fixes navigator | Make the payoff feel usable. |
| **P1** | Reclaim vertical space in Page view | Make the core feature feel like a real inspection tool. |
| **P1** | Distinguish evidence types and missing-data states | Make the experience trustworthy across stores. |
| **P2** | Improve the minimap and TRIBE layout | Reward deeper exploration. |
| **P2** | Refine Agent runs and checkout | Polish the secondary journey. |

And I would **not** spend the remaining time introducing gradients, glassmorphism, glowing borders, a different font, decorative illustrations, a custom cursor, or an invented overall store score.

Your problem isn't that the dashboard needs more visual personality. It's that its strongest interaction hasn't been promoted into the central experience.

**The winning demo is not “we ran several sophisticated models against your storefront.” It's “select this button, compare the predicted gaze at its location with what AI shoppers actually did, then open the ranked list of changes.”**

That is the product I would remember after judging a hundred dashboards.


---

## 4. Critique round 2 (astra as the Vert CTO judge)

_2026-12-12 09:01 UTC, model `gpt-6.3-astra`, reasoning effort high_

Screenshots attached: `glowup-fitness_overview.png`, `glowup_tribe.png`, `glowup_page_click.png`, `designforge-pro_page.png`, `cryptovault-signals_page.png`, `codementor-elite_overview.png`, `glowup-fitness_fixes.png`, `designforge-pro_fixes.png`, `glowup-fitness_runs.png`, `glowup-fitness_ready.png`, `modal.png`

### Prompt

````
You are again the judge: the co-founder and CTO of Vert, judging Best UI/UX. Last round you gave a ranked critique of this product (Legible). The team acted on it. Here is what they changed, and what they deliberately did NOT change and why:

Changed:
- Overview headline is now "Your store has two kinds of visitors: people and AI shoppers"; "Review all fixes" is the filled primary action; token numbers are smaller; the TRIBE panel is a full-width disclosure below the grid; the Rank line was removed from the first-fix card.
- Finding wording rewritten from the same counts: no "40% of conversion impact", no "research shows ... decision paralysis", WCAG named correctly as the 44x44 AAA target size (2.5.5), singular/plural fixed, titles now name what the check found ("Small tap targets", "Many choices in one section", "Small text near the buy button", "Images without text nearby"), raw keys like undersized_elements=3 rendered as "3 undersized elements", "Section 0" replaced by a location derived from the section's page position ("Top of the page", "Most of the page", "'gallery' section, 86% down the page").
- Page-structure-check evidence is now a neutral tone; only predicted gaze (orange) and recorded runs (blue) carry side colours.
- Fixes list rows are compact (title, source, location; the recommendation lives only in the right panel), split ~45/55.
- Page view: compact one-line header, ~60px taller viewer, empty click/fix menus hidden, the "positions weren't saved" note moved into the AI shopper column header instead of over the screenshot, legend hidden when no clicks are placed, the popover now sits above the target and its label, and the signature moment: selecting an AI shopper click outlines the same page coordinates on the predicted-gaze side, labelled "Same spot as the AI shopper click" (location only, not a fixation claim).
- Agent runs: model id moved into Benchmark details, less vertical gap before Run history.
- Agent-ready: tool ids muted, not link-coloured; copy no longer says "weekly"; "Checkout by Whop." line removed; modal header is just "Checkout" (no repeated price).

Not changed, on purpose:
- "Humans (predicted)" and the Browser vs MCP tiles on Overview stay: they are required by the product brief.
- "Momentum Labs" in the Whop embed is the real Whop company that sells the plan; we cannot rename it and will not invent an explanation.
- The page map was not rebuilt as a thumbnail minimap this round.

Attached, at 1440x900 dark mode, in order:
1. GlowUp Overview  2. GlowUp Overview scrolled to the open TRIBE panel  3. GlowUp Page view with a click selected (signature moment)  4. DesignForge Page view  5. CryptoVault Page view (clicks not placeable)  6. CodeMentor Overview  7. GlowUp Fixes  8. DesignForge Fixes  9. GlowUp Agent runs  10. GlowUp Agent-ready  11. The real Whop checkout modal

Round 2. Be just as picky. Give me:
A. Verdict in 2 sentences: does it win now, and what is the single biggest remaining thing?
B. At most 8 remaining problems, ranked by impact on the score, each with screenshot number, the exact element, and the exact fix (Tailwind-level values). Only things visible in these screenshots. Do not repeat a point that was fixed; if a fix introduced a new problem, say so.
C. Any wording/honesty problem still visible.
Keep it under 1200 words.
````

### Response

## A. Verdict

**Not quite — but I would put Legible on the shortlist for Best UI/UX, and the matched-location interaction in #3 is the first thing I would show another judge.** The biggest remaining problem is that the product's primary journey ends in a written diagnosis, while its most compelling visual explanation lives behind a separate navigation path.

## B. Remaining problems, ranked by impact on my score

### 1. The Fixes experience is a dead end — #7, #8
**Impact: Critical**

I click “Review all fixes,” select a finding, read the recommendation, and then have nowhere obvious to go. The right panel ends with a disclaimer about evidence. Meanwhile, Page view already has a “Show fixes” control.

This is the missing connection between the product's two strongest screens.

**Fix:** Add a contextual action at the bottom of the detail panel.

- Container: `mt-5 border-t border-white/10 pt-5`
- Button: `inline-flex h-11 items-center gap-2 rounded-lg bg-violet-300 px-5 text-sm font-semibold text-slate-950`
- Label: **“Show on page →”** when location data exists. Open Page view with that finding selected and its section in view.
- Where there is no saved location, use an outlined **“Open page view →”** instead. Don't imply you can pinpoint the offending elements.

I would prioritize this over every remaining visual refinement.

### 2. The signature experience is below the fold on the landing screen — #1, #6
**Impact: Very high**

At the actual judging resolution, “Compare the page side by side” is partially clipped in #1 and effectively invisible in #6. The additional no-click explanation in #6 makes this worse.

You have correctly established the primary CTA. The problem is now discoverability of the secondary one.

**Fix:** Move the comparison action into the Overview heading area, right-aligned alongside the headline and subtitle.

- Wrapper: `flex items-end justify-between gap-6`
- Action: `h-11 shrink-0 rounded-lg border border-violet-300/40 px-4 text-sm font-semibold text-violet-300 hover:bg-violet-300/10`
- Label: **“Compare in Page view →”**
- Remove the existing comparison-card footer entirely.

Keep “Review all fixes” filled. This should not become a competition between two primary buttons.

### 3. The selected-click popover hides the context that makes the click meaningful — #3
**Impact: High**

The new placement successfully exposes the button and its label. Unfortunately, it now obscures the Starter Plan name, price and most of its description. I can see *where* the shopper clicked, but I have to look across to the darkened heatmap to understand *what it selected*.

That's a particularly unfortunate trade in your signature screenshot.

**Fix:** Use the unused space in the AI shopper column header for selected-click details, rather than a floating card over the storefront.

- Header: `flex min-h-[76px] items-center justify-between gap-3 px-5`
- Selected details: `flex flex-col gap-0.5 text-sm`
- Show **“Buy Now · Observed in 2 runs”** and **“2 clicks on successful runs · 0 on failed runs”** using the existing data.
- Action: `h-9 rounded-md bg-violet-300 px-3 text-sm font-semibold text-slate-950`
- Keep the matched outline, both target labels and a close control.

The storefront itself should be the hero of this interaction.

### 4. Overview visually attributes all human findings to predicted gaze — #1, #6, #7

**Impact: High, especially with these judges**

In #1, “2 findings” sits directly beneath the Foveacast explanation, in the predicted-gaze column. But #7 establishes that one of those findings comes from a page structure check.

The individual evidence labels are now correct. The Overview grouping introduces a different attribution problem.

**Fix:** Separate the findings summary from the gaze explanation with the same divider treatment used above Browser/MCP.

```tsx
className="mt-4 border-t border-white/10 pt-4"
```

Use **“Findings for people”** in `text-sm font-semibold`, followed by the existing count and a source breakdown derived from the findings. Use neutral text for structural checks and orange only for gaze predictions.

### 5. Two different findings look like duplicates — #8

**Impact: Medium-high**

Rows 1 and 3 have identical titles, sources and audience badges. The only distinguishing information is a small, muted, right-aligned location. My first impression was that your deduplication had failed.

**Fix:** Give the location a stronger relationship with the title when titles repeat.

- Title block: `flex flex-col gap-1`
- Location directly below: `text-sm font-medium text-slate-300`
- Source beneath it: `text-xs text-slate-400`
- Row: `px-6 py-4`
- Keep the audience badge top-right.

For these rows, make **“Most of the page”** and **“Top of the page”** the immediate differentiators. Don't make me scan across the entire row to discover the distinction.

### 6. The TRIBE charts are visually polished but difficult to interpret — #2

**Impact: Medium-high**

The full-width treatment works. The actual charts, however, give me a zero baseline without any other visible vertical scale values. The horizontal axis shows numbers without a visible unit in this screenshot.

I can compare shapes, but not confidently interpret magnitude or timing.

**Fix:**

- Provide a shared y-axis domain calculated from the actual plotted data.
- Show the domain's upper and lower ticks alongside zero: `text-xs tabular-nums fill-slate-400`.
- Put the horizontal-axis description and unit above the chart group, not exclusively below it.
- Reduce each plot to `h-[104px]` and use `space-y-3` between regions.
- Remove the repeated prediction disclaimer from the introductory paragraph; retain it in the disclosure heading.

This should feel like an inspectable scientific visualization, not four decorative sparklines.

### 7. The page map still has an unexplained visual vocabulary — #3, #4, #5

**Impact: Medium**

I'm not asking for a thumbnail minimap. The existing rail could work. But the purple squares, green circles, faint horizontal rules and lavender rectangle require interpretation, particularly in #4. The bottom legend explains click outcomes, not the purple squares.

**Fix:** Keep the rail. Add a compact key beside the existing legend whenever those markers exist.

- `flex items-center gap-4 text-xs text-slate-300`
- Finding marker: `size-2.5 rounded-[2px] bg-violet-300`
- Label: **“Finding”**, assuming that is what the square represents.
- Add hover/focus labels to individual markers using the underlying finding or click name.
- Give the viewport rectangle `border-violet-300 bg-violet-300/10`.

No rebuild required.

### 8. Checkout looks truncated rather than scrollable — #11

**Impact: Medium**

The address field disappears directly behind the modal footer. There is no visible indication that more payment form content follows. The only visible action is the external checkout link.

**Fix:** Improve the host modal, not the Whop content.

- Shell: `flex max-h-[94dvh] w-[560px] flex-col overflow-hidden rounded-xl`
- Body: `min-h-0 flex-1 overflow-y-auto [scrollbar-gutter:stable]`
- Header/footer: `shrink-0 px-6 py-3`
- Add a subtle bottom scroll shadow while additional content remains, if the embed permits reliable scroll detection.

Leave Momentum Labs alone. It is not the issue I would spend time on.

## C. Remaining wording and honesty issues

| Screenshot | Visible wording | Recommended change |
|---|---|---|
| #1, #6 | “Your store has two kinds of visitors” | This still implies actual AI visitor traffic. **“See your store through human and AI shopper perspectives”** avoids claiming observed traffic. |
| #1, #6, #7, #8 | “No fix on this page applies to both people and AI shoppers.” | Too absolute. **“No shared fixes were identified in this analysis.”** |
| #6 | “They read the page and opened the plan page directly.” | “Read” implies comprehension. **“They opened the plan page directly without clicking on this page.”** |
| #8 | “Many choices in one section” supported by 76 interactive elements | Interactive elements are not necessarily distinct choices. **“Many interactive elements in one section”** is defensible directly from the count. |
| #8 | “AI shoppers take the long way to checkout” | The visible evidence says only “Observed in 2 runs.” Show the actual comparison supporting “long,” or use **“Extra steps before checkout”** if those steps are explicitly identified. |
| #2 | “silent audio, no text” | The screenshot stimulus visibly contains text. Use **“No separate audio or text input”** if that accurately describes the model inputs. |

**My final judging advice:** Stop polishing the shell. The typography, surfaces, navigation and overall visual consistency are already competitive. Spend the remaining time connecting **finding → page location → visual evidence → recorded run**. That continuous journey is what would move my vote from shortlist to winner.


---

## v2 critique 1: Overview

_2026-12-12 09:37 UTC, model `gpt-6.3-astra`, reasoning effort high_

Screenshots attached: `glowup-fitness_overview-fold_dark_1280.png`, `cryptovault-signals_overview-fold_light_1440.png`, `glowup-fitness_overview_dark_1280.png`

### Prompt

````
You are a ruthless senior product designer judging "Best UI/UX" at a hackathon. The judges are Vert's co-founder and CTO; they reward the best-designed, most intuitive experience. Reference bar: boat.dev, Linear, Vercel, Stripe Sessions, Arc.

Product: Legible. A Whop store page now gets two visitors: people (we PREDICT where they look with a gaze model, Foveacast; never call it eye-tracking) and AI shoppers (we RECORD benchmark runs of an AI agent shopping via a browser or via the store's MCP server). The app shows both on the same page, and one ranked list of fixes.

Art direction (fixed, do not argue with it): near-monochrome black/white like boat.dev, Inter + JetBrains Mono, color only for data: warm amber = people/gaze, electric cyan = AI shopper path and step dots. Dark default, light toggle. Hero = the real store page, split by a draggable handle: predicted gaze heat on the left, clean page on the right, with the AI shopper's browser path drawn over it as numbered steps landing on the buttons it picked. Big numbers from the production benchmark: 2 vs 4.5 steps, 6.7x fewer tokens.

Attached: (1) Overview above the fold, dark, 1280x800, GlowUp store. (2) Overview above the fold, light, 1440x900, CryptoVault store (its browser runs never placed a pick on the page, so the path is only a rail of steps). (3) Overview full page, dark, 1280.

Critique hard. Give me the 8 most important problems, ranked by how much they would cost us with these judges, each with a concrete fix (sizes, positions, copy). Be specific about what you see; do not give generic advice. Do not suggest adding color beyond the two data colors, and do not suggest inventing any number.
````

### Response

# Legible — Best UI/UX jury critique

**Verdict: This looks like a beautifully designed announcement for a product that I should already be using.**

The art direction is strong enough to win. The restraint, typography, real store imagery, and contrast between the two data layers give Legible an identity that most hackathon entries won't have. The dark GlowUp screenshot, in particular, is immediately recognizable.

But the experience is still organized around **explaining what you built rather than letting me discover what you found.**

If I'm Vert's co-founder, I'm looking for the moment I understand why a merchant needs this. If I'm the CTO, I'm looking for the moment I can trust what the visualization is telling me. Right now, both moments require too much interpretation.

Here's where I'd take points off, in descending order.

---

## 01 — Your headline and your biggest numbers tell two completely different stories

**Severity: Critical · First impression and comprehension**

The left side says:

> Two visitors.  
> One page.

The right side says:

> 2 vs 4.5 &nbsp;&nbsp;&nbsp; 6.7×

My immediate interpretation is that these numbers compare the two visitors. They don't. They compare **two ways the AI shopper accesses the store**.

That's a fundamental information hierarchy problem. You've made the visually obvious interpretation the incorrect one.

Compounding it, the benchmark is across four stores, while the store selector, introductory copy, and visualization are all about GlowUp Fitness specifically. The only thing communicating that distinction is a tiny, low-contrast monospace line above the numbers.

### Fix

Keep the headline. Keep the numbers. Give the benchmark a proper identity and make the comparison self-labeling.

I'd restructure the top like this:

```text
Two visitors.                    AI SHOPPER BENCHMARK · 4 STORES
One page.
                                 2      vs   4.5          6.7×
                                 MCP         Browser      fewer tokens
                                 steps to checkout        11.8k vs 78.9k
```

- Headline: **60–64px Inter, 600 weight, 0.96 line height**, rather than the current roughly 72px.
- Benchmark eyebrow: **12px JetBrains Mono, medium weight**, sufficiently bright to be read without effort.
- Both step counts: **64–72px**, with the browser result in secondary neutral ink. Stop rendering `4.5` at a third of the size of `2`.
- Put `MCP` and `Browser` directly underneath their respective values.
- Keep `6.7×` visually dominant at approximately **80px**.
- Move the model identifier, time, cost, and completion details out of this hero and into the benchmark section below.

Replace:

> People look. AI shoppers act. Here is how both moved through GlowUp Fitness.

With:

> See where people are predicted to look and what AI shoppers actually did.

The existing copy is punchier, but it inaccurately implies that you observed both visitors. This is one place where precision is worth more than cleverness.

**The test:** Someone should be able to glance at the header for two seconds and correctly explain what `2 vs 4.5` compares.

---

## 02 — The product's actual payoff is buried nearly two screens below the fold

**Severity: Critical · Product usefulness**

In the full-page screenshot, the first recommendation starts at approximately **y = 1712px**. The first meaningful action button, `See all 2 fixes`, is at approximately **y = 2032px**.

On the 1280 × 800 screen, I can't even see the bottom of the main visualization.

Before I learn what I should change about my store, you make me consume:

- A marketing headline.
- A production-wide benchmark.
- A large visualization.
- A second introductory headline.
- A store-specific benchmark.
- Two terminal-style execution logs.
- Two substantial vertical gaps.

That's backwards for a merchant-facing product.

**The heatmap is the hook. The ranked fixes are the product.** They should feel physically connected.

### Fix

Put a compact, actionable finding immediately beneath the visualization, visible at the bottom of the initial viewport.

```text
┌───────────────────────────────────────────────────────────────────────────┐
│                                                                           │
│                      Interactive store visualization                     │
│                                                                           │
└───────────────────────────────────────────────────────────────────────────┘

 ●  Top fix     Small text in an area of low predicted attention    View 2 fixes →
```

- **52–56px tall**, full visualization width.
- 16–20px horizontal padding.
- A single neutral hairline separating it from the visualization, not another floating card.
- Amber dot for a people-related finding; cyan for an AI-related one.
- `Top fix` in 12px mono; finding in 15px medium Inter.
- `View 2 fixes →` in a high-contrast, 36px-tall button, using the real existing count.
- Clicking the finding takes me directly to its highlighted location on the store page. Clicking the button opens the ranked list.

Then reorder the rest of the overview:

1. Headline and benchmark.
2. Interactive store visualization.
3. Ranked fixes.
4. Browser vs MCP evidence.
5. Methodology/footer.

The executive overview should communicate **what happened → what to change → how you know**.

Right now it's what happened → how you know → a lot more about how you know → what to change.

---

## 03 — The cyan path is visually spectacular but semantically dishonest about what constitutes a run

**Severity: Critical · Technical credibility**

Look closely at GlowUp.

I see a cyan step `2` labeled `read page`. From there, two curved paths lead to two different `3` markers on two different purchase buttons. Both say:

> Buy Now, picked in 2 runs

Meanwhile, the legend says:

> AI shopper path, browser run

Singular.

Which run is this?

Did the agent choose both products? Did the run branch? Am I seeing several runs overlaid? Why do two steps share the same number? Where is step 1?

I can infer what you're doing. I shouldn't have to. A technical judge will notice this immediately, and once they start questioning the visualization, they're evaluating your data model instead of enjoying your product.

### Fix

**Separate a recorded journey from an aggregate selection map.** They are different visualizations with different purposes.

Put a compact segmented control in the visualization toolbar:

```text
[ Recorded run ] [ All picks ]                       ↻ Replay
```

**Recorded run — default:**

- Show one real browser execution, with a continuous, unambiguous sequence.
- Default to a recorded run with a page-mapped selection when one exists.
- Show the task or selected run using a compact dropdown, e.g. `Progressive program ▾`.
- Preserve the actual recorded step numbers.
- Keep the beginning of the journey visible, even if the store screenshot is cropped to the relevant section.
- Draw only the path belonging to that execution.
- Make `Replay` replay that specific execution.

**All picks:**

- Show both outlined Buy Now buttons.
- Label them `Picked in 2 runs`, using the actual recorded aggregates.
- Remove the branching trajectory and sequential step numbers. Those imply a single chronological journey.
- Use the same cyan, with a **1.5–2px outline** and a small attached count label.

The design can retain all of its visual drama. It just needs to distinguish **sequence from frequency**.

This is probably the most important trust improvement you can make for the CTO.

---

## 04 — The split-screen interaction is your signature feature, and you're making people guess how it works

**Severity: High · Interaction design and discoverability**

The center handle is tasteful. It's also doing almost nothing to establish the mental model.

In GlowUp, the two sides happen to correspond almost perfectly to two separate pricing cards. The left says `People, predicted`; the right says `AI shopper, recorded`.

That creates a very plausible but incorrect reading:

> People prefer the Starter Plan. AI shoppers prefer Premium Transformation.

In reality, the division is just the current position of the reveal slider. The cyan path can cross both halves. The gaze layer is being progressively revealed over the same underlying page.

CryptoVault makes this clearer because the headline crosses the divider, but there the black handle almost disappears against the dark store.

And the control that would help someone explore the AI layer — `replay` — is below the fold in both initial screenshots.

### Fix

Give the visualization a dedicated, compact control row above the image.

```text
● Predicted gaze     Foveacast · first 3s       ● Recorded browser path     ↻ Replay
```

- **40–44px row height**.
- Labels in **13px Inter medium**.
- Methodology in 12px mono, secondary neutral.
- 7–8px amber and cyan data dots.
- A proper **32px-tall Replay control**, not a faint footer link.
- Remove the floating black text pills near the center of the screenshot. They're occupying the area where users are trying to understand the interaction.

For the divider itself:

- Keep the **1px vertical divider**.
- Increase the handle from approximately 40px to **44px**, with a **56px invisible hit target**.
- Use a high-contrast neutral fill, a 1px neutral outline, and a subtle shadow that survives both light and dark store content.
- Replace `<>` with a proper horizontal comparison/drag icon.
- On first exposure, show a small tooltip immediately above the handle:

  **Drag to reveal predicted gaze**

- A subtle initial movement of the divider by roughly 24px and back over 600–800ms would teach the interaction without requiring a tutorial. Respect reduced-motion preferences.

The cyan layer should remain visible as the user drags the gaze reveal. The interaction should make it obvious that these are **two independent layers on one page**, not two separate audience territories.

This is where you should aim for Arc-level interaction polish. It's the moment people will remember.

---

## 05 — CryptoVault's no-pick state looks like a broken version of GlowUp

**Severity: High · Completeness and handling real data**

The light screenshot exposes a major weakness that the dark screenshot conceals.

On the far right, I see:

```text
1   open page
2   read page
3   click
4   run code
5   click
6   click
```

They're attached to a glowing vertical rail that has no apparent relationship to anything on the page.

There is a `View plans` button right there. None of the clicks connect to it. Why?

Without your explanation in the prompt, I would assume the path renderer failed to locate its targets.

That's particularly dangerous in a hackathon. A judge switching stores should feel like they're discovering different findings, not discovering the boundaries of the demo.

### Fix

Treat **recorded steps without page-mapped targets** as a first-class visualization state.

Instead of leaving a disconnected luminous wire over the store, create a compact, deliberately designed event rail attached to the right edge.

```text
┌───────────────────────────────┐
│ ● Browser activity        ↻  │
│                               │
│  1   Open page                │
│  2   Read page                │
│  3   Click                    │
│  4   Run code                 │
│  5   Click                    │
│  6   Click                    │
│                               │
│ No picks were mapped to       │
│ elements on this page.        │
└───────────────────────────────┘
```

- **212–232px wide**, inset 16px from the image's top-right.
- Neutral, nearly opaque surface matching the application theme.
- 12px corner radius, 1px neutral border.
- 20–22px cyan numbered markers with a 1px connecting line.
- **36–40px per event**, rather than spacing steps uniformly across the entire height of the visualization.
- Step labels in 13px Inter, not tiny black monospace tags scattered over the image.
- Allow the rail to collapse so the page can be inspected without obstruction.
- If actual recorded event details exist, expose them on selection. Don't manufacture target names.

The important copy is:

> **No picks were mapped to elements on this page.**

Not “The agent didn't click.” Not “The agent couldn't find checkout.” Neither follows from the available evidence.

An honest, designed limitation is much more impressive than an unexplained visualization. This state could actually increase the CTO's confidence in your work.

---

## 06 — The first recommendation feels generated, not designed to help someone fix their store

**Severity: High · Quality of the product's output**

This is the recommendation you have chosen to represent the value of the entire application:

> Small text in a section with low predicted gaze

Followed by:

> 1 small element, mean predicted gaze 0.035 over the first 3 seconds.

And the proposed solution:

> Increase its size or contrast.

Which text?

In the accompanying image, an amber outline surrounds the **entire navigation bar**. Within that navigation bar, I can see a logo and a Buy Now button. The screenshot is so reduced that I can't determine what the system actually flagged.

The number `0.035` is technically precise but practically uninterpretable without a scale or reference. The recommendation is generic enough that I could have written it without seeing the store.

For a product named **Legible**, this is an especially unfortunate place to lose clarity.

### Fix

Make the recommendation visually and linguistically specific to the detected element.

Use this structure:

```text
01 / 02                                      ● People · Predicted

Make [actual element text] easier to read

Foveacast predicts low attention around this element
during the first 3 seconds.

Increase the text size or improve its contrast
against the background.

[ Show on page → ]                         View evidence
```

Replace the placeholder using the real flagged text or an actual accessible element name. If you only have section-level identification, say so rather than claiming more precision.

For the existing screenshot:

- Show a **zoomed crop of the flagged region**, not an entire store hero reduced to half-column width.
- Keep approximately **48px of surrounding context**.
- Outline the detected element itself in **2px amber** if its bounds are available.
- Use a neutral scrim outside the relevant region so I can identify it immediately.
- If only section coordinates are available, retain the section outline and describe the finding at that level.
- Move `0.035` and its metric definition into `View evidence`. Preserve the measurement; stop making it the merchant's problem to interpret it.

Also change `Humans` to **People**. You use `People` in the headline and hero, then switch terminology in the recommendation. The change makes the product feel assembled from separate components.

The recommendation should be useful even if I never read the methodology.

---

## 07 — Your benchmark evidence creates apparent contradictions and then asks me to decode terminal logs

**Severity: Medium-high · Information architecture and technical polish**

The full-page screenshot contains three different sets of step counts:

| Location | MCP | Browser |
|---|---:|---:|
| Top benchmark | 2 | 4.5 |
| GlowUp benchmark | 2 | 3.5 |
| Execution example | 2 | 4 |

All can legitimately be correct. But the interface does not establish the scopes clearly enough.

The top section is a production-wide benchmark. The second appears to be a store-specific summary. The last is an individual recorded example.

Then there's a second inconsistency: your summary metrics are ordered **MCP first, browser second**, while your two log panels are **browser first, MCP second**.

You've made me mentally transpose the comparison at exactly the point where I should be validating the result.

Finally, the same long shopping prompt is printed twice in the terminal panels. That's expensive space to spend on duplicated, low-contrast text.

### Fix

Turn this section into a properly scoped comparison inspector.

Replace:

> Same request. Two ways in.

With:

> **How AI shops at GlowUp Fitness**

And below it:

> Recorded browser and MCP runs for this store.

Then create a compact summary table using the existing data:

| GlowUp Fitness | Store MCP | Browser |
|---|---:|---:|
| Median steps | **2** | 3.5 |
| Mean tokens per run | **10.8k** | 51.8k |
| Median time | **8.7s** | 11.8s |

Use **the same column order everywhere**.

Below the summary, create a separate example-run inspector:

```text
Recorded example                              Progressive program ▾

“I'm committed to training and want the GlowUp Fitness program
 with progressive training and more workout variety. Get me the
 checkout link for it.”

STORE MCP                                BROWSER
01  Search products                      01  Open store
02  Create checkout link                 02  Read page
                                         03  Open selected product
                                         04  Read page

✓ Checkout link                          ✓ Checkout link

2 steps · 10.9k tokens · 11.0s           4 steps · 50.1k tokens · 12.3s

[ Replay comparison ]                              View raw trace ↗
```

Use human-readable event descriptions where supported by the actual trace. Keep the original tool names, arguments, destinations, and model identifier accessible through `View raw trace`.

Design details:

- 14px Inter for readable step descriptions.
- 12px JetBrains Mono for step numbers and technical metadata.
- 40px row height.
- 24px gap between columns.
- One shared task description above both panels.
- Label individual runs as examples, not benchmark totals.

**Don't remove the technical proof. Make it progressively inspectable.** That's the difference between a developer demo and a mature technical product.

---

## 08 — You're confusing low contrast with premium restraint, particularly in the data layer

**Severity: Medium · Craft, readability and visual consistency**

The palette itself is right. The execution is too timid in some areas and too loud in others.

### What's too quiet

In the dark screenshot:

- `production benchmark, 4 stores, claude-sonnet-5-5`
- `7.4s vs 14.3s median`
- The information after the colored legend labels.
- The secondary values in the store-specific metrics.
- The shopping prompts inside the trace cards.
- The footer explanation distinguishing predictions from measurements.

These are some of the most important pieces of information on the page. Several are rendered in approximately 12px mono in very dark gray against black.

The light screenshot has the equivalent problem, with mid-gray technical details disappearing into white.

### What's too loud

- The cyan trajectory has a fairly pronounced atmospheric glow.
- Both Buy Now buttons have their own outline, marker, and persistent black annotation.
- The left GlowUp heat layer looks like a uniform gray wash with a red hotspot, while CryptoVault produces a much more saturated red/yellow-looking field.

The app's restrained chrome and its visualization currently feel like they came from different design systems.

### Fix

Establish a small, disciplined set of neutral text tokens:

| Role | Dark | Light | Usage |
|---|---|---|---|
| Primary | `#F5F5F5` | `#111111` | Headlines, values, actions |
| Secondary | `#B3B3B3` | `#525252` | Body copy, explanations |
| Metadata | `#909090` | `#666666` | Model, scope, labels |
| Decorative | `#606060` | `#999999` | Nonessential separators and decoration only |

Keep data labels at **12px minimum**, preferably 13px when communicating scope or evidence. Aim for at least 4.5:1 contrast for meaningful normal-sized text.

For the visualization:

- Use a **single amber-based heat ramp**, varying opacity and luminance rather than drifting toward a conventional multicolor heatmap.
- Reduce the neutral dimming over the left GlowUp card. I should still recognize the original store design underneath.
- Use a **1.5–2px cyan path**, with a much softer halo.
- Preserve the cyan numbered dots as the highest-emphasis elements.
- Show extended step annotations on hover, focus, or during replay rather than leaving every technical label permanently open.
- Keep captured store colors intact. The monochrome and two-data-color constraint should apply to Legible's interface and overlays, not falsify the merchant's original design.

The goal isn't to make it more colorful. It's to make the existing color **more meaningful per pixel**.

---

# The above-the-fold layout I would ship

At **1280 × 800**, I would target this exact composition. All the measurements below are layout targets, not new product metrics.

```text
  0 ┌───────────────────────────────────────────────────────────────────────┐
    │ legible  │  glowup-fitness.whop.site ▾       Overview  Page  Fixes … │
 64 └───────────────────────────────────────────────────────────────────────┘

 88   Two visitors.                   AI SHOPPER BENCHMARK · 4 STORES
      One page.                       2    vs   4.5            6.7×
                                      MCP       Browser        fewer tokens
      [short explanatory copy]        steps to checkout        11.8k vs 78.9k

232   ● Predicted gaze · First 3s    ● Recorded browser path     Run ▾  ↻ Replay

272 ┌───────────────────────────────────────────────────────────────────────┐
    │                                  │                                    │
    │                                  │                                    │
    │            REAL STORE            │              REAL STORE            │
    │                                  │                             ②      │
    │         PREDICTED GAZE          (↔)                              ╲     │
    │                                  │                               ╲    │
    │                                  │                           ③ ──╯    │
    │                                  │                                    │
    │                                  │                                    │
714 └───────────────────────────────────────────────────────────────────────┘
    │ ●  Top fix    Small text in an area of low attention   View 2 fixes → │
770 └───────────────────────────────────────────────────────────────────────┘

800 ─────────────────────────────── FOLD ────────────────────────────────────
```

Keep your existing **48px outside margins at 1280** and approximately **1200px maximum content width**. Those proportions are already working well.

The important change is moving the store visualization from **y = 370px to approximately y = 272px**. Then reclaim the space currently spent on an externally positioned legend and make the primary finding visible.

At 1440 × 900, use the additional height for the store visualization rather than scaling the introductory typography further.

The result should feel like opening a beautifully designed analysis tool, not scrolling through its marketing site.

---

# What I would absolutely not change

- **The black-and-white art direction.** You're right to resist adding decorative color.
- **The two-dot logo.** It is simple, appropriate, and makes sense once the visualization is understood.
- **The absence of a sidebar.** The horizontal navigation suits the scope of this product.
- **The real store as the central visual object.** Never replace this with a generic analytics dashboard or a grid of charts.
- **The Inter and JetBrains Mono pairing.** The problem is hierarchy and contrast, not font choice.
- **“Two visitors. One page.”** It's memorable and earns its place once you fix the relationship to the benchmark.
- **The large production benchmark numbers.** They're compelling. They simply need to be unmistakably scoped.

And please don't solve this by introducing a dozen more bordered cards. The current open editorial composition is one of the strongest things about the design.

---

# If the submission deadline is close

I'd prioritize implementation in this order, based on judging impact relative to effort:

| Priority | Change | Why |
|---|---|---|
| **P0** | Compress hero, label benchmark comparisons | Fixes the very first interpretation |
| **P0** | Put the top fix beneath the visualization and above the fold | Makes the product immediately useful |
| **P0** | Distinguish recorded run from aggregate picks | Protects technical credibility |
| **P0** | Move Replay and visualization controls above the image | Makes the signature interaction discoverable |
| **P1** | Design CryptoVault's unmapped-pick state | Prevents a store switch from looking like a failed demo |
| **P1** | Make the first fix element-specific | Demonstrates that the recommendations are real |
| **P1** | Clarify benchmark scopes and standardize column order | Removes apparent data contradictions |
| **P2** | Refine neutral contrast, heat ramp, and path glow | Brings the final finish up to the reference bar |

**My final jury take:** Most hackathon entries lose Best UI/UX because they don't look designed. Legible is past that hurdle. You're at risk of losing because the experience makes the judges work harder than the visual design suggests they should have to.

The winning moment is not when they see `6.7×`.

It's when they drag the divider, replay an actual AI shopper choosing a product, discover a specific problem on the same store page, and immediately understand what to change — **without anyone on your team having to explain the screen.**
