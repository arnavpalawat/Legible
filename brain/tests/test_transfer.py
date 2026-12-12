"""Transfer harness without the network: a fake client that always clicks one ref."""

from __future__ import annotations

from types import SimpleNamespace

from brain import transfer
from brain.run import load


def test_parse_label():
    assert transfer.parse_label("click(J)") == "J"
    assert transfer.parse_label("I'd click[J] here") == "J"
    assert transfer.parse_label("click( b )") == "b"
    assert transfer.parse_label("no action") is None


def test_choice_frequency_follows_ref_across_shuffles(fixtures_dir, monkeypatch):
    snap = load(fixtures_dir / "plans_snapshot.json")
    target = next(i for i in snap.clickable() if "annual" in i.text.lower())

    def fake_ask(client, model, messages):
        page = messages[-1]["content"]
        for line in page.splitlines():
            if target.text in line and line.startswith("["):
                return f"click({line[1:line.index(']')]})"
        return ""

    monkeypatch.setattr(transfer, "ask", fake_ask)
    out = transfer.choice_frequency(SimpleNamespace(), "m", snap, "t", n=6)
    assert out["counts"] == {target.ref: 6}
    assert out["invalid"] == 0


def test_run_transfer_hero_control_and_top5(tmp_path, monkeypatch):
    """Offline: result.json from the fake-scorer pipeline, a fake Claude that
    clicks monthly only while the student note is on the page."""
    import json

    from brain.run import explain, write_outputs
    from brain.tests.test_prompt import make_snapshot
    from brain.tests.test_removal import TASK, FakeScorer

    s = make_snapshot()
    result, extras = explain(FakeScorer(), s, TASK, k=5, log=lambda *_: None)
    res = json.loads(write_outputs(result, extras, s, tmp_path, log=lambda *_: None).read_text())

    def fake_ask(client, model, messages):
        page = messages[-1]["content"]
        want = "Join monthly" if "Students save 50%" in page else "Join annual"
        line = next(l for l in page.splitlines() if want in l and l.startswith("["))
        return f"click({line[1:line.index(']')]})"

    monkeypatch.setattr(transfer, "ask", fake_ask)
    out = transfer.run_transfer(res, s, "m", n=4, client=SimpleNamespace())
    v = out["variants"]
    removals = [k for k in v if k.startswith("remove:")]
    assert {"original", "hero", "control"} <= set(v) and len(removals) == 5
    assert "el:2" not in {k.split(":", 1)[1] for k in removals}  # never the choice's own label
    assert removals[0] == "remove:text:1:2" and removals[1] == "remove:text:1:1"  # signal items first
    assert v["original"]["counts"] == {"el:2": 4} and v["hero"]["counts"] == {"el:3": 4}
    assert v["control"]["counts"] == {"el:2": 4}
    assert v["remove:text:1:2"]["neutralize"] == ["text:1:2"] and v["remove:text:1:2"]["baseline"] == "blank"
    ag = out["agreement"]
    assert ag["of"] == 5 and ag["agree"] == 1 and ag["no_change"] == 4
    row = next(r for r in ag["items"] if r["variant"] == "remove:text:1:2")
    assert row["agree"] and row["qwen_delta"] < 0 and row["claude_lead_change"] == -2.0
