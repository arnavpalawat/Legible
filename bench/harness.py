"""Agent harness shared by both WhopBench channels.

Runs Claude headless through the Claude Code CLI (`claude -p ... --output-format
stream-json`) with every built-in tool disabled, so the agent can ONLY use the
MCP tools of the channel it is given (store MCP, or a browser MCP that may run
remotely, e.g. on Modal). Each run happens in an empty temp cwd with CLAUDE.md
loading and user/project settings turned off, so nothing from this repo or the
machine leaks into the agent's context.

stream-json -> Steps: every tool_use is one Step (turn = tool call); its
tool_result gives result_chars. Tokens, cost and duration come from the final
`result` event.

    run = run_agent(system_prompt, task_prompt, mcp_config, allowed_tools, model, max_turns)
    steps, final_text, usage, seconds, error = run   # tuple-style unpacking works
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Iterator

from bench.schema import Step

DEFAULT_MODEL = "claude-sonnet-5-5"
DEFAULT_TIMEOUT = 300.0  # seconds per run
MAX_PARALLEL = 3  # Krish's rule: at most 3 concurrent `claude -p` processes

# Shared by both channels so the only difference between them is the tool set.
SHOPPER_RULES = """You are a shopping agent acting for a person who wants to buy a subscription plan from one online store.
Rules:
- Use only the tools you are given. Find the plan that matches what the person asked for.
- Never pay, never enter payment details, never complete a purchase. Stop at the checkout: the person opens the checkout link and pays themselves.
- Finish with a short answer that names the plan, its price and the checkout link (the full URL).
- If you cannot complete the task, say so plainly instead of guessing."""


class AuthError(RuntimeError):
    """The CLI is not logged in. Every further run would fail the same way."""


@dataclass
class AgentRun:
    steps: list[Step] = field(default_factory=list)
    final_text: str = ""
    usage: dict = field(default_factory=dict)  # input_tokens (incl. cache), output_tokens, cost_usd, num_turns
    seconds: float = 0.0
    error: str = ""  # "" | "timeout" | "max_turns" | "auth: ..." | "cli: ..."
    results: list[str] = field(default_factory=list)  # tool result text, parallel to steps
    result_errors: list[bool] = field(default_factory=list)  # tool result is_error, parallel to steps
    stop_reason: str = ""  # the result event's subtype, e.g. success / error_max_turns
    events: list[dict] = field(default_factory=list)  # every parsed stream-json event, in order

    def __iter__(self) -> Iterator:
        return iter((self.steps, self.final_text, self.usage, self.seconds, self.error))

    # Flat names, so callers can read the run without knowing the usage dict (bench/browser.py does).
    @property
    def final_answer(self) -> str:
        return self.final_text

    @property
    def input_tokens(self) -> int:
        return int(self.usage.get("input_tokens", 0))

    @property
    def output_tokens(self) -> int:
        return int(self.usage.get("output_tokens", 0))

    @property
    def cost_usd(self) -> float:
        return float(self.usage.get("cost_usd", 0.0))


def mcp_server_config(name: str, url: str, transport: str = "http", headers: dict | None = None) -> dict:
    """An --mcp-config dict for one remote MCP server (http or sse)."""
    server: dict = {"type": transport, "url": url}
    if headers:
        server["headers"] = headers
    return {"mcpServers": {name: server}}


def mcp_tool_names(server: str, tools: Iterable[str]) -> list[str]:
    """Claude Code's names for MCP tools: mcp__<server>__<tool>."""
    return [f"mcp__{server}__{t}" for t in tools]


def short_tool_name(name: str) -> str:
    """mcp__store__list_plans -> list_plans."""
    return name.split("__", 2)[2] if name.startswith("mcp__") and name.count("__") >= 2 else name


def build_command(
    system_prompt: str,
    task_prompt: str,
    mcp_config: dict | str,
    allowed_tools: list[str],
    model: str,
    max_turns: int,
    claude_bin: str = "claude",
) -> list[str]:
    cfg = mcp_config if isinstance(mcp_config, str) else json.dumps(mcp_config)
    return [
        claude_bin, "-p", task_prompt,
        "--output-format", "stream-json", "--verbose",
        "--model", model,
        "--max-turns", str(max_turns),
        "--system-prompt", system_prompt,
        "--mcp-config", cfg,
        "--strict-mcp-config",
        "--tools", "",  # no built-in tools: no Bash, Read, WebFetch...
        "--allowedTools", ",".join(allowed_tools),
        "--permission-mode", "dontAsk",  # anything not allowed is denied, never prompted
        "--setting-sources", "",  # no user/project settings or hooks
        "--disable-slash-commands",
        "--no-session-persistence",
    ]


def _text_of(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(c.get("text", "") if isinstance(c, dict) else str(c) for c in content)
    return "" if content is None else str(content)


def parse_stream(lines: Iterable[str]) -> AgentRun:
    """Turn stream-json lines into an AgentRun (seconds/error filled by the caller if needed)."""
    run = AgentRun()
    index: dict[str, int] = {}
    last_text = ""
    result_event = None
    for line in lines:
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(ev, dict):
            continue
        run.events.append(ev)
        kind = ev.get("type")
        if kind == "assistant":
            for block in ev.get("message", {}).get("content", []) or []:
                if block.get("type") == "tool_use":
                    index[block.get("id", "")] = len(run.steps)
                    run.steps.append(Step(n=len(run.steps) + 1, tool=block.get("name", ""), args=block.get("input") or {}))
                    run.results.append("")
                    run.result_errors.append(False)
                elif block.get("type") == "text" and block.get("text"):
                    last_text = block["text"]
        elif kind == "user":
            content = ev.get("message", {}).get("content", [])
            for block in content if isinstance(content, list) else []:
                if isinstance(block, dict) and block.get("type") == "tool_result":
                    i = index.get(block.get("tool_use_id", ""))
                    if i is None:
                        continue
                    text = _text_of(block.get("content"))
                    run.results[i] = text
                    run.result_errors[i] = bool(block.get("is_error"))
                    run.steps[i].result_chars = len(text)
        elif kind == "result":
            result_event = ev
    if result_event is None:
        run.final_text = last_text
        run.error = "cli: no result event"
        return run
    u = result_event.get("usage") or {}
    run.usage = {
        "input_tokens": int(u.get("input_tokens", 0) or 0)
        + int(u.get("cache_creation_input_tokens", 0) or 0)
        + int(u.get("cache_read_input_tokens", 0) or 0),
        "output_tokens": int(u.get("output_tokens", 0) or 0),
        "cost_usd": float(result_event.get("total_cost_usd", 0) or 0),
        "num_turns": int(result_event.get("num_turns", 0) or 0),
        "duration_ms": int(result_event.get("duration_ms", 0) or 0),
    }
    run.stop_reason = result_event.get("subtype", "")
    text = result_event.get("result")
    run.final_text = text if isinstance(text, str) and text else last_text
    if run.stop_reason == "error_max_turns":
        run.error = "max_turns"
    elif result_event.get("is_error"):
        msg = run.final_text or result_event.get("terminal_reason", "") or "error"
        low = msg.lower()
        if "authenticate" in low or "oauth" in low or "not logged in" in low or "login" in low:
            run.error = "auth: " + msg.strip()[:300]
        else:
            run.error = "cli: " + msg.strip()[:300]
    return run


def _spawn(cmd: list[str], cwd: str, env: dict, timeout: float) -> tuple[str, str, bool]:
    """Run the CLI; returns (stdout, stderr, timed_out). Partial output survives a timeout."""
    # Own process group, so a timeout kills the CLI and everything it started (MCP clients etc.). Killing only
    # the CLI left children holding the pipes open, and the follow-up communicate() hung for an hour (fix pass).
    proc = subprocess.Popen(
        cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True,
    )
    try:
        out, err = proc.communicate(timeout=timeout)
        return out, err, False
    except subprocess.TimeoutExpired:
        import signal  # noqa: PLC0415

        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            proc.kill()
        try:
            out, err = proc.communicate(timeout=30)
        except subprocess.TimeoutExpired:
            out, err = "", ""
        return out or "", err or "", True


def run_agent(
    system_prompt: str = "",
    task_prompt: str = "",
    mcp_config: dict | str = "",
    allowed_tools: list[str] | tuple = (),
    model: str = DEFAULT_MODEL,
    max_turns: int = 20,
    timeout: float = DEFAULT_TIMEOUT,
    transcript_path: Path | str | None = None,
    claude_bin: str | None = None,
    extra_env: dict | None = None,
    *,
    prompt: str | None = None,
    cwd: str | Path | None = None,
    transcript: Path | str | None = None,
) -> AgentRun:
    """Run one headless agent episode.

    mcp_config: a dict, a JSON string, or a path to a JSON file, naming any server
    type Claude Code accepts: remote http / sse URLs (e.g. a browser MCP on Modal)
    or stdio. The agent sees only allowed_tools. prompt= and transcript= are
    aliases of task_prompt and transcript_path. cwd defaults to a fresh empty temp
    dir (removed afterwards); a caller-given cwd is used as is and kept.

    Raises AuthError if the CLI is not logged in."""
    task_prompt = prompt if prompt is not None else task_prompt
    transcript_path = transcript_path or transcript
    claude_bin = claude_bin or os.environ.get("WHOPBENCH_CLAUDE_BIN") or shutil.which("claude") or "claude"
    cmd = build_command(system_prompt, task_prompt, mcp_config, list(allowed_tools), model, max_turns, claude_bin)
    env = dict(os.environ)
    env["CLAUDE_CODE_DISABLE_CLAUDE_MDS"] = "1"  # no CLAUDE.md / memory in the agent's context
    # Remove CLAUDECODE so spawned `claude -p` doesn't detect a parent Claude Code session and refuse to run
    env.pop("CLAUDECODE", None)
    if extra_env:
        env.update(extra_env)
    own_cwd = cwd is None
    run_cwd = tempfile.mkdtemp(prefix="whopbench-") if own_cwd else str(cwd)
    t0 = time.monotonic()
    try:
        out, err, timed_out = _spawn(cmd, run_cwd, env, timeout)
    finally:
        if own_cwd:
            shutil.rmtree(run_cwd, ignore_errors=True)
    seconds = time.monotonic() - t0
    if transcript_path:
        p = Path(transcript_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(out)
    run = parse_stream(out.splitlines())
    run.seconds = seconds
    if timed_out:
        run.error = "timeout"
    elif run.error == "cli: no result event" and err.strip():
        run.error = "cli: " + err.strip().splitlines()[-1][:300]
    if run.error.startswith("auth:"):
        raise AuthError(run.error)
    return run
