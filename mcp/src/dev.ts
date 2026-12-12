// Local dev server: node src/dev.ts, then http://localhost:8787/mcp/<store-slug>
import { createServer } from "node:http";
import { Readable } from "node:stream";
import { handle } from "./handler.ts";

const port = Number(process.env.PORT ?? 8787);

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
    const response = await handle(request);
    res.writeHead(response.status, Object.fromEntries(response.headers));
    if (response.body) Readable.fromWeb(response.body as any).pipe(res);
    else res.end();
  } catch (err) {
    console.error(err);
    res.writeHead(500).end("Internal error");
  }
}).listen(port, () => console.log(`Store MCP on http://localhost:${port}/mcp/<store-slug>`));
