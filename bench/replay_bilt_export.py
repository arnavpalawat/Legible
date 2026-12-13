"""Export one recorded Bilt-channel run as the agent replay's "Pay with Bilt" data (site/src/agent-replay/data/bilt-mcp.json).

Input is a recorded run only: a Bilt-channel benchmark run (bench/bilt_channel.py on Modal, two MCP servers: the store
MCP and the Bilt Member MCP record-and-replay stand-in), its runs.jsonl row and its raw `claude -p` transcript.
Every tool call becomes one step, in the order the agent made it, with its arguments and a summary of its result.

The Bilt Member MCP reads in those runs are replays of a REAL member account (a team member's), and this file goes on the public
site. So it is built from an allowlist, not by copying:
- Bilt reads (get_loyalty_user, get_bilt_card_account_summary, ...) show only which fields the agent read, each value
  as "hidden". Nothing from their results is copied.
- Arguments the agent passed on from those reads (available_points, available_bilt_cash_usd, card_available_usd, and
  check_affordability's bilt_cash_usd, which is the balance) are "hidden". checkout_with_bilt's bilt_cash_usd is the
  amount the person chose to use (it is in their prompt), not a member value, so it is shown.
- Store results keep only the fields listed in KEEP; the affordability check keeps its verdict and the amount due, not
  the credit or what is left of it.
- The agent's own words (between calls and the final answer) have every member value replaced by "[hidden]".
Then every value in the Bilt reads, and the credit left after the amount due, is checked against the whole output; the
export fails if any of them is still in it. This is redaction, not mock data: nothing is invented.

The checkout link a benchmark run returns is the benchmark's mock link (BILT_CHECKOUT_MOCK=1, a localhost server that
no longer exists), so it is replaced by a placeholder of the same shape, marked as such.

    .venv/bin/python -m bench.replay_bilt_export --runs test_output/bench/bilt-v3-sonnet \\
        --task momentum/points-200-pay-rest --repeat 0
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from bench.replay_export import plan_titles, rows, short, transcript

REPO = Path(__file__).resolve().parent.parent
OUT = REPO / "site" / "src" / "agent-replay" / "data" / "bilt-mcp.json"
TASK_FILE = REPO / "bench" / "tasks" / "whop_bilt_v3.json"

BILT_READS = {  # what the replay says each Bilt read returned: the fields the agent used, values hidden
    "get_loyalty_user": ["points balance (availablePoints): hidden", "member id, tier and Bilt Cash: hidden"],
    "get_bilt_card_account_summary": ["available credit (availableCredit): hidden", "account id, limit, balance and dates: hidden"],
    "get_bilt_cash_info": ["Bilt Cash balance: hidden"],
    "get_bilt_cards": ["cards: hidden"],
}
MEMBER_ARGS = {"available_points", "available_bilt_cash_usd", "card_available_usd"}  # values the agent copied from a Bilt read
MEMBER_ARGS_BY_TOOL = {"check_affordability": {"bilt_cash_usd"}}  # check_affordability's bilt_cash_usd is the balance


def member_arg(tool: str, key: str) -> bool:
    return key in MEMBER_ARGS or key in MEMBER_ARGS_BY_TOOL.get(tool.split("__")[-1], set())
KEEP = {  # store tool -> result fields shown, in order
    "create_points_coupon": ["coupon_code", "discount", "plan_id", "first_payment", "points_valued", "environment"],
    "check_affordability": ["plan_id", "first_payment", "amount_due", "verdict"],  # not bilt_cash: the balance
    "checkout_with_bilt": ["plan_id", "line_item", "first_payment", "amount", "environment", "status", "paid"],
    "bilt_checkout_status": ["plan_id", "amount", "status", "paid", "environment"],
}
MOCK_LINK = re.compile(r"http://(?:localhost|127\.0\.0\.1):\d+/mcp/([^/\s]+)/bilt-checkout/[A-Za-z0-9_-]+")


def leaves(x) -> list:
    if isinstance(x, dict):
        # A balance in cents (biltCashBalanceCents) is also written in dollars: check both forms.
        return [v for k, v in x.items() if k != "model_guidance"
                for v in (leaves(v) + ([f"${v / 100:,.2f}"] if k.endswith("Cents") and isinstance(v, int) and not isinstance(v, bool) else []))]
    if isinstance(x, list):
        return [v for i in x for v in leaves(i)]
    return [x]


def money_cents(s: str) -> int | None:
    m = re.fullmatch(r"\$?\s*(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d{1,2}))?", str(s).strip())
    return int(m.group(1).replace(",", "")) * 100 + int((m.group(2) or "0").ljust(2, "0")) if m else None


def forms(v) -> set[str]:
    """The ways a member value can be written in text: 1500 -> 1500, 1,500, $1,500, 1500.00 ..."""
    out: set[str] = set()
    if isinstance(v, bool) or v is None:
        return out
    if isinstance(v, (int, float)):
        if abs(v) >= 10:  # small counts (0, 1, ...) are everywhere in text and are not a balance
            out |= {str(v), f"{v:,}"}
        return out
    s = str(v).strip()
    c = money_cents(s)
    if c is not None:
        if c >= 1000:
            d, r = divmod(c, 100)
            out |= {f"{d}", f"{d:,}", f"{d}.{r:02d}", f"{d:,}.{r:02d}"} if r else {f"{d}", f"{d:,}", f"{d}.00", f"{d:,}.00"}
        return out
    if len(s) >= 4 and not re.fullmatch(r"(true|false|null|ACTIVE)", s, re.I):
        out.add(s)
        out |= set(re.findall(r"\d[\d,.]{3,}\d", s))  # numbers inside, e.g. an APR
    return out


def sensitive(calls: list[dict], derived: list[str]) -> set[str]:
    vals: set[str] = set()
    for c in calls:
        if c["tool"].startswith("mcp__bilt__"):
            try:
                data = json.loads(c["result"])
            except json.JSONDecodeError:
                vals |= forms(c["result"])
                continue
            for v in leaves(data.get("data", data)):
                vals |= forms(v)
        for k, v in (c.get("input") or {}).items():
            if member_arg(c["tool"], k):
                vals |= forms(v)
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    vals |= forms(f"${v:,.2f}")  # a dollar balance passed as a number, e.g. 12.5 -> $12.50
    for d in derived:
        vals |= forms(d)
    return {v for v in vals if v}


def scrub(text: str, secret: set[str]) -> str:
    text = MOCK_LINK.sub("[the benchmark's mock checkout link]", text)
    for v in sorted(secret, key=len, reverse=True):
        # whole tokens only: 281 must not eat 2810, nor $1,500 the $1,500.50 of something else
        text = re.sub(r"(?<![\w.,])\$?" + re.escape(v) + r"(?![\w]|[.,]\d)", "[hidden]", text)
    return text


def masked_args(args: dict, tool: str = "") -> dict:
    return {k: ("hidden" if member_arg(tool, k) else v) for k, v in args.items()}


def store_summary(tool: str, result: str) -> tuple[list[str], dict | None]:
    try:
        d = json.loads(result)
    except json.JSONDecodeError:
        return [result[:200]], None
    keep = {k: d[k] for k in KEEP.get(tool, []) if k in d}
    lines = [f"{k}: {json.dumps(v) if isinstance(v, bool) else v}" for k, v in keep.items()]
    if tool == "check_affordability":
        if "card_available" in d:
            lines.insert(0, "card_available: hidden")
        if d.get("verdict") == "ok":
            lines.append("affordable: yes")
    c = d.get("coupon") if isinstance(d.get("coupon"), dict) else None
    if tool == "checkout_with_bilt":
        if c and c.get("kind") == "points":
            lines.insert(3, f"coupon: {c.get('points')} Bilt points, -{c.get('amount_off')} (demo points value)")
        pa, ca = d.get("points_applied"), d.get("bilt_cash_applied")
        if isinstance(ca, dict):
            lines.insert(3, f"bilt_cash_applied: -{ca.get('amount_off')} Bilt Cash (demo, nothing deducted)")
        if isinstance(pa, dict):
            lines.insert(3, f"points_applied: {pa.get('points')} Bilt points, -{pa.get('amount_off')} (demo points value)")
        if d.get("checkout_link"):
            lines.append("checkout_link: the benchmark's mock link (no Bilt session; not shown)")
    return lines, d


def card_result(d: dict) -> str:
    """checkout_with_bilt's result for the card, allowlisted, with the dead mock link replaced by a same-shape placeholder."""
    keep = {k: d[k] for k in ("plan_id", "line_item", "amount", "plan_price", "first_payment", "environment",
                              "link_expires_at", "status", "paid", "note") if k in d}
    if isinstance(d.get("coupon"), dict):
        keep["coupon"] = {k: v for k, v in d["coupon"].items() if k in ("code", "amount_off", "kind", "points", "dummy_data", "label")}
    if isinstance(d.get("points_applied"), dict):
        keep["points_applied"] = d["points_applied"]
    if isinstance(d.get("bilt_cash_applied"), dict):
        keep["bilt_cash_applied"] = {k: v for k, v in d["bilt_cash_applied"].items() if k in ("amount_off", "dummy_data", "label", "note")}
    if "deducted" in d:
        keep["deducted"] = d["deducted"]
    m = MOCK_LINK.search(d.get("checkout_link", ""))
    if m:
        keep["checkout_link"] = f"http://localhost/mcp/{m.group(1)}/bilt-checkout/recorded-mock-link"
    return json.dumps(keep, indent=2)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", required=True, help="a Bilt-channel run dir: runs.jsonl, raw/, mcp/")
    ap.add_argument("--task", default="momentum/points-200-pay-rest")
    ap.add_argument("--repeat", type=int, default=0)
    ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args()

    runs_dir = Path(a.runs)
    arm = [r for r in rows(runs_dir / "runs.jsonl") if r["task_id"] == a.task]
    r = next(x for x in arm if x["repeat"] == a.repeat)
    stem = f"{a.task.replace('/', '__')}__{r['channel']}__{r['model']}__r{r['repeat']}"
    calls = transcript(runs_dir / "raw" / f"{stem}.jsonl")
    mcp_log = rows(runs_dir / "mcp" / f"{stem}.jsonl") if (runs_dir / "mcp" / f"{stem}.jsonl").exists() else []
    date = mcp_log[0]["ts"][:10] if mcp_log else ""
    tasks = json.loads(TASK_FILE.read_text())
    task = next(t for t in (tasks if isinstance(tasks, list) else tasks["tasks"]) if t["task_id"] == a.task)

    # The credit left after the amount due gives the credit away too: hide it with the rest.
    derived = []
    for c in calls:
        if short(c["tool"]) == "check_affordability":
            try:
                d = json.loads(c["result"])
                ca, due = money_cents(d.get("card_available", "")), money_cents(d.get("amount_due", ""))
                if ca is not None and due is not None:
                    derived.append(f"${(ca - due) / 100:.2f}")
                derived.append(d.get("card_available", ""))
            except json.JSONDecodeError:
                pass
    secret = sensitive(calls, derived)

    steps, plans, card = [], {}, None
    for c in calls:
        if not c["tool"]:
            continue
        tool, server = short(c["tool"]), c["tool"].split("__")[1]
        s = {"server": server, "tool": tool, "args": masked_args(c["input"], tool), "say": scrub(c["say"], secret)}
        if server == "bilt":
            ok = '"success":true' in c["result"].replace(" ", "")
            s["summary"] = [f"success: {'true' if ok else 'false'}"] + BILT_READS.get(tool, ["result: hidden"])
            s["masked"] = True
        elif tool == "search_products":
            plans = plan_titles(c["result"])
            s["summary"] = [f"{v['title']}: {v['price']}" for v in plans.values()]
        else:
            s["summary"], d = store_summary(tool, c["result"])
            if tool == "checkout_with_bilt" and d:
                plan = plans.get(d.get("plan_id", ""), {})
                card = {"kind": "bilt", "tool": tool, "arguments": masked_args(c["input"], tool), "result": card_result(d),
                        "meta": {"store": plan.get("store", ""), "plan": plan.get("title", ""), "plan_id": d.get("plan_id", "")}}
        steps.append(s)

    plan_id = card["meta"]["plan_id"] if card else task["expected_plan"]
    out = {
        "label": "Recorded",
        "task_id": a.task, "store": task.get("mcp_slug", ""), "store_name": plans.get(plan_id, {}).get("store", ""),
        "prompt": task["prompt"],
        "plan": {"plan_id": plan_id, "title": plans.get(plan_id, {}).get("title", ""), "price": plans.get(plan_id, {}).get("price", "")},
        "run": {"model": r["model"], "date": date, "repeat": r["repeat"], "seconds": r["seconds"],
                "input_tokens": r["input_tokens"], "output_tokens": r["output_tokens"], "steps": len(steps), "ok": bool(r["success"])},
        "tally": {"runs": len(arm), "wrong": sum(1 for x in arm if not x["success"])},
        "servers": {"store": "the store's MCP (benchmark copy: no Bilt session, no Whop write)",
                    "bilt": "Bilt Member MCP (recorded reads of a real member account, replayed; values hidden here)"},
        "steps": steps,
        "final": scrub(calls[-1]["say"] or r.get("final_answer", ""), secret),
        "card": card,
        "pay": {"store": task.get("mcp_slug", ""), "plan_id": plan_id},
        "masked": ["the member's name, email and id", "card details", "points balance", "Bilt Cash", "available credit",
                   "what the agent passed on from those (available_points, available_bilt_cash_usd, card_available_usd)"],
        "source": {"runs": f"{runs_dir.name}/runs.jsonl", "transcript": f"{runs_dir.name}/raw/{stem}.jsonl",
                   "exported": datetime.now(timezone.utc).isoformat(timespec="seconds"), "by": "bench/replay_bilt_export.py"},
    }
    text = json.dumps(out, indent=1, ensure_ascii=False)
    # The export's own timestamp isn't member data, and its minutes/seconds would match small member numbers at random.
    checked = text.replace(out["source"]["exported"], "")
    leaked = sorted(v for v in secret if re.search(r"(?<![\w.,])" + re.escape(v) + r"(?![\w]|[.,]\d)", checked))
    if leaked:
        raise SystemExit(f"refusing to write {a.out}: {len(leaked)} member value(s) still in the export")
    Path(a.out).write_text(text + "\n")
    print(a.out, f"{len(steps)} steps,", f"{len(secret)} member values checked absent")


if __name__ == "__main__":
    main()
