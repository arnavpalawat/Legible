import {
  useLayoutEffect,
  useMemo,
  useRef,
  type KeyboardEvent,
  type PointerEvent,
} from "react";
import { cx, useReducedMotion } from "../ui";
import {
  clamp,
  clickLabel,
  type LocatedClick,
  type LocatedFix,
  type PageModel,
  type Viewport,
} from "./geometry";
import { outcomeBackground, OutcomeMark } from "./Annotations";
import ViewerMenu, { controlFocus } from "./ViewerMenu";
import type { JumpTo } from "./useViewport";

type Marker =
  | { kind: "click"; y: number; record: LocatedClick }
  | { kind: "fix"; y: number; record: LocatedFix };

interface MarkerGroup {
  start: number;
  end: number;
  markers: Marker[];
}

interface SectionMapProps {
  page: PageModel;
  view: Viewport;
  scrollId: string;
  jump: JumpTo;
  emphasis: number;
  onClick: (click: LocatedClick) => void;
  onFix: (fix: LocatedFix) => void;
}

function groupMarkers(markers: Marker[], height: number, sourceHeight: number) {
  const groups: MarkerGroup[] = [];

  for (const marker of [...markers].sort((a, b) => a.y - b.y)) {
    const y = clamp((marker.y / sourceHeight) * height, 0, height);
    const last = groups[groups.length - 1];

    if (last && y - last.end < 24) {
      last.end = y;
      last.markers.push(marker);
    } else {
      groups.push({ start: y, end: y, markers: [marker] });
    }
  }

  return groups;
}

function markerLabel(marker: Marker) {
  return marker.kind === "click"
    ? clickLabel(marker.record)
    : marker.record.title;
}

function markerKey(marker: Marker) {
  return marker.kind === "click"
    ? `click-${marker.record.index}`
    : `fix-${marker.record.id}`;
}

function MarkerGlyph({ marker }: { marker: Marker }) {
  return (
    <span
      aria-hidden="true"
      className={cx(
        "absolute left-1/2 top-1/2 size-2.5 -translate-x-1/2 -translate-y-1/2",
        "ring-2 ring-surface",
        marker.kind === "fix"
          ? "rounded-[2px] bg-accent"
          : cx("rounded-full", outcomeBackground[marker.record.outcome]),
      )}
    />
  );
}

interface MarkerLaneProps {
  groups: MarkerGroup[];
  lane: "click" | "fix";
  pageHeight: number;
  height: number;
  onSelect: (marker: Marker) => void;
}

function MarkerLane({
  groups,
  lane,
  pageHeight,
  height,
  onSelect,
}: MarkerLaneProps) {
  return (
    <>
      {groups.map((group) => {
        const first = group.markers[0];
        const start = Math.max(0, group.start - 12);
        const end = Math.min(height, group.end + 12);
        const style = {
          top: start,
          height: Math.max(1, end - start),
          left: lane === "fix" ? 12 : 44,
          width: 24,
        };

        const title = group.markers.map(markerLabel).join("\n");

        const glyphs = group.markers.map((marker) => (
          <span
            key={markerKey(marker)}
            className="pointer-events-none absolute inset-x-0"
            style={{
              top: clamp(
                (marker.y / pageHeight) * height - start,
                0,
                end - start,
              ),
            }}
          >
            <MarkerGlyph marker={marker} />
          </span>
        ));

        if (group.markers.length === 1) {
          return (
            <button
              key={markerKey(first)}
              type="button"
              title={title}
              aria-label={
                first.kind === "fix"
                  ? `Show fix: ${title}`
                  : `Inspect click: ${title}`
              }
              onClick={() => onSelect(first)}
              style={style}
              className={cx(
                "absolute z-20 rounded-badge hover:bg-hover",
                controlFocus,
              )}
            >
              {glyphs}
            </button>
          );
        }

        return (
          <ViewerMenu
            key={markerKey(first)}
            label={lane === "fix" ? "Choose a fix" : "Choose a click"}
            title={title}
            placement="left"
            className="absolute z-20"
            style={style}
            showChevron={false}
            buttonClassName={cx(
              "relative block size-full rounded-badge hover:bg-hover",
              controlFocus,
            )}
            items={group.markers.map((marker) => ({
              key: markerKey(marker),
              label: markerLabel(marker),
              prefix:
                marker.kind === "fix" ? (
                  <span className="font-[600] text-accent">
                    {marker.record.rank}
                  </span>
                ) : (
                  <OutcomeMark outcome={marker.record.outcome} />
                ),
              detail: `y ${marker.record.bbox.y}px`,
              onSelect: () => onSelect(marker),
            }))}
          >
            {glyphs}
          </ViewerMenu>
        );
      })}
    </>
  );
}

interface Drag {
  pointerId: number;
  offset: number;
  start: number;
  moved: boolean;
}

export default function SectionMap({
  page,
  view,
  scrollId,
  jump,
  emphasis,
  onClick,
  onFix,
}: SectionMapProps) {
  const track = useRef<HTMLDivElement>(null);
  const thumb = useRef<HTMLDivElement>(null);
  const drag = useRef<Drag | null>(null);
  const reduced = useReducedMotion();

  const height = view.height;
  const viewportHeight = view.scale ? view.height / view.scale : 0;
  const maxSourceY = Math.max(0, page.height - viewportHeight);
  const sourceTop = view.scale
    ? clamp(view.top / view.scale, 0, maxSourceY)
    : 0;

  const thumbTop = (sourceTop / page.height) * height;
  const thumbHeight = Math.min(
    height,
    (viewportHeight / page.height) * height,
  );

  const clickGroups = useMemo(
    () =>
      groupMarkers(
        page.clicks.map((record) => ({
          kind: "click" as const,
          y: record.bbox.y + record.bbox.h / 2,
          record,
        })),
        height,
        page.height,
      ),
    [height, page],
  );

  const fixGroups = useMemo(
    () =>
      groupMarkers(
        page.fixes.map((record) => ({
          kind: "fix" as const,
          y: record.bbox.y + record.bbox.h / 2,
          record,
        })),
        height,
        page.height,
      ),
    [height, page],
  );

  useLayoutEffect(() => {
    const element = thumb.current;

    if (!element || !emphasis || reduced || !element.animate) return;

    const animation = element.animate(
      [
        { boxShadow: "0 0 0 4px var(--color-accent)" },
        { boxShadow: "0 0 0 0px transparent" },
      ],
      { duration: 160, easing: "ease-out" },
    );

    return () => animation.cancel();
  }, [emphasis, reduced]);

  function getY(event: PointerEvent<HTMLDivElement>) {
    const bounds = event.currentTarget.getBoundingClientRect();

    return clamp(event.clientY - bounds.top, 0, bounds.height);
  }

  function scrub(y: number, offset: number) {
    if (!height) return;

    jump(((y - offset) / height) * page.height, {
      align: 0,
      direct: true,
    });
  }

  function onPointerDown(event: PointerEvent<HTMLDivElement>) {
    if (event.button !== 0 || !event.isPrimary || !height) return;

    event.preventDefault();
    event.currentTarget.focus({ preventScroll: true });
    event.currentTarget.setPointerCapture(event.pointerId);

    const y = getY(event);
    const center = thumbTop + thumbHeight / 2;
    const hitHeight = Math.max(32, thumbHeight);
    const onThumb = Math.abs(y - center) <= hitHeight / 2;

    drag.current = {
      pointerId: event.pointerId,
      offset: onThumb ? y - thumbTop : thumbHeight / 2,
      start: y,
      moved: false,
    };
  }

  function onPointerMove(event: PointerEvent<HTMLDivElement>) {
    const operation = drag.current;

    if (!operation || operation.pointerId !== event.pointerId) return;

    const y = getY(event);

    if (!operation.moved && Math.abs(y - operation.start) < 2) return;

    operation.moved = true;
    scrub(y, operation.offset);
  }

  function onPointerUp(event: PointerEvent<HTMLDivElement>) {
    const operation = drag.current;

    if (!operation || operation.pointerId !== event.pointerId) return;

    const y = getY(event);

    if (operation.moved) {
      scrub(y, operation.offset);
    } else if (height) {
      jump((y / height) * page.height, { align: 0.5 });
    }

    drag.current = null;

    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
  }

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (!view.scale) return;

    const line = 40 / view.scale;
    let next: number;

    switch (event.key) {
      case "Home":
        next = 0;
        break;
      case "End":
        next = maxSourceY;
        break;
      case "PageUp":
        next = sourceTop - viewportHeight;
        break;
      case "PageDown":
        next = sourceTop + viewportHeight;
        break;
      case "ArrowUp":
        next = sourceTop - line;
        break;
      case "ArrowDown":
        next = sourceTop + line;
        break;
      default:
        return;
    }

    event.preventDefault();

    jump(clamp(next, 0, maxSourceY), { align: 0, direct: true });
  }

  function select(marker: Marker) {
    if (marker.kind === "click") onClick(marker.record);
    else onFix(marker.record);
  }

  return (
    <aside
      aria-label="Page map"
      className="relative w-20 shrink-0 border-l border-line bg-surface"
    >
      <div
        className="relative"
        style={{ height: height || "100%" }}
      >
        <div
          ref={track}
          role="scrollbar"
          tabIndex={0}
          aria-label="Page position"
          aria-controls={scrollId}
          aria-orientation="vertical"
          aria-valuemin={0}
          aria-valuemax={Math.round(maxSourceY)}
          aria-valuenow={Math.round(sourceTop)}
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerCancel={() => {
            drag.current = null;
          }}
          onLostPointerCapture={() => {
            drag.current = null;
          }}
          onKeyDown={onKeyDown}
          className={cx(
            "absolute inset-0 cursor-crosshair touch-none select-none",
            "focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent",
            "active:cursor-grabbing",
          )}
        >
          <div
            aria-hidden="true"
            className="pointer-events-none absolute inset-y-0 left-3 right-3 border-x border-line bg-canvas"
          >
            {page.boundaries.map((y) => (
              <span
                key={y}
                className="absolute inset-x-1 h-px bg-line"
                style={{ top: `${(y / page.height) * 100}%` }}
              />
            ))}

            <div
              ref={thumb}
              className="absolute -inset-x-px border border-accent bg-accent-tint"
              style={{ top: thumbTop, height: thumbHeight }}
            >
              <div
                className="absolute inset-x-0 top-1/2 -translate-y-1/2"
                style={{ height: Math.max(32, thumbHeight) }}
              />
            </div>
          </div>
        </div>

        <MarkerLane
          groups={fixGroups}
          lane="fix"
          height={height}
          pageHeight={page.height}
          onSelect={select}
        />

        <MarkerLane
          groups={clickGroups}
          lane="click"
          height={height}
          pageHeight={page.height}
          onSelect={select}
        />
      </div>
    </aside>
  );
}
