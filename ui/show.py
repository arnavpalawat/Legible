"""Animated version of the store report, as one self-contained HTML file.

    python -m ui.show --dir ui/fixtures/glowup -o legible_report.html --open

Same inputs as ui/report.py, read through report_lib, so the same rules decide what may be shown and how each
claim is worded. Only the presentation differs: the page comes apart in an exploded view as you scroll.
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import webbrowser
from pathlib import Path

from PIL import Image

from ui import report_lib as rl

_TEMPLATE = Path(__file__).with_name("show.html")
_TONE = {rl.GREEN: "ok", rl.RED: "bad", rl.AMBER: "mixed", rl.PURPLE: "signal", rl.BLUE: "plain"}


def _jpeg(path: Path) -> str:
    buf = io.BytesIO()
    Image.open(path).convert("RGB").save(buf, "JPEG", quality=82)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def _boxes(boxes: list[dict]) -> list[dict]:
    """report_lib boxes with the colour turned into its meaning, and unusable boxes dropped."""
    out = []
    for b in boxes:
        xywh = rl._xywh(b.get("bbox"))
        if xywh and xywh[2] > 0 and xywh[3] > 0:
            out.append({"box": list(xywh), "tone": _TONE.get(tuple(b.get("color") or rl.BLUE), "plain"),
                        "label": b.get("label", ""), "weight": b.get("width", 6)})
    return out


def human_note(p: rl.PageInputs) -> str:
    """What the human side of this report is, and isn't (same statement as ui/report.py's header note)."""
    if not p.human:
        return "No human scan for this page yet."
    gaze = "Gaze is predicted by Foveacast" if p.heatmaps else "No predicted-gaze heatmap was saved with this scan"
    stim = rl.tribe_stimulus(p.human)
    if rl.tribe_real(p.human):
        brain = ("The TRIBE brain model ran on real data" + (f" from a thin input ({stim})" if stim else "")
                 + ". It predicts activity of brain regions, not emotions")
    else:
        brain = "Nothing from the TRIBE brain model is shown, because it did not run on real data for this scan"
    return f"{gaze}. {brain}. These are predictions about an average viewer, not measurements of real visitors."


def build_data(p: rl.PageInputs) -> dict:
    sugg = rl.sorted_suggestions(p.suggestions)
    findings = (p.suggestions or {}).get("findings") or []
    agent = p.agent or {}
    brain = agent.get("brain")
    size = Image.open(p.screenshot).size if p.screenshot else (rl.CAPTURE_WIDTH, 800)
    width = (agent.get("meta") or {}).get("capture_width_px") or rl.CAPTURE_WIDTH
    series = rl.tribe_series(p.human)  # None unless the scan says TRIBE ran on real data
    onscreen = None
    if series:  # the section the scroll was on at each timestep, from the scan's own scroll log
        names = {sec.get("idx"): sec.get("name") for sec in ((p.human or {}).get("capture") or {}).get("sections") or []}
        marks = ((p.human or {}).get("brain") or {}).get("section_assignments") or []
        if len(marks) == len(series["seconds"]):
            onscreen = [names.get(m) for m in marks]
    return {
        "url": p.url,
        "note": human_note(p),
        "summary": rl.agent_summary(p.agent),
        "shot": _jpeg(p.screenshot) if p.screenshot else None,
        "page": [width, width * size[1] / size[0]],  # page px, the unit every box is in
        "gaze": [{"label": label, "src": _jpeg(path)} for label, path in p.heatmaps],
        "gaze_caption": rl.GAZE_CAPTION,
        "sections": _boxes(rl.human_section_boxes(p.human)),
        "clicks": _boxes(rl.click_boxes(p.agent)),
        "brain": brain and {"boxes": _boxes(rl.brain_boxes(p.agent)), "model": brain.get("model") or "Qwen",
                            "choice": brain.get("choice"), "runner_up": brain.get("runner_up")},
        "series": series,
        "onscreen": onscreen,
        "stimulus": rl.tribe_stimulus(p.human),
        "rows": rl.runs_table(p.agent),
        "runs": [{"id": r["run_id"], "ok": bool(r.get("success")), "failure": r.get("failure_type"),
                  "turns": r.get("total_steps"), "steps": rl.run_steps(r), "checkout": r.get("checkout")}
                 for r in agent.get("runs") or []],
        "fixes": [{
            "title": s.get("title", ""), "fix": s.get("fix", ""), "affects": rl.affects_label(s.get("affects", [])),
            "severity": s.get("severity", ""), "priority": s.get("priority", 0),
            "where": (s.get("anchor") or {}).get("element_text") or (s.get("anchor") or {}).get("section_name") or "",
            "evidence": {rl.SIDE_LABEL[k]: v for k, v in rl.evidence_by_side(s, findings).items()},
            "verified": rl.verified_line(s.get("verified")),
        } for s in sugg],
        "no_shared": "" if rl.shared_suggestions(sugg) else rl.NO_SHARED,
        "mcp_url": rl.mcp_url(p.url),
        "checkout": rl.LEGIBLE_CHECKOUT,
        "price": rl.LEGIBLE_PRICE,
    }


def build_html(p: rl.PageInputs) -> str:
    # "</" would end the <script> the data sits in; every string reaches the page as text, never as HTML.
    return _TEMPLATE.read_text(encoding="utf-8").replace("__DATA__", json.dumps(build_data(p)).replace("</", "<\\/"))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dir", default=str(Path(__file__).parent / "fixtures" / "glowup"))
    ap.add_argument("--human")
    ap.add_argument("--agent")
    ap.add_argument("--suggestions")
    ap.add_argument("--screenshot")
    ap.add_argument("-o", "--out", default="legible_report.html")
    ap.add_argument("--open", action="store_true", help="open the file in the default browser")
    a = ap.parse_args()
    p = rl.load_page(a.dir, human=a.human, agent=a.agent, suggestions=a.suggestions, screenshot=a.screenshot)
    if not p.agent and not p.human:
        raise SystemExit(f"No scan files found in {a.dir}.")
    out = Path(a.out).resolve()
    out.write_text(build_html(p), encoding="utf-8")
    print(out)
    if a.open:
        webbrowser.open(out.as_uri())


if __name__ == "__main__":
    main()
