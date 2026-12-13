export type PipelineStage =
  | "idle"
  | "mirroring"
  | "human_eval"
  | "agent_eval"
  | "suggesting"
  | "policy"
  | "critic"
  | "applying"
  | "re_eval"
  | "accept"
  | "reject"
  | "complete";

export interface EditCard {
  id: string;
  find: string;
  replace: string;
  rationale: string;
  status: "pending" | "accepted" | "rejected" | "vetoed";
  criticScore?: number;
  affects: string[];
}

export interface IterationData {
  iteration: number;
  humanScore: number;
  agentScore: number;
  composite: number;
  accepted: boolean;
  edits: EditCard[];
  deltaHuman: number;
  deltaAgent: number;
}

export interface LoopState {
  url: string;
  currentStage: PipelineStage;
  currentIteration: number;
  maxIterations: number;
  budgetUsed: number;
  budgetTotal: number;
  timeElapsed: number;
  iterations: IterationData[];
  activeEdits: EditCard[];
  tribeData?: TribeData;
}

export const PIPELINE_STAGES: { key: PipelineStage; label: string }[] = [
  { key: "mirroring", label: "Mirror" },
  { key: "human_eval", label: "Human Scan" },
  { key: "agent_eval", label: "Agent Swarm" },
  { key: "suggesting", label: "Analysis" },
  { key: "policy", label: "Guardrails" },
  { key: "critic", label: "D1 Critic" },
  { key: "applying", label: "Apply" },
  { key: "re_eval", label: "Re-Validate" },
];

// --- TRIBE v2 brain-region data for the brain visualization ---

export interface TribeData {
  seconds: number[];
  regions: { name: string; values: number[] }[];
}

