import { test } from "node:test";
import assert from "node:assert/strict";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { InMemoryTransport } from "@modelcontextprotocol/sdk/inMemory.js";
import { biltCheckout, mockCheckout } from "../../assistant/src/checkout.ts";
import { createBiltGatewayServer, type GatewayEvent } from "../src/bilt-gateway.ts";
import { createCheckoutTools, NOT_CONFIGURED } from "../src/bilt-checkout-links.ts";

const SECRET = "s3cret-never-shown";
const items = [{ id: "pan", name: "Skillet", price_cents: 3499 }, { id: "kettle", name: "Kettle", price_cents: 3999 }];

// Fake Bilt staging. Every session POST returns a new launch code (lc_1, lc_2, ...). No network.
function fakeBilt(opts: { createStatus?: number; launchCodeExpiresAt?: string } = {}) {
  const posts: { idem: string; body: any }[] = [];
  const fetchImpl = (async (url: string | URL, init: RequestInit = {}) => {
    const u = String(url);
    if (u.endsWith("/token")) return Response.json({ access_token: "tok", expires_in: 900 });
    if (u.endsWith("/checkout-sessions") && init.method === "POST") {
      if (opts.createStatus) return Response.json({ error: { code: "CUSTOMER_NOT_FOUND", message: `nope launchCode=lc_leak ${SECRET}` } }, { status: opts.createStatus });
      posts.push({ idem: (init.headers as Record<string, string>)["Idempotency-Key"], body: JSON.parse(String(init.body)) });
      return Response.json({ data: {
        sessionId: "sess_1", status: "OPEN", launchCode: `lc_${posts.length}`,
        launchCodeExpiresAt: opts.launchCodeExpiresAt, expiresAt: "2099-01-01T00:00:00Z",
      } });
    }
    return new Response("not found", { status: 404 });
  }) as typeof fetch;
  return { posts, provider: biltCheckout({ clientId: "partner-bilt-hackathon", clientSecret: SECRET, merchant: "Demo Shop", items, fetchImpl }) };
}

async function gateway(tools: ReturnType<typeof createCheckoutTools>, events: GatewayEvent[] = []) {
  const server = createBiltGatewayServer({ variant: "A", cassette: { tools: [], calls: {} }, extraTools: tools.tools, onEvent: (e) => events.push(e) });
  const client = new Client({ name: "agent", version: "0" });
  const [a, b] = InMemoryTransport.createLinkedPair();
  await server.connect(a); await client.connect(b);
  return client;
}
const text = (r: any) => r.content[0].text as string;
const get = (t: ReturnType<typeof createCheckoutTools>, link: string) => t.handleLink(new Request(link));

test("without credentials both checkout tools say not configured", async () => {
  const c = await gateway(createCheckoutTools({ baseUrl: "http://127.0.0.1:1" }));
  for (const name of ["list_checkout_catalog", "start_bilt_checkout"]) {
    const r = await c.callTool({ name, arguments: { items: [{ item_id: "pan", quantity: 1 }] } });
    assert.ok(r.isError); assert.equal(text(r), NOT_CONFIGURED);
  }
});

test("start_bilt_checkout returns a local link only; the launch code never reaches the model or the log", async () => {
  const bilt = fakeBilt();
  const tools = createCheckoutTools({ provider: bilt.provider, baseUrl: "http://127.0.0.1:45455" });
  const events: GatewayEvent[] = [];
  const c = await gateway(tools, events);

  const r = await c.callTool({ name: "start_bilt_checkout", arguments: { items: [{ item_id: "pan", quantity: 2 }, { item_id: "kettle", quantity: 1 }, { item_id: "pan", quantity: 1 }] } });
  const out = JSON.parse(text(r));
  assert.match(out.checkout_link, /^http:\/\/127\.0\.0\.1:45455\/bilt-checkout\/[A-Za-z0-9_-]{22}$/);
  assert.equal(out.total, "$144.96", "prices come from the catalog: 3 x 34.99 + 39.99");
  assert.deepEqual(out.lines.map((l: any) => [l.item_id, l.quantity]), [["pan", 3], ["kettle", 1]]);
  const seen = text(r) + JSON.stringify(events);
  for (const secret of ["lc_", "launchCode", "staging.biltrewards.com", SECRET, "tok"]) assert.ok(!seen.includes(secret), `model/log saw ${secret}`);

  // The person's click gets the Bilt URL by redirect; each click after the first mints a fresh code for the same session.
  const first = (await get(tools, out.checkout_link))!;
  assert.equal(first.status, 302);
  assert.equal(first.headers.get("location"), "https://staging.biltrewards.com/checkout/sess_1#launchCode=lc_1");
  assert.equal(first.headers.get("referrer-policy"), "no-referrer");
  const again = (await get(tools, out.checkout_link))!;
  assert.equal(again.headers.get("location"), "https://staging.biltrewards.com/checkout/sess_1#launchCode=lc_2");
  assert.equal(bilt.posts.length, 2);
  assert.equal(bilt.posts[0].idem, bilt.posts[1].idem);
  assert.equal(bilt.posts[0].body.orderId, bilt.posts[1].body.orderId);

  assert.equal((await get(tools, "http://127.0.0.1:45455/bilt-checkout/nope"))!.status, 404);
  assert.equal(await get(tools, "http://127.0.0.1:45455/other"), undefined);
});

test("a launch code past its expiry is re-minted before the redirect", async () => {
  let t = Date.parse("2026-12-12T00:00:00Z");
  const bilt = fakeBilt({ launchCodeExpiresAt: "2026-12-12T00:05:00Z" });
  const tools = createCheckoutTools({ provider: bilt.provider, baseUrl: "http://x", now: () => t });
  const c = await gateway(tools);
  const link = JSON.parse(text(await c.callTool({ name: "start_bilt_checkout", arguments: { items: [{ item_id: "pan", quantity: 1 }] } }))).checkout_link;
  t += 6 * 60_000;
  assert.match((await get(tools, link))!.headers.get("location")!, /launchCode=lc_2$/);
});

test("bad carts and Bilt errors come back as tool errors", async () => {
  const c = await gateway(createCheckoutTools({ provider: fakeBilt().provider, baseUrl: "http://x" }));
  assert.match(text(await c.callTool({ name: "start_bilt_checkout", arguments: { items: [{ item_id: "yacht", quantity: 1 }] } })), /No item yacht/);
  assert.match(text(await c.callTool({ name: "start_bilt_checkout", arguments: { items: [] } })), /Invalid input/);
  const catalog = JSON.parse(text(await c.callTool({ name: "list_checkout_catalog", arguments: {} })));
  assert.deepEqual(catalog.items[0], { item_id: "pan", name: "Skillet", price: "$34.99" });

  const broken = await gateway(createCheckoutTools({ provider: fakeBilt({ createStatus: 404 }).provider, baseUrl: "http://x" }));
  const r = await broken.callTool({ name: "start_bilt_checkout", arguments: { items: [{ item_id: "pan", quantity: 1 }] } });
  assert.ok(r.isError); assert.match(text(r), /^\[CUSTOMER_NOT_FOUND\] \(HTTP 404\)/);
  assert.ok(!text(r).includes("lc_leak") && !text(r).includes(SECRET), "upstream error text never reaches the model");
});

test("mock checkout (benchmark runs) makes no Bilt call and its link says so", async () => {
  const tools = createCheckoutTools({ provider: mockCheckout("Demo Shop", items), baseUrl: "http://x" });
  const c = await gateway(tools);
  const out = JSON.parse(text(await c.callTool({ name: "start_bilt_checkout", arguments: { items: [{ item_id: "pan", quantity: 1 }] } })));
  assert.equal(out.mock, true);
  const page = (await get(tools, out.checkout_link))!;
  assert.equal(page.status, 200);
  assert.match(await page.text(), /Mock checkout/);
});
