// Local dev server: node src/dev.ts, then http://localhost:8787/mcp/<store-slug>
import { createServer } from "node:http";
import { Readable } from "node:stream";
import { handle } from "./handler.ts";
import { consoleSink, fileSink, type LogSink } from "./log.ts";
import { biltFromEnv, biltMock } from "./bilt-store-checkout.ts";
import { mockPromoBackend, setPromoBackend } from "./whop-promo.ts";

const port = Number(process.env.PORT ?? 8787);
// Per-call log: always `MCPLOG {json}` on stdout; also appended as JSONL to MCP_LOG_FILE if set.
const toFile = process.env.MCP_LOG_FILE ? fileSink(process.env.MCP_LOG_FILE) : undefined;
const log: LogSink = (e) => { consoleSink(e); toFile?.(e); };
// BILT_CHECKOUT_MOCK=1: pay with Bilt without calling Bilt (benchmark runs). Local only; deployed code has no mock.
const bilt = process.env.BILT_CHECKOUT_MOCK === "1" ? biltMock() : biltFromEnv();
// WHOP_PROMO_MOCK=1: coupons (create_points_coupon, apply_bilt_cash, checkout_with_bilt coupon_code) use an in-memory
// Whop for WHOP_COMPANY_ID, so benchmark runs need no key and write nothing to Whop. Local only, like the Bilt mock.
if (process.env.WHOP_PROMO_MOCK === "1") {
  if (!process.env.WHOP_COMPANY_ID) throw new Error("WHOP_PROMO_MOCK=1 needs WHOP_COMPANY_ID (the store the mock stands in for)");
  setPromoBackend(mockPromoBackend(process.env.WHOP_COMPANY_ID));
}

createServer(async (req, res) => {
  try {
    const hasBody = req.method !== "GET" && req.method !== "HEAD";
    // Behind the web app's vite proxy (xfwd), keep the browser's origin, so pay links and same-origin checks match it.
    const fwd = req.headers["x-forwarded-host"];
    const host = typeof fwd === "string" && /^(localhost|127\.0\.0\.1):\d{2,5}$/.test(fwd) ? fwd : `localhost:${port}`;
    const request = new Request(`http://${host}${req.url}`, {
      method: req.method,
      headers: req.headers as Record<string, string>,
      body: hasBody ? (Readable.toWeb(req) as ReadableStream) : undefined,
      // @ts-expect-error Node needs duplex for streamed request bodies
      duplex: "half",
    });
    const response = await handle(request, undefined, { log, bilt });
    res.writeHead(response.status, Object.fromEntries(response.headers));
    if (response.body) Readable.fromWeb(response.body as any).pipe(res);
    else res.end();
  } catch (err) {
    console.error(err);
    res.writeHead(500).end("Internal error");
  }
}).listen(port, "127.0.0.1", () => console.log(`Store MCP on http://localhost:${port}/mcp/<store-slug>`));
