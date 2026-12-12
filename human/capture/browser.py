"""Playwright-based page capture with video recording."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from ..config import DEFAULT_VIEWPORT, NETWORK_IDLE_TIMEOUT_MS
from ..utils import CaptureResult, Section
from .metadata import extract_sections
from .scroller import smooth_scroll

logger = logging.getLogger(__name__)


async def capture_page(
    url: str,
    output_dir: str | Path,
    viewport: tuple[int, int] = DEFAULT_VIEWPORT,
) -> CaptureResult:
    """Capture a page as a scroll video with metadata.

    Launches headless Chromium, navigates to the URL, records a scroll
    video, extracts DOM sections, and captures a full-page screenshot.

    Args:
        url: The page URL to capture.
        output_dir: Directory to save artifacts.
        viewport: Browser viewport size (width, height).

    Returns:
        CaptureResult with paths to video, screenshot, scroll log, and sections.
    """
    from playwright.async_api import async_playwright

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    video_dir = output_dir / "videos"
    video_dir.mkdir(exist_ok=True)

    logger.info("Capturing %s at %dx%d...", url, *viewport)

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(
            viewport={"width": viewport[0], "height": viewport[1]},
            record_video_dir=str(video_dir),
            record_video_size={"width": viewport[0], "height": viewport[1]},
        )
        page = await context.new_page()

        # Navigate and wait for content
        try:
            await page.goto(url, wait_until="networkidle", timeout=NETWORK_IDLE_TIMEOUT_MS)
        except Exception:
            logger.warning("networkidle timeout, proceeding with domcontentloaded")
            await page.goto(url, wait_until="domcontentloaded", timeout=NETWORK_IDLE_TIMEOUT_MS)

        # Wait a moment for any late-loading content
        await asyncio.sleep(2)

        # Extract DOM sections before scrolling (while at top)
        sections = await extract_sections(page)
        logger.info("Detected %d sections", len(sections))

        # Take full-page screenshot
        screenshot_path = output_dir / "screenshot.png"
        await page.screenshot(path=str(screenshot_path), full_page=True)
        logger.info("Full-page screenshot saved to %s", screenshot_path)

        # Scroll and record
        scroll_log = await smooth_scroll(page)

        # Close to finalize video
        await context.close()
        await browser.close()

    # Find the recorded video file (Playwright names it automatically)
    video_files = list(video_dir.glob("*.webm"))
    if not video_files:
        raise RuntimeError("No video file recorded by Playwright")
    video_path = video_files[0]
    logger.info("Video recorded: %s", video_path)

    result = CaptureResult(
        video_path=video_path,
        screenshot_path=screenshot_path,
        scroll_log=scroll_log,
        sections=sections,
    )
    result.save_metadata(output_dir)

    return result


def capture_page_sync(
    url: str,
    output_dir: str | Path,
    viewport: tuple[int, int] = DEFAULT_VIEWPORT,
) -> CaptureResult:
    """Synchronous wrapper for capture_page."""
    return asyncio.run(capture_page(url, output_dir, viewport))
