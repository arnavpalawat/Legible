// What the scan API decides on its own, with nothing to call: which addresses may be scanned, what stage a running scan
// is in, what the page gets from a finished scan, and what the day's scans have cost. src/api.ts does the calling.

export const DAILY_CAP = 10;
export const DAILY_USD = 5.0;
// shortcut: cost is estimated as the scan's whole wall time at the H100 rate plus its CPU container, not read from
// Modal billing, so it overstates (the GPU only runs for part of a scan); use Modal's billing API if this must be exact
export const USD_PER_MINUTE = 0.08;

// The brain model's four composites and the regions each is made of (human/findings.py REGION_SHORT).
export const REGION_SHORT: Record<string, string> = {
  attention: "fronto-parietal (FEF, IPS, TPJ)",
  engagement: "visual cortex (V1-V4, MT)",
  reward: "orbitofrontal/medial prefrontal (OFC, vmPFC)",
  decision: "lateral prefrontal/cingulate (dlPFC, ACC)",
};

/** The address to scan for what a visitor typed, or null when it is not a Whop store. What a caller sends is never
 *  passed through: the address is rebuilt from the store's host or route. */
export function storeUrl(raw: string): string | null {
  const m = /^(?:https?:\/\/)?(?:www\.)?([a-z0-9.-]+)(?:\/([a-z0-9-]+))?\/?(?:[?#].*)?$/.exec(raw.trim().toLowerCase());
  if (!m) return null;
  const [, host, route] = m;
  if (/^[a-z0-9-]+\.whop\.site$/.test(host)) return `https://${host}/`;
  return host === "whop.com" && route ? `https://whop.com/${route}/` : null;
}

export type CallGraph = {
  inputs: { functionCallId: string; status: number }[];
  functionCalls: { functionCallId: string; functionName: string }[];
};

/** Where a running scan is, read from Modal's record of the calls it has made: the scan calls the brain model
 *  (tribe_predict) once, after the capture and the gaze model. An input with status 0 has not finished. */
export function stage(graph: CallGraph): "capture" | "brain" | "finish" {
  const brain = new Set(graph.functionCalls.filter(c => c.functionName.endsWith("tribe_predict")).map(c => c.functionCallId));
  if (!brain.size) return "capture";
  return graph.inputs.some(i => brain.has(i.functionCallId) && i.status === 0) ? "brain" : "finish";
}

/** The brain series keyed by region, plus "seconds"; null unless the scan says the brain model ran on real data. */
export function tribeSeries(human: any): Record<string, number[]> | null {
  if (human?.meta?.tribe_real !== true) return null;
  const ts = human?.brain?.timeseries ?? {};
  const secs: number[] = ts.timestamps ?? [];
  if (!secs.length) return null;
  const out = Object.entries(REGION_SHORT).filter(([k]) => (ts[k] ?? []).length === secs.length).map(([k, name]) => [name, [...ts[k]]]);
  return out.length ? { seconds: [...secs], ...Object.fromEntries(out) } : null;
}

export type Files = Record<string, Uint8Array>;
export type Result = {
  url: string; host: string;
  tribe: { seconds: number[]; stimulus: string; regions: { name: string; values: number[] }[] } | null;
  images: { before: string; after: string } | null;
};

/** What the page needs from a finished scan; null when the scan wrote no result. `jpeg` turns a page image into a
 *  small JPEG data URL (src/api.ts passes one; the tests pass a stand-in). */
export async function shape(files: Files, url: string, jpeg: (png: Uint8Array) => Promise<string>): Promise<Result | null> {
  if (!files["scan_result.json"]) return null;
  const human = JSON.parse(new TextDecoder().decode(files["scan_result.json"]));
  const series = tribeSeries(human);
  const shots = [files["screenshot.png"], files["fullpage_overlay_3s.png"]];
  const u = new URL(url);
  return {
    url,
    host: u.host + (u.host === "whop.com" ? u.pathname.replace(/\/+$/, "") : ""),
    tribe: series && {
      seconds: series.seconds, stimulus: String(human?.meta?.tribe_stimulus ?? ""),
      regions: Object.entries(series).filter(([k]) => k !== "seconds").map(([name, values]) => ({ name, values })),
    },
    // shortcut: both images ride in the result as data URLs (about 1 MB), serve them from their own address if results get slow
    images: shots[0] && shots[1] ? { before: await jpeg(shots[0]), after: await jpeg(shots[1]) } : null,
  };
}

/** About what the day's scans have cost so far, in dollars; a scan still running counts up to now (seconds). */
export function spent(dayJobs: { started: number; finished?: number }[], now: number): number {
  return dayJobs.reduce((sum, j) => sum + ((j.finished ?? now) - j.started) / 60 * USD_PER_MINUTE, 0);
}
