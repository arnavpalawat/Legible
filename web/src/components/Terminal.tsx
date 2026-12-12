// A run, replayed as a terminal: one line per step the agent took, typed out at one beat per step.
// The beat is a replay speed, not a timing claim; the real seconds are printed on the last line.
import { useEffect, useRef, useState, type ReactNode } from "react";
import { fmtK, fmtS, stepLine } from "../lib";
import type { Run } from "../types";
import { cx, useReducedMotion } from "./ui";

export function useReplay(count: number, play: boolean, beat = 520, delay = 300, key: unknown = 0) {
  const reduced = useReducedMotion();
  const [shown, setShown] = useState(play && !reduced ? 0 : count);
  const seen = useRef(false);
  useEffect(() => {
    if (!play || reduced) {
      setShown(count);
      return;
    }
    // Start when scrolled into view is handled by the caller; here, just tick.
    setShown(0);
    let i = 0;
    let t = window.setTimeout(function next() {
      i += 1;
      setShown(i);
      if (i < count) t = window.setTimeout(next, beat);
    }, delay);
    seen.current = true;
    return () => window.clearTimeout(t);
  }, [count, play, reduced, beat, delay, key]);
  return shown;
}

/** Fires once the element is mostly on screen. */
export function useInView<T extends Element>(threshold = 0.35) {
  const ref = useRef<T>(null);
  const [inView, setInView] = useState(false);
  useEffect(() => {
    const el = ref.current;
    if (!el || inView) return;
    const io = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) {
          setInView(true);
          io.disconnect();
        }
      },
      { threshold },
    );
    io.observe(el);
    return () => io.disconnect();
  }, [inView, threshold]);
  return [ref, inView] as const;
}

const shortUrl = (u: string) => u.replace(/^https?:\/\//, "").replace(/\/$/, "");

export function Terminal(props: {
  run: Run;
  title: ReactNode;
  play: boolean;
  beat?: number;
  delay?: number;
  replayKey?: unknown;
  minLines?: number;
  hidePrompt?: boolean;
  className?: string;
}) {
  const { run, title, play, beat = 520, delay = 400, replayKey, minLines = 0, hidePrompt, className } = props;
  const lines = run.steps;
  // steps + the result line
  const shown = useReplay(lines.length + 1, play, beat, delay, replayKey);
  const done = shown > lines.length;

  return (
    <div className={cx("flex min-w-0 flex-col rounded-[10px] bg-raise ring-1 ring-line", className)}>
      <div className="flex items-center justify-between gap-4 border-b border-line px-5 py-3 font-mono text-mono">
        <span className="min-w-0 truncate text-fg">{title}</span>
        <span className="shrink-0 text-fg-3">{run.model}</span>
      </div>
      <div className="flex-1 px-5 pt-4 pb-5 font-mono text-[13.5px] leading-[24px]">
        {!hidePrompt && (
          <p className="mb-2 text-fg-3">
            <span className="text-fg-2">$</span> {run.prompt}
          </p>
        )}
        <ol style={{ minHeight: `${minLines * 24}px` }}>
          {lines.slice(0, shown).map((s, i) => {
            const { tool, arg } = stepLine(s, lines[i - 1]);
            const current = i === shown - 1 && !done;
            return (
              <li key={i} className="line-in grid grid-cols-[2.2ch_minmax(0,1fr)] gap-x-3">
                <span className="tnum text-right text-agent">{s.n}</span>
                <span className="min-w-0 truncate">
                  <span className="text-fg">{tool}</span>
                  {arg && <span className="text-fg-3"> {arg}</span>}
                  {current && <span className="caret text-agent" />}
                </span>
              </li>
            );
          })}
          {!play && shown === 0 && <li className="text-fg-3">…</li>}
        </ol>
        {done && (
          <p className="line-in mt-3 border-t border-dashed border-line pt-3">
            {run.success ? (
              <span className="text-agent">✓ checkout link</span>
            ) : (
              <span className="text-fg">✕ {run.failure ?? "failed"}</span>
            )}
            {run.checkout && <span className="text-fg-3"> {shortUrl(run.checkout)}</span>}
            <span className="mt-1 block text-fg-2">
              <span className="text-fg">{lines.length} steps</span>, {fmtK(run.tokens)} tokens, {fmtS(run.seconds)}
            </span>
          </p>
        )}
      </div>
    </div>
  );
}
