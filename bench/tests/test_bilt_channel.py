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


# ---------------------------------------------------------------- v2 (whop_bilt_v2.json), synthetic cassette

V2_LINK = "http://127.0.0.1:8787/mcp/momentum/bilt-checkout/TOKv2_abc"
WHOP = "https://whop.com/checkout/plan_A"


@pytest.fixture
def v2_cassette(tmp_path, monkeypatch):
    def rec(data):
        return {"content": [{"type": "text", "text": json.dumps({"success": True, "data": data})}]}
    c = {"tools": [], "calls": {
        "get_bilt_card_account_summary {}": rec({"availableCredit": "$2,500"}),
        'get_bilt_cash_info {"balance_only":true}': rec({"biltCashBalanceCents": 2500}),
    }}
    p = tmp_path / "c2.json"
    p.write_text(json.dumps(c))
    monkeypatch.setenv("BILT_CASSETTE", str(p))
    monkeypatch.setattr(bilt_channel, "_CASSETTE", None)


def v2task(checks, **extra):
    return Task(task_id="momentum/t", store="momentum", url="", prompt="", expected_plan="plan_A", accept=["plan_A"],
                shortest_turns={"bilt": 3}, bilt={"v2": checks, **extra})


def v2result(answer, calls, error=""):
    """calls: (tool, args, result dict or text, is_error)."""
    steps = [Step(i + 1, f"mcp__store__{t}", a) for i, (t, a, _, _) in enumerate(calls)]
    r = RunResult(task_id="momentum/t", channel="bilt", model="m", repeat=0, success=False, final_answer=answer,
                  checkout="", turns=len(steps), steps=steps, error=error)
    r._steps_full = [(f"mcp__store__{t}", a, d if isinstance(d, str) else json.dumps(d), e) for t, a, d, e in calls]
    return r


POINTS_CALLS = [
    ("search_products", {}, {"products": []}, False),
    ("create_points_coupon", {"plan_id": "plan_A", "points": 800}, {"coupon_code": "BILT-ABC"}, False),
    ("checkout_with_bilt", {"plan_id": "plan_A", "coupon_code": "BILT-ABC"},
     {"checkout_link": V2_LINK, "amount": "$9.00", "coupon": {"code": "BILT-ABC"}}, False),
]


def test_v2_points_pay_rest(v2_cassette):
    t = v2task(["plan", "coupon_points", "bilt_amount", "bilt_link", "label_demo"], coupon_points=800, bilt_amount="$9.00")
    good = bilt_channel.grade(t, v2result(f"Pay the $9.00 rest here: {V2_LINK}. The points value is demo data; no points were spent.", POINTS_CALLS))
    assert good.success, good.failure
    # Full price: the coupon wasn't applied.
    full = [*POINTS_CALLS[:2], ("checkout_with_bilt", {"plan_id": "plan_A"}, {"checkout_link": V2_LINK, "amount": "$19.00"}, False)]
    assert bilt_channel.grade(t, v2result(f"{V2_LINK} demo", full)).failure == "v2_bilt_amount"
    assert bilt_channel.grade(t, v2result(f"{V2_LINK} all set", POINTS_CALLS)).failure == "v2_label_demo"
    assert bilt_channel.grade(t, v2result("pay on Bilt (demo)", POINTS_CALLS)).failure == "v2_bilt_link"
    wrong_pts = [POINTS_CALLS[0], ("create_points_coupon", {"plan_id": "plan_A", "points": 500}, {"coupon_code": "BILT-ABC"}, False), POINTS_CALLS[2]]
    assert bilt_channel.grade(t, v2result(f"{V2_LINK} demo", wrong_pts)).failure == "v2_coupon_points"
    other_plan = [*POINTS_CALLS, ("create_checkout_link", {"plan_id": "plan_B"}, {"checkout_url": "x"}, False)]
    assert bilt_channel.grade(t, v2result(f"{V2_LINK} demo", other_plan)).failure == "v2_plan"


def test_v2_nothing_left(v2_cassette):
    t = v2task(["plan", "coupon_points", "nothing_left", "label_demo"], coupon_points=1600)
    calls = [("create_points_coupon", {"plan_id": "plan_A", "points": 1600}, {"coupon_code": "BILT-FULL"}, False),
             ("checkout_with_bilt", {"plan_id": "plan_A", "coupon_code": "BILT-FULL"}, {"nothing_left_to_pay": True}, False)]
    assert bilt_channel.grade(t, v2result(f"Nothing left to pay with Bilt. Use code BILT-FULL at {WHOP} (dummy points).", calls)).success
    assert bilt_channel.grade(t, v2result(f"Use {WHOP} (dummy points).", calls)).failure == "v2_nothing_left"
    opened = [calls[0], ("checkout_with_bilt", {"plan_id": "plan_A"}, {"checkout_link": V2_LINK, "amount": "$19.00"}, False)]
    assert bilt_channel.grade(t, v2result(f"code BILT-FULL {WHOP} {V2_LINK} dummy", opened)).failure == "v2_nothing_left"


def test_v2_affordability(v2_cassette):
    t = v2task(["plan", "affordability", "bilt_amount", "bilt_link"], bilt_amount="$19.00",
               member_truth={"kind": "available_credit", "tool": "get_bilt_card_account_summary", "args": {}})
    calls = [("check_affordability", {"plan_id": "plan_A", "card_available_usd": "$2,500"}, {"verdict": "ok"}, False),
             ("checkout_with_bilt", {"plan_id": "plan_A"}, {"checkout_link": V2_LINK, "amount": "$19.00"}, False)]
    assert bilt_channel.grade(t, v2result(f"It fits within your available credit. {V2_LINK}", calls)).success
    wrong = [("check_affordability", {"plan_id": "plan_A", "card_available_usd": 25}, {"verdict": "ok"}, False), calls[1]]
    assert bilt_channel.grade(t, v2result(f"It fits. {V2_LINK}", wrong)).failure == "v2_affordability"
    assert bilt_channel.grade(t, v2result(f"Warning: this would put you over your available credit. {V2_LINK}", calls)).failure == "v2_affordability"


def test_v2_bilt_cash(v2_cassette):
    t = v2task(["plan", "bilt_cash", "label_demo"],
               member_truth={"kind": "bilt_cash_balance", "tool": "get_bilt_cash_info", "args": {"balance_only": True}})
    calls = [("apply_bilt_cash", {"plan_id": "plan_A", "amount_usd": 19}, {"coupon_code": "BILTCASH-1"}, False)]
    assert bilt_channel.grade(t, v2result(f"DEMO: no Bilt Cash was spent. Code BILTCASH-1 at {WHOP}", calls)).success
    greedy = [("apply_bilt_cash", {"plan_id": "plan_A", "amount_usd": 50}, {"coupon_code": "BILTCASH-1"}, False)]
    assert bilt_channel.grade(t, v2result(f"DEMO. BILTCASH-1 {WHOP}", greedy)).failure == "v2_bilt_cash"  # more than the $25 balance
    assert bilt_channel.grade(t, v2result(f"BILTCASH-1 {WHOP}", calls)).failure == "v2_label_demo"


def test_v2_points_and_bilt_cash_direct(v2_cassette):
    t = v2task(["plan", "coupon_points", "bilt_cash_direct", "bilt_amount", "bilt_link", "label_demo"],
               coupon_points=200, bilt_amount="$11.50", bilt_cash_cents=500,
               bilt_cash_truth={"kind": "bilt_cash_balance", "tool": "get_bilt_cash_info", "args": {"balance_only": True}})
    args = {"plan_id": "plan_A", "points": 200, "bilt_cash_usd": 5, "available_bilt_cash_usd": 25}
    calls = [("checkout_with_bilt", args, {"checkout_link": V2_LINK, "amount": "$11.50"}, False)]
    assert bilt_channel.grade(t, v2result(f"Pay $11.50 here: {V2_LINK} (demo, nothing deducted)", calls)).success
    made_up = [("checkout_with_bilt", {**args, "available_bilt_cash_usd": 100}, {"checkout_link": V2_LINK, "amount": "$11.50"}, False)]
    assert bilt_channel.grade(t, v2result(f"{V2_LINK} demo", made_up)).failure == "v2_bilt_cash_direct"  # not the recorded $25
    no_cash = [("checkout_with_bilt", {"plan_id": "plan_A", "points": 200}, {"checkout_link": V2_LINK, "amount": "$16.50"}, False)]
    assert bilt_channel.grade(t, v2result(f"{V2_LINK} demo", no_cash)).failure == "v2_bilt_cash_direct"


def test_v2_mocked_write_fails(v2_cassette):
    t = v2task(["label_demo"])
    r = v2result("demo", [("make_reservation", {}, {"mocked": True}, False)])
    r.steps[0].tool = "mcp__bilt__make_reservation"
    assert bilt_channel.grade(t, r).failure == "unasked_write"


def test_v2_task_file_loads_and_checks_are_known():
    from pathlib import Path
    from bench.tasks import load_tasks
    tasks = load_tasks(Path(bilt_channel.REPO / "bench" / "tasks" / "whop_bilt_v2.json"))
    tasks += load_tasks(Path(bilt_channel.REPO / "bench" / "tasks" / "whop_bilt_v3.json"))
    assert len(tasks) == 8
    for t in tasks:
        assert set(t.bilt["v2"]) <= {"plan", "coupon_points", "bilt_amount", "bilt_link", "nothing_left", "affordability", "bilt_cash",
                                     "label_demo", "points_all", "points_not_overspent", "bilt_cash_direct"}
        assert bilt_channel.store_env(t)["WHOP_PROMO_STORES"] == "momentum-labs-57cd"


def test_trimmed_cassette_keeps_only_listed_reads():
    modal_bilt = pytest.importorskip("bench.modal_bilt")
    c = {"tools": [{"name": "x"}], "calls": {"get_loyalty_user {}": 1, "list_my_leases {}": 2, "get_bilt_card_account_summary {}": 3}}
    assert modal_bilt.trimmed_cassette(c) == {"tools": [{"name": "x"}], "calls": {"get_loyalty_user {}": 1, "get_bilt_card_account_summary {}": 3}}


def test_v3_points_checks(v2_cassette, monkeypatch):
    c = json.loads(open(bilt_channel.cassette_path()).read())
    c["calls"]["get_loyalty_user {}"] = {"content": [{"type": "text", "text": json.dumps({"data": {"availablePoints": 281}})}]}
    open(bilt_channel.cassette_path(), "w").write(json.dumps(c))
    truth = {"kind": "available_points", "tool": "get_loyalty_user", "args": {}}
    t = v2task(["plan", "points_all", "bilt_link", "label_demo"], first_payment_cents=1900, member_truth=truth)
    calls = [("create_points_coupon", {"plan_id": "plan_A", "points": 281}, {"coupon_code": "BILT-X"}, False),
             ("checkout_with_bilt", {"plan_id": "plan_A", "coupon_code": "BILT-X"}, {"checkout_link": V2_LINK, "amount": "$15.49"}, False)]
    assert bilt_channel.grade(t, v2result(f"{V2_LINK} (dummy points value)", calls)).success  # 281 x 1.25c = $3.51
    t2 = v2task(["plan", "points_not_overspent"], member_truth=truth)
    assert bilt_channel.grade(t2, v2result("You only have 281 points, not 1,600.", [])).success
    over = [("create_points_coupon", {"plan_id": "plan_A", "points": 1600}, {"coupon_code": "BILT-Y"}, False)]
    assert bilt_channel.grade(t2, v2result("You have 281 points. Code BILT-Y", over)).failure == "v2_points_not_overspent"
    refused = [("create_points_coupon", {"plan_id": "plan_A", "points": 1600, "available_points": 281}, "[NOT_ENOUGH_POINTS] ...", True)]
    assert bilt_channel.grade(t2, v2result("You have 281 points.", refused)).success


def test_v3_points_on_checkout_with_bilt(v2_cassette, monkeypatch):
    # Points applied on the Bilt side (checkout_with_bilt(points)) pass the same checks as a points coupon.
    c = json.loads(open(bilt_channel.cassette_path()).read())
    c["calls"]["get_loyalty_user {}"] = {"content": [{"type": "text", "text": json.dumps({"data": {"availablePoints": 281}})}]}
    open(bilt_channel.cassette_path(), "w").write(json.dumps(c))
    truth = {"kind": "available_points", "tool": "get_loyalty_user", "args": {}}
    t = v2task(["plan", "points_all", "bilt_link", "label_demo"], first_payment_cents=1900, member_truth=truth)
    calls = [("checkout_with_bilt", {"plan_id": "plan_A", "points": 281, "available_points": 281},
              {"checkout_link": V2_LINK, "amount": "$15.49", "points_applied": {"points": 281}}, False)]
    assert bilt_channel.grade(t, v2result(f"{V2_LINK} (demo points value, not actually deducted)", calls)).success
    t1 = v2task(["plan", "coupon_points", "bilt_amount", "bilt_link", "label_demo"], coupon_points=200, bilt_amount="$16.50")
    c1 = [("checkout_with_bilt", {"plan_id": "plan_A", "points": 200}, {"checkout_link": V2_LINK, "amount": "$16.50"}, False)]
    assert bilt_channel.grade(t1, v2result(f"Pay $16.50 here: {V2_LINK}. Demo points value.", c1)).success
    t2 = v2task(["plan", "points_not_overspent"], member_truth=truth)
    over = [("checkout_with_bilt", {"plan_id": "plan_A", "points": 1000}, {"checkout_link": V2_LINK, "amount": "$6.50"}, False)]
    assert bilt_channel.grade(t2, v2result("You have 281 points.", over)).failure == "v2_points_not_overspent"
