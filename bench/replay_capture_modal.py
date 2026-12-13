"""Page images and element boxes for the site's agent replay, rendered on Modal (never on this machine).

For each recorded browser run: serve the same static page copy the run used (same port, so the same URL), open it in
Chromium at the shopper's viewport (1280x800, bench.browser_modal.VIEWPORT), take a full-page image, then replay the
run's own clicks from the Playwright code its transcript recorded (e.g. ``page.getByRole('link', { name: 'Choose
plan: Team' })``). Before each click the element's box (page coordinates) is recorded. A click that stays on the page
(e.g. "See all features") is performed and a new full-page image is taken; a click that leaves the page (a link to
whop.com) is not performed: only its box is recorded.

Input and output are plain data, so the caller (bench.replay_export) decides what to keep. Nothing here calls a model.
"""

from __future__ import annotations

import json
import re

import modal

VIEWPORT = {"width": 1280, "height": 800}  # = bench.browser_modal.VIEWPORT
OUT_WIDTH = 1024  # images are scaled to this width (boxes too)

image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install("playwright==1.66.0", "pillow")
    .run_commands("playwright install --with-deps chromium")
)
app = modal.App("legible-replay-capture", image=image)

_CALL = re.compile(r"\.\s*(getByRole|getByText|getByLabel|getByTestId|getByPlaceholder|locator|first|last|nth|filter)\s*\(")


def _args(src: str, i: int) -> tuple[list, int]:
    """Parse a JS argument list starting just after '(' at src[i]; returns (args, index after ')')."""
    depth, j, start = 1, i, i
    quote = None
    while j < len(src) and depth:
        c = src[j]
        if quote:
            if c == "\\":
                j += 1
            elif c == quote:
                quote = None
        elif c in "'\"`":
            quote = c
        elif c in "({[":
            depth += 1
        elif c in ")}]":
            depth -= 1
        j += 1
    body = src[start:j - 1].strip()
    if not body:
        return [], j
    js = re.sub(r"'((?:[^'\\]|\\.)*)'", lambda m: json.dumps(m.group(1).replace("\\'", "'")), body)
    js = re.sub(r"([{,]\s*)([A-Za-z_][A-Za-z0-9_]*)\s*:", r'\1"\2":', js)
    return json.loads("[" + js + "]"), j


def locate(page, code: str):
    """The Python locator for one recorded JS line such as ``await page.getByRole('x', { name: 'y' }).click();``."""
    src = code.strip()
    src = re.sub(r"^await\s+", "", src)
    if not src.startswith("page"):
        raise ValueError(f"not a page locator: {code!r}")
    loc, i = page, len("page")
    while True:
        m = _CALL.match(src, i)
        if not m:
            break
        name = m.group(1)
        args, i = _args(src, m.end())
        opts = args[1] if len(args) > 1 and isinstance(args[1], dict) else {}
        if name == "getByRole":
            loc = loc.get_by_role(args[0], **{k: v for k, v in opts.items() if k in ("name", "exact", "checked",
                                                                                     "expanded", "level", "pressed",
                                                                                     "selected", "disabled")})
        elif name in ("getByText", "getByLabel", "getByPlaceholder"):
            fn = {"getByText": "get_by_text", "getByLabel": "get_by_label", "getByPlaceholder": "get_by_placeholder"}[name]
            loc = getattr(loc, fn)(args[0], **({"exact": opts["exact"]} if "exact" in opts else {}))
        elif name == "getByTestId":
            loc = loc.get_by_test_id(args[0])
        elif name == "locator":
            loc = loc.locator(args[0])
        elif name == "first":
            loc = loc.first
        elif name == "last":
            loc = loc.last
        elif name == "nth":
            loc = loc.nth(int(args[0]))
        elif name == "filter":
            loc = loc.filter(**({"has_text": args[0]["hasText"]} if args and "hasText" in args[0] else {}))
    if loc is page:
        raise ValueError(f"no locator in {code!r}")
    return loc


@app.function(cpu=1.0, memory=2048, timeout=10 * 60, retries=0)
def capture(sites: dict, plans: list) -> list:
    """sites: {port: {relpath: bytes}}; plans: [{id, port, clicks: [{n, code}], noclick?: bool}] (noclick: boxes only).
    Returns [{id, width, heights, frames: [jpeg bytes], boxes: {n: [x, y, w, h] | None}, frame_of: {n: k} (the image
    shown while step n runs), after: {n: k} (the image after an in-page click), errors: {n: str}}] with frames and boxes at OUT_WIDTH."""
    import functools
    import http.server
    import io
    import os
    import tempfile
    import threading

    from PIL import Image
    from playwright.sync_api import sync_playwright

    for port, files in sites.items():
        root = tempfile.mkdtemp(prefix=f"site{port}-")
        for rel, data in files.items():
            p = os.path.join(root, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as f:
                f.write(data)
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=root)
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", int(port)), handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()

    def shot(page) -> tuple[bytes, float, int]:
        png = page.screenshot(full_page=True, animations="disabled")
        im = Image.open(io.BytesIO(png)).convert("RGB")
        scale = OUT_WIDTH / im.width
        im = im.resize((OUT_WIDTH, round(im.height * scale)), Image.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=74, optimize=True, progressive=True)
        return buf.getvalue(), scale, im.height

    out = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for plan in plans:
            ctx = browser.new_context(viewport=VIEWPORT, device_scale_factor=1, reduced_motion="reduce")
            page = ctx.new_page()
            page.route(re.compile(r"^https?://(?!127\.0\.0\.1)"), lambda r: r.abort())  # nothing leaves the container
            page.goto(f"http://127.0.0.1:{plan['port']}/", wait_until="networkidle")
            page.wait_for_timeout(500)
            img, scale, h = shot(page)
            res = {"id": plan["id"], "width": OUT_WIDTH, "frames": [img], "heights": [h], "boxes": {}, "frame_of": {},
                   "after": {}, "errors": {}}
            for c in plan["clicks"]:
                n = str(c["n"])
                res["frame_of"][n] = len(res["frames"]) - 1
                try:
                    loc = locate(page, c["code"])
                    loc.first.scroll_into_view_if_needed(timeout=5000)
                    r = loc.first.evaluate("e => { const r = e.getBoundingClientRect(); "
                                           "return [r.left + scrollX, r.top + scrollY, r.width, r.height]; }")
                    res["boxes"][n] = [round(v * scale, 1) for v in r]
                    href = loc.first.evaluate("e => e.closest('a') ? e.closest('a').href : ''")
                    if plan.get("noclick") or (href and not href.startswith(f"http://127.0.0.1:{plan['port']}")):
                        continue  # leaves the page (whop.com): box only, as recorded
                    loc.first.click(timeout=5000)
                    page.wait_for_timeout(600)
                    img, scale, h = shot(page)
                    res["frames"].append(img)
                    res["heights"].append(h)
                    res["after"][n] = len(res["frames"]) - 1
                except Exception as e:  # noqa: BLE001 - recorded per step; the step then has no box
                    res["boxes"][n] = None
                    res["errors"][n] = f"{type(e).__name__}: {e}"[:300]
            out.append(res)
            ctx.close()
        browser.close()
    return out
