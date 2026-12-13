# Bilt track submission: Bilt at every creator-store checkout, through your AI agent

## The member problem

- **Bilt members shop far beyond rent.** They buy courses, communities, software and memberships on creator platforms like Whop.
- **Bilt can't follow them there.** They can't pay with Bilt, use their points, or spend their Bilt Cash at those checkouts.
- **More of that shopping now happens through AI agents** (Claude, ChatGPT). Today an agent shopping a creator store has no Bilt option at all.

## What we built (works end to end)

**Every Whop store gets its own MCP server from us.** An AI shopper uses it to read the store's plans and get a checkout link. We added Bilt to it:

| Tool | What it does | Real or demo |
|---|---|---|
| `checkout_with_bilt(plan_id, points?, available_points?)` | Opens a **Bilt Checkout** session for the plan's first payment, minus the points the member chose. Works on **any Whop store**: points come off the amount Bilt is asked for, and nothing is written to the store. The price comes from Whop, never from the model. The member pays on Bilt's own page; the agent never pays. | **Real** Bilt Checkout (staging); **demo** points value |
| `bilt_checkout_status(link)` | Reports "paid" only when Bilt says `COMPLETED` | Real |
| `check_affordability(...)` | **Overdraft warning:** compares the price to the member's available credit, which the agent reads from Bilt's Member MCP | Real data, read-only |
| `create_points_coupon(plan_id, points)` | The older path, kept on our own store only: turns points into a single-use Whop discount | Real Whop code; **demo** points value |
| `apply_bilt_cash(plan_id, amount_usd)` | Shows what spending Bilt Cash on a Whop checkout would look like | Real Whop code; **demo**: no Bilt Cash spent |

**The member's own data** (points, Bilt Cash, available credit) comes from **Bilt's Member MCP**, connected next to ours. Our server never sees their Bilt account.

**One flow, on any Whop store** (verified in a live trial; the public MCP gets this once our pending redeploy lands): "Get me Legible Monthly from Momentum Labs and pay with Bilt. I'd like to use some points. Warn me if I'd go over my limit."
- The agent reads the member's points and available credit from Bilt's Member MCP.
- It **asks the member** how many points to use, then checks affordability.
- It calls `checkout_with_bilt` with those points. Bilt is asked for the first payment minus the points' demo value.
- The member pays on Bilt's page, and the agent confirms it's paid.

## Proof

- **Pay with Bilt:** 12 of 12 AI-shopper runs correct, each in the 3-call minimum, about 11 s per run ([bench/results/bilt-sonnet-5-5.md](../bench/results/bilt-sonnet-5-5.md)).
- **Points, Bilt Cash, overdraft:** 56 runs on Sonnet and Haiku ([bench/results/bilt-v2-summary.md](../bench/results/bilt-v2-summary.md)).
  - Overdraft check and Bilt Cash demo: 4/4 on both models.
  - The re-registered points tasks (v3): Sonnet 12/12, Haiku 11/12.
  - The first round (v2) exposed a missing balance guard, now fixed: 2 Sonnet runs minted a coupon without reading the balance ([summary](../bench/results/bilt-v2-summary.md)).
  - Asked to spend more points than the member had, the agents refused and gave the real balance.
  - No launch code leaked.
  - Every points or Bilt Cash answer said it was demo data.
- **Live trial on someone else's store** (DesignForge Pro, not ours): 200 points (demo value, $2.50) came off a $499.00 first payment, so Bilt staging was asked for **$496.50**. Zero writes to Whop (`npm run trial:bilt-points -w @legible/mcp`).
- **Earlier trial on our store:** 1,600 points (demo value) became a $20 Whop coupon, and Bilt was asked for the remaining **$19.00** of a $39 plan.

## Why Bilt would build it

- **Reach:** points and Bilt Cash become spendable at every Whop store's checkout, not just inside Bilt.
- **Agent-ready:** Bilt becomes the default way an AI agent pays, which matters as more shopping moves to agents.
- **Bilt stays the checkout:** money moves on Bilt's page, so Bilt keeps the payment, the data and the rewards loop.

## What's missing from Bilt today (the bonus answer)

Full list with sources: [docs/bilt-gaps.md](bilt-gaps.md). The top three:
1. **No API to redeem points** at a partner checkout, at a Bilt-set rate. We had to use a made-up 1.25¢ per point.
2. **No API to spend Bilt Cash** outside Bilt (a hold, then capture). Our Bilt Cash tool is a stand-in.
3. **Checkout is limited to one hackathon test merchant,** so a payment can't start the creator's membership.

Also: the Member MCP's 71 tools are heavy for an agent to load, and available credit comes back as a display string, not a number.

## Honest limits

- Bilt Checkout is **staging**: test cards, Bilt's test merchant.
- The points and Bilt Cash values are **demo data** (a made-up 1.25¢ per point). **Points are not actually deducted** from the member's Bilt account; that needs Bilt's redemption API (gap 1).
- Points work on any Whop store, capped at 1,000 per checkout. They never cover the whole first payment: at least $1.00 is left for Bilt.
- Whop coupons (`create_points_coupon`, `apply_bilt_cash`) are minted only on **our own** store (Momentum Labs).
- **The points-balance check depends on the agent.** Our server can't see the member's Bilt account, so `checkout_with_bilt` trusts the `available_points` the agent read from Bilt's MCP. The refusals in the benchmark are the agent cooperating, not enforcement. Real enforcement needs Bilt's redemption API (gap 1).
- Benchmarks replay recorded Member MCP reads. Bilt's write tools were never called.

## Try it

Once the redeploy is live:

```bash
claude mcp add --transport http legible-momentum https://legibleperi.netlify.app/mcp/momentum-labs-57cd
claude mcp add --transport http --client-id hackathon-connector --callback-port 45454 bilt https://mcp.bilt.com/mcp
```

Code: [mcp/src/bilt-store-checkout.ts](../mcp/src/bilt-store-checkout.ts), [promo.ts](../mcp/src/promo.ts), [bilt-cash.ts](../mcp/src/bilt-cash.ts), [overdraft.ts](../mcp/src/overdraft.ts). Idea write-up: [docs/ideas/bilt-cash-checkout.md](ideas/bilt-cash-checkout.md).
