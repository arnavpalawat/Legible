# assistant/: Bilt agentic shopping assistant (Bilt track)

A member asks something like "I'm moving in Saturday. Stock my kitchen under $150 and find dinner nearby." The assistant:

1. Reads the member's context through the Bilt Member MCP: lease, points, Bilt Cash and offers.
2. Builds a cart from our catalog (`catalog.json`).
3. Opens **Bilt Checkout** (staging, hosted one-time payment) with those line items, and the member pays on Bilt's page.

It runs on Claude (`claude-opus-5-5`) with a manual tool loop.

**Nothing that changes the account happens without the member's OK.** Bilt actions and `start_checkout` each pause for confirmation. That covers the six known write tools and any Bilt tool that isn't clearly a read, so it fails closed. A declined action never reaches Bilt. The checkout URL carries a one-time launch code, so it is opened in the browser and never printed or shown to the model. The assistant says "paid" only when `checkout_status` reads `COMPLETED` from Bilt.

## Run

```bash
npm install                     # at the repo root (npm workspaces)
ant auth login                  # or set ANTHROPIC_API_KEY
# .env.local at the repo root:  BILT_CHECKOUT_CLIENT_SECRET=<from the track guide PDF>  (without it, checkout is a mock)
cd assistant
npm run chat -- --replay ../bilt-cassette.json      # recorded Bilt data; write tools mocked
node ../mcp/src/bilt-auth.ts login && npm run chat  # live Bilt account (real actions after you confirm)
```

Staging checkout takes only Adyen test cards (listed in Bilt's docs).

`npm test` covers the loop with a scripted fake Claude, the Bilt replay server and a fake Bilt Checkout API, so it needs no credentials.

## Not done yet

- **One real staging session.** The Checkout client follows Bilt's published spec, and the staging endpoints answer (401 without credentials). It hasn't run with the hackathon secret. It also needs confirming that our own line items are accepted (`docs/bilt-track.md`).
- **Webhooks.** These are Bilt's source of truth for payment. They need a public HTTPS receiver; for now we read the session status instead.
- **UI.** This is a terminal chat. Bilt's member OAuth only allows `localhost:45454` redirects, so the demo runs on a laptop either way.
