"""Pure helpers for the combined store report (ui/report.py). No Streamlit in here, so it can be tested.

Inputs per page, all optional except the agent scan:
    scan_result.json         human scan (human/output/scan_result.py)
    agent_scan_result.json   agent scan (bench/scan_result.py)
    suggestions.json         SuggestionReport.to_dict() (suggest/)
    screenshot.png           the 1280px-wide page capture both scans' boxes are drawn on

Wording follows project-context §7: human outputs are predictions about an average viewer (Foveacast predicts
gaze, TRIBE predicts cortical activity; neither is eye-tracking), agent numbers are observed behavior, and
agent-brain internals are the open model's (Qwen) only.

What the report never shows: the human 0-100 score and per-section "weak" flags (on the four real scans of Dec 12
every store scored 21.9-22.7 and every section was weak, with the brain term defaulting to 50), anything derived
from TRIBE when the scan's meta.tribe_real is not true, and detections in human.findings.LOW_SIGNAL. There is no
sample data: an empty report says so.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from statistics import median
from urllib.parse import urlsplit

from PIL import Image, ImageDraw, ImageFont

from human.findings import REGION_SHORT, is_reportable, is_tribe_source, tribe_wording
from suggest.merge import ISSUE_TEXT
from suggest.schema import TO_TEST_MAX_PRIORITY, TO_TEST_PREFIX, is_tribe_prediction, to_test

MCP_BASE = "https://legibleperi.netlify.app/mcp/"
CAPTURE_WIDTH = 1280

# Box colors (RGB)
GREEN = (22, 163, 74)
RED = (220, 38, 38)
AMBER = (217, 119, 6)
BLUE = (37, 99, 235)
PURPLE = (147, 51, 234)

SIDE_LABEL = {"human": "Humans", "agent": "AI shoppers"}
GAZE_CAPTION = "Predicted gaze (Foveacast), not eye-tracking"
NO_SHARED = "No finding shared by humans and agents on this page yet."
SEVERITY_ORDER = {"critical": 0, "warning": 1, "info": 2}


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------


def _read_json(p: Path | None) -> dict | None:
    if not p:
        return None
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return None


@dataclass
class PageInputs:
    folder: Path | None
    human: dict | None
    agent: dict | None
    suggestions: dict | None
    screenshot: Path | None
    heatmaps: list[tuple[str, Path]] = field(default_factory=list)

    @property
    def url(self) -> str:
        for src in (self.agent, self.human):
            if src and (src.get("meta") or {}).get("url"):
                return src["meta"]["url"]
        return (self.suggestions or {}).get("page_url", "")


def _resolve(folder: Path | None, p: str | None) -> Path | None:
    if not p:
        return None
    cand = [Path(p)] if Path(p).is_absolute() else ([folder / p] if folder else []) + [Path(p)]
    return next((c for c in cand if c.exists()), None)


def find_heatmaps(folder: Path | None, human: dict | None) -> list[tuple[str, Path]]:
    """Predicted-gaze heatmap images: listed in the human scan's `artifacts`, or saved next to it the way
    human/app.py names them (fullpage_overlay_<window>.png). Missing is fine: returns []."""
    out: dict[Path, str] = {}
    arts = (human or {}).get("artifacts") or {}
    items = arts.items() if isinstance(arts, dict) else ((str(a), a) for a in arts)
    for name, p in items:
        if isinstance(p, str) and p.lower().endswith((".png", ".jpg", ".jpeg")) and (
                "heat" in name.lower() or "gaze" in name.lower() or "overlay" in name.lower()):
            if (rp := _resolve(folder, p)) is not None:
                out.setdefault(rp, name)
    if folder and folder.is_dir():
        for p in sorted(folder.glob("fullpage_overlay_*.png")) + sorted(folder.glob("*heatmap*.png")):
            out.setdefault(p, p.stem.replace("fullpage_overlay_", "window "))
    return [(label, p) for p, label in out.items()]


def load_page(folder: str | Path | None = None, *, human: str | None = None, agent: str | None = None,
              suggestions: str | None = None, screenshot: str | None = None) -> PageInputs:
    """Load one page's inputs from a folder and/or explicit file paths (explicit paths win). The suggestions
    report is cleaned on load (clean_report): TRIBE findings only when the human scan says TRIBE was real."""
    d = Path(folder) if folder else None
    pick = lambda explicit, name: Path(explicit) if explicit else (d / name if d else None)  # noqa: E731
    h = _read_json(pick(human, "scan_result.json"))
    a = _read_json(pick(agent, "agent_scan_result.json"))
    s = clean_report(_read_json(pick(suggestions, "suggestions.json")), tribe_real=tribe_real(h))
    shot = Path(screenshot) if screenshot else None
    if not (shot and shot.exists()):
        shot = next((p for p in (
            d / "screenshot.png" if d else None,
            _resolve(d, ((a or {}).get("capture") or {}).get("screenshot_path")),
            _resolve(d, ((h or {}).get("capture") or {}).get("screenshot_path")),
        ) if p and p.exists()), None)
    return PageInputs(folder=d, human=h, agent=a, suggestions=s, screenshot=shot, heatmaps=find_heatmaps(d, h))


# ---------------------------------------------------------------------------
# What may be shown
# ---------------------------------------------------------------------------


def tribe_real(human: dict | None) -> bool:
    """True only when the human scan says TRIBE ran on real data. Missing scan or flag = not real."""
    return ((human or {}).get("meta") or {}).get("tribe_real") is True


def tribe_series(human: dict | None) -> dict[str, list[float]] | None:
    """TRIBE composite timeseries keyed by the regions each composite is made of, plus "seconds". None unless the
    scan says TRIBE was real. Only the z-scored predicted activity, no interpretive labels."""
    if not tribe_real(human):
        return None
    ts = ((human or {}).get("brain") or {}).get("timeseries") or {}
    secs = ts.get("timestamps") or []
    if not secs:
        return None
    out = {REGION_SHORT[k]: list(ts[k]) for k in REGION_SHORT if len(ts.get(k) or []) == len(secs)}
    return {"seconds": list(secs), **out} if out else None


def tribe_stimulus(human: dict | None) -> str:
    return str(((human or {}).get("meta") or {}).get("tribe_stimulus") or "")


def clean_report(report: dict | None, *, tribe_real: bool) -> dict | None:
    """Drop findings the report must not show (TRIBE-derived when TRIBE wasn't real, LOW_SIGNAL detections), and
    every suggestion that can't be checked against the findings in this report (no finding_ids, or ids missing
    from it) or has none left. TRIBE findings that stay are reworded as predicted regional activity (files built
    before human/findings.py did that themselves); a suggestion titled after a dropped finding takes the title of
    its strongest remaining one.

    TRIBE-based fixes are hypotheses to test, not recommendations (suggest.schema.TRIBE_SOURCES): a TRIBE finding's
    own fix and a suggestion resting only on TRIBE findings read "To test: ...", at severity info, priority capped,
    flagged to_test (sorted_suggestions puts them last). In a suggestion that also has gaze, page-structure or agent
    findings, the fix, sides and severity come from those. Applied here too so files built before suggest/ did it
    show the same."""
    if not report:
        return report
    findings = report.get("findings") or []
    known = {f.get("finding_id") for f in findings}
    keep: list[dict] = []
    retitle: dict[str, str] = {}
    dropped_titles: set[str] = set()
    for f in findings:
        if not is_reportable(f, tribe_real=tribe_real):
            dropped_titles.add(f.get("title", ""))
            continue
        if is_tribe_source(f.get("source")):
            ev = f.get("evidence") or {}
            title, detail, metric = tribe_wording(ev.get("detection_id", ""), ev.get("metric", ""),
                                                  (f.get("anchor") or {}).get("section_name", ""))
            retitle[f.get("title", "")] = title
            f = {**f, "title": title, "detail": detail, "summary": f"{title} ({metric})" if metric else title,
                 "evidence": {**ev, "metric": metric}}
        if is_tribe_prediction(f) and f.get("fix"):
            f = {**f, "fix": to_test(f["fix"])}
        keep.append(f)
    by_id = {f.get("finding_id"): f for f in keep}
    sugg = []
    for s in report.get("suggestions") or []:
        ids = s.get("finding_ids") or []
        if not ids or not all(i in known for i in ids):
            continue  # can't check what it rests on: don't show it
        kept = [i for i in ids if i in by_id]
        if not kept:
            continue
        title = s.get("title", "")
        title = retitle.get(title, by_id[kept[0]].get("title", title) if title in dropped_titles else title)
        fs = [by_id[i] for i in kept]
        basis = [f for f in fs if not is_tribe_prediction(f)]
        sides = {f.get("side") for f in basis or fs}
        out = {**s, "finding_ids": kept, "affects": [x for x in ("human", "agent") if x in sides], "title": title,
               "to_test": not basis}
        fix = s.get("fix") or ""
        if not basis:
            out.update(fix=to_test(fix), severity="info",
                       priority=min(s.get("priority") or 0, TO_TEST_MAX_PRIORITY))
        elif len(basis) < len(fs):
            # the fix and severity must not come from the TRIBE findings alone
            basis_fixes = [f.get("fix") for f in basis if f.get("fix")]
            bare = lambda x: x.removeprefix(TO_TEST_PREFIX)  # noqa: E731
            tribe_fixes = {bare(f["fix"]) for f in fs if f not in basis and f.get("fix")}
            if bare(fix) in tribe_fixes and fix not in basis_fixes:
                out["fix"] = basis_fixes[0] if basis_fixes else ISSUE_TEXT.get(s.get("issue", ""), ("", ""))[1]
            sevs = [f.get("severity") for f in basis if f.get("severity") in SEVERITY_ORDER]
            if sevs:
                out["severity"] = min(sevs, key=SEVERITY_ORDER.__getitem__)  # the most severe non-TRIBE one
        sugg.append(out)
    return {**report, "findings": keep, "suggestions": sugg}


def shared_suggestions(suggestions: list[dict]) -> list[dict]:
    """Suggestions backed by findings from both humans and AI shoppers."""
    return [s for s in suggestions if affects_label(s.get("affects", [])) == "Both"]


# ---------------------------------------------------------------------------
# Header numbers
# ---------------------------------------------------------------------------


def agent_summary(agent: dict | None) -> dict:
    """Runs succeeded / total, median turns, agent_score."""
    runs = (agent or {}).get("runs") or []
    turns = [r["total_steps"] for r in runs if r.get("total_steps") is not None]
    return {"succeeded": sum(1 for r in runs if r.get("success")), "runs": len(runs),
            "median_turns": median(turns) if turns else None,
            "agent_score": ((agent or {}).get("scores") or {}).get("agent_score"),
            "agent_score_from": ((agent or {}).get("scores") or {}).get("agent_score_from")}


def sorted_suggestions(report: dict | None) -> list[dict]:
    """Highest priority first; TRIBE-only ("To test") suggestions always after every other one."""
    return sorted((report or {}).get("suggestions") or [],
                  key=lambda s: (bool(s.get("to_test")), -(s.get("priority") or 0),
                                 SEVERITY_ORDER.get(s.get("severity"), 3)))


# Legible's own plan on Whop (Krish's Momentum Labs store); see docs/project-context.md "Legible on Whop".
LEGIBLE_CHECKOUT = "https://whop.com/checkout/plan_HMWGCXGFB4syP"
LEGIBLE_PRICE = "$19 / month"


def mcp_url(page_url: str) -> str:
    """https://legibleperi.netlify.app/mcp/<sub>.whop.site for a store page."""
    host = urlsplit(page_url if "://" in page_url else f"https://{page_url}").hostname or ""
    return MCP_BASE + host


# ---------------------------------------------------------------------------
# Drawing
# ---------------------------------------------------------------------------


def _xywh(b) -> tuple[float, float, float, float] | None:
    if not b:
        return None
    if isinstance(b, dict):
        return (b.get("x", 0), b.get("y", 0), b.get("w", b.get("width", 0)), b.get("h", b.get("height", 0)))
    return tuple(b[:4])  # type: ignore[return-value]


def draw_boxes(image: Image.Image, boxes: list[dict], *, page_width: float = CAPTURE_WIDTH,
               width: int = 6) -> Image.Image:
    """Draw boxes on a copy of `image`. Each box: {"bbox": {x,y,w,h} in page px, "color": (r,g,b), "label": str}.
    Page px are scaled to the image (a 2x screenshot gets 2x boxes)."""
    img = image.convert("RGB").copy()
    scale = img.width / page_width if page_width else 1.0
    draw = ImageDraw.Draw(img)
    fsize = max(14, round(26 * scale))
    try:
        font = ImageFont.load_default(size=fsize)
    except TypeError:  # Pillow < 10.1
        font = ImageFont.load_default()
    for b in boxes:
        xywh = _xywh(b.get("bbox"))
        if not xywh or xywh[2] <= 0 or xywh[3] <= 0:
            continue
        x, y, w, h = (v * scale for v in xywh)
        color = tuple(b.get("color") or BLUE)
        draw.rectangle([x, y, x + w, y + h], outline=color, width=b.get("width", width))
        if label := b.get("label"):
            th = fsize + 6
            tw = draw.textlength(label, font=font) + 8
            ty = y - th if y >= th else y + h
            draw.rectangle([x, ty, x + tw, ty + th], fill=color)
            draw.text((x + 4, ty + 2), label, fill=(255, 255, 255), font=font)
    return img


def human_section_boxes(human: dict | None) -> list[dict]:
    """Human scan sections, all one color: page structure only, no score or "weak" judgement."""
    return [{"bbox": s.get("bbox"), "color": BLUE, "label": f"{s.get('idx')}: {str(s.get('name', ''))[:30]}",
             "width": 3}
            for s in ((human or {}).get("capture") or {}).get("sections") or []]


def click_color(click: dict) -> tuple[int, int, int]:
    ok, bad = click.get("n_on_successful_runs", 0), click.get("n_on_failed_runs", 0)
    return GREEN if ok and not bad else RED if bad and not ok else AMBER


def click_boxes(agent: dict | None) -> list[dict]:
    """Agent clicks: green = only on successful runs, red = only on failed runs, amber = both."""
    out = []
    for c in (agent or {}).get("clicks") or []:
        label = f"{c.get('text', '')[:24]} x{c.get('n_clicks', 0)}"
        if c.get("n_on_failed_runs"):
            label += f" ({c['n_on_failed_runs']} failed)"
        out.append({"bbox": c.get("bbox"), "color": click_color(c), "label": label})
    return out


def brain_effect(e: dict) -> float:
    dm = e.get("delta_margin") or {}
    return sum(abs(v) for v in dm.values()) / len(dm) if dm else 0.0


def brain_boxes(agent: dict | None, top: int = 8) -> list[dict]:
    """The open model's strongest element effects (removal tests), thicker box = bigger effect."""
    els = [e for e in ((agent or {}).get("brain") or {}).get("elements", [])
           if e.get("bbox") and not e.get("own_label")]
    els = sorted(els, key=brain_effect, reverse=True)[:top]
    mx = max((brain_effect(e) for e in els), default=0.0) or 1.0
    return [{"bbox": e["bbox"], "color": PURPLE if e.get("signal") else AMBER,
             "width": 2 + round(6 * brain_effect(e) / mx),
             "label": f"{brain_effect(e):.2f} nats" + ("" if e.get("signal") else " (noise)")} for e in els]


# ---------------------------------------------------------------------------
# Agent runs table
# ---------------------------------------------------------------------------


def runs_table(agent: dict | None) -> list[dict]:
    """One row per task x channel x model."""
    groups: dict[tuple[str, str, str], list[dict]] = {}
    for r in (agent or {}).get("runs") or []:
        groups.setdefault((r["task_id"], r["channel"], r["model"]), []).append(r)
    rows = []
    for (task, ch, model), rs in sorted(groups.items()):
        eff = [r["efficiency"] for r in rs if r.get("efficiency") is not None]
        rows.append({
            "Task": task.split("/", 1)[-1], "Channel": "MCP" if ch == "mcp" else "Browser", "Model": model,
            "Success": f"{sum(1 for r in rs if r.get('success'))}/{len(rs)}",
            "Median turns": median(r.get("total_steps") or 0 for r in rs),
            "Shortest": rs[0].get("shortest_known_path"),
            "Efficiency": round(median(eff), 2) if eff else None,
            "Cost / run ($)": round(sum(r.get("total_cost_usd") or 0 for r in rs) / len(rs), 4),
            "Failures": ", ".join(sorted({r["failure_type"] for r in rs if r.get("failure_type")})) or "",
        })
    return rows


def run_steps(run: dict) -> list[dict]:
    return [{"#": s.get("n"), "Tool": str(s.get("tool", "")).replace("mcp__", "").replace("__", "."),
             "Clicked": s.get("clicked_text", ""), "URL after": s.get("url_after", "")}
            for s in run.get("steps") or []]


# ---------------------------------------------------------------------------
# Fixes: wording by claim
# ---------------------------------------------------------------------------


def claim_phrase(claim: str, runs: int | None = None) -> str:
    """How a piece of evidence is worded in the UI, by how it was produced (project-context §7)."""
    if claim == "heuristic":
        return "page structure check"
    if claim == "prediction":
        return "predicted"
    if claim == "behavior":
        return f"observed in {runs} runs" if runs else "observed in runs"
    if claim == "intervention":
        return "tested by editing the page"
    return ""


AFFECTS_COLOR = {"Both": "violet", "Humans": "blue", "AI shoppers": "green"}
SEVERITY_COLOR = {"critical": "red", "warning": "orange", "info": "gray"}


def badges(sugg: dict) -> str:
    """Streamlit markdown badges: who it affects, severity, priority."""
    aff = affects_label(sugg.get("affects", []))
    sev = sugg.get("severity", "")
    out = [f":{AFFECTS_COLOR.get(aff, 'gray')}-badge[{aff}]" if aff else "",
           f":{SEVERITY_COLOR.get(sev, 'gray')}-badge[{sev}]" if sev else "",
           f":gray-badge[priority {sugg.get('priority', 0)}]"]
    return " ".join(x for x in out if x)


def affects_label(affects: list[str]) -> str:
    s = set(affects or [])
    return "Both" if {"human", "agent"} <= s else "Humans" if "human" in s else "AI shoppers" if s else ""


def evidence_by_side(sugg: dict, findings: list[dict]) -> dict[str, list[str]]:
    """{"human": [...], "agent": [...]}: each finding's summary, prefixed with its claim wording.
    Falls back to the suggestion's own `why` strings when its findings aren't in the report."""
    by_id = {f["finding_id"]: f for f in findings or []}
    out: dict[str, list[str]] = {}
    fs = [by_id[i] for i in sugg.get("finding_ids") or [] if i in by_id]
    if fs:
        for f in fs:
            runs = (f.get("evidence") or {}).get("runs")
            if f.get("claim") == "behavior" and not runs and (f.get("evidence") or {}).get("verification"):
                runs = f["evidence"]["verification"].get("n")
            phrase = claim_phrase(f.get("claim", ""), runs)
            text = f.get("summary") or f.get("title", "")
            out.setdefault(f["side"], []).append(f"{phrase.capitalize()}: {text}" if phrase else text)
    else:
        for side, lines in (sugg.get("why") or {}).items():
            out[side] = list(lines)
    return {k: out[k] for k in ("human", "agent") if k in out}


def verified_line(v: dict | None) -> str:
    if not v:
        return ""
    pct = lambda x: f"{x:.0%}" if isinstance(x, (int, float)) and 0 <= x <= 1 else str(x)  # noqa: E731
    s = f"{v.get('metric', 'rate')}: {pct(v.get('before'))} before, {pct(v.get('after'))} after the fix"
    if v.get("control") is not None:
        s += f", {pct(v['control'])} with a same-size control edit"
    if v.get("n"):
        s += f" ({v['n']} runs each)"
    return s
