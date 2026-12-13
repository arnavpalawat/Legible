"use client";

import { PIPELINE_STAGES, type PipelineStage } from "../lib/mock-data";

interface PipelineStripProps {
  currentStage: PipelineStage;
}

export default function PipelineStrip({ currentStage }: PipelineStripProps) {
  const activeIdx = PIPELINE_STAGES.findIndex((s) => s.key === currentStage);

  return (
    <div className="flex flex-col p-4">
      <span className="label mb-2">Pipeline</span>
      <ol className="flex flex-col">
        {PIPELINE_STAGES.map((stage, i) => {
          const isActive = stage.key === currentStage;
          const isPast = i < activeIdx;
          return (
            <li key={stage.key} className="flex items-center gap-3 h-8" aria-current={isActive ? "step" : undefined}>
              <span className="fig text-[11px] text-muted w-4">{String(i + 1).padStart(2, "0")}</span>
              <span
                className={`w-2 h-2 rounded-full shrink-0 ${
                  isActive ? "bg-accent live-dot" : isPast ? "bg-text2" : "border border-line2"
                }`}
              />
              <span className={`whitespace-nowrap ${isActive ? "text-text font-medium" : isPast ? "text-text2" : "text-muted"}`}>
                {stage.label}
              </span>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
