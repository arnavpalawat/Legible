"""Request-handler tests for adtest/collector.py (no Modal, no network)."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest

import gzip

from adtest.collector import (BUILD_DIR, MAX_BODY, MAX_RR_PER_PV, Collector, MemoryStore, RateLimiter,
                              classify_ua, client_ip, validate_event, validate_trace)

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
          "final": False, "fs_ms": -1, "fs_kind": -1, "fi_ms": 800, "fs_mask": 0, "order": [0, 1],
          "exit_band": 1}
    ev.update(over)
    return ev


def post(col, ev, ip="1.2.3.4", origin=f"https://{HOST}", raw: bytes | None = None, path="/_t/e", **hdr):
    hdrs = {"host": HOST, "origin": origin, "sec-fetch-site": "same-origin", **hdr}
    if origin is None:
        hdrs.pop("origin")
    return col.handle("POST", path, "", hdrs, raw if raw is not None else json.dumps(ev).encode(), ip)


def ids_of(cfg: dict) -> dict:
    return {k: cfg[k] for k in ("vid", "pv", "variant", "forced", "iat", "build", "sig")} | {"v": 1}


def trace_for(cfg: dict, col: Collector, **over) -> dict:
    ev = {**ids_of(cfg), "kind": "trace", "seq": 1, "t_ms": 4000, "vw": 1280, "vh": 800, "doc_h": 2774,
          "units": [[155, 811]] + [[-1, -1]] * (col.n_units - 1),
          "m": [100, 640, 400, 33, 5, -2, 33, 4, 0],            # first absolute, then deltas
          "s": [0, 0, 500, 300],
          "c": [[1500, 650, 1400, 2, 2, 0, "Clip Set > button:Add to cart"]],
          "h": [[900, 1450, 0]], "vis": [[3000, 0]], "final": False}
    ev.update(over)
    return ev


def meta_for(cfg: dict, **over) -> dict:
    ev = {**ids_of(cfg), "kind": "meta",
          "utm": {"source": "facebook", "medium": "paid", "campaign": "desktangle-ab", "content": "", "term": ""},
          "click_id": True, "ref_host": "l.facebook.com", "screen_w": 1920, "screen_h": 1088,
          "nav": [120, 640, 900]}
    ev.update(over)
    return ev


def replay_body(cfg: dict, seq=1, events=None, enc="gzip", **over) -> bytes:
    h = {**ids_of(cfg), "kind": "rr", "seq": seq, "enc": enc, "t_ms": 3000, **over}
    data = json.dumps(events or [{"type": 4, "timestamp": 1, "data": {"href": "https://x/"}},
                                 {"type": 2, "timestamp": 2, "data": {}}]).encode()
    return json.dumps(h).encode() + b"\n" + (gzip.compress(data) if enc == "gzip" else data)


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
    assert b"$1.63 per clip" in b.body and b"Best value per clip" in b.body  # B = agent-designed full fix
    assert b"6 magnetic clips" not in a.body and b"Learn more" in a.body  # A = the seeded copy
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


# -- first step, traces, meta, replay, daily cap -------------------------------------------


def test_first_step_fields_are_consistent(env):
    col, store, clock, _ = env
    cfg = config_of(get(col))
    clock.t += 6
    assert post(col, event_for(cfg, col, fs_ms=1200, fs_kind=2, fs_mask=0b100)).status == 204
    bad = [event_for(cfg, col, seq=2, fs_ms=1200, fs_kind=-1),            # time without kind
           event_for(cfg, col, seq=2, fs_ms=1200, fs_kind=2, fs_mask=0),  # kind without mask
           event_for(cfg, col, seq=2, fs_kind=9, fs_ms=10, fs_mask=1),    # no such kind
           event_for(cfg, col, seq=2, order=[0, 0]),                      # repeated section
           event_for(cfg, col, seq=2, exit_band=col.n_units)]
    for ev in bad:
        assert post(col, ev).status == 400, ev
    assert [r["fs_kind"] for r in store.records()] == [2]


def test_trace_batch_is_validated_and_stored(env):
    col, store, clock, _ = env
    cfg = config_of(get(col))
    assert cfg["first_step"] and cfg["hover"] and cfg["trace_endpoint"] == "/_t/x"
    clock.t += 6
    assert post(col, trace_for(cfg, col), path="/_t/x").status == 204
    [rec] = store.records()
    assert rec["kind"] == "trace" and "sig" not in rec and rec["c"][0][6].endswith("Add to cart")
    bad = [trace_for(cfg, col, seq=2, m=[100, 640, 400, -50, 0, 0]),       # time going backwards
           trace_for(cfg, col, seq=2, m=[100, 640, 400, 33, -700, 0]),     # off the page
           trace_for(cfg, col, seq=2, m=[100, 640]),                       # not triples
           trace_for(cfg, col, seq=2, c=[[1500, 1, 1, 0, 0, 0, "x" * 61]]),  # label too long
           trace_for(cfg, col, seq=2, c=[[1500, 1, 1, 0, 0, 0, "a\nb"]]),   # control character
           trace_for(cfg, col, seq=2, h=[[900, 800, 0]]),                  # leaves before it enters
           trace_for(cfg, col, seq=2, h=[[900, 1000, col.n_hover]]),       # no such hover target
           trace_for(cfg, col, seq=2, t_ms=999999999),
           {**trace_for(cfg, col, seq=2), "keys": "abc"}]                  # no keystrokes, ever
    for ev in bad:
        assert post(col, ev, path="/_t/x").status == 400, ev
    assert validate_trace(trace_for(cfg, col), col.n_units, col.n_first, col.n_hover) is None


def test_meta_classifies_the_user_agent_and_drops_it(env):
    col, store, clock, _ = env
    cfg = config_of(get(col))
    clock.t += 2
    ua = ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 "
          "(KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1")
    assert post(col, meta_for(cfg), path="/_t/m", **{"user-agent": ua}).status == 204
    assert post(col, meta_for(cfg), path="/_t/m").status == 204  # a second meta is ignored
    [rec] = store.records()
    assert (rec["device"], rec["os"], rec["browser"]) == ("mobile", "ios", "safari")
    assert rec["returning"] is False and rec["utm"]["source"] == "facebook" and rec["click_id"] is True
    assert "Mozilla" not in json.dumps(rec) and "sig" not in rec
    for ev in (meta_for(cfg, ref_host="evil.com/path?x=1"), meta_for(cfg, screen_w=1921),
               meta_for(cfg, utm={"source": "x"}), {**meta_for(cfg), "ua": ua}):
        assert post(col, ev, path="/_t/m").status == 400


def test_returning_visitor_is_marked(env):
    col, store, clock, _ = env
    cookie = dict(get(col).headers)["set-cookie"].split(";")[0]
    cfg = config_of(get(col, cookie=cookie))
    clock.t += 2
    post(col, meta_for(cfg), path="/_t/m")
    assert store.records()[0]["returning"] is True


def test_classify_ua():
    assert classify_ua("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                       "Chrome/131.0 Safari/537.36 Edg/131.0")["browser"] == "edge"
    assert classify_ua("Mozilla/5.0 (Linux; Android 14; SM-X200) AppleWebKit/537.36 Chrome/131.0 Safari/537.36"
                       )["device"] == "tablet"
    assert classify_ua("Googlebot/2.1")["bot_ua"] is True
    assert classify_ua("")["device"] == "unknown"


def test_replay_batches_are_checked_capped_and_stored_compressed(env):
    col, store, clock, _ = env
    cfg = config_of(get(col))
    clock.t += 6
    assert post(col, None, raw=replay_body(cfg), path="/_t/r").status == 204
    assert post(col, None, raw=replay_body(cfg, seq=2, enc="json"), path="/_t/r").status == 204
    assert post(col, None, raw=replay_body(cfg, seq=2), path="/_t/r").status == 204  # replayed seq: dropped
    assert sorted(store.rr_blobs) == [(cfg["pv"], 1), (cfg["pv"], 2)]
    assert all(b[:2] == b"\x1f\x8b" for b in store.rr_blobs.values())  # stored gzipped either way
    assert [r["kind"] for r in store.records()] == ["rr", "rr"]
    bad = [replay_body(cfg, seq=3, events=[{"no": "type"}]),
           replay_body(cfg, seq=3, sig="0" * 64),
           b"no header line",
           json.dumps({**ids_of(cfg), "kind": "rr", "seq": 3, "enc": "gzip", "t_ms": 1}).encode() + b"\nnot gzip"]
    codes = [post(col, None, raw=b, path="/_t/r").status for b in bad]
    assert codes == [400, 403, 400, 400]
    bomb = json.dumps({**ids_of(cfg), "kind": "rr", "seq": 3, "enc": "gzip", "t_ms": 1}).encode() + b"\n" + \
        gzip.compress(b"[" + b" " * (9 * 1024 * 1024) + b"]")
    assert post(col, None, raw=bomb, path="/_t/r").status == 400  # decompression bomb
    # per-page-view cap
    col.last_rr[cfg["pv"]] = (2, clock.t, MAX_RR_PER_PV)
    n = len(store.rr_blobs)
    post(col, None, raw=replay_body(cfg, seq=4), path="/_t/r")
    assert len(store.rr_blobs) == n


def test_daily_record_cap(env):
    col, store, clock, _ = env
    col.max_per_day = 2
    cfgs = [config_of(get(col)) for _ in range(3)]
    clock.t += 6
    for c in cfgs:
        post(col, event_for(c, col))
    assert len(store.records()) == 2
    clock.t += 86400  # a new UTC day
    c = config_of(get(col))
    clock.t += 6
    assert post(col, event_for(c, col)).status == 204 and len(store.records()) == 3


def test_replay_cap_and_sequence_survive_a_restart(env):
    col, store, clock, flag = env
    cfg = config_of(get(col))
    clock.t += 6
    assert post(col, None, raw=replay_body(cfg, seq=5), path="/_t/r").status == 204
    # a new container: same store and key, empty memory
    col2 = Collector(BUILD_DIR, store, key=b"k" * 32, is_collecting=lambda: flag["on"], clock=clock)
    assert store.pv_replay(cfg["pv"]) == (5, len(store.rr_blobs[(cfg["pv"], 5)]))
    post(col2, None, raw=replay_body(cfg, seq=5), path="/_t/r")  # would overwrite: dropped
    post(col2, None, raw=replay_body(cfg, seq=3), path="/_t/r")
    assert sorted(store.rr_blobs) == [(cfg["pv"], 5)]
    store.rr_blobs[(cfg["pv"], 5)] = b"\x1f\x8b" + b"x" * MAX_RR_PER_PV  # this page view is at its cap
    post(col2, None, raw=replay_body(cfg, seq=6), path="/_t/r")
    assert sorted(store.rr_blobs) == [(cfg["pv"], 5)]


def test_byte_cap_counts_the_record_being_written(env):
    col, store, clock, _ = env
    cfg = config_of(get(col))
    clock.t += 6
    store.bytes = col.max_bytes - 10  # room for 10 bytes, less than any record
    post(col, event_for(cfg, col))
    assert store.records() == [] and store.bytes == col.max_bytes - 10


def test_visit_starting_off_the_landing_page_is_not_tracked():
    js = (BUILD_DIR / "_t" / "tracker.js").read_text()
    assert 'location.pathname === (C.landing || "/")' in js and "onLandingAtLoad" in js
