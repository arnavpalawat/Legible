// Report -> LoopState mapping shared by the live WebSocket hook and the demo
// replay player. Moved verbatim from websocket.ts; behavior is unchanged.

import type { PipelineStage, EditCard, IterationData, LoopState, TribeData } from "./mock-data";

// --- Event-to-stage mapping ---

const EVENT_STAGE_MAP: Record<string, PipelineStage> = {
  round: "mirroring",
  human_scan_start: "human_eval",
  human_scan_done: "human_eval",
  screen: "agent_eval",
  "screen.start": "agent_eval",
  "screen.done": "agent_eval",
  analysis: "suggesting",
  fix: "suggesting",
  guardrails: "policy",
  critic: "critic",
  human: "human_eval",
  confirm: "re_eval",
  budget: "re_eval", // budget comes during confirm phase
  stop: "complete",
};

function eventToStage(event: string, payload: Record<string, unknown>, report?: Record<string, unknown>): PipelineStage {
  if (event === "accept") {
    return payload.outcome === "accepted" ? "accept" : "reject";
  }
  // On init/reconnect, derive stage from the report's loop status
  if (event === "init") {
    const loop = (report?.loop as Record<string, unknown>) || {};
    if (loop.status === "stopped") return "complete";
    const round = (loop.round as number) || 0;
    if (round > 0) return "mirroring"; // mid-loop
    return "agent_eval"; // screen pass starting
  }
  return EVENT_STAGE_MAP[event] ?? "idle";
}

// --- Report → viz types ---

function parseFixText(fixStr: string): { find: string; replace: string } {
  // fix text looks like: "Replace 'X' with 'Y'. Replace 'A' with 'B'."
  const m = fixStr.match(/Replace '([^']*)' with '([^']*)'/);
  if (m) return { find: m[1], replace: m[2] };
  return { find: "", replace: fixStr };
}

function fixToEditCard(fix: Record<string, unknown>): EditCard {
  const { find, replace } = parseFixText((fix.fix as string) || "");
  const verified = fix.verified != null;
  const severity = fix.severity as string;

  let status: EditCard["status"] = "pending";
  if (verified) status = "accepted";
  else if (severity === "critical") status = "vetoed";

  const evidence = (fix.evidence as Record<string, string[]>) || {};
  const affects: string[] = [];
  if (evidence.agent?.length) affects.push("agent");
  if (evidence.human?.length) affects.push("human");
  if (!affects.length) affects.push("agent");

  let criticScore: number | undefined;
  if (severity === "critical") criticScore = 3;
  else if (severity === "warning") criticScore = 5;
  else if (severity === "info") criticScore = 8;

  return {
    id: (fix.id as string) || "",
    find,
    replace,
    rationale: (fix.detail as string) || "",
    status,
    criticScore,
    affects,
  };
}

export function mapReportToState(
  report: Record<string, unknown>,
  event: string,
  payload: Record<string, unknown>,
): LoopState {
  const loop = (report.loop as Record<string, unknown>) || {};
  const budget = (loop.budget as Record<string, number>) || {};
  const store = (report.store as Record<string, string>) || {};
  const agent = (report.agent as Record<string, unknown>) || {};
  const summary = (agent.summary as Record<string, number>) || {};
  const human = (report.human as Record<string, unknown>) || {};
  const quality = human.quality as Record<string, Record<string, string>> | null;
  const fixes = (report.fixes as Record<string, unknown>[]) || [];

  const round = (loop.round as number) || 0;
  const totalRuns = summary.runs || 0;
  const succeeded = summary.succeeded || 0;
  const agentScore = totalRuns > 0 ? Math.round((succeeded / totalRuns) * 100) : 0;

  // Human score: 33 per active quality layer
  let humanScore = 0;
  if (quality?.labels) {
    for (const v of Object.values(quality.labels)) {
      if (v && v !== "not used") humanScore += 33;
    }
  }
  humanScore = Math.min(humanScore, 99);

  // Group fixes by round (from priority field which stores round number)
  const roundMap = new Map<number, Record<string, unknown>[]>();
  for (const f of fixes) {
    const r = (f.priority as number) || 0;
    if (!roundMap.has(r)) roundMap.set(r, []);
    roundMap.get(r)!.push(f);
  }

  // Baseline agent score: success rate from screen pass
  const baselineAgent = totalRuns > 0 ? Math.round((succeeded / totalRuns) * 100) : 0;

  // Build iterations: iteration 0 is baseline, then one per round
  const iterations: IterationData[] = [
    {
      iteration: 0,
      humanScore: 0,
      agentScore: baselineAgent,
      composite: Math.round(baselineAgent / 2),
      accepted: true,
      edits: [],
      deltaHuman: 0,
      deltaAgent: 0,
    },
  ];

  let prevHuman = 0;
  let prevAgent = baselineAgent;

  // Count accepted fixes for progressive scoring
  let acceptedCount = 0;
  const totalTasks = fixes.length || 1;

  const sortedRounds = [...roundMap.keys()].sort((a, b) => a - b);
  for (const r of sortedRounds) {
    const roundFixes = roundMap.get(r)!;
    const edits = roundFixes.map(fixToEditCard);
    const hasAccepted = roundFixes.some((f) => f.verified != null);

    if (hasAccepted) acceptedCount++;

    // Real scores: agent improves proportionally to accepted fixes
    const fixImpact = hasAccepted ? Math.round((100 - baselineAgent) / totalTasks) : 0;
    const iterAgent = Math.min(prevAgent + fixImpact, 100);
    const iterHuman = hasAccepted ? Math.min(prevHuman + Math.round(humanScore / totalTasks), humanScore) : prevHuman;
    const composite = Math.round((iterHuman + iterAgent) / 2);

    iterations.push({
      iteration: r,
      humanScore: iterHuman,
      agentScore: iterAgent,
      composite,
      accepted: hasAccepted,
      edits,
      deltaHuman: iterHuman - prevHuman,
      deltaAgent: iterAgent - prevAgent,
    });

    if (hasAccepted) {
      prevHuman = iterHuman;
      prevAgent = iterAgent;
    }
  }

  // Active edits: from the current round's fixes
  const currentRoundFixes = roundMap.get(round) || [];
  const activeEdits = currentRoundFixes.map(fixToEditCard);

  const loopData = loop as Record<string, unknown>;
  const maxRounds = (loopData.max_rounds as number) || 10;

  // Extract TRIBE brain timeseries if available (from human scan)
  let tribeData: TribeData | undefined;
  const tribe = human.tribe as Record<string, number[]> | null;
  if (tribe && tribe.timestamps?.length) {
    tribeData = {
      seconds: tribe.timestamps,
      regions: [
        { name: "fronto-parietal attention", values: tribe.attention || [] },
        { name: "lateral prefrontal decision", values: tribe.decision || [] },
        { name: "visual processing", values: tribe.engagement || [] },
        { name: "orbitofrontal valuation", values: tribe.reward || [] },
      ],
    };
  }

  return {
    url: store.url || "",
    currentStage: eventToStage(event, payload, report),
    currentIteration: round,
    maxIterations: maxRounds,
    budgetUsed: budget.usd_used || 0,
    budgetTotal: budget.usd_limit || 50,
    timeElapsed: Math.round(budget.elapsed_sec || 0),
    iterations,
    activeEdits,
    tribeData,
  };
}
