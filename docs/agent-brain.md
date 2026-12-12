# Agent brain (deliverable 2c): spec v2

Owner: Krish. Status: **approved by Krish on issue #1 (Dec 12); built in `brain/` (PR #12)**. The build-time changes in §14 still need sign-off. *Unverified* marks assumptions to test before building on them.

Reviewed adversarially by Codex (`gpt-5.6-terra`) and two Fable reviewers (science validity; demo and feasibility), Dec 11. §12 lists where this spec differs from the playbook and why.

---

## 1. What it shows, and the honest claim

For **one decision** by Qwen, an open-weight model, shopping a store page:

1. **Its odds on every button.** We read the model's preference for each option it could click.
   - **Hesitation** = how close the top two options are.
2. **Which page text moved the choice.** We neutralize each element's text, re-score, and paint how far the choice moved onto the screenshot. This is the **agent brain map**.
3. **The flip.** Neutralizing one line flips the choice. Neutralizing a similar line the map ranked low changes nothing.

**The claim, worded exactly:**
> "On this page and task, neutralizing X's text moved Qwen's preference from A to B by Δ, more than any other element. It held in k of K shuffles of the button labels."

Rules for how we talk about it:
- It is about **Qwen**, **the text the model reads**, and **this task**. It shows that the element was *needed* for the choice, not that it was the only cause.
- The map is labelled **"effect of each element's text on the choice, drawn at its location"**. Never say "what the agent saw" or "what it was thinking".
- For Claude and GPT we **measure behavior** (§8). Never describe their internals.
- Say "we read the open model's full preference scores and test each element by removal". Say "we look inside" only if the optional gradient layer (§7) ships.

## 2. Built on the human pipeline (reuse, don't duplicate)

| Human side (exists) | Agent brain uses it as |
|---|---|
| `human/capture/browser.py`: String CDP via Playwright, with a local Chromium fallback | The same browser and capture. No separate runner |
| `human/capture/models.py` `CaptureResult`: screenshot, sections, interactive elements with bounding boxes | The **frozen snapshot**. Same screenshot and coordinates, so the human and agent maps line up exactly |
| `Section` and `section_idx` everywhere (crops, saliency, recommendations) | Brain results are **summed per section** as well as per element |
| `human/visualization/heatmap.py`: warm colour table + blend | A **cool** colour table with the same blend. Arnav owns that file: add a sibling function, or ask first |
| Saliency metrics `entropy`, `focus_ratio`, `hotspot_count` | Parallel names: `hesitation_margin`, `effect_focus` (the top element's share of the total effect), `effect_hotspots` (elements with a significant effect) |
| `human/analysis/recommendations.py` `Recommendation(title, description, severity, category, section_idx, metric)` | Brain findings are emitted in **the same format**, so the Fix screen shows both visitors in one list |

**Gap to fill:** `extract_interactive_elements` only finds buttons and links. The brain also needs the **text blocks** around them (prices, headings, "Students save 50%"), because those usually move the choice. Add a text-block extractor that maps each block to a `section_idx` in the same way. It's a new file, so it doesn't touch Arnav's.

**Two maps, two names:**
- The compilation playbook's agent heatmap is **where swarm agents clicked**. Call it the "agent click map".
- This one is **what moved Qwen's choice**. Call it the "agent brain map".
- Never mix them up on the side-by-side screen.

## 3. What the model sees

- **Snapshot:** one page from `CaptureResult`, frozen as JSON (elements, text blocks, sections, bounding boxes, screenshot path). No live browsing in v1.
- **Prompt:** the task, then the page as one line per element or text block, grouped under section headings:
  ```
  ## Pricing
  [B] button "Join monthly - $29/mo"
  [C] button "Join annual - $249/yr"
  text "Students save 50% with code STUDENT"
  ```
- **Clickable options:** the interactive elements, 15–40 of them, each with a **single-token ID** (a capital letter).
  - *Unverified:* that A–Z are single tokens in Qwen's tokenizer. Check first.
  - If they aren't, fall back to scoring the whole `click(XX)` string for each candidate.
- **Action-first:** the output starts with `click(`. Reasoning isn't allowed before the action. The demo explains one decision, not a run.

## 4. Scoring and hesitation (one forward pass)

- Force the prefix `click(` and read the next-token probabilities **restricted to the valid IDs**. That gives the full option distribution in one pass.
- **`valid_mass`** = total probability on valid IDs. If it's low, the model wasn't really choosing among the options, so discard the step.
- **Hesitation = `hesitation_margin`:** the log-odds gap between the top two options. Use the margin, not normalized entropy, because adding irrelevant options shouldn't change the hesitation.
- The step's "choice" is the model's top option on this exact prompt (the HF argmax). There's nothing to reproduce from a separate run.

## 5. Gate: does the choice follow content or labels?

Small models are biased by position and by the ID letter.

- Before explaining anything, re-score under **K shuffles** of element order and ID letters: K=5 for the demo, 10 if there's time.
- **Proceed only if the choice stays on the same content in ≥4 of 5** (or ≥8 of 10).
- Every later result is averaged over the shuffles.

## 6. The agent brain map (removal, not gradients)

- **For every element and text block:** neutralize its text, keep its ID, role, line and the option list, then re-score. Record **Δmargin**, the change in log-odds of chosen vs runner-up, in nats.
- **Two neutral baselines:** blank text, and a generic placeholder ("Button"/"Text"). Report both, because a neutral label is itself a change.
- **Average over the K shuffles.** The map is the signed Δ per element, painted on its bounding box in the cool palette and summed per section.
- **Own label vs context, reported separately.** The chosen button's own text is often the main driver, and that's a valid finding. Context elements (prices, notes) are the interesting fix targets.
- **Redundancy:** removing one element at a time misses duplicates (the same price shown twice). Do pairwise removals for the top 3–5.
- **Control comes for free:** every element gets tested, so the distribution of Δ across all N elements is the control. Report the hero element's rank in it.

## 7. The hero flip, and optional extras

- **Hero:** a **minimal-pair edit**. Remove only the one phrase ("Students save 50%"), which is the same unit the fix loop edits. Show the flip, its Δ, its rank among all elements, and one similar low-ranked element that doesn't flip.
- **Picking it honestly:**
  - Choose a real near-tie (monthly vs annual on a plans page).
  - Screen 10–20 task wordings and say in the demo that this example was selected for showing high hesitation, which is what the product surfaces.
  - If nothing flips, report the margin moving ("cut the lead by N%") instead.
- **Optional, only if time is left:** one contrastive gradient × input pass. Show it only alongside its **rank correlation with the removal map**, which is the honest faithfulness number.
- **Cut:** integrated gradients, attention rollout and logit lens.

## 8. Does it carry over to Claude and GPT? (measured, not claimed)

- **Same snapshot, same top-5 edits,** run on Claude and GPT as **choice frequency over ≥10 samples** per condition. This is behavior only.
- **Report directional agreement,** e.g. "4 of the 5 elements that moved Qwen moved Claude the same way."
- **Confirming on the real page (the fix loop):** edit the actual page, re-capture it, rerun the agents, and compare turns and success with ≥10 runs per condition. Include one generic LLM-suggested edit as a control. This needs the benchmark runner (§11).

## 9. Bilt / MCP: behavioral A/B, not attribution

The main Bilt gaps are **tools that don't exist** (points valuation, redemption at checkout). You can't attribute to something that isn't there. So:

- **The gateway** (in front of the Bilt Member MCP, using replay recordings, with writes mocked) serves **A/B variants**: rewritten tool descriptions, and **one mock added tool** (e.g. a points quote).
- **Measure on Claude and GPT:** success, friction (actual turns ÷ shortest path) and failure type, before and after.
- **The gap report** = failure-type counts plus the A/B differences.
- **Optional:** one Qwen tool-choice figure that reuses the §4 scorer over tool names. Label it illustrative and Qwen-only.
- **Constraint:** the hackathon Bilt sign-in only allows `localhost:45454` redirects, so the gateway **runs locally for one member**. There's no hosted multi-member sign-in.

## 10. Output (per explained decision)

```json
{
  "snapshot_id": "whop-plans-2026-12-12", "url": "...", "screenshot": "...png",
  "task": "...", "model": "Qwen2.5-7B-Instruct", "map_type": "agent_brain",
  "choice": "C", "runner_up": "B", "valid_mass": 0.97,
  "hesitation_margin": 0.21,
  "shuffle_gate": {"k": 5, "consistent": 5},
  "candidates": [{"id": "C", "p": 0.52}, {"id": "B", "p": 0.41}],
  "elements": [{"ref": "text:pricing:2", "section_idx": 2, "bbox": [0, 0, 0, 0],
                "delta_margin": {"blank": -0.9, "placeholder": -0.7},
                "kind": "context", "rank": 1}],
  "sections": [{"section_idx": 2, "section_name": "Pricing", "effect": 0.81}],
  "effect_focus": 0.62, "effect_hotspots": 2,
  "hero": {"edit": "remove 'Students save 50%'", "flipped": true, "new_choice": "B",
           "delta_margin": -0.9, "rank": 1, "control_ref": "text:hero:1", "control_flipped": false},
  "transfer": {"claude": {"agree": 4, "of": 5, "samples": 10}, "gpt": null},
  "recommendations": [{"title": "...", "description": "...", "severity": "warning", "category": "agent_decision",
                       "section_idx": 2, "metric": "delta_margin: -0.9"}]
}
```

Heatmap PNG: cool palette, same size and crop as the human section heatmaps.

## 11. Where it runs, and the build order

- **Dev:** Krish's Mac (Apple Silicon, MPS) with a small Qwen (0.5B). All the code is written and tested here at no cost.
- **Demo:** a 7B-class Qwen instruct model on a rented GPU. About 24–48 GB is enough for forward passes. **Nothing gets rented without Krish's go.**
- **Not built here:** the benchmark runner. §8's fix-loop confirmation and the whole Bilt A/B depend on it, so it needs its own owner.

| Step | Work | Go/no-go |
|---|---|---|
| 1 | Snapshot: `capture_page` on one plans page + a text-block extractor → frozen JSON | The JSON has elements, text blocks, sections and bounding boxes |
| 2 | Scorer (0.5B, Mac): prompt, forced `click(`, option odds, `valid_mass`, margin | **G1:** ranked options print, `valid_mass` > 0.8 |
| 3 | Shuffle gate | **G2:** the choice follows content |
| 4 | Removal map (2 baselines, shuffle-averaged) + per-section sums + cool PNG | **G3:** the map is non-trivial (some elements' Δ is far above the rest) |
| 5 | Switch to 7B on the GPU and screen tasks for a near-tie | **G4:** a flip that holds in ≥4/5 shuffles while the control doesn't flip. If there's no flip, report the margin move |
| 6 | Claude/GPT transfer on the top-5 edits | Agreement count |
| 7 | JSON + PNG into the app's agent view, side by side with Foveacast | Demo footage recorded |
| 8 (optional) | Gradient × input + rank correlation; Bilt Qwen tool-choice figure | Only if 1–7 are done |

## 12. Differences from `docs/workflows/agent-brain.md` (for approval)

| Playbook | This spec | Why |
|---|---|---|
| Decision read at one digit of `el_N` | Single-token IDs and one forced-prefix pass, or whole-action scoring | `el_1` is a prefix of `el_12`, so the digit doesn't identify the choice |
| Reasoning allowed before the action | Action-first | Otherwise the attribution lands on the model's own reasoning |
| Unsigned \|grad×input\|, normalized | Signed **removal** Δmargin per element | Real units, direction kept, and it *is* the removal test |
| Attention rollout as a cross-check | Dropped | Not a valid measure of influence in decoder models |
| Example deletes the clicked element itself ("causal") | Neutralize text, keep the option list; report own-label and context separately | Deleting the chosen option only proves it can't be clicked |
| Entropy over top vocabulary tokens | Margin over valid options plus `valid_mass` | IDs span tokens; entropy grows with irrelevant options |
| No label/position control | Shuffle gate before any explanation | Small models follow ID and position priors |
| 30-step trajectories with `generate()` | One frozen decision first; runs later | Ships a demo in hours, not days |

## 14. Build notes (Dec 12): what changed while building, for approval

Built in `brain/` on branch `brain/build`. Each change below came from a measured result, not a preference.

| Spec said | Built | Why (measured) |
|---|---|---|
| Force `click(`, read the next token over single-token IDs | Force `click`, read the merged `(X` token, and also count `[X` as the same label | Qwen's tokenizer merges `(` with the letter (`click` + `(A` + `)`). Forcing `click(` left ~1e-7 of the mass on valid IDs. The 7B then answered `click[J]` 93% of the time (it copies the page's `[J]` notation): valid mass 0.03 → 1.00 once both spellings count. |
| 7B on a GPU | 32B (Qwen2.5-32B-Instruct, H100 on Modal) for the demo; 7B kept for quick screens | The 7B failed the shuffle gate on every ambiguous task (0–3/5). The 32B passed it on 5 of 7 tasks and produced the hero. |
| Hero = removal edit | Removal edits plus **surface edits**: show a fact already on the page next to a button | Surface edits are the product's real fix shape. Only the page's own words, visible to everyone, never hidden text. |
| Choice/runner-up as letters in the JSON | Refs (`el:9`) | Letters change across shuffles. |
| — | `valid_mass < 0.8` → not explained (scores and gate written, no map) | Matches §4. |

**First hero, preliminary (fictional Fernwood page, 32B). Withdrawn: it did not survive the fixes.** After the prompt keeps each plan card together and the shuffle also swaps card and FAQ-item order, the same task on the 32B gives the same choice (trial, p 0.94, lead 2.7 nats over "Join monthly") but **fails the gate, 3/10**: the choice depends on card/FAQ order. So the original hero was partly an artifact of the scrambled prompt. The real hero will come from WhopBench's wrong clicks on Polly's stores. Original numbers, kept for the record: task "Join Fernwood Study Club. You want to be able to get your money back if it is not for you." The 32B picks "Start 7-day free trial" (lead 4.5 nats over "Join monthly", gate 4/5). Removing the FAQ line "New members get a 7-day free trial on either plan." flips it to "Join monthly" in ≥4/5 shuffles (Δ −13.75 nats, rank 2); the control edit does not flip. Files: `brain/results/plans_32b_refund/`.

Caveats from the adversarial review (Fable, Dec 12), all verified, being fixed before this is used:
- **Selection.** This task was 1 of 7 wordings screened on the 32B (after 11 on the 7B and 8 on the 0.5B). Every screened task is disclosed here.
- **Lexical match.** The removed line shares "7-day free trial" with the chosen button. Removing only the heading "Is there a free trial?" already flips 3/5 (Δ −9.1). This shows the words mattered, not that the model reasoned about refunds. **Do not tell a refund story** until a task-clause ablation supports it.
- **Control.** The control was the one-word heading "Questions", not a matched sentence.
- **Not a near-tie.** p = 0.989, so no hesitation finding.
- **Prompt order.** The plan cards were interleaved in the prompt, and the shuffle could move a button away from its card.
- **Map.** The map was unsigned and scaled to its own maximum.
- **Stale result.** It predates the surface edits.

**Long real pages (Dec 12, designforge-pro.whop.site: 652 items, 92 clickable, ~7k tokens).** Two changes, both for cost; neither changes what is measured.

| Problem | Built | Why it is still the same measurement |
|---|---|---|
| Past 52 clickables the labels are two letters, so each label was scored with its own full-page forward (92 × 7k tokens per rendering) | **Shared-prefix scoring** (`brain/scorer.py`, default). Per (page, task, shuffle) the unedited prompt is run once and its KV cache kept. Each job (a removal, an edit) recomputes only the tokens after its longest common token prefix with that prompt. In sequence mode all 92 `click(XX)` paths go in as one trie after the prompt, each node seeing the prompt and its own ancestors. Several jobs are packed into one forward with a 4D mask | Causal attention: tokens before the shared prefix are identical, so their keys/values are too. The trie gives every candidate the same teacher-forced log P(`click(XX)`) as its own forward. Checked on Modal (Qwen2.5-0.5B, fp32): equal to the old path within 1e-3 nats in token and sequence mode, for shuffled, neutralized, line-dropped and top-of-page edits (`test_shared_prefix_matches_reference_*`). `--no-prefix-cache` keeps the old path |
| The removal map tested every item: 652 items × 2 baselines × 10 shuffles | **`--scope`** (`brain/removal.py: select_scope`). `auto` (default) = every item up to 150 rendered items, else `local`: the choice's and runner-up's sections, everything under their parent section (sibling plan cards), and any item sharing a content word with the task (words in > 10 items, e.g. the brand, are skipped as too common) | Nothing is dropped silently. `result.json` `scope` lists every tested item with its reason and every untested ref; ranks say "of N tested"; a recommendation states the coverage; the map paints untested items with a grey hatch, distinct from tested-but-below-noise (uncolored). Controls and surface-edit facts come from tested items only. Untested is not evidence of no effect |

Found while running it on designforge (32B, bf16, H100):
- **A third label spelling.** The 32B answered `click([CS])` (0.32 of the mass after `click`), mixing both notations. With only `click(XX)` and `click[XX]` counted, valid_mass was 0.38 and the step was discarded; counting `click([XX])` too gives 1.00. Found by greedy-decoding the top tokens (`brain.run --diagnose`), not assumed.
- **bf16 numeric floor on long pages.** On this 7k-token page, two plain full forwards that differ only in the attention kernel (cuDNN vs memory-efficient) already disagree by up to 0.9 nats on the margin to a runner-up at p ~1e-5. The shared-prefix path (default kernel) is within 0.2-0.7 nats of a per-job plain forward (`brain.run --check-prefix`). So on long pages, margins and Δs under ~1 nat are at the bf16 floor; the 1-nat noise threshold sits right there. Not fixable in the scorer short of fp32 (does not fit a 32B on one H100).
- **Junk runner-up.** Both tasks' runner-up was a changelog "Top 74" link at p ~1e-5: the choice is not a near-tie, so the map measures the choice's lead over everything else. The scope adds nothing from a runner-up's parent when that parent is a page-wide wrapper.

**Designforge results (Dec 12; 32B, bf16, H100, K=10, local scope).** Outputs in `test_output/brainjobs/designforge-pro__{team,annual-solo}/brain/`.
- *Team* ("one plan that covers the whole group"): choice "Get Team" (el:73, the shopper's click), gate 9/10, valid_mass 1.00, lead 14.2 nats over the footer "Home" link. 73 of 652 items tested; **no context item above noise** (largest: "One plan for a group that shares design work." −1.6 ± 0.9). Largest edit (removing that line): −1.9 nats, flips 1/9; control (length-matched FAQ line) −1.0, flips 0/9. Not a hero.
- *Annual solo* ("cheapest way to get a full year"): choice "Get Pro Annual" (el:70, the shopper's click), gate 10/10, valid_mass 1.00, lead 12.6 nats over a changelog "Top" link. 83 of 652 tested; only the button's own text is above noise (−3.9). No context item above noise; largest edit −0.9 nats, no flips.
- Reading: on this page the 32B picks the right plan by a wide margin and no single line carries it; there is no hesitation to explain. Runtime 24 and 29 min (pipeline), ~7-9M query tokens each, ~5.5k tokens/s: the shuffle gate also moves sibling sections, so in most shuffles the pricing block sits early in the prompt and each removal recomputes most of the page.

**Second hero (Dec 12): DesignForge Pro, team seats.** Files: `brain/results/designforge_team_seats_32b/` (`hero.json` indexes them).
- **Task** (`bench/tasks/whop_checkout_v2.json`, `designforge-pro/team-seats-year`): "My team of three needs DesignForge Pro with team seats for a full year…". Right answer: Pro Annual, $199/yr, which includes 3 team seats. That fact is only inside each card's collapsed "See all features" list.
- **Claude** (browser, live page): wrong in 15/15 runs. All picked Team at $499. Every run expanded only Team's features first. Over MCP it was 3/3 correct.
- **Open model (Qwen2.5-32B)**: also picks Team (p ≈ 1.0). Gate **10/10**. New option `--contrast el:7` measures the map against the right answer instead of the runner-up. Removing "Team" moves the margin −6.8 nats and "Best Value" −4.0, but neither alone changes the pick (1/10 each).
- **Pre-registered edit** (`edits.json`): show "Includes 3 team seats." in the summary line of both Pro cards. It moved the pick to Pro Annual in **7/10** shuffles (Δ −21.6 nats). That is **below the 8/10 flip bar**, and every surface says so. The matched control ("Figma, SVG and PNG files.", same spot) gave 0/10 (Δ −0.05).
- **Claude rerun on static copies** (`bench/results/transfer-designforge-team-seats-v2.md`), wrong-plan counts:

  | | original | fix | control |
  |---|---|---|---|
  | Planned batch 1 | 8/15 | 0/15 | 5/15 |
  | All three batches | 19/45 | 0/45 | 15/45 |

  Fisher test, fix vs original: p = 0.002 for batch 1 and 3.4e-7 pooled. Control vs original: p = 0.46 and 0.51.
- **Caveats** (adversarial review, Codex, Dec 12):
  - The open-model result is below its own bar.
  - Control ≈ original is "not significantly different", not shown equivalent.
  - Batches 2–3 were added after seeing batch 1.
  - The copies are less error-prone than the live page (42% vs 15/15), and the fix was not tested live.
  - The fix states the exact fact this prompt asks about. One task and one page say nothing general.
- `bench/findings.brain_findings` reports a below-bar hero only when a Claude rerun shows the fix lowered the wrong rate, and its text gives the count and the bar.

Still to do: real Whop pages beyond DesignForge, and the app integration (§11 step 7).

## 13. Open questions
1. Approve this spec as the replacement for the playbook's method (Krish + Arnav, on issue #1).
2. Who owns the benchmark runner?
3. A GPU for the 7B run: which provider, and what budget?
4. Arnav: may the brain add a cool-palette function next to `heatmap.py`, or should it live in `brain/`?
