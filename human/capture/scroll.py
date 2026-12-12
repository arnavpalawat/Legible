"""Scroll recording: smooth-scroll the page while capturing video + scroll log.

Scrolls from top to bottom at ~200 px/s, logging ``{timestamp_ms, scroll_y}``
every 100 ms.  The video is saved as WebM via Playwright's built-in recording
or via CDP ``Page.startScreencast`` as a fallback.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path

from playwright.async_api import Page

from human.capture.models import ScrollEntry

logger = logging.getLogger(__name__)

SCROLL_SPEED_PX_PER_SEC = 200
LOG_INTERVAL_MS = 100


async def smooth_scroll(
    page: Page,
    output_dir: Path,
) -> tuple[list[ScrollEntry], Path | None]:
    """Scroll the page top-to-bottom and return ``(scroll_log, video_path)``.

    *video_path* may be ``None`` if video recording is not available (e.g.
    remote CDP without video support).  The scroll log is always populated.
    """
    scroll_log: list[ScrollEntry] = []

    # Ensure we're at the top.
    await page.evaluate("window.scrollTo(0, 0)")
    await page.wait_for_timeout(200)

    # Get total scrollable height.
    total_height: float = await page.evaluate(
        "() => document.documentElement.scrollHeight"
    )
    viewport_height: float = await page.evaluate("() => window.innerHeight")
    max_scroll = total_height - viewport_height

    if max_scroll <= 0:
        logger.info("Page is not scrollable (height=%d, viewport=%d).", total_height, viewport_height)
        scroll_log.append(ScrollEntry(timestamp_ms=0, scroll_y=0.0))
        return scroll_log, None

    # Calculate timing.
    scroll_duration_s = max_scroll / SCROLL_SPEED_PX_PER_SEC
    steps = max(int(scroll_duration_s * 1000 / LOG_INTERVAL_MS), 1)
    step_px = max_scroll / steps

    logger.info(
        "Scrolling %d px over %.1f s (%d steps).",
        int(max_scroll),
        scroll_duration_s,
        steps,
    )

    # Try to start Playwright video recording via context.
    # Playwright records at the context level, so we use a simpler approach:
    # we just capture the scroll log here; the pipeline starts video via
    # the browser context's recordVideo option or CDP screencast.
    video_path: Path | None = None

    start_ms = int(time.monotonic() * 1000)

    for i in range(steps + 1):
        target_y = min(step_px * i, max_scroll)
        await page.evaluate(f"window.scrollTo(0, {target_y})")

        now_ms = int(time.monotonic() * 1000) - start_ms
        current_y: float = await page.evaluate("() => window.scrollY")
        scroll_log.append(ScrollEntry(timestamp_ms=now_ms, scroll_y=current_y))

        if i < steps:
            await page.wait_for_timeout(LOG_INTERVAL_MS)

    # Try to save video from the page (Playwright records to a file).
    try:
        video = page.video
        if video is not None:
            video_dest = output_dir / "video.webm"
            await video.save_as(str(video_dest))
            video_path = video_dest
            logger.info("Saved scroll video to %s.", video_path)
    except Exception:
        logger.debug("Video recording not available; scroll log only.", exc_info=True)

    logger.info("Scroll complete: %d log entries.", len(scroll_log))
    return scroll_log, video_path
