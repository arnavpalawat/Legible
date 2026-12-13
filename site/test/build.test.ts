// The page carries no store data of its own: it is served next to the web app's report files and reads them.
import assert from "node:assert/strict";
import { existsSync, mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { assemble, DATA, DEMO_STORE } from "../src/build.ts";

const PAGE = new URL("../index.html", import.meta.url), APP = new URL("../src/app.ts", import.meta.url);
const json = (p: string) => JSON.parse(readFileSync(p, "utf8"));

test("the build puts the page next to every store report, and the images each names", () => {
  const out = assemble(mkdtempSync(join(tmpdir(), "site-")));
  const { stores } = json(join(out, "data", "index.json"));
  assert.ok(stores.length && stores.every((st: any) => existsSync(join(out, "data", st.slug, "report.json"))));
  assert.equal(readFileSync(join(out, "index.html"), "utf8"), readFileSync(PAGE, "utf8"));
  assert.match(readFileSync(join(out, "app.js"), "utf8"), /fetch\('data\/'/);  // the compiled page script
  for (const st of stores) {
    const im = json(join(out, "data", st.slug, "report.json")).images ?? {};
    for (const k of ["screenshot", "gaze"]) if (im[k]) assert.ok(existsSync(join(out, "data", st.slug, im[k])), `${st.slug} ${k}`);
  }
  assert.equal(existsSync(join(out, "data", "try.json")), false);  // no scan API named: no scan button
});

test("the scan button is on only while a scan API is named", () => {
  const out = mkdtempSync(join(tmpdir(), "site-"));
  assemble(out, DATA, "/api/");
  assert.deepEqual(json(join(out, "data", "try.json")), { api: "/api" });
  assemble(out, DATA, "", "http://localhost:3000/?ws=ws://localhost:8765/ws&url=");  // a local demo: the dashboard only
  assert.deepEqual(json(join(out, "data", "try.json")), { vizUrl: "http://localhost:3000/?ws=ws://localhost:8765/ws&url=" });
  assemble(out);
  assert.equal(existsSync(join(out, "data", "try.json")), false);
});

test("the Demo tab is on only while a demo store is named, and the store comes from data, not the page", () => {
  const out = mkdtempSync(join(tmpdir(), "site-"));
  assemble(out);
  assert.deepEqual(json(join(out, "data", "demo.json")), { store: DEMO_STORE });
  assert.match(readFileSync(PAGE, "utf8"), /<a [^>]*id="demotab"[^>]*aria-label="Watch a demo run"[^>]*hidden/);
  assemble(out, DATA, "/api", "", DEMO_STORE, "/loop/");  // the dashboard hosted next to the page
  assert.deepEqual(json(join(out, "data", "demo.json")), { store: DEMO_STORE, url: "/loop/" });
  assemble(out, DATA, "", "", "");
  assert.equal(existsSync(join(out, "data", "demo.json")), false);
});

test("nothing about a store is written into the page", () => {
  const page = readFileSync(PAGE, "utf8") + readFileSync(APP, "utf8");
  for (const st of json(join(DATA, "index.json")).stores) {
    assert.ok(![st.slug, st.name, st.host].some(s => s && page.includes(s)), st.slug);
  }
});
