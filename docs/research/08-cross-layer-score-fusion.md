# Cross-Layer Score Fusion in the Human Benchmarking Pipeline

> **Purpose:** Research document exploring how to improve the accuracy of fusing `gaze_score`, `brain_score`, and `scroll_score` into per-section `overall_score`, and rolling those up into page-level `appeal_score`, `flow_score`, and `human_score`. Covers normalization, weighting, confidence adjustment, threshold selection, and validation strategies.
>
> **Status:** Research notes. No code changes proposed yet.
>
> **Date:** December 12, 2026.

---

## 1. The Current Fusion Pipeline

The human benchmarking workflow (`docs/workflows/human-benchmarking.md`, Phase 5) currently uses fixed-weight linear combination:

```
overall_score = 0.35 * gaze_score + 0.40 * brain_score + 0.25 * scroll_score
```

Page-level scores:
```
appeal_score  = f(1s saliency on full landing page)   # standalone, not fused
flow_score    = dwell-weighted average of section overall_scores
human_score   = 0.4 * appeal_score + 0.6 * flow_score
```

Sections with low `overall_score` get `is_weak = true`, but the threshold is not formally defined.

**Known problems:**
1. The three sub-scores live on different scales before the 0-100 normalization step.
2. Weights (0.35/0.40/0.25) are hand-picked, not validated.
3. TRIBE may be unavailable or synthetic (no GPU), making `brain_score` unreliable, but its weight stays at 0.40 regardless.
4. `flow_score` averages section quality but does not measure cross-section transitions.
5. The `is_weak` cutoff is undefined: the workflow says "low overall_score" without specifying a threshold.

---

## 2. Score Fusion Methods: A Taxonomy

The multimodal fusion literature distinguishes three broad families at the score level (Jain et al., 2005; survey in Springer VLDB Journal, 2024):

### 2.1 Fixed-Rule Fusion

| Method | Formula | Strengths | Weaknesses |
|--------|---------|-----------|------------|
| **Simple average** | `(s1 + s2 + s3) / 3` | No tuning required | Assumes equal reliability |
| **Weighted average** | `w1*s1 + w2*s2 + w3*s3` | Encodes domain knowledge | Weights are static; wrong if conditions change |
| **CombSUM** | Sum of normalized scores | Standard in IR fusion | Sensitive to normalization choice |
| **CombMNZ** | CombSUM * count(nonzero scores) | Rewards agreement across sources | Penalizes missing modalities harshly |
| **Max fusion** | `max(s1, s2, s3)` | Captures best-case signal | Ignores disagreement |
| **Product rule** | `s1 * s2 * s3` | Strong when modalities are independent | One bad score tanks everything |

CombMNZ (Fox & Shaw, 1994) has been shown to outperform CombSUM in most information retrieval benchmarks (Montague & Aslam, 2002). Its principle -- amplifying documents (or sections) where multiple signals agree -- maps well to our pipeline: a section where gaze, brain, and scroll all indicate weakness is more reliably weak than one where only scroll flags a problem.

### 2.2 Trained-Rule Fusion (Learned Weights)

When labeled data exists (e.g., sections with known conversion impact), fusion weights can be learned:

- **Logistic regression** on the three sub-scores, predicting a binary outcome (weak/strong or above/below median conversion). Simple, interpretable, provides calibrated probabilities.
- **Support vector machine (SVM) fusion**: learns a decision boundary in the 3D score space. Used extensively in biometric fusion (Jain et al., 2005).
- **Gradient-boosted trees**: can capture non-linear interactions (e.g., low gaze + high scroll means confusion, not engagement). XGBoost or LightGBM on sub-scores plus raw features.
- **Neural fusion**: a small MLP or attention-based module. Overkill for three inputs unless the feature space is expanded.

**Our constraint:** We do not currently have ground-truth labels correlating section scores to conversion outcomes. This rules out supervised learned fusion until validation data from Whop is available (see Section 11). Until then, we operate in the expert-elicited or unsupervised regime.

### 2.3 Rank-Based Fusion

Instead of combining raw scores, convert each sub-score to a rank within the page's sections, then fuse ranks:

- **Borda count**: Each section gets a rank per layer. Final score = sum of ranks.
- **Reciprocal Rank Fusion (RRF)**: `score(s) = sum(1 / (k + rank_i(s)))` across layers, where `k` is a constant (typically 60).
- **Condorcet fusion** (Montague & Aslam, 2002): pairwise majority voting across rankings.

**When to prefer rank-based fusion:**
- When score distributions differ wildly across layers (our case: gaze is [0,1] probability, brain is z-scored, scroll is heuristic).
- When absolute score magnitudes are unreliable but orderings are stable.
- When normalization is risky because the score distributions are non-Gaussian or contain outliers.

**When to prefer score-based fusion:**
- When the magnitude of a score carries meaning (a gaze_score of 95 vs 55 matters more than their rank difference of 1).
- When the number of items being ranked is small (we may have only 5-8 sections per page, making ranks coarse).

**Recommendation for our pipeline:** Use score-based fusion as the primary method (the magnitude matters: a section with gaze_score=20 is qualitatively different from gaze_score=50), but compute rank-based metrics as a secondary consistency check. If rank-based and score-based fusion disagree strongly on which sections are weak, flag the discrepancy for investigation.

---

## 3. The Normalization Problem

Our three layers produce scores on fundamentally different scales:

| Layer | Raw output | Distribution | Range |
|-------|-----------|--------------|-------|
| **Gaze** (Foveacast) | Saliency probability maps [0,1], entropy, CTA overlap ratios | Bounded, roughly beta-distributed | 0-100 after formula in §5.2 |
| **Brain** (TRIBE) | Z-scores of composite timeseries | Gaussian by construction (z-scored) | Unbounded; typically [-3, +3] |
| **Scroll** | Heuristic: base 50 + modifiers | Discrete-ish, clustered | 15-95 after modifiers |

Normalization must happen *before* fusion, not after. The literature on multimodal biometric fusion (Jain & Nandakumar, 2005) identifies several strategies:

### 3.1 Min-Max Normalization

```
s_norm = (s - s_min) / (s_max - s_min)
```

Pros: Simple, preserves relative distances. Cons: Sensitive to outliers; `s_min` and `s_max` must come from a reference population, not a single page (otherwise the worst section always gets 0).

**For our pipeline:** Use population-level min/max from a calibration set of diverse store pages. Fall back to theoretical bounds when calibration data is unavailable: gaze [0, 100], brain z-scores clipped to [-3, +3] mapped to [0, 100], scroll [15, 95] mapped to [0, 100].

### 3.2 Z-Score Normalization

```
s_norm = (s - mu) / sigma
```

Pros: Handles different means and variances. Cons: Assumes Gaussian distribution; does not bound the output; outliers shift mu and sigma.

Brain composites are already z-scored, so this is natural for that layer. For gaze and scroll, z-scoring within a page (across sections) is reasonable but requires enough sections to estimate mu/sigma (N >= 5).

### 3.3 Tanh Normalization (Hampel, 1986)

```
s_norm = 0.5 * (tanh(0.01 * (s - mu) / sigma) + 1)
```

Pros: Robust to outliers (the tanh saturates); bounded output [0, 1]. Cons: Compresses extreme values, which may be informative (a truly terrible section should score near 0, not 0.1).

### 3.4 Percentile (Rank-Quantile) Normalization

Convert each score to its percentile rank within a reference distribution. Output is uniform [0, 1].

Pros: Non-parametric; handles any distribution shape. Cons: Requires a reference population; loses information about the absolute gap between adjacent scores.

### 3.5 Recommended Normalization Pipeline

```
1. Clip outliers:
   - brain z-scores to [-3, +3]
   - scroll scores to [15, 95]
   - gaze scores already bounded [0, 100]

2. Apply tanh-sigmoid normalization within each layer:
   s_norm = 1 / (1 + exp(-k * (s - mu) / sigma))
   where mu, sigma are from the calibration population
   and k controls steepness (k=1 for gentle, k=2 for sharper)

3. Output: all three layers in [0, 1], roughly comparable distributions

4. Multiply by 100 for the 0-100 display scale
```

This sigmoid approach is a middle ground: it bounds the output, is smoother than min-max, more robust than raw z-scores, and preserves more magnitude information than percentile normalization.

---

## 4. Determining Optimal Weights Without Ground Truth

The current weights (gaze 0.35, brain 0.40, scroll 0.25) are expert guesses. Without labeled conversion data, there are several principled approaches to refine them.

### 4.1 Expert Elicitation

Structured approaches to extract weights from domain experts:

- **Analytic Hierarchy Process (AHP)** (Saaty, 1980): Experts make pairwise comparisons ("Is brain more important than gaze for predicting user engagement? How much more?"). The eigenvector of the comparison matrix gives weights. Consistency ratio flags contradictory judgments.
- **Delphi method**: Multiple experts independently assign weights, results are shared anonymously, and the process iterates until convergence.
- **SWING weighting**: Experts rank attributes by importance, then assign the most important a weight of 100 and scale others relative to it.

For our two-person team, AHP is the most practical. With three criteria (gaze, brain, scroll) it requires only three pairwise comparisons.

### 4.2 Sensitivity Analysis

Systematically vary weights across a simplex (w1 + w2 + w3 = 1, all >= 0) and observe how outputs change:

```python
# Grid search over weight simplex
for w_gaze in np.arange(0.1, 0.8, 0.05):
    for w_brain in np.arange(0.1, 0.8 - w_gaze, 0.05):
        w_scroll = 1 - w_gaze - w_brain
        scores = w_gaze * gaze + w_brain * brain + w_scroll * scroll
        # Measure: stability of section rankings, weak section identification,
        # agreement with expert intuition on known-good/known-bad sections
```

Key metrics for sensitivity analysis:
- **Rank stability**: How often does the worst/best section change as weights vary?
- **Weak section agreement**: Do the sections flagged as weak match expert intuition?
- **Score separation**: Do the weights produce enough spread to distinguish good from bad sections?

If rankings are stable across a wide weight range, the exact weights matter less. If they are unstable, that indicates the layers disagree and weights critically matter.

### 4.3 Bayesian Optimization with Expert Priors

Recent work (Xu et al., NeurIPS 2024, "Principled Bayesian Optimisation in Collaboration with Human Experts") formalizes a framework where:
1. An expert provides prior beliefs about which weight regions are promising.
2. Bayesian optimization explores the weight space, using expert feedback to guide the search.
3. A trust parameter adapts: if expert suggestions lead to good outcomes, trust increases; otherwise, the algorithm falls back to data-driven exploration.

This is applicable once we have even a small validation set (10-20 pages with known weak/strong sections annotated by the team).

### 4.4 Recommendation

**Phase 1 (now):** Use AHP-derived weights from the two-person team. Run sensitivity analysis on a few test pages to check rank stability. Document the weight rationale.

**Phase 2 (with validation data):** Correlate fused scores with Whop conversion metrics. Use Bayesian optimization or simple grid search to find weights that maximize rank correlation with conversion rates.

---

## 5. Confidence-Weighted Adaptive Fusion

A fixed-weight scheme ignores data quality. When TRIBE is unavailable (no GPU), synthetic, or run on a short video clip, `brain_score` is unreliable. The fusion should adapt.

### 5.1 Confidence Estimation Per Layer

| Layer | Confidence signal | High confidence | Low confidence |
|-------|------------------|-----------------|----------------|
| **Gaze** | Model always runs; confidence is inherent in saliency values | Peak saliency > 0.5 (clear focal point) | Peak saliency < 0.2 (uniform, model unsure) |
| **Brain** | TRIBE availability; video duration; composite variance | Real TRIBE run, video > 10s, composites show variance | Synthetic/unavailable, video < 5s, flat composites |
| **Scroll** | Dwell time in section; scroll log resolution | Dwell > 2s, multiple data points | Dwell < 0.5s, section barely visible |

### 5.2 Adaptive Weight Adjustment

```python
def compute_adaptive_weights(
    base_weights: dict,     # {"gaze": 0.35, "brain": 0.40, "scroll": 0.25}
    confidences: dict,      # {"gaze": 0.9, "brain": 0.3, "scroll": 0.8}
    min_weight: float = 0.05  # floor to prevent total exclusion
) -> dict:
    """
    Scale base weights by confidence, then renormalize.
    Low-confidence layers contribute less to the fused score.
    """
    adjusted = {
        k: max(base_weights[k] * confidences[k], min_weight)
        for k in base_weights
    }
    total = sum(adjusted.values())
    return {k: v / total for k, v in adjusted.items()}
```

Example: If TRIBE is unavailable (`brain_confidence = 0.0`):
- Adjusted weights before floor: gaze=0.315, brain=0.0, scroll=0.20
- After floor and renormalization: gaze~0.55, brain~0.09, scroll~0.36

The `min_weight` floor prevents complete exclusion, which would cause the fused score to silently change meaning depending on data availability. A better approach for complete absence: report the score as "partial" and flag it in the output.

### 5.3 Confidence-Aware Fusion (Learned)

Recent work on Adaptive Confidence-Weighted Expansion (ACE) for multi-omics data (2025) formalizes this more rigorously: a confidence head estimates per-modality reliability, and the loss function penalizes overconfident predictions from noisy modalities. While ACE targets neural fusion, the principle applies: **modalities that disagree with the consensus or have known quality issues should contribute less.**

For our pipeline, a simpler version: if gaze and scroll agree (both high or both low) but brain disagrees, check brain confidence. If low, discount brain. If high, flag the disagreement for expert review.

---

## 6. Flow Score: Beyond Per-Section Averaging

The current `flow_score` is a dwell-weighted average of section `overall_score` values. This measures average section quality but misses the sequential experience of navigating the page.

### 6.1 What Flow Should Capture

Flow measures how well the page guides a visitor from first impression through to the call-to-action. Key aspects:

1. **Transition coherence**: Does engagement maintain or build across sections, or does it drop at critical junctions?
2. **Momentum**: Is there a consistent narrative arc, or do unrelated sections break the visitor's mental model?
3. **Recovery from dips**: If attention drops at one section, does the next section recapture it?
4. **Path to CTA**: Does the page build toward the conversion point, or is the CTA placement disconnected from the engagement peak?

### 6.2 Proposed Flow Metrics

```python
def compute_flow_score(section_scores: list[float]) -> dict:
    """
    section_scores: ordered list of overall_score per section (top to bottom).
    """
    n = len(section_scores)
    if n < 2:
        return {"flow_score": section_scores[0] if n == 1 else 0}

    # 1. Transition smoothness: penalize large drops between adjacent sections
    drops = [max(0, section_scores[i] - section_scores[i+1])
             for i in range(n - 1)]
    max_possible_drop = 100 * (n - 1)
    smoothness = 1 - (sum(drops) / max_possible_drop)  # 1 = no drops

    # 2. Momentum: does the score trend upward toward the CTA?
    #    Compute Spearman rank correlation between section index and score
    #    Positive = building; negative = declining
    from scipy.stats import spearmanr
    momentum, _ = spearmanr(range(n), section_scores)
    momentum_norm = (momentum + 1) / 2  # map [-1, 1] to [0, 1]

    # 3. Recovery: after a dip, how quickly does the score recover?
    recoveries = []
    for i in range(1, n - 1):
        if section_scores[i] < section_scores[i-1]:  # dip
            recovery = section_scores[i+1] - section_scores[i]
            recoveries.append(max(0, recovery))
    recovery_score = np.mean(recoveries) / 100 if recoveries else 1.0

    # 4. CTA proximity: is the highest-scoring section near the CTA?
    #    Assume last section with a CTA is the target
    cta_idx = n - 1  # simplified; use actual CTA section index
    best_idx = np.argmax(section_scores)
    proximity = 1 - abs(best_idx - cta_idx) / n

    # Combine
    flow = (
        0.35 * smoothness +
        0.25 * momentum_norm +
        0.20 * recovery_score +
        0.20 * proximity
    ) * 100

    return {
        "flow_score": round(flow, 1),
        "smoothness": round(smoothness, 3),
        "momentum": round(momentum, 3),
        "recovery": round(recovery_score, 3),
        "cta_proximity": round(proximity, 3)
    }
```

### 6.3 Integration With Current Pipeline

Replace the current `flow_score = dwell_weighted_average(section_overall_scores)` with this multi-component flow score. Keep the dwell-weighted average as `section_quality_avg` -- a useful metric but not the same thing as flow.

---

## 7. Appeal vs. Engagement: Distinguishing Two Constructs

The pipeline currently computes `appeal_score` from 1s saliency and `flow_score` from section averages. These map to two distinct UX constructs:

### 7.1 Appeal (First Impression, Saliency-Driven)

- **Time horizon:** 0-3 seconds.
- **Primary signal:** Foveacast 1s model on the full landing page.
- **What it measures:** Does the page grab attention? Is the value proposition immediately visible? Does the eye find the CTA?
- **UX analog:** "Attractiveness" in AttrakDiff; "Stimulation" in UEQ.
- **Sensitive to:** hero image, headline, CTA placement, visual hierarchy, color contrast.

### 7.2 Engagement (Sustained Attention, Brain+Scroll-Driven)

- **Time horizon:** 3+ seconds through the full page journey.
- **Primary signals:** TRIBE composites (especially attention and engagement) + scroll behavior (dwell, pauses, revisits).
- **What it measures:** Does the page hold interest? Does the visitor process the content deeply? Do they reach the CTA section?
- **UX analog:** "Perspicuity" and "Dependability" in UEQ; "Pragmatic Quality" in AttrakDiff.
- **Sensitive to:** content density, pricing clarity, social proof placement, information architecture.

### 7.3 Why the Distinction Matters for Fusion

A page can have high appeal but low engagement (flashy hero, confusing pricing) or low appeal but high engagement (bland design, clear and compelling content that retains careful readers). The fused `human_score` should reflect both:

```
human_score = 0.4 * appeal + 0.6 * engagement
```

The 0.4/0.6 weighting reflects the finding that sustained engagement predicts conversion better than first impressions (though first impressions gate whether engagement happens at all). These weights should be validated against Whop conversion data when available.

---

## 8. Section Weighting: Not All Sections Are Equal

The current pipeline treats all sections equally in the flow computation (modulo dwell-time weighting). But some sections have outsized impact on conversion.

### 8.1 Strategic Section Importance

| Section type | Conversion impact | Suggested weight multiplier |
|-------------|------------------|---------------------------|
| **Hero** | Gates everything; if first impression fails, nothing else matters | 1.5x |
| **Social proof / reviews** | Builds trust at the decision point | 1.2x |
| **Pricing / plans** | The conversion bottleneck; most abandonment happens here | 1.5x |
| **CTA block** | The actual conversion point | 1.3x |
| **FAQ** | Reduces objections but rarely makes the sale | 0.8x |
| **Footer** | Minimal conversion impact | 0.5x |

### 8.2 Implementation

```python
SECTION_WEIGHTS = {
    "hero": 1.5,
    "social_proof": 1.2,
    "pricing": 1.5,
    "cta": 1.3,
    "features": 1.0,
    "faq": 0.8,
    "footer": 0.5,
    "default": 1.0,
}

def weighted_flow_score(sections: list[dict]) -> float:
    """
    sections: list of dicts with 'type', 'overall_score', 'dwell_sec'
    """
    weighted_sum = 0
    weight_total = 0
    for s in sections:
        w = SECTION_WEIGHTS.get(s["type"], SECTION_WEIGHTS["default"])
        w *= s["dwell_sec"]  # dwell still modulates
        weighted_sum += s["overall_score"] * w
        weight_total += w
    return weighted_sum / weight_total if weight_total > 0 else 0
```

### 8.3 Section Type Classification

Section types can be classified by heuristics (keywords in headings, element types, position on page) or by an LLM classifier. The human benchmarking workflow already extracts section names and bounding boxes; adding a type label is a small extension.

---

## 9. Weak Section Threshold Selection

The `is_weak` boolean needs a formal definition. Several approaches:

### 9.1 Fixed Percentile Threshold

```python
threshold = np.percentile(all_section_scores, 25)  # bottom quartile
is_weak = overall_score < threshold
```

Pros: Simple, always flags ~25% of sections. Cons: The threshold shifts per page; a good page might have no truly weak sections but still flags its bottom quartile.

### 9.2 Absolute Threshold

```python
is_weak = overall_score < 40  # on the 0-100 scale
```

Pros: Consistent meaning across pages. Cons: The threshold is arbitrary; requires calibration against expert judgment or outcomes.

### 9.3 Adaptive Clustering (Recommended)

Use Gaussian Mixture Model (GMM) or k-means with k=2 to separate sections into "strong" and "weak" clusters:

```python
from sklearn.mixture import GaussianMixture

scores = np.array([s["overall_score"] for s in sections]).reshape(-1, 1)
gmm = GaussianMixture(n_components=2, random_state=42)
gmm.fit(scores)
labels = gmm.predict(scores)

# The cluster with the lower mean is the "weak" cluster
weak_cluster = np.argmin(gmm.means_)
is_weak = labels == weak_cluster
```

Pros: Adapts to the actual score distribution per page. If all sections score above 70, nothing is flagged as weak. If there is a natural gap between good and bad sections, the clustering finds it. Cons: With very few sections (3-4), clustering is unreliable. Fall back to absolute threshold for small N.

### 9.4 ROC-Based Threshold (With Validation Data)

When we have labeled examples of sections that actually hurt conversion:

1. Compute ROC curve: `overall_score` as predictor, `hurts_conversion` as label.
2. Select the threshold at the point that maximizes Youden's J statistic (`sensitivity + specificity - 1`).
3. This gives the optimal threshold for distinguishing sections that need fixing from those that do not.

### 9.5 Composite Approach

```python
def classify_weak(sections: list[dict], min_sections_for_clustering: int = 5) -> list[dict]:
    scores = [s["overall_score"] for s in sections]

    if len(scores) >= min_sections_for_clustering:
        # Adaptive clustering
        gmm = GaussianMixture(n_components=2).fit(np.array(scores).reshape(-1, 1))
        labels = gmm.predict(np.array(scores).reshape(-1, 1))
        weak_cluster = np.argmin(gmm.means_)
        for i, s in enumerate(sections):
            s["is_weak"] = bool(labels[i] == weak_cluster)
            # But only if the weak cluster mean is actually low
            if gmm.means_[weak_cluster] > 50:
                s["is_weak"] = False  # "weak" cluster is still decent
    else:
        # Fall back to absolute threshold
        for s in sections:
            s["is_weak"] = s["overall_score"] < 40

    return sections
```

---

## 10. Comparison to Established UX Scoring Frameworks

Our pipeline is novel in that it fuses model-predicted signals rather than user survey responses. But established frameworks provide useful reference points.

### 10.1 System Usability Scale (SUS)

- 10 items, 5-point Likert scale, produces a single score 0-100.
- Benchmark: mean SUS = 68; above 68 is above average. "Grade A" is 80.3+.
- **Relevance:** SUS provides a normative baseline. If our `human_score` has a similar scale and distribution, the numbers become intuitively meaningful to UX practitioners. We should calibrate so that known-good store pages score ~70-80 and known-bad ones score ~30-40.

### 10.2 AttrakDiff and User Experience Questionnaire (UEQ)

- AttrakDiff measures pragmatic quality (usability) and hedonic quality (stimulation, identification).
- UEQ measures six scales: attractiveness, perspicuity, efficiency, dependability, stimulation, novelty.
- Both use semantic differentials (-3 to +3 scale).
- **Relevance:** Our appeal/engagement distinction maps roughly to UEQ's attractiveness+stimulation (appeal) vs. perspicuity+efficiency+dependability (engagement). The UEQ benchmark dataset provides mean scores across 468 product evaluations, which could serve as a normative reference if we map our scores to UEQ scales.

### 10.3 Key Differences From Survey-Based Frameworks

| Dimension | Survey frameworks (SUS, UEQ) | Our pipeline |
|-----------|------------------------------|--------------|
| **Data source** | Self-reported by real users | Predicted by models (Foveacast, TRIBE) |
| **Sample size** | 5-20 users recommended | N=1 synthetic "average viewer" |
| **Validity** | Extensively validated (thousands of studies) | Unvalidated; models predict group averages |
| **Granularity** | Whole-product score | Per-section scores with spatial localization |
| **Actionability** | Identifies "what's bad" but not "where" or "why" | Localizes problems to specific page sections |
| **Cost** | Requires recruiting participants | Runs automatically, no participants |

**Opportunity:** Correlate our `human_score` with SUS/UEQ scores collected from real users on the same pages. Even a small study (5 pages, 10 users each) would provide valuable validation evidence.

---

## 11. Validation: Correlating With Conversion Data

The ultimate validation of any fusion strategy is whether the fused scores predict real outcomes.

### 11.1 Available Validation Signals From Whop

| Signal | Source | Relevance |
|--------|--------|-----------|
| **Funnel drop-off rate** | `GET /stats/time_series/funnel` | Sections where many visitors leave |
| **Checkout start rate** | Funnel step: page_view -> checkout_start | Direct conversion proxy |
| **Cancellation reasons** | `GET /memberships?status=canceled` | Post-purchase dissatisfaction; validates "reward" composite |
| **Cohort retention** | `GET /stats/{metric}/cohorts` | Long-term engagement proxy |
| **Review sentiment** | `GET /reviews` | Customer satisfaction signal |

### 11.2 Validation Strategy

**Step 1: Rank correlation.** For a sample of 10-20 store pages with varying conversion rates:
- Compute `human_score` for each.
- Compute Spearman rank correlation between `human_score` and checkout_start_rate.
- A positive correlation (rho > 0.3) suggests the score has predictive validity.

**Step 2: Section-level validation.** For pages where Whop provides section-level engagement data (if available via analytics events):
- Correlate section `overall_score` with section-level engagement metrics.
- Identify which sub-score (gaze, brain, scroll) is most predictive.

**Step 3: Weight optimization.** Using the validation data:
```python
from scipy.optimize import minimize

def neg_spearman(weights, gaze_scores, brain_scores, scroll_scores, conversion_rates):
    w = weights / weights.sum()  # normalize to simplex
    fused = w[0] * gaze_scores + w[1] * brain_scores + w[2] * scroll_scores
    rho, _ = spearmanr(fused, conversion_rates)
    return -rho  # minimize negative correlation

result = minimize(
    neg_spearman,
    x0=[0.35, 0.40, 0.25],
    args=(gaze, brain, scroll, conversion),
    method='Nelder-Mead',
    bounds=[(0.05, 0.9)] * 3
)
optimal_weights = result.x / result.x.sum()
```

**Step 4: Cross-validation.** Leave-one-out cross-validation on the small sample to estimate generalization error of the learned weights.

### 11.3 Bootstrapping Without Conversion Data

Before Whop validation data is available, use proxy validation:
1. **Expert annotation:** Team members rate 5-10 store pages as "good", "medium", "bad". Check whether `human_score` rank-orders them correctly.
2. **Agent agreement:** If `agent_score` and `human_score` agree on which pages are problematic, the signals reinforce each other.
3. **Fix loop delta:** After applying fixes to weak sections, the score should increase. If it does, the scoring system is at least directionally correct. If a fix that clearly improves the page does not change the score, the fusion is miscalibrated.

---

## 12. Recommendations

### 12.1 Immediate Changes (Before Validation Data)

1. **Normalize all three sub-scores using sigmoid normalization** with population-level parameters from a calibration set of 10+ diverse store pages. Clip brain z-scores to [-3, +3] before mapping to [0, 100].

2. **Implement confidence-weighted fusion.** When TRIBE is unavailable, reduce `brain_score` weight to the floor (0.05) and redistribute. Report the score as "partial (gaze + scroll only)".

3. **Define `is_weak` using adaptive clustering** (GMM with k=2) for pages with 5+ sections, with a floor check that the weak cluster mean is actually below 50. Fall back to an absolute threshold of 40 for pages with fewer sections.

4. **Upgrade `flow_score`** to include transition smoothness, momentum, recovery, and CTA proximity -- not just dwell-weighted averaging.

5. **Add section type weighting** with the multipliers in Section 8, classified by heading heuristics.

6. **Run AHP** with the team to get defensible initial weights, documented with the pairwise comparison rationale.

### 12.2 After Validation Data Is Available

7. **Correlate with Whop conversion metrics** (Spearman rank correlation, minimum 10 stores).

8. **Optimize weights** using grid search or Bayesian optimization against the correlation objective.

9. **Set `is_weak` threshold via ROC analysis** on sections with known conversion impact.

10. **Consider rank-based fusion (RRF) as an ensemble member** alongside score-based fusion, selecting the method that correlates better with outcomes.

### 12.3 Long-Term

11. **Train a learned fusion model** (logistic regression or gradient-boosted trees) once sufficient labeled data exists (50+ pages with conversion labels).

12. **Validate against real user studies** by correlating `human_score` with SUS or UEQ scores collected from actual users on the same pages.

13. **A/B test the fix loop**: apply fixes suggested by the pipeline to a treatment group of stores and measure conversion rate changes vs. a control group.

---

## References

1. Jain, A. K., & Nandakumar, K. (2005). Score normalization in multimodal biometric systems. *Pattern Recognition*, 38(12), 2270-2285. [ScienceDirect](https://www.sciencedirect.com/science/article/abs/pii/S0031320305000592)
2. Montague, M., & Aslam, J. A. (2002). Condorcet fusion for improved retrieval. *CIKM '02*. [Paper](https://www.ccs.neu.edu/home/jaa/CSG339.06F/resources/condorcet.pdf)
3. Fox, E. A., & Shaw, J. A. (1994). Combination of multiple searches. *TREC-2*.
4. Xu, W., et al. (2024). Principled Bayesian Optimisation in Collaboration with Human Experts. *NeurIPS 2024*. [arXiv](https://arxiv.org/abs/2410.10452)
5. Saaty, T. L. (1980). *The Analytic Hierarchy Process*. McGraw-Hill.
6. Brooke, J. (1996). SUS: A quick and dirty usability scale. *Usability Evaluation in Industry*.
7. Schrepp, M., Hinderks, A., & Thomaschewski, J. (2017). Construction of a benchmark for the User Experience Questionnaire (UEQ). *IJIMAI*, 4(4), 40-44.
8. Hassenzahl, M. (2004). The interplay of beauty, goodness, and usability in interactive products. *Human-Computer Interaction*, 19(4), 319-349. (AttrakDiff)
9. Lillis, D., et al. (2006). Probability-based fusion of information retrieval result sets. [Paper](https://lill.is/pubs/Lillis2006d.pdf)
10. ACE: Adaptive Confidence-Weighted Expansion for Trustworthy Multi-Omics Multimodal Fusion. (2025). [arXiv](https://arxiv.org/abs/2607.20742)
11. Multimodal Alignment and Fusion: A Survey. (2024). [arXiv](https://arxiv.org/abs/2411.17040)
12. A Quality-Guided Mixture of Score-Fusion Experts Framework. (2025). [arXiv](https://arxiv.org/abs/2508.00053)
13. Comparing Rank and Score Combination Methods for Data Fusion in Information Retrieval. DIMACS Technical Report 2002-58. [DIMACS](https://archive.dimacs.rutgers.edu/TechnicalReports/abstracts/2002/2002-58.html)
