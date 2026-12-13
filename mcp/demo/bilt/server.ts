// Local Bilt demo: a page that walks through the whole agent flow and shows every MCP call.
//
//   npm run demo:bilt -w @legible/mcp     then open http://localhost:5310
//
// The store MCP calls are REAL: this process runs our store MCP (handler.ts) for Momentum Labs, so coupons are real
// Whop promo codes on our own company and the pay link opens a real Bilt Checkout STAGING session (test cards only).
// The Bilt Member MCP calls are MOCKED in the page (fixed member data, labelled as mock): the real one needs a
// member's phone sign-in. Reads WHOP_API_KEY, WHOP_COMPANY_ID and BILT_CHECKOUT_CLIENT_SECRET from ../../../.env.local
// (never printed).
import { createServer } from "node:http";
import { readFileSync } from "node:fs";
import { Readable } from "node:stream";

const envFile = new URL("../../../.env.local", import.meta.url);
for (const line of readFileSync(envFile, "utf8").split("\n")) {
  const m = /^([A-Z_]+)=(.*)$/.exec(line.trim());
  if (m && !process.env[m[1]]) process.env[m[1]] = m[2].replace(/^["']|["']$/g, "");
}
const STORE = "momentum-labs-57cd";
process.env.WHOP_PROMO_API_KEY ??= process.env.WHOP_API_KEY;
process.env.WHOP_PROMO_STORES ??= STORE;
process.env.WHOP_BILT_CASH_STORES ??= STORE;
process.env.BILT_CHECKOUT_STORES ??= STORE;
for (const k of ["WHOP_PROMO_API_KEY", "WHOP_COMPANY_ID", "BILT_CHECKOUT_CLIENT_SECRET"]) {
  if (!process.env[k]) throw new Error(`${k} must be set in .env.local`);
}

// Import after the env is set: the handler reads it when its modules load.
const { handle } = await import("../../src/handler.ts");
const page = new URL("./index.html", import.meta.url);
const port = Number(process.env.PORT ?? 5310);

createServer(async (req, res) => {
  try {
    if (req.url === "/" || req.url?.startsWith("/?")) {
      res.writeHead(200, { "content-type": "text/html; charset=utf-8", "cache-control": "no-store" });
      return res.end(readFileSync(page));
    }
    if (!req.url?.startsWith("/mcp/")) return res.writeHead(404).end("Not found");
    const hasBody = req.method !== "GET" && req.method !== "HEAD";
    const request = new Request(`http://localhost:${port}${req.url}`, {
      method: req.method,
      headers: req.headers as Record<string, string>,
      body: hasBody ? (Readable.toWeb(req) as ReadableStream) : undefined,
      // @ts-expect-error Node needs duplex for streamed request bodies
      duplex: "half",
    });
    const response = await handle(request, undefined, { log: () => {} });
    res.writeHead(response.status, Object.fromEntries(response.headers));
    if (response.body) Readable.fromWeb(response.body as any).pipe(res);
    else res.end();
  } catch (err) {
    console.error(err);
    res.writeHead(500).end("Internal error");
  }
}).listen(port, "127.0.0.1", () => console.log(`Bilt demo on http://localhost:${port}  (store MCP: /mcp/${STORE})`));
