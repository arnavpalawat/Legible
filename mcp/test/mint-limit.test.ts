import { test } from "node:test";
import assert from "node:assert/strict";
import { mintLimited, resetMintLimit } from "../src/mint-limit.ts";

const call = (name: string, ip = "1.2.3.4", id = 1) => new Request("http://x/mcp/s", {
  method: "POST", headers: { "content-type": "application/json", "x-forwarded-for": ip },
  body: JSON.stringify({ jsonrpc: "2.0", id, method: "tools/call", params: { name, arguments: {} } }),
});

test("coupon-minting tools are limited per IP; other tools and other IPs are not", async () => {
  resetMintLimit();
  for (let i = 0; i < 10; i++) assert.equal(await mintLimited(call("create_points_coupon")), undefined);
  const refused = await mintLimited(call("apply_bilt_cash", "1.2.3.4", 7));
  assert.ok(refused);
  const j = await refused!.json() as { id: number; result: { isError: boolean; content: { text: string }[] } };
  assert.equal(j.id, 7);
  assert.equal(j.result.isError, true);
  assert.match(j.result.content[0].text, /^\[LIMIT\]/);
  assert.equal(await mintLimited(call("search_products")), undefined, "non-minting tools pass");
  assert.equal(await mintLimited(call("create_points_coupon", "5.6.7.8")), undefined, "other IPs pass");
});

test("checkout_with_bilt has its own per-IP bucket, separate from coupon minting", async () => {
  resetMintLimit();
  for (let i = 0; i < 10; i++) assert.equal(await mintLimited(call("checkout_with_bilt")), undefined);
  const refused = await mintLimited(call("checkout_with_bilt"));
  assert.match(((await refused!.json()) as { result: { content: { text: string }[] } }).result.content[0].text, /^\[LIMIT\] Too many Bilt checkouts/);
  assert.equal(await mintLimited(call("create_points_coupon")), undefined, "coupon bucket untouched");
  assert.equal(await mintLimited(call("checkout_with_bilt", "5.6.7.8")), undefined, "other IPs pass");
});

test("the request body is still readable after the check", async () => {
  resetMintLimit();
  const req = call("create_points_coupon");
  await mintLimited(req);
  assert.equal(((await req.json()) as { method: string }).method, "tools/call");
});
