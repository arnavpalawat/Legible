import {
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  type CSSProperties,
  type RefObject,
} from "react";
import type { Box, Click } from "../../types";
import { cx, Icon, useReducedMotion } from "../ui";
import {
  clamp,
  clickLabel,
  isVisible,
  PANE_GAP,
  PANE_INSET,
  scaledBox,
  type LocatedClick,
  type Viewport,
} from "./geometry";
import { controlFocus } from "./ViewerMenu";

type Outcome = Click["outcome"];

export const outcomeColor: Record<Outcome, string> = {
  success: "text-success",
  failure: "text-failure",
  mixed: "text-mixed",
};

export const outcomeBackground: Record<Outcome, string> = {
  success: "bg-success",
  failure: "bg-failure",
  mixed: "bg-mixed",
};

const outcomeStroke: Record<Outcome, string> = {
  success: "border-2 border-solid",
  failure: "border-2 border-dashed",
  mixed: "border-[4px] border-double",
};

const outcomeName: Record<Outcome, string> = {
  success: "Successful runs",
  failure: "Failed runs",
  mixed: "Both successful and failed runs",
};

export function OutcomeMark({ outcome }: { outcome: Outcome }) {
  return (
    <span
      aria-hidden="true"
      className={cx(
        "inline-grid size-[18px] shrink-0 place-items-center rounded-[4px] border-current bg-surface",
        outcomeColor[outcome],
        outcomeStroke[outcome],
      )}
    >
      {outcome === "success" && <Icon.check className="size-3" />}
      {outcome === "failure" && <Icon.close className="size-3" />}

      {outcome === "mixed" && (
        <svg
          viewBox="0 0 12 12"
          className="size-2.5"
          fill="none"
          aria-hidden="true"
        >
          <path
            d="M2 10 10 2M2 2h3M2 2v3M10 10H7m3 0V7"
            stroke="currentColor"
            strokeWidth="1.5"
            strokeLinecap="round"
          />
        </svg>
      )}
    </span>
  );
}

function useDestinationEmphasis(
  ref: RefObject<HTMLElement>,
  emphasis: number,
  active: boolean,
) {
  const reduced = useReducedMotion();

  useLayoutEffect(() => {
    const element = ref.current;

    if (!element || !emphasis || !active || reduced || !element.animate) {
      return;
    }

    const animation = element.animate(
      [
        { outline: "5px solid currentColor", outlineOffset: "3px" },
        { outline: "0px solid transparent", outlineOffset: "3px" },
      ],
      { duration: 160, easing: "ease-out" },
    );

    return () => animation.cancel();
  }, [active, emphasis, reduced, ref]);
}

interface HighlightProps {
  box: Box;
  scale: number;
  kind: "human" | "agent" | "fix";
  emphasis?: number;
}

export function Highlight({
  box,
  scale,
  kind,
  emphasis = 0,
}: HighlightProps) {
  const element = useRef<HTMLDivElement>(null);
  const reduced = useReducedMotion();
  const geometry = scaledBox(box, scale);

  const bracket = Math.max(
    0,
    Math.min(18, geometry.width / 3, geometry.height / 3),
  );

  const pinned = kind === "fix";

  useDestinationEmphasis(element, emphasis, true);

  useLayoutEffect(() => {
    const target = element.current;

    if (!target || reduced || !target.animate) return;

    const animation = target.animate(
      [{ opacity: 0.35 }, { opacity: 1 }],
      { duration: 90, easing: "ease-out" },
    );

    return () => animation.cancel();
  }, [box, reduced]);

  return (
    <div
      ref={element}
      aria-hidden="true"
      className={cx(
        "pointer-events-none absolute border-current",
        pinned ? "z-20 border-2" : "z-10 border",
        kind === "human" && "text-human",
        kind === "agent" && "text-shopper",
        pinned && "text-accent",
      )}
      style={{
        ...geometry,
        backgroundColor: pinned
          ? "color-mix(in srgb, currentColor 12%, transparent)"
          : "color-mix(in srgb, currentColor 7%, transparent)",
        boxShadow: pinned
          ? "0 0 0 1px var(--color-surface), inset 0 0 0 1px var(--color-surface)"
          : "0 0 0 1px color-mix(in srgb, var(--color-surface) 60%, transparent)",
      }}
    >
      {[
        "-left-px -top-px border-t-[3px] border-l-[3px]",
        "-right-px -top-px border-t-[3px] border-r-[3px]",
        "-bottom-px -left-px border-b-[3px] border-l-[3px]",
        "-right-px -bottom-px border-r-[3px] border-b-[3px]",
      ].map((corner) => (
        <span
          key={corner}
          className={cx("absolute border-current", corner)}
          style={{ width: bracket, height: bracket }}
        />
      ))}
    </div>
  );
}

interface ClickAnnotationProps {
  click: LocatedClick;
  view: Viewport;
  selected: boolean;
  emphasis: number;
  onSelect: (click: LocatedClick) => void;
}

export function ClickAnnotation({
  click,
  view,
  selected,
  emphasis,
  onSelect,
}: ClickAnnotationProps) {
  const button = useRef<HTMLButtonElement>(null);
  const geometry = scaledBox(click.bbox, view.scale);
  const label = clickLabel(click);
  const chipWidth = Math.max(0, Math.min(248, view.pane - 16));

  const chipLeft = clamp(
    geometry.left,
    view.left + 4,
    view.left + view.pane - chipWidth - 4,
  );

  const above = geometry.top >= 32;
  const visible = isVisible(click.bbox, view);

  useDestinationEmphasis(button, emphasis, selected);

  return (
    <button
      ref={button}
      type="button"
      data-click-index={click.index}
      aria-label={`${label} ×${click.n_clicks}. ${outcomeName[click.outcome]}.`}
      aria-haspopup="dialog"
      aria-expanded={selected}
      title={label}
      tabIndex={visible ? 0 : -1}
      className={cx(
        "group absolute cursor-pointer rounded-[4px] border-current bg-transparent",
        "transition-shadow duration-[120ms] ease-out motion-reduce:transition-none",
        "focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-accent",
        outcomeStroke[click.outcome],
        outcomeColor[click.outcome],
        selected ? "z-40" : "z-30 hover:z-40 focus-visible:z-40",
      )}
      style={{
        ...geometry,
        boxShadow: selected
          ? "0 0 0 2px var(--color-surface), 0 0 0 4px currentColor, inset 0 0 0 1px var(--color-surface)"
          : "0 0 0 2px var(--color-surface), inset 0 0 0 1px var(--color-surface)",
      }}
      onClick={() => onSelect(click)}
    >
      <span className="absolute -inset-1.5" aria-hidden="true" />

      <span
        aria-hidden="true"
        className={cx(
          "absolute inline-flex w-max items-center gap-1.5 rounded-badge",
          "border border-current bg-surface px-2 py-1 text-annot font-[600]",
          "shadow-sm ring-1 ring-surface group-hover:ring-2 group-hover:ring-current",
        )}
        style={{
          left: chipLeft - geometry.left - 2,
          maxWidth: chipWidth,
          ...(above
            ? { bottom: "calc(100% + 5px)" }
            : { top: "calc(100% + 5px)" }),
        }}
      >
        <OutcomeMark outcome={click.outcome} />

        <span className="min-w-0 truncate text-ink">{label}</span>

        <span className="shrink-0 tabular-nums">
          ×{click.n_clicks}
        </span>
      </span>
    </button>
  );
}

interface ClickPopoverProps {
  click: LocatedClick;
  view: Viewport;
  onClose: (restoreFocus: boolean) => void;
  onRuns: () => void;
}

export function ClickPopover({
  click,
  view,
  onClose,
  onRuns,
}: ClickPopoverProps) {
  const popup = useRef<HTMLDivElement>(null);
  const titleId = useId();
  const reduced = useReducedMotion();
  const latestClose = useRef(onClose);

  useLayoutEffect(() => {
    latestClose.current = onClose;
  }, [onClose]);

  useLayoutEffect(() => {
    const element = popup.current;
    if (!element) return;

    element.focus({ preventScroll: true });

    if (reduced || !element.animate) return;

    const animation = element.animate(
      [{ opacity: 0 }, { opacity: 1 }],
      { duration: 120, easing: "ease-out" },
    );

    return () => animation.cancel();
  }, [click.index, reduced]);

  useEffect(() => {
    function outside(event: PointerEvent) {
      const target = event.target;

      if (!(target instanceof Element)) return;
      if (popup.current?.contains(target)) return;
      if (target.closest("[data-click-index]")) return;

      latestClose.current(false);
    }

    function escape(event: KeyboardEvent) {
      if (event.key !== "Escape" || event.defaultPrevented) return;

      event.preventDefault();
      latestClose.current(true);
    }

    document.addEventListener("pointerdown", outside, true);
    document.addEventListener("keydown", escape);

    return () => {
      document.removeEventListener("pointerdown", outside, true);
      document.removeEventListener("keydown", escape);
    };
  }, []);

  const width = Math.min(288, Math.max(1, view.pane - 16));
  const box = scaledBox(click.bbox, view.scale);

  const paneStart = PANE_INSET + view.pane + PANE_GAP;

  const left = paneStart + clamp(
    box.left - view.left + box.width / 2 - width / 2,
    8,
    view.pane - width - 8,
  );

  const below = box.top + box.height - view.top + 12;
  const above = box.top - view.top - 40; // clears the annotation label drawn above the target

  // Prefer the side with room so the card never covers the clicked element it describes.
  const POPOVER_H = 210;
  const position: CSSProperties =
    above >= POPOVER_H + 8
      ? { bottom: view.height - above }
      : view.height - below >= POPOVER_H + 8 || below < view.height / 2
        ? { top: clamp(below, 8, view.height - POPOVER_H) }
        : { bottom: Math.max(8, view.height - above) };

  const runs = click.runs.length;

  return (
    <div
      ref={popup}
      role="dialog"
      aria-modal="false"
      aria-labelledby={titleId}
      tabIndex={-1}
      className={cx(
        "absolute z-40 overflow-y-auto overscroll-contain rounded-surface",
        "border border-ink/15 bg-surface p-4 text-ink shadow-[0_8px_24px_rgb(0_0_0/0.28)]",
        "outline-none focus-visible:ring-2 focus-visible:ring-accent",
      )}
      style={{
        ...position,
        left,
        width,
        maxHeight: Math.max(0, view.height - 16),
      }}
    >
      <div className="flex items-start gap-2">
        <span className="mt-1">
          <OutcomeMark outcome={click.outcome} />
        </span>

        <h3
          id={titleId}
          className="min-w-0 flex-1 text-lead font-[650] [overflow-wrap:anywhere]"
        >
          {clickLabel(click)}
        </h3>

        <button
          type="button"
          aria-label="Close click details"
          className={cx(
            "-mr-1 -mt-1 grid size-8 shrink-0 place-items-center rounded-badge",
            "text-ink-2 hover:bg-hover hover:text-ink",
            controlFocus,
          )}
          onClick={() => onClose(true)}
        >
          <Icon.close />
        </button>
      </div>

      <p className="mt-3 text-control font-[600] tabular-nums">
        Observed in {runs} {runs === 1 ? "run" : "runs"}
      </p>

      <div className="mt-1 space-y-0.5 text-data font-[450] text-ink-2 tabular-nums">
        <p>
          {click.on_success} {click.on_success === 1 ? "click" : "clicks"} on
          successful runs
        </p>
        <p>
          {click.on_failure} {click.on_failure === 1 ? "click" : "clicks"} on
          failed runs
        </p>
      </div>

      <button
        type="button"
        className={cx(
          "mt-4 inline-flex min-h-10 w-full items-center justify-center",
          "rounded-control bg-accent px-3 text-control font-[600] text-on-accent",
          "hover:opacity-90",
          controlFocus,
        )}
        onClick={onRuns}
      >
        View matching runs
      </button>
    </div>
  );
}
