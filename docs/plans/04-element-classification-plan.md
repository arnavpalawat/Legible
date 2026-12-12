# Plan: Element Importance Classification

## Goal

Replace the current generative-API-based element classification in `d1_classify.py` with Liquid AI's decision API (Noul + Score primitives), add heuristic signal boosting, and implement confidence-tiered thresholding -- so that `importance_prob` becomes a calibrated probability rather than an arbitrary 0.9/0.2 mapping, and `conversion_score` becomes a probability-weighted float rather than a parsed integer.

## Files to Create/Modify

| File | Action | Purpose |
|------|--------|---------|
| `human/capture/d1_classify.py` | **Modify** | Switch from `chat/completions` to `decisions/v1/systemone`; use Noul for `importance_prob` and Score for `conversion_score`; add improved prompts with anchored rubric; keep generative fallback with better prompt |
| `human/capture/heuristics.py` | **Create** | Compute heuristic feature signals per element (CTA keyword match, tag type, bbox area percentile, above-fold check, section-has-pricing, href pattern analysis); expose `compute_heuristic_features()` |
| `human/capture/ensemble.py` | **Create** | Combine d1 calibrated probability with heuristic features via weighted sum (hand-tuned initial weights); implement three-tier confidence thresholding (>=0.8 trust model, 0.3-0.8 use ensemble, <0.3 trust model) |
| `human/capture/models.py` | **Modify** | Widen `conversion_score` type from `int` to `float` (Score primitive returns a probability-weighted float); update `source` Literal to include `"d1_decision"` and `"d1_ensemble"` |
| `human/capture/pipeline.py` | **Modify** | Wire ensemble step after d1 classification; pass `d1_section_analyses` to ensemble for section-has-pricing signal |
| `human/tests/test_d1_classify.py` | **Modify** | Update expected values: `importance_prob` is now a float from decision API (not 0.9/0.2); `conversion_score` is now float; add tests for decision API path and generative fallback |
| `human/tests/test_heuristics.py` | **Create** | Unit tests for each heuristic signal computation |
| `human/tests/test_ensemble.py` | **Create** | Unit tests for weighted combination, confidence thresholding logic, and edge cases |
| `human/analysis/detections/d1_rules.py` | **Modify** | Update `detect_missing_trust_near_cta` threshold comparison to work with float `conversion_score` (currently `>= 4`, needs `>= 4.0`) |

## Step-by-Step Implementation

### Step 1: Update data models (`human/capture/models.py`)

**1a.** Change `InteractiveElement.conversion_score` type from `int` to `float`. The Score primitive returns a probability-weighted float in [1.0, 5.0], not a discrete integer. Default remains `0` (meaning unscored).

**1b.** Expand the `source` Literal type to include `"d1_decision"` (classified via decision API) and `"d1_ensemble"` (classified via decision API + heuristic ensemble):

```python
source: Literal["detected", "whop_funnel", "d1_classified", "d1_decision", "d1_ensemble"] = "detected"
conversion_score: float = 0.0  # 1.0-5.0 (0.0 means unscored)
```

**1c.** Keep backward compatibility: existing code that checks `conversion_score >= 4` will work since Python compares int to float seamlessly. The `d1_classified` source value remains valid for the generative fallback path.

### Step 2: Rewrite the decision API call (`human/capture/d1_classify.py`)

**2a.** Add a new constant for the decision API endpoint:

```python
LIQUID_DECISION_API = "https://api.liquid.ai/decisions/v1/systemone"
```

**2b.** Create `_classify_single_decision()` that calls the decision API with two typed questions:

- **Noul question** with the improved prompt from research doc Section 3.3 (includes explicit examples of important and unimportant elements, states that most elements are NOT important):

```python
{
    "type": "noul",
    "question": "You are classifying an interactive element on an e-commerce product page. "
                "The element is outlined in red in the image. "
                "An element is IMPORTANT if a visitor who wants to purchase would need to "
                "see, read, or click it to complete their buying decision. Examples: "
                "IMPORTANT: 'Add to Cart', 'Buy Now', pricing toggles, plan selectors, checkout links. "
                "NOT IMPORTANT: social media links, navigation, footer links, 'Share' buttons, "
                "language selectors, cookie consent, decorative elements. "
                "Most elements on a page are NOT important. "
                "Is this element important for completing a purchase?"
}
```

- **Score question** with the anchored 5-point rubric:

```python
{
    "type": "score",
    "question": "Rate this element's role in the conversion flow:",
    "scale": [
        "1 - Decorative or site-wide navigation (logo, footer, social links)",
        "2 - Informational but not purchase-related (blog links, about page, FAQ toggle)",
        "3 - Supports the purchase decision indirectly (reviews, testimonials, feature list)",
        "4 - Directly influences the purchase decision (pricing toggle, plan comparison)",
        "5 - Required to complete a purchase (checkout button, add-to-cart, plan selector)",
    ]
}
```

Returns `(float, float)` -- the raw Noul probability and the probability-weighted Score value.

**2c.** Rename the existing `_classify_single()` to `_classify_single_generative()` and improve its prompt to use the anchored rubric from Section 3.3 plus 3 few-shot examples. This becomes the fallback when the decision API is unreachable.

**2d.** Update `classify_elements()` to try the decision API first. If the decision endpoint returns an HTTP error (e.g., 404 if the endpoint is not yet available, or 500), fall back to the generative path. Per-element failures still fall back to defaults.

**2e.** Set `source = "d1_decision"` when classified via the decision API, and `source = "d1_classified"` when classified via the generative fallback.

### Step 3: Create the heuristic feature module (`human/capture/heuristics.py`)

Compute cheap, deterministic signals for each element. Each function returns a float in [0.0, 1.0]:

**3a. `has_cta_keyword(el)`** -- Reuses the keyword set from `d1_rules.py._CTA_KEYWORDS`. Returns 1.0 if any keyword is found in `el.text.lower()`, else 0.0.

**3b. `is_button_tag(el)`** -- Returns 1.0 if `el.tag in ("button", "input")`, else 0.0.

**3c. `bbox_area_percentile(el, all_elements)`** -- Computes the percentile rank of `el.bbox.area` relative to all elements on the page. Larger elements are more likely to be primary CTAs.

**3d. `is_above_fold(el, viewport_height=800)`** -- Returns 1.0 if `el.bbox.y < viewport_height`, else 0.0.

**3e. `section_has_pricing(el, d1_analyses)`** -- Looks up the element's `section_idx` in the `D1SectionAnalysis` list and returns 1.0 if `has_pricing` is True.

**3f. `href_matches_purchase_url(el)`** -- Checks `el.href` against purchase URL patterns: `/checkout`, `/plans`, `/pricing`, `/subscribe`, `/cart`, `/buy`. Returns 1.0 if matched, else 0.0.

**3g. `compute_heuristic_features(el, all_elements, d1_analyses)`** -- Returns a dict mapping feature names to float values for one element.

### Step 4: Create the ensemble module (`human/capture/ensemble.py`)

**4a.** Define hand-tuned initial weights (these will be replaced by logistic regression weights once a labeled dataset exists):

```python
_WEIGHTS = {
    "d1_importance_prob": 0.50,
    "has_cta_keyword": 0.15,
    "is_button_tag": 0.05,
    "bbox_area_percentile": 0.05,
    "is_above_fold": 0.05,
    "section_has_pricing": 0.10,
    "href_matches_purchase_url": 0.10,
}
```

**4b.** `ensemble_score(d1_prob, heuristic_features)` -- Computes weighted sum, clamps to [0.0, 1.0].

**4c.** `apply_confidence_thresholding(d1_prob, ensemble_prob)` -- Implements the three-tier logic from research doc Section 9.3:
- If `d1_prob >= 0.8`: final `importance_prob = d1_prob` (trust the model).
- If `d1_prob < 0.3`: final `importance_prob = d1_prob` (trust the model in the negative).
- If `0.3 <= d1_prob < 0.8`: final `importance_prob = ensemble_prob` (uncertain; heuristics help).

**4d.** `classify_with_ensemble(elements, d1_analyses)` -- The top-level function that takes the d1-classified elements and applies heuristic boosting + thresholding. Elements already tagged `"whop_funnel"` are skipped. Elements processed through the ensemble get `source = "d1_ensemble"`.

### Step 5: Wire ensemble into the pipeline (`human/capture/pipeline.py`)

After step 8 (d1 classification), add step 8b (ensemble):

```python
# 8. d1 classification
elements = await classify_elements(elements, crops, sections)

# 8b. Ensemble with heuristic signals
from human.capture.ensemble import classify_with_ensemble
elements = classify_with_ensemble(elements, d1_analyses)
```

The ensemble step is synchronous (no API calls) and takes the already-computed `d1_section_analyses` to access per-section `has_pricing` flags. Note that `d1_analyses` must be computed before the ensemble step, which means reordering steps 8 and 9 or computing `d1_analyses` earlier. Currently step 9 runs after step 8. The simplest fix: move `analyze_sections` (step 9) to run before or in parallel with `classify_elements` (step 8), since they are independent.

### Step 6: Update downstream consumer (`human/analysis/detections/d1_rules.py`)

The `detect_missing_trust_near_cta` function already uses `e.conversion_score >= 4`. Since Python handles `float >= int` comparisons correctly, this technically needs no code change, but update the type annotation in comments and make the comparison explicitly `>= 4.0` for clarity.

### Step 7: Update existing tests (`human/tests/test_d1_classify.py`)

**7a.** Update `test_api_success` to mock the decision API response format instead of the generative `"YES, 4"` format. The decision API returns structured JSON with `noul_probability` and `score_value` fields (exact field names depend on the Liquid API spec -- need to verify).

**7b.** Add `test_decision_api_fallback_to_generative` -- when the decision endpoint returns 404 or similar, the generative path is used with the improved prompt.

**7c.** Update `test_api_no_response` to verify that the generative fallback now uses the improved prompt and returns a parsed float for `conversion_score`.

**7d.** Keep `test_no_api_key_uses_defaults` and `test_whop_funnel_elements_untouched` unchanged (they still apply).

### Step 8: Create new test files

**8a. `human/tests/test_heuristics.py`:**
- `test_cta_keyword_match_positive` -- "Buy Now" returns 1.0
- `test_cta_keyword_match_negative` -- "Learn More" returns 0.0
- `test_button_tag_vs_link` -- button returns 1.0, anchor returns 0.0
- `test_bbox_area_percentile` -- largest element gets percentile near 1.0
- `test_above_fold_boundary` -- element at y=799 is above fold, y=801 is not
- `test_href_purchase_url_patterns` -- `/checkout/abc` matches, `/blog/abc` does not
- `test_section_has_pricing` -- correctly looks up D1SectionAnalysis

**8b. `human/tests/test_ensemble.py`:**
- `test_high_confidence_trusts_model` -- d1_prob=0.95, ensemble is ignored, final=0.95
- `test_low_confidence_trusts_model` -- d1_prob=0.1, ensemble is ignored, final=0.1
- `test_uncertain_uses_ensemble` -- d1_prob=0.55, ensemble score overrides
- `test_whop_funnel_skipped` -- whop_funnel elements pass through unchanged
- `test_weights_sum_to_one` -- verify `_WEIGHTS` values sum to 1.0
- `test_ensemble_score_clamped` -- result stays in [0.0, 1.0] even with extreme inputs

## Testing Strategy

1. **Unit tests (no API calls):** All heuristic functions tested with synthetic `InteractiveElement` instances. Ensemble logic tested with hand-crafted d1 probabilities and feature dicts.

2. **Mocked integration tests:** `classify_elements` tested with mocked `httpx.AsyncClient` returning decision API-shaped JSON responses. Fallback path tested by making the decision endpoint mock raise an error while the generative endpoint mock succeeds.

3. **Pipeline integration test:** The full `classify_elements` -> `classify_with_ensemble` chain tested with no API key (default scores) to verify the ensemble still runs and produces valid output even with 0.5 default probabilities.

4. **Backward compatibility:** Verify that elements with `source="d1_classified"` (generative fallback) still work in `d1_rules.py` detections.

5. **Manual smoke test (requires LIQUID_API_KEY):** Run on a real Whop store page, print element classifications, and visually verify that obvious CTAs get high scores and footer links get low scores.

## Dependencies and Blockers

| Dependency | Status | Blocker? |
|------------|--------|----------|
| `httpx` (async HTTP client) | Already in use | No |
| `Pillow` (image annotation) | Already in use | No |
| Liquid AI Decision API (`decisions/v1/systemone`) | Documented in research doc; endpoint existence unverified | **Yes -- must verify API availability and response schema before implementing Step 2.** If the endpoint does not exist or the response format differs from documented, the decision API path cannot be built. The generative fallback with improved prompts can still proceed. |
| `D1SectionAnalysis.has_pricing` | Already computed in step 9 of pipeline | No, but requires reordering pipeline steps so section analysis runs before ensemble |
| Labeled dataset (500+ elements) | Not collected | Blocks replacing hand-tuned weights with logistic regression; not needed for initial implementation |
| `numpy` / `scikit-learn` | Not currently imported in capture modules | Not needed for hand-tuned weights; would be needed later for logistic regression |

## Estimated Complexity

**Medium (M)** -- 2 new modules (~100 lines each), 3 modifications to existing files, 2 new test files, 1 updated test file. No architectural changes to the pipeline structure beyond adding one synchronous post-processing step and potentially reordering two independent async steps. The primary risk is the unverified Liquid Decision API endpoint schema.
