"""HCP-MMP1 loading: fsaverage -> fsaverage5 is the first 10,242 vertices, hemispheres must share parcel order.

nibabel is faked so this runs without the neuro stack (the real download is checked on Modal).
"""
import sys
import types

import numpy as np
import pytest

import human.analysis.atlas as A
from human.config import (
    COMPOSITE_SUB_PARCELS,
    FSAVERAGE5_TOTAL_VERTICES,
    FSAVERAGE5_VERTICES_PER_HEMI as N5,
    AtlasInfo,
)

FSAVERAGE = 163_842


def _fake_nibabel(monkeypatch, annots):
    fs = types.SimpleNamespace(read_annot=lambda path: annots[path])
    nib = types.ModuleType("nibabel")
    nib.freesurfer = fs
    monkeypatch.setitem(sys.modules, "nibabel", nib)


def _annot(prefix, n_parcels=3):
    labels = np.arange(FSAVERAGE) % n_parcels
    names = [b"???"] + [f"{prefix}_V{i}_ROI".encode() for i in range(1, n_parcels)]
    return labels.astype(np.int32), None, names


def _make_synthetic_atlas(n_parcels: int = 10) -> AtlasInfo:
    """Create a synthetic atlas for testing parcel index and group builders.

    Labels cycle through [0, n_parcels) across both hemispheres.
    Label names follow HCP-MMP1 convention: L_<name>_ROI.
    """
    lh = (np.arange(N5) % n_parcels).astype(np.int32)
    rh = (np.arange(N5) % n_parcels).astype(np.int32)
    names = [f"L_parcel{i}_ROI" for i in range(n_parcels)]
    return AtlasInfo(
        name="hcp_mmp1",
        n_parcels=n_parcels,
        labels=names,
        vertex_labels_lh=lh,
        vertex_labels_rh=rh,
    )


# ---------------------------------------------------------------------------
# Original tests
# ---------------------------------------------------------------------------


def test_fsaverage_to_fsaverage5_takes_the_prefix():
    labels = np.arange(FSAVERAGE, dtype=np.int32)
    out = A.fsaverage_to_fsaverage5(labels)
    assert out.shape == (N5,) and out[-1] == N5 - 1


def test_fsaverage_to_fsaverage5_rejects_short_input():
    with pytest.raises(ValueError):
        A.fsaverage_to_fsaverage5(np.zeros(100, dtype=np.int32))


def test_load_hcp_mmp1_builds_and_caches(tmp_path, monkeypatch):
    _fake_nibabel(monkeypatch, {"lh": _annot("L"), "rh": _annot("R")})
    monkeypatch.setattr(A, "ATLAS_CACHE_DIR", tmp_path)
    monkeypatch.setattr(A, "_find_hcp_annots", lambda: ("lh", "rh"))
    at = A._load_hcp_mmp1()
    assert at.name == "hcp_mmp1" and len(at.vertex_labels_lh) == N5 == len(at.vertex_labels_rh)
    assert (tmp_path / "hcp_mmp1_fsaverage5" / "lh.annot.npy").exists()
    again = A._load_hcp_mmp1()  # served from the cache
    assert np.array_equal(again.vertex_labels_rh, at.vertex_labels_rh)


def test_load_hcp_mmp1_rejects_mismatched_hemispheres(tmp_path, monkeypatch):
    lh = _annot("L")
    rh_labels, _, rh_names = _annot("R")
    _fake_nibabel(monkeypatch, {"lh": lh, "rh": (rh_labels, None, list(reversed(rh_names)))})
    monkeypatch.setattr(A, "ATLAS_CACHE_DIR", tmp_path)
    monkeypatch.setattr(A, "_find_hcp_annots", lambda: ("lh", "rh"))
    with pytest.raises(ValueError):
        A._load_hcp_mmp1()


# ---------------------------------------------------------------------------
# Tests for build_parcel_index
# ---------------------------------------------------------------------------


class TestBuildParcelIndex:
    """Verify build_parcel_index returns correct vertex mappings."""

    def test_every_atlas_label_gets_entry(self):
        atlas = _make_synthetic_atlas(n_parcels=5)
        index = A.build_parcel_index(atlas)
        # Every label that has vertices should be present.
        for name in atlas.labels:
            assert name in index, f"Missing parcel {name}"

    def test_vertex_indices_within_bounds(self):
        atlas = _make_synthetic_atlas(n_parcels=5)
        index = A.build_parcel_index(atlas)
        for name, indices in index.items():
            assert indices.min() >= 0, f"Negative index in {name}"
            assert indices.max() < FSAVERAGE5_TOTAL_VERTICES, f"Index out of bounds in {name}"

    def test_no_vertex_in_two_parcels(self):
        atlas = _make_synthetic_atlas(n_parcels=5)
        index = A.build_parcel_index(atlas)
        all_verts = np.concatenate(list(index.values()))
        # Each vertex should appear exactly once (since labels are non-overlapping).
        unique, counts = np.unique(all_verts, return_counts=True)
        assert (counts == 1).all(), "Some vertices appear in multiple parcels"

    def test_total_vertices_match(self):
        atlas = _make_synthetic_atlas(n_parcels=5)
        index = A.build_parcel_index(atlas)
        total = sum(len(v) for v in index.values())
        assert total == FSAVERAGE5_TOTAL_VERTICES


# ---------------------------------------------------------------------------
# Tests for build_composite_parcel_groups
# ---------------------------------------------------------------------------


class TestBuildCompositeParcelGroups:
    """Verify composite parcel group construction."""

    def test_returns_all_four_composites(self):
        """With a synthetic atlas that has matching parcel names."""
        # Build atlas with names matching some composite parcels.
        from human.config import COMPOSITE_PARCELS
        parcel_names = []
        for parcels in COMPOSITE_PARCELS.values():
            parcel_names.extend(parcels[:2])  # Take first 2 from each composite.
        parcel_names = list(dict.fromkeys(parcel_names))  # dedupe, preserve order

        n = len(parcel_names)
        lh = (np.arange(N5) % n).astype(np.int32)
        rh = (np.arange(N5) % n).astype(np.int32)
        label_names = [f"L_{p}_ROI" for p in parcel_names]

        atlas = AtlasInfo(
            name="hcp_mmp1",
            n_parcels=n,
            labels=label_names,
            vertex_labels_lh=lh,
            vertex_labels_rh=rh,
        )
        groups = A.build_composite_parcel_groups(atlas)
        assert set(groups.keys()) == {"attention", "engagement", "reward", "decision"}
        for name, parcel_list in groups.items():
            assert len(parcel_list) > 0, f"No parcels matched for {name}"

    def test_parcel_names_in_sub_parcels(self):
        """Groups should contain parcels from COMPOSITE_SUB_PARCELS."""
        from human.config import COMPOSITE_PARCELS
        all_parcels = sorted(set(
            p for parcels in COMPOSITE_PARCELS.values() for p in parcels
        ))
        n = len(all_parcels)
        lh = (np.arange(N5) % n).astype(np.int32)
        rh = (np.arange(N5) % n).astype(np.int32)
        label_names = [f"L_{p}_ROI" for p in all_parcels]

        atlas = AtlasInfo(
            name="hcp_mmp1",
            n_parcels=n,
            labels=label_names,
            vertex_labels_lh=lh,
            vertex_labels_rh=rh,
        )
        groups = A.build_composite_parcel_groups(atlas)
        for comp_name, parcel_list in groups.items():
            group_names = {name for name, _ in parcel_list}
            expected = set(COMPOSITE_PARCELS[comp_name])
            assert group_names == expected, (
                f"{comp_name}: got {group_names}, expected {expected}"
            )


# ---------------------------------------------------------------------------
# Tests for _match_parcel_name
# ---------------------------------------------------------------------------


class TestMatchParcelName:
    """Verify HCP-MMP1 name matching handles tricky patterns."""

    def test_standard_roi(self):
        assert A._match_parcel_name("L_FEF_ROI", "FEF")

    def test_hyphenated(self):
        assert A._match_parcel_name("L_p9-46v_ROI", "p9-46v")

    def test_digit_prefix(self):
        assert A._match_parcel_name("L_9-46d_ROI", "9-46d")

    def test_lowercase_parcel(self):
        assert A._match_parcel_name("L_v23ab_ROI", "v23ab")

    def test_no_match(self):
        assert not A._match_parcel_name("L_FEF_ROI", "PEF")

    def test_direct_name(self):
        assert A._match_parcel_name("FEF", "FEF")
