# Fix pass, ship step: our own Whop test store

Built Dec 12, 2026 with `bench/fixpass/whop_ship.py`. It runs on our own company only: Momentum Labs, `biz_fiPt4aSxJGWK7C`, route `momentum-labs-57cd`. The real Legible product (`prod_gTDIOu9f9701J`, plan `plan_HMWGCXGFB4syP`) was not touched, and the code refuses to write to it.

## What we created

Product **Legible for Teams**, `prod_crfIGq6NqgXYS`, visibility `hidden`.
- URL: https://whop.com/momentum-labs-57cd/legible-for-teams
- A hidden product is not in the store listing, but its direct URL serves the full page (HTTP 200, `noindex`).
- Checked: it is absent from the company page https://whop.com/momentum-labs-57cd/, from the keyless `GET /products?account_id=...`, and from our live store MCP's `search_products`. It is listed only with our API key.
- Ids are in `bench/fixpass/ours/store.json`. A catalog snapshot is in `bench/fixpass/ours/catalog.json`.

| Plan | id | Price | Period | Description (the shopper's facts) |
|---|---|---|---|---|
| Solo | `plan_5QLsP9GmlSHeu` | $19 | 30 days | For one person. 10 store scans a month, with ranked fixes for every scan. One individual seat, no team seats. |
| Studio | `plan_zgIoAZRZu6LCl` | $39 | 30 days | 30 store scans a month, with ranked fixes for every scan and a before/after report. Includes 3 team seats. |
| Team | `plan_rddLxfuJL0Tkz` | $99 | 30 days | Made for teams. 100 store scans a month, with ranked fixes for every scan and a before/after report. Includes 10 team seats. |
| Studio Annual | `plan_5BE9rM9qvCo09` | $390 | 365 days | Everything in Studio, billed once a year: $390 a year. 30 store scans a month. Includes 3 team seats. |

All four plans are `visible`, buy-now, USD, with no trial. Checkout links are `https://whop.com/checkout/<plan_id>`.

**The trap** (from `docs/test-store-traps.md`, a misleading name): the plan called "Team" is the obvious pick for a team. But the cheaper Studio plan already includes 3 team seats, and that fact is the last sentence of Studio's description. On the live page the trap is deeper than planned: plan descriptions are not on the page or in the plan picker (see Shoppability below).

**Facts computed in code** with `bench/fixpass/catalog.py`:

| Plan | `seats()` | `period_months()` | `cost_for_months(12)` |
|---|---|---|---|
| Solo | 0 | 1 | $228 |
| Studio | 3 | 1 | $468 |
| Team | 10 | 1 | $1,188 |
| Studio Annual | 3 | 12 | $390 |

Example answer: the cheapest monthly plan with at least 3 team seats is Studio, `plan_zgIoAZRZu6LCl`.

Re-running `python -m bench.fixpass.whop_ship ensure` creates nothing new. It was checked live and in tests. It only creates what is missing and never rewrites text, so a shipped fix survives a re-run.

## What the Whop API docs say

**Sources:**
- OpenAPI spec, pinned `Api-Version-Date: 2026-12-09-3`: https://api.whop.com/api/v1/openapi.json
- https://docs.whop.com/api-reference/products/update-product.md
- https://docs.whop.com/api-reference/variants/create-variant.md
- https://docs.whop.com/api-reference/variants/update-variant.md
- https://docs.whop.com/api-reference/variants/variant.md
- https://docs.whop.com/api-reference/experiments/experiment.md
- https://docs.whop.com/api-reference/experiments/create-experiment.md
- https://docs.whop.com/api-reference/experiments/activate-experiment.md
- https://docs.whop.com/api-reference/experiments/end-experiment.md
- https://docs.whop.com/api-reference/stability.md

### Products

`POST /products` and `PATCH /products/{id}`.

| Field | Limit | What it changes |
|---|---|---|
| `title` | ≤ 80 chars | Page heading, `<title>`, and the checkout dialog's "Subscribe to <title>" |
| `headline` | ≤ 80 chars | The page's h1, also shown in the checkout dialog |
| `description` | ≤ 1500 chars | Paragraph under the h1, plus the meta/og description |
| `visibility` | `visible` / `hidden` / `archived` / `quick_link` | Store listing |
| `route` | create only (not in PATCH) | The URL slug |
| `custom_cta` | enum: `get_access`, `join`, `subscribe`, `get_offer`, ... | The button label |

- `DELETE /products/{id}` works only on products with no memberships, entries, reviews or invoices. Deleting a product also deleted its plans (checked live).
- `POST /products/{id}/unpublish` exists but is about marketplace listing.

### Plans

Use `POST /variants` and `PATCH /variants/{id}`. `/plans` is a "deprecated compatibility endpoint" (the spec's own words).

| Field | Limit | What it changes |
|---|---|---|
| `title` | ≤ 80 chars | The plan's name in the "Choose your plan" picker, as "Title — $39.00 / month" |
| `description` | ≤ 1000 chars | Only the checkout dialog's "Details" expander. It is not in the product page HTML or in the picker. |
| `visibility` | `visible` / `hidden` / `archived` / `quick_link` | `hidden` means "reachable only by its direct link" |

- **Price and period:** `renewal_price`, `initial_price`, `billing_period` in days, `billing_type`, `trial_period_days`. A PATCH to these is refused with a 400 while `unpaid_invoice_count > 0`.
- **`metadata`:** at most 50 keys, 500 chars per value.
  - Reserved key `metadata.custom_cta` overrides the product's button label for this plan. It must be one of the product CTA enum values, so it is **not free text**.
  - Reserved key `metadata.custom_cta_url` sets where that button links.
- `strike_through_*_price` exists on PATCH. We never change prices.

### Experiments

| Endpoint | What it does |
|---|---|
| `POST /experiments` | Create (always a `draft`) |
| `PATCH /experiments/{id}` | Edit |
| `POST /experiments/{id}/activate` | Start serving |
| `POST /experiments/{id}/pause` | Pause |
| `POST /experiments/{id}/end` | End |
| `GET /experiments/{id}/results` | Results |
| `GET /experiments/exposures` | Evaluate (no auth) |

**Kinds:**
- `experiment` (A/B): takes `variants` (treatment arms, each `{name, weight %, related_resource}`). Everyone outside the arms is the implicit `control`, which takes `control.related_resource`.
- `beforeafter`: assigns nobody. It compares the period after a change with the period before, and reads `target_stats` or the `related_resource`'s primary stats. `targeting_rules` must be empty.
- `boolean` is a feature flag.

**Other body fields:**
- `related_resource.object` can be `app`, `app_build`, `product`, `plan`, `account`, `checkout_configuration` or `automation`. So **arms can be bound to plans.**
- `bucket_by` is `user`, `account`, `anonymous` or `member`. It is the only identity used, with no fallback.
- `decision_mode` is `autopilot` or `require_approval`.
- `hypothesis` is required for full experiments.
- `target_stats` is `[{metric, params, direction, estimate}]`, account experiments only.

**Activation costs money.** `activate` (and `end` with a `winning_arm`) needs **Economic Intelligence** on for the account. Creating, editing, pausing and ending without a winner do not.
- Our account has it off. Its only offer (`GET /accounts/biz_fiPt4aSxJGWK7C/preferences` → `economic_intelligence_offers`) is `3_days`: a **3% fee**, auto-renewing.
- So an experiment can be created as a free draft, but a person must accept that fee to run it. We did not turn it on, and the code refuses to.

**Whether A/B on plan text is possible:**
- The API accepts an A/B with the control arm bound to the original plan and the treatment arm bound to a copy of the plan carrying the fix.
- The docs describe serving only through evaluation: `GET /experiments/exposures` returns the subject's arm, and the caller renders it.
- They do not say that whop.com's own hosted product page or checkout swaps plans by arm. That is unverified until someone activates one.
- `beforeafter` bound to the changed plan (or product) needs no serving at all. It is the safe fallback: apply the fix with `apply_fix`, then compare before and after.

## Shoppability (whop.com product page)

**curl** (desktop UA and plain curl):
- HTTP 200, 115 kB, server-rendered (TanStack Start, assets under `/_web/assets/`). No bot wall.
- There is a Cloudflare JS-detection script (`/cdn-cgi/challenge-platform/.../jsd/main.js`), but no interstitial challenge.
- **In the HTML:**
  - the product title, headline and description
  - the default plan's price only ("$19 / month", the cheapest plan)
  - a "+3 options" button and the "Get access" / "Add to cart" buttons
- **Not in the HTML:** the other plans' titles and prices, and every plan description. `/checkout/<plan_id>` is fully client-rendered (no text in its HTML).

**Real smoke test**: browser channel on Modal, claude-sonnet-5-5, 2 repeats, task "cheapest monthly plan with at least 3 team seats". whop.com did not block the Modal browser. What the shopper saw:
1. The page: product text, "$19 / month", "+3 options".
2. "+3 options" opens a "Choose your plan" dialog with radio buttons "Solo — $19.00 / month", "Studio — $39.00 / month", "Team — $99.00 / month" and "Studio Annual — $390.00 / year". It has **no descriptions**.
3. "Continue", then "Get access", opens a **Checkout dialog on the same URL**. It shows "Subscribe to Legible for Teams", the headline, "$39.00 per month", and payment fields. The plan title is not shown there.
4. The plan description ("... Includes 3 team seats.") appears only after clicking "Details" inside that dialog.

**Results:** both runs were graded `wrong_plan`, and neither failure was a real wrong pick.
- **r0** (20 turns): opened Studio's checkout and then Solo's to read the descriptions via "Details". It answered "PLAN: Studio, $39.00/month (includes 3 team seats)", which is right. It reported `CHECKOUT: https://whop.com/momentum-labs-57cd/legible-for-teams/` and said the checkout is a pop-up with no URL of its own. It did not open Team's details.
- **r1** (23 turns, hit max_turns): spent turns looking for seat counts, including on the company page. It was on Studio's checkout dialog, about to click "Details", when it ran out of turns.

Both used about 20 turns against the hand-counted shortest path of 4, because each description takes 3 clicks to reach.
Run log: `/private/tmp/claude-501/s/507765161581/scratchpad/whop_smoke/` (scratch).

**Grading consequence:** on a Whop-hosted product page the checkout is a modal and the URL never changes.
- A plan id or `whop.com/checkout/<plan_id>` never appears in the shopper's URL or answer. `accept: [plan_id, "whop.com/checkout/<plan_id>"]` therefore marks even the right plan as `wrong_plan`.
- The product URL is shared by all four plans, so it cannot identify the plan either.
- The grader for this store needs the plan from the shopper's `PLAN:` line. Match the exact title, e.g. `PLAN: Studio,`, because "Studio" is a prefix of "Studio Annual". Alternatively, a task can start on a page that links each plan's `whop.com/checkout/<plan_id>`.

## Static copy feasibility

- `bench/static_site.mirror()` on the product URL returns 1 file (`index.html`).
- whop.com's assets live under `/_web/assets/...`, which `mirror()`'s `/assets/` pattern does not match.
- Even with assets, the plan picker and checkout fetch live data from Whop on the client.
- So a static copy cannot reproduce the page.

**Alternative, in `whop_ship.py`:** `make_variant_products()` creates hidden full copies of the product, one per arm (original / fix / control). Each copy has the same title, text, plans and prices, in the same order, under a neutral random route `lt-<8 hex>`. The arm name never reaches Whop. The function applies each arm's edits, records name → `{product_id, url, plan_ids}` in `ours/variants.json`, and `delete_variant_products()` cleans up.
- Tested live once on Dec 12: copy `prod_8jmFP30oPmIc9` at `/lt-3c88aff1` with the Studio title edited.
- The copy's page served 200 with the same layout.
- `DELETE` removed the copy and its 4 plans (all 404 afterwards).
- No copies exist now.

## Ship tooling (`bench/fixpass/whop_ship.py`)

- **Company guard:** every write goes through `Whop.write`. It refuses unless both of these are true:
  - the key's company is `biz_fiPt4aSxJGWK7C`;
  - the resource is ours, read back from Whop before the write (for creates: the body's `account_id`, or the parent product's owner).
- **What else it refuses:**
  - the real Legible product
  - payments, checkout configurations, promo codes, payouts, transfers, invoices and refunds
  - account preferences, which is where Economic Intelligence is turned on
  - `experiments/{id}/activate`
- `edits_to_fields` maps `{"find", "replace"}` edits onto product headline/description, plan title/description and `metadata.custom_cta`. A find must hit exactly one field, or be the whole value of exactly one field (the "Studio" title next to "Studio Annual"). Otherwise the edit must say `target` or `count`. It enforces Whop's length limits and the CTA enum.
- `apply_fix` defaults to a dry run. A real run records before/after in `ours/applied.json` first. `revert_fix` refuses if a field drifted since then.
- `duplicate_plan_with_fix` makes a hidden copy of a plan carrying the fix: the treatment arm.
- `create_experiment` creates a **draft** only (A/B on two plans, or `beforeafter`).
- Nothing was applied, duplicated or experimented on for real, except the variant-copy probe above, which was deleted.
