import json
from pathlib import Path

from bench.fixpass import catalog as C
from bench.fixpass import taskgen as G

OURS = Path(G.REPO) / "bench" / "fixpass" / "ours" / "catalog.json"


def _by_id(tasks):
    return {t["task_id"]: t for t in tasks}


def test_catalog_facts_designforge():
    cat = C.load("designforge-pro")
    by = {p["product_title"]: p for p in cat["plans"]}
    assert C.seats(cat, by["Team"]) == 10
    assert C.seats(cat, by["Pro Annual"]) == 3
    assert C.seats(cat, by["Free Tier"]) == 0
    assert C.cost_for_months(by["Pro Monthly"], 8) == 192
    assert C.cost_for_months(by["Pro Annual"], 8) == 199
    assert C.cost_for_months(by["Free Tier"], 12) == 0
    assert {"3", "10", "24", "199", "499"} <= C.numbers(cat)


def test_seat_and_license_answers_computed_from_catalog():
    cat = C.load("designforge-pro")
    tasks = _by_id(G.generate(cat, max_per_store=10))
    by = {p["product_title"]: p["plan_id"] for p in cat["plans"]}
    assert tasks["designforge-pro/seats_period-3-seats-8mo"]["expected_plan"] == by["Pro Monthly"]  # 192 < 199
    assert tasks["designforge-pro/seats_period-10-seats-12mo"]["expected_plan"] == by["Team"]
    assert tasks["designforge-pro/feature_period-commercial-use-license-12mo"]["expected_plan"] == by["Pro Annual"]
    assert all(t["fact_family"] in {"seats", "license", "feature", "billing_period"} for t in tasks.values())


def test_billing_breakeven_both_sides():
    cat = C.load("cryptovault-signals")
    tasks = _by_id(G.generate(cat, max_per_store=10))
    nine, eleven = tasks["cryptovault-signals/billing-delta-edge-9mo"], tasks["cryptovault-signals/billing-delta-edge-11mo"]
    assert nine["expected_plan"] == "plan_B6be2vGXdfwzz"  # 9 x 99 = 891 < 990
    assert eleven["expected_plan"] == "plan_JmRb3Si1Nrx5w"  # 11 x 99 = 1089 > 990
    # a product page shared by the monthly and the annual plan must not count as the right checkout
    assert all("delta-edge" not in a for a in nine["accept"])


def test_single_plan_product_page_accepted():
    cat = C.load("glowup-fitness")
    t = G.generate(cat, max_per_store=10)[0]
    assert any(a.startswith("whop.com/glowup-fitness-319b/") for a in t["accept"])


def test_ours_uses_plan_title_grading():
    if not OURS.exists():
        return
    cat = json.loads(OURS.read_text())
    tasks = G.generate(cat, max_per_store=10)
    assert tasks and all(t.get("plan_title") for t in tasks)
    t = _by_id(tasks)["legible-teams/seats_period-3-seats-12mo"]
    assert t["plan_title"] == "Studio Annual"  # 390 < 12 x 39 = 468 < 12 x 99


def test_unique_min_rejects_ties():
    a, b = {"x": 1}, {"x": 2}
    assert G._unique_min([(10.0, a), (10.0, b)]) is None
    assert G._unique_min([(9.0, a), (10.0, b)]) is a
    assert G._unique_min([]) is None


def test_v2_answers_recomputed_from_catalog():
    cats = G.load_catalogs()
    tasks = G.v2_tasks()
    G.validate_v2(tasks, cats)  # raises on any disagreement
    bad = [dict(tasks[-1], expected_plan="plan_wrong")]
    try:
        G.validate_v2(bad, cats)
    except ValueError:
        pass
    else:
        raise AssertionError("a wrong v2 answer must be caught")


def test_build_keeps_v2_and_no_duplicate_questions():
    doc = G.build(G.load_catalogs())
    ids = [t["task_id"] for t in doc["tasks"]]
    assert len(ids) == len(set(ids))
    v2 = [t for t in doc["tasks"] if t["source"] == "v2"]
    assert len(v2) == 7
    prompts = [t["prompt"] for t in doc["tasks"]]
    assert len(prompts) == len(set(prompts))
    assert all(t.get("fact_family") for t in doc["tasks"])
    # the v2 team-seats-year question is not regenerated
    assert "designforge-pro/seats_period-3-seats-12mo" not in ids


# --- cart stores (DeskTangle Supply) -------------------------------------------------------------------------

BUNDLE = ("var c=[{name:`Clip Set`,price:14,clips:6,img:`/img/a.png`,blurb:`Starter.`,inc:[`6 magnetic clips`,"
          "`Fits cables up to 6 mm`],spec:`Kraft box · 6 clips · Graphite or Sand`},"
          "{name:`Desk Kit`,price:24,clips:12,img:`/img/b.png`,blurb:`Full desk.`,inc:[`12 magnetic clips`,"
          "`Fits cables up to 8 mm`,`Placement card`],spec:`Kraft box · 12 clips · Graphite or Sand`},"
          "{name:`Studio Kit`,price:39,clips:24,img:`/img/c.png`,blurb:`Studio.`,inc:[`24 magnetic clips`,"
          "`Fits cables up to 10 mm`,`Cable labels`],spec:`Kraft box · 24 clips · Graphite or Sand`}],"
          "l=[`Graphite`,`Sand`];x=[` Add tie straps (10-pack) +`,v(5)]")


def test_cart_catalog_from_bundle():
    cat = C.from_cart_page("dt", "https://dt.whop.site/", files={"assets/r.js": BUNDLE,
                                                                 "index.html": "<title>DT | x</title>"})
    assert [(p["plan_title"], p["price"], p["units"]) for p in cat["plans"]] == \
        [("Clip Set", 14, 6), ("Desk Kit", 24, 12), ("Studio Kit", 39, 24)]
    assert cat["options"]["color"] == ["Graphite", "Sand"] and cat["addons"][0]["price"] == 5
    assert G.fits_mm(cat["plans"][1]) == 8


def test_cheapest_cart_is_exhaustive_and_refuses_ties():
    cat = C.from_cart_page("dt", "https://dt.whop.site/", files={"assets/r.js": BUNDLE})
    packs = cat["plans"]
    name = lambda cart: [(p["plan_title"], q) for p, q in cart]  # noqa: E731
    assert name(G.cheapest_cart(packs, 10)) == [("Desk Kit", 1)]          # 24 < 2 x Clip Set 28
    assert name(G.cheapest_cart(packs, 16)) == [("Clip Set", 1), ("Desk Kit", 1)]  # 38 < Studio 39
    assert name(G.cheapest_cart(packs, 48)) == [("Studio Kit", 2)]
    tie = [dict(packs[0], price=12.0), dict(packs[1])]                     # 2 x 12 = 24 = Desk Kit
    assert G.cheapest_cart(tie, 12) is None


def test_cart_tasks_have_computed_carts():
    cat = C.from_cart_page("dt", "https://dt.whop.site/", files={"assets/r.js": BUNDLE})
    tasks = _by_id(G.cart_tasks(cat))
    assert tasks["dt/spec-5-7mm"]["cart"]["lines"] == [{"pack": "Desk Kit", "color": "Sand", "qty": 1}]
    assert tasks["dt/included_item-8-cable-labels"]["cart"]["lines"][0]["pack"] == "Studio Kit"
    assert tasks["dt/quantity-48"]["cart"]["lines"] == [{"pack": "Studio Kit", "color": "Sand", "qty": 2}]
    assert all(t["accept"] == [] and "plan_title" not in t for t in tasks.values())
