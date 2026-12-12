"""Region-of-interest definitions on the fsaverage5 cortical surface."""

from __future__ import annotations

import logging
from functools import lru_cache

import numpy as np

from ..config import N_VERTICES, N_VERTICES_PER_HEMI

logger = logging.getLogger(__name__)

# Destrieux atlas label indices grouped by functional category.
# These map to labels in nilearn's fetch_atlas_surf_destrieux().
# Left hemisphere labels; right hemisphere has the same indices.
_ROI_LABEL_GROUPS = {
    "visual": [
        # Occipital regions: cuneus, lingual, calcarine, lateral occipital
        1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14,  # G&S_occipital variants
        19, 20,  # G_cuneus, G_occipital
        43, 44, 45,  # S_calcarine, S_occipital
    ],
    "language": [
        # Temporal and frontal language regions
        33, 34, 35, 36, 37,  # G_temporal variants
        23, 24,  # G_front_inf (Broca's area)
        60, 61,  # S_temporal variants
    ],
    "attention": [
        # Parietal attention regions
        25, 26, 27, 28,  # G_parietal variants
        50, 51,  # S_intraparietal
    ],
}


@lru_cache(maxsize=1)
def _load_destrieux_labels() -> tuple[np.ndarray, np.ndarray]:
    """Load Destrieux atlas labels for both hemispheres.

    Returns:
        (labels_left, labels_right) each of shape (N_VERTICES_PER_HEMI,)
    """
    from nilearn.datasets import fetch_atlas_surf_destrieux

    atlas = fetch_atlas_surf_destrieux()
    labels_left = atlas["map_left"]
    labels_right = atlas["map_right"]
    return np.asarray(labels_left), np.asarray(labels_right)


def get_roi_mask(roi_name: str) -> np.ndarray:
    """Get a boolean mask for a named ROI over the full cortical surface.

    Args:
        roi_name: One of "visual", "language", "attention", or "all".

    Returns:
        Boolean array of shape (N_VERTICES,) — True for vertices in the ROI.
    """
    if roi_name == "all":
        return np.ones(N_VERTICES, dtype=bool)

    if roi_name not in _ROI_LABEL_GROUPS:
        raise ValueError(
            f"Unknown ROI: {roi_name}. Choose from: {list(_ROI_LABEL_GROUPS.keys()) + ['all']}"
        )

    label_indices = set(_ROI_LABEL_GROUPS[roi_name])
    labels_left, labels_right = _load_destrieux_labels()

    mask_left = np.isin(labels_left, list(label_indices))
    mask_right = np.isin(labels_right, list(label_indices))

    return np.concatenate([mask_left, mask_right])


def roi_timecourse(preds: np.ndarray, roi_name: str) -> np.ndarray:
    """Extract mean activation timecourse for an ROI.

    Args:
        preds: TRIBE predictions of shape (n_timesteps, N_VERTICES).
        roi_name: ROI name (see get_roi_mask).

    Returns:
        Array of shape (n_timesteps,) — mean activation in the ROI per timestep.
    """
    mask = get_roi_mask(roi_name)
    if not mask.any():
        logger.warning("ROI '%s' has no vertices — returning zeros.", roi_name)
        return np.zeros(preds.shape[0])
    return preds[:, mask].mean(axis=1)
