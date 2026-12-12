import {
  useEffect,
  useRef,
  useState,
  useSyncExternalStore,
  type JSX,
  type ReactNode,
} from "react";
import type { Affects } from "../types";

export function cx(...c: (string | false | null | undefined)[]): string {
  return c.filter(Boolean).join(" ");
}

const motionQuery =
  typeof window !== "undefined" && typeof window.matchMedia === "function"
    ? window.matchMedia("(prefers-reduced-motion: reduce)")
    : null;

export function useReducedMotion(): boolean {
  return useSyncExternalStore(
    (notify) => {
      motionQuery?.addEventListener("change", notify);
      return () => motionQuery?.removeEventListener("change", notify);
    },
    () => motionQuery?.matches ?? false,
    () => true,
  );
}

/** "cheapest-program" -> "Cheapest program" */
export function taskName(task: string): string {
  const name = task.trim().replace(/[-_]+/g, " ");
  return name.charAt(0).toUpperCase() + name.slice(1);
}

type IconProps = { className?: string };

function glyph(children: ReactNode, size = 16): (p: IconProps) => JSX.Element {
  return function Glyph({ className }: IconProps): JSX.Element {
    return (
      <svg
        width={size}
        height={size}
        viewBox={`0 0 ${size} ${size}`}
        fill="none"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
        strokeLinejoin="round"
        aria-hidden="true"
        focusable="false"
        className={className}
      >
        {children}
      </svg>
    );
  };
}

export const Icon = {
  chevron: glyph(<path d="m4 6 4 4 4-4" />),
  check: glyph(<path d="m3 8.5 3.2 3L13 4.5" />),
  close: glyph(<path d="m4 4 8 8M12 4l-8 8" />),
  copy: glyph(
    <>
      <rect x="5.5" y="5.5" width="8" height="8" rx="1" />
      <path d="M10.5 3.5V3a.5.5 0 0 0-.5-.5H3a.5.5 0 0 0-.5.5v7a.5.5 0 0 0 .5.5h.5" />
    </>,
  ),
  external: glyph(<path d="M6.5 3H3v10h10V9.5M9 3h4v4M13 3 7.5 8.5" />),
  sun: glyph(
    <>
      <circle cx="8" cy="8" r="2.75" />
      <path d="M8 1.5v1.25M8 13.25v1.25M1.5 8h1.25M13.25 8h1.25M3.4 3.4l.9.9m7.4 7.4.9.9m0-9.2-.9.9m-7.4 7.4-.9.9" />
    </>,
  ),
  moon: glyph(<path d="M13.5 9.6A5.8 5.8 0 0 1 6.4 2.5a5.75 5.75 0 1 0 7.1 7.1Z" />),
  play: glyph(<path d="M5 3.5v9l7-4.5-7-4.5Z" fill="currentColor" stroke="none" />),
  replay: glyph(<path d="M2.75 8a5.25 5.25 0 1 0 1.6-3.8M2.5 2.5v3h3" />),
  plus: glyph(<path d="M8 3v10M3 8h10" />),
};

/** Who a fix affects, in the two data colors. "Both" is literally half and half. */
export function AffectsChip({ affects }: { affects: Affects }): JSX.Element | null {
  if (!affects) return null;
  const dot =
    affects === "Both" ? (
      <span aria-hidden="true" className="flex size-2 overflow-hidden rounded-full">
        <span className="w-1/2 bg-human" />
        <span className="w-1/2 bg-agent" />
      </span>
    ) : (
      <span
        aria-hidden="true"
        className={cx("size-2 rounded-full", affects === "Humans" ? "bg-human" : "bg-agent")}
      />
    );
  return (
    <span
      className={cx(
        "inline-flex h-7 items-center gap-2 rounded-full px-3 text-cap font-[550] whitespace-nowrap",
        affects === "Humans" && "bg-human-soft text-human",
        affects === "AI shoppers" && "bg-agent-soft text-agent",
        affects === "Both" && "bg-hover text-fg",
      )}
    >
      {dot}
      {affects === "Humans" ? "People" : affects === "Both" ? "People + AI shoppers" : affects}
    </span>
  );
}

export function CopyButton(props: { text: string; label: string; className?: string; children?: ReactNode }) {
  const { text, label, className, children } = props;
  const [done, setDone] = useState(false);
  const timer = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(timer.current), []);

  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      const area = document.createElement("textarea");
      area.value = text;
      area.style.position = "fixed";
      area.style.opacity = "0";
      document.body.appendChild(area);
      area.select();
      document.execCommand("copy");
      area.remove();
    }
    setDone(true);
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setDone(false), 1600);
  }

  return (
    <button
      type="button"
      onClick={copy}
      aria-label={done ? "Copied" : label}
      className={cx(
        "inline-flex items-center gap-2 font-mono text-mono transition-colors duration-150",
        className,
      )}
    >
      {done ? <Icon.check /> : <Icon.copy />}
      <span aria-live="polite">{done ? "copied" : (children ?? "copy")}</span>
    </button>
  );
}

export function ExternalLink(props: { href: string; className?: string; children: ReactNode }) {
  return (
    <a href={props.href} target="_blank" rel="noreferrer noopener" className={props.className}>
      {props.children}
      <span className="sr-only"> (opens in a new tab)</span>
    </a>
  );
}

export function Empty({ title, children, className }: { title: string; children?: ReactNode; className?: string }) {
  return (
    <div className={cx("py-10", className)}>
      <p className="text-h3 font-[550] text-fg">{title}</p>
      {children && <div className="mt-3 text-ui text-fg-2">{children}</div>}
    </div>
  );
}

export function Skeleton({ className }: { className?: string }) {
  return <div aria-hidden="true" className={cx("animate-pulse rounded bg-hover", className)} />;
}

/** Counts a number up from 0 once, then holds. Reduced motion shows the final value. */
export function CountUp(props: {
  value: number;
  format: (n: number) => string;
  play: boolean;
  delay?: number;
  duration?: number;
  className?: string;
}) {
  const { value, format, play, delay = 0, duration = 1100, className } = props;
  const reduced = useReducedMotion();
  const [shown, setShown] = useState(play && !reduced ? 0 : value);

  useEffect(() => {
    if (!play || reduced) {
      setShown(value);
      return;
    }
    let raf = 0;
    const start = performance.now() + delay;
    const tick = (now: number) => {
      const t = Math.min(1, Math.max(0, (now - start) / duration));
      const eased = 1 - Math.pow(1 - t, 4);
      setShown(value * eased);
      if (t < 1) raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [value, play, reduced, delay, duration]);

  return (
    <span className={cx("tnum", className)} aria-label={format(value)}>
      <span aria-hidden="true">{format(shown)}</span>
    </span>
  );
}

/** A plain disclosure: the summary is a line of text, the body is indented under it. */
export function More({ summary, children, className }: { summary: string; children: ReactNode; className?: string }) {
  return (
    <details className={cx("group", className)}>
      <summary className="inline-flex list-none items-center gap-2 text-ui text-fg-2 transition-colors hover:text-fg [&::-webkit-details-marker]:hidden">
        <Icon.plus className="transition-transform duration-200 group-open:rotate-45" />
        {summary}
      </summary>
      <div className="mt-4 pl-6">{children}</div>
    </details>
  );
}

/** Small mono caption, the boat.dev way: lowercase, no tracking, sits above or below a vignette. */
export function Caption({ children, className }: { children: ReactNode; className?: string }) {
  return <p className={cx("font-mono text-mono text-fg-3", className)}>{children}</p>;
}

export function ScreenTitle({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <header className="shell pt-12 lg:pt-16">
      <h1 className="text-[clamp(40px,5vw,64px)] leading-[0.98] font-[600] tracking-[-0.05em] text-fg">{title}</h1>
      {children && <div className="mt-5 max-w-[60ch] text-body text-fg-2">{children}</div>}
    </header>
  );
}

