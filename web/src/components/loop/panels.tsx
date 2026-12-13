// One panel per stage of the loop, in its real order: screen -> fix -> checks -> confirm -> ship.
// Every number is the loop's (copied from its events); a rejected fix is drawn exactly as large as an accepted one.
import type { ReactNode } from "react";
import { cx } from "../ui";
import { armResults, DotLegend, EditDiff, RunDots, SectionLabel, StatusGlyph, type GlyphStatus } from "./bits";
import {
  addedRanges, fmtP, fmtPct, OUTCOME_LABEL, reasonWords, STATE_LABEL, STOP_LABEL, type Attempt, type Check, type Ctx, type View,
} from "./model";

const GATE_ORDER = ["fixpass", "shape", "g1", "size", "g4", "markup", "agent_words", "visible", "facts", "style"];
const LATE_GATES = ["overlap", "critic", "human"];
export const GATE_SHORT: Record<string, string> = {
  writer: "fix writer", fixpass: "fix pass checks", shape: "malformed", g1: "G1 stripped text", size: "too long",
  g4: "protected zone", markup: "markup", agent_words: "agent words", visible: "not visible", facts: "new fact",
  style: "style only", guardrails: "guardrails", overlap: "overlap", critic: "critic veto", human: "human check",
};

/** "designforge-pro/feature_period-commercial-use-license-12mo" -> "feature_pe…license-12mo". */
export function shortTask(id: string, max = 24): string {
  const t = id.includes("/") ? id.slice(id.indexOf("/") + 1) : id;
  return t.length <= max ? t : `${t.slice(0, 10)}…${t.slice(-(max - 11))}`;
}

const fixpassOf = (v: View) => v.start?.source === "fixpass";

/** A seeded copy (loop/seeded): the screen ran on copy A with planted problems, never on the live page. */
export const isSeeded = (v: View) => !!(v.start as { seeded?: unknown } | undefined)?.seeded;

export function runsWhere(v: View, page: "live page" | "copies of the page"): string {
  const where = page === "live page" && isSeeded(v) ? "seeded copy A (planted problems)" : page;
  return `AI-shopper benchmark runs on the ${where}${v.simulated ? " (simulated)" : ""}`;
}

function PanelHead({ title, children, right }: { title: ReactNode; children?: ReactNode; right?: ReactNode }) {
  return (
    <header className="flex items-end justify-between gap-x-8">
      <div className="min-w-0">
        <h2 className="text-[30px] leading-[1.05] font-[600] tracking-[-0.035em] text-fg">{title}</h2>
        {children && <p className="mt-2 max-w-[78ch] text-ui text-fg-2">{children}</p>}
      </div>
      {right}
    </header>
  );
}

/* ---------- 1. Screen ---------- */

function Interval({ ci, point, threshold = 0.1 }: { ci: number[] | null; point: number | null; threshold?: number }) {
  return (
    <span aria-hidden="true" className="relative block h-5 w-full">
      <span className="absolute top-1/2 h-px w-full bg-line-2" />
      <span className="absolute top-0 h-5 border-l border-dashed border-fg-3" style={{ left: `${threshold * 100}%` }} />
      {ci && (
        <span className="absolute top-1/2 h-1.5 -translate-y-1/2 rounded-full bg-fg-3"
          style={{ left: `${ci[0] * 100}%`, width: `${Math.max(0.5, (ci[1] - ci[0]) * 100)}%` }} />
      )}
      {point != null && (
        <span className="absolute top-1/2 size-3 -translate-x-1/2 -translate-y-1/2 rounded-full bg-fg ring-2 ring-bg"
          style={{ left: `${point * 100}%` }} />
      )}
    </span>
  );
}

export function ScreenPanel({ v }: { v: View }) {
  const planned = v.screen.runsPerTask;
  const ids = v.tasks.length ? v.tasks.map((t) => t.task_id) : Object.keys(v.screen.runs);
  return (
    <section aria-label="Screen" className="flex min-h-0 flex-col gap-6">
      <PanelHead title="Screen: which tasks do AI shoppers fail?" right={<DotLegend />}>
        {planned ? `${planned} ${runsWhere(v, "live page")} per task.` : "Waiting for the screen to start."} A
        task is kept for a fix when at least 10% of its runs fail. The screen only picks candidates; it never
        accepts a fix.
      </PanelHead>
      <div className="min-h-0 overflow-auto">
        <div className={cx("grid grid-cols-[minmax(6rem,12.5rem)_auto_minmax(5rem,6.5rem)_minmax(6rem,1fr)_5.5rem] items-center gap-x-5", ids.length > 4 ? "gap-y-2.5" : "gap-y-5")}>
          <span className="text-cap text-fg-3">task</span>
          <span className="text-cap text-fg-3">runs</span>
          <span className="text-cap text-fg-3">failure rate</span>
          <span className="truncate text-cap text-fg-3">95% interval</span>
          <span />
          {ids.map((tid) => {
            const runs = v.screen.runs[tid] ?? [];
            const s = v.screen.summary[tid];
            const fam = v.tasks.find((t) => t.task_id === tid)?.fact_family;
            const fails = runs.filter((x) => !x).length;
            return (
              <Row key={tid}>
                <span className="min-w-0">
                  <span className="block truncate font-mono text-mono text-fg" title={tid}>{shortTask(tid, 18)}</span>
                  {fam && <span className="block text-cap text-fg-3">{fam}</span>}
                </span>
                <RunDots results={runs} planned={planned} size={ids.length > 4 ? 10 : 11} gap={3} cols={Math.min(planned || 20, 20)}
                  label={`${tid}: ${fails} of ${runs.length} runs failed so far`} />
                <span className="tnum">
                  {s ? (
                    <>
                      <span className={cx("block font-[600] text-fg", ids.length > 4 ? "text-[20px] leading-6" : "text-h3")}>{fmtPct(s.failure_rate)}</span>
                      <span className="block font-mono text-[12px] text-fg-3">{s.failures}/{s.runs} failed</span>
                    </>
                  ) : (
                    <span className="font-mono text-mono text-fg-3">{runs.length ? `${fails}/${runs.length}` : "–"}</span>
                  )}
                </span>
                <span className="min-w-0">
                  {s && <Interval ci={s.ci95} point={s.failure_rate} />}
                  {s?.ci95 && (
                    <span className="mt-1 block font-mono text-[12px] text-fg-3">
                      {fmtPct(s.ci95[0])} to {fmtPct(s.ci95[1])}
                    </span>
                  )}
                </span>
                <span>
                  {s && (
                    <span className={cx("inline-flex h-7 items-center rounded-full px-3 text-cap font-[550]",
                      s.kept ? "bg-fg text-bg" : "text-fg-3 ring-1 ring-line-2")}>
                      {s.kept ? "kept" : "passing"}
                    </span>
                  )}
                </span>
              </Row>
            );
          })}
        </div>
        {v.screen.done && (
          <p className={cx("line-in text-ui text-fg-2", ids.length > 4 ? "mt-4" : "mt-7")}>
            {v.screen.kept.length
              ? <>Kept <span className="text-fg">{v.screen.kept.length}</span> of {ids.length} tasks. {fixpassOf(v) ? "Each got one fix and one confirm." : "Each gets one fix per round, and at most one confirm."}</>
              : "Nothing failed often enough to keep. The loop stops here."}
          </p>
        )}
      </div>
    </section>
  );
}

const Row = ({ children }: { children: ReactNode }) => <div className="contents">{children}</div>;

/* ---------- 2. Fix ---------- */

export function FixPanel({ a }: { a: Attempt }) {
  const fx = a.fix;
  const where = fx?.where;
  const bbox = where?.bbox ?? fx?.bbox ?? null;
  return (
    <section aria-label="Fix" className="flex min-h-0 flex-col gap-6">
      <PanelHead title={<>Fix for <span className="font-mono text-[0.8em] tracking-[-0.02em]" title={a.task_id}>{shortTask(a.task_id, 30)}</span></>}>
        Round {a.round}. The fix writer sees how the runs failed, never the task prompt. It may only add or
        reword visible text, so the same edit helps a person reading the page.
      </PanelHead>
      {!fx ? (
        <p className="font-mono text-mono text-fg-3">writing a fix…<span className="caret" /></p>
      ) : (
        <div className={cx("grid min-h-0 gap-6 overflow-auto", where?.asset && bbox && "xl:grid-cols-[minmax(0,1fr)_minmax(0,24rem)]")}>
          <div className={cx("min-w-0", fx.patch.length > 1 ? "space-y-4" : "space-y-7")}>
            <div>
              <SectionLabel>How the runs failed (the failure class)</SectionLabel>
              <p className={cx("mt-2 font-[550] text-fg", (fx.failure_class ?? "").length > 90 ? "text-[19px] leading-[26px]" : "text-h3")}>“{fx.failure_class ?? "not given"}”</p>
            </div>
            <div>
              <SectionLabel>{fx.context?.some((c) => c.located) ? "The edit, where it sits in the page text" : "The edit (find, then replace)"}</SectionLabel>
              <div className={cx("mt-2 rounded-[10px] bg-raise ring-1 ring-line", fx.patch.length > 2 ? "space-y-2 px-5 py-3" : "space-y-4 p-5")}>
                {(fx.context?.length ? fx.context : fx.patch.map((e) => ({ prefix: "", find: e.find, replace: e.replace, suffix: "", located: false })))
                  .map((c, i) => <EditDiff key={i} ctx={c} compact={fx.patch.length > 2} />)}
              </div>
            </div>
            <div>
              <SectionLabel>Same-size control, tested alongside as a placebo{fx.patch.length > 1 ? ": what it adds at the same spots" : ""}</SectionLabel>
              {fx.patch.length > 1 ? (
                <ul className="mt-2 flex flex-wrap gap-2">
                  {fx.control.map((e, i) => (
                    <li key={i} className="rounded-[6px] px-2 py-0.5 font-mono text-[12.5px] text-fg-2 ring-1 ring-line-2">
                      + {addedRanges(e.find, e.replace).map(([s, t]) => e.replace.slice(s, t)).join(" ").trim()}
                    </li>
                  ))}
                </ul>
              ) : (
                <div className="mt-3 space-y-2 px-5">
                  {(fx.control_context?.length ? fx.control_context : fx.control.map((e) => ({ prefix: "", find: e.find, replace: e.replace, suffix: "", located: false })))
                    .map((c, i) => <EditDiff key={i} ctx={c} compact />)}
                </div>
              )}
            </div>
          </div>
          {where?.asset && bbox && <PageBox asset={where.asset} bbox={bbox} width={where.page_width ?? 1280} />}
        </div>
      )}
    </section>
  );
}

function PageBox({ asset, bbox, width }: { asset: string; bbox: number[]; width: number }) {
  const [x, y, w, h] = bbox;
  const pad = 160;
  const top = Math.max(0, y - pad);
  const viewH = h + 2 * pad;
  return (
    <figure className="min-w-0">
      <SectionLabel>Where it is on the page</SectionLabel>
      <div className="relative mt-3 overflow-hidden rounded-[10px] ring-1 ring-line" style={{ aspectRatio: `${width} / ${viewH}` }}>
        <img src={`${import.meta.env.BASE_URL}data/loop/${asset}`} alt="The store page around the edited text"
          className="absolute left-0 w-full" style={{ top: `${(-top / viewH) * 100}%` }} />
        <span className="absolute rounded-[4px] ring-2 ring-agent"
          style={{ left: `${(x / width) * 100}%`, top: `${((y - top) / viewH) * 100}%`, width: `${(w / width) * 100}%`, height: `${(h / viewH) * 100}%` }} />
      </div>
    </figure>
  );
}

/* ---------- 3. Checks ---------- */

function gateStatus(a: Attempt, gate: string): GlyphStatus {
  if (a.checks.some((x) => x.gate === "loop_only")) return a.end ? "not_run" : "pending";
  const c = a.checks.find((x) => x.gate === gate);
  if (c) return c.status;
  return a.end ? "skipped" : "pending";
}

function GateRow({ c, gate, a, wide }: { c?: Check; gate: string; a: Attempt; wide?: boolean }) {
  const status = c ? c.status : gateStatus(a, gate);
  const label = c?.label ?? GATE_LABELS[gate] ?? gate;
  return (
    <li className={cx("grid grid-cols-[1.5rem_minmax(0,1fr)] items-start gap-x-3", c && "line-in", wide ? "py-1.5" : "py-[2px]")}>
      <StatusGlyph status={status} />
      <div className="min-w-0">
        <p className="flex items-baseline justify-between gap-x-3">
          <span className={cx("truncate text-ui", status === "pending" || status === "skipped" || status === "not_run" ? "text-fg-3" : "text-fg")}>{label}</span>
          {status === "skipped" && <span className="shrink-0 text-cap text-fg-3">not reached</span>}
          {status === "not_run" && <span className="shrink-0 text-cap text-fg-3">not run</span>}
        </p>
        {c && c.status !== "pass" && c.status !== "not_run" && c.detail && gate !== "critic" && (
          <p className="truncate text-cap text-fg-2" title={c.detail}>{tidy(c.detail)}</p>
        )}
      </div>
    </li>
  );
}

/** "fix: edit 0: adds words addressed to agents/AI/bots (\bai\b); fix: ..." -> short, deduplicated phrases. */
export function tidy(detail: string): string {
  const parts = detail.split("; ").map((p) =>
    p.replace(/\s*\(\\b[^)]*\)/g, "").replace(/\bedit \d+: /, "").trim());
  return [...new Set(parts)].join("; ");
}

const GATE_LABELS: Record<string, string> = {
  fixpass: "Fix pass's own checks", loop_only: "G1, G4, G5 (loop-only gates)", shape: "Well-formed edit", g1: "G1 content preserved",
  size: "Size cap: 12 words, 100 characters", g4: "G4 protected zones (prices, legal, checkout)",
  markup: "No markup or odd characters", agent_words: "No words addressed to AI shoppers", visible: "Visible to people",
  facts: "No new facts", style: "G5 not style-only", overlap: "No overlap with an accepted fix", critic: "Critic (G6)",
  human: "Human guardrail (real models only)",
};

/** The edit with only a few words of page text on each side. */
function trimCtx(c0: Ctx, trim = 18): Ctx {
  return {
    ...c0,
    prefix: c0.prefix.length > trim ? `…${c0.prefix.slice(-trim)}` : c0.prefix,
    suffix: c0.suffix.length > trim ? `${c0.suffix.slice(0, trim)}…` : c0.suffix,
  };
}

function FixLine({ a }: { a: Attempt }) {
  const c0 = a.fix?.context?.[0];
  if (!c0) return null;
  const c = trimCtx(c0);
  return <div className="rounded-[10px] bg-raise px-4 py-2.5 ring-1 ring-line"><EditDiff ctx={c} compact /></div>;
}

export function ChecksPanel({ a }: { a: Attempt }) {
  const code = a.checks.filter((c) => !LATE_GATES.includes(c.gate));
  const codeKeys = new Set(code.map((c) => c.gate));
  const fromFixpass = a.checks.some((c) => c.gate === "loop_only") || a.checks.some((c) => (c as Check & { source?: string }).source);
  const pendingCode = fromFixpass ? [] : GATE_ORDER.filter((g) => !codeKeys.has(g) && !(g === "fixpass" && codeKeys.has("writer")));
  const late = (g: string) => a.checks.find((c) => c.gate === g);
  const critic = late("critic");
  const human = late("human");
  const rejected = a.end && a.end.outcome !== "accepted" && !a.decision;
  return (
    <section aria-label="Checks" className="flex min-h-0 flex-col gap-4">
      <PanelHead title={<>Checks for <span className="font-mono text-[0.8em] tracking-[-0.02em]" title={a.task_id}>{shortTask(a.task_id, 30)}</span></>}>
        {fromFixpass ? "The fix pass's code checks, on the fix and on the control, before any confirm run." : "Every gate must pass before any confirm run is spent."}
      </PanelHead>
      <FixLine a={a} />
      <div className="grid min-h-0 gap-x-10 gap-y-4 overflow-auto lg:grid-cols-2">
        <div className="min-w-0">
          <SectionLabel>Code guardrails, on the fix and on the control</SectionLabel>
          <ol className="mt-1.5">
            {code.map((c, i) => <GateRow key={`${c.gate}-${i}`} c={c} gate={c.gate} a={a} />)}
            {pendingCode.map((g) => <GateRow key={g} gate={g} a={a} />)}
          </ol>
        </div>
        <div className="min-w-0 space-y-3">
          <SectionLabel>Overlap, critic, people</SectionLabel>
          <ol>
            <GateRow c={late("overlap")} gate="overlap" a={a} wide />
            <GateRow c={critic} gate="critic" a={a} wide />
          </ol>
          {critic && critic.status !== "not_run" && (
            <p className="line-in -mt-1 pl-9 text-ui text-fg-2">
              <span className="text-fg">“{critic.detail}”</span>
              {critic.model && <span className="font-mono text-[12px] text-fg-3"> {critic.model}{critic.quality != null ? `, quality ${critic.quality}/10` : ""}</span>}
            </p>
          )}
          <ol><GateRow c={human} gate="human" a={a} wide /></ol>
          {human && (human.status === "unchecked" || human.status === "waived") && (
            <div role="alert" className="line-in ml-9 rounded-[10px] bg-human-soft px-4 py-3 text-ui text-human">
              <p className="font-[650]">
                {human.status === "waived" ? "Human check waived" : "Human check unchecked: fix blocked"}
              </p>
              <p className="mt-0.5 text-cap">
                No real-model scan confirmed that predicted attention on the key information and the buy button did
                not drop.{human.status === "waived" ? " This fix can be accepted without it, and is marked so." : ""}
              </p>
            </div>
          )}
          {human?.status === "not_run" && (
            <div role="note" className="line-in ml-9 rounded-[10px] bg-human-soft px-4 py-3 text-ui text-human">
              <p className="font-[650]">Human guardrail not run</p>
              <p className="mt-0.5 text-cap">
                The fix pass has no human-attention step. This fix was judged on AI-shopper runs only; no scan checked
                that predicted attention on the key information and the buy button did not drop.
              </p>
            </div>
          )}
          {human?.status === "pass" && (
            <p className="line-in pl-9 text-cap text-fg-3">
              Real models only (predicted gaze; TRIBE when real). Synthetic data never counts.
            </p>
          )}
          {rejected && (
            <p className="line-in mt-4 border-t border-line pt-4 text-ui text-fg">
              <span className="font-[650]">Rejected before confirm.</span>{" "}
              <span className="text-fg-2">No runs spent. {a.end?.state === "open" ? "The task stays open for the next round." : ""}</span>
            </p>
          )}
        </div>
      </div>
    </section>
  );
}

/* ---------- 4. Confirm ---------- */

const ARM_TEXT: Record<string, string> = {
  original: "the page as it is",
  fix: "with the edit",
  control: "same-size edit, no fix",
};

function Lane({ name, arm, planned, cols, big }: { name: string; arm?: { ok: number; fail: number; seq: boolean[] }; planned: number; cols: number; big?: boolean }) {
  const res = armResults(arm);
  const done = res.length;
  const fails = res.filter((x) => !x).length;
  return (
    <div className={cx("grid items-center gap-x-4", big ? "grid-cols-[5rem_minmax(0,1fr)_8.5rem]" : "grid-cols-[3.4rem_minmax(0,1fr)_2.6rem] gap-x-2")}>
      <span className={cx("min-w-0 text-fg", big ? "text-ui font-[600]" : "text-[12px] text-fg-2")} title={ARM_TEXT[name.toLowerCase()]}>
        {name}
      </span>
      <RunDots results={res} planned={planned} size={big ? 12 : 8} gap={big ? 3 : 2} cols={cols} fluid
        label={`${name}: ${fails} of ${done} runs failed, ${planned} planned`} />
      <span className="tnum text-right">
        {big ? (
          <span className="flex items-baseline justify-end gap-2.5">
            <span className="font-mono text-[12px] text-fg-3">{fails}/{done}</span>
            <span className="w-[3.2ch] text-h3 font-[600] text-fg">{done ? fmtPct(fails / done) : "–"}</span>
          </span>
        ) : (
          <span className="font-mono text-[12px] text-fg-2" title={`${fails} of ${done} failed, ${planned} planned`}>{fails}/{done}</span>
        )}
      </span>
    </div>
  );
}

function DecisionRow({ status, label, value }: { status: GlyphStatus; label: string; value?: ReactNode }) {
  return (
    <li className="grid grid-cols-[1.5rem_minmax(0,1fr)] items-center gap-x-3 py-[2px]">
      <StatusGlyph status={status} />
      <p className="flex items-baseline justify-between gap-x-3">
        <span className={cx("truncate text-ui", status === "pending" ? "text-fg-3" : "text-fg")}>{label}</span>
        {value && <span className="tnum shrink-0 font-mono text-[12px] text-fg-2">{value}</span>}
      </p>
    </li>
  );
}

const utcTime = (iso?: string) => {
  if (!iso) return "–";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : `${d.toISOString().slice(0, 10)} ${d.toISOString().slice(11, 19)} UTC`;
};

export function Verdict({ accepted, small }: { accepted: boolean; small?: boolean }) {
  return (
    <span className={cx("line-in inline-flex items-center rounded-full font-[700] tracking-[-0.02em]",
      small ? "h-8 px-4 text-[15px]" : "h-14 px-7 text-[28px]", accepted ? "bg-agent text-bg" : "bg-fg text-bg")}>
      {accepted ? "ACCEPT" : "REJECT"}
    </span>
  );
}

export function ConfirmPanel({ a, v }: { a: Attempt; v: View }) {
  const pre = a.prereg;
  const plan = a.plan;
  const n = plan?.n_per_arm ?? pre?.n_per_arm ?? 45;
  const cols = n > 50 ? 50 : n;
  const nReg = plan?.n_regression_per_arm ?? 10;
  const nM2 = plan?.n_model2_per_arm ?? 30;
  const others: string[] = plan?.other_task_ids ?? pre?.other_task_ids ?? [];
  const d = a.decision;
  const c = d?.counts ?? {};
  const st = (k: string): GlyphStatus => (d ? (d.checks?.[k] ? "pass" : "fail") : "pending");
  const regs: { task_id: string; p: number | null; regression: boolean }[] = c.regression ?? [];
  const worst = regs.reduce<number | null>((m, r) => (r.p != null && (m == null || r.p < m) ? r.p : m), null);
  const live = c.live as number[] | undefined;
  const m2 = c.second_model;
  const alphas = d?.alphas ?? pre?.alphas ?? { fix: 0.01, control: 0.05, regression: 0.1, parity: 0.05 };
  return (
    <section aria-label="Confirm" className="flex min-h-0 flex-col gap-4">
      <PanelHead
        title={<>Confirm for <span className="font-mono text-[0.8em] tracking-[-0.02em]" title={a.task_id}>{shortTask(a.task_id, 30)}</span></>}
        right={d ? (
          <div className="flex max-w-[17rem] shrink-0 flex-col items-end gap-1.5 text-right">
            <Verdict accepted={!!d.accepted} />
            <p className="line-in text-[12.5px] leading-[17px] text-fg-2">
              {d.accepted ? "Every check passed: the fix is accepted." : `Rejected: ${(d.reasons as string[]).map(reasonWords).join("; ")}.`}
            </p>
          </div>
        ) : undefined}
      >
        {n} {runsWhere(v, "copies of the page")} per arm: the original, the fix, and a same-size control edit, interleaved.
      </PanelHead>
      {pre ? (
        <p className="line-in flex flex-wrap gap-x-4 gap-y-1 font-mono text-[12.5px] text-fg-2">
          <span><span className="text-fg">pre-registered</span> {utcTime(pre.created_at)}</span>
          {pre.commit && <span>commit <span className="text-fg">{String(pre.commit).slice(0, 7)}</span></span>}
          <span>hash <span className="text-fg">{String(pre.sha256 ?? "").slice(0, pre.commit ? 8 : 12)}</span></span>
          {pre.before_first_run === false
            ? <span className="font-[650] text-human">NOT before the first confirm run</span>
            : <span>before any confirm run</span>}
        </p>
      ) : (
        <p className="font-mono text-mono text-fg-3">writing the pre-registration…</p>
      )}
      <div className="space-y-1.5">
        <Lane name="Original" arm={a.main.original} planned={n} cols={cols} big />
        <Lane name="Fix" arm={a.main.fix} planned={n} cols={cols} big />
        <Lane name="Control" arm={a.main.control} planned={n} cols={cols} big />
      </div>
      <div className="grid min-h-0 gap-x-10 gap-y-4 overflow-auto border-t border-line pt-3 lg:grid-cols-[minmax(0,0.9fr)_minmax(0,1.1fr)]">
        <div className="min-w-0 space-y-3">
          <div>
            <SectionLabel>Other tasks, {nReg} per arm, original above fix</SectionLabel>
            <div className="mt-1 grid grid-cols-[minmax(0,1fr)_auto_auto] items-center gap-x-3 gap-y-1">
              {others.length ? others.map((t) => {
                const o = armResults(a.regression[t]?.original);
                const f = armResults(a.regression[t]?.fix);
                const k = (r: boolean[]) => r.filter((x) => !x).length;
                return (
                  <div key={t} className="contents">
                    <p className="truncate font-mono text-[12px] leading-4 text-fg-3" title={t}>{shortTask(t, 24)}</p>
                    <span className="grid gap-[2px]">
                      <RunDots results={o} planned={nReg} size={6} gap={2} cols={nReg} label={`${t}, original: ${k(o)} of ${o.length} failed`} />
                      <RunDots results={f} planned={nReg} size={6} gap={2} cols={nReg} label={`${t}, fix: ${k(f)} of ${f.length} failed`} />
                    </span>
                    <span className="tnum text-right font-mono text-[11.5px] leading-4 text-fg-2" title={`original ${k(o)}/${o.length} failed, fix ${k(f)}/${f.length} failed`}>{k(o)} → {k(f)}</span>
                  </div>
                );
              }) : <p className="text-cap text-fg-3">no other tasks</p>}
            </div>
          </div>
          <div>
            <SectionLabel>Second model{a.model2Name ? ` (${a.model2Name})` : ""}, {nM2} runs per arm</SectionLabel>
            <div className="mt-1">
              <Lane name="original" arm={a.model2.original} planned={nM2} cols={nM2} />
              <Lane name="fix" arm={a.model2.fix} planned={nM2} cols={nM2} />
            </div>
          </div>
        </div>
        <div className="min-w-0">
          <SectionLabel>The accept rule</SectionLabel>
          <ol className="mt-1">
            <DecisionRow status={d ? (d.checks?.preregistered && d.checks?.runs_as_planned && d.checks?.planned_n !== false ? "pass" : "fail") : "pending"}
              label="Ran as pre-registered" value={d ? `${a.runsSeen} runs` : undefined} />
            <DecisionRow status={st("fix_beats_original")} label="Fix beats original"
              value={d ? `Fisher p ${fmtP(c.p_fix)}, needs < ${alphas.fix}` : undefined} />
            <DecisionRow status={st("control_not_significant")} label="Control does not"
              value={d ? `p ${fmtP(c.p_control)}, needs ≥ ${alphas.control}` : undefined} />
            <DecisionRow status={st("no_regression")} label="No regression"
              value={d ? (regs.length ? `lowest p ${fmtP(worst)}` : "none to test") : undefined} />
            <DecisionRow status={st("second_model_agrees")} label="Second model agrees"
              value={d && m2 ? `fix ${m2.fix?.[0]}/${m2.fix?.[1]}, orig. ${m2.original?.[0]}/${m2.original?.[1]}` : undefined} />
            <DecisionRow status={st("parity_ok")} label={d?.reported?.includes("parity_ok") ? "Copy matches live (reported)" : "Copy matches live"}
              value={d && live ? `${c.original?.[0]}/${c.original?.[1]} vs live ${live[0]}/${live[1]}` : undefined} />
          </ol>
        </div>
      </div>
    </section>
  );
}

/* ---------- 5. Ship ---------- */

export function ShipPanel({ v }: { v: View }) {
  return (
    <section aria-label="Ship" className="flex min-h-0 flex-col gap-6">
      <PanelHead title="Ship: put the confirmed fix on the store">
        Only with --ship, only on our own Whop store, and only fixes that passed the confirm. Then the same AI-shopper
        task is run again on the live page.{v.simulated ? " Dry run: nothing was changed on Whop." : ""}
      </PanelHead>
      {!v.ship.length && <p className="text-ui text-fg-3">Not shipped in this run.</p>}
      <ul className="space-y-6">
        {v.ship.map((s, i) => {
          const r = s.result ?? {};
          const lr = r.live_rerun?.task as number[] | undefined;
          return (
            <li key={i} className="line-in grid gap-x-10 gap-y-3 lg:grid-cols-3">
              <div>
                <SectionLabel>What changed on Whop</SectionLabel>
                <p className="mt-2 font-mono text-mono text-fg">{s.task_id}</p>
                <ul className="mt-1 text-ui text-fg-2">
                  {(r.whop_changes ?? []).map((w: string, k: number) => <li key={k}>{w}</li>)}
                  {!s.result && !s.error && <li className="text-fg-3">shipping…</li>}
                  {s.error && <li className="text-fg">Failed: {s.error}</li>}
                </ul>
              </div>
              <div>
                <SectionLabel>Whop experiment</SectionLabel>
                <p className="mt-2 font-mono text-mono text-fg">{r.experiment_id ?? "–"}</p>
                <p className="text-ui text-fg-2">{r.experiment_kind ?? ""}</p>
              </div>
              <div>
                <SectionLabel>Live rerun after shipping</SectionLabel>
                {lr ? (
                  <p className="mt-2">
                    <span className="tnum text-h3 font-[600] text-fg">{lr[0]}/{lr[1]}</span>
                    <span className="ml-2 text-ui text-fg-2">runs failed on the live page</span>
                  </p>
                ) : <p className="mt-2 text-ui text-fg-3">–</p>}
              </div>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

/* ---------- end ---------- */

export function DonePanel({ v }: { v: View }) {
  const stop = v.stop ?? {};
  const ids = Object.keys(v.states);
  const waived: string[] = stop.human_check_waived ?? [];
  return (
    <section aria-label="Result" className="flex min-h-0 flex-col gap-6">
      {fixpassOf(v) ? (
        <PanelHead title="End of the recorded runs">
          The fix pass wrote one fix per kept task and ran one pre-registered confirm on each. Ship was not run.
        </PanelHead>
      ) : (
        <PanelHead title={`Stopped: ${STOP_LABEL[stop.stop_reason] ?? stop.stop_reason ?? "–"}`}>
          No target score. The loop stops when every failing task has a confirmed fix, nothing is left open, or the
          rounds or budget run out.{stop.stop_detail ? ` ${stop.stop_detail}` : ""}
        </PanelHead>
      )}
      {waived.length > 0 && (
        <p role="alert" className="rounded-[10px] bg-human-soft px-4 py-3 text-ui font-[600] text-human">
          Human check waived for {waived.join(", ")}.
        </p>
      )}
      <ul className="grid gap-x-10 gap-y-6 lg:grid-cols-2">
        {ids.map((tid) => {
          const last = [...v.attempts].reverse().find((x) => x.task_id === tid);
          const ok = v.states[tid] === "confirmed";
          const s = v.screen.summary[tid];
          return (
            <li key={tid} className="min-w-0">
              <p className="flex items-baseline justify-between gap-4">
                <span className="truncate font-mono text-mono text-fg" title={tid}>{shortTask(tid, 30)}</span>
                <span className={cx("inline-flex h-7 items-center rounded-full px-3 text-cap font-[600]", ok ? "bg-agent text-bg" : "bg-fg text-bg")}>
                  {STATE_LABEL[v.states[tid]] ?? v.states[tid]}
                </span>
              </p>
              <p className="mt-1 text-cap text-fg-3">
                screen {s ? `${s.failures}/${s.runs} failed` : "–"}
                {last?.decision?.counts && `; confirm: original ${last.decision.counts.original?.[0]}/${last.decision.counts.original?.[1]}, fix ${last.decision.counts.fix?.[0]}/${last.decision.counts.fix?.[1]}, control ${last.decision.counts.control?.[0]}/${last.decision.counts.control?.[1]} failed`}
              </p>
              {last?.fix?.context?.[0] && <div className="mt-3"><EditDiff ctx={trimCtx(last.fix.context[0], 24)} compact /></div>}
              {last?.end && <p className="mt-2 text-cap text-fg-2">last attempt: {OUTCOME_LABEL[last.end.outcome] ?? last.end.outcome}</p>}
            </li>
          );
        })}
      </ul>
    </section>
  );
}

