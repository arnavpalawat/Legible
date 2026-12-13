// The right rail: every kept task across rounds (the trajectory), and what the run has used so far.
import { cx } from "../ui";
import { Meter, SectionLabel } from "./bits";
import { STATE_LABEL, type Attempt, type View } from "./model";
import { GATE_SHORT, shortTask } from "./panels";

function firstFailure(a: Attempt): string | null {
  const c = a.checks.find((x) => x.status === "fail" || x.status === "unchecked");
  return c ? GATE_SHORT[c.gate] ?? c.gate : null;
}

function Cell({ a, current }: { a?: Attempt; current: boolean }) {
  if (!a) return <span aria-label="no attempt" className="h-9 rounded-[6px] ring-1 ring-inset ring-line" />;
  const out = a.end?.outcome;
  const label = !a.end
    ? "in progress"
    : out === "accepted"
      ? "accepted"
      : out === "not_confirmed"
        ? "confirm said no"
        : out === "unconfirmed"
          ? "not tested"
          : out === "accepted_guardrails_overridden"
            ? "failed guardrails"
        : firstFailure(a) ?? out ?? "";
  return (
    <span
      title={label}
      className={cx(
        "relative grid h-9 place-items-center rounded-[6px] px-1 text-center text-[11.5px] leading-[13px] font-[600]",
        !a.end && "text-fg ring-2 ring-inset ring-agent",
        out === "accepted" && "bg-agent text-bg",
        out === "not_confirmed" && "bg-fg text-bg",
        a.end && out !== "accepted" && out !== "not_confirmed" && "text-fg-2 ring-1 ring-inset ring-line-2",
        current && a.end && "outline-2 outline-offset-2 outline-fg",
      )}
    >
      <span className="line-clamp-2">{label}</span>
    </span>
  );
}

export function Trajectory({ v, current }: { v: View; current: Attempt | null }) {
  const kept = v.screen.kept.length ? v.screen.kept : Object.keys(v.states);
  const rounds = Math.max(v.start?.max_rounds ?? 3, ...v.attempts.map((a) => a.round));
  return (
    <section aria-label="Rounds">
      <SectionLabel>Tasks across rounds</SectionLabel>
      {!kept.length ? (
        <p className="mt-2 text-cap text-fg-3">Kept tasks appear here after the screen.</p>
      ) : (
        <div className="mt-3 grid gap-x-1.5 gap-y-1.5" style={{ gridTemplateColumns: `minmax(0,1fr) repeat(${rounds}, minmax(3.6rem, 4.6rem))` }}>
          <span />
          {Array.from({ length: rounds }, (_, i) => (
            <span key={i} className={cx("text-center font-mono text-[12px]", v.round === i + 1 ? "text-fg" : "text-fg-3")}>
              round {i + 1}
            </span>
          ))}
          {kept.map((tid) => (
            <div key={tid} className="contents">
              <span className="min-w-0 self-center">
                <span className="block truncate font-mono text-[12.5px] text-fg" title={tid}>{shortTask(tid)}</span>
                <span className={cx("block text-[12px]", v.states[tid] === "confirmed" ? "text-agent" : "text-fg-3")}>
                  {STATE_LABEL[v.states[tid]] ?? v.states[tid] ?? ""}
                  
                </span>
              </span>
              {Array.from({ length: rounds }, (_, r) => {
                const a = v.attempts.find((x) => x.task_id === tid && x.round === r + 1);
                return <Cell key={r} a={a} current={a === current} />;
              })}
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

export function Usage({ v, liveRuns }: { v: View; liveRuns: number }) {
  const b = v.budget;
  const used = b?.used ?? {};
  const limits = b?.limits ?? {};
  const usd = b?.modal_usd_estimate;
  const runs = Math.max(used.agent_runs ?? 0, liveRuns);
  return (
    <section aria-label="Usage">
      <SectionLabel>Usage so far</SectionLabel>
      <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-3">
        <div>
          <dt className="text-[12px] text-fg-3">AI-shopper runs</dt>
          <dd className="tnum text-h3 font-[600] text-fg">{runs}</dd>
        </div>
        <div>
          <dt className="text-[12px] text-fg-3">fix writer + critic calls</dt>
          <dd className="tnum text-h3 font-[600] text-fg">{(used.writer_calls ?? 0) + (used.critic_calls ?? 0)}</dd>
        </div>
      </dl>
      <p className="mt-1 text-[12px] text-fg-3">claude -p usage, counted in runs and calls, not dollars{limits.agent_runs ? `; cap ${limits.agent_runs} runs` : ""}.</p>
      {usd == null ? (
        <p className="mt-4 text-[12px] text-fg-3">Modal dollars: not tracked in this record.</p>
      ) : (
        <div className="mt-4">
          <p className="flex items-baseline justify-between gap-3">
            <span className="text-[12px] text-fg-3">Modal estimate ({used.scans ?? 0} human scans)</span>
            <span className="tnum font-mono text-mono text-fg">${usd.toFixed(2)}<span className="text-fg-3"> of ${Number(limits.usd ?? 0).toFixed(2)}</span></span>
          </p>
          <Meter value={usd} max={Number(limits.usd ?? 0)} className="mt-2" />
        </div>
      )}
    </section>
  );
}
