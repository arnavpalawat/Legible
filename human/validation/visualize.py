"""Diagnostic visualizations for gaze-attention validation.

Produces:
1. Side-by-side predicted vs ground-truth heatmap overlays
2. Metric summary bar charts (per page, per metric)
3. Reliability diagrams (predicted vs observed fixation density per bin)
"""

from __future__ import annotations

import logging
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from numpy.typing import NDArray
from PIL import Image

from human.validation.schemas import MetricSet, ValidationReport, ValidationResult
from human.visualization.heatmap import overlay_heatmap

logger = logging.getLogger(__name__)


def plot_side_by_side(
    screenshot_path: Path,
    predicted_heatmap: NDArray[np.float32],
    gt_density_map: NDArray[np.float32],
    output_path: Path,
    title: str = "",
    alpha: float = 0.5,
) -> Path:
    """Render predicted (left) vs ground-truth (right) heatmaps overlaid on the screenshot.

    Parameters
    ----------
    screenshot_path:
        Path to the original page screenshot.
    predicted_heatmap:
        (H, W) predicted saliency from Foveacast (values in [0, 1]).
    gt_density_map:
        (H, W) ground-truth density map (will be normalized to [0, 1] for display).
    output_path:
        Where to save the output figure.
    title:
        Optional title for the figure.
    alpha:
        Blend factor for heatmap overlay.

    Returns
    -------
    Path
        The saved figure path.
    """
    base_img = Image.open(screenshot_path).convert("RGB")

    # Normalize gt_density to [0, 1] for overlay.
    gt_max = gt_density_map.max()
    if gt_max > 0:
        gt_normalized = gt_density_map / gt_max
    else:
        gt_normalized = gt_density_map

    pred_overlay = overlay_heatmap(base_img, predicted_heatmap, alpha=alpha)
    gt_overlay = overlay_heatmap(base_img, gt_normalized.astype(np.float32), alpha=alpha)

    fig, axes = plt.subplots(1, 2, figsize=(14, 6))
    axes[0].imshow(np.array(pred_overlay))
    axes[0].set_title("Predicted (Foveacast)")
    axes[0].axis("off")

    axes[1].imshow(np.array(gt_overlay))
    axes[1].set_title("Ground Truth")
    axes[1].axis("off")

    if title:
        fig.suptitle(title, fontsize=14)

    fig.tight_layout()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=150, bbox_inches="tight")
    plt.close(fig)

    logger.info("Saved side-by-side visualization: %s", output_path)
    return output_path


def plot_metric_bars(
    report: ValidationReport,
    output_path: Path,
) -> Path:
    """Plot grouped bar chart of metrics per page.

    Each group is one page, with bars for the six metrics.

    Parameters
    ----------
    report:
        The validation report to visualize.
    output_path:
        Where to save the bar chart figure.

    Returns
    -------
    Path
        The saved figure path.
    """
    if not report.results:
        logger.warning("No results to plot.")
        return output_path

    # Group results by page_id (use first window per page for display).
    pages: dict[str, MetricSet] = {}
    for r in report.results:
        if r.page_id not in pages:
            pages[r.page_id] = r.metrics

    page_ids = list(pages.keys())
    metric_names = ["AUC-Judd", "sAUC", "NSS", "CC", "SIM", "KLD"]
    metric_fields = ["auc_judd", "sauc", "nss", "cc", "sim", "kld"]

    n_pages = len(page_ids)
    n_metrics = len(metric_names)
    x = np.arange(n_pages)
    width = 0.12

    fig, ax = plt.subplots(figsize=(max(10, n_pages * 2), 6))

    for i, (name, field) in enumerate(zip(metric_names, metric_fields)):
        values = [getattr(pages[pid], field) for pid in page_ids]
        # Replace NaN with 0 for display.
        values = [0.0 if np.isnan(v) else v for v in values]
        offset = (i - n_metrics / 2 + 0.5) * width
        ax.bar(x + offset, values, width, label=name)

    ax.set_xlabel("Page")
    ax.set_ylabel("Metric Value")
    ax.set_title("Saliency Validation Metrics by Page")
    ax.set_xticks(x)
    ax.set_xticklabels(page_ids, rotation=45, ha="right")
    ax.legend(loc="upper right", fontsize=8)
    ax.axhline(y=0, color="black", linewidth=0.5)

    fig.tight_layout()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=150, bbox_inches="tight")
    plt.close(fig)

    logger.info("Saved metric bar chart: %s", output_path)
    return output_path


def plot_reliability_diagram(
    predicted_map: NDArray[np.float32],
    gt_density_map: NDArray[np.float32],
    output_path: Path,
    n_bins: int = 10,
    title: str = "Reliability Diagram",
) -> Path:
    """Plot a reliability (calibration) diagram.

    Bins predicted saliency values and plots mean predicted vs
    mean observed fixation density per bin.  A perfectly calibrated
    model falls on the diagonal.

    Parameters
    ----------
    predicted_map:
        (H, W) predicted saliency values.
    gt_density_map:
        (H, W) ground-truth density values.
    output_path:
        Where to save the figure.
    n_bins:
        Number of bins for predicted saliency values.
    title:
        Figure title.

    Returns
    -------
    Path
        The saved figure path.
    """
    pred_flat = predicted_map.flatten()
    gt_flat = gt_density_map.flatten()

    # Normalize both to [0, 1] range for binning.
    pred_max = pred_flat.max()
    if pred_max > 0:
        pred_norm = pred_flat / pred_max
    else:
        pred_norm = pred_flat

    gt_max = gt_flat.max()
    if gt_max > 0:
        gt_norm = gt_flat / gt_max
    else:
        gt_norm = gt_flat

    bin_edges = np.linspace(0, 1, n_bins + 1)
    bin_centers = []
    mean_predicted = []
    mean_observed = []

    for lo, hi in zip(bin_edges[:-1], bin_edges[1:]):
        mask = (pred_norm >= lo) & (pred_norm < hi)
        if not mask.any():
            continue
        bin_centers.append((lo + hi) / 2)
        mean_predicted.append(pred_norm[mask].mean())
        mean_observed.append(gt_norm[mask].mean())

    fig, ax = plt.subplots(figsize=(6, 6))
    ax.plot([0, 1], [0, 1], "k--", label="Perfect calibration")
    ax.plot(mean_predicted, mean_observed, "o-", color="steelblue", label="Model")
    ax.set_xlabel("Mean Predicted Saliency (binned)")
    ax.set_ylabel("Mean Observed Fixation Density")
    ax.set_title(title)
    ax.legend()
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.set_aspect("equal")

    fig.tight_layout()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=150, bbox_inches="tight")
    plt.close(fig)

    logger.info("Saved reliability diagram: %s", output_path)
    return output_path
