"""Screenshot the built web app with headless Chromium on Modal (never on the Mac).

    cd web && npm run build && modal run design/shoot.py --out design/screens/v2 [--only glowup-fitness_overview]

Ships web/dist to a CPU container, serves it there, and writes one PNG per (store, screen, theme, width).
"""

from __future__ import annotations

import io
import json
import tarfile
from pathlib import Path

import modal

WEB = Path(__file__).resolve().parent.parent
image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install("playwright==1.66.0")
    .run_commands("playwright install --with-deps chromium")
)
app = modal.App("legible-web-shots", image=image)

STORES = ["glowup-fitness", "cryptovault-signals"]
TABS = ["overview", "page", "fixes", "runs", "ready"]
THEMES = ["dark", "light"]
WIDTHS = [(1280, 800), (1440, 900)]


def page_jobs(stores: list[str], tabs: list[str], themes: list[str], widths: list[tuple[int, int]]) -> list[dict]:
    return [{"name": f"{s}_{t}_{th}_{w}", "slug": s, "tab": t, "theme": th, "w": w, "h": h, "full": True}
            for s in stores for t in tabs for th in themes for w, h in widths]


def default_jobs() -> list[dict]:
    jobs = page_jobs(STORES, TABS, THEMES, WIDTHS)
    # the projector fold, and the embedded checkout
    for th in THEMES:
        jobs.append({"name": f"glowup-fitness_overview-fold_{th}_1280", "slug": "glowup-fitness", "tab": "overview",
                     "theme": th, "w": 1280, "h": 800, "full": False})
        jobs.append({"name": f"cryptovault-signals_overview-fold_{th}_1440", "slug": "cryptovault-signals",
                     "tab": "overview", "theme": th, "w": 1440, "h": 900, "full": False})
    jobs.append({"name": "glowup-fitness_checkout_dark_1280", "slug": "glowup-fitness", "tab": "ready", "theme": "dark",
                 "w": 1280, "h": 800, "full": False, "checkout": True})
    return jobs


@app.function(timeout=1800, cpu=4, memory=8192)
def shoot(dist_tar: bytes, jobs: list[dict]) -> list[tuple[str, bytes]]:
    import functools
    import http.server
    import threading
    from playwright.sync_api import sync_playwright

    root = Path("/tmp/dist")
    with tarfile.open(fileobj=io.BytesIO(dist_tar)) as t:
        t.extractall(root)
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(root))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 8123), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    out = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for j in jobs:
            ctx = browser.new_context(viewport={"width": j["w"], "height": j["h"]}, device_scale_factor=1,
                                      color_scheme=j["theme"])
            ctx.add_init_script(f"localStorage.setItem('legible-theme', {json.dumps(j['theme'])})")
            page = ctx.new_page()
            page.goto(f"http://127.0.0.1:8123/#/{j['slug']}/{j['tab']}", wait_until="networkidle")
            page.evaluate("document.fonts.ready")
            if j["full"]:
                # walk the page so in-view replays start, then let them finish
                total = page.evaluate("document.documentElement.scrollHeight")
                y = 0
                while y < total:
                    y += j["h"] // 2
                    page.evaluate(f"window.scrollTo(0, {y})")
                    page.wait_for_timeout(350)
                page.wait_for_timeout(5000)
                page.evaluate("window.scrollTo(0, 0)")
                page.wait_for_timeout(600)
            else:
                page.wait_for_timeout(7000)
            if j.get("checkout"):
                page.get_by_role("button", name="Get Legible").click()
                page.wait_for_timeout(9000)
            out.append((j["name"], page.screenshot(full_page=j["full"], type="png")))
            ctx.close()
        browser.close()
    srv.shutdown()
    return out


@app.local_entrypoint()
def main(out: str = "design/screens/v2", only: str = "", stores: str = "", tabs: str = "", themes: str = "",
         width: int = 0):
    """--stores/--tabs/--themes (comma lists) and --width pick a subset of full-page shots, no fold/checkout extras."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        t.add(WEB / "dist", arcname=".")
    if stores or tabs or themes or width:
        def sel(v: str, d: list[str]) -> list[str]:
            return v.split(",") if v else d
        ws = [(w, h) for w, h in WIDTHS if w == width] or [(width, 800)] if width else WIDTHS
        jobs = page_jobs(sel(stores, STORES), sel(tabs, TABS), sel(themes, THEMES), ws)
    else:
        jobs = default_jobs()
    jobs = [j for j in jobs if not only or any(o in j["name"] for o in only.split(","))]
    dest = Path(out) if Path(out).is_absolute() else WEB / out
    dest.mkdir(parents=True, exist_ok=True)
    for name, png in shoot.remote(buf.getvalue(), jobs):
        (dest / f"{name}.png").write_bytes(png)
        print("wrote", dest / f"{name}.png")
