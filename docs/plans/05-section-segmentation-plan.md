## Implementation Plan: Section Segmentation Accuracy Improvements

This plan addresses the findings in `docs/research/05-section-segmentation-accuracy.md` by implementing the P0 and P1 recommendations (improved DOM heuristics, overlap merging, visual boundary detection, and SPA hydration waits) in `human/capture/sections.py` and its downstream consumers.

### Goal

Improve section segmentation accuracy so that (a) over-segmentation from tiny heading wrappers and low min-height is eliminated, (b) overlapping/duplicate sections from multiple detection methods are merged, (c) visual-only section boundaries (background color changes) are detected when DOM signals fail, and (d) SPA pages are given time to hydrate before extraction. The target is 5-12 coherent sections per landing page, with section-level IoU improvements measurable via automated proxy metrics.

### Files to Create/Modify

| File | Action | Purpose |
|------|--------|---------|
| `human/capture/sections.py` | **Modify** | Core changes: ancestor climbing, raised min height, overlap merging, max/min section guardrails, expanded keyword list |
| `human/capture/visual_boundaries.py` | **Create** | Background color boundary detection and whitespace gap detection from full-page screenshot |
| `human/capture/pipeline.py` | **Modify** | Pass screenshot path to `extract_sections` for visual boundary fallback; add SPA hydration wait before extraction |
| `human/capture/models.py` | **Modify** | Add `confidence` and `source` fields to `Section` dataclass for tracking detection method |
| `human/capture/segmentation_metrics.py` | **Create** | Automated proxy quality metrics: section height distribution, overlap ratio, coverage gaps, fragmentation ratio |
| `human/tests/test_sections.py` | **Modify** | Update min-height threshold in existing test; add tests for ancestor climbing, overlap merge, guardrails |
| `human/tests/test_visual_boundaries.py` | **Create** | Unit tests for background color and whitespace boundary detection |
| `human/tests/test_segmentation_metrics.py` | **Create** | Unit tests for proxy quality metric computation |

### Step-by-Step Implementation

#### Step 1: Extend the `Section` model (models.py)

Add two optional fields to the `Section` dataclass to track provenance:

```python
@dataclass
class Section:
    name: str
    bbox: BoundingBox
    index: int
    confidence: float = 1.0          # 0-1, how confident the detection is
    source: str = "dom_semantic"      # "dom_semantic", "dom_heading", "dom_class", "visual_bg", "visual_whitespace"
```

`BoundingBox` already has `overlaps()`, `overlap_area()`, and `area` -- these are sufficient for the merge logic. No changes needed to `BoundingBox` itself.

**Why first:** Every subsequent step tags sections with `source` and `confidence`. Doing this first keeps the data model ahead of the logic.

#### Step 2: Implement ancestor climbing in sections.py

Replace the current heading-parent logic (lines 65-75 of `human/capture/sections.py`) with an `_find_section_ancestor` coroutine:

```python
_MIN_SECTION_HEIGHT = 150  # up from 50
_MAX_ANCESTOR_CLIMB = 8
_SEMANTIC_CONTAINERS = {"section", "article", "main"}

async def _find_section_ancestor(heading_el, min_height=250):
    """Walk up the DOM from a heading to find the enclosing visual section."""
    current = heading_el
    for _ in range(_MAX_ANCESTOR_CLIMB):
        parent_handle = await current.evaluate_handle("el => el.parentElement")
        if parent_handle is None:
            break
        parent_el = parent_handle.as_element()
        if parent_el is None:
            break
        bbox = await parent_el.bounding_box()
        if bbox and bbox["height"] >= min_height:
            return parent_el, bbox
        tag = await parent_el.evaluate("el => el.tagName.toLowerCase()")
        if tag in _SEMANTIC_CONTAINERS:
            return parent_el, bbox
        current = parent_handle
    # Fallback: return the heading's own bbox
    return heading_el, await heading_el.bounding_box()
```

The heading-delimited loop in `extract_sections` changes from:

```python
parent = await el.evaluate_handle("el => el.parentElement")
parent_bbox = await parent.as_element().bounding_box() if parent else None
raw.append({"name": name, "bbox": parent_bbox or bbox})
```

to:

```python
ancestor_el, ancestor_bbox = await _find_section_ancestor(el, min_height=250)
raw.append({"name": name, "bbox": ancestor_bbox or bbox, "source": "dom_heading"})
```

Also tag each raw entry in the semantic and class-name loops with `"source": "dom_semantic"` and `"source": "dom_class"` respectively.

#### Step 3: Raise minimum height and add overlap merge

**3a. Raise `_MIN_HEIGHT_PX` from 50 to 150.**

This is a one-line change. The research doc recommends 150 as sections under that height produce unreliable saliency crops.

**3b. Add overlap merge pass** after deduplication (after the `seen_keys` loop, before sorting). The algorithm:

```python
def _merge_overlapping_sections(sections: list[Section], iou_threshold=0.5) -> list[Section]:
    """Merge section pairs that overlap by more than iou_threshold of the smaller's area."""
    merged = True
    while merged:
        merged = False
        for i in range(len(sections)):
            for j in range(i + 1, len(sections)):
                overlap = sections[i].bbox.overlap_area(sections[j].bbox)
                smaller_area = min(sections[i].bbox.area, sections[j].bbox.area)
                if smaller_area > 0 and overlap / smaller_area > iou_threshold:
                    # Merge: union bbox, keep the more descriptive name
                    merged_bbox = _union_bbox(sections[i].bbox, sections[j].bbox)
                    name = sections[i].name if len(sections[i].name) > len(sections[j].name) else sections[j].name
                    sections[i] = Section(name=name, bbox=merged_bbox, index=0)
                    sections.pop(j)
                    merged = True
                    break
            if merged:
                break
    return sections
```

Where `_union_bbox` computes the smallest bounding box containing both inputs (using `BoundingBox` properties `x`, `y`, `x2`, `y2`).

**3c. Add max section cap (15) and min section floor (3 for pages >2000px).** After merge and sort:

- If `len(sections) > 15`: iteratively merge the two closest sections (by vertical gap) until at or below 15.
- If `len(sections) < 3` and we know the page is tall (>2000px from screenshot or page evaluation): trigger visual boundary fallback (Step 5).

#### Step 4: Expand keyword list

Add Whop-specific patterns to `_COMMON_NAMES`:

```python
_COMMON_NAMES = [
    # existing...
    "plan", "tier", "checkout", "community", "membership",
    "creator", "included", "access",
]
```

Trivial change, no structural impact.

#### Step 5: Create visual boundary detection (visual_boundaries.py)

New module with two functions that operate on the full-page screenshot (PIL Image):

**5a. `detect_background_boundaries(screenshot_path, delta_threshold=15.0)`**

- Open the image with PIL
- Sample pixel colors at `(center_x, y)` for y in `range(0, height, 50)`
- Convert RGB to LAB color space (using a lightweight conversion -- colorsys or a small helper, avoiding heavy deps)
- Find y-positions where consecutive color samples differ by more than `delta_threshold` in LAB Euclidean distance
- Return list of y-pixel boundary positions

**5b. `detect_whitespace_gaps(screenshot_path, gap_threshold=30)`**

- For each row, check if the row's pixel variance is below a threshold (indicating a uniform/empty row)
- Find contiguous runs of uniform rows taller than `gap_threshold` pixels
- Return the midpoint y-position of each gap as a boundary

**5c. `visual_sections_from_boundaries(boundaries, page_height, min_height=150)`**

- Convert boundary y-positions into Section objects spanning between consecutive boundaries
- Filter out sections below `min_height`
- Tag each with `source="visual_bg"` or `source="visual_whitespace"`

**Color conversion note:** LAB conversion can be done with a simple sRGB-to-LAB formula (about 20 lines). We do NOT need scikit-image or OpenCV. PIL is already a dependency (`human/capture/crops.py` imports it).

#### Step 6: Wire visual fallback into the pipeline

**6a. Modify `extract_sections` signature** to accept an optional `screenshot_path: Path | None = None`:

```python
async def extract_sections(page: Page, screenshot_path: Path | None = None) -> list[Section]:
```

**6b. At the end of `extract_sections`**, after the DOM-based extraction, merge, and guardrail checks:

```python
# Visual fallback: if too few sections and screenshot available
if len(sections) < 3 and screenshot_path is not None:
    page_height = await page.evaluate("() => document.body.scrollHeight")
    if page_height > 2000:
        from human.capture.visual_boundaries import detect_background_boundaries, visual_sections_from_boundaries
        bg_boundaries = detect_background_boundaries(screenshot_path)
        visual_secs = visual_sections_from_boundaries(bg_boundaries, page_height)
        sections = _merge_all(sections, visual_secs)
```

**6c. Modify `pipeline.py`** to change the call order slightly. Currently the screenshot is taken AFTER section extraction (step 5 in pipeline). For the visual fallback, we have two options:

- **Option A (minimal change):** Keep current order. Run `extract_sections` first (DOM-only). If it produces fewer than 3 sections, take the screenshot early and re-run with visual fallback. This avoids changing the pipeline flow for the common case.
- **Option B (reorder):** Move screenshot capture before section extraction. This is cleaner but changes the pipeline ordering.

**Recommended: Option A.** The common case (well-structured pages) should not pay the cost of screenshot-before-sections. The fallback path runs only when DOM heuristics fail.

#### Step 7: Add SPA hydration wait

In `pipeline.py`, after `page.goto()` and before `extract_sections()`, add framework-specific hydration checks:

```python
# Wait for SPA hydration
await page.wait_for_load_state("networkidle")
# Check for common framework hydration signals
try:
    await page.wait_for_function(
        """() => {
            // Next.js
            if (window.__NEXT_DATA__) return true;
            // Vue
            if (document.querySelector('[data-v-]') || document.querySelector('.__vue-app__')) return true;
            // React
            if (document.querySelector('[data-reactroot]')) return true;
            // Generic: DOM stable
            return document.readyState === 'complete';
        }""",
        timeout=5000,
    )
except Exception:
    pass  # Timeout is fine — we tried
```

This is a small addition to the pipeline with a 5-second timeout cap. The `wait_until="networkidle"` already exists in `page.goto()`, so this is additive for framework-specific signals.

#### Step 8: Create proxy quality metrics (segmentation_metrics.py)

A diagnostic module (not in the hot path) for evaluating segmentation quality without ground truth:

```python
@dataclass
class SegmentationQuality:
    section_count: int
    mean_height_px: float
    median_height_px: float
    pct_under_200px: float          # fraction of sections < 200px
    pct_over_half_page: float       # fraction of sections > 50% page height
    overlap_ratio: float            # total overlap area / total section area
    coverage_pct: float             # fraction of page height covered
    gap_count: int                  # number of uncovered gaps > 50px
    fragmentation_flag: str         # "ok", "over_segmented", "under_segmented"

def compute_quality(sections: list[Section], page_height: float) -> SegmentationQuality:
    ...
```

This is called optionally (e.g., in a diagnostic CLI or test harness) to flag pages where segmentation may be poor.

#### Step 9: Update existing tests and add new ones

**9a. Update `test_sections.py`:**

- `test_filters_small_sections`: Change assertion from "30 not in heights" to verify sections under 150px are filtered. The test fixture creates a 30px section; it should still be filtered. Add a test with a 120px section to verify the new threshold.
- Add `test_ancestor_climbing`: Mock a heading element with a 60px parent, an ancestor at depth 3 with 300px height. Verify the ancestor's bbox is used.
- Add `test_overlap_merge`: Two sections overlapping by 60% of the smaller. Verify they merge into one.
- Add `test_max_section_cap`: Feed 20 sections, verify output is at most 15.
- Add `test_whop_keywords`: Verify new keywords like "membership" and "community" are detected.

**9b. Create `test_visual_boundaries.py`:**

- Test that alternating background colors (e.g., white and blue bands) produce boundaries at the transitions.
- Test that uniform images produce no boundaries.
- Test whitespace gap detection with synthetic images.

**9c. Create `test_segmentation_metrics.py`:**

- Test coverage computation with known section layouts.
- Test overlap ratio with overlapping and non-overlapping sections.
- Test fragmentation flags.

### Testing Strategy

1. **Unit tests (no browser needed):** All new logic is testable with mock Playwright handles (existing pattern in `conftest.py`) and synthetic PIL images. No real browser or network required.

2. **Ancestor climbing tests:** Extend the `_make_element_handle` fixture to support a chain of parent handles (depth > 1). The current fixture already mocks `evaluate_handle` for one level of parent; extend it to return a chain.

3. **Visual boundary tests:** Create small synthetic PNG images in memory (`Image.new()` then draw colored bands) and pass to `detect_background_boundaries`. No screenshot capture needed.

4. **Integration test:** Add a test in `test_pipeline.py` that runs `extract_sections` on a mock page with minimal DOM structure and a provided screenshot, verifying the visual fallback triggers and produces sections.

5. **Regression validation:** Run the pipeline against 5-10 real Whop store URLs and log `SegmentationQuality` metrics before and after the changes. This is manual but provides the clearest signal.

### Dependencies and Blockers

| Dependency | Status | Blocker? |
|------------|--------|----------|
| PIL (Pillow) | Already imported in `crops.py` | No |
| Playwright async API | Already the core browser dependency | No |
| numpy | Already used in `analysis/scroll.py` | No |
| Ground-truth annotations | Not collected | Blocks quantitative evaluation (not implementation) |
| LAB color space conversion | Needs ~20 lines of math or `colorsys` | No external dep needed |
| Downstream consumers (crops, scroll, section_mapper) | Use `Section.bbox` and `Section.index` | No changes needed -- Section interface is preserved |

**Key non-blocker:** The `Section` dataclass gains two optional fields (`confidence`, `source`) with defaults, so all existing code that creates or consumes `Section` objects continues to work unchanged.

### Estimated Complexity

**Medium-Large (M-L)** -- 1 new module (~120 lines for visual boundaries), 1 new diagnostic module (~80 lines for metrics), significant modifications to `sections.py` (~100 lines of new logic for ancestor climbing + merge + guardrails), small modifications to `pipeline.py` and `models.py`, 3 test files updated/created. No architectural changes -- the pipeline entry point and data flow remain identical. The `extract_sections` function signature gains one optional parameter. All downstream modules (`crops.py`, `scroll.py`, `section_mapper.py`, `elements.py`) are unaffected because the `Section` interface is backward-compatible.
