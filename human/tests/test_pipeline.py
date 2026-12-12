"""Integration test for the full capture pipeline."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from PIL import Image

from human.capture.models import BoundingBox, CaptureResult
from human.capture.pipeline import capture_page


def _make_mock_browser_context(output_dir: Path):
    """Create mocks for browser_context that produce realistic outputs."""
    page = AsyncMock()

    # --- goto ---
    page.goto = AsyncMock()

    # --- query_selector_all: return a section and a button ---
    section_handle = AsyncMock()
    section_handle.bounding_box = AsyncMock(
        return_value={"x": 0, "y": 0, "width": 1280, "height": 400}
    )
    section_handle.get_attribute = AsyncMock(
        side_effect=lambda attr: "hero" if attr == "id" else None
    )
    section_handle.inner_text = AsyncMock(return_value="Hero Section")
    parent_handle = AsyncMock()
    parent_el = AsyncMock()
    parent_el.bounding_box = AsyncMock(
        return_value={"x": 0, "y": 0, "width": 1280, "height": 400}
    )
    parent_handle.as_element = MagicMock(return_value=parent_el)
    section_handle.evaluate_handle = AsyncMock(return_value=parent_handle)

    button_handle = AsyncMock()
    button_handle.bounding_box = AsyncMock(
        return_value={"x": 500, "y": 200, "width": 120, "height": 40}
    )
    button_handle.inner_text = AsyncMock(return_value="Buy Now")
    button_handle.get_attribute = AsyncMock(return_value=None)
    button_handle.evaluate = AsyncMock(return_value="button")

    async def query_all(selector: str):
        if selector == "section":
            return [section_handle]
        if selector == 'button, a, [role="button"], input[type="submit"], [data-cta]':
            return [button_handle]
        return []

    page.query_selector_all = AsyncMock(side_effect=query_all)

    # --- evaluate (for scroll) ---
    scroll_call = 0

    async def mock_evaluate(expr: str):
        nonlocal scroll_call
        if "scrollHeight" in expr:
            return 1200
        if "innerHeight" in expr:
            return 800
        if "scrollY" in expr:
            scroll_call += 1
            return min((scroll_call - 1) * 100, 400)
        return None

    page.evaluate = AsyncMock(side_effect=mock_evaluate)
    page.wait_for_timeout = AsyncMock()
    page.video = None

    # --- screenshot: create a real image ---
    async def mock_screenshot(**kwargs):
        path = kwargs.get("path")
        if path:
            img = Image.new("RGB", (1280, 1200), color=(200, 200, 200))
            img.save(path)

    page.screenshot = AsyncMock(side_effect=mock_screenshot)

    browser = AsyncMock()
    context = AsyncMock()
    context.new_page = AsyncMock(return_value=page)
    browser.new_context = AsyncMock(return_value=context)

    return browser, page


@pytest.mark.asyncio
async def test_capture_page_full_flow(output_dir: Path):
    """The full pipeline runs and produces a CaptureResult."""
    browser, page = _make_mock_browser_context(output_dir)

    async def _browser_ctx(*args, **kwargs):
        class _Ctx:
            async def __aenter__(self_inner):
                return browser, page

            async def __aexit__(self_inner, *exc):
                pass

        return _Ctx()

    with patch("human.capture.pipeline.browser_context") as mock_bc:
        # Make browser_context return our mock as an async context manager.
        ctx_manager = AsyncMock()
        ctx_manager.__aenter__ = AsyncMock(return_value=(browser, page))
        ctx_manager.__aexit__ = AsyncMock(return_value=False)
        mock_bc.return_value = ctx_manager

        # Patch d1 to avoid API calls.
        with patch.dict("os.environ", {}, clear=True):
            result = await capture_page(
                url="https://example.com/store",
                output_dir=output_dir,
            )

    assert isinstance(result, CaptureResult)
    assert result.url == "https://example.com/store"
    assert result.screenshot_path.exists()
    assert len(result.scroll_log) > 0


@pytest.mark.asyncio
async def test_capture_page_with_store_id(output_dir: Path):
    """When store_id is given, Whop enrichment is called (and skipped gracefully)."""
    browser, page = _make_mock_browser_context(output_dir)

    with patch("human.capture.pipeline.browser_context") as mock_bc:
        ctx_manager = AsyncMock()
        ctx_manager.__aenter__ = AsyncMock(return_value=(browser, page))
        ctx_manager.__aexit__ = AsyncMock(return_value=False)
        mock_bc.return_value = ctx_manager

        with patch.dict("os.environ", {}, clear=True):
            result = await capture_page(
                url="https://example.com/store",
                output_dir=output_dir,
                store_id="store_123",
            )

    # Pipeline completes without error even without API keys.
    assert isinstance(result, CaptureResult)
    # Elements should have been classified with defaults.
    for el in result.elements:
        assert el.source in ("detected", "d1_classified", "d1_decision", "d1_ensemble", "whop_funnel")
