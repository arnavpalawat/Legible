from __future__ import annotations

import pytest

from adtest import stats
from adtest.common import derive_bands, find_band
from adtest.tests.helpers import make_scan


def test_spearman_basic_and_ties():
    assert stats.spearman([1, 2, 3, 4], [10, 20, 30, 40]) == pytest.approx(1.0)
    assert stats.spearman([1, 2, 3, 4], [4, 3, 2, 1]) == pytest.approx(-1.0)
    assert stats.ranks([5, 1, 5, 2]) == [3.5, 1.0, 3.5, 2.0]
    assert stats.spearman([1, 2, 3], [0, 0, 0]) is None  # constant: undefined, not 0
    assert stats.spearman([1, 2], [1, 2]) is None        # two points say nothing


def test_fisher_exact_matches_reference_values():
    # R: fisher.test(matrix(c(1,11,9,3),2))$p.value = 0.002759
    assert stats.fisher_exact(1, 9, 11, 3) == pytest.approx(0.002759, abs=2e-6)
    assert stats.fisher_exact(3, 1, 1, 3) == pytest.approx(0.4857, abs=1e-4)
    assert stats.fisher_exact(0, 10, 0, 10) == pytest.approx(1.0)


def test_wilson_and_newcombe():
    lo, hi = stats.wilson_ci(5, 10)
    assert lo == pytest.approx(0.2366, abs=1e-3) and hi == pytest.approx(0.7634, abs=1e-3)
    assert stats.wilson_ci(0, 0) is None
    lo, hi = stats.newcombe_diff_ci(10, 100, 30, 100)
    assert 0 < lo < 0.2 < hi < 0.32
    lo, hi = stats.newcombe_diff_ci(1, 3, 2, 3)  # tiny n: a wide interval spanning 0
    assert lo < 0 < hi


def test_sample_size():
    assert 85 <= stats.n_per_arm_two_props(0.5, 0.7) <= 95


def test_bootstrap_ci_contains_mean_and_is_deterministic():
    xs = [0.1, 0.4, 0.5, 0.2, 0.3, 0.6, 0.35]
    a = stats.bootstrap_ci(xs, stats.mean, n_boot=1000, seed=1)
    b = stats.bootstrap_ci(xs, stats.mean, n_boot=1000, seed=1)
    assert a == b and a[0] < stats.mean(xs) < a[1]
    assert stats.bootstrap_ci([1.0], stats.mean) is None


def test_bands_drop_wrappers_cards_and_nested():
    bands = derive_bands(make_scan("a"))
    assert [b["section_idx"] for b in bands] == [1, 2, 3, 4]
    assert all(bands[i]["bottom"] <= bands[i + 1]["top"] for i in range(len(bands) - 1))
    assert find_band(bands, "packs")["section_idx"] == 3
    with pytest.raises(KeyError):
        find_band(bands, "nope")


def test_bands_on_a_page_like_designforge():
    # wrapper + hero (with a nested headline) + pricing with 4 cards + footer
    secs = [(0, 0, 65, 1280, 514), (1, 0, 65, 1280, 1541), (2, 256, 161, 768, 338), (3, 0, 579, 1280, 703),
            (4, 64, 777, 270, 423), (5, 358, 777, 270, 423), (6, 652, 777, 270, 423), (7, 946, 777, 270, 423),
            (8, 0, 1282, 1280, 324)]
    scan = {"capture": {"sections": [{"idx": i, "name": f"s{i}", "bbox": {"x": x, "y": y, "w": w, "h": h}}
                                     for i, x, y, w, h in secs]}}
    assert [b["section_idx"] for b in derive_bands(scan)] == [0, 3, 8]
