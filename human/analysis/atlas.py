"""HCP-MMP1 atlas loading with Schaefer fallback.

Loads parcellation labels for fsaverage5 (10,242 vertices per hemisphere)
and builds boolean masks for the 4 brain composites (attention, engagement,
reward, decision).

Primary atlas: HCP-MMP1 (Glasser 2016, 360 parcels).
Fallback: Schaefer 2018 (400 parcels, 7-network, native fsaverage5 via nilearn).
"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from human.config import (
    ATLAS_CACHE_DIR,
    ATLAS_PREFER,
    COMPOSITE_PARCELS,
    COMPOSITE_SUB_PARCELS,
    FSAVERAGE5_TOTAL_VERTICES,
    FSAVERAGE5_VERTICES_PER_HEMI,
    AtlasInfo,
    AtlasName,
    CompositeName,
)

logger = logging.getLogger(__name__)


def load_atlas(prefer: AtlasName = ATLAS_PREFER) -> AtlasInfo:
    """Load a cortical parcellation atlas resampled to fsaverage5.

    Tries HCP-MMP1 first (requires FreeSurfer annot files). Falls back to
    Schaefer 400×7 from nilearn (zero friction, native fsaverage5).
    """
    if prefer == "hcp_mmp1":
        try:
            return _load_hcp_mmp1()
        except Exception as e:
            logger.warning("HCP-MMP1 loading failed (%s), falling back to Schaefer.", e)

    return _load_schaefer()


def _load_hcp_mmp1() -> AtlasInfo:
    """Load HCP-MMP1 (Glasser 2016) on fsaverage5."""
    import nibabel as nib

    cache = ATLAS_CACHE_DIR / "hcp_mmp1_fsaverage5"
    lh_cache = cache / "lh.annot.npy"
    rh_cache = cache / "rh.annot.npy"
    labels_cache = cache / "labels.txt"

    if lh_cache.exists() and rh_cache.exists() and labels_cache.exists():
        logger.info("Loading cached HCP-MMP1 fsaverage5 atlas.")
        lh_labels = np.load(lh_cache)
        rh_labels = np.load(rh_cache)
        labels = labels_cache.read_text().strip().split("\n")
        return AtlasInfo(
            name="hcp_mmp1",
            n_parcels=len(labels),
            labels=labels,
            vertex_labels_lh=lh_labels,
            vertex_labels_rh=rh_labels,
        )

    logger.info("Loading HCP-MMP1 atlas (fsaverage annots) and taking the fsaverage5 vertices...")
    annot_lh, annot_rh = _find_hcp_annots()

    lh_annot_labels, _lh_ctab, lh_names = nib.freesurfer.read_annot(annot_lh)
    rh_annot_labels, _rh_ctab, rh_names = nib.freesurfer.read_annot(annot_rh)

    # build_composite_masks matches label indices against the lh name list for both hemispheres,
    # so the two hemispheres must list their parcels in the same order (L_X_ROI at i <-> R_X_ROI at i).
    labels = [n.decode("utf-8") if isinstance(n, bytes) else n for n in lh_names]
    rh_labels_names = [n.decode("utf-8") if isinstance(n, bytes) else n for n in rh_names]
    if [n.replace("L_", "", 1) for n in labels] != [n.replace("R_", "", 1) for n in rh_labels_names]:
        raise ValueError("HCP-MMP1 lh/rh annots list parcels in different orders")

    lh_resampled = fsaverage_to_fsaverage5(lh_annot_labels)
    rh_resampled = fsaverage_to_fsaverage5(rh_annot_labels)

    # Cache.
    cache.mkdir(parents=True, exist_ok=True)
    np.save(lh_cache, lh_resampled)
    np.save(rh_cache, rh_resampled)
    labels_cache.write_text("\n".join(labels))

    logger.info("HCP-MMP1 loaded: %d parcels, resampled to fsaverage5.", len(labels))

    return AtlasInfo(
        name="hcp_mmp1",
        n_parcels=len(labels),
        labels=labels,
        vertex_labels_lh=lh_resampled,
        vertex_labels_rh=rh_resampled,
    )


def _find_hcp_annots() -> tuple[str, str]:
    """Locate HCP-MMP1 .annot files."""
    # Check common FreeSurfer paths.
    import os
    fs_home = os.environ.get("FREESURFER_HOME", "")
    for base in [
        Path(fs_home) / "subjects" / "fsaverage" / "label",
        Path.home() / "freesurfer" / "subjects" / "fsaverage" / "label",
        ATLAS_CACHE_DIR / "hcp_mmp1",
    ]:
        lh = base / "lh.HCPMMP1.annot"
        rh = base / "rh.HCPMMP1.annot"
        if lh.exists() and rh.exists():
            return str(lh), str(rh)

    # Download from a known source.
    return _download_hcp_annots()


def _download_hcp_annots() -> tuple[str, str]:
    """Download HCP-MMP1 annot files for fsaverage."""
    import ssl
    import urllib.request

    cache = ATLAS_CACHE_DIR / "hcp_mmp1"
    cache.mkdir(parents=True, exist_ok=True)

    # Mills 2016 HCP-MMP1 annots on fsaverage (figshare 3498446), the files MNE's
    # fetch_hcp_mmp_parcellation downloads. The old github.com/wayalan URL returns 404.
    urls = {
        "lh.HCPMMP1.annot": "https://s3-eu-west-1.amazonaws.com/pfigshare-u-files/5528816/lh.HCPMMP1.annot",
        "rh.HCPMMP1.annot": "https://s3-eu-west-1.amazonaws.com/pfigshare-u-files/5528819/rh.HCPMMP1.annot",
    }
    files = {
        "lh.HCPMMP1.annot": cache / "lh.HCPMMP1.annot",
        "rh.HCPMMP1.annot": cache / "rh.HCPMMP1.annot",
    }

    try:
        import certifi
        ctx = ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        ctx = None

    for fname, local in files.items():
        if local.exists():
            continue
        url = urls[fname]
        logger.info("Downloading %s", url)
        try:
            urllib.request.urlretrieve(url, local, context=ctx)  # type: ignore[call-overload]
        except TypeError:
            urllib.request.urlretrieve(url, local)

    return str(files["lh.HCPMMP1.annot"]), str(files["rh.HCPMMP1.annot"])


def fsaverage_to_fsaverage5(labels: NDArray[np.int32]) -> NDArray[np.int32]:
    """fsaverage vertex labels -> fsaverage5. FreeSurfer's fsaverage meshes are nested icosahedral
    subdivisions: fsaverage5's 10,242 vertices per hemisphere are the first 10,242 vertices of fsaverage
    (same sphere coordinates), so taking that prefix is the exact mapping, no nearest-neighbour needed."""
    labels = np.asarray(labels)
    if labels.shape[0] < FSAVERAGE5_VERTICES_PER_HEMI:
        raise ValueError(f"expected fsaverage labels (163,842 per hemisphere), got {labels.shape[0]}")
    return labels[:FSAVERAGE5_VERTICES_PER_HEMI].astype(np.int32)


def _load_schaefer() -> AtlasInfo:
    """Load Schaefer 2018 400-parcel, 7-network atlas (native fsaverage5)."""
    from nilearn import datasets

    logger.info("Loading Schaefer 400×7 atlas (native fsaverage5).")

    atlas = datasets.fetch_atlas_schaefer_2018(
        n_rois=400, yeo_networks=7, resolution_mm=1,
    )

    # Schaefer provides volume labels; for surface, use nilearn's surface atlas.
    try:
        from nilearn.datasets import fetch_atlas_surf_destrieux

        # Actually, nilearn has surface Schaefer via fetch_atlas_schaefer_2018
        # but it returns volumetric. We need surface labels.
        # Use the parcellation maps directly on fsaverage5.
        surf_atlas = datasets.fetch_atlas_schaefer_2018(
            n_rois=400, yeo_networks=7, resolution_mm=1,
        )
        labels = [l.decode() if isinstance(l, bytes) else l for l in surf_atlas["labels"]]
    except Exception:
        labels = [f"parcel_{i}" for i in range(400)]

    # For surface-based Schaefer, we construct from the volumetric atlas
    # projected onto fsaverage5. This is an approximation.
    lh_labels = np.zeros(FSAVERAGE5_VERTICES_PER_HEMI, dtype=np.int32)
    rh_labels = np.zeros(FSAVERAGE5_VERTICES_PER_HEMI, dtype=np.int32)

    # Try nilearn's surface-native loading.
    try:
        from nilearn import surface

        fsaverage5 = datasets.fetch_surf_fsaverage(mesh="fsaverage5")
        vol_img = atlas["maps"]

        lh_proj = surface.vol_to_surf(vol_img, fsaverage5["pial_left"])
        rh_proj = surface.vol_to_surf(vol_img, fsaverage5["pial_right"])

        lh_labels = np.round(lh_proj).astype(np.int32).flatten()
        rh_labels = np.round(rh_proj).astype(np.int32).flatten()
    except Exception as e:
        logger.warning("Surface projection failed (%s), using empty labels.", e)

    return AtlasInfo(
        name="schaefer_400",
        n_parcels=len(labels),
        labels=labels,
        vertex_labels_lh=lh_labels,
        vertex_labels_rh=rh_labels,
    )


def _match_parcel_name(atlas_label: str, target_parcel: str) -> bool:
    """Check whether an atlas label name matches a target parcel name.

    Handles HCP-MMP1 naming (L_FEF_ROI, R_p9-46v_ROI) and Schaefer
    (7Networks_LH_Vis_...) patterns.
    """
    # Strip hemisphere prefixes.
    stripped = atlas_label.replace("L_", "", 1).replace("R_", "", 1)
    stripped = stripped.replace("7Networks_LH_", "").replace("7Networks_RH_", "")

    # Strip _ROI suffix (HCP-MMP1 convention).
    if stripped.endswith("_ROI"):
        stripped = stripped[:-4]

    # Direct match after stripping.
    if stripped == target_parcel:
        return True
    # Fallback: original name ends with _<parcel> or equals target.
    if atlas_label.endswith(f"_{target_parcel}") or atlas_label == target_parcel:
        return True
    # Legacy fallback: first segment before underscore.
    first_seg = stripped.split("_")[0] if "_" in stripped else stripped
    if first_seg == target_parcel:
        return True
    return False


def build_parcel_index(atlas: AtlasInfo) -> dict[str, NDArray[np.intp]]:
    """Map each HCP-MMP1 parcel name to its vertex indices in (20484,) space.

    Returns a dict where keys are the raw atlas label names (e.g. ``L_FEF_ROI``)
    and values are integer index arrays into the concatenated [lh | rh] vertex
    space.
    """
    lh_labels = np.asarray(atlas.vertex_labels_lh)
    rh_labels = np.asarray(atlas.vertex_labels_rh)
    label_names = atlas.labels
    index: dict[str, NDArray[np.intp]] = {}

    for idx, name in enumerate(label_names):
        lh_verts = np.where(lh_labels == idx)[0]
        rh_verts = np.where(rh_labels == idx)[0] + FSAVERAGE5_VERTICES_PER_HEMI
        combined = np.concatenate([lh_verts, rh_verts]).astype(np.intp)
        if len(combined) > 0:
            index[name] = combined

    return index


def build_composite_parcel_groups(
    atlas: AtlasInfo,
) -> dict[CompositeName, list[tuple[str, NDArray[np.intp]]]]:
    """Build per-parcel vertex index groups for two-stage composite extraction.

    Returns, for each composite, a list of ``(parcel_name, vertex_indices)``
    tuples.  This is the structure needed by the two-stage extraction in
    ``composites.extract_composites()``.
    """
    lh_labels = np.asarray(atlas.vertex_labels_lh)
    rh_labels = np.asarray(atlas.vertex_labels_rh)
    label_names = atlas.labels
    groups: dict[CompositeName, list[tuple[str, NDArray[np.intp]]]] = {}

    for composite_name, parcel_names in COMPOSITE_PARCELS.items():
        parcel_list: list[tuple[str, NDArray[np.intp]]] = []

        for parcel in parcel_names:
            combined_verts: list[NDArray] = []
            for idx, name in enumerate(label_names):
                if _match_parcel_name(name, parcel):
                    lh_verts = np.where(lh_labels == idx)[0]
                    rh_verts = np.where(rh_labels == idx)[0] + FSAVERAGE5_VERTICES_PER_HEMI
                    combined_verts.append(np.concatenate([lh_verts, rh_verts]))

            if combined_verts:
                indices = np.concatenate(combined_verts).astype(np.intp)
                parcel_list.append((parcel, indices))

        groups[composite_name] = parcel_list
        n_verts = sum(len(t[1]) for t in parcel_list)
        logger.info(
            "Composite '%s': %d parcels matched, %d total vertices",
            composite_name, len(parcel_list), n_verts,
        )

    return groups


def build_sub_composite_parcel_groups(
    atlas: AtlasInfo,
) -> dict[CompositeName, dict[str, list[tuple[str, NDArray[np.intp]]]]]:
    """Build per-sub-composite parcel groups for sub-score extraction.

    Returns nested dict: composite -> sub_composite -> [(parcel, indices), ...].
    """
    lh_labels = np.asarray(atlas.vertex_labels_lh)
    rh_labels = np.asarray(atlas.vertex_labels_rh)
    label_names = atlas.labels

    result: dict[CompositeName, dict[str, list[tuple[str, NDArray[np.intp]]]]] = {}

    for composite_name, sub_dict in COMPOSITE_SUB_PARCELS.items():
        sub_groups: dict[str, list[tuple[str, NDArray[np.intp]]]] = {}

        for sub_name, parcel_names in sub_dict.items():
            parcel_list: list[tuple[str, NDArray[np.intp]]] = []
            for parcel in parcel_names:
                combined_verts: list[NDArray] = []
                for idx, name in enumerate(label_names):
                    if _match_parcel_name(name, parcel):
                        lh_verts = np.where(lh_labels == idx)[0]
                        rh_verts = np.where(rh_labels == idx)[0] + FSAVERAGE5_VERTICES_PER_HEMI
                        combined_verts.append(np.concatenate([lh_verts, rh_verts]))
                if combined_verts:
                    indices = np.concatenate(combined_verts).astype(np.intp)
                    parcel_list.append((parcel, indices))
            sub_groups[sub_name] = parcel_list

        result[composite_name] = sub_groups

    return result


def build_composite_masks(
    atlas: AtlasInfo,
) -> dict[CompositeName, NDArray[np.bool_]]:
    """Build boolean vertex masks for each of the 4 brain composites.

    Returns masks of shape (20484,) where the first 10,242 entries are
    left hemisphere and the remaining 10,242 are right hemisphere.

    Kept for backward compatibility (used by visualization code).
    """
    masks: dict[CompositeName, NDArray[np.bool_]] = {}

    lh_labels = np.asarray(atlas.vertex_labels_lh)
    rh_labels = np.asarray(atlas.vertex_labels_rh)
    label_names = atlas.labels

    for composite_name, parcel_names in COMPOSITE_PARCELS.items():
        mask = np.zeros(FSAVERAGE5_TOTAL_VERTICES, dtype=np.bool_)

        for parcel in parcel_names:
            for idx, name in enumerate(label_names):
                if _match_parcel_name(name, parcel):
                    lh_match = lh_labels == idx
                    rh_match = rh_labels == idx
                    mask[:FSAVERAGE5_VERTICES_PER_HEMI] |= lh_match
                    mask[FSAVERAGE5_VERTICES_PER_HEMI:] |= rh_match

        n_vertices = int(mask.sum())
        logger.info(
            "Composite '%s': %d vertices (%d parcels matched)",
            composite_name, n_vertices, len(parcel_names),
        )
        masks[composite_name] = mask

    return masks
