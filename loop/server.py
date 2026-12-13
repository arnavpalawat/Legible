"""WebSocket server wrapping the loop CLI for live streaming to the React visualizer.

    python -m loop.server --url https://designforge-pro.whop.site/ --out loop_out/df --port 8765
    python -m loop.server --url https://demo-studio.whop.site/ --dry-run --out /tmp/loop-dry

Accepts the same arguments as `python -m loop` plus `--port` (default 8765).
Runs the loop in a background thread and broadcasts Report-shaped updates to all connected
WebSocket clients. Late-connecting clients get the full current state via an `init` event.

WebSocket protocol (server -> client):
    {"event": "init",   "report": Report}         — full state on connect
    {"event": "screen", "report": Report}          — after screen pass
    {"event": "fix",    "report": Report, ...}     — after fix written
    {"event": "budget", "report": Report}          — after checkpoint
    {"event": "stop",   "report": Report, ...}     — loop stopped
    ... and other stage events (guardrails, critic, human, confirm, accept, round)

Client -> server:
    {"action": "ping"}  -> {"event": "pong"}
"""

from __future__ import annotations

import asyncio
import json
import sys
import threading
from pathlib import Path

try:
    import websockets
    from websockets.server import serve
except ImportError:
    print("error: websockets package required. Install with: pip install websockets", file=sys.stderr)
    sys.exit(1)

from loop import budget as B
from loop.critic import DEFAULT_MODEL, ClaudeCritic
from loop.emitter import LoopEmitter
from loop.engine import EngineUnavailable, FixPassEngine
from loop.human_guard import NullScanner
from loop.orchestrator import Config, Loop


class Server:
    def __init__(self, port: int = 8765):
        self.port = port
        self.clients: set = set()
        self.emitter: LoopEmitter | None = None
        self.aio_loop: asyncio.AbstractEventLoop | None = None
        self._loop_result: dict | None = None
        self._loop_error: str | None = None

    async def handler(self, ws):
        self.clients.add(ws)
        try:
            # Send full current state on connect
            if self.emitter:
                init_msg = json.dumps({"event": "init", "report": self.emitter.current_report()})
                await ws.send(init_msg)

            async for msg in ws:
                try:
                    data = json.loads(msg)
                    if data.get("action") == "ping":
                        await ws.send(json.dumps({"event": "pong"}))
                except (json.JSONDecodeError, TypeError):
                    pass
        finally:
            self.clients.discard(ws)

    def broadcast(self, event: str, payload: dict) -> None:
        """Called by the emitter from the loop thread. Bridges to asyncio."""
        if not self.aio_loop or not self.clients:
            return
        report = payload.get("report", {})
        msg = json.dumps({"event": event, "report": report,
                          **{k: v for k, v in payload.items() if k != "report"}})
        asyncio.run_coroutine_threadsafe(self._broadcast(msg), self.aio_loop)

    async def _broadcast(self, msg: str) -> None:
        if not self.clients:
            return
        dead = set()
        for ws in self.clients:
            try:
                await ws.send(msg)
            except websockets.exceptions.ConnectionClosed:
                dead.add(ws)
        self.clients -= dead

    def run_loop(self, args) -> None:
        """Run the loop synchronously in a background thread."""
        from loop.__main__ import parse_args, summary  # noqa: PLC0415

        try:
            a = parse_args(args)
        except SystemExit:
            self._loop_error = "invalid arguments"
            return

        url = a.url
        slug = url.rstrip("/").split("/")[-1].split(".")[0] if "/" in url else url

        budget = B.Budget(usd_limit=a.budget_usd,
                          sec_limit=a.budget_minutes * 60 if a.budget_minutes is not None else None,
                          agent_run_limit=a.max_agent_runs)
        cfg = Config(url=a.url, out_dir=a.out, max_rounds=a.max_rounds, screen_runs=a.screen_runs,
                     ship=a.ship, dry_run=a.dry_run, resume=a.resume,
                     allow_unchecked_human=a.allow_unchecked_human,
                     relaxed_guardrails=getattr(a, 'relaxed_guardrails', False),
                     skip_confirm=getattr(a, 'skip_confirm', False),
                     extra={"critic_model": a.critic_model})

        self.emitter = LoopEmitter(url, slug)
        self.emitter.add_listener(self.broadcast)

        if a.dry_run:
            from loop.fakes import FakeCritic, FakeEngine, FakeScanner  # noqa: PLC0415
            loop = Loop(cfg, FakeEngine(a.out), FakeCritic(), FakeScanner(), budget, emitter=self.emitter)
        else:
            from loop.__main__ import make_scanner  # noqa: PLC0415
            scanner = make_scanner(a)
            # Use Qwen critic on Modal if --critic-model starts with "qwen" or "Qwen"
            if a.critic_model.lower().startswith("qwen"):
                from loop.qwen_critic import QwenCritic  # noqa: PLC0415
                critic = QwenCritic(model=a.critic_model)
            else:
                critic = ClaudeCritic(model=a.critic_model)
            loop = Loop(cfg, FixPassEngine(), critic, scanner, budget, emitter=self.emitter)

        try:
            t = loop.run()
            self._loop_result = t
            print(summary(t))
            print(f"trajectory: {loop.path}")
            # Generate patch output files
            try:
                from loop.patch_output import generate  # noqa: PLC0415
                files = generate(loop.path)
                for name, path in files.items():
                    print(f"  {name}: {path}")
            except Exception as pe:  # noqa: BLE001
                print(f"warning: patch output generation failed: {pe}", file=sys.stderr)
        except EngineUnavailable as e:
            self._loop_error = str(e)
            print(f"error: {e}", file=sys.stderr)
        except Exception as e:  # noqa: BLE001
            self._loop_error = f"{type(e).__name__}: {e}"
            print(f"error: {e}", file=sys.stderr)

    async def serve(self, loop_args: list[str]) -> None:
        self.aio_loop = asyncio.get_event_loop()

        # Start the loop in a background thread
        loop_thread = threading.Thread(target=self.run_loop, args=(loop_args,), daemon=True)
        loop_thread.start()

        print(f"WebSocket server listening on ws://localhost:{self.port}")
        print(f"Connect from the React app: VITE_WS_URL=ws://localhost:{self.port} npm run dev")

        async with serve(self.handler, "localhost", self.port):
            # Wait for the loop thread to finish
            while loop_thread.is_alive():
                await asyncio.sleep(0.5)

            # Keep server alive briefly so clients can get the final state
            print("Loop finished. Server will stay up for 30s for final state reads...")
            await asyncio.sleep(30)


def main(argv: list[str] | None = None) -> int:
    import argparse  # noqa: PLC0415

    # Extract --port before passing remaining args to the loop parser
    pre = argparse.ArgumentParser(add_help=False)
    pre.add_argument("--port", type=int, default=8765)
    known, remaining = pre.parse_known_args(argv)

    server = Server(port=known.port)
    try:
        asyncio.run(server.serve(remaining))
    except KeyboardInterrupt:
        print("\nServer stopped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
