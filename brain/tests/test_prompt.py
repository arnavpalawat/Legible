"""Prompt rendering, permutations and neutralization. No model needed
(the label-tokenization test only loads the tokenizer, and skips if it
is not cached)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from brain.prompt import (
    DEFAULT_ALPHABET,
    identity_permutation,
    innermost_section,
    pick_label_scheme,
    render,
    render_page,
    section_parents,
    shuffled_permutation,
)
from brain.schema import Item, Snapshot, SnapshotSection
from brain.snapshot import load_snapshot

FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "plans_snapshot.json"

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


# --- nested sections (the committed fixture page) ------------------------------

PRICING_RENDER = """## Choose your plan
heading "Choose your plan"
text "Both plans include every focus room, pod and guide."

### Monthly
heading "Monthly"
price "$29/mo"
text "Billed every month. Cancel anytime."
listitem "Unlimited focus rooms"
listitem "One accountability pod"
listitem "Full guide library"
[I] button "Join monthly - $29/mo"

### Annual
heading "Annual"
price "$279/yr"
price "Billed once a year. About $23 a month."
listitem "Unlimited focus rooms"
listitem "Two accountability pods"
listitem "Full guide library"
[J] button "Join annual - $279/yr"

## Choose your plan
text "Students save 50% with code STUDENT"
[K] link "Compare plan features"
[L] link "Gift a membership"
"""


@pytest.fixture(scope="module")
def plans() -> Snapshot:
    return load_snapshot(FIXTURE)


def _blocks(page: str) -> list[tuple[str, list[str]]]:
    """(heading, lines) per heading block of a rendered page."""
    out: list[tuple[str, list[str]]] = []
    for line in page.splitlines():
        if line.startswith("#"):
            out.append((line, []))
        elif line:
            out[-1][1].append(line)
    return out


def test_fixture_renders_card_by_card(plans: Snapshot):
    page = render_page(plans, identity_permutation(plans, LABELS))
    start = page.index("## Choose your plan")
    end = page.index("## Questions")
    assert page[start:end] == PRICING_RENDER + "\n"


def test_innermost_section_and_parents():
    outer = SnapshotSection(0, "Pricing", (0, 0, 1000, 600))
    left = SnapshotSection(1, "Monthly", (100, 100, 300, 400))
    right = SnapshotSection(2, "Annual", (500, 100, 300, 400))
    secs = [outer, left, right]
    assert section_parents(secs) == {0: None, 1: 0, 2: 0}
    assert innermost_section((120, 150, 100, 20), secs) == 1  # inside the left card
    assert innermost_section((600, 150, 100, 20), secs) == 2
    assert innermost_section((420, 150, 60, 20), secs) == 0  # between the cards
    # Mostly outside the card: the outer section really holds it.
    assert innermost_section((350, 150, 140, 20), secs) == 0
    assert innermost_section((2000, 2000, 10, 10), secs) is None


def _owner_of(page: str) -> dict[str, str]:
    """Element text -> heading it is rendered under."""
    out: dict[str, str] = {}
    for head, lines in _blocks(page):
        for line in lines:
            m = re.match(r'^\[\w+\] \w+ "(.*)"$', line)
            if m:
                out[m.group(1)] = head
    return out


def _merged(page: str) -> dict[str, list[str]]:
    """Heading -> its lines, concatenating repeated headings in page order."""
    out: dict[str, list[str]] = {}
    for head, lines in _blocks(page):
        out.setdefault(head, []).extend(lines)
    return out


def test_shuffle_keeps_every_button_in_its_own_card(plans: Snapshot):
    ident = render_page(plans, identity_permutation(plans, LABELS))
    want = _owner_of(ident)
    unlabel = lambda ls: [re.sub(r"^\[\w+\] ", "[] ", l) for l in ls]  # noqa: E731
    want_blocks = {h: unlabel(ls) for h, ls in _merged(ident).items()}
    for seed in range(1, 41):
        page = render_page(plans, shuffled_permutation(plans, LABELS, seed))
        assert _owner_of(page) == want, seed
        got = {h: unlabel(ls) for h, ls in _merged(page).items()}
        assert got.keys() == want_blocks.keys(), seed
        for head, lines in got.items():
            # Same lines under each heading; only clickables move, and only
            # among their own section's clickable slots.
            assert sorted(lines) == sorted(want_blocks[head]), (seed, head)
            slots = [n for n, l in enumerate(lines) if l.startswith("[]")]
            assert slots == [n for n, l in enumerate(want_blocks[head]) if l.startswith("[]")]
            texts = [l for l in lines if not l.startswith("[]")]
            assert texts == [l for l in want_blocks[head] if not l.startswith("[]")], (seed, head)


def test_shuffle_reassigns_letters_globally(plans: Snapshot):
    ident = identity_permutation(plans, LABELS).label_of
    n = len(ident)
    for seed in range(1, 6):
        perm = shuffled_permutation(plans, LABELS, seed)
        assert sorted(perm.label_of.values()) == sorted(LABELS[:n])
        assert perm.label_of != ident
    # The plan buttons do not always get the same letters.
    pairs = {
        (shuffled_permutation(plans, LABELS, k).label_of["el:8"],
         shuffled_permutation(plans, LABELS, k).label_of["el:9"])
        for k in range(1, 6)
    }
    assert len(pairs) > 1


def test_sibling_cards_can_swap(plans: Snapshot):
    def card_order(perm) -> list[str]:
        heads = [h for h, _ in _blocks(render_page(plans, perm))]
        return [h for h in heads if h in ("### Monthly", "### Annual")]

    orders = {tuple(card_order(shuffled_permutation(plans, LABELS, k))) for k in range(1, 11)}
    assert orders == {("### Monthly", "### Annual"), ("### Annual", "### Monthly")}
    # The option can be switched off.
    fixed = {
        tuple(card_order(shuffled_permutation(plans, LABELS, k, shuffle_sections=False)))
        for k in range(1, 11)
    }
    assert fixed == {("### Monthly", "### Annual")}


def test_top_level_sections_and_single_clickables_keep_their_place(plans: Snapshot):
    ident = identity_permutation(plans, LABELS).order
    sec = {i.ref: i.section_idx for i in plans.items}
    parents = section_parents(plans.sections)

    def top(idx):
        while idx is not None and parents.get(idx) is not None:
            idx = parents[idx]
        return idx

    def runs(order):
        out = []
        for r in order:
            t = top(sec[r])
            if not out or out[-1] != t:
                out.append(t)
        return out

    for seed in range(1, 11):
        order = shuffled_permutation(plans, LABELS, seed).order
        assert runs(order) == runs(ident)
        # One clickable in its card: it keeps its slot (only its letter moves).
        for ref in ("el:8", "el:9", "el:14"):
            n = ident.index(ref)
            card = [r for r in ident if sec[r] == sec[ref]]
            got = [r for r in order if sec[r] == sec[ref]]
            assert got.index(ref) == card.index(ref), (seed, ref, n)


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
