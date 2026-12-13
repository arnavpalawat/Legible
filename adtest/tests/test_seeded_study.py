"""The seeded ad test: A = a seeded copy with planted problems, B = A + exactly the loop's accepted fixes, and the
withdrawn pre-registration can never be launched or analysed (no network, no Modal)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from adtest import analyze
from adtest.site import build as B

ROOT = Path(__file__).resolve().parents[2]
SEED = ROOT / "loop" / "seeded" / "desktangle.json"
OLD = "74d704b028df7f43ed98fbeb0ae52b812b6b57fcfcb88854944361af4cbc74f1"

HTML = ("<!DOCTYPE html><html><head></head><body><section class=\"hero\"><a class=\"low\" href=\"#packs\">Shop kits"
        "</a></section><div class=\"card\"><h3>Clip Set</h3><p class=\"blurb\">A starter set for one monitor or laptop "
        "cable run.</p><p class=\"spec\">Kraft box · 6 clips · Graphite or Sand</p><li>6 magnetic clips</li></div>"
        "<div class=\"card\"><h3>Desk Kit</h3><p class=\"spec\">Kraft box · 12 clips · Graphite or Sand</p>"
        "<li>12 magnetic clips</li></div><div class=\"card\"><h3>Studio Kit</h3><p class=\"spec\">Kraft box · 24 clips"
        " · Graphite or Sand</p><li>24 magnetic clips</li></div><table><tr><th>Pack</th><th>Clips</th><th>Price</th>"
        "</tr><tr><td>Clip Set</td><td>6</td><td>$14.00</td></tr><tr><td>Desk Kit</td><td>12</td><td>$24.00</td></tr>"
        "<tr><td>Studio Kit</td><td>24</td><td>$39.00</td></tr></table></body></html>")
JS = ("spec:`Kraft box · 6 clips · Graphite or Sand`,spec:`Kraft box · 12 clips · Graphite or Sand`,spec:`Kraft box"
      " · 24 clips · Graphite or Sand`,(0,s.jsx)(`th`,{children:`Clips`}),(0,s.jsx)(`td`,{children:e.clips}),"
      "inc:[`6 magnetic clips`],inc:[`12 magnetic clips`],inc:[`24 magnetic clips`],children:`Shop kits`,"
      "blurb:`A starter set for one monitor or laptop cable run.`")
FILES = {"index.html": HTML.encode(), "assets/routes-x.js": JS.encode()}
FIX = [{"find": "A starter set for one monitor or laptop cable run.",
        "replace": "A starter set for one monitor or laptop cable run. 6 clips.", "count": 2}]


def _spec(tmp: Path, edits, accepted=None) -> dict:
    traj = tmp / "trajectory.json"
    acc = accepted if accepted is not None else [{"task_id": "desktangle-seeded/unit_count-10", "round": 1,
                                                  "patch": FIX, "human_check": "waived"}]
    traj.write_text(json.dumps({"url": "http://127.0.0.1:8010/", "history": {"accepted": acc},
                                "combined_patch": [e for a in acc for e in a["patch"]]}))
    return {"url": "https://desktangle-supply.whop.site/", "routes": [], "seed": {"spec": str(SEED)},
            "variants": {"a": {"name": "seeded-copy", "edits": []},
                         "b": {"name": "loop-output", "edits": edits, "loop_trajectory": str(traj)}},
            "tracker": {"units": [{"name": "hero", "sel": "section.hero"}]}}


def test_a_is_seeded_and_b_is_exactly_the_loop_output(tmp_path):
    m = B.build(_spec(tmp_path, FIX), tmp_path / "out", files=dict(FILES))
    a = (tmp_path / "out" / "a" / "index.html").read_text()
    b = (tmp_path / "out" / "b" / "index.html").read_text()
    assert "6 clips" not in a and "Learn more" in a and "<th>Clips</th>" not in a  # planted problems
    assert "cable run. 6 clips." in b and "Learn more" in b  # B = A + the accepted fix only
    assert m["seed"]["planted"] == [p["id"] for p in json.loads(SEED.read_text())["planted"]]
    assert m["variants"]["b"]["loop_output"]["accepted"][0]["task_id"] == "desktangle-seeded/unit_count-10"


@pytest.mark.parametrize("edits", [[], FIX + [{"find": "Learn more", "replace": "Shop kits", "count": 2}],
                                   [dict(FIX[0], replace="A starter set for one monitor or laptop cable run. "
                                                         "Only 6 clips.")]])
def test_b_with_anything_the_loop_did_not_accept_is_refused(tmp_path, edits):
    with pytest.raises(ValueError):
        B.build(_spec(tmp_path, edits), tmp_path / "out", files=dict(FILES))


def test_b_must_name_its_trajectory(tmp_path):
    s = _spec(tmp_path, FIX)
    del s["variants"]["b"]["loop_trajectory"]
    with pytest.raises(ValueError):
        B.build(s, tmp_path / "out", files=dict(FILES))


def test_the_old_preregistration_is_withdrawn(tmp_path, monkeypatch, capsys):
    assert OLD in analyze.withdrawn_hashes()
    p = tmp_path / "predictions.json"
    p.write_bytes(b"{}")
    monkeypatch.setattr(analyze, "sha256_bytes", lambda b: OLD)
    assert analyze.main(["--predictions", str(p), "--no-witness", "--expect-sha256", OLD]) == 2
    assert "WITHDRAWN" in capsys.readouterr().err


def test_launch_refuses_a_withdrawn_hash():
    text = (ROOT / "adtest" / "launch.sh").read_text()
    assert "withdrawn.json" in text and "WITHDRAWN" in text
    r = subprocess.run(["grep", "-q", OLD, str(ROOT / "adtest" / "prereg" / "withdrawn.json")])
    assert r.returncode == 0


def test_seeded_claims_are_scoped():
    res = {"design": {"seeded": True}, "interim": False, "deviations": [],
           "P1_first_step": {"verdict": "matched", "a": "1/10", "b": "5/10", "ci_level": 0.95, "ci": [0.1, 0.5],
                             "fisher_p": 0.04},
           "S1_time_to_first_step": {"verdict": "inconclusive"}, "S2_dwell_follows_gaze": {"verdict": "inconclusive"},
           "S3_add_to_cart": {"verdict": "inconclusive", "a": "0/10", "b": "1/10"}}
    text = " ".join(analyze.claims(res))
    assert "copy of a real store" in text and "never about improving the real store" in text
    assert "planted" in text
