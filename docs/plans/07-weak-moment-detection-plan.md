## Plan: Weak Moment Detection Accuracy Improvements

### Goal

Improve the accuracy and informativeness of weak moment detection by: (1) tightening z-score thresholds to reduce false positives from ~50% to ~24% of timepoints, (2) increasing minimum duration to 3 seconds, (3) adding severity scoring (depth/duration/onset), (4) merging adjacent same-pattern moments separated by small gaps, and (5) flagging synthetic-data detections explicitly. These changes implement the recommendations from `docs/research/07-weak-moment-detection.md` sections 2-7 and 9.

### Files to Create/Modify

| File | Action | Purpose |
|------|--------|---------|
| `human/config.py` | **Modify** | Update `WEAK_MOMENT_THRESHOLD` from -1.0 to -1.5, `WEAK_MOMENT_MIN_DURATION` from 2.0 to 3.0. Add new constants: `WEAK_MOMENT_HIGH_THRESHOLD = 1.0`, `WEAK_MOMENT_MOD_THRESHOLD = -0.5`, `WEAK_MOMENT_MERGE_GAP = 2.0`, `WEAK_MOMENT_MAX_SEVERITY_DURATION = 15.0`. Add `severity_score: float = 0.0`, `severity_label: Literal["mild", "moderate", "severe"] = "mild"`, `synthetic: bool = False`, and `confidence_label: Literal["tentative", "confirmed"] = "confirmed"` fields to `WeakMoment` dataclass. |
| `human/analysis/weak_moments.py` | **Modify** | (a) Update `_LOW` and `_HIGH` to use new config constants. (b) Implement `_compute_severity()` using the three-factor model (depth 50%, duration 30%, onset 20%). (c) Implement `merge_adjacent()` for same-pattern moments within gap tolerance. (d) Add `confidence_label` assignment based on duration (2-3s = "tentative", 3s+ = "confirmed"). (e) Accept `synthetic: bool` and `real_threshold_offset: float` parameters; when synthetic, raise thresholds by 1.0 SD. (f) Wire severity and synthetic flag into each `WeakMoment` instance. |
| `human/analysis/detections/tribe_rules.py` | **Modify** | Update `_HIGH`, `_MOD`, `_LOW` threshold constants to match the new values in config. Add logic so that severe weak moments (severity_label == "severe") escalate associated UX detections to "critical". |
| `human/analysis/behavior_profile.py` | **Modify** | Extend `_build_brain_dict()` serialization to include `severity_score`, `severity_label`, `synthetic`, and `confidence_label` from each `WeakMoment`. |
| `human/output/scan_result.py` | **Modify** | Extend the `wm_list` serialization in `_build_brain()` to include the new fields: `severity_score`, `severity_label`, `synthetic`, `confidence_label`. |
| `human/visualization/report.py` | **Modify** | Pass `synthetic` flag from `tribe_data["real_tribe"]` through to `detect_weak_moments()`. Quarantine synthetic weak moments in a separate report section labeled "unverified". |
| `human/app.py` | **Modify** | Pass `real_tribe` boolean through to `detect_weak_moments()` as `synthetic=not used_real_tribe` so the detector can flag and threshold-shift appropriately. |
| `human/tests/test_weak_moments.py` | **Create** | Unit tests for threshold changes, severity scoring, merging, synthetic flagging, and confidence labeling. |
| `human/analysis/null_distribution.py` | **Create** | Utility to run the detector on N synthetic sessions and characterize the false positive distribution (validation Level 1 from the research doc). Outputs expected moments/minute and pattern frequencies under the null. |

### Step-by-Step Implementation

#### Step 1: Update config constants and WeakMoment dataclass (`human/config.py`)

This is the foundation. All other changes depend on these constants and dataclass fields.

**1a. New threshold constants** (lines ~76-78 area):
```python
WEAK_MOMENT_THRESHOLD = -1.5          # was -1.0; reduces false rate from 16% to 6.7% per composite
WEAK_MOMENT_HIGH_THRESHOLD = 1.0      # was +0.5 (hardcoded); only 16% of timepoints qualify
WEAK_MOMENT_MOD_THRESHOLD = -0.5      # was -0.3 (hardcoded); clearer "below average"
WEAK_MOMENT_MIN_DURATION = 3.0        # was 2.0; minimum to distinguish sustained state from transient
WEAK_MOMENT_DECISION_SPIKE_MIN_DURATION = 2.0  # retained shorter minimum for brief cognitive events
WEAK_MOMENT_MERGE_GAP = 2.0           # merge same-pattern moments separated by <= 2 TRs
WEAK_MOMENT_MAX_SEVERITY_DURATION = 15.0  # soft cap for duration severity normalization
WEAK_MOMENT_SYNTHETIC_THRESHOLD_OFFSET = 1.0  # raise thresholds by this on synthetic data
```

**1b. Extend `WeakMoment` dataclass** (line ~198 area):
```python
@dataclass(frozen=True)
class WeakMoment:
    pattern: WeakMomentPattern
    start_s: float
    end_s: float
    section_idx: int | None
    diagnosis: str
    composites: dict[CompositeName, float] = field(default_factory=dict)
    severity_score: float = 0.0           # NEW: 0.0 to 1.0
    severity_label: Literal["mild", "moderate", "severe"] = "mild"  # NEW
    synthetic: bool = False               # NEW: True if detected on synthetic data
    confidence_label: Literal["tentative", "confirmed"] = "confirmed"  # NEW: based on duration
```

Note: `WeakMoment` is `frozen=True`, which means all fields must be set at construction time. This is compatible with adding new fields with defaults -- existing call sites that don't pass the new fields will get defaults.

#### Step 2: Rewrite core detection logic (`human/analysis/weak_moments.py`)

**2a. Import new constants:**
```python
from human.config import (
    WEAK_MOMENT_MIN_DURATION,
    WEAK_MOMENT_THRESHOLD,
    WEAK_MOMENT_HIGH_THRESHOLD,
    WEAK_MOMENT_MOD_THRESHOLD,
    WEAK_MOMENT_MERGE_GAP,
    WEAK_MOMENT_MAX_SEVERITY_DURATION,
    WEAK_MOMENT_DECISION_SPIKE_MIN_DURATION,
    WEAK_MOMENT_SYNTHETIC_THRESHOLD_OFFSET,
    CompositeName,
    CompositeTimeseries,
    WeakMoment,
    WeakMomentPattern,
)
```

**2b. Update module-level thresholds:**
```python
_LOW = WEAK_MOMENT_THRESHOLD      # -1.5
_HIGH = WEAK_MOMENT_HIGH_THRESHOLD  # 1.0
```

**2c. Add `synthetic` parameter to `detect_weak_moments()`:**
```python
def detect_weak_moments(
    timeseries: CompositeTimeseries,
    section_assignments: NDArray[np.int32] | None = None,
    threshold: float = WEAK_MOMENT_THRESHOLD,
    min_duration: float = WEAK_MOMENT_MIN_DURATION,
    synthetic: bool = False,
) -> list[WeakMoment]:
```
When `synthetic=True`, apply `threshold -= WEAK_MOMENT_SYNTHETIC_THRESHOLD_OFFSET` (making it -2.5 instead of -1.5), drastically reducing noise detections.

**2d. Implement severity scoring function:**
```python
def _compute_severity(
    att: NDArray, eng: NDArray, rew: NDArray, dec: NDArray,
    start_idx: int, end_idx: int, threshold: float, tr: float,
    min_duration: float,
) -> tuple[float, Literal["mild", "moderate", "severe"]]:
```
Three-factor model:
- **Depth (50%):** `mean(max(0, threshold - composite_z))` for each composite, normalized by `abs(threshold)`.
- **Duration (30%):** `min(1.0, (duration_s - min_duration) / WEAK_MOMENT_MAX_SEVERITY_DURATION)`.
- **Onset sharpness (20%):** Rate of change at start, computed as the slope over a 2-TR lookback window, clamped to [0, 1].

Severity label mapping: 0.0-0.3 = "mild", 0.3-0.6 = "moderate", 0.6-1.0 = "severe".

**2e. Implement adjacent moment merging:**
```python
def merge_adjacent(
    moments: list[WeakMoment],
    timeseries: CompositeTimeseries,
    gap_tolerance_s: float = WEAK_MOMENT_MERGE_GAP,
) -> list[WeakMoment]:
```
Sort moments by `start_s`. For consecutive same-pattern moments within `gap_tolerance_s`, merge them: extend the time span, recompute composite means from the full merged range (including gap TRs), recompute severity. Cross-pattern moments are never merged.

**2f. Add confidence labeling:**
After detection and merging, label each moment:
- Duration 2.0-3.0s (only possible for decision_spike patterns which retain 2s minimum): `confidence_label="tentative"`
- Duration >= 3.0s: `confidence_label="confirmed"`

**2g. Revised `detect_weak_moments()` flow:**
1. Apply threshold (with synthetic offset if needed)
2. Find contiguous runs via `_find_runs()`
3. Classify each run via `_classify_pattern()` (using new `_HIGH` threshold)
4. Compute severity for each
5. Build initial `WeakMoment` list
6. Call `merge_adjacent()` to consolidate fragmented detections
7. Assign confidence labels
8. Return final list

#### Step 3: Update tribe_rules.py thresholds (`human/analysis/detections/tribe_rules.py`)

**3a.** Replace hardcoded thresholds:
```python
from human.config import (
    WEAK_MOMENT_THRESHOLD,
    WEAK_MOMENT_HIGH_THRESHOLD,
    WEAK_MOMENT_MOD_THRESHOLD,
)

_HIGH = WEAK_MOMENT_HIGH_THRESHOLD   # was 0.5, now 1.0
_MOD = WEAK_MOMENT_MOD_THRESHOLD     # was -0.3, now -0.5
_LOW = WEAK_MOMENT_THRESHOLD         # was -1.0, now -1.5
```

This will tighten all 16 tribe detection rules automatically, since they all reference these module-level variables.

**3b.** In `detect_all()`, after collecting results, check if any weak moment with `severity_label == "severe"` overlaps a detection's section. If so, escalate that detection's severity to `"critical"`.

**Important consideration:** The `consumer_behavior.py` module also uses hardcoded `_HIGH = 0.5` and `_LOW = -1.0` thresholds (need to verify). If so, those should also be updated to use the config constants for consistency.

#### Step 4: Update downstream serialization

**4a. `human/analysis/behavior_profile.py`** (`_build_brain_dict`, around line 284):
Add new fields to the weak moment dict:
```python
d["weak_moments"] = [
    {
        "start_sec": wm.start_s,
        "end_sec": wm.end_s,
        "pattern": wm.pattern,
        "diagnosis": wm.diagnosis,
        "severity_score": round(wm.severity_score, 3),
        "severity_label": wm.severity_label,
        "synthetic": wm.synthetic,
        "confidence_label": wm.confidence_label,
    }
    for wm in sec_wm
]
```

**4b. `human/output/scan_result.py`** (`_build_brain`, around line 219):
```python
wm_list.append({
    "pattern": wm.pattern,
    "start_s": wm.start_s,
    "end_s": wm.end_s,
    "section_idx": wm.section_idx,
    "composites": {k: round(v, 4) for k, v in wm.composites.items()} if wm.composites else {},
    "severity_score": round(wm.severity_score, 4),
    "severity_label": wm.severity_label,
    "synthetic": wm.synthetic,
    "confidence_label": wm.confidence_label,
})
```

#### Step 5: Wire synthetic flag through the pipeline

**5a. `human/app.py`** (around line 415 in `_run_tribe_pipeline`):
```python
weak_moments = detect_weak_moments(
    timeseries, section_assignments, synthetic=not used_real_tribe
)
```

This requires that `used_real_tribe` is accessible in the helper function. Looking at the current code, `_run_tribe_pipeline` already tracks this internally (line 129-142). The `detect_weak_moments` call at line 415 is inside this function, so `used_real_tribe` is in scope. The fix is straightforward.

**5b. `human/visualization/report.py`**: The `generate_report()` function receives `tribe_data` which contains `real_tribe`. When calling any function that renders weak moments, pass the synthetic flag to filter or annotate appropriately. Synthetic weak moments should be rendered in a visually distinct "unverified" group.

#### Step 6: Create null distribution utility (`human/analysis/null_distribution.py`)

A standalone module that:
1. Generates N synthetic `CompositeTimeseries` of configurable length (random normal z-scored data with Gaussian smoothing).
2. Runs `detect_weak_moments(synthetic=True)` on each.
3. Collects statistics: moments per minute, pattern frequency distribution, mean severity, mean duration.
4. Returns a `NullDistribution` dataclass that downstream code can use for session-level significance testing.

This implements Validation Level 1 from the research doc (Section 10.2). It does not block the main implementation but enables future statistical gating (Section 9.3, Tier 4).

#### Step 7: Create tests (`human/tests/test_weak_moments.py`)

Detailed in Testing Strategy below.

### Testing Strategy

1. **Threshold regression test:** Construct a `CompositeTimeseries` where attention = -1.2 (between old -1.0 and new -1.5 thresholds) for 5 seconds. With the old threshold this would detect a weak moment; with the new threshold it should not. Verify no detection.

2. **Duration regression test:** Construct data with all composites at -2.0 for exactly 2.5 seconds. With the new 3.0s minimum, no weak moment should be detected. At 3.0 seconds, it should detect.

3. **Severity scoring correctness:**
   - A moment at z = -1.6 for 3s should score lower severity than z = -3.0 for 10s.
   - Verify depth, duration, and onset components independently.
   - Verify label boundaries: score 0.29 = "mild", 0.31 = "moderate", 0.59 = "moderate", 0.61 = "severe".

4. **Merge adjacent test:** Create two `all_low` moments separated by 1 TR. Verify they merge into one. Create two `all_low` moments separated by 3 TRs. Verify they remain separate. Create an `all_low` and a `reward_low_decision_high` separated by 1 TR. Verify they do NOT merge (different patterns).

5. **Synthetic flag propagation:** Call `detect_weak_moments(synthetic=True)` on data with composites at -1.8 (above the synthetic threshold of -2.5). Verify no detections. At -2.6, verify detections are returned with `synthetic=True`.

6. **Confidence label test:** A moment lasting 2.5s (from decision_spike path) gets "tentative". A moment lasting 4.0s gets "confirmed".

7. **Pattern classification with new thresholds:** Verify that `_classify_pattern` still correctly identifies all 6 patterns when using `_HIGH = 1.0` instead of 0.5. For example, `reward_low_decision_high` now requires decision > 1.0 instead of > 0.5.

8. **Backward compatibility:** The existing `WeakMoment` dataclass has defaults for all new fields. Verify that code which constructs `WeakMoment` without the new fields still works (e.g., any test fixtures).

9. **Integration test:** Run the full pipeline on a short synthetic session and verify the output JSON contains the new fields.

### Dependencies and Blockers

| Dependency | Status | Blocker? |
|------------|--------|----------|
| numpy | Already in use | No |
| `human/config.py` WeakMoment dataclass | Exists, needs extension | No — additive change with defaults |
| `human/analysis/consumer_behavior.py` threshold alignment | Has hardcoded `_HIGH = 0.5`, `_LOW = -1.0` | **Potential issue** — must update to use config constants for consistency, otherwise consumer behavior and weak moments will use different thresholds |
| Ground-truth behavioral data for validation | Not collected | Blocks Validation Levels 2-5, NOT the implementation |
| Real TRIBE v2 inference (GPU) | Available on Modal H200 | Blocks empirical threshold validation, NOT the code changes |

### Estimated Complexity

**Medium-Large (M-L)** — 2 new modules (~100 lines null_distribution, ~100 lines test file), 7 file modifications (most are small serialization additions, but `weak_moments.py` is a substantial rewrite adding ~100 lines of severity/merging logic). No architectural changes -- the `WeakMoment` dataclass extensions are backward-compatible, and the detection API signature changes are additive (new optional parameters with defaults). The highest risk is the threshold change in `tribe_rules.py` affecting all 16 UX detections simultaneously -- this should be validated on at least one real scan before merging.
