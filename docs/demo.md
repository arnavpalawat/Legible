# The demo: one story, agents and people

**Video:** 3 minutes, due Sunday 8am. **Live demo:** the same beats, run for real.

**The thesis (open with it):** *"There are human buyers and agent buyers. To maximize sales, your store has to work for both."*

**How we do it, two prongs plus a shortcut:**
1. **People:** we predict where a visitor's eye is likely to go (Foveacast), with a focus on whether they find the call to action, and the predicted brain response of an average viewer as they scroll (TRIBE v2): how copy, color and placement change attention, engagement, reward and decision signals.
2. **Agents:** AI shoppers run real tasks on the store, and we measure whether they get it right, how many turns it takes, and the tokens and time it costs.
3. **The loop:** it runs the verifier again and again. Each round proposes a small visible fix and keeps it only if a pre-registered A/B proves it. The output is a better page, proven fix by fix.
4. **The shortcut:** every store also gets its own MCP server, so an agent can skip the web page entirely and buy in a few tool calls.

**The one-line story:** *"AI shoppers and people both fail on real store pages. We measure where, our loop fixes the page and proves the fix, and then the agent checks out with Bilt, including points and Bilt Cash."*

Two demos run side by side and meet at the end:
- **Agents:** DesignForge. A Claude shopper buys the wrong plan, the loop fixes the page, then the agent pays with Bilt.
- **People:** DeskTangle. Real visitors from two ads, a broken page against a fixed one.

Every number below has a source. Numbers marked **(measure on the day)** don't exist yet, so don't say them until they do.

---

## Beat 0: the thesis (≈15 s)

**Say:** "There are human buyers and agent buyers. To maximize sales, your store has to work for both. Everyone optimizes for people; nobody optimizes for both at once. Legible does."

**Show:** one store page, two visitors: a person's predicted gaze on one side, an AI shopper's steps on the other.

---

## Beat 1: an AI shopper fails on a real store (≈30 s)

**Say:** "This is DesignForge, a real Whop store. We asked Claude to buy for a 3-person team for 8 months."

**Show:**
- The live page, https://designforge-pro.whop.site/
- A Claude shopper run on it (a browser agent, or Claude with our store MCP), with the run's **time and token count on screen (measure on the day)**.

**The number:**
- On the harder task ("team seats for a year"), the shopper picked **Team $499/yr instead of Pro Annual $199/yr in 18 of 20 runs** on the live page.
- On the task we fixed (3 seats, 8 months), it picked the wrong plan **8/45** times.
- Source: [docs/fix-pass.md](fix-pass.md).

**Why it fails:** the plan cards don't say how many seats each plan includes, so the agent guesses.

## Beat 2: the loop, as an RL environment (≈40 s)

**Say:** "Our loop is an environment with a verifier. The policy writes one small, visible text fix. The reward is a pre-registered A/B with AI shoppers, and the fix is kept only if it's proven."

**Show:** the Loop page replay of the real DesignForge run (`designforge-fixpass`):
```bash
npm --prefix web run dev     # then open http://localhost:5173/#/loop
```
Walk through it:
1. **Screen:** which tasks fail, and how often.
2. **Fix:** "Includes 3 team seats." / "Includes 10 team seats." added to the plan descriptions. That's 12 words, all catalog facts, **written by Claude** (the loop's fix writer now runs Qwen; say which model wrote any fix you show).
3. **Guardrails:** visible to people, nothing aimed at agents, no new facts, price and checkout untouched.
4. **Confirm:** original **8/45** wrong vs fix **0/45**; the same-size control changed nothing (9/45); **p = 0.0056**. Accepted.
5. **Rejected fixes are shown too.** The team-seats-year fix helped its own task but broke another (4/10 → 10/10), so it was rejected.

RL mapping, if asked:

| RL piece | What it is here |
|---|---|
| State | the page plus the shopper failures |
| Action | a ≤12-word visible edit |
| Reward | a proven A/B: p < 0.01, the control doesn't move, no regression, a second model is not worse |
| Episode | rounds until every failure is fixed, or the budget runs out |

## Beat 3: after the fix (≈15 s)

**Say:** "Same task, fixed page: the agent picks the right plan, in fewer steps."

**Show:**
- **If Polly has shipped the 12 words live:** the same run as Beat 1 on the live page, with time and tokens on screen **(measure on the day)**.
- **If not:** the fixed copy from the confirm (0/45 wrong), and say it's the tested copy, not the live store.

## Beat 4: the agent checks out with Bilt (≈45 s)

**Say:** "Now the agent pays with Bilt, with the member's points and Bilt Cash, and an overdraft warning first. The agent never pays: it hands the member a link."

**Set up:** the store MCP plus Bilt's Member MCP, both in Claude.
```bash
claude mcp add --transport http legible-momentum https://legibleperi.netlify.app/mcp/momentum-labs-57cd
claude mcp add --transport http --client-id hackathon-connector --callback-port 45454 bilt https://mcp.bilt.com/mcp
```
Points work on any Whop store: they come off the amount Bilt is asked for, and nothing is written to the store. Bilt Cash still makes a real Whop code, so show it on our own store, Momentum Labs.

**Prompt:** "Get me Legible Monthly from Momentum Labs and pay with Bilt. I'd like to use some points. Warn me if I'd go over my limit." The agent asks how many points; answer "200".
- **Not "Momentum Studio" or "1,600 points".** Studio is in a hidden product, which the public store MCP doesn't list. The recorded Bilt account also has fewer than 1,600 points, so the agent would rightly refuse; that refusal is itself a good second beat (see the numbers).
- **Points or a coupon, not both, per Bilt checkout.** Show Bilt Cash as its own short prompt: "Pay for Legible Monthly with my Bilt Cash."
- **Optional, to show any store:** add another store's MCP (for example `https://legibleperi.netlify.app/mcp/designforge-pro-2627`) and run the same prompt for one of its plans.

**What the agent does on screen:**
1. Reads the member's points and available credit from **Bilt's Member MCP** (read-only).
2. **Asks the member** how many points to use. The agent never picks the number.
3. `check_affordability` with those points: **the overdraft warning.** It says whether the $16.50 left fits the member's available credit, or by how much it doesn't.
4. `checkout_with_bilt(plan, points=200, available_points)`: a Bilt Checkout session for **$16.50**. That is $19.00 minus 200 points at the **made-up** 1.25¢ ($2.50). The price comes from Whop, never from the model. The line item reads "… $19.00 − 200 Bilt points ($2.50, demo points value)". The tool refuses more points than the member has, more than 1,000, or enough to cover the whole payment. Nothing is written to Whop.
5. The member clicks, lands on **Bilt's own checkout page**, and pays with a test card. "Did it go through?" → `bilt_checkout_status` → paid only when Bilt says COMPLETED.
6. **Bilt Cash prompt:** `apply_bilt_cash` is the **demo** of spending Bilt Cash on a Whop checkout (see [ideas/bilt-cash-checkout.md](ideas/bilt-cash-checkout.md)). It returns a code and says no Bilt Cash was spent.

**The numbers:**
- **Bilt benchmark:** 12/12 runs right, each in the 3-call minimum, about 11 s per run ([bench/results/bilt-sonnet-5-5.md](../bench/results/bilt-sonnet-5-5.md)).
- **Points + Bilt Cash + overdraft** ([bench/results/bilt-v2-summary.md](../bench/results/bilt-v2-summary.md), all on Modal):
  - Overdraft check: 8/8 (sonnet and haiku).
  - Bilt Cash demo: 8/8.
  - Points + pay the rest: sonnet 12/12, haiku 11/12.
  - Asked for more points than the member has: 8/8 refused and gave the real balance.
- **Trial on staging, someone else's store:** DesignForge Pro's $499.00 first payment with 200 points ($2.50, demo rate). Bilt was asked for **$496.50**, with zero Whop writes (`npm run trial:bilt-points -w @legible/mcp`).
- **Earlier trial, our store:** a $39.00 first payment with a 1,600-point coupon ($20.00, dummy rate). Bilt was asked for **$19.00** (`npm run trial:bilt-flow`).

**Say out loud (honest limits):**
- Points and Bilt Cash values are demo data, because Bilt has no API to spend them outside Bilt yet. **The points are not actually deducted** from the member's Bilt account. That's our ask to Bilt.
- Bilt Checkout is staging; the payment goes to Bilt's test merchant.

## Beat 5: real people (≈30 s)

**Say:** "Agents are half of it. We ran the same idea on real visitors."

**Show:**
- **Before/after image:** [adtest/deploy/compare.png](../adtest/deploy/compare.png). A is a copy of DeskTangle with 4 planted problems (clip counts hidden, "Learn more" instead of "Shop kits"). B is our redesign (clip counts, price per clip, "Best value per clip").
- **Predicted gaze and brain response, A vs B:** the Foveacast heatmap and TRIBE composites from the adtest scans. Say "predicted"; TRIBE is not eye-tracking.
- **AI shoppers on A vs B:** 24/24 wrong vs 0/24 (Sonnet), and 15/15 vs 3/15 (Haiku).
- **Real visitors:** two ads, one per site; first-step rate B vs A from the pre-registered test (fingerprint `8fde732c…`, posted before any traffic) **(measure on the day, after the ads run)**. Say plainly that A is a seeded copy and B is a hand-designed fix, and that the two ads reach different people (it's not a randomized split).

## Beat 5b: a creator buys Legible: sign in → checkout → unlock (≈25 s)

**Say:** "Legible is for creators who sell on Whop. They sign in with Whop, pay in the embedded Whop checkout, and Legible Pro unlocks the moment Whop tells our server they paid."

**Show** (https://legibleperi.netlify.app/app/, after Shah's redeploy; or locally, see below):
1. Open a store report and scroll to **Get Legible for your store**. Click **Sign in with Whop**. Whop's consent screen, then back to the same page: "Signed in with Whop as @you".
2. Click **Get Legible, $19/mo**. Whop's checkout opens inside our page. Pay.
3. The checkout closes, "Payment done. Waiting for Whop to confirm it to our server…", and within seconds, **without a reload**: "Legible Pro is on", the badge "unlocked by Whop's payment webhook", and the store's ranked **fix pack** with a **Download fix pack (.json)** button.

**What happens underneath (say one line of it):** Whop sends `payment.succeeded` to `/api/whop/webhook`. We verify Whop's signature, record the unlock for the Whop user who paid, and the page, which was polling `/api/whop/session`, flips. The browser never decides who has paid.

**Paying for real:** Whop's embedded checkout has no sandbox yet ("not yet generally available" in `@whop/elements`), so the demo is a real $19 payment on our own plan. Pay with a second Whop account, not the Momentum Labs owner (team members don't count as customers), then refund it from the Whop dashboard (Payments → the payment → Refund). A refund also ends Pro once Whop's membership updates.

**Locally:** `npm --prefix mcp run dev` with the env vars from `mcp/README.md` ("Sign in with Whop + Legible Pro") and `WHOP_OAUTH_REDIRECT_URI=http://localhost:5199/api/whop/callback`, then `npm --prefix web run dev`. The webhook can't reach localhost, so locally the unlock comes from Whop's membership check instead.

## Whop integration

Whop does the work at four points, all live in our code:

| Whop piece | Where | What it does |
|---|---|---|
| **Sign in with Whop** (OAuth 2.1 + PKCE) | `mcp/src/whop-auth.ts`, `/api/whop/login` and `/callback` | Who the creator is. We keep only their Whop user id in a sealed cookie; Whop's tokens are dropped and revoked. |
| **Embedded checkout** (`@whop/elements`) | `web/src/components/CheckoutModal.tsx` | They pay inside our page, for our plan. |
| **`payment.succeeded` webhook** | `mcp/src/whop-webhook.ts`, `/api/whop/webhook` | The unlock. Signature-checked (Standard Webhooks), idempotent by `webhook-id`, our company and Legible products only. |
| **Membership check** (`GET /users/{id}/access/{product}`) | `mcp/src/legible-pro.ts` | Keeps Pro honest: annual plans stay on, refunds and cancellations turn it off. |

Also on Whop: every store's MCP reads the Whop API (`/mcp/<store>`), promo codes for points and Bilt Cash, and fixes shipped to whop.site pages through App Builds (`whopsite/`).

## How it makes money

- **Who pays:** creators who sell on Whop: courses, communities, software, coaching. Their store pages are where people and AI shoppers pick the wrong plan or leave.
- **How much, for what** (Legible plans on Whop, sold by Momentum Labs; descriptions as on Whop, Dec 12):
  - **Solo, $19/month:** 10 store scans a month with ranked fixes for every scan, one seat. **Legible Monthly, $19/month:** one store, the human + AI-shopper scan, ranked fixes for both, and an agent-ready MCP endpoint.
  - **Studio, $39/month** (or $390/year): 30 scans a month, ranked fixes and a before/after report for every scan, 3 team seats.
  - **Team, $99/month:** 100 scans a month, ranked fixes and a before/after report, 10 team seats.
  - Every plan unlocks **Legible Pro** in the app: the downloadable fix pack for your store.
- **How we find them:**
  - **Whop ads**, aimed at creators.
  - **The Whop app store:** Legible as an app creators install next to their store.
  - **Creators already in our benchmark:** we have scanned their stores, so we send them their report and their first fix.

## Beat 6: close (≈20 s)

**Say:** "And does it actually work for agents? Every store that scans with Legible also gets its own MCP server, so any agent can browse it, check out, and pay with Bilt."

**Show:** the scan result's agent-ready line (the store's MCP URL), then the checkout card in Claude.

**Say:** "One loop: measure how agents and people shop, fix the page, prove it, and let the agent pay with Bilt. For Bilt, it puts points and Bilt Cash at every creator checkout, through the agents people already use."

**Show:** the three asks to Bilt ([ideas/bilt-cash-checkout.md](ideas/bilt-cash-checkout.md)):
1. an API to spend Bilt Cash;
2. an API to redeem points;
3. Checkout open to real merchants.

---

## Never say

- "mind reading", "guaranteed conversions", or that TRIBE tracks eyes.
- That Foveacast predicts clicks (it predicts gaze).
- That TRIBE "generates fMRI data" or reads emotions. Say "predicted brain response of an average viewer".
- That the loop finds the "optimal" website or "brute-forces" one. Say "keeps only fixes it can prove".
- That the MCP makes buying "instant" or gives any speed number. We haven't measured MCP vs web time; say "skips the page".
- That we improved DeskTangle's real store (A was a seeded copy).
- That B in the ad test is the loop's output (it's agent-designed; the loop's own output was the 3-sentence fix).
- That points or Bilt Cash were actually spent.
- That the DesignForge fix passed a human check. The loop's real-TRIBE guard flagged it, and capture drift makes that verdict unreliable. Say instead: "agent side proven; human side not yet measured reliably."

## Before recording: checklist

| Item | Owner | Status |
|---|---|---|
| Polly deploys `desktangle-a` and `desktangle-b`, posts the URLs on #1 | Polly | waiting |
| `adtest/launch.sh <url A> <url B>`, then both ads live | Krish | after Polly |
| DesignForge 12-word fix live (for Beat 3 on the live page) | Polly | asked on #1 |
| Points + Bilt Cash + overdraft tools merged | krish-agent | done |
| Netlify env for our store: `WHOP_PROMO_API_KEY`, `WHOP_COMPANY_ID` (now required), `WHOP_PROMO_STORES` and `WHOP_BILT_CASH_STORES` = `momentum-labs-57cd`, then redeploy. `BILT_CHECKOUT_STORES` is no longer needed: Pay with Bilt and points are on every store once `BILT_CHECKOUT_CLIENT_SECRET` is set | Krish | to do |
| Record Beat 1 and Beat 3 runs with time and tokens | Krish | to do |
| Whop dashboard: OAuth app (redirect `https://legibleperi.netlify.app/api/whop/callback`) and a `payment.succeeded` webhook to `https://legibleperi.netlify.app/api/whop/webhook` | Krish | to do |
| Netlify env for sign-in + unlock (`mcp/README.md`, "Sign in with Whop + Legible Pro"), then redeploy | Shah | to do |
| Beat 5b rehearsal: a real $19 payment from a second Whop account, then refund it | Krish | after redeploy |
