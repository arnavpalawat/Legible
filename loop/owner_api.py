"""The store owner's HTTP endpoints for a run's whop.site patch: accept, undo, version history, revert.

LOCAL ONLY. Started by ``python -m loop.server`` (``--owner-port``, default the WebSocket port + 1) or on its own:

    python -m loop.owner_api --port 8791 --runs-dir /tmp/loop-out

It binds 127.0.0.1, answers only Host 127.0.0.1/localhost, and only browsers on a localhost origin (the viz
dashboard) may call it. Never mount these on the public Modal server (loop/modal_server.py): promoting a build is
the owner's action, on the owner's laptop, with the owner's own WHOP_API_KEY (whopsite refuses any app that key's
company does not own).

    GET  /runs                       runs that have a site patch: id, status, app_id, base_url, draft_build_id
    GET  /runs/<id>                  the run's site_patch.json (edits, evidence, build ids, how-to, actions)
    GET  /runs/<id>/diff             site_patch.diff (text)
    GET  /runs/<id>/live             the live page now: served build, whether each fix's text is visible
    GET  /runs/<id>/history          the site's builds: live marker, which fixes each holds, can_revert
    POST /runs/<id>/accept           promote the run's draft build (live check, auto-rollback)
    POST /runs/<id>/undo             roll back what accept put live
    POST /runs/<id>/revert           body {"build_id": "apbu_..."}: restore an earlier build of the same app

A run id is a directory name under ``--runs-dir`` (the loop server writes /tmp/loop-out/<slug>). POSTs need
``Content-Type: application/json`` and ``X-Legible-Owner: 1`` (so a web page cannot send them without a CORS
preflight, which only localhost origins pass). Responses are JSON; errors are {"error": "..."} with 4xx/5xx.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from loop import site_ship

DEFAULT_RUNS = Path("/tmp/loop-out")
_RUN_ID = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
_LOCAL_HOSTS = {"localhost", "127.0.0.1"}
# Browser origins allowed to call (the viz dashboard): not every localhost page. Add more with
# LEGIBLE_OWNER_ORIGINS=http://localhost:3001,... (localhost origins only).
_LOCAL_ORIGIN = re.compile(r"^http://(localhost|127\.0\.0\.1):\d{1,5}$")
ALLOWED_ORIGINS = {"http://localhost:3000", "http://127.0.0.1:3000"} | {
    o.strip() for o in os.environ.get("LEGIBLE_OWNER_ORIGINS", "").split(",") if _LOCAL_ORIGIN.match(o.strip())}


def _allowed(origin: str | None) -> bool:
    return origin in ALLOWED_ORIGINS


class OwnerAPI:
    """The actions behind the endpoints. ``client``/``log_path`` are injectable for tests."""

    def __init__(self, runs_dir: Path | str = DEFAULT_RUNS, *, client=None, log_path=None, fetch=None):
        self.runs_dir = Path(runs_dir)
        self.client, self.log_path = client, log_path
        self._fetch = fetch
        self._write_lock = threading.Lock()  # one promote at a time

    def run_dir(self, run_id: str) -> Path:
        if not _RUN_ID.match(run_id or ""):
            raise LookupError(f"bad run id {run_id!r}")
        d = (self.runs_dir / run_id).resolve()
        if d.parent != self.runs_dir.resolve() or not (d / site_ship.PATCH_JSON).is_file():
            raise LookupError(f"no site patch for run {run_id!r}")
        return d

    def runs(self) -> list[dict]:
        out = []
        if self.runs_dir.is_dir():
            for d in sorted(self.runs_dir.iterdir()):
                if _RUN_ID.match(d.name) and (d / site_ship.PATCH_JSON).is_file():
                    try:
                        p = site_ship.load_patch(d)
                    except (OSError, ValueError):
                        continue
                    out.append({"id": d.name, **{k: p.get(k) for k in ("status", "store_url", "app_id", "base_url",
                                                                      "draft_build_id", "before_build_id",
                                                                      "promoted", "created_at")}})
        return out

    def patch(self, run_id: str) -> dict:
        return site_ship.load_patch(self.run_dir(run_id))

    def diff(self, run_id: str) -> str:
        p = self.run_dir(run_id) / site_ship.PATCH_DIFF
        return p.read_text() if p.is_file() else ""

    def live(self, run_id: str) -> dict:
        """Fetch the live page now (no API key: a plain GET of the public site) and say which build Whop's edge
        served and whether each fix's text is visible."""
        from loop import guardrails  # noqa: PLC0415

        p = self.patch(run_id)
        base = p.get("base_url") or ""
        if not base.startswith("https://") or not (urlsplit(base).hostname or "").endswith(".whop.site"):
            raise LookupError("the run's patch names no whop.site URL")
        url = base.rstrip("/") + f"/?legible_nocache={int(time.time() * 1000)}"
        status, headers, raw = self._get(url)
        html = raw.decode("utf-8", "replace")
        vis = re.sub(r"\s+", " ", guardrails.visible_text(html))
        build = {k.lower(): v for k, v in (headers or {}).items()}.get("x-whop-build")
        fixes = []
        for e in p.get("edits") or []:
            rep, find = re.sub(r"\s+", " ", e["replace"]).strip(), re.sub(r"\s+", " ", e["find"]).strip()
            shown = rep in vis
            i = vis.find(rep if shown else find)
            fixes.append({"find": e["find"], "replace": e["replace"], "visible": shown,
                          "excerpt": vis[max(0, i - 60): i + len(rep) + 60] if i >= 0 else None})
        return {"url": base, "http": status, "served_build": build, "draft_build_id": p.get("draft_build_id"),
                "before_build_id": p.get("before_build_id"), "fix_live": bool(fixes) and all(f["visible"] for f in fixes),
                "fixes": fixes, "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}

    def _get(self, url: str):
        if self._fetch:
            return self._fetch(url)
        from whopsite.client import USER_AGENT, urllib_transport  # noqa: PLC0415

        return urllib_transport("GET", url, {"User-Agent": USER_AGENT}, None)

    def history(self, run_id: str) -> dict:
        return site_ship.history(str(self.run_dir(run_id)), client=self.client, log_path=self.log_path)

    def accept(self, run_id: str) -> dict:
        with self._write_lock:
            return site_ship.accept(self.run_dir(run_id), client=self.client, log_path=self.log_path)

    def undo(self, run_id: str) -> dict:
        with self._write_lock:
            return site_ship.undo(self.run_dir(run_id), client=self.client, log_path=self.log_path)

    def revert(self, run_id: str, build_id: str) -> dict:
        if not isinstance(build_id, str) or not re.fullmatch(r"apbu_[A-Za-z0-9]{1,40}", build_id):
            raise ValueError(f"bad build id {build_id!r}")
        with self._write_lock:
            return site_ship.revert(str(self.run_dir(run_id)), build_id, client=self.client, log_path=self.log_path)


def make_handler(api: OwnerAPI, port: int):
    class Handler(BaseHTTPRequestHandler):
        server_version = "LegibleOwner/1"

        def log_message(self, fmt, *args):  # quiet, one line per call on stderr
            sys.stderr.write(f"[owner-api] {self.command} {self.path} {args[1] if len(args) > 1 else ''}\n")

        # -- guards ---------------------------------------------------------------------------------
        def _origin_ok(self) -> bool:
            o = self.headers.get("Origin")
            return o is None or bool(_allowed(o))

        def _host_ok(self) -> bool:
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()
            return host in _LOCAL_HOSTS

        def _send(self, code: int, body, ctype: str = "application/json") -> None:
            data = body.encode() if isinstance(body, str) else json.dumps(body, default=str).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            o = self.headers.get("Origin")
            if o and _allowed(o):
                self.send_header("Access-Control-Allow-Origin", o)
                self.send_header("Vary", "Origin")
            self.end_headers()
            self.wfile.write(data)

        def _refuse_unless_local(self) -> bool:
            if not self._host_ok() or not self._origin_ok():
                self._send(403, {"error": "local only: Host and Origin must be localhost"})
                return True
            return False

        def _route(self):
            parts = [p for p in urlsplit(self.path).path.split("/") if p]
            return parts

        def _run(self, fn, *args):
            try:
                self._send(200, fn(*args))
            except LookupError as e:
                self._send(404, {"error": str(e)})
            except (ValueError, FileNotFoundError) as e:
                self._send(400, {"error": str(e)})
            except Exception as e:  # noqa: BLE001 - GuardError, PatchRefused, WhopSiteError: say why
                self._send(409 if type(e).__name__ in ("GuardError", "PatchRefused") else 502,
                           {"error": f"{type(e).__name__}: {str(e)[:500]}"})

        # -- verbs -----------------------------------------------------------------------------------
        def do_OPTIONS(self):  # CORS preflight: only localhost origins
            o = self.headers.get("Origin")
            if not self._host_ok() or not o or not _allowed(o):
                self._send(403, {"error": "local only"})
                return
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", o)
            self.send_header("Access-Control-Allow-Methods", "GET, POST")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Legible-Owner")
            self.send_header("Access-Control-Max-Age", "600")
            self.send_header("Vary", "Origin")
            self.end_headers()

        def do_GET(self):
            if self._refuse_unless_local():
                return
            p = self._route()
            if p == ["runs"]:
                return self._run(api.runs)
            if len(p) == 2 and p[0] == "runs":
                return self._run(api.patch, p[1])
            if len(p) == 3 and p[0] == "runs" and p[2] == "diff":
                try:
                    return self._send(200, api.diff(p[1]), "text/plain; charset=utf-8")
                except LookupError as e:
                    return self._send(404, {"error": str(e)})
            if len(p) == 3 and p[0] == "runs" and p[2] in ("history", "live"):
                return self._run(getattr(api, p[2]), p[1])
            self._send(404, {"error": "not found"})

        def do_POST(self):
            if self._refuse_unless_local():
                return
            if (self.headers.get("X-Legible-Owner") != "1"
                    or not (self.headers.get("Content-Type") or "").startswith("application/json")):
                return self._send(403, {"error": "POST needs Content-Type: application/json and X-Legible-Owner: 1"})
            n = int(self.headers.get("Content-Length") or 0)
            if n > 10_000:
                return self._send(413, {"error": "body too large"})
            try:
                body = json.loads(self.rfile.read(n) or b"{}") if n else {}
            except ValueError:
                return self._send(400, {"error": "body is not JSON"})
            p = self._route()
            if len(p) == 3 and p[0] == "runs" and p[2] in ("accept", "undo"):
                return self._run(getattr(api, p[2]), p[1])
            if len(p) == 3 and p[0] == "runs" and p[2] == "revert":
                return self._run(api.revert, p[1], (body or {}).get("build_id"))
            self._send(404, {"error": "not found"})

    return Handler


def serve(api: OwnerAPI, port: int) -> ThreadingHTTPServer:
    """Start the owner API on 127.0.0.1:port in a daemon thread; returns the server (``shutdown()`` to stop)."""
    httpd = ThreadingHTTPServer(("127.0.0.1", port), make_handler(api, port))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m loop.owner_api", description=__doc__.split("\n\n")[0])
    p.add_argument("--port", type=int, default=8791)
    p.add_argument("--runs-dir", type=Path, default=DEFAULT_RUNS)
    a = p.parse_args(argv)
    httpd = ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(OwnerAPI(a.runs_dir), a.port))
    print(f"owner API on http://127.0.0.1:{a.port} (runs in {a.runs_dir}); local only")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
