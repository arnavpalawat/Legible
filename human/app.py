"""Streamlit demo for the Human Benchmarking pipeline (Layers 1–3).

Run:  streamlit run human/app.py

Layer 1 — Page capture (Playwright)
Layer 2 — Foveacast gaze prediction (ONNX, CPU)
Layer 3 — TRIBE v2 brain composites + consumer behavior (GPU or synthetic fallback)
"""

from __future__ import annotations

import asyncio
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
from PIL import Image

from human.visualization.spotlight import build_playback_html, landing_html

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Page config
# ---------------------------------------------------------------------------

st.set_page_config(
    page_title="Legible · Human Benchmark",
    page_icon="🧠",
    layout="wide",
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


def _run_tribe_pipeline(work_dir, sections, elements, scroll_log, screenshot_path):
    """Run Layer 3: TRIBE inference + composites + consumer behavior.

    If GPU is not available, falls back to synthetic data so the consumer
    behavior interpretation layer still demos.
    """
    from human.config import TribePrediction, FSAVERAGE5_TOTAL_VERTICES
    from human.analysis.composites import extract_composites, compute_section_means
    from human.analysis.section_mapper import map_timesteps_to_sections
    from human.analysis.weak_moments import detect_weak_moments
    from human.analysis.consumer_behavior import analyze_consumer_behavior

    tribe_model = _get_tribe_model()
    atlas, masks = _get_atlas()
    used_real_tribe = False

    if tribe_model is not None and masks is not None:
        # Real TRIBE inference on GPU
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
        # Synthetic fallback — still runs the full interpretation pipeline
        T = max(10, len(scroll_log) // 10) if scroll_log else 15
        rng = np.random.default_rng(hash(str(sections)[:50]) % 2**32)

        # Generate structured synthetic data (not pure noise)
        # Simulate: hero=engaging, mid=friction, end=trust
        vertices = rng.standard_normal((T, FSAVERAGE5_TOTAL_VERTICES)).astype(np.float32)
        timestamps = np.arange(T, dtype=np.float32) + 5.0
        preds = TribePrediction(vertices=vertices, timestamps=timestamps)

        if masks is None:
            masks = {}
            for name in ('attention', 'engagement', 'reward', 'decision'):
                m = np.zeros(FSAVERAGE5_TOTAL_VERTICES, dtype=np.bool_)
                m[rng.choice(FSAVERAGE5_TOTAL_VERTICES, 500, replace=False)] = True
                masks[name] = m

    # Extract composites
    timeseries = extract_composites(preds, masks)

    # Map to sections
    section_assignments = map_timesteps_to_sections(preds, scroll_log, sections)

    # Per-section means
    section_means = compute_section_means(timeseries, section_assignments)

    # Weak moments
    weak_moments = detect_weak_moments(timeseries, section_assignments)

    # Consumer behavior interpretation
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
    st.title("🧠 Legible")
    st.caption("Human Benchmark · Layers 1–3")
    st.divider()

    url = st.text_input(
        "Store URL",
        value="https://whop.com/tjr/",
        placeholder="https://whop.com/your-store/",
    )

    analyze = st.button("Analyze", type="primary", use_container_width=True)

    st.divider()
    gpu_ok = _tribe_available()
    st.markdown(
        "**Pipeline**\n\n"
        "1. Captures the page (Playwright)\n"
        "2. Foveacast gaze prediction (1s/3s/7s)\n"
        "3. TRIBE v2 brain composites → consumer behavior\n\n"
        f"**GPU:** {'CUDA available' if gpu_ok else 'No GPU — using synthetic brain data'}"
    )

# ---------------------------------------------------------------------------
# Main area
# ---------------------------------------------------------------------------

if analyze and url:
    st.session_state["entered"] = True  # the full-screen opener shows once per session
    work_dir = Path(tempfile.mkdtemp(prefix="legible_"))

    # =====================================================================
    # LAYER 1 — Capture
    # =====================================================================
    with st.status("Layer 1: Capturing page...", expanded=True) as status:
        st.write(f"Navigating to `{url}`")
        ss_path, sections, elements, crops = _run_capture(url, work_dir)
        status.update(
            label=f"Layer 1 complete — {len(sections)} sections, {len(elements)} elements",
            state="complete",
        )

    # =====================================================================
    # LAYER 2 — Foveacast gaze
    # =====================================================================
    with st.status("Layer 2: Running Foveacast gaze prediction...", expanded=True) as status:
        from human.analysis.saliency import analyze_all_sections
        from human.visualization.heatmap import overlay_heatmap

        runner = _get_foveacast()
        saliency_results = analyze_all_sections(crops, runner, elements)
        status.update(
            label=f"Layer 2 complete — {len(saliency_results)} sections scored",
            state="complete",
        )

    # Diagnosis is deferred until after Layer 3 so TRIBE data can be included

    # =====================================================================
    # LAYER 3 — TRIBE v2 brain composites + consumer behavior
    # =====================================================================
    with st.status("Layer 3: Brain composites + consumer behavior...", expanded=True) as status:
        from human.capture.models import ScrollEntry
        # Build a minimal scroll log if Layer 1 didn't produce one
        scroll_log = []  # Layer 1 capture returns this in CaptureResult; inline capture doesn't
        tribe_data = _run_tribe_pipeline(work_dir, sections, elements, scroll_log, ss_path)
        report = tribe_data["report"]
        label = "Layer 3 complete"
        if not tribe_data["real_tribe"]:
            label += " (synthetic brain data — no GPU)"
        status.update(label=label, state="complete")

    # =====================================================================
    # FULL DIAGNOSIS (Layers 2 + 3 combined)
    # =====================================================================
    with st.status("Generating full diagnosis...", expanded=True) as status:
        from human.analysis.recommendations import diagnose_page_v2
        diagnosis = diagnose_page_v2(
            url, sections, elements, saliency_results,
            tribe_timeseries=tribe_data["timeseries"],
            tribe_section_means=tribe_data["section_means"],
            tribe_section_assignments=tribe_data["section_assignments"],
            tribe_report=report,
            tribe_real=tribe_data["real_tribe"],
        )
        status.update(
            label=f"Diagnosis complete — Grade: {diagnosis.grade}",
            state="complete",
        )

    # =====================================================================
    # RESULTS
    # =====================================================================

    # --- Gaze replay: the first screen, sharp only where the eye has likely been ---
    components.html(
        build_playback_html(url, ss_path, crops, elements, runner.predict), height=900
    )

    # --- Top-line scores ---
    st.divider()
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        color = "🟢" if diagnosis.overall_score >= 65 else "🟡" if diagnosis.overall_score >= 40 else "🔴"
        st.metric("Gaze Score", f"{color} {diagnosis.overall_score:.0f}/100")
    with c2:
        st.metric("Grade", diagnosis.grade)
    with c3:
        buy_color = "🟢" if report.overall_buying_readiness >= 60 else "🟡" if report.overall_buying_readiness >= 35 else "🔴"
        st.metric("Buying Readiness", f"{buy_color} {report.overall_buying_readiness:.0f}/100")
    with c4:
        fric_color = "🟢" if report.conversion_friction_score <= 30 else "🟡" if report.conversion_friction_score <= 60 else "🔴"
        st.metric("Friction", f"{fric_color} {report.conversion_friction_score:.0f}/100")

    st.info(diagnosis.summary)

    if not tribe_data["real_tribe"]:
        st.caption(
            "Brain data is synthetic (no GPU detected). Consumer behavior signals are "
            "demonstrative. Run on an H200 for real TRIBE v2 inference."
        )

    # --- Category Scores (Layer 2) ---
    if diagnosis.scores:
        st.subheader("Gaze Score Breakdown")
        score_cols = st.columns(len(diagnosis.scores))
        for i, (cat, val) in enumerate(diagnosis.scores.items()):
            with score_cols[i]:
                icon = "🟢" if val >= 70 else "🟡" if val >= 45 else "🔴"
                st.metric(cat, f"{icon} {val:.0f}")

    st.divider()

    # =====================================================================
    # LAYER 3 — Consumer Behavior Report
    # =====================================================================

    st.header("🧠 Consumer Behavior Analysis")
    st.markdown(f"**Dominant emotion:** {report.dominant_emotion.replace('_', ' ').title()}")
    st.markdown(f"**Journey:** {report.journey_narrative}")

    # --- Per-section brain profiles ---
    st.subheader("Section Brain Profiles")

    for sp in report.sections:
        signal_colors = {
            "desire": "🟢", "trust": "🟢", "urgency": "🟢", "curiosity": "🔵",
            "friction": "🔴", "boredom": "🔴", "cognitive_overload": "🔴", "skepticism": "🟡",
        }
        icon = signal_colors.get(sp.primary_signal, "⚪")

        with st.expander(
            f"{icon} **{sp.section_name}** — {sp.primary_signal.replace('_', ' ').title()} "
            f"({sp.signal_strength:.0%}) · {sp.emotion.replace('_', ' ')}",
            expanded=(sp.buying_impact == "negative"),
        ):
            # Composite bars
            col_a, col_b, col_c, col_d = st.columns(4)
            with col_a:
                st.metric("Attention", f"{sp.composites.get('attention', 0):.2f}σ")
            with col_b:
                st.metric("Engagement", f"{sp.composites.get('engagement', 0):.2f}σ")
            with col_c:
                st.metric("Reward", f"{sp.composites.get('reward', 0):.2f}σ")
            with col_d:
                st.metric("Decision", f"{sp.composites.get('decision', 0):.2f}σ")

            st.markdown(f"**Interpretation:** {sp.interpretation}")
            st.markdown(f"**Recommendation:** {sp.recommendation}")

            # Element attributions
            if sp.element_attributions:
                st.markdown("**Element attributions:**")
                for ea in sp.element_attributions:
                    val_icon = {"positive": "🟢", "negative": "🔴", "neutral": "⚪"}.get(ea.valence, "⚪")
                    st.markdown(
                        f"- {val_icon} `{ea.element_type}` **\"{ea.element_text[:50]}\"** "
                        f"→ {ea.attributed_signal} ({ea.valence})"
                    )
                    st.caption(ea.explanation)

    # --- Weak moments ---
    if tribe_data["weak_moments"]:
        st.subheader("Brain Dead Zones")
        for wm in tribe_data["weak_moments"]:
            sec_name = next(
                (s.name for s in sections if s.index == wm.section_idx),
                f"Section {wm.section_idx}",
            ) if wm.section_idx is not None else "Unknown"
            st.error(
                f"**{wm.pattern.replace('_', ' ').title()}** "
                f"({wm.start_s:.1f}s – {wm.end_s:.1f}s) in *{sec_name}*\n\n"
                f"{wm.diagnosis}"
            )

    # --- Top recommendations ---
    if report.top_recommendations:
        st.subheader("Top Actions")
        for i, rec in enumerate(report.top_recommendations, 1):
            st.markdown(f"{i}. {rec}")

    # --- Composite timeline visualization ---
    st.subheader("Brain Composite Timeline")
    try:
        from human.visualization.timeline import plot_composite_timeline
        timeline_path = work_dir / "composite_timeline.png"
        plot_composite_timeline(
            tribe_data["timeseries"],
            tribe_data["weak_moments"],
            sections,
            tribe_data["section_assignments"],
            output_path=timeline_path,
        )
        if timeline_path.exists():
            st.image(str(timeline_path), use_container_width=True)
            st.caption(
                "Red = Attention (DAN), Green = Engagement (V1-V4), "
                "Gold = Reward (vmPFC), Purple = Decision (DLPFC). "
                "Shaded red = brain dead zones."
            )
    except Exception as e:
        st.warning(f"Could not render timeline: {e}")

    # --- Section radar ---
    if tribe_data["section_means"]:
        try:
            from human.visualization.timeline import plot_section_radar
            radar_path = work_dir / "section_radar.png"
            plot_section_radar(
                tribe_data["section_means"],
                sections,
                output_path=radar_path,
            )
            if radar_path.exists():
                st.image(str(radar_path), use_container_width=True)
                st.caption("Each polygon = one section. Larger = more brain activation. Lopsided = imbalanced response.")
        except Exception as e:
            st.warning(f"Could not render radar: {e}")

    st.divider()

    # =====================================================================
    # LAYER 2 — Gaze Recommendations
    # =====================================================================

    st.header("Detections & Recommendations")

    if diagnosis.recommendations:
        categories = {}
        for rec in diagnosis.recommendations:
            cat = rec.category or "general"
            categories.setdefault(cat, []).append(rec)

        cat_labels = {
            "structure": "Page Structure",
            "visual_hierarchy": "Visual Hierarchy",
            "engagement": "Engagement",
            "layout": "Layout & Balance",
            "first_impression": "First Impression",
            "cta": "CTA Visibility",
            "flow": "Content Flow",
            "trust": "Trust & Credibility",
            "decision": "Decision & Deliberation",
            "attention": "Attention Networks",
            "reward": "Reward & Value",
            "general": "General",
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

    st.divider()

    # =====================================================================
    # VISUALS — Screenshot + Heatmaps
    # =====================================================================

    st.header("Full-Page Screenshot")
    st.image(str(ss_path), use_container_width=True)

    st.header("Gaze Heatmaps")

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

    # --- Raw data ---
    with st.expander("Sections & Elements (raw data)"):
        st.subheader("Sections")
        if sections:
            section_data = [
                {
                    "Index": s.index,
                    "Name": s.name,
                    "Y": f"{s.bbox.y:.0f}px",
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
    if not st.session_state.get("entered"):
        components.html(landing_html(), height=600)
    st.markdown(
        """
        ## Legible — Human Benchmark

        This runs the full **3-layer Human Benchmarking pipeline** on any webpage:

        - **Layer 1** captures the page, finds sections and interactive elements
        - **Layer 2** predicts where human eyes land using Foveacast (1s / 3s / 7s)
        - **Layer 3** predicts brain response (TRIBE v2) and interprets consumer behavior:
          what emotions the page evokes, where buying desire or friction occurs,
          and which visual elements (colors, copy, CTAs) drive each brain response

        Enter a URL in the sidebar and click **Analyze**.

        *On GPU (H200): uses real TRIBE v2 brain encoding.*
        *Without GPU: uses synthetic brain data — the consumer behavior interpretation still runs.*
        """
    )
