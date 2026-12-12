"""Streamlit demo for the Human Benchmarking pipeline (Layers 1–6).

Run:  streamlit run human/app.py

Layer 1 — Page capture (Playwright)
Layer 2 — Foveacast gaze prediction (ONNX, CPU)
Layer 3 — TRIBE v2 brain composites + consumer behavior (GPU or synthetic fallback)
Layer 4 — Scroll behavior analysis
Layer 5 — Behavior compilation (gaze + brain + scroll → unified profiles)
Layer 6 — Outputs: full-page overlay, Claude fix, JSON export, report
"""

from __future__ import annotations

import asyncio
import json
import logging
import shutil
import sys
import tempfile
from pathlib import Path

# `streamlit run human/app.py` puts human/ on the path, not the repo root the `human.` imports need.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import streamlit as st
import streamlit.components.v1 as components
from PIL import Image, ImageDraw

from human.visualization.report_page import build_report_html
from human.visualization.spotlight import landing_html

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Page config
# ---------------------------------------------------------------------------

_dot = Image.new("RGBA", (64, 64))
ImageDraw.Draw(_dot).ellipse((8, 8, 56, 56), fill="#ff8a3d")  # the wordmark's full stop, as the tab icon
st.set_page_config(page_title="Legible · Human benchmark", page_icon=_dot, layout="wide")

# Colours and corners come from .streamlit/config.toml; this is what the theme cannot express.
st.markdown(
    """<style>
    .wordmark { margin: 0 0 4px; font-size: 20px; line-height: 24px; font-weight: 600; }
    .wordmark span { color: #ff8a3d; }
    [data-testid="stMarkdownContainer"] h2 { font-size: 28px; font-weight: 500; letter-spacing: 0; }
    [data-testid="stSidebar"] [data-testid="stBaseButton-primary"] {
        background: #ededed; border-color: #ededed; color: #141415; }
    [data-testid="stSidebar"] [data-testid="stBaseButton-primary"]:hover { background: #fff; border-color: #fff; }
    </style>""",
    unsafe_allow_html=True,
)

# ---------------------------------------------------------------------------
# Cached pipeline components
# ---------------------------------------------------------------------------


@st.cache_resource
def _get_foveacast():
    from human.inference.foveacast_runner import FoveacastRunner
    return FoveacastRunner()


@st.cache_resource
def _get_tribe_model():
    """Load TRIBE v2 on GPU. Returns None if unavailable."""
    try:
        import torch
        if not torch.cuda.is_available():
            return None
        from human.inference.tribe_runner import load_model
        return load_model()
    except Exception as e:
        logger.warning("TRIBE v2 not available: %s", e)
        return None


@st.cache_resource
def _get_atlas():
    """Load brain atlas + composite masks. Returns (atlas, masks) or (None, None)."""
    try:
        from human.analysis.atlas import load_atlas, build_composite_masks
        atlas = load_atlas()
        masks = build_composite_masks(atlas)
        return atlas, masks
    except Exception as e:
        logger.warning("Atlas not available: %s", e)
        return None, None


def _tribe_available() -> bool:
    """Check if TRIBE can run (GPU + deps)."""
    try:
        import torch
        return torch.cuda.is_available()
    except ImportError:
        return False


async def _capture(url: str, out_dir: Path):
    """Run Layer 1 capture."""
    from playwright.async_api import async_playwright
    from human.capture.crops import capture_screenshot, generate_section_crops
    from human.capture.elements import extract_interactive_elements
    from human.capture.sections import extract_sections
    from human.capture.scroll import smooth_scroll

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        page = await browser.new_page(viewport={"width": 1280, "height": 800})
        await page.goto(url, wait_until="networkidle", timeout=60_000)

        sections = await extract_sections(page)
        elements = await extract_interactive_elements(page, sections)

        # Scroll recording
        scroll_log, video_path = await smooth_scroll(page, out_dir)

        # Screenshot (scroll back to top)
        await page.evaluate("window.scrollTo(0, 0)")
        await page.wait_for_timeout(300)
        ss_path = await capture_screenshot(page, out_dir)

        await browser.close()

    crops = generate_section_crops(ss_path, sections, out_dir / "crops")
    return ss_path, sections, elements, crops, scroll_log


def _run_capture(url: str, out_dir: Path):
    return asyncio.run(_capture(url, out_dir))


def _run_tribe_pipeline(work_dir, sections, elements, scroll_log, screenshot_path):
    """Run Layer 3: TRIBE inference + composites + consumer behavior."""
    from human.config import TribePrediction, FSAVERAGE5_TOTAL_VERTICES
    from human.analysis.composites import extract_composites, compute_section_means
    from human.analysis.section_mapper import map_timesteps_to_sections
    from human.analysis.weak_moments import detect_weak_moments
    from human.analysis.consumer_behavior import analyze_consumer_behavior

    tribe_model = _get_tribe_model()
    atlas, masks = _get_atlas()
    used_real_tribe = False

    if tribe_model is not None and masks is not None:
        try:
            from human.inference.video_prep import normalize_video
            from human.capture.models import CaptureResult

            capture = CaptureResult(
                url="", screenshot_path=screenshot_path, video_path=None,
                scroll_log=scroll_log, sections=sections, elements=elements, crops=[],
            )
            video_path, audio_path = normalize_video(capture, work_dir / "tribe")
            preds = tribe_model.predict(video_path, audio_path)
            used_real_tribe = True
        except Exception as e:
            logger.warning("TRIBE inference failed: %s — using synthetic fallback", e)
            tribe_model = None

    if tribe_model is None or masks is None:
        T = max(10, len(scroll_log) // 10) if scroll_log else 15
        rng = np.random.default_rng(hash(str(sections)[:50]) % 2**32)
        vertices = rng.standard_normal((T, FSAVERAGE5_TOTAL_VERTICES)).astype(np.float32)
        timestamps = np.arange(T, dtype=np.float32) + 5.0
        preds = TribePrediction(vertices=vertices, timestamps=timestamps)

        if masks is None:
            masks = {}
            for name in ('attention', 'engagement', 'reward', 'decision'):
                m = np.zeros(FSAVERAGE5_TOTAL_VERTICES, dtype=np.bool_)
                m[rng.choice(FSAVERAGE5_TOTAL_VERTICES, 500, replace=False)] = True
                masks[name] = m

    timeseries = extract_composites(preds, masks)
    section_assignments = map_timesteps_to_sections(preds, scroll_log, sections)
    section_means = compute_section_means(timeseries, section_assignments)
    weak_moments = detect_weak_moments(timeseries, section_assignments)

    report = analyze_consumer_behavior(
        timeseries, section_means, sections, elements, weak_moments,
    )

    return {
        "timeseries": timeseries,
        "section_assignments": section_assignments,
        "section_means": section_means,
        "weak_moments": weak_moments,
        "report": report,
        "real_tribe": used_real_tribe,
        "preds": preds,
        "masks": masks,
    }


# ---------------------------------------------------------------------------
# Sidebar
# ---------------------------------------------------------------------------

with st.sidebar:
    st.markdown('<p class="wordmark">Legible<span>.</span></p>', unsafe_allow_html=True)
    st.caption("Human benchmark")

    url = st.text_input(
        "Store page",
        value="https://whop.com/tpnetrading/",
        placeholder="https://whop.com/your-store/",
    )

    analyze = st.button("Scan", type="primary", use_container_width=True)

    st.divider()
    gpu_ok = _tribe_available()
    st.caption(
        "A scan runs six steps\n\n"
        "1. Page capture\n"
        "2. Gaze prediction at 1, 3 and 7 s (Foveacast)\n"
        "3. Brain composites (TRIBE v2)\n"
        "4. Scroll analysis\n"
        "5. Behavior compilation\n"
        "6. Scan data export\n\n"
        + ("Brain model: TRIBE v2 on this GPU" if gpu_ok else "Brain model: placeholder data, no GPU found")
    )

# ---------------------------------------------------------------------------
# Main area
# ---------------------------------------------------------------------------

body = st.empty()  # the welcome text or the report; emptied while a scan runs

if analyze and url:
    st.session_state["entered"] = True  # the full-screen opener shows once per session
    st.session_state.pop("report", None)
    body.empty()
    progress = st.empty()  # the step list; cleared once the report is ready
    steps = progress.container()
    work_dir = Path(tempfile.mkdtemp(prefix="legible_"))
    report_dir = work_dir / "report"
    report_dir.mkdir(parents=True, exist_ok=True)

    # =====================================================================
    # LAYER 1 — Capture
    # =====================================================================
    with steps.status("Capturing the page", expanded=True) as status:
        st.write(f"Opening `{url}`")
        ss_path, sections, elements, crops, scroll_log = _run_capture(url, work_dir)
        status.update(
            label=f"Page captured: {len(sections)} sections, {len(elements)} elements",
            state="complete",
        )

    # =====================================================================
    # LAYER 2 — Foveacast gaze
    # =====================================================================
    with steps.status("Predicting gaze") as status:
        from human.analysis.saliency import analyze_all_sections
        from human.visualization.heatmap import overlay_heatmap

        runner = _get_foveacast()
        saliency_results = analyze_all_sections(crops, runner, elements)
        status.update(
            label=f"Gaze predicted for {len(saliency_results)} sections",
            state="complete",
        )

    # =====================================================================
    # LAYER 3 — TRIBE v2 brain composites + consumer behavior
    # =====================================================================
    with steps.status("Computing brain composites") as status:
        tribe_data = _run_tribe_pipeline(work_dir, sections, elements, scroll_log, ss_path)
        report = tribe_data["report"]
        label = "Brain composites ready"
        if not tribe_data["real_tribe"]:
            label += " (placeholder data, no GPU)"
        status.update(label=label, state="complete")

    # =====================================================================
    # LAYER 4 — Scroll behavior analysis
    # =====================================================================
    with steps.status("Analyzing scroll") as status:
        from human.analysis.scroll import analyze_scroll_behavior
        scroll_behaviors = analyze_scroll_behavior(scroll_log, sections)
        status.update(
            label=f"Scroll analyzed: {len(scroll_behaviors)} sections with scroll data",
            state="complete",
        )

    # =====================================================================
    # LAYER 5 — Behavior compilation
    # =====================================================================
    with steps.status("Compiling behavior profiles") as status:
        from human.analysis.behavior_profile import compile_behavior
        compilation = compile_behavior(
            url=url,
            sections=sections,
            saliency_results=saliency_results,
            behavior_report=report,
            scroll_behaviors=scroll_behaviors,
            weak_moments=tribe_data["weak_moments"],
            section_means=tribe_data["section_means"],
        )
        status.update(
            label=f"Profiles compiled: human score {compilation.human_score:.0f} of 100",
            state="complete",
        )

    # =====================================================================
    # FULL DIAGNOSIS (Layers 2 + 3 combined)
    # =====================================================================
    # Diagnosis/recommendation layer removed — raw data output only.

    # =====================================================================
    # LAYER 6 — Outputs & exports
    # =====================================================================
    with steps.status("Writing scan data") as status:
        # Unified scan result JSON — all layer data, no interpretation
        from human.output.scan_result import build_scan_result, write_scan_result
        from human.visualization.report import build_artifact_manifest

        try:
            import torch as _torch
            gpu_available = _torch.cuda.is_available()
        except ImportError:
            gpu_available = False

        from human.capture.models import CaptureResult

        scan_result = build_scan_result(
            capture=CaptureResult(
                url=url, screenshot_path=ss_path, video_path=None, scroll_log=scroll_log,
                sections=sections, elements=elements, crops=crops,
            ),
            saliency_results=saliency_results,
            tribe_data=tribe_data,
            scroll_behaviors=scroll_behaviors,
            compilation=compilation,
            gpu_available=gpu_available,
            tribe_real=tribe_data.get("real_tribe", False),
        )
        write_scan_result(scan_result, report_dir / "scan_result.json")

        # Full-page overlay
        from human.visualization.page_overlay import compose_fullpage_heatmap, save_fullpage_overlay
        for w in ("1s", "3s", "7s"):
            save_fullpage_overlay(
                ss_path, sections, crops, saliency_results, runner,
                report_dir / f"fullpage_overlay_{w}.png", window=w,
            )

        # Timeline + radar
        try:
            from human.visualization.timeline import plot_composite_timeline, plot_section_radar
            plot_composite_timeline(
                tribe_data["timeseries"], tribe_data["weak_moments"],
                sections, tribe_data["section_assignments"],
                output_path=report_dir / "composite_timeline.png",
            )
            if tribe_data["section_means"]:
                plot_section_radar(
                    tribe_data["section_means"], sections,
                    output_path=report_dir / "section_radar.png",
                )
        except Exception as e:
            logger.warning("Visualization failed: %s", e)

        # Screenshot copy
        shutil.copy2(ss_path, report_dir / "screenshot.png")

        # Manifest
        build_artifact_manifest(report_dir)

        status.update(label="Scan data written", state="complete")

    # The results screen is one HTML page, kept for the session so a rerun does not drop it.
    st.session_state["report"] = build_report_html(
        json.loads((report_dir / "scan_result.json").read_text()), ss_path, crops, elements, runner.predict
    )
    progress.empty()

    # NOTE: Don't clean up work_dir here — the exported files stay available on disk

if st.session_state.get("report"):
    with body.container():
        st.markdown(  # the report brings its own margins
            "<style>[data-testid='stMainBlockContainer'] { padding: 0; max-width: none; }"
            " [data-testid='stMainBlockContainer'] iframe { display: block; }</style>",
            unsafe_allow_html=True,
        )
        # The page sets its own height once loaded; 2000 is the fallback, with scrolling.
        components.html(st.session_state["report"], height=2000, scrolling=True)
elif not url:
    body.info("Enter a store page in the sidebar and choose **Scan**")
else:
    with body.container():
        if not st.session_state.get("entered"):
            components.html(landing_html(), height=600)
        st.markdown(
            """
            ## Scan a store page

            Legible predicts where a first-time visitor's eyes land on a store page in the
            first seven seconds, and how each section of the page holds up as they scroll.

            Enter a store page in the sidebar and choose **Scan**. A scan takes about half a minute.

            Without a GPU the brain model is replaced by placeholder data, and the report says so.
            """
        )
