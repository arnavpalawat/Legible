"""Screenshot the Threshold demo UI with headless Chromium on Modal (never on the Mac).

    cd assistant && npm run build:web && modal run design/shoot.py --out design/screens

Ships the server code, the built UI and the SYNTHETIC fixture (design/fixture-server.ts: scripted model,
made-up member data, fake Checkout) to a CPU container, clicks through the flow in the real UI, and writes PNGs.
No credentials, tokens or member data leave the Mac.
"""

from __future__ import annotations

import io
import tarfile
from pathlib import Path

import modal

ASSISTANT = Path(__file__).resolve().parent.parent
REPO = ASSISTANT.parent

image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("curl", "ca-certificates", "gnupg")
    .run_commands(
        "curl -fsSL https://deb.nodesource.com/setup_24.x | bash -",
        "apt-get install -y nodejs",
        "mkdir -p /deps && cd /deps && npm init -y >/dev/null && npm install --no-audit --no-fund "
        "@anthropic-ai/sdk@1.20.0 @modelcontextprotocol/sdk@1.32.2 zod@4",
    )
    .pip_install("playwright==1.66.0")
    .run_commands("playwright install --with-deps chromium")
)
app = modal.App("threshold-demo-shots", image=image)


def bundle() -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        for rel in ["assistant/src", "assistant/design/fixture-server.ts", "assistant/web/dist", "assistant/catalog.json",
                    "assistant/package.json", "mcp/src", "mcp/package.json"]:
            t.add(REPO / rel, arcname=rel)
    return buf.getvalue()


@app.function(timeout=900, cpu=2, memory=4096)
def shoot(tar: bytes, width: int, height: int) -> list[tuple[str, bytes]]:
    import os
    import shutil
    import subprocess
    import time
    from playwright.sync_api import sync_playwright

    root = Path("/app")
    with tarfile.open(fileobj=io.BytesIO(tar)) as t:
        t.extractall(root)
    shutil.copytree("/deps/node_modules", root / "node_modules", dirs_exist_ok=True)
    (root / "node_modules/@legible").mkdir(parents=True, exist_ok=True)
    link = root / "node_modules/@legible/mcp"
    if not link.exists():
        os.symlink(root / "mcp", link)

    env = {**os.environ, "FIXTURE_PAY_AFTER_MS": "9000"}
    srv = subprocess.Popen(["node", "design/fixture-server.ts", "5178"], cwd=root / "assistant", env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    line = srv.stdout.readline()
    if "fixture on" not in line:
        raise RuntimeError(f"fixture server failed: {line}{srv.stdout.read() if srv.poll() is not None else ''}")

    shots: list[tuple[str, bytes]] = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=2)

        def snap(name: str) -> None:
            time.sleep(0.6)
            shots.append((f"{name}_{width}.png", page.screenshot()))

        page.goto("http://localhost:5178/", wait_until="networkidle")
        page.get_by_text("$64.20").first.wait_for(timeout=15000)
        snap("01-start")

        page.get_by_role("button", name="I'm hosting four friends Saturday").click()
        page.get_by_text("Book this table?").wait_for(timeout=20000)
        snap("02-approve-reservation")

        page.get_by_role("button", name="Approve").click()
        page.get_by_text("Open Bilt checkout?").wait_for(timeout=20000)
        snap("03-approve-checkout")

        page.get_by_role("button", name="Open checkout").click()
        page.get_by_text("Here's the plan").wait_for(timeout=20000)
        page.get_by_text("Awaiting payment on Bilt").first.wait_for(timeout=10000)
        snap("04-checkout-handoff")

        page.get_by_text("Paid · confirmed by Bilt").first.wait_for(timeout=30000)
        page.get_by_role("button", name="Search doesn't say what's bookable").click()
        snap("05-paid-and-gaps")
        browser.close()
    srv.terminate()
    return shots


@app.local_entrypoint()
def main(out: str = "design/screens"):
    dest = Path(out)
    dest.mkdir(parents=True, exist_ok=True)
    tar = bundle()
    for w, h in [(1440, 900), (1280, 800)]:
        for name, png in shoot.remote(tar, w, h):
            (dest / name).write_bytes(png)
            print("wrote", dest / name)
