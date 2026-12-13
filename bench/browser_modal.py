"""The browser channel's browser, hosted on Modal (CPU), not on the Mac.

Two functions in one small CPU image:

- ``serve``: runs the Playwright MCP server (``@playwright/mcp``, headless
  Chromium, isolated in-memory profile, one browser context per MCP session)
  on port 8931 and exposes it through a Modal tunnel. The local ``claude -p``
  harness connects to ``<tunnel>/mcp`` over streamable HTTP. The container
  stops when the local side sets ``stop`` in a shared ephemeral Dict, or at
  ``max_seconds``.
- ``capture_pages``: brain ``Snapshot`` captures (``brain.snapshot``) for the
  pages where the shopper chose what to click. Uses String stealth browser
  when ``STRING_API_KEY`` is set, otherwise local Chromium. Returns the
  JSON + PNG bytes to copy back.

Used by ``bench.browser``; nothing here runs at import time except building
the image definition.

    with remote_browser() as (mcp_url, capture):
        ...  # point claude -p at mcp_url; capture(jobs, out_dir)
"""

from __future__ import annotations

import logging
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import modal

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
PORT = 8931
PW_MCP = "@playwright/mcp@0.0.87"  # pinned so the image's browser matches the server
VIEWPORT = "1280x800"  # same as human.capture.browser, so snapshots line up

image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("curl", "ca-certificates", "gnupg")
    .run_commands(
        "curl -fsSL https://deb.nodesource.com/setup_22.x | bash -",
        "apt-get install -y nodejs",
        f"npm install -g {PW_MCP}",
        "playwright-mcp install-browser chromium --with-deps",
    )
    .pip_install("playwright==1.66.0", "pillow", "python-dotenv", "httpx")
    .run_commands("playwright install --with-deps chromium")
    .add_local_dir(ROOT / "brain", "/root/repo/brain",
                   ignore=["**/__pycache__", "tests", "results", "fixtures"])
    .add_local_dir(ROOT / "human", "/root/repo/human",
                   ignore=["**/__pycache__", "**/.venv", "**/test_output", "notebooks", "research", "tests"])
)
app = modal.App("whopbench-browser", image=image)


def server_cmd(port: int = PORT) -> list[str]:
    return [
        "playwright-mcp",
        "--headless", "--isolated", "--browser", "chromium", "--no-sandbox",
        "--port", str(port), "--host", "0.0.0.0", "--allowed-hosts", "*",
        "--viewport-size", VIEWPORT,
        "--image-responses", "omit",
        "--output-dir", "/tmp/pw",
    ]


def start_static_servers(site_files: dict[str, bytes], root: str = "/tmp/site") -> list:
    """Write ``site_files`` ('<port>/<path>' -> bytes, from ``bench.static_site.load_site``)
    and serve each port directory at the root of http://127.0.0.1:<port>/, reachable
    only from inside this container (the shopper's browser runs here too)."""
    import subprocess
    import sys

    base = Path(root)
    ports = set()
    for name, data in site_files.items():
        p = base / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        ports.add(name.split("/", 1)[0])
    return [
        subprocess.Popen([sys.executable, "-c", _STATIC_SERVER, port, str(base / port)],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for port in sorted(ports)
    ]


# A plain static server that, like the live site, accepts the page's analytics beacon (the mirrored HTML
# carries Cloudflare's RUM script, which POSTs to /cdn-cgi/rum). Python's http.server answers POST with 501,
# which put "Console: 2 errors" into every page read of the copies but not of the live page.
_STATIC_SERVER = r"""
import functools, http.server, sys
class H(http.server.SimpleHTTPRequestHandler):
    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.close_connection = True; self.send_response(204); self.end_headers()
    def log_message(self, *a): pass
port, root = int(sys.argv[1]), sys.argv[2]
http.server.ThreadingHTTPServer(("127.0.0.1", port), functools.partial(H, directory=root)).serve_forever()
"""


@app.function(cpu=2.0, memory=4096, timeout=4 * 3600)
def serve(control: modal.Dict, max_seconds: int = 3 * 3600, site_files: dict[str, bytes] | None = None) -> str:
    import socket
    import subprocess

    statics = start_static_servers(site_files) if site_files else []
    proc = subprocess.Popen(server_cmd(), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    t0 = time.time()
    while time.time() - t0 < 120:
        try:
            socket.create_connection(("127.0.0.1", PORT), timeout=1).close()
            break
        except OSError:
            if proc.poll() is not None:
                err = proc.stderr.read() if proc.stderr else ""
                control["error"] = f"playwright-mcp exited {proc.returncode}: {err[-2000:]}"
                return "failed"
            time.sleep(0.5)
    with modal.forward(PORT) as tunnel:
        control["url"] = tunnel.url
        while time.time() - t0 < max_seconds:
            if control.get("stop", False) or proc.poll() is not None:
                break
            time.sleep(2)
    for s in statics:
        s.terminate()
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
    return "stopped"


@app.function(cpu=2.0, memory=4096, timeout=30 * 60)
def capture_pages(jobs: list[tuple[str, str]]) -> dict[str, bytes]:
    """Capture each (url, snapshot_id) into ``<id>.json`` + ``<id>.png``.
    A failed page comes back as ``<id>.error`` (utf-8 message)."""
    import asyncio
    import os
    import sys

    sys.path.insert(0, "/root/repo")
    from brain.snapshot import capture_snapshot, save_snapshot

    out = Path("/tmp/snaps")
    out.mkdir(parents=True, exist_ok=True)
    files: dict[str, bytes] = {}

    async def go() -> None:
        for url, sid in jobs:
            try:
                snap = await capture_snapshot(url, str(out), sid)
                save_snapshot(snap, out / f"{sid}.json")
                files[f"{sid}.json"] = (out / f"{sid}.json").read_bytes()
                files[f"{sid}.png"] = (out / f"{sid}.png").read_bytes()
            except Exception as e:  # noqa: BLE001 - report per page
                files[f"{sid}.error"] = f"{type(e).__name__}: {e}".encode()

    asyncio.run(go())
    return files


def remote_capture(jobs: list[tuple[str, str]], out_dir: Path) -> dict[str, str | Exception]:
    """``bench.browser`` CaptureFn: run ``capture_pages`` on Modal, write the
    files to *out_dir*, return snapshot_id -> JSON path (or the error)."""
    if not jobs:
        return {}
    out_dir.mkdir(parents=True, exist_ok=True)
    files = capture_pages.remote(jobs)
    got: dict[str, str | Exception] = {}
    for name, data in files.items():
        sid, ext = name.rsplit(".", 1)
        if ext == "error":
            got[sid] = RuntimeError(data.decode())
            continue
        (out_dir / name).write_bytes(data)
        if ext == "json":
            got[sid] = str(out_dir / name)
    for _, sid in jobs:
        got.setdefault(sid, RuntimeError("no snapshot returned"))
    return got


_shared_lock = threading.Lock()
_shared_stack = None


def _ensure_app_running() -> None:
    """One process-wide run of this app, so several grids (threads) can each spawn their own browser container
    (an App can only be run once at a time). Stopped at process exit."""
    global _shared_stack
    with _shared_lock:
        if _shared_stack is None:
            import atexit
            from contextlib import ExitStack

            st = ExitStack()
            st.enter_context(app.run())
            atexit.register(st.close)
            _shared_stack = st


@contextmanager
def shared_browser(site_files: dict[str, bytes] | None = None, cpu: float = 16.0, memory: int = 32768,
                   max_seconds: int = 3 * 3600, wait_seconds: int = 600) -> Iterator[str]:
    """Like remote_browser, but safe to use from many threads at once: each call spawns its own (bigger) browser
    container inside one shared app run and yields its MCP URL. The container stops when the block exits."""
    _ensure_app_running()
    fn = serve.with_options(cpu=cpu, memory=memory)
    with modal.Dict.ephemeral() as control:
        call = fn.spawn(control, max_seconds, site_files)
        t0 = time.time()
        while "url" not in control:
            if "error" in control:
                raise RuntimeError(control["error"])
            if time.time() - t0 > wait_seconds:
                call.cancel()
                raise TimeoutError("Playwright MCP on Modal did not come up")
            time.sleep(2)
        try:
            yield control["url"].rstrip("/") + "/mcp"
        finally:
            control["stop"] = True
            try:
                call.get(timeout=60)
            except Exception:  # noqa: BLE001
                call.cancel()


@contextmanager
def remote_browser(max_seconds: int = 3 * 3600, wait_seconds: int = 600,
                   site_files: dict[str, bytes] | None = None) -> Iterator[tuple[str, object]]:
    """Start the app, the MCP server and its tunnel; yield (mcp_url, capture).
    ``site_files`` (optional, from ``bench.static_site.load_site``) are served
    inside the same container at http://127.0.0.1:<port>/ for the shopper's
    browser. Everything shuts down on exit."""
    with modal.enable_output(), app.run():
        with modal.Dict.ephemeral() as control:
            call = serve.spawn(control, max_seconds, site_files)
            t0 = time.time()
            while "url" not in control:
                if "error" in control:
                    raise RuntimeError(control["error"])
                if time.time() - t0 > wait_seconds:
                    call.cancel()
                    raise TimeoutError("Playwright MCP on Modal did not come up")
                time.sleep(2)
            url = control["url"].rstrip("/") + "/mcp"
            logger.info("Playwright MCP on Modal: %s", url)
            try:
                yield url, remote_capture
            finally:
                control["stop"] = True
                try:
                    call.get(timeout=60)
                except Exception:  # noqa: BLE001
                    call.cancel()
