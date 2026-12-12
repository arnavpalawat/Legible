"""Data schemas for the gaze-attention validation pipeline.

Defines the structured types passed between validation modules:
ValidationConfig, FixationDensityMap, MetricSet, ValidationResult,
and ValidationReport.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

import numpy as np
from numpy.typing import NDArray


@dataclass
class ValidationConfig:
    """Configuration for a validation run."""

    stimuli_dir: Path  # directory of page screenshots used as stimuli
    ground_truth_dir: Path  # directory of click/fixation CSVs
    output_dir: Path  # where to write reports and visualizations
    source: Literal["bubbleview", "webcam"]  # ground-truth collection method
    blur_sigma: float = 40.0  # BubbleView blur sigma (px in original resolution)
    bubble_radius: float = 40.0  # BubbleView reveal radius
    fixation_sigma: float = 25.0  # Gaussian kernel sigma for density map smoothing
    min_clicks_per_page: int = 20  # discard pages with fewer clicks
    windows: tuple[str, ...] = ("1s", "3s", "7s")


@dataclass
class FixationDensityMap:
    """A ground-truth attention density map at Foveacast resolution."""

    page_id: str
    window: str | None  # None for BubbleView (no temporal data), "1s"/"3s"/"7s" for webcam
    density: NDArray[np.float32]  # (240, 320), normalized to sum to 1.0
    n_fixations: int  # raw fixation/click count before smoothing
    n_participants: int


@dataclass
class MetricSet:
    """The six standard saliency evaluation metrics."""

    auc_judd: float
    sauc: float
    nss: float
    cc: float
    sim: float
    kld: float


@dataclass
class ValidationResult:
    """Validation result for one page at one time window."""

    page_id: str
    window: str
    metrics: MetricSet
    n_participants: int
    n_fixations: int


@dataclass
class ValidationReport:
    """Aggregate validation results across all pages."""

    results: list[ValidationResult]
    config: ValidationConfig
    aggregate_metrics: MetricSet  # mean across all pages
    per_window_metrics: dict[str, MetricSet]  # mean per window
    pass_threshold: bool  # CC > 0.6 and AUC-Judd > 0.80 (Section 10.3)
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
