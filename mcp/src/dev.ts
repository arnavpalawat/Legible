// Local dev server: node src/dev.ts, then http://localhost:8787/mcp/<store-slug>
import { createServer } from "node:http";
import { Readable } from "node:stream";
import { handle } from "./handler.ts";
import { consoleSink, fileSink, type LogSink } from "./log.ts";
import { biltFromEnv, biltMock } from "./bilt-store-checkout.ts";

const port = Number(process.env.PORT ?? 8787);
// Per-call log: always `MCPLOG {json}` on stdout; also appended as JSONL to MCP_LOG_FILE if set.
const toFile = process.env.MCP_LOG_FILE ? fileSink(process.env.MCP_LOG_FILE) : undefined;
const log: LogSink = (e) => { consoleSink(e); toFile?.(e); };
// BILT_CHECKOUT_MOCK=1: pay with Bilt without calling Bilt (benchmark runs). Local only; deployed code has no mock.
const bilt = process.env.BILT_CHECKOUT_MOCK === "1" ? biltMock() : biltFromEnv();

createServer(async (req, res) => {
  try {
    const hasBody = req.method !== "GET" && req.method !== "HEAD";
    const request = new Request(`http://localhost:${port}${req.url}`, {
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
}).listen(port, () => console.log(`Store MCP on http://localhost:${port}/mcp/<store-slug>`));
