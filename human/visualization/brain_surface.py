"""Brain surface rendering using nilearn."""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np

from ..config import BRAIN_COLORMAP, FIGURE_DPI, N_VERTICES_PER_HEMI

logger = logging.getLogger(__name__)


def plot_brain(
    vertex_data: np.ndarray,
    title: str = "Predicted Cortical Response",
    hemi: str = "both",
    view: str = "lateral",
    colormap: str = BRAIN_COLORMAP,
    output_path: str | Path | None = None,
):
    """Render a brain surface plot from vertex-level data.

    Args:
        vertex_data: Array of shape (20484,) for a single timestep,
                     or (n_timesteps, 20484) which will be averaged.
        title: Plot title.
        hemi: "left", "right", or "both".
        view: "lateral", "medial", "dorsal", "ventral".
        colormap: Matplotlib colormap name.
        output_path: If provided, save figure to this path.

    Returns:
        matplotlib Figure object.
    """
    import matplotlib.pyplot as plt
    from nilearn.datasets import fetch_surf_fsaverage
    from nilearn.plotting import plot_surf_stat_map

    # Average if multiple timesteps
    if vertex_data.ndim == 2:
        vertex_data = vertex_data.mean(axis=0)

    fsaverage = fetch_surf_fsaverage("fsaverage5")

    hemis = []
    if hemi in ("left", "both"):
        hemis.append(("left", vertex_data[:N_VERTICES_PER_HEMI]))
    if hemi in ("right", "both"):
        hemis.append(("right", vertex_data[N_VERTICES_PER_HEMI:]))

    fig, axes = plt.subplots(
        1,
        len(hemis),
        figsize=(7 * len(hemis), 5),
        subplot_kw={"projection": "3d"},
    )
    if len(hemis) == 1:
        axes = [axes]

    for ax, (h, data) in zip(axes, hemis):
        mesh = fsaverage[f"pial_{h}"]
        bg_map = fsaverage[f"sulc_{h}"]
        plot_surf_stat_map(
            mesh,
            stat_map=data,
            bg_map=bg_map,
            hemi=h,
            view=view,
            colorbar=True,
            cmap=colormap,
            title=f"{title} ({h})",
            axes=ax,
        )

    fig.suptitle(title, fontsize=14, y=1.02)
    plt.tight_layout()

    if output_path:
        fig.savefig(output_path, dpi=FIGURE_DPI, bbox_inches="tight")
        logger.info("Brain surface saved to %s", output_path)

    return fig


def plot_brain_comparison(
    preds: np.ndarray,
    peak_timestep: int,
    low_timestep: int,
    output_path: str | Path | None = None,
):
    """Side-by-side brain surfaces at peak vs. low engagement.

    Args:
        preds: Full TRIBE predictions (n_timesteps, 20484).
        peak_timestep: Index of highest engagement timestep.
        low_timestep: Index of lowest engagement timestep.
        output_path: If provided, save the figure.

    Returns:
        matplotlib Figure object.
    """
    import matplotlib.pyplot as plt
    from nilearn.datasets import fetch_surf_fsaverage
    from nilearn.plotting import plot_surf_stat_map

    fsaverage = fetch_surf_fsaverage("fsaverage5")

    fig, axes = plt.subplots(1, 2, figsize=(14, 5), subplot_kw={"projection": "3d"})

    for ax, (t, label) in zip(axes, [
        (peak_timestep, "Peak Engagement"),
        (low_timestep, "Lowest Engagement"),
    ]):
        data = preds[t, :N_VERTICES_PER_HEMI]
        plot_surf_stat_map(
            fsaverage["pial_left"],
            stat_map=data,
            bg_map=fsaverage["sulc_left"],
            hemi="left",
            view="lateral",
            colorbar=True,
            cmap=BRAIN_COLORMAP,
            title=label,
            axes=ax,
        )

    fig.suptitle("Predicted Cortical Response: Best vs. Weakest Section", fontsize=14)
    plt.tight_layout()

    if output_path:
        fig.savefig(output_path, dpi=FIGURE_DPI, bbox_inches="tight")

    return fig
