"""Tests for brain.snapshot. Captures the local fixture page with local Chromium."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

import pytest

from brain.prompt import (
    DEFAULT_ALPHABET,
    identity_permutation,
    ordered_items,
    reading_order,
    render_page,
    section_parents,
)
from brain.schema import Item, Snapshot
from brain.snapshot import (
    capture_snapshot,
    load_snapshot,
    save_snapshot,
)

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
PAGE = FIXTURES / "plans_page.html"


@pytest.fixture(scope="module")
def snap(tmp_path_factory: pytest.TempPathFactory) -> Snapshot:
    out = tmp_path_factory.mktemp("snap")
    return asyncio.run(
        capture_snapshot(PAGE.as_uri(), str(out), "plans-test")
    )


def _by_text(snap: Snapshot, text: str) -> Item:
    matches = [i for i in snap.items if i.text == text]
    assert matches, f"no item with text {text!r}"
    return matches[0]


# --- capture -----------------------------------------------------------------


def test_screenshot_written(snap: Snapshot) -> None:
    shot = Path(snap.screenshot_path)
    assert shot.name == "plans-test.png" and shot.exists()
    assert snap.page_size[0] == 1280 and snap.page_size[1] > 1000
    assert not list(shot.parent.glob(".*.tmp"))


def test_clickable_elements(snap: Snapshot) -> None:
    clickable = snap.clickable()
    assert 15 <= len(clickable) <= 30
    assert all(i.kind == "element" for i in clickable)
    assert all(not i.clickable for i in snap.items if i.kind == "text")
    monthly = _by_text(snap, "Join monthly - $29/mo")
    annual = _by_text(snap, "Join annual - $279/yr")
    assert monthly.role == annual.role == "button"
    assert monthly.clickable and annual.clickable


def test_text_blocks(snap: Snapshot) -> None:
    note = _by_text(snap, "Students save 50% with code STUDENT")
    assert note.kind == "text" and note.role == "text"
    assert _by_text(snap, "Choose your plan").role == "heading"
    assert _by_text(snap, "$29/mo").role == "price"
    assert _by_text(snap, "Two accountability pods").role == "listitem"
    texts = [i for i in snap.items if i.kind == "text"]
    assert all(i.text and len(i.text) <= 200 for i in texts)
    # The same bullet in both cards is kept twice (different places), not deduped away.
    assert sum(i.text == "Unlimited focus rooms" for i in texts) == 2


def test_no_text_block_duplicates_an_element(snap: Snapshot) -> None:
    element_texts = {i.text for i in snap.clickable()}
    for i in snap.items:
        if i.kind == "text":
            assert i.text not in element_texts, i


def test_refs(snap: Snapshot) -> None:
    refs = [i.ref for i in snap.items]
    assert len(set(refs)) == len(refs)
    el_refs = [i.ref for i in snap.items if i.kind == "element"]
    assert el_refs == [f"el:{n}" for n in range(len(el_refs))]
    for i in snap.items:
        if i.kind == "text":
            m = re.fullmatch(r"text:(\d+|x):(\d+)", i.ref)
            assert m, i.ref
            sec = m.group(1)
            assert sec == ("x" if i.section_idx is None else str(i.section_idx))


NAV = ["Fernwood Study Club", "How it works", "Plans", "FAQ", "Journal", "Sign in"]
FOOTER = ["© 2026 Fernwood Study Club (fictional)", "Terms", "Privacy", "Refunds", "Contact", "Careers"]
FAQ = [
    "Can I get a refund?",
    "Monthly plans can be cancelled anytime but are not refunded. "
    "Annual plans are fully refundable within 14 days of purchase.",
    "Can I switch plans later?",
    "Yes. Switching from monthly to annual credits your current month.",
    "Is there a free trial?",
    "New members get a 7-day free trial on either plan.",
]


def test_sections_mapped(snap: Snapshot) -> None:
    """Every item has a section whatever human.capture's segmenter finds:
    each plan card is its own innermost section, nested under the pricing
    block, and the nav and footer are each one top-level section (real or
    synthetic). Exact section names and counts are the segmenter's business."""
    assert all(i.section_idx is not None for i in snap.items)
    sec = lambda text: _by_text(snap, text).section_idx  # noqa: E731
    # Plan cards: a card's price and bullets share the card button's section.
    assert sec("$29/mo") == sec("Join monthly - $29/mo")
    assert sec("Two accountability pods") == sec("Join annual - $279/yr")
    assert sec("Join monthly - $29/mo") != sec("Join annual - $279/yr")
    parents = section_parents(snap.sections)

    def ancestors(idx: int | None) -> list[int]:
        out = []
        while idx is not None:
            out.append(idx)
            idx = parents[idx]
        return out

    pricing = sec("Choose your plan")
    assert pricing in ancestors(sec("Join monthly - $29/mo"))[1:]
    assert pricing in ancestors(sec("Join annual - $279/yr"))[1:]
    assert sec("Students save 50% with code STUDENT") == pricing
    # Nav and footer: one section each, top level.
    assert {sec(t) for t in NAV} == {sec(NAV[0])}
    assert {sec(t) for t in FOOTER} == {sec(FOOTER[0])}
    assert sec(NAV[0]) != sec(FOOTER[0])
    assert parents[sec(NAV[0])] is None and parents[sec(FOOTER[0])] is None


def test_synthetic_sections_by_position() -> None:
    """Unsectioned items become top-level sections named by where they sit."""
    from brain.schema import SnapshotSection
    from brain.snapshot import synthetic_sections

    sections = [
        SnapshotSection(0, "Hero", (0, 100, 1000, 200)),
        SnapshotSection(1, "Pricing", (0, 400, 1000, 300)),
        # A real section that a loose run's union box below would contain.
        SnapshotSection(2, "Card", (400, 450, 200, 100)),
    ]

    def item(ref: str, x: float, y: float, sec: int | None) -> Item:
        return Item(ref, "text", "text", ref, (x, y, 50, 20), sec, False)

    items = [
        item("nav-r", 800, 10, None), item("nav-l", 10, 12, None),
        item("hero", 100, 150, 0),
        item("gap", 10, 330, None),
        item("price", 100, 420, 1), item("card", 450, 470, 2),
        item("side-l", 5, 455, None), item("side-r", 950, 520, None),
        item("foot", 10, 900, None),
    ]
    new = synthetic_sections(items, sections)
    assert [s.name for s in new] == [
        "header", "between Hero and Pricing", "footer",
    ]
    assert [s.idx for s in new] == [3, 4, 5] and all(s.synthetic for s in new)
    by_ref = {i.ref: i.section_idx for i in items}
    assert by_ref["nav-l"] == by_ref["nav-r"] == 3
    assert by_ref["gap"] == 4
    # Items beside the last block sort after it, so they read with the footer.
    assert by_ref["side-l"] == by_ref["side-r"] == by_ref["foot"] == 5
    # The footer's union box covers "Card", but a synthetic section is never
    # a parent and always top level.
    parents = section_parents(sections + new)
    assert parents[2] == 1 and parents[5] is None
    order = [i.ref for i in ordered_items(items, sections + new)]
    assert order[:2] == ["nav-l", "nav-r"] and order[-1] == "foot"
    assert synthetic_sections(items, sections + new) == []


MONTHLY_CARD = [
    "Monthly", "$29/mo", "Billed every month. Cancel anytime.", "Unlimited focus rooms",
    "One accountability pod", "Full guide library", "Join monthly - $29/mo",
]
ANNUAL_CARD = [
    "Annual", "$279/yr", "Billed once a year. About $23 a month.", "Unlimited focus rooms",
    "Two accountability pods", "Full guide library", "Join annual - $279/yr",
]


def _assert_card_by_card(snap: Snapshot) -> None:
    texts = [i.text for i in snap.items]
    start = texts.index("Choose your plan")
    assert texts[start: start + 2 + 14 + 3] == (
        ["Choose your plan", "Both plans include every focus room, pod and guide."]
        + MONTHLY_CARD + ANNUAL_CARD
        + ["Students save 50% with code STUDENT", "Compare plan features", "Gift a membership"]
    )


def test_reading_order(snap: Snapshot) -> None:
    """Reading order follows the page, not the segmenter: nav first, footer
    last, FAQ in page order, plan cards card by card."""
    texts = [i.text for i in snap.items]
    assert texts[: len(NAV)] == NAV
    assert texts[-len(FOOTER):] == FOOTER
    faq_pos = [texts.index(t) for t in FAQ]
    assert faq_pos == sorted(faq_pos)
    # Side-by-side plan cards read card by card, not row by row.
    _assert_card_by_card(snap)
    # Top-level sections stay top to bottom.
    pos = {i.text: n for n, i in enumerate(snap.items)}
    assert pos["Sign in"] < pos["See plans"] < pos["Choose your plan"] < pos["Questions"]
    assert pos["Questions"] < pos["Start 7-day free trial"] < pos["Careers"]
    el_refs = [i.ref for i in snap.items if i.kind == "element"]
    assert el_refs == [f"el:{n}" for n in range(len(el_refs))]
    # The prompt the model reads: nav brand is the first option, Careers the last.
    page = render_page(snap, identity_permutation(snap, DEFAULT_ALPHABET)).splitlines()
    options = [ln for ln in page if ln.startswith("[")]
    assert options[0].endswith('"Fernwood Study Club"') and options[-1].endswith('"Careers"')
    assert "## Other" not in page


def test_reading_order_groups_lines() -> None:
    def box(x: float, y: float, h: float) -> tuple[tuple[float, float, float, float], str]:
        return ((x, y, 10, h), f"{x},{y}")

    out = reading_order([box(500, 15, 34), box(100, 18, 29), box(300, 23, 17), box(50, 100, 20)])
    assert [o[1] for o in out] == ["100,18", "300,23", "500,15", "50,100"]


# --- JSON round trip -----------------------------------------------------------


def test_save_load_round_trip(snap: Snapshot, tmp_path: Path) -> None:
    path = save_snapshot(snap, tmp_path / "s.json")
    back = load_snapshot(path)
    assert back.items == snap.items
    assert back.sections == snap.sections
    assert isinstance(back.items[0].bbox, tuple)
    assert isinstance(back.page_size, tuple)
    assert Path(back.screenshot_path).resolve() == Path(snap.screenshot_path).resolve()


def test_relative_screenshot_path(tmp_path: Path) -> None:
    shot = tmp_path / "a.png"
    shot.write_bytes(b"")
    snap = Snapshot("s", "u", str(shot), (10, 10), [], [])
    path = save_snapshot(snap, tmp_path / "s.json")
    assert '"screenshot_path": "a.png"' in path.read_text()
    assert load_snapshot(path).screenshot_path == str(shot.resolve())


def test_committed_fixture_loads() -> None:
    snap = load_snapshot(FIXTURES / "plans_snapshot.json")
    assert Path(snap.screenshot_path).exists()
    from PIL import Image

    with Image.open(snap.screenshot_path) as img:
        assert img.size == snap.page_size
    assert 15 <= len(snap.clickable()) <= 30
    assert any(i.text == "Students save 50% with code STUDENT" for i in snap.items)
    assert snap.url == "fixture://brain/fixtures/plans_page.html"  # no local paths
    _assert_card_by_card(snap)


def test_saved_json_has_parent_links(snap: Snapshot, tmp_path: Path) -> None:
    import json

    data = json.loads(save_snapshot(snap, tmp_path / "s.json").read_text())
    parents = section_parents(snap.sections)
    assert {s["idx"]: s["parent"] for s in data["sections"]} == parents


