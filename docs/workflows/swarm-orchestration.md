# Swarm Orchestration Workflow

> **Purpose:** This playbook defines how to dispatch, monitor, and analyze hundreds of AI shopping agents running against a store. It covers the full lifecycle from task generation through crowd analysis.
>
> **Owner:** The orchestrator agent (runs on a worker with network access to String, LLM APIs, and the Whop API).
>
> **Prerequisite reads:** `docs/project-context.md` §3.3–3.4 (Deliverables 2a–2b), `docs/bilt-track.md` (Bilt constraints).

---

## 1. Grid Definition

The swarm is a cross-product of dimensions. Each cell in the grid is one agent run.

| Dimension | Values | Count |
|-----------|--------|-------|
| **Tasks** | Auto-generated from the store's Whop catalog (see §2) | ~6 |
| **Personas** | Budget student, skeptical buyer, urgent shopper, power user, first-timer | 5 |
| **Models** | Claude (Sonnet), GPT-4o, Gemini 2.0, Qwen 2.5-7B | 4 |
| **Channels** | MCP, DOM browser, vision browser | 3 |
| **Seeds** | Repeat runs for variance (temperature sampling) | 2 |

**Example grid:** 6 × 5 × 4 × 2 (browser only) = **240 browser agents**, plus 6 × 5 × 4 × 1 × 2 = 240 MCP runs.

> Adjust counts based on budget. The minimum viable swarm for the demo is: 3 tasks × 3 personas × 2 models × 2 channels = **36 runs**.

---

## 2. Task Generation Protocol

Tasks are generated automatically so correct answers are known and grading is automatic.

### Step 2.1 — Pull store data

```
GET /products        → product list with descriptions
GET /plans           → plans with prices, billing periods, trials, features
GET /reviews         → ratings and review text per product
GET /experiences     → store experiences/pages
Store page content   → refund policy, FAQ (scraped via String or from store settings)
```

All calls use the Whop API with the store's `company_id` and appropriate scopes.

### Step 2.2 — Generate task templates

| Task type | Template | Correct answer source |
|-----------|----------|----------------------|
| **Cheapest plan** | "Find the cheapest plan that includes {feature}" | Computed from `/plans` response |
| **Policy lookup** | "What is the refund policy?" | Store policy text |
| **Checkout link** | "Get a checkout link for the {plan_name}" | Valid `purchase_url` for that `plan_id` |
| **Compare products** | "Compare {product_A} and {product_B} for a {persona}" | Rubric-graded (LLM judge) |
| **Review summary** | "What do reviewers say about {product}?" | Key themes from `/reviews` |
| **Feature check** | "Does the {plan_name} include {feature}?" | Boolean from plan features |

### Step 2.3 — Instantiate tasks

For each template × persona, produce a concrete task prompt:
```json
{
  "task_id": "task_001",
  "type": "cheapest_plan",
  "prompt": "You are a budget-conscious college student. Find the cheapest plan on this store that includes live chat support.",
  "expected": {"plan_id": "plan_abc", "price": 9.99, "name": "Starter"},
  "grader": "exact_match_plan_id",
  "persona": "budget_student"
}
```

### Step 2.4 — Grading functions

| Grader | Logic |
|--------|-------|
| `exact_match_plan_id` | Agent's chosen plan ID matches expected |
| `exact_match_boolean` | Agent's yes/no matches expected |
| `url_contains_plan_id` | Checkout URL contains the correct plan ID |
| `rubric_llm` | A judge LLM scores the response 0–5 on accuracy, relevance, completeness |
| `policy_text_overlap` | ROUGE-L between agent's answer and ground truth policy text, threshold ≥ 0.6 |

---

## 3. Agent Lifecycle

Each cell in the grid spawns one agent. Here is the lifecycle.

### 3.1 — Session Creation

**MCP channel:**
- Connect to the store's MCP server at `https://<domain>/mcp/<store-slug>`
- The agent uses MCP tool calls instead of browsing

**DOM browser channel:**
- Create a String session: `POST https://request.usestring.ai/v1/sessions`
- Connect Playwright via CDP: `browser = await playwright.chromium.connectOverCDP(wss_url)`
- Navigate to the store URL
- The agent reads the page via the accessibility tree / DOM

**Vision browser channel:**
- Same String session as DOM
- The agent reads the page via screenshots only (no DOM access)

### 3.2 — Goal Assignment

Inject the task prompt into the agent's system context along with channel-specific instructions:

**MCP agent system prompt:**
```
You are a shopping agent. You have MCP tools to interact with the store.
Your task: {task_prompt}
Use the available tools to complete the task. When done, call done(answer).
Do not attempt to make purchases — stop at the checkout link.
```

**Browser agent system prompt:**
```
You are a shopping agent browsing a web store.
You can: click(element), type(element, text), scroll(up|down), done(answer).
Your task: {task_prompt}
Examine the page and take actions to complete your task.
Do not complete any purchase — stop when you reach a checkout or payment page.
```

### 3.3 — Action Loop

```
repeat until done or step_count >= MAX_STEPS (30):
    1. OBSERVE: capture current state
       - MCP: list available tools and their descriptions
       - DOM: get accessibility tree + element list
       - Vision: take screenshot
    2. DECIDE: send state + history to the model, get action
    3. ACT: execute the action
       - MCP: call the tool
       - Browser: execute via Playwright (click, type, scroll)
    4. LOG: record the step (see §4)
    5. CHECK: if action is done(...), extract the answer
```

### 3.4 — Termination

| Condition | Status | Notes |
|-----------|--------|-------|
| Agent calls `done(answer)` | `completed` | Grade the answer |
| Step count ≥ MAX_STEPS | `timeout` | Failure — agent got stuck |
| Agent navigates to checkout/payment | `stopped_at_checkout` | Success if task was to get a checkout link |
| Unrecoverable error (page crash, API error) | `error` | Log the error |
| Agent enters a loop (same 3 actions repeated) | `loop_detected` | Failure — terminate early |

### 3.5 — Log Upload

Upload the full step log and final result to storage. See §4 for the schema.

---

## 4. Step Logging Specification

Every step of every agent run is logged with this schema:

```json
{
  "run_id": "run_abc123",
  "task_id": "task_001",
  "model": "claude-sonnet",
  "channel": "dom_browser",
  "persona": "budget_student",
  "seed": 1,
  "step": 3,
  "timestamp_ms": 1702339200000,
  "url": "https://whop.com/store-name/plans/",
  "screenshot_ref": "blob://swarm-run-42/run_abc123/step_3.png",
  "input_type": "accessibility_tree",
  "action": "click(el_14)",
  "target_element": {
    "id": "el_14",
    "role": "link",
    "name": "View Annual Plan",
    "bbox": {"x": 200, "y": 340, "w": 180, "h": 36}
  },
  "reasoning": "The annual plan link likely shows the cheapest option per month",
  "tokens_in": 2104,
  "tokens_out": 52,
  "wall_ms": 1240,
  "cost_usd": 0.0031
}
```

**Final result record (appended after last step):**
```json
{
  "run_id": "run_abc123",
  "status": "completed",
  "answer": {"plan_id": "plan_abc", "plan_name": "Starter", "price": 9.99},
  "grade": "correct",
  "total_steps": 8,
  "total_tokens": 18420,
  "total_wall_ms": 9800,
  "total_cost_usd": 0.024,
  "shortest_known_path": 4,
  "efficiency": 0.50
}
```

---

## 5. Job Queue Design

### Architecture

```
┌──────────────┐     ┌────────────┐     ┌──────────────┐
│  Grid        │     │  Job Queue │     │  Workers     │
│  Generator   │────▶│  (Redis or │────▶│  (N parallel │
│              │     │   in-mem)  │     │   processes)  │
└──────────────┘     └────────────┘     └──────────────┘
                           │                    │
                           │              ┌─────▼──────┐
                           │              │  Result     │
                           └──────────────│  Store      │
                                          │  (Postgres  │
                                          │   + Blobs)  │
                                          └────────────┘
```

### Concurrency Caps

| Resource | Cap | Reason |
|----------|-----|--------|
| String browser sessions | **10 concurrent** | Trial credit budget; check with String team |
| LLM API calls (Claude) | **50 RPM** | Anthropic rate limits |
| LLM API calls (GPT) | **60 RPM** | OpenAI rate limits |
| LLM API calls (Gemini) | **60 RPM** | Google rate limits |
| Qwen (self-hosted) | **4 concurrent** | GPU memory on single card |
| Whop API | **100 RPM** | Reasonable limit to avoid issues |
| Bilt MCP | **60 calls/min/member** | Hard limit from Bilt |

### Retry Policy

| Failure type | Retry? | Strategy |
|--------------|--------|----------|
| Rate limit (429) | Yes | Exponential backoff, respect `retry-after` |
| Network timeout | Yes | 1 retry after 5s |
| Model API error (500) | Yes | 1 retry after 10s |
| String session crash | Yes | Create new session, restart run |
| Agent loop detected | No | Mark as failed |
| Agent timeout (MAX_STEPS) | No | Mark as failed |

### Priority Order

1. MCP channel runs first (cheapest, fastest, establishes baseline)
2. DOM browser runs second
3. Vision browser runs last (most expensive)
4. Within each channel: Qwen first (self-hosted, free), then closed models

---

## 6. Crowd Analysis Pipeline

After all runs complete, compile the crowd-level analysis.

### 6.1 — Agent Funnel (Sankey Diagram)

1. For each browser run, extract the sequence of page URLs visited.
2. Normalize URLs to page types: `landing`, `products`, `plans`, `plan_detail`, `checkout`, `faq`, `reviews`, `other`.
3. Count transitions: `landing → products: 180`, `products → plans: 142`, etc.
4. Build a Sankey diagram showing flow and drop-off.
5. **Compare with the human Whop funnel** (from `GET /stats/time_series/funnel`).

### 6.2 — Click Heatmaps

1. For each page type, collect all click actions with their `target_element.bbox`.
2. Aggregate across all runs: each click adds heat to that bounding box region.
3. Render as a heatmap overlay on the page screenshot (cool palette for agents).
4. **Place next to the human saliency heatmap** — this is the signature side-by-side visual.

### 6.3 — Failure Type Classification

1. Collect all failed runs (status: `timeout`, `error`, `loop_detected`, or `grade: incorrect`).
2. For each failed run, extract the last 5 steps and the agent's reasoning.
3. Send to an LLM classifier with categories:
   - `missed_element` — agent never found the right button/link
   - `wrong_plan` — agent selected the wrong plan
   - `loop` — agent went back and forth between pages
   - `misread_price` — agent compared prices incorrectly
   - `policy_not_found` — agent couldn't locate the policy text
   - `checkout_confusion` — agent got stuck at checkout
   - `other` — with a free-text description
4. Count each type. Output a bar chart of failure types.

### 6.4 — Model × Channel Gap Matrix

Build a table:

| | MCP | DOM Browser | Vision Browser |
|---|---|---|---|
| **Claude** | 95% / 3.2 turns | 78% / 8.1 turns | 65% / 12.4 turns |
| **GPT** | 90% / 3.8 turns | 72% / 9.3 turns | 58% / 14.1 turns |
| **Gemini** | 88% / 4.1 turns | 70% / 10.2 turns | 55% / 15.0 turns |
| **Qwen** | 82% / 4.8 turns | 60% / 12.1 turns | 45% / 18.3 turns |

Cells: `success_rate / median_turns`. Highlight the MCP advantage.

### 6.5 — Before/After Comparison

After the fix loop applies page edits:
1. Re-run the full swarm on the modified page.
2. Compute the same metrics.
3. Show delta: "31% → 78% success", "12.4 → 6.2 median turns".

---

## 7. Handoff to Agent Brain Workflow

Not every run needs deep brain analysis. Select runs for `docs/workflows/agent-brain.md`:

### Selection criteria

| Criterion | Priority | Reason |
|-----------|----------|--------|
| Failed Qwen runs | **High** | Explain what confused the agent |
| Qwen runs with turns > 2× shortest path | **High** | Find where it got stuck |
| Successful Qwen runs for the demo | **Medium** | Generate the signature heatmap |
| Runs where models disagree | **Medium** | Interesting for the model-gap analysis |

### Handoff data

Pass to the brain workflow:
- `bench_run` ID
- Captured accessibility trees and screenshots per step (from the step log)
- The task prompt and correct answer
- The model checkpoint identifier

### Receiving brain results

The brain workflow returns:
- `brain_summary.json` → stored in `bench_step.attribution_blob` and `bench_step.hesitation`
- Heatmap PNGs → stored in Blobs
- Removal test verdicts → fed into the fix loop

---

## 8. Bilt-Specific Constraints

When running against Bilt (not Whop), these additional rules apply:

1. **Never swarm bilt.com.** It uses real member accounts.
2. **Mock write tools.** The six write tools (`freeze_bilt_card`, `unfreeze_bilt_card`, `make_reservation`, `cancel_dining_reservation`, `book_fitness_class`, `cancel_fitness_classes_booking`) are replaced with mocks that record what the agent *would* have done.
3. **Record and replay.** Record real Bilt MCP responses once (respecting the 60 calls/min limit). Replay them through a mock MCP server for all benchmark runs.
4. **Token handling.** Access tokens expire after 15 minutes. The replay server doesn't need real tokens, but live spot-checks do — implement refresh-token handling.
5. **No tokens in logs.** Strip all OAuth tokens from step logs before storing.

---

## 9. Constraints & Safety

1. **Consent.** Only run against: stores whose owner agreed, the Whop sandbox, or our own store. Tag or exclude swarm traffic from the store's analytics.
2. **Rate limiting.** Respect all API rate limits. Never flood a live store.
3. **Agents never pay.** Stop at checkout links. Never complete a purchase.
4. **Cost budget.** Before launching a full swarm, estimate total cost:
   - `(runs × avg_steps × avg_tokens_per_step × price_per_token) + (browser_runs × string_session_cost)`
   - Get approval if estimated cost > $20.
5. **String credits.** The trial gives ~$1–5. Request event credits from String's team before running at scale.
6. **Secrets.** Never log API keys, store tokens in step logs, or commit credentials.
7. **Qwen self-hosting.** Run most of the swarm on self-hosted Qwen (free) and use closed models for a smaller sample to control cost.
