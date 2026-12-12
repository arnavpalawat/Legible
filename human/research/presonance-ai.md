# Presonance AI — Research Brief

> **Purpose:** Evaluate Presonance as infrastructure for Legible's human benchmarking pipeline (Deliverable 1).
> **Date:** Dec 11, 2026

---

## 1. What Presonance Is

Presonance is a San Francisco startup (founded 2025) that provides **brain-based creative testing**. Their core claim: they simulate how a human brain responds to video, ads, scripts, and thumbnails — trained on real fMRI data — so you can see the audience reaction before you publish.

- **Founders:** Tejas Bharadwaj (CMU CS, serial entrepreneur) and Vihaan Shringi (CMU CS, former OncoScan founder, neural decoding research accepted at NeurIPS 2026, ML research at Zico Kolter's lab / ISB / Stanford).
- **Funding:** Pre-Seed closed Oct 2026. Investors include Afore Capital, TQ Ventures, Pear VC, Peter Bell.
- **Website:** [presonance.tech](https://presonance.tech)
- **Team also includes:** founding engineers from UPenn (neuroscience), NYU, and UW (ML research).

---

## 2. How It Works

### The Core Idea: Neuroforecasting

Neuroforecasting reads the brain's response to content and predicts the crowd's response. The research backing:

- fMRI measures of ventral striatum activity predict actual ad effectiveness better than self-reported ratings.
- Brain activity predicted which anti-smoking campaigns would prompt more phone calls — people's own ratings missed the order.
- Neural measures significantly improve prediction of market-level sharing of video ads over traditional metrics alone.

### Their Technical Approach

Presonance builds **brain encoding models** — models that predict neural (fMRI) responses to stimuli. The workflow for users:

1. **Input:** Bring a video, image, or script.
2. **Process:** The model predicts how an average brain would respond, moment by moment.
3. **Output:** A temporal engagement signal — where attention rises, where it drops, what content drives which response.

This is functionally **the same class of model as Meta's TRIBE v2**, which we're already planning to use. TRIBE predicts fMRI response (T × 20,484 cortical vertices on fsaverage5) from video, audio, and text using LLaMA 3.2-3B + V-JEPA2-Giant + Wav2Vec-BERT.

### Open-Source Vision Model

Presonance has published a vision encoder on Hugging Face: [`saa938/presonance-generalist-vision-v1`](https://huggingface.co/saa938/presonance-generalist-vision-v1).

| Property | Detail |
|---|---|
| Architecture | EVA (75% weight) + DINOv3 CLS + DINOv3 avg-patch |
| Output dim | 4,352 |
| Total params | ~5.2B |
| GPU memory | ~18.3 GB peak (H100, batch 64) |
| Training data | 9 supervised datasets (FER2013, Caltech101, etc.) — **no brain data** |
| Use | Image feature extraction and clustering |
| License | presonance-research-code-and-upstream-backbone-terms |

**Important:** This open model is a general vision encoder, not the brain-prediction model itself. It uses no brain data or emotion-finetuned weights. The actual neuroforecasting model appears to be proprietary / behind their product.

---

## 3. Relevance to Our Human Pipeline

### Where Presonance Overlaps with Deliverable 1

| Our Need | TRIBE v2 (current plan) | Presonance |
|---|---|---|
| Predict brain response to store pages | Yes — fMRI cortex prediction | Yes — fMRI-based encoding model |
| Temporal engagement signal | Yes — per-second response | Yes — moment-by-moment analysis |
| Input modality | Video, audio, text | Video, images, scripts |
| Self-hosted | Yes (CC BY-NC, ~30 GB GPU) | Unknown — likely API/SaaS |
| Cost | GPU rental only | Unclear — pre-seed stage, may offer free/research access |
| Saliency / gaze prediction | No (separate model needed) | No evidence of this |

### Key Differences

1. **TRIBE v2 is open-weight.** We can self-host, inspect, and integrate however we want. Presonance's neuroforecasting model appears proprietary.
2. **TRIBE gives vertex-level cortex maps.** Presonance gives engagement signals but we don't know the spatial resolution.
3. **Presonance is a product, not a model.** It's designed for creative agencies testing ads. We'd be a customer, not building on their weights.
4. **Presonance may be faster to integrate** if they expose an API — no GPU rental, no model loading, just API calls.

### Potential Integration Paths

| Path | Description | Pros | Cons |
|---|---|---|---|
| **A. Replace TRIBE with Presonance API** | Use Presonance as the brain-response layer | No GPU needed for human scoring; faster setup | Vendor dependency; less control; can't show brain surface maps; CC concerns for demo |
| **B. Use both for validation** | Run TRIBE and Presonance on the same stimuli, compare predictions | Stronger scientific story ("two independent models agree") | Double the compute/cost; integration overhead |
| **C. Use Presonance for rapid testing, TRIBE for the demo** | Quick iteration with Presonance API during dev; full TRIBE for final demo | Speed during hackathon; rich visuals for judges | Maintaining two pipelines |
| **D. Partner / Forward Deployed angle** | Presonance is a real business. We could position them as our "real business consultation" for the Peri track | Checks the Forward Deployed box; they're relevant to our product | They're pre-seed — may not have bandwidth |

---

## 4. The Neuroforecasting Research Landscape

For context on the science both Presonance and TRIBE sit within:

- **Voxelwise encoding models** extract features from stimuli and predict brain activity per voxel. This lets you conclude that information in those features is encoded in the brain. ([Tutorial](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC12319962/))
- **TRIBE** (Meta) won the 2025 Algonauts brain-encoding challenge. Combines LLaMA-3.2, V-JEPA 2, and Wav2Vec-BERT. ([arxiv](https://arxiv.org/html/2607.01400))
- **Ad neuroforecasting:** fMRI-only measures were significant predictors of ad elasticities when controlling for traditional measures. ([Stern NYU paper](https://web-docs.stern.nyu.edu/marketing/RWinerPaper2015.pdf))
- **Social neural measures** improve prediction of viral sharing beyond self-report. ([ResearchGate](https://www.researchgate.net/publication/342014759))
- **Consumer neuroscience review:** ventral striatum activity is a strong predictor of market-level outcomes. ([Stanford](https://web.stanford.edu/~genevsky/files/Genevsky_Yoon%20_2022.pdf))

---

## 5. Open Questions

1. **Does Presonance expose an API?** Their site shows a product UI, but no public API docs found. Would need to contact them.
2. **What's their model architecture?** The open HuggingFace model is a vision encoder (no brain data). The actual neuroforecasting model is not public.
3. **Licensing for hackathon use?** They're pre-seed. Might offer free access for the event, especially if one of their engineers is at EEG/HACK.
4. **Can they provide spatial brain maps?** TRIBE gives 20K+ cortex vertices. If Presonance only gives a scalar engagement signal, we lose the brain-surface visualization.
5. **Are they at EEG/HACK?** The founders are CMU-based. Worth checking if they have any connection to the NYU EEG community or the event sponsors.

---

## 6. Recommendation

**For the hackathon (Dec 11-13):** Stick with TRIBE v2 as the primary model — it's open-weight, gives vertex-level brain maps (key for our brain-surface visualization), and is fully under our control.

**Where Presonance adds value:**
- **Validation story:** If we can get API access, running both models on the same stimuli and showing agreement strengthens the pitch.
- **Forward Deployed angle:** Presonance is a real neuroforecasting business. If we frame our tool as useful to companies like Presonance (or consult them), it checks the Peri track requirement.
- **Post-hackathon:** If Legible becomes a real product, Presonance's API could replace the self-hosted GPU requirement for the brain-response layer.

**Action items:**
- [ ] Check if Presonance has anyone at EEG/HACK or connected to NYU EEG
- [ ] Email founders (CMU CS — Tejas/Vihaan) asking about API access for the hackathon
- [ ] If API access materializes, run a parallel comparison on one store page

---

## Sources

- [Presonance website](https://presonance.tech/)
- [Presonance About page](https://presonance.tech/about)
- [Presonance on Crunchbase](https://www.crunchbase.com/organization/presonance)
- [Presonance funding — RecentFunding](https://recentfunding.com/companies/presonance/)
- [Presonance Generalist Vision v1 — HuggingFace](https://huggingface.co/saa938/presonance-generalist-vision-v1)
- [Voxelwise Encoding Model Tutorial — PMC](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC12319962/)
- [TRIBE / Algonauts 2025 — arXiv](https://arxiv.org/html/2607.01400)
- [Neural Basis of Consumer Decision Making — Stanford](https://web.stanford.edu/~genevsky/files/Genevsky_Yoon%20_2022.pdf)
- [Social Neural Measures for Viral Prediction — ResearchGate](https://www.researchgate.net/publication/342014759)
