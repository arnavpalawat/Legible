## Plan: Gaze-Attention Validation Pipeline

### Goal

Build an automated pipeline to validate Foveacast saliency predictions against ground-truth human attention data collected via BubbleView click maps (and optionally webcam eye tracking). The pipeline computes the six standard saliency evaluation metrics (AUC-Judd, sAUC, NSS, CC, SIM, KLD) per page and per time window, produces diagnostic visualizations (side-by-side predicted vs observed heatmaps, reliability diagrams), and outputs a structured validation report that determines whether Foveacast is accurate enough for section-level scoring on Whop store pages.

This directly implements the validation study described in `docs/research/09-gaze-attention-validation.md` Section 11 (Study 1) and the comparison metrics from Section 6, fulfilling a critical gap identified in that research: **we have never validated Foveacast predictions against real attention data on our specific store pages.**

---

### Files to Create/Modify

| File | Action | Purpose |
|------|--------|---------|
| `human/validation/__init__.py` | **Create** | Package init for the validation subpackage |
| `human/validation/metrics.py` | **Create** | Core module: implements AUC-Judd, sAUC, NSS, CC, SIM, KLD computation from predicted saliency maps and ground-truth fixation/click data |
| `human/validation/ground_truth.py` | **Create** | Loaders and converters: reads BubbleView click CSVs and webcam fixation logs, produces smoothed fixation density maps at Foveacast resolution (240x320) |
| `human/validation/comparator.py` | **Create** | Orchestrator: takes a set of page stimuli, runs Foveacast predictions, loads corresponding ground-truth maps, computes all metrics, produces the structured `ValidationReport` |
| `human/validation/bubbleview.py` | **Create** | BubbleView experiment runner: generates blurred stimuli from page screenshots, defines the click-collection protocol spec (for TurkEyes/Prolific integration), and processes raw click logs into density maps |
| `human/validation/schemas.py` | **Create** | Dataclasses for `FixationMap`, `ClickMap`, `ValidationResult` (per-page, per-window), `ValidationReport` (aggregate), and `ValidationConfig` |
| `human/validation/visualize.py` | **Create** | Side-by-side predicted vs ground-truth heatmap overlays, metric bar charts, reliability diagrams |
| `human/tests/test_validation_metrics.py` | **Create** | Unit tests for all six saliency metrics against known analytical solutions |
| `human/tests/test_ground_truth.py` | **Create** | Tests for fixation map construction: Gaussian smoothing, resolution alignment, edge cases (empty click sets, single fixation) |
| `human/tests/test_comparator.py` | **Create** | Integration test: synthetic predicted and ground-truth maps with known metric values |
| `human/inference/foveacast_runner.py` | **Modify** | Add `predict_raw(image, window)` method that returns the unnormalized heatmap (before min-max scaling) for sAUC computation where thresholding on raw logits matters |
| `human/analysis/saliency.py` | **Modify** | Add optional `ground_truth_dir: Path | None` parameter to `analyze_section()` and `analyze_all_sections()` -- when provided, also computes and attaches validation metrics to `SectionSaliency` |

---

### Step-by-Step Implementation

#### Step 1: Define data schemas (`human/validation/schemas.py`)

Create the data structures that the entire validation pipeline passes around.

```python
@dataclass
class ValidationConfig:
    """Configuration for a validation run."""
    stimuli_dir: Path           # directory of page screenshots used as stimuli
    ground_truth_dir: Path      # directory of click/fixation CSVs
    output_dir: Path            # where to write reports and visualizations
    source: Literal["bubbleview", "webcam"]  # ground-truth collection method
    blur_sigma: float = 40.0    # BubbleView blur sigma (px in original resolution)
    bubble_radius: float = 40.0 # BubbleView reveal radius
    fixation_sigma: float = 25.0  # Gaussian kernel sigma for density map smoothing
    min_clicks_per_page: int = 20  # discard pages with fewer clicks
    windows: tuple[str, ...] = ("1s", "3s", "7s")

@dataclass
class FixationDensityMap:
    """A ground-truth attention density map at Foveacast resolution."""
    page_id: str
    window: str | None          # None for BubbleView (no temporal data), "1s"/"3s"/"7s" for webcam
    density: NDArray[np.float32]  # (240, 320), normalized to sum to 1.0
    n_fixations: int            # raw fixation/click count before smoothing
    n_participants: int

@dataclass
class MetricSet:
    """The six standard saliency evaluation metrics."""
    auc_judd: float
    sauc: float
    nss: float
    cc: float
    sim: float
    kld: float

@dataclass
class ValidationResult:
    """Validation result for one page at one time window."""
    page_id: str
    window: str
    metrics: MetricSet
    n_participants: int
    n_fixations: int

@dataclass
class ValidationReport:
    """Aggregate validation results across all pages."""
    results: list[ValidationResult]
    config: ValidationConfig
    aggregate_metrics: MetricSet   # mean across all pages
    per_window_metrics: dict[str, MetricSet]  # mean per window
    pass_threshold: bool           # CC > 0.6 and AUC-Judd > 0.80 (Section 10.3)
    timestamp: str
```

#### Step 2: Implement saliency evaluation metrics (`human/validation/metrics.py`)

Each metric function takes `predicted: NDArray[np.float32]` (shape `(H, W)`, the Foveacast output) and `ground_truth` (either a `FixationDensityMap` density array or a boolean fixation-point array depending on the metric type).

**Location-based metrics** (use binary fixation points):
- `auc_judd(saliency_map, fixation_points)` -- ROC area where fixation locations are positives, non-fixation locations are negatives. Sample 10x as many negatives uniformly. Threshold the saliency map at each unique fixation-location value.
- `sauc(saliency_map, fixation_points, other_fixation_points)` -- Same as AUC-Judd but uses fixation locations from OTHER pages as negatives instead of uniform sampling (corrects for center bias).
- `nss(saliency_map, fixation_points)` -- Z-score the saliency map, then take the mean value at fixation locations.

**Distribution-based metrics** (use density maps):
- `cc(predicted_map, gt_density_map)` -- Pearson correlation between the two maps (both flattened).
- `sim(predicted_map, gt_density_map)` -- Normalize both maps to sum to 1, then compute histogram intersection: `sum(min(P, Q))`.
- `kld(predicted_map, gt_density_map)` -- KL divergence: `sum(Q * log(Q / P + eps))` where Q is ground truth and P is predicted.

Each function should handle edge cases: all-zero maps, single-fixation maps, NaN propagation. Add epsilon guards for log and division.

**Reference implementation approach:** Follow the MIT Saliency Benchmark reference code conventions. The `pysaliency` library could be used as a dependency, but to avoid adding a new dependency, implement the six metrics directly using numpy (they are each 10-20 lines). scipy is already in requirements for `ndimage.label`.

#### Step 3: Build ground-truth loaders (`human/validation/ground_truth.py`)

Two loaders, one per collection method:

**BubbleView loader:**
```python
def load_bubbleview_clicks(csv_path: Path) -> list[tuple[int, int]]:
    """Load (x, y) click coordinates from a BubbleView export CSV.
    Expected columns: participant_id, x, y, timestamp_ms
    """

def clicks_to_density_map(
    clicks: list[tuple[int, int]],
    original_size: tuple[int, int],  # (width, height) of the stimulus image
    sigma: float = 25.0,
) -> NDArray[np.float32]:
    """Smooth clicks with Gaussian kernel, resize to (240, 320), normalize to sum=1."""
```

**Webcam fixation loader:**
```python
def load_webcam_fixations(csv_path: Path) -> list[dict]:
    """Load fixation records: {participant_id, x, y, onset_ms, duration_ms}"""

def fixations_to_temporal_density_maps(
    fixations: list[dict],
    original_size: tuple[int, int],
    windows: tuple[str, ...] = ("1s", "3s", "7s"),
    sigma: float = 25.0,
) -> dict[str, NDArray[np.float32]]:
    """Bin fixations by cumulative time window, produce density map per window."""
```

Both loaders resize the output to `(FOVEACAST_H, FOVEACAST_W)` = (240, 320) using `PIL.Image.resize` or `scipy.ndimage.zoom` to match the Foveacast output resolution.

#### Step 4: BubbleView stimulus preparation (`human/validation/bubbleview.py`)

```python
def generate_blurred_stimulus(
    screenshot_path: Path,
    output_path: Path,
    blur_sigma: float = 40.0,
) -> Path:
    """Apply heavy Gaussian blur to a page screenshot for BubbleView presentation."""

def generate_study_manifest(
    stimuli_dir: Path,
    config: ValidationConfig,
) -> dict:
    """Produce a JSON manifest for TurkEyes/Prolific deployment:
    - List of stimulus image URLs
    - Blur and bubble radius parameters
    - Per-trial time limit (20s)
    - Attention check stimuli (optional)
    """
```

This module prepares the stimuli but does not run the actual crowdsourced study (that happens on TurkEyes/Prolific externally). It outputs a manifest and blurred images; the human researcher uses these with the external platform.

#### Step 5: Comparator orchestrator (`human/validation/comparator.py`)

```python
def validate_page(
    page_id: str,
    screenshot_path: Path,
    ground_truth_path: Path,
    runner: FoveacastRunner,
    config: ValidationConfig,
) -> list[ValidationResult]:
    """Run Foveacast on a page, load ground truth, compute all 6 metrics per window."""

def validate_study(
    config: ValidationConfig,
    runner: FoveacastRunner,
) -> ValidationReport:
    """Run validation across all pages in the study.

    1. Discover stimulus files in config.stimuli_dir
    2. Match each to its ground-truth CSV in config.ground_truth_dir
    3. Call validate_page() for each
    4. Aggregate metrics (mean and std across pages)
    5. Apply pass/fail thresholds: CC > 0.6 AND AUC-Judd > 0.80
    6. Return ValidationReport
    """
```

The pass/fail thresholds come directly from `docs/research/09-gaze-attention-validation.md` Section 10.3.

#### Step 6: Visualization (`human/validation/visualize.py`)

Three visualization outputs, following the existing style in `human/visualization/heatmap.py`:

1. **Side-by-side overlay:** Predicted heatmap (left) vs ground-truth density (right), both overlaid on the original screenshot using `overlay_heatmap()` from the existing `heatmap.py` module.

2. **Metric summary bar chart:** Per-page grouped bars for each metric. Use matplotlib (already in requirements).

3. **Reliability diagram:** For the calibration plan (plan 01) integration -- bin predicted saliency values, plot mean predicted vs mean observed fixation density per bin. This connects to the calibration infrastructure once it exists.

#### Step 7: Wire into the analysis layer (`human/analysis/saliency.py`)

Add an optional validation path so that when ground-truth data is available, `analyze_section()` also computes and attaches validation metrics:

```python
def analyze_section(
    crop: SectionCrop,
    runner: FoveacastRunner,
    elements: list[InteractiveElement],
    ground_truth_dir: Path | None = None,  # NEW optional parameter
) -> SectionSaliency:
```

When `ground_truth_dir` is provided and a matching ground-truth file exists for this section's page, compute `MetricSet` and attach it to `SectionSaliency` via a new optional field:

```python
@dataclass
class SectionSaliency:
    # ... existing fields ...
    validation: MetricSet | None = None  # NEW: populated when ground truth available
```

#### Step 8: Minor `FoveacastRunner` extension

Add `predict_raw()` to expose the pre-normalized heatmap. This is needed because sAUC computation requires thresholding the saliency map at fine granularity, and the min-max normalization in the current `predict()` method can compress the range. The raw output from the ONNX model preserves the full dynamic range.

```python
def predict_raw(self, image: Image.Image, window: TimeWindow = "3s") -> NDArray[np.float32]:
    """Return the raw ONNX output without normalization."""
    sess = self._get_session(window)
    x = self._preprocess(image)
    (heatmap,) = sess.run(["output"], {"input": x})
    return heatmap[0, 0]  # raw values, not min-max scaled
```

Note: Inspect whether the current `predict()` already returns raw model output or applies normalization. Looking at the code, `predict()` returns `heatmap[0, 0]` directly from the ONNX session with no post-processing, so the ONNX model itself handles normalization. If the model outputs are already in [0, 1], `predict_raw()` may be unnecessary -- this needs to be verified empirically by running inference and inspecting output ranges. If the output is already [0, 1] from the model, skip this step.

---

### Testing Strategy

1. **Metric correctness (test_validation_metrics.py):**
   - **Perfect prediction test:** When predicted == ground truth, verify CC = 1.0, SIM = 1.0, KLD ~ 0.0, AUC-Judd = 1.0, NSS >> 0.
   - **Chance-level test:** When predicted is a uniform map, verify AUC-Judd ~ 0.5, NSS ~ 0.0, CC ~ 0.0.
   - **Inverted prediction test:** When predicted is 1 - ground_truth, verify CC = -1.0, AUC-Judd < 0.5.
   - **Center-bias test for sAUC:** A center-biased predicted map scored against center-biased fixations should produce lower sAUC than AUC-Judd (the sAUC correction is working).
   - **Edge cases:** Empty fixation set (should return NaN or raise), single-pixel fixation, all-zero predicted map.

2. **Ground-truth loading (test_ground_truth.py):**
   - **Synthetic click CSV:** Write a CSV with known click positions, verify density map peaks at those locations after smoothing.
   - **Resolution alignment:** Clicks on a 1920x1080 stimulus produce a density map at exactly 240x320.
   - **Temporal binning:** Webcam fixations with known timestamps correctly split into 1s/3s/7s windows.
   - **Normalization:** Density maps sum to 1.0 within floating-point tolerance.

3. **Integration (test_comparator.py):**
   - Mock `FoveacastRunner` to return a known synthetic heatmap.
   - Provide synthetic ground-truth CSVs with known click distributions.
   - Verify `validate_page()` returns `ValidationResult` with metrics matching expected values.
   - Verify `validate_study()` correctly aggregates across multiple pages and applies pass/fail thresholds.

4. **No-ground-truth fallback:**
   - When `ground_truth_dir=None`, `analyze_section()` behaves identically to current behavior (no regression).
   - When ground-truth file is missing for a page, skip validation gracefully with a logged warning.

---

### Dependencies and Blockers

| Dependency | Status | Blocker? |
|------------|--------|----------|
| numpy, scipy | Already in `requirements.txt` | No |
| Pillow | Already in `requirements.txt` | No |
| matplotlib | Already in `requirements.txt` (for TRIBE viz) | No |
| `human/inference/foveacast_runner.py` | Exists, working | No |
| `human/analysis/saliency.py` | Exists, working | No |
| `human/visualization/heatmap.py` | Exists, provides `overlay_heatmap()` | No |
| Plan 01 calibration module | Not yet implemented | No -- validation is independent of calibration, though results feed into calibration fitting |
| **Ground-truth attention data** | **Not collected** | **Yes, blocks actual validation runs** -- but all infrastructure can be built and tested with synthetic data |
| BubbleView study on Prolific/TurkEyes | Not started | Blocks real validation; estimated $200-400 and 1-2 weeks |
| Webcam study on Labvanced/Prolific | Not started | Blocks temporal validation; estimated $300-500 and 2-3 weeks |

**Sequencing note:** This plan produces all code and tests using synthetic data. Once ground-truth data arrives from a BubbleView or webcam study, the pipeline runs end-to-end without code changes -- just point `ValidationConfig.ground_truth_dir` at the collected data.

**Relationship to Plan 01 (Calibration):** Validation results feed directly into calibration. If `validate_study()` reveals systematic bias (e.g., Foveacast overestimates saliency on hero images), the calibration module from Plan 01 can use the ground-truth density maps to fit temperature/Platt parameters. The `ValidationReport.pass_threshold` boolean determines whether Foveacast is usable as-is or needs calibration/replacement.

---

### Estimated Complexity

**Medium-Large (M-L)** -- 6 new modules (~500-700 lines total), 3 test files (~300 lines), 2 small modifications to existing files. No new external dependencies. No architectural changes. The metric implementations are mathematically straightforward but require careful handling of edge cases (epsilon guards, sampling strategies for AUC, kernel size matching for density maps). The BubbleView stimulus preparation is simple image processing. The comparator is orchestration glue.

**Suggested implementation order:**
1. `schemas.py` (10 min) -- data structures first
2. `metrics.py` (45 min) -- core algorithmic work, most testing effort
3. `test_validation_metrics.py` (30 min) -- verify metrics before building on them
4. `ground_truth.py` (30 min) -- loaders and density map construction
5. `test_ground_truth.py` (20 min)
6. `comparator.py` (30 min) -- orchestrator
7. `test_comparator.py` (20 min)
8. `bubbleview.py` (20 min) -- stimulus prep
9. `visualize.py` (30 min) -- visualization outputs
10. Modify `saliency.py` and `foveacast_runner.py` (15 min) -- wire in

Total estimated effort: ~4-5 hours of focused implementation.

---
