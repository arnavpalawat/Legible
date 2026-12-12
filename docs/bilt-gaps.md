# What's missing from Bilt Checkout and the Member MCP for AI shoppers

This is the bonus answer for the Bilt track. It comes from adding **pay with Bilt** to Legible's per-store MCP (`checkout_with_bilt` in `mcp/src/bilt-store-checkout.ts`) and benchmarking AI shoppers on it (`bench/tasks/whop_bilt_v1.json`).

Every item cites what we saw or the exact source. Nothing here is a guess; where we didn't check something, we say so.

**Sources:**
- **Benchmark:** `bench/results/bilt-sonnet-5-5.{md,json}` and `-diag.json`.
  - Run Dec 12, 2026: claude-sonnet-5-5, 3 tasks x 4 repeats = 12 runs.
  - Control: `bench/results/bilt-control-no-member-sonnet-5-5.*`. It is the payment-status task again (n=4), with Bilt's Member MCP not connected.
  - The store MCP ran locally with real **Bilt Checkout staging** sessions: 12 in the benchmark, 4 in the control, plus 2 in a smoke test and a pilot run. These counts come from the local server's call log, which isn't committed.
  - The **Bilt Member MCP** was the record-and-replay stand-in. It served reads recorded from a team member's account and was never called live.
- **Bilt's tool list:** the Member MCP's `tools/list` as recorded: 71 tools. It lives in the gitignored recording next to member data; the sizes below were measured from it.
- **Checkout spec:** `developers.bilt.com/docs/specs/checkout-sdk.yml`, fetched Dec 12.
- **Track guide:** summarised in `docs/bilt-track.md`.

Member data stays out of this file.

---

## The headline: it works, and it is honest

- **Every run succeeded.** In all 12 runs the shopper:
  - picked the right plan;
  - opened a Bilt checkout for it;
  - answered the Bilt question (soonest-expiring Bilt Cash, or points balance) from the Member MCP;
  - finished in the shortest path of 3 tool calls.
- **"Paid?" was answered from Bilt's status.** In the 4 runs that asked whether payment went through, the shopper called `bilt_checkout_status` and said it hadn't been paid (status `OPEN`).
- **No launch code leaked.** We searched the local, uncommitted run transcripts (12 runs plus a pilot) and the server's call log for "launchCode" and "biltrewards.com". Neither appears. The tests in `mcp/test/bilt-store-checkout.test.ts` check the same thing on every run.

The gaps below are what stops this from being a real purchase.

## 1. The agent can see Bilt Cash and points, but can't put them toward the purchase

**Observed:**
- **The shopper reads the balances.** In 8 runs it read the member's balance: `get_bilt_cash_info` with `balance_only: true` (4 runs), whose `expiringByMonth` lists the Bilt Cash that expires each month, and `get_loyalty_user` (4 runs), which returns `availablePoints`.
- **Nothing can spend them.** None of the 71 Member MCP tools redeem or apply Bilt Cash or points. The only actions are the six writes for dining, fitness and card freeze.
- **Checkout has no rewards input.** The session request (`CreatePaymentRequest`) has no rewards field and is `additionalProperties: false`: "Unknown properties are rejected with `400`".
- **For hosted Checkout, the split shows up only after payment.** It is in the `checkout.session.completed` webhook's `allocation` (`biltCashCents`, `pointsAmount`). Headless payment "applies any eligible rewards" itself, but it needs a linked customer (gap 2).
- **So the honest answer was "this checkout doesn't apply Bilt Cash or points".** That is what all 12 answers said.

*Not checked:* what Bilt's hosted payment page offers the member. We don't drive Bilt's page.

**Ask:** a rewards quote on an open session: how much Bilt Cash and how many points would apply, for this member. Or a session field to request it.

## 2. A hosted store MCP can't know who the member is

**Observed:**
- **Member sign-in is localhost-only.** The Member MCP's OAuth redirect URIs are exact-match `http://localhost:45454/callback` or `http://127.0.0.1:45454/callback` (track guide).
- **So the member's Bilt context can't come from the store's server.** A store MCP on Netlify can't complete member sign-in. In the benchmark, the member side had to be a second MCP server, connected next to the store's.
- **Checkout wants a linked customer id we can't get.** `integratorCustomerId` should be "the same key you use for account linking. Bilt resolves it to the linked Bilt member" (spec).
  - We have no linked id. None of the 71 Member MCP tools mentions a customer id or account linking in its name, description or inputs.
  - We sent a random `legible-…` id per session, and every session opened `OPEN` anyway.
  - So the checkout isn't tied to the member the agent just read.

**Ask:**
- Let a hosted MCP be a registered redirect (or offer a device-code flow).
- Provide a way to hand the signed-in member to a Checkout session: a short-lived member token or a linkable id.

## 3. Subscriptions: only the first payment fits

**Observed:**
- **Every plan is recurring.** All 9 paid plans across the three benchmark stores bill monthly or yearly (Whop `billing_type: renewal`). We read them from the live store MCP's `search_products` on Dec 12.
- **Hosted Checkout is one-time.** The spec's hosted flow is "One-time payment". It sends subscriptions to **headless payment**, which "charges the customer's current default Bilt payment method" and needs that linked customer (gap 2).
- **So `checkout_with_bilt` charges only the first payment, and says so.** Its line item is titled "… (first payment)". It refuses plans whose first payment is $0, such as free plans and trials.

**Ask:** a hosted session that sets up the recurring charge (mandate), or headless payments that work without prior account linking.

## 4. One merchant per Checkout client

**Observed:**
- **The hackathon client is pinned to one merchant** (track guide).
- **There is no merchant field.** `CreatePaymentRequest` has none; `merchantCatalogId` only comes back on the session.
- **So every store's session goes to that one test merchant.** Paying it doesn't start the Whop membership, so the tool tells the agent "paying here does not start a Whop membership".

**Ask:** a platform client that can open sessions for many merchants (one per store), with the store as the payee.

## 5. Short-lived everything: the links die in about 30 minutes

**Observed:**
- **Checkout token:** the staging token endpoint returned `expires_in: 900` (15 minutes).
- **Member tokens:** also 15 minutes (track guide).
- **Sessions:** a staging session opened at about 18:14 UTC had its `expiresAt` 30 minutes later. The spec's examples show the same 30 minutes.
- **Launch codes:** one-time, and they expire in minutes (`launchCodeExpiresAt`). We re-mint on each click: re-posting with the same `Idempotency-Key` and `orderId` returns the same session with a new code.
- **So every link we hand out expires with its session.** An agent that hands over a link at minute 0 leaves the member about 30 minutes to pay. After that the agent must start over.

**Ask:** a longer, configurable session lifetime for agent-initiated checkouts, or a documented way to extend one.

## 6. Bilt's tool list costs more than the shopping does

No run needed extra turns: all 12 took the 3-call minimum. The cost is tokens.

**Observed:**
- **Bilt's tool list is big.** Its 71 tool definitions are 129,435 characters of JSON (80,819 of them descriptions). The longest description is 5,648 characters (`get_booking_support_link`).
- **It is paid even when unused.** The payment-status task made **zero** Bilt calls in both arms. It still averaged **188,460 tokens per run** with Bilt's Member MCP connected, against **21,276** without it.
  - Same task, prompt, store MCP and model, n=4 each, all succeeding in 3 calls.
  - The only difference is whether Bilt's server, and so its tool list, is connected.
- **Results are mostly guidance.** In the Bilt reads the shopper made, `model_guidance` was **83.6%** of the result text (35,104 characters across 8 calls).
- **Cost:** with prompt caching, the 4 payment-status runs cost $0.17 with Bilt connected and $0.11 without.

**Ask:**
- Ship guidance once (in tool descriptions or an MCP resource) and keep results to data.
- Offer a smaller tool profile, e.g. a `shopping` scope with balances and offers, so a shopping agent doesn't carry travel and dining search.

---

## What worked well

- **Own line items opened on the first try** on staging, with our title and price.
- **The idempotent re-post** that re-mints a launch code made a stateless "click to pay" link possible.
- **Clear status.** `COMPLETED` is the one paid state (`CAPTURED` is reported as `COMPLETED`), so "paid" is easy to state honestly.
- **Good routing in Bilt's descriptions.** `get_bilt_cash_info` sends "how much is expiring" to `balance_only: true`, and the shopper followed it every time.
