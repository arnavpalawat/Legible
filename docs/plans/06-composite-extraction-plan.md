# Plan: Brain Composite Extraction Upgrade

## Goal

Upgrade the composite extraction pipeline to implement the neuroscience-grounded recommendations from `docs/research/06-brain-composite-extraction.md`: update parcel assignments to match the reviewed HCP-MMP1 selections, switch from single-stage flat vertex averaging to two-stage parcel-then-composite aggregation, add the DAN-correction for the Engagement composite, and expose sub-composite scores (DAN/VAN attention, DMN/visual engagement) alongside the main four composites.

## Files to Create/Modify

| File | Action | Purpose |
|------|--------|---------|
| `human/config.py` | **Modify** | Replace `COMPOSITE_PARCELS` with new parcel lists matching research document Section 11; add sub-composite parcel definitions; add `SubCompositeName` type alias; add `SubCompositeTimeseries` dataclass |
| `human/analysis/atlas.py` | **Modify** | Add `build_parcel_index()` function that returns a dict mapping each parcel name to its vertex indices (not just a flat boolean mask); update `build_composite_masks()` to also return per-parcel vertex lists for two-stage aggregation |
| `human/analysis/composites.py` | **Modify** | Rewrite `extract_composites()` to use two-stage parcel-level mean then composite mean; add DAN-correction for engagement; add `extract_sub_composites()` for DAN/VAN/DMN/visual sub-scores; add optional laterality index computation |
| `human/tests/test_composites.py` | **Create** | Unit tests for two-stage aggregation, DAN-correction, sub-composites, laterality index, edge cases |
| `human/tests/test_atlas.py` | **Modify** | Add tests for `build_parcel_index()` and updated mask building |

## Step-by-Step Implementation

### Step 1: Update parcel definitions in `human/config.py`

Replace the existing `COMPOSITE_PARCELS` dict with the research-recommended parcels from Section 11 of the research document. The current definitions have known problems:

- **Attention** currently includes `46` (a decision/dlPFC parcel) and `TPOJ3` (not in the HCP-MMP1 standard set for attention). It is missing PEF, VIP, MIP, 7Am, 7Pm, 7PL, IPS1, V6A, V7, IFJa, IFJp, IFSa.
- **Engagement** currently includes V1 and V2 (primary visual cortex -- the research explicitly says to exclude these as they reflect brightness, not cognitive engagement). It is missing all DMN parcels (10r, 10v, 9m, d32, p32, POS1, POS2, v23ab, d23ab, 31pv, 31pd, PGi, PGs, TGd, TE1a).
- **Reward** is reasonably close but missing subcortical proxy parcels (AVI, AAIC, PoI1, a24, p24).
- **Decision** is missing most of the cingulate/medial parcels (a32pr, p32pr, SCEF, 6ma, 8BM) and some dlPFC parcels (9-46d, i6-8, s6-8, 8Ad, 8BL).

Add a new `COMPOSITE_SUB_PARCELS` dict structured as:

```python
COMPOSITE_SUB_PARCELS: dict[CompositeName, dict[str, list[str]]] = {
    "attention": {
        "dan": ["FEF", "PEF", "LIPv", "LIPd", "VIP", "MIP", "7Am", "7Pm", "7PL", "IPS1", "V6A", "V7"],
        "van": ["TPOJ1", "TPOJ2", "PFm", "IFJa", "IFJp", "IFSa"],
    },
    "engagement": {
        "dmn": ["10r", "10v", "9m", "d32", "p32", "POS1", "POS2", "v23ab", "d23ab", "31pv", "31pd", "PGi", "PGs", "TGd", "TE1a"],
        "visual": ["V3", "V4", "V8", "FFC", "VVC", "PIT", "MT", "MST"],
    },
    "reward": {
        "vmpfc_ofc": ["10r", "10v", "OFC", "pOFC", "11l", "13l", "25", "s32", "p32"],
        "subcortical_proxy": ["AVI", "AAIC", "PoI1", "a24", "p24"],
    },
    "decision": {
        "dlpfc": ["46", "p9-46v", "a9-46v", "9-46d", "i6-8", "s6-8", "8Ad", "8BL"],
        "cingulate_medial": ["a32pr", "p32pr", "SCEF", "6ma", "8BM"],
    },
}
```

The main `COMPOSITE_PARCELS` should be derived as the union of all sub-parcels per composite (flattened).

Add a `DAN_CORRECTION_THRESHOLD` constant (default: -0.5, in z-score units) and `DAN_CORRECTION_WEIGHT` (default: 0.5) for the engagement mind-wandering discount.

Add a `SubCompositeTimeseries` dataclass to hold the sub-scores alongside the main four.

### Step 2: Upgrade atlas module (`human/analysis/atlas.py`)

Add a new function `build_parcel_index()` that, given an `AtlasInfo`, returns a mapping from parcel name to a numpy array of vertex indices (integers, not a boolean mask). This is the data structure needed for two-stage aggregation.

```python
def build_parcel_index(atlas: AtlasInfo) -> dict[str, NDArray[np.intp]]:
    """Map each HCP-MMP1 parcel name -> array of vertex indices in the (20484,) space."""
```

The existing `build_composite_masks()` function should remain for backward compatibility (it is used by downstream code that expects boolean masks, e.g., brain surface visualization). Add a new `build_composite_parcel_groups()` function that returns, for each composite, a list of `(parcel_name, vertex_indices)` tuples -- the structure needed by two-stage extraction.

### Step 3: Rewrite composite extraction (`human/analysis/composites.py`)

Replace the core extraction loop in `extract_composites()`. The current code at line 51 does:

```python
raw = vertices[:, mask].mean(axis=1)  # flat vertex mean
```

The new implementation should do two-stage aggregation:

```python
def _two_stage_mean(
    vertices: NDArray,  # (T, 20484)
    parcel_groups: list[tuple[str, NDArray]],  # [(name, vertex_indices), ...]
) -> NDArray:
    """Parcel-level mean, then composite mean across parcels."""
    parcel_means = []
    for name, indices in parcel_groups:
        if len(indices) == 0:
            continue
        parcel_means.append(vertices[:, indices].mean(axis=1))
    if not parcel_means:
        return np.zeros(vertices.shape[0], dtype=np.float32)
    return np.stack(parcel_means).mean(axis=0)
```

This gives each parcel equal weight regardless of vertex count.

For the **Engagement composite**, after computing the raw DMN sub-score, check if the concurrent DAN attention score (already computed) is below `DAN_CORRECTION_THRESHOLD`. If so, apply the correction weight to the DMN component:

```python
dan_z = ...  # already computed attention DAN sub-score
dmn_raw = _two_stage_mean(vertices, dmn_parcel_groups)
visual_raw = _two_stage_mean(vertices, visual_parcel_groups)

# Pointwise DAN correction: discount DMN when DAN is low (mind-wandering)
correction = np.where(dan_z < DAN_CORRECTION_THRESHOLD, DAN_CORRECTION_WEIGHT, 1.0)
corrected_dmn = dmn_raw * correction

engagement_raw = (corrected_dmn + visual_raw) / 2.0
```

Add `extract_sub_composites()` as a separate function that returns a `SubCompositeTimeseries` with all sub-scores (DAN-attention, VAN-capture, DMN-engagement, visual-engagement, vmPFC-reward, subcortical-proxy-reward, dlPFC-decision, cingulate-decision).

Add an optional `compute_laterality` parameter. When True, compute `(L - R) / (L + R)` per composite using hemisphere-separated parcel groups and return it as an additional field.

Update the function signature to accept parcel groups (from `build_composite_parcel_groups()`) instead of boolean masks. Keep backward compatibility by also accepting masks and falling back to single-stage extraction when parcel groups are not provided.

### Step 4: Update downstream consumers

The `extract_composites()` return type (`CompositeTimeseries`) stays the same, so `weak_moments.py`, `compute_section_means()`, `consumer_behavior.py`, and all visualization code continue to work without changes. The sub-composite and laterality data are purely additive outputs.

### Step 5: Write tests (`human/tests/test_composites.py`)

Tests to write:

1. **Two-stage vs single-stage**: Create a synthetic atlas where one parcel has 100 vertices and another has 10 vertices. Verify that two-stage aggregation gives each parcel equal weight (mean of parcel means), while single-stage would be dominated by the larger parcel.

2. **DAN correction**: Create synthetic data where DAN is below -0.5 SD. Verify the DMN component is weighted by 0.5. When DAN is above -0.5 SD, verify no correction is applied.

3. **Sub-composite output**: Verify that DAN and VAN sub-scores are returned, and that the main attention composite equals the DAN sub-score (since the main composite uses only primary parcels).

4. **Laterality index**: Create left-high, right-low synthetic data. Verify index is positive. Create symmetric data, verify index is near zero.

5. **Empty parcel group**: Verify graceful handling (zeros returned) when a parcel has no matching vertices in the atlas.

6. **Backward compatibility**: Verify that calling `extract_composites()` with boolean masks (old interface) still works.

7. **Section means unchanged**: Verify `compute_section_means()` works identically with the new `CompositeTimeseries` output.

### Step 6: Update `human/tests/test_atlas.py`

Add tests for `build_parcel_index()`:
- Verify every parcel in the atlas labels gets an entry.
- Verify vertex indices are within bounds [0, 20484).
- Verify no vertex appears in two parcels.

Add tests for `build_composite_parcel_groups()`:
- Verify it returns groups for all four composites.
- Verify parcel names match `COMPOSITE_SUB_PARCELS`.

## Testing Strategy

1. **Unit tests** (Step 5-6 above): Run with `pytest human/tests/test_composites.py human/tests/test_atlas.py` using synthetic data only -- no TRIBE model, no GPU, no atlas downloads needed.

2. **Integration smoke test**: On a machine with the HCP-MMP1 atlas cached, load the real atlas, build parcel groups, and verify vertex counts per parcel are in the expected range (30-120 for most HCP-MMP1 parcels on fsaverage5, per the research doc).

3. **Regression check**: Run the full pipeline on a known test video (if available) and compare old vs new composite timeseries. The correlation should be positive (they measure overlapping brain regions) but not identical (different parcels, different aggregation).

4. **Visual sanity check**: Plot composite timeseries from a test run and verify attention peaks during visually complex sections, reward responds to pricing sections, and decision elevates during comparison sections.

## Dependencies and Blockers

| Dependency | Status | Blocker? |
|------------|--------|----------|
| numpy, scipy | Already in use | No |
| nibabel (for HCP-MMP1 loading) | Already in atlas.py | No |
| HCP-MMP1 annot files | Download/cache logic exists | No |
| TRIBE v2 model | Exists in tribe_runner.py | No -- tests use synthetic data |
| Parcel name matching accuracy | HCP-MMP1 uses `L_FEF_ROI` / `R_FEF_ROI` naming | Needs verification -- the existing `build_composite_masks` name-matching logic (strip `L_`/`R_` prefix, compare) must correctly resolve all new parcel names (e.g., `p9-46v`, `a32pr`, `v23ab`). The hyphen and digit-prefixed names need testing. |
| Downstream consumers (weak_moments, section_mapper, consumer_behavior) | All consume `CompositeTimeseries` | No -- return type unchanged |

## Estimated Complexity

**Medium-Large (M-L)** -- 1 config update (~50 lines net), 1 module rewrite (~80 lines changed in composites.py), 1 module addition (~40 lines in atlas.py), 1 new test file (~150 lines), 1 test file update (~40 lines). No architectural changes -- the data flow remains TRIBE -> atlas -> composites -> downstream. The main risk is parcel name matching: the HCP-MMP1 annot files use names like `L_p9-46v_ROI` and the matching logic in `build_composite_masks` does string stripping that may not handle all patterns correctly. This should be verified against a real loaded atlas before trusting the parcel assignments.

---
