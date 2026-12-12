# Validating Predicted Gaze Maps Against Real Attention Data

> **Status:** Research document. No code changes.
> **Relevance:** Deliverable 1 (Human Benchmarking), specifically Phase 2 of `docs/workflows/human-benchmarking.md`.
> **Date:** Dec 12, 2026.

---

## 1. The Problem

Our pipeline uses Foveacast (MSI-Net fine-tuned on UEyes) to predict where humans will look on web page sections. We extract per-section metrics: mean saliency, peak saliency, CTA saliency, entropy, focus ratio, hotspot count, spatial balance, attention retention, and engagement trend. We produce three temporal windows (1s, 3s, 7s) and use these to score appeal and flow.

**We have never validated these predictions against real eye-tracking data on our specific store pages.** The model was trained on UEyes (1,980 UI screenshots, 62 participants) and may not generalize well to Whop store layouts, which have distinct visual structures: hero banners, pricing grids, review carousels, and CTA buttons embedded in membership-oriented pages.

This document covers: how to run a proper validation study, what accuracy to expect from different collection methods, how many participants are needed, what metrics to use for comparison, and what biases we should anticipate.

---

## 2. Eye-Tracking Validation Methodology

### 2.1 Dedicated Hardware (Tobii, EyeLink)

The gold standard for eye-tracking validation uses infrared-based screen-mounted trackers.

- **Tobii Pro Nano / Spark:** ~0.5-1.0 degree accuracy, 60-120 Hz sampling, requires a controlled lab environment. Tobii Pro Nano has been measured at 0.96 degrees accuracy and 0.68 degrees precision in lab settings ([Tobii webcam accuracy white paper](https://connect.tobii.com/s/article/White-Paper-Webcam-eye-tracking-accuracy?language=en_US)).
- **EyeLink 1000 Plus:** Sub-degree accuracy, 1000-2000 Hz. The research gold standard but costs $20k+ and requires a chin rest.
- **Practical for us:** No. We are at a hackathon. We do not have hardware. But knowing the gold-standard numbers lets us calibrate expectations for cheaper methods.

### 2.2 Webcam-Based Eye Tracking (WebGazer.js, Chiasm, GazeRecorder)

Webcam eye tracking uses the participant's built-in camera and runs in the browser.

- **WebGazer.js:** Open-source, runs client-side in JavaScript. Accuracy ranges from 2-5 degrees depending on calibration quality, lighting, and webcam resolution ([TurkerGaze, Xu et al. 2015](https://arxiv.org/pdf/1504.06755)).
- **Chiasm:** A newer webcam tracker validated at scale. A 2026 study comparing Chiasm with WebGazer found Chiasm more robust in uncontrolled environments, though both show high dropout rates (up to 42% of participants fail to complete studies) ([Chiasm validation study](https://arxiv.org/pdf/2611.04946)).
- **Labvanced:** Commercial platform with built-in webcam eye tracking. Median accuracy of 1.4-1.8 degrees depending on calibration duration ([Labvanced docs](https://www.labvanced.com/content/technology/en/labvanced-eye-tracking/)).
- **Tobii Sticky / Tobii Nexus (webcam mode):** Tobii's own webcam solution achieves 1.64 degrees accuracy, comparable to their entry-level hardware ([Tobii white paper](https://connect.tobii.com/s/article/White-Paper-Webcam-eye-tracking-accuracy?language=en_US)).

**Key limitation:** At 2-4 degrees of visual angle, webcam tracking cannot distinguish fixations on individual UI elements that are close together (e.g., two buttons 50px apart on a 1080p screen at typical viewing distance). It is adequate for area-of-interest (AOI) analysis where regions are large (entire sections, hero images, pricing blocks) but not for fine-grained CTA-level validation.

### 2.3 Crowdsourced Platforms (Prolific, MTurk)

For remote studies, participant recruitment platforms provide diverse samples at scale:

- **Prolific:** Preferred for academic research. Pre-screened participants, demographic filtering, good data quality. Studies combining Prolific with webcam eye tracking are increasingly common. A 2025 scoping review documented growing adoption but noted that ~42% of participants in webcam studies return the study incomplete due to technical issues ([ACM 2025 review](https://dl.acm.org/doi/10.1145/3806017)).
- **Amazon Mechanical Turk (MTurk):** Larger pool, lower cost, but higher noise. The SALICON dataset was collected via MTurk ([Jiang et al. CVPR 2015](https://www.cv-foundation.org/openaccess/content_cvpr_2015/app/1A_117_ext.pdf)).
- **Labvanced + Prolific integration:** Labvanced can be directly connected to Prolific for recruitment, with built-in webcam eye tracking calibration and validation checks.

---

## 3. When Is Webcam Good Enough?

The answer depends on the granularity of the validation target.

| Analysis granularity | Webcam adequate? | Rationale |
|---|---|---|
| Page-level saliency distribution | Yes | Comparing overall heatmap shapes across large regions tolerates 2-4 degree error |
| Section-level AOI (hero, pricing, footer) | Yes | Sections span hundreds of pixels; webcam error is smaller than the AOI |
| CTA-level fixation detection | Marginal | A "Join Now" button may be 150x50px. At 2-4 degrees (~60-120px at typical distance), false positives/negatives are likely |
| Scanpath order and timing | Marginal | Webcam sampling at 30 Hz (vs 60-1000 Hz for hardware) loses microsaccades and fast fixation sequences |
| Fixation duration | No | At 30 Hz, minimum measurable fixation is ~100ms, missing short fixations entirely |

**Recommendation for our use case:** Webcam eye tracking is sufficient for validating section-level saliency predictions (which is our primary use case -- "does this section attract gaze?"). It is not sufficient for validating fine-grained CTA saliency (our `gaze_hits_cta` metric). For CTA validation, use BubbleView (Section 5) or accept that the CTA metric carries unvalidated uncertainty.

Both webcam-based and hardware-based Tobii trackers produce the same overall interpretation of results for large AOIs. Research found 79% agreement on preferred-category gaze patterns across both methods ([Utrecht University thesis, 2024](https://studenttheses.uu.nl/server/api/core/bitstreams/45908da6-f527-4d94-a071-52236f212733/content)).

---

## 4. Sample Sizes for Reliable Fixation Density Maps

The literature on sample size for stable saliency maps converges on a range:

- **15 participants:** Commonly cited as the minimum for a stable fixation density map on a single image. Comparative studies of fixation density maps used 15-21 participants and found reasonable stability ([Wooding 2002](https://www.researchgate.net/publication/233799230_A_Comparative_Study_of_Fixation_Density_Maps)).
- **30 participants:** A common a priori stopping rule in eye-tracking studies. Provides more robust inter-subject agreement and reduces noise from individual scanning strategies ([Frontiers in Psychology 2020](https://www.frontiersin.org/journals/psychology/articles/10.3389/fpsyg.2020.01877/xml)).
- **Mouse tracking requires more participants:** Research found that 90 mouse-tracking participants cannot match the accuracy of maps from 15 eye-tracking participants. Mouse data is noisier, requiring roughly 3-6x the sample size for equivalent stability ([Tavakoli et al. 2017](https://arxiv.org/pdf/1705.10546)).
- **BubbleView clicks:** Kim et al. found high correlation with eye tracking at ~20-30 click-map participants, but the data is discrete (click locations) rather than continuous (gaze paths).

**For our validation study:**
- Webcam eye tracking: target 25-30 participants per store page (accounting for ~40% dropout, recruit 45-50).
- BubbleView clicks: target 30-40 participants per page (cheaper and faster to collect, but noisier per participant).
- For 4 stores with ~3-5 key pages each, total participants needed: 100-200 for BubbleView, or 25-30 for webcam with repeated stimulus presentation.

---

## 5. Crowdsourced Attention Studies Without Hardware

### 5.1 SALICON (Saliency in Context)

SALICON is the largest crowdsourced saliency dataset: 20,000 images from MS COCO, with mouse-contingent saliency annotations collected via MTurk ([Jiang et al. 2015](https://www.cv-foundation.org/openaccess/content_cvpr_2015/app/1A_117_ext.pdf)).

**Method:** Participants view a blurred image. As they move the mouse, a small circular region around the cursor is revealed at full resolution (mouse-contingent display). Mouse positions are recorded as a proxy for gaze fixations.

**Validation findings:**
- Clicks from 10 participants explain ~90% of fixation variance.
- Saliency maps from 2 mouse-tracking observers match the quality of maps from 1 eye-tracking observer.
- Many state-of-the-art deep saliency models are pre-trained on SALICON before fine-tuning on eye-tracking datasets (MIT1003, CAT2000).

**Relevance:** SALICON's methodology validates that mouse-contingent paradigms can approximate gaze for the purpose of training and evaluating saliency models. However, SALICON uses natural scene images, not web UIs. The transfer to structured UI layouts is not guaranteed.

### 5.2 BubbleView

BubbleView is the most directly applicable methodology for our validation needs ([Kim et al. ACM TOCHI 2017](https://bubbleview.namwkim.org/)).

**How it works:**
1. The participant sees a heavily blurred version of the page (Gaussian blur, sigma ~30-50px).
2. Clicking reveals a small circular "bubble" at original resolution (radius ~30-50px).
3. Participants click to explore the image, trying to understand the content.
4. Click locations are recorded and aggregated into an importance/attention map.

**Why BubbleView over mouse tracking:**
- Discrete clicks are less noisy than continuous mouse movements.
- The blur forces participants to actively choose where to look, more closely mimicking foveal attention.
- No calibration required (unlike webcam eye tracking).
- Works on any device with a mouse or touchscreen.
- Data is cleaner and more consistent than mouse-movement approaches.

**Validation:** Kim et al. showed high correlation between BubbleView click maps and in-lab eye fixation maps across multiple image types. The correlation was strongest for information-dense images (like web pages) where there is genuine spatial selectivity in attention.

**Key considerations for our implementation:**
- Blur sigma must be tuned: too low and participants can read without clicking; too high and they cannot orient themselves.
- Time limit per stimulus matters: 10-30 seconds gives enough clicks for a stable map; longer causes fatigue.
- Bubble radius should approximate the foveal region (~2 degrees of visual angle at the viewing distance).

### 5.3 ClickMe

ClickMe is a gamified platform for collecting feature importance maps, originally designed for ImageNet object recognition ([Linsley et al. NeurIPS 2022](https://papers.nips.cc/paper_files/paper/2022/file/3d681cc4487b97c08e5aa67224dd74f2-Paper-Conference.pdf)).

**Method:** Participants click on image regions they find important for recognizing an object, "teaching" a virtual student. The resulting maps show top-down feature importance rather than bottom-up saliency.

**Relevance to us:** ClickMe captures top-down, task-driven attention ("what helps you understand this page?") rather than bottom-up saliency ("what catches your eye"). This is conceptually closer to what matters for purchase decisions but methodologically different from what Foveacast predicts. ClickMe maps could serve as a complementary validation signal for task-directed attention (see Section 7).

### 5.4 TurkEyes

TurkEyes is a web-based toolbox from MIT that wraps multiple crowdsourced attention paradigms (BubbleView, CodeCharts, ZoomMaps) into a single deployment platform ([Jiang et al. 2020](https://turkeyes.mit.edu/documents/TurkEyes.pdf)). It includes:

- Ready-made experiment templates for MTurk/Prolific.
- Built-in quality checks (attention checks, minimum click counts).
- Automated heatmap generation from click data.

TurkEyes would be the fastest path to deploying a BubbleView study on our store pages.

---

## 6. Comparing Predicted vs Actual Saliency Maps

### 6.1 Standard Evaluation Metrics

The saliency prediction community uses a canonical set of metrics, each measuring a different aspect of prediction quality. The taxonomy follows Bylinskii et al. (2018) ([Bylinskii et al. 2018](https://arxiv.org/pdf/1604.03605)).

**Location-based metrics** (evaluate at fixation points):

| Metric | What it measures | Range | Interpretation |
|---|---|---|---|
| **AUC-Judd** | Treats the saliency map as a binary classifier (fixation vs non-fixation). The area under the ROC curve | [0, 1] | 0.5 = chance. >0.85 is good. Insensitive to map calibration; only tests ranking |
| **sAUC** (Shuffled AUC) | Same as AUC-Judd but uses fixations from other images as negatives, correcting for center bias | [0, 1] | Lower than AUC-Judd. More honest for models that exploit spatial bias |
| **NSS** (Normalized Scanpath Saliency) | Mean saliency at fixation locations, after z-scoring the map | Unbounded | 0 = no better than average. >2 is strong. Sensitive to both ranking and calibration |
| **IG** (Information Gain) | Bits of information the map provides beyond a baseline (center prior or uniform) | Unbounded | Measures true informativeness. Hardest to game |

**Distribution-based metrics** (compare map shapes):

| Metric | What it measures | Range | Interpretation |
|---|---|---|---|
| **CC** (Correlation Coefficient) | Pearson correlation between predicted and ground-truth maps | [-1, 1] | Measures global spatial covariation. >0.7 is strong |
| **SIM** (Similarity) | Histogram intersection between normalized maps | [0, 1] | 1 = identical distributions. Sensitive to false alarms (predicting saliency where there is none) |
| **KLD** (KL Divergence) | Divergence between predicted and ground-truth distributions | [0, inf) | 0 = identical. Penalizes both misses and false alarms asymmetrically |

### 6.2 Which Metrics to Use

For our validation, we should report at minimum:

1. **AUC-Judd** -- the most commonly reported metric, allows comparison with benchmarks.
2. **NSS** -- sensitive to calibration, catches models that spread saliency too thinly.
3. **CC** -- captures overall spatial agreement.
4. **KLD** -- penalizes overconfident or underconfident predictions.

Reporting all six (AUC-Judd, sAUC, NSS, CC, SIM, KLD) would be thorough and is standard practice on the MIT Saliency Benchmark.

### 6.3 Practical Computation

Libraries for computing these metrics:
- **pysaliency** (Python): Implements all standard metrics with proper fixation map handling.
- **MIT Saliency Benchmark code** (MATLAB/Python): The reference implementation.
- Manual implementation is straightforward for CC and KLD but tricky for AUC-Judd (thresholding and sampling details matter).

**Input format:**
- Predicted map: our Foveacast output (240x320, normalized [0,1]).
- Ground truth: either a fixation density map (from eye tracking, smoothed with Gaussian kernel matching the tracker's accuracy) or a click density map (from BubbleView, smoothed with the bubble radius).

---

## 7. Task-Dependent Attention: The Core Validity Threat

This is the most important section of this document.

### 7.1 Free Viewing vs Task-Directed Gaze

Foveacast (like most saliency models) predicts **free-viewing saliency**: where people look when passively viewing a stimulus with no specific goal. But our users have **purchase intent**. They are looking for pricing, features, trust signals, and CTAs. This is task-directed viewing.

The difference is substantial and well-documented:

- **Free viewing** is driven by bottom-up features: contrast, color, edges, faces, text. The viewer explores the stimulus without a goal. Fixation patterns are more dispersed and correlate with low-level visual features ([Zheng et al. ECCV 2018](https://openaccess.thecvf.com/content_ECCV_2018/papers/Quanlong_Zheng_Task-driven_Webpage_Saliency_ECCV_2018_paper.pdf)).
- **Task-directed viewing** is driven by top-down goals: the viewer searches for task-relevant information. Fixation patterns are more concentrated, spatially localized, and guided by semantic understanding rather than visual salience ([PMC 2025](https://pmc.ncbi.nlm.nih.gov/articles/PMC13577346/)).
- On web pages specifically, Zheng et al. (2018) showed that task-driven saliency maps differ significantly from free-viewing maps. Their model uses a task-specific branch that estimates global attention shift from semantic page components.

### 7.2 Implications for Our Pipeline

Our current approach assumes that Foveacast's free-viewing predictions are a reasonable proxy for purchase-intent viewing. This assumption is **partially valid but systematically biased**:

- **What free-viewing saliency gets right:** First impressions. At 1 second, bottom-up features dominate even for task-directed viewers. The 1s model's predictions are likely the most valid.
- **Where it breaks down:** At 3s and 7s, task-directed viewers have already oriented to their goal. A buyer looking for pricing will fixate on the pricing block regardless of its visual salience. The 3s and 7s models will overestimate saliency on visually prominent but task-irrelevant elements (hero images, decorative graphics) and underestimate saliency on task-relevant but visually modest elements (pricing text, feature lists).
- **CTA saliency is affected:** A visually subtle CTA may have low predicted saliency but high actual fixation density from task-directed viewers who are actively looking for the action button.

### 7.3 What This Means for Validation

A validation study must test both conditions:

1. **Free-viewing condition:** Show the page for N seconds, ask participants to "look at this page." Compare with Foveacast. This validates the model on its training distribution.
2. **Task-directed condition:** Show the same page but give a task: "Find the cheapest plan" or "Decide if you would subscribe." Compare with Foveacast. This measures the gap between what the model predicts and what task-directed users actually do.

The delta between conditions is itself a valuable metric: it tells us how much of the page's attention landscape is task-dependent (and therefore not captured by our current model).

### 7.4 Mitigation Options

- **Short-term (hackathon):** Acknowledge the limitation. Report both conditions. The 1s model is the most defensible for appeal scoring.
- **Medium-term:** Fine-tune Foveacast on task-directed eye-tracking data for e-commerce pages. The TDSal model ([Aydemir et al. 2026](https://arxiv.org/html/2607.09827v1)) demonstrates task-conditioned saliency prediction.
- **Long-term:** Collect our own task-directed saliency data on Whop store layouts via BubbleView or webcam studies, with explicit purchase-intent tasks.

---

## 8. Mobile vs Desktop Gaze Patterns

Our pipeline currently runs on desktop-resolution screenshots. Mobile traffic on Whop stores may account for a significant fraction of visitors.

### 8.1 Key Differences

Research from UEyes and other studies documents systematic differences ([Jiang et al. CHI 2023](https://dl.acm.org/doi/10.1145/3544548.3581096)):

- **Mobile:** More center-focused gaze, less horizontal eye movement, more linear (vertical) scanning. Fixation distributions are more constrained by the narrow viewport.
- **Desktop:** Broader horizontal scanning, F-pattern and Z-pattern reading, more peripheral exploration.
- **Correlation:** Desktop and mobile gaze heatmaps on the same content are correlated at the pixel level (r ~0.74) and object level (r ~0.90), but mobile maps are more spatially concentrated ([UEyes paper](https://dl.acm.org/doi/fullHtml/10.1145/3544548.3581096)).
- **Reading patterns:** Deep reading on smartphones produces shorter fixation durations and more regressions compared to desktop ([Mao et al. CHI 2023](https://dl.acm.org/doi/fullHtml/10.1145/3544548.3581174)).

### 8.2 Implications

- Foveacast was trained on UEyes which includes both desktop and mobile UI types, so it has some exposure to mobile patterns.
- However, the same Whop page renders differently on mobile (responsive layout). Running Foveacast on a desktop screenshot does not predict mobile gaze patterns, because the layout itself changes.
- **Recommendation:** Capture and score both mobile and desktop renders separately. This is a Phase 1 capture concern (run String at both viewport widths), not a model concern.

---

## 9. Temporal Validation: Do 1s/3s/7s Predictions Match Reality?

### 9.1 The Temporal Accumulation Model

Foveacast produces separate saliency maps for 1s, 3s, and 7s viewing durations, trained on UEyes temporal fixation data at those windows. The assumption is that saliency at 1s captures the initial "pop-out" (bottom-up), while 3s and 7s capture increasingly deliberate (top-down) scanning.

TempSAL (Aydemir et al. CVPR 2023) validated this temporal structure on natural images, showing that fixation accumulation patterns differ qualitatively across time windows: early fixations cluster on high-contrast regions while later fixations spread to semantically informative areas ([TempSAL, CVPR 2023](https://openaccess.thecvf.com/content/CVPR2023/papers/Aydemir_TempSAL_-_Uncovering_Temporal_Information_for_Deep_Saliency_Prediction_CVPR_2023_paper.pdf)).

### 9.2 Validation Approach

To validate our temporal predictions:

1. Collect eye-tracking data with known stimulus onset times.
2. Bin fixations into 0-1s, 0-3s, and 0-7s cumulative windows.
3. Compute fixation density maps for each window.
4. Compare against Foveacast's 1s, 3s, and 7s outputs using the metrics from Section 6.

**Expected findings:**
- 1s: Highest agreement (bottom-up saliency is most consistent across individuals and most model-predictable).
- 3s: Moderate agreement (individual differences in scanning strategy begin to diverge).
- 7s: Lowest agreement, especially for task-directed viewers (top-down goals dominate, individual scanning strategies fully diverge).

### 9.3 Practical Issue

Webcam eye tracking at 30 Hz gives only ~30 data points in the first second. This is sparse for constructing a reliable 1s fixation density map from a single participant. With 25 participants, we get ~750 pooled data points in the 0-1s window, which is marginal. BubbleView does not naturally produce temporal data (clicks are not time-locked to stimulus onset in the same way). For temporal validation specifically, webcam eye tracking is preferred over BubbleView.

---

## 10. UEyes Dataset Bias and Generalization Concerns

### 10.1 Known Properties of UEyes

UEyes contains 1,980 UI screenshots across four categories: webpages (495), desktop UIs (495), mobile UIs (495), and posters (495). Data was collected from 62 participants using high-fidelity in-lab eye tracking ([Jiang et al. CHI 2023](https://dl.acm.org/doi/10.1145/3544548.3581096)).

Key biases documented in the paper itself:

- **Top-left bias:** Instead of the center bias typical in natural images, UIs show strong top-left gaze bias (consistent with left-to-right reading and typical header/logo placement).
- **Text dominance:** Text regions attract disproportionate fixation density across all UI types.
- **Image attention:** Images capture early attention (1s) but their share decreases over time as text reading takes over.
- **Demographic:** 62 participants from a single (presumably Western, university) demographic pool. Viewing patterns of this group may not generalize to all user populations.

### 10.2 Generalization Risk to Whop Stores

Whop store pages have characteristics that may fall outside UEyes' training distribution:

- **Membership/subscription UI patterns:** Pricing grids with toggle switches (monthly/annual), feature comparison tables, and trust badges. These specific patterns may be underrepresented.
- **Creator-made pages:** Whop stores are designed by individuals with varying design skill, not professional teams. Visual quality, layout consistency, and typography may be more variable than the UEyes corpus.
- **Dynamic/interactive elements:** Video embeds, animated testimonials, countdown timers. UEyes uses static screenshots.
- **Cultural diversity:** If Whop's global audience includes non-Western users, the top-left reading bias may not apply.

### 10.3 How to Measure the Generalization Gap

1. Run BubbleView on 4-6 representative Whop store pages.
2. Compare BubbleView click maps against Foveacast predictions using the metrics from Section 6.
3. If CC > 0.6 and AUC-Judd > 0.80, the model generalizes adequately for section-level analysis.
4. If performance drops substantially, consider:
   - Fine-tuning MSI-Net on a small set of Whop-specific BubbleView data (even 50-100 annotated pages could help).
   - Using BubbleView data directly as the saliency ground truth for scoring, bypassing the model.

---

## 11. Recommended Validation Plan

### Study 1: BubbleView on Our 4 Target Stores (Low Cost, Fast)

**Goal:** Validate Foveacast predictions against human attention on our actual target pages.

| Parameter | Value |
|---|---|
| **Platform** | TurkEyes or custom implementation + Prolific |
| **Stimuli** | 4 stores x 3-5 key pages = 12-20 pages |
| **Participants** | 30-40 per page (recruit 50 accounting for dropouts) |
| **Conditions** | (a) Free viewing: "Explore this page" (b) Task-directed: "You want to buy the cheapest plan" |
| **Duration per trial** | 20 seconds (collect click timestamps) |
| **Total cost** | ~$200-400 at Prolific rates ($8-10/hr, ~5 min per participant) |
| **Analysis** | Click density maps vs Foveacast: AUC-Judd, NSS, CC, KLD per page |

**Deliverables:**
- Per-page validation scores for Foveacast.
- Free-viewing vs task-directed delta (the "intent gap").
- Go/no-go decision on whether Foveacast is accurate enough for our scoring pipeline.

### Study 2: Webcam Eye Tracking with Prolific (Medium Cost, Richer Data)

**Goal:** Collect real fixation data with temporal resolution for temporal validation (1s/3s/7s).

| Parameter | Value |
|---|---|
| **Platform** | Labvanced + Prolific (or WebGazer.js custom + Prolific) |
| **Stimuli** | Same 12-20 pages as Study 1 |
| **Participants** | 25-30 (recruit 50 for ~40-50% dropout) |
| **Calibration** | 9-point calibration, discard participants with >3 degree error |
| **Conditions** | Free viewing (3s and 7s exposure) + task-directed (7s with task prompt) |
| **Total cost** | ~$300-500 (longer per-participant time, ~10-15 min) |
| **Analysis** | Fixation density maps at 1s/3s/7s windows vs Foveacast |

**Deliverables:**
- Temporal validation of Foveacast's 1s, 3s, 7s predictions.
- Scanpath data (order of fixations, not just density).
- CTA fixation probability (ground truth for `gaze_hits_cta`).

### Study 3 (Future): Task-Directed Saliency Fine-Tuning

**Goal:** Adapt the model to purchase-intent viewing patterns.

| Parameter | Value |
|---|---|
| **Data source** | Combined BubbleView + webcam data from Studies 1-2 (task-directed condition) |
| **Method** | Fine-tune MSI-Net on task-directed fixation maps from Whop pages |
| **Feasibility** | Requires ~100+ annotated pages with task-directed attention data. Studies 1-2 provide 12-20; would need more. |
| **Alternative** | Use TDSal-style task conditioning: append task embedding to the saliency model input |

This study is out of scope for the hackathon but defines the roadmap for making the saliency pipeline truly valid for purchase-intent analysis.

---

## 12. Summary of Key Risks and Mitigations

| Risk | Severity | Mitigation |
|---|---|---|
| Foveacast predicts free-viewing saliency but users have purchase intent | **High** | Validate both conditions; acknowledge limit; use 1s model (most defensible) for appeal |
| UEyes may not cover Whop store layouts | **Medium** | BubbleView study on our actual pages (Study 1) |
| Webcam eye tracking too coarse for CTA validation | **Medium** | Use BubbleView for spatial validation; webcam for temporal only |
| Temporal predictions (3s, 7s) less valid than 1s | **Medium** | Validate with temporal webcam data (Study 2); weight 1s scores higher |
| Mobile gaze differs from desktop | **Low** | Capture both viewports; score separately |
| Sample size insufficient for stable maps | **Low** | Target 30+ participants per page; use multiple metrics |
| Click-based proxies (BubbleView) are noisier than eye tracking | **Low** | Accept higher participant count; cross-validate with webcam study |

---

## References

1. Kim, N.W., et al. (2017). "BubbleView: An Interface for Crowdsourcing Image Importance Maps and Tracking Visual Attention." ACM TOCHI. [Link](https://bubbleview.namwkim.org/)
2. Jiang, M., et al. (2015). "SALICON: Saliency in Context." CVPR. [PDF](https://www.cv-foundation.org/openaccess/content_cvpr_2015/app/1A_117_ext.pdf)
3. Jiang, Y., et al. (2023). "UEyes: Understanding Visual Saliency across User Interface Types." CHI 2023. [Link](https://dl.acm.org/doi/10.1145/3544548.3581096)
4. Bylinskii, Z., et al. (2018). "What do different evaluation metrics tell us about saliency models?" [PDF](https://arxiv.org/pdf/1604.03605)
5. Zheng, Q., et al. (2018). "Task-driven Webpage Saliency." ECCV 2018. [PDF](https://openaccess.thecvf.com/content_ECCV_2018/papers/Quanlong_Zheng_Task-driven_Webpage_Saliency_ECCV_2018_paper.pdf)
6. Aydemir, B., et al. (2023). "TempSAL: Uncovering Temporal Information for Deep Saliency Prediction." CVPR 2023. [PDF](https://openaccess.thecvf.com/content/CVPR2023/papers/Aydemir_TempSAL_-_Uncovering_Temporal_Information_for_Deep_Saliency_Prediction_CVPR_2023_paper.pdf)
7. Linsley, D., et al. (2022). "Harmonizing the object recognition strategies of deep neural networks with humans." NeurIPS. [PDF](https://papers.nips.cc/paper_files/paper/2022/file/3d681cc4487b97c08e5aa67224dd74f2-Paper-Conference.pdf)
8. Jiang, M., et al. (2020). "TurkEyes: A Web-Based Toolbox for Crowdsourcing Attention Data." [PDF](https://turkeyes.mit.edu/documents/TurkEyes.pdf)
9. Tavakoli, H.R., et al. (2017). "Saliency Revisited: Analysis of Mouse Movements versus Fixations." [PDF](https://arxiv.org/pdf/1705.10546)
10. Tobii. "White Paper: Webcam eye tracking accuracy." [Link](https://connect.tobii.com/s/article/White-Paper-Webcam-eye-tracking-accuracy?language=en_US)
11. Xu, P., et al. (2015). "TurkerGaze: Crowdsourcing Saliency with Webcam based Eye Tracking." [PDF](https://arxiv.org/pdf/1504.06755)
12. Mao, Y., et al. (2023). "Characteristics of Deep and Skim Reading on Smartphones vs. Desktop." CHI 2023. [Link](https://dl.acm.org/doi/fullHtml/10.1145/3544548.3581174)
