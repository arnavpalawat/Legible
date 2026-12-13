"use client";

interface HeaderProps {
  url: string;
  stage: string;
  connected?: boolean;
}

const stageLabels: Record<string, string> = {
  idle: "Waiting",
  mirroring: "Mirroring page",
  human_eval: "Human scan running",
  agent_eval: "Agent swarm active",
  suggesting: "Analyzing findings",
  policy: "Checking guardrails",
  critic: "D1 critic review",
  applying: "Applying fix",
  re_eval: "Re-validating",
  accept: "Fix accepted",
  reject: "Fix rejected",
  complete: "Complete",
};

export default function Header({ url, stage, connected = false }: HeaderProps) {
  const isActive = connected && stage !== "idle" && stage !== "complete";
  const dot = !connected ? "bg-line2" : stage === "complete" ? "bg-ok" : "bg-accent";

  return (
    <div className="flex items-center justify-between gap-6 h-8 px-1">
      <div className="flex items-baseline gap-3 min-w-0">
        <span className="text-[15px] font-medium tracking-[-0.01em] shrink-0">
          Legible<span className="text-accent">.</span>
        </span>
        <span className="text-text2 shrink-0">RL loop</span>
        <span className="fig text-[12px] text-muted truncate">{url || "No store yet"}</span>
      </div>
      <div className="flex items-center gap-2 shrink-0">
        <span className={`w-1.5 h-1.5 rounded-full ${dot} ${isActive ? "live-dot" : ""}`} />
        <span className={connected ? "text-text2" : "text-muted"}>
          {stageLabels[stage] || stage.replace(/_/g, " ")}
        </span>
      </div>
    </div>
  );
}
