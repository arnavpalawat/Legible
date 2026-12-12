// Predicted brain-region activity over the scroll (TRIBE v2), as small multiples: one row per region, one
// shared time axis, one shared scale. A model prediction for an average viewer, not a brain measurement.
import { useState } from "react";
import type { Report } from "../types";

const W = 640;
const ROW = 64;

export default function TribeChart({ tribe }: { tribe: NonNullable<Report["human"]["tribe"]> }) {
  const [hover, setHover] = useState<number | null>(null);
  const { seconds, regions } = tribe;
  const lo = Math.min(...regions.flatMap((r) => r.values));
  const hi = Math.max(...regions.flatMap((r) => r.values));
  const span = Math.max(Math.abs(lo), Math.abs(hi)) || 1;
  const x = (i: number) => (seconds.length > 1 ? (i / (seconds.length - 1)) * W : W / 2);
  const y = (v: number) => ROW / 2 - (v / span) * (ROW / 2 - 6);

  return (
    <figure className="min-w-0">
      <div
        className="relative"
        onPointerLeave={() => setHover(null)}
        onPointerMove={(e) => {
          const svg = e.currentTarget.querySelector("svg");
          if (!svg) return;
          const r = svg.getBoundingClientRect();
          const i = Math.round(((e.clientX - r.left) / r.width) * (seconds.length - 1));
          setHover(i >= 0 && i < seconds.length ? i : null);
        }}
      >
        {regions.map((reg) => {
          const [name, parts] = reg.name.includes("(") ? [reg.name.split(" (")[0], reg.name.split(" (")[1].replace(")", "")] : [reg.name, ""];
          const d = reg.values.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join("");
          return (
            <div key={reg.name} className="grid grid-cols-[minmax(0,15rem)_1fr_4.5rem] items-center gap-6 border-t border-line py-2">
              <div className="min-w-0">
                <p className="truncate text-ui text-fg">{name}</p>
                {parts && <p className="truncate font-mono text-[12px] text-fg-3">{parts}</p>}
              </div>
              <svg viewBox={`0 0 ${W} ${ROW}`} preserveAspectRatio="none" className="h-16 w-full overflow-visible" aria-hidden="true">
                <line x1="0" x2={W} y1={ROW / 2} y2={ROW / 2} stroke="var(--line-2)" strokeDasharray="2 4" vectorEffect="non-scaling-stroke" />
                <path d={d} fill="none" stroke="var(--human)" strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" vectorEffect="non-scaling-stroke" />
                {hover !== null && (
                  <line x1={x(hover)} x2={x(hover)} y1="0" y2={ROW} stroke="var(--fg-3)" vectorEffect="non-scaling-stroke" />
                )}
              </svg>
              <p className="tnum text-right font-mono text-mono text-fg-2">
                {hover !== null ? (reg.values[hover] >= 0 ? "+" : "") + reg.values[hover].toFixed(2) : ""}
              </p>
            </div>
          );
        })}
        <div className="grid grid-cols-[minmax(0,15rem)_1fr_4.5rem] gap-6 border-t border-line pt-2 font-mono text-[12px] text-fg-3">
          <span>{hover !== null ? `at ${seconds[hover]}s` : "z-score, 0 = this scroll’s average"}</span>
          <span className="flex justify-between">
            <span>{seconds[0]}s</span>
            <span>{seconds[seconds.length - 1]}s</span>
          </span>
          <span />
        </div>
      </div>
      <figcaption className="mt-4 max-w-[70ch] text-cap text-fg-3">{tribe.caption}</figcaption>
      <details className="mt-3 text-cap text-fg-3">
        <summary className="cursor-pointer hover:text-fg-2">Values as a table</summary>
        <table className="mt-3 w-full font-mono text-[12px]">
          <thead>
            <tr>
              <th className="py-1 pr-4 text-left font-[500]">region</th>
              {seconds.map((s) => (
                <th key={s} className="py-1 pr-2 text-right font-[500]">{s}s</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {regions.map((r) => (
              <tr key={r.name} className="border-t border-line">
                <td className="py-1 pr-4">{r.name.split(" (")[0]}</td>
                {r.values.map((v, i) => (
                  <td key={i} className="tnum py-1 pr-2 text-right">{v.toFixed(2)}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </figure>
  );
}
