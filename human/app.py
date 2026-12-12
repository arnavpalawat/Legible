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
import tempfile
from pathlib import Path

import numpy as np
import streamlit as st
from PIL import Image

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
    st.title("🧠 Legible")
    st.caption("Human Benchmark · Full Pipeline (Layers 1–6)")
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
        "1. Page capture (Playwright)\n"
        "2. Foveacast gaze prediction (1s/3s/7s)\n"
        "3. TRIBE v2 brain composites\n"
        "4. Scroll behavior analysis\n"
        "5. Behavior compilation\n"
        "6. Report + exports\n\n"
        f"**GPU:** {'CUDA available' if gpu_ok else 'No GPU — synthetic brain data'}"
    )

# ---------------------------------------------------------------------------
# Main area
# ---------------------------------------------------------------------------

if analyze and url:
    work_dir = Path(tempfile.mkdtemp(prefix="legible_"))
    report_dir = work_dir / "report"
    report_dir.mkdir(parents=True, exist_ok=True)

    # =====================================================================
    # LAYER 1 — Capture
    # =====================================================================
    with st.status("Layer 1: Capturing page...", expanded=True) as status:
        st.write(f"Navigating to `{url}`")
        ss_path, sections, elements, crops, scroll_log = _run_capture(url, work_dir)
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

    # =====================================================================
    # LAYER 3 — TRIBE v2 brain composites + consumer behavior
    # =====================================================================
    with st.status("Layer 3: Brain composites + consumer behavior...", expanded=True) as status:
        tribe_data = _run_tribe_pipeline(work_dir, sections, elements, scroll_log, ss_path)
        report = tribe_data["report"]
        label = "Layer 3 complete"
        if not tribe_data["real_tribe"]:
            label += " (synthetic brain data — no GPU)"
        status.update(label=label, state="complete")

    # =====================================================================
    # LAYER 4 — Scroll behavior analysis
    # =====================================================================
    with st.status("Layer 4: Scroll behavior analysis...", expanded=True) as status:
        from human.analysis.scroll import analyze_scroll_behavior
        scroll_behaviors = analyze_scroll_behavior(scroll_log, sections)
        status.update(
            label=f"Layer 4 complete — {len(scroll_behaviors)} sections with scroll data",
            state="complete",
        )

    # =====================================================================
    # LAYER 5 — Behavior compilation
    # =====================================================================
    with st.status("Layer 5: Compiling unified behavior profiles...", expanded=True) as status:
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
            label=f"Layer 5 complete — Human Score: {compilation.human_score:.0f}/100",
            state="complete",
        )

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
    # LAYER 6 — Outputs & exports
    # =====================================================================
    with st.status("Layer 6: Generating reports and exports...", expanded=True) as status:
        # Claude fix enrichment
        try:
            from human.suggest.claude_fix import enrich_with_claude_diagnoses, generate_page_summary
            compilation = enrich_with_claude_diagnoses(compilation)
            compilation.behavior_summary = generate_page_summary(compilation)
        except Exception as e:
            logger.info("Claude enrichment skipped: %s", e)

        # JSON exports
        from human.visualization.report import export_json, export_composites_json, build_artifact_manifest
        json_files = export_json(compilation, report_dir)

        if tribe_data.get("timeseries"):
            export_composites_json(
                tribe_data["timeseries"],
                tribe_data.get("section_means", {}),
                sections,
                report_dir,
            )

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

        status.update(label="Layer 6 complete — all artifacts exported", state="complete")

    # =====================================================================
    # RESULTS
    # =====================================================================

    st.divider()

    # --- Top-line scores ---
    c1, c2, c3, c4, c5 = st.columns(5)
    with c1:
        color = "🟢" if compilation.human_score >= 65 else "🟡" if compilation.human_score >= 40 else "🔴"
        st.metric("Human Score", f"{color} {compilation.human_score:.0f}/100")
    with c2:
        st.metric("Grade", diagnosis.grade)
    with c3:
        st.metric("Appeal", f"{compilation.appeal_score:.0f}/100")
    with c4:
        st.metric("Flow", f"{compilation.flow_score:.0f}/100")
    with c5:
        buy_color = "🟢" if report.overall_buying_readiness >= 60 else "🟡" if report.overall_buying_readiness >= 35 else "🔴"
        st.metric("Buying Readiness", f"{buy_color} {report.overall_buying_readiness:.0f}/100")

    st.info(compilation.behavior_summary)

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
    # FULL-PAGE OVERLAY
    # =====================================================================

    st.header("Full-Page Gaze Overlay")
    overlay_window = st.radio(
        "Overlay window",
        ["1s", "3s", "7s"],
        horizontal=True,
        index=1,
        key="overlay_window",
        help="1s = first glance, 3s = quick scan, 7s = full viewing",
    )
    overlay_path = report_dir / f"fullpage_overlay_{overlay_window}.png"
    if overlay_path.exists():
        col_orig, col_heat = st.columns(2)
        with col_orig:
            st.image(str(ss_path), caption="Original", use_container_width=True)
        with col_heat:
            st.image(str(overlay_path), caption=f"{overlay_window} gaze overlay", use_container_width=True)
    else:
        st.image(str(ss_path), use_container_width=True)

    st.divider()

    # =====================================================================
    # UNIFIED BEHAVIOR PROFILES (Layer 5)
    # =====================================================================

    st.header("Unified Behavior Profiles")
    st.caption("Merged gaze + brain + scroll signals per section")

    for profile in compilation.section_profiles:
        is_weak = profile.scores.is_weak
        icon = "🔴" if is_weak else "🟢" if profile.scores.overall_score >= 65 else "🟡"

        with st.expander(
            f"{icon} **{profile.section_name}** — Overall: {profile.scores.overall_score:.0f}/100",
            expanded=is_weak,
        ):
            # Score row
            sc1, sc2, sc3, sc4 = st.columns(4)
            with sc1:
                st.metric("Gaze", f"{profile.scores.gaze_score:.0f}")
            with sc2:
                st.metric("Brain", f"{profile.scores.brain_score:.0f}")
            with sc3:
                st.metric("Scroll", f"{profile.scores.scroll_score:.0f}")
            with sc4:
                st.metric("Overall", f"{profile.scores.overall_score:.0f}")

            st.markdown(f"**Diagnosis:** {profile.diagnosis}")

            if profile.fix_hints:
                st.markdown("**Fix hints:**")
                for hint in profile.fix_hints:
                    st.markdown(f"- {hint}")

            # Scroll details
            scroll = profile.scroll
            if scroll:
                dwell = scroll.get("dwell_sec", 0)
                speed = scroll.get("mean_speed_px_per_sec", 0)
                signals = scroll.get("signals", [])
                st.caption(
                    f"Dwell: {dwell:.1f}s | Speed: {speed:.0f} px/s | "
                    f"Signals: {', '.join(signals) if signals else 'none'}"
                )

    st.divider()

    # =====================================================================
    # CONSUMER BEHAVIOR (Layer 3)
    # =====================================================================

    st.header("🧠 Consumer Behavior Analysis")
    st.markdown(f"**Dominant emotion:** {report.dominant_emotion.replace('_', ' ').title()}")
    st.markdown(f"**Journey:** {report.journey_narrative}")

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

            if sp.element_attributions:
                st.markdown("**Element attributions:**")
                for ea in sp.element_attributions:
                    val_icon = {"positive": "🟢", "negative": "🔴", "neutral": "⚪"}.get(ea.valence, "⚪")
                    st.markdown(
                        f"- {val_icon} `{ea.element_type}` **\"{ea.element_text[:50]}\"** "
                        f"→ {ea.attributed_signal} ({ea.valence})"
                    )
                    st.caption(ea.explanation)

    # Weak moments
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

    # Top recommendations
    if report.top_recommendations:
        st.subheader("Top Actions")
        for i, rec in enumerate(report.top_recommendations, 1):
            st.markdown(f"{i}. {rec}")

    st.divider()

    # =====================================================================
    # BRAIN TIMELINE + RADAR
    # =====================================================================

    st.header("Brain Composite Timeline")
    timeline_path = report_dir / "composite_timeline.png"
    if timeline_path.exists():
        st.image(str(timeline_path), use_container_width=True)
        st.caption(
            "Red = Attention (DAN), Green = Engagement (V1-V4), "
            "Gold = Reward (vmPFC), Purple = Decision (DLPFC). "
            "Shaded red = brain dead zones."
        )

    radar_path = report_dir / "section_radar.png"
    if radar_path.exists():
        st.image(str(radar_path), use_container_width=True)
        st.caption("Each polygon = one section. Larger = more brain activation. Lopsided = imbalanced response.")

    st.divider()

    # =====================================================================
    # DETECTIONS & RECOMMENDATIONS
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
    # PER-SECTION HEATMAPS
    # =====================================================================

    st.header("Per-Section Gaze Heatmaps")

    if crops:
        window = st.radio(
            "Viewing window",
            ["1s", "3s", "7s"],
            horizontal=True,
            index=1,
            key="section_heatmap_window",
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

    st.divider()

    # =====================================================================
    # SCROLL BEHAVIOR (Layer 4)
    # =====================================================================

    st.header("Scroll Behavior")

    if scroll_behaviors:
        scroll_data = []
        for sb in scroll_behaviors:
            sec_name = next(
                (s.name for s in sections if s.index == sb.section_idx),
                f"Section {sb.section_idx}",
            )
            scroll_data.append({
                "Section": sec_name,
                "Dwell (s)": f"{sb.dwell_sec:.1f}",
                "Speed (px/s)": f"{sb.mean_speed_px_per_sec:.0f}",
                "Pauses": sb.pause_count,
                "Revisits": sb.revisit_count,
                "Signals": ", ".join(sb.signals) if sb.signals else "—",
            })
        st.dataframe(scroll_data, use_container_width=True, hide_index=True)
    else:
        st.caption("No scroll data available.")

    st.divider()

    # =====================================================================
    # JSON EXPORT & DOWNLOAD
    # =====================================================================

    st.header("Export Report")

    # Read report files for download
    page_report_path = report_dir / "page_report.json"
    if page_report_path.exists():
        col_d1, col_d2, col_d3 = st.columns(3)
        with col_d1:
            st.download_button(
                "Download Full Report (JSON)",
                data=page_report_path.read_text(),
                file_name="legible_page_report.json",
                mime="application/json",
                use_container_width=True,
            )
        with col_d2:
            cta_path = report_dir / "cta_report.json"
            if cta_path.exists():
                st.download_button(
                    "Download CTA Report",
                    data=cta_path.read_text(),
                    file_name="legible_cta_report.json",
                    mime="application/json",
                    use_container_width=True,
                )
        with col_d3:
            wm_path = report_dir / "weak_moments.json"
            if wm_path.exists():
                st.download_button(
                    "Download Weak Moments",
                    data=wm_path.read_text(),
                    file_name="legible_weak_moments.json",
                    mime="application/json",
                    use_container_width=True,
                )

    # Artifact manifest
    manifest_path = report_dir / "artifacts.json"
    if manifest_path.exists():
        with st.expander("Artifact Manifest"):
            manifest = json.loads(manifest_path.read_text())
            st.json(manifest)

    # Raw data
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

    # NOTE: Don't clean up work_dir here — Streamlit download buttons need the files

elif not url:
    st.info("Enter a URL in the sidebar and click **Analyze** to begin.")
else:
    st.markdown(
        """
        ## Legible — Human Benchmark

        This runs the full **6-layer Human Benchmarking pipeline** on any webpage:

        - **Layer 1** captures the page, finds sections and interactive elements
        - **Layer 2** predicts where human eyes land using Foveacast (1s / 3s / 7s)
        - **Layer 3** predicts brain response (TRIBE v2) and interprets consumer behavior
        - **Layer 4** analyzes scroll behavior (dwell, speed, pauses, revisits)
        - **Layer 5** compiles unified behavior profiles with composite scores
        - **Layer 6** generates full-page overlays, Claude-powered diagnoses, and JSON exports

        Enter a URL in the sidebar and click **Analyze**.

        *On GPU (H200): uses real TRIBE v2 brain encoding.*
        *Without GPU: uses synthetic brain data — the consumer behavior interpretation still runs.*
        """
    )
