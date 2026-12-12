# Legible

**Lighthouse for agentic commerce.** A benchmark for how well people and AI agents can shop online stores.

Stores now have two kinds of visitors — humans and AI agents. Legible measures how both experience a store, explains why each gets stuck, and fixes it for both. Whop is the flagship platform. On Bilt, we build an agentic shopping assistant on the Bilt Member MCP and Checkout, and benchmark agents against it.

> EEG/HACK — Dec 11-13, 2026, Bilt NYC. "Legible" is a working name.

## Three Deliverables

| # | Deliverable | What it does | Status |
|---|---|---|---|
| 1 | **Human benchmarking** | Foveacast (saliency) shows where the eye goes. Liquid D1 classifies element importance. Meta's TRIBE v2 predicts when brain engagement rises or drops. Together they score a store's appeal and flow. | **Layers 1-2 working** |
| 2 | **Agentic benchmarking** | Hundreds of agents on String browsers shop the store across personas, models, and channels. Crowd analysis (success, turns, tokens, funnel, failure types). Qwen "agent brain" explains the why via removal tests. | Designed, not implemented |
| 3 | **Agent MCP** | One-click MCP server for any Whop store. On Bilt: an agentic shopping assistant on the Bilt Member MCP + Checkout. | **Core implementation complete** |

The MCP is also a channel inside the agent benchmark, so its value shows up as fewer turns. Readable fixes are scored again by both benchmarks.

**Priority if time runs out:** Deliverable 3 (MCP) > Deliverable 2 (swarm) > Deliverable 1 (human).

## What's Built

### `mcp/` — Whop Store MCP Server (TypeScript)

A hosted MCP server that gives any AI agent structured access to a Whop store.

| File | What it does |
|---|---|
| `src/store-server.ts` | MCP server with tools: `search_products`, `list_plans`, `get_plan`, `get_reviews`, `get_policies`, `create_checkout_link` |
| `src/handler.ts` | Streamable HTTP handler for Netlify Functions |
| `src/whop.ts` | Whop API client with pagination, caching, result caps |
| `src/agents-md.ts` | Auto-generates `agents.md` / `llms.txt` install snippets |
| `src/bilt-replay.ts` | Record/replay MCP proxy — caches real Bilt reads, mocks all writes |
| `src/bilt-auth.ts` | Bilt OAuth 2.1 + PKCE phone-code sign-in |
| `src/bilt-replay-cli.ts` | CLI for record/replay commands |
| `netlify/functions/store-mcp.ts` | Netlify Function entrypoint |
| `test/` | Store, Whop API, Bilt replay, and live smoke tests |

### `assistant/` — Bilt Shopping Assistant (TypeScript)

A Claude-powered shopping assistant that reads member context via the Bilt Member MCP and hands off to Bilt Checkout for payment.

| File | What it does |
|---|---|
| `src/agent.ts` | Claude loop with manual tool gating — every write tool requires explicit member confirmation |
| `src/checkout.ts` | Bilt Checkout SDK: OAuth client-credentials flow, hosted session creation, status polling, mock mode |
| `src/cli.ts` | Terminal chat interface |
| `catalog.json` | Product catalog for the Bilt Checkout merchant |
| `test/` | Agent loop test (scripted Claude + replay MCP + mock checkout), Checkout client test |

### `human/` — Human Benchmarking Pipeline (Python)

End-to-end pipeline: capture pages, predict gaze with Foveacast, classify elements with Liquid D1, score appeal, and generate fix recommendations. Layers 1 (capture) and 2 (saliency) are working. Streamlit demo included.

**Layer 1 — Capture:**

| File | What it does |
|---|---|
| `capture/pipeline.py` | Main orchestrator — single `capture_page()` entry point runs all extraction steps |
| `capture/browser.py` | Playwright page navigation, network idle wait, viewport setup |
| `capture/sections.py` | Semantic DOM section extraction (hero, pricing, CTA, nav, footer, etc.) |
| `capture/elements.py` | Interactive element extraction (buttons, links, CTAs with bounding boxes + importance scoring) |
| `capture/crops.py` | Full-page screenshot + per-section 320×240 crops for Foveacast input |
| `capture/scroll.py` | Smooth scroll recording: WebM video + scroll log at 100ms intervals |
| `capture/d1_classify.py` | Liquid D1 3B vision classification — scores element importance and conversion relevance without heuristics |
| `capture/whop_enrich.py` | Enriches sections with Whop API data (plans, reviews, pricing) |
| `capture/models.py` | Dataclasses: `Section`, `BoundingBox`, `InteractiveElement`, `CaptureResult`, `SectionCrop` |

**Layer 2 — Gaze Prediction & Analysis:**

| File | What it does |
|---|---|
| `inference/foveacast_runner.py` | Foveacast ONNX inference — downloads INT8 models on first use, ~50ms per crop on CPU |
| `analysis/saliency.py` | Per-section saliency scoring: CTA gaze detection (1s/3s/7s), appeal score, focus metrics |
| `analysis/recommendations.py` | Rule-based fix recommendations from gaze patterns, CTA visibility, element placement |
| `visualization/heatmap.py` | Saliency heatmap overlay (black → red → yellow → white) blended onto screenshots |

**Layer 3 — TRIBE v2 (needs GPU):**

| File | What it does |
|---|---|
| `inference/` | TRIBE v2 model loading and prediction (scaffolded, needs H200/A100) |
| `suggest/` | Claude-powered fix suggestions (scaffolded) |

**Demo & Tests:**

| File | What it does |
|---|---|
| `app.py` | Streamlit demo UI — enter a URL, see sections, elements, gaze heatmaps, and appeal scores |
| `tests/` | Tests for sections, elements, crops, scroll, D1 classify, pipeline, models, Whop enrichment |

## Detectable Problems (Foveacast + D1)

These are the UX/conversion problems Legible can identify today using Layers 1-2 (no GPU needed). For TRIBE v2 brain-composite detections, see [docs/tribe-features.md](docs/tribe-features.md).

### Foveacast — Gaze Prediction (1s / 3s / 7s)

| # | Problem | Signal |
|---|---------|--------|
| 1 | **CTA Invisibility** | CTA receives zero saliency at 1s and 3s |
| 2 | **Delayed CTA Discovery** | CTA gets saliency at 7s but not 1s/3s — findable but too late in the attention sequence |
| 3 | **Hero Image Dominance Trap** | Hero captures >80% saliency at 1s+3s, starving headline/price/CTA |
| 4 | **Competing Focal Points** | Two+ regions of near-equal saliency at 1s, neither dominant — attentional oscillation |
| 5 | **F/Z-Pattern Violation** | 1s saliency scattered with no dominant anchor; page fights natural scan grammar |
| 6 | **Banner Blindness** | Ad-shaped regions with zero saliency at all windows despite containing real content |
| 7 | **Trust Signal Invisibility** | Trust badges/return policy get zero saliency despite being on the page |
| 8 | **Social Proof Burial** | Reviews/stars get saliency only at 7s or never — present but functionally absent |
| 9 | **Microcopy Blindness** | "Free returns", shipping estimates at zero saliency despite proximity to CTA |
| 10 | **Price-to-CTA Path Fragmentation** | Saliency hits price and CTA but high-saliency distractors sit between them |
| 11 | **Mobile Fold Misallocation** | 1s saliency on mobile wasted on decorative non-actionable elements |
| 12 | **Navigation Trap** | Nav captures >30% saliency on a product page at 1s — user looks for exit before engaging |
| 13 | **Scroll Decay Rate** | Below-fold saliency drops >90% from above-fold at 7s — below-fold content is invisible |
| 14 | **Visual Clutter** | High heatmap entropy — gaze spread everywhere, no focus |

### Liquid D1 3B — Element Classification

| # | Problem | Signal |
|---|---------|--------|
| 1 | **Bad Microcopy** | CTA text ("Submit", "Process") scored low conversion relevance |
| 2 | **Value Proposition Absence** | No above-fold element semantically communicates *why this product* |
| 3 | **Information Hierarchy Inversion** | Secondary info visually outweighs primary info (product, price, features) |
| 4 | **Choice Overload** | 7+ selectable options visible simultaneously |
| 5 | **Contradictory Messaging** | "Limited time" + "always low prices"; "premium" + deep discount |
| 6 | **Orphaned Product Context** | Product image with no size reference, usage context, or human scale |
| 7 | **Checkout Friction** | Required account creation, excessive fields, surprise costs, missing guest checkout |
| 8 | **Dark Pattern Detection** | Confirmshaming, fake urgency timers, pre-checked add-ons, hidden costs |
| 9 | **Accessibility Violations** | CTA contrast below 4.5:1, touch targets <44px, color-only encoding |
| 10 | **Typography Readability** | Lines >75 chars, font <16px, line height <1.4x |
| 11 | **Emotional Tone Mismatch** | Clinical copy on luxury brand; playful language on medical product |
| 12 | **Missing Shipping/Return Info** | No explicit shipping cost, timeline, or return policy on product page |
| 13 | **Product Variant Confusion** | Variants presented as separate products instead of selectable options |
| 14 | **Weak Add-to-Cart Feedback** | No clear confirmation, wrong variant shown, fleeting feedback |
| 15 | **Cross-Sell Overload** | 3+ recommendation blocks, some appearing above primary product info |
| 16 | **Fake Social Proof** | Round-number reviews, generic testimonials, unverifiable claims |
| 17 | **Layout Shift Risk** | Images without dimensions, dynamically loaded blocks above content |
| 18 | **Pricing Confusion** | Hidden prices, too many tiers, no comparison table, jargon tier names |
| 19 | **Missing Trust Signals** | No refund policy, no guarantee badge, no security indicators near CTA |

### Cross-Model (Foveacast + D1)

| # | Diagnosis | How |
|---|-----------|-----|
| 1 | **"Information Present but Invisible"** | D1 finds trust/shipping content exists → Foveacast shows zero saliency → fix is repositioning, not adding |
| 2 | **Optimal Page Length** | Foveacast saliency decay + D1 semantic content at decay point → "page loses users after section X" |
| 3 | **Mobile vs Desktop Gap** | Compare saliency maps + element importance across viewports |

### Not Yet Built

- **TRIBE v2 composite parcellation** — 4 brain composites (attention, engagement, reward, decision) designed but not implemented (needs GPU)
- **Agent swarm orchestrator** — no String browser integration, no job queue, no runner
- **Agent brain interpretability** — no Qwen attribution, hesitation, or removal test code
- **Dashboard UI** — no Next.js app, no screens
- **Data compilation pipeline** — no score aggregation or report generation
- **Whop data layer** — no funnel/cohort/cancellation fetchers

## Key Technical Decisions

| Decision | Choice | Why |
|---|---|---|
| Brain model | TRIBE v2 (Meta, CC BY-NC) | Open-weight, 20K+ cortex vertices for visualization, won Algonauts 2025 |
| Saliency model | Foveacast (MSI-Net on UEyes) | No GPU needed, 3 temporal windows (1s/3s/7s), MIT license, trained on real eye-tracking |
| Element classification | Liquid D1 3B | Replaces heuristics with layer-by-layer neural classification of element importance (~6 GB VRAM) |
| Agent interpretability | Qwen 7B + removal tests | Open-weight enables gradient attribution; removal tests provide causal evidence |
| Proof standard | Removal tests required | Attribution/attention are leads, not proof. Only element removal + decision flip = causal |
| Metric priority | Success rate first, then efficiency | `agent_score = 0.7 * success_rate + 0.3 * efficiency` (weights pending) |
| Safety | Agents get checkout **links**, never pay | Hard rule across both Whop and Bilt |
| Bilt writes | Mocked in benchmarks | Six write tools (reservations, card freeze, etc.) require explicit member OK; never auto-called |
| Bilt rate limit | Record/replay MCP | 60 calls/min/member; record once, replay for all benchmark runs |

## Docs

| File | What it is |
|---|---|
| [docs/project-context.md](docs/project-context.md) | **Source of truth:** product, architecture, stack, pitch, risks, open questions |
| [docs/chat-history.md](docs/chat-history.md) | How the idea evolved and the decisions made along the way |
| [docs/bilt-track.md](docs/bilt-track.md) | Bilt Track guide summary (no secrets) and our integration plan |
| [docs/plans.md](docs/plans.md) | Krish's running plan: Bilt direction, frictionless definition, agent brain status |
| [docs/source/bilt-hackathon-track-guide.pdf](docs/source/bilt-hackathon-track-guide.pdf) | Bilt hackathon track guide (client secret redacted) |
| [docs/tribe-features.md](docs/tribe-features.md) | 21 TRIBE v2 brain-composite detections (requires GPU) |
| [docs/workflows/human-benchmarking.md](docs/workflows/human-benchmarking.md) | Playbook: Foveacast + TRIBE + scroll behavior pipeline |
| [docs/workflows/swarm-orchestration.md](docs/workflows/swarm-orchestration.md) | Playbook: agent swarm dispatch, monitoring, crowd analysis |
| [docs/workflows/agent-brain.md](docs/workflows/agent-brain.md) | Playbook: Qwen attribution, hesitation, removal tests |
| [docs/workflows/data-compilation.md](docs/workflows/data-compilation.md) | Playbook: raw data to dashboard artifacts pipeline |
| [docs/implementation-plan.md](docs/implementation-plan.md) | Implementation sequencing |
| [docs/instinct-outreach.md](docs/instinct-outreach.md) | Outreach brief for finding Whop creators (Forward Deployed track) |

## Tracks

Whop (anchor), Bilt Track (Bilt Member MCP + Checkout), Grand Prize, Forward Deployed (Peri), Best UI/UX (Vert), String, Netlify.

## Setup

```bash
# Install dependencies
npm install
pip install -r human/requirements.txt
playwright install chromium

# Set up credentials
cp .env.example .env.local
# Add: ANTHROPIC_API_KEY, BILT_CHECKOUT_CLIENT_SECRET, etc.

# Run the human benchmarking demo (Layers 1 + 2, no GPU needed)
streamlit run human/app.py

# Run Whop MCP server locally
cd mcp && npm run dev

# Run Bilt assistant (with mock data)
cd assistant && npm test

# Run Bilt assistant (live, requires Bilt account)
cd mcp && node src/bilt-auth.ts login
cd assistant && npm run chat

# Run Python tests
pytest human/tests/
```

### GPU Stack (H200 141 GB)

All three models fit on a single H200 with ~100 GB to spare:

| Model | VRAM | Role |
|---|---|---|
| TRIBE v2 | ~30 GB | Brain composites (Layer 3) |
| Liquid D1 3B | ~6 GB | Element classification without heuristics |
| Foveacast | CPU only | Gaze prediction (57 MB ONNX) |
| Qwen 7B (optional) | ~16 GB | Agent brain interpretability |
| **Total** | **~52 GB** | **~89 GB free** |

## Architecture

```
                    ┌─────────────────┐
                    │   Whop Store    │
                    └────────┬────────┘
                             │ API
                    ┌────────▼────────┐
                    │  MCP Server     │ ← Deliverable 3
                    │  (Netlify Fn)   │
                    └────────┬────────┘
                             │
              ┌──────────────┼──────────────┐
              │              │              │
    ┌─────────▼──────┐  ┌───▼───┐  ┌──────▼─────────┐
    │ Agent Swarm    │  │ Bilt  │  │ Human Pipeline │
    │ (String + LLM) │  │ Asst  │  │ (TRIBE + gaze) │
    │ Deliverable 2  │  │ D3    │  │ Deliverable 1  │
    └─────────┬──────┘  └───┬───┘  └──────┬─────────┘
              │              │              │
              └──────────────┼──────────────┘
                             │
                    ┌────────▼────────┐
                    │   Dashboard     │
                    │   (Next.js)     │
                    └─────────────────┘
```

## Science Claims Policy

- TRIBE predicts "how the average brain would process this page" — not engagement, not conversions
- Foveacast predicts where eyes go, not where people click (saliency ≠ intent)
- Nucleus accumbens (the validated purchase-prediction region) is absent from TRIBE's cortex output
- Qwen internals are Qwen-specific; cross-model claims require behavioral validation
- Never say "mind reading", "guaranteed conversions", or call TRIBE "eye-tracking"
- Full audit: see Deep Research sections below

---

## Deep Research: TRIBE v2 & User Behavior Prediction

> **Status:** 10/10 agents completed.

### 1. TRIBE v2 Architecture (completed)

- **Paper:** [arXiv 2605.04326](https://arxiv.org/abs/2605.04326) · **Code:** [github.com/facebookresearch/tribev2](https://github.com/facebookresearch/tribev2) · **Weights:** [huggingface.co/facebook/tribev2](https://huggingface.co/facebook/tribev2)
- **Pipeline:** 3 frozen encoders (LLaMA 3.2-3B, V-JEPA2-Giant, Wav2Vec-BERT 2.0) → compress each to 384-d → concatenate to 1,152-d → 8-layer Transformer (100s context window) → subject-conditioned linear projection
- **Output:** T × 20,484 cortical vertices (fsaverage5) + 8,802 subcortical voxels (~29,286 total targets per timestep)
- **Temporal:** Input at 2 Hz, output decimated to 1 Hz (matching fMRI TR), with 5s hemodynamic delay offset
- **Zero-shot:** Subject dropout (p=0.1) enables group-average prediction for unseen subjects — 2-3x improvement over prior zero-shot methods
- **Training:** 451.6 hours fMRI from 25 subjects (CNeuroMod, BoldMoments, Lebel2023); evaluated on 1,117.7 hours / 720 subjects
- **Won** Algonauts 2025 brain-encoding challenge (1st of 267 teams)
- **Related:** Meta's Universal Brain Model (Dec 2026) handles EEG/MEG/fMRI/fNIRS jointly — worth investigating

### 2. TRIBE v2 Prediction Accuracy & Validation (completed)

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

### 3. UI Saliency Models for Web Pages (completed)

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

### 4. Neuromarketing & Purchase Neuroscience (completed)

**Core neural circuit of purchase decisions** (Knutson et al., Neuron 2007):

| Brain Region | Signal | Purchase Prediction |
|--------------|--------|-------------------|
| **Nucleus Accumbens (NAcc)** | "I want this" — anticipatory reward | Up to 80% accuracy |
| **Medial PFC (mPFC)** | "Worth it" — value > price computation | Integrative signal |
| **Insula** | "Too expensive" — pain of paying | Strongest *no-buy* predictor |

**EEG-based purchase prediction:** 74–87% accuracy (SVM/RF on spectral features); frontal alpha asymmetry and theta power are the most reliable markers, appearing within 1–3 seconds of product viewing.

**Scalable AI tools (no hardware):**
- **Neurons Inc** — claims 95% visual attention prediction (proprietary, unvalidated independently)
- **Dragonfly AI** — real-time visual attention prediction via computational neuroscience
- **iMotions** — multi-modal biometric research platform (EEG + eye-tracking + GSR + facial coding)

**Critical gap for TRIBE:** NAcc/ventral striatum — the most validated neuroforecasting region — is absent from fsaverage5. TRIBE cannot predict the signal most linked to purchase behavior.

### 5. TRIBE v2 GPU & Deployment (completed)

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

**Key gotcha:** LLaMA 3.2 is gated — must accept Meta's license on HuggingFace and set `HF_TOKEN`. Text inputs go through gTTS → audio encoder internally.

**Minimal inference:**
```python
from tribev2 import TribeModel
model = TribeModel.from_pretrained("facebook/tribev2", cache_folder="./cache")
df = model.get_events_dataframe(video_path="video.mp4")
preds, segments = model.predict(events=df)  # (T, 20484)
```

### 6. TRIBE v2 Video Processing Pipeline (completed)

**Video input:** V-JEPA2-Giant processes 64-frame segments at 256×256, spanning 4 seconds (effective 16 fps). Features extracted at **2 Hz**.

**Audio:** Wav2Vec-BERT resampled to **2 Hz** to match video. Both compressed to 384-d, concatenated to 1,152-d.

**Temporal transformer:** 8 layers, 8 heads, 100s context window. Output decimated to **1 Hz** (matching fMRI TR). **5-second hemodynamic offset** — predictions at time T reflect stimuli at ~T-5s.

**Output:** `(T, 20484)` — for a 60s video, ~55 rows (60 minus 5s offset), each with activation at all cortical vertices.

**Extracting engagement curves from raw vertices:**

| Method | Formula | What It Measures |
|--------|---------|-----------------|
| **Global Field Power** | `sqrt(mean(preds², axis=1))` | Overall cortical drive per second |
| **Attention Index** | `dorsal_attention - default_mode` | Focused (positive) vs. drifting (negative) |
| **Network-specific** | GFP within ROI vertices | Visual salience, auditory processing, etc. |

**Community tool:** [tribev2-brain-timeline](https://github.com/techfreakworm/tribev2-brain-timeline) — Gradio app outputting 5 composite scores (Attention Retention, Engagement, Virality, Attention Index, per-network curves) at ~2 Hz.

**For store page analysis:** Record browsing journey → map timestamps to scroll positions/DOM sections → run TRIBE → flag seconds where GFP drops or attention index goes negative as "weak moments" → tie to page sections.

### 7. TRIBE v2 Competitors & Alternatives (completed)

**Key discovery: VIBE (MIT License)**
- 2nd place Algonauts 2025 (R=0.2125 vs TRIBE's 0.2146)
- **MIT licensed** — commercially usable, unlike TRIBE's CC BY-NC
- Code: [github.com/Bicanski-NCG/VIBE](https://github.com/Bicanski-NCG/VIBE)
- Requires training from scratch (no published weights)

**Commercial platforms (no GPU, no hardware):**

| Platform | What It Predicts | Training Data | Price |
|----------|-----------------|---------------|-------|
| **Neurons Predict** | Attention heatmaps + engagement + memory | 180K eye-tracking + 27K EEG participants | $$-$$$ |
| **DAIVID** | Attention + 39 emotions + memory + purchase intent | Tens of millions of ad responses | $$$+ |
| **iMotions Predictive AI** | Benchmark scores vs global DB | Proprietary multimodal | $$$+ |
| **Attention Insight** | Attention heatmaps | Eye-tracking data | $23-479/mo |
| **Brainsight** | Attention heatmaps | Eye-tracking data | €199+/mo |

**Other brain encoding models:**
- **Concept2Brain** (Nature Comms 2026): Predicts EEG from text/images. Open source. Lower resolution than fMRI but different signal type.
- **BrainCLIP, MindEye2**: Brain *decoding* (fMRI → image), not encoding. Wrong direction for our use case.
- **BrainBERT**: iEEG foundation model. Different modality entirely.

**What makes our approach unique:** No existing tool combines brain encoding (TRIBE) with agent behavioral analysis. The "human brain heatmap vs agent attribution heatmap" side-by-side is genuinely novel.

### 8. TRIBE v2 for Engagement Prediction (completed)

**Bottom line: TRIBE v2 has NOT been validated for engagement prediction. The best available evidence is negative.**

**Direct negative results:**
- **YouTube replay heatmaps** ([arXiv 2607.01400](https://arxiv.org/abs/2607.01400)): r≈0.14 upper bound. TRIBE did not beat a simple loudness baseline (paired difference t=0.34, p=0.74).
- **Video memorability** ([arXiv 2607.16292](https://arxiv.org/abs/2607.16292)): Dataset-dependent, not a general prior. V-JEPA2 backbone alone beat TRIBE brain projection on Memento10k.
- **Ad recall** (Almoustafa 2026): Predicted brain responses added nothing beyond basic ad properties and text/image embeddings.

**Why the temporal mapping is fundamentally hard:** fMRI has ~5-6s hemodynamic lag and ~1-2s resolution. For a 60s video, you get ~55 predicted brain states — insufficient for sub-second engagement curves.

**The subcortical gap (again):** Stanford neuroforecasting (Tong et al., PNAS 2020) showed nucleus accumbens + anterior insula activity in the first 4 seconds predicts video virality. Both are subcortical and absent from TRIBE's output.

**What TRIBE CAN credibly do for our project:**
1. **ROI activation mapping** — which cortical regions activate for a given page (visual, face, place, language, social cognition)
2. **Comparative scoring** — which of two page designs drives stronger predicted cortical response
3. **Per-second cortical profiling** — network-level time courses (attention, social, language, motion, narrative)

**Honest framing:** "TRIBE v2 shows *how the average brain would process* this page — which regions activate, when, and how strongly. We pair this with saliency models for where the eye goes." Do NOT claim it predicts engagement, conversions, or behavior.

**Community projects attempting validation:**
- [tribe-social](https://github.com/rippere/tribe-social) — FastAPI + Next.js dashboard with 7 ROIs. Pre-registered validation study design, no results yet.
- [Neuro-engagement-forecasts](https://github.com/RehanKrish21/Neuro-engagement-forecasts) — Pipeline works on synthetic data; real-video validation not run yet.

### 9. Brain ROI Mapping — fsaverage5 → Behavioral Scores (completed)

**Recommended atlas: HCP-MMP1 (Glasser 2016)** — 360 parcels, used by TRIBE v2 authors. Requires resampling from fsaverage (163,842 vertices) to fsaverage5 (10,242/hemi) via nearest-vertex mapping or `mri_surf2surf`.

**Alternative: Schaefer 2018** — natively in fsaverage5 via nilearn, zero resampling needed. 7-network labels (Vis, SomMot, DorsAttn, SalVentAttn, Limbic, Cont, Default).

**ROI → Behavioral Score Mapping:**

| Score | HCP-MMP1 Parcels | What It Measures |
|-------|-------------------|-----------------|
| **Attention** | FEF, LIPv/d, VIP, MIP, AIP, IPS1, 7Am/Pm/PL/AL (DAN) + TPOJ1-3, PFm, PGi/s (VAN) + 46, p9-46v (control) | Focused + stimulus-driven + executive attention |
| **Engagement** | V1-V4, MT/MST, FFC (faces), PHA1-3 (scenes), VVC (objects) | Sensory processing intensity across visual hierarchy |
| **Reward** | 10r/v/d, OFC, pOFC, 11l, 13l, 25, s32/p32, a24/p24, 9m | vmPFC/OFC valuation circuit (cortical proxy for subcortical reward) |
| **Decision** | 46, p9-46v, a9-46v, 8C, 8Av (DLPFC) + 33pr, p24pr, a24pr, d32 (ACC) | Executive control + conflict monitoring |

**Aggregation pipeline:**
1. Mean activation within each ROI per timestep → ROI timeseries
2. Z-score each ROI across time
3. Weighted combination into composite scores (weights are tunable, not validated)
4. Gaussian smoothing (σ=2s)
5. Detect "weak moments" where scores drop >1 SD below mean for ≥2 consecutive seconds
6. Map weak moments to page sections via scroll-position timestamps

**Key caveats:**
- vmPFC/OFC is the best *cortical proxy* for reward — NAcc is structurally absent
- Composite weights (e.g., 0.4 dorsal + 0.3 ventral + 0.3 control = attention) are reasonable starting points, **not validated**
- tribe-social project found r=0.25 correlation with engagement (p=0.24, below significance)
- Z-scoring is relative to the stimulus — cross-video comparison needs a normalization baseline

**Existing implementations:**
- [tribev2-brain-timeline](https://github.com/techfreakworm/tribev2-brain-timeline) — Gradio app with 5 composite scores using HCP-MMP1 ROI masks
- [tribe-social](https://github.com/rippere/tribe-social) — 7-ROI scoring pipeline (attention, social, language, valuation, auditory, motion, narrative)

**Visualization:** nilearn's `plot_surf_stat_map` renders vertex-level activations on the fsaverage5 inflated surface — produces the brain view for dashboard Screen 2.

### 10. Brain Encoding for E-Commerce Application (completed)

**Existing TRIBE v2 e-commerce/marketing projects:**

| Project | What It Does |
|---------|-------------|
| [TribeV2 product stimuli](https://github.com/shreyansatvik/TribeV2-Cortex-response-to-different-product-image-stimuli.-) | Compares cortical responses to 4 product images for marketing optimization |
| [tribe-social](https://github.com/rippere/tribe-social) | FastAPI + Next.js scoring pipeline with 7 ROIs for video engagement |
| [MemCrafter](https://arxiv.org/html/2611.15107v1) | Brain-informed agentic text-to-video generation for ad memorability |
| [Retail music optimization](https://arxiv.org/html/2604.04025) | TRIBE v2 cortical response to AI-generated retail background music |

**Visual saliency demonstrably biases purchase decisions:**
- Under time pressure, **saliency overrides preference** (Milosavljevic et al., 2012, Caltech)
- **Moderate** visual complexity optimizes purchase intention; too simple = disengagement, too complex = overload
- Product saliency effect **diminishes on cluttered pages** — a cluttered page neutralizes even well-placed CTAs
- Subliminal visual prompts (milliseconds) can bias product choice online

**Choice overload has clear neural signatures (Nature Human Behaviour, 2018):**
- Striatum + ACC activity follows an **inverted U-shape** — peaks at ~12 options, declines for 24+
- DLPFC shows same pattern → cognitive fatigue
- People switch to **simplifying strategies** (pick based on one attribute) as options increase
- TRIBE *can* capture the cortical components (ACC, DLPFC) of overload — defensible signal for "too many competing elements"

**In-silico A/B testing is nascent but real:**
- Convert static screenshots to 3s still-frame videos for TRIBE input
- Compare predicted cortical activation profiles between page designs
- Treat as "which design drives stronger visual/language/attention cortex response" — NOT as conversion prediction

**What our combination uniquely offers:**
No one has combined TRIBE cortical mapping + computational saliency + agent behavioral benchmarking + agent-brain interpretability in a single tool. That integration is the original contribution.

**Seven key takeaways for honest framing:**
1. Neural purchase prediction is real but **subcortical** — TRIBE can't model it
2. EEG predicts purchases at 74-87% accuracy — validates the concept but different modality
3. Visual saliency biasing purchase decisions is our **strongest scientific leg**
4. Choice overload neural signatures (ACC, DLPFC) are within TRIBE's cortical coverage
5. In-silico A/B testing is being explored by others — don't overclaim
6. The project-context §7 language rules are well-calibrated to actual evidence
7. The multi-signal combination (TRIBE + saliency + agent behavior + agent brain) is genuinely novel

---

## Deep Research: Evidence That Our Fix-Loop Recommendations Work

> **Status:** 8/8 agents completed.

The fix loop (project-context §3.7) suggests readable edits: clearer labels, plan comparison tables, moving CTAs, structured data, explicit refund text, fewer competing elements. This section compiles controlled-experiment evidence that each type of fix actually improves measurable outcomes.

### F1. Structured Data & Agent Readability (completed)

**For AI agents — the strongest evidence we have:**

| Metric | Structured/Accessible | Unstructured | Delta |
|--------|----------------------|--------------|-------|
| Agent task completion (AudioEye, 1,560 agents) | 96% | 31% | **-68 pp** |
| Shopify WebMCP checkout success | 100% (60/60) | 93% (56/60) | +7 pp |
| Shopify checkout speed | 10.3s | 27.4s | **2.7x faster** |
| Stripe WebMCP token usage | baseline | +42% more | 42% savings |
| Accessibility tree vs raw DOM | 562 tokens | 99,013 tokens | **176x reduction** |
| Agent cost on inaccessible sites | baseline | up to 6x more | 6x penalty |
| API agent vs browser agent (CMU, ACL 2025) | 29.2% | 14.8% | +14.4 pp |
| Hybrid agent (CMU) | 38.9% | 14.8% | +24.1 pp |

**For humans:**
- Rich snippets (schema.org): +25-82% CTR (Google case studies: Nestle +82%, Rotten Tomatoes +25%, Food Network +35% visits)
- Accessibility remediation: 2-8% conversion lift on checkout flows
- Barclays accessibility redesign: App Store rating 2.0 → 4.5 stars
- Screen reader task completion: 97.3% with proper structure vs 80% baseline

**Sources:** [AudioEye 2026 study](https://www.audioeye.com/post/ai-readiness-starts-with-an-accessible-website/), [Shopify WebMCP](https://shopify.engineering/webmcp), [Stripe WebMCP](https://stripe.dev/blog/how-stripe-is-designing-checkout-for-ai-agents), [CMU ACL 2025](https://aclanthology.org/2025.findings-acl.577/), [W3C Business Case](https://www.w3.org/WAI/business-case/)

### F2. Social Proof & Testimonials (completed)

| Element | Measured Lift | Source |
|---------|-------------|--------|
| Products with 5+ reviews vs 0 | **+270% conversion** | Spiegel/Northwestern |
| Reviews on high-priced products | +380% conversion | Spiegel/Northwestern |
| Star ratings in search results | +35% CTR | CXL / BrightLocal |
| Testimonial near CTA (vs page bottom) | +9-23% conversion | ProofShow / multiple A/B tests |
| Social proof widget directly under CTA | +68% conversion | Foundry CRO 2026 |
| Logo strip + testimonials combined | +84% conversion | Digital Applied (n=2,000 pages) |
| Named-customer count above fold | +22% conversion | Digital Applied |
| Video testimonials vs text | +80% conversion | Share.one |
| Optimal star rating (4.2-4.5, not 5.0) | Peak conversion | Spiegel/Northwestern |

**Critical nuance:** Across 170 Shopify A/B tests, only **37% of social proof tests won**, while **19.4% actively hurt conversion** (DTC Pages). Generic claims ("Trusted by thousands") perform no better than nothing. Low numbers ("3 people bought this") are actively harmful (NNGroup). Specificity and placement matter enormously.

**Sources:** [Spiegel Research Center](https://spiegel.medill.northwestern.edu/how-online-reviews-influence-sales/), [Digital Applied 2026](https://www.digitalapplied.com/blog/landing-page-conversion-study-2000-pages-tested-2026), [DTC Pages 170 Shopify tests](https://www.dtcpages.com/blog/social-proof-ab-tests), [NNGroup](https://www.nngroup.com/articles/social-proof-ux/)

### F3. CTA Placement & Contrast (completed)

**Core finding: contrast matters more than any specific color.**

| Intervention | Lift | Source |
|-------------|------|--------|
| CTA visibility fix (0%→3.8% predicted attention) | **+258% clicks** | Filmelier/Attention Insight |
| Button blending into page → high contrast | **+72.2%** | RepeatGrowth |
| Below-fold CTA on complex-offer page | **+304%** | ContentVerve/CXL |
| Above-fold CTA on simple-offer page | **+17%** | Flint aggregation |
| Sticky mobile CTA (best case) | **+252.9%** | Convertica |
| Sticky Add-to-Cart (typical) | **+10-15%** | Blend Commerce, ONTRACK |
| Larger button (+20% size) | **+9%** average | Multi-test |
| Whitespace/padding around CTA | **+20-30%** clicks | DesignStudioUIUX |
| First-person CTA copy ("Start my trial") | **+90%** | ContentVerve |
| Personalized/Smart CTAs | **+202%** | HubSpot (330K CTAs) |
| Single CTA vs 3+ CTAs per page | 13.5% vs 10.5% | Unbounce (18.6K pages) |

**Placement depends on offer complexity:**
- Simple offers (free trial, newsletter): above the fold wins (+17%)
- Complex offers (purchase, demo): below the fold wins (+304%) — users need context first
- Sticky mobile CTAs: net positive in majority of cases but not guaranteed (33 experiments: 9 winners, 6 losers, 18 inconclusive)

**Eye-tracking insight:** 60% of participants never fixated on the primary Add-to-Cart button on first pass. If saliency/attention model shows CTA isn't being seen, no copy or color change will help. **Visibility is the prerequisite.**

**Sources:** [Attention Insight/Filmelier](https://attentioninsight.com/filmelier-case-study/), [CXL above-the-fold](https://cxl.com/blog/above-the-fold/), [HubSpot Smart CTA](https://www.markettailor.io/blog/personalized-ctas-data-driven), [ROAST CTA analysis](https://roast.page/blog/cta-button-analysis)
### F4. Pricing Page Clarity & Comparison Tables (completed)

| Intervention | Lift | Source |
|-------------|------|--------|
| Feature comparison table (<12 rows) | **+23%** | Visionary Marketing (4,200 A/B tests) |
| 3 tiers vs 4+ tiers | **+41%** | Visionary Marketing |
| Tier reduction 5→3 (Zoho CRM) | **+17%** trial-to-paid | Zoho CRM |
| Tier reduction 3→1 (Groove HQ) | **+358%** trial signups, +25% revenue | Groove HQ |
| Full pricing page redesign | **+143%** | Nelio Software (44 days) |
| Recommended/anchor plan highlighted | **+18%** | Visionary Marketing (84 pages) |
| Highest-priced plan shown first | **+10-20% AOV** | CXL Institute |
| Transparent pricing vs "Contact Sales" | **+23-40%** | Pageflows / OpenView |
| Developer tools: transparent pricing | **3-5x trial signups** | 50-product analysis |
| Strike-through price + savings shown | **+16.1% CR, +16.7% RPV** | 29-day A/B test |
| Savings % + dollar amount together | **+24.5%** | Luxury apparel brand |
| Trust signals in pricing viewport | **+21%** | Visionary Marketing |
| Default toggle to annual | +27% annual signups, -6% total CR, **+15-25% LTV** | Visionary Marketing |

**Key pattern:** Comparison tables work but must be concise (<12 rows). Tables with 20+ rows perform **31% worse**. Three tiers is optimal. Transparent pricing consistently outperforms "Contact Sales."

**Sources:** [Visionary Marketing 4,200 tests](https://visionary-marketing.co.uk/blog/pricing-page-conversion-statistics-2026), [CXL pricing study](https://conversionxl.com/research-study/pricing-plan-study-order/), [Pageflows transparency](https://lifedge.online/blog/pricing-transparency/)

### F5. Visual Clutter Reduction (completed)

| Intervention | Lift | Source |
|-------------|------|--------|
| Remove navigation from landing page | **+23%** (HubSpot), **+91%** (SparkPage), **+100%** (Yuppiechef), **+336%** (Career Point) | Multiple |
| 1-2 links vs 10+ links on page | 13.5% vs 3.8% conversion (**256% gap**) | Unbounce/BuildMVPFast |
| Single-page vs multi-step checkout (147 sites) | **+21.8%** | Baymard (2.3M sessions) |
| Better checkout design (average large site) | **+35.26%** ($260B recoverable) | Baymard Institute |
| Reduce form fields 11→4 | **+120%** | Imagescape |
| Reduce form fields 4→3 (n=40K customers) | **+50%** | HubSpot |
| Remove 1 field (Expedia "Company") | **+$12M/year revenue** | Expedia |
| Add 20% whitespace around CTA | **+13%** | Crazy Egg |
| Replace links with whitespace near add-to-cart | **+33% purchase continuation** | Claritee/UXPin |
| Whitespace between banner and callouts | **+150% engagement, +20% conversion** | UXPin |
| Reduce cognitive load 77% on pricing page | **+25%** | PageTest.AI |
| 6 options vs 24 options (jam study) | **30% vs 3% purchase** (10x) | Iyengar & Lepper 2000 |
| Directional cues toward CTA (eye-tracking) | **+30-40% attention** | MetricUno |

**Key insight:** The Baymard finding is massive — the average large e-commerce checkout has 14.88 form fields when most purchases need only 7-8. Better design = **+35.26% conversion** = $260B recoverable across industry.

**Nuance:** Choice overload meta-analysis (Scheibehenne 2010, N=5,036) found near-zero average effect but high variance — the effect is conditional on how hard options are to compare and how uncertain the buyer is. In 23% of form tests, adding a qualifying field *improved* conversion.

**Sources:** [Baymard checkout research](https://baymard.com/research/checkout-usability), [Unbounce 18.6K pages](https://unbounce.com/landing-pages/whats-a-good-conversion-rate/), [Iyengar & Lepper 2000](https://thedecisionlab.com/reference-guide/economics/the-paradox-of-choice)
### F6. Saliency-Guided Redesign Outcomes (completed)

**This is the evidence that our core approach — using attention models to guide fixes — actually works:**

| Case | Method | Metric | Lift |
|------|--------|--------|------|
| Groupon | EyeQuant attention map | Signups | **+52%** |
| British Gas | EyeQuant A/B test | Conversions | **+50%** |
| GreatPixel/Enel | EyeQuant CTA visibility (+132%) | Conversion rate | **+31%** |
| Toyota | Tobii eye-tracking panel (n=1,600) | Click-to-conversion | **+77%** |
| Neurons/Total Media | Predicted attention heatmaps | Site conversions | **+42%** |
| Neurons/NEOHUB | AI attention prediction | In-app conversion | **+55%** |
| Neurons/Schibsted | AI attention prediction | Ad CTR | **+29.5%** |
| Campbell's Soup | Biometric neuromarketing | Soup sales (year 1) | **+2%** |

**Macro evidence — attention correlates with profit:**
- Lumen × Ebiquity (141 econometric models, £1.8B ad spend): **R²=0.979** between attention seconds and long-term profit
- Teads meta-analysis: attention is **3x more predictive** of outcomes than viewability alone; high-attention media = **+100% post-click conversions**
- Academic meta (Chavan 2026, SSRN): eye-tracking-driven UI optimization = average **+24.7% conversion**, with 52.4% of implementations achieving 20%+

**Computational prediction accuracy:** EyeQuant predictions agreed with actual A/B test results **~60% of the time**. Better than coin-flip, not an oracle. Saliency models for UI achieve **91.64% fixation prediction accuracy** (UEyes).

**Critical caveat:** No fully controlled, pre-registered academic experiment exists where a computational saliency model generated a redesign tested against control with conversion as primary endpoint. Evidence is predominantly vendor case studies. The Toyota study (n=1,600, controlled A/B, real conversions) is the strongest.

**Sources:** [Toyota/Tobii](https://www.choreograph.com/resource/driving-toyotas-brand-performance-with-attention-optimization), [Lumen×Ebiquity](https://www.exchangewire.com/blog/2024/11/13/analysis-reveals-the-perfect-line-between-attention-profit/), [Chavan 2026](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=5850262), [Neurons case studies](https://www.neuronsinc.com/cases/)
### F7. Refund Policy & Trust Signals (completed)

**Cart abandonment drivers (Baymard, n=4,384):** 19% abandon because they don't trust the site with card info. 13% because the return policy is unsatisfactory. Together = **32% of abandonment reasons.**

| Intervention | Metric | Lift | Source |
|-------------|--------|------|--------|
| Visible free-returns badge on product page | Checkout rate | **+12.3%** | Zalora/VWO A/B test |
| Policy badges on cart page (desktop) | Order completion | **+21.8%** | Convertica, 97% confidence |
| 60-day money-back guarantee on pricing page | Conversion | **+19%** | 4,200 A/B test meta-study |
| 30-day money-back guarantee | Conversion | **+11%** | 4,200 A/B test meta-study |
| Return policy *before* CTA (vs after) | Conversion | **+14.3%** | Optimizely field test |
| Security badges at checkout (new brands) | Checkout completion | **+15-32%** | Field test aggregation |
| Apparel: 30→60 day free returns | Conversion | **+18-28%** | Industry field data |
| "Cancel anytime" visibility | Subscription sign-up | 82% say more likely | Consumer survey |
| Cancel-save flow optimization | Churn reduction | **25-40%** | Systematic testing programs |
| Pause options alone | Cancel recovery | **12-18%** | Dark Room Agency |

**Key insight:** Guarantees lift conversion 11-19% while actual refund rates stay **under 4%** (4,200-test study). Risk reversal is one of the highest-ROI conversion levers available.

**Nuance:** Adding a return policy *link* near Add to Cart caused a **-6.0% drop** in one test — placement and framing matter. A link introduces doubt; a badge provides reassurance.

**For subscriptions (directly relevant to Whop):** 82% of consumers more likely to subscribe when cancellation is easy. Brands offering skip/swap/pause see **15-25% less churn**. Paradoxically, easy cancellation reduces churn because trust compounds.

**Sources:** [Baymard cart abandonment](https://baymard.com/blog/cart-abandonment-rate), [Zalora/VWO](https://wingify.com/success-stories/zalora/), [Visionary Marketing 4,200 tests](https://visionary-marketing.co.uk/blog/pricing-page-conversion-statistics-2026), [Janakiraman et al. 2016 meta-analysis](https://www.sciencedaily.com/releases/2016/06/160620140944.htm)

### F8. Label Clarity & Microcopy (completed)

**The highest-leverage fix in our toolkit — small text changes, enormous conversion swings:**

| Change | Metric | Lift | Source |
|--------|--------|------|--------|
| "Download" → "Price Guide" | CTR | **+620.9%** | VWO/PriceCharting (99.9% sig.) |
| Personalized vs generic CTA | Conversion | **+202%** | HubSpot (330K CTAs, 6 months) |
| Trimmed copy + clearer CTA (Humana) | CTR | **+192%** | MarketingExperiments |
| "Start Your Trial" → "Start My Trial" | Conversion | **+90%** | ContentFuel |
| Added "Instant Online Quote" button | Conversion | **+62%** | VWO/Consolidated Label |
| Generic → "Get a Free Quote" (ADT) | Lead conversion | **+60%** | VWO/ADT |
| "Join Us" → "Make Money Flipping Websites" | CTR | **+33.1%** | VWO/Empire Flippers |
| Navigation: "Resources" → "Help Center" | Task success | **+26 pp** (52→78%) | UXBeam tree test |
| Nav relabeling (Smart Pension) | Task success | **10%→80%** | Tree test |
| Descriptive vs "Click here" links | Conversion | +23% | A/B test data |
| "Add to Cart" → "Add to My Bag — Free Returns" | Add-to-bag | +15.6% | Microcopy study |
| Question-format vs statement labels | Form completion | +7.1% | 4,200 A/B tests |
| Aggregate microcopy optimizations | Checkout conversion | +14.2% | 120K transactions |
| Self-explanatory link text | Task success | **+40%** | NNGroup |
| Top-aligned labels (vs left-aligned) | Completion speed | **~2x faster** | Wroblewski/Penzo eye-tracking |

**Pattern:** Specific, benefit-oriented, first-person labels consistently crush vague generic ones. Typical lifts: 7-60% for modest changes, 100-600%+ when the original was severely misaligned with user intent.

**Sources:** [VWO case studies](https://vwo.com/resources/case-studies/), [HubSpot Smart CTA](https://whitehat-seo.co.uk/blog/inbound-marketing-convert-calls-to-action), [NNGroup information scent](https://www.nngroup.com/articles/3-ia-mistakes/), [Baymard form research](https://baymard.com/research-articles/inline-form-validation)
