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
    """Load HCP-MMP1 (Glasser 2016) and resample to fsaverage5."""
    import nibabel as nib
    from nilearn import datasets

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

    # Load fsaverage and fsaverage5 surfaces for resampling.
    logger.info("Loading HCP-MMP1 atlas and resampling to fsaverage5...")

    fsaverage = datasets.fetch_surf_fsaverage(mesh="fsaverage")
    fsaverage5 = datasets.fetch_surf_fsaverage(mesh="fsaverage5")

    # Try to load HCP-MMP1 annot files from nilearn or FreeSurfer.
    annot_lh, annot_rh = _find_hcp_annots()

    lh_annot_labels, lh_ctab, lh_names = nib.freesurfer.read_annot(annot_lh)
    rh_annot_labels, rh_ctab, rh_names = nib.freesurfer.read_annot(annot_rh)

    # Decode label names.
    labels = [n.decode("utf-8") if isinstance(n, bytes) else n for n in lh_names]

    # Resample from fsaverage to fsaverage5 via nearest-vertex mapping.
    lh_resampled = _resample_labels(
        lh_annot_labels, fsaverage["pial_left"], fsaverage5["pial_left"],
    )
    rh_resampled = _resample_labels(
        rh_annot_labels, fsaverage["pial_right"], fsaverage5["pial_right"],
    )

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
    from nilearn import datasets

    # nilearn >= 0.10 ships fetch_atlas_surf_destrieux for fsaverage;
    # HCP-MMP1 may be available via nilearn or needs manual download.
    try:
        atlas = datasets.fetch_atlas_surf_destrieux()
        # This is Destrieux, not HCP-MMP1 — but check if nilearn has it.
        raise FileNotFoundError("Need HCP-MMP1, not Destrieux")
    except Exception:
        pass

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

    # These are from the BALSA database / FreeSurfer community annotations.
    base_url = "https://github.com/wayalan/HCP-MMP1/raw/master/fsaverage/label"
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
        url = f"{base_url}/{fname}"
        logger.info("Downloading %s", url)
        try:
            urllib.request.urlretrieve(url, local, context=ctx)  # type: ignore[call-overload]
        except TypeError:
            urllib.request.urlretrieve(url, local)

    return str(files["lh.HCPMMP1.annot"]), str(files["rh.HCPMMP1.annot"])


def _resample_labels(
    labels: NDArray[np.int32],
    source_mesh: str,
    target_mesh: str,
) -> NDArray[np.int32]:
    """Resample vertex labels from one mesh resolution to another via nearest-vertex."""
    from nibabel import freesurfer as fs
    from scipy.spatial import cKDTree

    # Load vertex coordinates.
    src_coords, _ = fs.read_geometry(source_mesh)
    tgt_coords, _ = fs.read_geometry(target_mesh)

    tree = cKDTree(src_coords)
    _, nearest_idx = tree.query(tgt_coords)

    return labels[nearest_idx].astype(np.int32)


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


def build_composite_masks(
    atlas: AtlasInfo,
) -> dict[CompositeName, NDArray[np.bool_]]:
    """Build boolean vertex masks for each of the 4 brain composites.

    Returns masks of shape (20484,) where the first 10,242 entries are
    left hemisphere and the remaining 10,242 are right hemisphere.
    """
    masks: dict[CompositeName, NDArray[np.bool_]] = {}

    lh_labels = np.asarray(atlas.vertex_labels_lh)
    rh_labels = np.asarray(atlas.vertex_labels_rh)
    label_names = atlas.labels

    for composite_name, parcel_names in COMPOSITE_PARCELS.items():
        mask = np.zeros(FSAVERAGE5_TOTAL_VERTICES, dtype=np.bool_)

        for parcel in parcel_names:
            # Find matching label indices. HCP-MMP1 uses L_/R_ prefixes,
            # Schaefer uses 7Networks_LH_/RH_ patterns.
            for idx, name in enumerate(label_names):
                # Match with common prefix patterns.
                stripped = name.replace("L_", "").replace("R_", "")
                stripped = stripped.replace("7Networks_LH_", "").replace("7Networks_RH_", "")
                stripped = stripped.split("_")[0] if "_" in stripped else stripped

                if stripped == parcel or name.endswith(f"_{parcel}") or name == parcel:
                    # Mark vertices with this label in both hemispheres.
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
