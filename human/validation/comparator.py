"""Validation orchestrator.

Takes a set of page stimuli, runs Foveacast predictions, loads
corresponding ground-truth maps, computes all metrics, and produces
a structured ValidationReport.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from numpy.typing import NDArray
from PIL import Image

from human.inference.foveacast_runner import FOVEACAST_H, FOVEACAST_W, FoveacastRunner
from human.validation.ground_truth import (
    build_bubbleview_density,
    build_webcam_density,
)
from human.validation.metrics import compute_all_metrics
from human.validation.schemas import (
    FixationDensityMap,
    MetricSet,
    ValidationConfig,
    ValidationReport,
    ValidationResult,
)

logger = logging.getLogger(__name__)

# Pass/fail thresholds from docs/research/09-gaze-attention-validation.md Section 10.3.
_CC_THRESHOLD = 0.6
_AUC_THRESHOLD = 0.80


def _density_to_fixation_points(
    density: NDArray[np.float32],
    threshold_percentile: float = 90.0,
) -> NDArray[np.bool_]:
    """Convert a density map to binary fixation points.

    Thresholds the density map at the given percentile to produce
    a binary map of "fixation locations" for location-based metrics.
    """
    if density.max() < 1e-10:
        return np.zeros_like(density, dtype=np.bool_)

    threshold = np.percentile(density[density > 0], threshold_percentile)
    return density >= threshold


def _get_image_size(image_path: Path) -> tuple[int, int]:
    """Return (width, height) of an image without fully loading it."""
    with Image.open(image_path) as img:
        return img.size


def validate_page(
    page_id: str,
    screenshot_path: Path,
    ground_truth_path: Path,
    runner: FoveacastRunner,
    config: ValidationConfig,
    other_fixation_points: NDArray[np.bool_] | None = None,
) -> list[ValidationResult]:
    """Run Foveacast on a page, load ground truth, compute all 6 metrics per window.

    Parameters
    ----------
    page_id:
        Identifier for this page.
    screenshot_path:
        Path to the page screenshot image.
    ground_truth_path:
        Path to the ground-truth CSV (clicks or fixations).
    runner:
        FoveacastRunner instance for predictions.
    config:
        Validation configuration.
    other_fixation_points:
        (H, W) aggregated fixation map from other pages for sAUC.

    Returns
    -------
    list[ValidationResult]
        One result per time window.
    """
    img = Image.open(screenshot_path)
    original_size = img.size  # (width, height)

    # Run Foveacast on all windows.
    heatmaps = runner.predict_all(img)

    # Load ground-truth density maps.
    if config.source == "bubbleview":
        gt = build_bubbleview_density(
            ground_truth_path,
            original_size,
            sigma=config.fixation_sigma,
            min_clicks=config.min_clicks_per_page,
        )
        if gt is None:
            logger.warning("Skipping page %s: insufficient clicks.", page_id)
            return []
        # BubbleView has no temporal data -- use the same density for all windows.
        gt_maps = {w: gt for w in config.windows}
    else:
        gt_list = build_webcam_density(
            ground_truth_path,
            original_size,
            windows=config.windows,
            sigma=config.fixation_sigma,
        )
        gt_maps = {g.window: g for g in gt_list if g.window is not None}

    results: list[ValidationResult] = []
    for window in config.windows:
        gt_density_map = gt_maps.get(window)
        if gt_density_map is None:
            logger.warning("No ground truth for page %s, window %s.", page_id, window)
            continue

        # Get the predicted saliency for this window.
        predicted = heatmaps.get(window)
        if predicted is None:
            continue

        density = gt_density_map.density
        fixation_points = _density_to_fixation_points(density)

        metrics = compute_all_metrics(
            saliency_map=predicted,
            fixation_points=fixation_points,
            gt_density_map=density,
            other_fixation_points=other_fixation_points,
        )

        results.append(
            ValidationResult(
                page_id=page_id,
                window=window,
                metrics=metrics,
                n_participants=gt_density_map.n_participants,
                n_fixations=gt_density_map.n_fixations,
            )
        )

    return results


def _average_metrics(metric_sets: list[MetricSet]) -> MetricSet:
    """Compute the mean of a list of MetricSets, ignoring NaN values."""
    if not metric_sets:
        return MetricSet(
            auc_judd=float("nan"),
            sauc=float("nan"),
            nss=float("nan"),
            cc=float("nan"),
            sim=float("nan"),
            kld=float("nan"),
        )

    fields = ["auc_judd", "sauc", "nss", "cc", "sim", "kld"]
    averages = {}
    for field in fields:
        values = [getattr(m, field) for m in metric_sets]
        values = [v for v in values if not np.isnan(v)]
        averages[field] = float(np.mean(values)) if values else float("nan")

    return MetricSet(**averages)


def validate_study(
    config: ValidationConfig,
    runner: FoveacastRunner,
) -> ValidationReport:
    """Run validation across all pages in the study.

    1. Discover stimulus files in config.stimuli_dir
    2. Match each to its ground-truth CSV in config.ground_truth_dir
    3. Call validate_page() for each
    4. Aggregate metrics (mean across pages)
    5. Apply pass/fail thresholds: CC > 0.6 AND AUC-Judd > 0.80
    6. Return ValidationReport
    """
    image_extensions = {".png", ".jpg", ".jpeg", ".webp"}

    # Discover stimuli.
    stimuli = sorted(
        p
        for p in config.stimuli_dir.iterdir()
        if p.suffix.lower() in image_extensions
    )

    if not stimuli:
        logger.warning("No stimulus images found in %s.", config.stimuli_dir)
        return ValidationReport(
            results=[],
            config=config,
            aggregate_metrics=_average_metrics([]),
            per_window_metrics={},
            pass_threshold=False,
        )

    # First pass: build aggregated fixation map for sAUC (from all pages).
    # We collect all ground-truth density maps, then for each page use
    # fixations from all OTHER pages as the sAUC baseline.
    all_results: list[ValidationResult] = []

    for stim_path in stimuli:
        page_id = stim_path.stem
        gt_path = config.ground_truth_dir / f"{page_id}.csv"

        if not gt_path.exists():
            logger.warning("No ground-truth CSV for %s, skipping.", page_id)
            continue

        # For now, pass None for other_fixation_points (sAUC falls back).
        # A more complete implementation would do a two-pass approach.
        page_results = validate_page(
            page_id=page_id,
            screenshot_path=stim_path,
            ground_truth_path=gt_path,
            runner=runner,
            config=config,
            other_fixation_points=None,
        )
        all_results.extend(page_results)

    # Aggregate metrics.
    all_metric_sets = [r.metrics for r in all_results]
    aggregate = _average_metrics(all_metric_sets)

    # Per-window aggregation.
    per_window: dict[str, MetricSet] = {}
    for window in config.windows:
        window_metrics = [r.metrics for r in all_results if r.window == window]
        per_window[window] = _average_metrics(window_metrics)

    # Pass/fail threshold.
    agg_cc = aggregate.cc if not np.isnan(aggregate.cc) else 0.0
    agg_auc = aggregate.auc_judd if not np.isnan(aggregate.auc_judd) else 0.0
    pass_threshold = agg_cc > _CC_THRESHOLD and agg_auc > _AUC_THRESHOLD

    report = ValidationReport(
        results=all_results,
        config=config,
        aggregate_metrics=aggregate,
        per_window_metrics=per_window,
        pass_threshold=pass_threshold,
        timestamp=datetime.now(timezone.utc).isoformat(),
    )

    logger.info(
        "Validation complete: %d results, CC=%.3f, AUC=%.3f, pass=%s",
        len(all_results),
        agg_cc,
        agg_auc,
        pass_threshold,
    )

    return report
