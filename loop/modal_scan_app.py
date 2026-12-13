"""Modal side of ``loop.modal_scanner``: scan a static copy of a store page with the real human pipeline.

One container (CPU, single use) does all of it, so nothing is exposed outside the container:

1. writes the copy (``bench.static_site`` files: index.html plus its /assets/ bundles, edits already applied) to a
   fresh temp dir and serves it at http://127.0.0.1:<free port>/, reachable only from inside this container;
2. checks that the served index.html is byte-for-byte the copy the loop asked for (sha256), so a scan can never be
   of some other copy;
3. runs Polly's pipeline unchanged (``human.modal_scan.scan``, Layers 1-6) on that URL in this container, with real
   TRIBE on the H100 function ``human.modal_scan.tribe_predict`` (included from the human-scan app);
4. reads the visible text blocks of the same copy (tag, text, page bbox at 1280x800, like the capture), which the
   loop maps to the scan's sections to find the edited text (``loop.modal_scanner.attach_text_blocks``).

The app is ephemeral (``app.run()`` per scan, in ``loop.modal_scanner.modal_remote``): no web endpoint, no tunnel,
no deployment. The static server stops when the function returns. ``human/`` is not modified.
"""

from __future__ import annotations

import sys
from pathlib import Path

import modal

if not modal.is_local():  # the scan image keeps the repo's human/ at /root/repo/human
    sys.path.insert(0, "/root/repo")

from human import modal_scan as HS  # noqa: E402

FUNCTION_TIMEOUT_S = 40 * 60
KEEP_FILES = ("scan_result.json", "log.txt", "screenshot.png", "fullpage_overlay_3s.png")
VIEWPORT = {"width": 1280, "height": 800}  # human.capture.browser
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/120.0.0.0 Safari/537.36")

app = modal.App("loop-human-scan")
app.include(HS.app)  # tribe_predict (H100) runs as part of this ephemeral app


# Visible text blocks: every element with its own (direct) text, with its page bbox. Not visible = zero size,
# display:none, visibility:hidden, opacity 0 on it or an ancestor, or mostly clipped by an overflow ancestor
# (a collapsed "See all features" panel).
_TEXT_BLOCKS_JS = r"""
() => {
  const skip = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT', 'TEMPLATE', 'svg', 'SVG', 'HEAD', 'TITLE']);
  const out = [];
  const sx = window.scrollX, sy = window.scrollY;
  const visible = (el, r) => {
    if (r.width < 1 || r.height < 1) return false;
    let a = r.width * r.height, x0 = r.left, y0 = r.top, x1 = r.right, y1 = r.bottom;
    for (let p = el; p && p !== document.documentElement; p = p.parentElement) {
      const cs = getComputedStyle(p);
      if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) === 0) return false;
      if (p !== el && (cs.overflow !== 'visible' || cs.overflowX !== 'visible' || cs.overflowY !== 'visible')) {
        const q = p.getBoundingClientRect();
        x0 = Math.max(x0, q.left); y0 = Math.max(y0, q.top); x1 = Math.min(x1, q.right); y1 = Math.min(y1, q.bottom);
        if (x1 <= x0 || y1 <= y0) return false;
      }
    }
    return (x1 - x0) * (y1 - y0) >= 0.5 * a;
  };
  for (const el of document.body.querySelectorAll('*')) {
    if (skip.has(el.tagName)) continue;
    let direct = false;
    for (const n of el.childNodes) { if (n.nodeType === 3 && n.textContent.trim()) { direct = true; break; } }
    if (!direct) continue;
    const r = el.getBoundingClientRect();
    if (!visible(el, r)) continue;
    const text = (el.innerText || '').trim();
    if (!text) continue;
    out.push({tag: el.tagName.toLowerCase(), text: text.slice(0, 2000),
              bbox: {x: r.left + sx, y: r.top + sy, w: r.width, h: r.height}});
  }
  return out;
}
"""


async def _text_blocks(url: str) -> dict:
    """{"blocks": [...], "page_height": px} from a fresh load of *url* (the loop checks the page height against the
    capture's full-page screenshot, so blocks from a load that laid out differently are not used)."""
    from playwright.async_api import async_playwright

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        try:
            page = await (await browser.new_context(viewport=VIEWPORT, user_agent=UA)).new_page()
            await page.goto(url, wait_until="domcontentloaded", timeout=60_000)
            try:
                await page.wait_for_load_state("networkidle", timeout=15_000)
            except Exception:  # noqa: BLE001 - a page that keeps a connection open is still readable
                pass
            await page.evaluate("window.scrollTo(0, 0)")
            await page.wait_for_timeout(500)
            blocks = await page.evaluate(_TEXT_BLOCKS_JS)
            height = await page.evaluate("() => Math.max(document.documentElement.scrollHeight, "
                                         "document.body ? document.body.scrollHeight : 0)")
            return {"blocks": blocks, "page_height": height}
        finally:
            await browser.close()


def _serve(root: Path):
    """A static server for *root* on 127.0.0.1 (a free port), in a daemon thread. Like the live site (and
    bench.browser_modal's copies) it answers the page's analytics beacon POST with 204."""
    import functools
    import http.server
    import threading

    class H(http.server.SimpleHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self.close_connection = True
            self.send_response(204)
            self.end_headers()

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(H, directory=str(root)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


@app.function(image=HS.scan_image, cpu=2.0, memory=4096, timeout=FUNCTION_TIMEOUT_S, single_use_containers=True)
def scan_copy(site_files: dict[str, bytes], index_sha256: str, real_tribe: bool = True) -> dict:
    """Serve *site_files* inside this container and scan them. Returns {"files": {name: bytes}, "text_blocks",
    "served_url", "served_index_sha256", "seconds"} or {"error": str, ...}."""
    import asyncio
    import hashlib
    import os
    import tempfile
    import time
    import traceback
    import urllib.request

    t0 = time.time()
    os.environ.pop("STRING_API_KEY", None)  # a remote (String) browser could not reach 127.0.0.1 here
    root = Path(tempfile.mkdtemp(prefix="loop-site-"))
    for name, data in site_files.items():
        p = (root / name).resolve()
        if root.resolve() not in p.parents:
            return {"error": f"refusing a path outside the site root: {name!r}"}
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    srv = _serve(root)
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            served = hashlib.sha256(r.read()).hexdigest()
        if served != index_sha256:
            return {"error": f"served index.html sha256 {served} is not the requested copy {index_sha256}",
                    "served_index_sha256": served}
        files = HS.scan.local(url, real_tribe)
        if "scan_result.json" not in files:
            return {"error": "the human pipeline wrote no scan_result.json",
                    "log": files.get("log.txt", b"").decode("utf-8", "replace")[-4000:]}
        try:
            tb = asyncio.run(_text_blocks(url))
        except Exception:  # noqa: BLE001 - without text blocks the edit cannot be located: the loop sees unchecked
            tb = {"blocks": None, "page_height": None}
            files["log.txt"] = files.get("log.txt", b"") + f"\ntext blocks failed:\n{traceback.format_exc()}".encode()
        return {"files": {k: v for k, v in files.items() if k in KEEP_FILES}, "text_blocks": tb["blocks"],
                "text_blocks_page_height": tb["page_height"], "served_url": url, "served_index_sha256": served,
                "seconds": round(time.time() - t0, 1)}
    except Exception:  # noqa: BLE001 - reported, the loop treats it as no scan
        return {"error": traceback.format_exc()[-4000:]}
    finally:
        srv.shutdown()
        srv.server_close()
