"""WhopBench MCP channel: the shopper agent sees only the store MCP's tools.

Store MCP: https://legibleperi.netlify.app/mcp/<task.mcp_slug> (HTTP transport).
Tools: search_products, list_plans, get_plan, get_reviews, get_policies,
create_checkout_link. create_checkout_link only returns a link; it never charges.

A store whose MCP returns no products (or an error) is recorded as a failed run
with failure "not_exposed" and no model call, never silently skipped.
"""

from __future__ import annotations

import json
import ssl
import urllib.request
from functools import lru_cache
from pathlib import Path

try:
    import certifi
    _SSL_CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    _SSL_CTX = ssl.create_default_context()

from bench import harness
from bench.grader import is_checkout_like, whop_urls
from bench.schema import RunResult, Task
from bench.tasks import mcp_url

SERVER = "store"
TOOLS = ["search_products", "list_plans", "get_plan", "get_reviews", "get_policies", "create_checkout_link"]

SYSTEM_PROMPT = (
    harness.SHOPPER_RULES
    + "\nYou reach the store only through its tools (search_products, list_plans, get_plan, get_reviews, "
    "get_policies, create_checkout_link). Get the link with create_checkout_link."
)


def _rpc(url: str, method: str, params: dict, timeout: float = 30) -> dict:
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    req = urllib.request.Request(
        url, data=body,
        headers={"content-type": "application/json", "accept": "application/json, text/event-stream"},
    )
    with urllib.request.urlopen(req, timeout=timeout, context=_SSL_CTX) as r:
        raw = r.read().decode()
    if raw.lstrip().startswith("event:") or "\ndata:" in raw:  # SSE framing
        raw = next(l[5:].strip() for l in raw.splitlines() if l.startswith("data:"))
    return json.loads(raw)


@lru_cache(maxsize=None)
def preflight(url: str) -> str:
    """'' if the store MCP lists at least one product, else the reason it is not exposed."""
    try:
        res = _rpc(url, "tools/call", {"name": "search_products", "arguments": {}}).get("result", {})
    except Exception as e:  # network, HTTP 4xx/5xx, bad JSON
        return f"store not exposed via MCP: {type(e).__name__}: {e}"[:300]
    text = "".join(c.get("text", "") for c in res.get("content", []))
    if res.get("isError"):
        return f"store not exposed via MCP: {text}"[:300]
    try:
        n = len(json.loads(text).get("products", []))
    except (json.JSONDecodeError, AttributeError):
        return f"store not exposed via MCP: unreadable search_products result: {text}"[:300]
    return "" if n else "store not exposed via MCP: search_products returned 0 products"


def checkout_from_run(run: harness.AgentRun) -> str:
    """The checkout the run ended with: the link the final answer gives, else the last one created."""
    in_answer = [u for u in whop_urls(run.final_text) if is_checkout_like(u)]
    if in_answer:
        return in_answer[-1]
    for step, text in zip(reversed(run.steps), reversed(run.results)):
        if harness.short_tool_name(step.tool) == "create_checkout_link":
            try:
                url = json.loads(text).get("checkout_url", "")
            except (json.JSONDecodeError, AttributeError):
                url = next(iter(whop_urls(text)), "")
            if url:
                return url
    return ""


def run(
    task: Task,
    *,
    model: str = harness.DEFAULT_MODEL,
    repeat: int = 0,
    max_turns: int = 20,
    timeout: float = harness.DEFAULT_TIMEOUT,
    out_dir: Path | None = None,
    store_url: str | None = None,
) -> RunResult:
    """One MCP-channel episode. Raw result only: bench.grader.grade decides success."""
    url = store_url or mcp_url(task)
    base = dict(task_id=task.task_id, channel="mcp", model=model, repeat=repeat)
    reason = preflight(url)
    if reason:
        return RunResult(**base, success=False, final_answer="", checkout="", turns=0, error="not_exposed: " + reason)

    transcript = None
    if out_dir:
        transcript = Path(out_dir) / "raw" / f"{task.task_id.replace('/', '__')}__mcp__{model}__r{repeat}.jsonl"
    r = harness.run_agent(  # raises harness.AuthError if the CLI is logged out
        SYSTEM_PROMPT, task.prompt,
        harness.mcp_server_config(SERVER, url),
        harness.mcp_tool_names(SERVER, TOOLS),
        model=model, max_turns=max_turns, timeout=timeout, transcript_path=transcript,
    )
    checkout = checkout_from_run(r)
    error = r.error
    if not error and not checkout and r.result_errors and r.result_errors[-1]:
        error = "tool_error: " + r.results[-1][:200]
    return RunResult(
        **base,
        success=False,
        final_answer=r.final_text,
        checkout=checkout,
        turns=len(r.steps),
        steps=r.steps,
        input_tokens=r.usage.get("input_tokens", 0),
        output_tokens=r.usage.get("output_tokens", 0),
        cost_usd=r.usage.get("cost_usd", 0.0),
        seconds=round(r.seconds, 2),
        error=error,
    )
