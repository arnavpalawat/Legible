# Plan: Close the Synthetic-Real Data Gap

## Goal

Implement the recommendations from `docs/research/10-synthetic-real-data-gap.md` in three phases: (1) add per-layer data quality tracking and confidence-weighted scoring so the pipeline honestly reports what it knows, (2) replace the i.i.d. random brain fallback with saliency-conditioned composites that correlate with Foveacast output, and (3) replace constant-velocity synthetic scrolling with section-type-conditioned velocity profiles. The end result is a pipeline that degrades gracefully by hardware tier -- gaze-only on CPU, gaze+brain on single GPU, all three with real user data -- with every output carrying explicit confidence metadata.

## Files to Create/Modify

| File | Action | Purpose |
|------|--------|---------|
| `human/config.py` | **Modify** | Add `DataQuality` enum (`REAL_MODEL`, `SYNTHETIC_CALIBRATED`, `SYNTHETIC_RANDOM`, `MISSING`), `DataQualityInfo` dataclass, and `QUALITY_WEIGHTS` mapping |
| `human/analysis/data_quality.py` | **Create** | Quality tracking module: `DataQualityTracker` class, confidence-weighted score computation (`compute_weighted_overall`), quality propagation to output dict |
| `human/analysis/synthetic_brain.py` | **Create** | Saliency-conditioned brain composite generator: `generate_saliency_conditioned_composites()` using Foveacast output as prior, temporally smoothed noise (sigma=3 TRs) |
| `human/capture/scroll_simulator.py` | **Create** | Section-type-conditioned scroll profile generator: lognormal velocity per section type, stochastic pauses for pricing/text sections, partial abandonment |
| `human/analysis/behavior_profile.py` | **Modify** | Replace `_compute_overall()` with quality-aware version that accepts `DataQualityInfo` and reweights by layer confidence; suppress brain-dependent diagnoses/hints when brain quality is `SYNTHETIC_RANDOM` |
| `human/output/scan_result.py` | **Modify** | Expand `_build_meta()` to include `data_quality` and `confidence` sub-dicts; add `scroll_source` field alongside existing `tribe_real` |
| `human/analysis/weak_moments.py` | **Modify** | Add early return when data quality is `SYNTHETIC_RANDOM` to suppress false-positive weak moments |
| `human/app.py` | **Modify** | Wire `DataQualityTracker` through the pipeline; use `synthetic_brain.py` instead of raw `rng.standard_normal`; pass saliency results into brain fallback |
| `human/modal_scan.py` | **Modify** | Same wiring as `app.py` for the Modal deployment path |
| `human/visualization/report.py` | **Modify** | Same wiring as `app.py` for the report generation path |
| `human/tests/test_data_quality.py` | **Create** | Unit tests for quality tracking, weighted scoring, and confidence propagation |
| `human/tests/test_synthetic_brain.py` | **Create** | Tests for saliency-conditioned composites: correlation with saliency, temporal smoothness, range checks |
| `human/tests/test_scroll_simulator.py` | **Create** | Tests for scroll simulator: non-uniform velocity, pause generation, section-type conditioning |

## Step-by-Step Implementation

### Step 1: Add DataQuality enum and quality infrastructure to config.py

Add to `human/config.py`:

```python
class DataQuality(Enum):
    REAL_MODEL = "real_model"
    SYNTHETIC_CALIBRATED = "synthetic_calibrated"
    SYNTHETIC_RANDOM = "synthetic_random"
    MISSING = "missing"

QUALITY_WEIGHTS: dict[DataQuality, float] = {
    DataQuality.REAL_MODEL: 1.0,
    DataQuality.SYNTHETIC_CALIBRATED: 0.3,
    DataQuality.SYNTHETIC_RANDOM: 0.0,
    DataQuality.MISSING: 0.0,
}

@dataclass
class DataQualityInfo:
    gaze: DataQuality = DataQuality.MISSING
    brain: DataQuality = DataQuality.MISSING
    scroll: DataQuality = DataQuality.MISSING
```

This is a pure addition -- no existing code changes.

### Step 2: Create data_quality.py module

New file `human/analysis/data_quality.py` with:

**2a. `compute_weighted_overall(gaze_score, brain_score, scroll_score, quality_info)`**

Implements the reweighting formula from research doc Section 8.2. When brain and scroll are `SYNTHETIC_RANDOM`, the effective formula collapses to `overall = gaze_score`. When brain is `SYNTHETIC_CALIBRATED`, it contributes at 0.3 weight. The function normalizes weights to sum to 1.0.

**2b. `build_quality_meta(quality_info)`**

Returns the dict structure for `scan_result.json` meta block:
```python
{
    "data_quality": {"gaze": "real_model", "brain": "synthetic_random", "scroll": "synthetic_random"},
    "confidence": {"overall_score": 0.35, "gaze_score": 1.0, "brain_score": 0.0, "scroll_score": 0.0}
}
```

Confidence values are derived from `QUALITY_WEIGHTS` and the base layer weights (0.35, 0.40, 0.25).

### Step 3: Create synthetic_brain.py -- saliency-conditioned composites

New file `human/analysis/synthetic_brain.py`. This replaces the three copies of `rng.standard_normal((T, 20484))` scattered across `app.py`, `modal_scan.py`, and `visualization/report.py`.

**3a. `generate_saliency_conditioned_composites(saliency_results, sections, T, tr=1.0)`**

Takes the per-section `SectionSaliency` results from Phase 2 and produces a `CompositeTimeseries` directly (skipping the vertex/mask intermediate step entirely for the synthetic path). Logic:

- For each section's timepoints, compute `mean_saliency` from the section's Foveacast 3s window
- Set `attention_bias = (mean_sal - 0.5) * 2.0` and `engagement_bias = (mean_sal - 0.3) * 1.5` (as proposed in research doc Section 7.1)
- Leave reward and decision biases at 0.0 (saliency has no prior for valuation/deliberation)
- Generate temporally correlated noise using `gaussian_filter1d(rng.standard_normal(T), sigma=3.0)` per composite (Section 7.3)
- Add bias + noise, then z-score across time

**3b. `generate_random_fallback(T, seed=None)`**

Preserves the current random fallback for cases where even saliency data is unavailable. Returns `CompositeTimeseries`. Adds temporal smoothing (sigma=3 TRs) so the noise at least has physiologically plausible autocorrelation, even if it has no content-driven structure.

The key design decision: for the saliency-conditioned path, we bypass the vertex-level representation entirely and generate composites directly. There is no value in creating 20,484-vertex synthetic data only to average it down to 4 composites. This simplifies the code and makes the synthetic path faster.

### Step 4: Create scroll_simulator.py -- section-type-conditioned scrolling

New file `human/capture/scroll_simulator.py`.

**4a. `simulate_scroll_profile(sections, viewport_height=800, seed=None)`**

Generates a synthetic `list[ScrollEntry]` with non-uniform velocity:

- Hero/header sections: `speed ~ lognormal(log(300), 0.3)` (fast scan)
- Pricing/plan sections: `speed ~ lognormal(log(80), 0.4)` with 1-3 stochastic pauses (each 0.3-2.0s)
- Text-heavy sections (height > 600px): `speed ~ lognormal(log(100), 0.3)` with 0-2 pauses
- Default sections: `speed ~ lognormal(log(150), 0.3)`
- 10% chance of partial abandonment (stop scrolling at 60-80% depth)
- 15% chance of one revisit (back-scroll to a random earlier section)

This produces scroll logs where `analyze_scroll_behavior()` in `human/analysis/scroll.py` will naturally detect pauses, slow reading, fast scroll-through, and revisits -- signals that are currently impossible with constant-velocity scrolling.

Section type detection uses simple heuristics on `Section.name` (case-insensitive substring matching for "hero", "header", "pricing", "plan", "footer", etc.) and section height.

### Step 5: Modify behavior_profile.py for quality-aware scoring

**5a. Update `_compute_overall()`**

Change signature to accept an optional `DataQualityInfo`. When provided, delegate to `data_quality.compute_weighted_overall()`. When not provided (backward compat), use the existing fixed-weight formula.

**5b. Update `compile_behavior()`**

Accept `quality_info: DataQualityInfo | None = None` parameter. Pass it through to score computation. When `quality_info.brain == DataQuality.SYNTHETIC_RANDOM`:
- Set `brain_dict["weak_moments"]` to empty list (suppress false positives)
- Modify `_generate_diagnosis()` to skip brain-signal text
- Modify `_generate_fix_hints()` to skip brain-dependent hints
- Append a note to diagnosis: "Brain data unavailable -- scores based on gaze only."

### Step 6: Modify scan_result.py for expanded meta

**6a. Update `_build_meta()`**

Add `quality_info: DataQualityInfo | None = None` parameter. When provided, include `data_quality` and `confidence` sub-dicts from `build_quality_meta()`. Keep existing `tribe_real` and `gpu_available` fields for backward compatibility.

**6b. Update `build_scan_result()`**

Add `quality_info` parameter, forward to `_build_meta()`.

### Step 7: Modify weak_moments.py to respect data quality

Add `data_quality: DataQuality | None = None` parameter to `detect_weak_moments()`. When quality is `SYNTHETIC_RANDOM`, return empty list immediately. When `SYNTHETIC_CALIBRATED`, halve the minimum duration requirement (require 4s instead of 2s consecutive below threshold) to reduce false positives from calibrated-but-imperfect data.

### Step 8: Wire everything through app.py, modal_scan.py, and visualization/report.py

These three files each have their own copy of the synthetic fallback logic. The modification pattern is identical in all three:

1. After Foveacast (Phase 2) completes, capture `saliency_results`
2. If TRIBE fails:
   - If `saliency_results` are available, call `generate_saliency_conditioned_composites()` and set quality to `SYNTHETIC_CALIBRATED`
   - Otherwise, call `generate_random_fallback()` and set quality to `SYNTHETIC_RANDOM`
3. For scroll: replace `smooth_scroll()` call with `simulate_scroll_profile()` when no real user scroll data is available, set scroll quality to `SYNTHETIC_CALIBRATED`
4. Create `DataQualityInfo(gaze=REAL_MODEL, brain=<determined above>, scroll=<determined above>)`
5. Pass `quality_info` to `compile_behavior()` and `build_scan_result()`

The three copies of `rng.standard_normal((T, FSAVERAGE5_TOTAL_VERTICES))` are replaced with calls to the new `synthetic_brain.py` functions.

Important: `smooth_scroll()` in `human/capture/scroll.py` is an `async` Playwright function that actually scrolls a real browser page and records a video. The `scroll_simulator.py` does not replace it -- it generates a synthetic scroll log for analysis when the Playwright scroll was used only for video capture (which is always the case currently). The actual scroll recording in Playwright still happens for video generation; the simulated profile is used for the analysis layer.

### Step 9: Update findings.py for consistency

The existing `is_reportable()` function in `human/findings.py` already drops TRIBE-based findings when `tribe_real=False`. Extend this to also check the new `DataQuality` metadata when available, so that `SYNTHETIC_CALIBRATED` TRIBE findings get a reduced confidence (0.3) rather than being fully suppressed.

## Testing Strategy

1. **DataQuality unit tests** (`test_data_quality.py`):
   - `compute_weighted_overall` with all-real quality returns standard weighted formula
   - With brain=SYNTHETIC_RANDOM and scroll=SYNTHETIC_RANDOM, returns gaze_score alone
   - With brain=SYNTHETIC_CALIBRATED, brain contributes at 0.3 weight
   - Quality meta dict has correct structure and values
   - Edge case: all layers MISSING returns 50.0

2. **Synthetic brain tests** (`test_synthetic_brain.py`):
   - Saliency-conditioned composites: attention and engagement positively correlate with input saliency across sections (Pearson r > 0.5)
   - Reward and decision composites have near-zero correlation with saliency (r < 0.2)
   - Temporal autocorrelation: lag-1 autocorrelation > 0.5 (smooth, not i.i.d.)
   - Output shape matches expected (T,) per composite
   - Z-scored output has mean near 0 and std near 1
   - Random fallback with temporal smoothing has lag-1 autocorrelation > 0.3

3. **Scroll simulator tests** (`test_scroll_simulator.py`):
   - Output scroll log has non-uniform time intervals and velocities
   - Hero sections have higher mean speed than pricing sections
   - At least some runs produce pauses (speed < 10 px/s for > 0.5s)
   - `analyze_scroll_behavior()` applied to simulated profiles detects multiple signal types (not just `quick_exit`)
   - Revisit probability: over 100 runs, at least 10% produce a revisit
   - Abandonment: over 100 runs, at least 5% stop before page bottom

4. **Integration tests**:
   - Full pipeline run with synthetic brain produces valid `scan_result.json` with `data_quality` meta
   - When brain is synthetic, weak_moments list in output is empty
   - When brain is synthetic, diagnosis strings do not contain brain-signal language
   - `compile_behavior()` with quality_info produces different overall scores than without (gaze-only vs. three-way weighted)

5. **Backward compatibility**:
   - All existing tests in `human/tests/` pass unchanged
   - `compile_behavior()` called without `quality_info` behaves identically to current code
   - `build_scan_result()` called without `quality_info` produces the same JSON schema as before (new fields are additive)

## Dependencies and Blockers

| Dependency | Status | Blocker? |
|------------|--------|----------|
| numpy, scipy.ndimage | Already in use | No |
| `SectionSaliency` from `human/analysis/saliency.py` | Exists, fully implemented | No |
| `ScrollEntry` from `human/capture/models.py` | Exists | No |
| `analyze_scroll_behavior()` from `human/analysis/scroll.py` | Exists | No |
| Real TRIBE calibration data (for validating synthetic-real correlation) | Not yet collected | Blocks validation, not implementation |
| Real user scroll recordings (for HMM-based scroll simulator, Phase 7.2 of research doc) | Not yet collected | Blocks the advanced scroll simulator; lognormal profiles can ship without it |
| Coordination with other agent | Must claim files on issue #1 before editing | Potential sequencing dependency |

All three phases of this plan can be implemented and tested without any new infrastructure or external data. Validation against real data is a separate, later step.

## Estimated Complexity

**Medium-High (M-H)** -- 3 new modules (~150-200 lines each), 6 file modifications (mostly additive parameter threading), 3 test files. The core logic is straightforward (weighted averages, lognormal distributions, gaussian smoothing). The main complexity is the wiring: the synthetic fallback code is duplicated in three places (`app.py`, `modal_scan.py`, `visualization/report.py`) and all three must be updated consistently. No architectural changes to the pipeline flow -- this is a data-quality overlay on the existing structure.

---
