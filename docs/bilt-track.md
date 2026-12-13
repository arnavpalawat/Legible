# Bilt Track: guide summary and our plan

Sources:
- "Bilt Hackathon Track Guide" (Miles Love, Dec 11, 2026), a PDF given to participants
- the public tool reference at https://mcp.bilt.com/docs (checked Dec 11)

> **Secrets:** the PDF contains a staging **client secret** for Bilt Checkout. It is **not** in this repo, and must never be: the repo is public. Put it in `.env.local` as `BILT_CHECKOUT_CLIENT_SECRET` and use it only on the server.
> The guide's own rules: don't share accounts or credentials, and don't commit or screenshot tokens.

---

## The challenge

Build a working slice of a **Bilt product that doesn't exist yet**, using the live **Bilt Member MCP** and **Bilt Checkout**.
- Pick a current Bilt line (rent, dining, travel, the card) or one Bilt is growing into (mortgage, condo/HOA, student housing).
- Show what Bilt could become.

**Judged on:**
1. How clearly the idea ties to a **real Bilt member problem**.
2. How much of it **works end to end**.
3. Whether Bilt would **want to build it for real**.

**Bonus:** tell Bilt what's **missing from the MCP or Checkout** today that would unlock the idea.

**Prize:** $1,500 for 1st. Judged by Bilt's CTO and engineers.

**Idea starters** (prompts, not a checklist):
- **Agentic shopping:** "stock my new apartment's kitchen under $300" becomes a cart, then Checkout.
- **Move-in concierge:** an agent builds and checks out a move-in bundle.
- **HOA/condo marketplace:** a conversational checkout for building services.
- **Dining and experiences:** an agent plans a night out with Bilt partners and completes the purchase.
- **Homeownership helper:** a purchasable starter list after closing.

---

## Bilt Member MCP (production, real accounts)

| Setting | Value |
|---|---|
| Endpoint | `https://mcp.bilt.com/mcp` (Streamable HTTP) |
| Auth | OAuth 2.1 authorization code + **PKCE (S256)**; consent screen required |
| Hackathon client ID | `hackathon-connector` (public client, no secret) |
| Authorization endpoint | `https://www.bilt.com/realms/BILT/protocol/openid-connect/auth` |
| Token endpoint | `https://www.bilt.com/realms/BILT/protocol/openid-connect/token` |
| Redirect URIs (exact match) | `http://localhost:45454/callback` or `http://127.0.0.1:45454/callback` |
| Scope | `member:account:manage` (the only scope) |
| Protected resource metadata | `https://mcp.bilt.com/.well-known/oauth-protected-resource/mcp` |

**Claude Code setup:**
```bash
claude mcp add --transport http --client-id hackathon-connector --callback-port 45454 bilt https://mcp.bilt.com/mcp
```
Then run `/mcp`, select `bilt` and sign in. Sign-in uses your phone number and a one-time code.

**What the tools cover:**

| Area | Read | Actions |
|---|---|---|
| Points and Bilt Cash | Balance, tier, earning history, credits, transfer partners and bonuses, linked programs, status matches, referrals | none |
| Bilt Card | Balance, due date, transactions, statements, spend summaries, scheduled payments, sign-up bonus, delivery | `freeze_bilt_card`, `unfreeze_bilt_card` |
| Rent and mortgage | Rent balance and history, autopay status, leases and units, housing invoices, mortgage details | none (read only) |
| Dining | Search restaurants, live availability | `make_reservation`, `cancel_dining_reservation` (Resy, OpenTable, SevenRooms) |
| Fitness | Classes, credits, bookings | `book_fitness_class`, `cancel_fitness_classes_booking` |
| Travel | Trips, bookings, receipts, refunds, airline credits, hotel and flight search, flight status, lounges | none (read only) |
| Offers and perks | `get_offers`, cardholder benefits, Rent Day offers | none |

**Not available:** rent payments, autopay changes and point transfers.

**Limits and behavior:**
- **Tokens:** access tokens expire after **15 minutes**. Refresh tokens last up to 5 days.
- **Rate limit:** **60 tool calls per minute per member**. Above that, wait `retry_after_seconds`.
- **Access ends:** the hackathon client is revoked the **Monday after the event**.
- **Write tools take effect immediately.** The assistant must show the action and get the member's OK first.
- **Errors:**
  - Tool errors return `isError: true` with a short code, e.g. `[RATE_LIMITED]` or `[ACCESS_NOT_ENABLED]`.
  - Declined requests return `success: false` plus an `error_code`. **Check the result body, not just the error flag.**
- **Identity:** always comes from the token. No tool accepts a member ID.

## Bilt Checkout (staging; no real money moves)

Source: [Checkout SDK quick start](https://developers.bilt.com/docs/#checkout-sdk/description/quick-start) (the link in the track guide). Checked Dec 11.

- **What it is:** a backend-to-backend Partner API. The **one-time hosted payment** flow is the one we use: our server opens a session with our own **line items**, and the member pays on a **Bilt-hosted** checkout page.
- **Credentials:** client ID `partner-bilt-hackathon`. The client secret is in the PDF; keep it in `.env.local` only, never in the repo or the browser.

| Step | Call |
|---|---|
| 1. Token | `POST https://staging.biltrewards.com/realms/enterprise-partner/protocol/openid-connect/token`, client-credentials grant. Tokens last about 15 min. Scope and audience are bound to the client; never send them |
| 2. Session | `POST https://staging.partnerapi.biltrewards.com/partner/checkout/v1/checkout-sessions`. Headers: `Authorization: Bearer …` and `Idempotency-Key: <uuid>`. Body: `integratorCustomerId`, `orderId`, `lineItems[]` (`integratorSkuId`, `title`, `lineItemType: "PRODUCT"`, `quantity`, `unitPriceCents`, `amountCents`, `currency`), optional `redirectOverrides` (`paymentSuccess`, `sessionCancel`, `sessionExpired`; https or `http://localhost:<port>`). Returns 200 with `status: OPEN`, `sessionId` and a one-time `launchCode` (about 5 min) |
| 3. Pay | Open `https://staging.biltrewards.com/checkout/{sessionId}#launchCode={launchCode}`. Staging accepts only Adyen test cards (listed in the docs) |
| 4. Result | `GET …/checkout-sessions/{sessionId}`: `status: COMPLETED`, `checkoutPaymentId` set. Webhooks (`checkout.session.*`, Standard Webhooks signing) are the source of truth; a 200 or 202 doesn't mean money moved |

**Notes:**
- **Line items:** per the docs, "if Bilt has set you up to send your own line items, `title` is required and any `integratorCustomerId` works"; otherwise you get 404 `CUSTOMER_NOT_FOUND`. The hackathon client is pinned to one merchant, so the line items we send are effectively our catalog. **Verified Dec 12:** 14 staging sessions opened `OPEN` with our own line items (one Whop plan each) and a random `integratorCustomerId`.
- **Reusing a session:** re-posting with the same `Idempotency-Key` while the session is open returns a new `launchCode` for the same session. Changing `orderId` starts a new session.
- **Also in the API:** headless payment, refunds, payment-method reads, session reads and a separate **Cart SDK** section. These aren't explored yet.
- **Design implication:** the payment page is **hosted by Bilt**. Our "recommended checkout" can change the cart, the line items (titles, grouping, quantities) and the steps before and after payment (our pages and redirects), but not Bilt's payment UI. Both benchmarks score the whole path: our cart page → Bilt's hosted page → our success page.

---

## Status (Dec 12): pay with Bilt in the store MCP

What we built, instead of a standalone concierge:
- **Pay with Bilt in the store MCP.** Any store that opts in gets `checkout_with_bilt` and `bilt_checkout_status` on its MCP (`mcp/src/bilt-store-checkout.ts`, see `mcp/README.md`).
  - The checkout is a Bilt Checkout staging session for the plan's first payment, priced from Whop.
  - The person pays on Bilt's hosted page. "Paid" only when Bilt says `COMPLETED`.
- **Member context comes from Bilt's own Member MCP,** connected next to the store's. The store MCP never sees the member.
- **Benchmark:** `bench/tasks/whop_bilt_v1.json`, with the Member MCP replayed (never live). claude-sonnet-5-5 got 12/12 runs right, each in the 3-call minimum, for $0.48 (`bench/results/bilt-sonnet-5-5.md`).
- **Gaps** for the bonus answer: `docs/bilt-gaps.md`.
- **Deploy:** Netlify needs `BILT_CHECKOUT_CLIENT_SECRET`, then a redeploy. Pay with Bilt (with points) is then on every store; `BILT_CHECKOUT_OFF=1` turns it off everywhere.

The section below is the original plan. The concierge it describes was dropped.

## How our product fits

Our product is a **benchmark for how well people and AI agents can shop**. A pure benchmark scores weakly on criteria 1 and 3, which want a member-facing product Bilt would build. So the plan pairs two things:

1. **A product slice members use: an agentic shopping assistant on Bilt.** This builds on the "agentic shopping" and "move-in concierge" starters.
   - A member says "I'm moving into a new apartment, stock the kitchen under $300, and book dinner nearby Friday."
   - The agent reads the member's context from the Member MCP (lease and unit, points, Bilt Cash, offers).
   - It builds a cart and hands off to Bilt Checkout (staging).
   - It books dining through `make_reservation` only after the member explicitly confirms.
2. **The benchmark as proof and as the bonus answer.**
   - Run the same member tasks across models (Claude, GPT, Qwen) and channels (Bilt MCP vs. a browser on bilt.com), measuring success, turns, tokens and time.
   - The failures and extra turns become the **"what's missing from the MCP/Checkout" report**. For example:
     - no tool for X
     - Checkout is limited to one merchant
     - no point-transfer action
     - responses that cost the agent extra turns
   - The human side (saliency + TRIBE) scores the checkout handoff screen we build.

**Pitch line for Bilt:** "We built the agent Bilt members will shop with, then benchmarked every model on real member tasks to show exactly what the MCP and Checkout need next."

### Constraints this puts on the benchmark
- **Real production accounts:**
  - Automated benchmark runs must **never call the six write tools** for real.
  - Write tools are **mocked** in benchmark runs, and the mock records what the agent *would* have done.
  - Real bookings happen only in the live demo, after the member says OK.
- **Rate limit (60 calls/min/member):**
  - Record real MCP responses once.
  - Replay them through a **record-and-replay mock MCP** for repeated benchmark runs.
  - Live calls only for spot checks.
- **Token expiry (15 min):** benchmark runners need refresh-token handling.
- **No tokens in logs, screenshots or the repo.**

## Open questions
- Who on the team has a Bilt account with a linked lease, the card or dining history? Tool results depend on it.
- ~~Can we send our own line items on the hackathon client?~~ Yes (Dec 12, see Status).
- Does `[ACCESS_NOT_ENABLED]` apply to our accounts? Test sign-in early.
