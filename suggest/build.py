"""One command -> suggestions.json for a page: human findings + agent findings, merged.

Each side's findings come from its own pipeline:
  human  human_findings.json (written by the human scan: human/findings.py)
  agent  bench runs (bench/findings.py bench_findings) + optional brain hero (brain_findings)

    python -m suggest.build --page https://glowup-fitness.whop.site/ \
        [--human-findings human_findings.json] [--bench-dir test_output/bench/<run> ...] \
        [--brain result.json --brain-snapshot snapshot.json --expected-choice B] [--verification v.json] \
        --out suggestions.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from suggest.merge import build_report, page_key
from suggest.schema import Finding


def _load(p: str | Path | None):
    return json.loads(Path(p).read_text()) if p else None


def agent_findings_for_page(page: str, bench_dirs: list[str], task_file: str | None = None,
                            brain: dict | None = None, brain_snapshot: dict | None = None,
                            expected_choice: str | None = None, verification: dict | None = None) -> list[Finding]:
    from bench.findings import bench_findings, brain_findings
    from bench.scan_result import load_runs
    from bench.tasks import DEFAULT_FILE, load_tasks

    tasks = {t.task_id: {"url": t.url, "prompt": t.prompt, "expected_plan": t.expected_plan}
             for t in load_tasks(Path(task_file) if task_file else DEFAULT_FILE)}
    runs = [r for d in bench_dirs for r in load_runs(d)
            if r.get("task_id") and page_key(tasks.get(r["task_id"], {}).get("url", "")) == page_key(page)]
    out = bench_findings(runs, tasks)
    if brain:
        out += brain_findings(brain, brain_snapshot, expected_choice=expected_choice, verification=verification)
    return out


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--page", required=True)
    ap.add_argument("--human-findings", help="human_findings.json from the human scan")
    ap.add_argument("--human", help="human scan_result.json; its meta.tribe_real gates TRIBE-derived findings")
    ap.add_argument("--bench-dir", action="append", default=[], help="bench output dir; repeatable")
    ap.add_argument("--task-file")
    ap.add_argument("--brain")
    ap.add_argument("--brain-snapshot")
    ap.add_argument("--expected-choice", help="label of the right option, so a brain edit counts as a fix")
    ap.add_argument("--verification", help="JSON with metric/before/after/control/n from a Claude rerun")
    ap.add_argument("--competitor-id", action="append", default=[], help="Whop store route for competitor comparison; repeatable")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    raw = _load(a.human_findings) or []
    if isinstance(raw, dict):  # a report-shaped file: {"findings": [...]}
        raw = raw.get("findings", [])
    # Same filter the report UI applies: drop low-signal detections, and TRIBE-derived ones unless TRIBE ran on
    # real data. Without --human, trust the adapter, which already drops TRIBE findings from synthetic runs.
    from human.findings import is_reportable
    scan = _load(a.human)
    tribe_real = bool(((scan or {}).get("meta") or {}).get("tribe_real")) if scan is not None else True
    raw = [d for d in raw if is_reportable(d, tribe_real=tribe_real)]
    # If the scan result has fix_hints (per-section), backfill any finding that lacks a fix.
    fix_hints: dict[int, list[str]] = {}
    if scan:
        for sec in (scan.get("scores") or {}).get("per_section") or []:
            hints = sec.get("fix_hints")
            if hints:
                fix_hints[sec["section_idx"]] = hints
    for d in raw:
        if not d.get("fix") and fix_hints:
            sec_idx = (d.get("evidence") or {}).get("section_idx")
            if sec_idx is not None and sec_idx in fix_hints:
                d["fix"] = fix_hints[sec_idx][0]
    human = [Finding.from_dict(d) for d in raw]
    # Competitor intelligence: compare target store against competitors via Whop API.
    if a.competitor_id:
        import asyncio as _asyncio

        from human.capture.whop_client import WhopPlan as _WP, WhopProduct as _WProd, WhopStore as _WS
        from human.competitor import competitor_findings, fetch_competitors

        def _store_from_scan(d: dict | None) -> _WS | None:
            if not d:
                return None
            products = []
            for p in d.get("products", []):
                plans = [_WP(**{k: v for k, v in pl.items() if k in _WP.__dataclass_fields__}) for pl in p.get("plans", [])]
                prod_kw = {k: v for k, v in p.items() if k in _WProd.__dataclass_fields__ and k != "plans"}
                products.append(_WProd(**prod_kw, plans=plans))
            store_kw = {k: v for k, v in d.items() if k in _WS.__dataclass_fields__ and k not in ("products", "reviews", "funnel_urls")}
            return _WS(**store_kw, products=products, reviews=d.get("reviews", []), funnel_urls=set(d.get("funnel_urls", [])))

        target_store = _store_from_scan(scan.get("store") if scan else None)
        if target_store:
            comp_stores = _asyncio.run(fetch_competitors(a.competitor_id))
            comp = competitor_findings(target_store, comp_stores, a.page)
            human.extend(comp)

    agent = agent_findings_for_page(a.page, a.bench_dir, a.task_file, _load(a.brain), _load(a.brain_snapshot),
                                    a.expected_choice, _load(a.verification))
    rep = build_report(a.page, human=human, agent=agent)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(rep.to_dict(), indent=2, ensure_ascii=False))
    both = sum(1 for s in rep.suggestions if len(s.affects) == 2)
    print(f"wrote {a.out}: {len(rep.suggestions)} suggestions ({both} affect both humans and agents) "
          f"from {len(human)} human + {len(agent)} agent findings")


if __name__ == "__main__":
    main()
