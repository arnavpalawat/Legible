"""Browser connection: String stealth browser (CDP) with local Chromium fallback.

Usage::

    async with browser_context(headless=True) as (browser, page):
        await page.goto("https://example.com")
        ...
"""

from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from playwright.async_api import Browser, Page, async_playwright

logger = logging.getLogger(__name__)

STRING_CDP_URL = "wss://request.usestring.ai/v1/wss"


def _string_api_key() -> str | None:
    """Return the String API key from the environment, or None."""
    return os.environ.get("STRING_API_KEY")


@asynccontextmanager
async def browser_context(
    headless: bool = True,
) -> AsyncGenerator[tuple[Browser, Page], None]:
    """Yield ``(browser, page)`` connected via String CDP or local Chromium.

    String is preferred when ``STRING_API_KEY`` is set.  If the key is missing
    or connection fails, we fall back to a local Chromium instance so that
    development and testing can proceed without String credentials.

    The browser and all pages are closed on exit.
    """
    pw = await async_playwright().start()
    browser: Browser | None = None

    api_key = _string_api_key()
    if api_key:
        try:
            browser = await pw.chromium.connect_over_cdp(
                STRING_CDP_URL,
                headers={"Authorization": f"Bearer {api_key}"},
            )
            logger.info("Connected to String stealth browser via CDP.")
        except Exception:
            logger.warning(
                "Failed to connect to String; falling back to local Chromium.",
                exc_info=True,
            )
            browser = None

    if browser is None:
        browser = await pw.chromium.launch(headless=headless)
        logger.info("Launched local Chromium (headless=%s).", headless)

    try:
        context = await browser.new_context(
            viewport={"width": 1280, "height": 800},
            user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
        )
        page = await context.new_page()
        yield browser, page
    finally:
        await browser.close()
        await pw.stop()
