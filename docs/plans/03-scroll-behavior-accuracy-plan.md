# Plan: Scroll Behavior Signal Extraction Accuracy

## Goal

Improve the accuracy and robustness of scroll-based attention metrics by: (1) increasing sampling rate from 10 Hz to 20 Hz, (2) replacing the single-threshold pause detection with a tiered pause event system, (3) replacing the boolean revisit flag with structured revisit events that filter noise, (4) adding dwell normalization (excess dwell and height-normalized dwell), (5) adding z-score speed normalization, and (6) mitigating known confounds (layout shifts, sticky headers, short-section confidence flags). These changes correspond to research document sections 2 through 7 of `docs/research/03-scroll-behavior-accuracy.md`.

## Files to Create/Modify

| File | Action | Purpose |
|------|--------|---------|
| `human/capture/scroll.py` | **Modify** | Change `LOG_INTERVAL_MS` from 100 to 50; log `scrollHeight` per sample for layout-shift detection; detect sticky/fixed header height before scrolling |
| `human/capture/models.py` | **Modify** | Add `scroll_height` field to `ScrollEntry`; add `PauseEvent` and `RevisitEvent` dataclasses |
| `human/config.py` | **Modify** | Extend `ScrollBehavior` with new fields: `excess_dwell_sec`, `height_normalized_dwell`, `z_speed`, `low_confidence_speed`, `pause_events`, `revisit_events`, `layout_shift_flags` |
| `human/analysis/scroll.py` | **Modify** | Rewrite `_detect_pauses` for tiered pause events; add `_detect_revisits` with noise filtering; add dwell normalization (Strategy C + A); add z-score speed; add layout-shift detection; add sticky-header viewport adjustment; add short-section confidence flagging |
| `human/analysis/behavior_profile.py` | **Modify** | Update `_compute_scroll_score` to use tiered pause weights (+15 per reading pause, clusters of micro-pauses), excess dwell, z-score speed, and meaningful revisit events; update `_build_scroll_dict` to include new fields |
| `human/types.py` | **Modify** | Re-export new dataclasses (`PauseEvent`, `RevisitEvent`) |
| `human/tests/test_scroll.py` | **Modify** | Add tests for 20 Hz sampling interval in mock |
| `human/tests/test_scroll_analysis.py` | **Create** | Comprehensive tests for tiered pause detection, revisit filtering, dwell normalization, z-score speed, layout-shift flagging, and short-section confidence |

## Step-by-Step Implementation

### Step 1: Add new data models (`human/capture/models.py`)

**1a. Extend `ScrollEntry`**

Add an optional `scroll_height: float | None = None` field to `ScrollEntry` so each sample can record the page's total scrollable height at that moment. This enables layout-shift detection downstream.

Since `ScrollEntry` is frozen, this requires adding the field with a default of `None` to maintain backward compatibility with existing scroll logs that lack this field.

**1b. Add `PauseEvent` dataclass**

```python
@dataclass(frozen=True)
class PauseEvent:
    start_ms: int
    end_ms: int
    duration_ms: int
    mean_speed: float       # px/s during the pause window
    tier: str               # "micro", "reading", "extended"
    section_idx: int | None = None
```

**1c. Add `RevisitEvent` dataclass**

```python
@dataclass(frozen=True)
class RevisitEvent:
    section_idx: int
    visit_number: int           # 2, 3, etc.
    gap_ms: int                 # time between exit and re-entry
    gap_px: int                 # max scroll distance from section during gap
    dwell_on_revisit_ms: int    # how long section was in viewport this time
    backtrack_type: str         # "simple", "continued", "full"
    is_meaningful: bool         # passes all noise filters
```

### Step 2: Extend `ScrollBehavior` in `human/config.py`

Add the following fields to the existing `ScrollBehavior` dataclass, all with defaults so existing code continues to work:

```python
# Dwell normalization (Strategy C + A)
excess_dwell_sec: float = 0.0           # actual - expected dwell
height_normalized_dwell: float = 0.0    # dwell / (section_height / viewport_height)

# Speed normalization
z_speed: float = 0.0                    # (section_speed - page_mean) / page_std
low_confidence_speed: bool = False       # True if section < 200 px tall

# Tiered pause events (replaces single bool)
pause_events: list = field(default_factory=list)  # list[PauseEvent]

# Structured revisit events (replaces single bool)
revisit_events: list = field(default_factory=list)  # list[RevisitEvent]

# Confound flags
layout_shift_detected: bool = False     # True if section bbox shifted > 50 px
sticky_header_px: int = 0              # height of detected sticky header
```

The existing `paused`, `pause_count`, `total_pause_sec`, `revisited`, `revisit_count` fields remain for backward compatibility -- they will be computed from the new event lists.

### Step 3: Increase sampling rate (`human/capture/scroll.py`)

**3a.** Change `LOG_INTERVAL_MS = 100` to `LOG_INTERVAL_MS = 50`.

**3b.** In the `smooth_scroll` function, after each `page.evaluate("() => window.scrollY")` call, also evaluate `document.documentElement.scrollHeight` and store it in the `ScrollEntry.scroll_height` field.

**3c.** Before the scroll loop begins (after `networkidle`), detect sticky/fixed header elements:

```python
sticky_header_height = await page.evaluate("""() => {
    const els = [...document.querySelectorAll('*')].filter(el => {
        const s = getComputedStyle(el);
        return s.position === 'fixed' || s.position === 'sticky';
    });
    return els
        .filter(el => el.getBoundingClientRect().top < 100)
        .reduce((max, el) => Math.max(max, el.getBoundingClientRect().height), 0);
}""")
```

Return this value alongside the scroll log (extend the return tuple or add it to a metadata dict).

**3d.** Recalculate step count: since `LOG_INTERVAL_MS` is now 50, the same scroll duration produces 2x as many steps. The `step_px` will halve accordingly. No other logic changes needed.

### Step 4: Rewrite scroll analysis (`human/analysis/scroll.py`)

This is the most substantial change. The module's public API (`analyze_scroll_behavior`) keeps its signature but gains two optional parameters:

```python
def analyze_scroll_behavior(
    scroll_log: list[ScrollEntry],
    sections: list[Section],
    viewport_height: int = TRIBE_HEIGHT,
    scroll_speed: float = 200.0,          # NEW: nominal scroll speed for expected dwell
    sticky_header_px: int = 0,            # NEW: from capture step
) -> list[ScrollBehavior]:
```

**4a. Layout-shift detection**

After computing the `positions` array, also extract `scroll_heights` from the new `ScrollEntry.scroll_height` field. For each interval, if `abs(scroll_heights[i+1] - scroll_heights[i]) > 50`, mark that interval as layout-shifted. Exclude layout-shifted intervals from speed calculations.

**4b. Effective viewport height**

Replace bare `viewport_height` with `effective_vh = viewport_height - sticky_header_px` in all viewport overlap calculations.

**4c. Tiered pause detection**

Replace the existing `_detect_pauses` with a new function that returns `list[PauseEvent]`:

```python
PAUSE_TIERS = {
    "micro":    {"speed_max": 15, "duration_min_ms": 150, "duration_max_ms": 400},
    "reading":  {"speed_max": 10, "duration_min_ms": 400, "duration_max_ms": 3000},
    "extended": {"speed_max":  5, "duration_min_ms": 3000, "duration_max_ms": None},
}
```

The function scans consecutive sub-threshold samples, accumulates duration, and classifies by tier. Require a minimum of 3 consecutive sub-threshold samples (150 ms at 20 Hz) to filter single-sample jitter. The backward-compatible `paused` bool and `pause_count` are derived from the event list (count of reading + extended pauses).

**4d. Structured revisit detection**

Replace the simple `_find_visibility_entries` count with a function that produces `list[RevisitEvent]`. For each visibility re-entry after a gap:
- Compute `gap_ms` (time section was out of viewport).
- Compute `gap_px` (maximum scroll distance from section during gap).
- Compute `dwell_on_revisit_ms`.
- Classify backtrack type (simple/continued/full) based on whether scroll direction continued forward after the revisit.
- Apply `is_meaningful` filter: `dwell_on_revisit_ms > 300 and gap_px > 100 and gap_ms > 500`.

The backward-compatible `revisited` bool becomes `any(r.is_meaningful for r in revisit_events)`.

**4e. Dwell normalization**

After computing `dwell_sec` for each section:

```python
# Strategy C: expected dwell baseline
expected_dwell = (sec_height + effective_vh) / scroll_speed
excess_dwell = dwell_sec - expected_dwell

# Strategy A: height-normalized dwell
height_ratio = sec_height / effective_vh
height_normalized_dwell = dwell_sec / height_ratio if height_ratio > 0 else 0.0
```

**4f. Z-score speed normalization**

After computing all per-section `mean_speed` values:

```python
all_speeds = [s.mean_speed for s in results]
page_mean = np.mean(all_speeds)
page_std = np.std(all_speeds)
for r in results:
    r.z_speed = (r.mean_speed - page_mean) / page_std if page_std > 0 else 0.0
```

This requires a second pass over results, which is acceptable since the section count is small.

**4g. Short-section confidence flag**

For any section with `sec_height < 200`, set `low_confidence_speed = True`.

### Step 5: Update scroll score computation (`human/analysis/behavior_profile.py`)

Update `_compute_scroll_score` to use the new metrics:

```python
def _compute_scroll_score(scroll: ScrollBehavior | None, median_dwell: float) -> float:
    if scroll is None:
        return 50.0

    score = 50.0

    # Tiered pause weighting
    reading_pauses = [p for p in scroll.pause_events if p.tier == "reading"]
    micro_clusters = _count_micro_clusters(scroll.pause_events)  # 3+ micros in same section
    score += min(len(reading_pauses) * 15, 30)  # cap at +30
    score += min(micro_clusters * 5, 10)        # cap at +10

    # Excess dwell bonus
    if scroll.excess_dwell_sec > 0.5:
        score += 10.0
    elif scroll.excess_dwell_sec < -0.5:
        score -= 10.0

    # Z-score speed
    if not scroll.low_confidence_speed:
        if scroll.z_speed > 1.0:
            score -= 15.0   # much faster than page average
        elif scroll.z_speed < -1.0:
            score += 10.0   # much slower = more attention

    # Meaningful revisits
    meaningful_revisits = [r for r in scroll.revisit_events if r.is_meaningful]
    score += min(len(meaningful_revisits) * 10, 20)

    # Quick exit (unchanged)
    if "quick_exit" in scroll.signals:
        score -= 10.0

    return max(0.0, min(100.0, score))
```

Update `_build_scroll_dict` to include the new fields (`excess_dwell_sec`, `height_normalized_dwell`, `z_speed`, `low_confidence_speed`, `pause_events` serialized, `revisit_events` serialized, `layout_shift_detected`).

### Step 6: Update exports (`human/types.py`)

Add `PauseEvent` and `RevisitEvent` to the imports from `human.capture.models` and to `__all__`.

### Step 7: Update existing tests and add new test file

**7a. Update `human/tests/test_scroll.py`**

Change the mock assertions to expect ~2x as many scroll log entries (since `LOG_INTERVAL_MS` is now 50 instead of 100). Verify `scroll_height` is populated in each entry.

**7b. Create `human/tests/test_scroll_analysis.py`**

Comprehensive unit tests for the analysis module.

## Testing Strategy

1. **Sampling rate**: Mock Playwright page; verify scroll log has ~2x entries for the same page height; verify `scroll_height` is recorded per sample.

2. **Tiered pause detection**:
   - Feed a scroll log with a single slow sample (< 150 ms) -- verify no pause detected (jitter filter).
   - Feed 4 consecutive samples at 5 px/s over 200 ms -- verify "micro" tier.
   - Feed 10 consecutive samples at 8 px/s over 500 ms -- verify "reading" tier.
   - Feed 70 consecutive samples at 3 px/s over 3500 ms -- verify "extended" tier.
   - Verify backward-compatible `paused` bool is `True` only when reading or extended pauses exist.

3. **Revisit filtering**:
   - Feed a scroll log with a brief re-entry (< 300 ms dwell) -- verify `is_meaningful = False`.
   - Feed a scroll log with a re-entry after > 500 ms gap, > 100 px distance, > 300 ms dwell -- verify `is_meaningful = True`.
   - Feed a monotonically increasing scroll log -- verify zero revisit events.
   - Verify backtrack type classification (simple vs continued vs full).

4. **Dwell normalization**:
   - For a constant-speed scroll, verify `excess_dwell` is near zero for all sections.
   - Inject a pause into the scroll log at a known section; verify that section's `excess_dwell > 0` and others remain near zero.
   - Verify `height_normalized_dwell` is proportional across sections of different heights at constant speed.

5. **Z-score speed**:
   - Uniform speed across all sections produces z-scores near zero.
   - One section with 2x speed produces z > 1; one with 0.5x speed produces z < -1.

6. **Layout-shift detection**:
   - Feed scroll log where `scroll_height` jumps by 100 px between two samples; verify those intervals are excluded from speed calculations and `layout_shift_detected = True` for affected sections.

7. **Sticky header**:
   - Pass `sticky_header_px=80`; verify viewport overlap calculations use `viewport_height - 80`.

8. **Short-section confidence**:
   - Section with height 150 px gets `low_confidence_speed = True`.
   - Section with height 300 px gets `low_confidence_speed = False`.

9. **Scroll score integration**:
   - Verify `_compute_scroll_score` with the new tiered data produces different results than the old binary approach.
   - Verify the score stays in [0, 100] bounds for edge cases.

10. **Backward compatibility**:
    - Existing test fixtures with old-format `ScrollBehavior` (no new fields) still deserialize and score correctly due to field defaults.

## Dependencies and Blockers

| Dependency | Status | Blocker? |
|------------|--------|----------|
| numpy | Already in use in `human/analysis/scroll.py` | No |
| Playwright async API | Already in use in `human/capture/scroll.py` | No |
| `Section` bbox data | Already produced by capture pipeline | No |
| D1 section analysis (content-aware speed baselines) | Available but **not required** -- z-score approach avoids this | No |
| Human scroll capture (browser extension) | Not built | No -- this plan addresses automated scroll only; human capture is listed as future work in the research doc |
| Foveacast saliency (for content-responsive scroll) | Available | No -- content-responsive scrolling is future work, not in scope |
| Workflow playbook update | `docs/workflows/human-benchmarking.md` section 4 needs updating to reflect tiered pauses, revisit events, and normalization | Should happen alongside code changes |

No hard blockers. All dependencies are already satisfied.

## Estimated Complexity

**Medium-High (M+)** -- The core logic changes are concentrated in `human/analysis/scroll.py` (rewrite of ~100 lines into ~250 lines) and `human/analysis/behavior_profile.py` (scroll score formula update, ~30 lines). The capture-side changes (`scroll.py`) are small (~20 lines). The data model additions are straightforward. The test file is the largest new artifact (~200-250 lines). No architectural changes are required -- this is a refinement of existing Phase 4 internals with an expanded but backward-compatible data model.

Estimated effort: 2-3 focused sessions. The main risk is ensuring the new scroll score formula produces sensible results across diverse page structures, which requires testing against the existing fixture data in `human/fixtures/glowup_scan_result.json`.

---
