"""Shared pytest fixtures for the capture test suite."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from human.capture.models import BoundingBox, Section, SectionCrop


# ---------------------------------------------------------------------------
# Event-loop fixture for pytest-asyncio
# ---------------------------------------------------------------------------

@pytest.fixture(scope="session")
def event_loop():
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


# ---------------------------------------------------------------------------
# Sample HTML
# ---------------------------------------------------------------------------

SAMPLE_HTML = """\
<!DOCTYPE html>
<html>
<head><title>Test Store</title></head>
<body>
  <header id="top-header">
    <nav><a href="/">Home</a></nav>
    <h1>Welcome to Test Store</h1>
  </header>
  <main>
    <section class="hero" aria-label="Hero">
      <h2>The Best Product Ever</h2>
      <p>Buy now and change your life.</p>
      <a href="/checkout/plan_123" data-cta="true">Get Started</a>
      <button>Learn More</button>
    </section>
    <section id="features">
      <h2>Features</h2>
      <div class="feature-card"><p>Feature 1</p></div>
      <div class="feature-card"><p>Feature 2</p></div>
    </section>
    <div class="pricing" id="pricing-block">
      <h2>Pricing</h2>
      <a href="/checkout/plan_456">$19/mo</a>
      <a href="/checkout/plan_789">$49/mo</a>
      <input type="submit" value="Subscribe Now" />
    </div>
    <section class="testimonials">
      <h3>What People Say</h3>
      <p>"Amazing!" — Jane</p>
    </section>
    <div class="faq">
      <h3>FAQ</h3>
      <p>Q: Is it good? A: Yes.</p>
    </div>
  </main>
  <footer>
    <p>Copyright 2026</p>
    <a href="/terms">Terms</a>
  </footer>
</body>
</html>
"""


@pytest.fixture
def sample_html() -> str:
    return SAMPLE_HTML


# ---------------------------------------------------------------------------
# Temporary output directory
# ---------------------------------------------------------------------------

@pytest.fixture
def output_dir(tmp_path: Path) -> Path:
    d = tmp_path / "capture_output"
    d.mkdir()
    return d


# ---------------------------------------------------------------------------
# Mock Playwright page
# ---------------------------------------------------------------------------

def _make_element_handle(
    tag: str = "button",
    text: str = "Click me",
    href: str | None = None,
    bbox: dict[str, float] | None = None,
    aria_label: str | None = None,
    el_id: str | None = None,
    el_class: str | None = None,
    value: str | None = None,
) -> MagicMock:
    """Create a mock Playwright ElementHandle."""
    bbox = bbox or {"x": 100, "y": 100, "width": 200, "height": 40}
    handle = AsyncMock()
    handle.bounding_box = AsyncMock(return_value=bbox)
    handle.inner_text = AsyncMock(return_value=text)
    handle.get_attribute = AsyncMock(
        side_effect=lambda attr: {
            "href": href,
            "aria-label": aria_label,
            "id": el_id,
            "class": el_class,
            "value": value,
        }.get(attr)
    )
    handle.evaluate = AsyncMock(return_value=tag)
    # For heading parent evaluation
    parent_handle = AsyncMock()
    parent_el = AsyncMock()
    parent_el.bounding_box = AsyncMock(return_value=bbox)
    parent_handle.as_element = MagicMock(return_value=parent_el)
    handle.evaluate_handle = AsyncMock(return_value=parent_handle)
    return handle


def _make_mock_page(elements_by_selector: dict[str, list[MagicMock]] | None = None) -> AsyncMock:
    """Create a mock Playwright Page.

    *elements_by_selector* maps CSS selectors to lists of element handles.
    """
    page = AsyncMock()
    elements_by_selector = elements_by_selector or {}

    async def _query_all(selector: str) -> list[MagicMock]:
        return elements_by_selector.get(selector, [])

    page.query_selector_all = AsyncMock(side_effect=_query_all)
    page.goto = AsyncMock()
    page.evaluate = AsyncMock(return_value=0)
    page.wait_for_timeout = AsyncMock()
    page.screenshot = AsyncMock()
    page.video = None
    return page


@pytest.fixture
def mock_page() -> AsyncMock:
    """A bare mock page with no elements."""
    return _make_mock_page()


@pytest.fixture
def make_element_handle():
    """Factory fixture to create mock element handles."""
    return _make_element_handle


@pytest.fixture
def make_mock_page():
    """Factory fixture to create mock pages with specific elements."""
    return _make_mock_page


# ---------------------------------------------------------------------------
# Sample sections and crops for enrichment/classification tests
# ---------------------------------------------------------------------------

@pytest.fixture
def sample_sections() -> list[Section]:
    return [
        Section(name="Hero", bbox=BoundingBox(x=0, y=0, width=1280, height=400), index=0),
        Section(name="Features", bbox=BoundingBox(x=0, y=400, width=1280, height=300), index=1),
        Section(name="Pricing", bbox=BoundingBox(x=0, y=700, width=1280, height=350), index=2),
    ]


@pytest.fixture
def sample_crops(output_dir: Path, sample_sections: list[Section]) -> list[SectionCrop]:
    """Create sample crop image files and return SectionCrop objects."""
    from PIL import Image

    crops_dir = output_dir / "crops"
    crops_dir.mkdir(exist_ok=True)
    result: list[SectionCrop] = []
    for sec in sample_sections:
        path = crops_dir / f"crop_{sec.index:03d}.png"
        img = Image.new("RGB", (240, 320), color=(200, 200, 200))
        img.save(path)
        result.append(
            SectionCrop(
                crop_path=path,
                section_idx=sec.index,
                original_bbox=sec.bbox,
                scale_x=240 / sec.bbox.width,
                scale_y=320 / sec.bbox.height,
            )
        )
    return result
