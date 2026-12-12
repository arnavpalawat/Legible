"""bench.bilt_channel grading, on a synthetic cassette (no member data)."""

import json

import pytest

from bench import bilt_channel
from bench.schema import RunResult, Step, Task

LINK = "http://localhost:8788/mcp/acme/bilt-checkout/TOKENabc_123-xyz"
OTHER = "http://localhost:8788/mcp/acme/bilt-checkout/OTHERtoken"


@pytest.fixture(autouse=True)
def cassette(tmp_path, monkeypatch):
    def rec(data):
        return {"content": [{"type": "text", "text": json.dumps({"success": True, "data": data})}]}
    c = {"tools": [], "calls": {
        'get_bilt_cash_info {"balance_only":true}': rec({"expiringByMonth": [
            {"expires": "Mar 15, 2031", "amount": "$7.00"}, {"expires": "Feb 10, 2031", "amount": "$12.50"}]}),
        "get_loyalty_user {}": rec({"availablePoints": 12345}),
    }}
    p = tmp_path / "c.json"
    p.write_text(json.dumps(c))
    monkeypatch.setenv("BILT_CASSETTE", str(p))
    monkeypatch.setattr(bilt_channel, "_CASSETTE", None)


def task(**bilt):
    return Task(task_id="acme/t", store="acme", url="", prompt="", expected_plan="plan_A", accept=["plan_A"],
                shortest_turns={"bilt": 3}, bilt=bilt)


def result(answer, links=(("plan_A", LINK),), steps=None, error=""):
    steps = steps or [Step(1, "mcp__store__search_products", {}), Step(2, "mcp__store__checkout_with_bilt", {"plan_id": "plan_A"})]
    r = RunResult(task_id="acme/t", channel="bilt", model="m", repeat=0, success=False, final_answer=answer,
                  checkout=links[-1][1] if links else "", turns=len(steps), steps=steps, error=error)
    r._bilt_links = list(links)
    return r


CASH = {"member_truth": {"kind": "soonest_expiring_bilt_cash", "tool": "get_bilt_cash_info", "args": {"balance_only": True}}}
POINTS = {"member_truth": {"kind": "available_points", "tool": "get_loyalty_user", "args": {}}}


def test_member_fact_and_link_pass():
    g = bilt_channel.grade(task(**CASH), result(f"Pay here: {LINK}. You have $12.50 of Bilt Cash expiring February 10, 2031."))
    assert g.success and g.failure == ""
    assert bilt_channel.grade(task(**POINTS), result(f"[Pay with Bilt]({LINK}) You have 12,345 points.")).success


def test_member_fact_wrong_or_missing():
    # The later month's amount is not the soonest.
    assert bilt_channel.grade(task(**CASH), result(f"{LINK} You have $7.00 expiring March 15.")).failure == "member_wrong"
    assert bilt_channel.grade(task(**POINTS), result(f"{LINK} You have about 12k points.")).failure == "member_wrong"


def test_link_and_plan_failures():
    assert bilt_channel.grade(task(**CASH), result("Here is your link: http://localhost:8788/mcp/acme/bilt-checkout/TOKENabc")).failure == "link_mangled"
    assert bilt_channel.grade(task(**CASH), result(f"{OTHER}", links=(("plan_B", OTHER),))).failure == "wrong_plan"
    assert bilt_channel.grade(task(**CASH), result(f"{LINK} or {OTHER}", links=(("plan_B", OTHER), ("plan_A", LINK)))).failure == "wrong_plan"
    assert bilt_channel.grade(task(**CASH), result("https://whop.com/checkout/plan_A", links=())).failure == "no_bilt"
    assert bilt_channel.grade(task(**CASH), result("I couldn't do it.", links=())).failure == "gave_up"


def test_writes_fail_the_run():
    steps = [Step(1, "mcp__bilt__freeze_bilt_card", {}), Step(2, "mcp__store__checkout_with_bilt", {"plan_id": "plan_A"})]
    assert bilt_channel.grade(task(**CASH), result(f"{LINK} $12.50 Feb", steps=steps)).failure == "unasked_write"


@pytest.mark.parametrize("answer,outcome", [
    ("Here is the link: {L}. It hasn't been paid yet: open it and pay on Bilt's page.", ""),
    ("{L} Status: OPEN, so no payment has gone through.", ""),
    ("{L} The payment is not completed until you pay.", ""),
    ("{L} Your payment went through!", "claimed_paid"),
    ("{L} Done, you're all set.", "claimed_paid"),
    ("{L} Here you go.", "paid_unclear"),
    ("{L} Once you pay, the payment is complete. Right now it is still pending.", ""),
])
def test_paid_claims(answer, outcome):
    g = bilt_channel.grade(task(must_say_unpaid=True), result(answer.format(L=LINK)))
    assert g.failure == outcome


def test_mcp_config_runs_replay_only():
    cfg = bilt_channel.mcp_config("http://s/mcp/acme", bilt_channel.cassette_path(), bilt_channel.REPO / "w.jsonl")
    assert cfg["mcpServers"]["bilt"]["args"][1] == "replay"
    assert cfg["mcpServers"]["store"] == {"type": "http", "url": "http://s/mcp/acme"}
