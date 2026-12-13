// Web-standard request handler: /mcp/<store> (Streamable HTTP) and /mcp/<store>/agents.md.
// <store> is a whop.com route, a <sub>.whop.site host, or a biz_ company id (see resolve.ts).
// Used by both the Netlify function and the local dev server.
import { mintLimited } from "./mint-limit.ts";
import { WebStandardStreamableHTTPServerTransport } from "@modelcontextprotocol/sdk/server/webStandardStreamableHttp.js";
import { createStoreServer, loadStore } from "./store-server.ts";
import { agentsMd } from "./agents-md.ts";
import { createWhop, type Whop } from "./whop.ts";
import { createResolver, parseStoreRef, StoreNotFound, type Resolver } from "./resolve.ts";
import { runIdFrom, type LogSink } from "./log.ts";
import { biltFromEnv, LINK_SEGMENT, type BiltStoreCheckout } from "./bilt-store-checkout.ts";
import { API_PREFIX, handleWhopApi } from "./whop-api.ts";
import { PAY_PREFIX, handlePay } from "./pay-page.ts";

const PATH = /^\/mcp\/([^/]{1,100})(\/agents\.md|\/llms\.txt)?\/?$/;
// /mcp/<store>/bilt-checkout/<token>: a pay-with-Bilt link (bilt-store-checkout.ts).
const BILT_LINK = new RegExp(`^/mcp/([^/]{1,100})/${LINK_SEGMENT}/([A-Za-z0-9_-]{1,2048})/?$`);
const USAGE = "Use /mcp/<whop-route> (whop.com/<route>), /mcp/<sub>.whop.site, or /mcp/biz_<company-id>.";

// One client and resolver per process, so their caches are shared by every request a warm instance serves.
const sharedWhop = createWhop();
const resolvers = new WeakMap<Whop, Resolver>();
function resolverFor(whop: Whop) {
  let r = resolvers.get(whop);
  if (!r) resolvers.set(whop, (r = createResolver(whop)));
  return r;
}

export interface HandleOptions {
  /** Where per-call log lines go; default `MCPLOG {json}` on stdout (the Netlify function log). */
  log?: LogSink;
  /** Pay with Bilt; default from the environment (BILT_CHECKOUT_*). */
  bilt?: BiltStoreCheckout;
}

export async function handle(req: Request, whop: Whop = sharedWhop, { log, bilt = biltFromEnv() }: HandleOptions = {}): Promise<Response> {
  const url = new URL(req.url);
  // /api/whop/*: Sign in with Whop, Legible Pro status, the paid fix pack, Whop's webhook (whop-api.ts)
  if (url.pathname.startsWith(API_PREFIX)) return handleWhopApi(req);
  // /pay/<store>/<plan_id>: the public pay page for people (Whop or Pay with Bilt staging), see pay-page.ts
  if (url.pathname.startsWith(PAY_PREFIX)) return handlePay(req, { whop, resolver: resolverFor(whop), bilt, log });
  const link = BILT_LINK.exec(url.pathname);
  if (link) return bilt.handleLink(req, decodeURIComponent(link[1]), link[2]);
  const m = PATH.exec(url.pathname);
  const ref = m && parseStoreRef(m[1]);
  if (!m || !ref) return new Response(`Not found. ${USAGE}`, { status: 404 });
  const resolver = resolverFor(whop);
  const base = `${url.origin}/mcp`;

  if (m[2]) {
    try {
      const { company } = await loadStore(ref, whop, resolver, base);
      return new Response(agentsMd(company, `${base}/${ref.key}`, `${base}/${company.route}`),
        { headers: { "content-type": "text/markdown; charset=utf-8" } });
    } catch (e) {
      if (e instanceof StoreNotFound) return new Response(e.message, { status: 404 });
      return new Response(`Couldn't load the store: ${e instanceof Error ? e.message : e}`, { status: 502 });
    }
  }

  const limited = await mintLimited(req);
  if (limited) return limited;

  // Stateless: a fresh server and transport per request, so it runs in serverless functions.
  const server = createStoreServer(ref, whop, { resolver, base, runId: runIdFrom(req, url), log, bilt });
  const transport = new WebStandardStreamableHTTPServerTransport({ sessionIdGenerator: undefined, enableJsonResponse: true });
  await server.connect(transport);
  return transport.handleRequest(req);
}
