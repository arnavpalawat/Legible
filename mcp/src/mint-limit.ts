// Per-IP limit on the public store MCP's coupon-minting tools (create_points_coupon, apply_bilt_cash). Those tools hand
// out an active Whop code on our own store; the agent supplies the member's balance, so nothing else stops one caller
// from minting many. Per warm instance (Netlify functions are stateless), like the pay page's limits.
const MINTING = new Set(["create_points_coupon", "apply_bilt_cash"]);
const LIMIT = 10, WINDOW_MS = 60 * 60 * 1000;
const hits = new Map<string, number[]>();

/** Tests only. */
export const resetMintLimit = () => hits.clear();

export const clientIp = (req: Request) =>
  req.headers.get("x-nf-client-connection-ip")?.trim() ||
  req.headers.get("x-forwarded-for")?.split(",")[0]?.trim() || "local";

type Rpc = { id?: unknown; method?: unknown; params?: { name?: unknown } };

/** A JSON-RPC response refusing the call if this request mints coupons over the limit, else undefined. */
export async function mintLimited(req: Request, now = Date.now()): Promise<Response | undefined> {
  if (req.method !== "POST") return undefined;
  let body: unknown;
  try { body = await req.clone().json(); } catch { return undefined; }
  const calls = (Array.isArray(body) ? body : [body]) as Rpc[];
  const minting = calls.filter((c) => c?.method === "tools/call" && MINTING.has(String(c.params?.name)));
  if (!minting.length) return undefined;
  const ip = clientIp(req);
  const recent = (hits.get(ip) ?? []).filter((t) => now - t < WINDOW_MS);
  if (recent.length + minting.length > LIMIT) {
    hits.set(ip, recent);
    const refuse = (c: Rpc) => ({
      jsonrpc: "2.0", id: c.id ?? null,
      result: { content: [{ type: "text", text: "[LIMIT] Too many coupons from this connection. Try again in an hour, or use checkout_with_bilt without a coupon." }], isError: true },
    });
    const out = Array.isArray(body) ? minting.map(refuse) : refuse(minting[0]);
    return new Response(JSON.stringify(out), { headers: { "content-type": "application/json" } });
  }
  for (let i = 0; i < minting.length; i++) recent.push(now);
  hits.set(ip, recent);
  if (hits.size > 10_000) hits.delete(hits.keys().next().value!);
  return undefined;
}
