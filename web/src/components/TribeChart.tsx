import {
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import type { KeyboardEvent, PointerEvent } from "react";
import type { Report } from "../types";
import { cx } from "./ui";

type Tribe = NonNullable<Report["human"]["tribe"]>;

interface TribeChartProps {
  tribe: Tribe;
}

const PLOT_HEIGHT = 96;
const VERTICAL_PADDING = 8;
const AXIS_HEIGHT = 32;
const LEFT = 46;
const RIGHT = 16;
const TICK_GAP = 60;

interface Sample {
  index: number;
  second: number;
  x: number;
}

interface Trace {
  name: string;
  values: number[];
  path: string;
  isolated: { x: number; y: number }[];
}

interface ChartGeometry {
  samples: Sample[];
  ticks: Sample[];
  traces: Trace[];
  zeroY: number;
  y: (value: number) => number;
  left: number;
  right: number;
  /** Largest |z| across every region: the shared, symmetric y domain. */
  extent: number;
}

function formatZ(value: number): string {
  const formatted = value.toFixed(2);
  return formatted === "-0.00" ? "0.00" : formatted;
}

/** Keep tick labels on actual samples, including both ends of the recording. */
function selectTicks(samples: Sample[]): Sample[] {
  if (samples.length < 2) return samples;

  const first = samples[0];
  const last = samples[samples.length - 1];
  const ticks = [first];

  for (let i = 1; i < samples.length - 1; i += 1) {
    const sample = samples[i];
    const previous = ticks[ticks.length - 1];
    const labelSpace = Math.max(
      TICK_GAP,
      (String(previous.second).length + String(sample.second).length) * 4 + 16,
    );
    const endSpace = Math.max(
      TICK_GAP,
      (String(last.second).length + String(sample.second).length) * 4 + 16,
    );

    if (sample.x - previous.x >= labelSpace && last.x - sample.x >= endSpace) {
      ticks.push(sample);
    }
  }

  if (last.x - first.x >= TICK_GAP) ticks.push(last);
  return ticks;
}

function buildGeometry(tribe: Tribe, width: number): ChartGeometry | null {
  const { regions, seconds } = tribe;
  if (width <= LEFT + RIGHT || !regions.length || !seconds.length) return null;

  // Keep each sample's original index when looking up the corresponding region value.
  const times = seconds
    .map((second, index) => ({ second, index }))
    .filter(({ second }) => Number.isFinite(second))
    .sort((a, b) => a.second - b.second || a.index - b.index);

  if (!times.length) return null;

  const left = LEFT;
  const right = width - RIGHT;
  const start = times[0].second;
  const duration = times[times.length - 1].second - start;
  const samples = times.map(({ index, second }) => ({
    index,
    second,
    x: duration > 0
      ? left + ((second - start) / duration) * (right - left)
      : (left + right) / 2,
  }));

  // Use one symmetric domain for every row. Zero stays in the same position
  // even when a particular region has values on only one side of its average.
  let extent = 0;
  let hasValues = false;
  for (const region of regions) {
    for (const { index } of samples) {
      const value = region.values[index];
      if (!Number.isFinite(value)) continue;
      hasValues = true;
      extent = Math.max(extent, Math.abs(value));
    }
  }
  if (!hasValues) return null;

  const zeroY = PLOT_HEIGHT / 2;
  const halfRange = zeroY - VERTICAL_PADDING;
  const y = (value: number) => extent > 0
    ? zeroY - (value / extent) * halfRange
    : zeroY;

  const traces = regions.map(({ name, values }): Trace => {
    const commands: string[] = [];
    const isolated: Trace["isolated"] = [];
    let segmentLength = 0;
    let lastPoint: { x: number; y: number } | null = null;

    const endSegment = () => {
      if (segmentLength === 1 && lastPoint) isolated.push(lastPoint);
      segmentLength = 0;
      lastPoint = null;
    };

    for (const sample of samples) {
      const value = values[sample.index];
      if (!Number.isFinite(value)) {
        // A gap in the supplied series is not an interpolated observation.
        endSegment();
        continue;
      }
      const point = { x: sample.x, y: y(value) };
      commands.push(`${segmentLength === 0 ? "M" : "L"}${point.x},${point.y}`);
      lastPoint = point;
      segmentLength += 1;
    }
    endSegment();

    return { name, values, path: commands.join(" "), isolated };
  });

  return { samples, traces, zeroY, y, left, right, extent, ticks: selectTicks(samples) };
}

function nearestSample(samples: Sample[], x: number): number {
  let low = 0;
  let high = samples.length - 1;

  while (low < high) {
    const middle = Math.floor((low + high) / 2);
    if (samples[middle].x < x) low = middle + 1;
    else high = middle;
  }

  if (low === 0) return 0;
  return x - samples[low - 1].x <= samples[low].x - x ? low - 1 : low;
}

interface RowProps {
  trace: Trace;
  geometry: ChartGeometry;
  width: number;
  active: Sample | null;
}

function RegionRow({ trace, geometry, width, active }: RowProps) {
  const { left, right, zeroY, y, ticks, extent } = geometry;
  const value = active ? trace.values[active.index] : undefined;
  const hasValue = value !== undefined && Number.isFinite(value);

  return (
    <div className="py-3 first:pt-0">
      <div className="mb-1 flex min-h-6 items-baseline justify-between gap-3">
        <span className="min-w-0 text-data font-[550] text-ink [overflow-wrap:anywhere]">
          {trace.name}
        </span>
        <span className="shrink-0 text-data font-[600] tabular-nums text-human">
          {active && hasValue && value !== undefined ? `${formatZ(value)} z` : null}
        </span>
      </div>

      <svg
        aria-hidden="true"
        width={width}
        height={PLOT_HEIGHT}
        viewBox={`0 0 ${width} ${PLOT_HEIGHT}`}
        className="block w-full overflow-visible"
        fill="none"
      >
        {ticks.map((tick) => (
          <line
            key={tick.index}
            x1={tick.x}
            x2={tick.x}
            y1={VERTICAL_PADDING}
            y2={PLOT_HEIGHT - VERTICAL_PADDING}
            stroke="currentColor"
            className="text-line"
            strokeDasharray="2 5"
          />
        ))}

        <line
          x1={left}
          x2={right}
          y1={zeroY}
          y2={zeroY}
          stroke="currentColor"
          className="text-ink-3"
          strokeOpacity={0.55}
        />
        <text
          x={left - 8}
          y={zeroY}
          textAnchor="end"
          dominantBaseline="central"
          className="fill-current text-compact tabular-nums text-ink-3"
        >
          0
        </text>
        {extent > 0 &&
          [extent, -extent].map((bound) => (
            <g key={bound}>
              <line
                x1={left}
                x2={right}
                y1={y(bound)}
                y2={y(bound)}
                stroke="currentColor"
                className="text-line"
                strokeOpacity={0.6}
              />
              <text
                x={left - 8}
                y={y(bound)}
                textAnchor="end"
                dominantBaseline="central"
                className="fill-current text-compact tabular-nums text-ink-3"
              >
                {bound > 0 ? "+" : ""}{formatZ(bound)}
              </text>
            </g>
          ))}

        {trace.path && (
          <path
            d={trace.path}
            className="text-human"
            stroke="currentColor"
            strokeWidth={1.8}
            strokeLinecap="round"
            strokeLinejoin="round"
            vectorEffect="non-scaling-stroke"
          />
        )}
        {trace.isolated.map((point, i) => (
          <circle
            key={i}
            cx={point.x}
            cy={point.y}
            r={2.5}
            className="fill-current text-human"
          />
        ))}

        {active && (
          <>
            <line
              x1={active.x}
              x2={active.x}
              y1={0}
              y2={PLOT_HEIGHT}
              stroke="currentColor"
              className="text-ink-2"
              strokeWidth={1}
            />
            {hasValue && value !== undefined && (
              <circle
                cx={active.x}
                cy={y(value)}
                r={4}
                className="fill-human stroke-surface"
                strokeWidth={2}
              />
            )}
          </>
        )}
      </svg>
    </div>
  );
}

function TimeAxis({
  geometry,
  width,
}: {
  geometry: ChartGeometry;
  width: number;
}) {
  const { left, right, ticks } = geometry;

  return (
    <div aria-hidden="true">
      <svg
        width={width}
        height={AXIS_HEIGHT}
        viewBox={`0 0 ${width} ${AXIS_HEIGHT}`}
        className="block w-full overflow-visible"
      >
        <line x1={left} x2={right} y1={1} y2={1} stroke="currentColor" className="text-line" />
        {ticks.map((tick) => {
          const anchor = tick.x === left ? "start" : tick.x === right ? "end" : "middle";
          return (
            <g key={tick.index}>
              <line
                x1={tick.x}
                x2={tick.x}
                y1={1}
                y2={6}
                stroke="currentColor"
                className="text-ink-3"
              />
              <text
                x={tick.x}
                y={23}
                textAnchor={anchor}
                className="fill-current text-compact tabular-nums text-ink-2"
              >
                {tick.second}
              </text>
            </g>
          );
        })}
      </svg>
      <p className="text-center text-annot text-ink-2">Seconds into the scroll</p>
    </div>
  );
}

export function TribeChart({ tribe }: TribeChartProps) {
  const headingId = useId();
  const descriptionId = useId();
  const instructionsId = useId();
  const container = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  const [cursor, setCursor] = useState(0);
  const [hovered, setHovered] = useState(false);
  const [focused, setFocused] = useState(false);
  const [touchSelected, setTouchSelected] = useState(false);

  useLayoutEffect(() => {
    const node = container.current;
    if (!node) return;
    const update = () => setWidth(node.getBoundingClientRect().width);
    update();
    const observer = new ResizeObserver(update);
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  const geometry = useMemo(() => buildGeometry(tribe, width), [tribe, width]);
  const samples = geometry?.samples;
  const currentIndex = samples ? Math.min(cursor, samples.length - 1) : 0;
  const current = samples?.[currentIndex] ?? null;
  const active = hovered || focused || touchSelected ? current : null;

  const inspect = (event: PointerEvent<HTMLDivElement>) => {
    if (!samples) return;
    const rect = event.currentTarget.getBoundingClientRect();
    if (!rect.width) return;
    const x = ((event.clientX - rect.left) / rect.width) * width;
    setCursor(nearestSample(samples, x));
    if (event.pointerType === "touch") setTouchSelected(true);
    else setHovered(true);
  };

  const handleKey = (event: KeyboardEvent<HTMLDivElement>) => {
    if (!samples) return;
    let next = currentIndex;
    switch (event.key) {
      case "ArrowLeft":
      case "ArrowDown":
        next -= 1;
        break;
      case "ArrowRight":
      case "ArrowUp":
        next += 1;
        break;
      case "Home":
        next = 0;
        break;
      case "End":
        next = samples.length - 1;
        break;
      default:
        return;
    }
    event.preventDefault();
    setCursor(Math.max(0, Math.min(samples.length - 1, next)));
  };

  const valueText = current && geometry
    ? [
        `${current.second} seconds into the scroll`,
        ...geometry.traces.flatMap(({ name, values }) => {
          const value = values[current.index];
          return Number.isFinite(value) ? [`${name}: ${formatZ(value)} z`] : [];
        }),
      ].join(". ")
    : undefined;

  return (
    <section aria-labelledby={headingId} className="w-full min-w-0 pt-5 pb-2">
      <h3 id={headingId} className="text-pane font-[650] text-ink">
        Predicted brain-region activity
      </h3>
      <div id={descriptionId} className="mt-2 space-y-2 text-annot text-ink-2">
        <p>{tribe.caption}</p>
        <p><span className="font-[600] text-ink">Stimulus:</span> {tribe.stimulus}</p>
      </div>

      <div ref={container} className="mt-5 w-full min-w-0">
        {geometry && samples && current ? (
          <>
            <div className="mb-3 flex min-h-6 flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
              <p className="text-annot text-ink-2">Predicted activity (z)</p>
              <span aria-hidden="true" className="text-data font-[600] tabular-nums text-ink">
                {active ? `${active.second}s` : null}
              </span>
            </div>
            <p id={instructionsId} className="sr-only">
              Use the arrow keys to move between recorded times. Home and End move to the
              beginning and end of the scroll.
            </p>
            <div
              role="slider"
              tabIndex={0}
              aria-label="Seconds into the scroll"
              aria-describedby={`${descriptionId} ${instructionsId}`}
              aria-orientation="horizontal"
              aria-valuemin={samples[0].second}
              aria-valuemax={samples[samples.length - 1].second}
              aria-valuenow={current.second}
              aria-valuetext={valueText}
              className={cx(
                "w-full min-w-0 cursor-crosshair touch-pan-y rounded-control select-none",
                "focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-accent",
              )}
              onKeyDown={handleKey}
              onFocus={() => setFocused(true)}
              onBlur={() => { setFocused(false); setTouchSelected(false); }}
              onPointerDown={inspect}
              onPointerMove={inspect}
              onPointerLeave={() => setHovered(false)}
              onPointerCancel={() => { setHovered(false); setTouchSelected(false); }}
            >
              <div aria-hidden="true" className="divide-y divide-line">
                {geometry.traces.map((trace, index) => (
                  <RegionRow
                    key={`${trace.name}-${index}`}
                    trace={trace}
                    geometry={geometry}
                    width={width}
                    active={active}
                  />
                ))}
              </div>
              <TimeAxis geometry={geometry} width={width} />
            </div>
          </>
        ) : width > LEFT + RIGHT ? (
          <p className="text-body text-ink-2">No regional prediction is available for this store.</p>
        ) : null}
      </div>
    </section>
  );
}

export default TribeChart;
