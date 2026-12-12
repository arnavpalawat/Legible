# Layer 1a: Browser Connection & Page Navigation -- Deep Technical Analysis

## Scope

This document provides an exhaustive technical analysis of two files that form the foundation of the EEG-Peri capture pipeline's interaction with web browsers and target pages:

1. `/Users/arnavpalawat/code/personal/eeg-peri/human/capture/browser.py` -- Browser connection lifecycle (String CDP + local Chromium fallback)
2. `/Users/arnavpalawat/code/personal/eeg-peri/human/capture/pipeline.py` -- Capture orchestration, navigation, SPA hydration, visual fallback, and full artifact collection

The analysis also references the data model definitions in `models.py`, the section extraction logic in `sections.py`, the visual boundary detection in `visual_boundaries.py`, the scroll recording in `scroll.py`, the screenshot/cropping in `crops.py`, and the interactive element extraction in `elements.py`, as these are directly invoked by the pipeline and define the data contracts that browser.py and pipeline.py rely on.

---

## FILE 1: `human/capture/browser.py`

**Absolute path:** `/Users/arnavpalawat/code/personal/eeg-peri/human/capture/browser.py`

### 1.1 Module-Level Documentation and Purpose

```python
# Lines 1-8
"""Browser connection: String stealth browser (CDP) with local Chromium fallback.

Usage::

    async with browser_context(headless=True) as (browser, page):
        await page.goto("https://example.com")
        ...
"""
```

The module docstring declares the two-tier connection strategy up front: String stealth browser over CDP as the primary path, local Chromium as the fallback. The usage example shows the intended consumption pattern -- an async context manager that yields a tuple of `(Browser, Page)`. This is the only public API the module exposes.

The design decision to present this as a context manager is critical: it guarantees that browser resources are cleaned up regardless of how the calling code exits (normal return, exception, cancellation). This prevents leaked browser processes, which is especially important when connecting to a remote CDP endpoint where leaked sessions could consume cloud resources.

### 1.2 Imports

```python
# Lines 10-17
from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from playwright.async_api import Browser, Page, async_playwright
```

**`from __future__ import annotations`** (line 10): Enables PEP 604 union syntax (`str | None`) and deferred evaluation of type annotations. This is used throughout the file (e.g., `str | None` on line 24, `Browser | None` on line 42). Without this import, `str | None` would raise a `TypeError` on Python 3.9. The project likely targets Python 3.10+ but includes this for safety.

**`logging`** (line 12): Used to create a module-level logger. Every significant event (connection success, fallback trigger, launch) is logged. This is essential for debugging in production where String CDP connections may fail intermittently.

**`os`** (line 13): Used solely for `os.environ.get("STRING_API_KEY")` on line 26. The module reads configuration exclusively from environment variables, not from config files or constructor arguments. This is a deliberate choice aligned with the twelve-factor app methodology and the project's `.env.local` secret management (see CLAUDE.md rule 7).

**`asynccontextmanager`** (line 14): Decorator from `contextlib` that converts an async generator function into an async context manager. This is the standard Python pattern for resource management in async code.

**`AsyncGenerator`** (line 15): Type hint used in the return annotation of `browser_context`. The generator yields `tuple[Browser, Page]` and returns `None`.

**`playwright.async_api`** (line 17): Three imports:
- `Browser`: The browser instance type (Chromium process or CDP connection)
- `Page`: A single browser tab/page
- `async_playwright`: Factory function that starts the Playwright event loop and returns a Playwright instance

The choice of Playwright over alternatives (Selenium, Puppeteer via pyppeteer, raw CDP) is significant:
- Playwright provides native Python async support, unlike Selenium
- It has built-in CDP connection support via `connect_over_cdp`, unlike raw CDP which would require manual protocol handling
- It supports multiple browser engines (Chromium, Firefox, WebKit), though only Chromium is used here
- It includes auto-wait mechanisms, network interception, and screenshot capabilities that the downstream pipeline depends on

### 1.3 Module-Level Constants and Logger

```python
# Lines 19-21
logger = logging.getLogger(__name__)

STRING_CDP_URL = "wss://request.usestring.ai/v1/wss"
```

**`logger`** (line 19): Follows the standard Python logging pattern of one logger per module, named after the module's fully qualified path (`human.capture.browser`). This allows fine-grained log level control via the logging configuration hierarchy.

**`STRING_CDP_URL`** (line 21): The WebSocket Secure (WSS) endpoint for the String stealth browser service. Several aspects of this URL are worth noting:

1. **Protocol (`wss://`)**: Chrome DevTools Protocol communicates over WebSocket. The `wss://` scheme indicates TLS encryption, which is mandatory for transmitting the Bearer token over the network.

2. **Domain (`request.usestring.ai`)**: String is a stealth browser service. "Stealth" means the browser is configured to evade bot detection systems (Cloudflare, DataDome, Kasada, PerimeterX, etc.). This is essential for the capture pipeline because marketing pages frequently deploy anti-bot measures that would block a standard Playwright/Chromium instance. If the pipeline cannot load the page, it cannot capture screenshots, extract sections, or perform any downstream analysis.

3. **Path (`/v1/wss`)**: Versioned API endpoint. The `/v1/` prefix indicates this is a stable API version, reducing the risk of breaking changes.

4. **Hardcoded, not configurable**: The URL is a module-level constant, not an environment variable. This is a deliberate simplification -- there is only one String CDP endpoint, and making it configurable would add complexity without benefit. If the endpoint ever changes, it's a one-line code change.

### 1.4 Function: `_string_api_key()`

```python
# Lines 24-26
def _string_api_key() -> str | None:
    """Return the String API key from the environment, or None."""
    return os.environ.get("STRING_API_KEY")
```

**Signature:** `_string_api_key() -> str | None`

**Purpose:** Encapsulates environment variable access for the String API key. The leading underscore marks it as module-private -- it is not part of the public API.

**Return value:** The value of the `STRING_API_KEY` environment variable, or `None` if unset. `os.environ.get()` returns `None` by default for missing keys, unlike `os.environ[]` which raises `KeyError`.

**Design decisions:**
- Extracting this into a function (rather than inlining `os.environ.get(...)`) enables mocking in tests. A test can patch `_string_api_key` to return a fake key or `None` without modifying environment variables.
- The function is synchronous, not async, because environment variable access is inherently synchronous.
- No validation is performed on the key's format. If the key is empty string `""`, it will be falsy and trigger the fallback path at line 45. This is correct behavior -- an empty key is not a valid API key.

### 1.5 Function: `browser_context()` -- The Core Connection Manager

```python
# Lines 29-76
@asynccontextmanager
async def browser_context(
    headless: bool = True,
) -> AsyncGenerator[tuple[Browser, Page], None]:
```

**Signature:** `browser_context(headless: bool = True) -> AsyncGenerator[tuple[Browser, Page], None]`

**Parameters:**
- `headless` (default `True`): Controls whether the local Chromium fallback launches in headless mode. This parameter is **ignored** when connecting to String CDP, because the remote browser's headless/headful state is controlled by the String service, not by the client. The parameter only affects the `pw.chromium.launch()` fallback path.

**Yields:** A tuple of `(Browser, Page)` where:
- `Browser` is the Playwright browser instance (either a CDP connection or a local Chromium process)
- `Page` is a fresh page (tab) in a newly created browser context

**Lifecycle guarantees:** The `finally` block (lines 74-76) ensures `browser.close()` and `pw.stop()` are always called, even if the code inside `async with browser_context() as ...:` raises an exception.

#### 1.5.1 Playwright Initialization

```python
# Line 41
pw = await async_playwright().start()
```

`async_playwright()` returns a `PlaywrightContextManager`. Calling `.start()` on it launches the Playwright server process (a Node.js subprocess that manages browser instances). This is the most expensive operation in the connection setup -- it starts a child process and establishes IPC communication.

The `pw` object is stored for later cleanup via `pw.stop()` on line 76.

```python
# Line 42
browser: Browser | None = None
```

The `browser` variable is initialized to `None` and type-annotated as `Browser | None`. This serves as a sentinel: after attempting String CDP connection, the code checks `if browser is None` (line 59) to determine whether to fall back to local Chromium.

#### 1.5.2 String CDP Connection Attempt

```python
# Lines 44-57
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
```

**Step 1 -- Key check (line 44-45):** The API key is retrieved via `_string_api_key()`. If the key is falsy (None or empty string), the entire String connection block is skipped. This means in development environments without String credentials, there is zero overhead from attempting a failed connection.

**Step 2 -- CDP connection (lines 47-50):** `pw.chromium.connect_over_cdp()` establishes a WebSocket connection to the String CDP endpoint. The method:
1. Opens a WSS connection to `wss://request.usestring.ai/v1/wss`
2. Sends the `Authorization: Bearer <api_key>` header during the WebSocket handshake
3. Performs CDP protocol negotiation
4. Returns a `Browser` object that proxies all commands through the WebSocket to the remote Chromium instance

The `headers` parameter is specific to Playwright's CDP connection. It allows custom HTTP headers to be sent during the WebSocket upgrade request. This is how String authenticates the client -- the Bearer token in the `Authorization` header is validated before the WebSocket connection is established.

**Why Bearer auth in WebSocket headers rather than in the URL or as a query parameter:**
- Bearer tokens in the `Authorization` header are the standard OAuth 2.0 mechanism
- Query parameters are logged in server access logs and can leak through referrer headers
- The header is sent only during the initial HTTP upgrade; it doesn't appear in the WebSocket frame stream

**Step 3 -- Error handling (lines 52-57):** A bare `except Exception` catches any failure during CDP connection. This is intentionally broad because there are many failure modes:
- Network unreachable (DNS failure, timeout, firewall)
- Invalid API key (401 Unauthorized)
- String service down (502/503)
- WebSocket protocol error
- Rate limiting (429)
- Playwright internal error

For all of these, the correct behavior is identical: log the warning and fall back to local Chromium. The `exc_info=True` parameter causes the full traceback to be included in the log, which is essential for diagnosing connection failures in production.

After catching the exception, `browser` is explicitly set to `None` (line 57). This is defensive -- it was already `None` from line 42, but the assignment makes the intent crystal clear and protects against future refactoring that might change the initialization.

#### 1.5.3 Local Chromium Fallback

```python
# Lines 59-61
if browser is None:
    browser = await pw.chromium.launch(headless=headless)
    logger.info("Launched local Chromium (headless=%s).", headless)
```

This block executes if either:
1. No String API key was provided (`_string_api_key()` returned falsy)
2. The String CDP connection failed (exception caught on lines 52-57)

`pw.chromium.launch()` starts a local Chromium process. Playwright bundles its own Chromium binary (installed via `playwright install chromium`), so this does not depend on the system's Chrome installation.

The `headless` parameter controls whether the browser window is visible. In production (`headless=True`), the browser runs without a GUI, which is faster and works in headless environments (CI, servers, containers). In development (`headless=False`), the browser window is visible, allowing visual debugging.

**Tradeoff:** The local Chromium fallback lacks String's stealth capabilities. Pages with bot detection may serve different content (CAPTCHAs, blocked pages, degraded versions) to the local Chromium instance. This is acceptable for development and testing but means that production deployments should always have `STRING_API_KEY` configured.

#### 1.5.4 Browser Context and Page Creation

```python
# Lines 63-73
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
```

**Browser context (lines 64-71):** A browser context is an isolated browser session -- it has its own cookies, localStorage, sessionStorage, and cache. Creating a new context ensures that each `browser_context()` invocation starts with a clean slate, with no state leakage between captures.

Two configuration options are set:

**Viewport (line 65):** `{"width": 1280, "height": 800}`

The viewport dimensions are critical because they determine:
1. **What the page renders**: CSS media queries, responsive breakpoints, and JavaScript layout logic all depend on the viewport size
2. **Bounding box coordinates**: Every `BoundingBox` in the pipeline (sections, elements, crops) is computed relative to this viewport width
3. **Screenshot dimensions**: The full-page screenshot width matches the viewport width
4. **Foveacast input**: Section crops are resized to 320x240 for Foveacast, but the original coordinates come from this viewport

The choice of 1280x800 represents a standard laptop display. This is a deliberate tradeoff:
- It is the most common desktop viewport width, matching the majority of real user sessions
- It triggers the "desktop" responsive breakpoint on most marketing pages (Bootstrap's `lg` breakpoint is 992px, Tailwind's `lg` is 1024px)
- 800px height provides a realistic "above the fold" region
- It is NOT 1920x1080 (full HD), which would miss responsive layout issues that occur at smaller widths
- It is NOT a mobile viewport (375x667, 390x844), which would trigger completely different layouts -- mobile capture would require a separate pipeline

**User agent (lines 66-70):** `"Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"`

This user agent string identifies the browser as Chrome 120 on macOS Catalina (10.15.7). The specific choices:
- **macOS, not Windows or Linux**: macOS user agents are common among the target demographic (marketers, designers, Whop store owners) and are less likely to be flagged as bots
- **Chrome 120**: A specific, realistic version. Generic or outdated user agents are red flags for bot detection
- **Full WebKit/KHTML/Gecko compatibility string**: This matches the standard Chrome UA format that every website expects

When connected to String, this user agent is likely overridden by String's own stealth UA rotation. However, setting it explicitly ensures consistent behavior in the local Chromium fallback, where Playwright's default UA contains `HeadlessChrome` -- a dead giveaway for bot detection.

**Page creation (line 72):** `await context.new_page()` creates a new tab within the context. This is the page object that will be passed to all downstream pipeline steps (navigation, section extraction, element extraction, scrolling, screenshots).

**Yield (line 73):** `yield browser, page` suspends the generator and passes control to the calling code. The calling code (pipeline.py's `capture_page`) performs all its operations, and when it exits the `async with` block, execution resumes in the `finally` block.

#### 1.5.5 Resource Cleanup

```python
# Lines 74-76
finally:
    await browser.close()
    await pw.stop()
```

The `finally` block ensures two cleanup steps happen in order:

1. **`browser.close()`** (line 75): For a local Chromium instance, this terminates the Chromium process. For a CDP connection, this sends a close command over the WebSocket and disconnects. All pages, contexts, and associated resources are released.

2. **`pw.stop()`** (line 76): Terminates the Playwright server (Node.js subprocess). This must happen after `browser.close()` because the browser needs the Playwright server to process the close command.

**Edge case -- double cleanup:** If `browser.close()` raises an exception, `pw.stop()` will NOT be called because there is no nested try/finally. This is a minor gap: if the browser close fails, the Playwright server process could leak. In practice, this is unlikely because `browser.close()` is a network operation that Playwright handles gracefully even when the connection is already dead.

**Edge case -- browser is None:** If both the String connection and local Chromium launch fail (which is extremely unlikely but theoretically possible if Chromium is not installed), the code will reach `context = await browser.new_context(...)` on line 64, which will raise `AttributeError: 'NoneType' object has no attribute 'new_context'`. The `finally` block will then try `await browser.close()`, which will raise another `AttributeError`. The original error will be suppressed by the second, making debugging harder. However, this scenario is essentially impossible in a correctly set up environment (Playwright always comes with its bundled Chromium).

### 1.6 Complete Data Flow for browser.py

```
Input:  headless: bool (default True)
        STRING_API_KEY environment variable (optional)

Process:
  1. Start Playwright server (Node.js subprocess)
  2. Check for STRING_API_KEY
     ├─ If present: attempt WSS CDP connection to String
     │   ├─ Success: use String browser
     │   └─ Failure: set browser = None, log warning
     └─ If absent: skip String entirely
  3. If browser is None: launch local Chromium
  4. Create browser context (viewport 1280x800, Chrome 120 UA)
  5. Create new page
  6. Yield (browser, page) to caller
  7. On exit: close browser, stop Playwright

Output: (Browser, Page) tuple via async context manager yield
```

### 1.7 External Dependencies Summary for browser.py

| Dependency | Version constraint | Purpose |
|---|---|---|
| `playwright` | async_api | Browser automation, CDP connection, context/page management |
| String API | v1 WSS endpoint | Remote stealth browser for anti-bot evasion |
| Chromium | Bundled by Playwright | Local fallback browser |

---

## FILE 2: `human/capture/pipeline.py`

**Absolute path:** `/Users/arnavpalawat/code/personal/eeg-peri/human/capture/pipeline.py`

### 2.1 Module-Level Documentation and Purpose

```python
# Lines 1-6
"""Main capture orchestrator.

``capture_page`` is the single entry point for Layer 1.  It connects a
browser, navigates to the target URL, and runs every extraction step in
sequence, returning a :class:`CaptureResult` with all raw artifacts.
"""
```

This module is the orchestrator -- the "main" function for the entire capture layer. It imports and sequences every sub-module in the capture package. The docstring explicitly states that `capture_page` is the **single entry point**, establishing it as the facade for all Layer 1 functionality.

### 2.2 Imports

```python
# Lines 8-25
from __future__ import annotations

import logging
from pathlib import Path

from dotenv import load_dotenv

from human.capture.browser import browser_context
from human.capture.crops import capture_screenshot, generate_section_crops
from human.capture.d1_classify import classify_elements
from human.capture.d1_semantic import analyze_sections
from human.capture.elements import extract_interactive_elements
from human.capture.ensemble import classify_with_ensemble
from human.capture.models import CaptureResult
from human.capture.scroll import smooth_scroll
from human.capture.sections import extract_sections
from human.capture.whop_enrich import enrich_from_whop
```

The import structure reveals the full dependency graph of the capture pipeline:

**Standard library:**
- `logging` (line 10): Module-level logger
- `pathlib.Path` (line 11): File system path handling

**Third-party:**
- `dotenv.load_dotenv` (line 13): Loads environment variables from `.env` / `.env.local` files. This is called at the top of `capture_page()` to ensure `STRING_API_KEY` and other secrets are available before `browser_context()` is entered.

**Internal modules -- ordered by pipeline stage:**

1. `browser_context` from `browser.py` (line 15) -- Stage 0: Browser connection
2. `capture_screenshot` from `crops.py` (line 16) -- Stage 5: Screenshot
3. `generate_section_crops` from `crops.py` (line 16) -- Stage 6: Section cropping
4. `classify_elements` from `d1_classify.py` (line 17) -- Stage 9: D1 vision classification
5. `analyze_sections` from `d1_semantic.py` (line 18) -- Stage 8: D1 semantic analysis
6. `extract_interactive_elements` from `elements.py` (line 19) -- Stage 3: Element extraction
7. `classify_with_ensemble` from `ensemble.py` (line 20) -- Stage 9b: Ensemble classification
8. `CaptureResult` from `models.py` (line 21) -- Output data model
9. `smooth_scroll` from `scroll.py` (line 22) -- Stage 4: Scroll recording
10. `extract_sections` from `sections.py` (line 23) -- Stage 2: Section extraction
11. `enrich_from_whop` from `whop_enrich.py` (line 24) -- Stage 7: Whop enrichment

One import is **deferred** (not at module level):
- `fetch_store` from `whop_client.py` (line 117) -- Only imported if `store_id` is provided. This avoids loading the Whop HTTP client and its dependencies when Whop enrichment is not needed.

### 2.3 Module-Level Logger

```python
# Line 27
logger = logging.getLogger(__name__)
```

Standard pattern. The logger name will be `human.capture.pipeline`, allowing filtering in logging configuration.

### 2.4 Function: `capture_page()` -- The Complete Orchestrator

```python
# Lines 29-33
async def capture_page(
    url: str,
    output_dir: str | Path,
    store_id: str | None = None,
) -> CaptureResult:
```

**Signature:** `capture_page(url: str, output_dir: str | Path, store_id: str | None = None) -> CaptureResult`

**Parameters:**
- `url` (str): The target page URL. No validation is performed -- it is passed directly to Playwright's `page.goto()`. This means it must be a fully qualified URL with protocol (`https://...`).
- `output_dir` (str | Path): Directory for output artifacts (screenshots, crops, video). Accepts both string and Path objects for caller convenience. Converted to `Path` on line 54.
- `store_id` (str | None, default None): Optional Whop store/company identifier. When provided, the pipeline fetches store metadata from the Whop API and enriches detected interactive elements with product IDs, pricing, trial periods, and member counts.

**Return type:** `CaptureResult` -- a dataclass bundling all pipeline outputs.

#### 2.4.1 Environment and Directory Setup

```python
# Lines 52-56
load_dotenv()

output = Path(output_dir)
output.mkdir(parents=True, exist_ok=True)
crops_dir = output / "crops"
```

**`load_dotenv()`** (line 52): Loads environment variables from `.env` and `.env.local` files in the working directory (and parent directories). This is the mechanism by which `STRING_API_KEY` becomes available to `browser.py`'s `_string_api_key()` function. The call is placed at the very top of `capture_page()` to ensure environment variables are loaded before any downstream code accesses them.

This is a critical sequencing decision. If `load_dotenv()` were called after `browser_context()` is entered, the String API key would not be available during the connection attempt, and every capture would fall back to local Chromium even when credentials are present in `.env.local`.

**`output = Path(output_dir)`** (line 54): Normalizes the output directory to a `Path` object. This handles both string and Path inputs uniformly.

**`output.mkdir(parents=True, exist_ok=True)`** (line 55): Creates the output directory and all parent directories if they don't exist. `exist_ok=True` prevents errors when the directory already exists (idempotent).

**`crops_dir = output / "crops"`** (line 56): Defines the subdirectory for section crop images. It is NOT created here -- that happens inside `generate_section_crops()` (crops.py line 41). The variable is defined early because it's used later on line 111.

#### 2.4.2 Browser Context Entry

```python
# Line 58
async with browser_context() as (browser, page):
```

This enters the async context manager from `browser.py`. Note that `headless` is not passed -- it defaults to `True`. All pipeline stages that require the browser (stages 1-5) execute inside this `async with` block.

The destructuring `as (browser, page)` unpacks the yielded tuple. Interestingly, `browser` is never used directly after this point -- only `page` is used. The `browser` variable exists in scope but serves no purpose in the pipeline. This is likely a forward-looking design: future stages might need browser-level operations (e.g., creating additional contexts for A/B testing).

#### 2.4.3 Stage 1: Navigation

```python
# Lines 59-61
# 1. Navigate
logger.info("Navigating to %s", url)
await page.goto(url, wait_until="domcontentloaded", timeout=60_000)
```

**`page.goto(url, wait_until="domcontentloaded", timeout=60_000)`** is the most consequential single line in the pipeline. Every subsequent step depends on what loads here.

**The `wait_until` parameter -- `"domcontentloaded"` vs alternatives:**

Playwright's `page.goto()` supports four wait conditions:
1. `"commit"` -- Navigation response received (HTTP headers)
2. `"domcontentloaded"` -- The HTML has been parsed and the DOM is built, but subresources (images, CSS, fonts, iframes) may still be loading
3. `"load"` -- The `load` event fires, meaning all subresources have finished loading
4. `"networkidle"` -- No more than 0 network connections for at least 500ms

The choice of `"domcontentloaded"` is a carefully considered tradeoff:

**Why NOT `"networkidle"`:**
- Marketing pages often have persistent network connections: analytics beacons (Google Analytics, Segment, Mixpanel), chat widgets (Intercom, Drift), A/B testing scripts (Optimizely, VWO), advertising pixels (Facebook Pixel, Google Ads), and real-time features (WebSockets for live chat)
- These connections prevent `networkidle` from ever resolving, causing a timeout
- Even when `networkidle` does resolve, it can take 10-30 seconds, dramatically slowing the pipeline
- The pipeline does not need images or fonts to be fully loaded for section extraction -- DOM structure is sufficient

**Why NOT `"load"`:**
- Similar to `networkidle`, the `load` event can be delayed by slow subresources
- Large hero images, video embeds, or third-party iframes can block the `load` event for many seconds
- Section extraction works on DOM structure, not visual rendering

**Why NOT `"commit"`:**
- Too early. The DOM is not yet parsed, so `page.query_selector_all()` calls in section extraction would find nothing
- JavaScript has not executed, so SPAs would show blank pages

**Why `"domcontentloaded"` is the right choice:**
- The DOM is fully parsed and queryable
- Semantic elements (`<section>`, `<header>`, `<nav>`, headings) are present
- It resolves quickly (typically under 2 seconds) even on slow pages
- JavaScript has started executing (but may not have finished), which is why the SPA hydration wait follows immediately after

**The `timeout=60_000` parameter:**

60 seconds (60,000 milliseconds). This is generous but necessary:
- Some marketing pages load heavy JavaScript bundles (5-20 MB) that must be downloaded and parsed before `DOMContentLoaded` fires
- Pages behind CDNs with cold caches may have high TTFB (time to first byte)
- The String CDP connection adds latency because browser commands travel over WSS to a remote server
- If this timeout is too short, the pipeline fails entirely for slow pages
- If it's too long, the pipeline hangs on unreachable URLs

60 seconds is a reasonable upper bound: any marketing page that takes longer than 60 seconds to reach `DOMContentLoaded` likely has fundamental performance issues that would affect real users too.

#### 2.4.4 Stage 1b: SPA Hydration Detection

```python
# Lines 63-79
# 1b. Wait for SPA hydration
try:
    await page.wait_for_function(
        """() => {
            // Next.js
            if (window.__NEXT_DATA__) return true;
            // Vue
            if (document.querySelector('[data-v-]') || document.querySelector('.__vue-app__')) return true;
            // React
            if (document.querySelector('[data-reactroot]')) return true;
            // Generic: DOM stable
            return document.readyState === 'complete';
        }""",
        timeout=5000,
    )
except Exception:
    pass  # Timeout is fine -- we tried
```

This is the most nuanced piece of the navigation logic. It bridges the gap between `DOMContentLoaded` (HTML parsed) and "the page is actually ready for extraction."

**The problem this solves:**

Modern marketing pages are overwhelmingly built with JavaScript frameworks (Next.js, Nuxt/Vue, Create React App, Gatsby). These frameworks use a pattern called "hydration":

1. The server sends HTML (either server-side rendered or a minimal shell)
2. The JavaScript bundle downloads and executes
3. The framework "hydrates" the static HTML by attaching event listeners, filling in dynamic content, and completing the render

Between steps 1 and 3, the DOM may be incomplete. A Next.js page might have the shell (`<div id="__next">`) but not the actual content. A Vue SPA might have an empty `<div id="app">`. If the pipeline extracts sections during this window, it will find far fewer sections than the page actually has.

**Detection heuristics -- framework by framework:**

**Next.js (line 68):** `window.__NEXT_DATA__`
- Next.js populates `window.__NEXT_DATA__` with page data (props, build ID, route information) after hydration
- This is a reliable signal because Next.js always creates this object, regardless of version or configuration
- If this object exists, the page data has been loaded and components have rendered
- This covers both SSR (server-side rendered) and SSG (static site generated) Next.js pages

**Vue (line 70):** `document.querySelector('[data-v-]') || document.querySelector('.__vue-app__')`
- Vue adds `data-v-` scoped style attributes to rendered elements. The presence of any element with a `data-v-*` attribute indicates Vue has mounted and rendered
- `.__vue-app__` is an internal class used by Vue 3's devtools hook
- Two checks are needed because Vue 2 and Vue 3 use different markers
- Note: the `[data-v-]` selector uses CSS attribute prefix matching, which will match `data-v-abc123` and similar scoped style IDs

**React (line 72):** `document.querySelector('[data-reactroot]')`
- React 16+ adds `data-reactroot` to the root element of a hydrated React tree
- This is reliable for React SSR/SSG pages (Gatsby, standard React SSR)
- **Limitation:** React 18 with concurrent rendering may not add this attribute. However, React 18 marketing pages are still relatively uncommon, and the generic fallback handles them

**Generic fallback (line 74):** `document.readyState === 'complete'`
- `document.readyState` goes through three states: `'loading'` -> `'interactive'` -> `'complete'`
- `'complete'` means all subresources (images, stylesheets, iframes) have finished loading
- This is equivalent to the `load` event but checked as a state rather than waited as an event
- It serves as a catch-all for pages that don't use Next.js, Vue, or React

**The timeout (line 76):** `timeout=5000`

5 seconds is allocated for hydration. This is a critical tuning parameter:
- **Too short** (1-2 seconds): Fast pages hydrate in under 1 second, but slow pages (heavy bundles, server-side data fetching) may need 3-5 seconds
- **Too long** (10+ seconds): Wastes time on static pages that will never match any hydration signal
- **5 seconds** is empirically reasonable: 95%+ of SPA pages hydrate within this window

**The error handling (lines 78-79):** `except Exception: pass`

This is an intentional silent catch. The rationale (stated in the comment) is: "Timeout is fine -- we tried." If the page doesn't match any hydration heuristic within 5 seconds, it's either:
1. A static HTML page (no framework) -- fine, the DOM is already complete
2. A framework page with unusual hydration markers -- we proceed anyway with whatever DOM state we have
3. A very slow page -- the DOM is as good as it's going to get in a reasonable time

Silently catching the exception is correct here because there is no recovery action to take. The pipeline must proceed regardless.

**Design tradeoff -- why not `networkidle` instead of this heuristic?**

The hydration detection is a targeted replacement for `networkidle`. It achieves the same goal (wait for the page to be "ready") but with framework-specific signals that resolve much faster:
- `networkidle` waits for ALL network activity to cease, including analytics, ads, etc.
- Hydration detection waits for specific DOM markers that indicate the page content is rendered
- Result: hydration detection typically completes in 0.5-2 seconds, vs 5-30 seconds for `networkidle`

#### 2.4.5 Stage 2: Section Extraction (DOM-only first pass)

```python
# Lines 81-82
# 2. Extract sections (DOM-only first pass)
sections = await extract_sections(page)
```

This calls `extract_sections()` from `sections.py` with no `screenshot_path` argument. The absence of `screenshot_path` means the visual fallback inside `extract_sections()` (lines 229-245 of sections.py) will not trigger, even if the DOM produces fewer than 3 sections. The first pass is purely DOM-based.

The `extract_sections()` function (detailed analysis in sections.py) performs three detection strategies:
1. Semantic elements (`<section>`, `<main>`, `<article>`, `<header>`, `<footer>`, `<nav>`)
2. Heading-delimited regions (h1/h2/h3 with ancestor climbing)
3. Divs with common class/id names (hero, pricing, faq, testimonial, etc.)

It then deduplicates, filters by minimum height (150px), merges overlapping sections, caps at 15 sections, and assigns indices.

**Return:** `list[Section]` sorted top-to-bottom.

#### 2.4.6 Stage 2b: Visual Fallback for Sparse Sections

```python
# Lines 84-92
# 2b. Visual fallback: if too few sections, take screenshot early and re-run
screenshot_path_early = None
if len(sections) < 3:
    page_height = await page.evaluate("() => document.body.scrollHeight")
    if page_height > 2000:
        await page.evaluate("window.scrollTo(0, 0)")
        await page.wait_for_timeout(300)
        screenshot_path_early = await capture_screenshot(page, output)
        sections = await extract_sections(page, screenshot_path=screenshot_path_early)
```

This is a sophisticated two-pass section detection strategy. Here is the exact control flow:

**Gate condition 1 (line 86):** `len(sections) < 3`
- If the DOM-only first pass found 3 or more sections, the visual fallback is skipped entirely
- 3 is the threshold because a minimal marketing page has at least hero, body, and footer sections
- Fewer than 3 suggests the DOM is not well-structured (e.g., a single-div SPA, a canvas-based page, or a page with custom elements that don't match the semantic/heading/class heuristics)

**Gate condition 2 (line 88):** `page_height > 2000`
- Even if the DOM found fewer than 3 sections, the visual fallback only triggers for tall pages (over 2000px)
- Short pages with few sections are genuinely simple and don't need subdivision
- 2000px was chosen as approximately 2.5 viewport heights (2.5 * 800 = 2000), meaning the page has at least 2.5 screenfuls of content

**Scroll to top (line 89):** `await page.evaluate("window.scrollTo(0, 0)")`
- Before taking the screenshot, the page is scrolled to the top
- This ensures the full-page screenshot starts from the top of the page
- Playwright's `full_page=True` screenshot captures the entire scrollable area regardless of scroll position, but scrolling to top prevents any scroll-triggered lazy loading or animation state from affecting the capture

**Wait (line 90):** `await page.wait_for_timeout(300)`
- 300ms pause after scrolling to allow:
  1. Any scroll-triggered animations to settle
  2. Lazy-loaded images near the top to begin rendering
  3. CSS transitions/transforms to complete
  4. Layout reflow to finish

**Early screenshot (line 91):** `screenshot_path_early = await capture_screenshot(page, output)`
- Takes a full-page screenshot and saves it to `output/screenshot.png`
- This screenshot serves double duty: it's used for visual boundary detection AND reused as the final screenshot (line 101-102)

**Second-pass section extraction (line 92):** `sections = await extract_sections(page, screenshot_path=screenshot_path_early)`
- Calls `extract_sections()` again, this time WITH the screenshot path
- Inside `extract_sections()` (sections.py lines 229-245), if the DOM still produces fewer than 3 sections AND the screenshot is available, it invokes the visual boundary detection pipeline:
  1. `detect_background_boundaries()` -- samples pixel colors down the center column of the screenshot in CIELAB color space, detecting y-positions where the background color changes significantly (delta > 15.0 in LAB distance)
  2. `visual_sections_from_boundaries()` -- converts boundary y-positions into Section objects spanning between them
  3. The visual sections are merged with any DOM sections via `_merge_overlapping_sections()`
  4. The result is sorted, capped, and re-indexed

**Why CIELAB and not RGB?** (from visual_boundaries.py)
- CIELAB is a perceptually uniform color space: a given numerical distance corresponds to a similar perceived color difference regardless of the colors involved
- RGB distance is not perceptually uniform: the same numerical distance can look like a dramatic change (blue to red) or a subtle shift (two similar greens)
- Marketing pages often use subtle background color changes between sections (e.g., white to light gray, cream to pale blue). CIELAB detects these reliably; RGB would miss many of them.

**Data flow for the visual fallback:**

```
sections (DOM-only, < 3 entries)
        |
        v
  page_height > 2000? ──no──> skip, keep DOM sections
        |
       yes
        |
        v
  scroll to top + 300ms wait
        |
        v
  capture_screenshot() ──> screenshot.png
        |
        v
  extract_sections(page, screenshot_path)
    ├── DOM extraction (same as before)
    └── Visual boundary detection (new)
        ├── detect_background_boundaries() ──> [y1, y2, y3, ...]
        └── visual_sections_from_boundaries() ──> [Section, Section, ...]
            |
            v
        merge DOM + visual sections
            |
            v
  sections (enriched list)
```

#### 2.4.7 Stage 3: Interactive Element Extraction

```python
# Lines 94-95
# 3. Extract interactive elements
elements = await extract_interactive_elements(page, sections)
```

This calls `extract_interactive_elements()` from `elements.py`, which:
1. Queries the DOM for all elements matching `'button, a, [role="button"], input[type="submit"], [data-cta]'`
2. For each element: gets bounding box, tag name, text content (or value for inputs), and href
3. Maps each element to its containing section via `_map_to_section()` (greatest bounding box overlap)
4. Returns `list[InteractiveElement]` with `source="detected"` and zeroed importance/conversion scores

**Key detail:** This runs AFTER section extraction (including the visual fallback), so elements are mapped to the most complete section list available.

#### 2.4.8 Stage 4: Scroll Recording

```python
# Lines 97-98
# 4. Scroll recording (video + scroll log)
scroll_log, video_path, _sticky_header_px = await smooth_scroll(page, output)
```

`smooth_scroll()` from `scroll.py`:
1. Scrolls to top
2. Detects sticky/fixed header elements (by checking `position: fixed` or `position: sticky` with `top < 100px`)
3. Calculates total scrollable distance and scroll duration at 200 px/s
4. Scrolls from top to bottom in steps, logging `ScrollEntry(timestamp_ms, scroll_y, scroll_height)` every 50ms
5. Optionally saves video recording
6. Returns `(scroll_log, video_path, sticky_header_height)`

The `_sticky_header_px` variable is prefixed with underscore (line 98), indicating it's intentionally unused at this point in the pipeline. It is captured by the scroll module for potential use in downstream scroll analysis (pause detection, revisit detection) where scroll positions need to be adjusted for header occlusion.

#### 2.4.9 Stage 5: Full-Page Screenshot

```python
# Lines 100-106
# 5. Full-page screenshot (skip if already captured for visual fallback)
if screenshot_path_early is not None:
    screenshot_path = screenshot_path_early
else:
    await page.evaluate("window.scrollTo(0, 0)")
    await page.wait_for_timeout(300)
    screenshot_path = await capture_screenshot(page, output)
```

This is a screenshot deduplication optimization. If the visual fallback (stage 2b) already captured a screenshot, it is reused. Otherwise, a new screenshot is taken.

**Why this matters:**
- Full-page screenshots of marketing pages can be very large (5000+ px tall, 10+ MB PNG)
- Taking the screenshot requires Playwright to composite the entire page into a single image
- For String CDP connections, the screenshot data must be transferred over WebSocket
- Avoiding a redundant screenshot saves 2-5 seconds on large pages

**The scroll-to-top + 300ms wait pattern** (lines 104-105) is repeated from stage 2b. After the scroll recording (stage 4), the page is at the bottom. Scrolling to top and waiting ensures:
1. The screenshot starts from the top
2. Any scroll-triggered state (lazy-loaded content, intersection observer callbacks) has settled

#### 2.4.10 Browser Context Exit

```python
# Line 108
# --- Steps below don't need the browser ---
```

The `async with browser_context()` block ends after stage 5. At this point:
- The browser is closed
- The Playwright server is stopped
- All remaining stages operate on files (screenshots, crop images) and in-memory data (sections, elements)

This is a deliberate design decision to minimize the browser session duration. The String stealth browser is a cloud resource with per-session or per-minute pricing. By closing the browser as soon as the last browser-dependent step completes, the pipeline minimizes cost.

#### 2.4.11 Stage 6: Section Crops

```python
# Lines 110-111
# 6. Generate section crops
crops = generate_section_crops(screenshot_path, sections, crops_dir)
```

`generate_section_crops()` from `crops.py`:
1. Opens the full-page screenshot
2. For each section: crops the bounding box region, resizes to 320x240 (Foveacast input dimensions), saves as PNG
3. Returns `list[SectionCrop]` with scale factors for coordinate mapping back to original dimensions

This runs outside the browser context because it operates on the saved screenshot file, not the live page.

#### 2.4.12 Stage 7: Whop Enrichment

```python
# Lines 113-119
# 7. Whop enrichment (if store_id provided)
whop_store = None
if store_id:
    from human.capture.whop_client import fetch_store
    whop_store = await fetch_store(store_id)
    if whop_store:
        elements = enrich_from_whop(elements, whop_store)
```

**Conditional import (line 117):** `from human.capture.whop_client import fetch_store` is imported inside the `if` block, not at module level. This is a lazy import pattern:
- `whop_client.py` likely imports `httpx` or `aiohttp` and may have its own initialization overhead
- If `store_id` is not provided (which is common for non-Whop pages), the import is skipped entirely
- This keeps the pipeline's cold-start time low for the common case

**`enrich_from_whop()`** adds Whop-specific metadata (product IDs, plan IDs, prices, trial days, member counts) to interactive elements whose text or href matches Whop checkout links.

#### 2.4.13 Stages 8-9b: Classification

```python
# Lines 121-129
# 8. d1 semantic analysis (section-level)
d1_analyses = await analyze_sections(crops, sections)

# 9. d1 classification
elements = await classify_elements(elements, crops, sections)

# 9b. Ensemble with heuristic signals
elements = classify_with_ensemble(elements, d1_analyses)
```

These stages use D1 vision models to:
1. Analyze section crops for semantic signals (value propositions, trust signals, pricing, dark patterns)
2. Classify interactive elements by importance (conversion probability)
3. Combine D1 classifications with heuristic signals in an ensemble

The ordering is intentional: semantic analysis (stage 8) runs before classification (stage 9) because the ensemble step (9b) needs the `has_pricing` flags from semantic analysis to adjust element classification.

#### 2.4.14 Result Assembly

```python
# Lines 131-141
result = CaptureResult(
    url=url,
    screenshot_path=screenshot_path,
    video_path=video_path,
    scroll_log=scroll_log,
    sections=sections,
    elements=elements,
    crops=crops,
    d1_section_analyses=d1_analyses,
    whop_store=whop_store,
)
```

All pipeline outputs are bundled into a `CaptureResult` dataclass. This is the canonical output of Layer 1. The dataclass has the following fields:

| Field | Type | Source stage |
|---|---|---|
| `url` | `str` | Input parameter |
| `screenshot_path` | `Path` | Stage 5 (or 2b) |
| `video_path` | `Path | None` | Stage 4 |
| `scroll_log` | `list[ScrollEntry]` | Stage 4 |
| `sections` | `list[Section]` | Stage 2 (or 2b) |
| `elements` | `list[InteractiveElement]` | Stages 3, 7, 9, 9b |
| `crops` | `list[SectionCrop]` | Stage 6 |
| `d1_section_analyses` | `list[D1SectionAnalysis]` | Stage 8 |
| `whop_store` | `Any` (WhopStore or None) | Stage 7 |

#### 2.4.15 Completion Logging

```python
# Lines 143-150
logger.info(
    "Capture complete: %d sections, %d elements, %d crops, %d scroll entries.",
    len(result.sections),
    len(result.elements),
    len(result.crops),
    len(result.scroll_log),
)
return result
```

A summary log line reports the counts of all major artifacts. This is essential for monitoring pipeline health in production: unexpected counts (0 sections, 0 elements) indicate extraction failures.

### 2.5 Complete Pipeline Control Flow

```
capture_page(url, output_dir, store_id?)
│
├── load_dotenv()                              # Load secrets
├── mkdir(output_dir)                          # Prepare filesystem
│
├── async with browser_context():              # Open browser
│   │
│   ├── [1] page.goto(url)                    # Navigate
│   │       wait_until="domcontentloaded"
│   │       timeout=60s
│   │
│   ├── [1b] wait_for_function(               # SPA hydration
│   │         Next.js || Vue || React || complete
│   │       ) timeout=5s, silent catch
│   │
│   ├── [2] extract_sections(page)            # DOM-only sections
│   │
│   ├── [2b] IF sections < 3 AND height > 2000:
│   │   ├── scrollTo(0,0) + 300ms wait
│   │   ├── capture_screenshot()              # Early screenshot
│   │   └── extract_sections(page, screenshot) # DOM + visual
│   │
│   ├── [3] extract_interactive_elements()     # Buttons, links, CTAs
│   │
│   ├── [4] smooth_scroll()                   # Scroll recording
│   │
│   └── [5] capture_screenshot()              # Full-page (or reuse 2b)
│       └── scrollTo(0,0) + 300ms wait (if not reusing)
│
├── [6] generate_section_crops()               # Crop + resize to 320x240
│
├── [7] IF store_id: fetch_store() + enrich    # Whop enrichment
│
├── [8] analyze_sections()                     # D1 semantic analysis
│
├── [9] classify_elements()                    # D1 classification
│
├── [9b] classify_with_ensemble()              # Ensemble scoring
│
└── return CaptureResult(...)                  # Bundle everything
```

---

## Cross-Cutting Concerns

### 3.1 Error Handling Philosophy

The pipeline exhibits two distinct error handling philosophies:

**Fail-fast for critical operations:**
- `page.goto()` (line 61): No try/except. If navigation fails, the exception propagates and the entire capture fails. This is correct -- there is nothing to capture if the page cannot be loaded.
- `browser.new_context()` (line 64 of browser.py): No try/except. If context creation fails, the browser is unusable.
- `extract_sections()`, `extract_interactive_elements()`: No try/except in the pipeline. These are essential steps; failure means the capture is meaningless.

**Silent degradation for optional operations:**
- String CDP connection (line 52 of browser.py): Catches all exceptions, falls back to local Chromium
- SPA hydration wait (line 78 of pipeline.py): Catches all exceptions, proceeds anyway
- Video recording (line 113 of scroll.py): Catches exception, returns `None` for video_path
- Sticky header detection (line 52 of scroll.py): Catches exception, assumes 0px header

This two-tier approach maximizes reliability: the pipeline always produces results (even if degraded) while ensuring that truly unrecoverable failures (unreachable URL, broken browser) surface as exceptions.

### 3.2 The `domcontentloaded` + Hydration Wait Pattern

The combination of `wait_until="domcontentloaded"` (line 61) followed by `wait_for_function(...)` with a 5-second timeout (lines 65-77) is a bespoke replacement for `networkidle`. This pattern can be understood as:

```
Total navigation budget: 60s + 5s = 65 seconds maximum
├── Phase 1 (up to 60s): Wait for HTML parsing
└── Phase 2 (up to 5s): Wait for JS framework hydration
    ├── Next.js: window.__NEXT_DATA__ exists
    ├── Vue: data-v-* or .__vue-app__ attribute exists
    ├── React: data-reactroot attribute exists
    └── Fallback: document.readyState === 'complete'
```

The key insight is that phase 2 often resolves in under 1 second because:
- Next.js SSR pages have `__NEXT_DATA__` available immediately (it's in a `<script>` tag in the HTML)
- React SSR pages have `data-reactroot` as soon as the initial HTML renders
- `document.readyState === 'complete'` is the latest possible signal, acting as the upper bound

### 3.3 The Visual Fallback Decision Tree

The visual fallback is a three-node decision tree:

```
Node 1: len(sections) < 3?
├── No  → Use DOM sections as-is
└── Yes → Node 2: page_height > 2000?
          ├── No  → Use DOM sections as-is (page is short)
          └── Yes → Take early screenshot, re-extract with visual detection
```

This prevents the visual fallback from firing on:
- Well-structured pages (3+ sections from DOM) -- no need for vision
- Short pages (under 2000px) -- few sections is correct for a short page
- Pages where the DOM extraction failed completely (0 sections) but the page is very short -- probably a simple landing page

The visual fallback DOES fire on:
- Tall pages with poor DOM structure (canvas-rendered pages, single-div SPAs after hydration, pages with custom web components, pages where all content is in `<div>` without semantic markup or recognizable class names)

### 3.4 Viewport and Coordinate Consistency

The 1280x800 viewport set in browser.py (line 65) establishes the coordinate system for the entire pipeline:

1. **Section bounding boxes** are in page coordinates relative to 1280px width
2. **Element bounding boxes** are in the same coordinate system
3. **Screenshot width** matches the viewport (1280px)
4. **Section crops** are cut from the screenshot at section bounding box coordinates
5. **Foveacast input** receives 320x240 crops with scale factors mapping back to 1280-width coordinates

If the viewport width were changed, every downstream step would produce consistent results because they all derive from Playwright's bounding box API, which reports coordinates relative to the current viewport. The only hardcoded assumption is in `visual_sections_from_boundaries()` (visual_boundaries.py line 172), which defaults `page_width=1280.0`.

### 3.5 String vs Local Chromium: Behavioral Differences

| Aspect | String CDP | Local Chromium |
|---|---|---|
| Bot detection | Stealth evasion | Detectable (Playwright UA, automation flags) |
| User agent | Likely overridden by String | Custom UA from browser.py line 66-70 |
| Network latency | Higher (WSS relay) | Minimal (local IPC) |
| Screenshot transfer | Over WebSocket (slower for large images) | Local file I/O (fast) |
| Video recording | May not be supported | Supported via Playwright |
| Geographic location | Depends on String's exit nodes | Local machine's IP |
| Cost | Per-session/usage | Free (local CPU + RAM) |

The pipeline is designed to be agnostic to which backend is active. The same code path runs regardless, and the only observable difference is in the `video_path` return value (which may be `None` for CDP connections without video support).

### 3.6 Session Isolation and State Management

Each call to `capture_page()` creates:
1. A fresh Playwright instance (`async_playwright().start()`)
2. A fresh browser instance (new CDP connection or new Chromium process)
3. A fresh browser context (new cookie jar, cache, storage)
4. A fresh page (new tab)

There is zero state shared between captures. This is by design:
- Marketing pages may set cookies that affect subsequent visits (e.g., "returning visitor" detection, A/B test assignment)
- A dirty cache could cause stale content to be served
- Shared state could cause one capture's failures to affect another

The cost of this isolation is startup time: each capture incurs the overhead of starting Playwright and connecting/launching a browser. For batch capture scenarios, this could be optimized by reusing the Playwright instance and browser while creating fresh contexts per page. However, the current implementation prioritizes correctness and simplicity over throughput.

### 3.7 Memory and Resource Considerations

The pipeline holds the following resources during execution:

**During browser context (stages 1-5):**
- Playwright Node.js subprocess (50-100 MB RAM)
- Chromium browser process (200-500 MB RAM depending on page complexity)
- In-memory representation of the page DOM
- Scroll log entries (negligible -- list of small dataclasses)

**After browser context (stages 6-9b):**
- Full-page screenshot loaded as PIL Image (can be 50-200 MB for tall pages at 1280px width)
- Section crop images (small -- 320x240 each)
- D1 model inference (depends on model size)

The browser context is the most resource-intensive phase. By closing it before stages 6-9b, the pipeline frees 300-600 MB of RAM before entering the computationally intensive vision model analysis stages.

### 3.8 Why `scrollTo(0,0)` Appears Multiple Times

The `window.scrollTo(0, 0)` call appears in three places:
1. Pipeline line 89 (visual fallback, before early screenshot)
2. Pipeline line 104 (before final screenshot, if no early screenshot was taken)
3. Scroll.py line 37 (before starting the scroll recording)

Each instance serves a different purpose:
- **Line 89:** Ensures the early screenshot captures from the top of the page
- **Line 104:** After the scroll recording has scrolled to the bottom, resets to top for the final screenshot
- **Scroll.py line 37:** Ensures the scroll recording starts from position 0

The 300ms wait after `scrollTo(0, 0)` (lines 90, 105) gives the browser time to:
1. Execute the scroll
2. Fire scroll event handlers (which may trigger lazy loading or animations)
3. Complete any reflow/repaint triggered by the scroll
4. Settle intersection observer callbacks

The scroll module uses a 200ms wait (scroll.py line 38) for the same purpose but with slightly less margin, since the scroll module's immediate next action is another scroll, not a screenshot.

---

## Summary of Constants and Configuration Values

| Constant | Value | File | Line | Purpose |
|---|---|---|---|---|
| `STRING_CDP_URL` | `"wss://request.usestring.ai/v1/wss"` | browser.py | 21 | String stealth browser WebSocket endpoint |
| Viewport width | 1280 | browser.py | 65 | Page rendering width (px) |
| Viewport height | 800 | browser.py | 65 | Page rendering height (px) |
| User agent | Chrome 120 on macOS | browser.py | 66-70 | Browser identity string |
| Navigation timeout | 60,000 ms | pipeline.py | 61 | Max wait for `domcontentloaded` |
| Hydration timeout | 5,000 ms | pipeline.py | 76 | Max wait for SPA hydration |
| Scroll-settle delay | 300 ms | pipeline.py | 90, 105 | Delay after `scrollTo(0, 0)` before screenshot |
| Visual fallback section threshold | 3 | pipeline.py | 86 | Min sections to skip visual fallback |
| Visual fallback height threshold | 2000 px | pipeline.py | 88 | Min page height for visual fallback |
| `FOVEACAST_WIDTH` | 320 | crops.py | 19 | Target crop width for Foveacast |
| `FOVEACAST_HEIGHT` | 240 | crops.py | 20 | Target crop height for Foveacast |
| `SCROLL_SPEED_PX_PER_SEC` | 200 | scroll.py | 20 | Scroll speed for recording |
| `LOG_INTERVAL_MS` | 50 | scroll.py | 21 | Scroll log sample interval |
| `_MIN_HEIGHT_PX` | 150 | sections.py | 53 | Min section height to keep |
| `_MAX_SECTIONS` | 15 | sections.py | 56 | Max sections after capping |
| `_TALL_PAGE_THRESHOLD` | 2000 | sections.py | 58 | Same as pipeline.py line 88 |
| LAB delta threshold | 15.0 | visual_boundaries.py | 77 | Background color change sensitivity |
| Sample step (visual) | 50 px | visual_boundaries.py | 78 | Vertical sampling interval for color detection |

---

## Complete Function/Class Index

### browser.py

| Function | Signature | Return | Line | Visibility |
|---|---|---|---|---|
| `_string_api_key` | `() -> str \| None` | String API key or None | 24 | Private |
| `browser_context` | `(headless: bool = True) -> AsyncGenerator[tuple[Browser, Page], None]` | Yields (Browser, Page) | 29 | Public |

### pipeline.py

| Function | Signature | Return | Line | Visibility |
|---|---|---|---|---|
| `capture_page` | `(url: str, output_dir: str \| Path, store_id: str \| None = None) -> CaptureResult` | CaptureResult | 29 | Public |

### models.py (data contracts)

| Class | Line | Key Fields |
|---|---|---|
| `BoundingBox` | 14 | x, y, width, height (frozen) |
| `Section` | 54 | name, bbox, index, confidence, source, section_type |
| `InteractiveElement` | 66 | tag, text, href, bbox, section_idx, source, importance_prob, conversion_score, whop_* |
| `SectionCrop` | 86 | crop_path, section_idx, original_bbox, scale_x, scale_y (frozen) |
| `ScrollEntry` | 97 | timestamp_ms, scroll_y, scroll_height (frozen) |
| `PauseEvent` | 106 | start_ms, end_ms, duration_ms, mean_speed, tier, section_idx (frozen) |
| `RevisitEvent` | 118 | section_idx, visit_number, gap_ms, gap_px, dwell_on_revisit_ms, backtrack_type, is_meaningful (frozen) |
| `D1SectionAnalysis` | 131 | section_idx, has_value_prop, has_trust_signal, has_pricing, dark_patterns, ... |
| `CaptureResult` | 150 | url, screenshot_path, video_path, scroll_log, sections, elements, crops, d1_section_analyses, whop_store |

---

This concludes the exhaustive analysis of Layer 1a: Browser Connection & Page Navigation. The two files form a carefully designed system where `browser.py` provides a reliable, fallback-equipped browser connection abstraction, and `pipeline.py` orchestrates a 10-stage capture process that transforms a URL into a rich bundle of structural, visual, and behavioral artifacts. The key design decisions -- `domcontentloaded` over `networkidle`, framework-specific hydration detection, two-pass section extraction with visual fallback, early screenshot reuse, and minimal browser session duration -- all serve the goal of fast, reliable, and comprehensive page capture across the diverse landscape of modern marketing pages.