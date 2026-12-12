# assistant/: Threshold, a home concierge on Bilt (Bilt track demo)

A concept for the Bilt hackathon track, not a Bilt product. A member who rents or owns a home says something like:

> "I'm hosting four friends Saturday. Book dinner near home and get the house ready, under $150."

The concierge then:

1. **Reads the member's context** from the Bilt Member MCP: home, points and tier, Bilt Cash and what expires soonest, cards.
2. **Finds dinner near home.** It searches Bilt dining partners, prefers the best points offer, checks live availability and skips venues Bilt can't book. It proposes a slot, and `make_reservation` runs only after the member approves the exact request in the UI.
3. **Builds a cart** from our home shop (`catalog.json`: hosting, guest room, home, kitchen) within the budget. It then opens **Bilt Checkout** (staging, hosted one-time payment). The member pays on Bilt's own page.

![Approving a reservation](design/screens/02-approve-reservation_1440.png)

The screenshots in `design/screens/` use made-up data and a scripted model: see `design/fixture-server.ts` and `design/shoot.py` (Modal).

## Run

From the repo root:

```bash
npm install
# .env.local at the repo root: ANTHROPIC_API_KEY=...  BILT_CHECKOUT_CLIENT_SECRET=...  (no checkout secret = mock checkout)
npm run demo -- --replay                # recorded Bilt reads (bilt-cassette.json); Bilt writes mocked and logged
node mcp/src/bilt-auth.ts login         # once every few days, for live mode
npm run demo                            # live Bilt account: writes run for real, only after you click Approve
```

- The demo opens at `http://localhost:5178`. Options: `--port <n>`, `--mock-checkout`, `--no-open`, and `--replay <file>`.
- Staging checkout takes Adyen test cards only, e.g. Visa `4111 1111 1111 1111`, `03/30`, `737`.
- It must run on the laptop, because Bilt's member OAuth redirect allows only localhost.

## How it's built

- **`src/server.ts`** is the entry point. It loads `.env.local` and connects to Bilt, live or replay. It also picks staging or mock checkout and serves the built UI on both loopbacks, never on the network.
- **`src/demo.ts`** holds the conversation state and the HTTP API: SSE events, chat, confirm, reset, checkout launch and status. It keeps every secret on the server.
- **`src/agent.ts`** is the Claude tool loop (`claude-opus-5-5`), shared with the terminal chat (`npm run chat`).
- **`src/bilt-client.ts`** is the Bilt connection:
  - live: the token is refreshed every 12 minutes, calls are spaced 1.1 s apart with a cap of 50/min, and identical reads are cached for 2 minutes;
  - replay: the replay server answers. A read recorded with other arguments is served as the nearest recording and labeled as such.
- **`src/context.ts`** turns Bilt results into the member-context and dining panels. It shows the city and state only, never the street address or card numbers.
- **`src/gaps.ts`** is the UI's "What Bilt could add" list. The full write-up is `docs/bilt-gaps.md`.
- **`web/`** is the React + Vite + Tailwind UI. `npm run demo` builds it into `web/dist`.

## Safety

These are tested in `test/demo.test.ts`.

- **Nothing changes the account without an explicit approve:**
  - Every Bilt write, and any Bilt tool that isn't clearly a read, waits for the member. So does every checkout.
  - The approve is single use, bound to one pending id, and must be the boolean `true`.
  - A decline, a timeout (10 minutes) or a reset all count as no.
  - The approved input is deep-frozen, so the request that's sent is the one the member saw.
- **Launch codes stay on the server.** The UI opens `/api/checkout/launch`, which redirects to Bilt's page. The URL never reaches the browser's JavaScript, the model or the logs. A launch code is single use, so a second click mints a new one for the same session (same `Idempotency-Key` and `orderId`).
- **The app's "paid" state means Bilt's session read says `COMPLETED`.** That covers the checkout card, the status note and the cart panel. Bilt's return URL only triggers a status read; its parameters are ignored. The model is told the same rule, but its chat text is model output, not a receipt, and the footer says so.
- **A launch is a click on our page.** `/api/checkout/launch` requires `Sec-Fetch-Site: same-origin`. A re-mint reuses the approved order (same `Idempotency-Key`, `orderId` and lines), so it can't open a new session. "New conversation" drops old checkouts.
- **Replay's nearest-recording fallback never crosses ids.** A different merchant, card or booking id is `NOT_RECORDED`.
- **The API answers only its own origin.** It requires a localhost `Host` header (against DNS rebinding) and same-origin JSON on POST (against CSRF). It refuses cross-site navigations to the launch route.
- **Replay never touches Bilt.** Writes are mocked and appended to `<cassette>.writes.jsonl`.

`npm test` runs the loop, the server over real HTTP, and the checkout client against fakes, so it needs no credentials.

## Not done yet

- **Webhooks.** These are Bilt's source of truth for payment, and they need a public HTTPS receiver. We read the session status instead.
- **What `make_reservation` returns for redirect-booking platforms** is unknown, because we never call writes in testing. The UI shows the exact request and reports whatever Bilt returns; see `docs/bilt-gaps.md` #3.
