"""The store report told through a brain, as one self-contained HTML file.

    python -m ui.show --dir ui/fixtures/glowup -o legible_report.html --open

Same inputs as ui/report.py, read through report_lib, so the same rules decide what may be shown. The page is a
network of points in the shape of a brain; scrolling takes it apart, plays the brain model's prediction for the
scan, then tells a few findings from the scan one sentence at a time, and ends on the fixes.
"""

from __future__ import annotations

import argparse
import json
import webbrowser
from pathlib import Path

from ui import report_lib as rl

_TEMPLATE = Path(__file__).with_name("show.html")


def story(p: rl.PageInputs, series: dict | None, onscreen: list | None) -> list[dict]:
    """The steps told beside the brain. Each is one sentence, whether it is predicted or observed, and what the
    brain shows meanwhile: regions lit above (+1) or below (-1) their average, or the sheet shape for AI shoppers.
    The brain sentences only describe the predicted series (which region, when, what was on screen)."""
    steps = []
    if series:
        secs = series["seconds"]
        points = [(v, i, name) for name in series if name != "seconds" for i, v in enumerate(series[name])]
        for (v, i, name), word, sign in ((max(points), "highest", 1), (min(points), "lowest", -1)):
            region = name.split(" (")[0]
            where = f", while “{onscreen[i]}” is on screen" if onscreen and onscreen[i] else ""
            steps.append({"kind": "Predicted · brain model", "lit": {name: sign},
                          "text": f"{region[0].upper()}{region[1:]} activity is predicted {word} {secs[i]:g} seconds into the scroll{where}."})
    runs = rl.agent_summary(p.agent)
    if runs["runs"]:
        turns = f", in a median of {runs['median_turns']:g} turns" if runs["median_turns"] is not None else ""
        steps.append({"kind": "Observed · benchmark runs", "sheets": True,
                      "text": f"{runs['succeeded']} of {runs['runs']} AI shopper runs succeeded{turns}."})
    return steps


def build_data(p: rl.PageInputs) -> dict:
    series = rl.tribe_series(p.human)  # None unless the scan says TRIBE ran on real data
    onscreen = None
    if series:  # the section the scroll was on at each timestep, from the scan's own scroll log
        names = {sec.get("idx"): sec.get("name") for sec in ((p.human or {}).get("capture") or {}).get("sections") or []}
        marks = ((p.human or {}).get("brain") or {}).get("section_assignments") or []
        if len(marks) == len(series["seconds"]):
            onscreen = [names.get(m) for m in marks]
    return {
        "url": p.url,
        "series": series,
        "stimulus": rl.tribe_stimulus(p.human),
        "story": story(p, series, onscreen),
        "fixes": [{"title": s.get("title", ""), "fix": s.get("fix", "")} for s in rl.sorted_suggestions(p.suggestions)],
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
