"""Tests for scroll recording."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from human.capture.scroll import smooth_scroll


@pytest.mark.asyncio
async def test_scroll_log_populated(output_dir: Path):
    """Scroll log has entries with increasing timestamps."""
    page = AsyncMock()

    call_count = 0

    async def mock_evaluate(expr: str):
        nonlocal call_count
        if "scrollHeight" in expr:
            return 2000
        if "innerHeight" in expr:
            return 800
        if "scrollY" in expr:
            call_count += 1
            return min((call_count - 1) * 200, 1200)
        # scrollTo calls
        return None

    page.evaluate = AsyncMock(side_effect=mock_evaluate)
    page.wait_for_timeout = AsyncMock()
    page.video = None

    scroll_log, video_path = await smooth_scroll(page, output_dir)

    assert len(scroll_log) > 0
    # Timestamps should be non-negative and non-decreasing.
    for i in range(1, len(scroll_log)):
        assert scroll_log[i].timestamp_ms >= scroll_log[i - 1].timestamp_ms


@pytest.mark.asyncio
async def test_non_scrollable_page(output_dir: Path):
    """A page that fits in one viewport returns a single entry."""
    page = AsyncMock()

    async def mock_evaluate(expr: str):
        if "scrollHeight" in expr:
            return 600
        if "innerHeight" in expr:
            return 800
        return 0

    page.evaluate = AsyncMock(side_effect=mock_evaluate)
    page.wait_for_timeout = AsyncMock()
    page.video = None

    scroll_log, video_path = await smooth_scroll(page, output_dir)

    assert len(scroll_log) == 1
    assert scroll_log[0].scroll_y == 0.0
    assert video_path is None


@pytest.mark.asyncio
async def test_video_path_none_when_no_video(output_dir: Path):
    """video_path is None when page.video is not available."""
    page = AsyncMock()

    async def mock_evaluate(expr: str):
        if "scrollHeight" in expr:
            return 2000
        if "innerHeight" in expr:
            return 800
        if "scrollY" in expr:
            return 0
        return None

    page.evaluate = AsyncMock(side_effect=mock_evaluate)
    page.wait_for_timeout = AsyncMock()
    page.video = None

    _, video_path = await smooth_scroll(page, output_dir)
    assert video_path is None
