import {
  memo,
  useCallback,
  useState,
  type ReactNode,
} from "react";
import { assetUrl } from "../../data";
import type { Box, Report, Section } from "../../types";
import { cx, Skeleton } from "../ui";
import { ClickAnnotation, Highlight } from "./Annotations";
import {
  hasDirectPlanNavigation,
  hasRecordedClicks,
  intersectsRange,
  noClicksMessage,
  PANE_GAP,
  PANE_INSET,
  scaledBox,
  sourceRange,
  type LocatedClick,
  type PageModel,
  type Viewport,
} from "./geometry";
import { controlFocus } from "./ViewerMenu";

type AssetStatus = "loading" | "ready" | "error";

interface PageImageProps {
  src: string;
  alt: string;
  width: number;
  height: number;
  dimmed?: boolean;
  onStatus: (status: AssetStatus) => void;
}

const PageImage = memo(function PageImage({
  src,
  alt,
  width,
  height,
  dimmed = false,
  onStatus,
}: PageImageProps) {
  return (
    <img
      src={src}
      alt={alt}
      width={width}
      height={height}
      draggable={false}
      decoding="async"
      loading="eager"
      onLoad={() => onStatus("ready")}
      onError={() => onStatus("error")}
      className={cx(
        "pointer-events-none absolute inset-0 block size-full select-none",
        dimmed && "opacity-30",
      )}
    />
  );
});

interface ImageState {
  status: AssetStatus;
  attempt: number;
  onStatus: (status: AssetStatus) => void;
  retry: () => void;
}

function useImageState(): ImageState {
  const [status, setStatus] = useState<AssetStatus>("loading");
  const [attempt, setAttempt] = useState(0);

  const retry = useCallback(() => {
    setStatus("loading");
    setAttempt((value) => value + 1);
  }, []);

  return { status, attempt, onStatus: setStatus, retry };
}

export function usePageAssets(report: Report) {
  const gaze = useImageState();
  const screenshot = useImageState();

  return {
    gaze,
    screenshot,
    gazeAvailable: Boolean(report.images.gaze) && gaze.status !== "error",
    screenshotAvailable:
      Boolean(report.images.screenshot) && screenshot.status !== "error",
  };
}

export type PageAssets = ReturnType<typeof usePageAssets>;

interface PageLayersProps {
  report: Report;
  page: PageModel;
  view: Viewport;
  assets: PageAssets;
  section: Section | null;
  fixBox: Box | null;
  selectedClick: number | null;
  emphasis: number;
  onClick: (click: LocatedClick) => void;
}

/**
 * The only scrolling element belongs to PairedViewer.
 *
 * Its inner document is wider in Inspect mode. This sticky group stays
 * horizontally registered to the viewport while both clipped image layers
 * consume the same native scrollLeft. There are no pane scroll listeners,
 * independent scrolling elements, or scroll-position feedback loops.
 */
export function PageLayers({
  report,
  page,
  view,
  assets,
  section,
  fixBox,
  selectedClick,
  emphasis,
  onClick,
}: PageLayersProps) {
  const imageWidth = page.width * view.scale;
  const imageHeight = page.height * view.scale;
  const extraWidth = Math.max(0, imageWidth - view.pane);
  const range = sourceRange(view, 1);

  const activeSection =
    section && intersectsRange(section.bbox, range) ? section : null;

  const activeFix =
    fixBox && intersectsRange(fixBox, range) ? fixBox : null;

  const clicks = page.clicks.filter(({ bbox }) =>
    intersectsRange(bbox, range),
  );

  const slug = report.store.slug;
  const gazeFile = report.images.gaze;
  const screenshotFile = report.images.screenshot;

  const screenshotSource = screenshotFile
    ? assetUrl(slug, screenshotFile)
    : null;

  const gazeSource = gazeFile ? assetUrl(slug, gazeFile) : null;

  // The signature link: the click selected on the AI shopper side is outlined at the same page
  // coordinates over the predicted gaze. It marks the location only; it is not a fixation.
  const mirrored = clicks.find((click) => click.index === selectedClick) ?? null;

  function pane(side: "human" | "agent") {
    const human = side === "human";
    const showGaze = human && assets.gazeAvailable && gazeSource;

    return (
      <div
        className="relative isolate overflow-clip bg-canvas"
        style={{ width: view.pane, height: imageHeight }}
      >
        <div
          className="absolute left-0 top-0"
          style={{
            width: imageWidth,
            height: imageHeight,
            aspectRatio: `${page.width} / ${page.height}`,
            transform: view.left
              ? `translate3d(${-view.left}px, 0, 0)`
              : undefined,
          }}
        >
          <Skeleton className="absolute inset-0 size-full rounded-none bg-hover" />

          {showGaze ? (
            <PageImage
              key={`gaze-${assets.gaze.attempt}`}
              src={gazeSource}
              alt={`Predicted gaze (Foveacast) for ${report.store.name}`}
              width={page.width}
              height={page.height}
              onStatus={assets.gaze.onStatus}
            />
          ) : screenshotSource && assets.screenshotAvailable ? (
            <PageImage
              key={`page-${assets.screenshot.attempt}`}
              src={screenshotSource}
              alt={human ? "" : `${report.store.name} store page`}
              width={page.width}
              height={page.height}
              dimmed={human}
              onStatus={assets.screenshot.onStatus}
            />
          ) : null}

          {activeSection && (
            <Highlight
              box={activeSection.bbox}
              scale={view.scale}
              kind={side}
              emphasis={activeFix ? 0 : emphasis}
            />
          )}

          {activeFix && (
            <Highlight
              box={activeFix}
              scale={view.scale}
              kind="fix"
              emphasis={emphasis}
            />
          )}

          {human && mirrored && (
            <>
              <Highlight box={mirrored.bbox} scale={view.scale} kind="human" emphasis={emphasis} />
              <span
                aria-hidden="true"
                className="pointer-events-none absolute z-20 -translate-y-full rounded-t-[4px] bg-human px-1.5 py-0.5 text-compact font-[650] whitespace-nowrap text-canvas"
                style={{
                  left: scaledBox(mirrored.bbox, view.scale).left,
                  top: scaledBox(mirrored.bbox, view.scale).top,
                }}
              >
                Same spot as the AI shopper click
              </span>
            </>
          )}

          {!human &&
            clicks.map((click) => (
              <ClickAnnotation
                key={click.index}
                click={click}
                view={view}
                selected={selectedClick === click.index}
                emphasis={emphasis}
                onSelect={onClick}
              />
            ))}
        </div>
      </div>
    );
  }

  return (
    <div
      className="relative"
      style={{
        width: view.width + extraWidth,
        height: imageHeight,
        minHeight: "100%",
      }}
    >
      <div
        className="sticky left-0 flex items-start"
        style={{
          width: view.width,
          height: imageHeight,
          paddingInline: PANE_INSET,
          gap: PANE_GAP,
        }}
      >
        {pane("human")}

        <span
          aria-hidden="true"
          className="pointer-events-none absolute inset-y-0 w-px bg-line"
          style={{ left: PANE_INSET + view.pane + PANE_GAP / 2 }}
        />

        {pane("agent")}
      </div>
    </div>
  );
}

function Note({
  children,
  side,
}: {
  children: ReactNode;
  side: "human" | "agent";
}) {
  return (
    <div
      className={cx(
        "pointer-events-auto rounded-control border border-line bg-surface",
        "px-4 py-3 text-annot text-ink shadow-sm shadow-canvas/30",
        "border-l-[3px]",
        side === "human" ? "border-l-human" : "border-l-shopper",
      )}
    >
      {children}
    </div>
  );
}

function Retry({ onClick }: { onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cx(
        "mt-2 rounded-badge text-control font-[600] text-accent hover:underline",
        controlFocus,
      )}
    >
      Try again
    </button>
  );
}

export function NoClicksNote({
  report,
  onSteps,
  inline = false,
}: {
  report: Report;
  onSteps: () => void;
  inline?: boolean;
}) {
  const recorded = hasRecordedClicks(report);
  const direct = !recorded && hasDirectPlanNavigation(report);

  if (inline) {
    return (
      <p className="mt-0.5 flex flex-wrap items-baseline gap-x-3 text-annot font-[450] text-ink-2">
        <span>
          {noClicksMessage(report)}
          {direct && " Browser runs opened the plan page directly instead."}
        </span>
        {recorded && (
          <button
            type="button"
            className={cx("rounded-badge font-[600] text-accent hover:underline", controlFocus)}
            onClick={onSteps}
          >
            View the recorded steps
          </button>
        )}
      </p>
    );
  }

  return (
    <Note side="agent">
      <p className="text-control font-[600]">
        {noClicksMessage(report)}
      </p>

      {direct && (
        <p className="mt-1 text-ink-2">
          They opened the plan page directly without clicking on this page.
        </p>
      )}

      {recorded && (
        <button
          type="button"
          className={cx(
            "mt-2 rounded-badge text-control font-[600] text-accent hover:underline",
            controlFocus,
          )}
          onClick={onSteps}
        >
          View the recorded steps
        </button>
      )}
    </Note>
  );
}

interface PageNoticesProps {
  report: Report;
  view: Viewport;
  page: PageModel;
  assets: PageAssets;
  onSteps: () => void;
}

export function PageNotices({
  report,
  view,
  assets,
}: PageNoticesProps) {
  const humanLoading =
    assets.gazeAvailable && assets.gaze.status === "loading";

  const pageLoading =
    assets.screenshotAvailable && assets.screenshot.status === "loading";

  return (
    <div
      className="pointer-events-none absolute left-0 top-0 z-20 grid grid-cols-2"
      style={{
        width: view.width,
        paddingInline: PANE_INSET,
        gap: PANE_GAP,
      }}
    >
      <div className="min-w-0 space-y-2 p-3">
        {humanLoading && (
          <span role="status" className="sr-only">
            Loading predicted gaze (Foveacast)…
          </span>
        )}

        {!assets.gazeAvailable && (
          <Note side="human">
            <p className="text-control font-[600]">
              Predicted gaze (Foveacast) is unavailable for this page.
            </p>

            {report.images.gaze && assets.gaze.status === "error" && (
              <>
                <p className="mt-1 text-ink-2">
                  The prediction image couldn’t be loaded.
                </p>
                <Retry onClick={assets.gaze.retry} />
              </>
            )}
          </Note>
        )}
      </div>

      <div className="min-w-0 space-y-2 p-3">
        {pageLoading && (
          <span role="status" className="sr-only">
            Loading the store page…
          </span>
        )}

        {!assets.screenshotAvailable && (
          <Note side="agent">
            <p className="text-control font-[600]">
              The store screenshot couldn’t be loaded.
            </p>

            {report.images.screenshot && (
              <Retry onClick={assets.screenshot.retry} />
            )}
          </Note>
        )}

      </div>
    </div>
  );
}
