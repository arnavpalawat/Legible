"""Build the static data the Legible web app reads: web/public/data/<store>/report.json plus page images.

    python web/build_data.py                       # defaults below
    python web/build_data.py --human-scans DIR --browser-bench DIR --mcp-bench DIR
    python web/build_data.py --bilt-only           # only web/public/data/bilt.json (pay with Bilt numbers)

Per store it reads:
    human scan        scan_result.json, human_findings.json, screenshot.png, fullpage_overlay_3s.png
                      (glowup: ui/fixtures/glowup, the real-TRIBE scan; others: --human-scans/<host>/)
    bench comparison  --compare, default bench/results/mcp-vs-browser-sonnet-5-5-v2.json (headline numbers)
    bench runs        --browser-bench (the browser run those numbers come from, with page snapshots) and
                      --mcp-bench (the MCP run), for clicks, run steps and agent findings; default the v2 runs
                      under test_output/bench/v2-{browser,mcp} (gitignored: rerun bench.run to regenerate)
    tasks             --task-file, default bench/tasks/whop_checkout_v2.json (the file those runs used)
    brain hero        HEROES: per store, a hero.json (brain result + snapshot + expected choice + the Claude
                      rerun's Verification); its finding joins the agent findings, so the fix shows as verified
    stale human scan  if the human scan's page height differs from the bench's page snapshot by more than 15%,
                      the page was rewritten after the scan: the scan is not used (no gaze, no human findings)
                      and the bench's own page screenshot is shown instead

Every honesty rule is the Streamlit report's (ui/report_lib.py), applied here so the front end only renders:
    - suggestions go through report_lib.clean_report (TRIBE findings only when meta.tribe_real, LOW_SIGNAL dropped,
      unverifiable suggestions dropped), human findings through human.findings.is_reportable
    - TRIBE series only via report_lib.tribe_series (None unless meta.tribe_real)
    - no human 0-100 score, no per-section "weak" flags: scan `scores`, `weak_moments` are never copied
    - no sample data: a store without a shared suggestion says so (report_lib.NO_SHARED)

Pay with Bilt (Agent-ready screen): web/public/data/bilt.json from BILT_RESULTS (bench/results/bilt-*.json, the
committed summary of the whop_bilt_v1 run) and its task file. Numbers only from that summary; no member data.

If the bench run dirs are missing, the store falls back to its committed agent_scan_result.json / suggestions.json
when there is one (glowup's fixture), and otherwise shows only the bench comparison numbers.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path
from statistics import median

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from human.findings import is_reportable  # noqa: E402
from ui import report_lib as rl  # noqa: E402

REPO_MAIN = Path("/Users/krishparmar/GitHub/eeg-peri")
DEFAULT_HUMAN_SCANS = REPO_MAIN / "test_output/human_scans_v3"  # Dec 12 ~19:50 UTC rescan with current human/ (real TRIBE on designforge-pro)
DEFAULT_BROWSER_BENCH = REPO_MAIN / "test_output/bench/20261212-011132"
DEFAULT_MCP_BENCH = REPO_MAIN / "test_output/bench/mcp-prod-20261212"
DEFAULT_V2_BROWSER = ROOT / "test_output/bench/v2-browser"
DEFAULT_V2_MCP = ROOT / "test_output/bench/v2-mcp"
COMPARE = ROOT / "bench/results/mcp-vs-browser-sonnet-5-5-v2.json"
TASK_FILE = ROOT / "bench/tasks/whop_checkout_v2.json"
HEROES = {"designforge-pro": ROOT / "brain/results/designforge_team_seats_32b/hero.json"}
BILT_RESULTS = ROOT / "bench/results/bilt-sonnet-5-5.json"
BILT_TASKS = ROOT / "bench/tasks/whop_bilt_v1.json"
STALE_RATIO = 0.15
OUT = ROOT / "web/public/data"

STORES = [  # (slug, display name); glowup first: it is the store with real TRIBE
    ("glowup-fitness", "GlowUp Fitness"),
    ("codementor-elite", "CodeMentor Elite"),
    ("cryptovault-signals", "CryptoVault Signals"),
    ("designforge-pro", "DesignForge Pro"),
]
FIXTURES = {"glowup-fitness": ROOT / "ui/fixtures/glowup"}

TRIBE_CAPTION = ("Predicted activity of these cortical regions for an average viewer over the scroll (TRIBE v2, "
                 "z-scored over this scroll, 0 = its average). A model prediction, not a brain measurement.")
TOOL_LABEL = {
    "browser_navigate": "Open page", "browser_snapshot": "Read page", "browser_click": "Click",
    "browser_take_screenshot": "Screenshot", "browser_wait_for": "Wait", "browser_evaluate": "Run script",
    "browser_type": "Type", "browser_scroll": "Scroll", "browser_navigate_back": "Back",
    "search_products": "search_products", "create_checkout_link": "create_checkout_link",
    "list_plans": "list_plans", "get_policies": "get_policies", "get_product": "get_product",
    "browser_run_code_unsafe": "Run code", "browser_find": "Find on page",
}


def _load(p: Path | None):
    try:
        return json.loads(Path(p).read_text()) if p else None
    except (OSError, ValueError):
        return None


def _jpeg(src: Path, dst: Path, quality: int = 80) -> tuple[int, int]:
    """Page images as JPEG. Very tall pages are halved (boxes are drawn in page px, scaled in the browser), so the
    returned size is the page's, not the file's."""
    im = Image.open(src).convert("RGB")
    size = im.size
    if im.height > 8000:
        im = im.resize((im.width // 2, im.height // 2), Image.LANCZOS)
        quality = 72
    dst.parent.mkdir(parents=True, exist_ok=True)
    im.save(dst, "JPEG", quality=quality, optimize=True, progressive=True)
    return size


# ---------------------------------------------------------------------------
# Agent side: runs + clicks (bench.scan_result) and agent findings (suggest.build)
# ---------------------------------------------------------------------------


def _bench_runs(browser_dir: Path | None, mcp_dir: Path | None) -> list[dict] | None:
    """Graded runs: browser rows from the browser run, MCP rows from the MCP run (the comparison's sources)."""
    if not (browser_dir and browser_dir.is_dir() and mcp_dir and mcp_dir.is_dir()):
        return None
    from bench.scan_result import load_runs
    return ([r for r in load_runs(browser_dir) if r.get("channel") == "browser"]
            + [r for r in load_runs(mcp_dir) if r.get("channel") == "mcp"])


def _tasks() -> dict[str, dict]:
    from bench.tasks import load_tasks
    return {t.task_id: {"url": t.url, "prompt": t.prompt, "expected_plan": t.expected_plan}
            for t in load_tasks(TASK_FILE)}


def _hero(slug: str) -> dict | None:
    """The store's brain hero (hero.json next to result.json/snapshot.json), loaded, or None."""
    path = HEROES.get(slug)
    h = _load(path)
    if not h:
        return None
    return {"result": _load(path.parent / h["result"]), "snapshot": _load(path.parent / h["snapshot"]),
            "expected_choice": h.get("expected_choice"), "verification": h.get("verification")}


def _page_snapshot(runs: list[dict] | None, url: str) -> tuple[dict, Path] | None:
    """The first bench page snapshot of this page (as the agent saw it) and its screenshot path."""
    if not runs:
        return None
    from bench.scan_result import _snapshot_steps
    for r, i, snap in _snapshot_steps(runs, url):
        shot = Path(r["steps"][i]["snapshot"]).parent / snap.get("screenshot_path", "")
        if shot.is_file():
            return snap, shot
    return None


def _rel(p: Path) -> str:
    """Repo-relative path when inside the repo, else the absolute path."""
    p = p.resolve()
    try:
        return p.relative_to(ROOT).as_posix()
    except ValueError:
        return p.as_posix()


def _scan_is_stale(human: dict | None, snap: dict | None) -> bool:
    """True if the human scan was taken of a different version of the page than the bench saw."""
    if not human or not snap:
        return False
    sections = ((human.get("capture") or {}).get("sections") or [])
    h_scan = max((s["bbox"]["y"] + s["bbox"]["h"] for s in sections if s.get("bbox")), default=0)
    h_snap = (snap.get("page_size") or [0, 0])[1]
    return bool(h_scan and h_snap) and abs(h_scan - h_snap) / max(h_scan, h_snap) > STALE_RATIO


def _agent_scan(runs: list[dict] | None, url: str, human: dict | None, fallback: Path | None) -> dict | None:
    if runs is None:
        return _load(fallback)
    from bench.scan_result import build_agent_scan_result
    task_urls = {k: v["url"] for k, v in _tasks().items()}
    return build_agent_scan_result(runs, url, task_urls=task_urls, human_scan=human)


def _suggestions(runs: list[dict] | None, url: str, human_dir: Path, human: dict | None,
                 fallback: Path | None, hero: dict | None = None) -> dict | None:
    """Rebuild suggestions.json from the human findings + agent findings from the same runs as the numbers
    (so a fix never cites runs the overview doesn't show). Without the runs, the committed file."""
    if runs is None:
        return _load(fallback)
    from bench.findings import bench_findings
    from suggest.merge import build_report, page_key
    from suggest.schema import Finding
    raw = _load(human_dir / "human_findings.json") if human is not None else []
    if raw is None:  # glowup fixture: no human_findings.json, take the human findings its suggestions carry
        raw = [f for f in (_load(fallback) or {}).get("findings", []) if f.get("side") == "human"]
    if isinstance(raw, dict):
        raw = raw.get("findings", [])
    raw = [d for d in raw if is_reportable(d, tribe_real=rl.tribe_real(human))]
    tasks = _tasks()
    page_runs = [r for r in runs if page_key(tasks.get(r["task_id"], {}).get("url", "")) == page_key(url)]
    agent = bench_findings(page_runs, tasks)
    if hero and hero.get("result"):
        from bench.findings import brain_findings
        agent += brain_findings(hero["result"], hero.get("snapshot"), verification=hero.get("verification"),
                                expected_choice=hero.get("expected_choice"))
    rep = build_report(url, human=[Finding.from_dict(d) for d in raw], agent=agent)
    return rep.to_dict()


# ---------------------------------------------------------------------------
# Shaping for the UI
# ---------------------------------------------------------------------------


def _evidence(s: dict, findings: list[dict]) -> dict[str, list[str]]:
    """report_lib.evidence_by_side, without the doubled prefix when a summary already starts with the claim
    wording ("Page structure check: Page structure check: ..."), and with the task named on agent findings
    (two tasks can produce the same sentence)."""
    named = []
    for f in findings:
        task = (f.get("evidence") or {}).get("task_id")
        if f.get("side") == "agent" and task and f.get("summary"):
            f = {**f, "summary": f"{f['summary']} (task: {task.split('/', 1)[-1]})"}
        named.append(f)
    out: dict[str, list[str]] = {}
    for side, lines in rl.evidence_by_side(s, named).items():
        clean = []
        for line in lines:
            head, _, rest = line.partition(": ")
            if rest and rest.lower().startswith(head.lower().split(" ")[0].lower()):
                line = rest[0].upper() + rest[1:]
            clean.append(line)
        out[side] = clean
    return out


# Presentation wording for the rule/gaze findings. The upstream finding text states some things the checks do not
# measure (a "40% of their conversion impact" figure, "research shows ... decision paralysis", a WCAG minimum that
# is really the AAA size, "receives no visual attention" for a gaze prediction), so the web app rewrites it here
# from the same counts. Titles name what the check found, not a psychological outcome.
PLAIN_TITLE = {
    "Small Touch Targets": "Small tap targets",
    "Choice Overload": "Many interactive elements in one section",
    "Microcopy Blindness": "Small text in a section with low predicted gaze",
    "Orphaned Product Context": "Image section without text",
    "Pricing Confusion": "Many pricing elements in one section",
}
EVIDENCE_KEYS = {
    "undersized_elements": ("undersized element", "undersized elements"),
    "interactive_count": ("interactive element", "interactive elements"),
    "price_elements": ("pricing-related element", "pricing-related elements"),
    "text_elements": ("text element", "text elements"),
    "small_elements": ("small element", "small elements"),
}


def _n(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _plain_detail(title: str, detail: str) -> str:
    m = re.match(r"(\d+) interactive elements? (?:is|are) smaller than the 44×44px", detail)
    if title == "Small Touch Targets" and m:
        n = int(m.group(1))
        return (f"{_n(n, 'interactive element has', 'interactive elements have')} a width or height under 44px, "
                "the enhanced target size in WCAG (2.5.5, level AAA). Small targets can be harder to tap on mobile. "
                "Increase their size.")
    m = re.match(r"Section '([^']+)' has (\d+) interactive elements", detail)
    if title == "Choice Overload" and m:
        return (f"The page structure check counted {_n(int(m.group(2)), 'interactive element', 'interactive elements')}"
                " in this section. Many options shown together can make plans harder to compare. Show fewer "
                "choices at once, or highlight a recommended option.")
    if title == "Microcopy Blindness":
        return ("This section has a buy button and small text elements. Predicted gaze (Foveacast) "
                "on the section is low in the first 3 seconds, under the check's 0.05 threshold. The small text may "
                "be too small or low-contrast to read. Increase its size or contrast.")
    m = re.match(r"Image section '([^']+)' has no accompanying text", detail)
    if title == "Orphaned Product Context" and m:
        return (f"The page structure check found no text elements in the '{m.group(1)}' image section. Add the "
                "product name, price or a short description there.")
    return detail


def _plain_evidence(line: str) -> str:
    for old, new in PLAIN_TITLE.items():
        line = line.replace(f": {old} (", f": {new} (")

    def counts(m: re.Match) -> str:
        parts = []
        for kv in m.group(1).split(", "):
            k, _, v = kv.partition("=")
            if k in EVIDENCE_KEYS:
                parts.append(_n(int(float(v)), *EVIDENCE_KEYS[k]))
            elif k == "3s_mean":
                parts.append(f"mean predicted gaze {float(v):.3f} over the first 3 seconds")
            else:
                parts.append(kv)
        return " (" + ", ".join(parts) + ")"

    return re.sub(r" \(([a-z0-9_]+=[^)]*)\)$", counts, line)


def _where_label(where: str, sections: list[dict], page_h: int | None) -> str:
    """'Section 2' is an unnamed capture section; say where it is on the page instead of leaking its index."""
    if not where:
        return ""
    sec = next((s for s in sections if s["name"] == where), None)
    if not sec or not page_h:
        return where
    y, h = sec["bbox"]["y"], sec["bbox"]["h"]
    if h <= 0.5 * page_h and y < 0.05 * page_h:
        return "Top of the page"
    if re.fullmatch(r"Section \d+", where):
        if h > 0.5 * page_h:
            return "Most of the page"
        return f"Unnamed section, {round(100 * y / page_h)}% down the page"
    return f"'{where}' section, " + ("at the top of the page" if y < 0.05 * page_h else f"{round(100 * y / page_h)}% down the page")


def _fix(s: dict, findings: list[dict]) -> dict:
    by_id = {f["finding_id"]: f for f in findings}
    fs = [by_id[i] for i in s.get("finding_ids", []) if i in by_id]
    anchor = s.get("anchor") or {}
    bbox = anchor.get("bbox")
    return {
        "id": s.get("suggestion_id"),
        "title": PLAIN_TITLE.get(s.get("title", ""), s.get("title", "")),
        "fix": s.get("fix", ""),
        "detail": _plain_detail(s.get("title", ""), next((f.get("detail") for f in fs if f.get("detail")), "")),
        "affects": rl.affects_label(s.get("affects", [])),
        "severity": s.get("severity", ""),
        "priority": s.get("priority", 0),
        "where": anchor.get("element_text") or anchor.get("section_name") or "",
        "bbox": ({"x": bbox[0], "y": bbox[1], "w": bbox[2], "h": bbox[3]} if isinstance(bbox, (list, tuple))
                 else bbox),
        "evidence": {k: [_plain_evidence(x) for x in v] for k, v in _evidence(s, findings).items()},
        "claims": sorted({f.get("claim", "") for f in fs}),
        "sources": sorted({f.get("source", "") for f in fs}),
        "verified": rl.verified_line(s.get("verified")) or None,
    }


def _step(s: dict) -> dict:
    tool = str(s.get("tool", ""))
    short = tool.split("__")[-1]
    return {"n": s.get("n"), "channel": "mcp" if tool.startswith("mcp__store") else "browser",
            "tool": short, "label": TOOL_LABEL.get(short, short.replace("_", " ")),
            "clicked": s.get("clicked_text", "") if short == "browser_click" else "",
            "url_after": s.get("url_after", "")}


def _runs(agent: dict | None, tasks: dict[str, dict]) -> list[dict]:
    out = []
    for r in (agent or {}).get("runs") or []:
        out.append({
            "id": r["run_id"], "task_id": r["task_id"], "task": r["task_id"].split("/", 1)[-1],
            "prompt": tasks.get(r["task_id"], {}).get("prompt", ""), "channel": r["channel"], "model": r["model"],
            "repeat": r.get("repeat", 0), "success": r.get("success"), "failure": r.get("failure_type"),
            "turns": r.get("total_steps"), "tokens": r.get("total_tokens"),
            "seconds": round((r.get("total_wall_ms") or 0) / 1000, 2), "cost_usd": r.get("total_cost_usd"),
            "shortest": r.get("shortest_known_path"), "checkout": r.get("checkout") or "",
            "steps": [_step(s) for s in r.get("steps") or []],
        })
    return out


def _bench(compare: dict, slug: str) -> dict:
    rows = {r["channel"]: r for r in compare.get("by_store", []) if r["store"] == slug}
    pick = lambda r: None if not r else {  # noqa: E731
        "runs": r["runs"], "successes": r["successes"], "success_rate": r["success_rate"],
        "median_turns": r["median_turns"], "mean_tokens": r["mean_tokens"], "median_seconds": r["median_seconds"],
        "cost_usd": round(r["cost_usd"], 4), "median_friction": r["median_friction"], "model": r["model"]}
    tasks = [{"task": t["task_id"].split("/", 1)[-1], "channel": t["channel"], "expected": t["expected"],
              "turns": t["turns"], "outcomes": t["outcomes"], "shortest": t["shortest_turns"]}
             for t in compare.get("by_task", []) if t["task_id"].startswith(slug + "/")]
    return {"browser": pick(rows.get("browser")), "mcp": pick(rows.get("mcp")), "tasks": tasks}


def _checkout_links(runs: list[dict]) -> list[dict]:
    """Checkout links AI shoppers got from this store's MCP (create_checkout_link), by plan. Links only."""
    out: dict[str, dict] = {}
    for r in runs:
        if r["channel"] != "mcp" or not r["checkout"]:
            continue
        if not any(s["tool"] == "create_checkout_link" for s in r["steps"]):
            continue
        row = out.setdefault(r["checkout"], {"link": r["checkout"], "task": r["task"], "prompt": r["prompt"],
                                             "runs": 0, "successes": 0})
        row["runs"] += 1
        row["successes"] += 1 if r["success"] else 0
    return list(out.values())


def _sections(human: dict | None) -> list[dict]:
    return [{"idx": s["idx"], "name": s.get("name", ""), "bbox": s.get("bbox")}
            for s in ((human or {}).get("capture") or {}).get("sections") or [] if s.get("bbox")]


def _clicks(agent: dict | None) -> list[dict]:
    out = []
    for c in (agent or {}).get("clicks") or []:
        if not c.get("bbox"):
            continue
        ok, bad = c.get("n_on_successful_runs", 0), c.get("n_on_failed_runs", 0)
        out.append({"text": c.get("text", ""), "bbox": c["bbox"], "n_clicks": c.get("n_clicks", 0),
                    "on_success": ok, "on_failure": bad,
                    "outcome": "success" if ok and not bad else "failure" if bad and not ok else "mixed",
                    "section_idx": c.get("human_section_idx"), "runs": c.get("runs", [])})
    return out



# meta.data_quality (human/analysis/data_quality.py) as plain labels. The human score and "weak" flags stay hidden
# (ui/report_lib.py header; issue #55): synthetic brain data drives most of the spread between stores.
QUALITY_LABELS = {
    "gaze": {"real_model": "Foveacast gaze model"},
    "brain": {"real_model": "TRIBE v2, run on this page",
              "synthetic_calibrated": "not shown: TRIBE did not run on this page (the scan used synthetic data)",
              "synthetic_random": "not shown: TRIBE did not run on this page (the scan used synthetic data)"},
    "scroll": {"real_model": "a scripted scroll by our capture browser, not real visitors"},
}


def _quality(human: dict | None) -> dict | None:
    dq = ((human or {}).get("meta") or {}).get("data_quality")
    if not dq:
        return None
    brain = dq.get("brain")
    if brain == "real_model" and not rl.tribe_real(human):  # never call brain data real unless TRIBE says so
        brain = "synthetic_calibrated"
    raw = {"gaze": dq.get("gaze"), "brain": brain, "scroll": dq.get("scroll")}
    return {"raw": raw, "labels": {k: QUALITY_LABELS[k].get(v or "", "missing") for k, v in raw.items()}}

def build_store(slug: str, name: str, a: argparse.Namespace, compare: dict, runs_all: list[dict] | None) -> dict:
    host = f"{slug}.whop.site"
    fixture = FIXTURES.get(slug)
    if (a.human_scans / host / "scan_result.json").exists():  # a scan of the current page wins over the old fixture
        fixture = None
    human_dir = fixture if fixture else a.human_scans / host
    human = _load(human_dir / "scan_result.json")
    url = ((human or {}).get("meta") or {}).get("url") or f"https://{host}/"
    tasks = _tasks()
    page_snap = _page_snapshot(runs_all, url)
    stale = _scan_is_stale(human, page_snap[0] if page_snap else None)
    if stale:  # the page was rewritten after the human scan: never mix the old scan with the new page
        print(f"{slug}: human scan is of an older version of the page; not used")
        human = None

    agent = _agent_scan(runs_all, url, human, (fixture / "agent_scan_result.json") if fixture else None)
    raw_sugg = _suggestions(runs_all, url, human_dir, human, human_dir / "suggestions.json", _hero(slug))
    sugg = rl.clean_report(raw_sugg, tribe_real=rl.tribe_real(human))
    findings = (sugg or {}).get("findings") or []
    fixes = [_fix(s, findings) for s in rl.sorted_suggestions(sugg)]

    out = OUT / slug
    # web/build_proof.py and design/shoot_cards.py write proof.json and card-*.jpg here; keep them
    keep = {p.name: p.read_bytes() for p in (out.glob("proof.json") if out.exists() else [])}
    keep |= {p.name: p.read_bytes() for p in (out.glob("card-*.jpg") if out.exists() else [])}
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    for fname, data in keep.items():
        (out / fname).write_bytes(data)
    images = {}
    shot = human_dir / "screenshot.png" if human is not None else (page_snap[1] if page_snap else Path("-"))
    if shot.exists():
        w, h = _jpeg(shot, out / "screenshot.jpg")
        images.update(screenshot="screenshot.jpg", width=w, height=h)
    heat = rl.find_heatmaps(human_dir, human) if human is not None else None
    if heat:
        _jpeg(heat[0][1], out / "gaze.jpg")
        images.update(gaze="gaze.jpg", gaze_window=heat[0][0].replace("window ", ""))

    run_rows = _runs(agent, tasks)
    series = rl.tribe_series(human)
    summ = rl.agent_summary(agent)
    report = {
        "schema": "legible-web/1",
        "store": {"slug": slug, "name": name, "url": url, "host": host, "mcp_url": rl.mcp_url(url)},
        "images": images,
        "sections": _sections(human),
        "human": {
            "has_scan": human is not None,
            "stale_scan": stale,
            "scanned_at": ((human or {}).get("meta") or {}).get("timestamp"),
            "tribe": None if not series else {
                "seconds": series["seconds"],
                "regions": [{"name": k, "values": [round(v, 4) for v in vs]}
                            for k, vs in series.items() if k != "seconds"],
                # the screenshot shows text; "no text" meant no separate text input to the model
                "stimulus": rl.tribe_stimulus(human).replace(
                    "video only: full-page screenshot panned along the scroll log, silent audio, no text",
                    "video only (the full-page screenshot panned along the scroll log), with no separate audio "
                    "or text input to the model"),
                "caption": TRIBE_CAPTION,
            },
            "n_findings": sum(1 for f in findings if f.get("side") == "human"),
            "quality": _quality(human),
        },
        "agent": {
            # succeeded/runs only: agent_score is never shown, and median_turns mixes both channels
            "summary": {"succeeded": summ["succeeded"], "runs": summ["runs"]},
            "clicks": _clicks(agent),
            "click_steps": sum(1 for r in run_rows if r["channel"] == "browser"
                               for st in r["steps"] if st["tool"] == "browser_click"),
            "runs": run_rows,
            "n_findings": sum(1 for f in findings if f.get("side") == "agent"),
        },
        "bench": _bench(compare, slug),
        "fixes": [{**f, "where_label": _where_label(f["where"], _sections(human), images.get("height"))}
                  for f in fixes],
        "shared_count": sum(1 for f in fixes if f["affects"] == "Both"),
        "no_shared_text": "No shared fix was found for people and AI shoppers on this page.",  # rl.NO_SHARED reworded
        "checkout_links": _checkout_links(run_rows),
        "legible": {"checkout": rl.LEGIBLE_CHECKOUT, "plan_id": rl.LEGIBLE_CHECKOUT.rsplit("/", 1)[-1],
                    "price": rl.LEGIBLE_PRICE},
    }
    (out / "report.json").write_text(json.dumps(report, indent=1, ensure_ascii=False))
    print(f"{slug}: {len(fixes)} fixes ({report['shared_count']} both), {len(run_rows)} runs, "
          f"{len(report['agent']['clicks'])} clicked elements, tribe={'yes' if series else 'no'}, images={images}")
    return {"slug": slug, "name": name, "url": url, "host": host}


def build_bilt(results: Path = BILT_RESULTS, task_file: Path = BILT_TASKS) -> dict:
    """web/public/data/bilt.json: the pay-with-Bilt benchmark, overall and per store, from the committed summary."""
    res = json.loads(results.read_text())
    tasks = {t["task_id"]: t for t in json.loads(task_file.read_text())["tasks"]}
    [overall] = [r for r in res["overall"] if r["channel"] == "bilt"]
    by_store: dict = {}
    for r in res["by_task"]:
        t = tasks[r["task_id"]]
        by_store.setdefault(t["store"], []).append({
            "task": r["task_id"], "prompt": t["prompt"], "expected_price": t.get("expected_price", ""),
            "runs": r["runs"], "successes": r["successes"], "turns": r["turns"], "shortest": r["shortest_turns"],
            "tools": [s["tool"] for s in t["shortest_path"]["bilt"]],
        })
    meta = res["meta"]
    out = {
        "model": meta["models"], "date": meta["date"],
        "overall": {k: overall[k] for k in ("runs", "successes", "median_turns", "mean_tokens", "median_seconds",
                                             "cost_usd")},
        "stores": by_store,
        "setup": {"store_mcp": meta.get("mcp_base", ""), "member_mcp": meta.get("bilt_member_mcp", "")},
        "source": _rel(results),
        "gaps": "docs/bilt-gaps.md",
    }
    (OUT / "bilt.json").write_text(json.dumps(out, indent=1, ensure_ascii=False))
    print(f"bilt: {overall['successes']}/{overall['runs']} runs, stores {sorted(by_store)}")
    return out


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--human-scans", type=Path, default=DEFAULT_HUMAN_SCANS)
    ap.add_argument("--browser-bench", type=Path, default=DEFAULT_V2_BROWSER)
    ap.add_argument("--mcp-bench", type=Path, default=DEFAULT_V2_MCP)
    ap.add_argument("--compare", type=Path, default=COMPARE)
    ap.add_argument("--task-file", type=Path, default=TASK_FILE)
    ap.add_argument("--bilt-only", action="store_true", help="only rebuild bilt.json")
    a = ap.parse_args(argv)
    build_bilt()
    if a.bilt_only:
        return
    globals()["TASK_FILE"] = a.task_file
    compare = json.loads(a.compare.read_text())
    runs_all = _bench_runs(a.browser_bench, a.mcp_bench)
    if runs_all is None:
        print("bench run dirs not found: falling back to committed agent scans / suggestions")
    stores = [build_store(slug, name, a, compare, runs_all) for slug, name in STORES]
    overall = {r["channel"]: {k: r[k] for k in ("runs", "successes", "success_rate", "median_turns", "mean_tokens",
                                                 "median_seconds", "cost_usd", "model")}
               for r in compare.get("overall", [])}
    index = {
        "stores": stores,
        "bench": {"overall": overall,
                  "notes": [v for k, v in compare.get("meta", {}).items() if k.startswith("note")],
                  "source": _rel(a.compare)},
    }
    (OUT / "index.json").write_text(json.dumps(index, indent=1, ensure_ascii=False))
    print(f"wrote {OUT / 'index.json'}")


if __name__ == "__main__":
    main()
