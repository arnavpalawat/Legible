"""Tests for section extraction."""

from __future__ import annotations

import pytest
from unittest.mock import AsyncMock, MagicMock

from human.capture.models import BoundingBox, Section
from human.capture.sections import (
    extract_sections,
    _merge_overlapping_sections,
    _cap_sections,
    _find_section_ancestor,
)


@pytest.mark.asyncio
async def test_extract_semantic_sections(make_element_handle, make_mock_page):
    """Semantic elements (section, header, footer) are extracted."""
    header = make_element_handle(
        tag="header",
        bbox={"x": 0, "y": 0, "width": 1280, "height": 200},
        aria_label="Site Header",
    )
    section = make_element_handle(
        tag="section",
        bbox={"x": 0, "y": 200, "width": 1280, "height": 400},
        el_id="hero",
    )
    footer = make_element_handle(
        tag="footer",
        bbox={"x": 0, "y": 600, "width": 1280, "height": 180},
        aria_label="Site Footer",
    )

    page = make_mock_page({
        "header": [header],
        "section": [section],
        "footer": [footer],
    })

    sections = await extract_sections(page)
    assert len(sections) >= 3
    # Sorted by y position.
    assert sections[0].bbox.y <= sections[1].bbox.y


@pytest.mark.asyncio
async def test_filters_small_sections(make_element_handle, make_mock_page):
    """Sections smaller than 150px height are filtered out."""
    tiny = make_element_handle(
        tag="section",
        bbox={"x": 0, "y": 0, "width": 1280, "height": 30},
        el_id="tiny",
    )
    medium = make_element_handle(
        tag="section",
        bbox={"x": 0, "y": 30, "width": 1280, "height": 120},
        el_id="medium",
    )
    normal = make_element_handle(
        tag="section",
        bbox={"x": 0, "y": 150, "width": 1280, "height": 200},
        el_id="normal",
    )

    page = make_mock_page({"section": [tiny, medium, normal]})
    sections = await extract_sections(page)

    heights = [s.bbox.height for s in sections]
    assert 30 not in heights
    assert 120 not in heights  # 120px is below the 150px threshold
    assert 200 in heights


@pytest.mark.asyncio
async def test_deduplicates_sections(make_element_handle, make_mock_page):
    """Duplicate bounding boxes produce only one section."""
    bbox = {"x": 0, "y": 0, "width": 1280, "height": 300}
    el1 = make_element_handle(tag="section", bbox=bbox, el_id="sec1")
    el2 = make_element_handle(tag="section", bbox=bbox, el_id="sec2")

    page = make_mock_page({"section": [el1, el2]})
    sections = await extract_sections(page)

    # Only one section with that exact bbox.
    matching = [s for s in sections if s.bbox.height == 300]
    assert len(matching) == 1


@pytest.mark.asyncio
async def test_heading_delimited_sections(make_element_handle, make_mock_page):
    """Headings create sections from their parent's bounding box."""
    h2 = make_element_handle(
        tag="h2",
        text="Features",
        bbox={"x": 0, "y": 200, "width": 1280, "height": 300},
    )

    page = make_mock_page({"h2": [h2]})
    sections = await extract_sections(page)
    names = [s.name for s in sections]
    assert any("Features" in n for n in names)


@pytest.mark.asyncio
async def test_common_class_names(make_element_handle, make_mock_page):
    """Divs with common class names (pricing, hero, etc.) are picked up."""
    pricing = make_element_handle(
        tag="div",
        bbox={"x": 0, "y": 400, "width": 1280, "height": 250},
        el_id="pricing-section",
    )

    page = make_mock_page({
        'div[class*="pricing"]': [pricing],
    })
    sections = await extract_sections(page)
    # At least one section found (the pricing div).
    assert len(sections) >= 1


@pytest.mark.asyncio
async def test_empty_page(make_mock_page):
    """An empty page returns no sections."""
    page = make_mock_page()
    sections = await extract_sections(page)
    assert sections == []


@pytest.mark.asyncio
async def test_index_assignment(make_element_handle, make_mock_page):
    """Sections are assigned sequential indices after sorting."""
    top = make_element_handle(
        tag="section",
        bbox={"x": 0, "y": 0, "width": 1280, "height": 200},
        el_id="top",
    )
    bottom = make_element_handle(
        tag="section",
        bbox={"x": 0, "y": 500, "width": 1280, "height": 200},
        el_id="bottom",
    )

    page = make_mock_page({"section": [bottom, top]})  # reversed order
    sections = await extract_sections(page)

    for i, sec in enumerate(sections):
        assert sec.index == i


# ---------------------------------------------------------------------------
# New tests for ancestor climbing, overlap merge, guardrails, keywords
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_ancestor_climbing():
    """Ancestor climbing finds a container >= 250px when parent is too small."""
    # Build a chain: heading -> parent(60px) -> grandparent(100px) -> great-grandparent(300px)
    heading = AsyncMock()
    heading.bounding_box = AsyncMock(return_value={"x": 0, "y": 100, "width": 500, "height": 40})

    # Parent: 60px, too small
    parent_el = AsyncMock()
    parent_el.bounding_box = AsyncMock(return_value={"x": 0, "y": 80, "width": 500, "height": 60})
    parent_el.evaluate = AsyncMock(return_value="div")
    parent_handle = AsyncMock()
    parent_handle.as_element = MagicMock(return_value=parent_el)

    # Grandparent: 100px, still too small
    grandparent_el = AsyncMock()
    grandparent_el.bounding_box = AsyncMock(return_value={"x": 0, "y": 50, "width": 600, "height": 100})
    grandparent_el.evaluate = AsyncMock(return_value="div")
    grandparent_handle = AsyncMock()
    grandparent_handle.as_element = MagicMock(return_value=grandparent_el)

    # Great-grandparent: 300px, big enough
    great_gp_el = AsyncMock()
    great_gp_el.bounding_box = AsyncMock(return_value={"x": 0, "y": 10, "width": 800, "height": 300})
    great_gp_el.evaluate = AsyncMock(return_value="div")
    great_gp_handle = AsyncMock()
    great_gp_handle.as_element = MagicMock(return_value=great_gp_el)

    heading.evaluate_handle = AsyncMock(return_value=parent_handle)
    parent_handle.evaluate_handle = AsyncMock(return_value=grandparent_handle)
    grandparent_handle.evaluate_handle = AsyncMock(return_value=great_gp_handle)

    ancestor_el, ancestor_bbox = await _find_section_ancestor(heading, min_height=250)
    assert ancestor_bbox["height"] == 300


@pytest.mark.asyncio
async def test_ancestor_climbing_stops_at_semantic():
    """Ancestor climbing stops at a semantic container even if it's small."""
    heading = AsyncMock()
    heading.bounding_box = AsyncMock(return_value={"x": 0, "y": 100, "width": 500, "height": 40})

    # Parent is a <section> element (semantic container) but only 80px tall
    parent_el = AsyncMock()
    parent_el.bounding_box = AsyncMock(return_value={"x": 0, "y": 80, "width": 500, "height": 80})
    parent_el.evaluate = AsyncMock(return_value="section")
    parent_handle = AsyncMock()
    parent_handle.as_element = MagicMock(return_value=parent_el)

    heading.evaluate_handle = AsyncMock(return_value=parent_handle)

    ancestor_el, ancestor_bbox = await _find_section_ancestor(heading, min_height=250)
    assert ancestor_bbox["height"] == 80  # Stopped at semantic container


def test_overlap_merge():
    """Two sections overlapping by >50% of the smaller should merge."""
    sec1 = Section(
        name="Hero Section",
        bbox=BoundingBox(x=0, y=0, width=1280, height=400),
        index=0,
    )
    sec2 = Section(
        name="Intro",
        bbox=BoundingBox(x=0, y=100, width=1280, height=350),
        index=1,
    )
    # sec2 area = 1280*350 = 448000
    # overlap region: y=100..400, so 300*1280 = 384000
    # 384000 / 448000 ≈ 0.857 > 0.5

    result = _merge_overlapping_sections([sec1, sec2])
    assert len(result) == 1
    # Merged bbox should encompass both
    assert result[0].bbox.y == 0
    assert result[0].bbox.y2 == 450  # max(400, 450)


def test_overlap_merge_keeps_nested_sections():
    """A section nested inside a much larger one (a card in a pricing section, a page wrapper) is kept."""
    wrapper = Section(name="top", bbox=BoundingBox(x=0, y=0, width=1280, height=3000), index=0)
    pricing = Section(name="programs", bbox=BoundingBox(x=0, y=800, width=1280, height=900), index=1)
    card = Section(name="Starter Plan", bbox=BoundingBox(x=100, y=900, width=300, height=500), index=2)
    result = _merge_overlapping_sections([wrapper, pricing, card])
    assert len(result) == 3


def test_overlap_merge_no_overlap():
    """Non-overlapping sections are not merged."""
    sec1 = Section(
        name="Top",
        bbox=BoundingBox(x=0, y=0, width=1280, height=200),
        index=0,
    )
    sec2 = Section(
        name="Bottom",
        bbox=BoundingBox(x=0, y=500, width=1280, height=200),
        index=1,
    )
    result = _merge_overlapping_sections([sec1, sec2])
    assert len(result) == 2


def test_max_section_cap():
    """Sections exceeding max count are merged down to the cap."""
    sections = [
        Section(
            name=f"Section {i}",
            bbox=BoundingBox(x=0, y=i * 200, width=1280, height=180),
            index=i,
        )
        for i in range(20)
    ]
    result = _cap_sections(sections, max_count=15)
    assert len(result) <= 15


def test_max_section_cap_no_op():
    """Sections at or below max count are untouched."""
    sections = [
        Section(
            name=f"Section {i}",
            bbox=BoundingBox(x=0, y=i * 300, width=1280, height=250),
            index=i,
        )
        for i in range(10)
    ]
    result = _cap_sections(sections, max_count=15)
    assert len(result) == 10


@pytest.mark.asyncio
async def test_whop_keywords(make_element_handle, make_mock_page):
    """New Whop-specific keywords like membership and community are detected."""
    membership = make_element_handle(
        tag="div",
        bbox={"x": 0, "y": 400, "width": 1280, "height": 250},
        el_id="membership-section",
    )

    page = make_mock_page({
        'div[id*="membership"]': [membership],
    })
    sections = await extract_sections(page)
    assert len(sections) >= 1
    assert any("membership" in s.name.lower() for s in sections)


@pytest.mark.asyncio
async def test_section_source_tracking(make_element_handle, make_mock_page):
    """Sections track their detection source."""
    semantic = make_element_handle(
        tag="section",
        bbox={"x": 0, "y": 0, "width": 1280, "height": 400},
        el_id="hero",
    )
    page = make_mock_page({"section": [semantic]})
    sections = await extract_sections(page)
    assert len(sections) >= 1
    assert sections[0].source == "dom_semantic"
