"""Tests for brain.snapshot. Captures the local fixture page with local Chromium."""

from __future__ import annotations

import asyncio
import os
import re
from pathlib import Path

import pytest

from brain.prompt import reading_order, section_parents
from brain.schema import Item, Snapshot
from brain.snapshot import (
    _string_env,
    capture_snapshot,
    load_snapshot,
    save_snapshot,
    string_enabled,
)

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
PAGE = FIXTURES / "plans_page.html"


@pytest.fixture(scope="module")
def snap(tmp_path_factory: pytest.TempPathFactory) -> Snapshot:
    out = tmp_path_factory.mktemp("snap")
    return asyncio.run(
        capture_snapshot(PAGE.as_uri(), str(out), "plans-test", use_string=False)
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


def test_sections_mapped(snap: Snapshot) -> None:
    """Every item sits in its innermost section; parents link back out."""
    names = {s.idx: s.name for s in snap.sections}
    sec = lambda text: names[_by_text(snap, text).section_idx]  # noqa: E731
    assert sec("Join monthly - $29/mo") == "Monthly"
    assert sec("$29/mo") == "Monthly"
    assert sec("Join annual - $279/yr") == "Annual"
    assert sec("Two accountability pods") == "Annual"
    assert sec("Students save 50% with code STUDENT") == "Choose your plan"
    assert sec("Can I get a refund?") == "Can I get a refund?"
    assert sec("New members get a 7-day free trial on either plan.") == "Is there a free trial?"
    assert sec("Careers") == "site-footer"
    parents = section_parents(snap.sections)
    by_name = {s.name: s.idx for s in snap.sections}
    assert parents[by_name["Annual"]] == by_name["Choose your plan"]
    assert parents[by_name["Monthly"]] == by_name["Choose your plan"]
    assert parents[by_name["Choose your plan"]] == by_name["Pricing"]
    assert parents[by_name["Pricing"]] is None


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
    nav = [i.text for i in snap.items if i.section_idx == 0]
    assert nav[0] == "Fernwood Study Club" and nav[-1] == "Sign in"
    # Side-by-side plan cards read card by card, not row by row.
    _assert_card_by_card(snap)
    # Top-level sections stay top to bottom.
    pos = {i.text: n for n, i in enumerate(snap.items)}
    assert pos["Sign in"] < pos["See plans"] < pos["Choose your plan"] < pos["Questions"]
    assert pos["Questions"] < pos["Start 7-day free trial"] < pos["Careers"]
    el_refs = [i.ref for i in snap.items if i.kind == "element"]
    assert el_refs == [f"el:{n}" for n in range(len(el_refs))]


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


# --- String is opt-in ----------------------------------------------------------


def test_string_disabled_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STRING_API_KEY", "dummy")
    assert string_enabled() is False
    monkeypatch.setenv("BRAIN_USE_STRING", "1")
    assert string_enabled() is True
    assert string_enabled(False) is False


def test_string_key_hidden_unless_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STRING_API_KEY", "dummy")
    with _string_env(False):
        assert "STRING_API_KEY" not in os.environ
    assert os.environ["STRING_API_KEY"] == "dummy"
    with _string_env(True):
        assert os.environ["STRING_API_KEY"] == "dummy"
