// node --test site/src/agent-replay/beforeafter.test.ts
// The before / after view shows the real saved page and the accepted edits only: these check the after page is the
// before page plus exactly those edits, the numbers match the replay's and the site's proof card, and other stores get nothing.
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { existsSync, mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { test } from "node:test";
import { assembleAgentReplay, DATA } from "./build.ts";
import { acceptPlan, applyEdits, changeOf, evidenceLine, loadBeforeAfter, type BeforeAfter } from "./beforeafter.ts";

const json = (p: string) => JSON.parse(readFileSync(p, "utf8"));
const D: BeforeAfter = json(join(DATA, "beforeafter", "designforge-pro.json"));
const R = json(join(DATA, "designforge-pro.json"));
const proof = json(join(import.meta.dirname, "../../../web/public/data/designforge-pro/proof.json"));
// Python's json.dumps(x, sort_keys=True), for the fix identity bench.fixpass.confirm.fix_sha computes
const py = (x: unknown): string => Array.isArray(x) ? `[${x.map(py).join(", ")}]`
  : x && typeof x === "object" ? `{${Object.keys(x).sort().map(k => `${JSON.stringify(k)}: ${py((x as Record<string, unknown>)[k])}`).join(", ")}}`
  : JSON.stringify(x);

test("the after page is the before page with exactly the accepted edits", () => {
  assert.equal(applyEdits(D.before, D.edits), D.after);
  assert.notEqual(D.before, D.after);
  const fix = D.edits.map(e => ({ find: e.find, replace: e.replace, count: e.replaced }));
  const sha = createHash("sha256").update(py([fix, D.control])).digest("hex");
  assert.equal(sha, D.fix_sha256);
  assert.ok(sha.startsWith(proof.fix_id), "the same fix the site's proof card shows");
  assert.deepEqual(D.edits.map(e => changeOf(e.find, e.replace).added.trim()),
    ["Includes 3 team seats.", "Includes 3 team seats.", "Includes 10 team seats."]);
  for (const e of D.edits) assert.ok(e.replace.startsWith(e.find), "visible text added, nothing removed");
});

test("the counts match the replay's tallies and the proof card", () => {
  const e = D.evidence;
  assert.deepEqual(e.original, R.web.before.tally);
  assert.deepEqual(e.fix, R.web.after.tally);
  assert.deepEqual([e.original.wrong, e.fix.wrong, e.control.wrong, e.original.runs], [proof.all.original, proof.all.fix, proof.all.control, proof.all.runs]);
  assert.equal(Number(e.p_fix.toFixed(4)), proof.all.p_fix);
  assert.equal(evidenceLine(e), "Wrong plan: 8/45 before → 0/45 after · control text 9/45 · p = 0.0056");
});

test("the pages cannot run code or load anything", () => {
  for (const html of [D.before, D.after]) {
    assert.doesNotMatch(html, /<script|<iframe|<object|<embed|<base|\son[a-z]+=|javascript:|\shref=|\ssrc=/i);
    assert.match(html, /Content-Security-Policy" content="default-src 'none'/);
  }
  assert.doesNotMatch(D.css, /<\/style|url\(|@import/i);
});

test("non-DesignForge stores get nothing", async () => {
  const real = globalThis.fetch;
  globalThis.fetch = (async (u: string) => {
    const p = new URL(u).pathname;
    return existsSync(p) ? new Response(readFileSync(p)) : new Response("", { status: 404 });
  }) as typeof fetch;
  try {
    const base = pathToFileURL(join(import.meta.dirname, "/")).href;
    assert.equal((await loadBeforeAfter("designforge-pro", base))?.store, "designforge-pro");
    for (const s of ["glowup-fitness", "cryptovault-signals", "../designforge-pro", ""]) assert.equal(await loadBeforeAfter(s, base), null, s);
  } finally { globalThis.fetch = real; }
});

test("Apply is live only on the owner's machine", () => {
  assert.equal(acceptPlan({ loop: "http://127.0.0.1:8765", run: "r1" }, "legibleperi.netlify.app").enabled, false);
  assert.equal(acceptPlan({}, "127.0.0.1").note, "Applies on the store owner's laptop");
  assert.equal(acceptPlan({ loop: "https://evil.example", run: "r1" }, "localhost").enabled, false);
  assert.equal(acceptPlan({ loop: "http://127.0.0.1:8765", run: "../x" }, "localhost").enabled, false);
  assert.equal(acceptPlan({ loop: "http://127.0.0.1:8765", run: "r1" }, "localhost").url, "http://127.0.0.1:8765/runs/r1/accept");
});

test("the build puts the page, script and data in place", () => {
  const out = assembleAgentReplay(mkdtempSync(join(tmpdir(), "ba-")));
  for (const f of ["beforeafter.html", "agent-replay/beforeafter.js", "agent-replay/data/beforeafter/designforge-pro.json"]) assert.ok(existsSync(join(out, f)), f);
});
