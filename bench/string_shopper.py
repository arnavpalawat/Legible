"""String Web Access + Qwen 2.5-32B shopper agent.

Replaces ``claude -p`` / Modal browser containers with:
  1. String REST API for all browser interactions.
  2. Qwen 2.5-32B on Modal H100 for shopper decision-making.

Drop-in runner compatible with ``bench.harness.run_agent``'s signature.

Usage:
    from bench.string_shopper import make_runner, shared_runner
    runner = make_runner(stack)  # or shared_runner()
    result = runner(system_prompt, task_prompt, ...)
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from contextlib import ExitStack
from pathlib import Path
from typing import Any

import requests

from bench import harness
from bench.harness import AgentRun, SHOPPER_RULES
from bench.schema import Step

log = logging.getLogger(__name__)

STRING_API_URL = "https://request.usestring.ai/v1/fetch"
MAX_PARALLEL = int(os.environ.get("STRING_SHOPPER_PARALLEL", "8"))
MAX_TURNS = 20
MAX_PAGE_CHARS = 12_000
REQUEST_TIMEOUT = 60.0
_SLOTS = threading.BoundedSemaphore(max(1, MAX_PARALLEL))

QWEN_ACTION_SCHEMA = """
You are browsing a web page using a browser automation tool. On each turn you receive
the current page as markdown. Decide what to do next.

Return a JSON object (no markdown fences):
{
  "reasoning": "why you chose these actions",
  "actions": [
    {"type": "click", "selector": "text=Pro Plan"},
    {"type": "wait", "selector": ".checkout-button"},
    {"type": "scroll", "direction": "down", "amount": 500}
  ],
  "done": false,
  "final_answer": null
}

Action types: click, type (with "text" field), scroll (direction: up/down, amount in px),
navigate (with "url" field), wait (with "selector" field).

When you have completed the task, set "done": true and fill "final_answer" with:
  PLAN: <plan name>
  PRICE: <price>
  CHECKOUT: <checkout URL>

If you cannot complete the task, set "done": true and explain in "final_answer".
"""


def string_fetch(url: str, actions: list[dict] | None = None, fmt: str = "markdown") -> dict:
    """Call the String Web Access REST API."""
    api_key = os.environ.get("STRING_API_KEY")
    if not api_key:
        raise RuntimeError("STRING_API_KEY not set in environment")

    payload: dict[str, Any] = {"url": url, "format": fmt}
    if actions:
        payload["actions"] = actions

    resp = requests.post(
        STRING_API_URL,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json=payload,
        timeout=REQUEST_TIMEOUT,
    )
    resp.raise_for_status()
    return resp.json()


def _parse_qwen_response(raw: str) -> dict:
    """Extract JSON from Qwen's response, tolerating markdown fences."""
    cleaned = raw.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    cleaned = cleaned.strip()

    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if match:
            parsed = json.loads(match.group())
        else:
            raise

    return {
        "reasoning": parsed.get("reasoning", ""),
        "actions": parsed.get("actions", []),
        "done": bool(parsed.get("done", False)),
        "final_answer": parsed.get("final_answer"),
    }


def _extract_url(task_prompt: str, mcp_config: dict | str) -> str | None:
    """Extract the target URL from the task prompt or MCP config."""
    m = re.search(r"https?://[^\s\"']+", task_prompt)
    if m:
        return m.group(0).rstrip(".,;)")

    if isinstance(mcp_config, str):
        try:
            mcp_config = json.loads(mcp_config)
        except (json.JSONDecodeError, TypeError):
            return None
    if isinstance(mcp_config, dict):
        for server in (mcp_config.get("mcpServers") or {}).values():
            url = server.get("url", "")
            if url.startswith("http"):
                return url
    return None


class StringQwenRunner:
    """Shopper runner: String for browsing, Qwen for decisions.

    Compatible with ``bench.harness.run_agent``'s signature (``runner=`` injection).
    """

    def __init__(self):
        self._started = False
        self._qwen_app = None
        self._run_qwen = None
        self._lock = threading.Lock()

    def start(self, stack: ExitStack) -> "StringQwenRunner":
        """Enter the Modal Qwen app context. Idempotent."""
        with self._lock:
            if not self._started:
                from loop.qwen_critic import Qwen, app as qwen_app
                from loop.modal_shared import ensure_running
                ensure_running(qwen_app)  # shared with the writer/critic: one app run per process
                self._qwen_app = qwen_app
                self._run_qwen = Qwen().complete  # warm weights; same (system, user, ..., max_tokens) call
                self._started = True
        return self

    def __call__(
        self,
        system_prompt: str = "",
        task_prompt: str = "",
        mcp_config: dict | str = "",
        allowed_tools: list[str] | tuple = (),
        model: str = "Qwen/Qwen2.5-32B-Instruct",
        max_turns: int = MAX_TURNS,
        timeout: float = 300.0,
        transcript_path: Path | str | None = None,
        claude_bin: str | None = None,
        extra_env: dict | None = None,
        *,
        prompt: str | None = None,
        cwd: str | Path | None = None,
        transcript: Path | str | None = None,
    ) -> AgentRun:
        task_prompt = prompt if prompt is not None else task_prompt
        transcript_path = transcript_path or transcript

        url = _extract_url(task_prompt, mcp_config)
        if not url:
            run = AgentRun()
            run.error = "cli: no URL found in task prompt or mcp_config"
            return run

        full_system = f"{system_prompt}\n\n{QWEN_ACTION_SCHEMA}" if system_prompt else QWEN_ACTION_SCHEMA
        transcript_lines: list[str] = []

        t0 = time.monotonic()
        try:
            with _SLOTS:
                run = self._agent_loop(url, full_system, task_prompt, model, max_turns, timeout, transcript_lines)
        except Exception as e:
            run = AgentRun()
            run.error = f"cli: {type(e).__name__}: {str(e)[:200]}"
            log.exception("StringQwenRunner failed")
        run.seconds = time.monotonic() - t0

        if transcript_path:
            p = Path(transcript_path)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("\n".join(transcript_lines))

        return run

    def _agent_loop(
        self, url: str, system_prompt: str, task_prompt: str,
        model: str, max_turns: int, timeout: float, transcript_lines: list[str],
    ) -> AgentRun:
        run = AgentRun()
        t0 = time.monotonic()
        history: list[dict] = []
        current_url = url

        for turn in range(max_turns):
            if time.monotonic() - t0 > timeout:
                run.error = "timeout"
                break

            # 1. Fetch page via String
            try:
                page_result = string_fetch(current_url)
            except Exception as e:
                run.steps.append(Step(n=turn + 1, tool="string_fetch", args={"url": current_url}))
                run.results.append(f"Error: {e}")
                run.result_errors.append(True)
                run.error = f"cli: string_fetch failed: {type(e).__name__}: {str(e)[:200]}"
                break

            page_md = (page_result.get("content") or "")[:MAX_PAGE_CHARS]
            transcript_lines.append(json.dumps({"turn": turn + 1, "type": "page", "url": current_url,
                                                "content_len": len(page_md)}))

            # 2. Ask Qwen
            history_section = self._build_history(history)
            user_prompt = f"TASK: {task_prompt}\n\n{history_section}\n\nCURRENT PAGE ({current_url}):\n{page_md}\n"

            try:
                raw = self._run_qwen.remote(system_prompt, user_prompt, 2048)
                decision = _parse_qwen_response(raw)
            except Exception as e:
                run.error = f"cli: qwen_decide failed: {type(e).__name__}: {str(e)[:200]}"
                break

            transcript_lines.append(json.dumps({"turn": turn + 1, "type": "decision",
                                                "reasoning": decision["reasoning"],
                                                "actions": decision["actions"], "done": decision["done"]}))

            run.steps.append(Step(n=turn + 1, tool="qwen_decide",
                                  args={"task": task_prompt[:100], "turn": turn + 1}))
            run.results.append(decision["reasoning"])
            run.result_errors.append(False)
            history.append({"actions": decision["actions"], "reasoning": decision["reasoning"]})

            # 3. Done?
            if decision["done"]:
                run.final_text = decision["final_answer"] or ""
                run.stop_reason = "success"
                break

            # 4. Execute actions via String
            if decision["actions"]:
                try:
                    action_result = string_fetch(current_url, actions=decision["actions"])
                    new_url = action_result.get("url")
                    if new_url:
                        current_url = new_url
                except Exception as e:
                    log.warning("String action failed (continuing): %s", e)

                run.steps.append(Step(n=turn + 1, tool="string_actions",
                                      args={"actions": decision["actions"]}))
                run.results.append(f"Executed {len(decision['actions'])} actions")
                run.result_errors.append(False)
        else:
            run.error = "max_turns"
            run.stop_reason = "error_max_turns"

        run.usage = {"input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0, "num_turns": len(history)}
        return run

    @staticmethod
    def _build_history(history: list[dict]) -> str:
        if not history:
            return "PREVIOUS ACTIONS: (none - this is the first turn)"
        lines = ["PREVIOUS ACTIONS:"]
        for i, turn in enumerate(history, 1):
            actions_str = json.dumps(turn.get("actions", []), indent=None)
            lines.append(f"  Turn {i}: {actions_str}")
            if turn.get("reasoning"):
                lines.append(f"    Reasoning: {turn['reasoning']}")
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# Factory functions (match bench/modal_shopper.py's interface)
# ---------------------------------------------------------------------------

_shared: StringQwenRunner | None = None
_shared_lock = threading.Lock()


def make_runner(stack: ExitStack) -> StringQwenRunner:
    """Create a shopper runner for one grid. Enters the Modal Qwen app context."""
    return StringQwenRunner().start(stack)


def shared_runner() -> StringQwenRunner:
    """Process-wide singleton StringQwenRunner."""
    global _shared
    with _shared_lock:
        if _shared is None:
            import atexit
            stack = ExitStack()
            atexit.register(stack.close)
            _shared = StringQwenRunner().start(stack)
    return _shared
