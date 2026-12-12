import { actionFor, claimLabel, evidenceLines, openModel, strongestClaim } from "../lib";
import type { Fix, Report } from "../types";
import Crop, { StepsDiagram, TapTargetDiagram } from "./Crop";
import { cx } from "./ui";

const toneOf = (f: Fix): "human" | "agent" | "fg" =>
  f.affects === "Humans" ? "human" : f.affects === "AI shoppers" ? "agent" : "fg";

/** The picture a fix leads with: its page region, or a diagram when it has no location. */
export function FixVisual({ fix, report, className }: { fix: Fix; report: Report; className?: string }) {
  if (fix.bbox) {
    const gaze = fix.sources.includes("foveacast");
    return (
      <Crop
        report={report}
        box={fix.bbox}
        gaze={gaze}
        tone={toneOf(fix)}
        className={className}
        label={`${fix.where_label || "The region"} of the ${report.store.name} page${gaze ? ", with predicted gaze" : ""}`}
      />
    );
  }
  if (fix.sources.includes("bench") && report.bench.browser && report.bench.mcp) {
    return <StepsDiagram browser={report.bench.browser.median_turns} mcp={report.bench.mcp.median_turns} className={className} />;
  }
  const m = fix.detail.match(/^(\d+) interactive elements? (?:has|have)/);
  if (/tap target/i.test(fix.title)) return <TapTargetDiagram count={m ? Number(m[1]) : null} className={className} />;
  return (
    <div
      className={cx("grid place-items-center rounded-[8px] bg-raise font-mono text-mono text-fg-3 ring-1 ring-line", className)}
      style={{ aspectRatio: "16 / 9" }}
    >
      whole page
    </div>
  );
}

/** Where the evidence came from, in plain words, colored by whose evidence it is. */
export function EvidenceSource({ fix }: { fix: Fix }) {
  const claim = strongestClaim(fix);
  const side = fix.evidence.agent?.length ? "agent" : "human";
  return (
    <span className={cx("font-mono text-mono", claim === "heuristic" ? "text-fg-3" : side === "agent" ? "text-agent" : "text-human")}>
      {claimLabel(fix)}
    </span>
  );
}

export function evidenceSentence(fix: Fix): string {
  // TRIBE findings name cortical regions; the owner gets what kind of evidence it is, the regions stay in details
  // a fix tested by a rerun: lead with the rerun's result (its sentence-splitting breaks on the quoted edit)
  const rerun = fix.verified?.split("): ").pop();
  if (rerun && /before/.test(rerun))
    return `Rerun with Claude on static copies of the page, wrong-plan rate: ${rerun}.`;
  if (/^Predicted activity:/i.test(fix.title))
    return "A model prediction of brain-region activity (TRIBE) for an average viewer, not a measurement of your visitors.";
  const sentences = fix.detail.match(/[^.!?]+(?:\.\d+[^.!?]*)*[.!?]+/g)?.map((x) => x.trim()) ?? [];
  const claim = strongestClaim(fix);
  const own =
    claim === "prediction"
      ? sentences.find((x) => /predicted gaze/i.test(x))
      : sentences.find((x) => x !== actionFor(fix));
  if (own) return openModel(own);
  const first = evidenceLines(fix)[0];
  return first ? first.text.replace(/\.?$/, ".") : "";
}
