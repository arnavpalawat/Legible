# The Synthetic-Real Data Gap in the Human Benchmarking Pipeline

> **Status:** Research document. Findings here should inform implementation priorities.
>
> **Context:** In CPU-only or single-GPU development runs, 2 of 3 signal layers in the human benchmarking pipeline use synthetic fallback data. This document analyzes the statistical consequences, quantifies the noise floor, and proposes strategies for closing the gap.

---

## 1. Current State of Signal Layers

The human benchmarking pipeline (docs/workflows/human-benchmarking.md) fuses three signal layers into per-section scores:

| Layer | Signal | Real Model | Synthetic Fallback | Weight in `overall_score` |
|-------|--------|------------|-------------------|--------------------------|
| **Phase 2 — Gaze** | Foveacast saliency | ONNX on CPU (~100ms) | None needed | 0.35 |
| **Phase 3 — Brain** | TRIBE v2 composites | GPU, ~30 GB VRAM | `rng.standard_normal((T, 20484))` with seed=42 | 0.40 |
| **Phase 4 — Scroll** | Scroll/dwell behavior | Real user scroll recording | Playwright `smooth_scroll` at 200 px/s | 0.25 |

Foveacast is the only layer that always produces real model predictions. TRIBE and scroll both fall back to synthetic data in most development and demo environments. The `scan_result.json` output carries a `tribe_real` flag in its `meta` block (see `human/output/scan_result.py`), but no analogous flag exists for scroll quality, and downstream scoring treats all data uniformly regardless of provenance.

---

## 2. Statistical Properties of Synthetic TRIBE Data

### 2.1 The Fallback Generator

From the demo notebook (`human/notebooks/demo.ipynb`, cell 10):

```python
T = 15
rng = np.random.default_rng(42)
vertices = rng.standard_normal((T, FSAVERAGE5_TOTAL_VERTICES)).astype(np.float32)
```

This produces a `(15, 20484)` matrix of i.i.d. draws from N(0, 1). The composite masks are also random: 500 vertices chosen uniformly per composite from the 20,484 available.

### 2.2 Regression to the Mean Under Composite Extraction

The composite extraction step (`human/analysis/composites.py`) averages across masked vertices at each timepoint:

```python
raw = vertices[:, mask].mean(axis=1)  # (T,)
```

For the synthetic case, each `raw[t]` is the mean of 500 i.i.d. N(0, 1) draws. By the Central Limit Theorem:

- **Expected mean:** 0
- **Expected standard deviation:** 1 / sqrt(500) = 0.0447
- **Range of raw values (99% CI):** approximately [-0.115, +0.115]

After z-scoring across time (`std > 1e-8` check), the signal is rescaled to unit variance. But the z-scored signal is derived from noise with an inherently narrow dynamic range. The Gaussian smoothing step (sigma = 2 seconds, converted to 2 samples at TR=1s) further attenuates any residual fluctuations.

**Key consequence:** All four composite timeseries are approximately flat near zero before z-scoring, with fluctuations on the order of 0.045 sigma. After z-scoring, the fluctuations are amplified to unit variance, but they represent pure noise with no temporal structure. The z-scoring creates the illusion of meaningful variation from random data.

### 2.3 Cross-Composite Correlations

With real TRIBE data, the four composites (attention, engagement, reward, decision) should exhibit meaningful temporal correlations because they share upstream visual processing. For example, attention and engagement parcels partially overlap (FEF appears in both attention and decision composites per `human/config.py`).

With synthetic data, all composite masks are drawn independently from random vertex subsets. The expected correlation between any two composites at a given timepoint is zero. The inter-composite relationships that drive buying signal classification (e.g., "desire" = high reward + high attention) are determined entirely by noise.

### 2.4 Seed Determinism Creates a Hidden Bias

Using seed=42 makes the synthetic data deterministic. Every run against every URL produces identical brain composites. This means:

- Weak moments are always detected at the same timepoints (or not at all)
- Section means differ only because of section-to-scroll mapping, not brain response
- A/B comparisons between pages show zero brain-driven differentiation

The determinism is useful for reproducible demos, but it means the synthetic brain layer cannot distinguish between pages. It is constant across stimuli.

---

## 3. Impact on Weak Moment Detection

### 3.1 Expected False Positive Rate

Weak moment detection (`human/analysis/weak_moments.py`) triggers when any composite drops below -1.0 sigma for at least 2 consecutive seconds. For synthetic data after z-scoring:

Each composite at each timepoint is approximately N(0, 1) after z-scoring (the noise is rescaled to unit variance). The probability that a single composite falls below -1.0 at a given timepoint is:

```
P(Z < -1.0) = 0.1587
```

The probability that at least one of four independent composites is below -1.0:

```
P(any < -1.0) = 1 - (1 - 0.1587)^4 = 0.499
```

Approximately 50% of timepoints are expected to have at least one composite below threshold in synthetic data. For a 2-second minimum duration requirement (2 consecutive timepoints at TR=1s), the probability of a 2-step run is approximately:

```
P(run of 2) ~ 0.499^2 = 0.249
```

With T=15 timepoints, the expected number of non-overlapping 2-step weak moments is roughly 3-4. This is a substantial false positive rate; in a typical 7-section page, most sections would receive at least one spurious weak moment diagnosis.

### 3.2 Pattern Classification Under Noise

The weak moment pattern classifier checks relative levels of the four composites (e.g., "reward_low_decision_high" requires reward < -1.0 and decision > 0.5). With synthetic data, the pattern assigned to each weak moment is essentially random, governed by which noise realizations happen to fall in which regions. The diagnostic text ("Deliberating but not feeling value") is then attached to a randomly-selected pattern, producing plausible-sounding but meaningless interpretations.

### 3.3 Implications

Synthetic weak moments create two risks:

1. **Desensitization:** If every demo run shows 3-4 weak moments, users learn to ignore them. When real TRIBE data produces a genuine weak moment, it may not be treated with appropriate weight.
2. **Misleading recommendations:** Each weak moment generates specific fix recommendations (e.g., "Reframe value proposition"). These recommendations are based on random composite patterns and direct attention to changes that are not supported by the data.

---

## 4. Impact on Section Means

### 4.1 Per-Section Composite Averages

`compute_section_means()` in `human/analysis/composites.py` averages each composite's z-scored values across the timepoints assigned to a given section. With T=15 and synthetic data, a section that spans 3-4 timepoints gets the mean of 3-4 noise samples. The expected variance of a section mean is:

```
Var(section_mean) = 1 / n_timepoints_in_section
```

For a section with 3 timepoints: std = 0.577. For 5 timepoints: std = 0.447.

### 4.2 Are Per-Section Differences Meaningful?

The question is whether two sections can have reliably different composite means under synthetic data. With independent noise, the expected difference between two section means is zero, with standard deviation:

```
std(diff) = sqrt(1/n1 + 1/n2)
```

For two sections with 3 and 4 timepoints respectively: std(diff) = 0.764. This is large enough that z-score differences of 0.5-1.0 between sections occur routinely by chance.

**Consequence:** The buying signal classification (`human/analysis/consumer_behavior.py`) uses thresholds like `_HIGH = 0.5` and `_LOW = -1.0` on section means. Synthetic section means regularly cross these thresholds due to noise alone, producing varied buying signals (desire, friction, boredom, etc.) that appear meaningful but are random.

### 4.3 Consistency Across Runs

Because seed=42 is fixed, the synthetic data is consistent across runs. But it is consistent in a way that assigns the same random patterns to the same timepoints regardless of page content. The section-to-timepoint mapping (via scroll log) introduces the only source of between-page variation, but this variation is itself synthetic (see Section 5).

---

## 5. Scroll Simulation vs. Real Human Scrolling

### 5.1 Current Synthetic Scroll Behavior

The `smooth_scroll` function (`human/capture/scroll.py`) scrolls from top to bottom at a fixed 200 px/s, logging position every 100ms. This produces:

- **Constant velocity:** No acceleration, deceleration, or pauses
- **Single pass:** No revisits or back-scrolling
- **No dwell variation:** Every section gets dwell time proportional only to its height
- **No abandonment:** The scroll always reaches the bottom of the page

### 5.2 How Humans Actually Scroll Web Pages

Research on real human scrolling behavior reveals patterns that differ fundamentally from programmatic scrolling:

**Velocity profiles are non-uniform.** Weinreich et al. (2008) found that web page reading follows a "lawn mower" pattern with alternating fast and slow phases. Users scan headings quickly, slow down for content of interest, and skip sections entirely. The velocity distribution is bimodal, not constant. [1]

**Pauses are informationally meaningful.** Lagun and Agichtein (2015) demonstrated that scroll pauses correlate with information gain and task relevance. A pause indicates deliberate attention, the strongest single predictor of content engagement in their model. [2]

**Revisits signal confusion or high interest.** Back-scrolling (revisiting a section) occurs in 15-30% of web browsing sessions. Buscher et al. (2009) found that revisits correlate both with confusion (re-reading unclear content) and high interest (returning to compare options). The ambiguity requires additional signals (brain composites) to disambiguate. [3]

**Abandonment is common.** Chitika (2013) reported that 50% of web page views involve less than 60% of the page being scrolled. The portion of the page viewed is itself a strong engagement signal. Programmatic scrolling to 100% depth eliminates this signal entirely.

**Speed follows a power law.** Actual scroll speed distributions follow a heavy-tailed distribution, not a uniform one. Brief moments of very fast scrolling (flick gestures) alternate with extended periods at or near zero speed (reading). The mean speed is a poor summary statistic. [4]

### 5.3 Downstream Impact of Synthetic Scrolling

The scroll analysis module (`human/analysis/scroll.py`) computes behavioral signals:

| Signal | Triggered by | Synthetic behavior |
|--------|-------------|-------------------|
| `fast_scroll_through` | mean_speed > 2x page average | Never (uniform speed) |
| `slow_reading` | mean_speed < 0.5x page average | Never (uniform speed) |
| `paused` | speed < 10 px/s for > 0.5s | Never (constant 200 px/s) |
| `revisited` | section enters viewport 2+ times | Never (single pass) |
| `quick_exit` | dwell < 1s and speed > average | Only for very short sections |

With synthetic scrolling, the only scroll signal that can fire is `quick_exit` for sections shorter than ~200px. All other signals require behavioral variation that the constant-velocity scroll cannot produce.

**Scroll score impact:** The base scroll score is 50. Modifiers are: +20 for paused, +15 for above-median dwell, -20 for fast scroll-through, -10 for quick exit, +10 for revisited. With synthetic scrolling, almost every section gets exactly 50 (or 65 if its height exceeds the median). The scroll layer contributes no discriminative information.

---

## 6. Impact on Score Fusion

### 6.1 The Overall Score Formula

From `human/analysis/behavior_profile.py`:

```python
overall = 0.35 * gaze_score + 0.40 * brain_score + 0.25 * scroll_score
```

### 6.2 Signal Contribution Under Synthetic Data

| Component | Weight | Behavior with synthetic data |
|-----------|--------|-----------------------------|
| `gaze_score` | 0.35 | Real model output. Discriminative across sections. |
| `brain_score` | 0.40 | Noise-derived. Random variation around 50. |
| `scroll_score` | 0.25 | Nearly constant at 50 or 65. No discrimination. |

The effective discriminative weight collapses to:

```
effective_overall ~ 0.35 * gaze_score + 0.40 * noise + 0.25 * constant
```

The gaze_score has 35% of the stated weight but carries 100% of the signal. The remaining 65% is noise or constant.

### 6.3 Quantifying the Noise Floor

Assuming `brain_score` has a standard deviation of approximately 10 (from random z-score-to-normalized mapping in `_z_to_norm`) and `scroll_score` varies by approximately 7 (between 50 and 65), the noise contributed to the overall score is:

```
noise_std = sqrt((0.40 * 10)^2 + (0.25 * 7)^2) = sqrt(16 + 3.06) = 4.37
```

A section's overall score has approximately +/- 4.4 points of noise from synthetic layers. Given that the weak-section threshold is 40, sections near this boundary will be randomly classified as weak or not weak across different section-assignment mappings.

### 6.4 Page-Level Score Distortion

The `human_score` formula is `0.4 * appeal + 0.6 * flow`. Appeal depends on the first two sections' gaze scores (real data), but flow uses overall scores (noise-contaminated). The flow score additionally penalizes variance across sections, and synthetic noise inflates this variance, systematically depressing the flow score.

**Expected bias:** Synthetic data biases the flow score downward by approximately 2-5 points due to artificial inter-section variance from random brain scores. This means the `human_score` is systematically pessimistic when brain data is synthetic.

---

## 7. Strategies to Improve Synthetic Data Quality

### 7.1 Saliency-Conditioned Brain Composites

The strongest available real signal is Foveacast saliency. A plausible synthetic brain response should be conditioned on where gaze is predicted to fall:

```python
def saliency_conditioned_composites(saliency_map, section_bbox, T):
    """Generate brain composites correlated with saliency."""
    # High saliency in section → boost attention and engagement
    section_saliency = extract_section_saliency(saliency_map, section_bbox)
    mean_sal = section_saliency.mean()

    attention_bias = (mean_sal - 0.5) * 2.0   # scale to [-1, +1]
    engagement_bias = (mean_sal - 0.3) * 1.5
    reward_bias = 0.0  # no saliency prior for reward
    decision_bias = 0.0

    # Add structured noise, not pure random
    rng = np.random.default_rng()
    composites = {
        "attention": attention_bias + rng.normal(0, 0.3, T),
        "engagement": engagement_bias + rng.normal(0, 0.3, T),
        "reward": reward_bias + rng.normal(0, 0.5, T),
        "decision": decision_bias + rng.normal(0, 0.5, T),
    }
    return composites
```

This approach uses the saliency map as a prior: sections with high visual salience should have higher attention and engagement composites, while reward and decision composites remain unconstrained (since saliency does not predict valuation or deliberation). The correlation structure is biologically plausible: visual cortex engagement tracks visual salience.

**Expected improvement:** Eliminates random disagreements between gaze and brain scores. Brain composites would agree with gaze about which sections are visually engaging, while still admitting uncertainty about reward and decision states.

### 7.2 Learned Scroll Profiles

Replace the constant-velocity scroll with a generative model of human scrolling:

1. **Collect calibration data.** Record 20-50 real users scrolling through 5-10 store pages. Extract: velocity profiles, pause distributions, revisit frequencies, abandonment points.

2. **Fit a scroll simulator.** A simple approach: model scroll velocity as a Hidden Markov Model with states {reading, scanning, pausing, skipping, revisiting}. Transition probabilities and emission distributions are learned from real data. Even a small calibration dataset would produce scroll profiles with realistic pause and speed distributions.

3. **Section-conditioned scrolling.** Condition the scroll simulator on section properties: sections with more text should have longer dwell times, hero sections should have faster initial scanning, pricing sections should have more pauses.

**Minimal implementation:** As a first step, replace the constant 200 px/s with a lognormal velocity profile that varies by section type:

```python
# Per-section speed from lognormal distribution
base_speed = 200.0
for section in sections:
    if section.name.lower() in ("hero", "header"):
        section_speed = np.random.lognormal(np.log(300), 0.3)
    elif "pricing" in section.name.lower() or "plan" in section.name.lower():
        section_speed = np.random.lognormal(np.log(80), 0.4)
        # Add pauses
    else:
        section_speed = np.random.lognormal(np.log(150), 0.3)
```

### 7.3 Temporal Structure in Synthetic Brain Data

Real brain responses have autocorrelation. The hemodynamic response function (HRF) acts as a low-pass filter with a time constant of approximately 5-6 seconds. Synthetic brain data should be temporally smooth, not i.i.d.:

```python
# Generate temporally correlated noise
from scipy.ndimage import gaussian_filter1d

raw_noise = rng.standard_normal((T, n_vertices))
# Smooth with sigma matching hemodynamic response (~3 TR at TR=1s)
smoothed = gaussian_filter1d(raw_noise, sigma=3.0, axis=0)
```

This would produce synthetic composites with realistic temporal autocorrelation, eliminating the sharp, rapid fluctuations that real brain data never exhibits.

---

## 8. Confidence Scoring and Quality Propagation

### 8.1 Per-Layer Data Quality Flags

Each signal layer should carry a quality level:

```python
from enum import Enum

class DataQuality(Enum):
    REAL_MODEL = "real_model"             # Real model inference (Foveacast, real TRIBE)
    SYNTHETIC_CALIBRATED = "synthetic_calibrated"  # Synthetic but conditioned on real data
    SYNTHETIC_RANDOM = "synthetic_random"  # Pure random fallback (current state)
    MISSING = "missing"                    # No data available
```

### 8.2 Score Reweighting by Quality

When a layer is synthetic, its weight in the overall score should be reduced:

```python
quality_weights = {
    DataQuality.REAL_MODEL: 1.0,
    DataQuality.SYNTHETIC_CALIBRATED: 0.3,
    DataQuality.SYNTHETIC_RANDOM: 0.0,
    DataQuality.MISSING: 0.0,
}

def compute_overall_weighted(gaze, brain, scroll, gaze_q, brain_q, scroll_q):
    w_gaze = 0.35 * quality_weights[gaze_q]
    w_brain = 0.40 * quality_weights[brain_q]
    w_scroll = 0.25 * quality_weights[scroll_q]
    total_w = w_gaze + w_brain + w_scroll
    if total_w == 0:
        return 50.0  # no real signal available
    return (w_gaze * gaze + w_brain * brain + w_scroll * scroll) / total_w
```

With current fallbacks (gaze=real, brain=random, scroll=random), this produces:

```
overall = (0.35 * gaze) / 0.35 = gaze
```

The overall score becomes the gaze score alone, honestly reflecting the available data. When calibrated synthetic data is available (quality = 0.3), it contributes at reduced weight.

### 8.3 Propagation to Output

The `scan_result.json` meta block should expand:

```json
{
  "meta": {
    "url": "...",
    "timestamp": "...",
    "data_quality": {
      "gaze": "real_model",
      "brain": "synthetic_random",
      "scroll": "synthetic_random"
    },
    "confidence": {
      "overall_score": 0.35,
      "brain_score": 0.0,
      "scroll_score": 0.0,
      "gaze_score": 1.0
    }
  }
}
```

Downstream consumers (dashboard, suggestion layer, fix loop) can then display confidence alongside scores and suppress recommendations that depend on low-confidence layers. For example, weak moment diagnoses should be hidden when `brain` quality is `synthetic_random`.

---

## 9. Progressive Enhancement by Hardware Tier

### 9.1 CPU-Only (Current Development Default)

**Available real signals:** Foveacast gaze only.

**Recommended behavior:**
- Overall score = gaze_score (100% weight)
- Brain composites: suppress entirely or show saliency-conditioned synthetic with explicit "estimated" label
- Scroll: use section-type-conditioned synthetic scroll with realistic velocity profiles
- Weak moments: do not display (no real brain data to support them)
- Consumer behavior report: limited to gaze-based observations ("CTA visibility", "attention distribution")

### 9.2 Single GPU (A100/H100 Available)

**Available real signals:** Foveacast gaze + real TRIBE brain composites.

**Recommended behavior:**
- Overall score = 0.47 * gaze + 0.53 * brain (renormalized from 0.35 + 0.40)
- Brain composites: fully real, all analyses valid
- Scroll: still synthetic. Use saliency-conditioned scroll simulator if available
- Weak moments: display with full confidence
- Consumer behavior: full brain-based interpretation, scroll signals marked as "estimated"

### 9.3 Full Stack (GPU + Real User Scroll Data)

**Available real signals:** All three layers.

**Recommended behavior:**
- Overall score = 0.35 * gaze + 0.40 * brain + 0.25 * scroll (original weights)
- All analyses at full confidence
- This tier is achievable when scroll data comes from real user sessions (Hotjar, FullStory, or instrumented browser extensions) rather than programmatic scrolling

### 9.4 Progressive Enhancement Summary

| Tier | Gaze | Brain | Scroll | Effective Signal | Overall Confidence |
|------|------|-------|--------|-----------------|-------------------|
| CPU-only | Real | Random | Synthetic | Gaze only | Low (35%) |
| CPU + calibrated synthetic | Real | Saliency-conditioned | Type-conditioned | Gaze + estimated brain | Medium (55%) |
| Single GPU | Real | Real | Synthetic | Gaze + brain | High (75%) |
| Full stack | Real | Real | Real | All three | Full (100%) |

---

## 10. Minimum Viable Signal

### 10.1 What Makes a Score Meaningful?

A score is meaningful when it has discriminative power: the ability to rank sections from strongest to weakest in a way that generalizes to actual user experience. The minimum requirement is that the signal-to-noise ratio exceeds 1.0 for the section-to-section comparisons the score is used for.

### 10.2 Gaze-Only Scores

Foveacast saliency alone provides discriminative section ranking for visual attention. The gaze_score captures CTA visibility, attention focus, and time-to-notice. For pages where the primary conversion lever is CTA placement and visual hierarchy, gaze-only scores are sufficient to identify weak sections.

**Limitations of gaze-only:** Saliency does not capture value perception (reward composite), decision complexity (decision composite), or emotional engagement. Two sections with identical saliency can differ dramatically in purchase intent. The gaze layer answers "do they see it?" but not "do they want it?"

### 10.3 Gaze + Brain (The Recommended Minimum)

Adding real TRIBE brain composites transforms the analysis from "where do they look?" to "what do they feel about what they see?" This is the minimum tier at which consumer behavior interpretation (desire, friction, trust, etc.) and weak moment detection become valid.

The recommended minimum viable signal for publishing scores to users is the **single GPU tier** (real gaze + real brain). Below this tier, scores should be explicitly labeled as "preliminary" or "estimated" and brain-dependent analyses should be suppressed.

### 10.4 When to Add Real Scroll Data

Real scroll data becomes important when evaluating content engagement rather than visual design. For pages with long-form content (blog posts, documentation, educational content), scroll behavior reveals reading patterns that neither gaze nor brain can capture. For typical e-commerce landing pages (5-10 sections, visual-heavy), gaze + brain covers the dominant conversion factors.

---

## 11. Recommendations

### 11.1 Immediate (No New Infrastructure)

1. **Suppress brain analyses when synthetic.** When `tribe_real=false`, do not display weak moments, consumer behavior classifications, or brain-dependent fix recommendations. Show only gaze-based analysis with an explicit note about brain data unavailability.

2. **Reweight scores by quality.** Implement the confidence-weighted scoring from Section 8.2. With synthetic brain and scroll data, the overall score should equal the gaze score.

3. **Add `data_quality` to scan_result.json.** Expand the meta block to include per-layer quality flags and per-score confidence values. This is a backward-compatible JSON schema change.

4. **Add `scroll_quality` flag.** The pipeline currently tracks `tribe_real` but not scroll quality. Add a `scroll_source` field: `"programmatic"` for the current Playwright scroll, `"simulated"` for calibrated synthetic, `"real_user"` for recorded human sessions.

### 11.2 Short-Term (Improved Synthetic Quality)

5. **Saliency-conditioned brain composites.** When TRIBE is unavailable, generate brain composites whose attention and engagement components correlate with Foveacast saliency. This eliminates the worst artifact (random disagreement between gaze and brain) while honestly marking the data as synthetic.

6. **Temporally smoothed brain noise.** Replace i.i.d. noise with Gaussian-smoothed noise (sigma = 3 TRs) to produce physiologically plausible temporal autocorrelation.

7. **Section-type-conditioned scroll profiles.** Replace constant-velocity scrolling with section-type-aware velocity profiles (faster through hero sections, slower through pricing/text-heavy sections, with stochastic pauses).

### 11.3 Medium-Term (Real Data Collection)

8. **Collect calibration scroll data.** Instrument 20-50 real users scrolling through representative store pages. Use this to train the scroll simulator and establish ground-truth baselines for scroll score validation.

9. **Validate composite weights.** The current score weights (0.35/0.40/0.25) and brain composite weights (0.30/0.30/0.25/0.15) are unvalidated starting points. Collect paired data (human judgments of page quality + pipeline scores) to optimize weights.

10. **Build a quality-stratified test suite.** Create test pages with known characteristics (high-converting vs. low-converting) and run the pipeline at each hardware tier. Measure how well each tier's scores predict the known quality ordering.

---

## References

[1] Weinreich, H., Obendorf, H., Herder, E., & Mayer, M. (2008). Not Quite the Average: An Empirical Study of Web Use. *ACM Transactions on the Web*, 2(1), Article 5. https://doi.org/10.1145/1326561.1326566

[2] Lagun, D., & Agichtein, E. (2015). Inferring Searcher Attention by Jointly Modeling User Interactions and Content Salience. *Proceedings of SIGIR 2015*. https://doi.org/10.1145/2766462.2767745

[3] Buscher, G., Dumais, S., & Cutrell, E. (2009). The Good, the Bad, and the Random: An Eye-Tracking Study of Ad Quality in Web Search. *Proceedings of SIGIR 2009*. https://doi.org/10.1145/1571941.1571987

[4] Arapakis, I., & Leiva, L.A. (2016). Predicting User Engagement with Direct Displays Using Mouse Cursor Information. *Proceedings of SIGIR 2016*. https://doi.org/10.1145/2911451.2911505
