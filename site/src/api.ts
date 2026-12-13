// The scan API behind the page's "Scan this store" box, served by Netlify at the page's own address.
//
//   POST /api/scan      {"url": ...}  starts one scan with the real brain model (Modal app "human-scan", function "scan")
//   GET  /api/scan/<id>               where the scan is; when it is done, what the page shows (src/scan.ts shape)
//
// Every scan rents an H100 and the page is public, so:
// - Whop stores only (src/scan.ts storeUrl).
// - One scan at a time, DAILY_CAP new scans a day, and no new scan once the day's scans have cost about DAILY_USD.
//   Starts hold a lock (a blob written only if new), so two visitors cannot both pass the checks.
// - A store already scanned today gets that scan back.
// - Off switch, no redeploy:  npx netlify-cli blobs:set legible-try off true   (blobs:delete legible-try off turns it back on)
//
// Needs MODAL_TOKEN_ID and MODAL_TOKEN_SECRET in the site's environment. The scan itself stays in human/modal_scan.py.
import { getStore } from "@netlify/blobs";
import { ModalClient, TimeoutError } from "modal";
import { jpegDataUrl } from "./image.ts";
import { DAILY_CAP, DAILY_USD, type Files, shape, spent, stage, storeUrl } from "./scan.ts";

type Job = { url: string; started: number; finished?: number; status?: string; result?: unknown; error?: string };
export type Kv = {
  get(key: string): Promise<any>;
  set(key: string, value: unknown): Promise<void>;
  claim(key: string, value: unknown): Promise<boolean>;  // writes only if the key is new; false when it was taken
  del(key: string): Promise<void>;
};
export type Poll = { state: "running"; stage: string } | { state: "done"; files: Files } | { state: "failed" };
export type Scans = { spawn(url: string): Promise<string>; poll(id: string): Promise<Poll> };
type Deps = { kv: Kv; scans: Scans; jpeg: (png: Uint8Array) => Promise<string>; now?: () => number };

const LOCK_SECONDS = 60;  // a start that crashed holding the lock frees it after this

export function makeApi({ kv, scans, jpeg, now = () => Date.now() / 1000 }: Deps) {
  async function statusOf(id: string): Promise<Record<string, unknown>> {
    const job: Job | null = await kv.get("job:" + id);
    if (!job) return { status: "failed", error: "This scan could not be found." };
    const host = job.url.split("//")[1].replace(/\/+$/, "");
    if (job.status) return { host, status: job.status, ...(job.result ? { result: job.result } : {}), ...(job.error ? { error: job.error } : {}) };
    const p = await scans.poll(id);
    if (p.state === "running") return { host, status: "running", stage: p.stage, elapsed: Math.floor(now() - job.started) };
    let done: { status: string; result?: unknown; error?: string };
    if (p.state === "failed") done = { status: "failed", error: "The scan did not finish." };
    else {
      const result = await shape(p.files, job.url, jpeg);
      if (!result) console.log(`scan ${id} wrote no result:\n${new TextDecoder().decode(p.files["log.txt"] ?? new Uint8Array()).slice(-3000)}`);
      done = result ? { status: "done", result } : { status: "failed", error: "The scan could not read this page." };
    }
    await kv.set("job:" + id, { ...job, ...done, finished: now() });
    return { host, ...done };
  }

  // The checks and the start, under one lock so two starts cannot interleave. Returns {id} or {refused: [status, message]}.
  async function startScan(url: string): Promise<{ id: string } | { refused: [number, string] }> {
    if (await kv.get("off")) return { refused: [503, "Scans are switched off right now."] };
    if (!(await kv.claim("lock", now()))) {
      const held = await kv.get("lock");
      if (typeof held === "number" && now() - held < LOCK_SECONDS) return { refused: [429, "Another scan is starting. Try again in a moment."] };
      await kv.del("lock");  // a stale lock: free it and let this caller try once more
      if (!(await kv.claim("lock", now()))) return { refused: [429, "Another scan is starting. Try again in a moment."] };
    }
    try {
      const today = new Date(now() * 1000).toISOString().slice(0, 10);
      const seen = await kv.get("url:" + url);
      if (seen && seen.day === today && (await statusOf(seen.id)).status !== "failed") return { id: seen.id };
      const running = await kv.get("running");
      if (running && (await statusOf(running)).status === "running") return { refused: [429, "Another scan is running. Try again in a few minutes."] };
      const ids: string[] = (await kv.get("day:" + today)) ?? [];
      const jobs = (await Promise.all(ids.map(i => kv.get("job:" + i)))).filter(Boolean);
      if (ids.length >= DAILY_CAP || spent(jobs, now()) >= DAILY_USD) return { refused: [429, "Today's scans are used up. Try again tomorrow."] };
      const id = await scans.spawn(url);
      await kv.set("job:" + id, { url, started: now() });
      await Promise.all([kv.set("running", id), kv.set("url:" + url, { id, day: today }), kv.set("day:" + today, [...ids, id])]);
      return { id };
    } finally {
      await kv.del("lock");
    }
  }

  const json = (body: unknown, status = 200) => Response.json(body, { status });
  return async function handle(req: Request): Promise<Response> {
    const path = new URL(req.url).pathname.replace(/\/+$/, "");
    if (req.method === "POST" && path === "/api/scan") {
      const body = await req.json().catch(() => ({}));
      const url = storeUrl(String(body?.url ?? "").slice(0, 300));
      if (!url) return json({ detail: "Only Whop stores can be scanned: yourstore.whop.site or whop.com/yourstore." }, 400);
      const got = await startScan(url);
      return "refused" in got ? json({ detail: got.refused[1] }, got.refused[0]) : json(got);
    }
    const m = /^\/api\/scan\/([A-Za-z0-9_-]{1,100})$/.exec(path);
    if (req.method === "GET" && m) return json(await statusOf(m[1]));
    return json({ detail: "Not found" }, 404);
  };
}

// --- The real services: Netlify Blobs for the jobs, Modal for the scans ---

function blobsKv(): Kv {
  const store = getStore({ name: "legible-try", consistency: "strong" });
  return {
    get: key => store.get(key, { type: "json" }),
    set: async (key, value) => { await store.setJSON(key, value); },
    claim: async (key, value) => (await store.setJSON(key, value, { onlyIfNew: true })).modified,
    del: key => store.delete(key),
  };
}

function modalScans(): Scans {
  const modal = new ModalClient();
  return {
    async spawn(url) {
      const fn = await modal.functions.fromName("human-scan", "scan");
      return (await fn.spawn([url, true])).functionCallId;
    },
    async poll(id) {
      const call = await modal.functionCalls.fromId(id);
      try {
        return { state: "done", files: await call.get({ timeoutMs: 0 }) };
      } catch (e) {
        if (e instanceof TimeoutError) {  // not finished yet
          const where = await modal.cpClient.functionGetCallGraph({ functionCallId: id }).then(stage, () => "");  // the stage is a nicety
          return { state: "running", stage: where };
        }
        console.log(`scan ${id} failed: ${e}`);  // the scan's container failed or timed out
        return { state: "failed" };
      }
    },
  };
}

let api: ((req: Request) => Promise<Response>) | null = null;
export default (req: Request) => (api ??= makeApi({ kv: blobsKv(), scans: modalScans(), jpeg: async png => jpegDataUrl(png) }))(req);
// Served at /api/scan by mcp/netlify/functions/scan.ts.
