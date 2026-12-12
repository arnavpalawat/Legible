"""Request-handler tests for adtest/collector.py (no Modal, no network)."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest

from adtest.collector import (BUILD_DIR, MAX_BODY, Collector, MemoryStore, RateLimiter, client_ip,
                              validate_event)

HOST = "adtest.example"


class Clock:
    def __init__(self, t: float = 1_800_000_000.0):
        self.t = t

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def env():
    clock = Clock()
    flag = {"on": True}
    store = MemoryStore()
    picks = iter(["a", "b"] * 1000)
    col = Collector(BUILD_DIR, store, key=b"k" * 32, is_collecting=lambda: flag["on"], clock=clock,
                    rng=lambda: next(picks))
    return col, store, clock, flag


def get(col, path="/", query="", cookie="", ip="1.2.3.4"):
    hdrs = {"host": HOST}
    if cookie:
        hdrs["cookie"] = cookie
    return col.handle("GET", path, query, hdrs, b"", ip)


def config_of(resp) -> dict:
    m = re.search(rb'<script id="adtest-config" type="application/json">(.*?)</script>', resp.body, re.S)
    assert m, "config not injected"
    return json.loads(m.group(1))


def event_for(cfg: dict, col: Collector, **over) -> dict:
    ev = {"v": 1, "vid": cfg["vid"], "pv": cfg["pv"], "variant": cfg["variant"], "forced": cfg["forced"],
          "iat": cfg["iat"], "build": cfg["build"], "sig": cfg["sig"], "seq": 1, "t_ms": 5000,
          "active_ms": 4000, "max_y": 1600, "doc_h": 2774, "vw": 1280, "vh": 800,
          "band_ms": [3000, 1000, 0, 0, 0, 0][:col.n_units], "anchors_found": 2 ** col.n_units - 1,
          "cta": [], "cta_first_ms": -1, "cta_band": -1, "checkout": 0, "aux": [0] * col.n_aux,
          "final": False}
    ev.update(over)
    return ev


def post(col, ev, ip="1.2.3.4", origin=f"https://{HOST}", raw: bytes | None = None, **hdr):
    hdrs = {"host": HOST, "origin": origin, "sec-fetch-site": "same-origin", **hdr}
    if origin is None:
        hdrs.pop("origin")
    return col.handle("POST", "/_t/e", "", hdrs, raw if raw is not None else json.dumps(ev).encode(), ip)


# -- pages ---------------------------------------------------------------------------------


def test_first_visit_assigns_variant_sets_signed_cookie_and_injects_config(env):
    col, *_ = env
    r = get(col)
    assert r.status == 200
    hdrs = dict(r.headers)
    assert "HttpOnly" in hdrs["set-cookie"] and "Secure" in hdrs["set-cookie"]
    assert hdrs["content-security-policy"].startswith("default-src 'self'")
    assert "connect-src 'self'" in hdrs["content-security-policy"]
    cfg = config_of(r)
    assert cfg["variant"] == "a" and cfg["forced"] is False and cfg["collect"] is True
    assert cfg["build"] == col.build and len(cfg["units"]) == col.n_units
    assert b"__ADTEST_CONFIG__" not in r.body


def test_cookie_keeps_the_same_variant_and_visitor(env):
    col, *_ = env
    r1 = get(col)
    cookie = dict(r1.headers)["set-cookie"].split(";")[0]
    r2 = get(col, cookie=cookie)
    assert "set-cookie" not in dict(r2.headers)
    c1, c2 = config_of(r1), config_of(r2)
    assert (c1["vid"], c1["variant"]) == (c2["vid"], c2["variant"])
    assert c1["pv"] != c2["pv"]  # a new page view


def test_tampered_cookie_is_ignored(env):
    col, *_ = env
    r1 = get(col)
    vid, variant, sig = dict(r1.headers)["set-cookie"].split(";")[0].split("=", 1)[1].split(".")
    other = "b" if variant == "a" else "a"
    r2 = get(col, cookie=f"adt={vid}.{other}.{sig}")
    assert config_of(r2)["vid"] != vid  # treated as a new visitor


def test_variant_b_page_has_the_visible_edit_and_a_does_not(env):
    col, *_ = env
    a, b = get(col, query="v=a"), get(col, query="v=b")
    assert "Shop clip kits · from $14".encode() in b.body
    assert "Shop clip kits".encode() not in a.body
    assert config_of(a)["forced"] is True and "set-cookie" not in dict(a.headers)


def test_split_is_random_draw(env):
    col, *_ = env
    seen = {config_of(get(col, ip=f"9.9.9.{i}"))["variant"] for i in range(4)}
    assert seen == {"a", "b"}


def test_pages_have_no_third_party_loads(env):
    col, *_ = env
    for q in ("v=a", "v=b"):
        body = get(col, query=q).body.decode()
        assert not re.search(r'<(script|link|img|iframe)[^>]*(src|href)="(https?:)?//', body)
        assert "cloudflareinsights" not in body and "data-whop-pixel" not in body


def test_static_files_and_traversal(env):
    col, *_ = env
    assert get(col, "/_t/tracker.js").status == 200
    assert get(col, "/_t/privacy").status == 200
    assert get(col, "/_m/img/hero.png").status == 200
    assert get(col, "/_a/assets/../../manifest.json").status == 404
    assert get(col, "/_a/../../../etc/passwd").status == 404
    assert get(col, "/_t/site_config.json").status == 404
    assert get(col, "/nope").status == 404
    assert col.handle("DELETE", "/", "", {}, b"", "1.1.1.1").status == 404


def test_page_rate_limit(env):
    col, *_ = env
    codes = [get(col, query="v=a", ip="5.5.5.5").status for _ in range(61)]
    assert codes[:60] == [200] * 60 and codes[60] == 429


def test_checkout_route_serves_same_variant(env):
    col, *_ = env
    r = get(col, "/checkout", query="v=b")
    assert r.status == 200 and config_of(r)["variant"] == "b"


# -- events --------------------------------------------------------------------------------


def test_valid_event_is_stored_without_sig_ip_or_ua(env):
    col, store, clock, _ = env
    cfg = config_of(get(col))
    clock.t += 6
    r = post(col, event_for(cfg, col), **{"user-agent": "Mozilla/5.0 secret"})
    assert r.status == 204
    [rec] = store.records()
    assert rec["vid"] == cfg["vid"] and "sig" not in rec and rec["received"].endswith("Z")
    blob = json.dumps(rec)
    assert "1.2.3.4" not in blob and "Mozilla" not in blob


def test_forged_token_is_rejected(env):
    col, store, clock, _ = env
    cfg = config_of(get(col))
    clock.t += 6
    assert post(col, event_for(cfg, col, sig="0" * 64)).status == 403
    assert post(col, event_for(cfg, col, variant="b" if cfg["variant"] == "a" else "a")).status == 403
    assert post(col, event_for(cfg, col, vid="f" * 32)).status == 403
    assert store.records() == []


def test_schema_is_strict(env):
    col, store, clock, _ = env
    cfg = config_of(get(col))
    clock.t += 6
    bad = [
        {**event_for(cfg, col), "email": "x@y.z"},                 # unexpected key
        event_for(cfg, col, vw=1281),                               # not rounded: fingerprinting
        event_for(cfg, col, active_ms=6000),                        # more active than open
        event_for(cfg, col, band_ms=[1, 2]),                        # wrong length
        event_for(cfg, col, band_ms=[99999] * col.n_units),         # longer than the visit
        event_for(cfg, col, seq=0),
        event_for(cfg, col, cta=[1] * 9),
        event_for(cfg, col, cta_band=col.n_units),
        event_for(cfg, col, forced="no"),
        event_for(cfg, col, t_ms=True),                             # bool is not an int
    ]
    for ev in bad:
        assert post(col, ev).status == 400, ev
    assert post(col, None, raw=b"{not json").status == 400
    assert post(col, None, raw=b"x" * (MAX_BODY + 1)).status == 413
    assert store.records() == []


def test_cross_origin_and_cross_site_rejected(env):
    col, store, clock, _ = env
    cfg = config_of(get(col))
    clock.t += 6
    assert post(col, event_for(cfg, col), origin="https://evil.example").status == 403
    assert post(col, event_for(cfg, col), **{"sec-fetch-site": "cross-site"}).status == 403
    assert post(col, event_for(cfg, col), origin=None).status == 403  # browsers always send Origin on POST
    assert store.records() == []


def test_gpc_and_dnt_get_no_cookie_and_no_collection(env):
    col, store, *_ = env
    for h in ({"sec-gpc": "1"}, {"dnt": "1"}):
        r = col.handle("GET", "/", "", {"host": HOST, **h}, b"", "1.2.3.4")
        assert r.status == 200 and "set-cookie" not in dict(r.headers)
        assert config_of(r)["collect"] is False
    # an existing cookie is cleared, and the visitor keeps their variant for this page
    cookie = dict(get(col).headers)["set-cookie"].split(";")[0]
    r = col.handle("GET", "/", "", {"host": HOST, "cookie": cookie, "sec-gpc": "1"}, b"", "1.2.3.4")
    assert "Max-Age=0" in dict(r.headers)["set-cookie"] and config_of(r)["collect"] is False


def test_busy_ip_count_is_recorded_not_the_ip(env):
    col, store, clock, _ = env
    for _ in range(4):
        cfg = config_of(get(col, ip="5.6.7.8"))
    clock.t += 6
    assert post(col, event_for(cfg, col), ip="5.6.7.8").status == 204
    [rec] = store.records()
    assert rec["ip_loads_10min"] == 3 and "5.6.7.8" not in json.dumps(rec)  # earlier loads only


def test_opted_out_events_are_dropped_and_forced_opt_out_clears_cookie(env):
    col, store, clock, _ = env
    cfg = config_of(get(col))
    clock.t += 6
    assert post(col, event_for(cfg, col), **{"sec-gpc": "1"}).status == 204
    assert post(col, event_for(cfg, col, seq=2, t_ms=5600), dnt="1").status == 204
    assert store.records() == []
    r = col.handle("GET", "/", "v=a", {"host": HOST, "cookie": "adt=garbage", "sec-gpc": "1"}, b"", "1.2.3.4")
    assert "Max-Age=0" in dict(r.headers)["set-cookie"]


def test_origin_must_match_scheme_and_host(env):
    col, store, clock, _ = env
    cfg = config_of(get(col))
    clock.t += 6
    assert post(col, event_for(cfg, col), origin=HOST).status == 403
    assert post(col, event_for(cfg, col), origin=f"http://{HOST}").status == 403
    assert post(col, event_for(cfg, col)).status == 204


def test_claimed_time_cannot_exceed_elapsed_time(env):
    col, store, clock, _ = env
    cfg = config_of(get(col))
    clock.t += 2
    post(col, event_for(cfg, col, t_ms=600_000, active_ms=1000))
    assert store.records() == []


def test_stale_token_dropped(env):
    col, store, clock, _ = env
    cfg = config_of(get(col))
    clock.t += 13 * 3600
    post(col, event_for(cfg, col, t_ms=5000))
    assert store.records() == []


def test_seq_must_increase_and_events_are_spaced(env):
    col, store, clock, _ = env
    cfg = config_of(get(col))
    clock.t += 10
    post(col, event_for(cfg, col, seq=1))
    post(col, event_for(cfg, col, seq=1))        # replay
    post(col, event_for(cfg, col, seq=2))        # too soon
    clock.t += 1
    post(col, event_for(cfg, col, seq=3))
    assert [r["seq"] for r in store.records()] == [1, 3]


def test_off_switch_stops_collection_and_hides_notice(env):
    col, store, clock, flag = env
    cfg = config_of(get(col))
    flag["on"] = False
    clock.t += 6
    assert post(col, event_for(cfg, col)).status == 503
    assert config_of(get(col))["collect"] is False
    assert store.records() == []


def test_storage_caps(env):
    col, store, clock, _ = env
    col.max_page_views = 1
    c1, c2 = config_of(get(col)), config_of(get(col))
    clock.t += 6
    post(col, event_for(c1, col))
    post(col, event_for(c2, col))
    assert len(store.records()) == 1
    col.max_page_views = 10
    store.bytes = col.max_bytes
    clock.t += 1
    post(col, event_for(c1, col, seq=2))
    assert len(store.records()) == 1


def test_event_rate_limit_per_ip(env):
    col, store, clock, _ = env
    limiter = RateLimiter(3, 600, clock=clock)
    col.event_rate = limiter
    cfg = config_of(get(col))
    codes = []
    for i in range(4):
        clock.t += 1
        codes.append(post(col, event_for(cfg, col, seq=i + 1), ip="7.7.7.7").status)
    assert codes == [204, 204, 204, 429]


def test_collector_refuses_a_modified_build(tmp_path):
    site = tmp_path / "build"
    shutil.copytree(BUILD_DIR, site)
    (site / "b" / "index.html").write_text("tampered")
    with pytest.raises(RuntimeError):
        Collector(site, MemoryStore(), key=b"k" * 32, is_collecting=lambda: True)


def test_validate_event_rejects_non_objects():
    assert validate_event([], 6, 4, 3) == "not an object"


def test_client_ip_uses_rightmost_forwarded_only_behind_proxy():
    assert client_ip({"client": ("10.0.0.2", 1)}, {"x-forwarded-for": "6.6.6.6, 8.8.8.8"}) == "8.8.8.8"
    assert client_ip({"client": ("8.8.4.4", 1)}, {"x-forwarded-for": "6.6.6.6"}) == "8.8.4.4"


def test_asgi_adapter_round_trip(env):
    import asyncio

    from adtest.collector import asgi

    col, *_ = env
    app = asgi(col)
    sent = []

    async def run():
        msgs = iter([{"type": "http.request", "body": b"", "more_body": False}])

        async def receive():
            return next(msgs)

        async def send(m):
            sent.append(m)

        await app({"type": "http", "method": "GET", "path": "/", "query_string": b"v=b",
                   "headers": [(b"host", HOST.encode())], "client": ("10.1.1.1", 5)}, receive, send)

    asyncio.run(run())
    assert sent[0]["status"] == 200 and b"adtest-config" in sent[1]["body"]
