// Shapes of web/public/data/*.json, written by web/build_data.py. Display-ready: every honesty filter
// (clean_report, tribe_series, no human score) has already been applied in Python.

export interface Box { x: number; y: number; w: number; h: number }

export interface StoreRef { slug: string; name: string; url: string; host: string }

export interface ChannelTotals {
  runs: number; successes: number; success_rate: number; median_turns: number; mean_tokens: number;
  median_seconds: number; cost_usd: number; model: string;
}

export interface Index {
  stores: StoreRef[];
  bench: { overall: { browser: ChannelTotals; mcp: ChannelTotals }; notes: string[]; source: string };
}

export interface Section { idx: number; name: string; bbox: Box }

export interface TribeRegion { name: string; values: number[] }

export interface Click {
  text: string; bbox: Box; n_clicks: number; on_success: number; on_failure: number;
  outcome: "success" | "failure" | "mixed"; section_idx: number | null; runs: string[];
}

export interface Step { n: number; channel: "browser" | "mcp"; tool: string; label: string; clicked: string; url_after: string }

export interface Run {
  id: string; task_id: string; task: string; prompt: string; channel: "browser" | "mcp"; model: string; repeat: number;
  success: boolean; failure: string | null; turns: number; tokens: number; seconds: number; cost_usd: number;
  shortest: number; checkout: string; steps: Step[];
}

export interface StoreChannel {
  runs: number; successes: number; success_rate: number; median_turns: number; mean_tokens: number;
  median_seconds: number; cost_usd: number; median_friction: number; model: string;
}

export interface BenchTask { task: string; channel: "browser" | "mcp"; expected: string; turns: number[]; outcomes: string[]; shortest: number }

export type Affects = "Both" | "Humans" | "AI shoppers" | "";

export interface Fix {
  id: string; title: string; fix: string; detail: string; affects: Affects; severity: "critical" | "warning" | "info" | "";
  priority: number; where: string; where_label: string; bbox: Box | null; evidence: { human?: string[]; agent?: string[] };
  claims: string[]; sources: string[]; verified: string | null;
}

export interface CheckoutLink { link: string; task: string; prompt: string; runs: number; successes: number }

export interface LoopMeta {
  status: "running" | "stopped";
  stop_reason: string | null;
  round: number;
  budget: { usd_used: number; usd_limit: number; agent_runs: number; elapsed_sec: number };
}

export interface Report {
  schema: string;
  store: StoreRef & { mcp_url: string };
  images: { screenshot?: string; gaze?: string; gaze_window?: string; width?: number; height?: number };
  sections: Section[];
  human: {
    has_scan: boolean; scanned_at: string | null;
    tribe: null | { seconds: number[]; regions: TribeRegion[]; stimulus: string; caption: string };
    n_findings: number;
    /** Where each human-side signal came from (meta.data_quality). The human score itself is never shown. */
    quality: null | {
      raw: { gaze: string | null; brain: string | null; scroll: string | null };
      labels: { gaze: string; brain: string; scroll: string };
    };
  };
  agent: { summary: { succeeded: number; runs: number }; clicks: Click[]; click_steps: number; runs: Run[]; n_findings: number };
  bench: { browser: StoreChannel | null; mcp: StoreChannel | null; tasks: BenchTask[] };
  fixes: Fix[];
  shared_count: number;
  no_shared_text: string;
  checkout_links: CheckoutLink[];
  legible: { checkout: string; plan_id: string; price: string };
  loop?: LoopMeta;
}

/** A fix that was tested by rerunning AI shoppers on edited copies of the page (web/build_proof.py). */
export interface Proof {
  source: string; fix_id: string; task: string; prompt: string; model: string;
  right_plan: string; right_price: string; picked_plan: string; picked_price: string;
  live: { wrong: number; runs: number };
  planned: { runs: number; original: number; fix: number; control: number; p_fix: number; p_control: number };
  all: { runs: number; original: number; fix: number; control: number; p_fix: number };
  fix_text: string; control_text: string;
  open_model: { moved: number; orders: number; bar: number };
  mcp: { right: number; runs: number };
  images: { before: string; after: string };
}

/** web/public/data/bilt.json: the pay-with-Bilt benchmark (bench/results/bilt-*.json), built by build_data.py. */
export interface BiltTask { task: string; prompt: string; expected_price: string; runs: number; successes: number; turns: number[]; shortest: number; tools: string[] }
export interface Bilt {
  model: string;
  date: string;
  overall: { runs: number; successes: number; median_turns: number; mean_tokens: number; median_seconds: number; cost_usd: number };
  stores: Record<string, BiltTask[]>;
  setup: { store_mcp: string; member_mcp: string };
  source: string;
  gaps: string;
}
