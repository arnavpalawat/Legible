// The scan API's own decisions: which addresses may be scanned, the stage of a running scan, what a finished scan
// gives the page, and the day's spend. Ported from human/tests/test_modal_web.py.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { DAILY_CAP, DAILY_USD, shape, spent, stage, storeUrl, USD_PER_MINUTE } from "../src/scan.ts";

const FIXTURE = readFileSync(new URL("fixtures/scan_result.json", import.meta.url));
const fakeJpeg = async (png: Uint8Array) => "data:image/jpeg;base64," + png.length;

test("Whop stores are rebuilt from their parts", () => {
  for (const [typed, scanned] of [
    ["https://GlowUp-Fitness.whop.site/", "https://glowup-fitness.whop.site/"],
    ["glowup-fitness.whop.site", "https://glowup-fitness.whop.site/"],
    ["https://glowup-fitness.whop.site/plans?x=1", "https://glowup-fitness.whop.site/"],
    ["whop.com/tpnetrading/", "https://whop.com/tpnetrading/"],
    ["https://www.whop.com/tpnetrading", "https://whop.com/tpnetrading/"],
  ]) assert.equal(storeUrl(typed), scanned, typed);
});

test("everything else is refused", () => {
  for (const typed of ["", "https://example.com/", "https://whop.com/", "https://evil.com/x.whop.site", "https://x.whop.site.evil.com/",
    "https://x.whop.site@evil.com/", "http://169.254.169.254/", "https://a.b.whop.site/", "file:///etc/passwd",
    "https://whop.site/", "https://x.whop.site:8080/", "https://x.whop.site/\nhttps://evil.com/"]) assert.equal(storeUrl(typed), null, typed);
});

test("the stage follows the brain model call", () => {
  const calls = [{ functionCallId: "fc-b", functionName: "tribe_predict" }];
  assert.equal(stage({ inputs: [], functionCalls: [] }), "capture");
  assert.equal(stage({ inputs: [{ functionCallId: "fc-b", status: 0 }], functionCalls: calls }), "brain");
  assert.equal(stage({ inputs: [{ functionCallId: "fc-b", status: 1 }], functionCalls: calls }), "finish");
});

test("a finished scan gives the series only when the brain model was real", async () => {
  const human = JSON.parse(FIXTURE.toString());
  const enc = (o: unknown) => new TextEncoder().encode(JSON.stringify(o));
  const got = (await shape({ "scan_result.json": enc(human) }, "https://whop.com/tpnetrading/", fakeJpeg))!;
  assert.equal(got.host, "whop.com/tpnetrading");
  assert.equal(got.tribe!.regions.length, 4);
  assert.ok(got.tribe!.regions.every(r => r.values.length === got.tribe!.seconds.length));

  human.meta.tribe_real = false;
  assert.equal((await shape({ "scan_result.json": enc(human) }, "https://x.whop.site/", fakeJpeg))!.tribe, null);
  assert.equal(await shape({ "log.txt": enc("Traceback") }, "https://x.whop.site/", fakeJpeg), null);
});

test("a finished scan returns the page and its gaze overlay only when it has both", async () => {
  const png = new Uint8Array([1, 2, 3]);
  const files = { "scan_result.json": new Uint8Array(FIXTURE), "screenshot.png": png };
  assert.equal((await shape(files, "https://x.whop.site/", fakeJpeg))!.images, null);
  const got = (await shape({ ...files, "fullpage_overlay_3s.png": png }, "https://x.whop.site/", fakeJpeg))!.images!;
  assert.deepEqual(Object.keys(got).sort(), ["after", "before"]);
  assert.ok(got.before.startsWith("data:image/jpeg;base64,"));
});

test("spend counts finished scans and the one still running", () => {
  const day = [{ started: 0, finished: 600 }, { started: 1000 }];  // ten minutes done, five minutes into the next
  assert.ok(Math.abs(spent(day, 1300) - 15 * USD_PER_MINUTE) < 1e-9);
  assert.ok(DAILY_USD / USD_PER_MINUTE < DAILY_CAP * 50);  // the budget, not the count, stops a day of worst-case (50 min) scans
});
