// Small pieces the loop panels share. One visual rule throughout: a run is a dot.
//   cyan filled = the AI shopper reached the right checkout, solid fg = it failed, hollow ring = planned, not run yet.
// Hollow rings are the plan (pre-registered n), so nothing is drawn as a result before the run exists.
import type { ReactNode } from "react";
import { cx } from "../ui";
import { addedRanges, type Arm, type Check, type Ctx } from "./model";

/** *fluid*: dots shrink (down to 3px) to fit the width they are given, up to *size*. */
export function RunDots({ results, planned, size = 10, gap = 4, cols, label, fluid }: {
  results: boolean[]; planned: number; size?: number; gap?: number; cols?: number; label: string; fluid?: boolean;
}) {
  const n = Math.max(planned, results.length);
  const c = cols ?? n;
  return (
    <span
      role="img"
      aria-label={label}
      className={cx("grid", fluid && "w-full")}
      style={{
        gridTemplateColumns: fluid ? `repeat(${c}, minmax(3px, ${size}px))` : `repeat(${c}, ${size}px)`,
        gap: `${gap}px`,
      }}
    >
      {Array.from({ length: n }, (_, i) => {
        const r = results[i];
        return (
          <span
            key={i}
            className={cx(
              "aspect-square rounded-full",
              r === undefined ? "ring-1 ring-inset ring-line-2" : r ? "dot-land bg-agent" : "dot-land bg-fg",
            )}
            style={fluid ? { width: "100%" } : { width: size, height: size }}
          />
        );
      })}
    </span>
  );
}

/** An arm's runs in the order they landed. */
export const armResults = (a: Arm | undefined): boolean[] => a?.seq ?? [];

export function DotLegend({ className }: { className?: string }) {
  const item = (cls: string, text: string) => (
    <span className="inline-flex items-center gap-2">
      <span aria-hidden="true" className={cx("size-2.5 rounded-full", cls)} />
      {text}
    </span>
  );
  return (
    <p className={cx("flex flex-wrap gap-x-5 gap-y-1 text-cap text-fg-3", className)}>
      {item("bg-agent", "right checkout")}
      {item("bg-fg", "failed")}
      {item("ring-1 ring-inset ring-line-2", "planned, not run yet")}
    </p>
  );
}

export type GlyphStatus = Check["status"] | "pending" | "skipped";

export function StatusGlyph({ status, className }: { status: GlyphStatus; className?: string }) {
  const base = "inline-grid size-[22px] shrink-0 place-items-center rounded-full font-mono text-[12px] font-[700]";
  switch (status) {
    case "pass":
      return <span aria-label="pass" className={cx(base, "bg-agent-soft text-agent", className)}>✓</span>;
    case "fail":
      return <span aria-label="fail" className={cx(base, "bg-fg text-bg", className)}>✕</span>;
    case "warn":
      return <span aria-label="warning" className={cx(base, "ring-1 ring-inset ring-line-2 text-fg-2", className)}>!</span>;
    case "unchecked":
    case "waived":
      return <span aria-label={status} className={cx(base, "bg-human text-bg", className)}>!</span>;
    case "skipped":
      return <span aria-label="not reached" className={cx(base, "text-fg-3", className)}>–</span>;
    case "not_run":
      return <span aria-label="not run" className={cx(base, "ring-1 ring-inset ring-dashed ring-line-2 text-fg-3", className)}>–</span>;
    default:
      return <span aria-label="waiting" className={cx(base, "ring-1 ring-inset ring-line-2", className)} />;
  }
}

/** Text with the given [start, end) ranges marked as added. */
function Marked({ text, ranges }: { text: string; ranges: [number, number][] }) {
  const out: ReactNode[] = [];
  let i = 0;
  ranges.forEach(([a, b], k) => {
    if (a > i) out.push(text.slice(i, a));
    out.push(
      <mark key={k} className="rounded-[3px] bg-agent-soft px-0.5 text-agent">
        {text.slice(a, b)}
      </mark>,
    );
    i = b;
  });
  if (i < text.length) out.push(text.slice(i));
  return <>{out}</>;
}

/** One edit in its page context: the line as it reads now, and after the edit. */
export function EditDiff({ ctx, compact }: { ctx: Ctx; compact?: boolean }) {
  const line = "grid grid-cols-[1.5rem_minmax(0,1fr)] gap-2";
  return (
    <div className={cx("font-mono", compact ? "text-mono" : "text-[14.5px] leading-[24px]")}>
      <p className={line}>
        <span className="text-fg-3" aria-label="before">−</span>
        <span className="text-fg-3">
          {ctx.prefix}
          <span className="text-fg-2 underline decoration-line-2 underline-offset-4">{ctx.find}</span>
          {ctx.suffix}
        </span>
      </p>
      <p className={cx(line, "mt-1")}>
        <span className="text-agent" aria-label="after">+</span>
        <span className="text-fg">
          <span className="text-fg-3">{ctx.prefix}</span>
          <Marked text={ctx.replace} ranges={addedRanges(ctx.find, ctx.replace)} />
          <span className="text-fg-3">{ctx.suffix}</span>
        </span>
      </p>
    </div>
  );
}

export function SectionLabel({ children, className }: { children: ReactNode; className?: string }) {
  return <h3 className={cx("text-cap font-[550] text-fg-2", className)}>{children}</h3>;
}

export function Meter({ value, max, className }: { value: number; max: number; className?: string }) {
  const pct = max > 0 ? Math.min(100, (value / max) * 100) : 0;
  return (
    <span aria-hidden="true" className={cx("block h-1.5 w-full overflow-hidden rounded-full bg-hover", className)}>
      <span className="block h-full rounded-full bg-fg transition-[width] duration-300" style={{ width: `${pct}%` }} />
    </span>
  );
}
