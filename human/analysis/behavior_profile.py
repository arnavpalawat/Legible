"""Phase 5 — Behavior Compilation.

Merges Phase 2 (gaze), Phase 3 (brain), and Phase 4 (scroll) signals into
unified per-section behavior profiles with composite scores, diagnoses, and
fix hints.  Also produces page-level aggregates (appeal, flow, human score).

Scoring formulas from docs/workflows/human-benchmarking.md §5.
"""

from __future__ import annotations

import logging
import math
from collections import Counter, defaultdict
from dataclasses import asdict

import numpy as np

from human.analysis import score_fusion, section_classifier
from human.analysis.saliency import SectionSaliency, WindowResult
from human.capture.models import InteractiveElement, Section
from human.config import (
    DataQuality,
    DataQualityInfo,
    PageBehaviorCompilation,
    PageBehaviorReport,
    ScrollBehavior,
    SectionBehaviorProfile,
    SectionScores,
    UnifiedSectionProfile,
    WeakMoment,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def compile_behavior(
    url: str,
    sections: list[Section],
    saliency_results: list[SectionSaliency],
    behavior_report: PageBehaviorReport | None,
    scroll_behaviors: list[ScrollBehavior],
    weak_moments: list[WeakMoment],
    section_means: dict[int, dict[str, float]] | None,
    elements: list[InteractiveElement] | None = None,
    quality_info: DataQualityInfo | None = None,
) -> PageBehaviorCompilation:
    """Compile Phase 2-4 outputs into a unified page behavior report.

    Uses confidence-weighted adaptive fusion with sigmoid normalization
    and GMM-based weak-section classification.

    When *quality_info* is provided, brain-dependent weak moments are
    suppressed for SYNTHETIC_RANDOM brain data.
    """
    elements = elements or []
    suppress_brain = (
        quality_info is not None
        and quality_info.brain == DataQuality.SYNTHETIC_RANDOM
    )

    # Index inputs by section_idx for O(1) lookup.
    sal_by_idx: dict[int, SectionSaliency] = {s.section_idx: s for s in saliency_results}
    scroll_by_idx: dict[int, ScrollBehavior] = {s.section_idx: s for s in scroll_behaviors}
    brain_by_idx: dict[int, SectionBehaviorProfile] = {}
    if behavior_report:
        brain_by_idx = {p.section_idx: p for p in behavior_report.sections}
    section_means = section_means or {}
    tribe_available = behavior_report is not None

    # Suppress weak moments when brain is synthetic random.
    if suppress_brain:
        weak_moments = []

    # Pre-group weak moments by section_idx for O(1) lookup.
    _wm_by_section: dict[int | None, list] = defaultdict(list)
    for wm in weak_moments:
        _wm_by_section[wm.section_idx].append(wm)

    # Median dwell for scroll scoring.
    dwells = [sb.dwell_sec for sb in scroll_behaviors]
    median_dwell = float(np.median(dwells)) if dwells else 0.0

    # Classify section types.
    total_sections = len(sections)
    for sec in sections:
        sec.section_type = section_classifier.classify_section_type(
            sec, elements, total_sections=total_sections,
        )

    # Build per-section profiles (first pass: compute scores, defer is_weak).
    profiles: list[UnifiedSectionProfile] = []
    all_overall_scores: list[float] = []
    all_gaze_scores: list[float] = []
    all_brain_scores: list[float] = []
    all_scroll_scores: list[float] = []
    any_partial = False

    for sec in sections:
        idx = sec.index
        sal = sal_by_idx.get(idx)
        brain_profile = brain_by_idx.get(idx)
        scroll = scroll_by_idx.get(idx)
        composites = section_means.get(idx, {})

        # Build sub-dicts.
        gaze_dict = _build_gaze_dict(sal)
        brain_dict = _build_brain_dict(brain_profile, _wm_by_section.get(idx, []), idx, composites)
        scroll_dict = _build_scroll_dict(scroll)

        # Compute raw scores.
        raw_gaze = _compute_gaze_score(sal)
        raw_brain = _compute_brain_score(composites)
        raw_scroll = _compute_scroll_score(scroll, median_dwell)

        # Sigmoid normalization.
        norm_gaze = score_fusion.normalize_score(raw_gaze, "gaze")
        norm_brain = score_fusion.normalize_score(raw_brain, "brain")
        norm_scroll = score_fusion.normalize_score(raw_scroll, "scroll")

        # Per-layer confidence.
        gaze_conf = score_fusion.estimate_gaze_confidence(sal)
        brain_conf = score_fusion.estimate_brain_confidence(composites, tribe_available)
        scroll_conf = score_fusion.estimate_scroll_confidence(scroll)

        confidences = {"gaze": gaze_conf, "brain": brain_conf, "scroll": scroll_conf}
        weights, is_partial = score_fusion.compute_adaptive_weights(confidences)
        if is_partial:
            any_partial = True

        # Weighted fusion.
        overall = (
            weights["gaze"] * norm_gaze
            + weights["brain"] * norm_brain
            + weights["scroll"] * norm_scroll
        )

        all_gaze_scores.append(norm_gaze)
        all_brain_scores.append(norm_brain)
        all_scroll_scores.append(norm_scroll)
        all_overall_scores.append(overall)

        scores = SectionScores(
            gaze_score=round(norm_gaze, 1),
            brain_score=round(norm_brain, 1),
            scroll_score=round(norm_scroll, 1),
            overall_score=round(overall, 1),
            is_weak=False,  # deferred to GMM batch classification
            gaze_confidence=round(gaze_conf, 3),
            brain_confidence=round(brain_conf, 3),
            scroll_confidence=round(scroll_conf, 3),
            section_type=sec.section_type,
            fusion_weights=weights,
        )

        diagnosis = _generate_diagnosis(gaze_dict, brain_dict, scroll_dict, scores, suppress_brain)
        fix_hints = _generate_fix_hints(gaze_dict, brain_dict, scroll_dict, scores, suppress_brain)

        profiles.append(UnifiedSectionProfile(
            section_idx=idx,
            section_name=sec.name,
            section_bbox={"top_px": int(sec.bbox.y), "bottom_px": int(sec.bbox.y + sec.bbox.height)},
            gaze=gaze_dict,
            brain=brain_dict,
            scroll=scroll_dict,
            scores=scores,
            diagnosis=diagnosis,
            fix_hints=fix_hints,
        ))

    # Batch weak-section classification via GMM.
    weak_flags = score_fusion.classify_weak_sections(all_overall_scores)
    for profile, is_weak in zip(profiles, weak_flags):
        profile.scores.is_weak = is_weak

    # Page-level aggregation.
    appeal = _compute_appeal_score(profiles)

    # Multi-component flow score.
    section_types = [sec.section_type for sec in sections]
    section_dwells = [
        scroll_by_idx[sec.index].dwell_sec if sec.index in scroll_by_idx else 0.0
        for sec in sections
    ]
    flow_result = score_fusion.compute_flow_score(
        all_overall_scores, section_types, section_dwells,
    )
    flow = flow_result["flow_score"]
    flow_components = {
        "smoothness": flow_result["smoothness"],
        "momentum": flow_result["momentum"],
        "recovery": flow_result["recovery"],
        "cta_proximity": flow_result["cta_proximity"],
        "section_quality_avg": flow_result["section_quality_avg"],
    }

    human_score = round(0.4 * appeal + 0.6 * flow, 1)
    n_weak = sum(1 for p in profiles if p.scores.is_weak)

    best = max(profiles, key=lambda p: p.scores.overall_score) if profiles else None
    worst = min(profiles, key=lambda p: p.scores.overall_score) if profiles else None

    # Rank consistency check.
    rank_check = score_fusion.rank_consistency_check(
        all_gaze_scores, all_brain_scores, all_scroll_scores, all_overall_scores,
    )

    summary = _generate_behavior_summary(
        profiles, appeal, flow, human_score, n_weak,
        best.section_name if best else "N/A",
        worst.section_name if worst else "N/A",
    )

    return PageBehaviorCompilation(
        url=url,
        appeal_score=round(appeal, 1),
        flow_score=round(flow, 1),
        human_score=human_score,
        n_sections=len(profiles),
        n_weak_sections=n_weak,
        worst_section=worst.section_name if worst else "N/A",
        best_section=best.section_name if best else "N/A",
        behavior_summary=summary,
        section_profiles=profiles,
        flow_components=flow_components,
        score_partial=any_partial,
        fusion_metadata={"rank_consistency": rank_check},
    )


# ---------------------------------------------------------------------------
# Score computation
# ---------------------------------------------------------------------------


def _compute_gaze_score(sal: SectionSaliency | None) -> float:
    """Gaze score (0-100) from Foveacast saliency."""
    if sal is None:
        return 50.0  # neutral default

    w3s = sal.windows.get("3s")
    if w3s is None:
        return 50.0

    # CTA visibility: how well CTA competes with the peak.
    cta_visibility = 0.0
    if w3s.peak > 0 and w3s.cta_mean > 0:
        cta_visibility = min(w3s.cta_mean / w3s.peak, 1.0)

    # Saliency focus: 1 - entropy (lower entropy = more focused).
    saliency_focus = max(0.0, 1.0 - w3s.entropy)

    # Time to notice CTA.
    time_to_notice = 0.0
    for window_key, penalty in [("1s", 1.0), ("3s", 0.6), ("7s", 0.3)]:
        wr = sal.windows.get(window_key)
        if wr and wr.gaze_hits_cta:
            time_to_notice = penalty
            break

    raw = 0.5 * cta_visibility + 0.3 * saliency_focus + 0.2 * time_to_notice
    return max(0.0, min(100.0, raw * 100.0))


def _compute_brain_score(composites: dict[str, float]) -> float:
    """Brain score (0-100) from TRIBE composite z-scores."""
    if not composites:
        return 50.0

    def _z_to_norm(z: float) -> float:
        """Map z-score to 0-100 (z=-2→0, z=+2→100)."""
        return max(0.0, min(100.0, (z + 2.0) / 4.0 * 100.0))

    att = _z_to_norm(composites.get("attention", 0.0))
    eng = _z_to_norm(composites.get("engagement", 0.0))
    rew = _z_to_norm(composites.get("reward", 0.0))
    dec = _z_to_norm(composites.get("decision", 0.0))

    return 0.3 * att + 0.3 * eng + 0.25 * rew + 0.15 * dec


def _compute_scroll_score(scroll: ScrollBehavior | None, median_dwell: float) -> float:
    """Scroll score (0-100) from scroll behavior using tiered pause weights,
    excess dwell, z-score speed, and meaningful revisit events."""
    if scroll is None:
        return 50.0

    score = 50.0

    # Tiered pause weighting.
    reading_pauses = [p for p in scroll.pause_events if p.tier == "reading"]
    micro_clusters = _count_micro_clusters(scroll.pause_events)
    score += min(len(reading_pauses) * 15, 30)  # cap at +30
    score += min(micro_clusters * 5, 10)  # cap at +10

    # Excess dwell bonus.
    if scroll.excess_dwell_sec > 0.5:
        score += 10.0
    elif scroll.excess_dwell_sec < -0.5:
        score -= 10.0

    # Z-score speed.
    if not scroll.low_confidence_speed:
        if scroll.z_speed > 1.0:
            score -= 15.0  # much faster than page average
        elif scroll.z_speed < -1.0:
            score += 10.0  # much slower = more attention

    # Meaningful revisits.
    meaningful_revisits = [r for r in scroll.revisit_events if r.is_meaningful]
    score += min(len(meaningful_revisits) * 10, 20)

    # Quick exit (unchanged).
    if "quick_exit" in scroll.signals:
        score -= 10.0

    return max(0.0, min(100.0, score))


def _count_micro_clusters(pause_events: list) -> int:
    """Count clusters of 3+ micro-pauses in the same section."""
    micro_by_section: Counter = Counter()
    for p in pause_events:
        if p.tier == "micro" and p.section_idx is not None:
            micro_by_section[p.section_idx] += 1
    return sum(1 for count in micro_by_section.values() if count >= 3)


def _compute_appeal_score(profiles: list[UnifiedSectionProfile]) -> float:
    """Appeal = average gaze score of first 2 sections (hero + above-fold)."""
    if not profiles:
        return 50.0
    top = profiles[:2]
    return sum(p.scores.gaze_score for p in top) / len(top)


# ---------------------------------------------------------------------------
# Dict builders
# ---------------------------------------------------------------------------


def _build_gaze_dict(sal: SectionSaliency | None) -> dict:
    if sal is None:
        return {}
    d: dict = {
        "appeal_score": round(sal.appeal_score, 3),
        "clarity_score": round(sal.clarity_score, 3),
        "engagement_trend": sal.engagement_trend,
        "attention_retention": round(sal.attention_retention, 3),
    }
    for key in ("1s", "3s", "7s"):
        wr = sal.windows.get(key)
        if wr:
            d[f"saliency_{key}"] = round(wr.mean, 4)
            d[f"peak_{key}"] = round(wr.peak, 4)
            d[f"cta_saliency_{key}"] = round(wr.cta_mean, 4)
            d[f"gaze_hits_cta_{key}"] = wr.gaze_hits_cta
    # Time to notice CTA.
    for key in ("1s", "3s", "7s"):
        wr = sal.windows.get(key)
        if wr and wr.gaze_hits_cta:
            d["time_to_notice_cta"] = key
            break
    else:
        d["time_to_notice_cta"] = "never"
    return d


def _build_brain_dict(
    profile: SectionBehaviorProfile | None,
    weak_moments: list[WeakMoment],
    section_idx: int,
    composites: dict[str, float],
) -> dict:
    d: dict = {}
    for name in ("attention", "engagement", "reward", "decision"):
        d[f"{name}_z"] = round(composites.get(name, 0.0), 3)

    if profile:
        d["primary_signal"] = profile.primary_signal
        d["signal_strength"] = round(profile.signal_strength, 3)
        d["emotion"] = profile.emotion
        d["emotion_confidence"] = round(profile.emotion_confidence, 3)
        d["buying_impact"] = profile.buying_impact

    # Section-specific weak moments (pre-filtered by caller).
    d["weak_moments"] = [
        {
            "start_sec": wm.start_s,
            "end_sec": wm.end_s,
            "pattern": wm.pattern,
            "diagnosis": wm.diagnosis,
        }
        for wm in weak_moments
    ]
    return d


def _build_scroll_dict(scroll: ScrollBehavior | None) -> dict:
    if scroll is None:
        return {}
    return {
        "dwell_sec": scroll.dwell_sec,
        "mean_speed_px_per_sec": scroll.mean_speed_px_per_sec,
        "min_speed_px_per_sec": scroll.min_speed_px_per_sec,
        "paused": scroll.paused,
        "pause_count": scroll.pause_count,
        "total_pause_sec": scroll.total_pause_sec,
        "revisited": scroll.revisited,
        "revisit_count": scroll.revisit_count,
        "entry_time_sec": scroll.entry_time_sec,
        "exit_time_sec": scroll.exit_time_sec,
        "signals": scroll.signals,
        # New fields from scroll accuracy plan.
        "excess_dwell_sec": scroll.excess_dwell_sec,
        "height_normalized_dwell": scroll.height_normalized_dwell,
        "z_speed": scroll.z_speed,
        "low_confidence_speed": scroll.low_confidence_speed,
        "layout_shift_detected": scroll.layout_shift_detected,
        "pause_events": [
            {
                "start_ms": p.start_ms,
                "end_ms": p.end_ms,
                "duration_ms": p.duration_ms,
                "mean_speed": p.mean_speed,
                "tier": p.tier,
                "section_idx": p.section_idx,
            }
            for p in scroll.pause_events
        ],
        "revisit_events": [
            {
                "section_idx": r.section_idx,
                "visit_number": r.visit_number,
                "gap_ms": r.gap_ms,
                "gap_px": r.gap_px,
                "dwell_on_revisit_ms": r.dwell_on_revisit_ms,
                "backtrack_type": r.backtrack_type,
                "is_meaningful": r.is_meaningful,
            }
            for r in scroll.revisit_events
        ],
    }


# ---------------------------------------------------------------------------
# Diagnosis & fix hints
# ---------------------------------------------------------------------------


def _generate_diagnosis(
    gaze: dict, brain: dict, scroll: dict, scores: SectionScores,
    suppress_brain: bool = False,
) -> str:
    """Rule-based 1-2 sentence diagnosis from merged signals."""
    parts: list[str] = []

    # Gaze signal.
    ttc = gaze.get("time_to_notice_cta", "never")
    if ttc == "never":
        parts.append("Gaze never reaches the CTA")
    elif ttc == "7s":
        parts.append("CTA is only noticed after deliberate viewing (7s)")
    elif ttc == "1s":
        parts.append("CTA captures attention immediately")

    # Brain signal (skip when brain data is synthetic random).
    if not suppress_brain:
        signal = brain.get("primary_signal", "")
        if signal in ("friction", "cognitive_overload"):
            parts.append(f"brain signals {signal.replace('_', ' ')}")
        elif signal in ("boredom", "skepticism"):
            parts.append(f"brain shows {signal}")
        elif signal in ("desire", "trust", "urgency"):
            parts.append(f"brain responds with {signal}")

    # Scroll signal.
    scroll_sigs = scroll.get("signals", [])
    if "fast_scroll_through" in scroll_sigs:
        parts.append("users scroll past quickly")
    elif "paused" in scroll_sigs and "slow_reading" in scroll_sigs:
        parts.append("users pause and read carefully")
    elif "quick_exit" in scroll_sigs:
        parts.append("users exit this section immediately")

    if not parts:
        if scores.is_weak:
            return "This section underperforms across all signals."
        return "This section performs adequately across gaze, brain, and scroll signals."

    result = ". ".join(parts[:2]).capitalize() + "."
    if suppress_brain:
        result += " Brain data unavailable -- scores based on gaze only."
    return result


def _generate_fix_hints(
    gaze: dict, brain: dict, scroll: dict, scores: SectionScores,
    suppress_brain: bool = False,
) -> list[str]:
    """2-4 actionable hints based on weakest scores."""
    hints: list[str] = []

    if scores.gaze_score < 40:
        ttc = gaze.get("time_to_notice_cta", "never")
        if ttc in ("never", "7s"):
            hints.append("Increase CTA visual weight (size, contrast, or position)")
        if gaze.get("clarity_score", 1) < 0.4:
            hints.append("Simplify visual layout to reduce attention scatter")

    if not suppress_brain and scores.brain_score < 40:
        signal = brain.get("primary_signal", "")
        if signal == "friction":
            hints.append("Reframe the value proposition to reduce deliberation friction")
        elif signal == "boredom":
            hints.append("Add visual interest or social proof to re-engage the viewer")
        elif signal == "cognitive_overload":
            hints.append("Reduce options and simplify choices in this section")
        elif signal == "skepticism":
            hints.append("Add trust signals (testimonials, guarantees, credentials)")

    if scores.scroll_score < 40:
        sigs = scroll.get("signals", [])
        if "fast_scroll_through" in sigs:
            hints.append("Section is being skimmed — make the headline more compelling")
        if "quick_exit" in sigs:
            hints.append("Users dismiss this section immediately — consider removing or redesigning")

    if not hints and scores.is_weak:
        hints.append("Review this section holistically — it underperforms across all metrics")

    return hints[:4]


def _generate_behavior_summary(
    profiles: list[UnifiedSectionProfile],
    appeal: float,
    flow: float,
    human_score: float,
    n_weak: int,
    best_name: str,
    worst_name: str,
) -> str:
    """Generate a paragraph summarizing the page's behavioral performance."""
    n = len(profiles)
    if n == 0:
        return "No sections analyzed."

    parts: list[str] = []

    # Appeal.
    if appeal >= 70:
        parts.append("Strong first impression — the hero section captures gaze effectively")
    elif appeal >= 50:
        parts.append("Moderate first impression")
    else:
        parts.append("Weak first impression — the hero section fails to capture attention")

    # Flow.
    if flow >= 70:
        parts.append(", and the page maintains engagement throughout")
    elif flow >= 50:
        parts.append(", but engagement is inconsistent across sections")
    else:
        parts.append(", and engagement drops significantly through the page")

    # Weak sections.
    if n_weak > 0:
        pct = n_weak / n * 100
        parts.append(
            f". {n_weak} of {n} sections ({pct:.0f}%) are weak. "
            f"The strongest section is \"{best_name}\" and the weakest is \"{worst_name}\""
        )

    # Overall.
    if human_score >= 70:
        parts.append(". Overall, this page performs well for human visitors.")
    elif human_score >= 50:
        parts.append(". The page has room for improvement in several areas.")
    else:
        parts.append(". This page needs significant work to convert human visitors.")

    return "".join(parts)
