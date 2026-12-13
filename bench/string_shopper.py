"""String Web Access + Qwen 2.5-32B shopper agent.

Replaces the ``claude -p`` based shopper system with a two-part loop:
  1. **String** fetches and renders web pages as markdown, executes browser
     actions (click, type, scroll) via its ``POST /v1/fetch`` endpoint.
  2. **Qwen 2.5-32B** on Modal H100 reads the page markdown, the task, and
     the action history, then emits a JSON decision: reasoning, actions,
     done flag, and (when done) the final answer with plan name + checkout URL.

The module exposes the same ``make_runner`` / ``shared_runner`` / callable
interface as ``bench.modal_shopper``, so ``bench.browser`` can swap runners
without code changes.

Auth: ``STRING_API_KEY`` from env (never logged or committed).

Usage::

    from bench.string_shopper import make_runner
    from contextlib import ExitStack

    stack = ExitStack()
    runner = make_runner(stack)
    run = runner(system_prompt, task_prompt, mcp_config, allowed_tools)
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
from bench.harness import SHOPPER_RULES, AgentRun
from bench.schema import Step
from loop.qwen_critic import MODEL as QWEN_MODEL
from loop.qwen_critic import app as qwen_app
from loop.qwen_critic import run_qwen

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

STRING_FETCH_URL = "https://request.usestring.ai/v1/fetch"
DEFAULT_MAX_PARALLEL = 8
_MAX_PARALLEL = int(os.environ.get("STRING_SHOPPER_PARALLEL", str(DEFAULT_MAX_PARALLEL)))
_SLOTS = threading.BoundedSemaphore(max(1, _MAX_PARALLEL))

MAX_PAGE_CHARS = 12_000  # truncate page markdown sent to Qwen

# The system prompt sent to Qwen on every turn.  It includes SHOPPER_RULES
# and the JSON schema Qwen must respond with.
QWEN_SYSTEM_PROMPT = f"""{SHOPPER_RULES}

You are controlling a web browser through a JSON action interface.
On each turn you receive the current page as markdown and the action history.
You MUST respond with a single JSON object (no extra text, no markdown fences):

{{
  "reasoning": "one sentence explaining your plan for this turn",
  "actions": [
    {{"type": "click", "selector": "CSS selector or link text"}},
    {{"type": "type", "selector": "CSS selector", "text": "value to type"}},
    {{"type": "scroll", "direction": "down"}},
    {{"type": "navigate", "url": "https://..."}},
    {{"type": "wait", "seconds": 2}}
  ],
  "done": false,
  "final_answer": null
}}

When you have found the correct plan and its checkout link, set "done": true and
"final_answer" to a string in this exact format:
  PLAN: <plan name>
  CHECKOUT: <full checkout URL>

Rules for actions:
- Use at most 3 actions per turn.
- Prefer clicking links/buttons whose visible text matches the task.
- If the page has not changed after an action, try a different approach.
- Never enter payment details. Stop at the checkout link.
"""


# ---------------------------------------------------------------------------
# String Web Access helpers
# ---------------------------------------------------------------------------


def string_fetch(
    url: str,
    actions: list[dict] | None = None,
    format: str = "markdown",
) -> str:
    """Fetch a URL via String Web Access, optionally executing browser actions.

    Args:
        url: The URL to fetch.
        actions: Optional list of browser action dicts (click, type, scroll, etc.).
        format: Response format -- ``"markdown"`` (default) or ``"html"``.

    Returns:
        The page content as a string in the requested format.

    Raises:
        requests.HTTPError: On non-2xx responses from String.
        RuntimeError: If STRING_API_KEY is not set.
    """
    api_key = os.environ.get("STRING_API_KEY")
    if not api_key:
        raise RuntimeError("STRING_API_KEY environment variable is not set")

    payload: dict[str, Any] = {"url": url, "format": format}
    if actions:
        payload["actions"] = actions

    resp = requests.post(
        STRING_FETCH_URL,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=60,
    )
    resp.raise_for_status()
    return resp.text


# ---------------------------------------------------------------------------
# Qwen response parsing
# ---------------------------------------------------------------------------


def _parse_qwen_response(text: str) -> dict:
    """Extract the JSON decision from Qwen output.

    Tolerates markdown code fences and leading/trailing prose.  Returns a dict
    with exactly: ``reasoning``, ``actions``, ``done``, ``final_answer``.

    Raises ``json.JSONDecodeError`` if no valid JSON can be found.
    """
    cleaned = text.strip()
    # Strip markdown fences: ```json ... ``` or ``` ... ```
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    cleaned = cleaned.strip()

    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        # Fallback: find the first top-level { ... } in the text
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


# ---------------------------------------------------------------------------
# URL extraction
# ---------------------------------------------------------------------------


def _extract_store_url(task_prompt: str, mcp_config: dict | str | None = None) -> str:
    """Extract the whop.site URL from the task prompt or MCP config.

    Looks for URLs matching ``*.whop.site`` in the task text first, then in
    the MCP config's server URLs.  Returns the first match, or falls back to
    constructing ``https://<store>.whop.site`` if a bare store slug is found.

    Raises ``ValueError`` if no URL can be determined.
    """
    # 1. Try to find a full URL in the task prompt
    url_match = re.search(r"https?://[\w.-]+\.whop\.site[^\s]*", task_prompt)
    if url_match:
        return url_match.group(0).rstrip(".,;:!?)")

    # 2. Try the MCP config
    if mcp_config:
        cfg = mcp_config if isinstance(mcp_config, dict) else json.loads(mcp_config)
        servers = cfg.get("mcpServers", {})
        for _name, server in servers.items():
            server_url = server.get("url", "")
            if ".whop.site" in server_url:
                return server_url

    # 3. Try to find a bare store slug like "designforge-pro.whop.site"
    slug_match = re.search(r"([\w-]+)\.whop\.site", task_prompt)
    if slug_match:
        return f"https://{slug_match.group(1)}.whop.site"

    # 4. Try to find any URL in the task
    any_url = re.search(r"https?://[^\s]+", task_prompt)
    if any_url:
        return any_url.group(0).rstrip(".,;:!?)")

    raise ValueError(f"Cannot extract store URL from task prompt: {task_prompt[:200]!r}")


# ---------------------------------------------------------------------------
# StringQwenRunner
# ---------------------------------------------------------------------------


class StringQwenRunner:
    """A ``bench.harness.run_agent``-compatible runner that uses String Web
    Access for browsing and Qwen 2.5-32B on Modal for decision-making.

    Start once per grid with ``start(stack)`` (enters the Modal Qwen app
    context), then call from any number of threads.
    """

    def __init__(self) -> None:
        self._started = False
        self._lock = threading.Lock()

    def start(self, stack: ExitStack) -> "StringQwenRunner":
        """Enter the Modal Qwen app context.  Safe to call multiple times
        (only the first call does anything)."""
        with self._lock:
            if not self._started:
                stack.enter_context(qwen_app.run())
                self._started = True
        return self

    def __call__(
        self,
        system_prompt: str = "",
        task_prompt: str = "",
        mcp_config: dict | str = "",
        allowed_tools: list[str] | tuple = (),
        model: str = QWEN_MODEL,
        max_turns: int = 20,
        timeout: float = 300.0,
        transcript_path: Path | str | None = None,
        claude_bin: str | None = None,
        extra_env: dict | None = None,
        *,
        prompt: str | None = None,
        cwd: str | Path | None = None,
        transcript: Path | str | None = None,
        **kwargs: Any,
    ) -> AgentRun:
        """Run one shopping episode: String fetches pages, Qwen decides actions.

        Parameters mirror ``harness.run_agent`` for drop-in compatibility.
        ``mcp_config``, ``allowed_tools``, ``claude_bin``, ``extra_env``, and ``cwd``
        are accepted but ignored (String replaces MCP; Qwen replaces Claude CLI).
        """
        if not self._started:
            raise RuntimeError("StringQwenRunner.start(stack) first")

        task_prompt = prompt if prompt is not None else task_prompt
        transcript_path = transcript_path or transcript

        try:
            url = _extract_store_url(task_prompt, mcp_config or None)
        except ValueError as e:
            return AgentRun(error=f"cli: {e}")

        t0 = time.monotonic()
        transcript_lines: list[str] = []

        try:
            with _SLOTS:
                run = self._run_agent_loop(
                    url=url,
                    system_prompt=system_prompt or QWEN_SYSTEM_PROMPT,
                    task_prompt=task_prompt,
                    max_turns=max_turns,
                    timeout=timeout,
                    transcript_lines=transcript_lines,
                )
        except Exception as e:  # noqa: BLE001
            run = AgentRun(error=f"cli: {type(e).__name__}: {e}")

        run.seconds = time.monotonic() - t0

        if transcript_path:
            p = Path(transcript_path)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("\n".join(transcript_lines))

        return run

    def _run_agent_loop(
        self,
        url: str,
        system_prompt: str,
        task_prompt: str,
        max_turns: int,
        timeout: float,
        transcript_lines: list[str],
    ) -> AgentRun:
        """The core fetch-decide-act loop.

        1. Fetch the page via String.
        2. Build a prompt with the page markdown, task, and history.
        3. Call ``run_qwen.remote()`` on Modal.
        4. Parse the response, extract actions.
        5. If actions, execute them via ``string_fetch(url, actions=...)``.
        6. Loop until ``done`` or ``max_turns``.
        7. Build and return an ``AgentRun``.
        """
        steps: list[Step] = []
        results: list[str] = []
        result_errors: list[bool] = []
        history: list[dict] = []
        final_text = ""
        error = ""
        t_start = time.monotonic()
        current_url = url

        for turn in range(1, max_turns + 1):
            elapsed = time.monotonic() - t_start
            if elapsed >= timeout:
                error = "timeout"
                break

            # --- 1. Fetch page ---
            try:
                page_md = string_fetch(current_url)
            except Exception as e:  # noqa: BLE001
                log.warning("String fetch failed on turn %d: %s", turn, e)
                error = f"cli: string_fetch failed: {type(e).__name__}: {e}"
                break

            transcript_lines.append(f"=== TURN {turn} ===")
            transcript_lines.append(f"URL: {current_url}")
            transcript_lines.append(f"PAGE (first 2000 chars):\n{page_md[:2000]}\n")

            # --- 2. Build Qwen prompt ---
            history_section = self._build_history_section(history)
            user_prompt = (
                f"TASK: {task_prompt}\n\n"
                f"{history_section}\n\n"
                f"CURRENT PAGE:\n{page_md[:MAX_PAGE_CHARS]}\n"
            )

            # --- 3. Call Qwen ---
            remaining = timeout - (time.monotonic() - t_start)
            if remaining <= 0:
                error = "timeout"
                break

            try:
                raw_response = run_qwen.remote(system_prompt, user_prompt)
            except Exception as e:  # noqa: BLE001
                log.warning("Qwen inference failed on turn %d: %s", turn, e)
                error = f"cli: qwen failed: {type(e).__name__}: {e}"
                break

            transcript_lines.append(f"QWEN RESPONSE:\n{raw_response}\n")

            # --- 4. Parse response ---
            try:
                decision = _parse_qwen_response(raw_response)
            except (json.JSONDecodeError, ValueError) as e:
                log.warning("Failed to parse Qwen response on turn %d: %s", turn, e)
                # Record the failed parse as a step and continue
                step = Step(
                    n=len(steps) + 1,
                    tool="qwen_decide",
                    args={"turn": turn, "parse_error": str(e)},
                    result_chars=len(raw_response),
                )
                steps.append(step)
                results.append(raw_response)
                result_errors.append(True)
                history.append({"reasoning": f"PARSE ERROR: {e}", "actions": []})
                continue

            reasoning = decision["reasoning"]
            actions = decision["actions"]
            done = decision["done"]
            final_answer = decision["final_answer"]

            # Record the decision as a step
            step = Step(
                n=len(steps) + 1,
                tool="qwen_decide",
                args={"reasoning": reasoning, "actions": actions, "done": done},
                url=current_url,
            )

            # --- 5. Check if done ---
            if done:
                step.result_chars = len(str(final_answer or ""))
                steps.append(step)
                results.append(str(final_answer or ""))
                result_errors.append(False)
                final_text = str(final_answer or "")
                transcript_lines.append(f"DONE: {final_text}\n")
                break

            # --- 6. Execute actions via String ---
            if actions:
                try:
                    action_result = string_fetch(current_url, actions=actions)
                    step.result_chars = len(action_result)
                    steps.append(step)
                    results.append(action_result[:500])
                    result_errors.append(False)

                    # Check if any navigate action changes the URL
                    for act in actions:
                        if act.get("type") == "navigate" and act.get("url"):
                            current_url = act["url"]

                    transcript_lines.append(
                        f"ACTION RESULT (first 500 chars):\n{action_result[:500]}\n"
                    )
                except Exception as e:  # noqa: BLE001
                    log.warning("String action failed on turn %d: %s", turn, e)
                    step.result_chars = 0
                    steps.append(step)
                    results.append(f"ACTION ERROR: {e}")
                    result_errors.append(True)
                    transcript_lines.append(f"ACTION ERROR: {e}\n")
            else:
                # No actions and not done -- record the reasoning-only step
                steps.append(step)
                results.append("")
                result_errors.append(False)

            history.append({"reasoning": reasoning, "actions": actions})

        else:
            # Exhausted max_turns without breaking
            if not error:
                error = "max_turns"

        # --- 7. Build AgentRun ---
        run = AgentRun(
            steps=steps,
            final_text=final_text,
            usage={
                "input_tokens": 0,  # Qwen usage not tracked per-token here
                "output_tokens": 0,
                "cost_usd": 0.0,
                "num_turns": len(steps),
            },
            seconds=0.0,  # filled by caller
            error=error,
            results=results,
            result_errors=result_errors,
            stop_reason="success" if not error else error,
        )
        return run

    @staticmethod
    def _build_history_section(history: list[dict]) -> str:
        """Format previous turns for the Qwen prompt."""
        if not history:
            return "PREVIOUS ACTIONS: (none -- this is the first turn)"
        lines = ["PREVIOUS ACTIONS:"]
        for i, turn in enumerate(history, 1):
            actions_str = json.dumps(turn.get("actions", []), indent=None)
            lines.append(f"  Turn {i}: {actions_str}")
            if turn.get("reasoning"):
                lines.append(f"    Reasoning: {turn['reasoning']}")
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# Runner factory (same interface as modal_shopper)
# ---------------------------------------------------------------------------

_shared: StringQwenRunner | None = None
_shared_lock = threading.Lock()


def make_runner(stack: ExitStack) -> StringQwenRunner:
    """Create a ``StringQwenRunner``, start it, and return it.

    The ``stack`` manages the Modal Qwen app lifetime.  Callers that share a
    process should use ``shared_runner()`` instead.
    """
    return StringQwenRunner().start(stack)


def shared_runner() -> StringQwenRunner:
    """Process-wide singleton ``StringQwenRunner``.

    The Modal Qwen app is entered once and stopped at process exit via
    ``atexit``.
    """
    global _shared
    with _shared_lock:
        if _shared is None:
            import atexit  # noqa: PLC0415

            stack = ExitStack()
            atexit.register(stack.close)
            _shared = StringQwenRunner().start(stack)
    return _shared
