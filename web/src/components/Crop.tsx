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
  const { report, box, gaze, tone, className, label } = props;
  const { w: W, h: H } = pagePx(report);
  const aspect = props.aspect ?? Math.min(2.6, Math.max(16 / 9, box.w / (box.h + 240)));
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
          boxShadow: `0 0 0 100vmax color-mix(in srgb, #000 ${gaze ? 22 : 44}%, transparent)`,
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

/** For fixes with no location: the rule, drawn at 2x. 44 px is the WCAG 2.5.5 (AAA) target the check uses. */
export function TapTargetDiagram({ count, className }: { count: number | null; className?: string }) {
  return (
    <div
      className={cx("flex items-center justify-center gap-10 overflow-hidden rounded-[8px] bg-raise px-8 ring-1 ring-line", className)}
      style={{ aspectRatio: "16 / 9" }}
      role="img"
      aria-label={`The 44 by 44 pixel target size, next to a smaller target. ${count ?? "Some"} elements on this page are smaller.`}
    >
      <div className="flex flex-col items-center gap-3">
        <div className="grid size-[88px] place-items-center rounded-[10px] border border-dashed border-fg-3">
          <div className="h-6 w-9 rounded-[6px] bg-human" />
        </div>
        <span className="font-mono text-mono text-fg-3">44 × 44 px, at 2×</span>
      </div>
      <p className="max-w-[16ch] text-ui text-fg-2">
        <span className="tnum block text-h2 font-[600] text-fg">{count ?? "Some"}</span>
        {count === 1 ? "element is" : "elements are"} smaller than this
      </p>
    </div>
  );
}

/** A run, or a median, as a row of step dots. Half a step shows as a half-filled dot. */
export function StepDots({ n, size = 12, gap = 6, className }: { n: number; size?: number; gap?: number; className?: string }) {
  const whole = Math.floor(n);
  const half = n - whole >= 0.5;
  return (
    <span className={cx("inline-flex items-center", className)} style={{ gap }} aria-hidden="true">
      {Array.from({ length: whole }, (_, i) => (
        <span key={i} className="shrink-0 rounded-full bg-agent" style={{ width: size, height: size }} />
      ))}
      {half && (
        <span className="shrink-0 overflow-hidden rounded-full ring-1 ring-agent ring-inset" style={{ width: size, height: size }}>
          <span className="block h-full w-1/2 bg-agent" />
        </span>
      )}
    </span>
  );
}

/** For agent-path fixes with no location: the store's median steps per channel. */
export function StepsDiagram({ browser, mcp, className }: { browser: number; mcp: number; className?: string }) {
  return (
    <div
      className={cx("flex flex-col justify-center gap-6 overflow-hidden rounded-[8px] bg-raise px-10 ring-1 ring-line", className)}
      style={{ aspectRatio: "16 / 9" }}
      role="img"
      aria-label={`Median steps to checkout on this store: browser ${browser}, store MCP ${mcp}`}
    >
      {([["browser", browser], ["store MCP", mcp]] as const).map(([label, n]) => (
        <div key={label} className="grid grid-cols-[7rem_1fr] items-center">
          <span className="font-mono text-mono text-fg-3">{label}</span>
          <span className="flex items-center gap-4">
            <StepDots n={n} size={18} gap={8} />
            <span className="tnum text-h3 font-[600] text-fg">{n}</span>
          </span>
        </div>
      ))}
      <span className="font-mono text-mono text-fg-3">median steps to a checkout link, this store</span>
    </div>
  );
}
