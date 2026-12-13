"""Report orchestrator — Phase 6 output generation.

Single entry point: ``generate_report(url, output_dir)`` runs the full
pipeline (capture → Foveacast → scroll → TRIBE → compilation → Claude fix)
and saves all JSON + PNG artifacts to ``output_dir/``.

Also provides ``export_json()`` for serializing a completed compilation to
the Phase 6 JSON schema, and ``build_artifact_manifest()`` for indexing
all produced files.
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import asdict
from pathlib import Path

import numpy as np

from human.analysis.behavior_profile import compile_behavior
from human.analysis.saliency import analyze_all_sections
from human.analysis.scroll import analyze_scroll_behavior
from human.capture.models import CaptureResult, ScrollEntry, Section
from human.config import (
    FSAVERAGE5_TOTAL_VERTICES,
    PageBehaviorCompilation,
    TribePrediction,
    UnifiedSectionProfile,
)
from human.inference.foveacast_runner import FoveacastRunner
from human.output.json_utils import NumpyEncoder as _NumpyEncoder
from human.output.scan_result import build_scan_result, write_scan_result

logger = logging.getLogger(__name__)


def _section_profile_to_dict(p: UnifiedSectionProfile) -> dict:
    """Convert a UnifiedSectionProfile to the Phase 6 JSON schema."""
    return {
        "section_idx": p.section_idx,
        "section_name": p.section_name,
        "section_bbox": p.section_bbox,
        "gaze": p.gaze,
        "brain": p.brain,
        "scroll": p.scroll,
        "scores": {
            "gaze_score": p.scores.gaze_score,
            "brain_score": p.scores.brain_score,
            "scroll_score": p.scores.scroll_score,
            "overall_score": p.scores.overall_score,
            "is_weak": p.scores.is_weak,
        },
        "diagnosis": p.diagnosis,
        "fix_hints": p.fix_hints,
    }


def export_json(compilation: PageBehaviorCompilation, output_dir: Path) -> dict[str, Path]:
    """Serialize compilation to Phase 6 JSON files.

    Returns a dict mapping artifact name → file path.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    files: dict[str, Path] = {}

    # Page-level report.
    page_report = {
        "url": compilation.url,
        "appeal_score": compilation.appeal_score,
        "flow_score": compilation.flow_score,
        "human_score": compilation.human_score,
        "n_sections": compilation.n_sections,
        "n_weak_sections": compilation.n_weak_sections,
        "worst_section": compilation.worst_section,
        "best_section": compilation.best_section,
        "behavior_summary": compilation.behavior_summary,
        "section_profiles": [
            _section_profile_to_dict(p) for p in compilation.section_profiles
        ],
    }
    p = output_dir / "page_report.json"
    p.write_text(json.dumps(page_report, indent=2, cls=_NumpyEncoder))
    files["page_report"] = p

    # Section profiles (standalone) — reuse from page_report.
    p = output_dir / "section_profiles.json"
    p.write_text(json.dumps(page_report["section_profiles"], indent=2, cls=_NumpyEncoder))
    files["section_profiles"] = p

    # CTA visibility report.
    cta_report = []
    for sp in compilation.section_profiles:
        gaze = sp.gaze
        if not gaze:
            continue
        cta_report.append({
            "section_idx": sp.section_idx,
            "section_name": sp.section_name,
            "cta_saliency_1s": gaze.get("cta_saliency_1s", 0),
            "cta_saliency_3s": gaze.get("cta_saliency_3s", 0),
            "cta_saliency_7s": gaze.get("cta_saliency_7s", 0),
            "gaze_hits_cta_1s": gaze.get("gaze_hits_cta_1s", False),
            "gaze_hits_cta_3s": gaze.get("gaze_hits_cta_3s", False),
            "gaze_hits_cta_7s": gaze.get("gaze_hits_cta_7s", False),
            "time_to_notice_cta": gaze.get("time_to_notice_cta", "never"),
        })
    p = output_dir / "cta_report.json"
    p.write_text(json.dumps(cta_report, indent=2, cls=_NumpyEncoder))
    files["cta_report"] = p

    # Weak moments.
    weak_moments = []
    for sp in compilation.section_profiles:
        brain = sp.brain
        if not brain:
            continue
        for wm in brain.get("weak_moments", []):
            wm_entry = dict(wm)
            wm_entry["section_idx"] = sp.section_idx
            wm_entry["section_name"] = sp.section_name
            weak_moments.append(wm_entry)
    p = output_dir / "weak_moments.json"
    p.write_text(json.dumps(weak_moments, indent=2, cls=_NumpyEncoder))
    files["weak_moments"] = p

    logger.info("Exported %d JSON artifacts to %s.", len(files), output_dir)
    return files


def export_composites_json(
    timeseries,
    section_means: dict[int, dict[str, float]],
    sections: list[Section],
    output_dir: Path,
) -> Path:
    """Export brain composite timeseries to JSON."""
    output_dir.mkdir(parents=True, exist_ok=True)
    data = {
        "timeseries": {
            "attention": timeseries.attention.tolist() if hasattr(timeseries.attention, "tolist") else list(timeseries.attention),
            "engagement": timeseries.engagement.tolist() if hasattr(timeseries.engagement, "tolist") else list(timeseries.engagement),
            "reward": timeseries.reward.tolist() if hasattr(timeseries.reward, "tolist") else list(timeseries.reward),
            "decision": timeseries.decision.tolist() if hasattr(timeseries.decision, "tolist") else list(timeseries.decision),
            "timestamps": timeseries.timestamps.tolist() if hasattr(timeseries.timestamps, "tolist") else list(timeseries.timestamps),
        },
        "section_means": {
            str(k): v for k, v in section_means.items()
        },
    }
    p = output_dir / "composites.json"
    p.write_text(json.dumps(data, indent=2, cls=_NumpyEncoder))
    logger.info("Exported composites to %s.", p)
    return p


def build_artifact_manifest(output_dir: Path) -> Path:
    """Build an artifact manifest indexing all files in output_dir.

    Returns the path to artifacts.json.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    artifacts = []
    for f in sorted(output_dir.rglob("*")):
        if f.is_file() and f.name != "artifacts.json":
            artifacts.append({
                "name": f.name,
                "path": str(f.relative_to(output_dir)),
                "type": _classify_artifact(f),
                "size_bytes": f.stat().st_size,
            })

    manifest_path = output_dir / "artifacts.json"
    manifest_path.write_text(json.dumps({
        "output_dir": str(output_dir),
        "artifact_count": len(artifacts),
        "artifacts": artifacts,
    }, indent=2))
    logger.info("Artifact manifest: %d files at %s.", len(artifacts), manifest_path)
    return manifest_path


def _classify_artifact(path: Path) -> str:
    """Classify an artifact file by extension and name."""
    suffix = path.suffix.lower()
    name = path.stem.lower()

    if suffix == ".json":
        if "report" in name:
            return "report"
        if "cta" in name:
            return "cta_report"
        if "weak" in name:
            return "weak_moments"
        if "composite" in name:
            return "composites"
        if "profile" in name:
            return "section_profiles"
        if "artifact" in name:
            return "manifest"
        return "data"
    if suffix in (".png", ".jpg", ".jpeg"):
        if "overlay" in name or "heatmap" in name:
            return "heatmap_overlay"
        if "brain" in name:
            return "brain_surface"
        if "timeline" in name:
            return "timeline"
        if "radar" in name:
            return "radar"
        if "screenshot" in name:
            return "screenshot"
        return "image"
    return "other"


# ---------------------------------------------------------------------------
# Full pipeline orchestrator
# ---------------------------------------------------------------------------


def generate_report(
    url: str,
    output_dir: str | Path,
    store_id: str | None = None,
) -> PageBehaviorCompilation:
    """Run the full pipeline and produce all Phase 6 artifacts.

    Parameters
    ----------
    url:
        Page URL to analyze.
    output_dir:
        Directory for all output artifacts.
    store_id:
        Optional Whop store ID for enrichment.

    Returns
    -------
    PageBehaviorCompilation with all section profiles and scores.
    """
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)

    # --- Phase 1: Capture ---
    logger.info("Phase 1: Capturing %s", url)
    from human.capture.pipeline import capture_page
    capture = asyncio.run(capture_page(url, output / "capture", store_id))

    # --- Phase 2: Foveacast ---
    logger.info("Phase 2: Foveacast gaze prediction")
    runner = FoveacastRunner()
    saliency_results = analyze_all_sections(capture.crops, runner, capture.elements)

    # --- Phase 3: TRIBE (or synthetic) ---
    logger.info("Phase 3: Brain composites")
    tribe_data = _run_tribe(capture, output, saliency_results=saliency_results)

    # --- Phase 4: Scroll analysis ---
    logger.info("Phase 4: Scroll behavior analysis")
    scroll_behaviors = analyze_scroll_behavior(
        capture.scroll_log, capture.sections,
    )

    # --- Phase 5: Compilation ---
    logger.info("Phase 5: Behavior compilation")
    compilation = compile_behavior(
        url=url,
        sections=capture.sections,
        saliency_results=saliency_results,
        behavior_report=tribe_data.get("report"),
        scroll_behaviors=scroll_behaviors,
        weak_moments=tribe_data.get("weak_moments", []),
        section_means=tribe_data.get("section_means"),
        quality_info=tribe_data.get("quality_info"),
    )

    # --- Phase 6: Output artifacts ---
    logger.info("Phase 6: Generating output artifacts")

    # Unified scan result — single JSON with all layer data, no interpretation.
    try:
        import torch as _torch
        gpu_available = _torch.cuda.is_available()
    except ImportError:
        gpu_available = False

    scan_result = build_scan_result(
        capture=capture,
        saliency_results=saliency_results,
        tribe_data=tribe_data,
        scroll_behaviors=scroll_behaviors,
        compilation=compilation,
        gpu_available=gpu_available,
        tribe_real=tribe_data.get("preds") is not None and gpu_available,
        store=capture.whop_store,
        quality_info=tribe_data.get("quality_info"),
    )
    write_scan_result(scan_result, output / "scan_result.json")

    # Full-page heatmap overlays (all 3 windows).
    from human.visualization.page_overlay import save_fullpage_overlay
    for window in ("1s", "3s", "7s"):
        save_fullpage_overlay(
            capture.screenshot_path,
            capture.sections,
            capture.crops,
            saliency_results,
            runner,
            output / f"fullpage_overlay_{window}.png",
            window=window,
        )

    # Brain composite timeline.
    if tribe_data.get("timeseries"):
        try:
            from human.visualization.timeline import plot_composite_timeline
            plot_composite_timeline(
                tribe_data["timeseries"],
                tribe_data.get("weak_moments", []),
                capture.sections,
                tribe_data.get("section_assignments", {}),
                output_path=output / "composite_timeline.png",
            )
        except Exception as e:
            logger.warning("Timeline plot failed: %s", e)

    # Section radar.
    if tribe_data.get("section_means"):
        try:
            from human.visualization.timeline import plot_section_radar
            plot_section_radar(
                tribe_data["section_means"],
                capture.sections,
                output_path=output / "section_radar.png",
            )
        except Exception as e:
            logger.warning("Radar plot failed: %s", e)

    # Brain network point-cloud renders (matches the landing page 3D brain).
    if tribe_data.get("timeseries"):
        try:
            from human.visualization.brain_network import render_brain_timeline
            render_brain_timeline(
                tribe_data["timeseries"],
                output_dir=output / "brain_frames",
                n_frames=8,
            )
        except Exception as e:
            logger.warning("Brain network render failed: %s", e)

    # Per-section brain snapshots.
    if tribe_data.get("section_means"):
        try:
            from human.visualization.brain_network import render_brain_composite_snapshot
            for sec_idx in tribe_data["section_means"]:
                render_brain_composite_snapshot(
                    tribe_data["section_means"],
                    sec_idx,
                    output_path=output / f"brain_section_{sec_idx}.png",
                )
        except Exception as e:
            logger.warning("Brain section snapshots failed: %s", e)

    # Copy screenshot.
    import shutil
    shutil.copy2(capture.screenshot_path, output / "screenshot.png")

    # Artifact manifest (must be last).
    build_artifact_manifest(output)

    logger.info("Report complete: %s → %s", url, output)
    return compilation


def _run_tribe(capture: CaptureResult, output_dir: Path,
               saliency_results=None) -> dict:
    """Run TRIBE pipeline or synthetic fallback. Returns tribe data dict.

    When *saliency_results* are provided and TRIBE is unavailable, uses
    saliency-conditioned composites (SYNTHETIC_CALIBRATED).
    """
    from human.analysis.composites import extract_composites, compute_section_means
    from human.analysis.section_mapper import map_timesteps_to_sections
    from human.analysis.synthetic_brain import (
        generate_saliency_conditioned_composites,
        generate_random_fallback,
    )
    from human.analysis.weak_moments import detect_weak_moments
    from human.config import DataQuality, DataQualityInfo

    # Try real TRIBE via Modal GPU.
    preds = None
    masks = None
    used_real = False
    try:
        from human.analysis.atlas import load_atlas, build_composite_masks
        from human.inference.modal_tribe import predict_via_modal

        atlas = load_atlas()
        masks = build_composite_masks(atlas)

        if capture.screenshot_path and capture.scroll_log:
            result = predict_via_modal(capture.screenshot_path, capture.scroll_log)
            if result is not None:
                preds = TribePrediction(
                    vertices=result["vertices"], timestamps=result["timestamps"],
                )
    except Exception as e:
        logger.warning("Modal TRIBE unavailable: %s — using synthetic.", e)

    # Synthetic fallback.
    if preds is None:
        T = max(10, len(capture.scroll_log) // 10) if capture.scroll_log else 15

        if saliency_results:
            timeseries = generate_saliency_conditioned_composites(
                saliency_results, capture.sections, T, seed=42,
            )
            brain_quality = DataQuality.SYNTHETIC_CALIBRATED
            logger.info("Using saliency-conditioned synthetic brain composites")
        else:
            timeseries = generate_random_fallback(T, seed=42)
            brain_quality = DataQuality.SYNTHETIC_RANDOM
            logger.info("Using random synthetic brain composites")

        # Minimal TribePrediction for section assignment.
        timestamps = np.asarray(timeseries.timestamps, dtype=np.float32)
        preds = TribePrediction(
            vertices=np.zeros((T, FSAVERAGE5_TOTAL_VERTICES), dtype=np.float32),
            timestamps=timestamps,
        )
        if masks is None:
            rng = np.random.default_rng(42)
            masks = {}
            for name in ("attention", "engagement", "reward", "decision"):
                m = np.zeros(FSAVERAGE5_TOTAL_VERTICES, dtype=np.bool_)
                m[rng.choice(FSAVERAGE5_TOTAL_VERTICES, 500, replace=False)] = True
                masks[name] = m

        section_assignments = map_timesteps_to_sections(preds, capture.scroll_log, capture.sections)
        section_means = compute_section_means(timeseries, section_assignments)
        weak_moments = detect_weak_moments(
            timeseries, section_assignments,
            data_quality=brain_quality,
        )

        report = None
        try:
            from human.analysis.consumer_behavior import analyze_consumer_behavior
            report = analyze_consumer_behavior(
                timeseries, section_means, capture.sections, capture.elements, weak_moments,
            )
        except Exception as e:
            logger.warning("Consumer behavior analysis failed: %s", e)

        quality_info = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=brain_quality,
            scroll=DataQuality.REAL_MODEL,
        )
        return {
            "timeseries": timeseries,
            "section_assignments": section_assignments,
            "section_means": section_means,
            "weak_moments": weak_moments,
            "report": report,
            "preds": preds,
            "masks": masks,
            "quality_info": quality_info,
        }

    # Real TRIBE path.
    timeseries = extract_composites(preds, masks)
    section_assignments = map_timesteps_to_sections(preds, capture.scroll_log, capture.sections)
    section_means = compute_section_means(timeseries, section_assignments)
    weak_moments = detect_weak_moments(timeseries, section_assignments)

    report = None
    try:
        from human.analysis.consumer_behavior import analyze_consumer_behavior
        report = analyze_consumer_behavior(
            timeseries, section_means, capture.sections, capture.elements, weak_moments,
        )
    except Exception as e:
        logger.warning("Consumer behavior analysis failed: %s", e)

    quality_info = DataQualityInfo(
        gaze=DataQuality.REAL_MODEL,
        brain=DataQuality.REAL_MODEL,
        scroll=DataQuality.REAL_MODEL,
    )
    return {
        "timeseries": timeseries,
        "section_assignments": section_assignments,
        "section_means": section_means,
        "weak_moments": weak_moments,
        "report": report,
        "preds": preds,
        "masks": masks,
        "quality_info": quality_info,
    }
