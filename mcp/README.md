# mcp/: Legible's MCP servers (deliverable 3)

**Live:** `https://legibleperi.netlify.app/mcp/<store>`, where `<store>` is a whop.com route, a `<sub>.whop.site` host or a `biz_` id (e.g. `/mcp/tpnetrading`, `/mcp/glowup-fitness.whop.site`; install guide at `/mcp/<store>/agents.md`). Public, no sign-in. Netlify project `legibleperi`; redeploy with `npx netlify-cli deploy --prod --filter @legible/mcp` from the repo root.

Node ≥ 23.6 runs the TypeScript directly; there is no build step. `npm install`, then `npm test`.

## Whop store MCP

Any public Whop store gets its own endpoint (Streamable HTTP, stateless). Name the store in any of three ways:

| URL | Store | Example |
|---|---|---|
| `/mcp/<route>` | The whop.com route: the `<route>` in `whop.com/<route>/<product>` links | `/mcp/glowup-fitness-319b` |
| `/mcp/<sub>.whop.site` | A creator's whop.site, by its full host | `/mcp/glowup-fitness.whop.site` |
| `/mcp/biz_<id>` | A Whop company id | `/mcp/biz_KE4aDla9ydXmoe` |

**Creators with a whop.site: use `/mcp/<sub>.whop.site`.** The subdomain is often *not* the route. `glowup-fitness.whop.site` sells under the route `glowup-fitness-319b`, while `whop.com/glowup-fitness` is a different, empty company. The server resolves a whop.site from the `whop.com/<route>/…` links on the page, then in its JS bundles (`assets/routes-*.js` first), then from the page's company id (`whop.setScope("biz_…")`). It resolves a `biz_` id with Whop's public `/companies/{id}`, with no key. Resolutions are cached for 10 minutes per warm instance. If a bare route 404s or has no products while `<route>.whop.site` sells under another route, the tools return an error that names the right endpoint instead of an empty store. `npm run smoke:resolve [origin]` checks all of this against Polly's four test stores.

The server needs **no Whop API key**: it uses Whop's public products, variants, reviews and company endpoints, which were checked live on Dec 11. If `WHOP_API_KEY` is set, Whop returns more fields.

| Tool | Source |
|---|---|
| `search_products(query?)` | `GET /products?account_id=`, plus `GET /variants?product_ids=` per product shown. One call is the store overview: name, about text, and every product with its plans and prices. A query that matches nothing widens (store name ignored, then any word, then every product) and says so in `note` |
| `list_plans(product_id)` | `GET /variants?product_ids=` (`/plans` is deprecated) |
| `get_plan(plan_id)` | `GET /variants/{id}` |
| `get_reviews(product_id)` | `GET /reviews?product_id=` |
| `get_policies()` | Company and product descriptions. There is no refund-policy source yet |
| `create_checkout_link(plan_id)` | The variant's own `purchase_url`. A person pays, never the agent |

- **Shortest flow, any store:** `search_products()` → `create_checkout_link(plan_id)`. The server's MCP `instructions` say so at connect time, and the tool descriptions point the same way. `list_plans`, `get_plan` and `get_policies` stay for agents that need them, but nothing in a purchase requires them.
- Plans and products must belong to the store, so one store's MCP can't hand out another store's links.
- `/mcp/<store>/agents.md` (also `/llms.txt`) holds the store description and install snippets for Claude Code, Claude, Cursor and ChatGPT.
- **Per-call log:** send `x-run-id: <id>` (or `?run_id=<id>`) and every tool call writes one JSON line: `{ts, run_id, store, tool, args, result_bytes, latency_ms, error}`. On Netlify it goes to the function log as `MCPLOG {json}` (filter on the prefix). Locally, `npm run dev` prints the same lines and, if `MCP_LOG_FILE` is set, appends them to that JSONL file. Only the run id is taken from headers, and args are store queries and Whop ids.
- **Local:** `npm run dev`, then `claude mcp add --transport http whop-tpnetrading http://localhost:8787/mcp/tpnetrading`.
- **Live check:** `npm run smoke [store]` runs every tool against the real store.
- **Netlify:** the `mcp` package is its own Netlify site (`mcp/netlify.toml`, function in `mcp/netlify/functions/`). Local: `npx netlify-cli dev --filter @legible/mcp`. Deploy: `npx netlify-cli deploy --prod --filter @legible/mcp`. In the Netlify UI, set the package directory to `mcp`.

## Pay with Bilt (store MCP, `src/bilt-store-checkout.ts`)

Opt-in per store. Two tools are added next to `create_checkout_link`, and the server's `instructions` gain one line about them.

| Tool | What it does |
|---|---|
| `checkout_with_bilt(plan_id, coupon_code?)` | Opens a **Bilt Checkout staging** session whose one line item is the plan's first payment. The title and price come from Whop (`initial_price_due` of a plan this store owns), never from the model. Returns `/mcp/<store>/bilt-checkout/<token>` for the person to click. With `coupon_code` (see "Points + pay the rest" below), the line item is the first payment minus the coupon |
| `bilt_checkout_status(checkout_link)` | Reads the session from Bilt. `paid` is true only when Bilt says `COMPLETED` |
| `check_affordability(plan_id, card_available_usd?, bilt_cash_usd?, coupon_code?)` | Read-only overdraft check (`src/overdraft.ts`). The agent passes the member's numbers from Bilt's Member MCP: `data.availableCredit` from `get_bilt_card_account_summary` (the display string, e.g. `"$1,234"`, is accepted as is) and `data.biltCashBalanceCents / 100` from `get_bilt_cash_info`. Returns the first payment (minus a valid coupon) and either `ok` or "this would put you over your available credit by $X". It never calls Bilt |

- **The person pays on Bilt's hosted page.** The agent never pays. Staging takes test cards only, so no real money moves.
- **Demo limit:** the payee is Bilt's hackathon test merchant, so paying doesn't start the Whop membership. The tool description says so.
- **The launch code never reaches the model or the logs.**
  - The tool opens the session and drops the launch code Bilt returns.
  - The link's token holds the order nonce, line item and expiry, sealed with AES-256-GCM. The key is derived from the client secret, and the store is bound as associated data. A link can't be forged, altered or used under another store.
  - A click re-posts the same line item with the same `Idempotency-Key` and `orderId`. Bilt answers with the same session and a fresh launch code. The person's browser gets a `302` to Bilt's page, with `no-store` and `no-referrer`.
  - Log args redact `bilt-checkout/<token>` to `[link]`.
- **Points (`points`, `available_points`):** applied on the Bilt side. Bilt is asked for the first payment minus points × 1.25¢ (demo value), and the line item says so. Nothing is written to the store, so it works on any store's plan. Refused: more than `available_points` (when the agent passes it), more than 1,000, or enough to leave less than $1.00. The points are not actually deducted from the member's Bilt account (no redemption API).
- **Limits:**
  - per warm instance: 25 sessions per sliding hour (a failed Bilt call gives its slot back) and 200 click re-mints;
  - per IP on `/mcp/<store>`: 10 `checkout_with_bilt` calls an hour (`src/mint-limit.ts`);
  - per link: 10 re-mints per instance;
  - links last at most an hour, or until Bilt's session expires if that is sooner (about 30 min);
  - status checks stop a day after the link expires.

  These caps are per instance: a cold start resets them, and there is no shared store on Netlify functions yet.
- **Refusals:** plans with a $0 first payment (free plans, trials) and non-USD plans are refused; the tool points to `create_checkout_link` instead.
- **Environment (server only):**
  - Pay with Bilt is on **every** store. Kill switch: `BILT_CHECKOUT_OFF=1`, or `BILT_CHECKOUT_STORES=off` (also `none`, `0`, `false`). A store list in `BILT_CHECKOUT_STORES` no longer limits anything.
  - `BILT_CHECKOUT_CLIENT_SECRET`: without it, both tools answer `[NOT_CONFIGURED]`.
  - `BILT_CHECKOUT_CLIENT_ID`: optional, default `partner-bilt-hackathon`.
- **Local benchmark runs:** `BILT_CHECKOUT_MOCK=1 npm run dev` makes no Bilt call. Deployed code has no mock switch.
- **The member's own Bilt context** (points, Bilt Cash) comes from Bilt's Member MCP, connected next to the store's. The store MCP never sees the member's Bilt account. The member sign-in redirect is localhost-only, so a hosted MCP couldn't hold it anyway.
- **Benchmark:** `bench/bilt_channel.py`, `bench/tasks/whop_bilt_v1.json` and `whop_bilt_v2.json`, results in `bench/results/bilt-*`. Gaps found: `docs/bilt-gaps.md`.

## Bilt record-and-replay MCP

A stand-in for the Bilt Member MCP for benchmark runs (see `docs/bilt-track.md`). It speaks stdio.

1. Sign in: run `node src/bilt-auth.ts login` and follow the phone-code sign-in. The refresh token is saved to `../.env.bilt-tokens` (gitignored, mode 600).
2. Record: `node src/bilt-replay-cli.ts record bilt-cassette.json`. Read tools go to the real Bilt MCP, at most one call per second (under the 60/min limit), and each response is saved.
3. Replay: `node src/bilt-replay-cli.ts replay bilt-cassette.json`. It serves recordings only and never contacts Bilt. A call that wasn't recorded returns `[NOT_RECORDED]`. `BILT_WRITES_LOG=<file>` overrides where mocked writes are logged.

In **both** modes, the six write tools (card freeze/unfreeze, reservations, fitness bookings) are never sent to Bilt. They return a mock, and each attempt is logged to `<cassette>.writes.jsonl` as "would have". Real bookings belong in the live demo only, through the real Bilt MCP, after the member says OK.

**Cassettes hold real member data.** They are gitignored (`*cassette*.json`), so never commit or share them.

## Bilt A/B gateway (agent-brain spec §9)

`node src/bilt-gateway-cli.ts bilt-cassette.json` serves a recorded cassette as two variants of the Bilt tool surface, for the behavioral A/B. It is **replay only**: it never contacts Bilt.

| Variant | Path | Tools |
|---|---|---|
| A | `http://127.0.0.1:45455/bilt/a` | Bilt's tools exactly as recorded |
| B | `http://127.0.0.1:45455/bilt/b` | The same tools with rewritten descriptions (`VARIANT_B_DESCRIPTIONS` in `src/bilt-gateway.ts`: clearer, factual, all visible in the tool list), plus `quote_points_value`, a mock read tool that values points at a made-up 1.25¢ each. Every result from it says it is dummy data |

- **Stdio:** add `--stdio --variant A|B` (or set `BILT_GATEWAY_VARIANT`) to serve one variant over stdio as well.
- **Your own rewrites:** `--descriptions b.json` merges `{ "tool_name": "description" }` over the defaults.
- **Writes:** the six write tools, and any tool that isn't clearly a read, are mocked in both variants and never sent anywhere.
- **Log:** every call goes to `<cassette>.gateway.jsonl` (variant, tool, args, error flag, ms). Mocked writes are logged with `kind: "would_have"`. The log holds member data, so it is gitignored.
- A tool that isn't in the variant's list (e.g. `quote_points_value` under A) returns `[UNKNOWN_TOOL]`.

### Checkout tools (both variants)

Both variants also carry two gateway tools, so A and B differ only by the treatment. `--bare` drops them.

- `list_checkout_catalog()`: the items in `assistant/catalog.json` (or `--catalog file.json`).
- `start_bilt_checkout(items: [{item_id, quantity}])`: opens a **Bilt Checkout staging** session for the cart through `assistant/src/checkout.ts`. Prices come from the catalog, not the model. It returns a local link, `http://127.0.0.1:45455/bilt-checkout/<id>`, for the member to click.
  - **The launch code never reaches the model or the log.** The click gets a 302 to Bilt's hosted page. Each click re-mints a fresh launch code for the same session (same idempotency key and orderId).
  - **Credentials:** `BILT_CHECKOUT_CLIENT_SECRET` (and optionally `BILT_CHECKOUT_CLIENT_ID`) in the repo-root `.env.local`. Without them the tools answer `[NOT_CONFIGURED]`.
  - **Benchmark runs:** use `--mock-checkout`. No Bilt call is made, and the link opens a page that says "mock".
  - At most 20 sessions per gateway process.

## Points coupon tool (store MCP, `src/promo.ts`)

`create_points_coupon(plan_id, points)` values the points at a **dummy** 1.25¢ each, mints a Whop promo code with `POST /promo_codes`, and returns the code with the plan's checkout link. The person enters the code at checkout and pays, or the agent passes it to `checkout_with_bilt`. No Bilt points are checked or spent, and every result says so.

- **The code:** flat amount off, the first payment only, single use (`stock: 1`), one per customer, scoped to the plan and its product, expires in 24 hours. It is capped at the plan's first payment (`initial_price_due`) and at $50. US-dollar first payments above $0 only.
- **The member's balance:** the tool can't see the Bilt account, so it takes an optional `available_points` (Bilt's `get_loyalty_user` `data.availablePoints`, read by the agent) and refuses to use more with `[NOT_ENOUGH_POINTS]`. Added after the v2 benchmark, where 2 of 4 runs minted an 800-point coupon for a member with fewer points.
- **Opt-in per store:** the tool appears only on stores listed in `WHOP_PROMO_STORES` (comma-separated).
- **Our store only:** it writes only to `WHOP_COMPANY_ID` (Momentum Labs). On any other store it answers `[NOT_OWN_STORE]`, even if that store is listed. It needs `WHOP_PROMO_API_KEY` (a Whop key with promo code access) and `WHOP_COMPANY_ID`; without them it answers `[NOT_CONFIGURED]`. All of it comes from the server environment only (`src/whop-promo.ts`).
- At most 25 codes per warm instance.

## Points + pay the rest with Bilt (store MCP)

`create_points_coupon(plan, points)` → `checkout_with_bilt(plan, coupon_code)`.
- **The price is read from Whop.** `checkout_with_bilt` looks the code up with `GET /promo_codes` for the store's company (case-insensitive). It must be active, unexpired, flat-dollar, for this plan's product (and plan, where Whop says), with a use left and no customer conditions. The line item is the first payment minus `amount_off`. The model passes only the plan id and the code, never an amount.
- **The coupon is used up** before the session opens: it is archived on Whop (`DELETE /promo_codes/{id}`), so it can't also be redeemed at Whop's checkout or in a second Bilt checkout.
- **The line item says what happened**, e.g. "Legible for Teams - Studio (first payment after 1600-point coupon (demo points value))", and the result carries the dummy-data label.
- **If the coupon covers the whole first payment,** no Bilt session is opened. The result says "nothing left to pay", returns the Whop link, and leaves the code for the person to enter there.
- **Our store only,** like the coupon tools: on any other store a `coupon_code` is refused with `[NOT_OWN_STORE]` and nothing is opened.
- **Trial:** `npm run trial:bilt-flow [plan_id] [points]` runs the whole flow on our store with a real Whop coupon and a real Bilt staging session, and prints what Bilt was asked for. Dec 12: Studio, $39.00 first payment; 1,600 points (dummy) = $20.00 coupon; Bilt staging asked for **$19.00**; session `OPEN`; coupon archived afterwards.

## Bilt Cash demo (store MCP, `src/bilt-cash.ts`)

`apply_bilt_cash(plan_id, amount_usd)` shows what "spend Bilt Cash on a Whop checkout" could look like. **Bilt has no API to spend Bilt Cash outside Bilt**, so it checks and spends nothing at Bilt. It mints a single-use `BILTCASH-…` Whop code worth `amount_usd` (capped at $50 and the first payment), with the same safety as `create_points_coupon`. Every result, errors included, says: "DEMO: no Bilt Cash was checked or spent; Bilt has no API to spend Bilt Cash outside Bilt yet." The code works with `checkout_with_bilt` like a points coupon.
- **Opt-in per store:** `WHOP_BILT_CASH_STORES` (comma-separated), plus `WHOP_PROMO_API_KEY` and `WHOP_COMPANY_ID`.
- The tool description tells the agent to cap the amount at the member's balance from Bilt's `get_bilt_cash_info`. That is the model's number, so this is a capped demo discount, not a price.

## Sign in with Whop + Legible Pro (`src/whop-auth.ts`, `src/whop-webhook.ts`, `src/legible-pro.ts`)

A creator signs in with Whop, buys a Legible plan in the embedded checkout (`web/`, served at `/app/` on the same site), and Legible Pro unlocks: the downloadable fix pack for their store.

| Route | What it does |
|---|---|
| `GET /api/whop/login?return=/app/…` | Sends the user to Whop's consent screen: OAuth 2.1 code flow with PKCE (S256), state and nonce. The verifier rides in a sealed, 10-minute, HttpOnly cookie. `return` must be a path on this site. |
| `GET /api/whop/callback` | Checks state, exchanges the code, reads `/oauth/userinfo`, revokes the refresh token, and sets a sealed session cookie (AES-256-GCM, 7 days) holding only the Whop user id, name and username. No Whop token is kept. |
| `GET /api/whop/session` | `{signed_in, user, pro}`. The web app polls it after a checkout. |
| `POST /api/whop/logout` | Clears the session cookie. |
| `GET /api/whop/config` | Whether sign-in is on, the plan to sell, and the Whop environment. |
| `GET /api/whop/pro/fixpack?store=<slug>` | The paid feature: 401 signed out, 402 without Pro. |
| `POST /api/whop/webhook` | Whop's webhook. It verifies the Standard Webhooks signature (HMAC-SHA256 with the whole `ws_` secret, 5-minute window) and ignores repeats by `webhook-id`. `payment.succeeded` for our company and a Legible product then records an unlock, for 35 days, for `data.user.id`. Checkout metadata is never used to pick the user. |

**Who has Pro:** a webhook-recorded unlock, or Whop's live membership check (`GET /users/{id}/access/{prod}` with our company key, `access_level: "customer"` only; team members get `admin`, which doesn't count). After 15 minutes a webhook unlock also needs the live check not to say "no membership", so a refund or cancellation ends it. Unlocks and processed webhook ids live in Netlify Blobs (store `legible-whop`), and in memory when running locally.

- **The Legible products** (`prod_gTDIOu9f9701J` Legible, `prod_crfIGq6NqgXYS` Legible for Teams) hold only paid plans (checked Dec 12). Don't add a free plan to them: any plan on them unlocks Pro.
- **The demo stores' fix data is public.** The free reports already show their fixes. Pro gates the packaged download, not secret data.

**Environment (server only; none of it reaches the web bundle):**

| Variable | Value |
|---|---|
| `WHOP_OAUTH_CLIENT_ID` | the app's `app_…` id (Whop dashboard → Developer → your app → OAuth) |
| `WHOP_OAUTH_CLIENT_SECRET` | the app's client secret |
| `WHOP_OAUTH_REDIRECT_URI` | `https://legibleperi.netlify.app/api/whop/callback`; locally `http://localhost:5199/api/whop/callback` |
| `LEGIBLE_SESSION_SECRET` | 32+ random characters (`openssl rand -hex 32`); seals the cookies |
| `WHOP_WEBHOOK_SECRET` | the webhook's `ws_…` signing secret, exactly as Whop shows it |
| `WHOP_COMPANY_ID` | `biz_fiPt4aSxJGWK7C` (Momentum Labs) |
| `WHOP_API_KEY` (or `WHOP_PROMO_API_KEY`) | a Momentum Labs company key, for the membership check |
| optional | `LEGIBLE_PRODUCT_IDS`, `LEGIBLE_PLAN_ID` (default `plan_HMWGCXGFB4syP`), `LEGIBLE_DATA_ORIGIN` (default `https://legibleperi.netlify.app`), `WHOP_ENV=sandbox`, `WHOP_OAUTH_BASE` |

Without the OAuth variables, sign-in answers 503 and the web app shows the plain checkout. Without `WHOP_WEBHOOK_SECRET`, the webhook answers 503.

**Local:** run `npm run dev` with the variables above (the webhook can't reach localhost, so Pro comes from the membership check). Then run `npm --prefix web run dev`: vite proxies `/api` to `LEGIBLE_API_PROXY`, default `http://localhost:8787`.

## Local benchmark mocks

`BILT_CHECKOUT_MOCK=1 WHOP_PROMO_MOCK=1 WHOP_COMPANY_ID=biz_… npm run dev`: no Bilt session is opened and coupons live in memory for `WHOP_COMPANY_ID`, so nothing is written to Whop and no key is needed. Both switches exist only in `src/dev.ts`; deployed code has no mock. The Bilt benchmark runs this inside each Modal shopper container (`bench/modal_bilt.py`, `bench/tasks/whop_bilt_v2.json`).
