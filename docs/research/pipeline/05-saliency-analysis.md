# Layer 2b: Saliency Analysis & Gaze Metrics

## Deep Technical Reference

**Source file:** `/Users/arnavpalawat/code/personal/eeg-peri/human/analysis/saliency.py`
**Dependencies:**
- `/Users/arnavpalawat/code/personal/eeg-peri/human/inference/foveacast_runner.py`
- `/Users/arnavpalawat/code/personal/eeg-peri/human/capture/models.py`
- `/Users/arnavpalawat/code/personal/eeg-peri/human/validation/metrics.py`
- `/Users/arnavpalawat/code/personal/eeg-peri/human/validation/schemas.py`
- `/Users/arnavpalawat/code/personal/eeg-peri/human/validation/ground_truth.py`
- `/Users/arnavpalawat/code/personal/eeg-peri/human/validation/comparator.py`

---

## 1. Module Purpose and Architectural Position

The saliency analysis module (`human/analysis/saliency.py`) sits at Layer 2b of the pipeline, consuming the outputs of Layer 1 (page capture: section crops, interactive element detection) and Layer 2a (Foveacast ONNX inference). Its purpose is to transform raw predicted gaze heatmaps into structured, interpretable metrics that answer the question: "Where does the human eye go on this page section, how focused is that attention, and does it land on conversion-critical elements?"

The module docstring declares three primary responsibilities:

1. **CTA gaze detection** -- determining whether the predicted gaze fixation pattern intersects with the call-to-action bounding box at a statistically meaningful level.
2. **Appeal score** -- computing a composite 0-to-1 score that blends CTA visibility, saliency focus stability, and peak saliency intensity.
3. **Per-window summary statistics** -- producing a structured `WindowResult` for each of the three Foveacast time windows (1-second, 3-second, 7-second).

Beyond these stated goals, the module also computes cross-window aggregate metrics: attention retention, engagement trend, visual complexity, and clarity score. It optionally runs ground-truth validation when BubbleView click CSVs are available.

---

## 2. Imports and External Dependencies

```python
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from numpy.typing import NDArray
from PIL import Image

from human.capture.models import BoundingBox, InteractiveElement, SectionCrop
from scipy import ndimage as _ndimage

from human.inference.foveacast_runner import (
    FOVEACAST_H,
    FOVEACAST_W,
    FoveacastRunner,
    TimeWindow,
)
```

### 2.1 Standard Library Imports

- `logging` -- used to create a module-level logger (`logger = logging.getLogger(__name__)`) for structured diagnostic output at INFO and WARNING levels.
- `dataclasses.dataclass, field` -- the two primary data structures (`WindowResult`, `SectionSaliency`) are both Python dataclasses.
- `pathlib.Path` -- used for filesystem paths to ground-truth CSVs and crop images.

### 2.2 Third-Party Imports

- `numpy` (aliased as `np`) -- the computational backbone. Every heatmap is an `NDArray[np.float32]` of shape `(240, 320)`. All metric computations use NumPy vectorized operations.
- `numpy.typing.NDArray` -- type annotation for typed NumPy arrays.
- `PIL.Image` -- used to open section crop images from disk before passing them into Foveacast.
- `scipy.ndimage` (aliased as `_ndimage`) -- used exclusively for the `label()` function in hotspot detection. The underscore-prefix alias signals it is treated as a private/internal import.

### 2.3 Internal Imports

- `BoundingBox` -- a frozen dataclass with fields `(x, y, width, height)` representing axis-aligned rectangles in page-coordinate pixels. Provides computed properties `x2`, `y2`, `area`, and methods `overlaps()` and `overlap_area()`.
- `InteractiveElement` -- a dataclass representing a clickable page element with fields including `tag`, `text`, `href`, `bbox: BoundingBox`, `section_idx`, `importance_prob` (0-1 float), `conversion_score` (0.0-5.0 float), and optional Whop metadata fields.
- `SectionCrop` -- a frozen dataclass with fields `crop_path: Path`, `section_idx: int`, `original_bbox: BoundingBox`, `scale_x: float`, `scale_y: float`.
- `FOVEACAST_H` -- integer constant `240`, the model input height in pixels.
- `FOVEACAST_W` -- integer constant `320`, the model input width in pixels.
- `FoveacastRunner` -- the ONNX inference wrapper class. Exposes `predict_all(image, calibrate=bool) -> dict[TimeWindow, NDArray[np.float32]]`.
- `TimeWindow` -- a `Literal["1s", "3s", "7s"]` type alias.

---

## 3. Module-Level Constants

```python
CTA_GAZE_THRESHOLD = 1.5
```

### 3.1 CTA_GAZE_THRESHOLD

**Type:** `float`
**Value:** `1.5`
**Purpose:** The multiplicative factor above the section-wide mean saliency that the CTA region's mean saliency must exceed to count as "gaze hits CTA."

The gaze-hit test is:

$$
\text{gaze\_hits\_cta} = \begin{cases}
\text{True} & \text{if } \bar{S}_{\text{CTA}} > \bar{S}_{\text{section}} \times 1.5 \\
\text{False} & \text{otherwise}
\end{cases}
$$

where $\bar{S}_{\text{CTA}}$ is the mean saliency within the CTA bounding box mask and $\bar{S}_{\text{section}}$ is the global mean saliency over the entire heatmap.

This threshold was chosen to require the CTA to attract 50% more attention than the average pixel -- a meaningful signal above the noise floor while remaining achievable for well-designed call-to-action elements. A value of 1.0 would mean "at least average attention," which is too permissive. A value of 2.0 would require double the average, which may be too strict for pages with multiple high-saliency elements.

### 3.2 Implicit Constants from Dependencies

The following constants are imported and used throughout the module:

- `FOVEACAST_H = 240` -- heatmap height dimension.
- `FOVEACAST_W = 320` -- heatmap width dimension.
- `_WINDOWS = ("1s", "3s", "7s")` -- the three time windows (defined in `foveacast_runner.py`).

The heatmap coordinate space is always `(240, 320)`, regardless of the original page section dimensions. The `SectionCrop` dataclass carries `scale_x` and `scale_y` factors that map between original page coordinates and this fixed heatmap resolution.

---

## 4. Data Structures

### 4.1 WindowResult

```python
@dataclass
class WindowResult:
    """Saliency statistics for one time window on one section."""

    window: TimeWindow
    mean: float
    peak: float
    cta_mean: float
    gaze_hits_cta: bool

    # --- Extended metrics ---
    entropy: float = 0.0
    focus_ratio: float = 0.0
    hotspot_count: int = 0
    top_half_ratio: float = 0.0
    left_right_balance: float = 0.5
    edge_attention: float = 0.0
    center_attention: float = 0.0
```

#### 4.1.1 Field Specifications

| Field | Type | Default | Range | Description |
|-------|------|---------|-------|-------------|
| `window` | `TimeWindow` | (required) | `"1s"`, `"3s"`, `"7s"` | Which Foveacast time window this result corresponds to. |
| `mean` | `float` | (required) | `[0.0, 1.0]` | Arithmetic mean of all pixel values in the heatmap. Rounded to 6 decimal places on construction. |
| `peak` | `float` | (required) | `[0.0, 1.0]` | Maximum pixel value in the heatmap. Rounded to 6 decimal places. |
| `cta_mean` | `float` | (required) | `[0.0, 1.0]` or `0.0` | Mean saliency inside the CTA bounding box mask. Set to `0.0` when no CTA is present in the section. |
| `gaze_hits_cta` | `bool` | (required) | `True`/`False` | Whether `cta_mean > mean * CTA_GAZE_THRESHOLD`. Always `False` when no CTA is present. |
| `entropy` | `float` | `0.0` | `[0.0, 1.0]` | Normalized Shannon entropy of the saliency distribution. `0.0` = all attention on one pixel; `1.0` = perfectly uniform attention. |
| `focus_ratio` | `float` | `0.0` | `[0.0, 1.0]` | Fraction of total pixel count that holds 80% of cumulative attention mass. Lower = more focused. |
| `hotspot_count` | `int` | `0` | `[0, +inf)` | Number of distinct connected components in the binary mask of pixels exceeding 50% of peak saliency. |
| `top_half_ratio` | `float` | `0.0` | `[0.0, 1.0]` | Fraction of total saliency mass in the top half of the heatmap. `0.5` = evenly split; `> 0.5` = top-heavy. |
| `left_right_balance` | `float` | `0.5` | `[0.0, 1.0]` | Fraction of total saliency mass in the right half. `0.0` = all left; `1.0` = all right; `0.5` = balanced. |
| `edge_attention` | `float` | `0.0` | `[0.0, 1.0]` | Mean saliency value within the outer 10% border strip of the heatmap. High values suggest content is being cut off at edges. |
| `center_attention` | `float` | `0.0` | `[0.0, 1.0]` | Mean saliency value within the center 50% area of the heatmap (the region from `h/4` to `3h/4` vertically and `w/4` to `3w/4` horizontally). |

#### 4.1.2 Semantic Interpretation

A `WindowResult` captures the gaze prediction for a single section at a single point in the temporal viewing sequence. The three windows model how attention evolves:

- **1s window:** Initial fixation pattern. Where the eye lands first. Heavily influenced by visual salience, contrast, faces, text.
- **3s window:** Mid-duration fixation. Attention has had time to explore; reading and comprehension begin.
- **7s window:** Extended viewing. Represents deliberate engagement rather than reflexive salience capture.

The extended metrics collectively describe the spatial geometry of attention: how scattered (entropy), how concentrated (focus_ratio), how many distinct peaks (hotspot_count), and the directional distribution (top/bottom, left/right, edge/center).

### 4.2 SectionSaliency

```python
@dataclass
class SectionSaliency:
    """Full saliency analysis for one section crop."""

    section_idx: int
    windows: dict[TimeWindow, WindowResult] = field(default_factory=dict)
    appeal_score: float = 0.0

    # --- Cross-window metrics ---
    attention_retention: float = 0.0
    engagement_trend: str = ""
    visual_complexity: float = 0.0
    clarity_score: float = 0.0

    # --- Cached raw heatmaps ---
    heatmaps: dict[str, object] | None = None

    # --- Validation ---
    validation: "MetricSet | None" = None
```

#### 4.2.1 Field Specifications

| Field | Type | Default | Range | Description |
|-------|------|---------|-------|-------------|
| `section_idx` | `int` | (required) | `[0, N)` | Zero-based index identifying which page section this analysis covers. |
| `windows` | `dict[TimeWindow, WindowResult]` | `{}` | Up to 3 entries | Maps each time window key to its full `WindowResult`. |
| `appeal_score` | `float` | `0.0` | `[0.0, 1.0]` | Composite score blending CTA visibility, focus stability, and peak saliency. |
| `attention_retention` | `float` | `0.0` | `[0.0, +inf)` | Ratio of 7s mean saliency to 1s mean saliency. Values > 1.0 indicate the section gains attention over time; < 1.0 indicates attention decay. |
| `engagement_trend` | `str` | `""` | `"growing"`, `"stable"`, `"declining"`, `"flat"` | Categorical classification of attention trajectory. |
| `visual_complexity` | `float` | `0.0` | `[0.0, 1.0]` | Average normalized entropy across all time windows. Higher = more visually complex / scattered attention. |
| `clarity_score` | `float` | `0.0` | `[0.0, 1.0]` | Inverse of average focus_ratio across windows. Higher = clearer visual hierarchy. |
| `heatmaps` | `dict[str, object] \| None` | `None` | 3 entries or `None` | Cached raw heatmap arrays keyed by window string. Type annotation says `object` but runtime values are `NDArray[np.float32]` of shape `(240, 320)`. |
| `validation` | `MetricSet \| None` | `None` | 6-metric struct or `None` | When ground truth is available, holds AUC-Judd, sAUC, NSS, CC, SIM, and KLD scores. |

#### 4.2.2 Heatmap Caching Strategy

The `heatmaps` field stores the raw ONNX inference outputs to avoid redundant re-inference. This is critical because:

1. Each ONNX session run takes approximately 50ms per crop per window (150ms total for all three windows).
2. Downstream modules (e.g., visualization, validation comparisons, ROI overlays) may need the raw heatmaps.
3. The heatmaps are float32 arrays of shape `(240, 320)`, consuming approximately `240 * 320 * 4 = 307,200 bytes = ~300 KB` per heatmap, or ~900 KB for all three windows per section.

The type annotation `dict[str, object] | None` is deliberately loose -- the actual values are `NDArray[np.float32]`, but the annotation avoids importing NumPy types into the dataclass field declaration (which would create a circular dependency concern). The `None` default means heatmaps are not retained unless the caller opts in by passing them during construction.

#### 4.2.3 Validation MetricSet

The `MetricSet` dataclass (from `human/validation/schemas.py`) carries six standard MIT Saliency Benchmark metrics:

```python
@dataclass
class MetricSet:
    auc_judd: float   # AUC-Judd: Area Under ROC Curve, Judd variant
    sauc: float       # Shuffled AUC: center-bias corrected
    nss: float        # Normalized Scanpath Saliency
    cc: float         # Pearson Correlation Coefficient
    sim: float        # Similarity (histogram intersection)
    kld: float        # Kullback-Leibler Divergence
```

This is populated only when `ground_truth_dir` is provided to `analyze_section()` and a matching CSV file exists. The 3-second window heatmap is used as the representative prediction for validation comparison.

---

## 5. Private Helper Functions

### 5.1 `_cta_mask()`

```python
def _cta_mask(
    cta_bbox: BoundingBox,
    section_crop: SectionCrop,
) -> NDArray[np.bool_]:
```

**Purpose:** Creates a boolean mask of shape `(FOVEACAST_H, FOVEACAST_W)` = `(240, 320)` that marks which pixels in the heatmap correspond to the CTA bounding box in the original page.

**Algorithm:**

1. Initialize a zero-filled boolean array of shape `(240, 320)`.
2. Extract the original section bounding box from `section_crop.original_bbox`.
3. Extract the scale factors `sx = section_crop.scale_x` and `sy = section_crop.scale_y`. These represent `crop_width / original_width` and `crop_height / original_height` respectively.
4. Transform the CTA's page-coordinate bounding box into heatmap-space coordinates:

$$
x_1 = \lfloor (B_{\text{CTA}}.x - B_{\text{orig}}.x) \times s_x \rfloor
$$

$$
y_1 = \lfloor (B_{\text{CTA}}.y - B_{\text{orig}}.y) \times s_y \rfloor
$$

$$
x_2 = \lfloor x_1 + B_{\text{CTA}}.w \times s_x \rfloor
$$

$$
y_2 = \lfloor y_1 + B_{\text{CTA}}.h \times s_y \rfloor
$$

where $B_{\text{CTA}}.(x, y, w, h)$ are the CTA bounding box fields and $B_{\text{orig}}.(x, y)$ is the top-left corner of the original section in page coordinates.

5. Clamp all coordinates to `[0, FOVEACAST_W]` for x-coordinates and `[0, FOVEACAST_H]` for y-coordinates:

$$
x_1 = \max(0, \min(x_1, 320))
$$

$$
x_2 = \max(0, \min(x_2, 320))
$$

$$
y_1 = \max(0, \min(y_1, 240))
$$

$$
y_2 = \max(0, \min(y_2, 240))
$$

6. If the clamped rectangle has positive area (`x2 > x1` and `y2 > y1`), set `mask[y1:y2, x1:x2] = True`.
7. Return the mask.

**Edge Cases:**
- If the CTA is entirely outside the section crop (after coordinate transformation), the mask remains all-False.
- If the CTA partially overlaps the crop boundaries, only the overlapping portion is marked True.
- Integer truncation via `int()` means sub-pixel precision is lost, but at 240x320 resolution this represents at most a ~1px error.

**Return type:** `NDArray[np.bool_]` of shape `(240, 320)`.

### 5.2 `_find_primary_cta()`

```python
def _find_primary_cta(
    section_idx: int,
    elements: list[InteractiveElement],
) -> InteractiveElement | None:
```

**Purpose:** Selects the single most important interactive element within a given section to serve as the "primary CTA" for gaze hit testing.

**Algorithm:**

1. Filter the global elements list to those matching `section_idx` AND having `conversion_score > 0`. This eliminates:
   - Elements in other sections (different `section_idx`).
   - Elements with no conversion relevance (`conversion_score == 0`).
   - Elements with `section_idx == None` (unmatched elements).

2. If no candidates survive filtering, return `None`.

3. Otherwise, return the candidate that maximizes the tuple `(importance_prob, conversion_score)`. Python's tuple comparison means `importance_prob` is the primary sort key, with `conversion_score` as the tiebreaker.

**Sorting semantics:** `importance_prob` is a 0-1 float representing the probability that this element is "important" (output of a classifier). `conversion_score` is a 1.0-5.0 scale rating how conversion-relevant the element is. The function picks the element most likely to be important and most conversion-relevant.

**Return type:** `InteractiveElement | None`.

### 5.3 `_compute_appeal()`

```python
def _compute_appeal(windows: dict[TimeWindow, WindowResult]) -> float:
```

**Purpose:** Computes the composite appeal score from all window results.

**Formula:**

$$
\text{appeal} = 0.5 \times V_{\text{CTA}} + 0.3 \times F_{\text{saliency}} + 0.2 \times P_{\text{peak}}
$$

where each component is defined as follows:

#### 5.3.1 CTA Visibility Component ($V_{\text{CTA}}$)

$$
V_{\text{CTA}} = \begin{cases}
\frac{\sum_{w \in W} \mathbb{1}[\text{gaze\_hits\_cta}(w)]}{|W|} & \text{if any window has } \bar{S}_{\text{CTA}} > 0 \\
0.5 & \text{otherwise (no CTA present)}
\end{cases}
$$

The "has CTA" check examines whether any window result has a nonzero `cta_mean` value. If a CTA exists, `V_{\text{CTA}}` is the fraction of time windows where the gaze hit the CTA (0/3, 1/3, 2/3, or 3/3). If no CTA exists in the section, the component receives a neutral score of 0.5 so that CTA-less sections are not penalized or boosted.

**Possible values when CTA exists:** `0.0`, `0.333`, `0.667`, `1.0`.

#### 5.3.2 Saliency Focus Component ($F_{\text{saliency}}$)

$$
\bar{\mu} = \frac{1}{|W|} \sum_{w \in W} \bar{S}_w
$$

$$
\text{CV} = \frac{\sigma(\{\bar{S}_w\}_{w \in W})}{\bar{\mu}}
$$

$$
F_{\text{saliency}} = \max(0, 1 - \text{CV})
$$

where $\bar{S}_w$ is the `mean` field of `WindowResult` for window $w$, $\sigma$ is the sample standard deviation, and CV is the coefficient of variation.

**Interpretation:** If the mean saliency is stable across all three time windows (low CV), the focus score approaches 1.0. If the mean saliency swings wildly between windows, the CV is large and the focus score approaches 0.0.

**Guard clause:** If $\bar{\mu} < 10^{-6}$ (essentially zero mean saliency across all windows), `focus` is set to `0.0` to avoid division by zero.

#### 5.3.3 Peak Saliency Component ($P_{\text{peak}}$)

$$
P_{\text{peak}} = \max_{w \in W} \text{peak}(w)
$$

Since heatmap values are in $[0, 1]$, $P_{\text{peak}} \in [0, 1]$ naturally.

#### 5.3.4 Weight Justification

| Component | Weight | Rationale |
|-----------|--------|-----------|
| CTA visibility | 0.5 | Conversion intent is the primary business objective; half the score depends on whether the gaze reaches the CTA. |
| Saliency focus | 0.3 | Stable attention indicates clear visual hierarchy; scattered attention suggests competing elements. |
| Peak saliency | 0.2 | High peak values indicate at least one region with strong visual pull. |

#### 5.3.5 Final Clipping and Rounding

$$
\text{appeal\_score} = \text{round}(\text{clip}(\text{appeal}, 0.0, 1.0), 4)
$$

The `np.clip` ensures the result stays in $[0, 1]$ (defensive, since the weighted sum of bounded components is already bounded). Rounding to 4 decimal places provides sufficient precision for downstream ranking without spurious precision.

**Return type:** `float` in $[0.0, 1.0]$.

### 5.4 `_compute_extended_metrics()`

```python
def _compute_extended_metrics(hmap: NDArray[np.float32]) -> dict:
```

**Purpose:** Computes seven spatial attention metrics from a single heatmap array.

**Input:** A 2D float32 array of shape `(H, W)` where `H = 240` and `W = 320` in practice.

**Returns:** A dictionary with keys `"entropy"`, `"focus_ratio"`, `"hotspot_count"`, `"top_half_ratio"`, `"left_right_balance"`, `"edge_attention"`, `"center_attention"`.

#### 5.4.1 Entropy Calculation

**Step 1: Compute total mass with epsilon guard.**

$$
T = \sum_{i,j} S_{i,j} + 10^{-10}
$$

The epsilon ($10^{-10}$) prevents division by zero when the heatmap is entirely zero.

**Step 2: Normalize heatmap to probability distribution.**

$$
P_{i,j} = \frac{S_{i,j}}{T}
$$

**Step 3: Flatten and filter.**

The probability array is flattened to 1D. Only entries where $P_k > 10^{-10}$ are retained as the `nonzero` subset. This avoids computing $\log_2(0)$.

**Step 4: Compute Shannon entropy.**

$$
H = -\sum_{k \in \text{nonzero}} P_k \log_2(P_k)
$$

**Step 5: Normalize to [0, 1].**

$$
H_{\max} = \log_2(H \times W) = \log_2(240 \times 320) = \log_2(76800) \approx 16.228
$$

$$
H_{\text{norm}} = \frac{H}{H_{\max}}
$$

**Interpretation:**
- $H_{\text{norm}} = 0$: All attention concentrated on a single pixel (or zero everywhere). Perfect focus.
- $H_{\text{norm}} = 1$: Attention perfectly uniform across all 76,800 pixels. Maximum scatter.
- Typical web page sections produce values in the range $[0.6, 0.95]$.

**Edge case:** If `len(nonzero) == 0` (all probabilities below epsilon), entropy is set to `0.0`.

#### 5.4.2 Focus Ratio Calculation

**Step 1: Sort pixel values in descending order.**

$$
\text{sorted\_vals} = \text{sort\_descending}(\text{flatten}(S))
$$

**Step 2: Compute cumulative sum.**

$$
C_k = \sum_{i=0}^{k} \text{sorted\_vals}_i
$$

**Step 3: Find the threshold index where cumulative sum first reaches 80% of total mass.**

$$
k^* = \min\{k : C_k \geq 0.8 \times T\}
$$

This uses `np.searchsorted(cumsum, total * 0.8)` which performs binary search on the sorted cumulative array.

**Step 4: Compute ratio.**

$$
\text{focus\_ratio} = \frac{k^* + 1}{H \times W}
$$

**Interpretation:**
- $\text{focus\_ratio} = 0.01$: Only 1% of pixels hold 80% of attention. Extremely focused.
- $\text{focus\_ratio} = 0.80$: 80% of pixels hold 80% of attention. Essentially uniform (unfocused).
- Lower values indicate stronger visual hierarchy.

The `+1` offset converts from zero-indexed to count (the index $k^*$ is the position of the threshold element, so $k^* + 1$ elements are needed).

#### 5.4.3 Hotspot Count

**Step 1: Check if peak saliency is meaningful.**

$$
\text{peak\_val} = \max(S)
$$

If $\text{peak\_val} \leq 0.01$, hotspot_count is set to `0` (the heatmap is essentially blank).

**Step 2: Create binary mask at 50% of peak.**

$$
B_{i,j} = \begin{cases} 1 & \text{if } S_{i,j} > 0.5 \times \text{peak\_val} \\ 0 & \text{otherwise} \end{cases}
$$

**Step 3: Connected component labeling.**

Using `scipy.ndimage.label(binary)`, which applies 4-connectivity (or 8-connectivity with default structuring element -- scipy's default uses a cross-shaped structure element for `label()`, which is effectively 4-connectivity in 2D). Each distinct connected region of True pixels receives a unique integer label. The function returns `(labeled_array, num_features)`.

$$
\text{hotspot\_count} = \text{num\_features}
$$

**Interpretation:**
- 1 hotspot: Single dominant attention center.
- 2-3 hotspots: Competition between a few salient elements.
- 4+ hotspots: Highly fragmented attention, possibly cluttered layout.

#### 5.4.4 Top-Half Ratio

**Step 1: Split heatmap horizontally at the midpoint.**

$$
S_{\text{top}} = S[0 : \lfloor H/2 \rfloor, :]
$$

$$
S_{\text{bottom}} = S[\lfloor H/2 \rfloor :, :]
$$

For $H = 240$, the split is at row 120.

**Step 2: Compute ratio.**

$$
\text{top\_half\_ratio} = \frac{\sum S_{\text{top}}}{T}
$$

where $T$ is the epsilon-guarded total from the entropy calculation.

**Interpretation:**
- $\text{top\_half\_ratio} = 0.5$: Attention evenly distributed vertically.
- $\text{top\_half\_ratio} > 0.5$: Top-heavy attention. For web pages, this is common for hero sections.
- $\text{top\_half\_ratio} < 0.5$: Bottom-heavy attention. May indicate the CTA or key content is in the lower portion.

**Note:** The `bot_sum` variable is computed but never directly used in the return value. It is available for potential future ratio calculations but currently only `top_sum / total` is returned.

#### 5.4.5 Left-Right Balance

**Step 1: Split heatmap vertically at the midpoint.**

$$
S_{\text{left}} = S[:, 0 : \lfloor W/2 \rfloor]
$$

$$
S_{\text{right}} = S[:, \lfloor W/2 \rfloor :]
$$

For $W = 320$, the split is at column 160.

**Step 2: Compute balance.**

$$
\text{left\_right\_balance} = \frac{\sum S_{\text{right}}}{T}
$$

**Interpretation:**
- $0.5$: Perfectly balanced left-right attention.
- $> 0.5$: Right-biased attention.
- $< 0.5$: Left-biased attention.

**Design note:** Despite the name `left_right_balance`, the value actually represents the right-side fraction. The left-side fraction is implicitly $1 - \text{left\_right\_balance}$ (minus the epsilon correction, which is negligible). The `left_sum` variable is computed but not directly used in the return value.

#### 5.4.6 Edge Attention

**Step 1: Compute border width.**

$$
b = \max\left(1, \lfloor 0.1 \times \min(H, W) \rfloor\right)
$$

For $H = 240, W = 320$: $b = \max(1, \lfloor 0.1 \times 240 \rfloor) = \max(1, 24) = 24$.

The border is 24 pixels wide on all four sides.

**Step 2: Create edge mask.**

A boolean mask of shape `(H, W)` initialized to all-False. Then set to True in four strips:
- Top strip: rows `[0, b)` = `[0, 24)`, all columns.
- Bottom strip: rows `[-b, end)` = `[216, 240)`, all columns.
- Left strip: all rows, columns `[0, b)` = `[0, 24)`.
- Right strip: all rows, columns `[-b, end)` = `[296, 320)`.

These strips overlap at the four corners, but since it is a boolean mask, the overlap is harmless.

**Step 3: Compute mean saliency in edge region.**

$$
\text{edge\_attention} = \frac{\sum_{(i,j) \in \text{edge}} S_{i,j}}{|\text{edge}|}
$$

where $|\text{edge}|$ is the number of True pixels in the mask.

**Interpretation:** High edge_attention suggests the gaze is drawn to the periphery of the section crop, which could indicate that important content is being cut off at section boundaries or that border decorations are distracting.

**Guard clause:** If `edge_mask.any()` is False (impossible given the min border of 1px, but defensive), returns `0.0`.

#### 5.4.7 Center Attention

**Step 1: Compute center region bounds.**

$$
c_h = \lfloor H/4 \rfloor, \quad c_w = \lfloor W/4 \rfloor
$$

For $H = 240, W = 320$: $c_h = 60, c_w = 80$.

**Step 2: Extract center region.**

$$
S_{\text{center}} = S[c_h : H - c_h, \; c_w : W - c_w] = S[60:180, 80:240]
$$

This is the center 50% of the area: 120 rows by 160 columns = 19,200 pixels (exactly 25% of 76,800 total pixels). Note: "center 50% of area" in the docstring actually means 50% in each dimension, yielding 25% of total pixel count. However, the code comment says "center 50% area" -- this is the region that spans the middle 50% of height and middle 50% of width.

**Step 3: Compute mean.**

$$
\text{center\_attention} = \frac{\sum S_{\text{center}}}{|S_{\text{center}}|}
$$

**Interpretation:** High center_attention indicates attention is concentrated in the middle of the section, which is typical for well-structured content with centered headings, images, or CTAs.

#### 5.4.8 Return Value Rounding

All returned float values are rounded:
- `entropy`: 4 decimal places
- `focus_ratio`: 4 decimal places
- `top_half_ratio`: 4 decimal places
- `left_right_balance`: 4 decimal places
- `edge_attention`: 6 decimal places
- `center_attention`: 6 decimal places
- `hotspot_count`: integer (no rounding needed)

The edge and center attention values get 6 decimal places because they are raw means of float32 heatmap values that may be very small.

---

## 6. Primary Analysis Functions

### 6.1 `analyze_section()`

```python
def analyze_section(
    crop: SectionCrop,
    runner: FoveacastRunner,
    elements: list[InteractiveElement],
    ground_truth_dir: Path | None = None,
    *,
    calibrate: bool = False,
) -> SectionSaliency:
```

**Purpose:** The core single-section analysis function. Takes one section crop, runs Foveacast inference on all three time windows, computes per-window metrics and cross-window aggregates, optionally validates against ground truth, and returns a fully populated `SectionSaliency`.

#### 6.1.1 Parameters

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `crop` | `SectionCrop` | (required) | The section crop to analyze. Must have a valid `crop_path` pointing to an image file. |
| `runner` | `FoveacastRunner` | (required) | Pre-initialized ONNX inference runner. Shared across sections for session reuse. |
| `elements` | `list[InteractiveElement]` | (required) | All interactive elements detected on the page. Filtered internally to this section. |
| `ground_truth_dir` | `Path \| None` | `None` | Directory containing BubbleView click CSV files for validation. |
| `calibrate` | `bool` | `False` | Keyword-only. Whether to apply post-inference calibration to heatmaps. |

#### 6.1.2 Execution Flow

**Phase 1: Image Loading and Inference**

```python
img = Image.open(crop.crop_path)
heatmaps = runner.predict_all(img, calibrate=calibrate)
```

1. Opens the crop image from disk using PIL. The image at `crop.crop_path` has already been resized to `320x240` during the capture phase.
2. Calls `FoveacastRunner.predict_all()`, which:
   a. Preprocesses the image once: converts to RGB, resizes to `(320, 240)`, converts to float32, transposes to `(3, H, W)`, and adds a batch dimension to get `(1, 3, 240, 320)`.
   b. Runs the preprocessed tensor through all three ONNX sessions (`1s`, `3s`, `7s`).
   c. If `calibrate=True`, applies post-inference calibration using stored parameters.
   d. Returns `{TimeWindow: NDArray[np.float32]}` where each array is `(240, 320)`.

**Phase 2: CTA Identification and Mask Construction**

```python
cta = _find_primary_cta(crop.section_idx, elements)
cta_m = _cta_mask(cta.bbox, crop) if cta else None
```

1. Finds the primary CTA element in this section (highest importance_prob, breaking ties with conversion_score).
2. If a CTA exists, constructs the boolean mask mapping its bounding box into heatmap coordinates.
3. If no CTA exists, `cta_m` is `None`.

**Phase 3: Per-Window Metric Computation**

For each window `w` and its heatmap `hmap` in the `heatmaps` dictionary:

```python
section_mean = float(hmap.mean())
peak = float(hmap.max())
```

The section mean is the arithmetic mean of all 76,800 pixels. The peak is the single maximum value.

**CTA gaze detection:**

```python
if cta_m is not None and cta_m.any():
    cta_mean = float(hmap[cta_m].mean())
    hits = cta_mean > section_mean * CTA_GAZE_THRESHOLD
else:
    cta_mean = 0.0
    hits = False
```

If a CTA mask exists and has at least one True pixel:
- `cta_mean` = mean saliency within the CTA region.
- `hits` = True if `cta_mean > section_mean * 1.5`.

The double guard (`cta_m is not None` AND `cta_m.any()`) handles the case where the CTA bounding box is entirely outside the crop after coordinate transformation (resulting in an all-False mask).

**Extended metrics:**

```python
ext = _compute_extended_metrics(hmap)
```

Computes all seven spatial metrics (entropy, focus_ratio, hotspot_count, top_half_ratio, left_right_balance, edge_attention, center_attention).

**WindowResult construction:**

```python
windows[w] = WindowResult(
    window=w,
    mean=round(section_mean, 6),
    peak=round(peak, 6),
    cta_mean=round(cta_mean, 6),
    gaze_hits_cta=hits,
    entropy=ext["entropy"],
    focus_ratio=ext["focus_ratio"],
    hotspot_count=ext["hotspot_count"],
    top_half_ratio=ext["top_half_ratio"],
    left_right_balance=ext["left_right_balance"],
    edge_attention=ext["edge_attention"],
    center_attention=ext["center_attention"],
)
```

All float values from the basic metrics are rounded to 6 decimal places. Extended metrics arrive pre-rounded from `_compute_extended_metrics()`.

**Phase 4: SectionSaliency Construction and Appeal Score**

```python
result = SectionSaliency(
    section_idx=crop.section_idx,
    windows=windows,
    heatmaps=heatmaps,
)
result.appeal_score = _compute_appeal(windows)
```

The `SectionSaliency` is constructed with the windows dict and raw heatmaps cached. The appeal score is then computed and assigned.

**Phase 5: Cross-Window Metrics**

**Attention Retention:**

```python
w1 = windows.get("1s")
w7 = windows.get("7s")
if w1 and w7 and w1.mean > 0.001:
    result.attention_retention = round(w7.mean / w1.mean, 3)
```

$$
\text{attention\_retention} = \frac{\bar{S}_{7s}}{\bar{S}_{1s}}
$$

This is only computed when both the 1-second and 7-second windows exist in the results AND the 1-second mean exceeds `0.001` (to avoid division by near-zero values).

**Rounding:** 3 decimal places.

**Guard value:** If the conditions are not met, `attention_retention = 0.0` and `engagement_trend = "flat"`.

**Engagement Trend Classification:**

$$
\text{engagement\_trend} = \begin{cases}
\text{"growing"} & \text{if } \text{attention\_retention} > 1.3 \\
\text{"declining"} & \text{if } \text{attention\_retention} < 0.5 \\
\text{"stable"} & \text{otherwise (} 0.5 \leq \text{retention} \leq 1.3 \text{)} \\
\text{"flat"} & \text{if retention could not be computed}
\end{cases}
$$

| Retention Range | Label | Interpretation |
|----------------|-------|----------------|
| $> 1.3$ | `"growing"` | The 7s mean is 30% higher than the 1s mean. The section actively gains viewer attention over time. |
| $[0.5, 1.3]$ | `"stable"` | Attention holds reasonably steady. Normal for most page sections. |
| $< 0.5$ | `"declining"` | The 7s mean is less than half the 1s mean. Attention drops sharply; viewers disengage. |
| N/A | `"flat"` | Insufficient data to compute retention (missing windows or near-zero 1s mean). |

**Note on threshold values:** The asymmetry between the thresholds (1.3 for growing vs 0.5 for declining) reflects that attention naturally decays over time -- it takes a significant lift (30%) to be classified as growing, but only a moderate drop (50% loss) to be classified as declining. The "stable" band is wide, covering a 2.6x range.

**Visual Complexity:**

```python
entropies = [wr.entropy for wr in windows.values()]
result.visual_complexity = round(sum(entropies) / len(entropies), 4) if entropies else 0.0
```

$$
\text{visual\_complexity} = \frac{1}{|W|} \sum_{w \in W} H_{\text{norm}}(w)
$$

Simple arithmetic mean of the normalized entropy values across all time windows. Since entropy measures attention scatter, averaging it gives a window-independent measure of how visually complex the section is.

**Clarity Score:**

```python
focus_ratios = [wr.focus_ratio for wr in windows.values()]
avg_focus = sum(focus_ratios) / len(focus_ratios) if focus_ratios else 1.0
result.clarity_score = round(max(0.0, 1.0 - avg_focus), 4)
```

$$
\text{clarity\_score} = \max\left(0, \; 1 - \frac{1}{|W|} \sum_{w \in W} \text{focus\_ratio}(w)\right)
$$

**Interpretation:** Focus ratio measures what fraction of pixels hold 80% of the attention. A small focus ratio means attention is concentrated on a few pixels (clear hierarchy). The clarity score inverts this: `1 - small_number = large_number = high clarity`.

- `clarity_score = 0.95`: Only 5% of pixels hold 80% of attention. Very clear hierarchy.
- `clarity_score = 0.20`: 80% of pixels hold 80% of attention. No clear focal point.
- `clarity_score = 0.0`: Focus ratio is 1.0 (uniform attention). No hierarchy whatsoever.

**Default value when no focus ratios available:** `avg_focus = 1.0`, yielding `clarity_score = 0.0`.

**Phase 6: Optional Ground Truth Validation**

```python
if ground_truth_dir is not None:
    gt_path = ground_truth_dir / f"{crop.crop_path.stem}.csv"
    if gt_path.exists():
        # ...
```

The validation path is triggered only when:
1. `ground_truth_dir` is provided (not `None`).
2. A CSV file exists whose stem matches the crop image filename stem.

**Validation sub-steps:**

1. **Import validation modules** (deferred imports to avoid loading heavy dependencies when validation is not needed):
   - `build_bubbleview_density` from `human.validation.ground_truth` -- converts raw BubbleView click CSVs into smoothed fixation density maps.
   - `compute_all_metrics` from `human.validation.metrics` -- computes all six MIT Saliency Benchmark metrics.
   - `_density_to_fixation_points` from `human.validation.comparator` -- converts a continuous density map into a binary fixation point map.

2. **Build ground truth density:**
   ```python
   gt = build_bubbleview_density(gt_path, img.size, min_clicks=1)
   ```
   Requires at least 1 click to produce a valid density map.

3. **Select representative prediction:**
   ```python
   pred = heatmaps.get("3s")
   ```
   The 3-second window is used as the representative prediction for validation. This is a reasonable choice as it represents the mid-duration viewing pattern, neither the reflexive first-look (1s) nor the extended deliberation (7s).

4. **Convert density to fixation points:**
   ```python
   fix_pts = _density_to_fixation_points(gt.density)
   ```
   Produces a boolean array of shape `(240, 320)` marking the locations of fixation peaks.

5. **Compute all six metrics:**
   ```python
   result.validation = compute_all_metrics(
       saliency_map=pred,
       fixation_points=fix_pts,
       gt_density_map=gt.density,
   )
   ```
   Returns a `MetricSet` with `auc_judd`, `sauc`, `nss`, `cc`, `sim`, `kld`.

6. **Error handling:** The entire validation block is wrapped in a try/except that catches any exception, logs a warning with traceback, and continues. Validation failure does not block the main analysis.

**Phase 7: Logging**

```python
logger.info(
    "Section %d: appeal=%.3f, clarity=%.3f, trend=%s, CTA gaze=%s",
    crop.section_idx,
    result.appeal_score,
    result.clarity_score,
    result.engagement_trend,
    {w: r.gaze_hits_cta for w, r in windows.items()},
)
```

Logs a summary line at INFO level showing the section index, appeal score, clarity score, engagement trend, and a dictionary of CTA gaze hits per window.

**Return type:** `SectionSaliency`.

### 6.2 `analyze_all_sections()`

```python
def analyze_all_sections(
    crops: list[SectionCrop],
    runner: FoveacastRunner,
    elements: list[InteractiveElement],
    ground_truth_dir: Path | None = None,
    *,
    calibrate: bool = False,
    max_workers: int = 4,
) -> list[SectionSaliency]:
```

**Purpose:** Batch-processes all section crops with optional thread-based parallelism.

#### 6.2.1 Parameters

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `crops` | `list[SectionCrop]` | (required) | All section crops to analyze. |
| `runner` | `FoveacastRunner` | (required) | Shared inference runner instance. |
| `elements` | `list[InteractiveElement]` | (required) | All page elements (filtered per-section internally). |
| `ground_truth_dir` | `Path \| None` | `None` | Optional ground truth directory. |
| `calibrate` | `bool` | `False` | Keyword-only. Apply calibration to heatmaps. |
| `max_workers` | `int` | `4` | Keyword-only. Maximum thread pool size. |

#### 6.2.2 Parallelism Strategy

The function uses `concurrent.futures.ThreadPoolExecutor` for parallelism. The docstring explains the rationale: ONNX Runtime releases the GIL during inference, so Python threads achieve real concurrency for the CPU-bound ONNX computation path.

```python
from concurrent.futures import ThreadPoolExecutor
```

This import is deferred to function scope to avoid importing the threading machinery at module load time.

#### 6.2.3 Execution Paths

**Single-section path (sequential):**

```python
if len(crops) <= 1:
    results = [_analyze(c) for c in crops]
```

When there is 0 or 1 crops, no thread pool is created. This avoids the overhead of thread pool setup for trivial cases.

**Multi-section path (parallel):**

```python
with ThreadPoolExecutor(max_workers=min(max_workers, len(crops))) as pool:
    results = list(pool.map(_analyze, crops))
```

Key details:
- Worker count is `min(max_workers, len(crops))` -- never creates more threads than sections.
- Default `max_workers=4` limits CPU contention. With 3 ONNX sessions per section and ~50ms per session, 4 threads can process 4 sections concurrently for ~600ms per batch of 4.
- `pool.map()` preserves input order -- results are returned in the same order as `crops`.
- The `list()` call forces eager evaluation (waits for all futures to complete).

**Thread safety consideration:** The `FoveacastRunner` instance is shared across threads. Its `_sessions` dict is populated lazily, but once a session is loaded, ONNX Runtime's `InferenceSession.run()` is documented as thread-safe. The lazy loading has a theoretical race condition where two threads could simultaneously try to create the same session, but `InferenceSession.__init__` is idempotent and the worst case is redundant initialization, not corruption.

#### 6.2.4 Completion Logging

```python
logger.info("Saliency analysis complete for %d sections.", len(results))
```

Logs the total number of sections processed.

**Return type:** `list[SectionSaliency]`, ordered to match the input `crops` list.

---

## 7. Complete Metric Reference

### 7.1 Per-Window Metrics (computed per section per time window)

#### 7.1.1 Mean Saliency (`mean`)

$$
\bar{S} = \frac{1}{H \times W} \sum_{i=0}^{H-1} \sum_{j=0}^{W-1} S_{i,j}
$$

**Domain:** $[0, 1]$ (heatmap values are normalized by Foveacast).
**Units:** Dimensionless intensity.
**Computation:** `float(hmap.mean())`, rounded to 6 decimals.

#### 7.1.2 Peak Saliency (`peak`)

$$
S_{\max} = \max_{i,j} S_{i,j}
$$

**Domain:** $[0, 1]$.
**Computation:** `float(hmap.max())`, rounded to 6 decimals.

#### 7.1.3 CTA Mean Saliency (`cta_mean`)

$$
\bar{S}_{\text{CTA}} = \frac{1}{|\mathcal{M}|} \sum_{(i,j) \in \mathcal{M}} S_{i,j}
$$

where $\mathcal{M}$ is the set of pixels in the CTA mask.

**Domain:** $[0, 1]$ when CTA exists; `0.0` when no CTA.
**Computation:** `float(hmap[cta_m].mean())`, rounded to 6 decimals.

#### 7.1.4 CTA Gaze Hit (`gaze_hits_cta`)

$$
\text{gaze\_hits\_cta} = \mathbb{1}\left[\bar{S}_{\text{CTA}} > \bar{S} \times 1.5\right]
$$

**Domain:** `{True, False}`.
**Always `False`** when no CTA is present or the CTA mask has no True pixels.

#### 7.1.5 Entropy (`entropy`)

$$
H_{\text{norm}} = \frac{-\sum_{k} P_k \log_2(P_k)}{\log_2(H \times W)}
$$

where $P_k = S_k / (\sum S + 10^{-10})$ for all pixels $k$ with $P_k > 10^{-10}$.

**Domain:** $[0, 1]$.
**Rounded:** 4 decimals.

#### 7.1.6 Focus Ratio (`focus_ratio`)

$$
\text{focus\_ratio} = \frac{|\{k : \sum_{i=0}^{k} S^{\downarrow}_i < 0.8T\}| + 1}{H \times W}
$$

where $S^{\downarrow}$ is the descending-sorted pixel values and $T = \sum S + 10^{-10}$.

**Domain:** approximately $(0, 1]$.
**Rounded:** 4 decimals.

#### 7.1.7 Hotspot Count (`hotspot_count`)

$$
\text{hotspot\_count} = |\text{CC}(\{(i,j) : S_{i,j} > 0.5 \times S_{\max}\})|
$$

where $\text{CC}(\cdot)$ denotes connected component labeling.

**Domain:** $\{0, 1, 2, \ldots\}$.
**Returns 0** when $S_{\max} \leq 0.01$.

#### 7.1.8 Top-Half Ratio (`top_half_ratio`)

$$
\text{top\_half\_ratio} = \frac{\sum_{i=0}^{\lfloor H/2 \rfloor - 1} \sum_{j} S_{i,j}}{T}
$$

**Domain:** $[0, 1]$.
**Rounded:** 4 decimals.

#### 7.1.9 Left-Right Balance (`left_right_balance`)

$$
\text{left\_right\_balance} = \frac{\sum_{i} \sum_{j=\lfloor W/2 \rfloor}^{W-1} S_{i,j}}{T}
$$

**Domain:** $[0, 1]$ (represents the right-side fraction).
**Rounded:** 4 decimals.
**Balanced at:** 0.5.

#### 7.1.10 Edge Attention (`edge_attention`)

$$
b = \max(1, \lfloor 0.1 \times \min(H, W) \rfloor)
$$

$$
\text{edge\_attention} = \frac{1}{|\mathcal{E}|} \sum_{(i,j) \in \mathcal{E}} S_{i,j}
$$

where $\mathcal{E}$ is the set of pixels within $b$ pixels of any edge.

**Domain:** $[0, 1]$.
**Rounded:** 6 decimals.

#### 7.1.11 Center Attention (`center_attention`)

$$
\text{center\_attention} = \frac{1}{|C|} \sum_{(i,j) \in C} S_{i,j}
$$

where $C = \{(i,j) : \lfloor H/4 \rfloor \leq i < H - \lfloor H/4 \rfloor, \; \lfloor W/4 \rfloor \leq j < W - \lfloor W/4 \rfloor\}$.

For the standard dimensions: $C = \{(i,j) : 60 \leq i < 180, \; 80 \leq j < 240\}$, covering $120 \times 160 = 19{,}200$ pixels.

**Domain:** $[0, 1]$.
**Rounded:** 6 decimals.

### 7.2 Cross-Window Metrics (computed once per section)

#### 7.2.1 Appeal Score (`appeal_score`)

$$
\text{appeal} = \text{clip}\left(0.5 \cdot V_{\text{CTA}} + 0.3 \cdot \max(0, 1 - \text{CV}(\{\bar{S}_w\})) + 0.2 \cdot \max_w S_{\max}^w, \; 0, \; 1\right)
$$

**Domain:** $[0, 1]$.
**Rounded:** 4 decimals.

The coefficient of variation $\text{CV}$ is:

$$
\text{CV} = \frac{\sigma(\bar{S}_{1s}, \bar{S}_{3s}, \bar{S}_{7s})}{\mu(\bar{S}_{1s}, \bar{S}_{3s}, \bar{S}_{7s})}
$$

#### 7.2.2 Attention Retention (`attention_retention`)

$$
\text{attention\_retention} = \frac{\bar{S}_{7s}}{\bar{S}_{1s}}
$$

**Domain:** $[0, +\infty)$.
**Rounded:** 3 decimals.
**Precondition:** Both windows must exist and $\bar{S}_{1s} > 0.001$.
**Default:** `0.0` when precondition fails.

| Value | Meaning |
|-------|---------|
| $> 1.0$ | Attention increases over time (engaging content). |
| $= 1.0$ | Attention exactly maintained. |
| $< 1.0$ | Attention decays over time (typical for most content). |
| $= 0.0$ | Could not compute (missing data). |

#### 7.2.3 Engagement Trend (`engagement_trend`)

$$
\text{engagement\_trend} = \begin{cases}
\text{"growing"} & \text{retention} > 1.3 \\
\text{"declining"} & \text{retention} < 0.5 \\
\text{"stable"} & 0.5 \leq \text{retention} \leq 1.3 \\
\text{"flat"} & \text{retention not computable}
\end{cases}
$$

**Domain:** `{"growing", "stable", "declining", "flat"}`.
**Note:** The class-level default is an empty string `""`, but after `analyze_section()` runs, it is always set to one of the four categorical values.

#### 7.2.4 Visual Complexity (`visual_complexity`)

$$
\text{visual\_complexity} = \frac{1}{|W|} \sum_{w \in W} H_{\text{norm}}(w)
$$

**Domain:** $[0, 1]$.
**Rounded:** 4 decimals.

#### 7.2.5 Clarity Score (`clarity_score`)

$$
\text{clarity\_score} = \max\left(0, \; 1 - \frac{1}{|W|} \sum_{w \in W} \text{focus\_ratio}(w)\right)
$$

**Domain:** $[0, 1]$.
**Rounded:** 4 decimals.

**Relationship to focus_ratio:** Clarity is the complement of average focus ratio. When the focus ratio is small (attention concentrated on few pixels), clarity is high (clear visual hierarchy).

---

## 8. Validation Pipeline Integration

### 8.1 Ground Truth Loading

When `ground_truth_dir` is provided, the system looks for a CSV file at:

```
{ground_truth_dir}/{crop_path_stem}.csv
```

For example, if the crop is at `crops/section_0.png`, it looks for `{ground_truth_dir}/section_0.csv`.

### 8.2 BubbleView Density Construction

The `build_bubbleview_density()` function converts raw click coordinates into a smoothed fixation density map at Foveacast resolution `(240, 320)`. It requires a minimum number of clicks (`min_clicks=1` in this call) to produce a valid density map. Returns `None` if the threshold is not met.

### 8.3 Density-to-Fixation-Points Conversion

The `_density_to_fixation_points()` function converts the continuous density map into a binary boolean mask by identifying peak locations. This binary mask is required for the location-based metrics (AUC-Judd, sAUC, NSS) which operate on fixation points rather than continuous distributions.

### 8.4 The Six Validation Metrics

The `MetricSet` returned by `compute_all_metrics()` contains:

1. **AUC-Judd** (`auc_judd`): Area Under the ROC Curve, Judd variant. Positives are fixation locations; negatives are sampled uniformly from non-fixation locations (10x the number of fixations, with seed `rng = np.random.default_rng(42)` for reproducibility). Thresholds at each unique positive value. Range: $[0, 1]$.

$$
\text{AUC-Judd} = \int_0^1 \text{TPR}(\text{FPR}) \, d\text{FPR}
$$

2. **sAUC** (`sauc`): Shuffled AUC. Same as AUC-Judd but negatives are drawn from fixation locations of other pages, correcting for center bias. Falls back to AUC-Judd when no other-page fixations are available. Range: $[0, 1]$.

3. **NSS** (`nss`): Normalized Scanpath Saliency. Z-scores the saliency map, then computes the mean z-score at fixation locations. Range: $(-\infty, +\infty)$, with higher being better.

$$
\text{NSS} = \frac{1}{|\mathcal{F}|} \sum_{(i,j) \in \mathcal{F}} \frac{S_{i,j} - \mu_S}{\sigma_S}
$$

4. **CC** (`cc`): Pearson Correlation Coefficient between predicted and ground truth density maps. Range: $[-1, 1]$.

$$
\text{CC} = \frac{\text{cov}(\hat{S}, S^*)}{\sigma_{\hat{S}} \cdot \sigma_{S^*}}
$$

5. **SIM** (`sim`): Similarity via histogram intersection. Both maps normalized to sum to 1, then overlap computed. Range: $[0, 1]$.

$$
\text{SIM} = \sum_k \min(P_k, Q_k)
$$

6. **KLD** (`kld`): Kullback-Leibler Divergence from ground truth to prediction. Both maps normalized and epsilon-guarded. Range: $[0, +\infty)$, lower is better.

$$
\text{KLD} = \sum_k Q_k \log\frac{Q_k}{P_k}
$$

where $Q$ is the ground truth density and $P$ is the predicted density, both normalized to sum to 1 and guarded with $\epsilon = 10^{-10}$.

---

## 9. Data Flow: End-to-End Pipeline

### 9.1 Input Contract

The `analyze_all_sections()` function expects:

1. **`crops`**: A list of `SectionCrop` objects, each pointing to a valid image file at `crop_path`. The images must be pre-sized to `320x240` (the Foveacast input resolution). The `section_idx` field must match the indices used in `elements`.

2. **`runner`**: A pre-constructed `FoveacastRunner`. The runner lazily downloads ONNX model files on first use to `~/.cache/foveacast/` and caches ONNX sessions in memory.

3. **`elements`**: The full list of `InteractiveElement` objects for the page. Each element's `section_idx` field links it to a section. Elements with `conversion_score == 0` are ignored for CTA detection.

### 9.2 Processing Pipeline

```
crops[0..N] ──────────────────────────────────────────────────┐
                                                               │
     ┌── ThreadPoolExecutor (max_workers=4) ──────────────────┤
     │                                                         │
     │  For each crop:                                         │
     │   1. Image.open(crop.crop_path)                         │
     │   2. runner.predict_all(img) → {1s, 3s, 7s} heatmaps  │
     │   3. _find_primary_cta(section_idx, elements) → CTA    │
     │   4. _cta_mask(cta.bbox, crop) → boolean mask           │
     │   5. For each window:                                   │
     │      a. mean, peak, cta_mean, gaze_hits_cta            │
     │      b. _compute_extended_metrics(hmap) → 7 metrics     │
     │      c. → WindowResult                                  │
     │   6. _compute_appeal(windows) → appeal_score            │
     │   7. attention_retention = w7.mean / w1.mean            │
     │   8. engagement_trend classification                    │
     │   9. visual_complexity = avg(entropy)                   │
     │  10. clarity_score = 1 - avg(focus_ratio)               │
     │  11. Optional: ground truth validation                  │
     │  12. → SectionSaliency                                  │
     │                                                         │
     └────────────────────────────────────────────────────────┘
                              │
                              ▼
                    list[SectionSaliency]
```

### 9.3 Output Contract

Returns a `list[SectionSaliency]` in the same order as the input `crops`. Each `SectionSaliency` contains:

- Up to 3 `WindowResult` entries (keyed by `"1s"`, `"3s"`, `"7s"`).
- A composite `appeal_score` in $[0, 1]$.
- Cross-window aggregates: `attention_retention`, `engagement_trend`, `visual_complexity`, `clarity_score`.
- Cached raw heatmaps in `heatmaps` dict.
- Optional `validation: MetricSet` if ground truth was available and processing succeeded.

### 9.4 Memory Profile

Per section:
- 3 heatmaps * 240 * 320 * 4 bytes = ~900 KB (cached in `SectionSaliency.heatmaps`).
- 1 PIL Image loaded and discarded after inference.
- 1 boolean CTA mask: 240 * 320 * 1 byte = ~75 KB (temporary, not cached).
- 7 extended metric dictionaries (temporary, values copied into WindowResult fields).

For a typical page with 8 sections: ~7.2 MB of heatmap data retained.

### 9.5 Concurrency Model

- **Threads, not processes.** The module explicitly uses `ThreadPoolExecutor` because ONNX Runtime releases the Python GIL during `InferenceSession.run()`. This means true parallel execution of the CPU-bound ONNX computation without the overhead of process spawning and IPC.
- **Shared runner.** A single `FoveacastRunner` instance is shared across all threads. ONNX sessions are thread-safe after initialization.
- **Default parallelism:** 4 threads. The minimum of `max_workers` and `len(crops)` is used as the actual pool size.
- **Degenerate case:** 0 or 1 crops bypass the thread pool entirely.

---

## 10. Coordinate System and Spatial Transformations

### 10.1 Coordinate Spaces

The module operates across three coordinate spaces:

1. **Page coordinates:** The original web page pixel coordinates. `BoundingBox` fields (`x`, `y`, `width`, `height`) are in this space.

2. **Section crop coordinates:** The crop image coordinate space, which may differ from page coordinates due to cropping (origin shift) and scaling.

3. **Heatmap coordinates:** The fixed `(240, 320)` grid that Foveacast operates in.

### 10.2 Transformation Chain

```
Page coords → Section crop coords → Heatmap coords
```

The transformation from page coordinates to heatmap coordinates for a CTA bounding box is:

$$
x_{\text{heatmap}} = \lfloor (x_{\text{page}} - x_{\text{section\_origin}}) \times s_x \rfloor
$$

$$
y_{\text{heatmap}} = \lfloor (y_{\text{page}} - y_{\text{section\_origin}}) \times s_y \rfloor
$$

where:
- $(x_{\text{section\_origin}}, y_{\text{section\_origin}})$ = `(section_crop.original_bbox.x, section_crop.original_bbox.y)`
- $s_x$ = `section_crop.scale_x` = `crop_width / original_section_width`
- $s_y$ = `section_crop.scale_y` = `crop_height / original_section_height`

Since the crop is resized to `(320, 240)` for Foveacast, the scale factors embed both the cropping and the resize in a single multiplication.

---

## 11. Error Handling and Robustness

### 11.1 Division-by-Zero Guards

The module contains multiple guards against division by zero:

| Location | Guard | Value |
|----------|-------|-------|
| `_compute_extended_metrics`: total mass | `total = sum + 1e-10` | Epsilon addition |
| `_compute_extended_metrics`: max entropy | `if max_entropy > 0` | Conditional division |
| `_compute_extended_metrics`: hotspot detection | `if peak_val > 0.01` | Skip labeling |
| `_compute_appeal`: mean of means | `if mean_of_means > 1e-6` | Guard CV computation |
| `analyze_section`: attention retention | `if w1.mean > 0.001` | Guard ratio |

### 11.2 Boundary Clamping

The `_cta_mask` function clamps all coordinates to valid heatmap ranges using `max(0, min(val, bound))`. This prevents array indexing errors when the CTA bounding box extends beyond the section crop boundaries.

### 11.3 Validation Fault Isolation

The ground truth validation block is wrapped in a broad `try/except Exception` handler that logs a warning and continues. This ensures that:
- Missing validation dependencies do not crash the main analysis.
- Corrupt or unexpected CSV formats do not halt processing.
- The import of validation modules (which may have their own dependencies) is deferred and isolated.

### 11.4 Empty Input Handling

- `_compute_appeal({})` returns `0.0` for empty windows dict.
- `analyze_all_sections([])` returns `[]` for empty crops list (no thread pool created).
- `_find_primary_cta()` returns `None` when no candidates exist, and the calling code handles `None` by skipping CTA mask construction.

---

## 12. Metric Interaction Matrix

The metrics are not independent. Understanding their correlations aids interpretation:

| Metric A | Metric B | Relationship |
|----------|----------|--------------|
| `entropy` | `focus_ratio` | Strongly positively correlated. High entropy implies attention spread across many pixels, which means more pixels needed to reach 80% mass. |
| `entropy` | `visual_complexity` | Direct: visual_complexity is the mean of entropy values. |
| `focus_ratio` | `clarity_score` | Exact inverse: `clarity = 1 - avg(focus_ratio)`. |
| `hotspot_count` | `entropy` | Positively correlated but not linearly. Multiple hotspots increase entropy, but a single large hotspot can also have moderate entropy. |
| `peak` | `mean` | `peak >= mean` always. The ratio `peak / mean` indicates concentration. |
| `cta_mean` | `gaze_hits_cta` | Deterministic: `gaze_hits_cta = (cta_mean > mean * 1.5)`. |
| `attention_retention` | `engagement_trend` | Deterministic: retention directly maps to trend category. |
| `edge_attention` | `center_attention` | Inversely correlated in general. Attention at edges means less in center (but not perfectly inverse due to the overlapping regions in the remaining area). |
| `top_half_ratio` | `left_right_balance` | Independent axes (vertical vs horizontal distribution). |

---

## 13. Numerical Precision Analysis

### 13.1 Float32 Heatmaps

Foveacast outputs float32 heatmaps. The machine epsilon for float32 is approximately $1.19 \times 10^{-7}$. All saliency values in $[0, 1]$ have at least 7 significant decimal digits of precision.

### 13.2 Rounding Conventions

| Metric | Decimal Places | Justification |
|--------|---------------|---------------|
| `mean`, `peak`, `cta_mean` | 6 | Preserves nearly full float32 precision for small values. |
| `entropy`, `focus_ratio`, `top_half_ratio`, `left_right_balance` | 4 | Ratios and normalized values where 4 decimals provide 0.01% resolution. |
| `edge_attention`, `center_attention` | 6 | Raw means that may be very small for low-saliency regions. |
| `appeal_score`, `clarity_score`, `visual_complexity` | 4 | Composite scores where 4 decimals is sufficient for ranking. |
| `attention_retention` | 3 | Ratio of means; 3 decimals gives 0.1% resolution. |

### 13.3 Epsilon Constants

| Value | Location | Purpose |
|-------|----------|---------|
| $10^{-10}$ | `_compute_extended_metrics`, total mass | Prevent division by zero in probability normalization |
| $10^{-10}$ | `_compute_extended_metrics`, nonzero filter | Exclude near-zero probabilities from entropy sum |
| $10^{-6}$ | `_compute_appeal`, mean check | Minimum meaningful saliency for CV computation |
| $10^{-3}$ | `analyze_section`, retention check | Minimum 1s mean for retention ratio computation |
| $0.01$ | `_compute_extended_metrics`, peak check | Minimum meaningful peak for hotspot detection |

---

## 14. Summary of All Symbols

### 14.1 Module-Level

| Symbol | Kind | Value/Type |
|--------|------|------------|
| `logger` | `logging.Logger` | Module logger |
| `CTA_GAZE_THRESHOLD` | `float` constant | `1.5` |

### 14.2 Functions

| Function | Visibility | Signature | Returns |
|----------|-----------|-----------|---------|
| `_cta_mask` | Private | `(BoundingBox, SectionCrop) -> NDArray[np.bool_]` | `(240, 320)` boolean mask |
| `_find_primary_cta` | Private | `(int, list[InteractiveElement]) -> InteractiveElement \| None` | Best CTA or None |
| `_compute_appeal` | Private | `(dict[TimeWindow, WindowResult]) -> float` | Appeal score $[0, 1]$ |
| `_compute_extended_metrics` | Private | `(NDArray[np.float32]) -> dict` | 7-metric dict |
| `analyze_section` | Public | `(SectionCrop, FoveacastRunner, list[InteractiveElement], Path\|None, *, bool) -> SectionSaliency` | Full section analysis |
| `analyze_all_sections` | Public | `(list[SectionCrop], FoveacastRunner, list[InteractiveElement], Path\|None, *, bool, int) -> list[SectionSaliency]` | Batch analysis |

### 14.3 Data Classes

| Class | Fields (required) | Fields (optional/defaulted) |
|-------|------------------|-----------------------------|
| `WindowResult` | `window`, `mean`, `peak`, `cta_mean`, `gaze_hits_cta` | `entropy`, `focus_ratio`, `hotspot_count`, `top_half_ratio`, `left_right_balance`, `edge_attention`, `center_attention` |
| `SectionSaliency` | `section_idx` | `windows`, `appeal_score`, `attention_retention`, `engagement_trend`, `visual_complexity`, `clarity_score`, `heatmaps`, `validation` |

---

This completes the exhaustive technical documentation of Layer 2b: Saliency Analysis & Gaze Metrics. Every function, constant, formula, data structure, edge case, and design decision in `/Users/arnavpalawat/code/personal/eeg-peri/human/analysis/saliency.py` has been documented with full mathematical notation and implementation-level detail.