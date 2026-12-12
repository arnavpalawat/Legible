"""Composite report generation combining all visualizations."""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np

from ..config import FIGURE_DPI, REPORTS_DIR
from ..utils import PageReport

logger = logging.getLogger(__name__)


def generate_report(
    report: PageReport,
    preds: np.ndarray,
    screenshot_path: str | Path,
    output_dir: str | Path | None = None,
    tr_duration_sec: float = 1.0,
) -> dict[str, Path]:
    """Generate the full visual report for a page analysis.

    Produces:
    - Engagement timeline chart
    - Page overlay with section scores
    - Brain surface at peak and low engagement
    - Summary table (printed to console)

    Args:
        report: PageReport from the analysis pipeline.
        preds: Full TRIBE predictions (n_timesteps, 20484).
        screenshot_path: Path to the full-page screenshot.
        output_dir: Directory to save report artifacts.
        tr_duration_sec: TR duration for timeline x-axis.

    Returns:
        Dict mapping artifact names to their file paths.
    """
    output_dir = Path(output_dir or REPORTS_DIR)
    output_dir.mkdir(parents=True, exist_ok=True)
    artifacts = {}

    # 1. Timeline
    from .timeline import plot_timeline_matplotlib

    timeline_path = output_dir / "timeline.png"
    plot_timeline_matplotlib(report, tr_duration_sec, output_path=timeline_path)
    artifacts["timeline"] = timeline_path

    # 2. Page overlay
    from .page_overlay import create_overlay

    overlay_path = output_dir / "page_overlay.png"
    create_overlay(screenshot_path, report, output_path=overlay_path)
    artifacts["page_overlay"] = overlay_path

    # 3. Brain surfaces
    from .brain_surface import plot_brain_comparison

    peak_t = int(np.argmax(report.engagement_timeline))
    low_t = int(np.argmin(report.engagement_timeline))
    brain_path = output_dir / "brain_comparison.png"
    plot_brain_comparison(preds, peak_t, low_t, output_path=brain_path)
    artifacts["brain_comparison"] = brain_path

    # 4. Summary table
    _print_summary(report)

    logger.info("Report generated: %d artifacts in %s", len(artifacts), output_dir)
    return artifacts


def _print_summary(report: PageReport) -> None:
    """Print a summary table to the console."""
    print(f"\n{'=' * 60}")
    print(f"  NEURAL ENGAGEMENT REPORT — Score: {report.overall_score:.0f}/100")
    print(f"  URL: {report.url}")
    print(f"{'=' * 60}")
    print(f"\n  {'Section':<30} {'Score':>6} {'Weak?':>6}")
    print(f"  {'-' * 42}")
    for ss in report.section_scores:
        weak_marker = " !!!" if ss.is_weak else ""
        print(f"  {ss.section.name[:30]:<30} {ss.score:>6.1f} {weak_marker}")
    print(f"\n  Weak sections: {report.n_weak}/{report.n_sections}")
    print(f"  {'=' * 60}\n")
