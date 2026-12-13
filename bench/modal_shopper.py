"""AI-shopper runs (`claude -p`) inside Modal containers, not on the Mac.

The browser shopper (``bench.browser.run_browser_task``) takes a ``runner`` with the signature of
``bench.harness.run_agent``. ``modal_runner`` is that runner: it builds the exact same command
(``harness.build_command``: same system prompt, task prompt, Playwright MCP config, allowed tools,
model and turn cap) and runs it in a single-use Modal CPU container with the Claude Code CLI
installed. The browser is unchanged: the Playwright MCP server on Modal (``bench.browser_modal``),
reached over its tunnel URL. The transcript comes back as text and is parsed locally by
``harness.parse_stream``, so a Modal run and a local run produce identical rows.

Auth: the container reads ``CLAUDE_CODE_OAUTH_TOKEN`` from a Modal secret. The secret's name is
``SHOPPER_SECRET`` (env), default ``claudecode``, falling back to ``claude-code`` if the default does
not exist in the current Modal workspace. Nothing here reads, prints or stores the token.

Safety and fairness, same in every arm:
- each run gets a fresh empty cwd and HOME in a fresh container (``single_use_containers``);
- a hard per-run timeout kills the CLI's whole process group (``start_new_session`` + ``killpg``),
  and Modal's own function timeout backs it up;
- concurrency is bounded process-wide (``MODAL_MAX_PARALLEL``, env ``SHOPPER_MODAL_PARALLEL``, default 32)
  by a semaphore shared by every grid, so parallel grids cannot exceed it;
- a run that takes no browser step is an infrastructure run, not a shopper choice; the fix pass
  excludes and reruns those in every arm alike (``bench.fixpass.confirm.is_infra``). A Modal
  failure is returned as ``error="cli: modal: ..."`` with zero steps, so it falls under that rule.

Backend choice (``backend()``): env ``SHOPPER_BACKEND``, default ``modal``. ``local`` runs ``claude -p``
on this machine and must be asked for explicitly; nothing falls back to it.

    .venv/bin/modal run bench/modal_shopper.py::smoke     # token present? `claude -p "say ok"` works?
"""

from __future__ import annotations

import os
import threading
import time
from contextlib import ExitStack
from pathlib import Path
from typing import Any

import modal

try:  # not shipped into the container: run_cli / smoke_check need only the standard library
    from bench import harness
except ImportError:  # inside the Modal container
    harness = None  # type: ignore[assignment]

SHOPPER_MODEL = "claude-sonnet-5-5"  # = bench.harness.DEFAULT_MODEL
CLAUDE_CODE_VERSION = "2.1.319"  # the CLI the local shopper runs used; pinned so every arm gets the same CLI
DEFAULT_SECRET, FALLBACK_SECRET = "claudecode", "claude-code"
MODAL_MAX_PARALLEL = int(os.environ.get("SHOPPER_MODAL_PARALLEL", "32"))
_SLOTS = threading.BoundedSemaphore(max(1, MODAL_MAX_PARALLEL))  # process-wide cap over every grid
FUNCTION_TIMEOUT = 20 * 60  # Modal's backstop; the per-run timeout (bench.browser.RUN_TIMEOUT) fires first
KILL_GRACE = 30.0

image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("curl", "ca-certificates", "gnupg")
    .run_commands(
        "curl -fsSL https://deb.nodesource.com/setup_22.x | bash -",
        "apt-get install -y nodejs",
        f"npm install -g @anthropic-ai/claude-code@{CLAUDE_CODE_VERSION}",
        "claude --version",
    )
)
app = modal.App("whopbench-shopper", image=image)


def backend() -> str:
    b = (os.environ.get("SHOPPER_BACKEND") or "modal").strip().lower()
    if b not in ("modal", "local"):
        raise ValueError(f"SHOPPER_BACKEND={b!r}: use 'modal' (default) or 'local' (explicit opt-in)")
    return b


def max_parallel() -> int:
    """Concurrent shopper runs: harness.MAX_PARALLEL (3) on this machine, MODAL_MAX_PARALLEL on Modal."""
    return harness.MAX_PARALLEL if backend() == "local" else max(1, MODAL_MAX_PARALLEL)


# ---------------------------------------------------------------------------
# In the container
# ---------------------------------------------------------------------------


def spawn_bounded(cmd: list[str], timeout: float, env: dict | None = None, cwd: str | None = None) -> dict:
    """Run *cmd* in its own process group; on timeout kill the whole group (the CLI and the MCP clients it
    started). Returns {"stdout", "stderr", "timed_out", "seconds", "returncode"}. Partial output survives."""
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
            out, err = proc.communicate(timeout=KILL_GRACE)
        except subprocess.TimeoutExpired:
            out, err = "", ""
    return {"stdout": out or "", "stderr": err or "", "timed_out": timed_out,
            "seconds": time.monotonic() - t0, "returncode": proc.returncode}


@app.function(cpu=1.0, memory=2048, timeout=FUNCTION_TIMEOUT, single_use_containers=True, retries=0)
def run_cli(cmd: list[str], timeout: float) -> dict:
    """One `claude -p` episode in this (single-use) container, in a fresh empty cwd and HOME."""
    import shutil  # noqa: PLC0415
    import tempfile  # noqa: PLC0415

    if not os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"):
        return {"stdout": "", "stderr": "auth: CLAUDE_CODE_OAUTH_TOKEN is empty in the Modal secret",
                "timed_out": False, "seconds": 0.0, "returncode": None}
    home = tempfile.mkdtemp(prefix="shopper-home-")
    cwd = tempfile.mkdtemp(prefix="whopbench-")
    env = dict(os.environ, HOME=home, CLAUDE_CODE_DISABLE_CLAUDE_MDS="1", DISABLE_AUTOUPDATER="1")
    try:
        return spawn_bounded(["claude"] + list(cmd[1:]), timeout, env=env, cwd=cwd)
    finally:
        shutil.rmtree(cwd, ignore_errors=True)
        shutil.rmtree(home, ignore_errors=True)


@app.function(cpu=1.0, memory=2048, timeout=5 * 60, single_use_containers=True, retries=0)
def smoke_check() -> dict:
    """Token present (length only, never the value) and `claude -p "say ok" --max-turns 1` answers."""
    import shutil  # noqa: PLC0415
    import subprocess  # noqa: PLC0415
    import tempfile  # noqa: PLC0415

    tok = os.environ.get("CLAUDE_CODE_OAUTH_TOKEN", "")
    res: dict[str, Any] = {"token_len": len(tok),
                           "version": subprocess.run(["claude", "--version"], capture_output=True,
                                                     text=True).stdout.strip()}
    if not tok:
        return res
    home, cwd = tempfile.mkdtemp(), tempfile.mkdtemp()
    env = dict(os.environ, HOME=home, CLAUDE_CODE_DISABLE_CLAUDE_MDS="1", DISABLE_AUTOUPDATER="1")
    r = spawn_bounded(["claude", "-p", "say ok", "--max-turns", "1", "--model", SHOPPER_MODEL,
                       "--tools", "", "--setting-sources", "", "--no-session-persistence"], 120, env=env, cwd=cwd)
    shutil.rmtree(home, ignore_errors=True)
    shutil.rmtree(cwd, ignore_errors=True)
    res.update(stdout=r["stdout"][-300:].replace(tok, "<redacted>") if tok else r["stdout"][-300:],
               stderr=r["stderr"][-300:].replace(tok, "<redacted>"), returncode=r["returncode"],
               timed_out=r["timed_out"])
    return res


# ---------------------------------------------------------------------------
# On the caller's side
# ---------------------------------------------------------------------------


def _secret_exists(name: str) -> bool:
    try:
        modal.Secret.from_name(name).hydrate()
        return True
    except Exception:  # noqa: BLE001 - NotFoundError and friends
        return False


def secret_name() -> str:
    """SHOPPER_SECRET if set (must exist), else 'claudecode', else 'claude-code'."""
    want = os.environ.get("SHOPPER_SECRET")
    if want:
        if not _secret_exists(want):
            raise RuntimeError(f"Modal secret {want!r} (SHOPPER_SECRET) not found in this Modal workspace")
        return want
    for n in (DEFAULT_SECRET, FALLBACK_SECRET):
        if _secret_exists(n):
            return n
    raise RuntimeError(f"no Modal secret {DEFAULT_SECRET!r} or {FALLBACK_SECRET!r} holding CLAUDE_CODE_OAUTH_TOKEN "
                       "in this Modal workspace; create one (`modal secret create claudecode "
                       "CLAUDE_CODE_OAUTH_TOKEN=...`, token from `claude setup-token`) or set SHOPPER_SECRET")


class ModalShopper:
    """A ``bench.harness.run_agent``-compatible runner whose CLI runs on Modal. Start it once per grid
    (``start(stack)`` enters the ephemeral app) and call it from any number of threads."""

    def __init__(self, fn: Any = None, secret: str | None = None):
        self._fn = fn  # injectable for tests: anything with .remote(cmd, timeout) -> dict
        self._secret = secret
        self._lock = threading.Lock()

    def start(self, stack: ExitStack) -> "ModalShopper":
        with self._lock:
            if self._fn is None:
                name = self._secret or secret_name()
                stack.enter_context(app.run())
                self._fn = run_cli.with_options(secrets=[modal.Secret.from_name(name)])
                self._secret = name
        return self

    def __call__(self, system_prompt: str = "", task_prompt: str = "", mcp_config: dict | str = "",
                 allowed_tools: list[str] | tuple = (), model: str = SHOPPER_MODEL, max_turns: int = 20,
                 timeout: float = 300.0, transcript_path: Path | str | None = None,
                 claude_bin: str | None = None, extra_env: dict | None = None, *, prompt: str | None = None,
                 cwd: str | Path | None = None, transcript: Path | str | None = None) -> harness.AgentRun:
        if self._fn is None:
            raise RuntimeError("ModalShopper.start(stack) first")
        if extra_env:
            raise ValueError("extra_env is not forwarded to Modal shopper runs")
        task_prompt = prompt if prompt is not None else task_prompt
        transcript_path = transcript_path or transcript
        cmd = harness.build_command(system_prompt, task_prompt, mcp_config, list(allowed_tools), model, max_turns,
                                    "claude")
        t0 = time.monotonic()
        try:
            with _SLOTS:  # at most MODAL_MAX_PARALLEL claude -p containers at once, across all grids
                r = self._fn.remote(cmd, float(timeout))
        except Exception as e:  # noqa: BLE001 - infrastructure, not a shopper choice (zero steps)
            r = {"stdout": "", "stderr": f"modal: {type(e).__name__}: {e}"[:300], "timed_out": False,
                 "seconds": time.monotonic() - t0, "returncode": None, "modal_error": True}
        out, err = r.get("stdout", ""), r.get("stderr", "")
        if transcript_path:
            p = Path(transcript_path)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(out)
        run = harness.parse_stream(out.splitlines())
        run.seconds = float(r.get("seconds") or (time.monotonic() - t0))
        if r.get("timed_out"):
            run.error = "timeout"
        elif r.get("modal_error"):
            run.error = "cli: " + err
        elif err.startswith("auth:"):
            run.error = err[:300]
        elif run.error == "cli: no result event" and err.strip():
            run.error = "cli: " + err.strip().splitlines()[-1][:300]
        if run.error.startswith("auth:"):
            raise harness.AuthError(run.error)
        return run


def make_runner(stack: ExitStack) -> Any:
    """The shopper runner for one grid: the process-wide ModalShopper (default; grids may run in parallel threads,
    so they share one app run and one concurrency cap), or, only with SHOPPER_BACKEND=local,
    ``bench.harness.run_agent`` on this machine. *stack* is kept for callers that scope their own runner."""
    if backend() == "local":
        return harness.run_agent
    return shared_runner()


_shared: ModalShopper | None = None
_shared_lock = threading.Lock()


def shared_runner() -> ModalShopper:
    """One process-wide ModalShopper (its app stops at exit), for callers without a grid of their own
    (``bench.browser.default_runner``: the bench CLIs)."""
    global _shared
    with _shared_lock:
        if _shared is None:
            import atexit  # noqa: PLC0415

            stack = ExitStack()
            atexit.register(stack.close)
            _shared = ModalShopper().start(stack)
    return _shared


@app.local_entrypoint()
def smoke(secret: str = "") -> None:
    names = [secret] if secret else [DEFAULT_SECRET, FALLBACK_SECRET]
    for n in names:
        if not _secret_exists(n):
            print(f"{n}: not found")
            continue
        try:
            r = smoke_check.with_options(secrets=[modal.Secret.from_name(n)]).remote()
        except Exception as e:  # noqa: BLE001
            print(f"{n}: modal error {type(e).__name__}: {e}")
            continue
        ok = "ok" in (r.get("stdout") or "").lower() and r.get("returncode") == 0
        print(f"{n}: token_len={r['token_len']} cli={r.get('version')} rc={r.get('returncode')} "
              f"works={ok} stdout={r.get('stdout', '')[:120]!r} stderr={r.get('stderr', '')[:200]!r}")
