"""Unified scan result — measurements plus fix hints.

Collects every measurement from every pipeline layer into a single
JSON-serializable dict.  No diagnoses or narratives — just numbers,
coordinates, classifications, and per-section fix hints (which flow
into the suggestion layer as the `fix` field on human findings).
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np

from human.analysis.saliency import SectionSaliency
from human.capture.models import CaptureResult
from human.config import (
    CompositeTimeseries,
    DataQualityInfo,
    PageBehaviorCompilation,
    ScrollBehavior,
    WeakMoment,
)

logger = logging.getLogger(__name__)


class _NumpyEncoder(json.JSONEncoder):
    """JSON encoder that handles numpy and pathlib types."""

    def default(self, obj: Any) -> Any:
        if isinstance(obj, (np.bool_,)):
            return bool(obj)
        if isinstance(obj, (np.integer,)):
            return int(obj)
        if isinstance(obj, (np.floating,)):
            return float(obj)
        if isinstance(obj, np.bool_):
            return bool(obj)
        if isinstance(obj, np.ndarray):
            return obj.tolist()
        if isinstance(obj, Path):
            return str(obj)
        return super().default(obj)


def build_scan_result(
    capture: CaptureResult,
    saliency_results: list[SectionSaliency],
    tribe_data: dict,
    scroll_behaviors: list[ScrollBehavior],
    compilation: PageBehaviorCompilation,
    *,
    gpu_available: bool = False,
    tribe_real: bool = False,
    store: Any = None,
    quality_info: DataQualityInfo | None = None,
    landscape: dict | None = None,
) -> dict:
    """Build the unified scan result dict.

    Parameters
    ----------
    capture:
        Layer 1 output.
    saliency_results:
        Layer 2 output (Foveacast per-section saliency).
    tribe_data:
        Layer 3 output dict with keys: timeseries, section_means,
        section_assignments, weak_moments.
    scroll_behaviors:
        Layer 4 output (per-section scroll metrics).
    compilation:
        Layer 5 output (scores and fix hints; diagnoses are excluded).
    gpu_available:
        Whether CUDA was available.
    tribe_real:
        Whether TRIBE ran on real GPU or synthetic fallback.
    store:
        Optional WhopStore instance to include in results.
    """
    result = {
        "meta": _build_meta(capture.url, gpu_available, tribe_real, quality_info),
        "store": _build_store(store),
        "capture": _build_capture(capture),
        "gaze": _build_gaze(saliency_results),
        "brain": _build_brain(tribe_data),
        "scroll": _build_scroll(scroll_behaviors),
        "scores": _build_scores(compilation),
    }
    if landscape is not None:
        result["competitive_landscape"] = landscape
    return result


def write_scan_result(result: dict, output_path: Path) -> Path:
    """Write the scan result dict to a JSON file."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(result, indent=2, cls=_NumpyEncoder, ensure_ascii=False)
    )
    logger.info("Wrote scan result to %s (%d bytes)", output_path, output_path.stat().st_size)
    return output_path


# ---------------------------------------------------------------------------
# Layer builders — each returns a plain dict
# ---------------------------------------------------------------------------


def _build_store(store: Any) -> dict | None:
    """Serialize a WhopStore to a plain dict, or None."""
    if store is None:
        return None
    return {
        "company_id": store.company_id,
        "name": store.name,
        "route": store.route,
        "description": store.description,
        "target_audience": store.target_audience,
        "products": [{
            "product_id": p.product_id,
            "title": p.title,
            "member_count": p.member_count,
            "avg_rating": p.avg_rating,
            "review_count": p.review_count,
            "plans": [{
                "plan_id": pl.plan_id,
                "price": pl.price,
                "billing_type": pl.billing_type,
                "trial_days": pl.trial_days,
                "purchase_url": pl.purchase_url,
            } for pl in p.plans],
        } for p in store.products],
        "sample_reviews": store.reviews[:10],
    }


def _build_meta(
    url: str,
    gpu_available: bool,
    tribe_real: bool,
    quality_info: DataQualityInfo | None = None,
) -> dict:
    meta = {
        "url": url,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "gpu_available": gpu_available,
        "tribe_real": tribe_real,
    }
    if quality_info is not None:
        from human.analysis.data_quality import build_quality_meta
        meta.update(build_quality_meta(quality_info))
    return meta


def _build_capture(capture: CaptureResult) -> dict:
    sections = []
    for s in capture.sections:
        sections.append({
            "idx": s.index,
            "name": s.name,
            "tag": getattr(s, "tag", "section"),
            "bbox": {"x": s.bbox.x, "y": s.bbox.y, "w": s.bbox.width, "h": s.bbox.height},
        })

    elements = []
    for el in capture.elements:
        el_dict = {
            "tag": el.tag,
            "text": el.text,
            "href": el.href,
            "bbox": {"x": el.bbox.x, "y": el.bbox.y, "w": el.bbox.width, "h": el.bbox.height},
            "section_idx": el.section_idx,
            "source": el.source,
            "importance_prob": round(el.importance_prob, 4),
            "conversion_score": el.conversion_score,
        }
        # Whop metadata (only include when populated)
        if el.whop_product_id:
            el_dict["whop_product_id"] = el.whop_product_id
        if el.whop_plan_id:
            el_dict["whop_plan_id"] = el.whop_plan_id
        if el.whop_price:
            el_dict["whop_price"] = el.whop_price
        if el.whop_trial_days is not None:
            el_dict["whop_trial_days"] = el.whop_trial_days
        if el.whop_member_count is not None:
            el_dict["whop_member_count"] = el.whop_member_count
        elements.append(el_dict)

    scroll_log = [
        {"timestamp_ms": e.timestamp_ms, "scroll_y": e.scroll_y}
        for e in capture.scroll_log
    ]

    d1_analyses = []
    for d1 in (getattr(capture, "d1_section_analyses", None) or getattr(capture, "d1_analyses", None) or []):
        d1_analyses.append(asdict(d1))

    return {
        "sections": sections,
        "elements": elements,
        "scroll_log": scroll_log,
        "screenshot_path": str(capture.screenshot_path) if capture.screenshot_path else None,
        "video_path": str(capture.video_path) if capture.video_path else None,
        "d1_analyses": d1_analyses,
    }


def _build_gaze(saliency_results: list[SectionSaliency]) -> dict:
    sections = []
    for sal in saliency_results:
        windows = {}
        for key, wr in sal.windows.items():
            windows[key] = {
                "mean": round(wr.mean, 6),
                "peak": round(wr.peak, 6),
                "cta_mean": round(wr.cta_mean, 6),
                "gaze_hits_cta": wr.gaze_hits_cta,
                "entropy": round(wr.entropy, 4),
                "focus_ratio": round(wr.focus_ratio, 4),
                "hotspot_count": wr.hotspot_count,
                "top_half_ratio": round(wr.top_half_ratio, 4),
                "left_right_balance": round(wr.left_right_balance, 4),
                "edge_attention": round(wr.edge_attention, 6),
                "center_attention": round(wr.center_attention, 6),
            }

        sections.append({
            "section_idx": sal.section_idx,
            "appeal_score": round(sal.appeal_score, 4),
            "clarity_score": round(sal.clarity_score, 4),
            "attention_retention": round(sal.attention_retention, 4),
            "engagement_trend": sal.engagement_trend,
            "visual_complexity": round(sal.visual_complexity, 4),
            "windows": windows,
        })

    return {"sections": sections}


def _build_brain(tribe_data: dict) -> dict:
    timeseries = tribe_data.get("timeseries")
    section_means = tribe_data.get("section_means", {})
    section_assignments = tribe_data.get("section_assignments")
    weak_moments: list[WeakMoment] = tribe_data.get("weak_moments", [])

    ts_dict = {}
    if timeseries is not None:
        for name in ("attention", "engagement", "reward", "decision"):
            arr = getattr(timeseries, name, None)
            if arr is not None:
                ts_dict[name] = arr.tolist() if hasattr(arr, "tolist") else list(arr)
        ts_arr = getattr(timeseries, "timestamps", None)
        if ts_arr is not None:
            ts_dict["timestamps"] = ts_arr.tolist() if hasattr(ts_arr, "tolist") else list(ts_arr)

    means_dict = {}
    for idx, composites in section_means.items():
        means_dict[str(idx)] = {
            k: round(v, 4) for k, v in composites.items()
        }

    assignments = None
    if section_assignments is not None:
        if hasattr(section_assignments, "tolist"):
            assignments = section_assignments.tolist()
        else:
            assignments = list(section_assignments)

    wm_list = []
    for wm in weak_moments:
        wm_list.append({
            "pattern": wm.pattern,
            "start_s": wm.start_s,
            "end_s": wm.end_s,
            "section_idx": wm.section_idx,
            "composites": {
                k: round(v, 4) for k, v in wm.composites.items()
            } if wm.composites else {},
        })

    return {
        "timeseries": ts_dict,
        "section_means": means_dict,
        "section_assignments": assignments,
        "weak_moments": wm_list,
    }


def _build_scroll(scroll_behaviors: list[ScrollBehavior]) -> dict:
    sections = []
    for sb in scroll_behaviors:
        sections.append({
            "section_idx": sb.section_idx,
            "dwell_sec": round(sb.dwell_sec, 2),
            "mean_speed_px_per_sec": round(sb.mean_speed_px_per_sec, 1),
            "min_speed_px_per_sec": round(sb.min_speed_px_per_sec, 1),
            "paused": sb.paused,
            "pause_count": sb.pause_count,
            "total_pause_sec": round(sb.total_pause_sec, 2),
            "revisited": sb.revisited,
            "revisit_count": sb.revisit_count,
            "entry_time_sec": round(sb.entry_time_sec, 2),
            "exit_time_sec": round(sb.exit_time_sec, 2),
            "signals": sb.signals,
        })

    return {"sections": sections}


def _build_scores(compilation: PageBehaviorCompilation) -> dict:
    per_section = []
    for p in compilation.section_profiles:
        d = {
            "section_idx": p.section_idx,
            "section_name": p.section_name,
            "gaze_score": p.scores.gaze_score,
            "brain_score": p.scores.brain_score,
            "scroll_score": p.scores.scroll_score,
            "overall_score": p.scores.overall_score,
            "is_weak": p.scores.is_weak,
        }
        if p.fix_hints:
            d["fix_hints"] = p.fix_hints
        per_section.append(d)

    return {
        "appeal_score": compilation.appeal_score,
        "flow_score": compilation.flow_score,
        "human_score": compilation.human_score,
        "n_sections": compilation.n_sections,
        "n_weak_sections": compilation.n_weak_sections,
        "worst_section": compilation.worst_section,
        "best_section": compilation.best_section,
        "per_section": per_section,
    }
