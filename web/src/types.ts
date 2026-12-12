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
  priority: number; where: string; bbox: Box | null; evidence: { human?: string[]; agent?: string[] };
  claims: string[]; sources: string[]; verified: string | null;
}

export interface CheckoutLink { link: string; task: string; prompt: string; runs: number; successes: number }

export interface Report {
  schema: string;
  store: StoreRef & { mcp_url: string };
  images: { screenshot?: string; gaze?: string; gaze_window?: string; width?: number; height?: number };
  sections: Section[];
  human: {
    has_scan: boolean; scanned_at: string | null; gaze_caption: string;
    tribe: null | { seconds: number[]; regions: TribeRegion[]; stimulus: string; caption: string };
    tribe_status: string; n_findings: number;
  };
  agent: { summary: { succeeded: number; runs: number; median_turns: number | null }; clicks: Click[]; click_steps: number; runs: Run[]; n_findings: number };
  bench: { browser: StoreChannel | null; mcp: StoreChannel | null; tasks: BenchTask[] };
  fixes: Fix[];
  shared_count: number;
  no_shared_text: string;
  checkout_links: CheckoutLink[];
  legible: { checkout: string; plan_id: string; price: string };
}
