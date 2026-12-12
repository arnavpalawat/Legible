"""Before/after crop of DesignForge Pro's two Pro plan cards, from the static copies the Claude rerun used.

    cd web && modal run design/shoot_cards.py

Serves bench/transfer/designforge_team_seats_site/8001 (original) and 8002 (fix) inside a Modal CPU container
(never on the Mac), screenshots each at 1280 wide, and clips to the Pro Monthly and Pro Annual cards. Writes
web/public/data/designforge-pro/card-before.jpg and card-after.jpg. The fix copy differs from the original only by
the edit in bench/transfer/designforge_team_seats_spec.json ("Includes 3 team seats." on both Pro cards).
"""

from __future__ import annotations

import io
import tarfile
from pathlib import Path

import modal

WEB = Path(__file__).resolve().parent.parent
SITE = WEB.parent / "bench" / "transfer" / "designforge_team_seats_site"
OUT = WEB / "public" / "data" / "designforge-pro"

image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install("playwright==1.66.0", "pillow")
    .run_commands("playwright install --with-deps chromium")
)
app = modal.App("legible-card-shots", image=image)

# The Pro cards: walk up from each "Choose plan" button to the smallest ancestor that holds a price.
CARDS_JS = """
() => {
  const btns = [...document.querySelectorAll('button, a')].filter(b => b.textContent.trim() === 'Choose plan');
  const cards = btns.map(b => { let e = b; while (e && !/\\$\\d/.test(e.textContent)) e = e.parentElement; return e; })
    .filter(e => e && /Pro (Monthly|Annual)/.test(e.textContent));
  const r = cards.map(c => c.getBoundingClientRect());
  const x0 = Math.min(...r.map(q => q.left)), y0 = Math.min(...r.map(q => q.top)) + window.scrollY;
  const x1 = Math.max(...r.map(q => q.right)), y1 = Math.max(...r.map(q => q.bottom)) + window.scrollY;
  return { x: x0, y: y0, w: x1 - x0, h: y1 - y0, n: cards.length };
}
"""


@app.function(timeout=600, cpu=2, memory=4096)
def shoot(site_tar: bytes) -> dict[str, bytes]:
    import functools
    import http.server
    import threading

    from PIL import Image
    from playwright.sync_api import sync_playwright

    root = Path("/tmp/site")
    with tarfile.open(fileobj=io.BytesIO(site_tar)) as t:
        t.extractall(root)
    servers = {}
    for port in ("8001", "8002"):
        h = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(root / port))
        s = http.server.ThreadingHTTPServer(("127.0.0.1", int(port)), h)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        servers[port] = s

    shots, boxes = {}, {}
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for port, name in (("8001", "before"), ("8002", "after")):
            page = browser.new_page(viewport={"width": 1280, "height": 900}, device_scale_factor=2)
            page.goto(f"http://127.0.0.1:{port}/", wait_until="networkidle")
            page.evaluate("document.fonts.ready")
            page.wait_for_timeout(800)
            box = page.evaluate(CARDS_JS)
            assert box["n"] == 2, box
            boxes[name] = box
            shots[name] = page.screenshot(full_page=True, type="png")
            page.close()
        browser.close()
    for s in servers.values():
        s.shutdown()

    # one clip for both, so the two crops line up: the union of both boxes, padded
    pad = 20
    x0 = min(b["x"] for b in boxes.values()) - pad
    y0 = min(b["y"] for b in boxes.values()) - pad
    x1 = max(b["x"] + b["w"] for b in boxes.values()) + pad
    y1 = max(b["y"] + b["h"] for b in boxes.values()) + pad
    out = {}
    for name, png in shots.items():
        im = Image.open(io.BytesIO(png)).convert("RGB")
        crop = im.crop((int(x0 * 2), int(y0 * 2), int(x1 * 2), int(y1 * 2)))
        buf = io.BytesIO()
        crop.save(buf, "JPEG", quality=86, optimize=True)
        out[name] = buf.getvalue()
    return out


@app.local_entrypoint()
def main():
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        for port in ("8001", "8002"):
            t.add(SITE / port, arcname=port)
    for name, jpg in shoot.remote(buf.getvalue()).items():
        dest = OUT / f"card-{name}.jpg"
        dest.write_bytes(jpg)
        print("wrote", dest)
