"""The local owner API (loop/owner_api.py) over real HTTP on 127.0.0.1, against the in-memory Whop."""

from __future__ import annotations

import http.client
import json
from pathlib import Path

import pytest

from loop import guardrails, owner_api, site_ship
from loop.tests.test_site_ship import FIND, run
from whopsite.tests.fake_whop import OURS, THEIRS, FakeWhop, client, make_archive, make_source, site_files


@pytest.fixture(autouse=True)
def local_guardrails(monkeypatch):
    monkeypatch.setattr(guardrails, "_fixpass_checks", lambda: None)


@pytest.fixture
def fake():
    f = FakeWhop()
    f.add_app("app_ours1", OURS, archive=make_archive(site_files(FIND)), source=make_source(FIND))
    f.add_app("app_theirs1", THEIRS, archive=make_archive(site_files(FIND)))
    return f


@pytest.fixture
def api(fake, tmp_path):
    runs = tmp_path / "runs"
    run(fake, runs / "store-a")  # a finished run with a draft build of app_ours1
    log = runs / "store-a" / "ships.json"
    a = owner_api.OwnerAPI(runs, client=client(fake), log_path=log,
                           fetch=lambda url: fake(  # the public page, through the fake edge
                               "GET", url, {}, None))
    httpd = owner_api.serve(a, 0)
    yield httpd.server_address[1], fake
    httpd.shutdown()


def call(port, method, path, body=None, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    h = {"Host": f"127.0.0.1:{port}"}
    if method == "POST":
        h.update({"Content-Type": "application/json", "X-Legible-Owner": "1"})
    h.update(headers or {})
    c.request(method, path, body=json.dumps(body).encode() if body is not None else None, headers=h)
    r = c.getresponse()
    raw = r.read()
    try:
        data = json.loads(raw)
    except ValueError:
        data = raw.decode()
    return r.status, dict(r.getheaders()), data


def live(fake):
    return fake.apps["app_ours1"]["production_web_build"]["id"]


def test_runs_patch_diff_and_live(api):
    port, fake = api
    st, _, runs = call(port, "GET", "/runs")
    assert st == 200 and runs[0]["id"] == "store-a" and runs[0]["status"] == "draft"
    st, _, patch = call(port, "GET", "/runs/store-a")
    assert st == 200 and patch["edits"][0]["find"] == FIND
    st, _, diff = call(port, "GET", "/runs/store-a/diff")
    assert st == 200 and "Includes 3 team seats." in diff
    st, _, lv = call(port, "GET", "/runs/store-a/live")
    assert st == 200 and lv["fix_live"] is False and lv["served_build"] == patch["before_build_id"]


def test_accept_then_live_then_history_then_revert_then_undo_refused(api):
    port, fake = api
    original = live(fake)
    st, _, a = call(port, "POST", "/runs/store-a/accept", {})
    assert st == 200 and a["status"] == "live"
    st, _, lv = call(port, "GET", "/runs/store-a/live")
    assert lv["fix_live"] and lv["served_build"] == a["build_id"] and "Includes 3 team seats." in lv["fixes"][0]["excerpt"]
    st, _, h = call(port, "GET", "/runs/store-a/history")
    rows = {b["build_id"]: b for b in h["builds"]}
    assert st == 200 and rows[a["build_id"]]["is_live"] and rows[original]["can_revert"]
    st, _, r = call(port, "POST", "/runs/store-a/revert", {"build_id": original})
    assert st == 200 and r["status"] == "live" and live(fake) == original
    st, _, u = call(port, "POST", "/runs/store-a/undo", {})
    assert st == 400 and "not the latest live change" in u["error"]


def test_accept_and_undo(api):
    port, fake = api
    original = live(fake)
    assert call(port, "POST", "/runs/store-a/accept", {})[0] == 200
    st, _, u = call(port, "POST", "/runs/store-a/undo", {})
    assert st == 200 and u["status"] == "rolled_back" and live(fake) == original


def test_posts_need_the_owner_header_json_and_a_local_origin(api):
    port, fake = api
    st, _, _ = call(port, "POST", "/runs/store-a/accept", {}, {"X-Legible-Owner": "0"})
    assert st == 403
    st, _, _ = call(port, "POST", "/runs/store-a/accept", {}, {"Content-Type": "text/plain"})
    assert st == 403
    st, _, _ = call(port, "POST", "/runs/store-a/accept", {}, {"Origin": "https://evil.example"})
    assert st == 403
    st, _, _ = call(port, "GET", "/runs", headers={"Host": "evil.example"})  # DNS rebinding
    assert st == 403
    st, _, _ = call(port, "OPTIONS", "/runs/store-a/accept", headers={"Origin": "https://evil.example"})
    assert st == 403
    st, hdr, _ = call(port, "OPTIONS", "/runs/store-a/accept", headers={"Origin": "http://localhost:3000"})
    assert st == 204 and hdr["Access-Control-Allow-Origin"] == "http://localhost:3000"
    assert not any(p.endswith("/promote") for _, p in fake.writes())


def test_bad_run_ids_and_build_ids(api):
    port, fake = api
    assert call(port, "GET", "/runs/..%2F..%2Fetc")[0] == 404
    assert call(port, "GET", "/runs/nope")[0] == 404
    st, _, r = call(port, "POST", "/runs/store-a/revert", {"build_id": "../x"})
    assert st == 400
    theirs = fake.apps["app_theirs1"]["production_web_build"]["id"]
    st, _, r = call(port, "POST", "/runs/store-a/revert", {"build_id": theirs})
    assert st == 409 and "not a web build" in r["error"]


def test_binds_localhost_only():
    httpd = owner_api.serve(owner_api.OwnerAPI(Path("/nonexistent")), 0)
    try:
        assert httpd.server_address[0] == "127.0.0.1"
    finally:
        httpd.shutdown()


def test_public_modal_server_has_no_owner_actions():
    src = (Path(__file__).resolve().parents[1] / "modal_server.py").read_text()
    for word in ("owner_api", "accept_draft", "revert_to", "site_ship", "/accept", "/revert", "/undo"):
        assert word not in src
