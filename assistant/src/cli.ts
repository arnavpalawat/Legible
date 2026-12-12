// Chat with the assistant in the terminal.
//   node src/cli.ts --replay <cassette.json>   Bilt data from a recording (write tools mocked)
//   node src/cli.ts                            live Bilt Member MCP (run `node ../mcp/src/bilt-auth.ts login` first)
// Needs Claude credentials: `ant auth login`, or ANTHROPIC_API_KEY.
import { createInterface } from "node:readline";
import { readFileSync, existsSync } from "node:fs";
import { execFile } from "node:child_process";
import Anthropic from "@anthropic-ai/sdk";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StreamableHTTPClientTransport } from "@modelcontextprotocol/sdk/client/streamableHttp.js";
import { InMemoryTransport } from "@modelcontextprotocol/sdk/inMemory.js";
import { createBiltReplayServer, loadCassette } from "@legible/mcp/src/bilt-replay.ts";
import { freshAccessToken } from "@legible/mcp/src/bilt-auth.ts";
import { createAssistant } from "./agent.ts";
import { biltCheckout, mockCheckout, type Item } from "./checkout.ts";

const envFile = new URL("../../.env.local", import.meta.url);
if (existsSync(envFile)) process.loadEnvFile(envFile);

// Lines are queued, so input typed (or piped) before a prompt appears is kept for that prompt.
const lines = createInterface({ input: process.stdin })[Symbol.asyncIterator]();
const ask = async (prompt: string): Promise<string | null> => {
  process.stdout.write(prompt);
  const next = await lines.next();
  return next.done ? null : next.value; // null: input closed (Ctrl+D or end of pipe)
};
const replayIdx = process.argv.indexOf("--replay");

const bilt = new Client({ name: "legible-bilt-assistant", version: "0.1.0" });
if (replayIdx > 0) {
  const [a, b] = InMemoryTransport.createLinkedPair();
  await createBiltReplayServer({ mode: "replay", cassette: loadCassette(process.argv[replayIdx + 1]) }).connect(a);
  await bilt.connect(b);
  console.log("Bilt: replaying a recording. Write tools are mocked.");
} else {
  // shortcut: one 15-minute access token per session; restart the chat to refresh it.
  const token = await freshAccessToken();
  await bilt.connect(new StreamableHTTPClientTransport(new URL("https://mcp.bilt.com/mcp"), {
    requestInit: { headers: { Authorization: `Bearer ${token}` } },
  }));
  console.log("Bilt: LIVE member account. Actions run for real after you confirm.");
}

// We send our own line items, so this file is the catalog the member shops from.
const catalog = JSON.parse(readFileSync(new URL("../catalog.json", import.meta.url), "utf8")) as { merchant: string; items: Item[] };
const secret = process.env.BILT_CHECKOUT_CLIENT_SECRET;
const checkout = secret
  ? biltCheckout({ clientId: process.env.BILT_CHECKOUT_CLIENT_ID ?? "partner-bilt-hackathon", clientSecret: secret, ...catalog })
  : mockCheckout(catalog.merchant, catalog.items);
console.log(secret ? "Checkout: Bilt staging (test cards only)." : "Checkout: MOCK. Set BILT_CHECKOUT_CLIENT_SECRET in .env.local for Bilt staging.");

const assistant = await createAssistant({
  anthropic: new Anthropic(),
  bilt,
  checkout,
  onText: (d) => process.stdout.write(d),
  confirm: async (a) => {
    console.log(`\n\n  ⚠ ${a.summary}\n  ${JSON.stringify(a.input)}`);
    return (await ask("  Confirm? (y/N) "))?.trim().toLowerCase() === "y"; // closed input counts as no
  },
  onCheckout: (s) => {
    if (s.mock) return console.log(`\n  → Mock checkout ${s.sessionId} (no Bilt page opened).`);
    // The URL holds the one-time launch code: open it, never print it.
    execFile("open", [s.checkoutUrl], () => {});
    console.log(`\n  → Opened Bilt checkout in your browser (session ${s.sessionId}).`);
  },
});

console.log(`Ready (${assistant.tools.length} tools). Ask me anything; Ctrl+C to quit.\n`);
for (;;) {
  const line = await ask("\nyou › ");
  if (line === null) break;
  const input = line.trim();
  if (!input) continue;
  process.stdout.write("\nbilt › ");
  try {
    await assistant.send(input);
  } catch (err) {
    if (err instanceof Anthropic.AuthenticationError) console.error("\nClaude credentials missing or invalid: run `ant auth login` or set ANTHROPIC_API_KEY.");
    else if (err instanceof Anthropic.RateLimitError) console.error("\nClaude rate limit hit; try again in a moment.");
    else if (err instanceof Anthropic.APIError) console.error(`\nClaude API error ${err.status}: ${err.message}`);
    else console.error(`\n${(err as Error).message}`);
  }
  console.log();
}
process.exit(0);
