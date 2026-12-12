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
            return min((call_count - 1) * 100, 1200)
        if "getComputedStyle" in expr:
            return 0
        # scrollTo calls
        return None

    page.evaluate = AsyncMock(side_effect=mock_evaluate)
    page.wait_for_timeout = AsyncMock()
    page.video = None

    scroll_log, video_path, sticky_px = await smooth_scroll(page, output_dir)

    assert len(scroll_log) > 0
    # Timestamps should be non-negative and non-decreasing.
    for i in range(1, len(scroll_log)):
        assert scroll_log[i].timestamp_ms >= scroll_log[i - 1].timestamp_ms


@pytest.mark.asyncio
async def test_scroll_log_has_scroll_height(output_dir: Path):
    """Each scroll entry should have scroll_height populated."""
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
            return min((call_count - 1) * 100, 1200)
        if "getComputedStyle" in expr:
            return 0
        return None

    page.evaluate = AsyncMock(side_effect=mock_evaluate)
    page.wait_for_timeout = AsyncMock()
    page.video = None

    scroll_log, _, _ = await smooth_scroll(page, output_dir)

    for entry in scroll_log:
        assert entry.scroll_height is not None
        assert entry.scroll_height == 2000


@pytest.mark.asyncio
async def test_20hz_sampling_produces_more_entries(output_dir: Path):
    """At 20Hz (50ms intervals), scroll log should have ~2x entries vs 10Hz."""
    page = AsyncMock()

    call_count = 0
    max_scroll = 1200  # 2000 - 800

    async def mock_evaluate(expr: str):
        nonlocal call_count
        if "scrollHeight" in expr:
            return 2000
        if "innerHeight" in expr:
            return 800
        if "scrollY" in expr:
            call_count += 1
            return min((call_count - 1) * 50, max_scroll)
        if "getComputedStyle" in expr:
            return 0
        return None

    page.evaluate = AsyncMock(side_effect=mock_evaluate)
    page.wait_for_timeout = AsyncMock()
    page.video = None

    scroll_log, _, _ = await smooth_scroll(page, output_dir)

    # At 200 px/s and 1200 px, duration = 6s. At 50ms intervals = 120 steps + 1.
    # We should have significantly more than 12 entries (which would be 10Hz for 6s).
    assert len(scroll_log) > 20


@pytest.mark.asyncio
async def test_non_scrollable_page(output_dir: Path):
    """A page that fits in one viewport returns a single entry."""
    page = AsyncMock()

    async def mock_evaluate(expr: str):
        if "scrollHeight" in expr:
            return 600
        if "innerHeight" in expr:
            return 800
        if "getComputedStyle" in expr:
            return 0
        return 0

    page.evaluate = AsyncMock(side_effect=mock_evaluate)
    page.wait_for_timeout = AsyncMock()
    page.video = None

    scroll_log, video_path, sticky_px = await smooth_scroll(page, output_dir)

    assert len(scroll_log) == 1
    assert scroll_log[0].scroll_y == 0.0
    assert scroll_log[0].scroll_height == 600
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
        if "getComputedStyle" in expr:
            return 0
        return None

    page.evaluate = AsyncMock(side_effect=mock_evaluate)
    page.wait_for_timeout = AsyncMock()
    page.video = None

    _, video_path, _ = await smooth_scroll(page, output_dir)
    assert video_path is None


@pytest.mark.asyncio
async def test_sticky_header_returned(output_dir: Path):
    """Sticky header detection returns a height value."""
    page = AsyncMock()

    async def mock_evaluate(expr: str):
        if "scrollHeight" in expr:
            return 600
        if "innerHeight" in expr:
            return 800
        if "getComputedStyle" in expr:
            return 60  # simulated sticky header height
        return 0

    page.evaluate = AsyncMock(side_effect=mock_evaluate)
    page.wait_for_timeout = AsyncMock()
    page.video = None

    _, _, sticky_px = await smooth_scroll(page, output_dir)
    assert sticky_px == 60
