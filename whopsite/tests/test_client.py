from __future__ import annotations

import pytest

from whopsite.client import GuardError, WhopSite, WhopSiteError
from whopsite.tests.fake_whop import KEY, OURS, THEIRS, FakeWhop, client, make_archive, site_files


@pytest.fixture
def fake():
    f = FakeWhop()
    f.add_app("app_ours1", OURS, archive=make_archive(site_files()))
    f.add_app("app_theirs1", THEIRS, archive=make_archive(site_files()))
    f.add_app("app_b2b1", OURS, app_type="b2b_app")
    return f


def test_headers_pin_version_and_never_leak_the_key_in_errors(fake):
    w = client(fake)
    w.get("/apps/app_ours1")
    _, url, headers, _ = fake.calls[-1]
    assert headers["Api-Version-Date"] == "2026-12-09-3" and headers["Authorization"] == f"Bearer {KEY}"
    fake.api =lambda *a: (400, {}, f'{{"error": "bad key {KEY}"}}'.encode())
    with pytest.raises(WhopSiteError) as e:
        w.get("/apps/app_ours1")
    assert KEY not in str(e.value) and "<key>" in str(e.value)
    assert KEY not in repr(w)


def test_retries_429_and_5xx_with_one_idempotency_key(fake):
    slept = []
    w = WhopSite(api_key=KEY, company_id=OURS, transport=fake, sleep=slept.append)
    fake.fail_next = [429, 503]
    w._request("POST", "/files", {"filename": "x.zip"})
    posts = [h for m, _, h, _ in fake.calls if m == "POST"]
    assert len(posts) == 3 and len({h["Idempotency-Key"] for h in posts}) == 1
    assert slept == [1.0, 1.0]  # Retry-After honoured


def test_gives_up_after_max_retries(fake):
    w = WhopSite(api_key=KEY, company_id=OURS, transport=fake, sleep=lambda s: None, max_retries=2)
    fake.fail_next = [502, 502, 502, 502]
    with pytest.raises(WhopSiteError) as e:
        w.get("/apps/app_ours1")
    assert e.value.status == 502


def test_allowlist_refuses_other_companies_non_websites_and_bad_ids(fake):
    w = client(fake)
    assert w.allowed_app("app_ours1")["id"] == "app_ours1"
    with pytest.raises(GuardError, match="not in the allowlist"):
        w.allowed_app("app_theirs1")
    with pytest.raises(GuardError, match="not a website"):
        w.allowed_app("app_b2b1")
    for bad in ("app_../x", "biz_x", "app_ours1?x=1", "", None):
        with pytest.raises(GuardError):
            w.allowed_app(bad)


def test_empty_allowlist_refuses_everything(fake):
    w2 = WhopSite(api_key=KEY, company_id=OURS, allowed_companies=["not-a-biz"], transport=fake)
    with pytest.raises(GuardError):
        w2.allowed_app("app_ours1")
    with pytest.raises(GuardError):
        WhopSite(api_key="", company_id=OURS, transport=fake).allowed_app("app_ours1")
    fake.key_company = None  # Whop names no company for the key: nothing is writable
    w = WhopSite(api_key=KEY, company_id="", transport=fake, sleep=lambda s: None)
    with pytest.raises(GuardError, match="company"):
        w.allowed_app("app_ours1")


def test_allowlist_is_the_key_s_own_company_read_from_whop(fake):
    w = WhopSite(api_key=KEY, company_id="", transport=fake, sleep=lambda s: None)  # no WHOP_COMPANY_ID needed
    assert w.allowed_app("app_ours1")["id"] == "app_ours1" and w.company_id == OURS
    with pytest.raises(GuardError):
        w.allowed_app("app_theirs1")
    fake.key_company = THEIRS  # their key (a store owner running it on their own store): their apps, not ours
    w = WhopSite(api_key=KEY, company_id="", transport=fake, sleep=lambda s: None)
    assert w.allowed_app("app_theirs1")["id"] == "app_theirs1"
    with pytest.raises(GuardError):
        w.allowed_app("app_ours1")
    # a WHOP_COMPANY_ID that is not the key's company refuses everything, including the key's own apps
    w = WhopSite(api_key=KEY, company_id=OURS, transport=fake, sleep=lambda s: None)
    with pytest.raises(GuardError, match="not the company that owns the API key"):
        w.allowed_app("app_theirs1")


def test_writes_to_another_company_send_nothing(fake):
    w = client(fake)
    theirs_build = fake.apps["app_theirs1"]["production_web_build"]["id"]
    with pytest.raises(GuardError):
        w.create_build("app_theirs1", b"zip")
    with pytest.raises(GuardError):
        w.promote("app_theirs1", theirs_build)
    with pytest.raises(GuardError):
        w.upload_bytes("x.zip", b"zip", app_id="app_theirs1")
    assert fake.writes() == [] and w.writes == []


def test_promote_refuses_a_build_of_another_app(fake):
    w = client(fake)
    fake.add_app("app_ours2", OURS, archive=make_archive(site_files()))
    other = fake.apps["app_ours2"]["production_web_build"]["id"]
    with pytest.raises(GuardError, match="not a web build"):
        w.promote("app_ours1", other)
    assert fake.writes() == []


def test_fetch_never_sends_the_key_and_refuses_the_api_host(fake):
    w = client(fake)
    w.fetch("https://app-ours1.whop.site/")
    assert "Authorization" not in fake.calls[-1][2]
    with pytest.raises(GuardError):
        w.fetch("https://api.whop.com/api/v1/apps/app_ours1")


def test_create_build_uploads_archive_and_source_as_a_draft(fake):
    w = client(fake)
    b = w.create_build("app_ours1", make_archive(site_files()), source=b"src-zip")
    assert b["status"] == "draft" and not b["is_production"] and b["source_url"]
    assert ("POST", "/api/v1/app_builds") in fake.writes()
    put = [c for c in fake.calls if c[0] == "PUT"]
    assert put and all("Authorization" not in h for _, _, h, _ in put)


def test_raw_writes_are_refused(fake):
    w = client(fake)
    for m in ("POST", "PATCH", "DELETE", "PUT"):
        with pytest.raises(GuardError):
            w.request(m, "/apps/app_theirs1")
    with pytest.raises(GuardError):
        w.get("/apps/../app_builds")
    assert fake.writes() == []


@pytest.mark.parametrize("url", ["http://prod-whop-assets-1.s3.amazonaws.com/x", "https://attacker.example/x",
                                 "https://api.whop.com/api/v1/files", "https://u:p@prod-whop-assets-1.s3.amazonaws.com/x",
                                 "https://prod-whop-assets-1.s3.amazonaws.com:8443/x", "https://amazonaws.com.evil.io/x"])
def test_upload_only_goes_to_whop_storage(fake, url):
    w = client(fake)
    real = fake.api

    def api(method, path, q, data):
        if path == "/files" and method == "POST":
            return 201, {}, ('{"id": "file_x", "upload_url": "%s"}' % url).encode()
        return real(method, path, q, data)

    fake.api = api
    with pytest.raises(GuardError):
        w.upload_bytes("x.zip", b"zip", app_id="app_ours1")
    assert not any(m == "PUT" for m, *_ in fake.calls)


def test_test_app_create_and_delete_are_name_guarded(fake):
    w = client(fake)
    with pytest.raises(GuardError):
        w.create_test_app("my-real-store")
    app = w.create_test_app("legible-test-20261212")
    assert app["account"]["id"] == OURS
    fake.apps["app_ours1"]["name"] = "Real Store"
    with pytest.raises(GuardError):
        w.delete_test_app("app_ours1")
    assert w.delete_test_app(app["id"])["deleted"]
