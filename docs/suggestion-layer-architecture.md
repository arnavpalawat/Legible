# Suggestion Layer: Architecture Briefing

**Audience:** Arnav (human pipeline owner)
**Date:** 2026-12-12
**Canonical spec:** `docs/suggestions.md` (this document explains how it works; that one defines the contract)

---

## 1. Purpose

The suggestion layer is the **only shared code** between the human and agent pipelines. Each side runs its own analysis and emits `Finding` objects — one problem, at one spot on the page. The suggestion layer:

1. Takes findings from both sides
2. Merges findings about the **same spot** and **same issue type** into one `Suggestion`
3. Tags each suggestion with who it affects: `human`, `agent`, or both
4. Keeps each side's evidence **separate** under `why`, so the UI always shows what came from people-models vs. agent behavior

Neither side reads the other side's raw data. The merge is spatial + semantic, not code-coupled.

---

## 2. Data Flow

```
HUMAN PIPELINE (6 layers)                    AGENT PIPELINE
═══════════════════════                      ══════════════
Layer 1: Capture (Playwright)                WhopBench runs (Claude via CLI)
Layer 2: Gaze (Foveacast ONNX)                 ↓
Layer 3: Brain (TRIBE v2 + HCP-MMP1)        bench/grader.py → graded RunResults
Layer 4: Scroll analysis                        ↓
Layer 5: Compile (behavior profiles)         bench/findings.py
Layer 6: scan_result.json                      bench_findings() → wrong_plan, lost,
     ↓                                           access, friction
human/findings.py                            brain/
  findings_from_pipeline()                     brain_findings() → hero edit findings
  5 detection modules → UxDetections              ↓
  detections_to_findings()                        ↓
     ↓                                            ↓
  Finding[]                                   Finding[]
     └───────────────┬────────────────────────┘
              suggest/merge.py
              merge() → ranked Suggestion[]
                    ↓
              suggest/build.py (CLI orchestrator)
                    ↓
              suggestions.json  (SuggestionReport)
                    ↓
              ui/report_lib.py → Streamlit dashboard
```

---

## 3. Schema Reference

All types defined in `suggest/schema.py`.

### Finding (what each side emits)

| Field | Type | Description |
|-------|------|-------------|
| `finding_id` | `str` | Stable, side-prefixed. e.g. `human:foveacast.banner_blindness:3`, `agent:wrong_plan:glowup/cheapest:browser:sonnet` |
| `side` | `"human"` or `"agent"` | Which pipeline produced it |
| `issue` | `IssueType` | One of 9 shared issue types (see §4) |
| `title` | `str` | Short headline in the side's own words |
| `detail` | `str` | What was seen, 1-2 sentences |
| `severity` | `"critical"`, `"warning"`, `"info"` | |
| `claim` | `Claim` | How evidence was produced (see below) |
| `source` | `str` | Producer: `foveacast`, `tribe`, `d1_rule`, `bench`, `brain`, etc. |
| `anchor` | `Anchor` | Where on the page (see below) |
| `evidence` | `dict` | Side-specific numbers for drill-down |
| `summary` | `str` | One line the UI shows as this side's evidence |
| `fix` | `str` | A concrete visible page change, if the side has one |
| `confidence` | `float` | 0-1 |

### Claim types (project-context §7)

| Claim | Meaning | Used by |
|-------|---------|---------|
| `prediction` | A model's prediction about people (gaze, brain response). **Not** eye-tracking or mind-reading. | Foveacast, TRIBE |
| `heuristic` | A rule checked the page's structure (counts, positions). No model of people or agents. | D1 rules |
| `behavior` | What an agent actually did in benchmark runs. Holds for any model, Claude included. | WhopBench |
| `intervention` | We changed the page and measured the change. The brain side is **Qwen only**. | Agent-brain hero edits |

### Anchor (where on the page)

| Field | Type | Description |
|-------|------|-------------|
| `page_url` | `str` | The page URL |
| `bbox` | `(x, y, w, h)` or `None` | CSS pixels from top-left of full page. `None` = page-level |
| `section_name` | `str` | Human-readable section name, if applicable |
| `element_text` | `str` | Visible text of the element, if the finding is about one element |

### Suggestion (what the merge outputs)

| Field | Type | Description |
|-------|------|-------------|
| `suggestion_id` | `str` | `s<idx>:<issue_type>` |
| `issue` | `str` | Shared issue type |
| `title` | `str` | Neutral headline when both sides agree; else strongest finding's title |
| `fix` | `str` | The ONE visible page change to make |
| `affects` | `list[Side]` | `["human"]`, `["agent"]`, or `["human", "agent"]` |
| `severity` | `Severity` | Highest severity of joined findings |
| `priority` | `int` | 0-100 ranking (see §6) |
| `anchor` | `Anchor` | Most specific anchor from the group |
| `why` | `dict[str, list[str]]` | Evidence summaries **kept separate by side**: `{"human": [...], "agent": [...]}` |
| `finding_ids` | `list[str]` | Input finding IDs that were merged |
| `verified` | `Verification` or `None` | Before/after check if the fix was tested |

### Verification

| Field | Type | Description |
|-------|------|-------------|
| `metric` | `str` | e.g. "wrong-plan rate, Claude Sonnet 5.5, browser" |
| `before` | `float` | Rate on original page |
| `after` | `float` | Rate with the fix applied |
| `control` | `float` or `None` | Rate with a same-size control edit |
| `n` | `int` | Runs per variant |

### SuggestionReport (page-level wrapper)

| Field | Type | Description |
|-------|------|-------------|
| `schema_version` | `str` | Currently `"1.0"` |
| `page_url` | `str` | |
| `generated_at` | `str` | ISO 8601 timestamp |
| `suggestions` | `list[Suggestion]` | Ranked list |
| `findings` | `list[Finding]` | Every input finding, for drill-down |

---

## 4. Shared Issue Types

9 types defined in `suggest/schema.py`. Both sides map their own detections onto these; merging only joins findings of the same type.

| Issue | Neutral headline | Default fix | Human detections (ISSUE_OF) | Agent signals |
|-------|-----------------|-------------|---------------------------|---------------|
| `cta_unclear` | The next step isn't clear | Label each action with what it does and what it's for | `foveacast.delayed_cta_discovery`, `foveacast.competing_focal_points`, `foveacast.microcopy_blindness`, `tribe.post_cta_hesitation`, `tribe.decision_conflict` | wrong_plan when labels are identical (browser) |
| `plans_hard_to_compare` | Plans are hard to tell apart | Put the deciding difference at the top of each plan | `d1_rule.pricing_confusion`, `d1_rule.choice_overload`, `d1_rule.product_variant_confusion`, `d1_rule.cross_sell_overload`, `tribe.cognitive_overload_spike`, `tribe.anchoring_failure` | wrong_plan otherwise |
| `price_unclear` | The price isn't clear | Show the full price and billing period next to the buy button | `foveacast.price_cta_path_fragmentation`, `tribe.price_pain` | (manual, billing-period mix-up) |
| `key_info_hidden` | Key information is easy to miss | Move the fact people need near the choice | `cross_model.info_present_but_invisible`, `tribe_cross.info_invisible_brain_confirmed`, `foveacast.banner_blindness`, `foveacast.scroll_decay`, `foveacast.mobile_fold_misallocation`, `d1_rule.orphaned_product_context` | lost / gave_up / timeout |
| `trust_missing` | Trust signals are missing near the decision | Put reviews, guarantees or refund terms next to the buy button | `foveacast.trust_signal_invisibility`, `foveacast.social_proof_burial`, `d1_rule.missing_trust_near_cta`, `tribe.trust_deficit` | — |
| `checkout_friction` | Too many steps to check out | Cut the steps between choosing a plan and the checkout link | `d1_rule.checkout_friction`, `foveacast.navigation_trap` | successful runs at ≥2× shortest path |
| `attention_hierarchy` | Attention goes to the wrong place | Make the main choice and action the most prominent things | `foveacast.fz_pattern_violation`, `foveacast.hero_image_dominance`, `tribe.attention_exhaustion`, `tribe.visual_expectation_violation`, `cross_model.dark_pattern_impact`, `tribe_cross.dark_pattern_brain_impact`, `tribe.fake_urgency` | brain "remove a line" edit |
| `agent_access` | AI shoppers can't reach the store | Connect a store MCP | — | not_exposed / tool_error |
| `other` | Issue | (none) | Everything unmapped | — |

---

## 5. Merge Algorithm

Implemented in `suggest/merge.py::merge()`.

### Step 1: Group by page + issue

Findings are grouped by `(page_key(url), issue)`. URL normalization ignores scheme, `www`, trailing slash, query, and fragment; keeps non-standard ports.

### Step 2: Separate located vs. loose

Within each group:
- **Located**: has a bbox or element_text
- **Loose**: page-level (no bbox, no element text)

### Step 3: Union-find on located findings

Two located findings are in the same cluster if:
- **Same text**: normalized `element_text` matches (case-insensitive, whitespace-collapsed)
- **Overlapping boxes**: IoU ≥ 0.2

### Step 4: Containment join

After the overlap pass, groups are further merged by containment (one box's center inside the other), but **only** when each group has exactly one containment neighbor and that neighbor only has this group. This prevents one large section from bridging two separate buttons.

### Step 5: Loose findings

- If there is exactly **one** located group for this page+issue: loose findings join it
- If there are **multiple** located groups: loose findings form their own separate suggestion

### Step 6: Build suggestions

Per group → one `Suggestion`:
- **Title**: neutral headline (from `ISSUE_TEXT`) when both sides are present, else the strongest finding's title
- **Fix**: from the strongest finding that has one. Strength: `intervention` > `behavior` > `prediction` > `heuristic`, then severity, then confidence. Fallback: default fix for the issue type.
- **Anchor**: most specific — element text wins, then smallest bbox
- **Why**: each side's summaries kept separate

### Step 7: Rank

Suggestions sorted by `(-priority, suggestion_id)`.

---

## 6. Priority Scoring

```
priority = 20 × max_severity               (info=20, warning=40, critical=60)
         + 20 if both sides agree           (human AND agent findings)
         + 10 if any measured evidence      (claim = behavior or intervention)
         + min(10, 2 × (finding_count - 1)) (up to +10 for corroboration)
         + 10 if verified fix worked        (after < before AND control < half as much improvement)

cap at 100
```

Severity values: critical=3, warning=2, info=1.

Verification bonus requires: `verified.after < verified.before` AND `verified.before - verified.control < (verified.before - verified.after) / 2`.

---

## 7. UI Rendering Path

`ui/report_lib.py` consumes `SuggestionReport`:

1. **`load_page()`** — reads `suggestions.json` + `scan_result.json` + `agent_scan_result.json` + screenshot
2. **`clean_report()`** — gates TRIBE findings on `tribe_real`; drops `LOW_SIGNAL` detections; removes suggestions whose finding IDs are missing; rewords TRIBE titles as predicted regional activity
3. **`sorted_suggestions()`** — sorts by `(-priority, severity)`
4. **`evidence_by_side()`** — formats each finding's summary prefixed with its claim wording (e.g. "Predicted: ...", "Observed in 10 runs: ...")
5. **`draw_boxes()`** — renders section/click/brain-effect overlays on the screenshot image
6. **`verified_line()`** — formats before/after/control stats as human-readable text

The UI distinguishes three badge types by `affects`: "Both" (violet), "Humans" (blue), "AI shoppers" (green).

---

## 8. Entry Points

| Entry point | What it does | File |
|-------------|--------------|------|
| `python -m suggest.build --page URL --human-findings F --bench-dir D --out O` | Full CLI build: load both sides, merge, write JSON | `suggest/build.py` |
| `suggest.merge.build_report(page_url, human_findings, agent_findings)` | Programmatic API: takes two Finding lists, returns SuggestionReport | `suggest/merge.py:199` |
| `suggest.merge.merge(findings)` | Core merge: takes a flat list of Findings, returns ranked Suggestions | `suggest/merge.py:189` |
| `human.findings.findings_from_pipeline(url, sections, elements, ...)` | Human adapter: runs all 5 detection modules → Findings | `human/findings.py:232` |
| `human.findings.detections_to_findings(detections, url, sections)` | Human adapter: maps UxDetections → Findings with TRIBE/LOW_SIGNAL filtering | `human/findings.py:206` |
| `bench.findings.bench_findings(runs, tasks)` | Agent adapter: graded runs → behavior Findings | `bench/findings.py:56` |
| `bench.findings.brain_findings(result, snapshot)` | Agent adapter: brain hero edit → intervention Finding | `bench/findings.py:150` |

---

## Key Files

| File | Role |
|------|------|
| `suggest/schema.py` | Data contracts (Finding, Suggestion, SuggestionReport, Anchor, Verification) |
| `suggest/merge.py` | Merge logic, priority scoring, spatial grouping |
| `suggest/build.py` | CLI orchestrator |
| `human/findings.py` | Human adapter (ISSUE_OF mapping, claim mapping, TRIBE wording/filtering) |
| `bench/findings.py` | Agent adapter (bench_findings, brain_findings) |
| `ui/report_lib.py` | Dashboard consumption (clean, sort, draw, format) |
| `docs/suggestions.md` | Canonical contract spec |
