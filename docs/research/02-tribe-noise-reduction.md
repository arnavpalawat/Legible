# Reducing Noise in TRIBE v2 Brain Composite Predictions

**Date:** 2026-12-12
**Scope:** Noise sources, denoising strategies, confidence estimation, and pipeline recommendations for TRIBE v2 cortical predictions used to derive attention/engagement/reward/decision composites.

---

## 1. Background: What TRIBE v2 Predicts and How We Use It

TRIBE v2 (Meta, ICLR 2026) is a 177M-parameter trimodal transformer that predicts fMRI-like cortical activation at 20,484 vertices on fsaverage5 from video, audio, and language features. Our pipeline feeds it a 30fps scroll-recording of a web page and extracts four composite timeseries by averaging predicted activation across HCP-MMP1 parcels:

| Composite | Parcels | Vertex count (approx) |
|-----------|---------|----------------------|
| Attention | FEF, LIPv/d, VIP, MIP, 7Am/Pm, TPOJ1-3, PFm, 46 | ~1,200 |
| Engagement | V1-V4, MT/MST, FFC, PHA1-3, VVC | ~3,500 |
| Reward | 10r/v/d, OFC, pOFC, 11l, 13l, 25, s32/p32, 9m | ~800 |
| Decision | 46, p9-46v, a9-46v, 8C, 8Av, 33pr, p24pr, d32 | ~600 |

Each composite is z-scored across time and Gaussian-smoothed (sigma=2s). The resulting timeseries drives per-section scoring and weak moment detection.

The critical question: **how much of the variation in these composite timeseries reflects genuine predicted neural response versus noise?**

---

## 2. Sources of Noise in TRIBE Predictions

### 2.1 Model-Intrinsic Noise

TRIBE v2 achieves a normalized Pearson correlation of 0.54 +/- 0.10 across parcels, meaning roughly **54% of explainable variance** is captured on average ([Benchetrit et al., 2025](https://arxiv.org/abs/2605.04326)). This varies sharply by region:

- **Visual cortex (V1-V4):** R ~ 0.40, near noise ceiling. Our Engagement composite benefits most.
- **Auditory/language cortex:** Near noise ceiling for naturalistic stimuli.
- **Prefrontal (DLPFC, ACC):** R ~ 0.20-0.30. Our Decision composite is noisier.
- **vmPFC/OFC:** R ~ 0.15-0.25. Our Reward composite has the weakest signal.

The remaining ~46% of explainable variance appears as noise in the predictions. This is a hard floor: even with perfect stimuli, nearly half the true neural variance is unpredicted.

### 2.2 Stimulus Domain Mismatch

TRIBE was trained on naturalistic movie and podcast stimuli (CNeuroMod, BoldMoments, Lebel2023 datasets). Web page scrolling differs in several ways:

- **Static layouts scrolling past:** Unlike movies, most web content is static imagery panning vertically. V-JEPA2 was trained on natural video motion, not synthetic scroll-induced motion. The model may interpret scroll as camera panning and generate motion-selective responses (MT/MST) that reflect scroll speed rather than content engagement.
- **Text-heavy content:** While LLaMA 3.2-3B processes text captions, TRIBE was not trained on OCR-from-video. Text rendered in screenshots is processed as visual texture by V-JEPA2, not as language. Language network predictions may be unreliable for text-heavy pages.
- **Synthetic vs. natural stimuli:** The [Shinji et al. (2026)](https://arxiv.org/abs/2611.18105) audit found TRIBE does not recover retinotopic organization, suggesting visual cortex predictions may partially reflect image statistics (luminance, spatial frequency) rather than semantic content.

### 2.3 Video Quality and Capture Artifacts

- **Resolution mismatch:** TRIBE's V-JEPA2 processes 256x256 crops. Our capture is 1280x800 at 30fps, downsampled by the processor. Compression artifacts from H.264 encoding add high-frequency noise that the visual encoder may amplify.
- **Frame rate sampling:** TRIBE extracts features at 2 Hz from 64-frame segments. At 30fps, each 4-second segment spans 120 frames. If scroll speed varies within a segment, the temporal binding between scroll position and predicted activation blurs.
- **CDP (Chromium DevTools Protocol) recording quality:** Playwright's video capture introduces variable frame timing. Dropped or duplicated frames corrupt the temporal structure V-JEPA2 expects.

### 2.4 Scroll Speed Variability

Our `smooth_scroll()` targets ~200 px/s but actual speed varies due to network latency, rendering jank, and lazy-loaded content. TRIBE's temporal transformer has a 100-second context window and operates at 1 Hz output, so:

- **Fast scrolling (>400 px/s):** Multiple sections pass in a single TR. The predicted activation is a blend of content the "viewer" never fixated on. Composite means become dominated by spatial averaging noise.
- **Pauses and stalls:** When scroll stops (e.g., waiting for lazy-load), the same visual content repeats across TRs. TRIBE may predict habituation or sustained attention depending on the content, but this is an artifact of our capture, not viewer behavior.
- **Speed-dependent visual cortex activation:** MT/MST activation scales with motion velocity. Variable scroll speed injects speed-correlated noise into the Engagement composite.

### 2.5 Audio Absence

Most web pages have no audio. When audio is absent, TRIBE receives silence and the Wav2Vec-BERT encoder outputs a zero or near-zero embedding. Since the three modality embeddings are concatenated (384-d each to 1,152-d), one-third of the input is uninformative. The TRIBE transformer learned to handle missing modalities during training (subject dropout at p=0.1), but:

- Auditory cortex predictions become baseline noise.
- Cross-modal integration features (which TRIBE learns for movie stimuli) have no audio signal to integrate, potentially reducing prefrontal prediction quality.

### 2.6 Hemodynamic Response Function (HRF) Assumptions

TRIBE outputs predictions aligned to a 5-second hemodynamic delay. The HRF varies across brain regions (visual cortex: ~4-5s, prefrontal: ~5-7s) and across subjects. Since TRIBE predicts "average subject" responses, the fixed 5s offset introduces temporal misalignment of ~1-2s for prefrontal regions relative to visual regions. This blurs the temporal relationship between our composites.

---

## 3. Signal-to-Noise Ratio: Realistic Ceiling for Prediction Accuracy

### 3.1 Noise Ceiling Estimation

The noise ceiling represents the maximum correlation any model could achieve given the inherent noise in fMRI data. It is estimated from repeated presentations of the same stimulus to the same subject ([Lage-Castellanos et al., 2019](https://projecteuclid.org/journals/annals-of-applied-statistics/volume-7/issue-4/The-shuffle-estimator-for-explainable-variance-in-fMRI-experiments/10.1214/13-AOAS681.pdf)):

```
noise_ceiling = correlation(avg_even_runs, avg_odd_runs)
```

Recent work ([Oota et al., 2026](https://arxiv.org/abs/2611.32792)) showed that commonly used noise ceiling estimators can be biased, with models occasionally appearing to exceed the ceiling. The split-half reliability approach gives a reasonable upper bound but should not be treated as a hard maximum.

### 3.2 Per-Region Ceilings Relevant to Our Composites

| Brain Region | Noise Ceiling (Pearson r) | TRIBE Achievement | Gap |
|-------------|--------------------------|-------------------|-----|
| V1-V4 (Engagement) | 0.70-0.85 | 0.35-0.45 | ~50% of ceiling |
| MT/MST (Engagement) | 0.60-0.75 | 0.30-0.40 | ~50% of ceiling |
| FEF/IPS (Attention) | 0.40-0.60 | 0.20-0.30 | ~50% of ceiling |
| DLPFC/ACC (Decision) | 0.30-0.50 | 0.15-0.25 | ~50% of ceiling |
| vmPFC/OFC (Reward) | 0.25-0.40 | 0.10-0.20 | ~40-50% of ceiling |

The pattern is consistent: TRIBE captures roughly half the explainable variance across regions. For our purposes, this means:

- **Engagement** has the strongest signal (highest noise ceiling, highest model accuracy).
- **Reward** has the weakest signal (lowest noise ceiling, lowest model accuracy).
- Comparative scoring between two page designs is more reliable than absolute scoring, because shared noise cancels in the difference.

### 3.3 Implications for Composite Reliability

After parcellation averaging (reducing 20,484 vertices to ~800-3,500 per composite), spatial noise is substantially reduced by the law of large numbers. The effective SNR of a parcellation-averaged composite scales as:

```
SNR_composite ~ SNR_vertex * sqrt(N_vertices)
```

For Engagement (~3,500 vertices), spatial averaging provides a ~59x noise reduction factor. For Reward (~800 vertices), it provides only ~28x. This means the composite-level SNR ordering (Engagement > Attention > Decision > Reward) is even more skewed than vertex-level accuracy would suggest.

---

## 4. Temporal Smoothing Methods

### 4.1 Current Approach: Gaussian Smoothing (sigma=2s)

Our pipeline applies `scipy.ndimage.gaussian_filter1d` with sigma=2 samples (at TR=1s). This:

- Reduces high-frequency noise (frequencies > ~0.25 Hz)
- Preserves signal components slower than ~4 seconds
- Introduces ~2s of temporal blur
- Is symmetric (zero-phase when applied to the full timeseries)

**Limitation:** A fixed sigma treats all frequencies equally within the passband. If the signal of interest has a specific spectral profile, Gaussian smoothing is suboptimal.

### 4.2 Moving Average

A simple N-point moving average (boxcar filter) with window size W:

```python
smoothed = np.convolve(signal, np.ones(W)/W, mode='same')
```

- **Pros:** Simple, interpretable, computationally trivial.
- **Cons:** Introduces sinc-function sidelobes in the frequency domain. A 3-point moving average has its first null at 0.33 Hz, which can attenuate real neural signals. Edge effects require padding or truncation.
- **Recommendation:** Inferior to Gaussian for our use case. The Gaussian is already a better-behaved low-pass filter.

### 4.3 Savitzky-Golay Filter

Fits a local polynomial (order p) to a window of 2m+1 points, using the fitted value at the center as the smoothed output ([Savitzky & Golay, 1964](https://onlinelibrary.wiley.com/doi/abs/10.1002/hbm.22440)):

```python
from scipy.signal import savgol_filter
smoothed = savgol_filter(signal, window_length=5, polyorder=2)
```

- **Pros:** Preserves local extrema (peaks and troughs) better than Gaussian. Zero-phase. Preserves higher-order moments of the signal. No shifting effect, which is important for detecting the true timing of composite peaks.
- **Cons:** Can amplify noise if window is too small relative to noise bandwidth. Edge artifacts require polynomial extrapolation.
- **Recommended parameters:** Window length 5-7 (at 1 Hz = 5-7 seconds), polyorder 2-3. This preserves features on the 3-5 second timescale (matching hemodynamic response timing) while suppressing sub-second fluctuations.

### 4.4 Wavelet Denoising

Decomposes the signal into time-frequency components, thresholds small coefficients (assumed noise), and reconstructs:

```python
import pywt

def wavelet_denoise(signal, wavelet='db4', level=3):
    coeffs = pywt.wavedec(signal, wavelet, level=level)
    # Soft threshold detail coefficients
    sigma = np.median(np.abs(coeffs[-1])) / 0.6745
    threshold = sigma * np.sqrt(2 * np.log(len(signal)))
    coeffs[1:] = [pywt.threshold(c, threshold, mode='soft') for c in coeffs[1:]]
    return pywt.waverec(coeffs, wavelet)[:len(signal)]
```

- **Pros:** Adaptive to local signal characteristics. Preserves sharp transients (important for detecting sudden composite changes). Does not require a fixed window size. Wavelet denoising has been validated for fMRI timeseries ([Patel et al., 2014](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC5102697/)).
- **Cons:** Introduces slight ringing near sharp transitions. Choice of wavelet family and decomposition level requires tuning. More complex to implement and explain. The universal threshold can be too aggressive for short timeseries (T < 30).
- **Recommended parameters:** Daubechies-4 (`db4`), 2-3 decomposition levels for T=30-60 at 1 Hz. Use soft thresholding with the universal threshold (VisuShrink).

### 4.5 Comparison and Recommendation

| Method | Peak Preservation | Noise Reduction | Temporal Precision | Complexity |
|--------|------------------|-----------------|-------------------|------------|
| Gaussian (current, sigma=2) | Moderate | Good | +/-2s blur | Low |
| Moving Average (W=3) | Poor | Moderate | +/-1.5s blur | Low |
| Savitzky-Golay (W=5, p=2) | Good | Good | +/-2.5s blur | Low |
| Wavelet (db4, L=3) | Best | Best | Adaptive | Medium |

**Recommendation:** Replace Gaussian smoothing with Savitzky-Golay (window=5, polyorder=2) as the default. It better preserves the timing and magnitude of composite peaks, which directly affects weak moment detection accuracy. For research/validation runs, also compute wavelet-denoised timeseries for comparison.

---

## 5. Spatial Smoothing on Cortical Surfaces

### 5.1 Why Spatial Smoothing Before Parcellation Averaging

Our pipeline currently applies no spatial smoothing to the raw (T, 20,484) vertex predictions before parcellation averaging. The question is whether smoothing on the cortical surface before computing composite means would improve downstream signal quality.

### 5.2 Surface-Based Gaussian Smoothing

Standard fMRI preprocessing applies 2-6mm FWHM Gaussian smoothing on the cortical surface using geodesic distances ([Hagler et al., 2006](https://pubmed.ncbi.nlm.nih.gov/17011792/); [Coalson et al., 2018](https://www.nature.com/articles/s41598-020-62832-z)):

```python
# Using Connectome Workbench
wb_command -cifti-smoothing input.dscalar.nii 2 2 COLUMN \
    output.dscalar.nii -left-surface fsaverage5.L.midthickness.surf.gii \
    -right-surface fsaverage5.R.midthickness.surf.gii
```

The HCP minimal preprocessing pipeline uses 2mm FWHM on the midthickness surface. This is conservative because HCP data is already high-resolution (2mm isotropic).

**For TRIBE predictions:** Since the predictions are already on fsaverage5 (inter-vertex distance ~3-4mm), and parcellation averaging already performs substantial spatial smoothing, additional surface smoothing provides diminishing returns:

- **2mm FWHM:** Minimal effect. Most smoothing is within-parcel, which is redundant with parcellation averaging.
- **4mm FWHM:** Crosses parcel boundaries, blurring the distinction between adjacent parcels. For composites like Decision (DLPFC + ACC), this could blend prefrontal and cingulate signals in a way that obscures the diagnostic patterns we detect.
- **6mm+ FWHM:** Aggressive cross-parcel blurring. Not recommended.

### 5.3 Parcellation Averaging as Implicit Spatial Smoothing

Our current approach (mean across all vertices within a parcel) is equivalent to a step-function spatial filter: weight = 1/N inside the parcel, 0 outside. This is aggressive but anatomically principled. Each composite mask covers hundreds to thousands of vertices, so the spatial averaging already provides substantial noise reduction.

The effective smoothing FWHM of parcellation averaging depends on parcel size. For HCP-MMP1 parcels on fsaverage5, typical parcel diameters are 10-30mm on the cortical surface, far exceeding any reasonable Gaussian FWHM.

### 5.4 Recommendation

**Do not add surface-based spatial smoothing before parcellation averaging.** The parcellation step already provides more than enough spatial averaging. Additional smoothing would only blur parcel boundaries and reduce the anatomical specificity that makes our composite definitions meaningful.

Exception: if we ever move to vertex-level analysis (e.g., computing spatial gradients within a composite), 2mm FWHM surface smoothing would be appropriate.

---

## 6. Impact of the Synthetic Fallback on Downstream Scores

### 6.1 What the Synthetic Fallback Does

When TRIBE inference fails (no GPU, model loading error, etc.), the pipeline generates random normal vertices:

```python
rng = np.random.default_rng(hash(str(sections)[:50]) % 2**32)
vertices = rng.standard_normal((T, FSAVERAGE5_TOTAL_VERTICES)).astype(np.float32)
```

The seed is derived from page sections, making output deterministic per-page but entirely unrelated to actual content.

### 6.2 Statistical Properties of Synthetic Data

For random normal data with T timepoints and N vertices per composite:

- **Raw composite mean:** Mean of N standard normal values has std = 1/sqrt(N). For Engagement (N~3500), this is ~0.017. For Reward (N~800), ~0.035.
- **After z-scoring:** The z-scored timeseries will have mean=0, std=1 regardless of the input, but the temporal structure is pure noise.
- **After Gaussian smoothing (sigma=2):** Autocorrelation increases, effective degrees of freedom drop from T to roughly T/4. The smoothed signal looks like slow, random undulations with amplitude ~0.5-1.0 z-score units.

### 6.3 Effect on Downstream Scores

- **Section means:** Random walks centered on zero. Some sections will randomly score positive, others negative. The magnitude (~0.3-0.5 z-score) is smaller than typical real TRIBE section-mean differences (~0.5-1.5 z-score), but not dramatically so.
- **Weak moment detection:** With threshold = -1.0 z-score, synthetic data will produce false weak moments approximately 16% of the time per timepoint (normal distribution tail). With the minimum 2-second duration requirement, false weak moments occur less frequently but are still possible.
- **Detection rules (tribe_rules.py):** The rule-based detections look for specific composite patterns (e.g., "high ACC + low vmPFC"). Random data can accidentally trigger these patterns, producing spurious detections. The existing code marks synthetic-data detections with confidence=0.5 instead of 1.0.

### 6.4 Key Problem: Synthetic Data Is Not Conservative Enough

The current synthetic fallback generates standard normal noise with realistic-looking magnitude after z-scoring. This creates a false sense of information content. A better approach would be to either:

1. **Return explicit "no data" markers** instead of numeric values, forcing downstream code to skip TRIBE-based analysis entirely.
2. **Generate constant (zero) vertices** so that all composites flatline at zero after z-scoring, making it obvious no real data is present.
3. **At minimum:** flag synthetic runs prominently in the output and suppress TRIBE-based detections entirely (the current confidence=0.5 approach is too subtle).

---

## 7. Confidence Estimation: Per-Timestep Prediction Reliability

### 7.1 Why Per-Timestep Confidence Matters

Not all timepoints are equally reliable. A timepoint during fast scrolling (blurred video frames) is less reliable than one during a scroll pause (clear, stable content). If we can estimate reliability per timestep, we can:

- Weight section means by confidence (upweighting reliable timepoints).
- Flag low-confidence weak moments as tentative.
- Provide uncertainty bands on composite timeseries plots.

### 7.2 Approaches to Confidence Estimation

#### 7.2.1 Input-Quality Heuristics

The simplest approach: estimate confidence from properties of the input, without modifying TRIBE.

- **Frame sharpness:** Compute Laplacian variance of each input frame. Blurred frames (from fast scrolling) get low confidence. Threshold: if sharpness < 50% of the page's median sharpness, mark as low confidence.
- **Scroll speed at timestep:** Map each TRIBE timestep back to the scroll log. If scroll speed during that TR exceeds 400 px/s, the content changed too fast for reliable encoding. If speed is near zero, the content was stable.
- **Content change magnitude:** Compute frame-to-frame pixel difference within each TR window. High change = motion-dominated prediction. Low change = content-dominated prediction.

```python
def estimate_timestep_confidence(
    scroll_speeds: NDArray[np.float32],  # px/s per timestep
    frame_sharpness: NDArray[np.float32],  # Laplacian variance per timestep
) -> NDArray[np.float32]:
    """Heuristic confidence in [0, 1] per timestep."""
    # Speed penalty: sigmoid centered at 300 px/s
    speed_conf = 1.0 / (1.0 + np.exp((scroll_speeds - 300) / 50))
    # Sharpness penalty: normalize to [0, 1]
    sharp_conf = frame_sharpness / (np.median(frame_sharpness) + 1e-8)
    sharp_conf = np.clip(sharp_conf, 0, 1)
    return (speed_conf * sharp_conf).astype(np.float32)
```

#### 7.2.2 Prediction Variance Across Vertices

For each timestep, compute the variance of predicted activation across vertices within a composite's parcels. High variance suggests the model is "uncertain" about the spatial pattern:

```python
vertex_var = preds.vertices[:, mask].var(axis=1)  # (T,) variance per timestep
confidence = 1.0 / (1.0 + vertex_var / np.median(vertex_var))
```

**Caveat:** High spatial variance could also indicate a strong, spatially heterogeneous response. This metric is only useful in combination with input-quality heuristics.

#### 7.2.3 Temporal Consistency

Predictions that are temporally smooth (high autocorrelation) are more likely to reflect real neural dynamics than noisy spikes. Compute local autocorrelation:

```python
# lag-1 autocorrelation in a sliding window of 5 TRs
local_autocorr = np.array([
    np.corrcoef(signal[max(0,t-2):t+3][:-1], signal[max(0,t-2):t+3][1:])[0,1]
    for t in range(len(signal))
])
```

Timesteps within smooth, temporally coherent segments get higher confidence.

#### 7.2.4 Ensemble Disagreement (Future Work)

If we run multiple brain encoding models (TRIBE + VIBE, or TRIBE at different quantization levels), disagreement between model predictions at a timestep indicates uncertainty. This requires substantial additional compute but provides the most principled confidence estimate.

### 7.3 Recommendation

Implement the **input-quality heuristic** approach (Section 7.2.1) first. It requires no model changes, adds minimal compute, and addresses the largest noise source (scroll speed variability). Store confidence as a (T,) array alongside the composite timeseries. Use it to:

1. Compute **confidence-weighted section means**: `mean = sum(signal * conf) / sum(conf)` instead of unweighted mean.
2. Flag timesteps with confidence < 0.3 as unreliable in visualizations.
3. Require that weak moments span at least 2 seconds of **high-confidence** data to be reported.

---

## 8. Pipeline Recommendations Summary

### 8.1 Immediate Changes (Low Effort, High Impact)

1. **Replace Gaussian smoothing with Savitzky-Golay (window=5, polyorder=2)** in `composites.py`. Better peak preservation for the same noise reduction. One-line change in the smoothing call.

2. **Add scroll-speed-based confidence** to the composite extraction pipeline. Compute per-timestep confidence from the scroll log, store alongside composite timeseries, and use for weighted section means.

3. **Suppress synthetic fallback detections entirely.** Change `findings.py` to drop all TRIBE-based detections when `tribe_real=False`, not just reduce confidence to 0.5. The current approach risks presenting random-noise detections as plausible findings.

4. **Log per-composite SNR estimates.** After extracting composites, compute the ratio of between-section variance to within-section variance. If this F-ratio is below 1.5 for a composite, flag that composite as unreliable for the current page.

### 8.2 Medium-Term Improvements

5. **Normalize for scroll speed.** Before feeding video to TRIBE, detect the actual scroll speed per frame and either (a) resample the video to constant scroll speed, or (b) apply a post-hoc correction to MT/MST activation that removes the speed-correlated component from the Engagement composite.

6. **Add wavelet denoising as an optional mode** for research runs. Compare Savitzky-Golay vs. wavelet-denoised composites on a set of reference pages to establish which preserves more diagnostic information.

7. **Implement per-timestep confidence** using the combined heuristic (scroll speed + frame sharpness + temporal consistency). Propagate confidence into the `CompositeTimeseries` dataclass and all downstream consumers.

### 8.3 Long-Term / Research

8. **Validate composite temporal patterns against ground truth.** Run TRIBE on pages where we have real eye-tracking or EEG data. Compare composite timeseries against known attention/engagement patterns. This establishes whether our denoising choices improve or degrade alignment with ground truth.

9. **Investigate fine-tuning TRIBE on web content.** The domain gap between movies and web scrolling is the largest single noise source. Even a small fine-tuning set (10-20 pages with real fMRI from web browsing) could substantially improve prediction accuracy for our use case.

10. **Multi-model ensemble.** Run VIBE (MIT-licensed, Algonauts 2025 2nd place) alongside TRIBE and use prediction agreement as a confidence signal. Where the models agree, confidence is high; where they disagree, flag the timestep.

---

## 9. References

1. Benchetrit, Y. et al. (2025). "TRIBE: TRImodal Brain Encoder for whole-brain fMRI response prediction." [arXiv:2605.04326](https://arxiv.org/abs/2605.04326). Published at ICLR 2026.
2. Benchetrit, Y. et al. (2025). "A global predicted-fMRI drive signal from TRIBE does not capture video replay behavior." [arXiv:2607.01400](https://arxiv.org/abs/2607.01400).
3. Shinji, M. et al. (2026). "Topographic organization audit of brain encoding models." [arXiv:2611.18105](https://arxiv.org/abs/2611.18105).
4. Oota, S. et al. (2026). "Accuracy of Noise Ceiling Estimators for Brain Scores." [arXiv:2611.32792](https://arxiv.org/abs/2611.32792).
5. Hagler, D. J. et al. (2006). "Smoothing and cluster thresholding for cortical surface-based group analysis of fMRI data." [PubMed:17011792](https://pubmed.ncbi.nlm.nih.gov/17011792).
6. Coalson, T. S. et al. (2018). "The impact of traditional neuroimaging methods on the spatial localization of cortical areas." [PNAS](https://doi.org/10.1073/pnas.1801582115).
7. Patel, A. X. & Bullmore, E. T. (2016). "A wavelet-based estimator of the degrees of freedom in denoised fMRI time series." [NeuroImage](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC5102697/).
8. Lage-Castellanos, A. et al. (2019). "The shuffle estimator for explainable variance in fMRI experiments." [Annals of Applied Statistics](https://projecteuclid.org/journals/annals-of-applied-statistics/volume-7/issue-4/The-shuffle-estimator-for-explainable-variance-in-fMRI-experiments/10.1214/13-AOAS681.pdf).
9. Savitzky, A. & Golay, M. J. E. (1964). "Smoothing and differentiation of data by simplified least squares procedures." Analytical Chemistry 36(8), 1627-1639.
10. Almoustafa, R. (2026). "Predicted brain responses add nothing beyond basic ad properties for ad recall." Referenced in TRIBE engagement validation studies.
11. Glasser, M. F. et al. (2016). "A multi-modal parcellation of human cerebral cortex." Nature 536, 171-178.

---

## 10. Appendix: Quick Reference for Implementation

### Savitzky-Golay Drop-In Replacement

In `human/analysis/composites.py`, replace:

```python
from scipy.ndimage import gaussian_filter1d
# ...
z = gaussian_filter1d(z, sigma=sigma_samples).astype(np.float32)
```

With:

```python
from scipy.signal import savgol_filter
# ...
window = int(2 * smoothing_sigma / preds.tr) * 2 + 1  # odd window
window = max(5, min(window, T - 1 if T % 2 == 0 else T))  # clamp
if window >= 5 and T >= window:
    z = savgol_filter(z, window_length=window, polyorder=2).astype(np.float32)
```

### Confidence-Weighted Section Means

In `human/analysis/composites.py`, modify `compute_section_means`:

```python
def compute_section_means(
    timeseries: CompositeTimeseries,
    section_assignments: NDArray[np.int32],
    confidence: NDArray[np.float32] | None = None,  # (T,) in [0, 1]
) -> dict[int, dict[CompositeName, float]]:
    weights = confidence if confidence is not None else np.ones(len(section_assignments))
    for sec_idx in unique_sections:
        mask = section_assignments == sec_idx
        w = weights[mask]
        w_sum = w.sum()
        if w_sum < 1e-8:
            continue
        result[int(sec_idx)] = {
            name: float((np.asarray(getattr(timeseries, name))[mask] * w).sum() / w_sum)
            for name in ("attention", "engagement", "reward", "decision")
        }
```
