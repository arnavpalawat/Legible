from __future__ import annotations

import io
import json
import zipfile

import pytest

from loop import guardrails
from whopsite import edit
from whopsite.client import GuardError
from whopsite.tests.fake_whop import (CATALOG, DESC, OURS, THEIRS, FakeWhop, client, make_archive, make_source,
                                      site_files)

FIX = [{"find": DESC, "replace": DESC + " Includes 3 team seats.", "count": 2}]


@pytest.fixture(autouse=True)
def local_guardrails(monkeypatch):
    monkeypatch.setattr(guardrails, "_fixpass_checks", lambda: None)  # same checks on every branch


@pytest.fixture
def fake():
    f = FakeWhop()
    f.add_app("app_ours1", OURS, archive=make_archive(site_files()), source=make_source())
    f.add_app("app_theirs1", THEIRS, archive=make_archive(site_files()))
    return f


@pytest.fixture
def log(tmp_path):
    return tmp_path / "ships.json"


def ship(fake, log, edits=FIX, **kw):
    kw.setdefault("catalog", CATALOG)
    return edit.ship_fix("app_ours1", edits, client=client(fake), log_path=log, **kw)


def build_files(fake, build_id):
    data = fake.blobs[fake.builds[build_id]["file_url"]]
    return edit.read_archive(data)


# -- dry run --------------------------------------------------------------------------------------------

def test_dry_run_is_the_default_and_writes_nothing(fake, log):
    r = ship(fake, log)
    assert r["status"] == "dry_run" and fake.writes() == [] and not log.exists()
    assert r["source_synced"] is True
    # the edited route chunk and the index chunk that names it both get new names (immutable caching)
    assert set(r["renames"]) == {"client/assets/routes-DmNbU88p.js", "client/assets/index-C9NWrkvh.js"}
    assert "server/assets/_tanstack-start-manifest_v-BJBi71-O.js" in r["changed_files"]


# -- draft, promote, verify, roll back ----------------------------------------------------------------

def test_draft_ship_uploads_a_build_but_leaves_the_site_alone(fake, log):
    before = fake.apps["app_ours1"]["production_web_build"]["id"]
    r = ship(fake, log, dry_run=False)
    assert r["status"] == "draft" and r["before_build_id"] == before and r["after_build_id"]
    assert fake.apps["app_ours1"]["production_web_build"]["id"] == before
    assert DESC + " Includes" not in fake.page("app_ours1")
    assert not any(p.endswith("/promote") for _, p in fake.writes())
    entry = json.loads(log.read_text())[-1]
    assert entry["before_build_id"] == before and entry["after_build_id"] == r["after_build_id"]


def test_promoted_build_is_consistent_and_keeps_checkout(fake, log):
    r = ship(fake, log, dry_run=False, promote=True)
    assert r["status"] == "live" and r["verify"] == []
    assert "Includes 3 team seats." in fake.page("app_ours1")
    manifest, files = build_files(fake, r["after_build_id"])
    names = set(files)
    for old, new in r["renames"].items():
        assert old not in names and new in names
        for d in files.values():  # no file still points at an old client name
            assert old.rsplit("/", 1)[1].encode() not in d
    assert manifest["client"] == sorted(n.removeprefix("client/") for n in names if n.startswith("client/"))
    assert files["client/img/hero.png"] == site_files()["client/img/hero.png"]  # binaries untouched
    assert edit.protected_counts(files) == edit.protected_counts(site_files())
    src = zipfile.ZipFile(io.BytesIO(fake.blobs[fake.builds[r["after_build_id"]]["source_url"]]))
    assert "Includes 3 team seats." in src.read("src/routes/index.tsx").decode()


def test_rollback_puts_back_the_previous_build(fake, log):
    before = fake.apps["app_ours1"]["production_web_build"]["id"]
    ship(fake, log, dry_run=False, promote=True)
    rb = edit.rollback("app_ours1", client=client(fake), log_path=log)
    assert rb["rolled_back"] == before and rb["served"]["ok"]
    assert fake.apps["app_ours1"]["production_web_build"]["id"] == before
    assert "Includes 3 team seats." not in fake.page("app_ours1")
    entry = json.loads(log.read_text())[-1]
    assert entry["status"] == "rolled_back" and entry["rolled_back_at"]
    assert edit.rollback("app_ours1", client=client(fake), log_path=log)["rolled_back"] is None


def test_rollback_refuses_when_someone_changed_the_site_since(fake, log):
    ship(fake, log, dry_run=False, promote=True)
    w = client(fake)
    other = w.create_build("app_ours1", make_archive(site_files("A creator's own new text.")))
    w.promote("app_ours1", other["id"])
    with pytest.raises(GuardError, match="pass build_id"):
        edit.rollback("app_ours1", client=w, log_path=log)
    before = json.loads(log.read_text())[-1]["before_build_id"]
    assert edit.rollback("app_ours1", before, client=w, log_path=log)["rolled_back"] == before


def test_a_new_ship_refuses_when_the_site_drifted_from_the_last_one(fake, log):
    ship(fake, log, dry_run=False, promote=True)
    w = client(fake)
    other = w.create_build("app_ours1", make_archive(site_files(DESC)))
    w.promote("app_ours1", other["id"])
    with pytest.raises(GuardError, match="changed since"):
        ship(fake, log, dry_run=False)


def test_verify_failure_rolls_back_automatically(fake, log):
    before = fake.apps["app_ours1"]["production_web_build"]["id"]
    fake.stale_edge = True  # the edge keeps serving the old build: verification can never pass
    r = ship(fake, log, dry_run=False, promote=True, verify_timeout=0)
    assert r["status"] == "rolled_back_verify_failed" and r["verify"]
    assert fake.apps["app_ours1"]["production_web_build"]["id"] == before
    assert json.loads(log.read_text())[-1]["rolled_back_at"]


def test_log_is_written_before_the_upload(fake, log, monkeypatch):
    w = client(fake)

    def boom(*a, **k):
        assert json.loads(log.read_text())[-1]["status"] == "uploading"
        raise RuntimeError("network down")

    monkeypatch.setattr(w, "create_build", boom)
    with pytest.raises(RuntimeError):
        edit.ship_fix("app_ours1", FIX, catalog=CATALOG, client=w, log_path=log, dry_run=False)


# -- refusals -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("edits, why", [
    ([{"find": DESC, "replace": DESC + " Built for AI agents."}], "agents"),
    ([{"find": "$39 / month", "replace": "$29 / month"}], "protected"),
    ([{"find": DESC, "replace": DESC + " Includes 10 team seats."}], "catalog does not say"),
    ([{"find": DESC, "replace": DESC + " <span hidden>x</span>"}], "markup"),
    ([{"find": "Buy now", "replace": "Buy now at https://evil.example"}], "protected"),
])
def test_guardrail_refusals_write_nothing(fake, log, edits, why):
    with pytest.raises(edit.PatchRefused) as e:
        ship(fake, log, edits, dry_run=False, promote=True)
    assert any(why in p for p in e.value.problems), e.value.problems
    assert fake.writes() == []


def test_text_that_could_break_out_of_a_js_string_is_refused(fake, log):
    bad = [{"find": DESC, "replace": DESC + " Seats` + fetch(`x"}]
    with pytest.raises(edit.PatchRefused):
        ship(fake, log, bad, dry_run=False)
    assert fake.writes() == []


def test_find_used_as_code_or_attribute_in_a_bundle_is_refused(fake, log):
    fake.add_app("app_ours2", OURS, archive=make_archive(site_files(extra_client_js='var t={title:`Studio`};')))
    with pytest.raises(edit.PatchRefused) as e:
        edit.ship_fix("app_ours2", [{"find": "Studio", "replace": "Studio plan"}], catalog=CATALOG,
                      client=client(fake), log_path=log)
    assert any("Studio" in p for p in e.value.problems)


def test_count_mismatch_is_refused(fake, log):
    with pytest.raises(edit.PatchRefused, match="expected 5"):
        ship(fake, log, [{**FIX[0], "count": 5}])


def test_another_companys_site_is_refused_before_any_download(fake, log):
    w = client(fake)
    with pytest.raises(GuardError, match="allowlist"):
        edit.ship_fix("app_theirs1", FIX, catalog=CATALOG, client=w, log_path=log, dry_run=False, promote=True)
    assert fake.writes() == [] and not any("s3.test" in u for _, u, _, _ in fake.calls)


def test_explicit_allowlist_can_widen_but_default_is_only_our_company(fake, log):
    w = client(fake, allowed_companies=[OURS, THEIRS])
    assert edit.ship_fix("app_theirs1", FIX, catalog=CATALOG, client=w, log_path=log)["status"] == "dry_run"


# -- archives, source, renaming -------------------------------------------------------------------------

def test_read_archive_rejects_unsafe_or_unlisted_paths():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("manifest.json", json.dumps({"version": 1, "entry": None, "server": [], "client": ["../x.js"]}))
        z.writestr("client/../x.js", "x")
    with pytest.raises(ValueError, match="unsafe"):
        edit.read_archive(buf.getvalue())
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("manifest.json", json.dumps({"version": 1, "entry": None, "server": [], "client": []}))
        z.writestr("client/sneaky.js", "x")
    with pytest.raises(ValueError, match="does not list"):
        edit.read_archive(buf.getvalue())


def test_source_left_unsynced_when_counts_disagree(fake, log):
    fake.add_app("app_ours3", OURS, archive=make_archive(site_files()), source=make_source(DESC + " " + DESC))
    r = edit.ship_fix("app_ours3", FIX, catalog=CATALOG, client=client(fake), log_path=log)
    assert r["source_synced"] is False and r["source_report"][0]["in_source"] == 2


def test_rename_handles_reference_cycles():
    before = {"client/a-AAAAAAAA.js": b'import"./b-BBBBBBBB.js";x',
              "client/b-BBBBBBBB.js": b'import"./a-AAAAAAAA.js";y',
              "client/c-CCCCCCCC.js": b"unrelated"}
    after = {**before, "client/a-AAAAAAAA.js": b'import"./b-BBBBBBBB.js";X'}
    man = {"version": 1, "entry": None, "server": [], "client": [n.removeprefix("client/") for n in before]}
    m, files, renames = edit.rename_changed_assets(man, before, after, b"seed")
    assert set(renames) == {"client/a-AAAAAAAA.js", "client/b-BBBBBBBB.js"}
    a, b = renames["client/a-AAAAAAAA.js"], renames["client/b-BBBBBBBB.js"]
    assert b.rsplit("/", 1)[1].encode() in files[a] and a.rsplit("/", 1)[1].encode() in files[b]
    assert files["client/c-CCCCCCCC.js"] == b"unrelated"


@pytest.mark.parametrize("js, ok", [
    ("(0,t.jsx)(`p`,{children:`Team plan`})", True),
    ('x={label:"Team plan"},y', True),
    ("var Team plan=1;", False),             # identifier, not a string
    ('f("a")+Team plan+"b"', False),          # code between two strings
    ("`a${Team plan}b`", False),              # inside a template expression
    ('x="esc\\"Team plan"', False),           # escaped quote before the match
])
def test_string_literal_heuristic(js, ok):
    probs = edit.check_code_safety([{"find": "Team plan", "replace": "Team plan, 10 seats"}], {"a.js": js.encode()})
    assert (probs == []) is ok, probs
