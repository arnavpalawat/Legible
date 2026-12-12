"""Agent scan result: pure data, no interpretation. The agent side's twin of human/output/scan_result.py.

One JSON per page with every agent measurement: how the agent's browser saw the page, every benchmark run,
where agents clicked, the agent-brain result, and scores. No diagnoses, no fixes (those come from the shared
suggestion layer, suggest/). Same conventions as the human file: bbox = {x, y, w, h} in page CSS px from a
1280px-wide capture, section_idx, ISO timestamps.

Matching up with the human scan: pass the human scan_result.json and every agent section, element and click
also gets `human_section_idx` (the human section it sits in), plus a `match` block with the section mapping.

    python -m bench.scan_result --bench-dir test_output/bench/<run> --page https://glowup-fitness.whop.site/ \
        [--brain brain_result.json] [--human human_scan_result.json] --out agent_scan_result.json
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from urllib.parse import urlsplit

from bench.to_brain import match_click, pick_decision
from suggest.merge import page_key

SCHEMA = "agent_scan_result/1.0"


def _box(b) -> dict | None:
    if b is None:
        return None
    if isinstance(b, dict):
        return {"x": b.get("x", 0), "y": b.get("y", 0), "w": b.get("w", b.get("width", 0)),
                "h": b.get("h", b.get("height", 0))}
    return {"x": b[0], "y": b[1], "w": b[2], "h": b[3]}


def _iou(a: dict | None, b: dict | None) -> float:
    if not a or not b:
        return 0.0
    x1, y1 = max(a["x"], b["x"]), max(a["y"], b["y"])
    x2, y2 = min(a["x"] + a["w"], b["x"] + b["w"]), min(a["y"] + a["h"], b["y"] + b["h"])
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    union = a["w"] * a["h"] + b["w"] * b["h"] - inter
    return inter / union if union > 0 else 0.0


def _contains_center(outer: dict | None, inner: dict | None) -> bool:
    if not outer or not inner:
        return False
    cx, cy = inner["x"] + inner["w"] / 2, inner["y"] + inner["h"] / 2
    return outer["x"] <= cx <= outer["x"] + outer["w"] and outer["y"] <= cy <= outer["y"] + outer["h"]


def _load(p: str | Path) -> dict | None:
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError, TypeError):
        return None


# ---------------------------------------------------------------------------
# Inputs
# ---------------------------------------------------------------------------


def load_runs(bench_dir: str | Path) -> list[dict]:
    """Graded runs from a bench output dir (run.json files, else runs.jsonl)."""
    d = Path(bench_dir)
    runs = [r for p in sorted(d.glob("*/*/*/r*/run.json")) if (r := _load(p))]
    if not runs and (d / "runs.jsonl").exists():
        runs = [json.loads(line) for line in (d / "runs.jsonl").read_text().splitlines() if line.strip()]
    return runs


def _snapshot_steps(runs: list[dict], page: str):
    """(run, step index, snapshot dict) for every agent action taken ON `page`."""
    key = page_key(page)
    for r in runs:
        for i, s in enumerate(r.get("steps") or []):
            if s.get("snapshot") and (snap := _load(s["snapshot"])) and page_key(snap.get("url", "")) == key:
                yield r, i, snap


# ---------------------------------------------------------------------------
# Builders
# ---------------------------------------------------------------------------


def _human_section(box: dict | None, human_sections: list[dict]) -> int | None:
    """Smallest human section that contains the box's center."""
    if not box or not human_sections:
        return None
    inside = [s for s in human_sections if s.get("bbox") and _contains_center(s["bbox"], box)]
    if not inside:
        return None
    return min(inside, key=lambda s: s["bbox"]["w"] * s["bbox"]["h"])["idx"]


def _build_capture(snap: dict | None, human_sections: list[dict]) -> dict:
    if not snap:
        return {"sections": [], "elements": [], "text_blocks": [], "screenshot_path": None, "page_size": None}
    sections = [{"idx": s["idx"], "name": s["name"], "parent": s.get("parent"), "bbox": _box(s.get("bbox")),
                 "human_section_idx": _human_section(_box(s.get("bbox")), human_sections)}
                for s in snap.get("sections", [])]
    elements, texts = [], []
    for it in snap.get("items", []):
        row = {"ref": it["ref"], "role": it.get("role", ""), "text": it.get("text", ""),
               "bbox": _box(it.get("bbox")), "section_idx": it.get("section_idx"),
               "clickable": bool(it.get("clickable")), "visible": it.get("visible", True),
               "human_section_idx": _human_section(_box(it.get("bbox")), human_sections)}
        (elements if it.get("kind", "element") == "element" else texts).append(row)
    return {"sections": sections, "elements": elements, "text_blocks": texts,
            "screenshot_path": snap.get("screenshot_path"), "page_size": snap.get("page_size")}


def _run_record(r: dict, brain_snapshot_ids: set[str]) -> dict:
    steps = r.get("steps") or []
    shortest = r.get("shortest_turns") or 0
    turns = r.get("turns") or 0
    snaps = {s.get("snapshot") for s in steps if s.get("snapshot")}
    return {
        "run_id": f"{r['task_id']}:{r['channel']}:{r['model']}:r{r.get('repeat', 0)}",
        "task_id": r["task_id"], "model": r["model"], "channel": r["channel"], "repeat": r.get("repeat", 0),
        "success": bool(r.get("success")), "failure_type": r.get("failure") or None,
        "total_steps": turns, "total_tokens": (r.get("input_tokens") or 0) + (r.get("output_tokens") or 0),
        "total_wall_ms": round((r.get("seconds") or 0) * 1000), "total_cost_usd": r.get("cost_usd") or 0.0,
        "shortest_known_path": shortest,
        "efficiency": round(min(1.0, shortest / turns), 4) if r.get("success") and turns and shortest else None,
        "first_wrong_step": r.get("first_wrong_step"),
        "has_brain_analysis": any(Path(p).stem in brain_snapshot_ids or p in brain_snapshot_ids for p in snaps),
        "checkout": r.get("checkout", ""),
        "steps": [{"n": s.get("n"), "tool": s.get("tool", ""), "url_after": s.get("url", ""),
                   "clicked_text": s.get("clicked_text", ""), "snapshot": s.get("snapshot", "")} for s in steps],
    }


def _build_clicks(runs: list[dict], page: str, canon: dict | None, human_sections: list[dict]) -> list[dict]:
    """Every click on `page`, placed on the canonical snapshot's elements (same page, same 1280px frame)."""
    canon_items = (canon or {}).get("items", [])
    agg: dict[str, dict] = {}
    for r, i, snap in _snapshot_steps(runs, page):
        step = r["steps"][i]
        # The page a click led to often names the option (".../starter-plan-cb-baf1/"); use it to tell identical
        # buttons apart, alongside the agent's own description of the element.
        segs = [x for x in urlsplit(step.get("url", "")).path.split("/") if x]
        after = segs[-1].replace("-", " ") if segs else ""  # last segment only: the store route matches the header
        ctx = [after] if after.strip() else None
        elem = str((step.get("args") or {}).get("element", ""))
        m = match_click(snap, step.get("clicked_text", ""), context=ctx, element=elem)
        own = next((it for it in snap.get("items", []) if m.ref and it["ref"] == m.ref), None)
        target = None
        if own and canon_items:  # same element in the canonical capture: best box overlap ...
            target = max(canon_items, key=lambda it: _iou(_box(it.get("bbox")), _box(own.get("bbox"))))
            if _iou(_box(target.get("bbox")), _box(own.get("bbox"))) < 0.3:
                # ... else match the click again on the canonical capture, with the same context, so identical
                # labels are still told apart (no "first item with this text")
                cm = match_click(canon, step.get("clicked_text", ""), context=ctx, element=elem)
                target = next((it for it in canon_items if cm.ref and it["ref"] == cm.ref), None)
        ref = target["ref"] if target else (m.ref or f"unmatched:{m.text or step.get('clicked_text', '')}")
        src = target or own
        row = agg.setdefault(ref, {
            "ref": ref, "text": (src or {}).get("text", m.text or step.get("clicked_text", "")),
            "bbox": _box((src or {}).get("bbox")), "section_idx": (src or {}).get("section_idx"),
            "human_section_idx": _human_section(_box((src or {}).get("bbox")), human_sections),
            "n_clicks": 0, "n_on_successful_runs": 0, "n_on_failed_runs": 0, "n_first_wrong_click": 0,
            "match_method": m.method, "runs": []})
        row["n_clicks"] += 1
        row["n_on_successful_runs" if r.get("success") else "n_on_failed_runs"] += 1
        pick = pick_decision(r)
        if r.get("failure") == "wrong_plan" and pick and pick.index == i:
            row["n_first_wrong_click"] += 1
        row["runs"].append(f"{r['task_id']}:{r['channel']}:{r['model']}:r{r.get('repeat', 0)}")
    return sorted(agg.values(), key=lambda c: -c["n_clicks"])


def _build_brain(brain: dict | None, human_sections: list[dict]) -> dict | None:
    if not brain:
        return None
    return {
        "snapshot_id": brain.get("snapshot_id"), "model": brain.get("model"), "task": brain.get("task"),
        "choice": brain.get("choice"), "runner_up": brain.get("runner_up"),
        "valid_mass": brain.get("valid_mass"), "hesitation_margin": brain.get("hesitation_margin"),
        "shuffle_gate": brain.get("shuffle_gate"), "candidates": brain.get("candidates", []),
        "elements": [{**{k: e.get(k) for k in ("ref", "kind", "section_idx", "delta_margin", "own_label", "rank",
                                                  "signal", "std_err")},
                      "bbox": _box(e.get("bbox")),
                      "human_section_idx": _human_section(_box(e.get("bbox")), human_sections)}
                     for e in brain.get("elements", [])],
        "sections": brain.get("sections", []),
        "effect_focus": brain.get("effect_focus"), "effect_hotspots": brain.get("effect_hotspots"),
        "hero": brain.get("hero"),
    }


def _channel_scores(rows: list[dict]) -> dict:
    by_task: dict[str, list[dict]] = {}
    for r in rows:
        by_task.setdefault(r["task_id"], []).append(r)
    success = [sum(x["success"] for x in rs) / len(rs) for rs in by_task.values()]
    eff = [x["efficiency"] for x in rows if x["efficiency"] is not None]
    avg_s = sum(success) / len(success) if success else 0.0
    avg_e = sum(eff) / len(eff) if eff else 0.0
    return {"runs": len(rows), "avg_success_rate": round(avg_s, 4), "avg_efficiency": round(avg_e, 4),
            "agent_score": round((0.7 * avg_s + 0.3 * avg_e) * 100, 1),
            "median_turns": median(x["total_steps"] for x in rows) if rows else None,
            "failures": {k: sum(1 for x in rows if x["failure_type"] == k)
                         for k in sorted({x["failure_type"] for x in rows if x["failure_type"]})}}


def _build_scores(run_rows: list[dict], clicks: list[dict], capture: dict, brain: dict | None) -> dict:
    per_channel_model: dict[str, dict] = {}
    for ch in sorted({r["channel"] for r in run_rows}):
        for model in sorted({r["model"] for r in run_rows if r["channel"] == ch}):
            per_channel_model[f"{ch}:{model}"] = _channel_scores(
                [r for r in run_rows if r["channel"] == ch and r["model"] == model])
    # Playbook §3: agent_score from the MCP channel, best model; fall back to the best channel/model we have.
    mcp = {k: v for k, v in per_channel_model.items() if k.startswith("mcp:")}
    head = max((mcp or per_channel_model).items(), key=lambda kv: kv[1]["agent_score"], default=(None, None))
    brain_by_sec: dict[int, float] = {}
    for e in (brain or {}).get("elements", []):
        if e.get("section_idx") is not None and e.get("signal") and not e.get("own_label"):
            dm = e.get("delta_margin") or {}
            brain_by_sec[e["section_idx"]] = brain_by_sec.get(e["section_idx"], 0.0) + (
                sum(abs(v) for v in dm.values()) / len(dm) if dm else 0.0)
    per_section = []
    for s in capture["sections"]:
        cs = [c for c in clicks if c["section_idx"] == s["idx"]]
        per_section.append({"section_idx": s["idx"], "section_name": s["name"],
                            "human_section_idx": s["human_section_idx"],
                            "n_clicks": sum(c["n_clicks"] for c in cs),
                            "n_first_wrong_clicks": sum(c["n_first_wrong_click"] for c in cs),
                            "brain_effect_nats": round(brain_by_sec.get(s["idx"], 0.0), 4)})
    return {"agent_score": head[1]["agent_score"] if head[1] else None, "agent_score_from": head[0],
            "per_channel_model": per_channel_model, "per_section": per_section}


def _build_match(capture: dict, human_sections: list[dict]) -> dict | None:
    if not human_sections:
        return None
    # One-to-one, greedy by overlap: each human section is used once. Every agent section, element and click
    # still carries human_section_idx (containment), so nothing is lost when a section has no 1:1 partner.
    pairs = sorted(((_iou(h.get("bbox"), s.get("bbox")), s["idx"], h["idx"])
                    for s in capture["sections"] for h in human_sections), reverse=True)
    mapping: dict[str, int] = {}
    used: set = set()
    for iou, a, h in pairs:
        if iou < 0.3:
            break
        if str(a) not in mapping and h not in used:
            mapping[str(a)] = h
            used.add(h)
    unmatched = [s["idx"] for s in capture["sections"] if str(s["idx"]) not in mapping]
    return {"method": "one-to-one section pairing by bbox IoU >= 0.3; human_section_idx on every section, element "
                      "and click = the smallest human section holding its center",
            "agent_section_to_human": mapping, "unmatched_agent_sections": unmatched}


def build_agent_scan_result(runs: list[dict], page_url: str, *, task_urls: dict[str, str] | None = None,
                            brain: dict | None = None, brain_snapshot: dict | None = None,
                            human_scan: dict | None = None) -> dict:
    """`runs` = graded runs. Kept: runs whose task starts on this page (both channels: MCP runs never open the
    page but are this store's benchmark, so they count in `runs` and `scores`), and any run that acts on the
    page. `meta.n_runs_acting_on_page` counts only runs with a click or snapshot on the page itself."""
    human_sections = (human_scan or {}).get("capture", {}).get("sections", [])
    key = page_key(page_url)
    runs = [r for r in runs if page_key((task_urls or {}).get(r["task_id"], "")) == key
            or any(True for _ in _snapshot_steps([r], page_url))]
    page_runs = [r for r in runs if any(True for _ in _snapshot_steps([r], page_url))]
    canon = brain_snapshot or next((snap for _, _, snap in _snapshot_steps(runs, page_url)), None)
    capture = _build_capture(canon, human_sections)
    brain_ids = {brain.get("snapshot_id")} if brain else set()
    run_rows = [_run_record(r, brain_ids) for r in runs]
    clicks = _build_clicks(runs, page_url, canon, human_sections)
    brain_block = _build_brain(brain, human_sections)
    return {
        "meta": {"schema": SCHEMA, "side": "agent", "url": page_url,
                 "timestamp": datetime.now(timezone.utc).isoformat(),
                 "models": sorted({r["model"] for r in runs}), "channels": sorted({r["channel"] for r in runs}),
                 "n_runs": len(runs), "n_runs_acting_on_page": len(page_runs),
                 "brain_model": (brain or {}).get("model"), "capture_width_px": 1280,
                 "human_scan_url": (human_scan or {}).get("meta", {}).get("url")},
        "capture": capture,
        "runs": run_rows,
        "clicks": clicks,
        "brain": brain_block,
        "scores": _build_scores(run_rows, clicks, capture, brain_block),
        "match": _build_match(capture, human_sections),
    }


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--bench-dir", required=True, action="append", help="bench output dir; repeatable")
    ap.add_argument("--page", required=True, help="page URL this scan is about")
    ap.add_argument("--brain", help="brain result.json for a decision on this page")
    ap.add_argument("--brain-snapshot", help="the brain's snapshot.json (used as the canonical capture)")
    ap.add_argument("--human", help="human scan_result.json for the same page, to match sections")
    ap.add_argument("--task-file", help="registered task file (default bench/tasks/whop_checkout.json)")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    from bench.tasks import DEFAULT_FILE, load_tasks
    runs = [r for d in a.bench_dir for r in load_runs(d)]
    task_urls = {t.task_id: t.url for t in load_tasks(Path(a.task_file) if a.task_file else DEFAULT_FILE)}
    res = build_agent_scan_result(runs, a.page, task_urls=task_urls, brain=_load(a.brain) if a.brain else None,
                                  brain_snapshot=_load(a.brain_snapshot) if a.brain_snapshot else None,
                                  human_scan=_load(a.human) if a.human else None)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(res, indent=2, ensure_ascii=False))
    print(f"wrote {a.out}: {len(res['runs'])} runs, {len(res['clicks'])} clicked elements, "
          f"agent_score={res['scores']['agent_score']} ({res['scores']['agent_score_from']})")


if __name__ == "__main__":
    main()
