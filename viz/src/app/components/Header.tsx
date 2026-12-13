"use client";

import { motion, AnimatePresence } from "framer-motion";

interface HeaderProps {
  url: string;
  stage: string;
  connected?: boolean;
}

const stageLabels: Record<string, string> = {
  idle: "Waiting",
  mirroring: "Mirroring page",
  human_eval: "Human scan",
  agent_eval: "Agent swarm",
  suggesting: "Analyzing",
  policy: "Guardrails",
  critic: "Critic review",
  applying: "Applying fix",
  re_eval: "Re-validating",
  accept: "Fix accepted",
  reject: "Fix rejected",
  complete: "Complete",
};

export default function Header({ url, stage, connected = false }: HeaderProps) {
  const isActive = connected && stage !== "idle" && stage !== "complete";
  const dot = !connected ? "bg-line2" : stage === "complete" || stage === "accept" ? "bg-ok" : stage === "reject" ? "bg-err" : "bg-accent";

  return (
    <div className="flex items-center justify-between gap-6 h-8 px-1">
      <div className="flex items-baseline gap-3 min-w-0">
        <span className="text-[15px] font-medium tracking-[-0.01em] shrink-0">
          Legible<span className="text-accent">.</span>
        </span>
        <span className="text-text2 shrink-0">RL loop</span>
        <span className="fig text-[12px] text-muted truncate">{url}</span>
      </div>
      <div className="flex items-center gap-2 shrink-0">
        <span className={`w-1.5 h-1.5 rounded-full transition-colors duration-300 ${dot} ${isActive ? "live-dot" : ""}`} />
        {/* The stage name rolls over when the loop moves on. */}
        <AnimatePresence mode="wait" initial={false}>
          <motion.span
            key={stage}
            initial={{ opacity: 0, y: 6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -6 }}
            transition={{ duration: 0.16 }}
            className={connected ? "text-text" : "text-muted"}
          >
            {stageLabels[stage] || stage.replace(/_/g, " ")}
          </motion.span>
        </AnimatePresence>
      </div>
    </div>
  );
}
