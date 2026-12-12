"""HCP-MMP1 loading: fsaverage -> fsaverage5 is the first 10,242 vertices, hemispheres must share parcel order.

nibabel is faked so this runs without the neuro stack (the real download is checked on Modal).
"""
import sys
import types

import numpy as np
import pytest

import human.analysis.atlas as A
from human.config import FSAVERAGE5_VERTICES_PER_HEMI as N5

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
