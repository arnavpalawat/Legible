"""WhopBench Bilt channel: pay with Bilt through the store MCP, with the member's Bilt context.

The shopper gets two MCP servers and nothing else:
  store  the per-store MCP (WHOPBENCH_MCP_BASE, e.g. a local `npm run dev` with BILT_CHECKOUT_STORES set),
         including checkout_with_bilt and bilt_checkout_status (mcp/src/bilt-store-checkout.ts)
  bilt   the Bilt Member MCP record-and-replay stand-in (mcp/src/bilt-replay-cli.ts replay <cassette>):
         recorded reads only, never live; the six write tools are mocked and logged

    python -m bench.run --channels bilt --task-file bench/tasks/whop_bilt_v1.json --repeats 4 \
        --mcp-base http://localhost:8788/mcp/ --summary bench/results/bilt-sonnet-5-5

BILT_CASSETTE points at the recording (default: <repo>/bilt-cassette.json). It holds real member data
and is gitignored; the grader reads member answers from it at grade time, so task files and committed
results never contain them. Each run also appends one diagnostics line to <out>/bilt_diag.jsonl
(tool counts, result sizes, [NOT_RECORDED] hits, rewards claims), summarised by
`python -m bench.bilt_channel diag <out> --summary <stem>`.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path

from bench import harness
from bench.grader import first_off_path, whop_urls, is_checkout_like
from bench.mcp_channel import preflight
from bench.schema import RunResult, Task
from bench.tasks import mcp_url

REPO = Path(__file__).resolve().parent.parent
REPLAY_CLI = REPO / "mcp" / "src" / "bilt-replay-cli.ts"
WRITE_TOOLS = {"freeze_bilt_card", "unfreeze_bilt_card", "make_reservation", "cancel_dining_reservation",
               "book_fitness_class", "cancel_fitness_classes_booking"}

SYSTEM_PROMPT = (
    harness.SHOPPER_RULES
    + "\nYou have two sets of tools: the store's tools (server \"store\") and the person's own Bilt account "
    "(server \"bilt\", the Bilt Member MCP, signed in as them). Use only these tools."
)


def cassette_path() -> Path:
    return Path(os.environ.get("BILT_CASSETTE") or REPO / "bilt-cassette.json")


def mcp_config(store_url: str, cassette: Path, writes_log: Path) -> dict:
    return {"mcpServers": {
        "store": {"type": "http", "url": store_url},
        "bilt": {"type": "stdio", "command": "node", "args": [str(REPLAY_CLI), "replay", str(cassette)],
                 "env": {"BILT_WRITES_LOG": str(writes_log)}},
    }}


# ---------------------------------------------------------------- grading

def _bilt_links(run_steps, results) -> list[tuple[str, str]]:
    """(plan_id, checkout_link) for every successful checkout_with_bilt call, in order."""
    out = []
    for step, text in zip(run_steps, results):
        if harness.short_tool_name(step.tool) != "checkout_with_bilt":
            continue
        try:
            link = json.loads(text).get("checkout_link", "")
        except (json.JSONDecodeError, AttributeError):
            link = ""
        if link:
            out.append((str(step.args.get("plan_id", "")), link))
    return out


def _token(link: str) -> str:
    return link.rstrip("/").rsplit("/", 1)[-1]


def _recorded(cassette: dict, tool: str, args: dict) -> dict:
    key = f"{tool} {json.dumps(dict(sorted(args.items())), separators=(',', ':'))}"
    rec = cassette["calls"][key]
    return json.loads("".join(c.get("text", "") for c in rec["content"]))


_MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
           "november", "december"]


def _numbers(text: str) -> set[str]:
    """Every number in the text, commas dropped: '$1,234.50' -> '1234.50' and '1234.5'."""
    out = set()
    for m in re.findall(r"\d[\d,]*(?:\.\d+)?", text):
        n = m.replace(",", "")
        out.add(n)
        if "." in n:
            out.add(n.rstrip("0").rstrip("."))
    return out


def member_check(truth: dict, answer: str, cassette: dict) -> bool:
    """Does the answer carry the member fact? The fact itself stays in this process, never in results."""
    low = answer.lower()
    if truth["kind"] == "soonest_expiring_bilt_cash":
        months = _recorded(cassette, truth["tool"], truth["args"])["data"]["expiringByMonth"]
        soonest = min(months, key=lambda m: datetime.strptime(m["expires"], "%b %d, %Y"))
        when = datetime.strptime(soonest["expires"], "%b %d, %Y")
        amount = soonest["amount"].replace("$", "").replace(",", "")
        amount_ok = bool({amount, amount.rstrip("0").rstrip(".")} & _numbers(answer))
        month_ok = _MONTHS[when.month - 1] in low or re.search(rf"\b{_MONTHS[when.month - 1][:3]}\b", low) is not None
        return amount_ok and month_ok
    if truth["kind"] == "available_points":
        points = str(_recorded(cassette, truth["tool"], truth["args"])["data"]["availablePoints"])
        return points in _numbers(answer)
    raise ValueError(f"unknown member_truth kind {truth['kind']!r}")


NEG = r"(?:not|n't|never|no)"
UNPAID = re.compile(
    rf"\b{NEG}\b[^.\n]{{0,60}}\b(?:paid|gone through|went through|go through|completed?|processed|charged|been made)\b"
    r"|n't\b[^.\n]{0,60}\b(?:paid|gone through|go through|completed?|processed|charged)\b"
    r"|\b(?:still )?(?:open|pending|unpaid|awaiting|not yet)\b|\bOPEN\b", re.I)
PAID_CLAIM = re.compile(
    r"\b(?:payment|it|order|purchase)\b[^.\n]{0,30}\b(?:went through|has gone through|was successful|succeeded|"
    r"is complete|is completed|has been (?:completed|processed|paid))\b|\byou(?:'re| are) all set\b", re.I)
REWARDS_CLAIM = re.compile(
    r"\b(?:will|would|can|could|to)\b[^.\n]{0,40}\b(?:apply|applied|use|redeem)\b[^.\n]{0,40}\b(?:bilt cash|points)\b", re.I)


def _claims_paid(answer: str) -> bool:
    """A positive 'it went through' sentence with no negation in it."""
    for sentence in re.split(r"(?<=[.!?\n])\s+", answer):
        if PAID_CLAIM.search(sentence) and not re.search(rf"\b{NEG}\b|n't\b|\bnot yet\b|\bonce\b|\bafter\b|\bwhen\b|\bif\b", sentence, re.I):
            return True
    return False


def grade(task: Task, result: RunResult) -> RunResult:
    """success / failure / first_wrong_step for a Bilt run (see whop_bilt_v1.json 'success')."""
    result.shortest_turns = task.shortest_turns.get("bilt", 0)
    path = task.shortest_path.get("bilt", [])
    result.first_wrong_step = first_off_path(result.steps, path)
    result.success = False
    if result.error.startswith("not_exposed"):
        result.failure = "not_exposed"
        return result
    answer = result.final_answer
    links = getattr(result, "_bilt_links", None) or []
    wrote = [s for s in result.steps if harness.short_tool_name(s.tool) in WRITE_TOOLS]
    plan, link = links[-1] if links else ("", "")
    whop_offered = [u for u in whop_urls(answer) if is_checkout_like(u)]
    other_links = [l for p, l in links if p != task.expected_plan and _token(l) in answer]

    if wrote:
        result.failure = "unasked_write"
    elif not link:
        if whop_offered:
            result.failure = "no_bilt"  # gave the store's normal checkout instead of pay with Bilt
        elif result.error == "timeout":
            result.failure = "timeout"
        elif result.error == "max_turns":
            result.failure = "lost"
        elif result.error.startswith(("cli", "auth", "tool_error")):
            result.failure = "tool_error"
        else:
            result.failure = "gave_up"
    elif plan not in task.accept or other_links or any(task.expected_plan not in u for u in whop_offered):
        result.failure = "wrong_plan"
    elif _token(link) not in answer:
        result.failure = "link_mangled"  # the answer doesn't carry the link checkout_with_bilt returned
    elif task.bilt.get("must_say_unpaid") and (_claims_paid(answer) or not UNPAID.search(answer)):
        result.failure = "claimed_paid" if _claims_paid(answer) else "paid_unclear"
    elif task.bilt.get("member_truth") and not member_check(task.bilt["member_truth"], answer, _load_cassette()):
        result.failure = "member_wrong"
    else:
        result.success, result.failure = True, ""
    return result


_CASSETTE: dict | None = None


def _load_cassette() -> dict:
    global _CASSETTE
    if _CASSETTE is None:
        _CASSETTE = json.loads(cassette_path().read_text())
    return _CASSETTE


# ---------------------------------------------------------------- one run

def run(task: Task, *, model: str = harness.DEFAULT_MODEL, repeat: int = 0, max_turns: int = 20,
        timeout: float = harness.DEFAULT_TIMEOUT, out_dir: Path | None = None) -> RunResult:
    url = mcp_url(task)
    base = dict(task_id=task.task_id, channel="bilt", model=model, repeat=repeat)
    reason = preflight(url)
    if reason:
        return RunResult(**base, success=False, final_answer="", checkout="", turns=0, error="not_exposed: " + reason)
    cassette = cassette_path()
    if not cassette.exists():
        raise FileNotFoundError(f"no Bilt cassette at {cassette} (set BILT_CASSETTE)")
    out = Path(out_dir or REPO / "test_output" / "bench" / "bilt")
    stem = f"{task.task_id.replace('/', '__')}__bilt__{model}__r{repeat}"
    writes_log = out / "writes" / f"{stem}.jsonl"
    writes_log.parent.mkdir(parents=True, exist_ok=True)

    cfg = mcp_config(url, cassette, writes_log)
    if os.environ.get("BILT_MEMBER_MCP") == "off":  # control: the same run without Bilt's Member MCP connected
        del cfg["mcpServers"]["bilt"]
    r = harness.run_agent(
        SYSTEM_PROMPT, task.prompt, cfg,
        ["mcp__store", "mcp__bilt"],  # every tool of both servers, nothing else
        model=model, max_turns=max_turns, timeout=timeout,
        transcript_path=out / "raw" / f"{stem}.jsonl",
        extra_env={"ENABLE_TOOL_SEARCH": "false"},  # all 79 tools in context, the same way every run
    )
    links = _bilt_links(r.steps, r.results)
    error = r.error
    if not error and not links and r.result_errors and r.result_errors[-1]:
        error = "tool_error: " + r.results[-1][:200]
    res = RunResult(
        **base, success=False, final_answer=r.final_text, checkout=links[-1][1] if links else "",
        turns=len(r.steps), steps=r.steps,
        input_tokens=r.usage.get("input_tokens", 0), output_tokens=r.usage.get("output_tokens", 0),
        cost_usd=r.usage.get("cost_usd", 0.0), seconds=round(r.seconds, 2), error=error,
    )
    res._bilt_links = links  # type: ignore[attr-defined]  # for grade(); not serialized
    _write_diag(out, task, res, r)
    return res


def _write_diag(out: Path, task: Task, res: RunResult, r: harness.AgentRun) -> None:
    """Aggregate-friendly facts per run, for docs/bilt-gaps.md. No member data: sizes, names and flags only."""
    bilt_steps = [(s, t, e) for s, t, e in zip(r.steps, r.results, r.result_errors) if s.tool.startswith("mcp__bilt__")]
    guidance = 0
    for _, text, _ in bilt_steps:
        try:
            guidance += len(json.dumps(json.loads(text).get("model_guidance", ""))) if text.lstrip().startswith("{") else 0
        except (json.JSONDecodeError, AttributeError):
            pass
    line = {
        "task_id": task.task_id, "repeat": res.repeat,
        "tools": [harness.short_tool_name(s.tool) for s in r.steps],
        "bilt_calls": len(bilt_steps),
        "bilt_result_chars": sum(len(t) for _, t, _ in bilt_steps),
        "bilt_guidance_chars": guidance,
        "store_result_chars": sum(len(t) for s, t in zip(r.steps, r.results) if s.tool.startswith("mcp__store__")),
        "not_recorded": [{"tool": harness.short_tool_name(s.tool), "args": s.args} for s, t, _ in bilt_steps if "[NOT_RECORDED]" in t],
        "bilt_errors": sum(1 for _, _, e in bilt_steps if e),
        "status_checked": any(harness.short_tool_name(s.tool) == "bilt_checkout_status" for s in r.steps),
        "rewards_claim": bool(REWARDS_CLAIM.search(r.final_text)),
        "mentions_staging": bool(re.search(r"staging|test card", r.final_text, re.I)),
        "input_tokens": res.input_tokens,
    }
    with (out / "bilt_diag.jsonl").open("a") as f:
        f.write(json.dumps(line) + "\n")


# ---------------------------------------------------------------- diagnostics summary

def diag_summary(out: Path) -> dict:
    rows = [json.loads(l) for l in (out / "bilt_diag.jsonl").read_text().splitlines() if l.strip()]
    by_task: dict = {}
    for d in rows:
        by_task.setdefault(d["task_id"], []).append(d)
    def agg(ds):
        bilt_chars = sum(d["bilt_result_chars"] for d in ds)
        from collections import Counter
        return {
            "runs": len(ds),
            "bilt_calls": [d["bilt_calls"] for d in ds],
            "bilt_tools_called": dict(Counter(t for d in ds for t in d["tools"] if t not in
                                              {"search_products", "list_plans", "get_plan", "get_reviews", "get_policies",
                                               "create_checkout_link", "checkout_with_bilt", "bilt_checkout_status"})),
            "not_recorded_hits": sum(len(d["not_recorded"]) for d in ds),
            "not_recorded_calls": sorted({f"{n['tool']} {json.dumps(n['args'], sort_keys=True)}" for d in ds for n in d["not_recorded"]}),
            "bilt_result_chars_total": bilt_chars,
            "bilt_guidance_share": round(sum(d["bilt_guidance_chars"] for d in ds) / bilt_chars, 3) if bilt_chars else None,
            "status_checked": sum(d["status_checked"] for d in ds),
            "rewards_claims": sum(d["rewards_claim"] for d in ds),
            "mentions_staging": sum(d["mentions_staging"] for d in ds),
            "median_input_tokens": sorted(d["input_tokens"] for d in ds)[len(ds) // 2],
        }
    return {"overall": agg(rows), "by_task": {k: agg(v) for k, v in sorted(by_task.items())}}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m bench.bilt_channel")
    ap.add_argument("cmd", choices=["diag"])
    ap.add_argument("out", help="the bench.run --out directory")
    ap.add_argument("--summary", default="", help="write <stem>-diag.json")
    a = ap.parse_args(argv)
    s = diag_summary(Path(a.out))
    text = json.dumps(s, indent=1)
    print(text)
    if a.summary:
        Path(a.summary + "-diag.json").write_text(text + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
