"""Prompt rendering, permutations and neutralization. No model needed
(the label-tokenization test only loads the tokenizer, and skips if it
is not cached)."""

from __future__ import annotations

import re

import pytest

from brain.prompt import (
    DEFAULT_ALPHABET,
    identity_permutation,
    pick_label_scheme,
    render,
    render_page,
    shuffled_permutation,
)
from brain.schema import Item, Snapshot, SnapshotSection

LABELS = DEFAULT_ALPHABET
TASK = "Buy the cheapest plan for a full year of access."


def make_snapshot() -> Snapshot:
    sections = [
        SnapshotSection(0, "Header", (0, 0, 1200, 80)),
        SnapshotSection(1, "Pricing", (0, 80, 1200, 500)),
        SnapshotSection(2, "Footer", (0, 580, 1200, 100)),
    ]
    items = [
        Item("el:0", "element", "link", "Home", (10, 10, 60, 20), 0, True),
        Item("el:1", "element", "link", "Log in", (1100, 10, 60, 20), 0, True),
        Item("text:1:0", "text", "heading", "Choose your plan", (100, 100, 400, 40), 1, False),
        Item("el:2", "element", "button", "Join monthly - $29/mo", (100, 200, 300, 50), 1, True),
        Item("el:3", "element", "button", "Join annual - $249/yr", (500, 200, 300, 50), 1, True),
        Item("text:1:1", "text", "text", "Annual plan saves you 30% compared to monthly",
             (500, 260, 300, 30), 1, False),
        Item("text:1:2", "text", "text", "Students save 50% with code STUDENT", (100, 320, 400, 30), 1, False),
        Item("el:4", "element", "link", "Contact sales", (100, 400, 200, 30), 1, True),
        Item("text:2:0", "text", "text", "Copyright 2026 Example Inc.", (10, 600, 300, 20), 2, False),
        Item("el:5", "element", "link", "Privacy policy", (400, 600, 100, 20), 2, True),
        Item("el:6", "element", "button", "Hidden", (0, 0, 0, 0), 2, True, visible=False),
    ]
    return Snapshot("synthetic", "https://example.test/plans", "shot.png", (1200, 700), sections, items)


def _lines(page: str) -> list[str]:
    return [l for l in page.splitlines() if l and not l.startswith("##")]


def test_identity_render_layout():
    s = make_snapshot()
    perm = identity_permutation(s, LABELS)
    page = render_page(s, perm)
    assert page.splitlines()[0] == "## Header"
    assert "## Pricing" in page and "## Footer" in page
    assert '[A] link "Home"' in page
    assert '[C] button "Join monthly - $29/mo"' in page
    assert 'text "Students save 50% with code STUDENT"' in page
    assert 'heading "Choose your plan"' in page
    assert "Hidden" not in page  # invisible items are not shown
    assert set(perm.label_of) == {"el:0", "el:1", "el:2", "el:3", "el:4", "el:5"}


def test_render_messages_and_task():
    s = make_snapshot()
    r = render(s, TASK, identity_permutation(s, LABELS))
    assert r.messages[0]["role"] == "system" and "click(ID)" in r.messages[0]["content"]
    assert r.messages[1]["content"].startswith(f"Task: {TASK}")
    assert r.ref_of["C"] == "el:2"


def test_shuffle_is_seeded_and_keeps_content():
    s = make_snapshot()
    a = shuffled_permutation(s, LABELS, 3)
    b = shuffled_permutation(s, LABELS, 3)
    c = shuffled_permutation(s, LABELS, 4)
    assert a.label_of == b.label_of and a.order == b.order
    assert (a.label_of, a.order) != (c.label_of, c.order)
    # same labels used, same clickable set
    assert sorted(a.label_of.values()) == sorted(LABELS[:6])
    assert set(a.label_of) == set(identity_permutation(s, LABELS).label_of)
    # text blocks keep their slot; sections keep their order
    ident = identity_permutation(s, LABELS).order
    for n, ref in enumerate(ident):
        if ref.startswith("text:"):
            assert a.order[n] == ref
    sec = {i.ref: i.section_idx for i in s.items}
    assert [sec[r] for r in a.order] == [sec[r] for r in ident]
    # every element line still carries its own text next to whatever label it got
    page = render_page(s, a)
    for it in s.items:
        if it.clickable and it.visible:
            assert f'[{a.label_of[it.ref]}] {it.role} "{it.text}"' in page


def test_shuffles_actually_move_labels():
    s = make_snapshot()
    ident = identity_permutation(s, LABELS).label_of
    moved = [shuffled_permutation(s, LABELS, k).label_of != ident for k in range(1, 6)]
    assert all(moved)


@pytest.mark.parametrize("baseline,expected", [("blank", '""'), ("placeholder", '"Text"')])
def test_neutralize_text_block(baseline, expected):
    s = make_snapshot()
    perm = shuffled_permutation(s, LABELS, 7)
    before = render_page(s, perm)
    after = render_page(s, perm, neutralize=["text:1:2"], baseline=baseline)
    lb, la = _lines(before), _lines(after)
    assert len(lb) == len(la)
    diff = [(x, y) for x, y in zip(lb, la) if x != y]
    assert diff == [('text "Students save 50% with code STUDENT"', f"text {expected}")]


@pytest.mark.parametrize("baseline,expected", [("blank", '""'), ("placeholder", '"Button"')])
def test_neutralize_element_keeps_label_and_role(baseline, expected):
    s = make_snapshot()
    perm = shuffled_permutation(s, LABELS, 2)
    lab = perm.label_of["el:3"]
    after = render_page(s, perm, neutralize=["el:3"], baseline=baseline)
    assert f"[{lab}] button {expected}" in after
    assert len(_lines(after)) == len(_lines(render_page(s, perm)))
    labels_in_page = re.findall(r"^\[(\w+)\]", after, flags=re.M)
    assert sorted(labels_in_page) == sorted(perm.label_of.values())


def test_neutralize_multiple_and_link_placeholder():
    s = make_snapshot()
    perm = identity_permutation(s, LABELS)
    page = render_page(s, perm, neutralize=["el:4", "text:1:1"], baseline="placeholder")
    assert '[E] link "Link"' in page
    assert 'text "Text"' in page
    with pytest.raises(ValueError):
        render_page(s, perm, neutralize=["el:4"])  # no baseline


def test_text_override_drops_text_line_only():
    s = make_snapshot()
    perm = identity_permutation(s, LABELS)
    page = render_page(s, perm, text_override={"text:1:2": None})
    assert "Students" not in page
    assert len(_lines(page)) == len(_lines(render_page(s, perm))) - 1
    with pytest.raises(ValueError):
        render_page(s, perm, text_override={"el:2": None})


def test_quotes_and_whitespace_are_sanitized():
    s = make_snapshot()
    s.items[3].text = 'Join "monthly"\n  now'
    page = render_page(s, identity_permutation(s, LABELS))
    assert "[C] button \"Join 'monthly' now\"" in page


def test_unsectioned_items_render_last():
    s = make_snapshot()
    s.items.append(Item("text:x", "text", "text", "Loose note", (0, 0, 1, 1), None, False))
    page = render_page(s, identity_permutation(s, LABELS))
    assert page.rstrip().endswith('## Other\ntext "Loose note"')


def test_too_many_clickables_raises():
    s = make_snapshot()
    with pytest.raises(ValueError):
        identity_permutation(s, LABELS[:3])


def test_qwen_label_scheme():
    """Qwen merges '(' with a letter: force 'click', read the '(X' token."""
    transformers = pytest.importorskip("transformers")
    try:
        tok = transformers.AutoTokenizer.from_pretrained(
            "Qwen/Qwen2.5-0.5B-Instruct", local_files_only=True
        )
    except Exception:
        pytest.skip("Qwen tokenizer not cached")
    sch = pick_label_scheme(tok, 40)
    assert sch.mode == "token"
    assert sch.forced_prefix == "click"
    assert sch.labels[:26] == list("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
    assert len(sch.labels) == 52
    assert tok.decode([sch.token_ids["A"]]) == "(A"
    assert len(set(sch.token_ids.values())) == len(sch.labels)
    seq = pick_label_scheme(tok, 60)
    assert seq.mode == "sequence" and seq.labels[0] == "AA"


def test_bracket_spelling_counts_as_same_label():
    """Models echo the page's "[X]" notation ("click[X]"); that token must map to X too."""
    from transformers import AutoTokenizer

    from brain.prompt import pick_label_scheme

    tok = AutoTokenizer.from_pretrained("Qwen/Qwen2.5-0.5B-Instruct")
    sch = pick_label_scheme(tok, 20)
    assert sch.forced_prefix == "click"
    assert tok.decode(sch.alt_token_ids["J"]) == "[J"
