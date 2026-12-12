import type { ReactNode } from "react";
import type { Fix, Report, Section } from "../../types";
import {
  AudienceBadge,
  cx,
  Icon,
  SideLabel,
} from "../ui";
import {
  clickLabel,
  noClicksMessage,
  type LocatedClick,
  type LocatedFix,
  type PageModel,
  type Viewport,
  PANE_GAP,
  PANE_INSET,
} from "./geometry";
import ViewerMenu, {
  controlButton,
  controlFocus,
} from "./ViewerMenu";
import { OutcomeMark } from "./Annotations";

interface ToolbarProps {
  report: Report;
  page: PageModel;
  inspect: boolean;
  onInspect: (inspect: boolean) => void;
  section: Section | null;
  selectedSection: Section | null;
  selectedFix: Fix | null;
  selectedClick: number | null;
  onSection: (section: Section) => void;
  onClearSection: () => void;
  onClick: (click: LocatedClick) => void;
  onFix: (fix: LocatedFix) => void;
}

export function ViewerToolbar({
  report,
  page,
  inspect,
  onInspect,
  section,
  selectedSection,
  selectedFix,
  selectedClick,
  onSection,
  onClearSection,
  onClick,
  onFix,
}: ToolbarProps) {
  const sectionAvailable = page.sections.length > 0;

  return (
    <div
      role="group"
      aria-label="Page inspection controls"
      className={cx(
        "flex flex-wrap items-center gap-2 border-b border-line px-3 py-2",
        "lg:flex-nowrap lg:gap-3",
      )}
    >
      {page.clicks.length > 0 && <ViewerMenu
        label="Jump to a click"
        className="shrink-0"
        emptyReason={noClicksMessage(report)}
        items={page.clicks.map((click) => ({
          key: String(click.index),
          label: clickLabel(click),
          selected: click.index === selectedClick,
          prefix: <OutcomeMark outcome={click.outcome} />,
          detail: `y ${click.bbox.y}px`,
          onSelect: () => onClick(click),
        }))}
      />}

      {page.fixes.length > 0 && <ViewerMenu
        label="Show fixes"
        className="shrink-0"
        emptyReason={
          report.fixes.length
            ? "No specific page location was recorded for these fixes."
            : "No fixes were reported for this store."
        }
        items={page.fixes.map((fix) => ({
          key: fix.id,
          label: fix.title,
          selected: fix.id === selectedFix?.id,
          prefix: (
            <span className="font-[600] text-accent">{fix.rank}</span>
          ),
          onSelect: () => onFix(fix),
        }))}
      />}

      <div className="order-last flex min-w-0 basis-full items-center gap-1 lg:order-none lg:flex-1 lg:basis-auto">
        {sectionAvailable ? (
          <>
            <ViewerMenu
              label="Jump to a section"
              title={section?.name ?? "Jump to a section"}
              className="min-w-0 flex-1 lg:max-w-[360px]"
              buttonClassName={cx(
                "flex min-h-10 w-full min-w-0 items-center gap-2 rounded-control border border-line",
                "px-3 text-control hover:bg-hover",
                controlFocus,
              )}
              items={page.sections.map((entry, index) => ({
                key: `${entry.idx}-${index}`,
                label: entry.name,
                selected: entry === selectedSection,
                detail: `y ${entry.bbox.y}px`,
                onSelect: () => onSection(entry),
              }))}
            >
              <Icon.target className="shrink-0 text-ink-3" />

              <span
                className={cx(
                  "min-w-0 flex-1 truncate text-left",
                  section ? "font-[600] text-ink" : "font-[500] text-ink-2",
                )}
              >
                {section?.name ?? "Jump to a section"}
              </span>
            </ViewerMenu>

            {selectedSection && (
              <button
                type="button"
                aria-label="Clear selected section"
                title="Clear selected section"
                onClick={onClearSection}
                className={cx(
                  "grid size-9 shrink-0 place-items-center rounded-control text-ink-2 hover:bg-hover hover:text-ink",
                  controlFocus,
                )}
              >
                <Icon.close />
              </button>
            )}
          </>
        ) : (
          <span className="px-3 text-annot text-ink-2">
            Section highlighting isn’t available for this page.
          </span>
        )}
      </div>

      <div
        role="group"
        aria-label="Image scale"
        className="ml-auto flex shrink-0 items-center rounded-control border border-line bg-canvas p-0.5"
      >
        {(["Fit width", "Inspect"] as const).map((label) => {
          const active = inspect === (label === "Inspect");

          return (
            <button
              key={label}
              type="button"
              aria-pressed={active}
              title={
                label === "Inspect"
                  ? "Enlarge both views and pan them together"
                  : "Fit both views to their columns"
              }
              className={cx(
                "min-h-[34px] rounded-[6px] px-3 text-control font-[600]",
                "transition-colors duration-100 motion-reduce:transition-none",
                controlFocus,
                active
                  ? "bg-accent-tint text-accent"
                  : "text-ink-2 hover:bg-hover hover:text-ink",
              )}
              onClick={() => onInspect(label === "Inspect")}
            >
              {label}
            </button>
          );
        })}
      </div>
    </div>
  );
}

interface FixBarProps {
  fix: Fix;
  located: boolean;
  onBack: () => void;
  onClose: () => void;
}

export function FixBar({ fix, located, onBack, onClose }: FixBarProps) {
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-2 border-b border-line bg-accent-tint px-4 py-2">
      <Icon.target className="shrink-0 text-accent" />

      <AudienceBadge affects={fix.affects} size="sm" />

      <div className="min-w-0 flex-1 basis-48" aria-live="polite">
        <p className="text-control font-[650] text-ink [overflow-wrap:anywhere]">
          {fix.title}
        </p>

        {!located && (
          <p className="mt-0.5 text-annot text-ink-2">
            No specific page location was recorded for this fix.
          </p>
        )}
      </div>

      <button
        type="button"
        className={cx(
          controlButton,
          "min-h-9 border-transparent bg-transparent text-accent",
        )}
        onClick={onBack}
      >
        <Icon.arrowLeft />
        Back to fixes
      </button>

      <button
        type="button"
        aria-label="Close fix inspection"
        title="Close fix inspection"
        className={cx(
          "grid size-9 shrink-0 place-items-center rounded-control text-ink-2 hover:bg-hover hover:text-ink",
          controlFocus,
        )}
        onClick={onClose}
      >
        <Icon.close />
      </button>
    </div>
  );
}

export function PaneHeadings({ view, agentNote }: { view: Viewport; agentNote?: ReactNode }) {
  return (
    <div className="grid grid-cols-[minmax(0,1fr)_80px] border-b border-line">
      <div
        className="grid min-w-0 grid-cols-2"
        style={{
          width: view.width || undefined,
          paddingInline: PANE_INSET,
          columnGap: PANE_GAP,
        }}
      >
        <div className="min-w-0 px-3 py-3">
          <div className="text-pane font-[650] text-human">
            <SideLabel side="human" />
          </div>
          <p className="mt-0.5 text-annot font-[450] text-ink-2">
            Predicted gaze (Foveacast)
          </p>
        </div>

        <div className="relative min-w-0 px-3 py-3">
          <span
            aria-hidden="true"
            className="absolute inset-y-0 -left-2 w-px bg-line"
          />
          <div className="text-pane font-[650] text-shopper">
            <SideLabel side="agent" />
          </div>
          {agentNote ?? (
            <p className="mt-0.5 text-annot font-[450] text-ink-2">
              Browser clicks
            </p>
          )}
        </div>
      </div>

      <div className="flex flex-col items-center justify-center gap-1 border-l border-line px-1 text-compact font-[600] text-ink-2">
        <Icon.map />
        <span>Page map</span>
      </div>
    </div>
  );
}

export function ViewerFooter({ legend = true, fixKey = false }: { legend?: boolean; fixKey?: boolean }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-5 gap-y-2 border-t border-line px-4 py-3">
      <p className="text-annot font-[450] text-ink-2">
        A prediction for an average viewer, not a measurement of your visitors.
      </p>

      <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
      {fixKey && (
        <span className="flex items-center gap-2 text-annot font-[500] text-ink-2">
          <span aria-hidden="true" className="size-2.5 rounded-[2px] bg-accent" />
          Fix location (page map)
        </span>
      )}
      {legend && <ul
        aria-label="Browser click outcomes"
        title="Boxes show where AI shoppers clicked. Colors indicate whether the runs succeeded or failed."
        className="flex flex-wrap items-center gap-x-5 gap-y-2 text-annot font-[500] text-ink-2"
      >
        <li className="flex items-center gap-2">
          <OutcomeMark outcome="success" />
          Successful runs
        </li>
        <li className="flex items-center gap-2">
          <OutcomeMark outcome="failure" />
          Failed runs
        </li>
        <li className="flex items-center gap-2">
          <OutcomeMark outcome="mixed" />
          Both
        </li>
      </ul>}
      </div>
    </div>
  );
}
