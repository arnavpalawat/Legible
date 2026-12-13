// node --test site/src/agent-replay/replay.test.ts
// The replay shows recorded runs only: these check the exported data hangs together, the page holds no secrets, and the
// standalone build puts every file the page loads in place.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { existsSync, mkdtempSync, readdirSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { assembleAgentReplay, DATA } from "./build.ts";
import { agentsHead, DEMO_POINTS, discoverBeats, isRecordedMock, liveNote, payHref, runLabel, scrollFor, type BiltRun, type Replay } from "./replay.ts";

const json = (p: string) => JSON.parse(readFileSync(p, "utf8"));
const stores: string[] = json(join(DATA, "index.json")).stores;
const replays: [string, Replay][] = stores.map(s => [s, json(join(DATA, `${s}.json`))]);

test("every listed store has a replay, and every image it names exists", () => {
  assert.ok(stores.length);
  for (const [s, R] of replays) {
    const frames = [...R.web.before.frames, ...R.web.after.frames, ...(R.mcp.discover?.frames ?? [])];
    for (const f of frames) assert.ok(existsSync(join(DATA, f.src)), `${s}: ${f.src}`);
  }
});

test("each web step points at a real image, and its highlight lies on it", () => {
  for (const [s, R] of replays) for (const key of ["before", "after"] as const) {
    const w = R.web[key];
    assert.equal(w.steps.length, w.run.steps, `${s} ${key}: one replay step per recorded step`);
    assert.ok(w.frames[w.end_frame], `${s} ${key}: end frame`);
    for (const st of w.steps) {
      const f = w.frames[st.frame];
      assert.ok(f, `${s} ${key}: frame ${st.frame}`);
      if (st.box) assert.ok(st.box[0] >= 0 && st.box[1] >= 0 && st.box[0] + st.box[2] <= f.w + 1 && st.box[1] + st.box[3] <= f.h + 1, `${s} ${key}: box ${st.box}`);
      if (st.tool === "browser_click") assert.ok(st.box, `${s} ${key}: a click without a box: ${st.action}`);
    }
  }
});

test("the endings and tallies match the runs: before is a wrong run, after a right one, and the counts say so", () => {
  for (const [s, R] of replays) {
    assert.equal(R.web.before.run.ok, false, s);
    assert.ok(R.web.before.tally.wrong >= 1 && R.web.before.tally.wrong <= R.web.before.tally.runs, s);
    assert.equal(R.web.after.run.ok, true, s);
    assert.ok(R.right.title && R.right.price && R.right.plan_id, s);
    for (const r of [R.web.before.run, R.web.after.run, R.mcp.run]) {
      assert.match(runLabel(r), /^Replay of a real run: claude-[a-z0-9-]+, \d{4}-\d{2}-\d{2}$/);
      assert.ok(r.seconds > 0 && r.input_tokens > 0 && r.output_tokens > 0, `${s}: recorded numbers`);
    }
  }
});

test("the MCP replay ends in a real checkout link for the right plan, found through the store's agents.md", () => {
  for (const [s, R] of replays) {
    const card = R.mcp.card!;
    assert.ok(card, s);
    const res = JSON.parse(card.result);
    assert.match(res.checkout_url, /^https:\/\/whop\.com\//);
    assert.equal(card.arguments.plan_id, R.right.plan_id);
    assert.equal(R.mcp.steps.at(-1)!.tool, card.tool);
    const d = R.mcp.discover!;
    assert.ok(d.agents_md.text.includes(d.endpoint), `${s}: agents.md names the endpoint`);
    assert.ok(agentsHead(d.agents_md.text).includes(R.mcp.endpoint), `${s}: the endpoint the run used is in the part shown`);
    assert.ok(d.ai_catalog.text.includes(d.endpoint));
    assert.ok(d.box, `${s}: footer link box`);
    assert.equal(discoverBeats(d, R.mcp.endpoint).length, 4);
    if (!(d.live.footer_link && d.live.agents_md && d.live.ai_catalog)) assert.match(liveNote(d), /^What agent_ready adds/);
  }
});

test("no secrets in the replay data or code", () => {
  const SECRET = /(sk-ant-|sk_live|sk_test|whsec_|apik_|Bearer\s+[A-Za-z0-9]|client_secret|CLAUDE_CODE_OAUTH_TOKEN|MODAL_TOKEN)/;
  const files = [join(import.meta.dirname, "replay.ts"), join(import.meta.dirname, "page.html"), ...stores.map(s => join(DATA, `${s}.json`))];
  for (const f of files) assert.doesNotMatch(readFileSync(f, "utf8"), SECRET, f);
});

test("helpers", () => {
  assert.equal(payHref({ store: "a-b", plan_id: "plan_1" }), "https://legibleperi.netlify.app/pay/a-b/plan_1");
  assert.equal(payHref({ store: "x", plan_id: "plan_2" }, "/"), "/pay/x/plan_2");
  assert.equal(scrollFor([0, 900, 100, 40], 1400, 600), 620);
  assert.equal(scrollFor([0, 10, 100, 40], 1400, 600), 0);
  assert.equal(scrollFor([0, 1380, 100, 10], 1400, 600), 800);
  assert.equal(agentsHead("# T\n\nbody\n\n## Install\nx"), "# T\n\nbody");
});

test("the standalone build puts the page, the script, the data and the checkout card in place", () => {
  const out = assembleAgentReplay(mkdtempSync(join(tmpdir(), "replay-")));
  for (const f of ["agent-replay.html", "agent-replay/replay.js", "agent-replay/card-whop.html", "agent-replay/card-bilt.html", "agent-replay/data/index.json"]) {
    assert.ok(existsSync(join(out, f)), f);
  }
  assert.match(readFileSync(join(out, "agent-replay.html"), "utf8"), /from '\.\/agent-replay\/replay\.js'/);
  execFileSync(process.execPath, ["--check", join(out, "agent-replay", "replay.js")]);  // the compiled script parses
  assert.ok(!readdirSync(join(out, "agent-replay", "data", stores[0])).includes("geometry.json"));
  assert.match(readFileSync(join(out, "agent-replay", "card-whop.html"), "utf8"), /ui\/notifications\/tool-result/);
  assert.ok(existsSync(join(out, "agent-replay", "data", "bilt-mcp.json")), "the Pay with Bilt run");
});

test("Pay with Bilt: a recorded run with both MCP servers, each call in order, ending in the inline Bilt card with the points and Bilt Cash lines", () => {
  const B: BiltRun = json(join(DATA, "bilt-mcp.json"));
  assert.equal(B.label, "Recorded");
  const tools = B.steps.map(s => s.tool);
  assert.equal(tools[0], "search_products");
  assert.equal(tools.at(-1), "checkout_with_bilt");
  assert.ok(tools.includes("get_bilt_cash_info"), "the Bilt Cash balance is read from the Bilt Member MCP");
  assert.ok(B.steps.some(s => s.server === "bilt") && B.steps.some(s => s.server === "store"));
  assert.equal(B.steps.length, B.run.steps);
  const card = B.card!, res = JSON.parse(card.result);
  assert.equal(card.kind, "bilt");
  assert.equal(res.plan_id, B.plan.plan_id);
  assert.equal(res.paid, false);
  assert.ok(res.coupon?.points > 0 || res.points_applied?.points > 0, "a points line");
  assert.equal(res.bilt_cash_applied?.amount_off, "$5.00", "a Bilt Cash line");
  assert.equal(res.amount, "$11.50");
  assert.match(res.line_item, /− 200 Bilt points \(\$2\.50\) − \$5\.00 Bilt Cash \(demo, nothing deducted\)$/);
  assert.match(res.note, /no points or Bilt Cash are actually deducted/);
  assert.ok(isRecordedMock(res.checkout_link), "the dead mock link is a marked placeholder");
  assert.equal(payHref(B.pay), `https://legibleperi.netlify.app/pay/${B.pay.store}/${B.pay.plan_id}`);
});

test("Pay with Bilt: no member values (balances, credit, ids) in the public data", () => {
  const text = readFileSync(join(DATA, "bilt-mcp.json"), "utf8"), B: BiltRun = JSON.parse(text);
  for (const s of B.steps.filter(s => s.server === "bilt")) {
    assert.equal(s.masked, true);
    assert.ok(s.summary.every(x => x.startsWith("success:") || /hidden$/.test(x)), s.tool);
  }
  for (const s of B.steps) for (const k of ["available_points", "available_bilt_cash_usd", "card_available_usd"]) if (k in s.args) assert.equal(s.args[k], "hidden", `${s.tool} ${k}`);
  // check_affordability's bilt_cash_usd is the balance; checkout_with_bilt's is the $5 the person asked to use.
  for (const s of B.steps) if (s.tool === "check_affordability" && "bilt_cash_usd" in s.args) assert.equal(s.args.bilt_cash_usd, "hidden");
  const co = B.steps.find(s => s.tool === "checkout_with_bilt")!;
  assert.equal(co.args.bilt_cash_usd, 5);
  assert.equal(co.args.available_bilt_cash_usd, "hidden");
  // Only the plan's price, the points' demo value, the Bilt Cash asked for and the amount due: any other dollar figure would be the member's.
  assert.deepEqual([...new Set(text.match(/\$\d[\d,]*(?:\.\d+)?/g))].sort(), ["$11.50", "$19", "$19.00", "$2.50", "$5", "$5.00"]);
  assert.doesNotMatch(text, /loyaltyId|accountId|availableCredit"|creditLimit"|lastFour|last4|@[a-z0-9-]+\.[a-z]{2,}/i);
  // The agent named both balances on the way; they were redacted, and neither reached the public file.
  assert.ok(B.steps.some(s => /Bilt Cash \[hidden\]/.test(s.say)) && B.steps.some(s => /Points available: \[hidden\]/.test(s.say)));
  assert.equal(DEMO_POINTS, "demo points value, Bilt staging, nothing deducted");
});
