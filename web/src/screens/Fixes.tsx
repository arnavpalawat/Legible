import { useEffect, useRef } from "react";
import { EvidenceSource, evidenceSentence, FixVisual } from "../components/FixVisual";
import { AffectsChip, cx, Empty, More, ScreenTitle } from "../components/ui";
import { actionFor, claimLabel, CLAIM_LABEL, evidenceLines, openModel, plainTitle, rankFixes } from "../lib";
import { useApp } from "../state";
import type { Fix, Report } from "../types";

function Details({ fix }: { fix: Fix; report: Report }) {
  const { go, setFocus } = useApp();
  const lines = evidenceLines(fix);
  return (
    <More summary="Evidence and details" className="mt-6">
      <div className="max-w-[64ch] space-y-5">
        {plainTitle(fix) !== fix.title && (
          <p className="font-mono text-mono text-fg-2">
            <span className="text-fg-3">technical finding: </span>
            {fix.title}
          </p>
        )}
        <p className="text-ui text-fg-2">{openModel(fix.detail)}</p>
        {lines.length > 0 && (
          <ul className="space-y-2">
            {lines.map((l, i) => (
              <li key={i} className="grid grid-cols-[auto_1fr] gap-3 text-ui">
                <span className={cx("mt-2 size-1.5 rounded-full", l.side === "agent" ? "bg-agent" : "bg-human")} />
                <span className="text-fg-2">
                  {l.source && <span className="text-fg">{l.source}: </span>}
                  {l.text}
                </span>
              </li>
            ))}
          </ul>
        )}
        {fix.fix && fix.fix !== actionFor(fix) && (
          <p className="text-ui text-fg-2">
            <span className="text-fg">General advice for this kind of issue: </span>
            {fix.fix}
          </p>
        )}
        <p className="font-mono text-mono text-fg-3">
          {fix.claims.map((c) => (c === "prediction" ? claimLabel({ ...fix, claims: [c] }) : (CLAIM_LABEL[c] ?? c))).join(", ")}
          {fix.where_label ? `, ${fix.where_label}` : ""}
          {fix.verified ? `, verified: ${fix.verified}` : ""}
        </p>
        {fix.bbox && (
          <button
            type="button"
            onClick={() => {
              setFocus({ kind: "fix", fixId: fix.id });
              go("page");
            }}
            className="inline-flex h-10 items-center rounded-full px-4 text-ui font-[550] text-fg ring-1 ring-line-2 transition-colors hover:bg-hover"
          >
            Show it on the page
          </button>
        )}
      </div>
    </More>
  );
}

function FixRow({ fix, report, rank, lead, selected }: { fix: Fix; report: Report; rank: number; lead?: boolean; selected?: boolean }) {
  const ref = useRef<HTMLElement>(null);
  useEffect(() => {
    if (selected) ref.current?.scrollIntoView({ block: "center" });
  }, [selected]);
  const action = actionFor(fix);

  return (
    <article
      ref={ref}
      id={`fix-${fix.id}`}
      aria-labelledby={`fix-${fix.id}-title`}
      className={cx(
        "grid gap-8 lg:grid-cols-12 lg:gap-12",
        lead ? "items-center" : "items-start border-t border-line pt-12",
      )}
    >
      <FixVisual fix={fix} report={report} className={lead ? "lg:col-span-7" : "lg:col-span-5"} />
      <div className={lead ? "lg:col-span-5" : "lg:col-span-7"}>
        <p className="font-mono text-mono text-fg-3">
          <span className="tnum text-fg">{rank}</span> of {report.fixes.length}
          {lead && ", fix this first"}
        </p>
        <h2
          id={`fix-${fix.id}-title`}
          className={cx("mt-3 font-[600] text-fg", lead ? "text-h2" : "text-h3 lg:text-[26px] lg:leading-[32px] lg:tracking-[-0.025em]")}
        >
          {plainTitle(fix)}
        </h2>
        <div className="mt-4 flex flex-wrap items-center gap-3">
          <AffectsChip affects={fix.affects} />
          <EvidenceSource fix={fix} />
        </div>
        <p className="mt-4 max-w-[54ch] text-body text-fg-2">{evidenceSentence(fix)}</p>
        {action && <p className="mt-2 max-w-[54ch] text-body text-fg">{action}</p>}
        <Details fix={fix} report={report} />
      </div>
    </article>
  );
}

export default function Fixes() {
  const { report, fixId } = useApp();
  if (!report) return null;
  const fixes = rankFixes(report.fixes);

  return (
    <div>
      <ScreenTitle title="Fixes, ranked.">
        One list for both visitors. Ranked by severity, by who it affects, and by how strong the evidence is:
        measured in runs beats a model prediction beats a page rule.
      </ScreenTitle>
      {report.shared_count === 0 && report.no_shared_text && (
        <p className="shell mt-6 font-mono text-mono text-fg-3">{report.no_shared_text.toLowerCase()}</p>
      )}

      <div className="shell mt-14 space-y-12">
        {fixes.length === 0 ? (
          <Empty title="No fixes were reported for this store." />
        ) : (
          fixes.map((f, i) => (
            <FixRow key={f.id} fix={f} report={report} rank={i + 1} lead={i === 0} selected={fixId === f.id} />
          ))
        )}
      </div>
    </div>
  );
}
