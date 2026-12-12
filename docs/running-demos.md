# Running the Demos

Legible has three runnable demos: the **Human Benchmark** Streamlit app, the **Whop MCP Server**, and the **Bilt Shopping Assistant**. This guide covers setup and running each one.

## Prerequisites

- **Node.js** >= 23.6 (for MCP and Assistant)
- **Python** >= 3.11 (for Human Benchmark)
- **Chromium** (installed via Playwright for page capture)
- **GPU** (optional): CUDA-capable GPU for real TRIBE v2 inference. Without GPU, the app uses synthetic brain data and still runs the full consumer behavior pipeline.

## 1. Install Everything

```bash
# From the repo root:

# Node dependencies (MCP + Assistant)
npm install

# Python dependencies (Human Benchmark)
pip install -r human/requirements.txt

# Playwright browser (required for page capture)
playwright install chromium
```

## 2. Credentials

Copy the example env file and fill in your keys:

```bash
cp .env.example .env.local
```

| Key | Required for | Notes |
|-----|-------------|-------|
| `WHOP_API_KEY` | MCP Server | Whop API key for store data |
| `ANTHROPIC_API_KEY` | Bilt Assistant | Claude API key |
| `LIQUID_API_KEY` | Human Benchmark (D1) | Liquid AI API key. Without it, D1 classification uses defaults — the demo still runs. |
| `STRING_API_KEY` | Agent Benchmark | String browser API for agent swarm. Not needed for demos. |
| `BILT_CLIENT_ID` / `BILT_CLIENT_SECRET` | Bilt Assistant | Bilt Checkout staging credentials |

---

## Demo 1: Human Benchmark (Streamlit)

The main demo. Analyzes any webpage with gaze prediction, brain composites, and 45 UX detections.

### Run

```bash
streamlit run human/app.py
```

Opens at `http://localhost:8501`. Enter a URL and click **Analyze**.

### What it does

1. **Layer 1** — Captures the page with Playwright, extracts sections and interactive elements, generates section crops
2. **Layer 2** — Runs Foveacast gaze prediction at 1s/3s/7s viewing windows on each crop
3. **Layer 3** — Runs TRIBE v2 brain composites (GPU) or synthetic fallback, then consumer behavior analysis
4. **Diagnosis** — Runs all 45 detection rules across 5 modules (Foveacast, D1, cross-model, TRIBE, TRIBE cross-model)

### Output

- Overall gaze score (0-100) + grade (A-F)
- Buying readiness score + friction score from brain data
- Consumer behavior analysis per section (emotion, buying signal, element attributions)
- Brain dead zones (weak moments)
- Composite timeline + radar visualizations
- Categorized recommendations (Structure, Visual Hierarchy, Engagement, CTA, Trust, Decision, Attention, Reward, etc.)
- Gaze heatmaps per section at 1s/3s/7s
- Full-page screenshot + raw section/element data

### Without GPU

Layer 3 falls back to synthetic brain data. You'll see a caption noting this. Consumer behavior interpretation still runs — the signals are demonstrative rather than real. Layers 1 and 2 (capture + gaze) are unaffected and run on CPU.

### Without LIQUID_API_KEY

D1 element classification uses defaults (`importance_prob=0.5`, `conversion_score=3`). The D1 semantic analysis also uses neutral defaults. Everything still runs.

---

## Demo 2: Whop MCP Server

A hosted MCP server that gives any AI agent structured access to a Whop store's products, plans, reviews, and checkout.

### Run locally

```bash
cd mcp
npm run dev
```

Starts an HTTP server on `http://localhost:8787`. Each store gets its own MCP endpoint:

```
http://localhost:8787/mcp/<store-slug>
```

### Connect an agent

Point any MCP-compatible agent at the endpoint. The server exposes these tools:

| Tool | What it does |
|------|-------------|
| `search_products` | Full-text search across store products |
| `list_plans` | List purchasable plans with pricing |
| `get_plan` | Get plan details by ID |
| `get_reviews` | Paginated store reviews |
| `get_policies` | Store policies (refund, terms, etc.) |
| `create_checkout_link` | Generate a checkout URL (agent never pays) |

### Production deployment

The MCP server is deployed to Netlify at `https://legibleperi.netlify.app/mcp/<store-slug>`.

```bash
# Deploy to production
npx netlify-cli deploy --prod --filter @legible/mcp
```

### Tests

```bash
cd mcp

# Unit tests
npm test

# Live smoke test against a real store
npm run smoke <store-slug>

# Test store route resolution
npm run smoke:resolve
```

---

## Demo 3: Bilt Shopping Assistant

A Claude-powered terminal chat assistant for Bilt members. Uses the Bilt Member MCP for account data and Bilt Checkout for payments.

### Sign in to Bilt

```bash
cd mcp
node src/bilt-auth.ts login
```

This runs the Bilt OAuth phone-code flow and saves a refresh token to `.env.bilt-tokens`.

### Run the assistant

```bash
cd assistant
npm run chat
```

This starts an interactive terminal chat. The assistant can:

- Read your Bilt points, Bilt Cash, tier, and earning history
- Browse dining reservations and fitness classes
- Look up travel transfer partners and bonuses
- Search Whop store products and create checkout links
- Create checkout sessions through Bilt Checkout (staging)

**Safety:** Every write operation (reservations, fitness bookings, card freeze) requires explicit confirmation in the chat.

### Replay mode (no Bilt account needed)

```bash
# First, record a cassette from a real session:
cd mcp
node src/bilt-replay-cli.ts record cassette.json

# Then replay without touching Bilt:
cd assistant
npm run chat -- --replay ../cassette.json
```

In replay mode, all Bilt reads come from the cassette file and all writes are mocked. No credentials needed.

### Tests

```bash
cd assistant
npm test
```

Tests use fake Claude responses, fake Bilt data, and fake Checkout — no API keys required.

---

## Other CLI Tools

### Agent Benchmark Runner

```bash
python -m bench.run \
  --channels mcp \
  --repeats 2 \
  --model claude-sonnet-5-5 \
  --summary bench/results/mcp-sonnet-5-5
```

Runs agent swarm across tasks, channels, models, and repeats. Outputs `runs.jsonl` + `report.{md,json}`.

### Agent Brain (Qwen Attribution)

```bash
# Freeze a page into a snapshot
python -m brain.snapshot --url https://whop.com/store/ --out snap.json

# Run the full attribution pipeline
python -m brain.run --snapshot snap.json --task "Buy the monthly plan" --out out/

# Test if Qwen-found edits transfer to Claude
python -m brain.transfer --result result.json --snapshot snap.json --n 10 --out transfer.json
```

### Bench-to-Brain Adapter

```bash
python -m bench.to_brain --run run.json --out dir/
```

Picks the decision step from a benchmark run and formats inputs for `brain.run`.

---

## Running Tests

```bash
# All Python tests
pytest human/tests/

# All Node tests (MCP + Assistant)
npm test

# TypeScript type-check
npm run typecheck
```

---

## Quick Start (Minimal)

If you just want to see the main demo with zero API keys:

```bash
pip install -r human/requirements.txt
playwright install chromium
streamlit run human/app.py
```

Enter any public URL. Layers 1+2 work fully. Layer 3 uses synthetic brain data. D1 classification uses defaults. No GPU, no API keys needed — you get gaze heatmaps, appeal scores, and 25+ gaze/structural detections.
