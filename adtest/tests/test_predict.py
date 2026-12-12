from __future__ import annotations

import json

import pytest

from adtest import predict
from adtest.common import sha256_file
from adtest.tests.helpers import make_prereg


def test_predictions_content(tmp_path):
    pred, out, sha = make_prereg(tmp_path)
    assert sha256_file(out) == sha
    assert (out.with_suffix(".sha256")).read_text().startswith(sha)
    assert pred["created_at"] == "2026-12-12T21:00:00Z"
    pa = pred["predictions"]["per_variant"]["a"]
    assert [u["name"] for u in pa["units"]] == ["hero", "middle", "packs", "footer"]
    assert pa["ranking"]["gaze_7s"] == ["hero", "packs", "middle", "footer"]
    assert pa["ranking"]["position_baseline"] == ["hero", "middle", "packs", "footer"]
    assert set(pa["units"][0]["gaze_mean"]) == {"1s", "3s", "7s"}
    # synthetic brain data is never used for predictions
    assert pa["ranking"]["tribe"].startswith("not predicted")
    assert all(v.startswith("not predicted") for v in pred["predictions"]["a_vs_b"]["tribe_page_higher"].values())
    ab = pred["predictions"]["a_vs_b"]
    assert ab["hero_cta_seen"]["prediction"]["7s"] == {"a": False, "b": True}
    assert ab["packs_reach"]["direction"] == "b>a" and ab["packs_reach"]["min_n_per_arm"] > 50
    assert ab["add_to_cart"]["min_n_per_arm"] > 500  # honest: not powered
    assert set(pred["inputs"]["code_sha256"]) >= {"analyze.py", "stats.py", "predict.py"}
    assert pred["inputs"]["site_build_id"] == "0123456789abcdef"
    assert pred["plan"]["min_n"]["pooled_rank"] >= 30


def test_real_tribe_gives_section_ranking_but_not_page_comparison(tmp_path):
    pred, *_ = make_prereg(tmp_path, tribe_real=True)
    tr = pred["predictions"]["per_variant"]["a"]["ranking"]["tribe"]
    assert tr["attention"] == ["footer", "packs", "middle", "hero"]
    # z-scored within each page: no page-level comparison
    assert all("z-scored" in v for v in pred["predictions"]["a_vs_b"]["tribe_page_higher"].values())


def test_page_raw_means_enable_page_comparison(tmp_path):
    from adtest.tests.helpers import make_scan
    a, b = make_scan("a", True), make_scan("b", True)
    a["brain"]["page_raw_means"] = {"attention": 1.0, "engagement": 2.0}
    b["brain"]["page_raw_means"] = {"attention": 1.5, "engagement": 1.0}
    out = predict.tribe_page_comparison(a, b)
    assert out["attention"] == "b" and out["engagement"] == "a" and out["reward"].startswith("not predicted")


def test_unit_count_mismatch_fails_loudly(tmp_path):
    from adtest.tests.helpers import UNITS, make_scan
    with pytest.raises(ValueError, match="logged units"):
        predict.variant_predictions(make_scan("a"), UNITS[:3], "a")
    bad = [dict(u) for u in UNITS]
    bad[2]["scan_name"] = "pricing"
    with pytest.raises(ValueError, match="expected scan section"):
        predict.variant_predictions(make_scan("a"), bad, "a")


def test_cli_refuses_to_overwrite(tmp_path):
    _, out, _ = make_prereg(tmp_path)
    args = ["--scan-a", str(tmp_path / "scans/a/scan_result.json"), "--scan-b", str(tmp_path / "scans/b/scan_result.json"),
            "--spec", str(tmp_path / "spec.json"), "--site", str(tmp_path / "site"),
            "--prereg-doc", str(tmp_path / "PREREGISTRATION.md"), "--out", str(out)]
    before = out.read_bytes()
    assert predict.main(args) == 2
    assert out.read_bytes() == before
    assert predict.main(args + ["--force"]) == 0
    assert json.loads(out.read_text())["schema"] == 1


def test_table_md_renders_every_section_and_hypothesis(tmp_path):
    from adtest import predict
    from adtest.tests.helpers import make_prereg

    pred, *_ = make_prereg(tmp_path)
    md = predict.table_md(pred)
    for u in pred["units"]:
        assert f"| {u['name']} |" in md
    assert "P1 (primary) first-step rate" in md and "E2 packs" in md and "TRIBE, which page is stronger" in md
