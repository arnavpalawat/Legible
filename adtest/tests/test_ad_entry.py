"""Assignment by ad: the store owner's two deployed sites (one per ad) call the collector cross-origin, each for its
own variant only; /a and /b on the collector itself fix the variant too (sticky, keep the ad's query string)."""

from __future__ import annotations

import json

import pytest

from adtest.collector import BUILD_DIR, Collector, MemoryStore, parse_origins
from adtest.tests.test_collector import HOST, config_of, env, event_for, get  # noqa: F401 (env is a fixture)

SITE_A, SITE_B = "https://desktangle-a.whop.site", "https://desktangle-b.whop.site"


def test_ad_urls_fix_the_variant_sticky_and_keep_the_query(env):  # noqa: F811
    col, *_ = env
    for v in ("b", "a"):  # the rng would give "a" first; the ad URL decides instead
        r = get(col, path=f"/{v}", query="utm_source=ad&utm_content=x")
        hdrs = dict(r.headers)
        assert r.status == 302 and hdrs["location"] == "/?utm_source=ad&utm_content=x"
        cookie = hdrs["set-cookie"].split(";")[0]
        cfg = config_of(get(col, query="utm_source=ad", cookie=cookie))
        assert cfg["variant"] == v and cfg["forced"] is False
        again = get(col, path="/a" if v == "b" else "/b", cookie=cookie)  # the other ad: keeps its first page
        assert "set-cookie" not in dict(again.headers)
        assert config_of(get(col, cookie=cookie))["variant"] == v


def test_ad_url_for_opted_out_browser_is_forced_and_unlogged(env):  # noqa: F811
    col, *_ = env
    r = col.handle("GET", "/b", "", {"host": HOST, "sec-gpc": "1"}, b"", "1.2.3.4")
    assert r.status == 302 and dict(r.headers)["location"] == "/?v=b" and "set-cookie" not in dict(r.headers)


@pytest.fixture
def ext():
    store = MemoryStore()
    col = Collector(BUILD_DIR, store, key=b"k" * 32, is_collecting=lambda: True,
                    origins=parse_origins(f"a={SITE_A},b={SITE_B}/"))
    return col, store


def cfg_from(col, origin, v, vt=""):
    q = f"v={v}" + (f"&vt={vt}" if vt else "")
    return col.handle("GET", "/_t/cfg", q, {"host": HOST, "origin": origin}, b"", "1.2.3.4")


def test_deployed_sites_get_tokens_only_for_their_own_variant(ext):
    col, store = ext
    r = cfg_from(col, SITE_B, "b")
    assert r.status == 200 and dict(r.headers)["access-control-allow-origin"] == SITE_B
    c = json.loads(r.body)
    assert c["variant"] == "b" and c["endpoint"] == f"https://{HOST}/_t/e" and c["vt"]
    assert json.loads(cfg_from(col, SITE_B, "b", c["vt"]).body)["vid"] == c["vid"]  # same visitor next time
    assert cfg_from(col, SITE_A, "b").status == 403  # site A can't ask for B
    assert cfg_from(col, "https://evil.example", "a").status == 403
    ev = event_for(c, col)
    hdr = {"host": HOST, "origin": SITE_B, "sec-fetch-site": "cross-site"}
    assert col.handle("POST", "/_t/e", "", hdr, json.dumps(ev).encode(), "1.2.3.4").status in (200, 204)
    assert [r["variant"] for r in store.records()] == ["b"]
    hdr_a = {**hdr, "origin": SITE_A}  # B's token posted from site A: refused
    assert col.handle("POST", "/_t/e", "", hdr_a, json.dumps(dict(ev, seq=2)).encode(), "1.2.3.4").status == 403
    evil = {**hdr, "origin": "https://evil.example"}
    assert col.handle("POST", "/_t/e", "", evil, json.dumps(dict(ev, seq=3)).encode(), "1.2.3.4").status == 403
