## Plan: Cross-Layer Score Fusion

Below is the concrete implementation plan for upgrading the score fusion system in `behavior_profile.py`, following the recommendations from the research document `docs/research/08-cross-layer-score-fusion.md`.

---

### Goal

Replace the fixed-weight, fixed-threshold score fusion in Phase 5 (behavior compilation) with a principled system that: (1) normalizes sub-scores via sigmoid normalization before fusion, (2) adapts fusion weights based on per-layer confidence, (3) classifies weak sections using adaptive GMM clustering instead of a hard threshold, (4) computes a multi-component flow score capturing transition smoothness/momentum/recovery/CTA proximity, and (5) applies strategic section-type weighting. The changes must be backward-compatible -- the existing `PageBehaviorCompilation` and `SectionScores` output schemas remain stable, with new fields added additively.

---

### Files to Create/Modify

| File | Action | Purpose |
|------|--------|---------|
| `human/analysis/score_fusion.py` | **Create** | New module: sigmoid normalization, confidence estimation, adaptive weight computation, GMM weak-section classification, multi-component flow score, section-type weighting, and rank-consistency check |
| `human/analysis/behavior_profile.py` | **Modify** | Replace inline `_compute_overall`, `_compute_flow_score`, and `is_weak` logic with calls to `score_fusion` module; thread confidence and section-type info through `compile_behavior` |
| `human/config.py` | **Modify** | Add optional fields to `SectionScores` (confidence, normalized sub-scores, section_type) and `PageBehaviorCompilation` (flow sub-components, fusion_metadata, score_partial flag) |
| `human/capture/models.py` | **Modify** | Add optional `section_type: str = "default"` field to `Section` dataclass for heuristic type classification |
| `human/analysis/section_classifier.py` | **Create** | Heuristic section-type classifier based on heading keywords, element types, and vertical position |
| `human/tests/test_score_fusion.py` | **Create** | Unit tests for normalization, adaptive weights, GMM classification, flow score components, section weighting, and rank consistency |
| `human/requirements.txt` | **Modify** | Add `scikit-learn>=1.3` for GaussianMixture |
| `docs/workflows/human-benchmarking.md` | **Modify** | Update Phase 5 scoring section (5.2) to document the new fusion logic, confidence weighting, and flow score components |

---

### Step-by-Step Implementation

#### Step 1: Add `scikit-learn` dependency

Add `scikit-learn>=1.3` to `human/requirements.txt` under a new comment block `# Score fusion`. This is required for `sklearn.mixture.GaussianMixture` used in adaptive weak-section classification.

#### Step 2: Extend data models in `human/config.py`

**2a. Extend `SectionScores`** with optional metadata fields:

```python
@dataclass
class SectionScores:
    gaze_score: float
    brain_score: float
    scroll_score: float
    overall_score: float
    is_weak: bool
    # New fields (backward-compatible defaults)
    gaze_confidence: float = 1.0
    brain_confidence: float = 1.0
    scroll_confidence: float = 1.0
    section_type: str = "default"
    fusion_weights: dict = field(default_factory=dict)  # actual weights used
```

**2b. Extend `PageBehaviorCompilation`** with flow sub-components and metadata:

```python
@dataclass
class PageBehaviorCompilation:
    # ... existing fields ...
    # New fields
    flow_components: dict = field(default_factory=dict)  # smoothness, momentum, recovery, cta_proximity
    score_partial: bool = False  # True when brain layer was unavailable
    fusion_metadata: dict = field(default_factory=dict)  # normalization params, weight rationale
```

#### Step 3: Add `section_type` to `Section` model in `human/capture/models.py`

Add `section_type: str = "default"` to the `Section` dataclass. This is a soft extension -- all existing code that creates `Section` objects without this field will get the default.

#### Step 4: Create `human/analysis/section_classifier.py`

A small module (~80 lines) with heuristic section-type classification:

- `classify_section_type(section: Section, elements: list[InteractiveElement]) -> str`
- Uses keyword matching on `section.name` (e.g., "hero", "pricing", "faq", "footer", "review"/"testimonial" for social_proof)
- Falls back to positional heuristics: first section is `hero`, last section is `footer` if name contains footer-like keywords
- Checks element types: if section contains a high-`conversion_score` button and pricing patterns, label as `pricing` or `cta`
- Returns one of: `"hero"`, `"social_proof"`, `"pricing"`, `"cta"`, `"features"`, `"faq"`, `"footer"`, `"default"`

The keyword patterns are:

| Type | Name keywords | Element signals |
|------|--------------|-----------------|
| `hero` | hero, banner, above-fold, landing | First section by index |
| `pricing` | pricing, plans, price, subscribe | Contains `$` patterns in elements |
| `social_proof` | review, testimonial, trust, member, customer | Contains social proof regex matches |
| `cta` | join, start, signup, get started, buy | Contains button with `conversion_score >= 4` |
| `faq` | faq, question, help, support | Contains `?` in element text |
| `footer` | footer, copyright, legal | Last section by index + keyword match |
| `features` | feature, benefit, what you get | -- |

#### Step 5: Create `human/analysis/score_fusion.py` (core module, ~300 lines)

This is the main new file. It contains all fusion logic extracted from `behavior_profile.py` plus the new capabilities.

**5a. Sigmoid normalization**

```python
CALIBRATION_DEFAULTS = {
    "gaze":   {"mu": 50.0, "sigma": 20.0, "clip_min": 0.0, "clip_max": 100.0},
    "brain":  {"mu": 50.0, "sigma": 20.0, "clip_min": 0.0, "clip_max": 100.0},  # after z-to-100 mapping
    "scroll": {"mu": 55.0, "sigma": 15.0, "clip_min": 15.0, "clip_max": 95.0},
}

def normalize_score(raw: float, layer: str, k: float = 1.0) -> float:
    """Sigmoid normalization: 1 / (1 + exp(-k * (s - mu) / sigma)), scaled to 0-100."""
    params = CALIBRATION_DEFAULTS[layer]
    clipped = max(params["clip_min"], min(params["clip_max"], raw))
    z = (clipped - params["mu"]) / params["sigma"]
    normalized = 1.0 / (1.0 + math.exp(-k * z))
    return normalized * 100.0
```

Population-level `mu`/`sigma` start as hardcoded defaults. A `calibration_params.json` override is loaded if present (same pattern as `01-foveacast-calibration-plan.md`).

**5b. Per-layer confidence estimation**

```python
def estimate_gaze_confidence(sal: SectionSaliency | None) -> float:
    """Confidence [0, 1] based on peak saliency magnitude."""
    if sal is None:
        return 0.0
    w3s = sal.windows.get("3s")
    if w3s is None:
        return 0.3
    if w3s.peak > 0.5:
        return 1.0
    if w3s.peak > 0.2:
        return 0.7
    return 0.4

def estimate_brain_confidence(
    composites: dict[str, float],
    tribe_available: bool,
) -> float:
    """Confidence [0, 1] based on TRIBE availability and composite variance."""
    if not tribe_available or not composites:
        return 0.0
    values = list(composites.values())
    if len(values) < 2:
        return 0.3
    variance = float(np.var(values))
    if variance < 0.01:  # flat composites = unreliable
        return 0.3
    return min(1.0, 0.5 + variance)

def estimate_scroll_confidence(scroll: ScrollBehavior | None) -> float:
    """Confidence [0, 1] based on dwell time and data points."""
    if scroll is None:
        return 0.0
    if scroll.dwell_sec > 2.0:
        return 1.0
    if scroll.dwell_sec > 0.5:
        return 0.6
    return 0.3
```

**5c. Adaptive weight computation**

```python
BASE_WEIGHTS = {"gaze": 0.35, "brain": 0.40, "scroll": 0.25}
MIN_WEIGHT = 0.05

def compute_adaptive_weights(
    confidences: dict[str, float],
    base: dict[str, float] = BASE_WEIGHTS,
) -> tuple[dict[str, float], bool]:
    """Return (weights, is_partial). is_partial=True when any layer has conf=0."""
    adjusted = {k: max(base[k] * confidences[k], MIN_WEIGHT) for k in base}
    total = sum(adjusted.values())
    weights = {k: v / total for k, v in adjusted.items()}
    is_partial = any(c == 0.0 for c in confidences.values())
    return weights, is_partial
```

**5d. Section-type weighting**

```python
SECTION_TYPE_WEIGHTS = {
    "hero": 1.5, "social_proof": 1.2, "pricing": 1.5,
    "cta": 1.3, "features": 1.0, "faq": 0.8,
    "footer": 0.5, "default": 1.0,
}
```

Applied as a multiplier during page-level flow aggregation.

**5e. Multi-component flow score**

```python
def compute_flow_score(
    section_scores: list[float],
    section_types: list[str],
    section_dwells: list[float],
) -> dict:
    """
    Returns dict with: flow_score, smoothness, momentum, recovery, cta_proximity,
    section_quality_avg (the old dwell-weighted average, kept for compatibility).
    """
```

Implementation follows the research doc Section 6.2 exactly:
- **Smoothness**: penalize drops between adjacent sections
- **Momentum**: Spearman rank correlation between position and score (uses `scipy.stats.spearmanr`, already a dependency)
- **Recovery**: average recovery after dips
- **CTA proximity**: distance from best section to last CTA-type section
- **Weights**: 0.35 smoothness + 0.25 momentum + 0.20 recovery + 0.20 CTA proximity

Also computes `section_quality_avg` as the old dwell-weighted, section-type-weighted average for backward reference.

**5f. Adaptive weak-section classification (GMM)**

```python
def classify_weak_sections(
    scores: list[float],
    min_sections_for_clustering: int = 5,
    absolute_threshold: float = 40.0,
    weak_cluster_ceiling: float = 50.0,
) -> list[bool]:
    """Return list of is_weak booleans, one per section."""
```

For N >= `min_sections_for_clustering`: fit `GaussianMixture(n_components=2)`, assign sections to clusters, mark the lower-mean cluster as weak (but only if that mean is below `weak_cluster_ceiling`). For small N: fall back to `score < absolute_threshold`.

**5g. Rank-consistency check**

```python
def rank_consistency_check(
    gaze_scores: list[float],
    brain_scores: list[float],
    scroll_scores: list[float],
    fused_scores: list[float],
) -> dict:
    """Compare score-based vs rank-based (RRF) fusion to flag disagreements."""
```

Computes Reciprocal Rank Fusion (RRF) as a secondary check. Returns the Spearman correlation between score-based and rank-based orderings, plus any sections where the two methods disagree on weak classification.

#### Step 6: Modify `human/analysis/behavior_profile.py`

This is the integration step. Changes are surgical:

**6a.** Import `score_fusion` and `section_classifier` modules.

**6b.** In `compile_behavior()`, before building profiles:
- Call `section_classifier.classify_section_type()` for each section to populate `section_type`.

**6c.** In the per-section loop:
- Call `score_fusion.normalize_score()` on each raw sub-score before fusion.
- Call the three `estimate_*_confidence()` functions.
- Call `compute_adaptive_weights()` to get per-section weights.
- Replace `_compute_overall()` with: `sum(w * s for w, s in zip(weights, normalized_scores))`.
- Store confidence and weight metadata on `SectionScores`.

**6d.** Replace `_compute_flow_score()` call with `score_fusion.compute_flow_score()`. Store sub-components on `PageBehaviorCompilation.flow_components`.

**6e.** After all sections are scored, replace the per-section `is_weak` assignment with a batch call to `score_fusion.classify_weak_sections()`.

**6f.** Compute `score_partial` flag from `compute_adaptive_weights` return.

**6g.** Run `rank_consistency_check()` and store result in `fusion_metadata`.

**6h.** Remove the now-unused private functions: `_compute_overall`, `_compute_flow_score`, and the `_WEAK_THRESHOLD` constant. Keep `_compute_appeal_score` unchanged (it operates only on gaze and is not part of the fusion changes).

#### Step 7: Update `docs/workflows/human-benchmarking.md`

Update Phase 5 Section 5.2 to reflect:
- Sigmoid normalization step before fusion
- Confidence-weighted adaptive weights (with example when TRIBE unavailable)
- Multi-component flow score definition
- GMM-based weak section classification
- Section-type weighting table
- Note that the old fixed-weight formula is replaced but old schemas are backward-compatible

#### Step 8: Create `human/tests/test_score_fusion.py`

Comprehensive unit tests (~200 lines):

1. **Normalization identity**: `normalize_score(mu, layer)` returns ~50.0 for all layers
2. **Normalization monotonicity**: higher raw score produces higher normalized score
3. **Normalization bounds**: output is always in [0, 100]
4. **Confidence estimation**: `estimate_brain_confidence({}, False)` returns 0.0; real composites with variance return > 0.5
5. **Adaptive weights -- no TRIBE**: brain confidence=0 produces brain weight at floor, gaze+scroll redistribute
6. **Adaptive weights -- all confident**: weights approximate base weights
7. **Adaptive weights sum to 1**: for any confidence inputs
8. **Flow score -- constant sections**: all same score produces smoothness=1.0 and flow near that score
9. **Flow score -- declining sections**: monotonically decreasing scores produce negative momentum
10. **Flow score -- single section**: returns that section's score
11. **GMM weak classification -- clear separation**: scores [20, 25, 80, 85, 90] correctly flags first two as weak
12. **GMM weak classification -- all good**: scores [70, 75, 80, 85] flags none as weak (weak cluster mean > 50)
13. **GMM fallback for small N**: 3 sections uses absolute threshold
14. **Section type classifier**: "Pricing Plans" maps to `pricing`, "FAQ" maps to `faq`
15. **Rank consistency**: identical orderings produce correlation 1.0
16. **Integration test**: `compile_behavior` with mock data produces valid `PageBehaviorCompilation` with new fields populated

---

### Testing Strategy

1. **Unit tests** (`test_score_fusion.py`): Cover each function in `score_fusion.py` and `section_classifier.py` in isolation. Use synthetic scores with known expected outputs.

2. **Regression test**: Run `compile_behavior` on the same mock data as the existing pipeline and verify that the output schema is unchanged (all existing fields present with reasonable values). The scores will differ due to normalization, so test structural validity, not exact values.

3. **Backward compatibility**: Verify that `SectionScores` and `PageBehaviorCompilation` can be serialized to the same JSON schema used by downstream consumers (the data compilation pipeline). New fields have defaults so old consumers ignore them.

4. **Edge cases**: 
   - Zero sections (empty page)
   - Single section (flow score = that section's score, no clustering)
   - All TRIBE unavailable (brain confidence=0, partial flag set)
   - All sections scoring identically (GMM should not crash; smoothness=1.0)

5. **Manual validation**: After implementation, run on 3-5 real Whop store pages and compare old vs new scores side-by-side. Document whether the new scores produce more intuitive weak-section identification.

---

### Dependencies and Blockers

| Dependency | Status | Blocker? |
|------------|--------|----------|
| `numpy` | Already in requirements | No |
| `scipy` (spearmanr) | Already in requirements (`scipy>=1.10`) | No |
| `scikit-learn` (GaussianMixture) | **Not in requirements** | No -- add it; lightweight dependency |
| Population calibration data (mu/sigma) | Not collected | Blocks tuning normalization params, **not** infrastructure. Ship with defaults |
| Whop conversion data | Not available | Blocks weight optimization (Phase 2 of research doc). Not needed now |
| Section heading text | Available via `Section.name` | No |
| Interactive elements per section | Available via `InteractiveElement.section_idx` | No |
| TRIBE availability flag | Currently implicit (empty composites = unavailable) | No -- confidence estimation handles this naturally |

---

### Estimated Complexity

**Medium-Large (M-L)** -- 1 new core module (~300 lines), 1 small new module (~80 lines), 3 model modifications (additive fields), 1 significant refactor of `behavior_profile.py` (replacing ~40 lines of inline scoring with calls to fusion module), 1 test file (~200 lines), 1 requirements update, 1 docs update. No architectural changes -- the Phase 5 compilation boundary stays the same. The main risk is ensuring backward compatibility of the extended dataclasses with any downstream JSON serialization.

---
