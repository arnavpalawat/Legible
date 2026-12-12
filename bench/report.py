"""WhopBench report: store x channel x model tables, Shopify-WebMCP style.

Per cell: success rate, median turns, friction (turns / shortest, successes only),
tokens, seconds, cost, failure classes. Writes markdown + JSON. The full run log
(runs.jsonl, with steps) stays in test_output/bench/ (gitignored); write_summary
emits the small aggregate that is committed under bench/results/ for the demo.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from statistics import mean, median

from bench.harness import short_tool_name
from bench.schema import RunResult, Task


def _store(task_id: str) -> str:
    return task_id.split("/", 1)[0]


def _med(xs):
    xs = [x for x in xs if x is not None]
    return round(median(xs), 2) if xs else None


def _cell(runs: list[RunResult]) -> dict:
    ran = [r for r in runs if r.failure != "not_exposed"]
    ok = [r for r in runs if r.success]
    return {
        "runs": len(runs),
        "successes": len(ok),
        "success_rate": round(len(ok) / len(runs), 3) if runs else None,
        "median_turns": _med([r.turns for r in ran]),
        "median_friction": _med([r.friction for r in ok]),
        "mean_tokens": round(mean(r.input_tokens + r.output_tokens for r in ran)) if ran else None,
        "median_seconds": _med([r.seconds for r in ran]),
        "cost_usd": round(sum(r.cost_usd for r in runs), 4),
        "failures": dict(Counter(r.failure for r in runs if not r.success)),
    }


def _group(runs, key) -> dict:
    out: dict = {}
    for r in runs:
        out.setdefault(key(r), []).append(r)
    return out


def summarize(runs: list[RunResult], tasks: list[Task] | None = None) -> dict:
    tasks_by_id = {t.task_id: t for t in tasks or []}
    overall = [
        {"channel": c, "model": m, **_cell(rs)}
        for (c, m), rs in sorted(_group(runs, lambda r: (r.channel, r.model)).items())
    ]
    by_store = [
        {"store": s, "channel": c, "model": m, **_cell(rs)}
        for (s, c, m), rs in sorted(_group(runs, lambda r: (_store(r.task_id), r.channel, r.model)).items())
    ]
    by_task = []
    for (tid, c, m), rs in sorted(_group(runs, lambda r: (r.task_id, r.channel, r.model)).items()):
        t = tasks_by_id.get(tid)
        wrong = []
        for r in rs:
            if r.first_wrong_step is not None and r.first_wrong_step < len(r.steps):
                s = r.steps[r.first_wrong_step]
                wrong.append(f"#{r.first_wrong_step} {short_tool_name(s.tool)}")
        by_task.append({
            "task_id": tid, "channel": c, "model": m,
            "expected": f"{t.expected_plan} {t.expected_price}".strip() if t else "",
            "shortest_turns": rs[0].shortest_turns,
            "turns": [r.turns for r in rs],
            "outcomes": ["ok" if r.success else r.failure for r in rs],
            "first_wrong_steps": wrong,
            **_cell(rs),
        })
    return {"overall": overall, "by_store": by_store, "by_task": by_task}


def _fmt(v, pct=False):
    if v is None:
        return "—"
    if pct:
        return f"{v * 100:.0f}%"
    if isinstance(v, float):
        return f"{v:.2f}"
    return str(v)


def _fails(d: dict) -> str:
    return ", ".join(f"{k} {v}" for k, v in sorted(d.items())) or "—"


def to_markdown(summary: dict, title: str = "WhopBench results", meta: dict | None = None) -> str:
    lines = [f"# {title}", ""]
    for k, v in (meta or {}).items():
        lines.append(f"- **{k}:** {v}")
    if meta:
        lines.append("")
    lines += [
        "Success first: a run counts only if it ends at the checkout for the expected plan. "
        "Friction = turns / shortest-path turns, over successful runs only (1.00 = frictionless). "
        "Tokens = input (incl. cache) + output, mean per run that reached an agent. Agents never pay.",
        "",
        "## Overall (channel x model)",
        "",
        "| channel | model | runs | success | median turns | friction | tokens | seconds | cost $ | failures |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in summary["overall"]:
        lines.append(f"| {r['channel']} | {r['model']} | {r['runs']} | {_fmt(r['success_rate'], True)} | "
                     f"{_fmt(r['median_turns'])} | {_fmt(r['median_friction'])} | {_fmt(r['mean_tokens'])} | "
                     f"{_fmt(r['median_seconds'])} | {r['cost_usd']:.2f} | {_fails(r['failures'])} |")
    lines += ["", "## By store", "",
              "| store | channel | model | runs | success | median turns | friction | tokens | seconds | cost $ | failures |",
              "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in summary["by_store"]:
        lines.append(f"| {r['store']} | {r['channel']} | {r['model']} | {r['runs']} | {_fmt(r['success_rate'], True)} | "
                     f"{_fmt(r['median_turns'])} | {_fmt(r['median_friction'])} | {_fmt(r['mean_tokens'])} | "
                     f"{_fmt(r['median_seconds'])} | {r['cost_usd']:.2f} | {_fails(r['failures'])} |")
    lines += ["", "## By task", "",
              "| task | channel | expected | shortest | turns | outcomes | friction | first wrong step |",
              "|---|---|---|---|---|---|---|---|"]
    for r in summary["by_task"]:
        lines.append(f"| {r['task_id']} | {r['channel']} | {r['expected']} | {r['shortest_turns']} | "
                     f"{', '.join(map(str, r['turns']))} | {', '.join(r['outcomes'])} | {_fmt(r['median_friction'])} | "
                     f"{'; '.join(r['first_wrong_steps']) or '—'} |")
    return "\n".join(lines) + "\n"


def write_report(runs: list[RunResult], tasks: list[Task], out_dir: Path, meta: dict | None = None) -> dict:
    """report.md + report.json (aggregates) in out_dir. runs.jsonl is written by bench.run as runs finish."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    summary = summarize(runs, tasks)
    (out_dir / "report.json").write_text(json.dumps({"meta": meta or {}, **summary}, indent=1))
    (out_dir / "report.md").write_text(to_markdown(summary, meta=meta))
    return summary


def write_summary(summary: dict, path: Path, meta: dict | None = None) -> None:
    """The small committed summary (no steps, no transcripts): <path>.md and <path>.json."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.with_suffix(".json").write_text(json.dumps({"meta": meta or {}, **summary}, indent=1))
    path.with_suffix(".md").write_text(to_markdown(summary, meta=meta))


def load_runs(path: Path) -> list[RunResult]:
    return [RunResult.from_dict(json.loads(l)) for l in Path(path).read_text().splitlines() if l.strip()]
