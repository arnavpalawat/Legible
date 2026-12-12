// Pay with Bilt on the per-store MCP: checkout_with_bilt(plan_id) opens a Bilt Checkout STAGING session whose one
// line item is that store plan's first payment, and returns a link for the person to click. bilt_checkout_status
// reads the session back; "paid" only when Bilt says COMPLETED. Store MCPs return links; the agent never pays.
//
// The Bilt URL carries a one-time launch code, a bearer credential. It never reaches the model or the logs:
// - the session is opened at tool time, and the launch code Bilt returns is dropped;
// - the link the model gets is /mcp/<store>/bilt-checkout/<token>, where <token> is the session's order nonce, line
//   item and expiry, sealed with AES-256-GCM under a key derived from the client secret and bound to the store
//   (Netlify functions are stateless, so the link carries what a click needs; nobody without the secret can forge
//   or alter it, and the Idempotency-Key is derived from the nonce under that key, so it isn't in the link at all);
// - a click re-posts the same line item with the same Idempotency-Key and orderId, which Bilt answers with the same
//   session and a fresh launch code, and gets a 302 to Bilt's hosted page. The code only travels in that Location.
//
// Opt-in per store (BILT_CHECKOUT_STORES, comma list of store names as the MCP URL gives them, or "*").
// Credentials come from the server environment only: BILT_CHECKOUT_CLIENT_SECRET (+ optional BILT_CHECKOUT_CLIENT_ID).
// Without the secret the tools fail closed with [NOT_CONFIGURED]. Only the local dev server has a mock
// (BILT_CHECKOUT_MOCK=1, benchmark runs), which makes no Bilt call at all. Staging takes test cards only, so no real money moves. Prices come from Whop, never the model.
import { createCipheriv, createDecipheriv, createHmac, randomBytes } from "node:crypto";
import type { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";
import { BiltCheckoutError, biltCheckout, mockCheckout, type CartLine, type CheckoutProvider } from "../../assistant/src/checkout.ts";
import type { Company, Variant } from "./whop.ts";

export const BILT_NOT_CONFIGURED =
  "[NOT_CONFIGURED] Pay with Bilt is not configured on this server (it needs BILT_CHECKOUT_CLIENT_SECRET in the server " +
  "environment). Use create_checkout_link to give the person the store's normal checkout instead.";
export const LINK_SEGMENT = "bilt-checkout";
const MAX_SESSIONS = 25;           // sessions opened per warm instance, so a looping agent can't flood Bilt staging
const MAX_MINTS = 200;             // click re-mints per warm instance
const MAX_MINTS_PER_LINK = 10;     // per link per warm instance, so one link (or a preview bot) can't use them all
const STATUS_GRACE_S = 24 * 3600;  // status reads keep working a day past the link's expiry, then the link is dead
const LINK_TTL_MS = 60 * 60_000;   // a link works for at most an hour, or until Bilt's session expires if sooner
const CLIENT_ID = "partner-bilt-hackathon";
const ENVIRONMENT = "Bilt Checkout STAGING: test cards only, no real money moves";

export const biltStores = (list = process.env.BILT_CHECKOUT_STORES) =>
  new Set((list ?? "").split(",").map((s) => s.trim().toLowerCase()).filter(Boolean));

const json = (data: unknown) => ({ content: [{ type: "text" as const, text: JSON.stringify(data, null, 2) }] });
const fail = (text: string) => ({ content: [{ type: "text" as const, text }], isError: true });
const usd = (cents: number) => `$${(cents / 100).toFixed(2)}`;
// Code and HTTP status only: Bilt's error text never reaches the model or a page, in case it ever carries a credential.
// The code itself is upstream data, so only a short CONSTANT_CASE code passes; anything else is UNKNOWN.
const safeCode = (e: BiltCheckoutError) => (/^[A-Z][A-Z0-9_]{0,39}$/.test(e.code) ? e.code : "UNKNOWN");
const biltError = (e: unknown) => (e instanceof BiltCheckoutError ? `[${safeCode(e)}] (HTTP ${Number(e.status) | 0}) ` : "");

// What a click needs to re-mint a launch code, sealed into the link. Short keys keep the link short (agents copy it).
// The store is bound as GCM associated data, so a link only opens under the store MCP that made it.
interface Sealed {
  p: string;  // plan id
  t: string;  // line item title
  c: number;  // price in cents
  n: string;  // order nonce: Idempotency-Key, orderId and integratorCustomerId derive from it (orderKeys)
  i: string;  // Bilt session id
  e: number;  // link expiry, seconds since epoch
  m?: 1;      // mock session (benchmark run): no Bilt page
}

// "19.00" -> 1900. Only positive USD amounts with at most two decimals.
export function firstPaymentCents(v: Pick<Variant, "initial_price_due">): number | undefined {
  const due = v.initial_price_due;
  if (!due || due.currency?.toLowerCase() !== "usd" || !/^\d+(\.\d{1,2})?$/.test(due.amount ?? "")) return undefined;
  const [whole, frac = ""] = due.amount.split(".");
  const cents = Number(whole) * 100 + Number(frac.padEnd(2, "0"));
  return cents > 0 && Number.isSafeInteger(cents) ? cents : undefined;
}

export interface BiltStoreOptions {
  stores?: Set<string>;          // default BILT_CHECKOUT_STORES
  provider?: CheckoutProvider;   // undefined: not configured
  secret?: string;               // derives the link key; with no secret (mock), a random per-process key
  now?: () => number;
}

export type BiltStoreCheckout = ReturnType<typeof createBiltStoreCheckout>;

export function createBiltStoreCheckout(opts: BiltStoreOptions) {
  const stores = opts.stores ?? biltStores();
  const now = opts.now ?? Date.now;
  const key = opts.secret
    ? createHmac("sha256", opts.secret).update("legible/bilt-store-link/v1").digest()
    : randomBytes(32);
  let opened = 0;
  let minted = 0;
  const mintedPerLink = new Map<string, number>();

  const aad = (storeKey: string) => Buffer.from(`legible-bilt-link/v1/${storeKey.toLowerCase()}`, "utf8");
  const seal = (d: Sealed, storeKey: string) => {
    const iv = randomBytes(12);
    const c = createCipheriv("aes-256-gcm", key, iv);
    c.setAAD(aad(storeKey));
    const body = Buffer.concat([c.update(JSON.stringify(d), "utf8"), c.final()]);
    return Buffer.concat([iv, body, c.getAuthTag()]).toString("base64url");
  };
  const open = (token: string, storeKey: string): Sealed | undefined => {
    try {
      const raw = Buffer.from(token, "base64url");
      if (raw.length < 12 + 16 + 2 || raw.length > 2048) return undefined;
      const d = createDecipheriv("aes-256-gcm", key, raw.subarray(0, 12));
      d.setAAD(aad(storeKey));
      d.setAuthTag(raw.subarray(raw.length - 16));
      const out = JSON.parse(Buffer.concat([d.update(raw.subarray(12, raw.length - 16)), d.final()]).toString("utf8"));
      return typeof out?.i === "string" && typeof out?.n === "string" && Number.isSafeInteger(out?.c) ? (out as Sealed) : undefined;
    } catch {
      return undefined;
    }
  };
  const cartOf = (d: Pick<Sealed, "p" | "t" | "c">): CartLine[] => [{ item: { id: d.p, name: d.t, price_cents: d.c }, quantity: 1 }];
  // Same nonce, same keys: a click re-posts exactly what the tool posted, so Bilt answers with the same session.
  const orderKeys = (n: string) => {
    const h = createHmac("sha256", key).update(`idempotency/${n}`).digest("hex");
    const idempotencyKey = `${h.slice(0, 8)}-${h.slice(8, 12)}-4${h.slice(13, 16)}-a${h.slice(17, 20)}-${h.slice(20, 32)}`;
    return { order: { idempotencyKey, orderId: `legible-${n}` }, customer: `legible-${n.slice(0, 8)}` };
  };
  // The token from a full link, a path, or the bare token.
  const tokenOf = (link: string) => {
    const m = new RegExp(`/${LINK_SEGMENT}/([A-Za-z0-9_-]+)/?(?:[?#].*)?$`).exec(link.trim());
    return m ? m[1] : /^[A-Za-z0-9_-]+$/.test(link.trim()) ? link.trim() : undefined;
  };

  const enabled = (storeKey: string) => stores.has("*") || stores.has(storeKey.toLowerCase());

  function register(server: McpServer, store: {
    key: string; linkBase: string; // linkBase: this server's /mcp URL
    company: () => Promise<Company>;
    ownPlan: (planId: string) => Promise<Variant | undefined>;
  }) {
    if (!enabled(store.key)) return;
    const storeKey = store.key.toLowerCase();

    server.registerTool("checkout_with_bilt", {
      title: "Pay with Bilt (Bilt Checkout staging)",
      description:
        "Pay with Bilt: opens a Bilt Checkout session for one plan of this store and returns a link for the person. " +
        "This is Bilt's STAGING environment: only test cards work and no real money moves. The person opens the link " +
        "and pays on Bilt's own hosted checkout page; you never pay and never see payment details. The title and price " +
        "come from this store's Whop data (the plan's first payment), not from you. This tool does not apply Bilt Cash " +
        "or points. Demo: the payee is Bilt's test merchant, so paying here does not start a Whop membership. Nothing is " +
        "paid until bilt_checkout_status reports COMPLETED. Use it when the person asks to pay with Bilt; otherwise use " +
        "create_checkout_link.",
      inputSchema: { plan_id: z.string().describe("Plan ID from search_products, prefixed plan_") },
      annotations: { readOnlyHint: false, destructiveHint: false, idempotentHint: false, openWorldHint: true },
    }, async ({ plan_id }) => {
      if (!opts.provider) return fail(BILT_NOT_CONFIGURED);
      if (opened >= MAX_SESSIONS) return fail("[LIMIT] This server has opened its Bilt checkouts for now. Use create_checkout_link, or try again later.");
      const [company, v] = await Promise.all([store.company(), store.ownPlan(plan_id)]);
      if (!v) return fail(`No plan ${plan_id} in this store. Call search_products to see every plan ID.`);
      const cents = firstPaymentCents(v);
      if (cents === undefined) {
        return fail(`Bilt Checkout here takes one US-dollar payment now, and this plan's first payment is ` +
          `${v.initial_price_due ? `${v.initial_price_due.amount} ${v.initial_price_due.currency}` : "unknown"} (${v.formatted_price}` +
          `${v.trial_period_days ? `, ${v.trial_period_days}-day trial` : ""}). Use create_checkout_link for this plan.`);
      }
      const what = [v.product?.title, v.title].filter(Boolean).join(" - ") || plan_id;
      const title = `${company.title}: ${what} (first payment)`.slice(0, 100);
      const n = randomBytes(12).toString("base64url");
      const { order, customer } = orderKeys(n);
      opened++;
      try {
        const s = await opts.provider.createSession(cartOf({ p: v.id, t: title, c: cents }), customer, order);
        // s.checkoutUrl holds the launch code: dropped here, never returned or logged. A click mints a fresh one.
        const sessionEnd = Date.parse(s.expiresAt);
        const e = Math.floor(Math.min(now() + LINK_TTL_MS, Number.isFinite(sessionEnd) ? sessionEnd : Infinity) / 1000);
        const token = seal({ p: v.id, t: title, c: cents, n, i: s.sessionId, e, ...(s.mock ? { m: 1 as const } : {}) }, storeKey);
        return json({
          checkout_link: `${store.linkBase}/${encodeURIComponent(store.key)}/${LINK_SEGMENT}/${token}`,
          plan_id: v.id,
          line_item: title,
          amount: usd(cents),
          plan_price: v.formatted_price,
          environment: s.mock ? "MOCK (benchmark run): no Bilt session was opened" : ENVIRONMENT,
          link_expires_at: new Date(e * 1000).toISOString(),
          status: "OPEN",
          paid: false,
          note: "Give this link to the person. They pay on Bilt's hosted page themselves; nothing has been paid yet. " +
            "Only the first payment is in this checkout, and no Bilt Cash or points are applied by this tool. " +
            "Call bilt_checkout_status with the link to see whether it was paid.",
        });
      } catch (err) {
        return fail(`${biltError(err)}Bilt Checkout didn't open a session. Use create_checkout_link instead.`);
      }
    });

    server.registerTool("bilt_checkout_status", {
      title: "Bilt checkout status",
      description: "Whether a checkout_with_bilt link has been paid, read from Bilt (staging). paid is true only when " +
        "Bilt reports the session COMPLETED; anything else (OPEN, EXPIRED, ...) means not paid. Pass the checkout_link.",
      inputSchema: { checkout_link: z.string().max(4096).describe("The checkout_link that checkout_with_bilt returned") },
      annotations: { readOnlyHint: true, openWorldHint: true },
    }, async ({ checkout_link }) => {
      if (!opts.provider) return fail(BILT_NOT_CONFIGURED);
      const token = tokenOf(checkout_link);
      const d = token ? open(token, storeKey) : undefined;
      if (d && now() / 1000 > d.e + STATUS_GRACE_S) return fail("This Bilt checkout link is too old to check. Ask the person whether they paid, or open a new checkout.");
      if (!d) return fail("That isn't a Bilt checkout link from this store. Pass the checkout_link checkout_with_bilt returned.");
      try {
        const st = await opts.provider.status(d.i);
        const paid = st.status === "COMPLETED";
        return json({
          plan_id: d.p, line_item: d.t, amount: usd(d.c), status: st.status, paid,
          environment: ENVIRONMENT,
          note: paid ? "Bilt reports this checkout COMPLETED (a staging test payment; no real money moved)."
            : `Not paid: Bilt reports ${st.status}. Only COMPLETED means paid.`,
        });
      } catch (err) {
        return fail(`${biltError(err)}Couldn't read this checkout from Bilt. Its payment status is unknown, so don't call it paid.`);
      }
    });
  }

  // GET /mcp/<store>/bilt-checkout/<token>: 302 to Bilt's hosted page with a fresh launch code.
  async function handleLink(req: Request, storeKey: string, token: string): Promise<Response> {
    const text = (status: number, body: string) => new Response(body, {
      status, headers: { "content-type": "text/plain; charset=utf-8", "cache-control": "no-store", "x-robots-tag": "noindex" },
    });
    if (req.method !== "GET" && req.method !== "HEAD") return text(405, "Use GET");
    if (!opts.provider) return text(503, "Pay with Bilt isn't configured on this server.");
    const d = open(token, storeKey);
    if (!d) return text(404, "This checkout link is unknown. Ask your assistant for a new one.");
    if (now() > d.e * 1000) return text(410, "This checkout link has expired. Ask your assistant for a new one.");
    if (d.m) return text(200, "Mock checkout (benchmark run): no Bilt page, nothing to pay.");
    if (req.method === "HEAD") return text(200, "");
    const perLink = mintedPerLink.get(d.n) ?? 0;
    if (minted >= MAX_MINTS || perLink >= MAX_MINTS_PER_LINK) return text(429, "Too many checkout opens right now. Ask your assistant for a new link, or try again later.");
    minted++;
    mintedPerLink.set(d.n, perLink + 1);
    try {
      // Same Idempotency-Key + orderId + line item while the session is open = the same session, a new launch code.
      const { order, customer } = orderKeys(d.n);
      const s = await opts.provider.createSession(cartOf(d), customer, order);
      if (s.sessionId !== d.i) return text(502, "Bilt opened a different checkout. Ask your assistant for a new link.");
      return new Response(null, {
        status: 302,
        headers: { location: s.checkoutUrl, "cache-control": "no-store", "referrer-policy": "no-referrer", "x-robots-tag": "noindex" },
      });
    } catch (err) {
      // No launch code was minted, so a Bilt hiccup doesn't use up this link. The instance-wide cap still counts the
      // attempt, so a failing Bilt isn't hammered.
      mintedPerLink.set(d.n, (mintedPerLink.get(d.n) ?? 1) - 1);
      const code = err instanceof BiltCheckoutError ? ` [${safeCode(err)}]` : "";
      return text(502, `Bilt Checkout couldn't reopen this checkout${code}. Ask your assistant for a new link.`);
    }
  }

  return { enabled, register, handleLink };
}

// One instance per process, from the environment, so the session cap and the Bilt token are shared per warm instance.
// Deployed code has no mock: without the secret the tools answer [NOT_CONFIGURED]. The mock is only for the local dev
// server (dev.ts, BILT_CHECKOUT_MOCK=1), for benchmark runs.
let fromEnv: BiltStoreCheckout | undefined;
export function biltFromEnv(env: Record<string, string | undefined> = process.env): BiltStoreCheckout {
  if (fromEnv) return fromEnv;
  const secret = env.BILT_CHECKOUT_CLIENT_SECRET?.trim() || undefined;
  const provider = secret
    ? biltCheckout({ clientId: env.BILT_CHECKOUT_CLIENT_ID?.trim() || CLIENT_ID, clientSecret: secret, merchant: "Bilt Checkout staging", items: [] })
    : undefined;
  return (fromEnv = createBiltStoreCheckout({ stores: biltStores(env.BILT_CHECKOUT_STORES), provider, secret }));
}

// Local benchmark runs only: no Bilt call, links work within this one process.
export const biltMock = (env: Record<string, string | undefined> = process.env) =>
  createBiltStoreCheckout({ stores: biltStores(env.BILT_CHECKOUT_STORES), provider: mockCheckout("Bilt Checkout (mock)", []) });
