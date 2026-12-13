"""Bilt-channel shopper runs on Modal, with both MCP servers inside the same container.

The Bilt channel (bench/bilt_channel.py) gives the shopper two MCP servers: the store MCP and the Bilt Member MCP
record-and-replay stand-in. A Modal container can't reach a server on the Mac, so each run's container starts both
itself, from this repo's code:

  store  ``node mcp/src/dev.ts`` on 127.0.0.1:8787 with BILT_CHECKOUT_MOCK=1 (no Bilt session is opened) and
         WHOP_PROMO_MOCK=1 (coupons live in memory; nothing is written to Whop, no Whop key is sent). Whop catalog
         reads use Whop's public API, keyless.
  bilt   ``node mcp/src/bilt-replay-cli.ts replay <cassette>`` over stdio: recorded reads only, never live; the six
         write tools are mocked and logged.

The cassette holds real member data, so only a trimmed copy goes to the container (Bilt's tool list plus the few
recorded reads the v2 tasks can use, ``CASSETTE_CALLS``), passed as a call argument, written to the container's
/tmp and deleted after the run. Single-use containers; nothing is stored on Modal. No secret but the shopper's
own CLAUDE_CODE_OAUTH_TOKEN (Modal secret, see bench/modal_shopper.py) is in the container.

    .venv/bin/modal run bench/modal_bilt.py::smoke   # both servers come up and the store lists its tools
"""

from __future__ import annotations

import json
import os
import threading
import time
from contextlib import ExitStack
from pathlib import Path
from typing import Any

import modal

REPO = Path(__file__).resolve().parent.parent
CLAUDE_CODE_VERSION = "2.1.319"  # same pin as bench/modal_shopper.py
APP_DIR = "/app"
STORE_PORT = 8787
CASSETTE_PATH = "/tmp/bilt-cassette.json"
WRITES_LOG = "/tmp/bilt-writes.jsonl"
MCP_LOG = "/tmp/mcp-calls.jsonl"
FUNCTION_TIMEOUT = 20 * 60
MAX_PARALLEL = int(os.environ.get("SHOPPER_MODAL_PARALLEL", "8"))
_SLOTS = threading.BoundedSemaphore(max(1, MAX_PARALLEL))
# The recorded reads a v2 task can need. Everything else in the cassette (leases, payments, dining...) stays local.
CASSETTE_CALLS = (
    "get_loyalty_user {}",
    'get_bilt_cash_info {"balance_only":true}',
    "get_bilt_card_account_summary {}",
    "get_bilt_cards {}",
)

image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("curl", "ca-certificates", "gnupg")
    .run_commands(
        "curl -fsSL https://deb.nodesource.com/setup_24.x | bash -",  # Node >= 23.6 runs the TypeScript directly
        "apt-get install -y nodejs",
        f"npm install -g @anthropic-ai/claude-code@{CLAUDE_CODE_VERSION}",
        "node --version && claude --version",
    )
    .add_local_file(str(REPO / "mcp" / "package.json"), f"{APP_DIR}/mcp/package.json", copy=True)
    .run_commands(f"cd {APP_DIR}/mcp && npm install --omit=dev --no-audit --no-fund")
    .add_local_dir(str(REPO / "mcp" / "src"), f"{APP_DIR}/mcp/src", copy=True)
    .add_local_file(str(REPO / "assistant" / "src" / "checkout.ts"), f"{APP_DIR}/assistant/src/checkout.ts", copy=True)
)
app = modal.App("whopbench-bilt-shopper", image=image)


def trimmed_cassette(cassette: dict) -> dict:
    return {"tools": cassette.get("tools", []),
            "calls": {k: v for k, v in cassette.get("calls", {}).items() if k in CASSETTE_CALLS}}


def mcp_config(store_slug: str) -> dict:
    """The shopper's MCP config, with the container's paths."""
    return {"mcpServers": {
        "store": {"type": "http", "url": f"http://127.0.0.1:{STORE_PORT}/mcp/{store_slug}"},
        "bilt": {"type": "stdio", "command": "node",
                 "args": [f"{APP_DIR}/mcp/src/bilt-replay-cli.ts", "replay", CASSETTE_PATH],
                 "env": {"BILT_WRITES_LOG": WRITES_LOG}},
    }}


# ---------------------------------------------------------------------------
# In the container
# ---------------------------------------------------------------------------


def _start_store(store_env: dict) -> Any:
    import subprocess  # noqa: PLC0415
    import urllib.request  # noqa: PLC0415

    env = dict(os.environ, PORT=str(STORE_PORT), BILT_CHECKOUT_MOCK="1", WHOP_PROMO_MOCK="1", MCP_LOG_FILE=MCP_LOG,
               **{k: str(v) for k, v in store_env.items()})
    for k in ("CLAUDE_CODE_OAUTH_TOKEN", "BILT_CHECKOUT_CLIENT_SECRET", "WHOP_API_KEY", "WHOP_PROMO_API_KEY"):
        env.pop(k, None)  # the store server needs none of them, and must not have them
    proc = subprocess.Popen(["node", f"{APP_DIR}/mcp/src/dev.ts"], cwd=f"{APP_DIR}/mcp", env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, start_new_session=True)
    for _ in range(100):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{STORE_PORT}/", timeout=1)
            return proc
        except Exception as e:  # noqa: BLE001
            if getattr(e, "code", None):  # any HTTP answer (404) means it is listening
                return proc
            if proc.poll() is not None:
                raise RuntimeError("store MCP exited: " + (proc.stderr.read() or "")[-300:]) from None
            time.sleep(0.1)
    raise RuntimeError("store MCP did not start in 10 s")


def _stop(proc: Any) -> None:
    import signal  # noqa: PLC0415

    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def spawn_bounded(cmd: list[str], timeout: float, env: dict, cwd: str) -> dict:
    """Run *cmd* in its own process group; on timeout kill the whole group (as bench/modal_shopper.py does)."""
    import signal  # noqa: PLC0415
    import subprocess  # noqa: PLC0415

    t0 = time.monotonic()
    proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, start_new_session=True)
    timed_out = False
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            proc.kill()
        try:
            out, err = proc.communicate(timeout=30)
        except subprocess.TimeoutExpired:
            out, err = "", ""
    return {"stdout": out or "", "stderr": err or "", "timed_out": timed_out,
            "seconds": time.monotonic() - t0, "returncode": proc.returncode}


def _read(path: str) -> str:
    try:
        return Path(path).read_text()
    except OSError:
        return ""


@app.function(cpu=1.0, memory=2048, timeout=FUNCTION_TIMEOUT, single_use_containers=True, retries=0)
def run_bilt_cli(cmd: list[str], timeout: float, cassette_json: str, store_env: dict) -> dict:
    """One `claude -p` episode with the store MCP and the Bilt replay running next to it in this container."""
    import shutil  # noqa: PLC0415
    import tempfile  # noqa: PLC0415

    if not os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"):
        return {"stdout": "", "stderr": "auth: CLAUDE_CODE_OAUTH_TOKEN is empty in the Modal secret",
                "timed_out": False, "seconds": 0.0, "returncode": None}
    fd = os.open(CASSETTE_PATH, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(cassette_json)
    store = None
    home, cwd = tempfile.mkdtemp(prefix="shopper-home-"), tempfile.mkdtemp(prefix="whopbench-")
    try:
        store = _start_store(store_env)
        env = dict(os.environ, HOME=home, CLAUDE_CODE_DISABLE_CLAUDE_MDS="1", DISABLE_AUTOUPDATER="1",
                   ENABLE_TOOL_SEARCH="false")  # all tools in context, the same way every run (as bilt_channel)
        r = spawn_bounded(["claude"] + list(cmd[1:]), timeout, env=env, cwd=cwd)
        r["mcp_log"] = _read(MCP_LOG)
        r["writes_log"] = _read(WRITES_LOG)
        return r
    except Exception as e:  # noqa: BLE001
        return {"stdout": "", "stderr": f"infra: {type(e).__name__}: {e}"[:300], "timed_out": False,
                "seconds": 0.0, "returncode": None}
    finally:
        if store is not None:
            _stop(store)
        for p in (CASSETTE_PATH, WRITES_LOG, MCP_LOG):
            try:
                os.remove(p)
            except OSError:
                pass
        shutil.rmtree(cwd, ignore_errors=True)
        shutil.rmtree(home, ignore_errors=True)


@app.function(cpu=1.0, memory=1024, timeout=5 * 60, single_use_containers=True, retries=0)
def smoke_check(store_env: dict, slug: str) -> dict:
    """The store MCP comes up with the v2 tools (no claude run, no cassette)."""
    import urllib.request  # noqa: PLC0415

    store = _start_store(store_env)
    try:
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}).encode()
        req = urllib.request.Request(f"http://127.0.0.1:{STORE_PORT}/mcp/{slug}", data=body, method="POST",
                                     headers={"content-type": "application/json",
                                              "accept": "application/json, text/event-stream"})
        out = json.loads(urllib.request.urlopen(req, timeout=30).read())
        return {"tools": [t["name"] for t in out.get("result", {}).get("tools", [])]}
    finally:
        _stop(store)


# ---------------------------------------------------------------------------
# On the caller's side
# ---------------------------------------------------------------------------


class BiltModalShopper:
    """Runs one Bilt-channel episode on Modal. ``start(stack)`` once, then call from any number of threads."""

    def __init__(self, fn: Any = None, secret: str | None = None):
        self._fn = fn  # injectable for tests: anything with .remote(cmd, timeout, cassette_json, store_env) -> dict
        self._secret = secret
        self._lock = threading.Lock()

    def start(self, stack: ExitStack) -> "BiltModalShopper":
        from bench.modal_shopper import secret_name  # noqa: PLC0415

        with self._lock:
            if self._fn is None:
                name = self._secret or secret_name()
                stack.enter_context(app.run())
                self._fn = run_bilt_cli.with_options(secrets=[modal.Secret.from_name(name)])
        return self

    def __call__(self, cmd: list[str], timeout: float, cassette: dict, store_env: dict) -> dict:
        if self._fn is None:
            raise RuntimeError("BiltModalShopper.start(stack) first")
        t0 = time.monotonic()
        try:
            with _SLOTS:
                return self._fn.remote(cmd, float(timeout), json.dumps(trimmed_cassette(cassette)), store_env)
        except Exception as e:  # noqa: BLE001 - infrastructure, not a shopper choice
            return {"stdout": "", "stderr": f"modal: {type(e).__name__}: {e}"[:300], "timed_out": False,
                    "seconds": time.monotonic() - t0, "returncode": None, "modal_error": True}


_shared: BiltModalShopper | None = None
_shared_lock = threading.Lock()


def shared_runner() -> BiltModalShopper:
    global _shared
    with _shared_lock:
        if _shared is None:
            import atexit  # noqa: PLC0415

            stack = ExitStack()
            atexit.register(stack.close)
            _shared = BiltModalShopper().start(stack)
    return _shared


@app.local_entrypoint()
def smoke(slug: str = "momentum-labs-57cd", company: str = "biz_fiPt4aSxJGWK7C") -> None:
    env = {"WHOP_COMPANY_ID": company, "BILT_CHECKOUT_STORES": slug, "WHOP_PROMO_STORES": slug, "WHOP_BILT_CASH_STORES": slug}
    print(smoke_check.remote(env, slug))
