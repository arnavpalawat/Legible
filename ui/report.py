"""Combined Legible store report: how humans and AI shoppers see one store page, and what to fix.

    streamlit run ui/report.py -- --dir ui/fixtures/glowup
    streamlit run ui/report.py -- --agent agent_scan_result.json [--human scan_result.json] \
        [--suggestions suggestions.json] [--screenshot screenshot.png]

Reads scan_result.json (human, optional), agent_scan_result.json and suggestions.json (optional) from the folder.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import streamlit as st
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ui import report_lib as rl  # noqa: E402


def _args() -> argparse.Namespace:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=str(ROOT / "ui" / "fixtures" / "glowup"))
    ap.add_argument("--human")
    ap.add_argument("--agent")
    ap.add_argument("--suggestions")
    ap.add_argument("--screenshot")
    return ap.parse_known_args(sys.argv[1:])[0]


def human_note(p: rl.PageInputs) -> str:
    """One line on what the human side of this report is, and isn't."""
    if not p.human:
        return "Humans: no human scan for this page yet."
    gaze = "predicted gaze (Foveacast) below" if p.heatmaps else "no predicted-gaze heatmap saved with this scan"
    stim = rl.tribe_stimulus(p.human)
    brain = ("the TRIBE brain model ran on real data" + (f" from a thin input ({stim})" if stim else "")
             + "; it predicts activity of brain regions, not emotions" if rl.tribe_real(p.human) else "nothing from the TRIBE brain model is shown, because it did not run on real data for this scan")
    return f"Humans: {gaze}; {brain}. Predictions about an average viewer, not measurements of real visitors."


def header(p: rl.PageInputs, top: list[dict]) -> None:
    st.title("Legible store report")
    st.markdown(f"**{p.url or 'unknown page'}**")
    st.caption(human_note(p))
    c1, c2 = st.columns(2)
    a = rl.agent_summary(p.agent)
    c1.metric("AI shoppers", f"{a['succeeded']}/{a['runs']} runs succeeded" if a["runs"] else "no runs",
              help="Observed behavior: benchmark runs of AI shoppers on this store.")
    bits = []
    if a["median_turns"] is not None:
        bits.append(f"median {a['median_turns']:g} turns")
    if a["agent_score"] is not None:
        bits.append(f"agent score {a['agent_score']:g}" + (f" ({a['agent_score_from']})"
                                                         if a["agent_score_from"] else ""))
    c1.caption(" · ".join(bits))
    with c2:
        st.caption("Top fix")
        st.markdown(f"**{top[0]['title']}**" if top else "No fixes found")


def how_they_see_it(p: rl.PageInputs) -> None:
    if not p.screenshot:
        st.info("No page screenshot in this folder (screenshot.png), so nothing to draw on.")
        return
    shot = Image.open(p.screenshot)
    width = ((p.agent or {}).get("meta") or {}).get("capture_width_px") or rl.CAPTURE_WIDTH
    left, right = st.columns(2)
    with left:
        st.subheader("How humans see it")
        if p.heatmaps:
            for label, path in p.heatmaps:
                st.image(str(path), caption=f"{rl.GAZE_CAPTION} ({label})", width="stretch")
        elif p.human:
            st.image(rl.draw_boxes(shot, rl.human_section_boxes(p.human), page_width=width),
                     caption="Page sections from the human scan.", width="stretch")
            st.caption("No predicted-gaze heatmap saved with this scan.")
        else:
            st.image(shot, width="stretch")
            st.caption("No human scan for this page yet.")
        if series := rl.tribe_series(p.human):
            st.line_chart(series, x="seconds", y=[k for k in series if k != "seconds"])
            stim = rl.tribe_stimulus(p.human)
            st.caption("Predicted activity of these cortical regions for an average viewer over the scroll (TRIBE v2, "
                       "z-scored over this scroll, 0 = its average). A model prediction, not a brain measurement or an emotion."
                       + (f" Input was thin: {stim}." if stim else ""))
    with right:
        st.subheader("How AI shoppers see it")
        st.image(rl.draw_boxes(shot, rl.click_boxes(p.agent), page_width=width),
                 caption="Where AI shoppers clicked. Green = clicked on successful runs, red = on failed runs, "
                         "amber = both.", width="stretch")
        brain = (p.agent or {}).get("brain")
        if brain:
            st.image(rl.draw_boxes(shot, rl.brain_boxes(p.agent), page_width=width),
                     caption=f"Open model ({brain.get('model') or 'Qwen'}) only: the page elements that moved its "
                             "choice most when removed (thicker = bigger effect). Claude and other closed models "
                             "are measured by behavior, not internals.", width="stretch")
            st.caption(f"Open model's choice: {brain.get('choice')} · runner-up: {brain.get('runner_up')}")


def agent_runs(p: rl.PageInputs) -> None:
    st.header("Agent runs")
    rows = rl.runs_table(p.agent)
    if not rows:
        st.caption("No agent runs for this page.")
        return
    st.dataframe(rows, hide_index=True, width="stretch")
    st.caption("Efficiency = shortest known path / turns taken, on successful runs. MCP runs use the store's "
               "MCP server, which returns a checkout link; agents never pay.")
    for r in (p.agent or {}).get("runs") or []:
        ok = "succeeded" if r.get("success") else f"failed ({r.get('failure_type') or 'unknown'})"
        with st.expander(f"{r['run_id']}: {ok}, {r.get('total_steps')} turns"):
            st.dataframe(rl.run_steps(r), hide_index=True, width="stretch")
            if r.get("checkout"):
                st.caption(f"Checkout link reached: {r['checkout']}")


def fixes(p: rl.PageInputs, sugg: list[dict]) -> None:
    st.header("Fixes")
    if not rl.shared_suggestions(sugg):
        st.info(rl.NO_SHARED)
    if not sugg:
        st.caption("No fixes found for this page.")
        return
    findings = (p.suggestions or {}).get("findings") or []
    for s in sugg:
        with st.container(border=True):
            st.markdown(f"#### {s.get('title', '')}")
            st.markdown(rl.badges(s))
            st.markdown(f"**Fix:** {s.get('fix', '')}")
            anchor = s.get("anchor") or {}
            if anchor.get("element_text") or anchor.get("section_name"):
                st.caption(f"Where: {anchor.get('element_text') or anchor.get('section_name')}")
            for side, lines in rl.evidence_by_side(s, findings).items():
                st.markdown(f"**{rl.SIDE_LABEL[side]}:**\n" + "\n".join(f"- {x}" for x in lines))
            if v := rl.verified_line(s.get("verified")):
                st.markdown(f"**Checked by rerun:** {v}")


def agent_ready(p: rl.PageInputs) -> None:
    st.header("Make your store agent-ready")
    st.markdown("Give AI shoppers your store's own MCP server: they get your catalog, plans and policies, and "
                "come back with a checkout link for the buyer. Agents never pay.")
    st.code(rl.mcp_url(p.url), language=None)
    st.link_button(f"Get Legible for your store, {rl.LEGIBLE_PRICE} on Whop", rl.LEGIBLE_CHECKOUT)


def main() -> None:
    st.set_page_config(page_title="Legible store report", layout="wide")
    a = _args()
    p = rl.load_page(a.dir, human=a.human, agent=a.agent, suggestions=a.suggestions, screenshot=a.screenshot)
    if not p.agent and not p.human:
        st.error(f"No scan files found in {a.dir}.")
        return
    sugg = rl.sorted_suggestions(p.suggestions)
    header(p, sugg)
    st.divider()
    how_they_see_it(p)
    st.divider()
    agent_runs(p)
    st.divider()
    fixes(p, sugg)
    st.divider()
    agent_ready(p)


main()
