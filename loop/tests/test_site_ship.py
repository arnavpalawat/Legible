"""The loop's whop.site ship path (loop/site_ship.py) and the owner's actions, on the fake engine + in-memory Whop."""

from __future__ import annotations

import json

import pytest

from loop import __main__ as cli
from loop import budget as B
from loop import events as EV
from loop import fakes, guardrails, site_ship
from loop.history import History
from loop.orchestrator import Config, Loop
from whopsite.client import GuardError
from whopsite.tests.fake_whop import CATALOG as WHOP_CATALOG
from whopsite.tests.fake_whop import OURS, THEIRS, FakeWhop, client, make_archive, make_source, site_files

FIND = "For small studios."  # the fake engine's demo-seats fix: + " Includes 3 team seats."
# The fake site's catalog (its Studio plan includes 3 team seats), plus the words of the fake engine's control.
SITE_CATALOG = {**WHOP_CATALOG, "products": [{**WHOP_CATALOG["products"][0],
                                              "description": "Store scans for teams. Shared design files."}]}


@pytest.fixture(autouse=True)
def local_guardrails(monkeypatch):
    monkeypatch.setattr(guardrails, "_fixpass_checks", lambda: None)


@pytest.fixture
def fake():
    f = FakeWhop()
    f.add_app("app_ours1", OURS, archive=make_archive(site_files(FIND)), source=make_source(FIND))
    f.add_app("app_theirs1", THEIRS, archive=make_archive(site_files(FIND)))
    return f


def url(fake, app="app_ours1"):
    return fake.apps[app]["base_url"] + "/"


def live(fake, app="app_ours1"):
    return fake.apps[app]["production_web_build"]["id"]


class SiteEngine(fakes.FakeEngine):
    """The fake engine on the fake whop.site: its page and catalog (the Studio plan includes 3 team seats)."""

    def __init__(self, out, fake, app):
        super().__init__(out)
        self.fake, self.app = fake, app

    def catalog(self, store_url: str) -> dict:
        return SITE_CATALOG

    def page_files(self, store_url: str) -> dict[str, bytes]:
        return {"index.html": self.fake.page(self.app).encode()}


def run(fake, out, app="app_ours1", **cfg):
    cfg.setdefault("ship", True)
    engine = SiteEngine(out, fake, app)
    loop = Loop(Config(url=url(fake, app), out_dir=out, dry_run=True, max_rounds=3, **cfg), engine,
                fakes.FakeCritic(), fakes.FakeScanner(), B.Budget(usd_limit=50.0),
                site_client=client(fake), site_log=out / "ships.json")
    return loop, engine, loop.run()


def events(out, type_):
    return [e["payload"] for e in EV.read(out / EV.FILENAME) if e["type"] == type_]


# -- the ship path --------------------------------------------------------------------------------------

def test_whop_site_url_ships_a_draft_build_and_the_owner_s_patch(fake, tmp_path):
    before = live(fake)
    loop, engine, t = run(fake, tmp_path)
    assert not any(c.startswith("ship:") for c in engine.calls)  # not the fix pass's product-text ship
    sh = t["shipped"][-1]
    assert sh["kind"] == "whopsite" and sh["task_ids"] == ["demo-seats"]
    patch = json.loads((tmp_path / site_ship.PATCH_JSON).read_text())
    assert patch["status"] == "draft" and patch["promoted"] is False
    assert patch["app_id"] == "app_ours1" and patch["before_build_id"] == before
    assert patch["draft_build_id"] in fake.builds and fake.builds[patch["draft_build_id"]]["status"] == "draft"
    assert live(fake) == before and "Includes 3 team seats." not in fake.page("app_ours1")  # live site unchanged
    assert patch["edits"] == [{"find": FIND, "replace": FIND + " Includes 3 team seats."}]
    assert patch["fixes"][0]["task_id"] == "demo-seats" and patch["fixes"][0]["evidence"]["counts"]["fix"]
    assert "python -m loop accept" in patch["how_to"]["accept"] and "undo" in patch["how_to"]
    diff = (tmp_path / site_ship.PATCH_DIFF).read_text()
    assert "+className:`mt-1`,children:`" + FIND + " Includes 3 team seats.`}" in diff
    assert patch["draft_build_id"] in diff.splitlines()[1]
    res = events(tmp_path, "ship.result")[-1]
    assert res["target"] == "whopsite" and res["status"] == "draft" and res["build_id"] == patch["draft_build_id"]
    assert res["patch_path"].endswith(site_ship.PATCH_JSON)
    assert not any(p.endswith("/promote") for _, p in fake.writes())


def test_promote_only_with_the_flag(fake, tmp_path):
    before = live(fake)
    _, _, t = run(fake, tmp_path / "a", ship_promote=True)
    patch = json.loads((tmp_path / "a" / site_ship.PATCH_JSON).read_text())
    assert patch["status"] == "live" and patch["promoted"] and live(fake) == patch["draft_build_id"]
    assert "Includes 3 team seats." in fake.page("app_ours1")
    site_ship.undo(tmp_path / "a", client=client(fake), log_path=tmp_path / "a" / "ships.json")
    assert live(fake) == before


def test_an_app_the_key_does_not_own_is_refused(fake, tmp_path):
    _, _, t = run(fake, tmp_path, app="app_theirs1")
    patch = json.loads((tmp_path / site_ship.PATCH_JSON).read_text())
    assert patch["status"] == "refused" and "only the store's owner" in patch["problems"][0]
    assert patch["draft_build_id"] is None and fake.writes() == []
    assert events(tmp_path, "ship.result")[-1]["status"] == "refused"


def test_any_other_whop_site_resolves_to_nothing(fake):
    with pytest.raises(GuardError):
        client(fake).app_for_url("https://designforge-pro.whop.site/")


@pytest.mark.parametrize("cfg", [{"skip_confirm": True}, {"relaxed_guardrails": True}])
def test_unconfirmed_or_guardrail_overridden_runs_never_ship(fake, tmp_path, cfg):
    run(fake, tmp_path, **cfg)
    assert fake.writes() == [] and not (tmp_path / site_ship.PATCH_JSON).exists()


def test_ship_refuses_unconfirmed_or_overridden_fixes_whatever_the_caller(fake, tmp_path):
    for bad in ({"confirmed": False}, {"guardrails": "overridden"}):
        fx = [{"task_id": "t", "patch": [{"find": FIND, "replace": FIND + " Includes 3 team seats."}], **bad}]
        r = site_ship.ship(url(fake), fx, catalog=SITE_CATALOG, out_dir=tmp_path, client=client(fake),
                           log_path=tmp_path / "ships.json")
        assert r["status"] == "refused" and r["problems"]
    assert fake.writes() == []


def test_cli_refuses_ship_promote_alone_and_the_old_combinations():
    with pytest.raises(SystemExit):
        cli.parse_args(["--url", "https://x.whop.site/", "--out", "/tmp/o", "--ship-promote"])
    for bad in ("--skip-confirm", "--relaxed-guardrails"):
        with pytest.raises(SystemExit):
            cli.parse_args(["--url", "https://x.whop.site/", "--out", "/tmp/o", "--ship", "--ship-promote", bad])


def test_cli_ship_refuses_a_dry_run_or_overridden_trajectory(fake, tmp_path, capsys):
    run(fake, tmp_path, ship=False)
    assert cli.main(["ship", str(tmp_path)]) == 2
    assert "dry-run" in capsys.readouterr().err
    t = json.loads((tmp_path / "trajectory.json").read_text())
    t["config"]["dry_run"] = False
    t["history"]["accepted"][0]["guardrails"] = "overridden"
    (tmp_path / "trajectory.json").write_text(json.dumps(t))
    assert cli.main(["ship", str(tmp_path)]) == 2
    assert "never ships" in capsys.readouterr().err
    assert fake.writes() == []


def test_non_whop_site_urls_keep_the_fix_pass_ship(fake, tmp_path):
    engine = fakes.FakeEngine(tmp_path)
    loop = Loop(Config(url="https://whop.com/momentum-labs-57cd/legible/", out_dir=tmp_path, dry_run=True, ship=True),
                engine, fakes.FakeCritic(), fakes.FakeScanner(), B.Budget(usd_limit=50.0), site_client=client(fake))
    loop.run()
    assert [c for c in engine.calls if c.startswith("ship")] == ["ship:demo-seats"] and fake.writes() == []


def test_seeded_copies_never_ship_to_a_site():
    from loop import seeded

    sid = next(iter(seeded.SPECS))
    assert not site_ship.applies(seeded.spec(sid)["seeded_url"])
    assert site_ship.applies("https://legible-test-20261212.whop.site/")
    assert not site_ship.applies("https://whop.com/x/")


# -- the owner's actions ---------------------------------------------------------------------------------

def test_accept_promotes_exactly_the_run_s_draft_then_undo(fake, tmp_path):
    before = live(fake)
    run(fake, tmp_path)
    kw = {"client": client(fake), "log_path": tmp_path / "ships.json"}
    draft = json.loads((tmp_path / site_ship.PATCH_JSON).read_text())["draft_build_id"]
    n_builds = len(fake.builds)
    a = site_ship.accept(tmp_path, **kw)
    assert a["status"] == "live" and a["build_id"] == draft and live(fake) == draft
    assert "Includes 3 team seats." in fake.page("app_ours1") and len(fake.builds) == n_builds
    patch = json.loads((tmp_path / site_ship.PATCH_JSON).read_text())
    assert patch["promoted"] and patch["actions"][-1]["action"] == "accept"
    assert events(tmp_path, "site.accept")[-1]["build_id"] == draft
    u = site_ship.undo(tmp_path, **kw)
    assert u["status"] == "rolled_back" and live(fake) == before
    assert "Includes 3 team seats." not in fake.page("app_ours1")
    with pytest.raises(ValueError, match="not the latest live change"):
        site_ship.undo(tmp_path, **kw)


def test_history_and_revert_by_out_dir(fake, tmp_path):
    original = live(fake)
    run(fake, tmp_path)
    kw = {"client": client(fake), "log_path": tmp_path / "ships.json"}
    site_ship.accept(tmp_path, **kw)
    h = site_ship.history(str(tmp_path), **kw)
    rows = {b["build_id"]: b for b in h["builds"]}
    draft = json.loads((tmp_path / site_ship.PATCH_JSON).read_text())["draft_build_id"]
    assert rows[draft]["is_live"] and rows[draft]["this_run"] and rows[original]["before_this_run"]
    assert rows[original]["summary"] == "not from Legible"
    r = site_ship.revert(str(tmp_path), original, **kw)
    assert r["status"] == "live" and live(fake) == original
    assert events(tmp_path, "site.revert")[-1]["build_id"] == original
    with pytest.raises(GuardError):  # a build of another company's app
        site_ship.revert("app_theirs1", live(fake, "app_theirs1"), **kw)


def test_accept_needs_a_draft(fake, tmp_path):
    run(fake, tmp_path, app="app_theirs1")  # refused: no build
    with pytest.raises(ValueError, match="no draft build"):
        site_ship.accept(tmp_path, client=client(fake), log_path=tmp_path / "ships.json")
    with pytest.raises(FileNotFoundError):
        site_ship.accept(tmp_path / "nothing", client=client(fake))


def test_fixes_from_history_carries_the_evidence():
    h = History()
    h.add_task("t1", {"runs": 20, "failures": 9, "failure_rate": 0.45})
    h.record({"round": 1, "task_id": "t1", "outcome": "accepted",
              "decision": {"counts": {"original": [20, 45], "fix": [3, 45]}, "checks": {"p": 0.001}},
              "prereg": {"sha256": "ab"}})
    h.accept("t1", 1, [{"find": "a", "replace": "a b"}])
    f = site_ship.fixes_from_history(h)[0]
    assert f["evidence"]["counts"]["fix"] == [3, 45] and f["evidence"]["screen"]["failure_rate"] == 0.45
    assert f["evidence"]["prereg_sha256"] == "ab" and f["confirmed"] is True
