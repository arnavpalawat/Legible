// The scan API's guards, with the jobs store and Modal replaced by in-memory stand-ins.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { type Kv, makeApi, type Poll } from "../src/api.ts";
import { DAILY_CAP } from "../src/scan.ts";

function setup(polls: Record<string, Poll> = {}) {
  const data = new Map<string, unknown>(), spawned: string[] = [];
  const kv: Kv = {
    get: async k => data.get(k) ?? null,
    set: async (k, v) => { data.set(k, v); },
    claim: async (k, v) => (data.has(k) ? false : (data.set(k, v), true)),
    del: async k => { data.delete(k); },
  };
  let clock = Date.parse("2026-12-12T12:00:00Z") / 1000;
  const scans = {
    spawn: async (url: string) => { spawned.push(url); return "fc-" + spawned.length; },
    poll: async (id: string) => polls[id] ?? { state: "running" as const, stage: "capture" },
  };
  const api = makeApi({ kv, scans, jpeg: async () => "data:image/jpeg;base64,", now: () => clock });
  const post = (url: unknown) => api(new Request("https://x/api/scan", { method: "POST", body: JSON.stringify({ url }) }));
  const get = (id: string) => api(new Request("https://x/api/scan/" + id)).then(r => r.json());
  return { data, spawned, polls, post, get, tick: (s: number) => { clock += s; } };
}

test("only Whop stores start a scan, and the address scanned is rebuilt", async () => {
  const s = setup();
  const bad = await s.post("https://evil.com/");
  assert.equal(bad.status, 400);
  assert.match((await bad.json()).detail, /Only Whop stores/);
  assert.deepEqual(await (await s.post("GlowUp.whop.site/plans")).json(), { id: "fc-1" });
  assert.deepEqual(s.spawned, ["https://glowup.whop.site/"]);
});

test("one scan at a time, and a store scanned today gets that scan back", async () => {
  const s = setup();
  await s.post("a.whop.site");
  assert.deepEqual(await (await s.post("a.whop.site")).json(), { id: "fc-1" });
  const busy = await s.post("b.whop.site");
  assert.equal(busy.status, 429);
  assert.match((await busy.json()).detail, /Another scan is running/);
  assert.equal(s.spawned.length, 1);
});

test("the day's cap stops new scans", async () => {
  const s = setup();
  for (let i = 0; i < DAILY_CAP; i++) {
    const r = await s.post(`s${i}.whop.site`);
    assert.equal(r.status, 200, `scan ${i}`);
    s.polls["fc-" + (i + 1)] = { state: "failed" };  // done, so the next may start
    s.tick(1);
  }
  const r = await s.post("one-more.whop.site");
  assert.equal(r.status, 429);
  assert.match((await r.json()).detail, /used up/);
});

test("the off switch and a held lock refuse; a stale lock is freed", async () => {
  const s = setup();
  s.data.set("off", true);
  assert.equal((await s.post("a.whop.site")).status, 503);
  s.data.delete("off");
  s.data.set("lock", Date.parse("2026-12-12T12:00:00Z") / 1000);
  assert.equal((await s.post("a.whop.site")).status, 429);
  s.tick(120);
  assert.equal((await s.post("a.whop.site")).status, 200);
  assert.equal(s.data.has("lock"), false);  // released after the start
});

test("status: running, then done once, kept after that", async () => {
  const s = setup();
  await s.post("whop.com/tpnetrading");
  s.tick(65);
  assert.deepEqual(await s.get("fc-1"), { host: "whop.com/tpnetrading", status: "running", stage: "capture", elapsed: 65 });
  const scan = new Uint8Array(readFileSync(new URL("fixtures/scan_result.json", import.meta.url)));
  s.polls["fc-1"] = { state: "done", files: { "scan_result.json": scan } };
  const done = await s.get("fc-1");
  assert.equal(done.status, "done");
  assert.equal(done.result.host, "whop.com/tpnetrading");
  delete s.polls["fc-1"];  // a kept answer does not ask Modal again
  assert.equal((await s.get("fc-1")).status, "done");
  assert.deepEqual(await s.get("fc-unknown"), { status: "failed", error: "This scan could not be found." });
});
