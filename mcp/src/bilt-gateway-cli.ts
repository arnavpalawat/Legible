// Run the Bilt A/B gateway (replay only; never contacts the Bilt Member MCP). See bilt-gateway.ts.
//   node src/bilt-gateway-cli.ts bilt-cassette.json                      HTTP on 127.0.0.1:45455: /bilt/a and /bilt/b
//   node src/bilt-gateway-cli.ts bilt-cassette.json --stdio --variant B   the same, plus one variant over stdio
// Options: --port N, --descriptions b.json (variant B rewrites, merged over the defaults),
//   --mock-checkout (benchmark runs: start_bilt_checkout makes no Bilt call), --catalog file.json,
//   --bare (no gateway checkout tools: variant A is then exactly Bilt's recorded surface).
// start_bilt_checkout uses Bilt Checkout staging when BILT_CHECKOUT_CLIENT_SECRET is in ../.env.local; otherwise it
// answers [NOT_CONFIGURED]. Its links are served here at /bilt-checkout/<id>; the launch code never leaves this process.
// Every call is appended to <cassette>.gateway.jsonl; mocked writes are logged there as kind "would_have".
import { appendFileSync, existsSync, readFileSync } from "node:fs";
import { createServer } from "node:http";
import { Readable } from "node:stream";
import { parseArgs } from "node:util";
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import { biltCheckout, mockCheckout, type Item } from "../../assistant/src/checkout.ts";
import { loadCassette } from "./bilt-replay.ts";
import { createCheckoutTools } from "./bilt-checkout-links.ts";
import { createBiltGatewayServer, gatewayHttpHandler, parseVariant, VARIANT_B_DESCRIPTIONS, type GatewayEvent, type Variant } from "./bilt-gateway.ts";

const { values, positionals } = parseArgs({
  allowPositionals: true,
  options: {
    variant: { type: "string" }, stdio: { type: "boolean" }, port: { type: "string" }, descriptions: { type: "string" },
    "mock-checkout": { type: "boolean" }, catalog: { type: "string" }, bare: { type: "boolean" },
  },
});
const path = positionals[0] ?? "bilt-cassette.json";
if (!existsSync(path)) {
  console.error(`No cassette at ${path}. Record one first: node src/bilt-replay-cli.ts record ${path}`);
  process.exit(1);
}
const cassette = loadCassette(path);
const descriptions = values.descriptions
  ? { ...VARIANT_B_DESCRIPTIONS, ...JSON.parse(readFileSync(values.descriptions, "utf8")) }
  : VARIANT_B_DESCRIPTIONS;
const logPath = `${path}.gateway.jsonl`;
const onEvent = (e: GatewayEvent) => appendFileSync(logPath, JSON.stringify(e) + "\n");

// The secret stays in this process: read from .env.local, handed to checkout.ts, never printed or logged.
const envFile = new URL("../../.env.local", import.meta.url);
if (existsSync(envFile)) process.loadEnvFile(envFile);
const catalog = JSON.parse(readFileSync(values.catalog ?? new URL("../../assistant/catalog.json", import.meta.url), "utf8")) as { merchant: string; items: Item[] };
const secret = process.env.BILT_CHECKOUT_CLIENT_SECRET;
const provider = values["mock-checkout"] ? mockCheckout(catalog.merchant, catalog.items)
  : secret ? biltCheckout({ clientId: process.env.BILT_CHECKOUT_CLIENT_ID ?? "partner-bilt-hackathon", clientSecret: secret, ...catalog })
  : undefined;

// stdout belongs to the stdio protocol, so status goes to stderr.
const port = Number(values.port ?? process.env.BILT_GATEWAY_PORT ?? 45455);
const checkout = createCheckoutTools({ provider, baseUrl: `http://127.0.0.1:${port}` });
const extraTools = values.bare ? [] : checkout.tools;
const serverFor = (variant: Variant) => createBiltGatewayServer({ variant, cassette, descriptions, extraTools, onEvent });
const handle = gatewayHttpHandler({ serverFor, fallback: checkout.handleLink });
console.error(`Checkout: ${values.bare ? "off (--bare)" : values["mock-checkout"] ? "MOCK (no Bilt call)"
  : secret ? "Bilt staging (test cards only)" : "not configured (set BILT_CHECKOUT_CLIENT_SECRET in .env.local)"}`);

createServer(async (req, res) => {
  try {
    const hasBody = req.method !== "GET" && req.method !== "HEAD";
    const response = await handle(new Request(`http://127.0.0.1:${port}${req.url}`, {
      method: req.method,
      headers: req.headers as Record<string, string>,
      body: hasBody ? (Readable.toWeb(req) as ReadableStream) : undefined,
      // @ts-expect-error Node needs duplex for streamed request bodies
      duplex: "half",
    }));
    res.writeHead(response.status, Object.fromEntries(response.headers));
    if (response.body) Readable.fromWeb(response.body as any).pipe(res);
    else res.end();
  } catch (err) {
    console.error(`gateway error: ${(err as Error).message}`);
    res.writeHead(500).end("Internal error");
  }
}).listen(port, "127.0.0.1", () => console.error(`Bilt gateway (replay only) on http://127.0.0.1:${port}/bilt/a and /bilt/b. Log: ${logPath}`));

if (values.stdio) {
  const variant = parseVariant(values.variant ?? process.env.BILT_GATEWAY_VARIANT);
  if (!variant) {
    console.error("--stdio needs --variant A|B (or BILT_GATEWAY_VARIANT)");
    process.exit(1);
  }
  await serverFor(variant).connect(new StdioServerTransport());
}
