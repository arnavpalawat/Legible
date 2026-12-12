import {
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type PointerEvent,
  type RefObject,
} from "react";
import { useApp } from "../../state";
import type { Report, Section } from "../../types";
import { cx, Empty, Skeleton } from "../ui";
import {
  createPageModel,
  isVisible,
  sectionAt,
  sourcePoint,
  type LocatedClick,
  type LocatedFix,
  type PageModel,
  type Viewport,
} from "./geometry";
import { useViewport } from "./useViewport";
import SectionMap from "./SectionMap";
import { ClickPopover } from "./Annotations";
import {
  NoClicksNote,
  PageLayers,
  PageNotices,
  usePageAssets,
} from "./PageLayers";
import {
  FixBar,
  PaneHeadings,
  ViewerFooter,
  ViewerToolbar,
} from "./ViewerControls";

interface ViewerProps {
  report: Report;
}

interface InstrumentProps extends ViewerProps {
  page: PageModel;
}

/**
 * Measure the actual space left by the shell, screen header, controls and
 * footer. The viewer keeps its minimum useful height on short displays.
 */
function useInstrumentHeight(
  body: RefObject<HTMLDivElement>,
  header: RefObject<HTMLDivElement>,
  footer: RefObject<HTMLDivElement>,
) {
  useLayoutEffect(() => {
    const element = body.current;
    const heading = header.current;
    const legend = footer.current;

    if (!element || !heading || !legend) return;

    let frame: number | null = null;

    function measure() {
      frame = null;
      if (!element || !legend) return;

      const top = element.getBoundingClientRect().top + window.scrollY;
      const available =
        window.innerHeight - top - legend.getBoundingClientRect().height - 18;

      const height = `${Math.max(480, Math.floor(available))}px`;

      if (element.style.height !== height) {
        element.style.height = height;
      }
    }

    function schedule() {
      if (frame === null) frame = requestAnimationFrame(measure);
    }

    measure();

    const observer = new ResizeObserver(schedule);
    observer.observe(heading);
    observer.observe(legend);

    const screen = element.parentElement?.parentElement;
    if (screen) observer.observe(screen);

    window.addEventListener("resize", schedule);
    document.fonts?.addEventListener("loadingdone", schedule);

    return () => {
      if (frame !== null) cancelAnimationFrame(frame);

      observer.disconnect();
      window.removeEventListener("resize", schedule);
      document.fonts?.removeEventListener("loadingdone", schedule);
    };
  }, [body, footer, header]);
}

function useSectionInspection(
  scroller: RefObject<HTMLDivElement>,
  page: PageModel,
  view: Viewport,
) {
  const pointer = useRef<{ x: number; y: number } | null>(null);
  const [hovered, setHovered] = useState<Section | null>(null);
  const [selected, setSelected] = useState<Section | null>(null);

  const inspect = useCallback(() => {
    const element = scroller.current;
    const cursor = pointer.current;

    if (!element || !cursor || !view.scale) {
      setHovered(null);
      return;
    }

    const bounds = element.getBoundingClientRect();

    const point = sourcePoint(
      cursor.x - bounds.left,
      cursor.y - bounds.top,
      view,
      page,
    );

    const next = point
      ? sectionAt(page.sections, point.x, point.y)
      : null;

    setHovered((previous) => (previous === next ? previous : next));
  }, [page, scroller, view]);

  // A stationary pointer can inspect a different section after scrolling.
  useLayoutEffect(() => {
    if (pointer.current) inspect();
  }, [inspect]);

  useEffect(() => {
    function moved() {
      if (pointer.current) inspect();
    }

    window.addEventListener("scroll", moved, { passive: true });

    return () => window.removeEventListener("scroll", moved);
  }, [inspect]);

  function onPointerMove(event: PointerEvent<HTMLDivElement>) {
    if (event.pointerType === "touch") return;

    pointer.current = { x: event.clientX, y: event.clientY };
    inspect();
  }

  function onPointerLeave() {
    pointer.current = null;
    setHovered(null);
  }

  function select(section: Section | null) {
    pointer.current = null;
    setHovered(null);
    setSelected(section);
  }

  return {
    section: hovered ?? selected,
    selected,
    select,
    onPointerMove,
    onPointerLeave,
  };
}

function MissingGeometry({ report }: ViewerProps) {
  const { focus, setFocus, setFixId, setRunIds, go } = useApp();

  const fix =
    focus?.kind === "fix"
      ? report.fixes.find((item) => item.id === focus.fixId)
      : null;

  return (
    <section
      aria-label="Paired page viewer"
      className="rounded-surface border border-line bg-surface"
    >
      {fix && (
        <FixBar
          fix={fix}
          located={false}
          onClose={() => setFocus(null)}
          onBack={() => {
            setFixId(fix.id);
            go("fixes");
          }}
        />
      )}

      <div className="grid min-h-[480px] grid-cols-2 divide-x divide-line">
        <div className="p-6">
          <Empty title="Predicted gaze (Foveacast) is unavailable for this page." />
        </div>

        <div className="space-y-4 p-6">
          <Empty title="The store screenshot couldn’t be loaded." />

          <NoClicksNote
            report={report}
            onSteps={() => {
              setRunIds(null);
              go("runs");
            }}
          />
        </div>
      </div>

      <ViewerFooter />
    </section>
  );
}

function Instrument({ report, page }: InstrumentProps) {
  const { focus, setFocus, setFixId, setRunIds, go } = useApp();

  const scrollId = useId();
  const instructionsId = useId();

  const header = useRef<HTMLDivElement>(null);
  const body = useRef<HTMLDivElement>(null);
  const footer = useRef<HTMLDivElement>(null);

  const [inspect, setInspect] = useState(false);
  const [openClick, setOpenClick] = useState<number | null>(null);

  useInstrumentHeight(body, header, footer);

  const {
    view,
    scroller,
    ready,
    jump,
    cancelJump,
    emphasis,
  } = useViewport(report, page, inspect);

  const inspection = useSectionInspection(scroller, page, view);
  const assets = usePageAssets(report);

  const selectedFix =
    focus?.kind === "fix"
      ? report.fixes.find((fix) => fix.id === focus.fixId) ?? null
      : null;

  const locatedFix = selectedFix
    ? page.fixes.find((fix) => fix.id === selectedFix.id) ?? null
    : null;

  const selectedClick =
    openClick === null
      ? null
      : page.clicks.find((click) => click.index === openClick) ?? null;

  // A focus request is consumed on entry or when a new request object is
  // supplied. Scroll and resize renders must never replay that request.
  useLayoutEffect(() => {
    if (!ready || !focus) return;

    cancelJump();

    if (focus.kind === "fix") {
      setOpenClick(null);

      const target = page.fixes.find((fix) => fix.id === focus.fixId);

      if (target) {
        jump(target.bbox.y, { box: target.bbox });
      }

      return;
    }

    if (focus.kind === "click") {
      const target = page.clicks.find((click) => click.index === focus.index);

      setOpenClick(target?.index ?? null);

      if (target) {
        jump(target.bbox.y, { box: target.bbox });
      }

      return;
    }

    setOpenClick(null);
    jump(focus.y, { align: 0 });
  }, [cancelJump, focus, jump, page, ready]);

  const closeClick = useCallback(
    (restoreFocus: boolean) => {
      const index = openClick;

      setOpenClick(null);

      if (focus?.kind === "click") setFocus(null);

      if (restoreFocus) {
        const element = scroller.current;

        const annotation =
          index === null
            ? null
            : element?.querySelector<HTMLButtonElement>(
                `[data-click-index="${index}"]`,
              );

        (annotation ?? element)?.focus({ preventScroll: true });
      }
    },
    [focus, openClick, scroller, setFocus],
  );

  useEffect(() => {
    if (openClick === null) return;

    function onEscape(event: KeyboardEvent) {
      if (event.key !== "Escape" || event.defaultPrevented) return;

      event.preventDefault();
      closeClick(true);
    }

    // Also handles a click selected during a jump, before its popover
    // has entered the visible source range.
    document.addEventListener("keydown", onEscape);

    return () => document.removeEventListener("keydown", onEscape);
  }, [closeClick, openClick]);

  function jumpToClick(click: LocatedClick) {
    inspection.select(null);

    if (focus?.kind === "fix") {
      // Inspecting a click does not discard the pinned recommendation.
      setOpenClick(click.index);
      jump(click.bbox.y, { box: click.bbox });
    } else {
      setFocus({ kind: "click", index: click.index });
    }
  }

  function selectAnnotation(click: LocatedClick) {
    cancelJump();

    if (openClick === click.index) {
      closeClick(true);
      return;
    }

    if (focus?.kind === "click") setFocus(null);

    setOpenClick(click.index);
  }

  function jumpToFix(fix: LocatedFix) {
    inspection.select(null);
    setOpenClick(null);
    setFixId(fix.id);
    setFocus({ kind: "fix", fixId: fix.id });
  }

  function jumpToSection(section: Section) {
    closeClick(false);
    inspection.select(section);
    jump(section.bbox.y, { box: section.bbox });
  }

  return (
    <section
      aria-label="Paired page viewer"
      className="relative min-w-0 rounded-surface border border-line bg-surface text-ink"
    >
      <div ref={header}>
        {selectedFix && (
          <FixBar
            fix={selectedFix}
            located={Boolean(locatedFix)}
            onBack={() => {
              setFixId(selectedFix.id);
              go("fixes");
            }}
            onClose={() => {
              cancelJump();
              setFocus(null);
              scroller.current?.focus({ preventScroll: true });
            }}
          />
        )}

        <ViewerToolbar
          report={report}
          page={page}
          inspect={inspect}
          onInspect={setInspect}
          section={inspection.section}
          selectedSection={inspection.selected}
          selectedFix={selectedFix}
          selectedClick={openClick}
          onSection={jumpToSection}
          onClearSection={() => inspection.select(null)}
          onClick={jumpToClick}
          onFix={jumpToFix}
        />

        <PaneHeadings
          view={view}
          agentNote={
            page.clicks.length ? undefined : (
              <NoClicksNote
                inline
                report={report}
                onSteps={() => {
                  setRunIds(null);
                  go("runs");
                }}
              />
            )
          }
        />
      </div>

      <div
        ref={body}
        className="relative grid min-h-[480px] grid-cols-[minmax(0,1fr)_80px]"
        style={{ height: "calc(100dvh - 300px)" }}
      >
        <div className="relative min-h-0 min-w-0 bg-canvas">
          <p id={instructionsId} className="sr-only">
            Scroll both page views together. Use Home, End, Page Up and Page
            Down to move through the page. Use the section, click and fix
            controls to inspect recorded locations.
            {inspect && " Scroll horizontally to pan both enlarged views."}
          </p>

          <div
            id={scrollId}
            ref={scroller}
            role="region"
            aria-label="Predicted gaze and browser clicks"
            aria-describedby={instructionsId}
            tabIndex={0}
            onPointerMove={inspection.onPointerMove}
            onPointerLeave={inspection.onPointerLeave}
            onPointerCancel={inspection.onPointerLeave}
            className={cx(
              "absolute inset-0 overflow-y-scroll overscroll-contain scroll-auto",
              "[overflow-anchor:none] [scrollbar-width:thin]",
              "focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent",
              inspect ? "overflow-x-auto" : "overflow-x-hidden",
            )}
          >
            {ready ? (
              <PageLayers
                report={report}
                page={page}
                view={view}
                assets={assets}
                section={inspection.section}
                fixBox={locatedFix?.bbox ?? null}
                selectedClick={openClick}
                emphasis={emphasis}
                onClick={selectAnnotation}
              />
            ) : (
              <div className="grid h-full grid-cols-2 gap-4 px-2">
                <Skeleton className="size-full rounded-none" />
                <Skeleton className="size-full rounded-none" />
              </div>
            )}
          </div>

          {ready && (
            <PageNotices
              report={report}
              page={page}
              view={view}
              assets={assets}
              onSteps={() => {
                setRunIds(null);
                go("runs");
              }}
            />
          )}

          {selectedClick && isVisible(selectedClick.bbox, view) && (
            <ClickPopover
              key={selectedClick.index}
              click={selectedClick}
              view={view}
              onClose={closeClick}
              onRuns={() => {
                setRunIds(selectedClick.runs);
                go("runs");
              }}
            />
          )}
        </div>

        <SectionMap
          page={page}
          view={view}
          scrollId={scrollId}
          jump={jump}
          emphasis={emphasis}
          onClick={jumpToClick}
          onFix={jumpToFix}
        />
      </div>

      <div ref={footer}>
        <ViewerFooter legend={page.clicks.length > 0} fixKey={page.fixes.length > 0} />
      </div>
    </section>
  );
}

export default function PairedViewer({ report }: ViewerProps) {
  const page = useMemo(() => createPageModel(report), [report]);

  if (!page) return <MissingGeometry report={report} />;

  return <Instrument report={report} page={page} />;
}
