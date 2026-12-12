## Plan: TRIBE v2 Noise Reduction

### Goal

Reduce noise in TRIBE v2 brain composite predictions by replacing Gaussian temporal smoothing with Savitzky-Golay filtering, adding per-timestep confidence estimation from scroll-speed heuristics, suppressing synthetic-fallback detections entirely, and logging per-composite SNR estimates. These four changes address the highest-impact noise sources identified in `docs/research/02-tribe-noise-reduction.md` sections 4, 6, 7, and 8.1 without requiring external ground-truth data or model changes.

### Files to Create/Modify

| File | Action | Purpose |
|------|--------|---------|
| `human/analysis/composites.py` | **Modify** | Replace `gaussian_filter1d` with `savgol_filter`; add `confidence` parameter to `compute_section_means`; add per-composite SNR logging |
| `human/analysis/confidence.py` | **Create** | Scroll-speed-based per-timestep confidence estimation; `estimate_timestep_confidence()` and `compute_scroll_speeds()` |
| `human/analysis/weak_moments.py` | **Modify** | Accept optional `confidence` array; require weak moments to span 2s of high-confidence data |
| `human/config.py` | **Modify** | Add `SMOOTHING_METHOD`, `SAVGOL_WINDOW`, `SAVGOL_POLYORDER`, `CONFIDENCE_SPEED_CENTER`, `CONFIDENCE_SPEED_SCALE`, `SNR_MIN_F_RATIO` constants; add `confidence` field to `CompositeTimeseries` |
| `human/findings.py` | **Modify** | Change `detections_to_findings` and `findings_from_pipeline` to fully drop TRIBE detections when `tribe_real=False` (already does this, but verify `is_reportable` is called consistently) |
| `human/app.py` | **Modify** | Compute confidence from scroll log, pass to `compute_section_means` and `detect_weak_moments`; suppress synthetic fallback detections at the pipeline call site |
| `human/modal_scan.py` | **Modify** | Same changes as `app.py` for the Modal deployment path |
| `human/tests/test_composites.py` | **Create** | Unit tests for Savitzky-Golay smoothing, confidence-weighted means, SNR logging |
| `human/tests/test_confidence.py` | **Create** | Unit tests for confidence estimation from scroll speeds |
| `human/tests/test_weak_moments.py` | **Create** | Unit tests for confidence-aware weak moment detection |

### Step-by-Step Implementation

#### Step 1: Add configuration constants to `human/config.py`

Add new constants for the smoothing method and confidence estimation:

```python
# Signal processing — smoothing method
SMOOTHING_METHOD: Literal["gaussian", "savgol"] = "savgol"
SAVGOL_WINDOW = 5          # window length in TRs (must be odd, >= 5)
SAVGOL_POLYORDER = 2       # polynomial order for Savitzky-Golay

# Confidence estimation
CONFIDENCE_SPEED_CENTER = 300.0   # px/s — sigmoid midpoint
CONFIDENCE_SPEED_SCALE = 50.0     # px/s — sigmoid steepness

# SNR quality gate
SNR_MIN_F_RATIO = 1.5  # below this, flag composite as unreliable
```

Add an optional `confidence` field to `CompositeTimeseries`:

```python
@dataclass(frozen=True)
class CompositeTimeseries:
    attention: object
    engagement: object
    reward: object
    decision: object
    timestamps: object
    confidence: object = None  # ndarray (T,) float32 in [0, 1], or None
```

This is a frozen dataclass, so the new field must have a default. All existing consumers that do not use `confidence` are unaffected.

#### Step 2: Replace Gaussian smoothing with Savitzky-Golay in `human/analysis/composites.py`

In `extract_composites()`, replace lines 61-64:

```python
# Current:
from scipy.ndimage import gaussian_filter1d
sigma_samples = smoothing_sigma / preds.tr
if sigma_samples > 0.5:
    z = gaussian_filter1d(z, sigma=sigma_samples).astype(np.float32)
```

With:

```python
from scipy.signal import savgol_filter

# Savitzky-Golay: window must be odd and >= polyorder + 2
window = max(SAVGOL_WINDOW, 5)
if T >= window:
    z = savgol_filter(z, window_length=window, polyorder=SAVGOL_POLYORDER).astype(np.float32)
```

Keep the import of `gaussian_filter1d` available behind a config check (`SMOOTHING_METHOD == "gaussian"`) so the old method can be used for A/B comparison. The function signature keeps `smoothing_sigma` for backward compatibility but only uses it when `SMOOTHING_METHOD == "gaussian"`.

#### Step 3: Add per-composite SNR logging to `human/analysis/composites.py`

After computing all four composite timeseries and before returning, add an SNR estimation step. For each composite, compute the between-section variance vs. within-section variance (F-ratio) when `section_assignments` are available. Since `extract_composites` does not receive section assignments, add a new standalone function:

```python
def log_composite_snr(
    timeseries: CompositeTimeseries,
    section_assignments: NDArray[np.int32],
    min_f_ratio: float = SNR_MIN_F_RATIO,
) -> dict[CompositeName, float]:
    """Compute and log per-composite F-ratio (between/within section variance).
    
    Returns dict of {composite_name: f_ratio}. Logs a warning for any
    composite with f_ratio below min_f_ratio.
    """
```

This function computes a one-way ANOVA F-statistic per composite using the section assignments as groups. It does not require scipy.stats -- the F-ratio can be computed directly from group means and residuals with numpy. It returns the ratios and logs warnings for unreliable composites.

#### Step 4: Create `human/analysis/confidence.py`

New module with two functions:

**4a. `compute_scroll_speeds`** -- derives per-timestep scroll speed from the scroll log and TRIBE timestamps:

```python
def compute_scroll_speeds(
    scroll_log: list[ScrollEntry],
    timestamps: NDArray[np.float32],
    hemodynamic_delay: float = HEMODYNAMIC_DELAY,
) -> NDArray[np.float32]:
    """Per-TRIBE-timestep scroll speed in px/s.
    
    For each TRIBE timestamp, computes the average scroll speed
    during the 1-second TR window centered on stimulus_time = t - delay.
    """
```

This reuses the same scroll interpolation logic from `section_mapper.py` (`_interpolate_scroll`). To avoid duplication, extract the interpolation into a shared utility or import it. The simplest path: import `_interpolate_scroll` from `section_mapper` (rename to `interpolate_scroll` and make it public).

**4b. `estimate_timestep_confidence`** -- the scroll-speed sigmoid from the research doc section 7.2.1:

```python
def estimate_timestep_confidence(
    scroll_speeds: NDArray[np.float32],
    speed_center: float = CONFIDENCE_SPEED_CENTER,
    speed_scale: float = CONFIDENCE_SPEED_SCALE,
) -> NDArray[np.float32]:
    """Heuristic confidence in [0, 1] per timestep based on scroll speed.
    
    Uses a sigmoid: conf = 1 / (1 + exp((speed - center) / scale)).
    Low speed (content stable) -> high confidence.
    High speed (content blurred) -> low confidence.
    """
```

#### Step 5: Add confidence-weighted section means to `human/analysis/composites.py`

Modify `compute_section_means` to accept an optional `confidence` parameter:

```python
def compute_section_means(
    timeseries: CompositeTimeseries,
    section_assignments: NDArray[np.int32],
    confidence: NDArray[np.float32] | None = None,
) -> dict[int, dict[CompositeName, float]]:
```

When `confidence` is provided, use `weighted_mean = sum(signal * conf) / sum(conf)` instead of `mean()`. When `confidence` is None, behavior is identical to current (unweighted mean). This is backward-compatible.

#### Step 6: Add confidence-aware weak moment detection to `human/analysis/weak_moments.py`

Modify `detect_weak_moments` to accept optional confidence:

```python
def detect_weak_moments(
    timeseries: CompositeTimeseries,
    section_assignments: NDArray[np.int32] | None = None,
    threshold: float = WEAK_MOMENT_THRESHOLD,
    min_duration: float = WEAK_MOMENT_MIN_DURATION,
    confidence: NDArray[np.float32] | None = None,
    min_confidence: float = 0.3,
) -> list[WeakMoment]:
```

Changes:
- When `confidence` is provided, a contiguous run of below-threshold activity only counts as a weak moment if at least `min_duration` seconds of that run have `confidence >= min_confidence`.
- Low-confidence timesteps within a run do not break the run, but they do not count toward the minimum duration.
- The `_find_runs` helper gets a `confidence_mask` parameter (optional boolean array where `True` means high confidence).

#### Step 7: Wire confidence through the pipeline entry points

In `human/app.py` (lines ~148-164) and `human/modal_scan.py` (equivalent section):

```python
from human.analysis.confidence import compute_scroll_speeds, estimate_timestep_confidence

# After extracting composites:
scroll_speeds = compute_scroll_speeds(scroll_log, preds.timestamps)
confidence = estimate_timestep_confidence(scroll_speeds)
section_means = compute_section_means(timeseries, section_assignments, confidence=confidence)
weak_moments = detect_weak_moments(timeseries, section_assignments, confidence=confidence)

# Log SNR:
snr_ratios = log_composite_snr(timeseries, section_assignments)
```

#### Step 8: Verify synthetic fallback suppression in `human/findings.py`

The current code in `detections_to_findings` already skips TRIBE detections when `tribe_real=False` (line 215). And `is_reportable` also checks this. Verify that:
1. `app.py` passes `tribe_real=used_real_tribe` to all downstream consumers.
2. `modal_scan.py` does the same.
3. No code path reports TRIBE findings with the old `confidence=0.5` approach -- they should be fully dropped.

Review `human/analysis/detections/tribe_rules.py` to confirm it respects the `real_tribe` parameter. No code changes expected here if the current gating is correct, but this needs verification during implementation.

#### Step 9: Make `_interpolate_scroll` public in `section_mapper.py`

Rename `_interpolate_scroll` to `interpolate_scroll` (remove underscore prefix) so `confidence.py` can import it without reaching into private internals. Update the one internal call site in `map_timesteps_to_sections`.

### Testing Strategy

**`human/tests/test_composites.py`** (new file):

1. **Savitzky-Golay preserves shape**: Given synthetic sinusoidal timeseries, verify output has same length and dtype.
2. **Savitzky-Golay preserves peaks better than Gaussian**: Create a timeseries with a sharp peak. Verify Savitzky-Golay output peak magnitude is closer to the true peak than Gaussian output.
3. **Short timeseries fallback**: When T < `SAVGOL_WINDOW`, smoothing is skipped gracefully (no crash, returns unsmoothed).
4. **Confidence-weighted means**: Provide hand-computed example. Section with all-high confidence should match unweighted mean. Section with zero confidence on some timesteps should shift the mean toward the high-confidence timesteps.
5. **SNR logging**: Given a timeseries with clear between-section differences, verify F-ratio > 1.5. Given flat noise, verify F-ratio is flagged as unreliable.
6. **Backward compatibility**: Calling `compute_section_means` without confidence produces identical results to current code.

**`human/tests/test_confidence.py`** (new file):

1. **Zero scroll speed -> confidence near 1.0**: Static page should produce maximum confidence.
2. **High scroll speed -> confidence near 0.0**: Speed of 600 px/s should produce confidence below 0.1.
3. **Sigmoid midpoint**: Speed exactly at `CONFIDENCE_SPEED_CENTER` (300 px/s) should produce confidence of 0.5.
4. **Output range**: All values in [0, 1] for any non-negative speed input.
5. **Empty scroll log**: Returns all-ones confidence (no speed data = assume stable).
6. **Monotonicity**: Higher speed always produces lower or equal confidence.

**`human/tests/test_weak_moments.py`** (new file):

1. **No confidence (backward compat)**: Without confidence parameter, detection matches current behavior exactly.
2. **Low-confidence run rejected**: A below-threshold run where all timesteps have confidence < 0.3 is not reported as a weak moment.
3. **Mixed-confidence run**: A 5-second below-threshold run where only 1 second has high confidence is rejected (needs 2 seconds).
4. **High-confidence run accepted**: Normal weak moment detection works when confidence is high throughout.
5. **Pattern classification unchanged**: The `_classify_pattern` function is not affected by confidence (patterns are based on mean z-scores, not confidence).

### Dependencies and Blockers

| Dependency | Status | Blocker? |
|------------|--------|----------|
| numpy | Already in use | No |
| scipy.signal.savgol_filter | scipy already a dependency (ndimage used) | No |
| Scroll log data (ScrollEntry list) | Already captured by Layer 1 | No |
| TRIBE timestamps (TribePrediction) | Already in pipeline output | No |
| Ground-truth fMRI or EEG data | Not collected | Blocks validation of denoising quality, not infrastructure |
| pywt (wavelet denoising) | Not currently a dependency | Blocks medium-term wavelet comparison (Step 6 in research doc 8.2), not this plan |
| Frame sharpness / video frames | Requires video decoding (decord/opencv) | Blocks full confidence model (Section 7.2.1 frame sharpness); scroll-speed-only approach avoids this |

All four immediate changes (Savitzky-Golay, confidence, synthetic suppression, SNR logging) can be built and tested entirely with the existing codebase and synthetic data. No external data, GPU, or new dependencies are required.

### Estimated Complexity

**Medium (M)** -- 1 new module (~80 lines), 4 modifications to existing files (composites, weak_moments, config, pipeline entry points), 3 new test files (~250 lines total), 1 minor rename in section_mapper. No architectural changes. The `CompositeTimeseries` dataclass gains one optional field. All changes are backward-compatible (new parameters default to current behavior).

---
