"""Modal deployment of the loop WebSocket server for live streaming to the viz/ dashboard.

    modal deploy loop/modal_server.py

Deploys a persistent ASGI app with a WebSocket endpoint. The viz/ dashboard connects to it via:

    http://localhost:3000/?ws=wss://<modal-app-url>/ws?url=<store_url>&dry-run=1

The loop runs inside the Modal container. Events stream over WebSocket in real time.

Query params for the /ws endpoint:
    url         — Whop store URL to optimize (required)
    dry-run     — if "1", uses fake engine/critic/scanner. Every connection is a dry run
                  unless it also sends a valid token (see below).
    (token)     — NOT a query param (it would land in logs and browser history). For a REAL
                  loop, the client's FIRST WebSocket message is {"token": "..."}; it must equal
                  LOOP_RUN_TOKEN from the Modal secret `loop-run-token`. With no secret set,
                  real runs are impossible and the endpoint is demo-only. Only one real run
                  at a time across the whole app (one container); others fall back to dry runs.
    out         — output directory inside the container (default: /tmp/loop-out)
    max-rounds  — max optimization rounds (default: 5, capped at 5)
    budget-usd  — budget limit in USD (default: 20, capped at 20)
"""

from __future__ import annotations

import hmac
import os
import re
import sys
from pathlib import Path

import modal

ROOT = Path(__file__).resolve().parent.parent
for _p in (str(ROOT), "/root/repo"):
    if _p not in sys.path:
        sys.path.insert(0, _p)

_IGNORE = ["**/__pycache__", "**/.venv", "**/test_output", "notebooks", "research",
           "tests", "web", "viz", "adtest", "docs"]

image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install("fastapi[standard]", "websockets", "anthropic")
    .add_local_dir(ROOT / "loop", "/root/repo/loop", ignore=_IGNORE)
    .add_local_dir(ROOT / "bench", "/root/repo/bench", ignore=_IGNORE)
    .add_local_dir(ROOT / "suggest", "/root/repo/suggest", ignore=_IGNORE)
    .add_local_dir(ROOT / "human", "/root/repo/human", ignore=_IGNORE)
)

ORIGINS = r"https?://localhost(:\d+)?|https://.*\.netlify\.app|https://.*\.vercel\.app"

app = modal.App("loop-viz-server")

MAX_ROUNDS_CAP = int(os.environ.get("LOOP_MAX_ROUNDS_CAP", "10"))
BUDGET_USD_CAP = float(os.environ.get("LOOP_BUDGET_USD_CAP", "50.0"))
MAX_CONNECTIONS = 10  # one container (max_containers=1) serving at most this many sockets


def real_run_allowed(token: str | None, expected: str | None = None) -> bool:
    """A real (non-dry) loop needs a server-side secret and a matching token.

    The endpoint is public, so without this anyone with the URL could start real
    AI-shopper runs on our accounts.
    """
    expected = os.environ.get("LOOP_RUN_TOKEN", "") if expected is None else expected
    if not expected or not token:
        return False
    return hmac.compare_digest(token.encode(), expected.encode())


def clamp_request(max_rounds: int, budget_usd: float, slug: str) -> tuple[int, float, str]:
    """Bound what one connection can spend and where it can write."""
    rounds = max(1, min(int(max_rounds), MAX_ROUNDS_CAP))
    budget = max(0.0, min(float(budget_usd), BUDGET_USD_CAP))
    safe = re.sub(r"[^A-Za-z0-9_-]", "", slug)[:40] or "store"
    return rounds, budget, f"/tmp/loop-out/{safe}"


@app.function(
    image=image,
    timeout=30 * 60,  # 30 min max per connection
    max_containers=1,  # total spend is bounded: one container, one real run at a time
    cpu=2,
    memory=4096,
    # Real (non-dry) loops also need secrets=[modal.Secret.from_name("loop-run-token"), ...]:
    # without LOOP_RUN_TOKEN every connection is a dry run.
)
@modal.concurrent(max_inputs=MAX_CONNECTIONS)
@modal.asgi_app(label="loop-viz")
def web():
    import asyncio
    import json
    import threading

    from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Query
    from fastapi.middleware.cors import CORSMiddleware

    sys.path.insert(0, "/root/repo")

    real_run_lock = threading.Lock()  # one real loop at a time in the (single) container

    api = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    api.add_middleware(
        CORSMiddleware,
        allow_origin_regex=ORIGINS,
        allow_methods=["GET"],
        allow_headers=["*"],
    )

    @api.get("/health")
    def health():
        return {"status": "ok"}

    @api.websocket("/ws")
    async def ws_endpoint(
        websocket: WebSocket,
        url: str = Query(..., description="Whop store URL"),
        dry_run: str = Query("0", alias="dry-run"),
        max_rounds: int = Query(MAX_ROUNDS_CAP, alias="max-rounds"),
        budget_usd: float = Query(BUDGET_USD_CAP, alias="budget-usd"),
        screen_runs: int = Query(5, alias="screen-runs"),
        relaxed: str = Query("0", description="1 to relax guardrails"),
        skip_confirm: str = Query("0", alias="skip-confirm", description="1 to auto-accept without confirm"),
    ):
        await websocket.accept()

        from loop import budget as B
        from loop.emitter import LoopEmitter
        from loop.orchestrator import Config, Loop

        slug = url.rstrip("/").split("/")[-1].split(".")[0] if "/" in url else url
        # Real runs only with a valid server-side token; everything else is a dry run.
        token = ""
        if dry_run != "1":
            # The token comes as the first message, never in the URL. Wait briefly for it.
            try:
                first = await asyncio.wait_for(websocket.receive_text(), timeout=5.0)
                token = str((json.loads(first) or {}).get("token") or "")
            except (asyncio.TimeoutError, ValueError, AttributeError):
                token = ""
        holds_real_lock = (dry_run != "1" and real_run_allowed(token)
                           and real_run_lock.acquire(blocking=False))
        is_dry = not holds_real_lock
        max_rounds, budget_usd, out = clamp_request(max_rounds, budget_usd, slug)
        screen_runs = max(1, min(int(screen_runs), 20))  # shopper runs per task per round

        emitter = LoopEmitter(url, slug)
        loop_obj = asyncio.get_event_loop()
        clients = {websocket}

        async def _broadcast(msg: str):
            try:
                await websocket.send_text(msg)
            except Exception:
                pass

        def broadcast(event: str, payload: dict):
            if not loop_obj:
                return
            report = payload.get("report", {})
            msg = json.dumps({"event": event, "report": report,
                              **{k: v for k, v in payload.items() if k != "report"}})
            asyncio.run_coroutine_threadsafe(_broadcast(msg), loop_obj)

        emitter.add_listener(broadcast)

        loop_done = threading.Event()
        loop_error: list[str] = []

        def run_loop():
            try:
                budget = B.Budget(usd_limit=budget_usd, agent_run_limit=None)
                cfg = Config(
                    url=url, out_dir=out, max_rounds=max_rounds,
                    screen_runs=screen_runs, ship=False, dry_run=is_dry,
                    resume=False, allow_unchecked_human=True,
                    relaxed_guardrails=(relaxed == "1"),
                    skip_confirm=(skip_confirm == "1"),
                )
                if is_dry:
                    from loop.fakes import FakeCritic, FakeEngine, FakeScanner
                    loop = Loop(cfg, FakeEngine(out), FakeCritic(), FakeScanner(),
                                budget, emitter=emitter)
                else:
                    from loop.critic import ClaudeCritic
                    from loop.engine import FixPassEngine
                    from loop.human_guard import NullScanner
                    loop = Loop(cfg, FixPassEngine(), ClaudeCritic(), NullScanner(),
                                budget, emitter=emitter)
                loop.run()
            except Exception as e:
                loop_error.append(f"{type(e).__name__}: {e}")
            finally:
                if holds_real_lock:
                    real_run_lock.release()
                loop_done.set()

        thread = threading.Thread(target=run_loop, daemon=True)
        thread.start()

        # Send init state
        init_msg = json.dumps({"event": "init", "report": emitter.current_report()})
        await websocket.send_text(init_msg)

        try:
            while not loop_done.is_set():
                try:
                    msg = await asyncio.wait_for(websocket.receive_text(), timeout=1.0)
                    data = json.loads(msg)
                    if data.get("action") == "ping":
                        await websocket.send_text(json.dumps({"event": "pong"}))
                except asyncio.TimeoutError:
                    continue
                except WebSocketDisconnect:
                    break

            # Send final state
            final = json.dumps({
                "event": "stop",
                "report": emitter.current_report(),
                "error": loop_error[0] if loop_error else None,
            })
            await websocket.send_text(final)
        except WebSocketDisconnect:
            pass

    return api
