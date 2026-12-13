"""WebSocket server wrapping the loop for live streaming to the viz/ dashboard.

    python -m loop.server --port 8765
    python -m loop.server --relaxed-guardrails --skip-confirm --port 8765

Each unique store URL gets ONE loop session. Multiple WebSocket clients (including
reconnects from the viz) join the same session and all receive events. A reconnecting
client gets the full current state via an ``init`` event, then continues streaming.

Connect from the landing page or directly:

    ws://localhost:8765/ws?url=https://designforge-pro.whop.site/

The viz/ dashboard URL:
    http://localhost:3000/?ws=ws://localhost:8765/ws?url=<store_url>

Query params for /ws:
    url         — Whop store URL to optimize (required)
    max-rounds  — max optimization rounds (default: 5)
    budget-usd  — budget limit in USD (default: 20)
    screen-runs — total shopper runs per round, all run at once (default: 10, max 20)

WebSocket protocol (server -> client):
    {"event": "init",   "report": Report}         — full state on connect
    {"event": "screen", "report": Report}          — after screen pass
    {"event": "fix",    "report": Report, ...}     — after fix written
    {"event": "stop",   "report": Report, ...}     — loop stopped
    ... and other stage events (guardrails, critic, human, confirm, accept, round)

Client -> server:
    {"action": "ping"}  -> {"event": "pong"}
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
import threading
from urllib.parse import parse_qs, urlparse

try:
    import websockets
    from websockets.server import serve
except ImportError:
    print("error: websockets package required. Install with: pip install websockets", file=sys.stderr)
    sys.exit(1)

from loop import budget as B
from loop.emitter import LoopEmitter
from loop.orchestrator import Config, Loop

MAX_ROUNDS_CAP = 10
BUDGET_USD_CAP = 200.0  # each H100 scan costs ~$0.79; increased for real pipeline
WARM_QWEN_CONTAINERS = 6  # ~one per task: a round's attempts write their fixes in parallel


class _Session:
    """One loop running against one URL. Multiple WS clients share it."""

    def __init__(self, url: str, slug: str, emitter: LoopEmitter, aio_loop: asyncio.AbstractEventLoop):
        self.url = url
        self.slug = slug
        self.emitter = emitter
        self.aio_loop = aio_loop
        self.clients: set = set()
        self.done = threading.Event()
        self.error: str | None = None

    def broadcast(self, event: str, payload: dict) -> None:
        if not self.aio_loop or not self.clients:
            return
        report = payload.get("report", {})
        msg = json.dumps({"event": event, "report": report,
                          **{k: v for k, v in payload.items() if k != "report"}})
        asyncio.run_coroutine_threadsafe(self._broadcast(msg), self.aio_loop)

    async def _broadcast(self, msg: str) -> None:
        dead = set()
        for ws in list(self.clients):
            try:
                await ws.send(msg)
            except Exception:
                dead.add(ws)
        self.clients -= dead


class Server:
    def __init__(self, port: int = 8765, relaxed: bool = False, skip_confirm: bool = False):
        self.port = port
        self.relaxed = relaxed
        self.skip_confirm = skip_confirm
        self._sessions: dict[str, _Session] = {}  # url -> session
        self._aio_loop: asyncio.AbstractEventLoop | None = None

    def _get_or_create_session(self, url: str, slug: str, max_rounds: int,
                               budget_usd: float, screen_total: int) -> _Session:
        """Return existing session for this URL, or create a new one."""
        if url in self._sessions:
            session = self._sessions[url]
            if not session.done.is_set():
                return session  # still running, join it
            # finished — clean up and start fresh
            del self._sessions[url]

        emitter = LoopEmitter(url, slug)
        session = _Session(url, slug, emitter, self._aio_loop)
        emitter.add_listener(session.broadcast)
        self._sessions[url] = session

        out = f"/tmp/loop-out/{slug}"

        def warm_models():
            # Load Qwen (one container per parallel fix attempt) and D1 while Phase 1 (~2.5 min human scan) runs,
            # so round 1's fix writes and critic calls find warm weights instead of paying the load themselves.
            try:
                from loop.d1_modal import d1_warm
                from loop.qwen_critic import qwen_warm
                qwen_warm(n=WARM_QWEN_CONTAINERS)
                d1_warm()
                print(f"[{slug}] warming {WARM_QWEN_CONTAINERS} Qwen + 1 D1 container(s)")
            except Exception as e:  # noqa: BLE001 - warm-up is an optimisation; the loop still works cold
                print(f"[{slug}] model warm-up failed: {type(e).__name__}: {e}", file=sys.stderr)

        threading.Thread(target=warm_models, daemon=True).start()

        def run_loop():
            try:
                budget = B.Budget(usd_limit=budget_usd, agent_run_limit=None)
                cfg = Config(
                    url=url, out_dir=out, max_rounds=max_rounds,
                    screen_total=screen_total, ship=False, dry_run=False,
                    resume=False, allow_unchecked_human=True,
                    relaxed_guardrails=self.relaxed,
                    skip_confirm=self.skip_confirm,
                    parallel_attempts=True,  # a round's attempts write fixes and run confirms at the same time
                )
                from loop.d1_critic import D1Critic
                from loop.engine import FixPassEngine
                from loop.modal_scanner import ModalScanner
                scanner = ModalScanner(
                    cache_dir=f"{out}/human_scans",
                    real_tribe=True,
                )
                loop = Loop(cfg, FixPassEngine(), D1Critic(), scanner,
                            budget, emitter=emitter)
                t = loop.run()
                print(f"[{slug}] loop finished: {t.get('stop_reason', '?')}")
            except Exception as e:
                session.error = f"{type(e).__name__}: {e}"
                print(f"[{slug}] loop error: {session.error}", file=sys.stderr)
            finally:
                session.done.set()

        thread = threading.Thread(target=run_loop, daemon=True)
        thread.start()
        print(f"[{slug}] started REAL loop for {url}")
        return session

    async def handler(self, ws):
        """Handle one WebSocket connection: join (or create) a session for the URL."""
        path = ws.request.path if hasattr(ws, 'request') and ws.request else (ws.path if hasattr(ws, 'path') else '/ws')
        qs = parse_qs(urlparse(path).query)

        url = (qs.get("url") or [""])[0]
        if not url:
            await ws.send(json.dumps({"event": "error", "detail": "url query param required"}))
            await ws.close()
            return

        max_rounds = min(int((qs.get("max-rounds") or ["5"])[0]), MAX_ROUNDS_CAP)
        budget_usd = min(float((qs.get("budget-usd") or ["20"])[0]), BUDGET_USD_CAP)
        screen_total = max(1, min(int((qs.get("screen-runs") or ["10"])[0]), 20))  # total, all concurrent
        slug = re.sub(r"[^A-Za-z0-9_-]", "", url.rstrip("/").split("/")[-1].split(".")[0])[:40] or "store"

        session = self._get_or_create_session(url, slug, max_rounds, budget_usd, screen_total)
        session.clients.add(ws)

        # Send full current state
        init_msg = json.dumps({"event": "init", "report": session.emitter.current_report()})
        await ws.send(init_msg)
        is_new = len(session.clients) == 1 and not session.done.is_set()
        print(f"[{slug}] client {'connected' if is_new else 'reconnected'} ({len(session.clients)} total)")

        try:
            while not session.done.is_set():
                try:
                    msg = await asyncio.wait_for(ws.recv(), timeout=1.0)
                    data = json.loads(msg)
                    if data.get("action") == "ping":
                        await ws.send(json.dumps({"event": "pong"}))
                except asyncio.TimeoutError:
                    continue
                except websockets.exceptions.ConnectionClosed:
                    break

            # Send final state if loop just finished
            if session.done.is_set():
                final = json.dumps({
                    "event": "stop",
                    "report": session.emitter.current_report(),
                    "error": session.error,
                })
                try:
                    await ws.send(final)
                except websockets.exceptions.ConnectionClosed:
                    pass
        except websockets.exceptions.ConnectionClosed:
            pass
        finally:
            session.clients.discard(ws)
            print(f"[{slug}] client disconnected ({len(session.clients)} remaining)")

    async def serve_forever(self) -> None:
        self._aio_loop = asyncio.get_event_loop()
        print(f"WebSocket server listening on ws://localhost:{self.port}")
        print(f"Connect: ws://localhost:{self.port}/ws?url=<store_url>")
        async with serve(self.handler, "localhost", self.port):
            await asyncio.Future()  # run forever


def main(argv: list[str] | None = None) -> int:
    import argparse

    p = argparse.ArgumentParser(prog="python -m loop.server")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--relaxed-guardrails", action="store_true")
    p.add_argument("--skip-confirm", action="store_true")
    a = p.parse_args(argv)

    server = Server(port=a.port, relaxed=a.relaxed_guardrails, skip_confirm=a.skip_confirm)
    try:
        asyncio.run(server.serve_forever())
    except KeyboardInterrupt:
        print("\nServer stopped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
