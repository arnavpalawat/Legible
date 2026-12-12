// Web-standard request handler: /mcp/<store> (Streamable HTTP) and /mcp/<store>/agents.md.
// Used by both the Netlify function and the local dev server.
import { WebStandardStreamableHTTPServerTransport } from "@modelcontextprotocol/sdk/server/webStandardStreamableHttp.js";
import { createStoreServer } from "./store-server.ts";
import { agentsMd } from "./agents-md.ts";
import { createWhop, type Whop } from "./whop.ts";

const ROUTE = /^\/mcp\/([a-z0-9][a-z0-9_-]{0,63})(\/agents\.md|\/llms\.txt)?\/?$/i;

// One client per process, so its cache is shared by every request a warm instance serves.
const sharedWhop = createWhop();

export async function handle(req: Request, whop: Whop = sharedWhop): Promise<Response> {
  const url = new URL(req.url);
  const m = ROUTE.exec(url.pathname);
  if (!m) return new Response("Not found. Use /mcp/<whop-store-slug>", { status: 404 });
  const slug = m[1].toLowerCase();

  if (m[2]) {
    try {
      const company = await whop.company(slug);
      const endpoint = `${url.origin}/mcp/${slug}`;
      return new Response(agentsMd(company, endpoint), { headers: { "content-type": "text/markdown; charset=utf-8" } });
    } catch {
      return new Response(`No Whop store "${slug}"`, { status: 404 });
    }
  }

  // Stateless: a fresh server and transport per request, so it runs in serverless functions.
  const server = createStoreServer(slug, whop);
  const transport = new WebStandardStreamableHTTPServerTransport({ sessionIdGenerator: undefined, enableJsonResponse: true });
  await server.connect(transport);
  return transport.handleRequest(req);
}
