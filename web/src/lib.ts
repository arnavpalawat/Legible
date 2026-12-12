// Presentation helpers. Everything here reorders or rewords data that build_data.py already wrote; nothing
// here makes up a number.
import type { Click, Fix, Report, Run, Step } from "./types";

/* ---------- fixes ---------- */

const SEVERITY: Record<string, number> = { critical: 3, warning: 2, info: 1.5, "": 1 };
const AFFECTS: Record<string, number> = { Both: 3, "AI shoppers": 2, Humans: 1, "": 1 };
// Strength of the evidence: something we measured beats a model prediction beats a page rule.
const CLAIM: Record<string, number> = { intervention: 4, behavior: 3, prediction: 2, heuristic: 1 };

export function fixScore(f: Fix): number {
  const claim = Math.max(1, ...f.claims.map((c) => CLAIM[c] ?? 1));
  return (SEVERITY[f.severity] ?? 1) * (AFFECTS[f.affects] ?? 1) * claim;
}

/** Severity x who it affects x claim strength. Ties keep build_data.py's priority order. */
export function rankFixes(fixes: Fix[]): Fix[] {
  return fixes
    .map((f, i) => ({ f, i, s: fixScore(f) }))
    .sort((a, b) => b.s - a.s || b.f.priority - a.f.priority || a.i - b.i)
    .map((x) => x.f);
}

/**
 * The fix's title in plain words for a store owner. Titles from the scanners can be technical (a TRIBE finding
 * names cortical regions); those get a plain headline here, and the original title stays one click deeper
 * (Fixes > Evidence and details). This only rewords; it adds no claim the finding doesn't make.
 */
export function plainTitle(f: Pick<Fix, "title">): string {
  const t = f.title.trim();
  if (/^Predicted activity:/i.test(t)) {
    // TRIBE: "<regions> active, <regions> near baseline". Say which kind of response is predicted to be flat.
    const flat = t.match(/,\s*(.+?)\s+near baseline/i)?.[1] ?? "";
    const on = t.match(/^Predicted activity:\s*(.+?)\s+active/i)?.[1] ?? "";
    const area = (r: string) =>
      /visual/i.test(r) ? "visual areas" : /orbitofrontal|vmPFC/i.test(r) ? "frontal areas" : /fronto-parietal/i.test(r)
        ? "fronto-parietal areas" : /lateral prefrontal|cingulate/i.test(r) ? "prefrontal areas" : "";
    const a = area(on);
    const b = area(flat);
    if (a && b) return `Predicted brain activity: ${a} respond, ${b} stay flat`;
    return "Predicted brain activity across most of the page";
  }
  if (/^small (tap|touch) targets?$/i.test(t)) return "Some buttons and links are too small to tap easily";
  if (/^many interactive elements in one section$/i.test(t)) return "Too many choices in one place";
  return t;
}

export const CLAIM_LABEL: Record<string, string> = {
  behavior: "Measured in benchmark runs",
  prediction: "Model prediction (Foveacast)",
  heuristic: "Page structure rule",
  intervention: "Tested by editing the page",
};

/** The strongest claim's label, naming the model that made a prediction (TRIBE or Foveacast). */
export function claimLabel(f: Fix): string {
  const c = strongestClaim(f);
  if (c === "prediction" && f.sources.includes("tribe") && !f.sources.includes("foveacast"))
    return "Model prediction (TRIBE)";
  return CLAIM_LABEL[c] ?? c;
}

export function strongestClaim(f: Fix): string {
  return [...f.claims].sort((a, b) => (CLAIM[b] ?? 0) - (CLAIM[a] ?? 0))[0] ?? "";
}

/**
 * One plain sentence of evidence. Evidence lines look like
 * "Predicted gaze: <title> (1 small element, mean predicted gaze 0.035 over the first 3 seconds)".
 * The title repeats the heading, so keep the source and the parenthesis.
 */
export function evidenceLines(f: Fix): { side: "human" | "agent"; source: string; text: string }[] {
  const out: { side: "human" | "agent"; source: string; text: string }[] = [];
  for (const side of ["agent", "human"] as const) {
    for (const line of f.evidence[side] ?? []) {
      const sep = line.indexOf(": ");
      const source = sep > 0 ? line.slice(0, sep) : "";
      let text = sep > 0 ? line.slice(sep + 2) : line;
      const paren = text.match(/^(.*?)\s\((.*)\)$/);
      if (paren && paren[1].toLowerCase().startsWith(f.title.toLowerCase().slice(0, 12))) text = paren[2];
      text = openModel(text);
      out.push({ side, source, text: text.charAt(0).toUpperCase() + text.slice(1) });
    }
  }
  return out;
}

/** The open model is "the open model" on screen; the scanners write its Hugging Face id. */
export function openModel(s: string): string {
  return s
    .replace(/Open model \(Qwen\/[\w.-]+\)/g, "The open model")
    .replace(/\bIn Qwen\/[\w.-]+,/g, "In the open model,")
    .replace(/Qwen\/[\w.-]+/g, "the open model");
}

/** First sentence of the fix's detail, for the one-line summary. */
export function firstSentence(s: string): string {
  const m = s.match(/^.*?[.!?](\s|$)/);
  return (m ? m[0] : s).trim();
}

const IMPERATIVE = /^(Increase|Show|Add|Move|Cut|Put|Label|Use|Make|Reduce|Remove|Give|Keep|Place|Shorten|Split|Name|State|Raise)\b/;

/** What to do, in one sentence. The detail's own closing instruction is the most specific; the fix text is
 *  the category's generic advice, so it is the fallback. */
export function actionFor(f: { detail: string; fix: string }): string {
  const sentences = f.detail.match(/[^.!?]+[.!?]+/g)?.map((x) => x.trim()) ?? [];
  const own = [...sentences].reverse().find((x) => IMPERATIVE.test(x));
  const out = own ?? f.fix ?? "";
  return out.charAt(0).toUpperCase() + out.slice(1);
}

/* ---------- runs ---------- */

export const median = (xs: number[]) => {
  if (!xs.length) return 0;
  const s = [...xs].sort((a, b) => a - b);
  const m = Math.floor(s.length / 2);
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
};

/**
 * The race shown on the Overview: the task where the browser took the most steps more than MCP,
 * using the first recorded repeat of each channel (no cherry-picking within a task).
 */
export function pickRace(runs: Run[]): { task: string; browser: Run; mcp: Run } | null {
  const tasks = [...new Set(runs.map((r) => r.task))];
  let best: { task: string; browser: Run; mcp: Run; gap: number } | null = null;
  for (const task of tasks) {
    const first = (ch: Run["channel"]) =>
      runs.filter((r) => r.task === task && r.channel === ch).sort((a, b) => a.repeat - b.repeat)[0];
    const b = first("browser");
    const m = first("mcp");
    if (!b || !m) continue;
    const gap = b.steps.length - m.steps.length;
    if (!best || gap > best.gap) best = { task, browser: b, mcp: m, gap };
  }
  return best && { task: best.task, browser: best.browser, mcp: best.mcp };
}

const host = (u: string) => {
  try {
    const x = new URL(u);
    return (x.host + x.pathname).replace(/\/$/, "");
  } catch {
    return u;
  }
};

/** A step as one terminal line: the tool the agent called and what it called it on. */
export function stepLine(s: Step, prev?: Step): { tool: string; arg: string } {
  if (s.channel === "mcp") return { tool: s.tool, arg: "" };
  const arg =
    s.tool === "browser_click"
      ? s.clicked
        ? `"${s.clicked}"`
        : ""
      : s.tool === "browser_navigate" || (s.url_after && s.url_after !== prev?.url_after)
        ? host(s.url_after)
        : "";
  return { tool: s.tool, arg };
}

/** Where a picked element sits in its runs: the step at which the agent left the store page. */
export function clickStep(click: Click, runs: Run[], storeUrl: string): number | null {
  const run = runs.find((r) => click.runs.includes(r.id));
  if (!run) return null;
  const storeHost = host(storeUrl).split("/")[0];
  const i = run.steps.findIndex(
    (s, k) => k > 0 && (s.tool === "browser_click" || (s.url_after && !s.url_after.includes(storeHost))),
  );
  return i >= 0 ? run.steps[i].n : null;
}

/* ---------- formatting ---------- */

export const fmtK = (n: number) => (n >= 1000 ? `${(n / 1000).toFixed(1)}k` : `${Math.round(n)}`);
export const fmtS = (s: number) => `${s.toFixed(1)}s`;
export const fmtUsd = (n: number) => `$${n.toFixed(n < 0.01 ? 3 : 2)}`;
export const fmtSteps = (n: number) => (Number.isInteger(n) ? `${n}` : n.toFixed(1));
export const fmtX = (n: number) => `${n.toFixed(1)}×`;

export function pagePx(report: Report) {
  return { w: report.images.width ?? 1280, h: report.images.height ?? 2000 };
}
