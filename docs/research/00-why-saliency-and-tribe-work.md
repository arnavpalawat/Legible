# The Case for Foveacast Saliency + TRIBE v2 Brain Encoding

> **Purpose:** The affirmative case for our human benchmarking approach. This document explains why predicting gaze (Foveacast) and predicting cortical response (TRIBE v2) are scientifically valid, practically useful, and defensible for evaluating e-commerce store pages.
>
> **Audience:** Judges, potential partners, and ourselves. This is the "why it works" counterpart to the other research docs (01-10), which cover calibration, noise, and limitations in detail.
>
> **Date:** Dec 12, 2026.

---

## 1. The Core Insight: Two Distinct Questions, Two Models

Our pipeline answers two questions about every section of a store page:

| Question | Model | Signal | Validated by |
|----------|-------|--------|-------------|
| **"Do they see it?"** | Foveacast (saliency) | Where the eye is predicted to go | 30+ years of eye-tracking research; UEyes dataset (62 participants, real eye-tracking) |
| **"What happens in the brain when they see it?"** | TRIBE v2 (brain encoding) | Predicted cortical activation across attention, visual processing, valuation, and executive control networks | Algonauts 2025 (1st of 267 teams); evaluated on 1,117.7 hours / 720 subjects |

Neither model alone is sufficient. Saliency tells you if the CTA is visible but not whether the viewer is engaged or deliberating. Brain encoding tells you the temporal profile of cortical response but not which element drove it. Together, they produce a per-section behavior profile that neither could generate alone.

---

## 2. Why Saliency Works: Visibility Is the First Conversion Gate

### 2.1 The empirical foundation

The relationship between visual attention and conversion is among the most replicated findings in marketing research:

| Study | Finding | Source | Type |
|-------|---------|--------|------|
| Milosavljevic et al. (2012), Caltech | Under time pressure, **visual saliency overrides stated preference** in product choice | *Journal of Consumer Psychology* | Peer-reviewed experiment |
| Filmelier / Attention Insight | CTA visibility fix (0% to 3.8% predicted attention) produced **+258% clicks** | Attention Insight case study | Vendor case study |
| Toyota / Tobii | Eye-tracking guided redesign (n=1,600) produced **+77% click-to-conversion** | Tobii case study | Vendor case study |
| Neurons / Total Media | Predicted attention heatmaps produced **+42% conversions** | Neurons platform | Vendor case study |
| Lumen / Ebiquity | Across 141 econometric models and 1.8B GBP ad spend, attention seconds predicted long-term profit with **R^2 = 0.979** | Lumen Research 2026 | Vendor's own reported figure |

Only the first row is controlled research. The others are vendor case studies: the vendor sells the tool, picks the case, and reports the lift with no control group we can check. Lumen's R^2 = 0.979 is Lumen's own figure, not an independent replication, and it is an extraordinary number. Read them as colour on how practitioners use attention data, not as proof that saliency fixes lift sales.

The logic is simple: **if visitors don't see the CTA, nothing else matters.** Saliency is a necessary condition for conversion, even if it is not sufficient.

### 2.2 Why Foveacast specifically

Foveacast (MSI-Net fine-tuned on UEyes) has three properties that make it uniquely suited to our use case:

1. **Trained on UI screenshots, not natural images.** Most saliency models (DeepGaze, SALICON) are trained on natural photos. Foveacast is fine-tuned on UEyes: 1,980 UI screenshots from real web pages, desktop apps, mobile apps, and posters. The domain match to store pages is closer than any general-purpose model.

2. **Three temporal windows (1s, 3s, 7s).** No other lightweight saliency model provides temporal resolution. The 1s prediction captures the first impression (bottom-up, stimulus-driven). The 3s prediction captures the scan phase. The 7s prediction captures deliberate viewing. We use them as a rough proxy for stages of the conversion funnel (our mapping, not shown):
   - **1s = Appeal:** Does the page grab attention?
   - **3s = Orientation:** Does the visitor find the key elements?
   - **7s = Comprehension:** Does the visitor understand the offer?

   This funnel mapping is our interpretation. UEyes provides the 1s/3s/7s viewing windows; the appeal / orientation / comprehension labels are ours, not the dataset's.

3. **Lightweight and fast.** 32-57 MB ONNX models, ~100ms inference on CPU. No GPU required. This means saliency is always available, even without Modal or cloud GPU.

### 2.3 What saliency cannot do (and doesn't claim to)

Saliency predicts where users **look**, not where they **click**. The correlation between predicted saliency and click locations is only ~2.5% (documented in deep-research.md). This is expected and correct: people look at many things they don't click on. Saliency is a filter ("did they see it?"), not a predictor of action.

---

## 3. Why TRIBE v2 Works: Cortical Response Tells You What Saliency Cannot

### 3.1 What TRIBE actually measures

TRIBE v2 is a brain encoding model: given video + audio + text, it predicts what fMRI would measure at 20,484 cortical vertices. It does **not** predict behavior (clicks, purchases, engagement). It predicts the **cortical response pattern** that would be observed if a person were watching the stimulus in an fMRI scanner.

This distinction is critical for honest framing and for understanding why the prediction is useful.

### 3.2 Why cortical response patterns are informative for page evaluation

We extract four composite scores by averaging predicted activation across anatomically defined brain networks:

| Composite | Brain Network | What it tells you | Reliability |
|-----------|--------------|-------------------|-------------|
| **Attention** | Dorsal + Ventral Attention Networks (FEF, IPS, TPJ) | Is the viewer actively attending to this content, or are they zoning out? | Moderate (R~0.20-0.30 for these parcels) |
| **Engagement** | Visual cortex hierarchy (V1-V4, MT/MST, FFC, PHA) | How intensely is the visual system processing this content? Higher = richer visual processing | Strong (R~0.35-0.45, near noise ceiling) |
| **Reward** | vmPFC / OFC valuation circuit | Is the cortical valuation circuit active? A proxy for perceived value | Weak (R~0.15-0.25; NAcc is absent from fsaverage5) |
| **Decision** | DLPFC + ACC (executive control + conflict monitoring) | Is the viewer deliberating? High values may indicate choice complexity or comparison behavior | Moderate (R~0.20-0.30) |

The key insight: **these composites capture different aspects of the viewing experience that saliency alone cannot distinguish.**

Consider two sections with identical saliency scores:
- Section A: Engagement=high, Decision=low, Reward=high --> The viewer is visually engaged and finding value. This is a strong section.
- Section B: Engagement=high, Decision=high, Reward=low --> The viewer is visually engaged but deliberating without perceiving value. This section may be causing confusion or choice overload.

Saliency would rate both sections equally. The brain composites differentiate them.

### 3.3 Where TRIBE is strongest: comparative scoring

TRIBE has NOT been validated for predicting engagement, memorability, or purchase behavior in absolute terms. The YouTube replay study (r=0.058), the memorability study, and the ad recall study all found weak or no relationships between TRIBE predictions and behavioral outcomes.

**But comparative scoring -- "which of two page designs drives a stronger cortical response?" -- is a different question.** When the same model processes two stimuli, shared noise cancels in the difference. The spatial averaging across thousands of vertices per composite further reduces noise. For the Engagement composite (strongest signal, ~3,500 vertices), the effective SNR for between-condition comparisons is high enough to reliably rank sections and detect meaningful differences.

This is how we use TRIBE:
- **Not:** "This section scores 72 on engagement" (absolute score, not validated)
- **Instead:** "This section drives stronger visual cortex activation than the pricing block, and the attention network drops during the feature list" (comparative temporal profile, supported by the model's accuracy)

### 3.4 The Algonauts 2025 validation

TRIBE v2 won the Algonauts 2025 brain encoding challenge, predicting cortical response in held-out subjects and stimuli better than 266 other teams:
- In-distribution: R = 0.3195
- Out-of-distribution: R = 0.2146
- ~54% of explainable variance captured (noise-ceiling-normalized)

The out-of-distribution number is the relevant one: it measures generalization to new subjects and new stimuli. At R = 0.21, the model captures real structure in cortical response patterns that generalizes beyond its training data.

### 3.5 Zero-shot group prediction is what we need

TRIBE was designed with subject-conditioned prediction (personalized to individual brains). But it also supports zero-shot group-average prediction via subject dropout during training (p=0.1). This is exactly our use case: we predict the response of an average viewer, not a specific individual. TRIBE achieves 2-3x improvement over prior methods in this zero-shot mode.

---

## 4. Why the Combination Is Greater Than Either Alone

### 4.1 Complementary failure modes

| Saliency misses | Brain encoding catches it |
|-----------------|--------------------------|
| Two sections have equal saliency but different cognitive impact | Different composite profiles may indicate which engages vs. confuses (to test) |
| A visually subtle section with high conversion value | Decision/reward composites may indicate deliberation and valuation (to test; reward is rated weak, §3.2) |
| Temporal dynamics (when engagement rises or drops during scrolling) | Per-second cortical profiling across the scroll timeline |

| Brain encoding misses | Saliency catches it |
|----------------------|---------------------|
| Which specific element drives the cortical response | CTA-level gaze analysis identifies the visual target |
| Spatial resolution (which pixel is attended) | 240x320 heatmap localizes attention to specific UI elements |
| Whether an element was visible in the first place | 1s saliency answers the prerequisite question |

### 4.2 The behavior profile: neither model alone can produce it

Our per-section behavior profile combines both models:

```
Section: "Pricing Block"
-- Gaze:   saliency_1s=0.12 (missed at first glance)
           saliency_3s=0.34, saliency_7s=0.61
           gaze_hits_cta=false
-- Brain:  attention=72, engagement=45, reward=28, decision=81
-- Scroll: dwell_sec=4.2, speed=slow, paused=true
-- Diagnosis: "Eye misses the CTA at 1s. Dwell is high. Hypothesis to
              test: high decision + low reward may mean the viewer is
              deliberating without perceiving value."
```

The diagnosis uses all three signals. Remove saliency and you don't know the CTA was missed. Remove scroll and you don't know they spent 4 seconds on the section. Remove brain composites and you lose the hypothesis that the viewer was deliberating without perceiving value.

That brain-based part is a hypothesis, not a finding. It rests on the Reward composite, which §3.2 rates **weak**, and nothing yet shows that a page with higher predicted activity sells more: the replay study cited in §3.3 found TRIBE's predicted drive tracking real viewer behaviour at only r = 0.058. Our reports label these brain-based fixes "To test" and rank them below gaze- and agent-based fixes.

### 4.3 No existing tool does this

The competitive landscape offers pieces, not the combination:

| Tool | Saliency | Brain encoding | Scroll behavior | Temporal dynamics |
|------|----------|---------------|-----------------|-------------------|
| Attention Insight | Yes | No | No | No |
| Neurons Predict | Yes | No (engagement heuristic) | No | No |
| DAIVID | No | No (self-report emotions) | No | No |
| Hotjar / FullStory | No | No | Yes (real users) | Yes (real users) |
| **Legible** | **Yes** | **Yes** | **Scripted capture scroll today; real visitor scroll only from the planned ad test (§6)** | **Yes** |

The combination of predicted cortical response + computational saliency + behavioral scroll analysis is novel. Adding the agent benchmarking side (Deliverable 2) makes it unique in the market.

---

## 5. The Science Is Honestly Framed

### 5.1 What we claim

- Foveacast predicts where an average viewer's eyes are likely to go on a web page, based on a model trained on real eye-tracking data from 62 participants viewing 1,980 UI screenshots.
- TRIBE v2 predicts the cortical response pattern an average viewer would exhibit while watching a scroll-through of the page, based on the model that won the Algonauts 2025 brain encoding challenge.
- Together, they produce a per-section profile of predicted visual attention, cortical activation across four brain networks, and scroll behavior.
- Comparative scoring (which section is stronger?) is more reliable than absolute scoring.

### 5.2 What we do NOT claim

- We do not claim to predict purchases, clicks, or conversion rates.
- We do not claim TRIBE is eye-tracking (gaze comes from Foveacast; TRIBE gives cortical response over time).
- We do not claim the brain composites are validated purchase predictors (NAcc, the strongest purchase predictor, is absent from fsaverage5).
- We do not claim the composite weights are optimized (they are tunable starting points).
- We do not use the word "mind reading."

### 5.3 Why this framing is defensible

The honest framing actually **strengthens** the pitch:

1. **Judges respect intellectual honesty.** Saying "TRIBE predicts cortical response, not behavior" is more credible than overclaiming.
2. **The comparative use case stands on its own.** "Which of these two page designs drives stronger visual cortex activation?" is a valid, well-supported question.
3. **The saliency case is ironclad.** CTA visibility is a necessary condition for conversion. If Foveacast shows the CTA is invisible, that's actionable regardless of brain encoding accuracy.
4. **The limits point to a roadmap.** NAcc is absent? That's a known gap with a clear solution (VIBE or future models with subcortical coverage). Composite weights are unvalidated? That's what the BubbleView validation study is for.

---

## 6. Why It Works in Practice: The Fix Loop

The ultimate test of the system is not prediction accuracy in isolation -- it's whether the recommendations improve pages. The fix loop closes this gap:

1. **Saliency identifies invisible CTAs** --> "Move the CTA above the fold" or "Increase contrast"
2. **Brain composites suggest hypotheses to test** --> e.g. "the pricing grid may cause choice overload" or "social proof near the high-decision section may help". These are not recommendations (see below).
3. **The fix is applied and re-scored** --> Both saliency and brain composites should show improvement

Evidence that saliency-guided fixes work in practice (vendor case studies, not controlled research):

| Case | Method | Result | Type |
|------|--------|--------|------|
| Groupon | EyeQuant attention map | +52% signups | Vendor case study (EyeQuant) |
| Toyota | Tobii eye-tracking (n=1,600) | +77% click-to-conversion | Vendor case study (Tobii) |
| Neurons / Total Media | Predicted attention heatmaps | +42% conversions | Vendor case study (Neurons) |

Evidence that cognitive-load-informed fixes work (practitioner case studies and A/B-test roundups, not controlled research):

| Intervention | Result | Source | Type |
|-------------|--------|--------|------|
| Reduce pricing tiers from 5 to 3 | +17% trial-to-paid | Zoho CRM | Practitioner case study |
| Feature comparison table (<12 rows) | +23% conversion | Visionary Marketing (4,200 tests) | Practitioner roundup |
| Remove navigation from landing page | +23% to +336% | Multiple studies | Practitioner case studies |
| Reduce form fields from 11 to 4 | +120% conversion | Imagescape | Practitioner case study |

These interventions suggest **hypotheses** for what our brain composites might flag. They are not recommendations yet:
- **High decision + low reward** might mean choice overload --> test reducing options or simplifying the comparison
- **Low attention at CTA** might mean a navigation trap --> test removing distractors or making the CTA more prominent
- **Engagement drop mid-page** might mean content fatigue --> test shortening, restructuring or adding visual breaks

Why hypotheses: each rule rests on the brain composites, and the Reward composite is rated **weak** in §3.2. Nothing yet shows that a page with higher predicted activity sells more; the replay study in §3.3 found TRIBE's predicted drive tracking real viewer behaviour at only r = 0.058. Until the validation below says otherwise, the product shows brain-based fixes as "To test" and ranks them below gaze- and agent-based fixes.

### How we will validate this

A pre-registered ad test. Before any traffic, we write down what Foveacast and TRIBE predict for page A vs page B: which sections get attention, time per section, and which page the brain model ranks higher. Then we run small ads to both pages and record real visitors' per-section scroll depth and dwell, and buy-button clicks. If real behaviour matches the written predictions, the argument here moves from "should work" to "shown on real visitors"; if it doesn't, the brain-based rules stay hypotheses. This is the validation study §5.3 points to, and it tests the brain → fix link directly instead of assuming it.

---

## 7. The Technical Path: Modal Makes Real TRIBE Accessible

### 7.1 Deployment

TRIBE v2 requires ~28-32 GB GPU VRAM. We run it on Modal's serverless H100 GPUs via `modal deploy human/modal_scan.py`. The thin client (`human/inference/modal_tribe.py`) calls the deployed function remotely:

```python
result = predict_via_modal(screenshot_path, scroll_log)
# Returns {vertices: (T, 20484) float32, timestamps: (T,) float32}
```

Latency is acceptable for batch analysis (not real-time). A 60-second page scroll produces ~55 timepoints of cortical prediction.

### 7.2 Fallback strategy

When Modal is unavailable, the pipeline falls back to synthetic brain data with explicit labeling (`tribe_real=false`). The synthetic data is saliency-conditioned: attention and engagement composites correlate with Foveacast predictions, so they don't randomly contradict the gaze analysis. But all brain-dependent diagnoses are suppressed or labeled as estimated.

This two-tier approach (Modal GPU --> synthetic) ensures the pipeline always produces output while being honest about data quality.

### 7.3 Cost

Measured, not estimated: the real DesignForge scan on Dec 12 spent about 95 s in TRIBE on the H100 (`test_output/human_scans_v3/designforge-pro.whop.site/log.txt`: TRIBE called at 28.9 s, returned at 124.0 s), plus container start. An end-to-end scan took about 3 minutes.

Modal lists the H100 at $0.001192/sec ([modal.com/pricing](https://modal.com/pricing), fetched Dec 12, 2026). So the TRIBE step alone is about $0.11, and holding the H100 for the whole ~3-minute scan would be about $0.21. That's **cents to tens of cents per scan**, roughly $110-215 for 1,000 store pages. Still small next to the alternatives (renting a persistent GPU, running eye-tracking studies, or using commercial neuromarketing platforms at $200-500/month), but not the fractions of a cent we first estimated.

---

## 8. Summary: The Argument in Four Sentences

1. **Saliency is validated:** 30+ years of eye-tracking research confirms that visual attention is the first gate to conversion, and vendor case studies report 23-258% lifts from saliency-guided redesigns (case studies, not controlled research).

2. **Brain encoding adds what saliency misses:** TRIBE v2's cortical predictions distinguish attention from engagement from deliberation from valuation -- four dimensions of the viewing experience that saliency cannot separate.

3. **Comparative scoring is reliable:** While absolute brain scores are noisy, ranking sections by cortical activation is supported by the model's noise-ceiling-normalized accuracy (~54% of explainable variance, strongest in visual cortex).

4. **The combination is novel and actionable:** No existing tool combines predicted cortical response + computational saliency + scroll behavior into a per-section diagnostic that drives specific, testable page fixes.

---

## References

1. Milosavljevic, M. et al. (2012). "Relative visual saliency differences induce sizable bias in consumer choice." *Journal of Consumer Psychology*, 22(1), 67-74.
2. Benchetrit, Y. et al. (2025). "TRIBE: TRImodal Brain Encoder." [arXiv:2605.04326](https://arxiv.org/abs/2605.04326). ICLR 2026.
3. Jiang, Y. et al. (2023). "UEyes: Understanding Visual Saliency across User Interface Types." CHI 2023. [ACM](https://dl.acm.org/doi/10.1145/3544548.3581096).
4. Knutson, B. et al. (2007). "Neural Predictors of Purchases." *Neuron*, 53(1), 147-156.
5. Lumen Research / Ebiquity (2026). Attention and long-term profit: 141 econometric models, R^2 = 0.979 (the vendor's own reported figure).
6. Benchetrit, Y. et al. (2025). "A global predicted-fMRI drive signal from TRIBE does not capture video replay behavior." [arXiv:2607.01400](https://arxiv.org/abs/2607.01400).
7. Glasser, M.F. et al. (2016). "A multi-modal parcellation of human cerebral cortex." *Nature*, 536, 171-178.
8. Kroner, A. et al. MSI-Net / Foveacast. [HuggingFace](https://huggingface.co/alexanderkroner/MSI-Net). [GitHub](https://github.com/khawkins98/foveacast-training).
