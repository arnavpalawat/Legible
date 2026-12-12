# First-Visitor Pipeline: Unified Implementation Plan

> Compiled from 5 comprehensive planning subagents. This is the single reference for implementing the simulated-human pipeline (Deliverable 1).

## Overview

The first-visitor pipeline simulates a human's first visit to a store page and produces a unified behavior report. Five phases run sequentially (with Foveacast and TRIBE in parallel after capture):

```
Phase 1: Capture → Phase 2: Foveacast (no GPU) ─┐
                 → Phase 3: TRIBE (GPU)    ───────┤→ Phase 4: Scroll Analysis → Phase 5: Behavior Compilation
                                                   │
```

**Current state:** The repo has zero Python files. The `human/` directory contains only `human/research/presonance-ai.md`. Everything below is greenfield.

---

## File Structure

```
human/
├── __init__.py
├── config.py                              # All constants, paths, thresholds
├── types.py                               # All shared dataclasses
├── capture/
│   ├── __init__.py
│   ├── browser.py                         # Playwright + String CDP browser factory
│   ├── page_capture.py                    # Top-level capture orchestrator
│   ├── metadata.py                        # Section boundary extraction
│   ├── elements.py                        # Interactive element + CTA extraction
│   ├── crops.py                           # Section crops at 240×320 for Foveacast
│   ├── accessibility.py                   # Accessibility tree with bounding boxes
│   ├── scroller.py                        # Scroll simulation + logging
│   ├── video.py                           # H.264 normalization + screencast
│   └── cookie_banner.py                   # Cookie/popup dismissal
├── inference/
│   ├── __init__.py
│   ├── foveacast_runner.py                # ONNX model download/cache/inference
│   ├── tribe_runner.py                    # TRIBE v2 model loading + prediction
│   └── video_prep.py                      # Video normalization for TRIBE
├── analysis/
│   ├── __init__.py
│   ├── saliency.py                        # Per-section saliency, CTA detection, appeal score
│   ├── atlas.py                           # HCP-MMP1 + Schaefer atlas loading
│   ├── composites.py                      # 4-composite extraction + z-scoring + smoothing
│   ├── weak_moments.py                    # Pattern detection + diagnosis
│   ├── section_mapper.py                  # TRIBE timestep → section alignment
│   ├── scroll_analyzer.py                 # Scroll behavior analysis
│   ├── scoring.py                         # All score formulas (gaze/brain/scroll/overall)
│   ├── compilation.py                     # Merge point: build SectionBehaviorProfile
│   ├── roi.py                             # Legacy wrapper → atlas.py
│   ├── resolution.py                      # Temporal alignment utilities
│   └── engagement.py                      # Legacy wrapper → composites.py
├── suggest/
│   ├── __init__.py
│   └── claude_fix.py                      # Diagnosis + fix hints via Claude API
├── visualization/
│   ├── __init__.py
│   ├── heatmap.py                         # Warm-palette saliency overlays
│   ├── brain_surface.py                   # nilearn surface rendering
│   ├── page_overlay.py                    # Full-page saliency composites
│   ├── timeline.py                        # Composite timeseries plots
│   └── report.py                          # Report orchestrator
└── utils.py                               # Backward-compat re-exports
```

---

## Phase 1: Capture Pipeline

### Purpose
Load a store page in a real browser, extract structural data, capture screenshots and video, produce a scroll log.

### Key Files

**`capture/browser.py`** — Browser factory
- `create_browser(mode)` → returns Playwright browser or String CDP session
- Two modes: `local` (Playwright Chromium) and `string` (String cloud browser via CDP)
- Viewport: 1280×800, `prefers-reduced-motion: reduce`

**`capture/page_capture.py`** — Top-level orchestrator
- `capture_page(url, browser_mode) → CaptureResult`
- Sequence: launch browser → dismiss cookies → extract sections → extract elements → full-page screenshot → scroll simulation → video capture → cleanup

**`capture/metadata.py`** — Section extraction
- `extract_sections(page) → list[Section]`
- Uses semantic HTML (`<section>`, `<header>`, `<main>`, `<footer>`) + ARIA landmarks
- Fallback: heuristic splitting by `<h2>` boundaries

**`capture/elements.py`** — Interactive element + CTA detection
- `extract_elements(page, sections) → list[InteractiveElement]`
- Finds buttons, links, inputs; maps each to its parent section
- CTA heuristic: `is_primary_cta` based on size, contrast, text ("buy", "join", "start", "subscribe")

**`capture/crops.py`** — Section crops for Foveacast
- `generate_section_crops(screenshot, sections) → list[SectionCrop]`
- Crops each section → resizes to 240×320 RGB (Foveacast input size)
- Carries `scale_x`, `scale_y` for coordinate mapping back to full-page

**`capture/scroller.py`** — Scroll simulation
- `simulate_scroll(page, speed_px_per_sec=300) → list[ScrollEntry]`
- Smooth scroll at configurable speed, logs `(timestamp_ms, scroll_y)` at 100ms intervals
- Pauses 2-3s at section boundaries (simulates reading)

**`capture/video.py`** — Video for TRIBE
- `capture_video(page, scroll_entries) → Path`
- Uses CDP screencast or `page.video` API
- Normalizes to H.264, 30fps, 1280×800 for TRIBE input

**`capture/cookie_banner.py`** — Cookie/popup dismissal
- `dismiss_overlays(page) → bool`
- Clicks common "Accept" / "X" patterns, waits for DOM settle

**`capture/accessibility.py`** — A11y tree extraction
- `extract_accessibility_tree(page) → dict`
- CDP `Accessibility.getFullAXTree`, each node gets bounding box from DOM

### Output: `CaptureResult`
```python
@dataclass
class CaptureResult:
    screenshot_path: Path
    video_path: Path | None
    sections: list[Section]
    interactive_elements: list[InteractiveElement]
    section_crops: list[SectionCrop]
    scroll_log: list[ScrollEntry]
    accessibility_tree: dict
    full_page_width: int
    full_page_height: int
```

---

## Phase 2: Foveacast Saliency (No GPU)

### Purpose
Predict where a human's eyes would land on each section at 1s, 3s, and 7s viewing windows. Detect CTA visibility. Compute appeal score.

### Key Files

**`inference/foveacast_runner.py`** — Model management
- `ensure_model_downloaded(window) → Path` — auto-downloads from GitHub Releases, verifies SHA-256
- `FoveacastRunner.load(windows=("1s","3s","7s")) → FoveacastRunner` — loads 3 ONNX sessions (~170MB total)
- `runner.predict(image, window) → (240, 320) float32 heatmap [0,1]`
- **Critical:** input is `[0, 255]` float32, NOT `[0, 1]`
- CPU-only (`onnxruntime` CPUExecutionProvider), ~50ms per inference

**`analysis/saliency.py`** — Saliency analysis
- `analyze_sections(runner, capture) → list[SectionSaliencyProfile]`
  - For each section crop: run all 3 windows → `SaliencyResult` per window
  - For each interactive element: `compute_cta_visibility()` → `CTAVisibility`
  - `gaze_hits_cta = cta_saliency > section_mean * 1.5`
  - `time_to_notice_cta` = first window where `gaze_hits_cta` is True
- `compute_appeal_score(runner, screenshot, primary_cta) → AppealScore`
  - Uses 1s model on full page
  - `appeal = 0.5 * cta_visibility + 0.3 * saliency_focus + 0.2 * peak_saliency` → ×100

**`visualization/heatmap.py`** — Warm-palette overlays
- `overlay_heatmap(screenshot, heatmap, crop, palette="warm") → RGB image`
- `save_heatmap_overlay(screenshot_path, heatmap, output_path) → Path`
- Simple numpy LUT (no matplotlib dependency): R=255, G=255*(1-h), B=0, A=h*200

### Coordinate Mapping
```
Full-page → Section crop → Foveacast 240×320 → Heatmap 240×320
Reverse:  page_x = section.bbox.x + hm_x * (section.bbox.w / 320)
          page_y = section.bbox.y + hm_y * (section.bbox.h / 240)
```

### Dependencies
```
numpy>=1.24, Pillow>=10.0, onnxruntime>=1.16
```

---

## Phase 3: TRIBE Brain Composites (GPU Required)

### Purpose
Run TRIBE v2 on the scroll video → extract 4 cognitive composite timeseries (attention, engagement, reward, decision) → detect weak moments with diagnoses.

### Key Files

**`inference/tribe_runner.py`** — TRIBE v2 inference
- `load_model(checkpoint="facebook/tribev2") → model`
- `predict(video_path) → (preds: (T, 20484), segments)` — T ≈ video_duration - 5s (hemodynamic offset)
- Requires ~28-32GB GPU, outputs at 1 Hz on fsaverage5

**`analysis/atlas.py`** — Atlas loading (highest-risk module)
- `load_atlas(prefer=HCP_MMP1) → AtlasInfo`
  1. Check cache (`~/.cache/legible/atlases/hcp_mmp1_fsaverage5.npy`)
  2. Try HCP-MMP1: load `.annot` files → resample fsaverage→fsaverage5 via nearest-vertex (cKDTree)
  3. Fallback: Schaefer 2018 400-parcel (native fsaverage5, zero friction)
- `build_composite_masks(atlas) → dict[CompositeLabel, CompositeMask]`
  - HCP-MMP1: match Glasser parcel names (strip `L_`/`R_`/`_ROI` prefixes)
  - Schaefer: match network substrings (`DorsAttn`, `Vis`, `Limbic`, etc.)

**Composite → Parcel Mapping (HCP-MMP1):**
| Composite | Parcels | Cognitive interpretation |
|-----------|---------|------------------------|
| Attention | FEF, LIPv/d, VIP, MIP, 7Am/Pm, TPOJ1-3, PFm, 46 | DAN + VAN: where focus goes |
| Engagement | V1-V4, MT, MST, FFC, PHA1-3, VVC | Visual processing depth |
| Reward | 10r/v/d, OFC, pOFC, 11l, 13l, 25, s32, p32, 9m | Cortical valuation (NAcc absent) |
| Decision | 46, p9-46v, a9-46v, 8C, 8Av, 33pr, p24pr, d32 | DLPFC + ACC: deliberation |

**`analysis/composites.py`** — Composite timeseries
- `extract_composites(preds, masks) → CompositeTimeseries`
  - For each composite: `raw[t] = mean(preds[t, mask])` → z-score → Gaussian smooth (σ=2s)
- `compute_section_composite_means(ts, section_assignments) → dict[int, dict[str, float]]`

**`analysis/weak_moments.py`** — Pattern detection
- `detect_weak_moments(ts) → list[WeakMoment]`
  - Any composite < -1.0σ for ≥2 consecutive seconds triggers a weak moment
  - 6 named patterns with diagnoses:

| Pattern | Condition | Diagnosis |
|---------|-----------|-----------|
| `all_low` | All 4 composites low | Dead zone — nothing registers |
| `reward_low_decision_high` | Low reward + high decision | Deliberating but not feeling value |
| `reward_low_attention_low` | Low reward + low attention | Disengaged — skimming past |
| `attention_low_others_normal` | Low attention, rest normal | Focus drifted — processing passively |
| `engagement_low_attention_normal` | Low engagement, attention ok | Not processing visual detail |
| `decision_high_all_others_low` | High decision, rest low | Cognitive overload |

**`analysis/section_mapper.py`** — Timestep → section alignment
- `map_timesteps_to_sections(records, scroll_log, sections) → records` (mutates)
  - For each TRIBE timestep: interpolate scroll_y → find section at viewport center
  - Accounts for 5s hemodynamic delay

**`visualization/brain_surface.py`** — Surface rendering
- `plot_brain_composites(preds_at_timestep, masks, output_dir) → list[path]`
- Uses nilearn `plot_surf_stat_map` on fsaverage5 mesh
- Renders per-composite highlighted maps (non-composite vertices greyed out)

### Dependencies
```
numpy>=1.24, scipy>=1.10, nibabel>=5.0, nilearn>=0.10, matplotlib>=3.7, torch>=2.0
```

---

## Phase 4: Scroll Behavior Analysis

### Purpose
Analyze the scroll log to classify per-section behavioral signals.

### Key File

**`analysis/scroll_analyzer.py`** — Primary deliverable
- `analyze_scroll(scroll_log, sections, viewport_height) → dict[int, ScrollData]`

**Metrics per section:**
- `dwell_sec`: total time section was ≥50% visible
- `mean_speed_px_per_sec`: average scroll speed while in section
- `paused`: True if any pause ≥500ms detected
- `pause_count`, `total_pause_sec`
- `revisited`: True if section entered more than once
- `revisit_count`
- `entry_time_sec`, `exit_time_sec`

**Behavioral signal classification:**
| Signal | Condition |
|--------|-----------|
| `fast_scroll` | mean_speed > 800 px/s |
| `slow_reading` | mean_speed < 100 px/s AND dwell > 3s |
| `paused` | at least one pause ≥ 500ms |
| `revisited` | section entered > 1 time |
| `quick_exit` | dwell < 1s AND no pause |

**Speed computation:** Central finite differences on scroll_y positions with 500ms moving average smoothing.

---

## Phase 5: Behavior Compilation

### Purpose
Merge all three signal branches into unified `SectionBehaviorProfile` objects and a `PageBehaviorReport`.

### Key Files

**`types.py`** — All shared dataclasses (the vocabulary)
- `GazeData`, `BrainData`, `ScrollData` — per-signal containers (all `Optional`)
- `CompositeScores` — gaze_score/brain_score/scroll_score/overall_score (0-100)
- `SectionBehaviorProfile` — unified per-section: gaze + brain + scroll + scores + diagnosis
- `PageBehaviorReport` — page-level: appeal/flow/human_score + all section profiles

**`analysis/scoring.py`** — All score formulas (pure functions)

| Score | Formula | Range |
|-------|---------|-------|
| `gaze_score` | `0.5 * cta_visibility + 0.3 * saliency_focus + 0.2 * time_to_notice` | 0-100 |
| `brain_score` | `0.3 * z2s(att) + 0.3 * z2s(eng) + 0.25 * z2s(rew) + 0.15 * z2s(dec)` | 0-100 |
| `scroll_score` | `50 (base) + modifiers` (paused +20, high_dwell +15, fast_scroll -20, etc.) | 0-100 |
| `overall_score` | `0.35 * gaze + 0.40 * brain + 0.25 * scroll` (redistribute if missing) | 0-100 |
| `appeal` | `0.5 * cta_vis + 0.3 * focus + 0.2 * peak` (1s model, full page) | 0-100 |
| `flow_score` | dwell-weighted mean of section overall_scores | 0-100 |
| `human_score` | `0.4 * appeal + 0.6 * flow` | 0-100 |

`z2s(z)` = z-score to 0-100: maps z ∈ [-3, +3] linearly to [0, 100].

When a signal is missing, `compute_overall_score` redistributes weights proportionally among available signals (not penalized with zero).

**`analysis/compilation.py`** — The merge point
- `compile_behavior_profiles(inputs: CompilationInputs) → PageBehaviorReport`
  1. If TRIBE data exists, run temporal alignment (section_mapper)
  2. For each section: assemble GazeData + BrainData + ScrollData
  3. Compute composite scores per section
  4. Identify weak sections (overall < 40)
  5. Compute page-level scores

**`suggest/claude_fix.py`** — AI-powered diagnosis
- `generate_diagnoses(report) → PageBehaviorReport` (enriches with diagnosis + fix_hints)
- Uses Claude API for per-section diagnosis
- Three-layer fallback: Claude API → retry → rule-based pattern matching
- Rule-based diagnosis uses the weak moment lookup table

**`visualization/report.py`** — Report orchestrator
- `generate_report(inputs, output_dir) → PageBehaviorReport`
- Calls: compilation → diagnosis → visualization (overlays + timelines)

### Partial Data Handling
The pipeline degrades gracefully when signals are unavailable:

| Missing Signal | Impact |
|----------------|--------|
| Foveacast unavailable | gaze=None, scores redistribute to brain+scroll |
| TRIBE unavailable (no GPU) | brain=None, scores redistribute to gaze+scroll |
| Section scrolled past too fast | brain=None for that section only |
| All three unavailable | overall_score=0, is_weak=True |

---

## Implementation Sequence

Build in dependency order. Each file is independently testable after its deps exist.

### Wave 1: Foundation (no external deps except numpy/Pillow)
1. `human/__init__.py`
2. `human/config.py` — all constants
3. `human/types.py` — all dataclasses

### Wave 2: Capture
4. `human/capture/browser.py`
5. `human/capture/cookie_banner.py`
6. `human/capture/metadata.py`
7. `human/capture/elements.py`
8. `human/capture/crops.py`
9. `human/capture/accessibility.py`
10. `human/capture/scroller.py`
11. `human/capture/video.py`
12. `human/capture/page_capture.py` (orchestrator — depends on all above)

### Wave 3a: Foveacast (can run in parallel with Wave 3b)
13. `human/inference/foveacast_runner.py`
14. `human/analysis/saliency.py`
15. `human/visualization/heatmap.py`

### Wave 3b: TRIBE + Brain Composites (can run in parallel with Wave 3a)
16. `human/inference/tribe_runner.py`
17. `human/inference/video_prep.py`
18. `human/analysis/atlas.py` (highest risk — file I/O, name matching)
19. `human/analysis/composites.py`
20. `human/analysis/weak_moments.py`
21. `human/analysis/section_mapper.py`
22. `human/visualization/brain_surface.py`

### Wave 4: Scroll Analysis
23. `human/analysis/scroll_analyzer.py`

### Wave 5: Compilation + Report
24. `human/analysis/resolution.py`
25. `human/analysis/scoring.py`
26. `human/analysis/compilation.py`
27. `human/suggest/claude_fix.py`
28. `human/visualization/page_overlay.py`
29. `human/visualization/timeline.py`
30. `human/visualization/report.py`

### Wave 6: Legacy + Cleanup
31. `human/analysis/roi.py` (wrapper → atlas.py)
32. `human/analysis/engagement.py` (wrapper → composites.py)
33. `human/utils.py` (backward-compat re-exports)

---

## Dependencies

### Minimal (Foveacast-only, no GPU)
```
numpy>=1.24
Pillow>=10.0
onnxruntime>=1.16
playwright>=1.40
```

### Full (with TRIBE)
```
numpy>=1.24
Pillow>=10.0
onnxruntime>=1.16
playwright>=1.40
scipy>=1.10
nibabel>=5.0
nilearn>=0.10
matplotlib>=3.7
torch>=2.0
anthropic>=0.25        # for claude_fix.py
```

---

## JSON Output Schema

### Per-Section Behavior Profile (data-compilation Stage 1a)
```json
{
  "section_idx": 2,
  "section_name": "Pricing Block",
  "gaze": {
    "saliency_1s": 0.23, "saliency_3s": 0.34, "saliency_7s": 0.61,
    "cta_text": "Join Now",
    "gaze_hits_cta_1s": false, "gaze_hits_cta_3s": false, "gaze_hits_cta_7s": true,
    "time_to_notice_cta": "7s",
    "heatmap_refs": {"1s": "blob://...", "3s": "blob://...", "7s": "blob://..."}
  },
  "brain": {
    "attention_mean_z": -0.42, "engagement_mean_z": 0.31,
    "reward_mean_z": -0.89, "decision_mean_z": 1.65,
    "weak_moments": [{"pattern": "reward_low_decision_high", "diagnosis": "..."}]
  },
  "scroll": {
    "dwell_sec": 4.2, "mean_speed_px_per_sec": 85,
    "paused": true, "revisited": false, "signals": ["slow_reading", "paused"]
  },
  "scores": {
    "gaze_score": 45.2, "brain_score": 38.7, "scroll_score": 70.0,
    "overall_score": 48.1, "is_weak": false
  },
  "diagnosis": "Deliberating but not feeling value — CTA missed on first glance.",
  "fix_hints": ["Increase CTA visual weight", "Reframe value proposition"]
}
```

### Page-Level Report
```json
{
  "url": "https://store.example.com",
  "appeal_score": 62.3,
  "flow_score": 55.1,
  "human_score": 57.9,
  "n_sections": 7,
  "n_weak_sections": 2,
  "worst_section": "Pricing Block",
  "best_section": "Hero Banner",
  "section_profiles": ["...array of above..."]
}
```

---

## Risk Register

| Risk | Severity | Mitigation |
|------|----------|------------|
| Foveacast ONNX models not on GitHub Releases | High | Check release page first; fallback: train from repo code |
| HCP-MMP1 annot files not found | Medium | Auto-fallback to Schaefer 2018 (coarser but zero friction) |
| Foveacast expects [0,1] not [0,255] | Medium | Sanity check: if max(heatmap) < 0.01, log warning about normalization |
| TRIBE GPU OOM on 32GB card | Medium | Reduce video length, lower resolution, or use segment-by-segment inference |
| Section crops with extreme aspect ratios | Low | MIN_SECTION_CROP_PX=50 threshold; heatmap still valid per training |
| No primary CTA found | Low | appeal cta_visibility=0, score from focus+peak only |
| Constant TRIBE signal (std=0) | Low | z-scored = zeros, logged as warning |
