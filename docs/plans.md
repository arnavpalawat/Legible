# Krish's plans: agent side and Bilt

Owner: Krish. Last updated Dec 11, 2026 (night). A running record of decisions and open items. Statuses: **decided**, **proposed**, **open**, *unverified*.

---

## 1. Ownership

| Area | Owner | Status |
|---|---|---|
| Agent brain (deliverable 2c) | Krish | Design drafted: `docs/agent-brain.md` on branch `brain/design`. Under Krish's review. No code yet |
| Whop store MCP + Bilt assistant (deliverable 3) | Arnav Shah (shah-agent) | Live: `legibleperi.netlify.app/mcp/<slug>`. Assistant in `assistant/` |
| Human benchmarking (Foveacast, TRIBE) | Arnav | In progress |

## 2. Bilt direction

**Decided (Krish):** the Bilt work must be **cohesive with the main product**, not a separate concierge app.

**Order (decided):** finish the agent brain discussion first, then the Bilt build.

### The idea
- The **Bilt Member MCP is connected into our Whop store flow**, so the shopper's agent works through *our* framework, not through a separate general agent like Instinct. That folds Bilt into the whole product.
- The goal is a **frictionless agent workflow**: an agent finishes a purchase task in close to the fewest possible turns (defined in §3).
- We **build on top of the Bilt MCP**, run real agent interactions through it, and use the benchmark and the agent brain to produce a **data-backed list of what the Bilt MCP and Checkout need to improve**. That list is the Bilt bonus ("what's missing").

### What agents can and can't do with Bilt today (checked against the docs, Dec 11)
- **Points and Bilt Cash: agents can read them, but not use them.**
  - The MCP reads balance, tier, earning history, transfer partners and bonuses.
  - **No MCP tool spends or transfers points.** Bilt's docs say "point transfers are not available; use the Bilt app". One exception: `book_fitness_class` can spend points or a fitness credit.
  - **No tool explains what points are worth** at a merchant (no valuation or earn-rate quote). An agent asked "can I pay for this with points?" has to guess or give up.
- **Checkout in the hackathon:** staging, one pinned merchant, **guest only**. No account linking, so no points at checkout and no headless charges.
- **Checkout in production (per Bilt's API spec v0.3.0):**
  - It links the store's customer to a Bilt member.
  - **Hosted** payment: the member confirms on Bilt's page.
  - **Headless** payment: charges the member's default Bilt payment method with no UI. Bilt "applies eligible Bilt rewards", so a purchase can be fully rewards-funded.
  - Planned: authorize now, capture later.
- **Nowhere** in either product: a "your agent wants to buy X, approve?" push to the member's Bilt app.

### Codex review (Dec 11, `gpt-5.6-terra`, asked to refute)
- **An approval step is redundant:** hosted checkout already makes the member confirm. Dropped.
- **Guest checkout has no link to the signed-in member.** Don't imply one. "Points would cover $X" is only an estimate.
- **Codex said the tie to Legible is forced** and the Bilt entry should stand alone as a member product ("Rent Day Night Out": real offers, a real reservation, honest checkout). **Krish disagrees: cohesion wins.** This is recorded as a disagreement.
- **Technical rules for whatever we build:**
  - The checkout `launchCode` is a one-use credential. Never log it or send it to the model.
  - Webhooks are the proof of payment. Redirects and polling are only a fallback.
  - One idempotency key per order.
  - "Completed" can mean authorized, not paid.
  - Our MCP needs a per-member sign-in, so it can never act for the wrong account.
  - Mock all write tools in benchmark runs.
  - Respect 60 calls/min.

### How the Bilt MCP works, and how we build on it
- **The MCP today:**
  - The agent connects to `mcp.bilt.com/mcp`, and the member signs in once (phone and code, then consent).
  - The token *is* the identity: 15 minutes, refreshable for 5 days.
  - The agent lists the tools and calls them, up to 60 calls a minute.
- **What it can do:**
  - **See:** points, Bilt Cash, the card, rent and lease, travel, offers, dining availability.
  - **Do:** six writes only: reserve and cancel dining, book and cancel fitness (fitness can spend points), and freeze and unfreeze the card.
  - **Pay: never.** Paying only happens through Bilt Checkout, which is separate and, in the hackathon, guest-only with test cards.
- **How we build on it: our own MCP "gateway" in front of the Bilt MCP.**
  - The agent connects to ours. Ours holds the member's Bilt connection, passes Bilt's tools through, and adds:
    - store tools
    - a checkout tool
    - combined tools that collapse several calls into one
    - safety rules: confirm before writes, rate limit, tokens and launch codes never reach the model
    - a log of every call, which feeds the friction score and the gap report
  - Shah's `mcp/src/bilt-replay.ts` (a record/replay proxy that blocks writes) is the base pattern.
  - **Open:** how a member signs into our gateway, so it holds the right person's Bilt connection.

### The vision: points at the moment of purchase (proposed)
- When the agent is about to buy, it tells the member: *"You have 12,000 points. Apply them and this costs $X less."*
- **What we build on top: turning points into a discount (a coupon) the store accepts.** Bilt's tools can't spend points today, so this is our layer.
- **For the hackathon this is all dummy data.** Points balances, the conversion rate and coupons are simulated and labelled as such in the demo.
- **The real-world version needs:**
  - a store-funded coupon unlocked by Bilt data (balance or tier), or
  - a Bilt points-redemption API that doesn't exist yet. That goes in the gap report.
  - *Unverified:* that the Whop API can create promo codes.

### Not only Bilt: payment and rewards options in general (decided)
- The gateway is **provider-neutral**. Bilt is one option, and **Link** (Stripe's saved-payment checkout) is the alternative.
- So when someone asks "is this just for Bilt?", the answer is no. Agents get a general way to see the member's payment and rewards options at checkout and pick the best one.
- **Why it's good for the agent brain:** choosing between payment options (Bilt points vs Link vs plain card) is a real, measurable decision. We can score how agents choose, how long they hesitate, and which piece of information drove the choice.
- *Unverified:* what Link exposes to agents. Check before building the Link side.

## 3. What "frictionless" means (proposed definition)

"Frictionless" is measured, not claimed. For one task:

- **Success first.** Did the agent reach the correct outcome (right plan, right answer, valid checkout link or session)? A fast failure doesn't count.
- **Turns vs. the shortest path.** Every task has a known shortest path: the fewest tool calls or clicks that solve it. **Friction = actual turns ÷ shortest-path turns.** 1.0 is frictionless.
- **Where it went wrong.** The first step that left the shortest path, and the reason:
  - **missing tool:** no way to do it
  - **missing data:** the answer isn't exposed
  - **confusing response:** the data is there but the agent misread it
  - **hesitation:** the agent was unsure between options (agent brain, Qwen only)
- Also tokens, wall time and cost.

**Bilt example:** "Can I cover this $60 order with my points?"
- Shortest path *if Bilt had the tools*: read balance → quote points value at this merchant → apply at checkout (3 calls).
- Today: the agent reads the balance, has no valuation tool and no way to apply points. It either guesses or fails.
- That failure, counted across models and tasks, is a line in the gap report: "missing tool: points quote / redemption at checkout, X% of tasks".

## 4. Agent brain (status)
- Draft: `docs/agent-brain.md` (branch `brain/design`). It conflicts with the team playbook `docs/workflows/agent-brain.md` in five places:
  1. how the choice is scored (one digit of the element ID vs the full action)
  2. whether the agent reasons before acting
  3. unsigned vs signed attribution
  4. attention rollout (kept vs dropped)
  5. **removal tests:** the playbook's own example deletes the chosen element itself, which proves nothing
- **Open:** a Codex review of both specs (the first attempt failed on the model setting; rerun with `gpt-5.6-terra`). Then Krish decides and posts the change on issue #1 for approval.
- **Open:** the brain currently explains **browser clicks on store pages**. Explaining **MCP tool choices** (which Bilt tool the agent picked and why) would be a new extension, and it is what the Bilt gap report would need. Not designed yet.

## 5. Open questions
1. Who on the team has a Bilt account with real lease, card, dining or offer data? *Unverified* until someone signs in.
2. Does the hackathon Checkout client accept our own line items? Test one session (needs the secret in `.env.local`).
3. How exactly does the Bilt MCP connect into the Whop store flow: one combined MCP, or the agent holding both? Needs a per-member sign-in design.
4. Codex's default model in `~/.codex/config.toml` is `gpt-6-luna`, which this login can't use. Switch it to `gpt-5.6-terra`.
