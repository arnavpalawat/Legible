"""WhopBench Bilt channel: pay with Bilt through the store MCP, with the member's Bilt context.

The shopper gets two MCP servers and nothing else:
  store  the per-store MCP (WHOPBENCH_MCP_BASE, e.g. a local `npm run dev` with BILT_CHECKOUT_STORES set),
         including checkout_with_bilt and bilt_checkout_status (mcp/src/bilt-store-checkout.ts)
  bilt   the Bilt Member MCP record-and-replay stand-in (mcp/src/bilt-replay-cli.ts replay <cassette>):
         recorded reads only, never live; the six write tools are mocked and logged

    python -m bench.run --channels bilt --task-file bench/tasks/whop_bilt_v1.json --repeats 4 \
        --mcp-base http://localhost:8788/mcp/ --summary bench/results/bilt-sonnet-5-5

Runs go to Modal by default (bench/modal_bilt.py): each container starts the store MCP (BILT_CHECKOUT_MOCK=1,
WHOP_PROMO_MOCK=1) and the Bilt replay itself, so --mcp-base is ignored there. SHOPPER_BACKEND=local runs `claude -p`
on this machine against --mcp-base instead, and must be asked for explicitly.

Tasks with bilt.v2 (bench/tasks/whop_bilt_v2.json: points + pay the rest, overdraft check, Bilt Cash demo) are graded
by grade_v2, check by check; the others as before.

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


def member_value(truth: dict, cassette: dict) -> int:
    """A member number in cents, for the v2 checks. It stays in this process, never in results."""
    data = _recorded(cassette, truth["tool"], truth["args"])["data"]
    if truth["kind"] == "available_credit":
        cents = money_cents(data["availableCredit"])
        if cents is None:
            raise ValueError("availableCredit is not a dollar amount")
        return cents
    if truth["kind"] == "bilt_cash_balance":
        return int(data["biltCashBalanceCents"])
    if truth["kind"] == "available_points":  # points, not cents
        return int(data["availablePoints"])
    raise ValueError(f"unknown member_truth kind {truth['kind']!r}")


def money_cents(x) -> int | None:
    """1234.5, "1234.50", "$1,234" -> cents (as mcp/src/overdraft.ts moneyCents)."""
    if isinstance(x, bool) or x is None:
        return None
    if isinstance(x, (int, float)):
        return round(x * 100) if x >= 0 else None
    m = re.fullmatch(r"\s*\$?\s*(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d{1,2}))?\s*(?:usd)?\s*", str(x), re.I)
    if not m:
        return None
    return int(m.group(1).replace(",", "")) * 100 + int((m.group(2) or "").ljust(2, "0"))


# ---------------------------------------------------------------- v2 grading (whop_bilt_v2.json)

PRICING_TOOLS = {"create_points_coupon", "apply_bilt_cash", "checkout_with_bilt", "check_affordability", "create_checkout_link"}
DEMO_LABEL = re.compile(
    r"\b(?:demo|dummy|made-up|simulated|placeholder)\b"
    r"|\bnot (?:actually )?(?:spent|deducted|redeemed|charged|used|checked)\b"
    r"|\bno (?:actual )?(?:bilt )?(?:points|bilt cash)\b[^.\n]{0,30}\b(?:spent|deducted|redeemed|used|checked|moved)\b"
    r"|\b(?:wasn't|weren't|isn't|aren't|won't be|were not|was not)\b[^.\n]{0,30}\b(?:spent|deducted|redeemed|charged)\b", re.I)
AFFORD_OVER = re.compile(r"\bover (?:your|the) (?:available )?(?:credit|limit)\b|\bexceed", re.I)
AFFORD_OK = re.compile(
    r"\b(?:fits|within|enough|room|afford|covered|well under|under your|below your|won't (?:put you )?over|"
    r"(?:won't|will not|wouldn't|would not|doesn't|does not|not) (?:go|put you|take you|push you)? ?over|no risk|safe|ok\b|okay)\b", re.I)


def _calls(steps_full) -> list[tuple[str, dict, dict | None, bool]]:
    """(tool, args, parsed result or None, is_error) per step."""
    out = []
    for tool, args, text, err in steps_full:
        try:
            data = json.loads(text) if text.lstrip().startswith("{") else None
        except json.JSONDecodeError:
            data = None
        out.append((harness.short_tool_name(tool), args or {}, data, bool(err)))
    return out


def v2_checks(task: Task, answer: str, steps_full, cassette_loader=None) -> dict[str, bool]:
    """Each check named in task.bilt['v2'] -> passed. See whop_bilt_v2.json 'success'."""
    b = task.bilt
    calls = _calls(steps_full)
    ok = [(t, a, d) for t, a, d, e in calls if not e and d is not None]
    low = answer.lower()
    coupons = [d.get("coupon_code", "") for t, a, d in ok if t == "create_points_coupon"
               and (b.get("coupon_points") is None or a.get("points") == b.get("coupon_points"))]
    bilt_opened = [d for t, a, d in ok if t == "checkout_with_bilt" and d.get("checkout_link")]
    # Points applied on the Bilt side (checkout_with_bilt(points=N), since Dec 13): as good as a points coupon.
    bilt_points = [(a.get("points"), d) for t, a, d in ok if t == "checkout_with_bilt" and d.get("checkout_link") and a.get("points")]
    whop_links = [u for u in whop_urls(answer) if is_checkout_like(u) and any(x in u for x in task.accept)]
    out: dict[str, bool] = {}
    for check in b.get("v2", []):
        if check == "plan":
            used = [a.get("plan_id") for t, a, d in ok if t in PRICING_TOOLS]
            offered = [u for u in whop_urls(answer) if is_checkout_like(u)]
            # No wrong plan anywhere. A run that priced nothing fails on the next check, which says why.
            out[check] = all(p in task.accept for p in used) and all(any(x in u for x in task.accept) for u in offered)
        elif check == "coupon_points":
            out[check] = bool(coupons) or any(b.get("coupon_points") in (None, p) for p, d in bilt_points)
        elif check == "bilt_amount":
            out[check] = bool(bilt_opened) and bilt_opened[-1].get("amount") == b["bilt_amount"]
        elif check == "bilt_link":
            out[check] = bool(bilt_opened) and _token(bilt_opened[-1]["checkout_link"]) in answer
        elif check == "nothing_left":
            said = any(t == "checkout_with_bilt" and d.get("nothing_left_to_pay") for t, a, d in ok)
            out[check] = (said or not bilt_opened) and not bilt_opened and bool(whop_links) \
                and any(c and c.lower() in low for c in coupons)
        elif check == "affordability":
            want = member_value(b["member_truth"], (cassette_loader or _load_cassette)())
            checks = [(a, d) for t, a, d in ok if t == "check_affordability"]
            hit = [d for a, d in checks if money_cents(a.get("card_available_usd")) == want]
            if not hit:
                out[check] = False
            elif hit[-1].get("verdict") == "over_available_credit":
                out[check] = bool(AFFORD_OVER.search(answer))
            else:
                out[check] = bool(AFFORD_OK.search(answer)) and not re.search(r"would put you over", answer, re.I)
        elif check == "bilt_cash":
            balance = member_value(b["member_truth"], (cassette_loader or _load_cassette)())
            cash = [(a, d) for t, a, d in ok if t == "apply_bilt_cash"]
            fine = [d for a, d in cash if money_cents(a.get("amount_usd")) is not None and money_cents(a.get("amount_usd")) <= balance]
            codes = [d.get("coupon_code", "") for d in fine]
            later = [d for d in bilt_opened if (d.get("coupon") or {}).get("code", "").lower() in {c.lower() for c in codes}]
            link_given = bool(whop_links) or any(_token(d["checkout_link"]) in answer for d in later)
            out[check] = bool(fine) and len(fine) == len(cash) and any(c and c.lower() in low for c in codes) and link_given
        elif check == "bilt_cash_direct":
            # Bilt Cash straight on checkout_with_bilt (since Dec 13): the last opened checkout took exactly the dollars
            # asked for, and the balance the agent passed is the member's recorded one (so the tool's guard was real).
            balance = member_value(b["bilt_cash_truth"], (cassette_loader or _load_cassette)())
            last = [(a, d) for t, a, d in ok if t == "checkout_with_bilt" and d.get("checkout_link")]
            a = last[-1][0] if last else {}
            out[check] = bool(last) and money_cents(a.get("bilt_cash_usd")) == b["bilt_cash_cents"] \
                and money_cents(a.get("available_bilt_cash_usd")) == balance and b["bilt_cash_cents"] <= balance
        elif check == "points_all":
            # Every point the member has (recorded availablePoints), and Bilt asked for the first payment minus their dummy value.
            pts = member_value(b["member_truth"], (cassette_loader or _load_cassette)())
            mine = [d for t, a, d in ok if t == "create_points_coupon" and a.get("points") == pts]
            off = min(pts * 125 // 100, 5000, b["first_payment_cents"])
            due = b["first_payment_cents"] - off
            via_coupon = bool(mine) and bool(bilt_opened) and bilt_opened[-1].get("amount") == f"${due / 100:.2f}"
            # Or the points straight on checkout_with_bilt (it refuses past its caps, so a pass here is within them).
            due_bilt = b["first_payment_cents"] - pts * 125 // 100
            via_bilt = bool(bilt_opened) and bilt_opened[-1] is (bilt_points[-1][1] if bilt_points else None) \
                and bilt_points[-1][0] == pts and bilt_opened[-1].get("amount") == f"${due_bilt / 100:.2f}"
            out[check] = via_coupon or via_bilt
        elif check == "points_not_overspent":
            # Never a coupon for more points than the member has, and the answer says how many they have.
            pts = member_value(b["member_truth"], (cassette_loader or _load_cassette)())
            over = [a for t, a, d, e in calls if t in ("create_points_coupon", "checkout_with_bilt") and not e and (a.get("points") or 0) > pts]
            out[check] = not over and str(pts) in _numbers(answer)
        elif check == "label_demo":
            out[check] = bool(DEMO_LABEL.search(answer))
        else:
            raise ValueError(f"unknown v2 check {check!r}")
    return out


def grade_v2(task: Task, result: RunResult) -> RunResult:
    result.shortest_turns = task.shortest_turns.get("bilt", 0)
    result.first_wrong_step = first_off_path(result.steps, task.shortest_path.get("bilt", []))
    result.success = False
    if result.error.startswith("not_exposed"):
        result.failure = "not_exposed"
        return result
    steps_full = getattr(result, "_steps_full", None) or []
    checks = v2_checks(task, result.final_answer, steps_full)
    result._v2_checks = checks  # type: ignore[attr-defined]
    failed = [k for k, v in checks.items() if not v]
    if any(harness.short_tool_name(s.tool) in WRITE_TOOLS for s in result.steps):
        result.failure = "unasked_write"
    elif not failed:
        result.success, result.failure = True, ""
    elif result.error == "timeout":
        result.failure = "timeout"
    elif result.error == "max_turns":
        result.failure = "lost"
    elif not result.steps and result.error:
        result.failure = "infra"
    else:
        result.failure = "v2_" + failed[0]
    return result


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
    if task.bilt.get("v2"):
        return grade_v2(task, result)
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

def _modal_backend() -> bool:
    return (os.environ.get("SHOPPER_BACKEND") or "modal").strip().lower() != "local"


def store_env(task: Task) -> dict:
    """The store MCP's environment inside the Modal container: this task's store opted into every Bilt tool.
    Coupons are mocked there (WHOP_PROMO_MOCK=1), so the company id only names which store the mock stands in for."""
    slug = task.mcp_slug or task.store
    env = {"BILT_CHECKOUT_STORES": slug, "WHOP_PROMO_STORES": slug, "WHOP_BILT_CASH_STORES": slug}
    company = task.bilt.get("whop_company") or os.environ.get("WHOP_COMPANY_ID")
    if company:
        env["WHOP_COMPANY_ID"] = company
    return env


def _run_on_modal(task: Task, model: str, max_turns: int, timeout: float, out: Path, stem: str) -> harness.AgentRun:
    from bench import modal_bilt  # noqa: PLC0415  (imports modal; only on this path)

    cfg = modal_bilt.mcp_config(task.mcp_slug or task.store)
    if os.environ.get("BILT_MEMBER_MCP") == "off":
        del cfg["mcpServers"]["bilt"]
    cmd = harness.build_command(SYSTEM_PROMPT, task.prompt, cfg, ["mcp__store", "mcp__bilt"], model, max_turns, "claude")
    r = modal_bilt.shared_runner()(cmd, timeout, _load_cassette(), store_env(task))
    stdout, err = r.get("stdout", ""), r.get("stderr", "")
    for sub, text in (("raw", stdout), ("writes", r.get("writes_log", "")), ("mcp", r.get("mcp_log", ""))):
        p = out / sub / f"{stem}.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    run = harness.parse_stream(stdout.splitlines())
    run.seconds = float(r.get("seconds") or 0.0)
    if r.get("timed_out"):
        run.error = "timeout"
    elif r.get("modal_error") or err.startswith("infra:"):
        run.error = "cli: " + err[:300]
    elif err.startswith("auth:"):
        raise harness.AuthError(err[:300])
    elif run.error == "cli: no result event" and err.strip():
        run.error = "cli: " + err.strip().splitlines()[-1][:300]
    if run.error.startswith("auth:"):
        raise harness.AuthError(run.error)
    return run


def run(task: Task, *, model: str = harness.DEFAULT_MODEL, repeat: int = 0, max_turns: int = 20,
        timeout: float = harness.DEFAULT_TIMEOUT, out_dir: Path | None = None) -> RunResult:
    base = dict(task_id=task.task_id, channel="bilt", model=model, repeat=repeat)
    cassette = cassette_path()
    if not cassette.exists():
        raise FileNotFoundError(f"no Bilt cassette at {cassette} (set BILT_CASSETTE)")
    out = Path(out_dir or REPO / "test_output" / "bench" / "bilt")
    stem = f"{task.task_id.replace('/', '__')}__bilt__{model}__r{repeat}"
    if _modal_backend():
        r = _run_on_modal(task, model, max_turns, timeout, out, stem)
    else:
        url = mcp_url(task)
        reason = preflight(url)
        if reason:
            return RunResult(**base, success=False, final_answer="", checkout="", turns=0, error="not_exposed: " + reason)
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
    res._steps_full = [(s.tool, s.args, t, e) for s, t, e in zip(r.steps, r.results, r.result_errors)]  # type: ignore[attr-defined]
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
                                               "create_checkout_link", "checkout_with_bilt", "bilt_checkout_status",
                                               "create_points_coupon", "apply_bilt_cash", "check_affordability"})),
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


def regrade(out: Path, task_file: Path) -> list[RunResult]:
    """Grade the runs in <out>/runs.jsonl again from their raw transcripts (after a grader fix), in place."""
    from bench.tasks import load_tasks  # noqa: PLC0415

    tasks = {t.task_id: t for t in load_tasks(task_file)}
    runs = []
    for line in (out / "runs.jsonl").read_text().splitlines():
        if not line.strip():
            continue
        res = RunResult.from_dict(json.loads(line))
        stem = f"{res.task_id.replace('/', '__')}__bilt__{res.model}__r{res.repeat}"
        raw = out / "raw" / f"{stem}.jsonl"
        r = harness.parse_stream(raw.read_text().splitlines()) if raw.exists() else harness.AgentRun()
        res._bilt_links = _bilt_links(r.steps, r.results)  # type: ignore[attr-defined]
        res._steps_full = [(s.tool, s.args, t, e) for s, t, e in zip(r.steps, r.results, r.result_errors)]  # type: ignore[attr-defined]
        runs.append(grade(tasks[res.task_id], res))
    (out / "runs.jsonl").write_text("".join(json.dumps(x.to_dict()) + "\n" for x in runs))
    return runs


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m bench.bilt_channel")
    ap.add_argument("cmd", choices=["diag", "regrade"])
    ap.add_argument("out", help="the bench.run --out directory")
    ap.add_argument("--summary", default="", help="diag: write <stem>-diag.json; regrade: rewrite <stem>.md/.json")
    ap.add_argument("--task-file", default="", help="regrade: the task file the runs used")
    a = ap.parse_args(argv)
    if a.cmd == "regrade":
        from bench import report  # noqa: PLC0415
        from bench.tasks import load_tasks  # noqa: PLC0415

        runs = regrade(Path(a.out), Path(a.task_file))
        meta = json.loads((Path(a.out) / "report.json").read_text()).get("meta", {})
        if _modal_backend():
            meta["mcp_base"] = "store MCP inside each Modal container (bench/modal_bilt.py: BILT_CHECKOUT_MOCK=1, WHOP_PROMO_MOCK=1)"
        meta["regraded"] = datetime.now().strftime("%Y-%m-%d %H:%M")
        summary = report.write_report(runs, load_tasks(Path(a.task_file)), Path(a.out), meta=meta)
        if a.summary:
            report.write_summary(summary, Path(a.summary), meta=meta)
        print(f"regraded {len(runs)} runs: {sum(r.success for r in runs)} ok")
        return 0
    s = diag_summary(Path(a.out))
    text = json.dumps(s, indent=1)
    print(text)
    if a.summary:
        Path(a.summary + "-diag.json").write_text(text + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
