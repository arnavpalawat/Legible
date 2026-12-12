# Human Benchmarking Workflow

> **Purpose:** This playbook defines the full human-side pipeline: page capture, gaze prediction (Foveacast), brain composite scoring (TRIBE v2 + HCP-MMP1), scroll/dwell analysis, and unified behavior compilation. Every signal about how a human visitor experiences the store is captured and compiled here.
>
> **Owner:** The agent running the human benchmarking pipeline. Foveacast runs anywhere (no GPU). TRIBE requires a GPU agent (A100/H100).
>
> **Prerequisite reads:** `docs/project-context.md` §3.2 (Deliverable 1), §7 (science claims).

---

## Pipeline Overview

```
capture_page(url)
  │
  ├─ screenshot.png ──┬── per-section crops ──→ Foveacast (ONNX, <100ms, no GPU)
  │                   │                          → 3 saliency heatmaps per section (1s/3s/7s)
  │                   │                          → gaze-on-CTA detection
  │                   │
  │                   └── interactive elements ──→ CTA bounding boxes for gaze overlap
  │
  ├─ video.webm ─────→ TRIBE v2 (GPU, ~30 GB)
  │                      → T × 20,484 vertex predictions
  │                      → HCP-MMP1 parcellation → 4 composite timeseries
  │                      → weak moment detection with diagnoses
  │
  ├─ scroll_log ──────→ Scroll behavior analysis
  │                      → dwell time, speed, pauses, back-scrolling per section
  │
  └─ sections + elements → Section registry (the spine everything attaches to)

  All branches merge into → Unified Behavior Profile per section
```

---

## Phase 1 — Capture

Uses the existing `human/capture/` module. Extends it with interactive element extraction.

### 1.1 — Page capture (existing)

```python
result = capture_page_sync(url, output_dir)
# Returns: CaptureResult with video_path, screenshot_path, scroll_log, sections
```

- Playwright navigates to the URL, waits for network idle
- `extract_sections(page)` finds DOM sections via semantic elements
- `smooth_scroll(page)` records a scroll journey video + scroll log (100ms intervals)
- Full-page screenshot captured

### 1.2 — Interactive element extraction (new)

After section extraction, also query for interactive elements:

```python
elements = extract_interactive_elements(page)
# Query: button, a, [role="button"], input[type="submit"], [data-cta]
# Returns: list[InteractiveElement]
```

```python
@dataclass
class InteractiveElement:
    tag: str                    # "button", "a", etc.
    text: str                   # visible text
    bbox: BoundingBox           # {x, y, w, h} relative to full page
    section_idx: int            # which section this element belongs to
    is_primary_cta: bool        # heuristic: largest button, highest contrast, contains "buy/join/start"
```

These bounding boxes are needed by Phase 2 (gaze-on-CTA detection).

### 1.3 — Section crop generation (new)

For Foveacast, crop the full-page screenshot into per-section images:

```python
crops = generate_section_crops(screenshot_path, sections)
# Returns: list[SectionCrop] with crop_path, section_idx, original_bbox
```

Each crop is resized to 240×320 (Foveacast's input resolution) while preserving the mapping back to full-page coordinates.

---

## Phase 2 — Gaze Prediction (Foveacast)

**Runs without GPU.** Can execute in parallel with Phase 3 (TRIBE).

### 2.1 — Model loading

```python
from onnxruntime import InferenceSession

session_1s = InferenceSession("models/foveacast_1s_fp16.onnx")
session_3s = InferenceSession("models/foveacast_3s_fp16.onnx")
session_7s = InferenceSession("models/foveacast_7s_fp16.onnx")
```

Three models, ~57 MB each. Load once, reuse across sections.

### 2.2 — Per-section saliency

For each section crop:

1. Preprocess: resize to 240×320 RGB, normalize to [0, 1].
2. Run all three models (1s, 3s, 7s).
3. Each returns a 240×320 single-channel heatmap, values in [0, 1].

```json
{
  "section_idx": 2,
  "section_name": "Pricing Block",
  "saliency_1s": "blob://scan-42/saliency/section_2_1s.png",
  "saliency_3s": "blob://scan-42/saliency/section_2_3s.png",
  "saliency_7s": "blob://scan-42/saliency/section_2_7s.png",
  "peak_saliency_1s": 0.87,
  "peak_saliency_3s": 0.72,
  "peak_saliency_7s": 0.61,
  "mean_saliency_1s": 0.23
}
```

### 2.3 — Gaze-on-CTA detection

For each section with interactive elements:

1. Map the CTA bounding box from full-page coordinates to crop coordinates.
2. Extract the saliency values within the CTA region from each heatmap.
3. Compute: `cta_saliency = mean(heatmap[cta_bbox])`.
4. Compare against section mean: `gaze_hits_cta = cta_saliency > section_mean * 1.5`.

```json
{
  "section_idx": 2,
  "cta_text": "Join Now",
  "cta_saliency_1s": 0.12,
  "cta_saliency_3s": 0.34,
  "cta_saliency_7s": 0.61,
  "gaze_hits_cta_1s": false,
  "gaze_hits_cta_3s": false,
  "gaze_hits_cta_7s": true,
  "time_to_notice": "7s"
}
```

**Interpretation:** If the CTA isn't salient at 1s, the first impression misses it. If it's not salient at 3s, casual scanning misses it. Only deliberate viewing (7s) finds it → the CTA needs more visual weight.

### 2.4 — Appeal score

The **Appeal score** (0–100) for the landing page:

1. Run the 1s model on the full landing page screenshot (not cropped).
2. Identify the primary CTA.
3. Score = weighted combination:
   - 50%: `cta_saliency_1s / max_saliency_1s` (does the eye find the CTA first?)
   - 30%: `1 - entropy(heatmap_1s)` (is attention focused or scattered?)
   - 20%: `peak_saliency_1s` (is anything strongly attention-grabbing?)

---

## Phase 3 — Brain Composites (TRIBE v2)

**Requires GPU (A100/H100, ~30 GB).** Runs in parallel with Phase 2.

### 3.1 — TRIBE inference (existing)

```python
model = load_model("facebook/tribev2")
preds, segments = predict(video_path)
# preds: (T, 20484) cortical vertex activations
# T ≈ video_duration_sec - 5 (hemodynamic offset)
```

### 3.2 — Atlas parcellation (upgrade from Destrieux)

**Option A: HCP-MMP1 (360 parcels, richer)**

Requires a pre-resampled fsaverage5 label file or nearest-vertex mapping from fsaverage:

```python
hcp_labels = load_hcp_mmp1_fsaverage5()  # (20484,) with parcel IDs 1-360
```

**Option B: Schaefer 2018 (7 networks, zero friction)**

```python
from nilearn.datasets import fetch_atlas_schaefer_2018
atlas = fetch_atlas_schaefer_2018(n_rois=400, resolution_mm=2)
# Native fsaverage5, no resampling
```

Map Schaefer networks to composites:
- Attention ← DorsAttn + SalVentAttn + Cont
- Engagement ← Vis + SomMot
- Reward ← Limbic + Default (noisier than HCP-MMP1 vmPFC parcels)
- Decision ← Cont + SalVentAttn

### 3.3 — Composite timeseries

For each of the 4 composites at each timestep:

1. Extract mean activation across all vertices in the composite's parcels.
2. Z-score across the full timeseries (relative to the stimulus).
3. Apply Gaussian smoothing (σ=2 seconds).

Output: 4 timeseries of shape `(T,)` each.

```json
{
  "timestep": 12,
  "video_time_sec": 17.0,
  "scroll_y": 1240,
  "section_idx": 2,
  "section_name": "Pricing Block",
  "attention_z": -1.42,
  "engagement_z": 0.31,
  "reward_z": -0.89,
  "decision_z": 1.65
}
```

### 3.4 — Weak moment detection

A **weak moment** occurs when any composite drops >1 SD below its mean for ≥2 consecutive seconds.

Each weak moment gets a **diagnosis** based on which composites are low/high:

| Pattern | Diagnosis | Fix direction |
|---------|-----------|---------------|
| Attention low, others normal | "Viewer's focus drifted" | Simplify layout, reduce clutter |
| Engagement low, attention normal | "Brain isn't processing visual detail" | Add visual interest, imagery |
| Reward low, decision high | "Deliberating but not feeling value" | Reframe value proposition, add social proof |
| Reward low, attention low | "Disengaged — skimming past" | Major section redesign |
| Decision high, all others low | "Cognitive overload" | Reduce options, simplify choices |
| All composites low | "Dead zone — nothing registers" | Section may be unnecessary or needs complete rework |

### 3.5 — Brain surface visualization

For the dashboard's brain view, render vertex-level activations:

```python
from human.visualization.brain_surface import plot_brain
fig = plot_brain(preds[peak_timestep], title="Peak engagement", colormap="cold_hot")
```

Pre-rendered as PNGs (nilearn). Optionally three.js mesh for interactive viewing.

---

## Phase 4 — Scroll and Dwell Analysis

**No model needed.** Computed from the scroll log and section registry.

### 4.1 — Per-section scroll metrics

For each section, using the scroll log (timestamp_ms, scroll_y) and section bounding boxes:

```python
@dataclass
class ScrollBehavior:
    section_idx: int
    dwell_sec: float            # total time section was in viewport
    mean_speed_px_per_sec: float  # average scroll speed through this section
    min_speed_px_per_sec: float   # slowest point
    paused: bool                 # scroll speed < 10 px/s for > 0.5s
    pause_count: int             # number of distinct pauses
    total_pause_sec: float       # cumulative pause duration
    revisited: bool              # section entered viewport more than once
    revisit_count: int
    entry_time_sec: float        # first time section entered viewport
    exit_time_sec: float         # last time section left viewport
```

### 4.2 — Behavioral signals from scroll

| Signal | Computation | Meaning |
|--------|-------------|---------|
| **Fast scroll-through** | mean_speed > 2× page average | User is skimming — section didn't catch interest |
| **Slow reading** | mean_speed < 0.5× page average | User is reading carefully or stuck |
| **Pause** | speed < 10 px/s for > 0.5s | Deliberate attention — positive or confused |
| **Back-scroll (revisit)** | section enters viewport a 2nd+ time | Confusion, re-evaluation, or high interest |
| **Quick exit** | dwell < 1s and speed > page average | Section immediately dismissed |

### 4.3 — Dwell-weighted section importance

Sections with more dwell time have more TRIBE data points and more reliable composite scores. Weight accordingly in the final behavior profile.

---

## Phase 5 — Behavior Compilation

This is the merge point. All signals from Phases 2–4 are compiled into a **unified behavior profile** per section.

### 5.1 — Section Behavior Profile schema

```json
{
  "section_idx": 2,
  "section_name": "Pricing Block",
  "section_bbox": {"top_px": 800, "bottom_px": 1200},

  "gaze": {
    "saliency_1s": 0.23,
    "saliency_3s": 0.34,
    "saliency_7s": 0.61,
    "peak_saliency_region": "top-right (testimonial image)",
    "cta_text": "Join Now",
    "cta_saliency_1s": 0.12,
    "cta_saliency_3s": 0.34,
    "cta_saliency_7s": 0.61,
    "gaze_hits_cta_1s": false,
    "gaze_hits_cta_3s": false,
    "gaze_hits_cta_7s": true,
    "time_to_notice_cta": "7s",
    "heatmap_refs": {
      "1s": "blob://scan-42/saliency/section_2_1s.png",
      "3s": "blob://scan-42/saliency/section_2_3s.png",
      "7s": "blob://scan-42/saliency/section_2_7s.png"
    }
  },

  "brain": {
    "attention_mean_z": -0.42,
    "engagement_mean_z": 0.31,
    "reward_mean_z": -0.89,
    "decision_mean_z": 1.65,
    "weak_moments": [
      {
        "start_sec": 12.0,
        "end_sec": 15.0,
        "pattern": "reward_low_decision_high",
        "diagnosis": "Deliberating but not feeling value"
      }
    ],
    "brain_surface_ref": "blob://scan-42/brain/section_2_peak.png"
  },

  "scroll": {
    "dwell_sec": 4.2,
    "mean_speed_px_per_sec": 85,
    "paused": true,
    "pause_count": 2,
    "total_pause_sec": 1.8,
    "revisited": false,
    "entry_time_sec": 10.5,
    "signals": ["slow_reading", "paused"]
  },

  "composite_scores": {
    "gaze_score": 35,
    "brain_score": 42,
    "scroll_score": 68,
    "overall_score": 45,
    "is_weak": true
  },

  "diagnosis": "Brain is deliberating (high decision) but not valuing (low reward). Eye misses the CTA at first glance. Dwell is high — user is trying but struggling. The testimonial image captures gaze instead of the CTA.",

  "fix_hints": [
    "Increase CTA visual weight (size, contrast, position)",
    "Reframe value proposition near the CTA",
    "Move or reduce the testimonial image competing for gaze"
  ]
}
```

### 5.2 — Composite scoring

Each section gets three sub-scores (0–100) and an overall score:

**Gaze score** (from Foveacast):
```
gaze_score = 0.5 × cta_visibility + 0.3 × saliency_focus + 0.2 × time_to_notice_penalty
where:
  cta_visibility = cta_saliency_3s / section_peak_saliency (does the CTA compete?)
  saliency_focus = 1 - entropy(heatmap_3s) (is attention focused or scattered?)
  time_to_notice_penalty = 1.0 if 1s, 0.6 if 3s, 0.3 if 7s, 0.0 if never
```

**Brain score** (from TRIBE composites):
```
brain_score = 0.3 × attention + 0.3 × engagement + 0.25 × reward + 0.15 × decision
where each composite is normalized to 0-100 from z-scores
```
Weights are tunable starting points, **not validated**.

**Scroll score** (from scroll behavior):
```
scroll_score = base + modifiers
where:
  base = 50
  +20 if paused (deliberate attention)
  +15 if dwell > section median
  -20 if fast scroll-through
  -10 if quick exit
  +10 if revisited (ambiguous — could be interest or confusion; flag for diagnosis)
```

**Overall score:**
```
overall = 0.35 × gaze_score + 0.40 × brain_score + 0.25 × scroll_score
```

### 5.3 — Automated diagnosis generation

For each section, an LLM (Claude) generates a 1–2 sentence diagnosis from the behavior profile:

**System prompt:**
```
You are analyzing a store page section's user behavior data. The data includes:
- Gaze prediction (where the eye goes at 1s/3s/7s)
- Brain composite scores (attention, engagement, reward, decision from cortical modeling)
- Scroll behavior (dwell time, speed, pauses, revisits)

Write a 1-2 sentence diagnosis explaining what's happening for the user at this section.
Be specific about which signals indicate the problem.
Do not claim to read minds or predict purchases. These are model predictions, not certainties.
```

### 5.4 — Page-level aggregation

```json
{
  "url": "https://whop.com/store-name/",
  "appeal_score": 62,
  "flow_score": 48,
  "human_score": 55,
  "n_sections": 7,
  "n_weak_sections": 3,
  "worst_section": "Pricing Block",
  "best_section": "Hero",
  "behavior_summary": "Strong first impression (hero captures gaze) but engagement drops sharply at pricing. Brain shows deliberation without reward signaling — users consider but don't feel drawn to the value. CTA is missed on first glance in 4 of 7 sections.",
  "section_profiles": [ ... ]
}
```

**Human Score** = weighted average:
```
human_score = 0.4 × appeal_score + 0.6 × flow_score
```

---

## Phase 6 — Outputs and Handoffs

### Artifacts produced

| Artifact | Format | Downstream consumer |
|----------|--------|-------------------|
| Section behavior profiles | JSON | Dashboard Screen 2 (Human View) |
| Saliency heatmaps per section (1s/3s/7s) | PNG + JSON | Dashboard Screen 2, Screen 4 (Side by Side) |
| Brain composite timeseries | JSON | Dashboard Screen 2 (timelines) |
| Brain surface renders | PNG | Dashboard Screen 2 (brain view) |
| Weak moments with diagnoses | JSON | Dashboard Screen 5 (Fix) |
| Appeal score + Flow score | JSON | Dashboard Screen 1 (Overview) |
| Fix hints per section | JSON | Dashboard Screen 5 (Fix), fix loop input |
| CTA visibility report | JSON | Fix loop — prioritize CTA placement fixes |

### Handoff to data-compilation.md

The compilation workflow (`docs/workflows/data-compilation.md`) receives:
- The full set of section behavior profiles
- Appeal + Flow + Human scores
- All blob references for heatmaps and brain surfaces

These feed into the **human↔agent comparison** (Stage 3.3e), where:
- Human saliency heatmaps are placed next to agent click heatmaps
- Human brain weak moments are compared against agent hesitation spikes
- Sections where both humans and agents struggle get highest fix priority

### Handoff to fix loop

The fix loop (project-context §3.7) receives:
- Weak sections with their `diagnosis` and `fix_hints`
- Specific CTA visibility failures (gaze_hits_cta = false)
- Brain composite patterns indicating the problem type

After fixes are applied, the **entire pipeline reruns** on the modified page. The before/after comparison uses the same section behavior profiles.

---

## Guardrails

1. **TRIBE is not eye-tracking.** Gaze comes from Foveacast. TRIBE gives brain composites over time. Never conflate the two.
2. **TRIBE is not a purchase predictor.** NAcc is structurally absent. Reward composite uses vmPFC/OFC as a cortical proxy. Say "the brain's cortical valuation circuit" not "purchase intent."
3. **Composite weights are not validated.** Present them as tunable parameters, not ground truth.
4. **Foveacast predicts gaze, not clicks.** Saliency ≠ interaction intent. A user seeing the CTA doesn't mean they'll click it.
5. **Diagnosis is model-generated.** Label all diagnoses as "predicted" or "suggested." Never claim certainty about what a user thought or felt.
6. **CC BY-NC for TRIBE.** Fine for hackathon. A paid product needs a license or different model (VIBE is MIT but needs training from scratch).
7. **UEyes attribution required for Foveacast.** The UEyes dataset is CC BY 4.0.
8. **All scores are relative to the stimulus.** Cross-store comparisons need a normalization baseline (not yet built).
