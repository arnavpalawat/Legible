from __future__ import annotations

import copy

from loop import human_guard as H

EDITS = [{"find": "For small studios.", "replace": "For small studios. Includes 3 team seats."}]


TS = {"attention": [0.5, 0.6], "engagement": [0.4, 0.4], "reward": [0.1, 0.2], "decision": [0.3, 0.3],
      "timestamps": [0.0, 1.0]}


def scan(gaze="real_model", brain="real_model", key_mean=0.30, cta=0.50, brain_att=0.8, score=70.0,
         text="For small studios.", tribe_real=None, timeseries=None):
    return {
        "meta": {"data_quality": {"gaze": gaze, "brain": brain, "scroll": "real_model"},
                 "tribe_real": brain == "real_model" if tribe_real is None else tribe_real},
        "capture": {"elements": [
            {"tag": "p", "text": text, "section_idx": 1},
            {"tag": "a", "text": "Join", "href": "https://whop.com/checkout/plan_1", "section_idx": 2},
        ]},
        "gaze": {"sections": [
            {"section_idx": 1, "windows": {w: {"mean": key_mean, "cta_mean": 0.0} for w in ("1s", "3s", "7s")}},
            {"section_idx": 2, "windows": {w: {"mean": 0.2, "cta_mean": cta} for w in ("1s", "3s", "7s")}},
        ]},
        "brain": {"section_means": {"1": {"attention": brain_att}, "2": {"attention": brain_att}},
                  "timeseries": TS if timeseries is None else timeseries},
        "scores": {"per_section": [{"section_idx": 1, "gaze_score": score}, {"section_idx": 2, "gaze_score": 60}]},
    }


AFTER_TEXT = "For small studios. Includes 3 team seats."


def test_pass_when_attention_holds():
    r = H.check(scan(), scan(text=AFTER_TEXT, key_mean=0.31), EDITS)
    assert r["status"] == "pass", r
    assert r["sections"] == {"key": [1], "buy": [2]}


def test_violation_when_key_info_gaze_drops():
    r = H.check(scan(), scan(text=AFTER_TEXT, key_mean=0.20), EDITS)
    assert r["status"] == "violation" and "key information" in r["violations"][0]


def test_violation_when_buy_button_gaze_drops():
    r = H.check(scan(), scan(text=AFTER_TEXT, cta=0.30), EDITS)
    assert r["status"] == "violation" and any("buy button" in v for v in r["violations"])


def test_synthetic_brain_is_never_read():
    """A big drop in synthetic TRIBE attention changes nothing."""
    before, after = scan(brain="synthetic_calibrated"), scan(brain="synthetic_calibrated", text=AFTER_TEXT,
                                                             brain_att=0.1)
    r = H.check(before, after, EDITS)
    assert r["status"] == "pass" and r["layers_used"] == {"gaze": True, "brain": False}


def test_real_brain_drop_is_a_violation():
    r = H.check(scan(), scan(text=AFTER_TEXT, brain_att=0.5), EDITS)
    assert any("real TRIBE" in v for v in r["violations"])


def test_brain_needs_real_in_both_scans():
    r = H.check(scan(brain="synthetic_random"), scan(text=AFTER_TEXT, brain_att=0.1), EDITS)
    assert r["status"] == "pass" and not r["layers_used"]["brain"]


def test_unchecked_without_real_layers_or_scans():
    assert H.check(None, scan(), EDITS)["status"] == "unchecked"
    s = scan(gaze="synthetic_random", brain="synthetic_calibrated")
    assert H.check(s, copy.deepcopy(s), EDITS)["status"] == "unchecked"
    no_meta = scan()
    del no_meta["meta"]
    assert H.check(no_meta, scan(), EDITS)["status"] == "unchecked"


def test_g2_section_floor():
    r = H.check(scan(score=50), scan(text=AFTER_TEXT, score=30), EDITS)
    assert any("G2" in v for v in r["violations"])
    # already below the floor and not worse: not this edit's damage
    r = H.check(scan(score=30), scan(text=AFTER_TEXT, score=30), EDITS)
    assert not any("G2" in v for v in r["violations"])


def test_g3_divergence_is_a_warning():
    before, after = scan(), scan(text=AFTER_TEXT)
    after["gaze"]["sections"][0]["windows"]["3s"]["mean"] = 0.40
    after["gaze"]["sections"][0]["windows"]["7s"]["mean"] = 0.20
    r = H.check(before, after, EDITS)
    assert any("G3" in w for w in r["warnings"])


def test_human_score_hook_is_unused():
    assert H.human_score_hook(scan(), scan()) is None
    assert H.NullScanner().scan("https://x.whop.site/", []) is None


def test_real_label_without_measurements_is_unchecked_not_pass():
    """Codex: a real_model label with no located sections or values must not pass."""
    empty = {"meta": {"data_quality": {"gaze": "real_model", "brain": "synthetic"}},
             "capture": {"elements": []}, "gaze": {"sections": []}, "scores": {"per_section": []}}
    assert H.check(empty, empty, [{"find": "x", "replace": "y"}])["status"] == "unchecked"
    no_values = scan()
    no_values["gaze"]["sections"] = []
    r = H.check(no_values, no_values, EDITS)
    assert r["status"] == "pass" and r["layers_used"]["brain"]  # real TRIBE measured both sections
    both_missing = scan(brain="synthetic_random")
    both_missing["gaze"]["sections"] = []
    assert H.check(both_missing, both_missing, EDITS)["status"] == "unchecked"


def test_brain_needs_tribe_real_flag_and_series():
    """A real_model label alone is not enough: tribe_real must be True and the TRIBE series present."""
    drop = dict(text=AFTER_TEXT, brain_att=0.1)
    for kw in ({"tribe_real": False}, {"timeseries": {}}, {"timeseries": {**TS, "decision": []}},
               {"timeseries": {k: v for k, v in TS.items() if k != "timestamps"}}):
        r = H.check(scan(**kw), scan(**kw, **drop), EDITS)
        assert r["layers_used"]["brain"] is False and r["status"] == "pass", (kw, r)
    meta_flag_missing = scan()
    del meta_flag_missing["meta"]["tribe_real"]
    assert H.real_layers(meta_flag_missing)["brain"] is False
    assert H.real_layers(scan())["brain"] is True



def test_non_finite_measurements_are_unmeasured_not_pass():
    nan = float("nan")
    b = scan(gaze="synthetic_random", brain_att=nan)
    a = scan(gaze="synthetic_random", text=AFTER_TEXT, brain_att=nan)
    assert H.check(b, a, EDITS)["status"] == "unchecked"
    bad_series = {**TS, "attention": [nan, 0.1]}
    assert H.real_layers(scan(timeseries=bad_series))["brain"] is False
    assert H.real_layers(scan(timeseries={**TS, "attention": [0.1]}))["brain"] is False  # length mismatch
