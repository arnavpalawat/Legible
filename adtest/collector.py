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
  GET  /?v=a | /?v=b     force a variant (for scans and checks); such visits are marked
                         forced and left out of the analysis, and set no cookie
  GET  /_a/..., /_b/..., /_m/...   the variants' JS/CSS and the shared images
  GET  /_t/tracker.js, /_t/privacy
  POST /_t/e             one event snapshot (JSON, <= 2 KB)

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
COOKIE_MAX_AGE = 7 * 24 * 3600
TOKEN_TTL_S = 12 * 3600
MAX_BODY = 2048
MAX_SEQ = 2000
MAX_T_MS = 7_200_000
MAX_PX = 200_000
MAX_COUNT = 1000
MAX_BYTES = 200 * 1024 * 1024        # stop storing after this many bytes of events
MAX_PAGE_VIEWS = 50_000               # and after this many distinct page views
RATE_PAGE = (60, 600.0)               # 60 page loads per IP per 10 minutes
RATE_EVENT = (300, 600.0)             # 300 events per IP per 10 minutes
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


def _is_hex(s: object, n: int) -> bool:
    return isinstance(s, str) and len(s) == n and set(s) <= _HEX


def _is_int(x: object, lo: int, hi: int) -> bool:
    return isinstance(x, int) and not isinstance(x, bool) and lo <= x <= hi


def validate_event(ev: object, n_units: int, n_aux: int, n_cta: int) -> str | None:
    """None if ev is a well-formed event snapshot, else the reason it is not."""
    if not isinstance(ev, dict):
        return "not an object"
    want = {"v", "vid", "pv", "variant", "forced", "iat", "build", "sig", "seq", "t_ms",
            "active_ms", "max_y", "doc_h", "vw", "vh", "band_ms", "anchors_found", "cta",
            "cta_first_ms", "cta_band", "checkout", "aux", "final"}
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
    return None


class Collector:
    """Request handling, independent of the web framework."""

    def __init__(self, site_dir: Path, store, *, key: bytes, is_collecting: Callable[[], bool],
                 clock: Callable[[], float] = time.time, rng: Callable[[], str] | None = None,
                 max_bytes: int = MAX_BYTES, max_page_views: int = MAX_PAGE_VIEWS):
        self.site = Path(site_dir)
        self.store, self.key, self.is_collecting, self.clock = store, key, is_collecting, clock
        self.pick = rng or (lambda: secrets.choice(VARIANTS))
        self.max_bytes, self.max_page_views = max_bytes, max_page_views
        self.salt = secrets.token_bytes(16)  # per process, never stored: IP hashes can't be linked later
        self.page_rate = RateLimiter(*RATE_PAGE, clock=clock)
        self.event_rate = RateLimiter(*RATE_EVENT, clock=clock)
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
        if method == "GET" and path in self.routes:
            return self.page(path, query, headers, client_ip)
        if method == "POST" and path == "/_t/e":
            return self.event(headers, body, client_ip)
        if method == "GET" and path == "/_t/privacy":
            return self.static("_t/privacy.html")
        if method == "GET" and path == "/_t/tracker.js":
            return self.static("_t/tracker.js")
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
        with self.lock:
            # page loads from this IP in the last 10 minutes (a count, not an identifier):
            # attached to this page view's events so the analysis can drop busy sources
            if not opted_out:
                while len(self.pv_ip_loads) >= 100_000:  # oldest first (dicts keep insertion order)
                    self.pv_ip_loads.pop(next(iter(self.pv_ip_loads)))
                self.pv_ip_loads[pv] = prior_loads
        cfg = {"collect": bool(self.is_collecting()) and not opted_out, "endpoint": "/_t/e",
               "privacy": "/_t/privacy",
               "vid": vid, "pv": pv, "variant": variant, "forced": forced, "iat": iat,
               "build": self.build, "sig": self.token(vid, pv, variant, forced, iat),
               "units": [{"name": u["name"], "sel": u["sel"]} for u in self.cfg["units"]],
               "cta": {**{k: self.cfg["cta"][k] for k in ("sel", "text") if k in self.cfg.get("cta", {})},
                       "max": self.n_cta},
               "checkout": self.cfg.get("checkout", {}), "aux": self.cfg.get("aux", [])}
        # "</" can't appear in the JSON (it would end the <script>); escape it
        blob = json.dumps(cfg, separators=(",", ":")).replace("</", "<\\/")
        html = self.pages[(variant, route)].replace("__ADTEST_CONFIG__", blob, 1)
        hdrs = [("content-type", "text/html; charset=utf-8"), ("cache-control", "no-store")]
        hdrs += self._security_headers()
        if set_cookie:
            hdrs.append(("set-cookie", set_cookie))
        return Response(200, html.encode(), hdrs)

    def event(self, headers: dict[str, str], body: bytes, client_ip: str) -> Response:
        drop = Response(204)  # the client never learns why: nothing to probe
        if not self.is_collecting():
            return Response(503, b"collection is off", [("content-type", "text/plain")])
        # Browsers always send Origin on POST. Requiring it stops casual cross-site and
        # header-less posts; it is not a defence against a scripted client (see README).
        origin, host = headers.get("origin", ""), headers.get("host", "")
        local = host.split(":")[0] in ("127.0.0.1", "localhost")  # the Modal check serves plain http
        if not host or origin not in ({f"https://{host}"} | ({f"http://{host}"} if local else set())):
            return Response(403, b"cross-origin", [("content-type", "text/plain")])
        if _opted_out(headers):
            return drop
        if headers.get("sec-fetch-site") not in (None, "same-origin"):
            return Response(403, b"cross-site", [("content-type", "text/plain")])
        if len(body) > MAX_BODY:
            return Response(413, b"too large", [("content-type", "text/plain")])
        if not self.event_rate.allow(self.ip_key(client_ip)):
            return Response(429, b"slow down", [("content-type", "text/plain")])
        try:
            ev = json.loads(body)
        except (ValueError, UnicodeDecodeError):
            return Response(400, b"bad json", [("content-type", "text/plain")])
        why = validate_event(ev, self.n_units, self.n_aux, self.n_cta)
        if why:
            return Response(400, f"bad event: {why}".encode(), [("content-type", "text/plain")])
        now = self.clock()
        if ev["build"] != self.build:
            return drop
        good = self.token(ev["vid"], ev["pv"], ev["variant"], ev["forced"], ev["iat"])
        if not hmac.compare_digest(ev["sig"], good):
            return Response(403, b"bad token", [("content-type", "text/plain")])
        if not (0 <= now - ev["iat"] <= TOKEN_TTL_S) or ev["t_ms"] > (now - ev["iat"] + 60) * 1000:
            return drop  # stale token, or claims more time on page than has passed
        with self.lock:
            prev = self.last_seq.get(ev["pv"])
            if prev is None and len(self.last_seq) >= self.max_page_views:
                return drop
            if prev is not None and (ev["seq"] <= prev[0] or now - prev[1] < MIN_EVENT_GAP_S):
                return drop
            if self.store.bytes >= self.max_bytes:
                return drop
            self.last_seq[ev["pv"]] = (ev["seq"], now)
            rec = {k: v for k, v in ev.items() if k != "sig"}
            rec["received"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))
            # None if unknown (after a restart); the analysis counts unknown as busy
            rec["ip_loads_10min"] = self.pv_ip_loads.get(ev["pv"])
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
            if len(body) > MAX_BODY + 1 or not msg.get("more_body"):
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
            body = self.rfile.read(min(n, MAX_BODY + 1)) if n else b""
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
        """Append-only JSONL on the Volume, one file per container, committed every 15 s."""

        def __init__(self, root: Path):
            self.dir = root / "events"
            self.dir.mkdir(parents=True, exist_ok=True)
            self.bytes = sum(p.stat().st_size for p in self.dir.glob("*.jsonl"))
            self.path = self.dir / f"{time.strftime('%Y%m%dT%H%M%S', time.gmtime())}-{secrets.token_hex(4)}.jsonl"
            self.fh = self.path.open("a")
            self.last_commit = 0.0

        def append(self, record: dict) -> None:
            line = json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n"
            self.fh.write(line)
            self.fh.flush()
            self.bytes += len(line)
            if time.time() - self.last_commit > 15:
                self.commit()

        def commit(self) -> None:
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

    @app.cls(image=image, volumes={"/data": data_vol}, max_containers=1, scaledown_window=600, timeout=600)
    @modal.concurrent(max_inputs=50)
    class Site:
        @modal.enter()
        def start(self):
            self._flag = (0.0, False)
            self.store = VolumeStore(Path("/data"))
            self.collector = Collector(Path("/site"), self.store, key=_key(), is_collecting=self.collecting)

        def collecting(self) -> bool:
            t, v = self._flag
            if time.time() - t > 5:  # re-read the switch at most every 5 s
                v = bool(state.get("collect", False))  # OFF unless switched on
                self._flag = (time.time(), v)
            return v

        @modal.exit()
        def stop(self):
            self.store.commit()

        @modal.asgi_app(label="legible-adtest")
        def web(self):
            return asgi(self.collector)

    @app.function(image=image, volumes={"/data": data_vol})
    def dump() -> bytes:
        data_vol.reload()
        files = sorted(Path("/data/events").glob("*.jsonl"))
        return b"".join(p.read_bytes() for p in files)

    @app.local_entrypoint()
    def switch(off: bool = True):
        """--off stops collecting (the default state); --no-off starts it."""
        state["collect"] = not off
        print(f"collection {'OFF' if off else 'ON'}; takes effect within 5 s")

    @app.local_entrypoint()
    def export(out: str = "adtest/data/events.jsonl"):
        data = dump.remote()
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_bytes(data)
        n = data.count(b"\n")
        print(f"{out}: {n} event lines")
