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

## 7. No API redeems points or spends Bilt Cash, so our "use my points" flow runs on dummy data

We built the flow anyway, as the slice Bilt could ship: **points or Bilt Cash, then pay the rest with Bilt** (`create_points_coupon` / `apply_bilt_cash` → `checkout_with_bilt(plan, coupon_code)`, see `mcp/README.md`).

**Observed:**
- **No redemption tool.** None of the 71 Member MCP tools redeems points or spends Bilt Cash outside Bilt (same list as gap 1). `get_bilt_cash_info` describes Bilt Cash use cases inside Bilt only.
- **No points value.** None of the 71 tool descriptions gives a value per point (we searched them for "per point", "point value" and "worth"), and the Checkout session request has no rewards field (gap 1). Our coupon uses a made-up 1.25 cents per point, and every result says "DUMMY DATA".
- **So the discount is a Whop coupon on our own store,** not a Bilt redemption. Our server checks the coupon on Whop and asks Bilt for the rest. Trial on Dec 12: a $39.00 first payment, a 1,600-point coupon worth $20.00 (dummy rate), and Bilt staging was asked for **$19.00**.
- **The store can't check the member's balance, so the agent has to.** On the v2 benchmark, 2 of 4 sonnet runs asked to use 800 points minted the coupon without reading the balance, and the member had fewer points. We added an `available_points` guard that the agent fills from `get_loyalty_user`. On v3, all 16 coupon calls passed it, and 8 of 8 runs asked to use more points than the member has refused (`bench/results/bilt-v2-summary.md`).
- **Bilt Cash is a labelled demo.** `apply_bilt_cash` checks and spends nothing at Bilt. Every result says "DEMO: no Bilt Cash was checked or spent; Bilt has no API to spend Bilt Cash outside Bilt yet."

**Ask:**
- A redemption call for partners: "apply N points / $X Bilt Cash to this Checkout session, for this member". The member confirms on Bilt's page.
- Or a quote: what N points are worth on this session, so an agent can show a real number before checkout.

## 8. Available credit isn't shaped for agents

For the overdraft warning (`check_affordability`), the agent reads the member's available credit from the Member MCP and passes it to our store.

**Observed (one recorded call, Dec 12; values stay out of this file):**
- **The field is a display string.** `get_bilt_card_account_summary` returns `data.availableCredit` as text such as `"$1,234"`: a dollar sign, a thousands comma and no cents. `creditLimit` and `currentBalance` are the same.
- **The units differ by tool.** `get_bilt_cash_info` returns `biltCashBalanceCents`, an integer in cents. So one comparison needs two parsers.
- **The schema says nothing.** The tool's `outputSchema` is `{"type": "object", "additionalProperties": true}`. The field names appear only in a real response, and the description mentions "available credit" only in prose. We named `data.availableCredit` in our tool description from that recording.
- **We parse the string on our side.** `check_affordability` accepts `"$1,234"` as Bilt returns it, so the agent doesn't have to convert it.

**Ask:**
- Typed output schemas, with money as integer cents plus a currency, as in `biltCashBalanceCents`.
- Or a read made for this: "can this member pay $X on the Bilt Card right now?", answered yes or no with the shortfall.

---

## What worked well

- **Own line items opened on the first try** on staging, with our title and price.
- **The idempotent re-post** that re-mints a launch code made a stateless "click to pay" link possible.
- **Clear status.** `COMPLETED` is the one paid state (`CAPTURED` is reported as `COMPLETED`), so "paid" is easy to state honestly.
- **Good routing in Bilt's descriptions.** `get_bilt_cash_info` sends "how much is expiring" to `balance_only: true`, and the shopper followed it every time.
