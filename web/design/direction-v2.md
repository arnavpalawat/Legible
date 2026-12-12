# Legible v2: design direction

v1 was a well-built dashboard that looked like every other dashboard: slate cards, a purple accent, a system
font, everything at the same volume. The product, a real store page seen two ways, was two dim thumbnails.

v2 has one idea, and every screen repeats it.

## Concept: two visitors

A store page now gets two kinds of visitor. **People look**, and we predict where (Foveacast gaze, TRIBE
brain-region activity). **AI shoppers act**, and we record what they did (benchmark runs, browser and MCP).
Every screen puts those two side by side on the same page, in the same two colors.

North star: [boat.dev](https://boat.dev). Stark, near-monochrome, a big plain headline, short copy, and small
live "product moments" (terminal vignettes) where the product shows itself instead of describing itself.

## Color: monochrome, plus two data colors

The interface is black and white. Color appears only when it carries data, and it always means the same thing.

| Token | Dark (default) | Light | Use |
|---|---|---|---|
| `bg` | `#060606` | `#FFFFFF` | Page |
| `fg` | `#FEFEFE` | `#0A0A0A` | Text, primary actions |
| `fg-2` | 62% fg | 62% fg | Secondary text |
| `fg-3` | 40% fg | 45% fg | Captions, inactive nav |
| `raise` | `#0F0F0F` | `#F4F4F2` | The one surface level: terminals and the page stage |
| `human` | `#FF9A3C` amber | `#C2410C` | People: gaze heat, human evidence, the "Humans" chip |
| `agent` | `#3BE3FF` electric cyan | `#0077A8` | AI shoppers: path lines, numbered step dots, the "AI shoppers" chip |

No purple, no gradient washes, no tinted cards. "Both" is drawn as half amber, half cyan. Success is the agent
color (it is the agent's outcome), never a third green.

## Type

- **Inter Variable** (optical sizes) for everything readable. Headlines 56 to 80px, weight 600, tracking
  -0.045em, so the display optical size does the work. Body 16 to 17px.
- **JetBrains Mono Variable** for anything technical: URLs, tool calls, run IDs, step numbers, the numbers in
  terminals.
- Tabular figures everywhere numbers sit in a column or count up.
- Both are self-hosted through Fontsource. Nothing loads from the network at demo time.

Scale: 12 / 13 / 15 / 17 / 22 / 32 / 56 / 80 / 128 (the hero numbers).

## Layout

- Left aligned. Content max 1200px, 48px gutters at 1280 and up, 20px on mobile.
- No card chrome. Sections separate with space (96 to 128px), not borders. Hairlines only where they encode a
  boundary (the stage frame, a terminal). One surface level at most.
- Header: wordmark, store (as its host, in mono), five plain-text tabs, theme toggle. 56px.

## Screens

**Overview.** Headline "Two visitors. One page." with the production benchmark's two numbers beside it:
2 steps vs 4.5, and 6.7x fewer tokens (both computed from `index.json`, never typed in). Under it the hero:
the store page, full width and crisp, as a split view. Left of the handle, predicted gaze heat fades in. Right
of it, the page is clean. Over both, the AI shopper's path draws in cyan, numbered dots landing on the real
buttons it picked, while the stage pans down the page with it. Then a live race: the same task typed out as two
terminals, browser and MCP, step by step. Then "Fix this first", shown as the crop of the page it's about.

**Page.** The page twice, side by side, at the same scale: people on the left, AI shopper on the right. Hover a
region on one side and the same region lights on the other. TRIBE (predicted brain-region activity over the
scroll) below it when the store has a real scan.

**Fixes.** Ranked by severity x who it affects x how strong the evidence is (measured > predicted > rule).
Each fix is a picture first: the crop of the page region, highlighted, or a small diagram when the fix has no
location. One-line title, chips, one plain sentence of evidence, the rest in an expander.

**Agent runs.** Two lanes, browser and MCP. Every run is a row of step dots on a shared axis, so "2 vs 4.5" is a
length you can see. Click a run to replay its steps in a terminal.

**Agent-ready.** The store's MCP URL at hero size, copyable. The real `claude mcp add` command. The two tools
the runs called. The links agents returned. Then Legible itself, $19/month, with the embedded Whop checkout.

## Motion

One orchestrated moment per screen, all of it explaining something:

- Overview: gaze fades in, the path draws, the stage pans to the buttons, numbers count up. Once per store.
- Terminals type their steps at one beat per step. The beat is a replay speed, not a timing claim; real
  seconds are printed at the end.
- Hover links the two views of the page.
- `prefers-reduced-motion`: everything renders in its end state.

## Honesty (unchanged from v1)

"Predicted gaze (Foveacast)", never eye-tracking. TRIBE only when real, as predicted brain-region activity. No
human 0 to 100 score. No invented numbers: every figure is read from the data JSON. Agents never pay; the
store MCP returns checkout links. The open model is "the open model".
