"""Tests for section extraction."""

from __future__ import annotations

import pytest

from human.capture.models import BoundingBox
from human.capture.sections import extract_sections


@pytest.mark.asyncio
async def test_extract_semantic_sections(make_element_handle, make_mock_page):
    """Semantic elements (section, header, footer) are extracted."""
    header = make_element_handle(
        tag="header",
        bbox={"x": 0, "y": 0, "width": 1280, "height": 100},
        aria_label="Site Header",
    )
    section = make_element_handle(
        tag="section",
        bbox={"x": 0, "y": 100, "width": 1280, "height": 400},
        el_id="hero",
    )
    footer = make_element_handle(
        tag="footer",
        bbox={"x": 0, "y": 500, "width": 1280, "height": 80},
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
    """Sections smaller than 50px height are filtered out."""
    tiny = make_element_handle(
        tag="section",
        bbox={"x": 0, "y": 0, "width": 1280, "height": 30},
        el_id="tiny",
    )
    normal = make_element_handle(
        tag="section",
        bbox={"x": 0, "y": 50, "width": 1280, "height": 200},
        el_id="normal",
    )

    page = make_mock_page({"section": [tiny, normal]})
    sections = await extract_sections(page)

    heights = [s.bbox.height for s in sections]
    assert 30 not in heights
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
