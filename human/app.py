"""Streamlit demo for the Human Benchmarking pipeline (Layers 1 + 2).

Run:  streamlit run human/app.py
"""

from __future__ import annotations

import asyncio
import shutil
import tempfile
from pathlib import Path

import numpy as np
import streamlit as st
from PIL import Image

# ---------------------------------------------------------------------------
# Page config
# ---------------------------------------------------------------------------

st.set_page_config(
    page_title="Human Benchmark · Gaze Analysis",
    page_icon="👁️",
    layout="wide",
)

# ---------------------------------------------------------------------------
# Cached pipeline components
# ---------------------------------------------------------------------------


@st.cache_resource
def _get_foveacast():
    from human.inference.foveacast_runner import FoveacastRunner

    return FoveacastRunner()


async def _capture(url: str, out_dir: Path):
    """Run Layer 1 capture and return (screenshot_path, sections, elements, crops)."""
    from playwright.async_api import async_playwright

    from human.capture.crops import capture_screenshot, generate_section_crops
    from human.capture.elements import extract_interactive_elements
    from human.capture.sections import extract_sections

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        page = await browser.new_page(viewport={"width": 1280, "height": 800})
        await page.goto(url, wait_until="networkidle", timeout=60_000)

        sections = await extract_sections(page)
        elements = await extract_interactive_elements(page, sections)

        await page.evaluate("window.scrollTo(0, 0)")
        await page.wait_for_timeout(300)
        ss_path = await capture_screenshot(page, out_dir)

        await browser.close()

    crops = generate_section_crops(ss_path, sections, out_dir / "crops")
    return ss_path, sections, elements, crops


def _run_capture(url: str, out_dir: Path):
    return asyncio.run(_capture(url, out_dir))


# ---------------------------------------------------------------------------
# Sidebar
# ---------------------------------------------------------------------------

with st.sidebar:
    st.title("👁️ Human Benchmark")
    st.caption("Gaze prediction · Layer 1 + 2 demo")
    st.divider()

    url = st.text_input(
        "Store URL",
        value="https://whop.com/tjr/",
        placeholder="https://whop.com/your-store/",
    )

    analyze = st.button("🔍 Analyze", type="primary", use_container_width=True)

    st.divider()
    st.markdown(
        "**How it works**\n\n"
        "1. Captures the page with Playwright\n"
        "2. Extracts sections & interactive elements\n"
        "3. Crops each section to 320×240\n"
        "4. Runs Foveacast (1s / 3s / 7s) for gaze prediction\n"
        "5. Scores CTA visibility & appeal"
    )

# ---------------------------------------------------------------------------
# Main area
# ---------------------------------------------------------------------------

if analyze and url:
    work_dir = Path(tempfile.mkdtemp(prefix="human_bench_"))

    # --- Layer 1 ---
    with st.status("🔄 Layer 1: Capturing page…", expanded=True) as status:
        st.write(f"Navigating to `{url}`")
        ss_path, sections, elements, crops = _run_capture(url, work_dir)
        status.update(
            label=f"✅ Layer 1 complete — {len(sections)} sections, {len(elements)} elements",
            state="complete",
        )

    # --- Layer 2 ---
    with st.status("🧠 Layer 2: Running Foveacast gaze prediction…", expanded=True) as status:
        from human.analysis.saliency import analyze_all_sections
        from human.visualization.heatmap import overlay_heatmap

        runner = _get_foveacast()
        saliency_results = analyze_all_sections(crops, runner, elements)
        status.update(
            label=f"✅ Layer 2 complete — {len(saliency_results)} sections scored",
            state="complete",
        )

    # --- Diagnosis ---
    with st.status("💡 Generating recommendations…", expanded=True) as status:
        from human.analysis.recommendations import diagnose_page_v2

        diagnosis = diagnose_page_v2(url, sections, elements, saliency_results)
        status.update(
            label=f"✅ Diagnosis complete — Grade: {diagnosis.grade}",
            state="complete",
        )

    # === RESULTS ===

    # --- Score Header ---
    st.divider()
    score_col, grade_col, summary_col = st.columns([1, 1, 3])
    with score_col:
        color = (
            "🟢" if diagnosis.overall_score >= 65
            else "🟡" if diagnosis.overall_score >= 40
            else "🔴"
        )
        st.metric("Overall Score", f"{color} {diagnosis.overall_score:.0f}/100")
    with grade_col:
        st.metric("Grade", diagnosis.grade)
    with summary_col:
        st.info(diagnosis.summary)

    # --- Category Scores ---
    if diagnosis.scores:
        st.subheader("Score Breakdown")
        score_cols = st.columns(len(diagnosis.scores))
        for i, (cat, val) in enumerate(diagnosis.scores.items()):
            with score_cols[i]:
                icon = "🟢" if val >= 70 else "🟡" if val >= 45 else "🔴"
                st.metric(cat, f"{icon} {val:.0f}")
    st.divider()

    # --- Recommendations ---
    st.header("💡 Recommendations")

    if diagnosis.recommendations:
        # Group by category
        categories = {}
        for rec in diagnosis.recommendations:
            cat = rec.category or "general"
            categories.setdefault(cat, []).append(rec)

        cat_labels = {
            "structure": "📐 Page Structure",
            "visual_hierarchy": "👁️ Visual Hierarchy",
            "engagement": "📈 Engagement",
            "layout": "📏 Layout & Balance",
            "first_impression": "⚡ First Impression",
            "cta": "🎯 CTA Visibility",
            "flow": "🔄 Content Flow",
            "trust": "🛡️ Trust & Credibility",
            "general": "📋 General",
        }

        for cat, cat_recs in categories.items():
            st.subheader(cat_labels.get(cat, cat))
            for rec in cat_recs:
                if rec.severity == "critical":
                    icon = "🔴"
                elif rec.severity == "warning":
                    icon = "🟡"
                else:
                    icon = "🔵"

                with st.expander(
                    f"{icon} **{rec.title}**",
                    expanded=(rec.severity == "critical"),
                ):
                    st.write(rec.description)
                    st.caption(f"`{rec.metric}`")
    else:
        st.success("No issues found — page looks great!")

    # --- Screenshot ---
    st.header("📸 Full-Page Screenshot")
    st.image(str(ss_path), use_container_width=True)

    # --- Heatmaps ---
    st.header("🔥 Gaze Heatmaps")

    if not crops:
        st.warning("No section crops generated — cannot run Foveacast.")
    else:
        window = st.radio(
            "Viewing window",
            ["1s", "3s", "7s"],
            horizontal=True,
            index=1,
            help="1s = first glance, 3s = quick scan, 7s = full viewing",
        )

        cols = st.columns(min(len(crops), 3))
        for i, crop in enumerate(crops):
            col = cols[i % len(cols)]
            img = Image.open(crop.crop_path)
            hmap = runner.predict(img, window)
            overlay = overlay_heatmap(img, hmap, alpha=0.5)

            with col:
                sec_name = next(
                    (s.name for s in sections if s.index == crop.section_idx),
                    f"Section {crop.section_idx}",
                )
                st.subheader(sec_name, divider="orange")
                st.image(overlay, caption=f"{window} gaze heatmap", use_container_width=True)

                # Find this section's saliency result
                sec_sal = next(
                    (r for r in saliency_results if r.section_idx == crop.section_idx),
                    None,
                )
                if sec_sal:
                    st.metric("Appeal", f"{sec_sal.appeal_score:.0%}")
                    wr = sec_sal.windows.get(window)
                    if wr:
                        cta_icon = "✅" if wr.gaze_hits_cta else "❌"
                        st.caption(
                            f"Mean: {wr.mean:.4f} | Peak: {wr.peak:.3f} | "
                            f"CTA gaze: {cta_icon}"
                        )

                with st.expander("Original crop"):
                    st.image(img, use_container_width=True)

    # --- Detailed Data ---
    with st.expander("📐 Sections & Elements (raw data)"):
        st.subheader("Sections")
        if sections:
            section_data = [
                {
                    "Index": s.index,
                    "Name": s.name,
                    "Y Position": f"{s.bbox.y:.0f}px",
                    "Height": f"{s.bbox.height:.0f}px",
                }
                for s in sections
            ]
            st.dataframe(section_data, use_container_width=True, hide_index=True)

        st.subheader("Interactive Elements")
        if elements:
            el_data = [
                {
                    "Tag": f"<{e.tag}>",
                    "Text": e.text[:60] or "(empty)",
                    "Section": e.section_idx if e.section_idx is not None else "—",
                    "Source": e.source,
                }
                for e in elements[:20]
            ]
            st.dataframe(el_data, use_container_width=True, hide_index=True)
            if len(elements) > 20:
                st.caption(f"Showing 20 of {len(elements)} elements.")

    # Cleanup
    shutil.rmtree(work_dir, ignore_errors=True)

elif not url:
    st.info("Enter a URL in the sidebar and click **Analyze** to begin.")
else:
    st.markdown(
        """
        ## Welcome

        This demo runs the **Human Benchmarking** pipeline on any webpage:

        - **Layer 1** captures the page, finds sections and interactive elements
        - **Layer 2** predicts where human eyes land using Foveacast (1s / 3s / 7s)
        - Shows gaze heatmaps and CTA visibility scores

        👈 Enter a URL in the sidebar and click **Analyze**.
        """
    )
