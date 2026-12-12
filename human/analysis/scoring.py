"""Section-level engagement scoring and weak spot detection."""

from __future__ import annotations

import logging
from collections import defaultdict

import numpy as np

from ..config import SCORE_MAX, SCORE_MIN, WEAK_THRESHOLD_SIGMA
from ..utils import PageReport, Section, SectionScore
from .section_mapper import TimestepSectionMapping

logger = logging.getLogger(__name__)


def score_sections(
    engagement: np.ndarray,
    mappings: list[TimestepSectionMapping],
    sections: list[Section],
    weak_threshold_sigma: float = WEAK_THRESHOLD_SIGMA,
) -> list[SectionScore]:
    """Score each page section based on engagement.

    Args:
        engagement: Per-timestep engagement signal of shape (n_timesteps,).
        mappings: Timestep-to-section mappings.
        sections: Original section definitions.
        weak_threshold_sigma: Sections below mean - threshold*std are weak.

    Returns:
        List of SectionScore, one per section.
    """
    # Group engagement values by section index
    section_engagement: dict[int, list[float]] = defaultdict(list)
    section_timesteps: dict[int, list[int]] = defaultdict(list)

    for m in mappings:
        if 0 <= m.section_idx < len(sections):
            section_engagement[m.section_idx].append(engagement[m.timestep])
            section_timesteps[m.section_idx].append(m.timestep)

    # Compute raw stats per section
    raw_means = {}
    for idx, values in section_engagement.items():
        raw_means[idx] = np.mean(values)

    # Normalize to 0-100
    all_means = list(raw_means.values())
    if len(all_means) < 2:
        min_val, max_val = min(all_means, default=0), max(all_means, default=1)
    else:
        min_val, max_val = min(all_means), max(all_means)

    score_range = max_val - min_val
    if score_range == 0:
        score_range = 1.0  # avoid division by zero

    page_mean = np.mean(all_means) if all_means else 0.0
    page_std = np.std(all_means) if len(all_means) > 1 else 0.0
    weak_cutoff = page_mean - weak_threshold_sigma * page_std

    section_scores = []
    for idx, section in enumerate(sections):
        if idx not in section_engagement:
            continue

        values = section_engagement[idx]
        timesteps = section_timesteps[idx]
        mean_eng = float(np.mean(values))
        min_eng = float(np.min(values))

        normalized_score = SCORE_MIN + (mean_eng - min_val) / score_range * (SCORE_MAX - SCORE_MIN)
        normalized_score = max(SCORE_MIN, min(SCORE_MAX, normalized_score))

        section_scores.append(SectionScore(
            section=section,
            mean_engagement=mean_eng,
            min_engagement=min_eng,
            score=round(normalized_score, 1),
            is_weak=mean_eng < weak_cutoff,
            timestep_range=(min(timesteps), max(timesteps)),
        ))

    # Sort by score (ascending = worst first)
    section_scores.sort(key=lambda s: s.score)

    n_weak = sum(1 for s in section_scores if s.is_weak)
    logger.info(
        "Scored %d sections: %d weak (below %.2f threshold)",
        len(section_scores),
        n_weak,
        weak_cutoff,
    )
    return section_scores


def build_report(
    url: str,
    engagement: np.ndarray,
    section_scores: list[SectionScore],
) -> PageReport:
    """Build a full page engagement report."""
    weak = [s for s in section_scores if s.is_weak]

    # Overall score: weighted by how many timesteps each section covers
    total_weighted = 0.0
    total_weight = 0.0
    for s in section_scores:
        weight = s.timestep_range[1] - s.timestep_range[0] + 1
        total_weighted += s.score * weight
        total_weight += weight

    overall = total_weighted / total_weight if total_weight > 0 else 50.0

    report = PageReport(
        url=url,
        overall_score=round(overall, 1),
        section_scores=sorted(section_scores, key=lambda s: s.section.top_px),
        engagement_timeline=engagement,
        weak_sections=weak,
    )

    logger.info(
        "Report: overall=%.1f, %d sections, %d weak",
        report.overall_score,
        report.n_sections,
        report.n_weak,
    )
    return report
