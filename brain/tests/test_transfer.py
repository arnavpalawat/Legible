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
