# assistant/: Bilt agentic shopping assistant (Bilt track)

A member asks something like "I'm moving in Saturday. Stock my kitchen under $150 and find dinner nearby." The assistant:

1. Reads the member's context through the Bilt Member MCP: lease, points, Bilt Cash and offers.
2. Builds a cart from the checkout merchant's catalog.
3. Hands the cart off to Bilt Checkout, where the member pays.

It runs on Claude (`claude-opus-5-5`) with a manual tool loop.

**Nothing that changes the account happens without the member's OK.** The six Bilt write tools and `start_checkout` each pause for confirmation, and a declined action never reaches Bilt. The checkout handoff token goes to the app, never into the model's context.

## Run

```bash
npm install                     # at the repo root (npm workspaces)
ant auth login                  # or set ANTHROPIC_API_KEY
cd assistant
npm run chat -- --replay ../bilt-cassette.json      # recorded Bilt data; write tools mocked
node ../mcp/src/bilt-auth.ts login && npm run chat  # live Bilt account (real actions after you confirm)
```

`npm test` drives the whole loop with a scripted fake Claude and the Bilt replay server, so it needs no credentials.

## Not done yet

- **Real Checkout.** `checkout.ts` has a `CheckoutProvider` interface and a mock. The public Bilt Partner API opens a session against an existing restaurant check (`lookupUrl` / `reservationExternalId`), not a cart. The real provider has to come from the track guide's Checkout quick start and its pinned staging merchant.
- **Catalog.** `demo-catalog.json` is placeholder data until we know what the pinned merchant sells.
- **UI.** This is a terminal chat. Bilt's OAuth client only allows `localhost:45454` redirects, so the demo runs on a laptop either way.
