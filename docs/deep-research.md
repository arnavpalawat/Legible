# Deep Research

This file contains the full deep research findings from 18 research agents. Moved here from README.md to keep the README focused on what's built and how to use it.

---

## TRIBE v2 & User Behavior Prediction

> **Status:** 10/10 agents completed.

### 1. TRIBE v2 Architecture

- **Paper:** [arXiv 2605.04326](https://arxiv.org/abs/2605.04326) · **Code:** [github.com/facebookresearch/tribev2](https://github.com/facebookresearch/tribev2) · **Weights:** [huggingface.co/facebook/tribev2](https://huggingface.co/facebook/tribev2)
- **Pipeline:** 3 frozen encoders (LLaMA 3.2-3B, V-JEPA2-Giant, Wav2Vec-BERT 2.0) → compress each to 384-d → concatenate to 1,152-d → 8-layer Transformer (100s context window) → subject-conditioned linear projection
- **Output:** T × 20,484 cortical vertices (fsaverage5) + 8,802 subcortical voxels (~29,286 total targets per timestep)
- **Temporal:** Input at 2 Hz, output decimated to 1 Hz (matching fMRI TR), with 5s hemodynamic delay offset
- **Zero-shot:** Subject dropout (p=0.1) enables group-average prediction for unseen subjects — 2-3x improvement over prior zero-shot methods
- **Training:** 451.6 hours fMRI from 25 subjects (CNeuroMod, BoldMoments, Lebel2023); evaluated on 1,117.7 hours / 720 subjects
- **Won** Algonauts 2025 brain-encoding challenge (1st of 267 teams)
- **Related:** Meta's Universal Brain Model (Dec 2026) handles EEG/MEG/fMRI/fNIRS jointly — worth investigating

### 2. TRIBE v2 Prediction Accuracy & Validation

**Performance:**
- Pearson R = 0.2–0.4 depending on brain region; ~54% of explainable variance (noise-ceiling-normalized)
- Best regions: visual cortex (R≈0.40), FFA (R=0.45 for faces), PPA (R=0.50 for places), auditory cortex (R≈0.34), language network (near noise ceiling)
- Worst regions: subcortical (hippocampus, amygdala) R≈0.1
- Algonauts 2025: in-distribution R=0.3195, out-of-distribution R=0.2146

**Independent audits — critical for honest framing:**

| Audit | Finding | Source |
|-------|---------|--------|
| YouTube replay heatmaps | **No relationship** (r=0.058) between TRIBE predictions and what people replay | [arXiv 2607.01400](https://arxiv.org/abs/2607.01400) |
| Video memorability | TRIBE is **not** a domain-general prior for engagement/memorability | [arXiv 2607.16292](https://arxiv.org/abs/2607.16292) |
| Topographic organization | No retinotopic or tonotopic maps recovered; eccentricity confounded by image statistics | [arXiv 2611.18105](https://arxiv.org/abs/2611.18105) |
| Conceptual replication | Matched 11/14 cortical clusters in classic fMRI visualization study | [arXiv 2609.15685](https://arxiv.org/abs/2609.15685) |

**Key limitation:** Nucleus accumbens (the validated neuroforecasting region for purchase decisions) is **structurally absent** from fsaverage5. TRIBE predicts brain responses, not behavior.

### 3. UI Saliency Models for Web Pages

**Recommended: Foveacast (MSI-Net fine-tuned on UEyes)**
- 32–57 MB (FP16/INT8), runs in-browser via ONNX or server-side
- Trained on UEyes: 1,980 UI screenshots, 62 participants, real eye-tracking
- **3 temporal models:** 1s (first glance), 3s (scan), 7s (full viewing) — uniquely useful for conversion analysis
- Code: [github.com/khawkins98/foveacast-training](https://github.com/khawkins98/foveacast-training) · HF: [alexanderkroner/MSI-Net](https://huggingface.co/alexanderkroner/MSI-Net)

**Alternatives:**

| Model | Strength | Size | License |
|-------|----------|------|---------|
| **UMSI++** | Highest accuracy (AUC 0.878 on UEyes) | Keras/h5 | Verify |
| **SUM (WACV 2025)** | Mamba-based, linear complexity, works across image types | Open | Open source |
| **Attend to Anything (ICML 2026)** | Foundation model, 1.75M gaze instances, 6% over SOTA | Large | Open source |
| **DeepGaze IIE** | SOTA on natural photos; poor on UIs without fine-tuning | PyTorch | MIT |

**Saliency ≠ clicks:** Saliency predicts where users *look* (free-viewing), not where they *click* (only 2.5% accuracy for click prediction). It's a necessary filter — "if they don't see the CTA, nothing else matters" — but not a conversion predictor.

### 4. Neuromarketing & Purchase Neuroscience

**Core neural circuit of purchase decisions** (Knutson et al., Neuron 2007):

| Brain Region | Signal | Purchase Prediction |
|--------------|--------|-------------------|
| **Nucleus Accumbens (NAcc)** | "I want this" — anticipatory reward | Up to 80% accuracy |
| **Medial PFC (mPFC)** | "Worth it" — value > price computation | Integrative signal |
| **Insula** | "Too expensive" — pain of paying | Strongest *no-buy* predictor |

**EEG-based purchase prediction:** 74–87% accuracy (SVM/RF on spectral features); frontal alpha asymmetry and theta power are the most reliable markers, appearing within 1–3 seconds of product viewing.

**Critical gap for TRIBE:** NAcc/ventral striatum — the most validated neuroforecasting region — is absent from fsaverage5. TRIBE cannot predict the signal most linked to purchase behavior.

### 5. TRIBE v2 GPU & Deployment

**Model breakdown:**

| Component | Model | Approx VRAM |
|-----------|-------|-------------|
| Text encoder | LLaMA 3.2-3B | ~7 GB |
| Video encoder | V-JEPA2-Giant (ViT-G) | ~14 GB |
| Audio encoder | Wav2Vec-BERT 2.0 | ~1 GB |
| TRIBE transformer | x-transformers (980M params) | ~2-4 GB |
| **Total** | | **~28-32 GB** |

**Recommended setup for hackathon:** A100 80 GB persistent pod (RunPod/Lambda, ~$2-3/hr). Room for Qwen co-location (~16 GB bf16). Pre-cache weights (~22 GB download).

**Budget option:** T4 16 GB via sequential encoder load/cache/free pattern — proven on free Kaggle T4 ([tribe-bench](https://github.com/codesbydevesh/tribe-bench)).

**Quantized variant:** [Jessylg27/tribev2-lite-qv](https://huggingface.co/Jessylg27/tribev2-lite-qv) — quantized V-JEPA2, 1 Hz video extraction, fits smaller GPUs.

### 6. TRIBE v2 Video Processing Pipeline

**Video input:** V-JEPA2-Giant processes 64-frame segments at 256×256, spanning 4 seconds (effective 16 fps). Features extracted at **2 Hz**.

**Audio:** Wav2Vec-BERT resampled to **2 Hz** to match video. Both compressed to 384-d, concatenated to 1,152-d.

**Temporal transformer:** 8 layers, 8 heads, 100s context window. Output decimated to **1 Hz** (matching fMRI TR). **5-second hemodynamic offset** — predictions at time T reflect stimuli at ~T-5s.

**Output:** `(T, 20484)` — for a 60s video, ~55 rows (60 minus 5s offset), each with activation at all cortical vertices.

### 7. TRIBE v2 Competitors & Alternatives

**Key discovery: VIBE (MIT License)**
- 2nd place Algonauts 2025 (R=0.2125 vs TRIBE's 0.2146)
- **MIT licensed** — commercially usable, unlike TRIBE's CC BY-NC
- Code: [github.com/Bicanski-NCG/VIBE](https://github.com/Bicanski-NCG/VIBE)
- Requires training from scratch (no published weights)

**Commercial platforms (no GPU, no hardware):**

| Platform | What It Predicts | Price |
|----------|-----------------|-------|
| **Neurons Predict** | Attention heatmaps + engagement + memory | $$-$$$ |
| **DAIVID** | Attention + 39 emotions + memory + purchase intent | $$$+ |
| **Attention Insight** | Attention heatmaps | $23-479/mo |
| **Brainsight** | Attention heatmaps | €199+/mo |

### 8. TRIBE v2 for Engagement Prediction

**Bottom line: TRIBE v2 has NOT been validated for engagement prediction. The best available evidence is negative.**

- **YouTube replay heatmaps** ([arXiv 2607.01400](https://arxiv.org/abs/2607.01400)): r≈0.14 upper bound. TRIBE did not beat a simple loudness baseline.
- **Video memorability** ([arXiv 2607.16292](https://arxiv.org/abs/2607.16292)): Dataset-dependent, not a general prior.
- **Ad recall** (Almoustafa 2026): Predicted brain responses added nothing beyond basic ad properties.

**What TRIBE CAN credibly do:**
1. ROI activation mapping — which cortical regions activate for a given page
2. Comparative scoring — which of two page designs drives stronger predicted cortical response
3. Per-second cortical profiling — network-level time courses

### 9. Brain ROI Mapping — fsaverage5 → Behavioral Scores

**Recommended atlas: HCP-MMP1 (Glasser 2016)** — 360 parcels. Requires resampling to fsaverage5.

**Alternative: Schaefer 2018** — natively in fsaverage5 via nilearn, zero friction.

**ROI → Composite Mapping:**

| Score | HCP-MMP1 Parcels | What It Measures |
|-------|-------------------|-----------------|
| **Attention** | FEF, LIPv/d, VIP, MIP, AIP, IPS1, 7Am/Pm/PL/AL (DAN) + TPOJ1-3, PFm, PGi/s (VAN) + 46, p9-46v | Focused + stimulus-driven + executive attention |
| **Engagement** | V1-V4, MT/MST, FFC (faces), PHA1-3 (scenes), VVC (objects) | Sensory processing intensity |
| **Reward** | 10r/v/d, OFC, pOFC, 11l, 13l, 25, s32/p32, a24/p24, 9m | vmPFC/OFC valuation circuit (cortical proxy) |
| **Decision** | 46, p9-46v, a9-46v, 8C, 8Av (DLPFC) + 33pr, p24pr, a24pr, d32 (ACC) | Executive control + conflict monitoring |

### 10. Brain Encoding for E-Commerce Application

**Visual saliency demonstrably biases purchase decisions** (Milosavljevic et al., 2012, Caltech). Under time pressure, saliency overrides preference.

**Choice overload has clear neural signatures** (Nature Human Behaviour, 2018): Striatum + ACC activity follows an inverted U-shape — peaks at ~12 options, declines for 24+. TRIBE *can* capture the cortical components (ACC, DLPFC).

**What our combination uniquely offers:** No existing tool combines brain encoding (TRIBE) + computational saliency + agent behavioral benchmarking + agent-brain interpretability.

---

## Evidence That Our Fix-Loop Recommendations Work

> **Status:** 8/8 agents completed.

### F1. Structured Data & Agent Readability

| Metric | Structured/Accessible | Unstructured | Delta |
|--------|----------------------|--------------|-------|
| Agent task completion (AudioEye, 1,560 agents) | 96% | 31% | **-68 pp** |
| Shopify WebMCP checkout success | 100% (60/60) | 93% (56/60) | +7 pp |
| Shopify checkout speed | 10.3s | 27.4s | **2.7x faster** |
| Accessibility tree vs raw DOM | 562 tokens | 99,013 tokens | **176x reduction** |

**Sources:** [AudioEye 2026](https://www.audioeye.com/post/ai-readiness-starts-with-an-accessible-website/), [Shopify WebMCP](https://shopify.engineering/webmcp), [Stripe WebMCP](https://stripe.dev/blog/how-stripe-is-designing-checkout-for-ai-agents)

### F2. Social Proof & Testimonials

| Element | Measured Lift | Source |
|---------|-------------|--------|
| Products with 5+ reviews vs 0 | **+270% conversion** | Spiegel/Northwestern |
| Star ratings in search results | **+35% CTR** | CXL / BrightLocal |
| Social proof widget under CTA | **+68% conversion** | Foundry CRO 2026 |
| Logo strip + testimonials | **+84% conversion** | Digital Applied (n=2,000) |

**Nuance:** Only 37% of social proof tests won; 19.4% actively hurt conversion (DTC Pages, 170 Shopify tests).

### F3. CTA Placement & Contrast

| Intervention | Lift | Source |
|-------------|------|--------|
| CTA visibility fix (0%→3.8% attention) | **+258% clicks** | Filmelier/Attention Insight |
| Button blending → high contrast | **+72.2%** | RepeatGrowth |
| Below-fold CTA (complex offer) | **+304%** | ContentVerve/CXL |
| First-person CTA copy | **+90%** | ContentVerve |
| Single CTA vs 3+ per page | 13.5% vs 10.5% | Unbounce (18.6K pages) |

### F4. Pricing Page Clarity & Comparison Tables

| Intervention | Lift | Source |
|-------------|------|--------|
| Feature comparison table (<12 rows) | **+23%** | Visionary Marketing (4,200 tests) |
| 3 tiers vs 4+ tiers | **+41%** | Visionary Marketing |
| Tier reduction 5→3 (Zoho) | **+17%** trial-to-paid | Zoho CRM |
| Full pricing redesign | **+143%** | Nelio Software |
| Transparent pricing vs "Contact Sales" | **+23-40%** | Pageflows / OpenView |

### F5. Visual Clutter Reduction

| Intervention | Lift | Source |
|-------------|------|--------|
| Remove navigation from landing page | **+23% to +336%** | Multiple |
| Single-page vs multi-step checkout | **+21.8%** | Baymard (2.3M sessions) |
| Better checkout design (avg large site) | **+35.26%** ($260B recoverable) | Baymard |
| Reduce form fields 11→4 | **+120%** | Imagescape |

### F6. Saliency-Guided Redesign Outcomes

| Case | Method | Lift |
|------|--------|------|
| Groupon | EyeQuant attention map | **+52%** signups |
| Toyota | Tobii eye-tracking (n=1,600) | **+77%** click-to-conversion |
| Neurons/Total Media | Predicted attention heatmaps | **+42%** conversions |

**Macro evidence:** Lumen × Ebiquity (141 econometric models, £1.8B ad spend): R²=0.979 between attention seconds and long-term profit.

### F7. Refund Policy & Trust Signals

| Intervention | Lift | Source |
|-------------|------|--------|
| Visible free-returns badge | **+12.3%** checkout | Zalora/VWO |
| Policy badges on cart page | **+21.8%** orders | Convertica |
| 60-day money-back guarantee | **+19%** conversion | 4,200-test meta |
| Return policy before CTA | **+14.3%** | Optimizely |

**Key insight:** Guarantees lift conversion 11-19% while actual refund rates stay under 4%.

### F8. Label Clarity & Microcopy

| Change | Lift | Source |
|--------|------|--------|
| "Download" → "Price Guide" | **+620.9%** CTR | VWO (99.9% sig.) |
| Personalized vs generic CTA | **+202%** | HubSpot (330K CTAs) |
| "Start Your Trial" → "Start My Trial" | **+90%** | ContentFuel |
| Navigation relabeling | **10%→80%** task success | Smart Pension |

**Pattern:** Specific, benefit-oriented, first-person labels consistently crush vague generic ones.
