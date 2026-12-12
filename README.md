# Legible

**Lighthouse for agentic commerce.** A benchmark for how well people and AI agents can shop online stores.

Stores now have two kinds of visitors — humans and AI agents. Legible measures how both experience a store, explains why each gets stuck, and fixes it for both. Whop is the flagship platform. On Bilt, we build an agentic shopping assistant on the Bilt Member MCP and Checkout, and benchmark agents against it.

> EEG/HACK — Dec 11-13, 2026, Bilt NYC. "Legible" is a working name.

## Three Deliverables

| # | Deliverable | What it does | Status |
|---|---|---|---|
| 1 | **Human benchmarking** | Foveacast (saliency) shows where the eye goes. Liquid D1 classifies element importance. TRIBE v2 predicts brain composites. Extended spatial metrics score clarity, focus, and engagement trends. | **Layers 1-2 working, Layer 3 scaffolded** |
| 2 | **Agentic benchmarking** | Hundreds of agents on String browsers shop the store across personas, models, and channels. Crowd analysis + Qwen "agent brain" explains the why via removal tests. | Designed, not implemented |
| 3 | **Agent MCP** | One-click MCP server for any Whop store. On Bilt: an agentic shopping assistant on the Bilt Member MCP + Checkout. | **Core implementation complete** |

**Priority if time runs out:** Deliverable 3 (MCP) > Deliverable 2 (swarm) > Deliverable 1 (human).

---

## Human Benchmarking Pipeline

Six layers, three run in parallel. Full playbook: [docs/workflows/human-benchmarking.md](docs/workflows/human-benchmarking.md).

```
URL
 │
 ▼
[Layer 1: Capture] ─────────────────────────── ~10-30s
 │
 ├──────────────────┬───────────────────┐
 ▼                  ▼                   ▼
[Layer 2: Gaze]  [Layer 3: Brain]  [Layer 4: Scroll] ── parallel
 ~2s (CPU)        ~30-60s (GPU)      ~instant
 │                  │                   │
 └──────────────────┴───────────────────┘
                    │
                    ▼
           [Layer 5: Compile] ─── ~5s (+ LLM diagnosis)
                    │
                    ▼
           [Layer 6: Store & Handoff]
```

### Layer 1 — Capture (`human/capture/`)

Produces 6 raw artifacts from a URL. No models, no GPU — just a browser + DOM queries + Whop API + Liquid D1 classification.

| File | What it does |
|---|---|
| `pipeline.py` | Orchestrator — `capture_page(url)` runs all steps, returns `CaptureResult` |
| `browser.py` | Playwright → String stealth browser (CDP), falls back to local Chromium |
| `sections.py` | Semantic DOM section extraction — `<section>`, headings, common class names → `Section[]` with bounding boxes |
| `elements.py` | Interactive element extraction — buttons, links, CTAs with bounding boxes |
| `whop_enrich.py` | Enriches elements from Whop API — matches hrefs to known funnel URLs (plans, checkout). Matched = `importance_prob=1.0` |
| `d1_classify.py` | Liquid D1 vision classification — scores untagged elements for purchase importance without heuristics |
| `scroll.py` | Smooth scroll recording — WebM video + `{timestamp_ms, scroll_y}` log at 100ms |
| `crops.py` | Full-page screenshot + per-section 240×320 crops for Foveacast input |
| `models.py` | Dataclasses: `Section`, `BoundingBox`, `InteractiveElement`, `SectionCrop`, `ScrollEntry`, `CaptureResult` |

**Element importance:** No heuristics. Whop funnel data tags known conversion elements (`source="whop_funnel"`, `importance_prob=1.0`). Liquid D1 3B with vision classifies everything else — returns a calibrated probability (0–1) per element, zero output tokens, ~200ms per decision.

### Layer 2 — Gaze Prediction (`human/inference/`, `human/analysis/`)

Foveacast (MSI-Net fine-tuned on UEyes, MIT license) predicts where human eyes go at 1s, 3s, and 7s viewing windows. ~50ms per crop on CPU.

| File | What it does |
|---|---|
| `inference/foveacast_runner.py` | ONNX inference — downloads INT8 models on first use, caches under `~/.cache/foveacast/` |
| `analysis/saliency.py` | Per-section scoring: CTA gaze detection, appeal score, extended spatial metrics (entropy, focus ratio, hotspot count, spatial balance, attention retention, clarity score) |
| `analysis/recommendations.py` | Rule-based fix recommendations from gaze patterns, CTA visibility, element placement |
| `visualization/heatmap.py` | Warm-palette overlay (black → red → yellow → white) blended onto screenshots |

**Extended metrics (new):** Each window result now includes entropy (attention scatter), focus ratio (% of area holding 80% of attention), hotspot count, top/bottom and left/right balance, edge/center attention. Cross-window: attention retention (7s/1s), engagement trend, visual complexity, clarity score.

### Layer 3 — Brain Composites (`human/analysis/`) [scaffolded, needs GPU]

TRIBE v2 predicts cortical response from the scroll video. Parcellated into 4 composites via HCP-MMP1 or Schaefer 2018.

| File | What it does |
|---|---|
| `analysis/atlas.py` | HCP-MMP1 atlas loading with Schaefer fallback, builds boolean masks for 4 composites |
| `analysis/composites.py` | Extract, z-score, smooth composite timeseries from raw (T, 20484) vertex predictions |
| `analysis/section_mapper.py` | Maps TRIBE timesteps → scroll positions → page sections via scroll log |
| `analysis/weak_moments.py` | Detects drops >1σ for ≥2s, classifies into 6 diagnostic patterns with canned diagnoses |
| `analysis/consumer_behavior.py` | Bridge from cortical composites to actionable consumer psychology and page elements |

**Weak moment patterns:** "Focus drifted" (attention low), "Not processing detail" (engagement low), "Deliberating but not valuing" (reward low + decision high), "Skimming past" (reward + attention low), "Cognitive overload" (decision high, all else low), "Dead zone" (all low).

### Layer 4 — Scroll & Dwell [computed from Layer 1 logs]

Pure computation from scroll log + section bounding boxes. Signals: fast scroll-through, slow reading, pauses, back-scrolling, quick exit. No separate module yet — feeds into Layer 5 compilation.

### Layer 5 — Behavior Compilation [designed, not built]

Merges gaze + brain + scroll into unified per-section behavior profiles. Scores: `gaze_score` (0.5×CTA visibility + 0.3×focus + 0.2×time-to-notice), `brain_score` (weighted composites), `scroll_score` (base 50 + modifiers), `overall = 0.35×gaze + 0.40×brain + 0.25×scroll`. LLM diagnosis per section.

### Layer 6 — Outputs [designed, not built]

Artifacts → Postgres + Blobs → Dashboard. Full spec: [docs/workflows/data-compilation.md](docs/workflows/data-compilation.md).

---

## Detectable Problems

### Foveacast — Gaze Prediction (1s / 3s / 7s)

| # | Problem | Signal |
|---|---------|--------|
| 1 | **CTA Invisibility** | CTA receives zero saliency at 1s and 3s |
| 2 | **Delayed CTA Discovery** | CTA salient at 7s but not 1s/3s |
| 3 | **Hero Image Dominance** | Hero captures >80% saliency, starving CTA |
| 4 | **Competing Focal Points** | Two+ near-equal saliency regions at 1s |
| 5 | **F/Z-Pattern Violation** | Scattered saliency, no dominant anchor |
| 6 | **Banner Blindness** | Ad-shaped regions at zero saliency despite real content |
| 7 | **Trust Signal Invisibility** | Trust badges/return policy at zero saliency |
| 8 | **Social Proof Burial** | Reviews salient only at 7s or never |
| 9 | **Visual Clutter** | High heatmap entropy — gaze everywhere, no focus |

### Liquid D1 3B — Element Classification

| # | Problem | Signal |
|---|---------|--------|
| 1 | **Bad Microcopy** | CTA text scored low conversion relevance |
| 2 | **Value Proposition Absence** | No above-fold element communicates *why this product* |
| 3 | **Information Hierarchy Inversion** | Secondary info visually outweighs primary |
| 4 | **Choice Overload** | 7+ selectable options visible simultaneously |
| 5 | **Pricing Confusion** | Hidden prices, too many tiers, no comparison table |
| 6 | **Missing Trust Signals** | No refund policy, no guarantee near CTA |
| 7 | **Dark Pattern Detection** | Confirmshaming, fake urgency, pre-checked add-ons |
| 8 | **Accessibility Violations** | CTA contrast below 4.5:1, touch targets <44px |

### Cross-Model (Foveacast + D1)

| # | Diagnosis | How |
|---|-----------|-----|
| 1 | **"Present but Invisible"** | D1 finds content exists → Foveacast shows zero saliency → fix is repositioning |
| 2 | **Optimal Page Length** | Saliency decay + D1 semantic content at decay point → "loses users after section X" |

---

## MCP Server (`mcp/`)

A hosted MCP server that gives any AI agent structured access to a Whop store.

| File | What it does |
|---|---|
| `src/store-server.ts` | MCP tools: `search_products`, `list_plans`, `get_plan`, `get_reviews`, `get_policies`, `create_checkout_link` |
| `src/handler.ts` | Streamable HTTP handler for Netlify Functions |
| `src/whop.ts` | Whop API client with pagination, caching, result caps |
| `src/agents-md.ts` | Auto-generates `agents.md` / `llms.txt` install snippets |
| `src/bilt-replay.ts` | Record/replay MCP proxy — caches real Bilt reads, mocks all writes |
| `src/bilt-auth.ts` | Bilt OAuth 2.1 + PKCE phone-code sign-in |
| `netlify/functions/store-mcp.ts` | Netlify Function entrypoint |
| `test/` | Store, Whop API, Bilt replay, and live smoke tests |

## Bilt Shopping Assistant (`assistant/`)

Claude-powered shopping assistant on the Bilt Member MCP + Checkout.

| File | What it does |
|---|---|
| `src/agent.ts` | Claude loop with manual tool gating — every write requires explicit member confirmation |
| `src/checkout.ts` | Bilt Checkout SDK: OAuth client-credentials, hosted session, status polling, mock mode |
| `src/cli.ts` | Terminal chat interface |
| `test/` | Agent loop test + Checkout client test |

---

## Key Technical Decisions

| Decision | Choice | Why |
|---|---|---|
| Saliency model | Foveacast (MSI-Net on UEyes) | No GPU, 3 temporal windows, MIT license, trained on real eye-tracking |
| Element importance | Whop funnel data + Liquid D1 3B | No heuristics — funnel data for known targets, D1 vision for everything else |
| Brain model | TRIBE v2 (CC BY-NC) | 20K+ cortex vertices, won Algonauts 2025. Honest framing: cortical response, not engagement |
| Agent interpretability | Qwen 7B + removal tests | Open-weight enables attribution; removal = causal evidence |
| Safety | Agents get checkout **links**, never pay | Hard rule across Whop and Bilt |
| Bilt writes | Mocked in benchmarks | Six write tools require explicit member OK |

## GPU Stack (H200 141 GB)

| Model | VRAM | Role |
|---|---|---|
| TRIBE v2 | ~30 GB | Brain composites (Layer 3) |
| Liquid D1 3B | ~6 GB | Element classification |
| Foveacast | CPU only | Gaze prediction (57 MB ONNX) |
| Qwen 7B (optional) | ~16 GB | Agent brain interpretability |
| **Total** | **~52 GB** | |

## Science Claims Policy

- TRIBE predicts "how the average brain would process this page" — not engagement, not conversions
- Foveacast predicts where eyes go, not where people click (saliency ≠ intent)
- NAcc (the validated purchase-prediction region) is absent from TRIBE's cortex output
- Composite weights are tunable starting points, **not validated**
- Never say "mind reading", "guaranteed conversions", or call TRIBE "eye-tracking"

---

## Setup

```bash
# Install dependencies
npm install
pip install -r human/requirements.txt
playwright install chromium

# Set up credentials
cp .env.example .env.local
# Add: ANTHROPIC_API_KEY, WHOP_API_KEY, LIQUID_API_KEY, STRING_API_KEY, etc.

# Run the human benchmarking demo (Layers 1 + 2, no GPU needed)
streamlit run human/app.py

# Run Whop MCP server locally
cd mcp && npm run dev

# Run Bilt assistant (live, requires Bilt account)
cd mcp && node src/bilt-auth.ts login
cd assistant && npm run chat

# Run Python tests
pytest human/tests/
```

## Docs

| File | What it is |
|---|---|
| [docs/project-context.md](docs/project-context.md) | **Source of truth:** product, architecture, stack, pitch, risks, open questions |
| [docs/workflows/human-benchmarking.md](docs/workflows/human-benchmarking.md) | Playbook: 6-phase human pipeline (capture → gaze → brain → scroll → compile → output) |
| [docs/workflows/data-compilation.md](docs/workflows/data-compilation.md) | Playbook: raw data → dashboard artifacts pipeline |
| [docs/workflows/swarm-orchestration.md](docs/workflows/swarm-orchestration.md) | Playbook: agent swarm dispatch and crowd analysis |
| [docs/workflows/agent-brain.md](docs/workflows/agent-brain.md) | Playbook: Qwen attribution, hesitation, removal tests |
| [docs/deep-research.md](docs/deep-research.md) | 18-agent deep research: TRIBE validation, saliency models, fix-loop evidence |
| [docs/tribe-features.md](docs/tribe-features.md) | 21 TRIBE v2 brain-composite detections (requires GPU) |
| [docs/bilt-track.md](docs/bilt-track.md) | Bilt Track guide summary and integration plan |
| [docs/plans.md](docs/plans.md) | Running plan: Bilt direction, frictionless definition, brain status |
| [docs/chat-history.md](docs/chat-history.md) | Decision log |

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

## Tracks

Whop (anchor), Bilt Track, Grand Prize, Forward Deployed (Peri), Best UI/UX (Vert), String, Netlify.
