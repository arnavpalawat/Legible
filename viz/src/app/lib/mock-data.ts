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
}

// Mock data: DeskTangle Supply optimization loop
export const MOCK_ITERATIONS: IterationData[] = [
  {
    iteration: 0,
    humanScore: 52,
    agentScore: 38,
    composite: 45,
    accepted: true,
    edits: [],
    deltaHuman: 0,
    deltaAgent: 0,
  },
  {
    iteration: 1,
    humanScore: 58,
    agentScore: 51,
    composite: 54.5,
    accepted: true,
    edits: [
      {
        id: "e1",
        find: "Shop kits",
        replace: "Start with the Desk Kit — $24",
        rationale: "Specific CTA with price anchoring improves both click-through and agent plan identification",
        status: "accepted",
        criticScore: 8.4,
        affects: ["human", "agent"],
      },
      {
        id: "e2",
        find: "Graphite magnetic clips that seat USB, charging and monitor cables along the edge of your desk.",
        replace: "Graphite magnetic clips that hold USB-C, Lightning, and HDMI cables flat against your desk edge — no more fishing behind the monitor.",
        rationale: "Specific cable types help agents match products; pain-point language increases human engagement",
        status: "accepted",
        criticScore: 7.9,
        affects: ["human", "agent"],
      },
    ],
    deltaHuman: 6,
    deltaAgent: 13,
  },
  {
    iteration: 2,
    humanScore: 61,
    agentScore: 58,
    composite: 59.5,
    accepted: true,
    edits: [
      {
        id: "e3",
        find: "Magnetic cable clip packs",
        replace: "What You Get",
        rationale: "Benefit-oriented heading improves scannability; agents parse simpler labels more reliably",
        status: "accepted",
        criticScore: 7.5,
        affects: ["human", "agent"],
      },
      {
        id: "e4",
        find: "Desk Kit",
        replace: "Desk Kit — Most Popular",
        rationale: "Anchoring label helps both humans and agents identify the recommended product",
        status: "accepted",
        criticScore: 8.9,
        affects: ["human", "agent"],
      },
      {
        id: "e5",
        find: "Pick the size that fits your desk.",
        replace: "Pick the kit that matches your cable count — most people start with the Desk Kit.",
        rationale: "Recommendation reduces decision friction; names the product for agent navigation",
        status: "vetoed",
        criticScore: 3.2,
        affects: ["human"],
      },
    ],
    deltaHuman: 3,
    deltaAgent: 7,
  },
  {
    iteration: 3,
    humanScore: 59,
    agentScore: 55,
    composite: 57,
    accepted: false,
    edits: [
      {
        id: "e6",
        find: "clipped and out of the way",
        replace: "every cable organized and invisible",
        rationale: "Stronger outcome language in the after card",
        status: "rejected",
        criticScore: 6.9,
        affects: ["human"],
      },
    ],
    deltaHuman: -2,
    deltaAgent: -3,
  },
  {
    iteration: 4,
    humanScore: 67,
    agentScore: 65,
    composite: 66,
    accepted: true,
    edits: [
      {
        id: "e7",
        find: "Setup guide",
        replace: "Set up in under 2 minutes",
        rationale: "Concrete time commitment lowers perceived effort; agents can extract setup duration",
        status: "accepted",
        criticScore: 8.6,
        affects: ["human", "agent"],
      },
      {
        id: "e8",
        find: "© DeskTangle Supply. Orders are unavailable.",
        replace: "© DeskTangle Supply. Questions? Live chat — avg reply: 4 min.",
        rationale: "Replaces dead-end text with actionable support info and response time",
        status: "accepted",
        criticScore: 8.1,
        affects: ["human", "agent"],
      },
    ],
    deltaHuman: 6,
    deltaAgent: 7,
  },
  {
    iteration: 5,
    humanScore: 74,
    agentScore: 72,
    composite: 73,
    accepted: true,
    edits: [
      {
        id: "e9",
        find: "Compare",
        replace: "Compare all 3 kits",
        rationale: "Descriptive nav label improves both scannability and agent section-finding accuracy",
        status: "accepted",
        criticScore: 9.1,
        affects: ["human", "agent"],
      },
    ],
    deltaHuman: 7,
    deltaAgent: 7,
  },
];

export const MOCK_ACTIVE_EDITS: EditCard[] = [
  {
    id: "e10",
    find: "A starter set for one monitor or laptop cable run.",
    replace: "Covers one monitor or laptop — a starter set for minimal setups.",
    rationale: "Lead with the use case, not the product category — clearer for both audiences",
    status: "pending",
    affects: ["human"],
  },
  {
    id: "e11",
    find: "For multi-monitor and studio setups with lots of cables.",
    replace: "Built for multi-monitor and studio rigs with 10+ cables to manage.",
    rationale: "Concrete number helps agents compare; 'rigs' resonates with studio buyers",
    status: "pending",
    affects: ["human", "agent"],
  },
];

export const PIPELINE_STAGES: { key: PipelineStage; label: string }[] = [
  { key: "mirroring", label: "Mirror" },
  { key: "human_eval", label: "Human Eval" },
  { key: "agent_eval", label: "Agent Eval" },
  { key: "suggesting", label: "Merge" },
  { key: "policy", label: "Policy" },
  { key: "critic", label: "Critic" },
  { key: "applying", label: "Apply" },
  { key: "re_eval", label: "Re-Eval" },
];

// --- TRIBE v2 brain-region data for the brain visualization ---

export interface TribeData {
  seconds: number[];
  regions: { name: string; values: number[] }[];
}

export const MOCK_TRIBE_DATA: TribeData = {
  seconds: [0, 2, 4, 6, 8, 10, 12, 14, 16, 18, 20],
  regions: [
    { name: 'fronto-parietal attention',
      values: [0.1, 0.3, 0.6, 0.8, 0.5, 0.2, -0.1, 0.3, 0.7, 0.4, 0.2] },
    { name: 'lateral prefrontal decision',
      values: [-0.2, 0.1, 0.4, 0.3, 0.6, 0.8, 0.5, 0.1, -0.1, 0.3, 0.5] },
    { name: 'visual processing',
      values: [0.8, 0.6, 0.3, 0.1, -0.2, 0.0, 0.4, 0.7, 0.9, 0.5, 0.3] },
    { name: 'orbitofrontal valuation',
      values: [-0.3, -0.1, 0.2, 0.5, 0.7, 0.4, 0.1, -0.2, 0.0, 0.6, 0.8] },
  ],
};
