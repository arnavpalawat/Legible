# Idea: spend Bilt Cash on creator-store checkouts (Whop)

Status: **idea + demo stand-in.** Bilt has no API to spend Bilt Cash outside Bilt today. The demo tool (`apply_bilt_cash` on the store MCP) shows what it would look like, and every result says so in plain words. No Bilt Cash is checked or spent.

## The member problem

- Bilt Cash is a separate, dollar-denominated balance that members earn on Bilt. It is not points.
- Today it can only be spent inside Bilt's own catalog. A member with a Bilt Cash balance can't use it at the stores where they actually buy things: courses, communities, software and memberships sold on creator platforms like Whop.
- So the balance sits there. For the member it feels like an arcade currency: you can see it, but you can't spend it where you shop.

## The idea

**Let members pay with Bilt Cash on any creator-store checkout, and let their AI agent do it for them.**

1. The member asks their agent: "Get me DesignForge Pro yearly and use my Bilt Cash."
2. The agent reads the member's Bilt Cash balance from Bilt's Member MCP (`get_bilt_cash_info`), read-only.
3. The store's MCP applies that balance at checkout, up to the price. In the demo, this is a single-use Whop discount code worth that many dollars.
4. The member pays any remainder with **Pay with Bilt** (Bilt Checkout) on Bilt's own page. The agent never pays.
5. Before anything is opened, the agent warns if the purchase would take the member over their available credit (`check_affordability`, the overdraft warning).

Points work the same way (`create_points_coupon`), at a value Bilt would set. The demo uses a made-up 1.25¢ per point.

## Why Bilt would build it

- **Reach:** Bilt Cash and points become spendable across millions of creator-store checkouts, not just Bilt's catalog.
- **Agent-ready:** shoppers increasingly buy through AI agents. A Bilt tool on every store's MCP makes Bilt the default way an agent pays.
- **Bilt stays the checkout:** money moves on Bilt's hosted page, so Bilt keeps the payment, the data and the rewards loop.

## What Bilt would need to add (the bonus answer)

| Missing today | What it unlocks |
|---|---|
| An API to **spend Bilt Cash** at a partner checkout (a hold, then capture or release) | Real Bilt Cash at checkout instead of our discount-code stand-in |
| An API to **redeem points** at a partner checkout, at a Bilt-set rate | Real points at checkout instead of the dummy 1.25¢ |
| A Checkout line item or tender type for "Bilt Cash / points applied" | One Bilt receipt showing cash, points and card together |
| Bilt Checkout open to merchants beyond the single hackathon test merchant | The payment actually starting the creator's membership |
| An "available to spend" field shaped for agents | A reliable overdraft warning without stitching several card fields together |

More gaps from our benchmark: [docs/bilt-gaps.md](../bilt-gaps.md).

## Honest limits of the demo

- **No Bilt Cash or points are checked or spent.** The discount is a real Whop promo code on **our own** store (Momentum Labs), labelled as demo data.
- **Bilt Checkout is staging,** paid with test cards, and its payee is Bilt's hackathon test merchant. Paying does not start the Whop membership.
- **The member's balances come from Bilt's own Member MCP.** In benchmarks they are replayed from a recording, never called live. Our store MCP never sees the member's Bilt account.
