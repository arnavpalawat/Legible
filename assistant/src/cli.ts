// Chat with the assistant in the terminal.
//   node src/cli.ts --replay <cassette.json>   Bilt data from a recording (write tools mocked)
//   node src/cli.ts                            live Bilt Member MCP (run `node ../mcp/src/bilt-auth.ts login` first)
// Needs Claude credentials: `ant auth login`, or ANTHROPIC_API_KEY.
import { createInterface } from "node:readline/promises";
import { readFileSync } from "node:fs";
import Anthropic from "@anthropic-ai/sdk";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StreamableHTTPClientTransport } from "@modelcontextprotocol/sdk/client/streamableHttp.js";
import { InMemoryTransport } from "@modelcontextprotocol/sdk/inMemory.js";
import { createBiltReplayServer, loadCassette } from "@legible/mcp/src/bilt-replay.ts";
import { freshAccessToken } from "@legible/mcp/src/bilt-auth.ts";
import { createAssistant } from "./agent.ts";
import { mockCheckout, type Item } from "./checkout.ts";

const rl = createInterface({ input: process.stdin, output: process.stdout });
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

// shortcut: demo catalog until the track guide's pinned merchant and Checkout quick start are wired in (see checkout.ts).
const demo = JSON.parse(readFileSync(new URL("../demo-catalog.json", import.meta.url), "utf8")) as { merchant: string; items: Item[] };
const assistant = await createAssistant({
  anthropic: new Anthropic(),
  bilt,
  checkout: mockCheckout(demo.merchant, demo.items),
  onText: (d) => process.stdout.write(d),
  confirm: async (a) => {
    console.log(`\n\n  ⚠ ${a.summary}\n  ${JSON.stringify(a.input)}`);
    return (await rl.question("  Confirm? (y/N) ")).trim().toLowerCase() === "y";
  },
  onCheckout: (s) => console.log(`\n  → Checkout session ${s.sessionId} ready${s.mock ? " (MOCK: no Bilt checkout was opened)" : ""}.`),
});

console.log(`Ready (${assistant.tools.length} tools). Ask me anything; Ctrl+C to quit.\n`);
for (;;) {
  const line = await rl.question("\nyou › ").catch(() => null); // null: input closed (Ctrl+D or end of pipe)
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
