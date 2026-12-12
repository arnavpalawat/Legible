// A window onto one region of the store page, with the region outlined. Used to show what a fix is about.
import { assetUrl } from "../data";
import { pagePx } from "../lib";
import type { Box, Report } from "../types";
import { cx } from "./ui";

export function cropRect(box: Box, W: number, H: number, aspect: number) {
  let w = Math.min(W, Math.max(box.w + 200, (Math.min(box.h, 900) + 160) * aspect, 560));
  let h = w / aspect;
  if (h > H) {
    h = H;
    w = Math.min(W, h * aspect);
  }
  const cx = box.x + box.w / 2;
  let x = Math.min(Math.max(0, cx - w / 2), W - w);
  // tall regions: show their top, with a little context above
  let y = box.h + 120 > h ? box.y - 60 : box.y + box.h / 2 - h / 2;
  y = Math.min(Math.max(0, y), Math.max(0, H - h));
  x = Math.max(0, x);
  return { x, y, w, h };
}

export default function Crop(props: {
  report: Report;
  box: Box;
  aspect?: number;
  gaze?: boolean;
  tone: "human" | "agent" | "fg";
  className?: string;
  label?: string;
}) {
  const { report, box, aspect = 16 / 9, gaze, tone, className, label } = props;
  const { w: W, h: H } = pagePx(report);
  const r = cropRect(box, W, H, aspect);
  const src = assetUrl(report.store.slug, gaze && report.images.gaze ? report.images.gaze : (report.images.screenshot ?? "screenshot.jpg"));
  const stroke = tone === "human" ? "var(--human)" : tone === "agent" ? "var(--agent)" : "var(--fg)";
  // region clipped to the window
  const bx = Math.max(box.x, r.x);
  const by = Math.max(box.y, r.y);
  const bw = Math.min(box.x + box.w, r.x + r.w) - bx;
  const bh = Math.min(box.y + box.h, r.y + r.h) - by;
  const openBottom = box.y + box.h > r.y + r.h;

  return (
    <div
      className={cx("relative overflow-hidden rounded-[8px] bg-raise ring-1 ring-line", className)}
      style={{ aspectRatio: `${aspect}` }}
      role="img"
      aria-label={label ?? "The region of the page this fix is about"}
    >
      <img
        src={src}
        alt=""
        loading="lazy"
        draggable={false}
        className="absolute max-w-none select-none"
        style={{
          width: `${(W / r.w) * 100}%`,
          left: `${(-r.x / r.w) * 100}%`,
          top: `${(-r.y / r.h) * 100}%`,
        }}
      />
      {/* dim outside the region */}
      <div
        aria-hidden="true"
        className="absolute"
        style={{
          left: `${((bx - r.x) / r.w) * 100}%`,
          top: `${((by - r.y) / r.h) * 100}%`,
          width: `${(bw / r.w) * 100}%`,
          height: `${(bh / r.h) * 100}%`,
          boxShadow: `0 0 0 100vmax color-mix(in srgb, #000 48%, transparent)`,
          outline: `2px solid ${stroke}`,
          outlineOffset: "-1px",
          borderRadius: 6,
          borderBottomLeftRadius: openBottom ? 0 : 6,
          borderBottomRightRadius: openBottom ? 0 : 6,
          clipPath: openBottom ? "inset(-100vmax -100vmax 0 -100vmax)" : undefined,
        }}
      />
      {openBottom && (
        <div
          aria-hidden="true"
          className="absolute inset-x-0 bottom-0 h-14"
          style={{ background: "linear-gradient(to top, color-mix(in srgb, #000 60%, transparent), transparent)" }}
        />
      )}
    </div>
  );
}

/** For fixes with no location: the rule, drawn. 44 px is the WCAG 2.5.5 (AAA) target size the check uses. */
export function TapTargetDiagram({ count, className }: { count: number | null; className?: string }) {
  return (
    <div
      className={cx("relative grid place-items-center overflow-hidden rounded-[8px] bg-raise ring-1 ring-line", className)}
      style={{ aspectRatio: "16 / 9" }}
      role="img"
      aria-label="A 44 pixel target next to a smaller one"
    >
      <svg viewBox="0 0 320 180" className="h-full w-full">
        <g transform="translate(96 46)">
          <rect x="0" y="0" width="88" height="88" rx="10" fill="none" stroke="var(--fg-3)" strokeDasharray="5 5" />
          <rect x="26" y="30" width="36" height="28" rx="6" fill="var(--human)" />
          <text x="44" y="108" textAnchor="middle" fill="var(--fg-3)" fontFamily="JetBrains Mono Variable, monospace" fontSize="10">44 × 44 px</text>
        </g>
        <g transform="translate(206 76)" fontFamily="JetBrains Mono Variable, monospace" fontSize="10" fill="var(--fg-2)">
          <text x="0" y="0">{count ?? "some"} below</text>
          <text x="0" y="14">this size</text>
        </g>
      </svg>
    </div>
  );
}

/** For agent-path fixes with no location: the median steps per channel, as dots. */
export function StepsDiagram({ browser, mcp, className }: { browser: number; mcp: number; className?: string }) {
  const max = Math.max(browser, mcp, 1);
  const row = (n: number, label: string, y: number) => (
    <g transform={`translate(28 ${y})`}>
      <text x="0" y="4" fill="var(--fg-2)" fontFamily="JetBrains Mono Variable, monospace" fontSize="10">{label}</text>
      {Array.from({ length: Math.ceil(n) }, (_, i) => (
        <circle key={i} cx={70 + i * (210 / max)} cy="0" r="7" fill="var(--agent)" opacity={i < Math.floor(n) ? 1 : 0.4} />
      ))}
      <text x={78 + Math.ceil(n) * (210 / max)} y="4" fill="var(--fg)" fontFamily="JetBrains Mono Variable, monospace" fontSize="10">{n}</text>
    </g>
  );
  return (
    <div
      className={cx("relative overflow-hidden rounded-[8px] bg-raise ring-1 ring-line", className)}
      style={{ aspectRatio: "16 / 9" }}
      role="img"
      aria-label={`Median steps to checkout: browser ${browser}, MCP ${mcp}`}
    >
      <svg viewBox="0 0 320 180" className="h-full w-full">
        {row(browser, "browser", 72)}
        {row(mcp, "mcp", 112)}
      </svg>
    </div>
  );
}
