"""The store owner's actions on a whop.site app: find the app for a URL, accept a draft, version history,
revert to an earlier build. All on the in-memory Whop."""

from __future__ import annotations

import json

import pytest

from loop import guardrails
from whopsite import edit
from whopsite.client import GuardError
from whopsite.tests.fake_whop import (CATALOG, DESC, OURS, THEIRS, FakeWhop, client, make_archive, make_source,
                                      site_files)

FIX = [{"find": DESC, "replace": DESC + " Includes 3 team seats.", "count": 2}]


@pytest.fixture(autouse=True)
def local_guardrails(monkeypatch):
    monkeypatch.setattr(guardrails, "_fixpass_checks", lambda: None)


@pytest.fixture
def fake():
    f = FakeWhop()
    f.add_app("app_ours1", OURS, archive=make_archive(site_files()), source=make_source())
    f.add_app("app_theirs1", THEIRS, archive=make_archive(site_files()))
    return f


@pytest.fixture
def log(tmp_path):
    return tmp_path / "ships.json"


def draft(fake, log):
    return edit.ship_fix("app_ours1", FIX, catalog=CATALOG, client=client(fake), log_path=log, dry_run=False)


def live(fake):
    return fake.apps["app_ours1"]["production_web_build"]["id"]


# -- URL -> app -------------------------------------------------------------------------------------

def test_app_for_url_finds_only_the_key_company_s_sites(fake):
    w = client(fake)
    url = fake.apps["app_ours1"]["base_url"] + "/pricing?x=1"
    assert w.app_for_url(url)["id"] == "app_ours1"
    with pytest.raises(GuardError, match="only the store's owner"):
        w.app_for_url(fake.apps["app_theirs1"]["base_url"])
    with pytest.raises(GuardError):
        w.app_for_url("https://designforge-pro.whop.site/")
    assert fake.writes() == []


# -- the diff ---------------------------------------------------------------------------------------

def test_ship_returns_a_readable_diff_of_every_changed_served_file(fake, log):
    r = draft(fake, log)
    d = r["diff"]
    assert "\n-className:`mt-1`,children:`" + DESC + "`}\n" in d
    assert "\n+className:`mt-1`,children:`" + DESC + " Includes 3 team seats.`}\n" in d
    for old, new in r["renames"].items():  # a renamed client file is diffed against its old name
        assert f"--- a/{old}" in d and f"+++ b/{new}" in d
    assert "server/assets/routes-BCAypH0f.js" in d
    assert max(len(line) for line in d.splitlines()) < 400  # minified bundles are split into pieces
    assert "diff" not in json.loads(log.read_text())[-1]  # the log stays small


# -- accept a draft -----------------------------------------------------------------------------------

def test_accept_promotes_the_exact_draft_and_verifies_it(fake, log):
    r = draft(fake, log)
    before = live(fake)
    n_builds = len(fake.builds)
    a = edit.accept_draft("app_ours1", r["after_build_id"], client=client(fake), log_path=log)
    assert a["status"] == "live" and a["kind"] == "accept" and a["before_build_id"] == before
    assert live(fake) == r["after_build_id"] and "Includes 3 team seats." in fake.page("app_ours1")
    assert len(fake.builds) == n_builds  # no new build: accept never re-patches
    assert [p for _, p in fake.writes()].count(f"/api/v1/app_builds/{r['after_build_id']}/promote") == 1
    # undo = rollback of the accept
    rb = edit.rollback("app_ours1", client=client(fake), log_path=log)
    assert rb["rolled_back"] == before and "Includes 3 team seats." not in fake.page("app_ours1")


def test_accept_refuses_builds_it_did_not_draft_and_drifted_sites(fake, log):
    w = client(fake)
    with pytest.raises(GuardError, match="not a draft"):
        edit.accept_draft("app_ours1", live(fake), client=w, log_path=log)
    r = draft(fake, log)
    other = w.create_build("app_ours1", make_archive(site_files("A creator's own new text.")))
    w.promote("app_ours1", other["id"])  # the owner changed the site after the draft
    n = len(fake.writes())
    with pytest.raises(GuardError, match="make a new draft"):
        edit.accept_draft("app_ours1", r["after_build_id"], client=w, log_path=log)
    assert len(fake.writes()) == n


def test_accept_refuses_another_company_s_app(fake, log):
    r = draft(fake, log)
    entries = json.loads(log.read_text())
    entries[-1]["app_id"] = "app_theirs1"  # even a forged log entry cannot point accept at their store
    log.write_text(json.dumps(entries))
    with pytest.raises(GuardError, match="allowlist"):
        edit.accept_draft("app_theirs1", r["after_build_id"], client=client(fake), log_path=log)
    assert not any(p.endswith("/promote") for _, p in fake.writes())


def test_accept_rolls_back_when_the_live_check_fails(fake, log):
    r = draft(fake, log)
    before = live(fake)
    fake.stale_edge = True
    a = edit.accept_draft("app_ours1", r["after_build_id"], client=client(fake), log_path=log, verify_timeout=0)
    assert a["status"] == "rolled_back_verify_failed" and live(fake) == before


def test_accept_is_logged_before_the_promote(fake, log, monkeypatch):
    r = draft(fake, log)
    w = client(fake)
    seen = []
    real = w.promote

    def spy(app_id, build_id):
        seen.append(json.loads(log.read_text())[-1])
        return real(app_id, build_id)

    monkeypatch.setattr(w, "promote", spy)
    edit.accept_draft("app_ours1", r["after_build_id"], client=w, log_path=log)
    assert seen[0]["kind"] == "accept" and seen[0]["status"] == "promoting"


# -- history and revert -------------------------------------------------------------------------------

def test_history_joins_whop_builds_with_the_log(fake, log):
    original = live(fake)
    r = draft(fake, log)
    edit.accept_draft("app_ours1", r["after_build_id"], client=client(fake), log_path=log)
    h = edit.history("app_ours1", client=client(fake), log_path=log)
    assert h["live_build_id"] == r["after_build_id"]
    rows = {b["build_id"]: b for b in h["builds"]}
    assert rows[r["after_build_id"]]["is_live"] and rows[r["after_build_id"]]["from_legible"]
    assert rows[r["after_build_id"]]["fixes"] == [{"find": FIX[0]["find"], "replace": FIX[0]["replace"]}]
    assert rows[r["after_build_id"]]["last_live_at"]
    assert rows[original]["summary"] == "not from Legible" and rows[original]["can_revert"]
    assert not rows[r["after_build_id"]]["can_revert"]
    with pytest.raises(GuardError):
        edit.history("app_theirs1", client=client(fake), log_path=log)


def test_revert_to_the_original_build_and_undo_it(fake, log):
    original = live(fake)
    r = draft(fake, log)
    edit.accept_draft("app_ours1", r["after_build_id"], client=client(fake), log_path=log)
    rv = edit.revert_to("app_ours1", original, client=client(fake), log_path=log)
    assert rv["status"] == "live" and rv["kind"] == "revert" and rv["before_build_id"] == r["after_build_id"]
    assert live(fake) == original and "Includes 3 team seats." not in fake.page("app_ours1")
    # the draft can be accepted again after a revert to the build it was made from
    a = edit.accept_draft("app_ours1", r["after_build_id"], client=client(fake), log_path=log)
    assert a["status"] == "live" and "Includes 3 team seats." in fake.page("app_ours1")
    assert edit.revert_to("app_ours1", r["after_build_id"], client=client(fake), log_path=log)["status"] == "already_live"


def test_revert_refuses_drafts_rejected_other_apps_and_other_companies(fake, log):
    r = draft(fake, log)
    w = client(fake)
    with pytest.raises(GuardError, match="'draft'"):
        edit.revert_to("app_ours1", r["after_build_id"], client=w, log_path=log)
    fake.builds[r["after_build_id"]]["status"] = "rejected"
    with pytest.raises(GuardError, match="'rejected'"):
        edit.revert_to("app_ours1", r["after_build_id"], client=w, log_path=log)
    fake.add_app("app_ours2", OURS, archive=make_archive(site_files()))
    other_app_build = fake.apps["app_ours2"]["production_web_build"]["id"]
    with pytest.raises(GuardError, match="not a web build"):
        edit.revert_to("app_ours1", other_app_build, client=w, log_path=log)
    theirs = fake.apps["app_theirs1"]["production_web_build"]["id"]
    with pytest.raises(GuardError, match="allowlist"):
        edit.revert_to("app_theirs1", theirs, client=w, log_path=log)
    assert not any(p.endswith("/promote") for _, p in fake.writes())


def test_revert_rolls_back_when_the_edge_never_serves_it(fake, log):
    original = live(fake)
    r = draft(fake, log)
    edit.accept_draft("app_ours1", r["after_build_id"], client=client(fake), log_path=log)
    fake.stale_edge = True
    rv = edit.revert_to("app_ours1", original, client=client(fake), log_path=log, verify_timeout=0)
    assert rv["status"] == "rolled_back_verify_failed" and live(fake) == r["after_build_id"]
