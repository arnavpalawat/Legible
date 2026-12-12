"""Scroll strategies for page capture."""

from __future__ import annotations

import asyncio
import logging
import time

from ..config import PAUSE_DURATION_SEC, SCROLL_LOG_INTERVAL_MS, SCROLL_SPEED_PX_PER_SEC
from ..utils import ScrollEntry

logger = logging.getLogger(__name__)


async def smooth_scroll(
    page,
    speed_px_per_sec: float = SCROLL_SPEED_PX_PER_SEC,
    pause_sec: float = PAUSE_DURATION_SEC,
    log_interval_ms: float = SCROLL_LOG_INTERVAL_MS,
) -> list[ScrollEntry]:
    """Smooth-scroll the page from top to bottom, recording scroll positions.

    Args:
        page: Playwright Page object.
        speed_px_per_sec: Scroll speed in pixels per second.
        pause_sec: Pause duration at detected section boundaries.
        log_interval_ms: How often to record scroll position.

    Returns:
        List of ScrollEntry(timestamp_ms, scroll_y) for the entire scroll.
    """
    scroll_log: list[ScrollEntry] = []

    # Get page dimensions
    page_height = await page.evaluate("document.documentElement.scrollHeight")
    viewport_height = await page.evaluate("window.innerHeight")
    max_scroll = page_height - viewport_height

    if max_scroll <= 0:
        logger.info("Page fits in viewport, no scrolling needed.")
        scroll_log.append(ScrollEntry(timestamp_ms=0, scroll_y=0))
        return scroll_log

    # Detect section boundaries for pausing
    section_tops = await page.evaluate("""() => {
        const selectors = 'section, [role="region"], main > div, article, header, footer';
        const elements = document.querySelectorAll(selectors);
        return Array.from(elements).map(el => el.getBoundingClientRect().top + window.scrollY);
    }""")
    section_tops = sorted(set(int(t) for t in section_tops if 0 < t < max_scroll))

    # Scroll to top first
    await page.evaluate("window.scrollTo(0, 0)")
    await asyncio.sleep(0.5)

    start_time = time.monotonic()
    step_px = max(1, int(speed_px_per_sec * (log_interval_ms / 1000)))
    current_y = 0

    logger.info(
        "Scrolling %dpx at %dpx/s (page height: %dpx, %d section boundaries)",
        max_scroll,
        speed_px_per_sec,
        page_height,
        len(section_tops),
    )

    while current_y < max_scroll:
        elapsed_ms = (time.monotonic() - start_time) * 1000
        scroll_log.append(ScrollEntry(timestamp_ms=elapsed_ms, scroll_y=current_y))

        # Check if we're at a section boundary (within step_px tolerance)
        at_boundary = any(abs(current_y - top) < step_px for top in section_tops)
        if at_boundary:
            await asyncio.sleep(pause_sec)
            # Update elapsed time after pause
            elapsed_ms = (time.monotonic() - start_time) * 1000
            scroll_log.append(ScrollEntry(timestamp_ms=elapsed_ms, scroll_y=current_y))

        current_y = min(current_y + step_px, max_scroll)
        await page.evaluate(f"window.scrollTo(0, {current_y})")
        await asyncio.sleep(log_interval_ms / 1000)

    # Final entry
    elapsed_ms = (time.monotonic() - start_time) * 1000
    scroll_log.append(ScrollEntry(timestamp_ms=elapsed_ms, scroll_y=current_y))

    logger.info(
        "Scroll complete: %d entries over %.1fs",
        len(scroll_log),
        elapsed_ms / 1000,
    )
    return scroll_log
