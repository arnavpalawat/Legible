import {
  useEffect,
  useId,
  useRef,
  useState,
  useSyncExternalStore,
  type JSX,
  type ReactNode,
} from "react";
import { useApp } from "../state";
import type { Affects } from "../types";

export function cx(...c: (string | false | null | undefined)[]): string {
  return c.filter(Boolean).join(" ");
}

const motionQuery =
  typeof window !== "undefined" && typeof window.matchMedia === "function"
    ? window.matchMedia("(prefers-reduced-motion: reduce)")
    : null;

function subscribeToMotion(notify: () => void): () => void {
  if (!motionQuery) return () => {};

  motionQuery.addEventListener("change", notify);
  return () => motionQuery.removeEventListener("change", notify);
}

function readMotionPreference(): boolean {
  return motionQuery?.matches ?? false;
}

export function useReducedMotion(): boolean {
  return useSyncExternalStore(
    subscribeToMotion,
    readMotionPreference,
    () => true,
  );
}

export function storeTaskName(task: string): string {
  const name = task.trim().replace(/[-_]+/g, " ");
  return name.charAt(0).toUpperCase() + name.slice(1);
}

type IconProps = { className?: string };

function glyph(children: ReactNode): (p: IconProps) => JSX.Element {
  return function Glyph({ className }: IconProps): JSX.Element {
    return (
      <svg
        xmlns="http://www.w3.org/2000/svg"
        width="16"
        height="16"
        viewBox="0 0 16 16"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
        strokeLinejoin="round"
        aria-hidden="true"
        focusable="false"
        className={cx("shrink-0", className)}
      >
        {children}
      </svg>
    );
  };
}

export const Icon = {
  copy: glyph(
    <>
      <rect x="5.5" y="5.5" width="8" height="8.5" rx="1.5" />
      <path d="M10.5 3.5V3A1.5 1.5 0 0 0 9 1.5H3A1.5 1.5 0 0 0 1.5 3v6A1.5 1.5 0 0 0 3 10.5h.5" />
    </>,
  ),
  check: glyph(<path d="m2.5 8.25 3.5 3.5 7.5-7.5" />),
  external: glyph(
    <>
      <path d="M6.25 3H3.5A1.5 1.5 0 0 0 2 4.5v8A1.5 1.5 0 0 0 3.5 14h8a1.5 1.5 0 0 0 1.5-1.5V9.75" />
      <path d="M9 2h5v5M14 2 7 9" />
    </>,
  ),
  close: glyph(<path d="m3.5 3.5 9 9m0-9-9 9" />),
  sun: glyph(
    <>
      <circle cx="8" cy="8" r="3.1" />
      <path d="M8 1v1.25M8 13.75V15M1 8h1.25M13.75 8H15M3.05 3.05l.9.9m8.1 8.1.9.9m0-9.9-.9.9m-8.1 8.1-.9.9" />
    </>,
  ),
  moon: glyph(
    <path d="M13.9 9.5A6.2 6.2 0 0 1 6.5 2.1a6.15 6.15 0 1 0 7.4 7.4Z" />,
  ),
  chevron: glyph(<path d="m3.5 6 4.5 4.5L12.5 6" />),
  human: glyph(
    <>
      <path d="M1.25 8S3.8 3.5 8 3.5 14.75 8 14.75 8 12.2 12.5 8 12.5 1.25 8 1.25 8Z" />
      <circle cx="8" cy="8" r="2.1" />
    </>,
  ),
  shopper: glyph(
    <>
      <path d="m2.5 2 10.9 5.2-4.35 1.85L7.2 13.4 2.5 2Z" />
      <path d="m9.05 9.05 4.45 4.45" />
    </>,
  ),
  map: glyph(
    <>
      <path d="m1.75 3.5 4-1.5 4.5 1.5 4-1.5v10.5l-4 1.5-4.5-1.5-4 1.5Z" />
      <path d="M5.75 2v10.5m4.5-9V14" />
    </>,
  ),
  target: glyph(
    <>
      <circle cx="8" cy="8" r="4.75" />
      <circle cx="8" cy="8" r="1.25" />
      <path d="M8 1v2.25M8 12.75V15M1 8h2.25M12.75 8H15" />
    </>,
  ),
  arrowLeft: glyph(<path d="M14 8H2m5-5L2 8l5 5" />),
};

export function Odometer(props: {
  value: string;
  animate: boolean;
  className?: string;
}): JSX.Element {
  const { value, animate, className } = props;
  const reducedMotion = useReducedMotion();
  const settle = animate && !reducedMotion;

  return (
    <span
      role="img"
      aria-label={value}
      className={cx("inline-block whitespace-nowrap tabular-nums", className)}
    >
      <span aria-hidden="true">
        {settle
          ? Array.from(value).map((character, index) =>
              /\d/.test(character) ? (
                <span className="odometer-slot" key={index}>
                  <span className="odometer-digit">{character}</span>
                </span>
              ) : (
                character
              ),
            )
          : value}
      </span>
    </span>
  );
}

export function AudienceBadge(props: {
  affects: Affects;
  size?: "sm" | "md";
}): JSX.Element | null {
  const { affects, size = "md" } = props;

  if (!affects) return null;

  const both = affects === "Both";

  return (
    <span
      className={cx(
        "relative isolate inline-flex shrink-0 items-center justify-center",
        "gap-1.5 overflow-hidden rounded-badge whitespace-nowrap font-[600]",
        size === "sm"
          ? "px-2 py-0.5 text-compact"
          : "px-2.5 py-1 text-annot",
        affects === "Humans" && "bg-human-tint text-human",
        affects === "AI shoppers" && "bg-shopper-tint text-shopper",
        both && "text-ink",
      )}
    >
      {both && (
        <>
          <span
            aria-hidden="true"
            className="absolute inset-y-0 left-0 -z-10 w-1/2 bg-human-tint"
          />
          <span
            aria-hidden="true"
            className="absolute inset-y-0 right-0 -z-10 w-1/2 bg-shopper-tint"
          />
          <span
            aria-hidden="true"
            className="flex size-2 shrink-0 overflow-hidden rounded-full"
          >
            <span className="w-1/2 bg-human" />
            <span className="w-1/2 bg-shopper" />
          </span>
        </>
      )}
      {affects}
    </span>
  );
}

export function SideLabel(props: {
  side: "human" | "agent";
  children?: ReactNode;
}): JSX.Element {
  const { side, children } = props;
  const human = side === "human";
  const Symbol = human ? Icon.human : Icon.shopper;

  return (
    <span
      className={cx(
        "inline-flex items-center gap-2 font-[600]",
        human ? "text-human" : "text-shopper",
      )}
    >
      <Symbol />
      {children ?? (human ? "Humans (predicted)" : "AI shoppers")}
    </span>
  );
}

/** A page structure check is a rule, not a prediction or an observation: it gets a neutral tone, so only
 *  predicted gaze (orange) and recorded runs (blue) carry a side colour. */
export function sourceTone(prefix: string, side: "human" | "agent"): string {
  if (prefix.startsWith("Page structure check")) return "text-ink";
  return side === "human" ? "text-human" : "text-shopper";
}

export function EvidenceLine(props: {
  text: string;
  side: "human" | "agent";
}): JSX.Element {
  const { text, side } = props;
  const separator = text.indexOf(": ");

  return (
    <p className="text-annot font-[450] whitespace-pre-wrap text-ink-2 [overflow-wrap:anywhere]">
      {separator < 0 ? (
        text
      ) : (
        <>
          <span
            className={cx("font-[600]", sourceTone(text.slice(0, separator), side))}
          >
            {text.slice(0, separator + 1)}
          </span>
          {text.slice(separator + 1)}
        </>
      )}
    </p>
  );
}

export function CopyButton(props: {
  text: string;
  label?: string;
  className?: string;
}): JSX.Element {
  const { text, label = "Copy", className } = props;
  const [status, setStatus] = useState<"idle" | "copied" | "failed">("idle");
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const request = useRef(0);

  useEffect(() => {
    setStatus("idle");

    return () => {
      request.current += 1;
      if (timer.current !== null) clearTimeout(timer.current);
    };
  }, [text]);

  async function copy(): Promise<void> {
    const current = ++request.current;

    if (timer.current !== null) clearTimeout(timer.current);

    try {
      await navigator.clipboard.writeText(text);
      if (current !== request.current) return;
      setStatus("copied");
    } catch {
      if (current !== request.current) return;
      setStatus("failed");
    }

    timer.current = setTimeout(() => {
      if (current === request.current) setStatus("idle");
    }, 1600);
  }

  const message =
    status === "copied" ? "Copied" : status === "failed" ? "Couldn’t copy" : label;

  return (
    <button
      type="button"
      onClick={() => void copy()}
      className={cx(
        "inline-flex min-h-10 shrink-0 items-center justify-center gap-2",
        "rounded-control border border-line px-3 py-2 text-control font-[600]",
        "transition-colors duration-120 ease-out hover:bg-hover",
        status === "copied" ? "text-accent" : "text-ink",
        className,
      )}
    >
      {status === "copied" ? <Icon.check /> : <Icon.copy />}
      <span aria-live="polite" aria-atomic="true">
        <span key={status} className="copy-feedback">
          {message}
        </span>
      </span>
    </button>
  );
}

export function ExternalLink(props: {
  href: string;
  children: ReactNode;
  className?: string;
}): JSX.Element {
  const { href, children, className } = props;

  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      className={cx(
        "inline-flex max-w-full items-center gap-1.5 rounded-sm",
        "transition-colors duration-120 hover:text-accent hover:underline",
        className,
      )}
    >
      <span className="min-w-0 [overflow-wrap:anywhere]">{children}</span>
      <Icon.external className="size-3.5" />
      <span className="sr-only"> (opens in a new tab)</span>
    </a>
  );
}

export function Empty(props: {
  title: string;
  children?: ReactNode;
  action?: ReactNode;
  className?: string;
}): JSX.Element {
  const { title, children, action, className } = props;

  return (
    <div
      className={cx(
        "flex flex-col items-start justify-center gap-2 py-8",
        className,
      )}
    >
      <p className="text-body font-[600] text-ink">{title}</p>
      {children != null && (
        <div className="max-w-prose text-body text-ink-2">{children}</div>
      )}
      {action != null && <div className="mt-2">{action}</div>}
    </div>
  );
}

export function Skeleton(props: { className?: string }): JSX.Element {
  return (
    <div
      aria-hidden="true"
      className={cx("rounded-control bg-hover", props.className)}
    />
  );
}

export function ScreenHeader(props: {
  title: string;
  subtitle: string;
  aside?: ReactNode;
  /** One line: smaller title, subtitle beside the store host. For tool screens that need the height. */
  compact?: boolean;
}): JSX.Element {
  const { title, subtitle, aside, compact = false } = props;
  const { report } = useApp();
  const store = report?.store;

  if (compact) {
    return (
      <header className="mb-3 flex flex-col gap-1 lg:flex-row lg:items-baseline lg:justify-between lg:gap-6">
        <div className="min-w-0">
          <h1 className="text-section font-[650] text-balance text-ink">{title}</h1>
          <p className="mt-0.5 text-body text-pretty text-ink-2">{subtitle}</p>
        </div>
        {store && (
          <ExternalLink href={store.url} className="shrink-0 text-annot font-[500] text-ink-2">
            {store.host}
          </ExternalLink>
        )}
      </header>
    );
  }

  return (
    <header className="mb-6 flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
      <div className="min-w-0">
        {store && (
          <div className="mb-3 flex min-h-5 items-center">
            <ExternalLink
              href={store.url}
              className="text-annot font-[500] text-ink-2"
            >
              {store.host}
            </ExternalLink>
          </div>
        )}
        <h1 className="text-title font-[650] text-balance text-ink">
          {title}
        </h1>
        <p className="mt-1.5 max-w-[78ch] text-lead text-pretty text-ink-2">
          {subtitle}
        </p>
      </div>
      {aside != null && (
        <div className="flex min-w-0 flex-wrap items-center gap-3 lg:shrink-0">
          {aside}
        </div>
      )}
    </header>
  );
}

export function Disclosure(props: {
  summary: ReactNode;
  children: ReactNode;
  defaultOpen?: boolean;
}): JSX.Element {
  const { summary, children, defaultOpen = false } = props;
  const [open, setOpen] = useState(defaultOpen);
  const id = useId();

  return (
    <div className="min-w-0">
      <button
        type="button"
        id={`${id}-button`}
        aria-expanded={open}
        aria-controls={`${id}-region`}
        onClick={() => setOpen((current) => !current)}
        className={cx(
          "inline-flex min-h-10 max-w-full items-center gap-2 rounded-control",
          "text-left text-control font-[600] text-accent hover:underline",
        )}
      >
        <Icon.chevron
          className={cx(
            "transition-transform duration-160 ease-snap",
            open && "rotate-180",
          )}
        />
        {summary}
      </button>
      <div
        id={`${id}-region`}
        role="region"
        aria-labelledby={`${id}-button`}
        aria-hidden={!open}
        ref={(element) => {
          if (element) element.inert = !open;
        }}
        className={cx(
          "grid transition-[grid-template-rows] duration-160 ease-snap",
          open ? "grid-rows-[1fr]" : "grid-rows-[0fr]",
        )}
      >
        <div className="min-h-0 min-w-0 overflow-hidden">
          <div className="pt-3 pb-1">{children}</div>
        </div>
      </div>
    </div>
  );
}
