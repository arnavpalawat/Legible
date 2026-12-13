"""The ad test's server: serves the A/B store page and collects the pseudonymous events.

One Modal app, ``legible-adtest``, one web endpoint. Nothing here is deployed by the
build; Krish deploys it when he runs the test (adtest/README.md):

    .venv/bin/modal deploy adtest/collector.py                 # page + collector, collection OFF
    .venv/bin/modal run adtest/collector.py::switch --no-off   # start collecting
    .venv/bin/modal run adtest/collector.py::switch --off      # stop collecting (page stays up)
    .venv/bin/modal run adtest/collector.py::export --out adtest/data/events.jsonl
    .venv/bin/modal app stop legible-adtest                    # take it all down

Routes
  GET  /                 the store page; the variant comes from a signed first-party
                         cookie, or is drawn 50/50 at random on the first visit
  GET  /checkout         the store's own "Checkout unavailable, no payment was taken" page
  GET  /a | /b           assignment by ad (one ad per page): redirect to / with that variant in
                         the signed cookie, keeping the query (UTM); a visitor who already has a
                         cookie keeps its variant
  GET  /?v=a | /?v=b     force a variant (for scans and checks); such visits are marked
                         forced and left out of the analysis, and set no cookie
  GET  /_a/..., /_b/..., /_m/...   the variants' JS/CSS and the shared images
  GET  /_t/tracker.js, /_t/privacy
  POST /_t/e             one summary snapshot of a page view (JSON, <= 2 KB)
  POST /_t/x             one interaction-trace batch of a page view (JSON, <= 16 KB):
                         pointer samples (~30 Hz while moving), scroll positions, clicks and
                         taps with the target's section and label, hovers over the packs and
                         calls to action, visibility changes. Never keystrokes or form values.
  POST /_t/m             once per page view: campaign (UTM) parameters, the referrer's host,
                         screen size, page-load timing. The server adds the device type and
                         browser/OS family from the user agent, and discards the user agent.
  POST /_t/r             a session-replay batch (rrweb 2.4.0, all inputs masked): a JSON header
                         line, then the gzip-compressed events (<= 512 KB; <= 4 MB per page view)

Privacy: the only identifier is a random visitor id the server makes up (and a random
page-view id): pseudonymous behavioural data, no directly identifying information.
IP addresses are used in memory for rate limits, as a salted hash that is never
written anywhere; each record carries only a count of page loads from the same IP in
the last 10 minutes. No user agent, referrer or URL is stored. Browsers sending
Global Privacy Control or Do Not Track get no cookie and nothing is collected.

Abuse, honestly: the events are client telemetry, so a scripted client that loads the
page can send made-up measurements for that page view. What the server does: every
event must carry a page-view token it signed when it served the page (no events for
page views that never happened), match a strict schema, carry a same-origin Origin
header, claim no more time than has passed, and stay within per-IP and per-page-view
rate limits; storage is append-only JSONL on a Volume, capped in bytes. The analysis
keeps one snapshot per page view and one page view per visitor (so replays add
nothing), and reports a sensitivity analysis without page views from busy IPs. The
in-memory limits reset when the container restarts; the byte cap is read back from
the Volume and holds across restarts.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs

HERE = Path(__file__).resolve().parent
BUILD_DIR = HERE / "site" / "build"
VARIANTS = ("a", "b")
COOKIE = "adt"
AD_ENTRY = {"/a": "a", "/b": "b"}  # one ad per page: /a and /b fix the variant (sticky), see ad_entry
COOKIE_MAX_AGE = 7 * 24 * 3600
TOKEN_TTL_S = 12 * 3600
MAX_BODY = 2048
MAX_SEQ = 2000
MAX_T_MS = 7_200_000
MAX_PX = 200_000
MAX_COUNT = 1000
MAX_BYTES = 500 * 1024 * 1024        # stop storing after this many bytes of records
MAX_PAGE_VIEWS = 50_000               # and after this many distinct page views
MAX_RECORDS_PER_DAY = 300_000         # and after this many records in one UTC day
MAX_TRACE_BODY = 16 * 1024
MAX_TRACE_SEQ = 3600                  # 2 h of 2 s batches
MAX_SAMPLES = 1200                    # pointer samples per trace batch
MAX_CLICKS, MAX_HOVERS, MAX_VIS = 50, 100, 50
MAX_LABEL = 60
MAX_RR_BODY = 512 * 1024              # one compressed replay batch
MAX_RR_UNPACKED = 8 * 1024 * 1024     # the same batch, decompressed
MAX_RR_PER_PV = 4 * 1024 * 1024       # compressed replay bytes per page view
MAX_RR_BYTES = 3 * 1024 * 1024 * 1024 # all replay bytes
UTM_KEYS = ("source", "medium", "campaign", "content", "term")
RATE_PAGE = (60, 600.0)               # 60 page loads per IP per 10 minutes
RATE_EVENT = (300, 600.0)             # 300 summaries per IP per 10 minutes
RATE_TRACE = (900, 600.0)             # 900 trace batches per IP per 10 minutes
RATE_RR = (600, 600.0)                # 600 replay batches per IP per 10 minutes
MIN_EVENT_GAP_S = 0.5                 # per page view (the logger sends every 5 s + on clicks)

CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data:; font-src 'self' data:; connect-src 'self'; frame-src 'none'; "
       "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'")
CTYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
          ".css": "text/css; charset=utf-8", ".png": "image/png", ".jpg": "image/jpeg",
          ".jpeg": "image/jpeg", ".webp": "image/webp", ".svg": "image/svg+xml",
          ".gif": "image/gif", ".ico": "image/x-icon", ".json": "application/json",
          ".woff2": "font/woff2", ".woff": "font/woff", ".avif": "image/avif"}
_HEX = set("0123456789abcdef")


# ---------------------------------------------------------------------------
# Pure core (unit-tested without Modal)
# ---------------------------------------------------------------------------


def _gzip(data: bytes) -> bytes:
    import gzip

    return gzip.compress(data, compresslevel=6, mtime=0)


def _opted_out(headers: dict[str, str]) -> bool:
    """Global Privacy Control or Do Not Track."""
    return headers.get("sec-gpc", "").strip() == "1" or headers.get("dnt", "").strip() == "1"


@dataclass
class Response:
    status: int
    body: bytes = b""
    headers: list[tuple[str, str]] = field(default_factory=list)


class RateLimiter:
    """Sliding-window counter per key, in memory only."""

    def __init__(self, limit: int, window_s: float, clock: Callable[[], float] = time.time):
        self.limit, self.window, self.clock = limit, window_s, clock
        self.hits: dict[str, list[float]] = {}
        self.lock = threading.Lock()

    def count(self, key: str) -> int:
        now = self.clock()
        with self.lock:
            return sum(1 for t in self.hits.get(key, []) if now - t < self.window)

    def allow(self, key: str) -> bool:
        now = self.clock()
        with self.lock:
            q = [t for t in self.hits.get(key, []) if now - t < self.window]
            if len(q) >= self.limit:
                self.hits[key] = q
                return False
            q.append(now)
            self.hits[key] = q
            if len(self.hits) > 100_000:  # bound memory under a flood of distinct keys
                self.hits = {k: v for k, v in self.hits.items() if v and now - v[-1] < self.window}
            return True


class MemoryStore:
    """Event sink for tests and in-container checks."""

    def __init__(self):
        self.lines: list[str] = []
        self.bytes = 0

    def append(self, record: dict) -> None:
        line = json.dumps(record, sort_keys=True, separators=(",", ":"))
        self.lines.append(line)
        self.bytes += len(line) + 1

    def records(self) -> list[dict]:
        return [json.loads(x) for x in self.lines]

    def count_day(self, day: str) -> int:
        return sum(1 for r in self.records() if r.get("received", "").startswith(day))

    def put_replay(self, pv: str, seq: int, gz: bytes) -> None:
        if not hasattr(self, "rr_blobs"):
            self.rr_blobs, self.rr_bytes = {}, 0
        self.rr_blobs[(pv, seq)] = gz
        self.rr_bytes += len(gz)

    def replay_bytes(self) -> int:
        return getattr(self, "rr_bytes", 0)

    def pv_replay(self, pv: str) -> tuple[int, int]:
        """(highest stored seq or -1, stored bytes) for one page view."""
        mine = [(k[1], len(v)) for k, v in getattr(self, "rr_blobs", {}).items() if k[0] == pv]
        return max((s for s, _ in mine), default=-1), sum(n for _, n in mine)


def _is_hex(s: object, n: int) -> bool:
    return isinstance(s, str) and len(s) == n and set(s) <= _HEX


def _is_int(x: object, lo: int, hi: int) -> bool:
    return isinstance(x, int) and not isinstance(x, bool) and lo <= x <= hi


def validate_event(ev: object, n_units: int, n_aux: int, n_cta: int, n_first: int = 0) -> str | None:
    """None if ev is a well-formed event snapshot, else the reason it is not."""
    if not isinstance(ev, dict):
        return "not an object"
    want = {"v", "vid", "pv", "variant", "forced", "iat", "build", "sig", "seq", "t_ms",
            "active_ms", "max_y", "doc_h", "vw", "vh", "band_ms", "anchors_found", "cta",
            "cta_first_ms", "cta_band", "checkout", "aux", "final", "fs_ms", "fs_kind", "fi_ms", "fs_mask",
            "order", "exit_band"}
    if set(ev) != want:
        return f"keys: missing {sorted(want - set(ev))}, unexpected {sorted(set(ev) - want)[:5]}"
    if ev["v"] != 1:
        return "version"
    if not (_is_hex(ev["vid"], 32) and _is_hex(ev["pv"], 16) and _is_hex(ev["sig"], 64)
            and _is_hex(ev["build"], 16)):
        return "ids"
    if ev["variant"] not in VARIANTS or not isinstance(ev["forced"], bool) or not isinstance(ev["final"], bool):
        return "variant/flags"
    if not _is_int(ev["iat"], 0, 2**40) or not _is_int(ev["seq"], 1, MAX_SEQ):
        return "iat/seq"
    if not _is_int(ev["t_ms"], 0, MAX_T_MS) or not _is_int(ev["active_ms"], 0, ev["t_ms"]):
        return "times"
    for k in ("max_y", "doc_h", "vw", "vh"):
        if not _is_int(ev[k], 0, MAX_PX):
            return k
    if ev["vw"] % 32 or ev["vh"] % 32:
        return "window size must be rounded to 32 px"
    if (not isinstance(ev["band_ms"], list) or len(ev["band_ms"]) != n_units
            or not all(_is_int(x, 0, ev["t_ms"]) for x in ev["band_ms"])):
        return "band_ms"
    if not _is_int(ev["anchors_found"], 0, 2**n_units - 1):
        return "anchors_found"
    if (not isinstance(ev["cta"], list) or len(ev["cta"]) > n_cta
            or not all(_is_int(x, 0, MAX_COUNT) for x in ev["cta"])):
        return "cta"
    if not _is_int(ev["cta_first_ms"], -1, ev["t_ms"]) or not _is_int(ev["cta_band"], -1, n_units - 1):
        return "cta_first/cta_band"
    if not _is_int(ev["checkout"], 0, MAX_COUNT):
        return "checkout"
    if (not isinstance(ev["aux"], list) or len(ev["aux"]) != n_aux
            or not all(_is_int(x, 0, MAX_COUNT) for x in ev["aux"])):
        return "aux"
    if not _is_int(ev["fs_ms"], -1, ev["t_ms"]) or not _is_int(ev["fs_kind"], -1, n_first - 1):
        return "first step"
    if (ev["fs_ms"] < 0) != (ev["fs_kind"] < 0):
        return "first step time and kind must both be set or both be -1"
    if not _is_int(ev["fi_ms"], -1, ev["t_ms"]):
        return "first interaction"
    if not _is_int(ev["fs_mask"], 0, 2**max(n_first, 0) - 1) or (ev["fs_kind"] >= 0) != (ev["fs_mask"] > 0):
        return "first-step mask"
    if (not isinstance(ev["order"], list) or len(ev["order"]) > n_units or len(set(map(repr, ev["order"])))
            != len(ev["order"]) or not all(_is_int(x, 0, n_units - 1) for x in ev["order"])):
        return "order"
    if not _is_int(ev["exit_band"], -1, n_units - 1):
        return "exit_band"
    return None


def _short_str(x: object, n: int) -> bool:
    return isinstance(x, str) and len(x) <= n and all(c.isprintable() for c in x)


def validate_meta(ev: object) -> str | None:
    if not isinstance(ev, dict):
        return "not an object"
    want = {"v", "kind", "vid", "pv", "variant", "forced", "iat", "build", "sig", "utm", "click_id", "ref_host",
            "screen_w", "screen_h", "nav"}
    if set(ev) != want:
        return f"keys: missing {sorted(want - set(ev))}, unexpected {sorted(set(ev) - want)[:5]}"
    if ev["v"] != 1 or ev["kind"] != "meta":
        return "version/kind"
    if not (_is_hex(ev["vid"], 32) and _is_hex(ev["pv"], 16) and _is_hex(ev["sig"], 64)
            and _is_hex(ev["build"], 16)) or not _is_int(ev["iat"], 0, 2**40):
        return "ids"
    if ev["variant"] not in VARIANTS or not isinstance(ev["forced"], bool) or not isinstance(ev["click_id"], bool):
        return "variant/flags"
    u = ev["utm"]
    if not isinstance(u, dict) or set(u) != set(UTM_KEYS) or not all(_short_str(v, 100) for v in u.values()):
        return "utm"
    if not _short_str(ev["ref_host"], 100) or not all(c.isalnum() or c in ".-:" for c in ev["ref_host"]):
        return "ref_host"
    for k in ("screen_w", "screen_h"):
        if not _is_int(ev[k], 0, 20000) or ev[k] % 32:
            return k + " (rounded to 32 px)"
    n = ev["nav"]
    if not isinstance(n, list) or len(n) != 3 or not all(_is_int(x, -1, 600_000) for x in n):
        return "nav"
    return None


def classify_ua(ua: str) -> dict:
    """Coarse device type, OS family and browser family. The user agent itself is never stored."""
    u = ua.lower()
    if "ipad" in u or ("tablet" in u) or ("android" in u and "mobile" not in u):
        device = "tablet"
    elif "mobi" in u or "iphone" in u or "android" in u:
        device = "mobile"
    elif u:
        device = "desktop"
    else:
        device = "unknown"
    os_ = next((name for key, name in (("iphone", "ios"), ("ipad", "ios"), ("android", "android"),
                                       ("windows", "windows"), ("mac os", "macos"), ("cros", "chromeos"),
                                       ("linux", "linux")) if key in u), "other")
    br = next((name for key, name in (("edg/", "edge"), ("opr/", "opera"), ("samsungbrowser", "samsung"),
                                      ("fbav", "facebook-app"), ("instagram", "instagram-app"),
                                      ("firefox", "firefox"), ("fxios", "firefox"), ("crios", "chrome"),
                                      ("chrome", "chrome"), ("safari", "safari")) if key in u), "other")
    bot = any(k in u for k in ("bot", "crawler", "spider", "headless", "lighthouse", "preview"))
    return {"device": device, "os": os_, "browser": br, "bot_ua": bot}


def validate_replay_header(h: object) -> str | None:
    if not isinstance(h, dict):
        return "not an object"
    want = {"v", "kind", "vid", "pv", "variant", "forced", "iat", "build", "sig", "seq", "enc", "t_ms"}
    if set(h) != want:
        return f"keys: missing {sorted(want - set(h))}, unexpected {sorted(set(h) - want)[:5]}"
    if h["v"] != 1 or h["kind"] != "rr" or h["enc"] not in ("gzip", "json"):
        return "version/kind/enc"
    if not (_is_hex(h["vid"], 32) and _is_hex(h["pv"], 16) and _is_hex(h["sig"], 64)
            and _is_hex(h["build"], 16)) or not _is_int(h["iat"], 0, 2**40):
        return "ids"
    if h["variant"] not in VARIANTS or not isinstance(h["forced"], bool):
        return "variant/flags"
    if not _is_int(h["seq"], 1, MAX_TRACE_SEQ) or not _is_int(h["t_ms"], 0, MAX_T_MS):
        return "seq/t_ms"
    return None


def unpack_replay(enc: str, data: bytes) -> list | None:
    """rrweb events from a batch, or None if it isn't a bounded JSON list of rrweb events."""
    import zlib

    if enc == "gzip":
        d = zlib.decompressobj(wbits=31)
        try:
            raw = d.decompress(data, MAX_RR_UNPACKED + 1)
        except zlib.error:
            return None
        if len(raw) > MAX_RR_UNPACKED or d.unconsumed_tail:
            return None
    else:
        raw = data
    try:
        evs = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(evs, list) or not evs or len(evs) > 20000:
        return None
    for e in evs:
        if not (isinstance(e, dict) and _is_int(e.get("type"), 0, 10)
                and isinstance(e.get("timestamp"), (int, float)) and not isinstance(e.get("timestamp"), bool)):
            return None
    return evs


def _deltas_ok(xs: object, width: int, t_max: int, lims: tuple[int, ...]) -> bool:
    """A flat delta-encoded stream: the first ``width`` ints are absolute (t, coords...), the
    rest are deltas; every running value must stay in range and time must not go backwards."""
    if not isinstance(xs, list) or len(xs) % width or len(xs) > width * MAX_SAMPLES:
        return False
    if not all(isinstance(x, int) and not isinstance(x, bool) for x in xs):
        return False
    cur = [0] * width
    for i in range(0, len(xs), width):
        for j in range(width):
            cur[j] = xs[i + j] if i == 0 else cur[j] + xs[i + j]
        if not 0 <= cur[0] <= t_max or (i and xs[i] < 0):
            return False
        if not all(0 <= cur[j] <= lims[j - 1] for j in range(1, width)):
            return False
    return True


def _label_ok(x: object) -> bool:
    return isinstance(x, str) and len(x) <= MAX_LABEL and all(c.isprintable() for c in x)


def validate_trace(ev: object, n_units: int, n_first: int, n_hover: int) -> str | None:
    """None if ev is a well-formed trace batch, else the reason it is not."""
    if not isinstance(ev, dict):
        return "not an object"
    want = {"v", "kind", "vid", "pv", "variant", "forced", "iat", "build", "sig", "seq", "t_ms", "vw", "vh",
            "doc_h", "units", "m", "s", "c", "h", "vis", "final"}
    if set(ev) != want:
        return f"keys: missing {sorted(want - set(ev))}, unexpected {sorted(set(ev) - want)[:5]}"
    if ev["v"] != 1 or ev["kind"] != "trace":
        return "version/kind"
    if not (_is_hex(ev["vid"], 32) and _is_hex(ev["pv"], 16) and _is_hex(ev["sig"], 64)
            and _is_hex(ev["build"], 16)):
        return "ids"
    if ev["variant"] not in VARIANTS or not isinstance(ev["forced"], bool) or not isinstance(ev["final"], bool):
        return "variant/flags"
    if not _is_int(ev["iat"], 0, 2**40) or not _is_int(ev["seq"], 1, MAX_TRACE_SEQ):
        return "iat/seq"
    t = ev["t_ms"]
    if not _is_int(t, 0, MAX_T_MS):
        return "t_ms"
    for k in ("vw", "vh", "doc_h"):
        if not _is_int(ev[k], 0, MAX_PX):
            return k
    if ev["vw"] % 32 or ev["vh"] % 32:
        return "window size must be rounded to 32 px"
    u = ev["units"]
    if (not isinstance(u, list) or len(u) != n_units or not all(
            isinstance(r, list) and len(r) == 2 and all(_is_int(x, -1, MAX_PX) for x in r) for r in u)):
        return "units"
    if not _deltas_ok(ev["m"], 3, t, (MAX_PX, MAX_PX)):
        return "m"
    if not _deltas_ok(ev["s"], 2, t, (MAX_PX,)):
        return "s"
    c = ev["c"]
    if not isinstance(c, list) or len(c) > MAX_CLICKS or not all(
            isinstance(r, list) and len(r) == 7 and _is_int(r[0], 0, t) and _is_int(r[1], 0, MAX_PX)
            and _is_int(r[2], 0, MAX_PX) and _is_int(r[3], -1, n_units - 1) and _is_int(r[4], -1, n_first - 1)
            and _is_int(r[5], 0, 2) and _label_ok(r[6]) for r in c):
        return "c"
    h = ev["h"]
    if not isinstance(h, list) or len(h) > MAX_HOVERS or not all(
            isinstance(r, list) and len(r) == 3 and _is_int(r[0], 0, t) and _is_int(r[1], r[0] if
            isinstance(r[0], int) else 0, t) and _is_int(r[2], 0, n_hover - 1) for r in h):
        return "h"
    vis = ev["vis"]
    if not isinstance(vis, list) or len(vis) > MAX_VIS or not all(
            isinstance(r, list) and len(r) == 2 and _is_int(r[0], 0, t) and _is_int(r[1], 0, 1) for r in vis):
        return "vis"
    return None


def parse_origins(spec: str) -> dict[str, str]:
    """'a=https://site-a.example,b=https://site-b.example' -> {origin: variant}."""
    out = {}
    for part in filter(None, (x.strip() for x in spec.split(","))):
        v, _, o = part.partition("=")
        if v in VARIANTS and o.startswith(("https://", "http://")):
            out[o.rstrip("/")] = v
    return out


class Collector:
    """Request handling, independent of the web framework."""

    def __init__(self, site_dir: Path, store, *, key: bytes, is_collecting: Callable[[], bool],
                 clock: Callable[[], float] = time.time, rng: Callable[[], str] | None = None,
                 max_bytes: int = MAX_BYTES, max_page_views: int = MAX_PAGE_VIEWS,
                 max_per_day: int = MAX_RECORDS_PER_DAY, origins: dict[str, str] | None = None):
        self.site = Path(site_dir)
        # The store owner's two deployed sites (origin -> variant): the tracker runs there and calls us
        # cross-origin. Only these origins may fetch a page-view token or post events, each for its own variant.
        self.origins = {o.rstrip("/"): v for o, v in (origins or {}).items() if v in VARIANTS}
        self.store, self.key, self.is_collecting, self.clock = store, key, is_collecting, clock
        self.pick = rng or (lambda: secrets.choice(VARIANTS))
        self.max_bytes, self.max_page_views = max_bytes, max_page_views
        self.salt = secrets.token_bytes(16)  # per process, never stored: IP hashes can't be linked later
        self.page_rate = RateLimiter(*RATE_PAGE, clock=clock)
        self.event_rate = RateLimiter(*RATE_EVENT, clock=clock)
        self.trace_rate = RateLimiter(*RATE_TRACE, clock=clock)
        self.rr_rate = RateLimiter(*RATE_RR, clock=clock)
        self.meta_rate = RateLimiter(*RATE_PAGE, clock=clock)
        self.last_rr: dict[str, tuple[int, float, int]] = {}  # pv -> (seq, time, bytes)
        self.meta_seen: set[str] = set()
        self.pv_returning: dict[str, bool] = {}
        self.max_per_day = max_per_day
        self.day_count: tuple[str, int] | None = None  # (UTC day, records stored that day)
        self.last_trace: dict[str, tuple[int, float]] = {}  # pv -> (seq, time)
        self.lock = threading.Lock()
        self.last_seq: dict[str, tuple[int, float]] = {}  # pv -> (seq, time)
        self.pv_ip_loads: dict[str, int] = {}  # pv -> page loads from its IP in the window

        from adtest.site.build import build_id, hash_tree  # local import: keeps tests light
        manifest = json.loads((self.site / "manifest.json").read_text())
        actual = hash_tree(self.site)
        if actual != manifest["files"]:
            raise RuntimeError("site files differ from manifest.json; rebuild with adtest.site.build")
        self.build = build_id(actual)
        if self.build != manifest["build_id"]:
            raise RuntimeError("build_id mismatch")
        self.cfg = json.loads((self.site / "_t" / "site_config.json").read_text())
        self.n_units = len(self.cfg["units"])
        self.n_aux = len(self.cfg.get("aux", []))
        self.n_cta = max(1, min(8, len(self.cfg.get("cta", {}).get("labels", [])) or 8))
        self.n_first = len(self.cfg.get("first_step", []))
        self.n_hover = len(self.cfg.get("hover", []))
        self.routes = {r: f"{r.strip('/')}/index.html" if r.strip("/") else "index.html"
                       for r in manifest["routes"]}
        self.pages = {(v, r): (self.site / v / f).read_text() for v in VARIANTS for r, f in self.routes.items()}

    # -- signing ------------------------------------------------------------
    def _mac(self, msg: str) -> str:
        return hmac.new(self.key, msg.encode(), hashlib.sha256).hexdigest()

    def token(self, vid: str, pv: str, variant: str, forced: bool, iat: int) -> str:
        return self._mac(f"pv|{vid}|{pv}|{variant}|{int(forced)}|{iat}|{self.build}")

    def cookie_value(self, vid: str, variant: str) -> str:
        return f"{vid}.{variant}.{self._mac(f'ck|{vid}|{variant}')[:32]}"

    def parse_cookie(self, header: str) -> tuple[str, str] | None:
        for part in header.split(";"):
            name, _, val = part.strip().partition("=")
            if name != COOKIE:
                continue
            bits = val.split(".")
            if len(bits) == 3 and _is_hex(bits[0], 32) and bits[1] in VARIANTS and hmac.compare_digest(
                    bits[2], self._mac(f"ck|{bits[0]}|{bits[1]}")[:32]):
                return bits[0], bits[1]
        return None

    def ip_key(self, ip: str) -> str:
        return hashlib.sha256(self.salt + ip.encode()).hexdigest()[:24]

    # -- routing ------------------------------------------------------------
    def handle(self, method: str, path: str, query: str, headers: dict[str, str], body: bytes,
               client_ip: str) -> Response:
        r = self._route(method, path, query, headers, body, client_ip)
        if path.startswith("/_t/") and self._allowed_origin(headers):
            r.headers = list(r.headers) + self._cors(headers)
        return r

    def _allowed_origin(self, headers: dict[str, str]) -> str | None:
        o = headers.get("origin", "").rstrip("/")
        return o if o and o in self.origins else None

    def _cors(self, headers: dict[str, str]) -> list[tuple[str, str]]:
        o = self._allowed_origin(headers)
        return [("access-control-allow-origin", o), ("vary", "origin")] if o else []

    def ext_config(self, query: str, headers: dict[str, str], client_ip: str) -> Response:
        """GET /_t/cfg?v=a|b[&vt=...]: a page-view token and the tracker config for the store owner's deployed
        site. The origin must be one of the two allowed sites and v must be that site's variant. The visitor id
        comes back as a signed value (vt) the tracker keeps in the site's own localStorage."""
        origin = self._allowed_origin(headers)
        q = parse_qs(query)
        variant = (q.get("v") or [""])[0]
        if not origin or self.origins[origin] != variant:
            return Response(403, b"origin not allowed for this variant", [("content-type", "text/plain")])
        ipk = self.ip_key(client_ip)
        prior_loads = self.page_rate.count(ipk)
        if not self.page_rate.allow(ipk):
            return Response(429, b"slow down", [("content-type", "text/plain"), ("retry-after", "60")])
        opted_out = _opted_out(headers)
        got = self.parse_cookie(f"{COOKIE}=" + (q.get("vt") or [""])[0])
        got = got if got and got[1] == variant else None
        vid = got[0] if got else secrets.token_hex(16)
        pv, iat = secrets.token_hex(8), int(self.clock())
        self._note_pv(pv, prior_loads, bool(got), opted_out)
        base = ("http://" if headers.get("host", "").split(":")[0] in ("127.0.0.1", "localhost") else "https://") \
            + headers.get("host", "")
        cfg = self._config(vid, pv, variant, False, iat, opted_out, base=base)
        cfg["vt"] = "" if opted_out else self.cookie_value(vid, variant)
        cfg["landing"] = "/"
        return Response(200, json.dumps(cfg, separators=(",", ":")).encode(),
                        [("content-type", "application/json"), ("cache-control", "no-store")])

    def _note_pv(self, pv: str, prior_loads: int, returning: bool, opted_out: bool) -> None:
        with self.lock:
            # page loads from this IP in the last 10 minutes (a count, not an identifier):
            # attached to this page view's events so the analysis can drop busy sources
            if not opted_out:
                while len(self.pv_ip_loads) >= 100_000:  # oldest first (dicts keep insertion order)
                    self.pv_ip_loads.pop(next(iter(self.pv_ip_loads)))
                self.pv_ip_loads[pv] = prior_loads
                if len(self.pv_returning) >= 100_000:
                    self.pv_returning.pop(next(iter(self.pv_returning)))
                self.pv_returning[pv] = returning

    def _config(self, vid: str, pv: str, variant: str, forced: bool, iat: int, opted_out: bool,
                base: str = "") -> dict:
        return {"collect": bool(self.is_collecting()) and not opted_out, "endpoint": base + "/_t/e",
                "privacy": base + "/_t/privacy",
                "vid": vid, "pv": pv, "variant": variant, "forced": forced, "iat": iat,
                "build": self.build, "sig": self.token(vid, pv, variant, forced, iat),
                "units": [{"name": u["name"], "sel": u["sel"]} for u in self.cfg["units"]],
                "cta": {**{k: self.cfg["cta"][k] for k in ("sel", "text") if k in self.cfg.get("cta", {})},
                        "max": self.n_cta},
                "checkout": self.cfg.get("checkout", {}), "aux": self.cfg.get("aux", []),
                "first_step": self.cfg.get("first_step", []), "hover": self.cfg.get("hover", []),
                "trace_endpoint": base + "/_t/x", "meta_endpoint": base + "/_t/m",
                "replay_endpoint": base + "/_t/r", "replay_max_bytes": MAX_RR_PER_PV}

    def _route(self, method: str, path: str, query: str, headers: dict[str, str], body: bytes,
               client_ip: str) -> Response:
        if method == "GET" and path == "/_t/cfg":
            return self.ext_config(query, headers, client_ip)
        if method == "OPTIONS" and path.startswith("/_t/"):
            if not self._allowed_origin(headers):
                return Response(403, b"origin not allowed", [("content-type", "text/plain")])
            return Response(204, b"", [("access-control-allow-methods", "GET, POST"),
                                       ("access-control-allow-headers", "content-type"),
                                       ("access-control-max-age", "600")])
        if method == "GET" and path in self.routes:
            return self.page(path, query, headers, client_ip)
        if method == "GET" and path.rstrip("/") in AD_ENTRY:
            return self.ad_entry(AD_ENTRY[path.rstrip("/")], query, headers)
        if method == "POST" and path == "/_t/e":
            return self.event(headers, body, client_ip)
        if method == "POST" and path == "/_t/x":
            return self.event(headers, body, client_ip, trace=True)
        if method == "POST" and path == "/_t/m":
            return self.meta(headers, body, client_ip)
        if method == "POST" and path == "/_t/r":
            return self.replay(headers, body, client_ip)
        if method == "GET" and path == "/_t/privacy":
            return self.static("_t/privacy.html")
        if method == "GET" and path == "/_t/tracker.js":
            return self.static("_t/tracker.js")
        if method == "GET" and path == "/_t/rrweb.js":
            return self.static("_t/rrweb.js")
        if method == "GET" and path == "/healthz":
            return Response(200, b"ok", [("content-type", "text/plain")])
        if method == "GET":
            for v in VARIANTS:
                if path.startswith(f"/_{v}/"):
                    return self.static(f"{v}{path}", immutable=True)
            if path.startswith("/_m/"):
                return self.static(path.lstrip("/"), immutable=True)
        return Response(404, b"not found", [("content-type", "text/plain")])

    def _security_headers(self) -> list[tuple[str, str]]:
        return [("content-security-policy", CSP), ("x-content-type-options", "nosniff"),
                ("referrer-policy", "no-referrer"), ("x-frame-options", "DENY"),
                ("permissions-policy", "camera=(), microphone=(), geolocation=()")]

    def static(self, rel: str, immutable: bool = False) -> Response:
        root = self.site.resolve()
        p = (self.site / rel).resolve()
        if root not in p.parents or not p.is_file() or p.name == "manifest.json":
            return Response(404, b"not found", [("content-type", "text/plain")])
        cache = "public, max-age=31536000, immutable" if immutable else "no-cache"
        return Response(200, p.read_bytes(), [("content-type", CTYPES.get(p.suffix, "application/octet-stream")),
                                              ("cache-control", cache)] + self._security_headers())

    def ad_entry(self, variant: str, query: str, headers: dict[str, str]) -> Response:
        """Assignment by ad: /a and /b (one ad each) send the visitor to / with that variant in the signed cookie,
        keeping the ad's query string (UTM). Sticky: a visitor who already has a cookie keeps its variant, so
        nobody sees both pages. Opted-out browsers (GPC/DNT) get the variant as a forced, unlogged view."""
        q = f"?{query}" if query else ""
        hdrs = [("cache-control", "no-store")] + self._security_headers()
        if _opted_out(headers):
            return Response(302, b"", hdrs + [("location", f"/?v={variant}" + (f"&{query}" if query else ""))])
        if not self.parse_cookie(headers.get("cookie", "")):
            vid = secrets.token_hex(16)
            hdrs.append(("set-cookie", f"{COOKIE}={self.cookie_value(vid, variant)}; Max-Age={COOKIE_MAX_AGE}; "
                                       "Path=/; HttpOnly; Secure; SameSite=Lax"))
        return Response(302, b"", hdrs + [("location", "/" + q)])

    def page(self, route: str, query: str, headers: dict[str, str], client_ip: str) -> Response:
        ipk = self.ip_key(client_ip)
        prior_loads = self.page_rate.count(ipk)  # earlier loads from this IP in the window
        if not self.page_rate.allow(ipk):
            return Response(429, b"slow down", [("content-type", "text/plain"), ("retry-after", "60")])
        # Global Privacy Control / Do Not Track: no cookie, nothing collected (the page still works)
        opted_out = _opted_out(headers)
        forced_v = (parse_qs(query).get("v") or [""])[0]
        forced = forced_v in VARIANTS
        set_cookie = None
        got = None if forced else self.parse_cookie(headers.get("cookie", ""))
        if forced:
            vid, variant = secrets.token_hex(16), forced_v
        elif got:
            vid, variant = got
        else:
            vid, variant = secrets.token_hex(16), self.pick()
            if not opted_out:
                set_cookie = (f"{COOKIE}={self.cookie_value(vid, variant)}; Max-Age={COOKIE_MAX_AGE}; "
                              "Path=/; HttpOnly; Secure; SameSite=Lax")
        if opted_out and re.search(rf"(?:^|;\s*){COOKIE}=", headers.get("cookie", "")):
            set_cookie = f"{COOKIE}=; Max-Age=0; Path=/; HttpOnly; Secure; SameSite=Lax"  # forget it
        pv, iat = secrets.token_hex(8), int(self.clock())
        self._note_pv(pv, prior_loads, bool(got), opted_out)
        cfg = self._config(vid, pv, variant, forced, iat, opted_out)
        # "</" can't appear in the JSON (it would end the <script>); escape it
        blob = json.dumps(cfg, separators=(",", ":")).replace("</", "<\\/")
        html = self.pages[(variant, route)].replace("__ADTEST_CONFIG__", blob, 1)
        hdrs = [("content-type", "text/html; charset=utf-8"), ("cache-control", "no-store")]
        hdrs += self._security_headers()
        if set_cookie:
            hdrs.append(("set-cookie", set_cookie))
        return Response(200, html.encode(), hdrs)

    def _fits(self, rec: dict) -> bool:
        """Whether rec still fits under the total storage cap (checked before writing it)."""
        n = len(json.dumps(rec, sort_keys=True, separators=(",", ":"))) + 1
        return self.store.bytes + n <= self.max_bytes

    def _day_ok(self, now: float) -> bool:
        """The per-UTC-day cap, counted from the store when the day (or the process) starts."""
        day = time.strftime("%Y-%m-%d", time.gmtime(now))
        if self.day_count is None or self.day_count[0] != day:
            self.day_count = (day, self.store.count_day(day))
        return self.day_count[1] < self.max_per_day

    def _gate(self, headers: dict[str, str], body: bytes, client_ip: str, limit: int,
              rate: "RateLimiter") -> Response | None:
        """Checks shared by every POST: switch, same origin, opt-out, size, rate."""
        if not self.is_collecting():
            return Response(503, b"collection is off", [("content-type", "text/plain")])
        origin, host = headers.get("origin", ""), headers.get("host", "")
        local = host.split(":")[0] in ("127.0.0.1", "localhost")  # the Modal check serves plain http
        ext = self._allowed_origin(headers)  # the store owner's deployed A/B sites
        if not host or (origin not in ({f"https://{host}"} | ({f"http://{host}"} if local else set())) and not ext):
            return Response(403, b"cross-origin", [("content-type", "text/plain")])
        if _opted_out(headers):
            return Response(204)
        if headers.get("sec-fetch-site") not in (None, "same-origin") and not ext:
            return Response(403, b"cross-site", [("content-type", "text/plain")])
        if len(body) > limit:
            return Response(413, b"too large", [("content-type", "text/plain")])
        if not rate.allow(self.ip_key(client_ip)):
            return Response(429, b"slow down", [("content-type", "text/plain")])
        return None

    def _signed(self, ev: dict, now: float, t_ms: int = 0, headers: dict[str, str] | None = None) -> Response | None:
        """None if ev carries a fresh, valid page-view token for this build (and, from a deployed site, is for
        that site's own variant); else the response."""
        o = self._allowed_origin(headers or {})
        if o and self.origins[o] != ev.get("variant"):
            return Response(403, b"variant does not match the site", [("content-type", "text/plain")])
        if ev["build"] != self.build:
            return Response(204)
        good = self.token(ev["vid"], ev["pv"], ev["variant"], ev["forced"], ev["iat"])
        if not hmac.compare_digest(ev["sig"], good):
            return Response(403, b"bad token", [("content-type", "text/plain")])
        if not (0 <= now - ev["iat"] <= TOKEN_TTL_S) or t_ms > (now - ev["iat"] + 60) * 1000:
            return Response(204)
        return None

    def meta(self, headers: dict[str, str], body: bytes, client_ip: str) -> Response:
        drop = Response(204)
        bad = self._gate(headers, body, client_ip, MAX_BODY, self.meta_rate)
        if bad:
            return bad
        try:
            ev = json.loads(body)
        except (ValueError, UnicodeDecodeError):
            return Response(400, b"bad json", [("content-type", "text/plain")])
        why = validate_meta(ev)
        if why:
            return Response(400, f"bad meta: {why}".encode(), [("content-type", "text/plain")])
        now = self.clock()
        bad = self._signed(ev, now, headers=headers)
        if bad:
            return bad
        with self.lock:
            if ev["pv"] in self.meta_seen or len(self.meta_seen) >= self.max_page_views:
                return drop
            rec = {k: v for k, v in ev.items() if k != "sig"}
            rec.update(classify_ua(headers.get("user-agent", "")))  # the user agent itself is not kept
            rec["returning"] = self.pv_returning.get(ev["pv"])
            rec["received"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))
            if not self._fits(rec) or not self._day_ok(now):
                return drop
            self.meta_seen.add(ev["pv"])
            self.day_count = (self.day_count[0], self.day_count[1] + 1)
            self.store.append(rec)
        return drop

    def replay(self, headers: dict[str, str], body: bytes, client_ip: str) -> Response:
        drop = Response(204)
        bad = self._gate(headers, body, client_ip, MAX_RR_BODY, self.rr_rate)
        if bad:
            return bad
        head, sep, data = body.partition(b"\n")
        if not sep or len(head) > 1024:
            return Response(400, b"bad replay batch", [("content-type", "text/plain")])
        try:
            h = json.loads(head)
        except (ValueError, UnicodeDecodeError):
            return Response(400, b"bad json", [("content-type", "text/plain")])
        why = validate_replay_header(h)
        if why:
            return Response(400, f"bad replay header: {why}".encode(), [("content-type", "text/plain")])
        now = self.clock()
        bad = self._signed(h, now, h["t_ms"], headers=headers)
        if bad:
            return bad
        if unpack_replay(h["enc"], data) is None:
            return Response(400, b"bad replay events", [("content-type", "text/plain")])
        gz = data if h["enc"] == "gzip" else _gzip(data)
        with self.lock:
            prev = self.last_rr.get(h["pv"])
            if prev is None:
                # after a restart, the cap and the sequence continue from what is on disk
                seq0, bytes0 = self.store.pv_replay(h["pv"])
                if seq0 >= 0:
                    prev = (seq0, now, bytes0)
            if prev is None and len(self.last_rr) >= self.max_page_views:
                return drop
            if prev is not None and (h["seq"] <= prev[0] or prev[2] + len(gz) > MAX_RR_PER_PV):
                return drop
            rec = {"v": 1, "kind": "rr", "vid": h["vid"], "pv": h["pv"], "variant": h["variant"],
                   "forced": h["forced"], "iat": h["iat"], "build": h["build"], "seq": h["seq"],
                   "t_ms": h["t_ms"], "bytes": len(gz),
                   "received": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))}
            if (self.store.replay_bytes() + len(gz) > MAX_RR_BYTES or not self._fits(rec)
                    or not self._day_ok(now)):
                return drop
            self.last_rr[h["pv"]] = (h["seq"], now, (prev[2] if prev else 0) + len(gz))
            self.day_count = (self.day_count[0], self.day_count[1] + 1)
            self.store.put_replay(h["pv"], h["seq"], gz)
            self.store.append(rec)
        return drop

    def event(self, headers: dict[str, str], body: bytes, client_ip: str, trace: bool = False) -> Response:
        """A summary snapshot (/_t/e) or an interaction-trace batch (/_t/x). Browsers always
        send Origin on POST; requiring it stops casual cross-site and header-less posts. It
        is not a defence against a scripted client (see README)."""
        drop = Response(204)  # the client never learns why: nothing to probe
        bad = self._gate(headers, body, client_ip, MAX_TRACE_BODY if trace else MAX_BODY,
                         self.trace_rate if trace else self.event_rate)
        if bad:
            return bad
        try:
            ev = json.loads(body)
        except (ValueError, UnicodeDecodeError):
            return Response(400, b"bad json", [("content-type", "text/plain")])
        why = (validate_trace(ev, self.n_units, self.n_first, self.n_hover) if trace
               else validate_event(ev, self.n_units, self.n_aux, self.n_cta, self.n_first))
        if why:
            return Response(400, f"bad event: {why}".encode(), [("content-type", "text/plain")])
        now = self.clock()
        bad = self._signed(ev, now, ev["t_ms"], headers=headers)  # also: no more time on the page than has passed
        if bad:
            return bad
        seqs = self.last_trace if trace else self.last_seq
        gap = MIN_EVENT_GAP_S / 2 if trace else MIN_EVENT_GAP_S
        with self.lock:
            prev = seqs.get(ev["pv"])
            if prev is None and len(seqs) >= self.max_page_views:
                return drop
            if prev is not None and (ev["seq"] <= prev[0] or now - prev[1] < gap):
                return drop
            rec = {k: v for k, v in ev.items() if k != "sig"}
            rec["received"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))
            # None if unknown (after a restart); the analysis counts unknown as busy
            rec["ip_loads_10min"] = self.pv_ip_loads.get(ev["pv"])
            if not self._fits(rec) or not self._day_ok(now):
                return drop
            seqs[ev["pv"]] = (ev["seq"], now)
            self.day_count = (self.day_count[0], self.day_count[1] + 1)
            self.store.append(rec)
        return drop


# ---------------------------------------------------------------------------
# Adapters: ASGI (Modal) and stdlib http.server (in-container checks)
# ---------------------------------------------------------------------------


def client_ip(scope: dict, headers: dict[str, str], trust_forwarded: bool = True) -> str:
    """The peer address; behind a proxy (a private/loopback peer), the right-most
    X-Forwarded-For entry, i.e. the one our own proxy added (left-most entries are
    whatever the client claimed, so they can't be trusted for rate limits)."""
    import ipaddress

    peer = (scope.get("client") or ("0.0.0.0", 0))[0]
    xff = headers.get("x-forwarded-for", "")
    try:
        addr = ipaddress.ip_address(peer)
        behind_proxy = addr.is_private or addr.is_loopback
    except ValueError:
        behind_proxy = True
    if trust_forwarded and xff and behind_proxy:
        return xff.split(",")[-1].strip()
    return peer


def asgi(collector: Collector, *, trust_forwarded: bool = True):
    async def app(scope, receive, send):
        if scope["type"] == "lifespan":
            while True:
                msg = await receive()
                if msg["type"] == "lifespan.startup":
                    await send({"type": "lifespan.startup.complete"})
                elif msg["type"] == "lifespan.shutdown":
                    await send({"type": "lifespan.shutdown.complete"})
                    return
        if scope["type"] != "http":
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        body = b""
        while True:
            msg = await receive()
            body += msg.get("body", b"")
            if len(body) > MAX_RR_BODY + 1 or not msg.get("more_body"):
                break
        ip = client_ip(scope, headers, trust_forwarded)
        r = collector.handle(scope["method"], scope["path"], scope.get("query_string", b"").decode("latin-1"),
                             headers, body, ip)
        await send({"type": "http.response.start", "status": r.status,
                    "headers": [(k.encode(), v.encode()) for k, v in r.headers]})
        await send({"type": "http.response.body", "body": r.body})
    return app


def serve_in_thread(collector: Collector, port: int = 8765):
    """Plain http.server on 127.0.0.1 (for scans and browser checks inside a container)."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class H(BaseHTTPRequestHandler):
        def _go(self, method: str) -> None:
            path, _, query = self.path.partition("?")
            n = int(self.headers.get("content-length") or 0)
            body = self.rfile.read(min(n, MAX_RR_BODY + 1)) if n else b""
            hdrs = {k.lower(): v for k, v in self.headers.items()}
            r = collector.handle(method, path, query, hdrs, body, self.client_address[0])
            self.send_response(r.status)
            for k, v in r.headers:
                self.send_header(k, v)
            self.send_header("content-length", str(len(r.body)))
            self.end_headers()
            self.wfile.write(r.body)

        def do_GET(self):  # noqa: N802
            self._go("GET")

        def do_POST(self):  # noqa: N802
            self._go("POST")

        def log_message(self, *a):  # quiet
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", port), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


# ---------------------------------------------------------------------------
# Modal app (deployed only by Krish, when he runs the test)
# ---------------------------------------------------------------------------

try:
    import modal
except ImportError:  # unit tests don't need Modal
    modal = None

if modal is not None:
    app = modal.App("legible-adtest")
    data_vol = modal.Volume.from_name("legible-adtest-data", create_if_missing=True)
    state = modal.Dict.from_name("legible-adtest-state", create_if_missing=True)
    image = (modal.Image.debian_slim(python_version="3.12")
             .add_local_python_source("adtest", "bench")
             .add_local_dir(BUILD_DIR, "/site"))

    class VolumeStore:
        """Append-only JSONL on the Volume: one file per container and UTC day (named
        YYYYMMDDT..., so a day's records can be counted after a restart), committed every 15 s."""

        def __init__(self, root: Path):
            self.dir = root / "events"
            self.dir.mkdir(parents=True, exist_ok=True)
            self.bytes = sum(p.stat().st_size for p in self.dir.glob("*.jsonl"))
            self.rr_dir = root / "rr"
            self.rr_dir.mkdir(parents=True, exist_ok=True)
            self.rr_bytes = sum(p.stat().st_size for p in self.rr_dir.rglob("*.json.gz"))
            self.day, self.fh = "", None
            self.last_commit = 0.0

        def put_replay(self, pv: str, seq: int, gz: bytes) -> None:
            d = self.rr_dir / pv  # pv is 16 hex chars, checked by the schema
            d.mkdir(exist_ok=True)
            (d / f"{seq:05d}.json.gz").write_bytes(gz)
            self.rr_bytes += len(gz)

        def replay_bytes(self) -> int:
            return self.rr_bytes

        def pv_replay(self, pv: str) -> tuple[int, int]:
            """(highest stored seq or -1, stored bytes) for one page view, from the Volume."""
            files = list((self.rr_dir / pv).glob("*.json.gz"))
            return (max((int(p.name.split(".")[0]) for p in files), default=-1),
                    sum(p.stat().st_size for p in files))

        def _open(self) -> None:
            day = time.strftime("%Y%m%d", time.gmtime())
            if day != self.day:
                if self.fh:
                    self.commit()
                    self.fh.close()
                self.day = day
                name = f"{time.strftime('%Y%m%dT%H%M%S', time.gmtime())}-{secrets.token_hex(4)}.jsonl"
                self.fh = (self.dir / name).open("a")

        def count_day(self, day: str) -> int:  # day: YYYY-MM-DD
            return sum(p.read_bytes().count(b"\n") for p in self.dir.glob(f"{day.replace('-', '')}T*.jsonl"))

        def append(self, record: dict) -> None:
            self._open()
            line = json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n"
            self.fh.write(line)
            self.fh.flush()
            self.bytes += len(line)
            if time.time() - self.last_commit > 15:
                self.commit()

        def commit(self) -> None:
            if self.fh is None:
                return
            self.fh.flush()
            os.fsync(self.fh.fileno())
            data_vol.commit()
            self.last_commit = time.time()

    def _key() -> bytes:
        p = Path("/data/hmac.key")
        if not p.exists():
            p.write_bytes(secrets.token_bytes(32))
            data_vol.commit()
        return p.read_bytes()

    # ADTEST_ORIGINS="a=https://<site A>,b=https://<site B>" at deploy time (adtest/launch.sh sets it)
    @app.cls(image=image, volumes={"/data": data_vol}, max_containers=1, scaledown_window=600, timeout=600,
             secrets=[modal.Secret.from_dict({"ADTEST_ORIGINS": os.environ.get("ADTEST_ORIGINS", "")})])
    @modal.concurrent(max_inputs=50)
    class Site:
        @modal.enter()
        def start(self):
            self._flag = (0.0, False)
            self.store = VolumeStore(Path("/data"))
            self.collector = Collector(Path("/site"), self.store, key=_key(), is_collecting=self.collecting,
                                       origins=parse_origins(os.environ.get("ADTEST_ORIGINS", "")))

        def collecting(self) -> bool:
            t, v = self._flag
            if time.time() - t > 1:  # re-read the switch at most every second
                v = bool(state.get("collect", False))  # OFF unless switched on
                self._flag = (time.time(), v)
            return v

        @modal.exit()
        def stop(self):
            self.store.commit()

        @modal.asgi_app(label="legible-adtest")
        def web(self):
            return asgi(self.collector)

    @app.function(image=image, volumes={"/data": data_vol}, timeout=1800)
    def dump() -> bytes:
        data_vol.reload()
        files = sorted(Path("/data/events").glob("*.jsonl"))
        return b"".join(p.read_bytes() for p in files)

    @app.function(image=image, volumes={"/data": data_vol}, timeout=1800)
    def dump_replays() -> bytes:
        """Every replay batch as one tar (rr/<page view>/<seq>.json.gz)."""
        import io
        import tarfile

        data_vol.reload()
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tar:
            for f in sorted(Path("/data/rr").rglob("*.json.gz")):
                tar.add(f, arcname=str(f.relative_to("/data")))
        return buf.getvalue()

    @app.local_entrypoint()
    def switch(off: bool = True):
        """--off stops collecting (the default state); --no-off starts it."""
        state["collect"] = not off
        print(f"collection {'OFF' if off else 'ON'}; takes effect within 5 s")

    @app.local_entrypoint()
    def export(out: str = "adtest/data/events.jsonl", replays: bool = True):
        """Events to --out; replay batches to rr/ next to it (--no-replays to skip)."""
        import io
        import tarfile

        data = dump.remote()
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_bytes(data)
        print(f"{out}: {data.count(b'\\n')} lines")
        if replays:
            root = Path(out).parent
            with tarfile.open(fileobj=io.BytesIO(dump_replays.remote()), mode="r") as tar:
                members = [m for m in tar.getmembers() if m.isfile() and m.name.startswith("rr/")
                           and ".." not in m.name and not m.name.startswith("/")]
                tar.extractall(root, members=members, filter="data")
            print(f"{root / 'rr'}: {len(members)} replay batches")
