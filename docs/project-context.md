# Project context (handoff for other Claude sessions)

> **Read this first.** This file holds everything one Claude session learned while planning this project. Read it before you write code or pitch copy.
>
> - **Status labels:** "Verified" means checked in docs, the Whop OpenAPI spec or the event site. "Unverified" means assumed and still needing a test. "Decision" means the team chose it. Don't present unverified items as facts.
> - **Gaps:** if a decision you need isn't here, ask the human. Don't invent one.
> - **Date:** this file is current as of **Dec 11, 2026**, kickoff day.
> - **Name:** "Legible" is a **working name** only.

---

## 0. TL;DR

**Legible** is **a benchmarking tool for how well people and AI agents can shop online stores** ("Lighthouse for agentic commerce"; Lighthouse is Google's site-scoring tool). Stores now have two kinds of visitors. Legible measures how both of them experience a store, explains *why* each one gets stuck, and fixes it for both.

### The three deliverables (decision, Dec 11)

| # | Deliverable | What it does | Main tracks |
|---|---|---|---|
| 1 | **Human benchmarking** | Predicts how people experience a store: a UI **saliency** model for where the eye goes, and Meta's **TRIBE v2** for when engagement rises or drops. Scores **appeal** (first impression) and **flow** (landing → checkout), with weak moments mapped to page sections | Grand Prize, UI/UX |
| 2 | **Agentic benchmarking** | A **swarm of hundreds of agents on String browsers** shops the store, across a grid of persona × model × channel × task. We analyze them as a crowd: success, turns, tokens and time; an agent funnel; click heatmaps; failure types. The Qwen **"agent brain"** with removal tests explains why | String, Grand Prize, Bilt (as the gap report) |
| 3 | **Agent MCP** | Makes a store usable by agents directly. One-click MCP server for any Whop store (catalog, plans, policies, checkout link). On Bilt: **pay with Bilt** in the same per-store MCP (`checkout_with_bilt`, `bilt_checkout_status`; Bilt Checkout staging) | Whop, Bilt |

**How they connect:**
- **Deliverable 3 is a channel inside deliverable 2.** The benchmark compares agents over MCP with agents in a browser, so the MCP's value shows up as a number.
- **Whop data feeds all three.** The funnel and cancellations pick the pages to test. The catalog generates tasks with known answers and fills in the MCP's tools.
- **The fix loop is how we show improvement.** Readable page edits are re-scored on 1 and 2. It isn't a separate deliverable.

**Priority if something has to give:**
1. Deliverable 3, which carries the Whop and Bilt tracks.
2. Deliverable 2, the most original idea and the best use of String.
3. Deliverable 1, which can be pre-computed for the demo.

**Platforms:**
- **Whop** is the flagship, with the deepest integration (the Whop rubric gives 8/25 to API depth).
- **Shopify** is a comparison point, since its stores already ship MCP.
- **Bilt** is built into Legible: pay-with-Bilt tools in the store MCP, a Bilt benchmark channel, and the gap report (`docs/bilt-gaps.md`). See `docs/bilt-track.md`.

"WhopBench" below means the Whop slice of the general benchmark.

**Pitch line:** "Your store has two kinds of visitors now. We show you how both of them see it, and fix it for both." Swarm version: "We sent AI shoppers into your store through the browser and through its MCP. Same success in half the steps, with a seventh of the tokens." (Measured Dec 12 on the production MCP: 22 runs per channel, one model, claude-sonnet-5-5, 100% success on both; median turns 2 vs 4.5, tokens 11.8k vs 78.9k, time 7.4s vs 14.3s, cost $0.28 vs $1.02 total. Source: `bench/results/mcp-vs-browser-sonnet-5-5-prod.md`. Small n, one model, our test stores: say that if asked.)

---

## 1. The event (verified on hack.nyueeg.org)

- **What:** EEG/HACK, Dec 11–13, 2026, at the Bilt NYC office, 837 Washington St. About 150 student builders. Teams of up to 4.
- **Schedule:**
  - Build starts Friday at 8pm.
  - Devpost submission is due **Sunday at 8:00am**, with a **3-minute demo video**.
  - Judges shortlist 10–15 teams from the videos.
  - In-person judging runs 10am–12pm Sunday.
- **Tracks:** a project can enter any number of them.

| Track | Prize | Judges | Our angle |
|---|---|---|---|
| Grand Prize | $3,500 for 1st; top performers get Bilt interviews | EEG + a guest judge | The whole product; the video decides it |
| **Bilt Track** | $1,500 for 1st | Bilt's CTO + engineers | Build a working slice of a Bilt product that doesn't exist yet, using the **Bilt Member MCP** (production) and **Bilt Checkout** (staging). Judged on: a real member problem, working end to end, and whether Bilt would build it. Bonus for naming what the MCP/Checkout is missing. Our build: pay with Bilt inside Legible's per-store MCP, a benchmark of AI shoppers paying with Bilt (proof), and `docs/bilt-gaps.md` (bonus). The standalone concierge was dropped on Dec 12. See `docs/bilt-track.md` |
| **Best Use of Whop** | $1,000 / $750 / $250; Whop interview for 1st | Whop university team | Anchor track. Rubric out of 25: API integration 8, execution 6, problem/user 5, monetization 3, demo 3 |
| Forward Deployed (Peri) | Top 3 meet hiring teams at Peri's partners (Cognition, Magic, Ephemeral, etc.) | Not listed | Must consult a **real business** during the event. Submit the business name, the person's name and role, and evidence |
| Best UI/UX (Vert) | $600 / $400; interview with Vert | Vert co-founder + CTO | A polished dashboard. Replaced the Consumer App track; no retention-loop rule |
| Best Use of String | Dinners (any restaurant / Sunn's / La Palapa) | String engineers | The stealth browser runs our browser agents and records page journeys |
| Netlify | $500 for 1st and 2nd | Not listed | Hosting, Functions, Blobs, scheduled jobs, AI Gateway, database |

**Decision:** time isn't a constraint for planning. Build the full product described here.

---

## 2. The problem

- **Whop creators** sell paid memberships: courses, communities, software, trading groups. They're mostly small teams with no designer.
- **The human gap:** Whop's analytics show *where* buyers drop off (funnel steps, cancellations, cohorts) but not *why*.
- **The agent gap:**
  - AI agents increasingly research and buy for people.
  - Shopify made every store agent-ready: WebMCP tools on storefronts and checkout, plus Catalog, Cart, Checkout and Order MCP servers.
  - Shopify reported that WebMCP checkout was 2.7× faster and 58% cheaper than browser automation, and succeeded 60 of 60 times against 56 of 60. These are Shopify's own numbers ([source](https://letsdatascience.com/news/shopify-details-lessons-from-shipping-webmcp-tools-to-storef-2575e6b4), [Shopify agent docs](https://www.shopify.dev/docs/agents)).
  - **Whop has no equivalent** (as far as we found, unverified). Agents shopping a Whop store have to scrape it.

---

## 3. The product: three deliverables

Section 3.1 is the shared data layer. Sections 3.2–3.6 are the three deliverables. Section 3.7 is the fix loop that re-scores them.

### 3.1 Shared: Whop data layer (the "where")
- **Funnel:** where buyers drop off, from `GET /stats/time_series/funnel` (`stats:read`).
  - Takes ordered `steps` (2–10) and a `conversion_window`.
  - Event types include `page_view` (including Whop store views) and `checkout_start`.
- **Cancellations:** `GET /memberships?status=canceled` (`member:basic:read`).
  - Fields: `canceled_at`, `cancel_option` (the reason picked), `cancellation_reason` (free text), `cancel_at_period_end`, `most_recent_action`.
- **Cohorts:** retention by cohort, from `GET /stats/{metric}/cohorts` (`stats:read`), by day, week or month.
- **Store catalog:** `GET /products`, `GET /plans`, `GET /reviews`, `GET /experiences` (paths verified in the spec; permission scopes not yet checked).
- **Output:** the pages and steps to analyze first, plus the cancellation reasons, which are used as context for rewrites.

### 3.2 Deliverable 1: human benchmarking (appeal + flow + behavior)

The human pipeline captures, analyzes, and compiles **all observable user behaviors** for a store page. It runs two parallel analysis branches after capture, then compiles every signal into a unified per-section behavior profile. The full playbook is `docs/workflows/human-benchmarking.md`.

#### Capture (String browser)
- Full-page screenshot (PNG), scroll journey video (WebM), DOM sections with bounding boxes, scroll log (100ms resolution), and **interactive elements** (buttons, links, CTAs with bounding boxes).

#### Branch A — Gaze prediction (Foveacast, no GPU)
- **Model: Foveacast** — MSI-Net (~25M params) fine-tuned on UEyes (1,980 UI screenshots, 62 participants, real eye-tracking). MIT licensed. Runs via ONNX (~57 MB FP16).
- **Three viewing windows:** 1s (first glance), 3s (scanning), 7s (full viewing). Each produces a 240×320 saliency heatmap normalized [0, 1].
- Run per-section screenshot crops through all three models.
- **Key metric per section:** does gaze hit the CTA? Computed by overlap between high-saliency regions and known interactive element bounding boxes.
- **Appeal score** uses the 1s model on the landing page. **Flow detail** uses 3s/7s models per section.
- Code: [github.com/khawkins98/foveacast-training](https://github.com/khawkins98/foveacast-training).
- **Saliency ≠ clicks:** predicts where users *look*, not where they click. But if they don't see the CTA, nothing else matters.

#### Branch B — Brain composites (TRIBE v2 + HCP-MMP1 parcels, GPU)
- TRIBE v2 predicts fMRI response: **T × 20,484 cortical vertices** (fsaverage5) from video, audio and text.
- Encoders: LLaMA 3.2-3B, V-JEPA2-Giant, Wav2Vec-BERT. ~28–32 GB GPU. License: **CC BY-NC**.
- Raw vertices are parcellated via **HCP-MMP1** (Glasser 2016, 360 parcels; requires resampling to fsaverage5) or **Schaefer 2018** (zero-friction fallback, 7 networks native in nilearn) into **four composite scores per timestep:**

| Composite | HCP-MMP1 parcels | What it measures |
|-----------|-----------------|-----------------|
| **Attention** | FEF, LIPv/d, VIP, MIP, AIP, IPS1, 7Am/Pm/PL/AL (DAN) + TPOJ1-3, PFm, PGi/s (VAN) + 46, p9-46v | Focused + stimulus-driven + executive attention |
| **Engagement** | V1-V4, MT/MST, FFC (faces), PHA1-3 (scenes), VVC (objects) | Sensory processing intensity across visual hierarchy |
| **Reward** | 10r/v/d, OFC, pOFC, 11l, 13l, 25, s32/p32, a24/p24, 9m | vmPFC/OFC valuation circuit (cortical proxy — NAcc is structurally absent) |
| **Decision** | 46, p9-46v, a9-46v, 8C, 8Av (DLPFC) + 33pr, p24pr, a24pr, d32 (ACC) | Executive control + conflict monitoring |

- Aggregation: mean activation per ROI per timestep → z-score across time → weighted combination → Gaussian smoothing (σ=2s).
- **Important:** TRIBE does **not** tell you where someone looks. Gaze comes from Foveacast; TRIBE gives *when and what kind* of brain response rises or falls. Never claim TRIBE is eye-tracking.
- Composite weights are tunable starting points, **not validated**. The cortex-only coverage means reward is a proxy, not the validated purchase predictor (NAcc).

#### Scroll and dwell behavior (from capture logs)
- **Scroll speed per section:** derived from scroll log. Fast = skimming. Slow = reading or stuck.
- **Dwell time per section:** how long each section was in the viewport.
- **Pause detection:** sections where scroll speed dropped below threshold or stopped entirely.
- **Back-scrolling:** sections the user scrolled back to revisit — indicates confusion or re-evaluation.

#### Behavior compilation (the unified profile)
All signals are compiled into a **per-section behavior profile:**
```
Section: "Pricing Block"
├─ Gaze:       saliency_1s=0.12 (missed), saliency_3s=0.34, saliency_7s=0.61, gaze_hits_cta=false
├─ Brain:      attention=72, engagement=45, reward=28, decision=81
├─ Scroll:     dwell_sec=4.2, speed=slow, paused=true, revisited=false
├─ Diagnosis:  "Brain is deliberating (high decision) but not valuing (low reward).
│               Eye misses the CTA at 1s. Dwell is high — user is trying but struggling."
└─ Fix hint:   "Reframe value proposition near CTA. Increase CTA visual weight."
```
This profile feeds the fix loop (§3.7) and the dashboard (Screens 2, 4, 5).

### 3.3 Deliverable 2a: the benchmark design (tasks, channels, models, metrics)
- **Idea:** replicate Shopify's comparison of MCP and browser automation, for any Whop store.
- **Tasks are generated automatically from the store's own API data**, so the correct answers are known and grading is automatic. Examples:
  - "Find the cheapest plan that includes [feature]." The answer is known from `/plans`.
  - "What is the refund policy?" The answer is known from the policy text.
  - "Get a checkout link for the annual plan." The answer is a valid `purchase_url` for that plan ID.
  - "Compare the two products and recommend one for [persona]." Graded with a rubric.
- **Channels:**
  1. MCP (our server)
  2. Browser using the DOM / accessibility tree
  3. Browser using screenshots (vision)
- Browser channels run on String's stealth browser.
- **Models:** Claude, GPT, Gemini (closed, through Netlify AI Gateway) and Qwen (open, on our GPU). Several runs each.
- **Metrics:**
  - **Success** comes first, because a fast failure isn't a win.
  - Then **turns** (the headline), tokens, wall time and cost.
  - Also: the step where the agent first went wrong, and the turns taken versus the shortest known path.
- **Agent score** = success rate × efficiency, where efficiency is the shortest-path turns divided by the median actual turns. The weights are a team decision still to be made.

### 3.4 Deliverable 2b: the agent swarm on String
- **Idea:** run **hundreds of browser agents** at once on String's stealth browser, each with its own goal and model, and analyze their behavior as a crowd, the way you'd analyze real visitors.
- **The grid:**
  - **Tasks:** generated from the catalog, with known answers.
  - **Personas:** budget, urgency, experience and phrasing, e.g. "a skeptical student with $20".
  - **Models:** Claude, GPT, Gemini, Qwen.
  - **Channels:** MCP, browser reading the DOM, browser reading screenshots.
  - **Seeds:** repeats of each combination.
  - Example: 6 tasks × 5 personas × 4 models × 2 browser channels = **240 agents**, plus MCP runs for comparison.
- **Running it:**
  - Each agent gets its own String session (Playwright over CDP) and runs a loop: look at the page → choose an action → act.
  - **Logged per step:** URL, screenshot, action, target element, the agent's stated reason, tokens and time.
  - Runs from a job queue on workers (Modal, Fly or a VM) with a cap on how many run at once. Netlify background functions time out too soon for this.
- **Crowd analysis (the output):**
  - **Agent funnel:** a Sankey diagram of page transitions across all agents, shown next to Whop's human funnel.
  - **Where agents get stuck:** dead ends, loops (e.g. plans ↔ FAQ), abandonment, and steps where agents hesitate or disagree.
  - **Click heatmap:** where agents click on each page, drawn over the screenshot. It mirrors the human saliency map.
  - **Failure types:** an LLM labels each failed run (e.g. "missed the annual toggle", "never found the refund policy"), and we count each type.
  - **Model and channel gaps:** which models fail where; MCP vs. browser turns.
  - **Before/after:** re-run the whole swarm after fixes (e.g. "31% success → 78%").
- **Constraints (decision):**
  - **Consent and analytics:** run only on stores whose owner agreed, the Whop sandbox, or our own copy of a store. Our agents' visits would otherwise pollute the creator's funnel data, so tag or exclude our traffic. Cap the request rate. No bot floods on live third-party sites.
  - **Bilt:** never swarm bilt.com. It uses real member accounts and a 60 calls/min limit. Bilt benchmarking uses mocked or record-and-replay MCP calls.
  - **String:** the trial credit (about $1–5) won't cover hundreds of sessions, and the concurrency limit is **unverified**. Ask String's team for event credits and limits.
  - **LLM cost:** hundreds of runs × about 20 turns adds up to tens of millions of tokens. Use prompt caching, run most of the crowd on self-hosted Qwen (vLLM), and use the closed models for a smaller sample. Check pricing before running at full scale.
  - **Agents never pay:** runs stop at the checkout link.

### 3.5 Deliverable 2c: the "agent brain" (why the agent decided)
- **Idea:** TRIBE models a human brain reading the page. We model an **agent's** "brain" reading the same page, using an open-weight model whose internals we can inspect.
- **Setup:**
  - Qwen, a 7–8B instruct model, acts as the browsing agent.
  - The page is serialized as a list of elements (accessibility tree), each with a stable ID mapped to its on-screen bounding box.
  - At each step the agent outputs an action, e.g. `click(el_42)`.
- **Attribution (the picture):**
  - At the decision token, score how much each input element contributed to choosing `el_42` over the runner-up.
  - Methods: gradient × input, or attention rollout, on the difference between the two choices' scores.
  - Map the scores back to elements to get a **heatmap over the page screenshot**, the agent's counterpart to the saliency map.
- **Hesitation:** the uncertainty over candidate elements at each step (entropy). High hesitation is the agent's version of an engagement drop.
- **Layer view (optional):** at which layer the decision forms (logit lens). It looks good in a demo, but it isn't essential.
- **Validation (required):**
  - Attention and attribution are **not** proof of why.
  - **Remove the element:** delete, rename or move it, rerun, and check whether the decision changes. Only removal results count as evidence.
  - The agent's stated reasoning (chain of thought) is a **lead, not proof**, because models' stated reasons often differ from what drove them.
- **Generalization (known limit):**
  - The internals are Qwen-specific.
  - Use them to find *candidate* causes.
  - Confirm with WhopBench behavior across closed models.
  - **Claim:** "fixes found through the open model also cut turns for Claude and GPT," shown with before/after benchmark numbers.

### 3.6 Deliverable 3: agent MCP ("make my store agent-ready")
- The creator clicks once and gets a hosted **MCP server** for their store at `https://<our-domain>/mcp/<store-slug>` (Streamable HTTP).
- **Tools:** generated from the Whop API, read-only except checkout links.

| Tool | Returns | Whop source |
|---|---|---|
| `search_products(query)` | Matching products with short descriptions | `GET /products` |
| `list_plans(product_id)` | Plans, prices, billing period, trial | `GET /plans` |
| `get_plan(plan_id)` | Full plan detail | `GET /plans/{id}` |
| `get_reviews(product_id)` | Ratings and review text | `GET /reviews` |
| `get_policies()` | Refund policy, FAQ, what's included | Store page content (scraped and confirmed by the creator) |
| `create_checkout_link(plan_id)` | A `purchase_url` | `POST /checkout_configurations` |

- **Safety rule (decision):** agents get a checkout **link**. A person completes the payment. No agent-initiated charges.
- **Also generated:** an `agents.md` / `llms.txt` describing the store for agents, plus install snippets for Claude, ChatGPT and Cursor.
- **Bilt:** Bilt already provides its own Member MCP. We don't generate one for Bilt. Instead we **benchmark agents using it** (record-and-replay, never live) next to our store MCP's pay-with-Bilt tools (see `docs/bilt-track.md`, `docs/bilt-gaps.md`).

### 3.7 The fix loop (shared by deliverables 1 and 2)
- **Inputs:** the weak moments and sections (human), the high-hesitation and wrong-turn steps plus the elements that drove them (agent), and the cancellation reasons (Whop).
- **An LLM proposes *readable* edits.** Examples:
  - clearer labels
  - a plan comparison table
  - moving the CTA
  - structured data
  - explicit refund text
  - fewer competing elements near the decision
- **Render** the new version on a preview URL, then **re-score both visitors**: TRIBE + saliency, and WhopBench across models.
- **Keep** edits that improve both, or improve one without hurting the other.
- **Reverse engineering (decision):** search over readable edits. **Never** use gradient or optimized text attacks to work backwards from the model to "ideal inputs". On text those produce gibberish that hijacks the model (that's how prompt-injection attacks are made). It wouldn't transfer across models, and judges would see it as an exploit.
- **Rule:** every change must be visible to human visitors too. No hidden instructions aimed at agents.

---

## 4. The app (what users see)

The app runs **inside the creator's Whop dashboard** as an iframe app. Whop sends `x-whop-user-token`; we verify it and call `checkAccess`, which must return `admin` for that company.

| Screen | What's on it |
|---|---|
| **1. Overview** | Two headline scores side by side, **Human** and **Agent**, each 0–100 with a trend. The Whop funnel with the biggest drop highlighted. Top cancellation reasons. A "Scan my store" button |
| **2. Human view** | Landing screenshot with a saliency heatmap overlay. The journey video playing in sync with a TRIBE engagement timeline. A small brain surface showing the active regions at the current second. Weak moments listed with the page section they map to |
| **3. Agent view** | A WhopBench table (task × model × channel: success, turns, tokens, time) with **MCP vs. browser** comparisons. **Swarm view:** the agent funnel (Sankey), click heatmaps and failure-type counts across hundreds of agents. Run replay: step-by-step screenshots, the agent's action, its reasoning, the **agent-brain heatmap** and a hesitation chart. A "Prove it" button that runs the removal test and shows whether the decision flips |
| **4. Side by side** | The same page with the human saliency heatmap on the left and the agent attribution heatmap on the right. **This is the signature visual for the demo** |
| **5. Fix** | Suggested edits as a checklist, each tagged as helping Human, Agent or both. Preview of the rewritten page. Before/after on both scores and on benchmark turns |
| **6. Agent-ready** | One click generates the store's MCP server: endpoint URL, tool list, a live test console, install snippets for Claude, ChatGPT and Cursor, and the `agents.md`. Analytics on which agents call which tools |
| **7. Billing** | A Whop plan, e.g. Free (1 scan) / Pro $19/mo (weekly scans + MCP hosting) / credits for extra benchmark runs. Checkout through Whop `inAppPurchase({planId})` |

**Alerts:** Whop webhooks trigger a re-scan and a Whop notification (`POST /notifications`):
- `membership.deactivated`
- `membership.cancel_at_period_end_changed`
- `membership.trial_ending_soon`
- `payment.failed`

**Design direction (for Best UI/UX):** a calm, data-dense dashboard. The two heatmaps are the visual identity. Human views use warm colors and agent views use cool ones, consistently across the app. The UI details are the team's call.

---

## 5. Architecture

```mermaid
flowchart TB
    subgraph Whop["Whop"]
        WD["Creator dashboard (iframe host)"]
        WAPI["Whop REST API v1"]
        WH["Webhooks"]
    end

    subgraph Netlify["Netlify"]
        UI["Next.js app (Whop app template)"]
        API["Functions: app API, webhook receiver"]
        MCP["Store MCP servers<br/>/mcp/:store (Streamable HTTP)"]
        JOBS["Background + scheduled functions<br/>scans, benchmark runs, churn polling"]
        GW["AI Gateway<br/>Claude / GPT / Gemini"]
        DB[("Postgres<br/>stores, runs, scores")]
        BLOB[("Blobs<br/>screenshots, videos, heatmaps")]
    end

    subgraph Orchestrator["Orchestrator (agent + tools)"]
        ORC["Scan + fix agent"]
        BENCH["Benchmark + agent swarm runner<br/>(queue + workers)"]
    end

    STR["String stealth browser<br/>CDP over wss"]

    subgraph GPU["GPU service (Python, A100/H100 80GB)"]
        TRIBE["TRIBE v2"]
        SAL["UI saliency model"]
        QWEN["Qwen agent + hooks<br/>attribution, hesitation, removal tests"]
        VLLM["Qwen via vLLM<br/>fast benchmark runs"]
    end

    BILT["Bilt Member MCP (prod)<br/>+ Bilt Checkout (staging)"]

    WD --> UI --> API
    WH --> API
    API --> JOBS --> ORC
    JOBS --> BENCH
    ORC --> WAPI
    ORC --> STR
    ORC --> TRIBE
    ORC --> SAL
    ORC --> GW
    BENCH --> MCP
    BENCH --> STR
    BENCH --> GW
    BENCH --> VLLM
    BENCH --> QWEN
    MCP --> WAPI
    BENCH --> BILT
    ORC --> BILT
    ORC --> DB
    ORC --> BLOB
    UI --> DB
    UI --> BLOB
```

### Data flow for one scan
1. **Pick pages.** Whop data → choose the pages and steps to analyze.
2. **Capture.** String captures the page: screenshot, journey video, DOM, accessibility tree, element bounding boxes, and scroll offset per frame.
3. **Human scoring.** The GPU service returns saliency maps and TRIBE timelines (reduced to region groups per second).
4. **Agent scoring.** The benchmark runner produces tasks from the Whop catalog and runs them on each channel × model, logging every step (input, action, tokens, time).
5. **Agent brain.** Selected Qwen runs replay with hooks, giving per-step attribution, hesitation and removal results.
6. **Fix.** The fix agent writes edits, renders a preview, then repeats steps 2–5 on the preview.
7. **Report.** Results are stored, a notification is sent, and the dashboard renders them.

---

## 6. Stack

| Layer | Choice | Notes |
|---|---|---|
| Frontend | Next.js (App Router) + TypeScript + Tailwind + shadcn/ui | Start from `whopio/whop-nextjs-app-template`; develop through Whop's dev proxy |
| Charts | Recharts or visx | Timelines, benchmark tables, hesitation charts |
| Heatmaps | Canvas overlays on screenshots | The same component draws both human and agent heatmaps |
| Brain view | Pre-rendered fsaverage5 surface images (nilearn) on the server; optionally a three.js mesh | Pre-rendering is simpler and reliable |
| Whop | `@whop/sdk` (TypeScript); Python SDK if needed | **Unverified:** the docs say `verifyUserToken` isn't in the current TS SDK. Fallback: verify the JWT ourselves |
| Hosting | Netlify | Functions, Background Functions (long jobs), Scheduled Functions, Blobs, Netlify Database (Postgres), AI Gateway |
| MCP servers | `@modelcontextprotocol/sdk` (TypeScript), Streamable HTTP, in Netlify Functions | One route per store; tools generated from the store's catalog |
| LLMs | Anthropic API (Claude Opus/Sonnet 5.5) for the scan and fix agents; GPT and Gemini through Netlify AI Gateway for benchmark diversity | Model IDs: `claude-opus-5-5`, `claude-sonnet-5-5` |
| Browser | Playwright `connectOverCDP` to String (`wss://request.usestring.ai/v1/wss`); String `/v1/fetch` with `jsonSchema` for extraction | Sessions last up to 30 min, 5-min idle timeout. **Unverified:** video recording over remote CDP. Fallback: CDP `Page.startScreencast` frames + ffmpeg |
| GPU service | Python, FastAPI, PyTorch on a rented A100/H100 80GB (Modal, RunPod or Lambda) | TRIBE (~30 GB) and a 7–8B Qwen in bf16 (~16 GB) should fit on one 80 GB card; check memory use. vLLM may need its own GPU |
| Interpretability | nnsight or TransformerLens hooks on Hugging Face Qwen | Attribution, logit lens, removal tests |
| Storage | Postgres: stores, pages, scans, tasks, runs, steps, scores. Blobs: media | |
| Payments | Whop plans + `/checkout_configurations` (`purchase_url`) + `inAppPurchase` | Test in `sandbox.whop.com` with card 4242. Payouts need KYC (not needed for the demo) |
| Bilt | Member MCP `https://mcp.bilt.com/mcp`: OAuth 2.1 + PKCE, public client `hackathon-connector`. Checkout SDK (staging, one merchant, guest only) | Secret in `.env.local` only. Write tools are mocked in benchmark runs. 60 calls/min/member, so use record-and-replay |

### Core data model (sketch)
- `store`: id, whop_company_id, slug, mcp_enabled
- `page`: id, store_id, url, kind (landing, plans, checkout)
- `scan`: id, store_id, created_at, status
- `human_score`: scan_id, page_id, appeal, flow, saliency_blob, tribe_blob, weak_moments (json)
- `bench_task`: id, store_id, prompt, expected (json), grader
- `bench_run`: id, task_id, scan_id, model, channel (mcp, dom, vision), success, turns, tokens, ms, cost
- `bench_step`: run_id, idx, input_ref, action, reasoning, attribution_blob, hesitation
- `fix`: id, scan_id, edit (json), helps (human, agent, both), before/after scores

---

## 7. The pitch

### One line
"Your store has two kinds of visitors now: people and AI agents. Legible shows you how both of them see your store, and fixes it for both."

### 3-minute demo video script

| Time | Beat | On screen |
|---|---|---|
| 0:00–0:20 | **Problem.** "Whop tells you *where* buyers leave, not *why*. And more and more of your buyers aren't people at all." | A real creator's funnel with the drop highlighted; then an agent trying to shop the store and failing |
| 0:20–0:50 | **Human visitor.** "We predict how an average viewer's brain responds to your page, and where their eyes go." | Saliency overlay; TRIBE timeline dipping at the pricing block |
| 0:50–1:30 | **Agent visitor.** "We sent AI shoppers into your store, through the browser and through the store's MCP. One click makes your store agent-ready: same success, half the steps, about a seventh of the tokens, nearly twice as fast, at about a quarter of the cost." | Agent-ready screen; WhopBench table with turns, tokens, time and cost dropping from browser to MCP (Dec 12, production MCP: 22 runs per channel, claude-sonnet-5-5, 100% success both; median turns 2 vs 4.5, 11.8k vs 78.9k tokens, 7.4s vs 14.3s, $0.28 vs $1.02 total) |
| 1:30–2:05 | **Agent brain.** "We read an open model's preference for every button as it shops, then test each line of your page by removing it. This line is what moved its choice. Take it out and the choice flips." | Side by side: human heatmap and the agent brain map (effect of each line on the choice); the removal flips the decision, the matched control doesn't |
| 2:05–2:40 | **Fix.** "Readable fixes that help both visitors. Same loop, re-scored." | Before/after: predicted-gaze map and agent runs re-scored (no human 0–100 score) |
| 2:40–3:00 | **Real creator + business.** "Built with [creator], [result]. $19/mo on Whop, and AI shoppers can buy it too, through Legible's own store MCP." | Creator quote or screenshot (Forward Deployed evidence); the live Legible checkout (see "Legible on Whop" below) |

### Legible on Whop (monetization, live)

Legible is sold on Whop from **Krish's own Whop company, Momentum Labs** (`biz_fiPt4aSxJGWK7C`). The store is Krish's; the product was created on it through the Whop API on Dec 12.

- Product: **Legible**, `prod_gTDIOu9f9701J`
- Plan: **Legible Monthly, $19 / month**, `plan_HMWGCXGFB4syP`
- Checkout: https://whop.com/checkout/plan_HMWGCXGFB4syP
- Legible's own store MCP: `https://legibleperi.netlify.app/mcp/biz_fiPt4aSxJGWK7C`. An AI shopper finds Legible there and gets the checkout link (it never pays). This is the same MCP we generate for every store, used on ourselves.
- Price, copy and plans can be changed any time (dashboard, or `PATCH /api/v1/variants/{id}` / `/products/{id}`). The API key is in `.env.local` only.

### Live judging (10am–12pm): what to stress per judge
- **Whop:** depth of integration.
  - Embedded app and auth.
  - Funnel, memberships, cohorts, products, plans, reviews and checkout configurations.
  - Webhooks, notifications and in-app purchase.
  - "We gave Whop what Shopify gave its merchants: agent-ready stores."
- **Bilt:** pay with Bilt in the store MCP + benchmark + gaps.
  - **Live:** an AI shopper picks the plan, `checkout_with_bilt` opens a real Bilt Checkout **staging** session (price from Whop, launch code never shown to the model), and `bilt_checkout_status` says paid only on `COMPLETED`. The agent never pays.
  - **Proof:** `bench/tasks/whop_bilt_v1.json`, claude-sonnet-5-5, n=12: 12/12 succeeded in the 3-call shortest path. The Member MCP was replayed, never live.
  - **Bonus:** `docs/bilt-gaps.md`. Agents can read Bilt Cash and points but nothing can spend them; member sign-in is localhost-only so a hosted MCP can't link the member to Checkout; subscriptions fit only the first payment; one merchant per Checkout client; links expire in about 30 minutes; and Bilt's 71-tool list costs more tokens than the shopping (188.5k vs 21.3k per run in the control).
- **Grand Prize / EEG:** the two-brains idea, honestly framed.
- **Forward Deployed:** the real creator's problem, what we found and what changed.
- **String:** agents and recordings run through the stealth browser, including pages that block normal bots.
- **Netlify:** the whole backend runs on Netlify (functions, background jobs, Blobs, database, AI Gateway, hosted MCP endpoints).
- **UI/UX:** the side-by-side heatmap screen.

### How we talk about the science (decision)
- **Say:** "predicted response of an average viewer", "where the eye is likely to go", "which elements drove the model's choice, confirmed by removal tests".
- **Never say:** "mind reading", "we know what your customers think", "guaranteed conversions", "we know why GPT did X" (we only see Qwen's internals; for closed models we measure behavior).
- **Name the limits up front:** TRIBE covers the cortex only, predicts an average person, and wasn't validated on sales. Agent internals are Qwen-only. TRIBE is CC BY-NC, so a paid product would need a licence or a different model.

---

## 8. Forward Deployed plan
- Find Whop creators and book 15-minute calls on Friday night and Saturday. Offer a free before/after scan.
- **Outreach brief:** `instinct-outreach.md` (for the outreach agent). Rules:
  - Honest that we're students.
  - No mind-reading claims.
  - Public business emails only.
  - One follow-up at most.
  - A human approves sample emails before any sending.
- **Evidence to submit:** business name, person's name and role, plus screenshots, photos or quotes.
- **Backup:** a local business near the Bilt office (Meatpacking District).

---

## 9. Risks

| Risk | Mitigation |
|---|---|
| Judges challenge the neuroscience | Honest framing (§7); pair it with real Whop data and benchmark numbers |
| Whop sandbox has no stats data | Seed activity, or use a real creator's data with permission |
| Webhooks reject localhost | Deploy to Netlify early and test webhooks against the deployed URL |
| Video recording over remote CDP fails | Screencast frames + ffmpeg, or a local browser for recording and String for bot-blocked pages and agents |
| Attribution looks convincing but is wrong | Removal tests are required before anything is presented as "why" |
| Qwen findings don't carry over to other models | Present only fixes that also improve closed-model benchmark numbers |
| Benchmark noise | Several runs per cell; report the median and spread |
| TS SDK lacks token verification | Verify the JWT manually or use the Python SDK for that route |
| TRIBE licence (non-commercial) | Say it openly; product path is a licensed or own model |
| Agent buys something by mistake | Checkout links only; a person pays |

---

## 10. Open questions (ask the human)
1. **Bilt:** who has a Bilt account with a lease, card or dining history? What does Checkout's pinned merchant sell? Is `[ACCESS_NOT_ENABLED]` an issue for our accounts? (See `docs/bilt-track.md`.)
2. **"Agent-to-agent":** browser fallback only (assumed), or also an agent-to-agent protocol such as Google's A2A, where the store's agent talks to the shopper's agent?
3. **Team:** size, skills, who owns which module, who has GPU access.
4. **Saliency model:** which one, and is it licensed for our use?
5. **Qwen:** which model (text-only on the accessibility tree is easier to attribute; a vision-language model enables screenshot-based agents).
6. **Whop:** does the sandbox return funnel and cohort stats? Do app webhooks fire for every installing company? Do funnel steps cover store pages without a tracking pixel? What scopes do `/products`, `/plans` and `/reviews` need?
7. **Peri:** who judges Forward Deployed, and what does Peri do?
8. **Name:** "Legible" is a placeholder.

---

## 11. Notes on "Bilt"
- **Bilt** here means **Bilt Rewards** (bilt.com), the host company. The track uses its **Member MCP** (`mcp.bilt.com`) and **Checkout SDK**. Full details are in `docs/bilt-track.md`.
- **bilt.me** is an unrelated AI app builder with its own MCP (`mcp.bilt.me`). **Not part of this track. Don't confuse the two.**
- **"SuperPOS":** an earlier team guess. The official guide doesn't mention POS. Checkout is the purchase surface.

---

## 12. Files in this repo
- `docs/chat-history.md`: condensed planning conversation and decision log.
- `docs/project-context.md`: this file, the source of truth.
- `docs/team-brief.md`: an earlier, shorter team brief (page-scoring only). It doesn't cover the agent side. Its shared Claude Doc version at https://claude.ai/artifact/BFFCYRBKeK8q9U5L27MgKz is behind: the Bilt row there is stale.
- `docs/instinct-outreach.md`: the outreach brief for finding Whop creators.
- `docs/bilt-track.md`: summary of the Bilt Track guide (no secrets) and our Bilt plan.

## 13. Sources
- Event tracks: https://hack.nyueeg.org/tracks/
- Whop API spec: https://api.whop.com/api/v1/openapi.json; docs: https://docs.whop.com
- Whop app template: https://github.com/whopio/whop-nextjs-app-template
- String browser docs: https://docs.usestring.ai/browser/overview
- Shopify agents: https://www.shopify.dev/docs/agents
- Shopify WebMCP benchmark write-up: https://letsdatascience.com/news/shopify-details-lessons-from-shipping-webmcp-tools-to-storef-2575e6b4
- Agent readiness of 122 Shopify stores: https://www.searchenginejournal.com/your-store-is-agent-ready-by-default-we-tested-122-shopify-stores/
- Bilt Member MCP docs: https://mcp.bilt.com/docs
- Bilt Hackathon Track Guide (PDF from organizers, Dec 11): the redacted copy is `docs/source/bilt-hackathon-track-guide.pdf`. The original contains a secret and is not committed.
- bilt.me MCP tools (unrelated company): https://bilt.me/docs/api-reference/overview
