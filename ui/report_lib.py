"""Pure helpers for the combined store report (ui/report.py). No Streamlit in here, so it can be tested.

Inputs per page, all optional except the agent scan:
    scan_result.json         human scan (human/output/scan_result.py)
    agent_scan_result.json   agent scan (bench/scan_result.py)
    suggestions.json         SuggestionReport.to_dict() (suggest/); suggestions.sample.json is used, marked as
                             sample, only when there is no real report with suggestions
    screenshot.png           the 1280px-wide page capture both scans' boxes are drawn on

Wording follows project-context §7: human numbers are predictions about an average viewer (Foveacast predicts
gaze, TRIBE gives brain composites; neither is eye-tracking), agent numbers are observed behavior, and
agent-brain internals are the open model's (Qwen) only.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from statistics import median
from urllib.parse import urlsplit

from PIL import Image, ImageDraw, ImageFont

MCP_BASE = "https://legibleperi.netlify.app/mcp/"
CAPTURE_WIDTH = 1280

# Box colors (RGB)
GREEN = (22, 163, 74)
RED = (220, 38, 38)
AMBER = (217, 119, 6)
BLUE = (37, 99, 235)
PURPLE = (147, 51, 234)

SIDE_LABEL = {"human": "Humans", "agent": "AI shoppers"}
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
    suggestions_are_sample: bool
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
              suggestions: str | None = None, screenshot: str | None = None,
              sample: bool | None = None) -> PageInputs:
    """Load one page's inputs from a folder and/or explicit file paths (explicit paths win).
    sample: None = use suggestions.sample.json only if there are no real suggestions; True = use it anyway."""
    d = Path(folder) if folder else None
    pick = lambda explicit, name: Path(explicit) if explicit else (d / name if d else None)  # noqa: E731
    h = _read_json(pick(human, "scan_result.json"))
    a = _read_json(pick(agent, "agent_scan_result.json"))
    s = _read_json(pick(suggestions, "suggestions.json"))
    is_sample = False
    want_sample = sample if sample is not None else not (s and s.get("suggestions"))
    if want_sample and d and (smp := _read_json(d / "suggestions.sample.json")):
        s, is_sample = smp, True
    shot = Path(screenshot) if screenshot else None
    if not (shot and shot.exists()):
        shot = next((p for p in (
            d / "screenshot.png" if d else None,
            _resolve(d, ((a or {}).get("capture") or {}).get("screenshot_path")),
            _resolve(d, ((h or {}).get("capture") or {}).get("screenshot_path")),
        ) if p and p.exists()), None)
    return PageInputs(folder=d, human=h, agent=a, suggestions=s, suggestions_are_sample=is_sample,
                      screenshot=shot, heatmaps=find_heatmaps(d, h))


# ---------------------------------------------------------------------------
# Header numbers
# ---------------------------------------------------------------------------


def human_score(human: dict | None) -> float | None:
    return ((human or {}).get("scores") or {}).get("human_score")


def agent_summary(agent: dict | None) -> dict:
    """Runs succeeded / total, median turns, agent_score."""
    runs = (agent or {}).get("runs") or []
    turns = [r["total_steps"] for r in runs if r.get("total_steps") is not None]
    return {"succeeded": sum(1 for r in runs if r.get("success")), "runs": len(runs),
            "median_turns": median(turns) if turns else None,
            "agent_score": ((agent or {}).get("scores") or {}).get("agent_score"),
            "agent_score_from": ((agent or {}).get("scores") or {}).get("agent_score_from")}


def sorted_suggestions(report: dict | None) -> list[dict]:
    return sorted((report or {}).get("suggestions") or [],
                  key=lambda s: (-(s.get("priority") or 0), SEVERITY_ORDER.get(s.get("severity"), 3)))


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
    """Human scan sections; weak sections (per the human scan's own scores) in red, others in blue."""
    weak = {p["section_idx"] for p in ((human or {}).get("scores") or {}).get("per_section", [])
            if p.get("is_weak")}
    return [{"bbox": s.get("bbox"), "color": RED if s.get("idx") in weak else BLUE,
             "label": f"{s.get('idx')}: {str(s.get('name', ''))[:30]}", "width": 3}
            for s in ((human or {}).get("capture") or {}).get("sections", [])]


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


def badges(sugg: dict, sample: bool = False) -> str:
    """Streamlit markdown badges: who it affects, severity, priority (and SAMPLE)."""
    aff = affects_label(sugg.get("affects", []))
    sev = sugg.get("severity", "")
    out = [f":{AFFECTS_COLOR.get(aff, 'gray')}-badge[{aff}]" if aff else "",
           f":{SEVERITY_COLOR.get(sev, 'gray')}-badge[{sev}]" if sev else "",
           f":gray-badge[priority {sugg.get('priority', 0)}]",
           ":orange-badge[SAMPLE]" if sample else ""]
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
