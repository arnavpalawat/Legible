# One suggestion layer (human + agent)

**Status:** v1.1 (Dec 12). Both sides are wired in: `human/findings.py` (human) and `bench/findings.py` (agent). `python -m suggest.build` writes `suggestions.json` for a page. See also: `docs/suggestion-layer-architecture.md` (architecture briefing).

## The idea

Each side finds problems with its own data and its own code. The only shared code is `suggest/`, which:

1. takes **findings** from both sides,
2. merges findings about the **same spot on the page** and the **same issue** into **one suggestion**,
3. tags each suggestion with who it affects: `human`, `agent` or both,
4. keeps each side's evidence separate under `why`, so the UI can always show what came from people-models and what came from agents.

```
human pipeline (Foveacast, TRIBE, D1)  -> human adapter (human/, Arnav) -> Finding[] --+
                                                                                       +-> suggest.merge -> Suggestion[] -> UI
agent pipeline (WhopBench, brain)      -> bench/findings.py (Krish)     -> Finding[] --+
```

`human/suggest/` (currently empty) and the separate recommendation lists go away. The UI reads one `SuggestionReport` per page.

## Finding (what each side emits)

Defined in `suggest/schema.py`.

| field | meaning |
|---|---|
| `finding_id` | stable, side-prefixed, e.g. `human:foveacast.banner_blindness:3` |
| `side` | `human` or `agent` |
| `issue` | one of the shared issue types below; merging only joins the same type |
| `title`, `detail` | the side's own words |
| `severity` | `critical`, `warning` or `info` |
| `claim` | `heuristic` (a D1 rule checked the page's structure), `prediction` (Foveacast/TRIBE, a model of people), `behavior` (what an agent did), or `intervention` (we changed the page and measured) |
| `source` | `foveacast`, `tribe`, `d1_rule`, `scroll`, `bench`, `brain`, ... |
| `anchor` | `page_url`, plus optional `bbox` [x, y, width, height] in **page CSS px**, `section_name`, `element_text` |
| `summary` | the one line the UI shows as this side's evidence |
| `fix` | this side's concrete fix, if it has one (must be visible to human visitors) |
| `evidence` | side-specific numbers for drill-down; `evidence.verification` = a before/after rerun |
| `confidence` | 0-1 |

## Shared issue types

| issue | human detections that map to it | agent signals that map to it |
|---|---|---|
| `cta_unclear` | foveacast.delayed_cta_discovery, foveacast.competing_focal_points, foveacast.microcopy_blindness, tribe.post_cta_hesitation, tribe.decision_conflict, **tribe_cross.looks_good_doesnt_convert** | wrong plan after clicking a label shared by several plans; brain relabel edit |
| `plans_hard_to_compare` | d1_rule.pricing_confusion, d1_rule.choice_overload, d1_rule.product_variant_confusion, d1_rule.cross_sell_overload, tribe.cognitive_overload_spike, tribe.anchoring_failure, **scroll.back_scroll**, **tribe.weak_cognitive_overload** | wrong plan otherwise (browser or MCP) |
| `price_unclear` | foveacast.price_cta_path_fragmentation, tribe.price_pain | (set by hand when the wrong plan was a billing-period mix-up) |
| `key_info_hidden` | cross_model.info_present_but_invisible, tribe_cross.info_invisible_brain_confirmed, foveacast.banner_blindness, foveacast.scroll_decay, foveacast.mobile_fold_misallocation, d1_rule.orphaned_product_context, **tribe.auto_scroll**, **tribe_cross.optimal_page_length**, **cross_model.optimal_page_length**, **scroll.fast_skip**, **tribe.weak_disengaged** | lost / gave up / timed out; brain "surface a fact" edit |
| `trust_missing` | foveacast.trust_signal_invisibility, foveacast.social_proof_burial, d1_rule.missing_trust_near_cta, tribe.trust_deficit, **tribe.reward_decay**, **tribe.reward_anticipation_failure**, **scroll.prolonged_pause**, **tribe.weak_deliberation_no_value** | — |
| `checkout_friction` | d1_rule.checkout_friction, foveacast.navigation_trap, **d1_rule.accessibility_violations** | successful runs at 2x or more the shortest path |
| `attention_hierarchy` | foveacast.fz_pattern_violation, foveacast.hero_image_dominance, tribe.attention_exhaustion, tribe.visual_expectation_violation, cross_model.dark_pattern_impact, tribe_cross.dark_pattern_brain_impact, tribe.fake_urgency, **d1_rule.layout_shift_risk**, **tribe.weak_all_low**, **tribe.weak_focus_drift**, **tribe.weak_shallow_processing** | brain "remove a line" edit (a line pulls the choice away) |
| `agent_access` | — | store tools missing or erroring |
| `other` | tribe.emotional_flatline, tribe.dmn_intrusion, tribe.audio_visual_conflict, tribe.section_transition_disorientation (genuinely ambiguous — left unmapped) | — |

The human mapping lives in `human/findings.py` (`ISSUE_OF`, 49 entries). TRIBE-based detections are dropped when TRIBE ran on synthetic data. New entries added Dec 12 are **bolded** above.

## Merge rules (`suggest/merge.py`)

Two findings join when they're on the same page (scheme, `www`, trailing slash and query ignored; ports kept), have the same `issue`, and point at the same spot:
- the same `element_text`, or
- boxes overlapping (IoU at least 0.2), or
- one box's center inside the other (a button inside a section). This joins two groups only when each is the other's only such neighbour, so one section can't bridge two different buttons into one suggestion.

A page-level finding (no box, no element) joins the single located group of its issue on that page; if there are several, it stays its own suggestion.

Per suggestion:
- **title:** a neutral headline when both sides hit it, else the strongest finding's title.
- **fix:** from the strongest finding that has one. Strength is `intervention` > `behavior` > `prediction`, then severity. Otherwise a default for the issue.
- **anchor:** the most specific one (element text, then the smallest box).
- **priority (0-100):**
  - 20 × max severity
  - +20 if both sides hit it
  - +10 if any evidence is measured (behavior or intervention)
  - up to +10 for more findings
  - +10 if a before/after check shows the fix worked and a control edit was also run and did less than half as well
- **TRIBE predictions (source `tribe` / `tribe_cross`) are hypotheses, not recommendations.** The reward composite is rated weak and nothing yet shows higher predicted activity means a page sells more (`docs/research/00-why-saliency-and-tribe-work.md` §6). So:
  - in a group that also has gaze, page-structure or agent findings, title, fix, sides, severity and priority come from those; the TRIBE findings stay in `why`;
  - a group of TRIBE findings only gets `to_test: true`, a fix prefixed `To test: `, severity `info`, priority at most 10, and sorts after every other suggestion.

## SuggestionReport (what the UI reads)

```json
{
  "schema_version": "1.0",
  "page_url": "https://glowup-fitness.whop.site/",
  "generated_at": "2026-12-12T06:30:00+00:00",
  "suggestions": [{
    "suggestion_id": "s0:cta_unclear",
    "issue": "cta_unclear",
    "title": "The next step isn't clear",
    "fix": "relabel 'Buy Now' to 'Buy Starter'",
    "affects": ["human", "agent"],
    "severity": "critical",
    "priority": 100,
    "anchor": {"page_url": "...", "bbox": [400, 150, 300, 40], "section_name": "", "element_text": "Buy Now"},
    "why": {
      "human": ["Predicted gaze splits between four identical buttons"],
      "agent": ["Claude (sonnet) via the browser picked the wrong plan in 6 of 10 runs",
                "Open model (Qwen2.5-32B): this edit changed its pick in 9 of 10 page orders; a same-size control edit didn't"]
    },
    "finding_ids": ["..."],
    "verified": {"metric": "wrong-plan rate", "before": 0.6, "after": 0.1, "control": 0.6, "n": 10}
  }],
  "findings": ["every input finding, for drill-down"]
}
```

## Wording rules for the UI (project-context §7)

- `prediction` evidence is a model's prediction about people. Never call it eye-tracking or mind reading.
- `heuristic` evidence is a rule about the page's structure, not a measurement of people.
- `behavior` is what an agent did in runs. That holds for any model, Claude included.
- `intervention` from the brain is about the **open model** (Qwen). Claude claims come only from behavior or reruns.

## Competitor intelligence (`human/competitor.py`)

When competitor store IDs are provided, the system fetches their catalogs via the Whop API and compares pricing, trials, reviews, member counts, and plan complexity against the target store. All findings are `side="human"`, `claim="heuristic"`, `source="competitor"` with page-level anchors.

| Rule | Issue Type | Trigger |
|---|---|---|
| **Price positioning** | `price_unclear` | Target's lowest price > competitor median by >30% |
| **Trial gap** | `checkout_friction` | Competitors offer trials, target doesn't |
| **Social proof gap** | `trust_missing` | Target's total reviews < 50% of competitor median |
| **Member count gap** | `trust_missing` | Target's total members < 50% of competitor median |
| **Choice overload** | `plans_hard_to_compare` | Target has 2x+ more plans than competitor median |

Each finding includes competitor-level evidence (`target_value`, `competitor_median`, per-competitor breakdown) so the UI can show specifics like "3 of 4 competitors offer free trials; this store does not."

Usage: add `--competitor-id <route>` (repeatable) to `suggest.build`:

```bash
python -m suggest.build --page https://codementor-elite.whop.site/ \
  --human scan_result.json \
  --competitor-id glowup-fitness --competitor-id cryptovault-signals \
  --out suggestions.json
```

Requires `WHOP_API_KEY` for live fetches. Without it, competitor findings are silently skipped.

## One command

```bash
python -m suggest.build --page https://glowup-fitness.whop.site/ \
  --human-findings human_findings.json --bench-dir test_output/bench/<run> \
  [--brain result.json --brain-snapshot snapshot.json --expected-choice B --verification v.json] \
  --out suggestions.json
```

## Who does what

- **Agent side (Krish):**
  - `bench/findings.py`: `bench_findings(runs, tasks)` and `brain_findings(result, snapshot, verification=...)`.
  - `suggest/` itself.
- **Human side (Arnav):**
  - `human/findings.py` (`findings_from_pipeline`, `detections_to_findings`). Owns the ISSUE_OF mapping.
  - 7 detection modules: `foveacast_rules`, `d1_rules`, `cross_model`, `tribe_rules`, `tribe_cross_model`, `scroll_rules`, `weak_moment_rules`.
  - `scan_result.json` now includes per-section `fix_hints` (from behavior profile); the CLI build path (`suggest/build.py`) reads them and backfills findings that lack a fix.
  - Still to do: remove `human/suggest/` (empty) and any old recommendation list from the UI.
