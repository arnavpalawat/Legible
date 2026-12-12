# Data Compilation Workflow

> **Purpose:** Defines how raw data from all sources — human behavior profiles, agent swarm runs, agent brain analysis, and store data — flows through compilation stages into the final report artifacts that the dashboard renders. This is the "glue" between all other workflows and the UI.
>
> **Owner:** The compilation agent runs after the human benchmarking, swarm orchestrator, and brain workflows complete.
>
> **Prerequisite reads:** `docs/project-context.md` §5–6, `docs/workflows/human-benchmarking.md`, `docs/workflows/swarm-orchestration.md`, `docs/workflows/agent-brain.md`.

---

## 1. Input Sources

| Source | Data | Workflow |
|--------|------|----------|
| **Whop API** | Funnel steps, cancellation reasons, cohort retention, product catalog, plan details, reviews | Shared data layer (project-context §3.1) |
| **Foveacast** | Per-section saliency heatmaps (1s/3s/7s), CTA visibility scores, appeal score | Human benchmarking Phase 2 |
| **TRIBE v2 + HCP-MMP1** | 4 composite timeseries (attention/engagement/reward/decision), weak moments with diagnoses, brain surface renders | Human benchmarking Phase 3 |
| **Scroll analysis** | Per-section dwell, speed, pauses, revisits | Human benchmarking Phase 4 |
| **Behavior profiles** | Unified per-section profiles with gaze + brain + scroll + diagnosis + fix hints | Human benchmarking Phase 5 |
| **String captures** | Screenshots, DOM snapshots, accessibility trees, element bounding boxes, journey videos | Human benchmarking Phase 1 |
| **Swarm run logs** | Per-step logs (URL, action, reasoning, tokens, screenshots), final results, grades | Swarm orchestration §4 |
| **Brain analysis** | Attribution scores/heatmaps, hesitation data, removal test results, brain summaries | Agent brain workflow §5 |
| **Fix loop** | Proposed edits, before/after scores | Fix loop (project-context §3.7) |

---

## 2. Compilation Stages

```
Stage 0: Raw Collection
    ↓
Stage 1: Per-Signal Metrics
    ├── 1a: Human behavior (per-section profiles)
    └── 1b: Agent behavior (per-run metrics)
    ↓
Stage 2: Aggregation
    ├── 2a: Page-level human scores
    └── 2b: Per-cell agent aggregates
    ↓
Stage 3: Cross-Cutting Analysis
    ├── 3a: Agent funnel
    ├── 3b: Click heatmaps vs saliency heatmaps
    ├── 3c: Failure analysis
    ├── 3d: MCP advantage
    ├── 3e: Human↔Agent behavior comparison
    └── 3f: Unified behavior matrix
    ↓
Stage 4: Report Artifacts
    ↓
Stage 5: Storage & Dashboard Delivery
```

### Stage 0 — Raw Collection

**Checklist:**
- [ ] Whop funnel data fetched and cached
- [ ] Cancellation reasons fetched and cached
- [ ] All section behavior profiles from human benchmarking
- [ ] Foveacast heatmaps in Blob storage
- [ ] TRIBE composite timeseries saved
- [ ] Brain surface renders in Blob storage
- [ ] All swarm run logs uploaded
- [ ] Brain analysis outputs uploaded (selected runs)
- [ ] All screenshots and videos in Blob storage

### Stage 1a — Human Behavior Metrics

Already produced by the human benchmarking workflow (Phase 5). Per-section profiles include:

```json
{
  "section_idx": 2,
  "section_name": "Pricing Block",
  "gaze": {
    "saliency_1s": 0.23,
    "saliency_3s": 0.34,
    "saliency_7s": 0.61,
    "cta_saliency_1s": 0.12,
    "gaze_hits_cta_1s": false,
    "gaze_hits_cta_3s": false,
    "gaze_hits_cta_7s": true,
    "time_to_notice_cta": "7s"
  },
  "brain": {
    "attention_mean_z": -0.42,
    "engagement_mean_z": 0.31,
    "reward_mean_z": -0.89,
    "decision_mean_z": 1.65,
    "weak_moments": [{"start_sec": 12, "end_sec": 15, "diagnosis": "..."}]
  },
  "scroll": {
    "dwell_sec": 4.2,
    "paused": true,
    "revisited": false,
    "signals": ["slow_reading", "paused"]
  },
  "composite_scores": {
    "gaze_score": 35,
    "brain_score": 42,
    "scroll_score": 68,
    "overall_score": 45,
    "is_weak": true
  },
  "diagnosis": "...",
  "fix_hints": ["..."]
}
```

No additional computation needed — the human benchmarking workflow delivers these ready-made.

### Stage 1b — Agent Behavior Metrics (per-run)

For each `bench_run`:

```json
{
  "run_id": "run_abc123",
  "task_id": "task_001",
  "model": "claude-sonnet",
  "channel": "mcp",
  "persona": "budget_student",
  "success": true,
  "grade": "correct",
  "total_steps": 4,
  "total_tokens": 8200,
  "total_wall_ms": 3400,
  "total_cost_usd": 0.012,
  "shortest_known_path": 3,
  "efficiency": 0.75,
  "first_wrong_step": null,
  "failure_type": null,
  "has_brain_analysis": false,
  "sections_visited": ["landing", "products", "plans", "checkout"],
  "sections_where_stuck": [],
  "back_navigations": 0
}
```

### Stage 2a — Page-Level Human Scores

Aggregate section profiles into page-level scores:

```json
{
  "url": "https://whop.com/store/",
  "appeal_score": 62,
  "flow_score": 48,
  "human_score": 55,
  "n_sections": 7,
  "n_weak_sections": 3,
  "gaze_summary": {
    "cta_visible_at_1s": 3,
    "cta_visible_at_3s": 5,
    "cta_visible_at_7s": 6,
    "cta_never_visible": 1,
    "avg_saliency_focus": 0.62
  },
  "brain_summary": {
    "mean_attention": 58,
    "mean_engagement": 51,
    "mean_reward": 34,
    "mean_decision": 67,
    "total_weak_moments": 4,
    "dominant_weakness": "low_reward"
  },
  "scroll_summary": {
    "total_dwell_sec": 28.5,
    "sections_paused_at": 4,
    "sections_revisited": 1,
    "sections_skimmed": 2
  },
  "worst_section": "Pricing Block",
  "best_section": "Hero"
}
```

### Stage 2b — Agent Per-Cell Aggregates

Group runs by `(task_type, model, channel)`:

```json
{
  "task_type": "cheapest_plan",
  "model": "claude-sonnet",
  "channel": "mcp",
  "n_runs": 10,
  "success_rate": 0.90,
  "median_steps": 3.5,
  "p25_steps": 3,
  "p75_steps": 5,
  "median_tokens": 7800,
  "median_wall_ms": 3200,
  "median_cost_usd": 0.011,
  "median_efficiency": 0.86,
  "failure_types": {
    "missed_element": 1,
    "wrong_plan": 0,
    "loop": 0
  }
}
```

Also compute model-level and channel-level aggregates.

---

### Stage 3 — Cross-Cutting Analysis

#### 3a — Agent Funnel

1. Extract URL sequences from all browser runs.
2. Normalize to page types: `landing`, `products`, `plans`, `plan_detail`, `checkout`, `faq`, `reviews`, `other`.
3. Count transitions.
4. Merge with Whop's human funnel data.
5. Output: `agent_funnel.json` (node/link format for Sankey).

#### 3b — Click Heatmaps vs Saliency Heatmaps

**This is the signature comparison.** For each page section:

1. **Agent click heatmap:** Collect all `target_element.bbox` from click actions across all browser runs. Aggregate heat values per bounding box. Render with **cool palette** (blues/cyans).
2. **Human saliency heatmap:** Take the Foveacast 3s heatmap for the same section. Render with **warm palette** (reds/oranges).
3. **Side-by-side output:** Two PNGs at the same scale, same section crop, different palettes.

```json
{
  "page_type": "plans",
  "section_idx": 2,
  "human_heatmap_ref": "blob://scan-42/saliency/section_2_3s_warm.png",
  "agent_heatmap_ref": "blob://scan-42/clicks/section_2_cool.png",
  "overlap_score": 0.42,
  "divergence_note": "Humans look at testimonial image; agents click pricing toggle"
}
```

**Overlap score:** cosine similarity between normalized heatmaps. Low overlap = humans and agents see the page differently.

#### 3c — Failure Analysis

1. Collect failure-type labels from Stage 1b.
2. Count by type, model, channel.
3. Cross-reference with human behavior: do agent failure points coincide with human weak sections?
4. Output: `failure_analysis.json` with enriched failure records.

#### 3d — MCP Advantage

```
mcp_advantage_turns = median_steps_browser / median_steps_mcp
mcp_advantage_success = success_rate_mcp - success_rate_browser
```

This is the headline number for the pitch.

#### 3e — Human↔Agent Behavior Comparison

For each section with both human and agent data, build a comparison record:

```json
{
  "section_name": "Pricing Block",
  "human": {
    "gaze_score": 35,
    "brain_score": 42,
    "scroll_score": 68,
    "overall": 45,
    "is_weak": true,
    "diagnosis": "Eye misses CTA. Brain deliberating but low reward.",
    "dominant_signal": "gaze_miss + low_reward"
  },
  "agent": {
    "success_rate": 0.60,
    "median_steps": 12,
    "hesitation": "high",
    "attribution_top_element": "pricing_toggle",
    "failure_type": "missed_annual_toggle",
    "dominant_signal": "high_hesitation + wrong_element"
  },
  "both_struggle": true,
  "fix_priority": "critical",
  "combined_diagnosis": "Both humans and agents struggle at the pricing block. Humans miss the CTA (low saliency) and don't feel value (low reward). Agents hesitate and fixate on the wrong element (pricing toggle instead of plan selector). Root cause: cluttered layout with competing visual elements.",
  "fix_hints": [
    "Simplify pricing layout — reduce competing elements",
    "Increase CTA visual weight",
    "Make plan comparison more scannable (table format)",
    "Add explicit value framing near the CTA"
  ]
}
```

**Priority levels:**
- `critical`: both humans and agents struggle
- `high`: one struggles, the other shows warning signs
- `medium`: one struggles, the other is fine
- `low`: minor issues in one signal only

#### 3f — Unified Behavior Matrix

The master summary table across all sections:

| Section | Gaze | Brain | Scroll | Human Overall | Agent Success | Agent Steps | Both Struggle? | Priority |
|---------|------|-------|--------|--------------|--------------|-------------|----------------|----------|
| Hero | 82 | 71 | 60 | 72 | 95% | 2.1 | No | low |
| Products | 55 | 58 | 55 | 56 | 78% | 5.3 | No | medium |
| **Pricing** | **35** | **42** | 68 | **45** | **60%** | **12.1** | **Yes** | **critical** |
| FAQ | 48 | 52 | 40 | 47 | 70% | 7.2 | No | medium |
| CTA | 71 | 65 | 72 | 69 | 88% | 3.0 | No | low |

---

### Stage 4 — Report Artifacts

| Artifact | Format | Dashboard Screen |
|----------|--------|-----------------|
| Human + Agent headline scores (0–100) | JSON | Screen 1: Overview |
| Whop funnel with biggest drop | JSON | Screen 1: Overview |
| Top cancellation reasons | JSON | Screen 1: Overview |
| **Saliency heatmaps per section (1s/3s/7s)** | PNG + JSON | Screen 2: Human View |
| **Brain composite timeseries (4 lines)** | JSON | Screen 2: Human View |
| **Brain surface renders** | PNG | Screen 2: Human View |
| **Section behavior profiles** | JSON | Screen 2: Human View |
| **Weak moments with diagnoses** | JSON | Screen 2: Human View |
| Scroll behavior timeline | JSON | Screen 2: Human View |
| Benchmark table (task × model × channel) | JSON | Screen 3: Agent View |
| Agent funnel Sankey | JSON | Screen 3: Agent View |
| Agent click heatmaps per page | PNG + JSON | Screen 3: Agent View |
| Failure type counts | JSON | Screen 3: Agent View |
| Run replay data (step list) | JSON | Screen 3: Agent View |
| Attribution heatmaps (Qwen brain) | PNG | Screen 3: Agent View (replay) |
| Hesitation timeline | JSON | Screen 3: Agent View (replay) |
| **Side-by-side: saliency (warm) + agent clicks (cool)** | PNG pair | Screen 4: Side by Side |
| **Human↔Agent comparison records** | JSON | Screen 4: Side by Side |
| **Unified behavior matrix** | JSON | Screen 4: Side by Side |
| Fix suggestions with priority and diagnosis | JSON | Screen 5: Fix |
| Before/after score deltas (all signals) | JSON | Screen 5: Fix |
| MCP server info + analytics | JSON | Screen 6: Agent-Ready |

### Stage 5 — Storage & Dashboard Delivery

| Artifact | Storage target |
|----------|---------------|
| Human scores (appeal, flow, overall) | `scan.human_score` (computed) |
| Agent score | `scan.agent_score` (computed) |
| Section behavior profiles | `human_score.behavior_profiles` → JSON column |
| Saliency heatmaps | `human_score.saliency_blob` → Blob (multiple per section: 1s/3s/7s) |
| Brain composite timeseries | `human_score.tribe_blob` → Blob |
| Brain surface renders | `human_score.brain_surface_blob` → Blob |
| Weak moments + diagnoses | `human_score.weak_moments` → JSON column |
| Scroll behavior | `human_score.scroll_behavior` → JSON column |
| CTA visibility report | `human_score.cta_report` → JSON column |
| Benchmark table | Computed from `bench_run` rows |
| Step data | `bench_step` rows |
| Attribution | `bench_step.attribution_blob` → Blob |
| Hesitation | `bench_step.hesitation` → float column |
| Click heatmaps | Blob, referenced by `scan_id` + `page_id` |
| Agent funnel | Blob or JSON column on `scan` |
| Failure types | Computed from `bench_run` rows |
| Human↔Agent comparison | `scan.comparison_data` → JSON column |
| Fix suggestions | `fix` rows |

---

## 3. Score Computation

### Agent Score (0–100)

```
agent_score = (0.7 × avg_success_rate + 0.3 × avg_efficiency) × 100
```

Where:
- `avg_success_rate` = mean success rate across all task types (MCP channel, best model)
- `avg_efficiency` = mean efficiency across successful runs
- Weights: `success_weight = 0.7`, `efficiency_weight = 0.3` (team decision pending)

### Human Score (0–100)

```
human_score = 0.4 × appeal_score + 0.6 × flow_score
```

Where:
- `appeal_score` = from Foveacast 1s model on landing page (see human-benchmarking.md §Phase 2.4)
- `flow_score` = weighted average of section overall_scores, weighted by dwell time

### Combined Store Score

Shown as the main headline:
```
store_score = 0.5 × human_score + 0.5 × agent_score
```

---

## 4. Agent Handoff Protocol

### Who compiles what

| Agent | Responsibility |
|-------|---------------|
| **Human benchmarking agent** | Runs capture → Foveacast → TRIBE → scroll analysis → behavior compilation (Stages 0 + 1a + 2a) |
| **Swarm orchestrator** | Produces raw run logs and per-run metrics (Stage 1b) |
| **Brain workflow agent** | Produces attribution, hesitation, removal results for selected runs |
| **Compilation agent** | Runs Stages 2b through 5: agent aggregation, cross-cutting analysis, artifact assembly, storage |
| **Fix agent** | Consumes compilation output, proposes edits, triggers re-run |

### Handoff sequence

```
1. Human benchmarking agent finishes
   → Posts to issue #1: "[agent] Human benchmarking complete.
     Appeal={X}, Flow={Y}, Human={Z}. {N} weak sections.
     Behavior profiles at {location}. Workflow: human-benchmarking Phase 5."
   → Section behavior profiles are ready for compilation

2. Swarm orchestrator finishes all runs
   → Posts: "[agent] Swarm complete. {N} runs, {M} failures.
     Run logs at {location}. Workflow: swarm-orchestration §4."
   → Passes selected run IDs to brain workflow

3. Brain workflow completes analysis on selected runs
   → Posts: "[agent] Brain analysis done for {K} runs.
     Results at {location}. Workflow: agent-brain Phase 5."

4. Compilation agent picks up (after 1 + 2 + 3 all complete)
   → Reads human profiles + agent run logs + brain results
   → Runs Stages 2b–5
   → Builds the human↔agent comparison and unified behavior matrix
   → Posts: "[agent] Compilation complete. Report artifacts at {location}.
     Dashboard data ready. Workflow: data-compilation Stage 5."

5. Fix agent picks up
   → Reads compilation output (fix_priority rankings, combined diagnoses)
   → Proposes edits targeting critical/high priority sections
   → Triggers re-run of BOTH human benchmarking + swarm on modified pages
   → Compilation agent re-runs for the before/after comparison
```

### Partial results

- The compilation agent can start human-side aggregation (Stage 2a) as soon as the human benchmarking agent finishes, without waiting for the swarm.
- Stage 3 cross-cutting analysis (especially 3b and 3e) requires both human and agent data.
- The dashboard can show partial results with a "Scan in progress" indicator.

---

## 5. Failure Modes & Recovery

| Failure | Recovery |
|---------|----------|
| Foveacast ONNX model missing | Download from foveacast-training repo; fall back to no-saliency mode (TRIBE + scroll only) |
| TRIBE GPU unavailable | Run saliency + scroll only; skip brain composites; dashboard shows "Brain analysis unavailable" |
| HCP-MMP1 atlas resampling fails | Fall back to Schaefer 2018 (native fsaverage5, coarser parcels) |
| Swarm run logs missing for some cells | Compilation proceeds with available data; flag missing cells |
| Brain analysis unavailable for selected runs | Skip attribution artifacts; dashboard shows "Attribution not available" |
| Whop API rate limited | Retry with backoff; use cached data if < 1 hour old |
| Blob storage write fails | Retry 3×; fall back to local storage with manual upload |
| Score computation produces NaN | Default to 0 and flag; investigate which input produced invalid data |
| Foveacast and TRIBE disagree strongly | Flag in the behavior profile; present both signals and let the fix agent reconcile |
