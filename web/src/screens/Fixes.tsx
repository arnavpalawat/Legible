import {
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
} from "react";
import {
  AudienceBadge,
  Empty,
  EvidenceLine,
  Icon,
  ScreenHeader,
  SideLabel,
  cx,
  useReducedMotion,
} from "../components/ui";
import { useApp } from "../state";
import type { Fix, Report } from "../types";

const filters = ["All fixes", "Humans", "AI shoppers", "Both"] as const;
const sides = ["human", "agent"] as const;

type Filter = (typeof filters)[number];
type RankedFix = { fix: Fix; rank: number };

const claimExplanations = [
  [
    "heuristic",
    "Page structure check: a rule about the page, not a measurement of people.",
  ],
  ["prediction", "Predicted: a model's prediction for an average viewer."],
  ["behavior", "Observed: what AI shoppers did in the recorded runs."],
  ["intervention", "Tested by editing the page."],
] as const;

function matchesFilter(fix: Fix, filter: Filter): boolean {
  return filter === "All fixes" || fix.affects === filter;
}

function FilterControl({
  fixes,
  value,
  onChange,
}: {
  fixes: Fix[];
  value: Filter;
  onChange: (filter: Filter) => void;
}) {
  const name = useId();

  return (
    <div
      role="radiogroup"
      aria-label="Filter fixes by visitor type"
      className="grid w-full grid-cols-2 gap-1 rounded-surface border border-line bg-surface p-1 sm:inline-flex sm:w-auto"
    >
      {filters.map((filter) => {
        const count = fixes.filter((fix) => matchesFilter(fix, filter)).length;

        return (
          <label key={filter} className="relative cursor-pointer">
            <input
              type="radio"
              name={name}
              value={filter}
              checked={value === filter}
              onChange={() => onChange(filter)}
              className="peer sr-only"
            />
            <span
              className={cx(
                "flex min-h-10 items-center justify-center gap-1 rounded-control px-3",
                "text-control font-[600] whitespace-nowrap tabular-nums sm:px-4",
                "peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-accent",
                "motion-safe:transition-colors motion-safe:duration-100",
                value === filter
                  ? "bg-accent-tint text-accent"
                  : "text-ink-2 hover:bg-hover hover:text-ink",
              )}
            >
              {filter} ({count})
            </span>
          </label>
        );
      })}
    </div>
  );
}

function SourceLabels({ fix }: { fix: Fix }) {
  return (
    <>
      {sides.map((side) => {
        const prefixes = new Set<string>();

        for (const line of fix.evidence[side] ?? []) {
          const separator = line.indexOf(": ");
          if (separator > 0) prefixes.add(line.slice(0, separator));
        }

        return Array.from(prefixes).map((prefix) => (
          <span
            key={`${side}:${prefix}`}
            className={cx(
              "text-annot font-[600]",
              side === "human" ? "text-human" : "text-shopper",
            )}
          >
            {prefix}
          </span>
        ));
      })}
    </>
  );
}

function RowSummary({ fix, selected }: { fix: Fix; selected: boolean }) {
  const hasAction = Boolean(fix.fix.trim());
  const fullText = hasAction ? fix.fix : fix.detail;
  const preview = hasAction
    ? fix.fix
    : fix.detail.split(/(?<=[.!?])\s+/, 1)[0];

  if (!fullText) return null;

  const checkLabel = !hasAction && (
    <span className="font-[600]">What the check says: </span>
  );

  return (
    <span
      className={cx(
        "relative mt-1 grid text-body text-ink-2 [overflow-wrap:anywhere]",
        "motion-safe:transition-[grid-template-rows] motion-safe:duration-[180ms] motion-safe:ease-expand",
        selected
          ? "grid-rows-[minmax(1lh,1fr)]"
          : "grid-rows-[minmax(1lh,0fr)]",
      )}
    >
      {/* Keep the natural height available throughout the closing transition. */}
      <span
        aria-hidden={!selected}
        className={cx(
          "min-h-0 overflow-hidden whitespace-pre-wrap",
          "motion-safe:transition-[visibility] motion-safe:duration-0",
          !selected && "invisible motion-safe:delay-[180ms]",
        )}
      >
        {checkLabel}
        {fullText}
      </span>
      <span
        aria-hidden={selected}
        className={cx(
          "absolute inset-x-0 top-0 line-clamp-1",
          "motion-safe:transition-[visibility] motion-safe:duration-0",
          selected ? "invisible" : "motion-safe:delay-[180ms]",
        )}
      >
        {checkLabel}
        {preview}
      </span>
    </span>
  );
}

function FixList({
  items,
  selectedId,
  inspectorId,
}: {
  items: RankedFix[];
  selectedId: string;
  inspectorId: string;
}) {
  const { setFixId } = useApp();
  const buttons = useRef<(HTMLButtonElement | null)[]>([]);

  function handleKeyDown(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;

    let next: number;
    switch (event.key) {
      case "ArrowDown":
      case "ArrowRight":
        next = Math.min(index + 1, items.length - 1);
        break;
      case "ArrowUp":
      case "ArrowLeft":
        next = Math.max(index - 1, 0);
        break;
      case "Home":
        next = 0;
        break;
      case "End":
        next = items.length - 1;
        break;
      default:
        return;
    }

    event.preventDefault();
    if (next === index) return;

    setFixId(items[next].fix.id);
    const button = buttons.current[next];
    button?.focus({ preventScroll: true });
    button?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }

  return (
    <ol
      role="list"
      aria-label="Ranked fixes"
      className="divide-y divide-line"
    >
      {items.map(({ fix, rank }, index) => {
        const selected = fix.id === selectedId;

        return (
          <li key={fix.id} value={rank}>
            <button
              ref={(node) => {
                buttons.current[index] = node;
              }}
              type="button"
              aria-current={selected ? "true" : undefined}
              aria-controls={inspectorId}
              tabIndex={selected ? 0 : -1}
              onClick={() => setFixId(fix.id)}
              onKeyDown={(event) => handleKeyDown(event, index)}
              className={cx(
                "relative grid w-full cursor-pointer grid-cols-[2rem_minmax(0,1fr)] gap-2",
                "scroll-mt-24 scroll-mb-6 px-4 py-5 text-left sm:gap-3 sm:px-6 sm:py-6",
                "focus-visible:z-10 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent",
                "motion-safe:transition-colors motion-safe:duration-100",
                selected ? "bg-accent-tint" : "hover:bg-hover",
              )}
            >
              {selected && (
                <span
                  aria-hidden="true"
                  className="absolute inset-y-0 left-0 w-1 bg-accent"
                />
              )}

              <span
                className={cx(
                  "text-pane font-[600] tabular-nums",
                  selected ? "text-accent" : "text-ink-3",
                )}
              >
                <span className="sr-only">Rank </span>
                {rank}
              </span>

              <span className="min-w-0 [overflow-wrap:anywhere]">
                <span className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1">
                  <span className="min-w-0 flex-1 basis-40 text-pane font-[650] text-ink">
                    {fix.title}
                  </span>
                  <AudienceBadge affects={fix.affects} size="sm" />
                </span>

                <RowSummary fix={fix} selected={selected} />

                <span className="mt-3 flex flex-wrap items-baseline gap-x-4 gap-y-1 empty:hidden">
                  <SourceLabels fix={fix} />
                  {fix.where && (
                    <span className="text-annot font-[450] text-ink-2 sm:ml-auto">
                      Where: {fix.where}
                    </span>
                  )}
                </span>
              </span>
            </button>
          </li>
        );
      })}
    </ol>
  );
}

function Evidence({ fix }: { fix: Fix }) {
  const explanations = claimExplanations.filter(([claim]) =>
    fix.claims.includes(claim),
  );
  const groups = sides.filter((side) => (fix.evidence[side]?.length ?? 0) > 0);

  if (!groups.length && !explanations.length && !fix.verified) return null;

  return (
    <section className="space-y-4 border-t border-line pt-5">
      <h3 className="text-body font-[650] text-ink">Evidence</h3>

      {groups.map((side) => (
        <div key={side} className="space-y-2">
          {/* "Humans", not "Humans (predicted)": a page structure check is not a prediction */}
          <SideLabel side={side}>{side === "human" ? "Humans" : "AI shoppers"}</SideLabel>
          <ul className="space-y-2 text-annot font-[450] text-ink-2">
            {fix.evidence[side]?.map((text, index) => (
              <li key={`${side}:${index}`}>
                <EvidenceLine text={text} side={side} />
              </li>
            ))}
          </ul>
        </div>
      ))}

      {explanations.length > 0 && (
        <div className="space-y-2 text-annot font-[450] text-ink-2">
          {explanations.map(([claim, explanation]) => (
            <p key={claim}>{explanation}</p>
          ))}
        </div>
      )}

      {fix.verified && (
        <p className="text-annot font-[450] text-ink-2">
          <span className="font-[600] text-ink">Checked by rerun:</span>{" "}
          {fix.verified}
        </p>
      )}
    </section>
  );
}

function InspectorContent({
  item,
  total,
}: {
  item: RankedFix;
  total: number;
}) {
  const { setFocus, go } = useApp();
  const { fix, rank } = item;
  const hasAction = Boolean(fix.fix.trim());

  return (
    <div className="space-y-5 p-5 [overflow-wrap:anywhere] sm:p-6">
      <header className="space-y-3">
        <h2 className="text-section font-[650] text-ink">{fix.title}</h2>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-annot font-[450] text-ink-2">
          <AudienceBadge affects={fix.affects} />
          <span className="tabular-nums">
            Rank {rank} of {total}
          </span>
          {fix.severity && <span>Severity: {fix.severity}</span>}
        </div>
      </header>

      <section className="space-y-1">
        <h3 className="text-body font-[650] text-ink">
          {hasAction ? "What to change" : "What the check says"}
        </h3>
        <p className="text-body whitespace-pre-wrap text-ink">
          {hasAction ? fix.fix : fix.detail}
        </p>
      </section>

      <section className="space-y-1">
        <h3 className="text-body font-[650] text-ink">Where</h3>
        <p className="text-body whitespace-pre-wrap text-ink-2">
          {fix.where || "No specific page location was recorded for this fix."}
        </p>
      </section>

      {hasAction && (
        <section className="space-y-1">
          <h3 className="text-body font-[650] text-ink">Why</h3>
          <p className="text-body whitespace-pre-wrap text-ink-2">
            {fix.detail}
          </p>
        </section>
      )}

      <Evidence fix={fix} />

      {fix.bbox != null && (
        <button
          type="button"
          onClick={() => {
            setFocus({ kind: "fix", fixId: fix.id });
            go("page");
          }}
          className={cx(
            "flex min-h-11 w-full cursor-pointer items-center justify-center gap-2",
            "rounded-control bg-accent px-4 py-3 text-control font-[600] text-on-accent",
            "hover:brightness-105 active:brightness-95",
            "focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-accent",
            "motion-safe:transition-[filter] motion-safe:duration-100",
          )}
        >
          <Icon.target />
          Show on page
        </button>
      )}
    </div>
  );
}

function Inspector({
  item,
  total,
  id,
}: {
  item: RankedFix;
  total: number;
  id: string;
}) {
  const reducedMotion = useReducedMotion();
  const previous = useRef(item);
  const pane = useRef<HTMLElement>(null);
  const incoming = useRef<HTMLDivElement>(null);
  const outgoing = useRef<HTMLDivElement>(null);
  const [leaving, setLeaving] = useState<RankedFix | null>(null);

  useLayoutEffect(() => {
    if (previous.current.fix.id === item.fix.id) return;

    setLeaving(reducedMotion ? null : previous.current);
    previous.current = item;
    if (pane.current) pane.current.scrollTop = 0;
  }, [item, reducedMotion]);

  useLayoutEffect(() => {
    if (!leaving) return;

    const from = outgoing.current;
    const to = incoming.current;

    if (reducedMotion || !from?.animate || !to?.animate) {
      setLeaving(null);
      return;
    }

    // Only the incoming inspector is interactive or exposed to assistive tech.
    from.inert = true;
    const timing = { duration: 100, easing: "ease-out" };
    const fadeOut = from.animate([{ opacity: 1 }, { opacity: 0 }], timing);
    const fadeIn = to.animate([{ opacity: 0 }, { opacity: 1 }], timing);

    fadeOut.onfinish = () => setLeaving(null);

    return () => {
      fadeOut.onfinish = null;
      fadeOut.cancel();
      fadeIn.cancel();
    };
  }, [leaving, reducedMotion]);

  return (
    <aside
      ref={pane}
      id={id}
      aria-label={`Fix details: ${item.fix.title}`}
      tabIndex={0}
      className={cx(
        "relative min-w-0 scroll-mt-24 self-start border-t border-line",
        "md:sticky md:top-24 md:max-h-[calc(100dvh-7.5rem)] md:overflow-y-auto md:border-t-0",
        "focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent",
      )}
    >
      <div ref={incoming}>
        <InspectorContent item={item} total={total} />
      </div>
      {leaving && !reducedMotion && (
        <div
          ref={outgoing}
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 overflow-hidden"
        >
          <InspectorContent item={leaving} total={total} />
        </div>
      )}
    </aside>
  );
}

function FixWorkspace({ report }: { report: Report }) {
  const { fixId, setFixId } = useApp();
  const [filter, setFilter] = useState<Filter>("All fixes");
  const inspectorId = useId();

  // Assign ranks before filtering so an audience view never renumbers fixes.
  const ranked = useMemo(
    () => report.fixes.map((fix, index) => ({ fix, rank: index + 1 })),
    [report.fixes],
  );
  const visible = ranked.filter(({ fix }) => matchesFilter(fix, filter));
  const selected = visible.find(({ fix }) => fix.id === fixId) ?? visible[0];
  const selectedId = selected?.fix.id;

  useEffect(() => {
    // An empty filter preserves the last selection for the return to All fixes.
    if (selectedId != null && selectedId !== fixId) setFixId(selectedId);
    if (!ranked.length && fixId != null) setFixId(null);
  }, [fixId, ranked.length, selectedId, setFixId]);

  return (
    <div className="pb-12">
      <ScreenHeader
        title="What to fix first"
        subtitle="One ranked list of changes for people and AI shoppers, with the evidence behind each."
      />

      <div className="mt-6">
        <FilterControl fixes={report.fixes} value={filter} onChange={setFilter} />
      </div>

      <div
        className={cx(
          "mt-4 grid overflow-clip rounded-surface border border-line bg-surface",
          selected && "md:grid-cols-[minmax(0,3fr)_minmax(20rem,2fr)]",
        )}
      >
        <div className={cx("min-w-0", selected && "md:border-r md:border-line")}>
          {selected ? (
            <FixList
              items={visible}
              selectedId={selected.fix.id}
              inspectorId={inspectorId}
            />
          ) : (
            <div role="status">
              <Empty
                className="p-8"
                title={
                  ranked.length
                    ? "No fixes were reported for this visitor type."
                    : "No fixes were reported for this store."
                }
              />
            </div>
          )}

          {report.shared_count === 0 && (
            <p className="border-t border-line px-4 py-5 text-body text-ink-2 sm:px-6">
              {report.no_shared_text}
            </p>
          )}
        </div>

        {selected && (
          <Inspector id={inspectorId} item={selected} total={ranked.length} />
        )}
      </div>
    </div>
  );
}

export default function Fixes() {
  const { report } = useApp();

  return report ? (
    <FixWorkspace key={report.store.slug} report={report} />
  ) : null;
}
