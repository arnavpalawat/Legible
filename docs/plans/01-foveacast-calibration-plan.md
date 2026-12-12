# Plan: Foveacast Saliency Calibration

## Goal

Add an optional post-inference calibration layer to the Foveacast pipeline so that raw saliency values can be transformed into better-calibrated fixation probability estimates, starting with temperature scaling and diagnostic metrics.

## Files to Create/Modify

| File | Action | Purpose |
|------|--------|---------|
| `human/inference/calibration.py` | **Create** | Calibration module: temperature scaling, Platt scaling, reliability diagram computation, parameter fitting |
| `human/inference/foveacast_runner.py` | **Modify** | Add `calibrate: bool = False` parameter to `predict()` and `predict_all()`; call calibration post-inference |
| `human/analysis/saliency.py` | **Modify** | Thread `calibrate` flag through `analyze_section()` and `analyze_all_sections()` to FoveacastRunner |
| `human/tests/test_calibration.py` | **Create** | Unit tests for calibration transforms and metric computation |
| `human/inference/calibration_params.json` | **Create** | Serialized calibration parameters (temperature T per window); ships with default values, overridden by fitted values |

## Step-by-Step Implementation

### Step 1: Create the calibration module (`human/inference/calibration.py`)

Core new file with: calibration transforms, diagnostic metric computation, and a parameter fitting utility.

**1a. Calibration transforms**

- `apply_temperature(hmap, T)` — sigmoid(logit(hmap) / T)
- `apply_platt(hmap, a, b)` — sigmoid(a * logit(hmap) + b)
- `calibrate_heatmap(hmap, params)` — dispatch based on CalibrationParams.method
- `CalibrationParams` dataclass with method, temperature, platt_a, platt_b

**1b. Parameter loading/saving**

- `load_params()` — load per-window calibration params from JSON, returns defaults (T=1.0) if file missing

**1c. Reliability diagram computation** (diagnostics only)

- `reliability_diagram(predicted, observed, n_bins=15)` — returns bin edges, means, counts, ECE

**1d. Temperature fitting utility**

- `fit_temperature(predicted, observed)` — grid search for optimal T minimizing ECE

### Step 2: Wire calibration into FoveacastRunner

- Add `calibrate: bool = False` parameter to `predict()` and `predict_all()`
- When `calibrate=True`, call `calibration.calibrate_heatmap()` on raw output before returning
- Load params once (lazy, cached on instance) via `load_params()`

### Step 3: Thread `calibrate` flag through analysis layer

- Add `calibrate: bool = False` to `analyze_section()` and `analyze_all_sections()` in saliency.py
- Forward to `runner.predict_all(img, calibrate=calibrate)`

### Step 4: Ship default calibration params

Create `human/inference/calibration_params.json` with T=1.0 for all windows (identity/no-op until real params fitted).

### Step 5: Add diagnostic script for minimum viable validation

Self-diagnostic that runs Foveacast on Whop store crops and reports per-window statistics (mean, std, center vs edge ratio) without requiring ground truth.

## Testing Strategy

1. **Identity test**: `apply_temperature(hmap, T=1.0)` returns input unchanged
2. **Monotonicity test**: Calibration preserves ranking (argmax/argmin unchanged)
3. **Range test**: Output stays in (0, 1) for inputs in (0, 1)
4. **Platt reduces to temperature**: `apply_platt(hmap, a=1/T, b=0)` matches `apply_temperature(hmap, T)`
5. **Reliability diagram**: Perfectly calibrated input produces ECE near 0
6. **fit_temperature**: Recovers known T within tolerance
7. **Integration**: `analyze_section(calibrate=True)` with default params = `calibrate=False`

## Dependencies and Blockers

| Dependency | Status | Blocker? |
|------------|--------|----------|
| numpy | Already in use | No |
| scipy.ndimage | Already imported in saliency.py | No |
| Ground-truth fixation data | Not yet collected | Blocks fitting real T values, not infrastructure |
| BubbleView study | Not started | Blocks validation; $40-450, 1-2 weeks |

Infrastructure can be built and tested entirely without ground-truth data.

## Estimated Complexity

**Medium (M)** — 1 new module (~150 lines), 2 small modifications, 1 test file, 1 JSON config. No architectural changes.
