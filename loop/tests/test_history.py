from __future__ import annotations

import json

import pytest

from loop import history as Hs

BASE = {"index.html": b"<p>Team</p><p>For small studios.</p><p>Solo</p>", "assets/app.js": b'x="For small studios."'}
FIX_A = [{"find": "For small studios.", "replace": "For small studios. 3 seats."}]
FIX_B = [{"find": "Solo", "replace": "Solo, 1 seat"}]


def test_accept_and_rollback_restores_the_page():
    h = Hs.History()
    h.add_task("a", {"failure_rate": 0.5})
    h.add_task("b", {"failure_rate": 0.4})
    h.accept("a", 1, FIX_A)
    h.accept("b", 1, FIX_B)
    both = h.page_files(BASE)
    assert b"3 seats." in both["index.html"] and b"3 seats." in both["assets/app.js"]
    assert b"Solo, 1 seat" in both["index.html"]
    assert h.page_files(BASE, upto=0) == BASE

    gone = h.rollback("a", "live rerun regressed")
    assert gone["task_id"] == "a" and h.tasks["a"]["state"] == Hs.ROLLED_BACK
    after = h.page_files(BASE)
    assert b"3 seats." not in after["index.html"] and b"Solo, 1 seat" in after["index.html"]
    assert h.rolled_back[0]["reason"] == "live rerun regressed"
    assert h.rollback("zzz", "x") is None


def test_conflicts_with_accepted_patches():
    h = Hs.History()
    h.add_task("a", {})
    h.accept("a", 1, FIX_A)
    assert h.conflicts([{"find": "small studios", "replace": "small studios, 3"}])
    assert h.conflicts([{"find": "3 seats.", "replace": "3 seats, yes."}])
    assert h.conflicts(FIX_B) == []


def test_record_counts_attempts_and_confirms():
    h = Hs.History()
    h.add_task("a", {})
    h.record({"round": 1, "task_id": "a", "outcome": "rejected", "confirm": None})
    assert h.tasks["a"]["attempts"] == 1 and not h.tasks["a"]["confirmed"]
    h.record({"round": 2, "task_id": "a", "outcome": "not_confirmed", "confirm": {"p": 0.2}})
    assert h.tasks["a"]["confirmed"]
    assert h.open_tasks() == ["a"]


def test_checkpoint_roundtrip(tmp_path):
    h = Hs.History()
    h.add_task("a", {"failure_rate": 0.5}, "seats")
    h.accept("a", 1, FIX_A)
    p = Hs.save_checkpoint(tmp_path / "trajectory.json", {"history": h.to_dict(), "stop_reason": None})
    d = Hs.load_checkpoint(p)
    assert d["schema"] == Hs.SCHEMA
    h2 = Hs.History.from_dict(d["history"])
    assert h2.combined_patch() == FIX_A and h2.tasks["a"]["state"] == Hs.CONFIRMED
    assert not list(tmp_path.glob(".trajectory-*"))


def test_load_rejects_other_files(tmp_path):
    p = tmp_path / "trajectory.json"
    p.write_text(json.dumps({"schema": "other"}))
    assert Hs.load_checkpoint(p) is None
    assert Hs.load_checkpoint(tmp_path / "missing.json") is None


def test_page_files_raises_when_a_patch_no_longer_applies():
    h = Hs.History()
    h.add_task("a", {})
    h.accept("a", 1, [{"find": "Not on page", "replace": "x", "count": 1}])
    with pytest.raises(ValueError):
        h.page_files(BASE)
