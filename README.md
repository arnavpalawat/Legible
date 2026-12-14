# Legible

[![Legible demo video](https://img.youtube.com/vi/FmQnL2u06YQ/maxresdefault.jpg)](https://www.youtube.com/watch?v=FmQnL2u06YQ)

**[Watch the demo video](https://www.youtube.com/watch?v=FmQnL2u06YQ)**

**Lighthouse for agentic commerce.** A benchmark for how well people and AI agents can shop online stores.

Stores now have two kinds of visitors — humans and AI agents. Legible measures how both experience a store, explains why each gets stuck, and fixes it for both. Whop is the flagship platform. On Bilt, we build an agentic shopping assistant on the Bilt Member MCP and Checkout, and benchmark agents against it.

> EEG/HACK — Dec 11-13, 2026, Bilt NYC. "Legible" is a working name.

🏆 **Results:** 1st place, Whop track · 2nd place overall · 2nd place, Vert track (Best UI/UX) · 4× finalist

## Three Deliverables

| # | Deliverable | What it does | Status |
|---|---|---|---|
| 1 | **Human benchmarking** | Foveacast (saliency) shows where the eye goes. Liquid D1 classifies element importance. TRIBE v2 predicts brain composites. 45 detection rules across 5 modules. Unified scan result JSON. | **Layers 1-6 working (Layer 3 GPU or synthetic fallback)** |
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
| `competitor.py` | Competitor intelligence — fetches rival Whop stores, compares pricing/trials/reviews/members/plans, emits findings |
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
| `analysis/recommendations.py` | `diagnose_page_v2` — integrates all 5 detection modules (45 rules) into scored recommendations |
| `analysis/detections/` | Detection modules: `foveacast_rules.py` (12), `d1_rules.py` (10), `cross_model.py` (3), `tribe_rules.py` (16), `tribe_cross_model.py` (4) |
| `visualization/heatmap.py` | Warm-palette overlay (black → red → yellow → white) blended onto screenshots |
| `output/scan_result.py` | Unified JSON scan result — all layer measurements in one file, no interpretation |

**Extended metrics (new):** Each window result now includes entropy (attention scatter), focus ratio (% of area holding 80% of attention), hotspot count, top/bottom and left/right balance, edge/center attention. Cross-window: attention retention (7s/1s), engagement trend, visual complexity, clarity score.

### Layer 3 — Brain Composites (`human/analysis/`) [working, GPU or synthetic fallback]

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

### Layer 5 — Behavior Compilation [working]

Merges gaze + brain + scroll into unified per-section behavior profiles. Scores: `gaze_score` (0.5×CTA visibility + 0.3×focus + 0.2×time-to-notice), `brain_score` (weighted composites), `scroll_score` (base 50 + modifiers), `overall = 0.35×gaze + 0.40×brain + 0.25×scroll`.

### Layer 6 — Outputs [working]

Produces a single `scan_result.json` with all layer measurements (capture, gaze, brain, scroll, scores) — pure data, no interpretation. Plus full-page heatmap overlays and per-section crops. Full spec: [docs/workflows/data-compilation.md](docs/workflows/data-compilation.md).

---

## Detectable Problems (45 total)

Five detection modules, all implemented and runnable. Full TRIBE detection specs: [docs/tribe-features.md](docs/tribe-features.md).

### Foveacast — Gaze Prediction (12 detections)

| # | Problem | Signal |
|---|---------|--------|
| 1 | **F/Z-Pattern Violation** | Scattered 1s attention, no clear scan path |
| 2 | **Banner Blindness** | Banner-shaped region at zero saliency despite content |
| 3 | **Delayed CTA Discovery** | CTA only seen at 7s, missed at 1s and 3s |
| 4 | **Hero Image Dominance** | Hero captures all attention, CTA gets none |
| 5 | **Price-to-CTA Path Fragmentation** | High entropy between price and CTA elements |
| 6 | **Trust Signal Invisibility** | Trust badges at zero saliency |
| 7 | **Mobile Fold Misallocation** | Above-fold saliency on non-interactive regions |
| 8 | **Competing Focal Points** | 3+ hotspots at first glance |
| 9 | **Social Proof Burial** | Reviews only visible at 7s |
| 10 | **Severe Scroll Decay** | Last section saliency < 10% of first |
| 11 | **Microcopy Blindness** | Small text near CTA at zero saliency |
| 12 | **Navigation Trap** | Nav captures > 30% of first-glance attention |

### D1 Rule-Based — Structural Analysis (10 detections)

| # | Problem | Signal |
|---|---------|--------|
| 1 | **Choice Overload** | 7+ interactive elements in one section |
| 2 | **Checkout Friction** | Excessive form inputs or account creation |
| 3 | **Small Touch Targets** | Interactive elements below 44px |
| 4 | **Excessive Line Length** | Section width > 900px (> 75 chars per line) |
| 5 | **Product Variant Confusion** | Variant links navigating away from page |
| 6 | **Cross-Sell Overload** | 3+ recommendation sections |
| 7 | **Pricing Confusion** | 6+ pricing elements in one section |
| 8 | **Missing Trust Near CTA** | No trust elements within 200px of high-score CTAs |
| 9 | **Orphaned Product Context** | Image sections with no adjacent text |
| 10 | **Layout Shift Risk** | Images without explicit dimensions |

### Cross-Model — Foveacast + D1 (3 detections)

| # | Diagnosis | How |
|---|-----------|-----|
| 1 | **Information Present but Invisible** | D1 says content exists, Foveacast shows zero gaze |
| 2 | **Content Past Attention Cliff** | Saliency decay + D1 semantic content below the cliff |
| 3 | **Dark Pattern Attracting Attention** | D1 detects dark patterns in high-attention areas |

### TRIBE v2 — Brain Composites (16 detections, GPU or synthetic)

| # | Problem | Signal |
|---|---------|--------|
| 1 | **Decision Conflict** | High DLPFC+ACC, low Reward — choice paralysis |
| 2 | **Trust Deficit** | High Decision, low Reward — brain perceives risk |
| 3 | **Reward Anticipation Failure** | Flat Reward during product viewing |
| 4 | **Cognitive Overload Spike** | DLPFC spike + Engagement drop |
| 5 | **Attention Network Exhaustion** | Attention decays faster than expected over page |
| 6 | **Emotional Flatline** | Engagement at baseline throughout |
| 7 | **Price Pain Response** | Decision spike at price without Reward |
| 8 | **Anchoring Failure** | No Reward response to crossed-out prices |
| 9 | **Fake Urgency Detected** | Decision active + no Reward = manipulation detected |
| 10 | **Auto-Scroll** | Visual cortex active, attention networks dropped |
| 11 | **Reward Decay** | Reward habituates across product sections |
| 12 | **Visual Expectation Violation** | Unexpected engagement spike mid-page |
| 13 | **Post-CTA Hesitation** | High Decision at CTA without Reward resolution |
| 14 | **DMN Intrusion** | All task-positive networks suppressed — mind wandering |
| 15 | **Audio-Visual Conflict** | Engagement oscillation from competing modalities |
| 16 | **Section-Transition Disorientation** | Attention spikes at section boundaries |

### TRIBE Cross-Model — TRIBE + Foveacast + D1 (4 detections)

| # | Diagnosis | How |
|---|-----------|-----|
| 1 | **Looks Good, Doesn't Convert** | Strong gaze + Reward, but Decision never resolves. D1 identifies what's missing. |
| 2 | **Info Invisible (Brain Confirmed)** | D1 content exists + zero gaze + TRIBE confirms trust deficit |
| 3 | **Dark Pattern Brain Impact** | D1 detects patterns, TRIBE scores neural response as genuine vs manipulation |
| 4 | **Optimal Page Length (Enhanced)** | Gaze decay + brain exhaustion + D1 content past the cliff |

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

## WhopBench Stores

Four pre-registered Whop stores used for agent benchmarking. Ground truth was recorded before any agent run.

| Store | Slug | Site |
|---|---|---|
| CodeMentor Elite | `codementor-elite` | [codementor-elite.whop.site](https://codementor-elite.whop.site/) |
| GlowUp Fitness | `glowup-fitness` | [glowup-fitness.whop.site](https://glowup-fitness.whop.site/) |
| CryptoVault Signals | `cryptovault-signals` | [cryptovault-signals.whop.site](https://cryptovault-signals.whop.site/) |
| DesignForge Pro | `designforge-pro` | [designforge-pro.whop.site](https://designforge-pro.whop.site/) |

Tasks and expected answers: `bench/tasks/whop_checkout.json`.

---

## Key Technical Decisions

| Decision | Choice | Why |
|---|---|---|
| Browser | String stealth browser (CDP) | Anti-detection for Whop pages; falls back to local Chromium without `STRING_API_KEY` |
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

## Quick Start

```bash
# Install
npm install
pip install -r human/requirements.txt
playwright install chromium
```

### Human Benchmark (main demo — no API keys needed)

```bash
streamlit run human/app.py
```

Opens at `localhost:8501`. Enter any URL, click Analyze. All 6 layers run. Layer 3 uses synthetic brain data without GPU. D1 uses defaults without `LIQUID_API_KEY`. Output: gaze heatmaps, appeal/flow/human scores, brain composites per section, weak moments, and a unified `scan_result.json` with all raw measurements.

### Whop MCP Server

```bash
cd mcp && npm run dev
# → http://localhost:8787/mcp/<store-slug>
```

Requires `WHOP_API_KEY` in `.env.local`.

### Bilt Shopping Assistant

```bash
cd mcp && node src/bilt-auth.ts login   # Bilt OAuth sign-in
cd assistant && npm run chat             # Interactive terminal chat
```

Or use replay mode (no Bilt account): `npm run chat -- --replay ../cassette.json`

### Competitor Comparison

Compare a store against competitors to surface pricing gaps, missing trials, and social proof deficits:

```bash
python -m suggest.build --page https://codementor-elite.whop.site/ \
  --human scan_result.json \
  --competitor-id glowup-fitness --competitor-id cryptovault-signals \
  --out suggestions.json
```

Requires `WHOP_API_KEY`. Competitor findings merge into the same suggestion layer as gaze/brain/agent findings.

### Tests

```bash
pytest human/tests/           # Python
npm test                      # Node (MCP + Assistant)
npm run typecheck             # TypeScript
```

Full setup and demo guide: **[docs/running-demos.md](docs/running-demos.md)**

## Docs

| File | What it is |
|---|---|
| [docs/running-demos.md](docs/running-demos.md) | **How to run:** setup, all three demos, CLI tools, testing |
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
