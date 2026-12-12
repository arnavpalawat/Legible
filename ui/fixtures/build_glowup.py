"""Rebuild the glowup fixture folder for the report UI from real bench runs.

    .venv/bin/python -m ui.fixtures.build_glowup --bench-dir test_output/bench/20261212-011227 \
        --bench-dir test_output/bench/20261212-011012 [--human scan_result.json] [--human-findings human_findings.json]

Writes ui/fixtures/glowup/{agent_scan_result.json, screenshot.png, suggestions.json}. Paths inside the JSON are
rewritten to be relative (screenshot -> screenshot.png, run snapshots -> relative to the repo root).
"""

from __future__ import annotations

import argparse
import json
import shutil
from dataclasses import asdict
from pathlib import Path

from bench.scan_result import build_agent_scan_result, load_runs
from bench.tasks import load_tasks
from human.findings import is_reportable
from suggest.build import agent_findings_for_page
from suggest.merge import build_report, page_key
from suggest.schema import Finding

ROOT = Path(__file__).resolve().parents[2]
PAGE = "https://glowup-fitness.whop.site/"


def _rel(p: str) -> str:
    """Absolute bench paths -> relative to the repo root (bench output always lives under test_output/)."""
    i = p.find("test_output/")
    return p[i:] if i >= 0 else p


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bench-dir", action="append", required=True)
    ap.add_argument("--human", help="human scan_result.json for this page (copied in, sections matched)")
    ap.add_argument("--human-findings", help="human_findings.json from the human scan")
    ap.add_argument("--out", default=str(ROOT / "ui" / "fixtures" / "glowup"))
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)

    tasks = {t.task_id: asdict(t) for t in load_tasks()}
    runs = [r for d in a.bench_dir for r in load_runs(d)]
    runs = [r for r in runs if page_key(tasks.get(r["task_id"], {}).get("url", "")) == page_key(PAGE)]

    human = json.loads(Path(a.human).read_text()) if a.human else None
    if human:
        (out / "scan_result.json").write_text(json.dumps(human, indent=2, ensure_ascii=False))
        for overlay in sorted(Path(a.human).parent.glob("fullpage_overlay_*.png")):  # predicted-gaze heatmaps
            shutil.copy2(overlay, out / overlay.name)
    scan = build_agent_scan_result(runs, PAGE, task_urls={k: v["url"] for k, v in tasks.items()}, human_scan=human)
    # The screenshot path is relative to the canonical snapshot's folder: find that snapshot and copy its image.
    shot = scan["capture"].get("screenshot_path")
    for r in runs:
        for s in r.get("steps") or []:
            snap = s.get("snapshot")
            if snap and shot and (Path(snap).parent / shot).exists():
                shutil.copy2(Path(snap).parent / shot, out / "screenshot.png")
                break
        else:
            continue
        break
    scan["capture"]["screenshot_path"] = "screenshot.png"
    for run in scan["runs"]:
        for st in run["steps"]:
            st["snapshot"] = _rel(st["snapshot"])
    (out / "agent_scan_result.json").write_text(json.dumps(scan, indent=2, ensure_ascii=False))

    raw = json.loads(Path(a.human_findings).read_text()) if a.human_findings else []
    raw = raw.get("findings", []) if isinstance(raw, dict) else raw
    # Same rules as the report page: no LOW_SIGNAL detections, no TRIBE findings unless TRIBE ran on real data.
    tribe_real = ((human or {}).get("meta") or {}).get("tribe_real") is True
    raw = [d for d in raw if is_reportable(d, tribe_real=tribe_real)]
    report = build_report(PAGE, [Finding.from_dict(d) for d in raw], agent_findings_for_page(PAGE, a.bench_dir))
    rep = report.to_dict()
    for f in rep["findings"]:
        f["evidence"].pop("snapshot", None)
    (out / "suggestions.json").write_text(json.dumps(rep, indent=2, ensure_ascii=False))
    print(f"wrote {out}: {len(scan['runs'])} runs, {len(scan['clicks'])} clicked elements, "
          f"{len(rep['suggestions'])} suggestions")


if __name__ == "__main__":
    main()
