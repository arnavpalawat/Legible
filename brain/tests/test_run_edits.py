import pytest

from brain.run import load, resolve_edit


def test_resolve_edit_matches_every_item_with_the_text(fixtures_dir):
    snap = load(fixtures_dir / "plans_snapshot.json")
    item = next(it for it in snap.items if not it.clickable and len(it.text) > 10)
    find = item.text[:10]
    n_hits = sum(1 for it in snap.items if find in it.text)
    ref, override, txt = resolve_edit(snap, {"edits": [{"find": find, "replace": find + " NEW"}],
                                             "edited_text": "NEW"})
    assert ref == next(it.ref for it in snap.items if find in it.text)
    assert len(override) == n_hits
    assert override[item.ref] == item.text.replace(find, find + " NEW", 1) or find + " NEW" in override[item.ref]
    assert txt == "NEW"


def test_resolve_edit_refuses_an_edit_the_page_does_not_have(fixtures_dir):
    snap = load(fixtures_dir / "plans_snapshot.json")
    with pytest.raises(ValueError):
        resolve_edit(snap, {"edits": [{"find": "text that is not on the page", "replace": "x"}]})
