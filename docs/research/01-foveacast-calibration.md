# Foveacast Saliency Calibration: Improving Prediction Accuracy for the Human Benchmarking Pipeline

> **Purpose:** Research reference on calibrating and validating the Foveacast saliency predictions used in Deliverable 1. Covers model calibration theory, known biases, post-hoc correction methods, evaluation metrics, and practical recommendations for our pipeline.
>
> **Scope:** This document is a research summary, not an implementation plan. It informs decisions about whether, how, and when to add calibration to the saliency pipeline.
>
> **Last updated:** Dec 12, 2026.

---

## 1. Background: What Foveacast Produces and How We Use It

Our pipeline runs MSI-Net (~25M params) fine-tuned on the UEyes dataset, exported as three ONNX models for 1s, 3s, and 7s viewing windows. Each model takes a 240x320 RGB image and outputs a single-channel heatmap of the same resolution with values in [0, 1]. These heatmaps drive:

- **CTA gaze detection:** Does the predicted fixation density over a CTA bounding box exceed a threshold relative to the section mean? (`cta_saliency > section_mean * 1.5`)
- **Appeal score:** A weighted composite of CTA visibility at 1s, attention focus (inverse entropy), and peak saliency.
- **Section scoring:** Per-section gaze scores feed into the unified behavior profile alongside TRIBE brain composites and scroll behavior.
- **UX detections:** 12 rule-based detectors (banner blindness, delayed CTA discovery, competing focal points, etc.) trigger on thresholds applied to the raw heatmap statistics.

The critical question is: **do the [0, 1] values coming out of the model correspond to actual fixation probability?** If a pixel has saliency 0.7, does that mean 70% of viewers would fixate near it? The answer, almost certainly, is no -- and the gap between predicted values and actual fixation rates is what calibration addresses.

---

## 2. Saliency Model Calibration: Theory

### 2.1 What "calibrated" means for a saliency model

In classification, a model is calibrated if its predicted confidence matches the empirical frequency of correctness: when it says 80%, it should be right 80% of the time (Guo et al., 2017). For saliency models, the analogous property is that **predicted saliency values should correspond to actual fixation density** -- the fraction of viewers who fixate at or near that location.

Formally, a saliency map S(x, y) is calibrated if:

```
P(fixation at (x,y) | S(x,y) = p) = p
```

for all p in [0, 1]. In practice, this is assessed by binning predicted saliency values and comparing bin means against observed fixation rates within those bins, producing a **reliability diagram** analogous to those used in classification calibration.

### 2.2 Why saliency models are typically miscalibrated

Most saliency models, including MSI-Net, are trained with loss functions that optimize ranking or distributional similarity (KLD, CC, NSS) rather than pointwise probability calibration. This produces maps that are excellent at identifying *where* people look (high AUC) but whose absolute values are arbitrary up to monotonic transformations. Specifically:

- **KLD loss** optimizes the divergence between predicted and ground-truth distributions, which is invariant to global scaling of the prediction.
- **CC loss** measures correlation, which is invariant to affine transformations.
- **NSS** evaluates the z-scored saliency at fixation locations, which is invariant to shifts and scales.

None of these losses penalize miscalibration directly. A model can achieve a perfect CC of 1.0 while having saliency values that bear no relation to actual fixation probability.

### 2.3 The DeepGaze IIE precedent

Linardos et al. (2021) demonstrated that calibration matters for saliency generalization. DeepGaze IIE explicitly models fixation density as a probabilistic output and achieves well-calibrated predictions both in-domain and out-of-domain. Their key insight: **ensemble models with explicit density estimation produce better-calibrated predictions than single models optimizing ranking losses.** When applied out-of-domain, a well-calibrated model appropriately reduces its confidence rather than making overconfident predictions on unfamiliar stimuli.

This is directly relevant to our case: Foveacast is trained on UEyes (mostly Western desktop/mobile UI from 2020-2022) but applied to Whop store pages (a specific, contemporary e-commerce style). Domain shift is expected, and miscalibration under domain shift is a known failure mode.

**Reference:** Linardos et al., "DeepGaze IIE: Calibrated prediction in and out-of-domain for state-of-the-art saliency modeling," ICCV 2021. [arXiv:2105.12441](https://arxiv.org/pdf/2105.12441)

---

## 3. Known Biases in Web Saliency Models

Saliency models trained on natural images and UI screenshots carry systematic biases that may distort predictions on Whop store pages. Understanding these biases is prerequisite to deciding whether calibration or bias correction is more urgent.

### 3.1 Center bias

The most pervasive bias. Humans tend to fixate near the center of whatever they are viewing, partly due to photographer bias (interesting content is placed centrally) and partly due to the oculomotor tendency to return gaze to the center between saccades.

**Impact on our pipeline:** Most saliency models, including MSI-Net, absorb center bias from their training data. For full-page screenshots that are tall and narrow (typical for web pages), center bias maps to the horizontal center but not the vertical center, since the vertical extent is much larger than the viewport. When we crop per-section, center bias re-emerges within each crop: elements in the center of a section crop will be predicted as more salient regardless of their actual visual properties. This can inflate saliency for mid-section content and deflate saliency for CTAs placed at section edges.

**Reference:** Shen & Zhao, "Webpage Saliency," ECCV 2014. [Springer](https://link.springer.com/content/pdf/10.1007/978-3-319-10584-0_3)

### 3.2 Text bias

Eye-tracking studies on web pages consistently show that text attracts more fixations than images, with the effect particularly strong for headlines and short text blocks. Saliency models trained on web UI data (like UEyes) learn this prior. However, the strength of the text bias depends on font size, contrast, and surrounding context.

**Impact on our pipeline:** Whop store pages are text-heavy (plan names, prices, feature lists, reviews). The model may over-predict saliency for text blocks and under-predict for visual CTAs (buttons), especially when buttons use imagery rather than text. This would systematically bias CTA gaze detection toward text-based CTAs and against icon-based or image-based ones.

**Reference:** UEyes finding that text saliency varies by UI type (web vs. mobile vs. desktop). Jiang et al., "UEyes: Understanding Visual Saliency across User Interface Types," CHI 2023. [ACM DL](https://dl.acm.org/doi/10.1145/3544548.3581096)

### 3.3 Face bias

Faces attract fixations with high priority across all viewing conditions. This is well-established in the eye-tracking literature and is a strong prior learned by saliency models. Even small or low-contrast faces can dominate a saliency map.

**Impact on our pipeline:** Whop store pages for communities and courses often feature creator avatars and testimonial photos. If the model over-weights faces, it may predict that gaze goes to the creator's avatar rather than to the pricing or CTA -- which could be accurate for the first fixation but misleading for the sustained viewing that drives conversion.

### 3.4 Top-left bias (reading order)

Western-language readers exhibit a strong top-left starting bias and an F-pattern scan path. This interacts with the content layout: headers and navigation in the top-left receive inflated saliency predictions.

**Impact on our pipeline:** Our "navigation trap" detector already checks whether the header captures disproportionate saliency. But this bias also means that CTAs placed in the bottom-right (a common e-commerce pattern for "Add to Cart" buttons) may receive systematically lower saliency predictions than their actual fixation rates warrant.

### 3.5 Color and contrast bias

High-contrast elements and saturated colors attract fixations. Saliency models pick this up from training data, but the effect is confounded with semantic content (important elements are often high-contrast by design). The model may attribute saliency to contrast when it should attribute it to semantic importance, or vice versa.

**Impact on our pipeline:** Whop store pages use diverse color schemes. A neon-green CTA on a dark background might get high saliency simply due to contrast, while a well-designed but low-contrast CTA might be under-predicted. This is a feature, not a bug, in some cases -- but it means the model cannot distinguish "looks at it because it's bright" from "looks at it because it's meaningful."

---

## 4. Post-Hoc Calibration Methods

If we decide to calibrate the saliency outputs, the following methods are applicable. All are "post-hoc" in the sense that they transform the model's existing outputs without retraining.

### 4.1 Temperature scaling

The simplest approach. A single scalar parameter T is learned on a held-out calibration set by minimizing negative log-likelihood (NLL) or expected calibration error (ECE):

```
S_calibrated(x, y) = sigmoid(logit(S(x, y)) / T)
```

where `logit(p) = log(p / (1-p))`.

**Advantages:**
- One parameter. Almost impossible to overfit.
- Preserves the ranking of predictions (argmax unchanged), so AUC and NSS are unaffected.
- Fast to fit: a single line search over T.

**Disadvantages:**
- Assumes miscalibration is uniform across the saliency range. If the model is well-calibrated at high saliency but miscalibrated at low saliency, temperature scaling cannot fix both.
- Applies a global correction, so it cannot fix location-dependent biases (e.g., center bias).

**When to use:** As a first pass. If a reliability diagram shows the model is consistently overconfident or underconfident across the full range, temperature scaling is likely sufficient.

**Reference:** Guo et al., "On Calibration of Modern Neural Networks," ICML 2017. [MLR Press](https://proceedings.mlr.press/v70/guo17a/guo17a.pdf)

### 4.2 Platt scaling

A two-parameter logistic regression on the logit-transformed saliency values:

```
S_calibrated(x, y) = sigmoid(a * logit(S(x, y)) + b)
```

This is equivalent to temperature scaling when b = 0 and a = 1/T, but the bias term b allows shifting the calibration curve.

**Advantages:**
- Two parameters. Still minimal overfitting risk.
- Can correct both scale and shift miscalibration.
- Well-studied and widely used since Platt (1999).

**Disadvantages:**
- Still a global correction. Cannot fix non-uniform miscalibration.
- The logistic form assumes a specific functional relationship between raw scores and calibrated probabilities.

**When to use:** When temperature scaling alone does not flatten the reliability diagram -- i.e., when the model's miscalibration involves both a scale and a shift.

### 4.3 Isotonic regression

A non-parametric method that learns a piecewise-constant monotonically increasing function mapping raw saliency values to calibrated probabilities. The function is fit by minimizing squared error subject to the monotonicity constraint.

**Advantages:**
- No functional form assumed. Can correct arbitrary non-linear miscalibration.
- Guarantees monotonicity (higher raw saliency always maps to higher calibrated probability).
- Strong empirical performance on neural network calibration tasks.

**Disadvantages:**
- Requires more calibration data than parametric methods (risk of overfitting with <1,000 calibration samples per bin).
- Produces a step function, which can introduce discontinuities. Smooth isotonic regression (SIR) variants address this.
- More complex to implement and store (need to save the fitted function).

**When to use:** When the reliability diagram shows non-linear miscalibration (e.g., well-calibrated at high saliency but overconfident at low saliency). Also appropriate when calibration data is plentiful.

### 4.4 Spatial bias correction (location-dependent calibration)

None of the above methods address location-dependent biases (center bias, top-left bias). A spatial correction can be applied as a multiplicative or additive adjustment:

```
S_corrected(x, y) = S(x, y) * B(x, y)
```

where B(x, y) is a spatial bias map estimated from the calibration set. B is computed as the ratio of observed fixation density to predicted saliency density at each location, smoothed to avoid noise.

**Advantages:**
- Directly addresses center bias and reading-order bias.
- Can be combined with global calibration methods.

**Disadvantages:**
- Requires a calibration dataset with ground-truth fixation maps at the same resolution.
- Risk of overcorrecting: if the spatial bias is content-dependent (e.g., center bias is stronger for certain layouts), a single spatial map may not generalize.

**When to use:** When diagnostic analysis shows systematic spatial miscalibration, particularly center-bias inflation. Best applied after global calibration.

### 4.5 Per-window calibration

Since Foveacast uses three separate models (1s, 3s, 7s), each may require independent calibration. The 1s model captures bottom-up saliency (stimulus-driven, sensitive to contrast and faces), while the 7s model captures top-down saliency (task-driven, sensitive to text and semantic content). Their miscalibration patterns may differ.

**Recommendation:** Fit separate calibration parameters for each window. At minimum, temperature scaling per window; ideally, isotonic regression per window if calibration data is sufficient.

---

## 5. UEyes Dataset Characteristics and Generalization to Whop Stores

### 5.1 UEyes composition

The UEyes dataset (Jiang et al., CHI 2023) contains:
- **1,980 UI screenshots** across 4 categories: webpage (495), desktop UI (495), mobile UI (495), poster (495).
- **62 participants**, predominantly from a Western university population.
- **Eye-tracking hardware:** High-fidelity in-lab eye tracker (not webcam-based).
- **Three viewing durations:** 1s, 3s, 7s free-viewing per image.
- **License:** CC BY 4.0 (permissive).

The web page subset (495 images) includes diverse page types but was collected from screenshots taken circa 2020-2022.

### 5.2 Domain gap: UEyes web pages vs. Whop store pages

| Factor | UEyes web pages | Whop store pages | Gap severity |
|--------|----------------|------------------|-------------|
| **Layout style** | Diverse (blogs, news, e-commerce, landing pages) | Consistent Whop template with product cards, plan blocks, reviews | Medium -- Whop has a narrower layout vocabulary |
| **Content type** | Mixed | Primarily creator commerce: courses, communities, software, trading | Medium -- different visual patterns than general web |
| **Page length** | Variable, mostly above-fold screenshots | Full-page scrollable, often very long | High -- UEyes uses static screenshots, Whop pages scroll |
| **Interactive elements** | Static screenshots (no hover states) | Static screenshots in our pipeline (matches) | Low |
| **Demographic** | Western university students, lab setting | Unknown (Whop's audience), natural browsing | Medium -- lab viewing differs from real browsing |
| **Screen size** | Mixed desktop/mobile | Desktop-first in our pipeline | Low |
| **Temporal** | 2020-2022 designs | 2026 designs | Medium -- web design trends evolve |
| **Resolution** | Various, resized to model input | 240x320 after resize (matches) | Low |

### 5.3 Implications for our pipeline

The most concerning gaps are:

1. **Layout specificity.** Whop store pages have a consistent template. The model may have seen similar layouts in UEyes but has not been fine-tuned on Whop-specific patterns. Pricing blocks, plan comparison cards, and "Join" CTAs are the most critical elements for our scoring, and they may be underrepresented in UEyes.

2. **Full-page vs. viewport.** UEyes captures viewing behavior on a single static screen. Our pipeline captures full-page screenshots and crops per-section, which is a reasonable approximation. However, the viewing context differs: in UEyes, participants see the full image at once; in real browsing, sections are revealed progressively through scrolling. The 1s model may be less meaningful for below-fold sections that are never the "first thing seen."

3. **Temporal drift.** Web design conventions change. The color palettes, typography, and layout patterns of 2026 Whop stores may differ from the 2020-2022 UEyes dataset. Effects like dark mode prevalence, oversized hero images, and floating CTAs may not be well-represented.

4. **Participant demographics.** UEyes participants are predominantly university students. Whop's audience may have different browsing patterns. This is an inherent limitation of any eye-tracking-based saliency model -- the ground truth reflects a specific population.

---

## 6. Evaluation Metrics for Saliency Accuracy

To measure whether Foveacast's predictions are accurate -- and whether calibration improves them -- we need appropriate metrics. The saliency literature uses a standard set of complementary metrics.

### 6.1 Location-based metrics (do we predict the right spots?)

**AUC-Judd (Area Under the ROC Curve, Judd variant)**
- Treats the saliency map as a binary classifier: for each threshold, compute the true positive rate (fraction of fixation locations above threshold) and false positive rate (fraction of non-fixation locations above threshold).
- Range: [0, 1], where 0.5 is chance and 1.0 is perfect.
- **Strengths:** Invariant to monotonic transformations of the saliency map. Measures whether the model ranks fixated locations higher than non-fixated ones.
- **Weaknesses:** Insensitive to the shape of the predicted distribution. A model with perfect ranking but terrible calibration scores 1.0.
- **Our use:** Primary metric for "does the model find the right spots." Insensitive to calibration, so calibration will not change this metric.

**Shuffled AUC (sAUC)**
- Same as AUC-Judd but uses fixation locations from other images as the negative set, penalizing center-bias exploitation.
- **Our use:** Diagnostic for whether the model is relying on center bias rather than image content.

**NSS (Normalized Scanpath Saliency)**
- The mean value of the z-normalized saliency map at fixation locations.
- Range: unbounded (higher is better; 0 means fixations are at average saliency).
- **Strengths:** Sensitive to both ranking and magnitude at fixation locations. A model that puts high saliency precisely at fixation locations and low saliency elsewhere scores high.
- **Weaknesses:** Sensitive to the saliency map's normalization. Can be inflated by a peaky distribution.
- **Our use:** Measures whether fixation locations get *high* saliency, not just *higher than average*. Partially sensitive to calibration.

### 6.2 Distribution-based metrics (does the shape match?)

**CC (Pearson Correlation Coefficient)**
- Linear correlation between the predicted saliency map (treated as a 2D distribution) and the ground-truth fixation density map.
- Range: [-1, 1], where 1.0 is perfect positive correlation.
- **Strengths:** Measures global spatial correspondence. Invariant to linear transformations.
- **Weaknesses:** Assumes a linear relationship. Insensitive to non-linear distortions.
- **Our use:** Overall shape agreement. Insensitive to calibration (a linear rescaling of saliency values does not change CC).

**SIM (Similarity, histogram intersection)**
- After normalizing both maps to sum to 1 (treating them as probability distributions), compute the sum of pointwise minima.
- Range: [0, 1], where 1.0 means identical distributions.
- **Strengths:** Sensitive to both shape and magnitude. Penalizes predictions that are too peaked or too flat.
- **Weaknesses:** Sensitive to normalization. A well-calibrated but slightly shifted map can score poorly.
- **Our use:** Most directly reflects distributional calibration. Calibration should improve SIM.

**KLD (Kullback-Leibler Divergence)**
- Divergence from the ground-truth fixation density to the predicted saliency (both treated as probability distributions).
- Range: [0, +inf), where 0 means identical distributions.
- **Strengths:** Standard information-theoretic measure of distributional mismatch. Heavily penalizes predictions that assign near-zero probability to fixated locations.
- **Weaknesses:** Asymmetric. Very sensitive to zeros in the prediction (requires epsilon smoothing). Can be dominated by a few badly-predicted locations.
- **Our use:** Most sensitive metric to calibration errors. If the model assigns very low saliency to a location that many people fixate, KLD explodes. Calibration should reduce KLD.

### 6.3 Information-theoretic metric

**IG (Information Gain)**
- Measures how much information the saliency map provides about fixation locations beyond a baseline model (typically center bias or uniform).
- Range: unbounded (higher is better; 0 means no information beyond baseline).
- **Strengths:** Directly measures the model's added value over simple baselines. If a model is just reproducing center bias, IG is near 0.
- **Weaknesses:** Depends on the baseline choice. The center-bias baseline varies across datasets.
- **Our use:** Diagnostic for whether the model adds value beyond center bias for Whop store pages specifically.

### 6.4 Which metrics to track

For our pipeline, the recommended metric set is:

| Priority | Metric | What it tells us | Affected by calibration? |
|----------|--------|-----------------|------------------------|
| 1 | **KLD** | Distributional accuracy; most sensitive to miscalibration | Yes -- primary target |
| 2 | **SIM** | Shape + magnitude agreement | Yes |
| 3 | **AUC-Judd** | Ranking accuracy (does the model find the right spots?) | No |
| 4 | **sAUC** | Content-specific ranking (not just center bias) | No |
| 5 | **NSS** | Magnitude at fixation locations | Partially |
| 6 | **CC** | Global spatial correlation | No |
| 7 | **IG** | Value over center-bias baseline | Partially |

Calibration efforts should aim to improve KLD and SIM without degrading AUC-Judd. If AUC-Judd is already high (the model finds the right spots), calibration can focus entirely on magnitude correction.

---

## 7. Practical Recommendations for Our Pipeline

### 7.1 Decision: should we calibrate?

**Yes, but not immediately.** Here is the reasoning:

- Our current pipeline uses saliency values only through **relative comparisons** (CTA saliency vs. section mean, entropy, focus ratio, peak saliency) and **binary thresholds** (gaze_hits_cta = cta_saliency > section_mean * 1.5). These are invariant to monotonic transformations of the saliency map, so calibration would not change the detection outcomes for most of our rules.
- However, the **appeal score** formula uses absolute saliency values (peak_saliency weighted at 20%), and future cross-store comparisons would require calibrated absolute values.
- If we ever report saliency values to users (e.g., "87% predicted attention on the hero"), those values must be calibrated or we risk misleading claims.

**Recommendation:** Implement calibration as a post-processing step that is off by default. Enable it when: (a) we start reporting absolute saliency values to users, (b) we build cross-store comparisons, or (c) we collect validation data showing systematic miscalibration.

### 7.2 Calibration method selection

Given our constraints (small calibration datasets, three models, need for simplicity):

| Method | Recommendation | Reason |
|--------|---------------|--------|
| **Temperature scaling** | Implement first | One parameter per window (3 total). Impossible to overfit. Covers the most common miscalibration pattern. |
| **Platt scaling** | Implement second | Two parameters per window (6 total). Covers scale + shift. Minimal additional complexity. |
| **Isotonic regression** | Implement later | Requires >500 calibration samples per model. More powerful but overfitting risk with small datasets. Use smooth isotonic regression (SIR) variant when implemented. |
| **Spatial bias correction** | Implement if diagnostics show need | Requires fixation maps at crop resolution. Only needed if center bias is confirmed as a problem for section crops. |

### 7.3 How to collect validation data

Calibration requires ground-truth fixation data on stimuli similar to Whop store pages. Options, ranked by cost and quality:

**Option A: BubbleView crowdsourcing (recommended first step)**

BubbleView (Kim et al., 2017) is a web-based methodology where participants click on a blurred image to reveal regions of interest. Click maps approximate fixation maps with high fidelity: 10 BubbleView participants account for 78% of eye fixation variance.

- **Cost:** ~$0.10-0.30 per participant per image on MTurk/Prolific.
- **Sample size:** 20-30 participants per image, 20-50 Whop store page screenshots = $40-$450 total.
- **Quality:** Good approximation of fixation density. Validated against lab eye tracking with CC > 0.80 and NSS > 2.5 on natural images.
- **Limitation:** Click-based, so it captures deliberate importance judgments rather than involuntary fixations. May over-weight text (participants click to read) and under-weight faces (participants know what a face looks like without clicking).
- **Implementation:** Use the [TurkEyes](https://turkeyes.mit.edu/) toolbox (open source) or implement a simple BubbleView interface.

**Reference:** Kim et al., "BubbleView: an interface for crowdsourcing image importance maps and tracking visual attention," ACM TOG 2017. [arXiv:1702.05150](https://arxiv.org/html/1702.05150v3)

**Option B: Webcam eye tracking**

Modern webcam eye-tracking libraries (WebGazer.js, GazeRecorder) achieve ~100-150px accuracy on a 1920x1080 screen, which is too coarse for precise CTA-level evaluation but sufficient for section-level validation.

- **Cost:** Free software + participant recruitment cost.
- **Sample size:** 30+ participants for reliable fixation density maps.
- **Quality:** Lower spatial precision than lab eye tracking or BubbleView. Accuracy varies with lighting, head position, and calibration.
- **Limitation:** Requires participant consent, webcam access, and a calibration procedure. Noise level may be too high for validating CTA-level predictions.

**Option C: Lab eye tracking**

The gold standard. Use a research-grade eye tracker (Tobii, EyeLink) in a controlled environment.

- **Cost:** $5,000-50,000 for equipment + lab time + participant compensation.
- **Sample size:** 20-30 participants (the standard in the saliency literature).
- **Quality:** Highest. Sub-degree spatial accuracy.
- **Limitation:** Cost and logistics. Not feasible for a hackathon, but the right approach for a production product.

**Option D: Proxy validation using scroll/click logs**

If real user analytics are available (e.g., from Whop's analytics or our own deployed pages), click and scroll patterns can serve as a weak proxy for attention. Clicks indicate that the user both saw and acted on an element. Scroll pauses indicate sustained attention.

- **Cost:** Free if analytics are already collected.
- **Quality:** Low as a saliency proxy. Clicks are sparse and task-driven. Many fixated elements receive no clicks.
- **Limitation:** Conflates attention with intent. A user may fixate on a price without clicking it.

### 7.4 Calibration workflow

If we proceed with calibration, the workflow is:

1. **Collect ground truth:** Run BubbleView on 20-50 Whop store page screenshots (or section crops). Recruit 20-30 participants per image. Output: fixation density maps at the same resolution as Foveacast output (240x320).

2. **Compute reliability diagrams:** For each of the three windows (1s, 3s, 7s), bin predicted saliency values into 10-20 bins, compute the mean predicted saliency and mean observed fixation density per bin, and plot the reliability curve. A perfectly calibrated model lies on the y = x diagonal.

3. **Diagnose miscalibration type:**
   - Reliability curve above diagonal = overconfident (model predicts higher saliency than actual fixation density).
   - Reliability curve below diagonal = underconfident.
   - Uniform shift from diagonal = Platt scaling is sufficient.
   - Non-linear distortion = isotonic regression needed.
   - Spatial analysis: compare center-crop vs. edge-crop calibration to detect center bias.

4. **Fit calibration parameters:** Split the calibration data 50/50. Fit parameters on one half, evaluate on the other. For temperature scaling, grid search T in [0.1, 10.0] minimizing NLL. For Platt scaling, fit (a, b) by logistic regression on the binned data. For isotonic regression, use `sklearn.isotonic.IsotonicRegression` on (predicted_saliency, observed_fixation_density) pairs.

5. **Evaluate:** Compare pre- and post-calibration metrics (KLD, SIM, AUC-Judd) on the held-out half. Verify that ranking metrics are preserved.

6. **Deploy:** Store calibration parameters alongside the ONNX models. Apply the calibration function in `FoveacastRunner.predict()` after inference, controlled by a flag.

### 7.5 Impact on existing pipeline components

| Component | Impact of calibration | Action needed |
|-----------|----------------------|---------------|
| `FoveacastRunner.predict()` | Add optional post-inference calibration step | Extend with `calibrate=True` parameter |
| `saliency.analyze_section()` | CTA detection uses relative thresholds -- unchanged by calibration | None immediately |
| `saliency._compute_appeal()` | Uses absolute `peak_saliency` (20% weight) -- will change | Re-evaluate weights after calibration |
| `saliency._compute_extended_metrics()` | Entropy and focus_ratio depend on absolute values | Will change; re-validate thresholds |
| `foveacast_rules.py` detectors | Most use relative comparisons or binary conditions | Most unchanged; verify thresholds |
| Cross-store comparison | Currently not built | Requires calibration before implementation |

### 7.6 Minimum viable validation

Even without full calibration, we can run a **diagnostic check** with minimal effort:

1. Take 5-10 Whop store page screenshots.
2. Run Foveacast on them.
3. Have 3-5 team members do BubbleView-style clicks (even informally -- "click where you'd look first").
4. Compare: do the high-saliency regions match where people clicked?
5. If they diverge systematically, that is evidence for calibration. If they mostly agree, the model is good enough for the current relative-comparison pipeline.

This takes 1-2 hours and provides a qualitative sanity check before investing in formal calibration.

---

## 8. Summary of Key Findings

1. **Foveacast's raw saliency values are not calibrated probabilities.** The [0, 1] output range is a normalization artifact, not a probability of fixation. This matters for absolute scores but not for relative comparisons.

2. **Our current pipeline is mostly robust to miscalibration** because CTA detection and most UX detections use relative thresholds. The appeal score's 20% peak_saliency term is the main vulnerability.

3. **Known biases -- center, text, face, top-left -- affect predictions on Whop store pages.** Center bias is the most concerning for section crops. Text bias may inflate saliency for plan descriptions relative to visual CTAs.

4. **Temperature scaling is the recommended first calibration method.** One parameter per window, impossible to overfit, preserves ranking. Platt scaling is the next step if temperature scaling is insufficient.

5. **BubbleView crowdsourcing is the most cost-effective way to collect validation data** for Whop store pages. 20-50 images, 20-30 participants, $40-450 total.

6. **KLD and SIM are the metrics most sensitive to calibration.** AUC-Judd measures ranking and is unaffected by calibration. Track both: AUC-Judd to confirm the model finds the right spots, KLD/SIM to confirm the magnitudes are right.

7. **Domain gap between UEyes and Whop stores is medium.** The model has seen web pages but not specifically e-commerce membership pages with the Whop template. Fine-tuning on even a small Whop-specific dataset would likely help more than post-hoc calibration, but calibration is cheaper and faster.

8. **A minimum viable diagnostic (5-10 pages, informal BubbleView) can be done in 1-2 hours** and should precede any calibration investment.

---

## 9. References

1. Guo, C., Pleiss, G., Sun, Y., & Weinberger, K. Q. (2017). On Calibration of Modern Neural Networks. ICML 2017. [proceedings.mlr.press](https://proceedings.mlr.press/v70/guo17a/guo17a.pdf)

2. Linardos, P., Kummerer, M., Tsotsos, J. K., & Bethge, M. (2021). DeepGaze IIE: Calibrated prediction in and out-of-domain for state-of-the-art saliency modeling. ICCV 2021. [arXiv:2105.12441](https://arxiv.org/pdf/2105.12441)

3. Jiang, Y., Leiva, L. A., et al. (2023). UEyes: Understanding Visual Saliency across User Interface Types. CHI 2023. [ACM DL](https://dl.acm.org/doi/10.1145/3544548.3581096)

4. Shen, C. & Zhao, Q. (2014). Webpage Saliency. ECCV 2014. [Springer](https://link.springer.com/content/pdf/10.1007/978-3-319-10584-0_3)

5. Kim, N. W., Bylinskii, Z., Borkin, M. A., et al. (2017). BubbleView: an interface for crowdsourcing image importance maps and tracking visual attention. ACM TOG 2017. [arXiv:1702.05150](https://arxiv.org/html/1702.05150v3)

6. Bylinskii, Z., Judd, T., Oliva, A., Torralba, A., & Durand, F. (2018). What Do Different Evaluation Metrics Tell Us About Saliency Models? IEEE TPAMI 2018. [MIT](http://olivalab.mit.edu/Papers/08315047.pdf)

7. Kroner, A. et al. MSI-Net: Multi-Scale Inference Network for Saliency Prediction. [HuggingFace](https://huggingface.co/alexanderkroner/MSI-Net)

8. Foveacast training pipeline. [GitHub](https://github.com/khawkins98/foveacast-training)

9. Platt, J. C. (1999). Probabilistic outputs for support vector machines and comparisons to regularized likelihood methods. Advances in Large Margin Classifiers, MIT Press.

10. Newman, E. et al. (2020). TurkEyes: A Web-Based Toolbox for Crowdsourcing Attention Data. [turkeyes.mit.edu](https://turkeyes.mit.edu/)

11. Fosco, C. et al. (2020). How much time do you have? Modeling multi-duration saliency. CVPR 2020.
