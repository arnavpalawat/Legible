"""Scan and browser-check the A/B site on Modal, without deploying anything public.

    .venv/bin/modal run adtest/modal_check.py::scans [--real-tribe]   # writes adtest/scans/{a,b}/
    .venv/bin/modal run adtest/modal_check.py::browser                # end-to-end logger check

Both run the real collector (``adtest.collector.Collector``) inside the container on
127.0.0.1 with an in-memory store, so the scans see exactly the page visitors will get
(same HTML, same notice) and the browser check exercises the real request handler.

``scans`` runs the human pipeline (``human/modal_scan.py``: Playwright capture at
1280x800, Foveacast, TRIBE v2 on an H100 when --real-tribe, scroll analysis) on
``/?v=a`` and ``/?v=b``. ``browser`` loads the page as a visitor would, scrolls, adds a
pack to the cart, opens the store's checkout page, and checks what the server stored.
"""

from __future__ import annotations

import json
import secrets
import time
from pathlib import Path

import modal

from human import modal_scan

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "adtest" / "site" / "build"
PORT = 8765

app = modal.App("legible-adtest-check")
app.include(modal_scan.app)
image = (modal_scan.scan_image
         .add_local_python_source("adtest", "bench", "human")
         .add_local_dir(BUILD, "/site"))


def _serve():
    from adtest.collector import Collector, MemoryStore, serve_in_thread

    store = MemoryStore()
    col = Collector(Path("/site"), store, key=secrets.token_bytes(32), is_collecting=lambda: True)
    serve_in_thread(col, PORT)
    return col, store


@app.function(image=image, cpu=2.0, memory=4096, timeout=50 * 60)
def scan_variant(variant: str, real_tribe: bool) -> dict[str, bytes]:
    _serve()
    return modal_scan.scan.local(f"http://127.0.0.1:{PORT}/?v={variant}", real_tribe)


@app.function(image=image, cpu=2.0, memory=4096, timeout=15 * 60)
def browser_check() -> dict:
    from playwright.sync_api import sync_playwright

    col, store = _serve()
    base = f"http://127.0.0.1:{PORT}"
    report: dict = {"build": col.build, "visits": []}
    units = [u["sel"] for u in col.cfg["units"]]

    def visit(pw, path: str, *, gpc: bool = False, flow: bool = True) -> dict:
        b = pw.chromium.launch()
        ctx = b.new_context(viewport={"width": 1280, "height": 800})
        # Playwright sets navigator.webdriver, which the logger (rightly) ignores.
        # Pretend to be a normal browser here; optionally send Global Privacy Control.
        ctx.add_init_script("Object.defineProperty(navigator,'webdriver',{get:()=>false});"
                            + ("Object.defineProperty(navigator,'globalPrivacyControl',{get:()=>true});"
                               if gpc else ""))
        page = ctx.new_page()
        errors: list[str] = []
        page.on("console", lambda m: errors.append(m.text) if m.type in ("error", "warning") else None)
        page.on("pageerror", lambda e: errors.append(str(e)))
        external: list[str] = []
        page.on("request", lambda r: external.append(r.url) if not r.url.startswith(base) else None)
        page.goto(base + path, wait_until="networkidle")
        cfg = json.loads(page.locator("#adtest-config").text_content())
        page.wait_for_timeout(1500)
        out = {"path": path, "variant": cfg["variant"], "forced": cfg["forced"], "gpc": gpc,
               "notice": page.locator("#adtest-notice").inner_text() if page.locator("#adtest-notice").count() else None,
               "anchors": [page.locator(s).count() for s in units],
               "hero_button": None}
        hb = page.locator("section.hero a[href='#packs']")
        if hb.count():
            box = hb.bounding_box()
            out["hero_button"] = {"text": hb.inner_text(), "y": box["y"] if box else None,
                                  "h": box["height"] if box else None}
        if flow:
            for _ in range(14):  # read down the page like a person: ~7 s of scrolling with pauses
                page.mouse.wheel(0, 220)
                page.wait_for_timeout(500)
            page.locator("#packs").scroll_into_view_if_needed()
            page.select_option("select[id='c-Clip Set']", "Graphite")
            page.locator(".card button.btn").first.click()
            page.wait_for_timeout(600)
            out["drawer_open"] = page.locator("aside.drawer").count() == 1
            page.locator("a.co-btn").click()
            page.wait_for_timeout(1200)
            body = page.locator("body").inner_text()
            out["checkout_says_no_payment"] = "No payment was taken" in body
            out["checkout_url"] = page.url
        page.goto("about:blank")  # pagehide -> final beacon
        page.wait_for_timeout(500)
        ctx.close()
        b.close()
        time.sleep(1.0)
        out["console"] = errors[:20]
        out["third_party_requests"] = external[:20]
        out["records"] = [r for r in store.records() if r["pv"] == cfg["pv"]]
        return out

    with sync_playwright() as pw:
        report["visits"].append(visit(pw, "/"))
        report["visits"].append(visit(pw, "/?v=b"))
        report["visits"].append(visit(pw, "/?v=a", gpc=True, flow=False))
    report["all_records"] = len(store.records())
    return report


@app.local_entrypoint()
def scans(real_tribe: bool = False, out: str = "adtest/scans"):
    results = list(scan_variant.starmap([("a", real_tribe), ("b", real_tribe)], return_exceptions=True))
    for v, files in zip("ab", results):
        d = Path(out) / v
        d.mkdir(parents=True, exist_ok=True)
        if isinstance(files, Exception):
            (d / "log.txt").write_text(f"{type(files).__name__}: {files}")
            print(f"{v}: FAILED ({files})")
            continue
        for name, data in files.items():
            if name.startswith(("crops/", "heatmaps/")):
                continue  # keep the repo small; the overlay shows the same thing
            (d / name).parent.mkdir(parents=True, exist_ok=True)
            (d / name).write_bytes(data)
        print(f"{v} -> {d}: {'ok' if 'scan_result.json' in files else 'FAILED, see log.txt'}")


@app.local_entrypoint()
def browser(out: str = "adtest/scans/browser_check.json"):
    rep = browser_check.remote()
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text(json.dumps(rep, indent=2) + "\n")
    for v in rep["visits"]:
        last = v["records"][-1] if v["records"] else {}
        print(f"{v['path']:7s} variant={v['variant']} gpc={v['gpc']} records={len(v['records'])} "
              f"anchors={v['anchors']} band_ms={last.get('band_ms')} cta={last.get('cta')} "
              f"checkout={last.get('checkout')} final={last.get('final')} "
              f"no_payment_page={v.get('checkout_says_no_payment')} hero={v['hero_button']} "
              f"console={v['console']} 3p={len(v['third_party_requests'])}")
    print(f"-> {out}")
