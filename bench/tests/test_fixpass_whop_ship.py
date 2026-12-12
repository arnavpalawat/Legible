"""bench/fixpass/whop_ship.py with a fake Whop (no network)."""

import copy
import json
import re

import pytest

from bench.fixpass import whop_ship as ws

OURS = ws.OUR_COMPANY
OTHER = "biz_someoneelse"


class FakeWhop:
    """An in-memory Whop v1: products, variants, experiments; records every request."""

    def __init__(self):
        self.calls: list[tuple[str, str, dict | None]] = []
        self.products = {
            "prod_T": {"id": "prod_T", "title": "Legible for Teams", "route": "legible-for-teams",
                       "headline": "Store scans for AI shoppers and people",
                       "description": "Each plan includes store scans and seats.",
                       "visibility": "hidden", "account": {"id": OURS}, "metadata": {}},
            "prod_X": {"id": "prod_X", "title": "Not ours", "route": "x", "headline": "", "description": "",
                       "visibility": "visible", "account": {"id": OTHER}},
        }
        self.variants = {}
        self.experiments = {}
        self.n = 0
        for i, (t, d, price, period) in enumerate([
                ("Solo", "One individual seat, no team seats.", 19.0, 30),
                ("Studio", "30 store scans a month. Includes 3 team seats.", 39.0, 30),
                ("Team", "Made for teams. Includes 10 team seats.", 99.0, 30),
                ("Studio Annual", "Everything in Studio. Includes 3 team seats.", 390.0, 365)]):
            self._mk_variant({"product_id": "prod_T", "title": t, "description": d, "renewal_price": price,
                              "initial_price": 0, "billing_type": "renewal", "billing_period": period,
                              "visibility": "visible", "metadata": {"custom_cta": "join"} if t == "Team" else {}},
                             vid=f"plan_{t.replace(' ', '')}", created=f"2026-12-12T00:00:0{i}Z")

    def _mk_variant(self, body, vid=None, created="2026-12-12T01:00:00Z"):
        self.n += 1
        vid = vid or f"plan_new{self.n}"
        pid = body["product_id"]
        v = {"id": vid, "product": {"id": pid, "title": self.products[pid]["title"]},
             "account": dict(self.products[pid]["account"]), "created_at": created,
             **{k: val for k, val in body.items() if k not in ("product_id", "account_id")}}
        self.variants[vid] = v
        return v

    def __call__(self, method, url, headers, body):
        assert url.startswith(ws.API)
        path, _, q = url[len(ws.API):].partition("?")
        data = json.loads(body) if body else None
        self.calls.append((method, path, data))
        parts = path.strip("/").split("/")
        try:
            if method == "GET":
                if parts == ["products"]:
                    acct = re.search(r"account_id=(\w+)", q).group(1)
                    return 200, {"data": [p for p in self.products.values() if p["account"]["id"] == acct]}
                if parts == ["variants"]:
                    pid = re.search(r"product_ids=(\w+)", q).group(1)
                    return 200, {"data": [v for v in self.variants.values() if v["product"]["id"] == pid]}
                if parts[0] == "products":
                    return 200, copy.deepcopy(self.products[parts[1]])
                if parts[0] == "variants":
                    return 200, copy.deepcopy(self.variants[parts[1]])
                if parts[0] == "experiments":
                    return 200, copy.deepcopy(self.experiments[parts[1]])
            if method == "POST" and parts == ["products"]:
                self.n += 1
                pid = f"prod_new{self.n}"
                self.products[pid] = {"id": pid, "account": {"id": data["account_id"]}, "metadata": {},
                                      **{k: v for k, v in data.items() if k != "account_id"}}
                return 200, self.products[pid]
            if method == "POST" and parts == ["variants"]:
                return 200, self._mk_variant(data)
            if method == "POST" and parts == ["experiments"]:
                eid = f"expt_{len(self.experiments) + 1}"
                self.experiments[eid] = {"id": eid, "status": "draft", **data}
                return 200, self.experiments[eid]
            if method == "PATCH" and parts[0] in ("products", "variants"):
                store = self.products if parts[0] == "products" else self.variants
                store[parts[1]].update(data)
                return 200, store[parts[1]]
            if method == "DELETE" and parts[0] == "products":
                del self.products[parts[1]]
                for k in [k for k, v in self.variants.items() if v["product"]["id"] == parts[1]]:
                    del self.variants[k]
                return 200, {}
        except KeyError:
            return 404, {"error": "not found"}
        return 400, {"error": f"fake: unhandled {method} {path}"}

    def writes(self):
        return [(m, p) for m, p, _ in self.calls if m != "GET"]


@pytest.fixture
def fake():
    return FakeWhop()


@pytest.fixture
def whop(fake):
    return ws.Whop(api_key="sk_test_secret", company_id=OURS, transport=fake)


@pytest.fixture
def ours(tmp_path):
    d = tmp_path / "ours"
    d.mkdir()
    (d / "store.json").write_text(json.dumps({"product_id": "prod_T"}))
    return d


def _plans(fake):
    return [v for v in fake.variants.values() if v["product"]["id"] == "prod_T"]


# -- guard -----------------------------------------------------------------------------------------

def test_guard_refuses_other_company_key(fake):
    w = ws.Whop(api_key="k", company_id=OTHER, transport=fake)
    with pytest.raises(ws.GuardError):
        w.write("PATCH", "/variants/plan_Studio", {"title": "x"})
    assert fake.writes() == []


def test_guard_refuses_resource_of_other_company(whop, fake):
    with pytest.raises(ws.GuardError):
        whop.write("PATCH", "/products/prod_X", {"headline": "x"})
    with pytest.raises(ws.GuardError):
        whop.write("POST", "/products", {"account_id": OTHER, "title": "x"})
    with pytest.raises(ws.GuardError):
        whop.write("POST", "/variants", {"product_id": "prod_X", "title": "x"})
    assert fake.writes() == []


def test_guard_refuses_real_legible_money_and_activation(whop, fake):
    fake.products[ws.LEGIBLE_PRODUCT] = {"id": ws.LEGIBLE_PRODUCT, "account": {"id": OURS}}
    with pytest.raises(ws.GuardError):
        whop.write("PATCH", f"/products/{ws.LEGIBLE_PRODUCT}", {"headline": "x"})
    for path in ("/payments", "/checkout_configurations", "/promo_codes"):
        with pytest.raises(ws.GuardError):
            whop.write("POST", path, {"account_id": OURS})
    with pytest.raises(ws.GuardError):
        whop.write("PATCH", f"/accounts/{OURS}/preferences", {"economic_intelligence_duration_key": "3_days"})
    fake.experiments["expt_1"] = {"id": "expt_1", "account_id": OURS}
    with pytest.raises(ws.GuardError):
        whop.write("POST", "/experiments/expt_1/activate", {})
    with pytest.raises(ws.GuardError):
        ws.activate_experiment("expt_1")
    assert fake.writes() == []


def test_key_never_in_errors_or_repr(fake):
    w = ws.Whop(api_key="sk_test_secret", company_id=OURS,
                transport=lambda *a: (401, {"error": "bad key sk_test_secret"}))
    with pytest.raises(ws.WhopError) as e:
        w.get("/products/prod_T")
    assert "sk_test_secret" not in str(e.value) and "sk_test_secret" not in repr(w)


def test_load_env_parses_file(tmp_path, monkeypatch):
    monkeypatch.delenv("WHOP_API_KEY", raising=False)
    monkeypatch.delenv("WHOP_COMPANY_ID", raising=False)
    p = tmp_path / ".env.local"
    p.write_text('# x\nWHOP_API_KEY="abc"\nexport WHOP_COMPANY_ID=biz_1\nOTHER=1\n')
    assert ws.load_env(p) == {"WHOP_API_KEY": "abc", "WHOP_COMPANY_ID": "biz_1"}


# -- edits -> fields ---------------------------------------------------------------------------------

def test_edits_map_to_fields(fake):
    prod, plans = fake.products["prod_T"], _plans(fake)
    ch = ws.edits_to_fields([
        {"find": "30 store scans a month.", "replace": "3 team seats. 30 store scans a month."},
        {"find": "Store scans for AI shoppers", "replace": "Store scans for AI shoppers and teams"},
        {"find": "join", "replace": "subscribe"},
    ], prod, plans)
    got = {(c["object"], c["id"], c["field"]): (c["before"], c["after"]) for c in ch}
    assert got[("plan", "plan_Studio", "description")][1].startswith("3 team seats. 30 store")
    assert got[("product", "prod_T", "headline")][1] == "Store scans for AI shoppers and teams and people"
    assert got[("plan", "plan_Team", "metadata.custom_cta")] == ("join", "subscribe")
    assert len(ch) == 3


def test_edits_whole_field_wins_and_ambiguity(fake):
    prod, plans = fake.products["prod_T"], _plans(fake)
    ch = ws.edits_to_fields([{"find": "Studio", "replace": "Studio (3 team seats)",
                              "target": {"field": "title"}}], prod, plans)
    assert [(c["id"], c["after"]) for c in ch] == [("plan_Studio", "Studio (3 team seats)")]
    with pytest.raises(ValueError, match="ambiguous"):
        ws.edits_to_fields([{"find": "Includes 3 team seats.", "replace": "x"}], prod, plans)
    ch = ws.edits_to_fields([{"find": "Includes 3 team seats.", "replace": "Includes 3 team seats (3 people).",
                              "target": {"id": "plan_Studio"}}], prod, plans)
    assert [c["id"] for c in ch] == ["plan_Studio"]
    ch = ws.edits_to_fields([{"find": "Includes 3 team seats.", "replace": "3 team seats.", "count": 2}],
                            prod, plans)
    assert sorted(c["id"] for c in ch) == ["plan_Studio", "plan_StudioAnnual"]
    with pytest.raises(ValueError, match="no editable"):
        ws.edits_to_fields([{"find": "not on the page", "replace": "x"}], prod, plans)


def test_edits_respect_whop_limits(fake):
    prod, plans = fake.products["prod_T"], _plans(fake)
    with pytest.raises(ValueError, match="80"):
        ws.edits_to_fields([{"find": "Studio", "replace": "S" * 81, "target": {"field": "title"}}], prod, plans)
    with pytest.raises(ValueError, match="CTA"):
        ws.edits_to_fields([{"find": "join", "replace": "join now please"}], prod, plans)


# -- apply / revert ------------------------------------------------------------------------------------

FIX = [{"find": "Studio", "replace": "Studio (3 team seats)", "target": {"field": "title"}},
       {"find": "Made for teams.", "replace": "Made for teams of up to 10."}]


def test_apply_dry_run_writes_nothing(whop, fake, ours):
    out = ws.apply_fix(FIX, whop=whop, ours_dir=ours)
    assert out["dry_run"] and len(out["changes"]) == 2
    assert fake.writes() == [] and not (ours / "applied.json").exists()


def test_apply_then_revert_restores(whop, fake, ours):
    before = copy.deepcopy(fake.variants)
    ws.apply_fix(FIX, dry_run=False, whop=whop, ours_dir=ours, label="seats-in-title")
    assert fake.variants["plan_Studio"]["title"] == "Studio (3 team seats)"
    assert fake.variants["plan_Team"]["description"].startswith("Made for teams of up to 10.")
    assert set(fake.writes()) == {("PATCH", "/variants/plan_Studio"), ("PATCH", "/variants/plan_Team")}
    log = json.loads((ours / "applied.json").read_text())
    assert log[0]["label"] == "seats-in-title" and log[0]["reverted_at"] is None
    with pytest.raises(RuntimeError, match="already applied"):
        ws.apply_fix(FIX, dry_run=False, whop=whop, ours_dir=ours)
    ws.revert_fix(whop=whop, ours_dir=ours)
    assert fake.variants == before
    assert json.loads((ours / "applied.json").read_text())[0]["reverted_at"]
    assert ws.revert_fix(whop=whop, ours_dir=ours) == {"reverted": None}


def test_revert_refuses_after_drift(whop, fake, ours):
    ws.apply_fix(FIX, dry_run=False, whop=whop, ours_dir=ours)
    fake.variants["plan_Studio"]["title"] = "Someone else's edit"
    n = len(fake.writes())
    with pytest.raises(RuntimeError, match="changed since"):
        ws.revert_fix(whop=whop, ours_dir=ours)
    assert len(fake.writes()) == n


def test_apply_metadata_keeps_other_keys(whop, fake, ours):
    fake.variants["plan_Team"]["metadata"] = {"custom_cta": "join", "note": "keep"}
    ws.apply_fix([{"find": "join", "replace": "subscribe"}], dry_run=False, whop=whop, ours_dir=ours)
    assert fake.variants["plan_Team"]["metadata"] == {"custom_cta": "subscribe", "note": "keep"}
    ws.revert_fix(whop=whop, ours_dir=ours)
    assert fake.variants["plan_Team"]["metadata"] == {"custom_cta": "join", "note": "keep"}


# -- duplicate plan + experiments ------------------------------------------------------------------------

def test_duplicate_plan_with_fix(whop, fake, ours):
    out = ws.duplicate_plan_with_fix("plan_Studio", [{"find": "Includes 3 team seats.",
                                                      "replace": "Includes 3 team seats (3 people)."}],
                                     whop=whop, ours_dir=ours)
    assert out["dry_run"] and fake.writes() == []
    assert out["body"]["renewal_price"] == 39.0 and out["body"]["billing_period"] == 30
    out = ws.duplicate_plan_with_fix("plan_Studio", [{"find": "Includes 3 team seats.",
                                                      "replace": "Includes 3 team seats (3 people)."}],
                                     dry_run=False, whop=whop, ours_dir=ours)
    new = fake.variants[out["plan_id"]]
    assert new["description"].endswith("(3 people).") and new["visibility"] == "hidden"
    assert new["renewal_price"] == 39.0 and new["product"]["id"] == "prod_T"
    assert fake.variants["plan_Studio"]["description"].endswith("Includes 3 team seats.")  # source untouched
    with pytest.raises(ValueError):  # a product-level edit cannot go on a plan copy
        ws.duplicate_plan_with_fix("plan_Studio", [{"find": "Store scans", "replace": "x"}], whop=whop)


def test_experiment_bodies():
    ab = ws.experiment_body("plan_A", "plan_B", flag_key="k", hypothesis="If we ...")
    assert ab["kind"] == "experiment" and ab["account_id"] == OURS
    assert ab["control"]["related_resource"] == {"object": "plan", "id": "plan_A"}
    assert ab["variants"] == [{"name": "treatment", "weight": 50,
                               "related_resource": {"object": "plan", "id": "plan_B"}}]
    ba = ws.experiment_body("plan_A", kind="beforeafter", flag_key="k2")
    assert ba["kind"] == "beforeafter" and "variants" not in ba and ba["targeting_rules"] == []
    assert ba["related_resource"] == {"object": "plan", "id": "plan_A"}
    with pytest.raises(ValueError):
        ws.experiment_body("plan_A", None)


def test_create_experiment_draft_only(whop, fake, ours):
    out = ws.create_experiment("plan_Studio", "plan_Team", whop=whop, ours_dir=ours, flag_key="k")
    assert out["dry_run"] and fake.writes() == []
    out = ws.create_experiment("plan_Studio", "plan_Team", dry_run=False, whop=whop, ours_dir=ours, flag_key="k")
    assert fake.writes() == [("POST", "/experiments")]
    assert out["experiment"]["status"] == "draft"
    assert json.loads((ours / "experiments.json").read_text())[0]["id"] == out["experiment"]["id"]
    fake.variants["plan_Other"] = {**fake.variants["plan_Team"], "id": "plan_Other", "account": {"id": OTHER}}
    with pytest.raises(ws.GuardError):
        ws.create_experiment("plan_Other", "plan_Team", dry_run=False, whop=whop, ours_dir=ours)


# -- store + variant products --------------------------------------------------------------------------------

def test_ensure_store_idempotent(whop, fake, tmp_path):
    d = tmp_path / "o"
    fake.products = {"prod_X": fake.products["prod_X"]}
    fake.variants = {}
    a = ws.ensure_store(whop, ours_dir=d)
    assert len(a["plan_ids"]) == len(ws.STORE_SPEC["plans"]) and a["visibility"] == "hidden"
    n = len(fake.writes())
    b = ws.ensure_store(whop, ours_dir=d)
    assert b["product_id"] == a["product_id"] and b["plan_ids"] == a["plan_ids"] and len(fake.writes()) == n
    (d / "store.json").unlink()  # lost state: found again by route, still no duplicate
    c = ws.ensure_store(whop, ours_dir=d)
    assert c["product_id"] == a["product_id"] and len(fake.writes()) == n


def test_store_spec_facts_are_computable():
    from bench.fixpass import catalog as C
    cat = {"products": [{"id": "p", **{k: ws.STORE_SPEC["product"][k] for k in ("title", "headline", "description")}}],
           "plans": [{"plan_id": p["title"], "product_id": "p", "plan_title": p["title"],
                      "description": p["description"], "price": p["renewal_price"], "billing": "renewal",
                      "billing_period_days": p["billing_period"]} for p in ws.STORE_SPEC["plans"]]}
    seats = {p["plan_title"]: C.seats(cat, p) for p in cat["plans"]}
    assert seats == {"Solo": 0, "Studio": 3, "Team": 10, "Studio Annual": 3}
    monthly3 = [p for p in cat["plans"] if C.period_months(p) == 1 and seats[p["plan_title"]] >= 3]
    assert min(monthly3, key=lambda p: p["price"])["plan_title"] == "Studio"  # the trap's answer


def test_variant_products_neutral_and_cleanup(whop, fake, ours):
    out = ws.make_variant_products("prod_T", {"fix": [{"find": "Made for teams.", "replace": "Made for teams of 10."}],
                                              "original": []}, whop=whop, ours_dir=ours)
    for name, rec in out.items():
        assert name not in rec["url"] and re.search(r"/lt-[0-9a-f]{8}$", rec["url"])
        p = fake.products[rec["product_id"]]
        assert p["visibility"] == "hidden" and p["title"] == "Legible for Teams" and name not in json.dumps(p)
        assert len(rec["plan_ids"]) == 4
    fix_team = fake.variants[out["fix"]["plan_ids"]["plan_Team"]]
    orig_team = fake.variants[out["original"]["plan_ids"]["plan_Team"]]
    assert fix_team["description"].startswith("Made for teams of 10.")
    assert orig_team["description"] == fake.variants["plan_Team"]["description"]
    assert fake.variants["plan_Team"]["description"].startswith("Made for teams. ")  # base untouched
    reg = json.loads((ours / "variants.json").read_text())
    assert set(reg) == {"fix", "original"}
    assert ws.delete_variant_products(whop=whop, ours_dir=ours) == {"fix": "deleted", "original": "deleted"}
    assert set(fake.products) == {"prod_T", "prod_X"}


def test_variant_products_refuse_bad_edit_before_creating(whop, fake, ours):
    with pytest.raises(ValueError):
        ws.make_variant_products("prod_T", {"v": [{"find": "nowhere", "replace": "x"}]}, whop=whop, ours_dir=ours)
    assert fake.writes() == []
    with pytest.raises(ws.GuardError):
        ws.make_variant_products("prod_X", {"v": []}, whop=whop, ours_dir=ours)


def test_guard_refuses_encoded_paths_and_protected_ids_in_bodies(whop, fake):
    """Codex review: an encoded id, an unlisted endpoint, or a body naming the real Legible product."""
    fake.products[ws.LEGIBLE_PRODUCT] = {"id": ws.LEGIBLE_PRODUCT, "account": {"id": OURS}}
    for path in ("/products/prod%5FgTDIOu9f9701J", "/products/../products/prod_T", "/products/prod_T?x=1",
                 "/memberships/mem_1", "/experiments/expt_1/end"):
        with pytest.raises(ws.GuardError):
            whop.write("PATCH", path, {"headline": "x"})
    body = ws.experiment_body(ws.LEGIBLE_PRODUCT, kind="beforeafter", related_object="product")
    with pytest.raises(ws.GuardError):
        whop.write("POST", "/experiments", body)
    with pytest.raises(ws.GuardError):
        whop.write("POST", "/variants", {"product_id": "prod_T", "title": "x",
                                         "metadata": {"copy_of": ws.LEGIBLE_PLAN}})
    fake.variants["plan_L"] = {"id": "plan_L", "product": {"id": ws.LEGIBLE_PRODUCT}, "account": {"id": OURS}}
    with pytest.raises(ws.GuardError):
        whop.write("PATCH", "/variants/plan_L", {"title": "x"})
    other = ws.experiment_body("prod_X", kind="beforeafter", related_object="product")
    with pytest.raises(ws.GuardError):
        whop.write("POST", "/experiments", other)
    assert fake.writes() == []


def test_guard_allows_experiment_on_our_product(whop, fake):
    body = ws.experiment_body("prod_T", kind="beforeafter", related_object="product")
    assert whop.write("POST", "/experiments", body)["status"] == "draft"
