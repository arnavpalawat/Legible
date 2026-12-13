"use client";

import { motion } from "framer-motion";
import { PIPELINE_STAGES, type PipelineStage } from "../lib/mock-data";

interface PipelineStripProps {
  currentStage: PipelineStage;
}

const SPRING = { type: "spring" as const, stiffness: 380, damping: 32 };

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
            <li key={stage.key} className="relative flex items-center gap-3 h-8 px-2 -mx-2" aria-current={isActive ? "step" : undefined}>
              {/* One highlight that slides from step to step. */}
              {isActive && <motion.span layoutId="pipeline-active" className="absolute inset-0 rounded-md bg-raised" transition={SPRING} />}
              <span className="relative fig text-[11px] text-muted w-4">{String(i + 1).padStart(2, "0")}</span>
              <span className="relative w-2 h-2 shrink-0">
                <motion.span
                  className={`absolute inset-0 rounded-full ${isActive ? "bg-accent" : isPast ? "bg-text2" : "border border-line2"}`}
                  initial={false}
                  animate={{ scale: isActive ? 1.25 : 1 }}
                  transition={SPRING}
                />
                {isActive && (
                  <motion.span
                    className="absolute inset-0 rounded-full border border-accent"
                    animate={{ scale: [1, 2.6], opacity: [0.7, 0] }}
                    transition={{ duration: 1.4, repeat: Infinity, ease: "easeOut" }}
                  />
                )}
              </span>
              <span
                className={`relative whitespace-nowrap transition-colors duration-300 ${
                  isActive ? "text-text font-medium" : isPast ? "text-text2" : "text-muted"
                }`}
              >
                {stage.label}
              </span>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
