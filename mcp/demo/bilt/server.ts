// Local Bilt demo: a page that walks through the whole agent flow and shows every MCP call.
//
//   npm run demo:bilt -w @legible/mcp     then open http://localhost:5310
//
// The store MCP calls are REAL: this process runs our store MCP (handler.ts) for Momentum Labs, so prices come from Whop
// and the pay link opens a real Bilt Checkout STAGING session (test cards only). Points come off the Bilt amount at the
// demo value (checkout_with_bilt(points)); nothing is written to Whop, and no points are actually deducted.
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
for (const k of ["WHOP_PROMO_API_KEY", "WHOP_COMPANY_ID", "BILT_CHECKOUT_CLIENT_SECRET"]) {
  if (!process.env[k]) throw new Error(`${k} must be set in .env.local`);
}

// Import after the env is set: the handler reads it when its modules load.
const { handle } = await import("../../src/handler.ts");
const page = new URL("./index.html", import.meta.url);
const port = Number(process.env.PORT ?? 5310);

// GET /ui-card?uri=ui://legible/...: the store MCP's checkout card, read through resources/read exactly as Claude reads
// it, served with the CSP its _meta.ui.csp asks for. The page frames it from the other loopback name (localhost vs
// 127.0.0.1), so the card runs cross-origin from the page, like Claude's sandbox.
async function uiCard(uri: string): Promise<{ html: string; csp: string } | undefined> {
  const r = await handle(new Request(`http://localhost:${port}/mcp/${STORE}`, {
    method: "POST",
    headers: { "content-type": "application/json", accept: "application/json, text/event-stream" },
    body: JSON.stringify({ jsonrpc: "2.0", id: 1, method: "resources/read", params: { uri } }),
  }), undefined, { log: () => {} });
  const c = (await r.json())?.result?.contents?.[0];
  if (typeof c?.text !== "string") return undefined;
  const csp = c._meta?.ui?.csp ?? {};
  const list = (xs: unknown) => (Array.isArray(xs) ? xs.filter((x) => typeof x === "string" && /^https:\/\/[a-z0-9.*-]+$/i.test(x)).join(" ") : "");
  const res = list(csp.resourceDomains), frames = list(csp.frameDomains);
  return {
    html: c.text,
    csp: [`default-src 'none'`, `script-src 'unsafe-inline' ${res}`, `style-src 'unsafe-inline' ${res}`, `img-src data: ${res}`,
      `font-src ${res || "'none'"}`, `connect-src ${list(csp.connectDomains) || "'none'"}`, `frame-src ${frames || "'none'"}`,
      `base-uri 'none'`, `form-action 'none'`].join("; "),
  };
}

createServer(async (req, res) => {
  try {
    if (req.url === "/" || req.url?.startsWith("/?")) {
      res.writeHead(200, { "content-type": "text/html; charset=utf-8", "cache-control": "no-store" });
      return res.end(readFileSync(page));
    }
    if (req.url?.startsWith("/ui-card?")) {
      const uri = new URL(req.url, "http://x").searchParams.get("uri") ?? "";
      const card = /^ui:\/\/legible\/[a-z-]{1,40}\.html$/.test(uri) ? await uiCard(uri) : undefined;
      if (!card) return res.writeHead(404).end("Not found");
      res.writeHead(200, { "content-type": "text/html; charset=utf-8", "cache-control": "no-store", "content-security-policy": card.csp });
      return res.end(card.html);
    }
    if (!req.url?.startsWith("/mcp/") && !req.url?.startsWith("/pay/")) return res.writeHead(404).end("Not found");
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
