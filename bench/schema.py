"""WhopBench shared contract. Modeled on Shopify's WebMCP comparison
(shopify.engineering/webmcp): the same checkout tasks run through tools (MCP)
and through the website (browser), measuring success, time, tokens and turns.

Agents never pay: a run ends at a checkout link / checkout page for a plan.
stdlib only.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Literal

Channel = Literal["mcp", "browser"]


@dataclass
class Task:
    task_id: str  # e.g. "glowup-fitness/cheapest-program"
    store: str  # the <slug>.whop.site subdomain (browser channel starts at url)
    url: str  # where the browser agent starts
    prompt: str  # what the shopper agent is told
    expected_plan: str  # ground truth: plan id (MCP) or plan name the right checkout belongs to
    expected_price: str = ""  # e.g. "$19/mo", for grading and reports
    accept: list[str] = field(default_factory=list)  # strings that identify the right checkout (plan ids, checkout URL parts)
    shortest_turns: dict[str, int] = field(default_factory=dict)  # per channel, hand-counted minimum
    notes: str = ""  # where the ground truth came from
    # Optional, per channel: the shortest path itself, as [{"tool": name, "args": {subset}}, ...].
    # The grader uses it to find the first step that left the path. Order is not enforced.
    shortest_path: dict[str, list[dict]] = field(default_factory=dict)
    # Store MCP route, https://legibleperi.netlify.app/mcp/<mcp_slug>. It is the whop.com company
    # route, which can differ from the whop.site subdomain (glowup-fitness -> glowup-fitness-319b).
    mcp_slug: str = ""
    # Bilt tasks only (bench/bilt_channel.py): how the member half of the answer is checked.
    bilt: dict = field(default_factory=dict)


@dataclass
class Step:
    n: int  # 1-based step number
    tool: str  # tool name as the agent called it
    args: dict
    result_chars: int = 0
    url: str = ""  # browser: page URL after the step
    snapshot: str = ""  # browser: path to a brain Snapshot JSON of the page the agent acted on (bench -> brain link)
    clicked_text: str = ""  # browser: visible text of the element clicked, if any


@dataclass
class RunResult:
    task_id: str
    channel: Channel
    model: str
    repeat: int
    success: bool
    final_answer: str
    checkout: str  # checkout URL/page reached, "" if none
    turns: int  # tool calls the agent made
    steps: list[Step] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    seconds: float = 0.0
    error: str = ""
    failure: str = ""  # set by bench.grader: wrong_plan / lost / gave_up / tool_error / timeout / not_exposed
    first_wrong_step: int | None = None  # 0-based index into steps (bench -> brain handoff)
    shortest_turns: int = 0  # the task's hand-counted minimum for this channel

    @property
    def friction(self) -> float | None:
        """actual turns / shortest-path turns, success first (docs/plans.md).

        None for a failed run (a fast failure does not count) or when the shortest
        path is unknown. 1.0 is frictionless; above 1.0 is wasted turns."""
        if not self.success or self.shortest_turns <= 0:
            return None
        return self.turns / self.shortest_turns

    def to_dict(self) -> dict:
        d = asdict(self)
        d["friction"] = self.friction
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "RunResult":
        d = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}
        d["steps"] = [Step(**s) if isinstance(s, dict) else s for s in d.get("steps", [])]
        return cls(**d)
