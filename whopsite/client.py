"""A small Whop v1 API client for website apps: apps, app builds and files.

Every write goes through ``WhopSite`` methods that first read the app back from Whop and refuse unless the
app's owning company is the company that owns the API key, read from Whop (``GET /accounts/me``).
Owner-only: whoever runs it writes only to their own company's sites, and nobody can write to a store their key
does not own. ``WHOP_COMPANY_ID`` (environment or .env.local) is optional; when set it must name that same
company, or every write is refused. A build id is only promoted after Whop lists it under that same app, because a build does not
say which app it belongs to.

- Key from the environment or .env.local, never printed; ``Api-Version-Date`` pinned.
- Retries 429 and 5xx with backoff (``Retry-After`` honoured). POSTs carry one ``Idempotency-Key`` across
  their retries, so a retried create does not make two resources.
- ``promote`` returns the HTTP status too: 202 means Whop is still storing the build's files and will put it
  live by itself.
- The bearer key is only ever sent to api.whop.com. Uploads (presigned S3 PUT) and downloads (build
  ``file_url`` / ``source_url``) go out without it.

The HTTP layer is injectable (``transport=``) so tests run without the network. stdlib only.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Callable, Iterable

API = "https://api.whop.com/api/v1"
API_VERSION = "2026-12-09-3"  # same pin as mcp/src/whop.ts and bench/fixpass/catalog.py
USER_AGENT = "Legible whopsite"
REPO = Path(__file__).resolve().parents[1]
RETRY_STATUSES = {429, 500, 502, 503, 504}
TEST_APP_PREFIX = "legible-test-"  # the only apps this client may create or delete

# transport(method, url, headers, body_or_None) -> (status, response_headers, body_bytes)
Transport = Callable[[str, str, dict, bytes | None], tuple[int, dict, bytes]]


class WhopSiteError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class GuardError(Exception):
    """A write that would touch a company outside the allowlist, or anything this package never writes."""


def load_env(path: str | Path | None = None) -> dict:
    """WHOP_API_KEY and WHOP_COMPANY_ID from .env.local (this checkout's, else a parent's: worktrees sit
    under .claude/worktrees/<name>), overridden by the process environment. Never print the result."""
    candidates = [Path(path)] if path else [REPO / ".env.local", *[d / ".env.local" for d in REPO.parents[:3]]]
    env: dict[str, str] = {}
    for p in candidates:
        if p.is_file():
            for line in p.read_text().splitlines():
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    env[k.strip().removeprefix("export ").strip()] = v.strip().strip('"').strip("'")
            break
    for k in ("WHOP_API_KEY", "WHOP_COMPANY_ID"):
        if os.environ.get(k):
            env[k] = os.environ[k]
    return {k: env.get(k, "") for k in ("WHOP_API_KEY", "WHOP_COMPANY_ID")}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):  # a 3xx comes back as the response: the key never follows a redirect
        return None


_NO_REDIRECT = urllib.request.build_opener(_NoRedirect)


def urllib_transport(method: str, url: str, headers: dict, body: bytes | None) -> tuple[int, dict, bytes]:
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    opener = _NO_REDIRECT if any(k.lower() == "authorization" for k in headers) else urllib.request.build_opener()
    try:
        with opener.open(req, timeout=120) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers or {}), e.read()


# Whop's own upload bucket (seen live: prod-whop-assets-<digits>.s3.amazonaws.com) or its asset hosts.
_WHOP_BUCKET = re.compile(r"^prod-whop-assets-\d+\.s3(?:[.-][a-z0-9-]+)?\.amazonaws\.com$")
_WHOP_ASSETS = re.compile(r"^assets(?:-\d+)?(?:-prod)?\.whop\.com$")


def _storage_url(url: str) -> bool:
    """An https URL on Whop's asset storage, never the API, no credentials or ports."""
    u = urllib.parse.urlsplit(url)
    host = (u.hostname or "").lower()
    return (u.scheme == "https" and not u.username and not u.password and u.port in (None, 443)
            and bool(_WHOP_BUCKET.match(host) or _WHOP_ASSETS.match(host)))


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class WhopSite:
    """Whop API client scoped to an allowlist of companies."""

    def __init__(self, api_key: str | None = None, company_id: str | None = None, *,
                 allowed_companies: Iterable[str] | None = None, transport: Transport | None = None,
                 sleep: Callable[[float], None] = time.sleep, max_retries: int = 4):
        if api_key is None or company_id is None:
            env = load_env()
            api_key = env["WHOP_API_KEY"] if api_key is None else api_key
            company_id = env["WHOP_COMPANY_ID"] if company_id is None else company_id
        self._key = api_key
        # Owner-only writes: the allowlist is the ONE company that owns the API key, read from Whop
        # (GET /accounts/me) on first use. WHOP_COMPANY_ID is optional; when set it must name that same company
        # (a mismatch refuses everything). ``allowed_companies`` can only narrow the allowlist, never widen it.
        self._configured = (company_id or "").strip()
        self._narrow = None if allowed_companies is None else frozenset(allowed_companies)
        self._key_company: str | None = None
        self.transport = transport or urllib_transport
        self.sleep = sleep
        self.max_retries = max_retries
        self.writes: list[tuple[str, str]] = []  # (method, path) of every write sent to Whop

    def __repr__(self) -> str:  # never show the key
        return f"WhopSite(configured_company={self._configured!r}, key_company={self._key_company!r})"

    # -- whose key is this -------------------------------------------------------------------------

    def key_company(self) -> str:
        """The company that owns the API key, as Whop reports it (GET /accounts/me). Cached. Raises GuardError
        when Whop does not name one (no key, a user token, an error): then nothing may be written."""
        if self._key_company is None:
            if not self._key:
                raise GuardError("refusing: no WHOP_API_KEY, so no company to write for")
            try:
                me = self._request("GET", "/accounts/me")[1]
            except WhopSiteError as e:
                raise GuardError(f"refusing: could not read the API key's company from Whop ({e.status})") from e
            cid = me.get("id")
            if not isinstance(cid, str) or not cid.startswith("biz_") or not cid[4:].isalnum():
                raise GuardError(f"refusing: Whop did not name a company for this key (got {cid!r})")
            self._key_company = cid
        return self._key_company

    @property
    def company_id(self) -> str:
        """The key's own company: the only company this client writes for."""
        return self.key_company()

    @property
    def allowed_companies(self) -> frozenset:
        k = self.key_company()
        if self._configured and self._configured != k:
            raise GuardError(f"refusing: WHOP_COMPANY_ID {self._configured!r} is not the company that owns the "
                             f"API key ({k!r}); fix the configuration")
        return frozenset({k}) if self._narrow is None else frozenset({k}) & self._narrow

    # -- HTTP --------------------------------------------------------------------------------------

    def _send(self, method: str, url: str, headers: dict, body: bytes | None) -> tuple[int, dict, bytes]:
        attempt = 0
        while True:
            status, rh, raw = self.transport(method, url, headers, body)
            if status not in RETRY_STATUSES or attempt >= self.max_retries:
                return status, rh, raw
            retry_after = {k.lower(): v for k, v in (rh or {}).items()}.get("retry-after")
            try:
                wait = min(float(retry_after), 60.0) if retry_after else 2.0 ** attempt
            except ValueError:
                wait = 2.0 ** attempt
            self.sleep(wait)
            attempt += 1

    def request(self, method: str, path: str, body: dict | None = None,
                query: dict | None = None) -> tuple[int, dict]:
        """One read-only API call. Writes go through the guarded methods below, never through here."""
        if method != "GET":
            raise GuardError(f"refusing raw {method} {path}: writes only go through guarded methods")
        return self._request(method, path, body=body, query=query)

    def _request(self, method: str, path: str, body: dict | None = None,
                 query: dict | None = None) -> tuple[int, dict]:
        """One API call. Returns (status, parsed JSON). Raises WhopSiteError on >= 400."""
        if not path.startswith("/") or ".." in path or "?" in path or "#" in path or "//" in path:
            raise GuardError(f"refusing odd API path {path!r}")
        q = ("?" + urllib.parse.urlencode(query, doseq=True)) if query else ""
        headers = {"Api-Version-Date": API_VERSION, "User-Agent": USER_AGENT, "Accept": "application/json"}
        if self._key:
            headers["Authorization"] = f"Bearer {self._key}"
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body).encode()
        if method == "POST":
            headers["Idempotency-Key"] = str(uuid.uuid4())  # one key for all retries of this call
        status, _, raw = self._send(method, API + path + q, headers, data)
        try:
            out = json.loads(raw) if raw else {}
        except ValueError:
            out = {"raw": raw.decode(errors="replace")[:500]}
        if status >= 400:
            text = json.dumps(out)
            if self._key:
                text = text.replace(self._key, "<key>")
            raise WhopSiteError(status, f"Whop {method} {path} returned {status}: {text[:400]}")
        return status, out if isinstance(out, dict) else {"data": out}

    def get(self, path: str, query: dict | None = None) -> dict:
        return self.request("GET", path, query=query)[1]

    def _write(self, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
        self.writes.append((method, path))
        return self._request(method, path, body=body)

    def fetch(self, url: str) -> tuple[int, dict, bytes]:
        """GET a non-API URL (a build archive, a live page). Never carries the API key."""
        if url.startswith(API) or urllib.parse.urlsplit(url).hostname == "api.whop.com":
            raise GuardError("fetch() is for non-API URLs; use get()")
        return self._send("GET", url, {"User-Agent": USER_AGENT}, None)

    # -- the guard ---------------------------------------------------------------------------------

    def owner_of_app(self, app: dict) -> str | None:
        return (app.get("account") or app.get("company") or {}).get("id")

    def check_company(self, company_id: str | None) -> None:
        allowed = self.allowed_companies
        if not company_id or company_id not in allowed:
            raise GuardError(f"refusing: company {company_id!r} is not in the allowlist {sorted(allowed)} "
                             "(only the company that owns the API key)")

    def allowed_app(self, app_id: str) -> dict:
        """Read the app back from Whop; refuse unless its owner is allowlisted and it is a website."""
        if not isinstance(app_id, str) or not app_id.startswith("app_") or not app_id[4:].isalnum():
            raise GuardError(f"refusing: {app_id!r} is not an app id")
        app = self.get(f"/apps/{app_id}")
        if app.get("id") != app_id:
            raise GuardError(f"refusing: Whop returned app {app.get('id')!r} for {app_id!r}")
        self.check_company(self.owner_of_app(app))
        if app.get("app_type") != "website":
            raise GuardError(f"refusing: {app_id} is a {app.get('app_type')!r} app, not a website")
        return app

    # -- reads ---------------------------------------------------------------------------------------

    def company_websites(self) -> list[dict]:
        """The website apps of the key's own company (GET /apps?company_id=...&app_type=website)."""
        out, after = [], None
        cid = self.company_id
        for _ in range(20):
            q = {"company_id": cid, "app_type": "website", "first": 100, **({"after": after} if after else {})}
            page = self.get("/apps", q)
            out += [a for a in page.get("data", []) if self.owner_of_app(a) == cid]
            info = page.get("page_info") or {}
            if not info.get("has_next_page") or not info.get("end_cursor"):
                break
            after = info["end_cursor"]
        return out

    def app_for_url(self, url: str) -> dict:
        """The key company's website app that serves ``url`` (its whop.site host or a custom domain), read back
        through ``allowed_app``. Raises GuardError when the key's company has no such app: a store someone else
        owns is never resolved to an app we could write."""
        u = urllib.parse.urlsplit(url if "://" in url else f"https://{url}")
        host = (u.hostname or "").lower()
        if u.scheme not in ("https", "http") or not host:
            raise GuardError(f"refusing: {url!r} is not a site URL")
        for a in self.company_websites():
            hosts = {(urllib.parse.urlsplit(a.get(k) or "").hostname or "").lower() for k in ("base_url", "hosted_url")}
            hosts |= {str(d.get("domain") or "").lower() for d in a.get("domains") or [] if isinstance(d, dict)}
            if host in hosts:
                return self.allowed_app(a["id"])
        raise GuardError(f"refusing: {host} is not a website of the company that owns this API key "
                         f"({self.company_id}); only the store's owner can ship to it")

    def list_builds(self, app_id: str, *, platform: str = "web", limit: int = 300) -> list[dict]:
        out, after = [], None
        while len(out) < limit:
            q = {"app_id": app_id, "platform": platform, "first": 100, **({"after": after} if after else {})}
            page = self.get("/app_builds", q)
            out += page.get("data", [])
            info = page.get("page_info") or {}
            if not info.get("has_next_page") or not info.get("end_cursor"):
                break
            after = info["end_cursor"]
        return out

    def get_build(self, build_id: str) -> dict:
        return self.get(f"/app_builds/{build_id}")

    def build_of_app(self, app_id: str, build_id: str) -> dict:
        """The build, only if Whop lists it under this (allowlisted) app."""
        self.allowed_app(app_id)
        for b in self.list_builds(app_id):
            if b.get("id") == build_id:
                return b
        raise GuardError(f"refusing: build {build_id!r} is not a web build of {app_id}")

    def production_build(self, app_id: str) -> dict | None:
        app = self.allowed_app(app_id)
        pb = app.get("production_web_build")
        if pb and pb.get("id"):
            return self.get_build(pb["id"])
        return next((b for b in self.list_builds(app_id) if b.get("is_production")), None)

    # -- writes (all allowlisted) ---------------------------------------------------------------------

    def upload_bytes(self, filename: str, data: bytes, *, app_id: str, visibility: str = "public",
                     timeout: float = 120.0) -> dict:
        """POST /files, PUT the bytes to the presigned URL, wait until ``ready``. Scoped to an allowlisted
        app so a file is only ever created on behalf of one of our sites."""
        self.allowed_app(app_id)
        if not data:
            raise ValueError("refusing to upload an empty file")
        _, f = self._write("POST", "/files", {"filename": filename, "visibility": visibility})
        url = f.get("upload_url")
        if not url:
            raise WhopSiteError(0, f"Whop created {f.get('id')} without an upload URL")
        if not _storage_url(url):
            raise GuardError("upload URL is not an https presigned URL on Whop's storage")
        status, _, raw = self._send("PUT", url, dict(f.get("upload_headers") or {}), data)
        if status >= 300:
            raise WhopSiteError(status, f"upload of {f.get('id')} failed: {raw[:200]!r}")
        ready = self.wait_file(f["id"], timeout=timeout)
        self.allowed_app(app_id)  # owner still allowlisted after the upload
        return ready

    def wait_file(self, file_id: str, *, timeout: float = 120.0, interval: float = 1.0) -> dict:
        deadline = time.monotonic() + timeout
        while True:
            f = self.get(f"/files/{file_id}")
            if f.get("upload_status") == "ready":
                return f
            if f.get("upload_status") == "failed":
                raise WhopSiteError(0, f"Whop could not process {file_id}")
            if time.monotonic() >= deadline:
                raise WhopSiteError(0, f"{file_id} still {f.get('upload_status')!r} after {timeout}s")
            self.sleep(interval)

    def create_build(self, app_id: str, archive: bytes, *, source: bytes | None = None,
                     slug: str = "site") -> dict:
        """Upload a whop-build.zip (and optionally its source archive) as a new DRAFT web build.
        Creating a build never changes what visitors see; only ``promote`` does."""
        self.allowed_app(app_id)
        build_file = self.upload_bytes(f"{slug}-build.zip", archive, app_id=app_id)
        body = {"app_id": app_id, "platform": "web", "checksum": sha256(archive),
                "attachment": {"id": build_file["id"]}}
        if source:
            src_file = self.upload_bytes(f"{slug}-source.zip", source, app_id=app_id)
            body["source_attachment"] = {"id": src_file["id"]}
        self.allowed_app(app_id)  # re-check ownership right before the write
        build = self._write("POST", "/app_builds", body)[1]
        self.build_of_app(app_id, build.get("id", ""))  # and after: the build belongs to this app
        return build

    def promote(self, app_id: str, build_id: str) -> tuple[int, dict]:
        """Make a build of an allowlisted app production. 200 = live; 202 = live once its files are stored.
        Promoting an older build is the rollback."""
        self.build_of_app(app_id, build_id)  # allowlist + build of this app, read right before the write
        out = self._write("POST", f"/app_builds/{build_id}/promote", {})
        self.allowed_app(app_id)  # owner still allowlisted after the write (surface, not prevent, a race)
        return out

    def wait_production(self, app_id: str, build_id: str, *, timeout: float = 600.0,
                        interval: float = 3.0) -> dict:
        deadline = time.monotonic() + timeout
        while True:
            b = self.get_build(build_id)
            if b.get("is_production"):
                return b
            if b.get("status") == "rejected":
                raise WhopSiteError(0, f"build {build_id} rejected: {b.get('review_message')}")
            if time.monotonic() >= deadline:
                raise WhopSiteError(0, f"build {build_id} not live after {timeout}s (status {b.get('status')!r})")
            self.sleep(interval)

    # -- throwaway test apps only (live_check) ----------------------------------------------------

    def create_test_app(self, name: str) -> dict:
        """Create a throwaway website app on the key's own company. Name must start with legible-test-."""
        self.check_company(self.company_id)
        if not name.startswith(TEST_APP_PREFIX) or not name.replace("-", "").isalnum() or len(name) > 60:
            raise GuardError(f"refusing to create {name!r}: test apps are named {TEST_APP_PREFIX}<date>")
        body = {"name": name, "app_type": "website", "route": name, "account_id": self.company_id}
        app = self._write("POST", "/apps", body)[1]
        self.check_company(self.owner_of_app(app))
        return app

    def delete_test_app(self, app_id: str) -> dict:
        app = self.allowed_app(app_id)
        if not str(app.get("name", "")).startswith(TEST_APP_PREFIX):
            raise GuardError(f"refusing to delete {app_id}: only {TEST_APP_PREFIX}* apps are deleted here")
        return self._write("DELETE", f"/apps/{app_id}")[1]
