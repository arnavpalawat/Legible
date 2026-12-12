"""Cortical surface rendering of brain composites.

Uses nilearn's plot_surf_stat_map to render per-composite brain maps on the
fsaverage5 mesh. Highlighted active parcels, rest greyed out.
"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from human.config import (
    FSAVERAGE5_TOTAL_VERTICES,
    FSAVERAGE5_VERTICES_PER_HEMI,
    CompositeName,
    TribePrediction,
)

logger = logging.getLogger(__name__)

# Colour per composite for surface renders.
_COMPOSITE_CMAPS: dict[CompositeName, str] = {
    "attention": "YlOrRd",
    "engagement": "PuBuGn",
    "reward": "YlGn",
    "decision": "BuPu",
}


def render_brain_composites(
    vertices_at_t: NDArray[np.float32],
    masks: dict[CompositeName, NDArray[np.bool_]],
    output_dir: Path,
    views: list[str] | None = None,
) -> list[Path]:
    """Render cortical surface maps for each composite at a single timepoint.

    Parameters
    ----------
    vertices_at_t:
        (20484,) float32 — TRIBE prediction at one timepoint.
    masks:
        Composite → boolean vertex mask from atlas.build_composite_masks().
    output_dir:
        Where to save PNGs.
    views:
        Surface views to render. Default: ["lateral", "medial"].

    Returns
    -------
    List of saved PNG paths.
    """
    from nilearn import datasets, plotting

    if views is None:
        views = ["lateral", "medial"]

    output_dir.mkdir(parents=True, exist_ok=True)
    fsaverage5 = datasets.fetch_surf_fsaverage(mesh="fsaverage5")

    saved: list[Path] = []

    for name, mask in masks.items():
        # Isolate this composite's vertices; zero out everything else.
        data = np.zeros(FSAVERAGE5_TOTAL_VERTICES, dtype=np.float32)
        data[mask] = vertices_at_t[mask]

        lh_data = data[:FSAVERAGE5_VERTICES_PER_HEMI]
        rh_data = data[FSAVERAGE5_VERTICES_PER_HEMI:]

        cmap = _COMPOSITE_CMAPS.get(name, "coolwarm")

        for hemi, surf_mesh, hemi_data in [
            ("lh", fsaverage5["inflated_left"], lh_data),
            ("rh", fsaverage5["inflated_right"], rh_data),
        ]:
            for view in views:
                out_path = output_dir / f"{name}_{hemi}_{view}.png"
                try:
                    fig = plotting.plot_surf_stat_map(
                        surf_mesh,
                        stat_map=hemi_data,
                        hemi=hemi.replace("lh", "left").replace("rh", "right"),
                        view=view,
                        colorbar=True,
                        cmap=cmap,
                        bg_map=fsaverage5[f"sulc_{hemi.replace('lh', 'left').replace('rh', 'right')}"],
                        threshold=0.01,
                        title=f"{name.title()} ({hemi.upper()}, {view})",
                    )
                    fig.savefig(str(out_path), dpi=150, bbox_inches="tight")
                    plotting.show()  # close the figure
                    saved.append(out_path)
                except Exception as e:
                    logger.warning("Failed to render %s %s %s: %s", name, hemi, view, e)

    logger.info("Rendered %d brain surface images to %s.", len(saved), output_dir)
    return saved


def render_composite_summary(
    preds: TribePrediction,
    masks: dict[CompositeName, NDArray[np.bool_]],
    output_dir: Path,
    timepoints: list[int] | None = None,
) -> list[Path]:
    """Render brain surfaces at selected timepoints.

    If timepoints is None, renders at t=0, t=T//4, t=T//2, t=3T//4.
    """
    vertices = np.asarray(preds.vertices, dtype=np.float32)
    T = vertices.shape[0]

    if timepoints is None:
        timepoints = [0, T // 4, T // 2, 3 * T // 4]
    timepoints = [t for t in timepoints if 0 <= t < T]

    all_saved: list[Path] = []
    for t in timepoints:
        t_dir = output_dir / f"t{t:04d}"
        saved = render_brain_composites(vertices[t], masks, t_dir)
        all_saved.extend(saved)

    return all_saved
