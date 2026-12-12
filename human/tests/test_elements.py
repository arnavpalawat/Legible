"""Tests for interactive element extraction."""

from __future__ import annotations

import pytest

from human.capture.elements import extract_interactive_elements
from human.capture.models import BoundingBox, Section


@pytest.mark.asyncio
async def test_extracts_buttons_and_links(make_element_handle, make_mock_page):
    """Buttons and links are extracted with correct fields."""
    btn = make_element_handle(
        tag="button",
        text="Buy Now",
        bbox={"x": 100, "y": 150, "width": 120, "height": 40},
    )
    link = make_element_handle(
        tag="a",
        text="Learn More",
        href="/learn",
        bbox={"x": 300, "y": 150, "width": 100, "height": 30},
    )

    selector = 'button, a, [role="button"], input[type="submit"], [data-cta]'
    page = make_mock_page({selector: [btn, link]})

    sections = [
        Section(name="Hero", bbox=BoundingBox(x=0, y=0, width=1280, height=400), index=0),
    ]
    elements = await extract_interactive_elements(page, sections)

    assert len(elements) == 2
    assert elements[0].tag == "button"
    assert elements[0].text == "Buy Now"
    assert elements[1].tag == "a"
    assert elements[1].href == "/learn"


@pytest.mark.asyncio
async def test_maps_to_correct_section(make_element_handle, make_mock_page):
    """Elements are mapped to the section they overlap most."""
    btn = make_element_handle(
        tag="button",
        text="Pricing CTA",
        bbox={"x": 500, "y": 750, "width": 120, "height": 40},
    )

    selector = 'button, a, [role="button"], input[type="submit"], [data-cta]'
    page = make_mock_page({selector: [btn]})

    sections = [
        Section(name="Hero", bbox=BoundingBox(x=0, y=0, width=1280, height=400), index=0),
        Section(name="Pricing", bbox=BoundingBox(x=0, y=700, width=1280, height=300), index=1),
    ]

    elements = await extract_interactive_elements(page, sections)
    assert len(elements) == 1
    assert elements[0].section_idx == 1  # Pricing section


@pytest.mark.asyncio
async def test_skips_invisible_elements(make_element_handle, make_mock_page):
    """Zero-area elements are skipped."""
    invisible = make_element_handle(
        tag="button",
        text="Hidden",
        bbox={"x": 0, "y": 0, "width": 0, "height": 0},
    )

    selector = 'button, a, [role="button"], input[type="submit"], [data-cta]'
    page = make_mock_page({selector: [invisible]})

    elements = await extract_interactive_elements(page, [])
    assert len(elements) == 0


@pytest.mark.asyncio
async def test_skips_no_bbox_elements(make_element_handle, make_mock_page):
    """Elements with no bounding box (not rendered) are skipped."""
    from unittest.mock import AsyncMock

    el = make_element_handle(tag="button", text="Ghost")
    el.bounding_box = AsyncMock(return_value=None)

    selector = 'button, a, [role="button"], input[type="submit"], [data-cta]'
    page = make_mock_page({selector: [el]})

    elements = await extract_interactive_elements(page, [])
    assert len(elements) == 0


@pytest.mark.asyncio
async def test_defaults(make_element_handle, make_mock_page):
    """Extracted elements start with source=detected and zero scores."""
    btn = make_element_handle(tag="button", text="OK")

    selector = 'button, a, [role="button"], input[type="submit"], [data-cta]'
    page = make_mock_page({selector: [btn]})

    elements = await extract_interactive_elements(page, [])
    assert elements[0].source == "detected"
    assert elements[0].importance_prob == 0.0
    assert elements[0].conversion_score == 0


@pytest.mark.asyncio
async def test_no_sections(make_element_handle, make_mock_page):
    """With no sections, elements get section_idx=None."""
    btn = make_element_handle(tag="button", text="OK")

    selector = 'button, a, [role="button"], input[type="submit"], [data-cta]'
    page = make_mock_page({selector: [btn]})

    elements = await extract_interactive_elements(page, [])
    assert elements[0].section_idx is None
