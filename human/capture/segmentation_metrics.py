"""Proxy quality metrics for section segmentation.

Diagnostic module (not in the hot path) for evaluating segmentation quality
without ground truth.  Called optionally from a diagnostic CLI or test harness
to flag pages where segmentation may be poor.
"""

from __future__ import annotations

from dataclasses import dataclass
from statistics import mean, median

from human.capture.models import Section


@dataclass
class SegmentationQuality:
    """Summary statistics for a set of extracted sections."""

    section_count: int
    mean_height_px: float
    median_height_px: float
    pct_under_200px: float  # fraction of sections < 200px tall
    pct_over_half_page: float  # fraction of sections > 50% page height
    overlap_ratio: float  # total overlap area / total section area
    coverage_pct: float  # fraction of page height covered by sections
    gap_count: int  # number of uncovered vertical gaps > 50px
    fragmentation_flag: str  # "ok", "over_segmented", "under_segmented"


def compute_quality(sections: list[Section], page_height: float) -> SegmentationQuality:
    """Compute proxy quality metrics for the given sections.

    Parameters
    ----------
    sections:
        The extracted sections, assumed sorted by y-position.
    page_height:
        Total page height in pixels.

    Returns
    -------
    SegmentationQuality
        A bundle of diagnostic metrics.
    """
    if not sections or page_height <= 0:
        return SegmentationQuality(
            section_count=0,
            mean_height_px=0.0,
            median_height_px=0.0,
            pct_under_200px=0.0,
            pct_over_half_page=0.0,
            overlap_ratio=0.0,
            coverage_pct=0.0,
            gap_count=0,
            fragmentation_flag="under_segmented",
        )

    heights = [s.bbox.height for s in sections]
    n = len(sections)

    # --- Height distribution ---
    mean_h = mean(heights)
    median_h = median(heights)
    pct_under_200 = sum(1 for h in heights if h < 200) / n
    pct_over_half = sum(1 for h in heights if h > page_height / 2) / n

    # --- Overlap ratio ---
    total_area = sum(s.bbox.area for s in sections)
    total_overlap = 0.0
    for i in range(n):
        for j in range(i + 1, n):
            total_overlap += sections[i].bbox.overlap_area(sections[j].bbox)
    overlap_ratio = total_overlap / total_area if total_area > 0 else 0.0

    # --- Coverage and gaps ---
    # Merge section vertical spans to compute coverage
    spans: list[tuple[float, float]] = sorted(
        (s.bbox.y, s.bbox.y2) for s in sections
    )
    merged_spans: list[tuple[float, float]] = []
    for start, end in spans:
        if merged_spans and start <= merged_spans[-1][1]:
            merged_spans[-1] = (merged_spans[-1][0], max(merged_spans[-1][1], end))
        else:
            merged_spans.append((start, end))

    covered = sum(end - start for start, end in merged_spans)
    coverage_pct = covered / page_height if page_height > 0 else 0.0

    # Count gaps > 50px between merged spans
    gap_count = 0
    for i in range(len(merged_spans) - 1):
        gap = merged_spans[i + 1][0] - merged_spans[i][1]
        if gap > 50:
            gap_count += 1

    # --- Fragmentation flag ---
    if n > 15:
        flag = "over_segmented"
    elif n < 3 and page_height > 2000:
        flag = "under_segmented"
    else:
        flag = "ok"

    return SegmentationQuality(
        section_count=n,
        mean_height_px=mean_h,
        median_height_px=median_h,
        pct_under_200px=pct_under_200,
        pct_over_half_page=pct_over_half,
        overlap_ratio=overlap_ratio,
        coverage_pct=coverage_pct,
        gap_count=gap_count,
        fragmentation_flag=flag,
    )
