"""Modal deployment of the loop WebSocket server for live streaming to the viz/ dashboard.

    modal deploy loop/modal_server.py

Deploys a persistent ASGI app with a WebSocket endpoint. The viz/ dashboard connects to it via:

    http://localhost:3000/?ws=wss://<modal-app-url>/ws?url=<store_url>&dry-run=1

The loop runs inside the Modal container. Events stream over WebSocket in real time.

Query params for the /ws endpoint:
    url         — Whop store URL to optimize (required)
    dry-run     — if "1", uses fake engine/critic/scanner (default: 0)
    out         — output directory inside the container (default: /tmp/loop-out)
    max-rounds  — max optimization rounds (default: 5)
    budget-usd  — budget limit in USD (default: 20)
"""

from __future__ import annotations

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


@app.function(
    image=image,
    timeout=30 * 60,  # 30 min max per connection
    cpu=2,
    memory=4096,
    # Add secrets=[modal.Secret.from_name("anthropic")] for real (non-dry-run) loops
)
@modal.concurrent(max_inputs=10)
@modal.asgi_app(label="loop-viz")
def web():
    import asyncio
    import json
    import threading

    from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Query
    from fastapi.middleware.cors import CORSMiddleware

    sys.path.insert(0, "/root/repo")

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
        out: str = Query("/tmp/loop-out"),
        max_rounds: int = Query(5, alias="max-rounds"),
        budget_usd: float = Query(20.0, alias="budget-usd"),
    ):
        await websocket.accept()

        from loop import budget as B
        from loop.emitter import LoopEmitter
        from loop.orchestrator import Config, Loop

        slug = url.rstrip("/").split("/")[-1].split(".")[0] if "/" in url else url
        is_dry = dry_run == "1"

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
                    screen_runs=20, ship=False, dry_run=is_dry,
                    resume=False, allow_unchecked_human=True,
                    extra={"critic_model": "claude-sonnet-4-20250514"},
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
