"""Grade one WhopBench run against its pre-registered task.

Success first (docs/plans.md §3): a run succeeds iff it ENDS with a checkout
link/page for the expected plan, i.e. the run's checkout (or the link in its
final answer) contains one of task.accept, and the final answer does not also
offer a different plan's checkout. Channels only fill raw fields (steps,
checkout, final_answer, error, usage); this module sets success, failure,
first_wrong_step and shortest_turns, the same way for both channels.

Failure classes:
  not_exposed  the store's MCP has no products (or errors) for this store; no agent ran
  wrong_plan   ended at a checkout for a different plan (or offered several)
  timeout      wall-clock timeout
  lost         hit the turn cap without a checkout
  tool_error   the CLI failed, or the last tool call errored and the run ended without a checkout
  gave_up      ended normally without a checkout

first_wrong_step (0-based index into steps):
  wrong_plan   the step that selected the wrong plan (checkout call / page), else the first off-path step
  otherwise    the first step that left task.shortest_path[channel] (None if all on path or no path)
"""

from __future__ import annotations

import json
import re

from bench.harness import short_tool_name
from bench.schema import RunResult, Step, Task

WHOP_URL = re.compile(r"https?://(?:www\.)?whop\.com/[^\s)\]>\"'`,*]+")
PLAN_ID = re.compile(r"plan_[A-Za-z0-9]+")


def whop_urls(text: str) -> list[str]:
    return [u.rstrip(".;:") for u in WHOP_URL.findall(text or "")]


def is_checkout_like(url: str) -> bool:
    """A URL that commits to a plan: whop checkout or a plan id in it."""
    return "/checkout/" in url or bool(PLAN_ID.search(url))


def matches(task: Task, text: str) -> bool:
    return bool(text) and any(a and a in text for a in task.accept)


def _on_path(step: Step, entry: dict) -> bool:
    if short_tool_name(step.tool) != entry.get("tool"):
        return False
    return all(str(step.args.get(k)) == str(v) for k, v in (entry.get("args") or {}).items())


def first_off_path(steps: list[Step], path: list[dict]) -> int | None:
    """First step not matching any unused entry of the shortest path (order-free)."""
    if not path:
        return None
    remaining = list(path)
    for i, step in enumerate(steps):
        hit = next((j for j, e in enumerate(remaining) if _on_path(step, e)), None)
        if hit is None:
            return i
        remaining.pop(hit)
    return None


def wrong_selection_step(task: Task, steps: list[Step]) -> int | None:
    """The step that committed to a plan other than the expected one."""
    for i, step in enumerate(steps):
        if short_tool_name(step.tool) == "create_checkout_link":
            if not matches(task, json.dumps(step.args)):
                return i
        elif step.url and "whop.com" in step.url and step.url.rstrip("/") != task.url.rstrip("/"):
            if not matches(task, step.url) and (is_checkout_like(step.url) or step.url.count("/") >= 4):
                return i
    return None


def grade(task: Task, result: RunResult) -> RunResult:
    """Fill success / failure / first_wrong_step / shortest_turns in place and return the result."""
    result.shortest_turns = task.shortest_turns.get(result.channel, 0)
    path = task.shortest_path.get(result.channel, [])

    if result.error.startswith("not_exposed"):
        result.success, result.failure, result.first_wrong_step = False, "not_exposed", None
        return result

    offered = [u for u in whop_urls(result.final_answer) if is_checkout_like(u)]
    primary = result.checkout or (offered[-1] if offered else "")
    hedged = any(not matches(task, u) for u in offered)

    if primary and matches(task, primary) and not hedged:
        result.success, result.failure = True, ""
        result.first_wrong_step = first_off_path(result.steps, path)
        return result

    result.success = False
    if primary or hedged:
        result.failure = "wrong_plan"
        sel = wrong_selection_step(task, result.steps)
        result.first_wrong_step = sel if sel is not None else first_off_path(result.steps, path)
        return result

    err = result.error
    if err == "timeout":
        result.failure = "timeout"
    elif err == "max_turns":
        result.failure = "lost"
    elif err.startswith(("cli", "auth", "tool_error")):
        result.failure = "tool_error"
    else:
        result.failure = "gave_up"
    result.first_wrong_step = first_off_path(result.steps, path)
    return result
