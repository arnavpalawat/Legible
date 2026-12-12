"""Watch the loop live: serves the built web app's loop view plus /events, tailing OUT/events.jsonl.

    npm --prefix web run build                      # once (the viewer serves web/dist)
    python -m loop.viewer --out loop_out/df --port 5300
    open http://127.0.0.1:5300/#/loop/live          # then, in another terminal: python -m loop ... --out loop_out/df

Local only: it binds 127.0.0.1. /events?session=S&after=N returns the latest run's events (from the last fresh
loop.start) newer than seq N; when S is not that run's first seq (a new run started, or the first poll), it returns
the whole run with reset=true. The page polls it about twice a second. Read-only: it never writes to OUT.
For the Vite dev server, open http://localhost:5199/#/loop/live?feed=http://127.0.0.1:5300 instead.
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import sys
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from loop import events as EV

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "web" / "dist"
DEV_ORIGINS = {"http://localhost:5199", "http://127.0.0.1:5199"}


def feed(out_dir: Path, session: int, after: int) -> dict:
    run = EV.last_session(EV.read(Path(out_dir) / EV.FILENAME))
    start = run[0]["seq"] if run else -1
    if session != start:
        return {"session": start, "reset": True, "events": run}
    return {"session": start, "reset": False, "events": [e for e in run if e["seq"] > after]}


def _int(q: dict, k: str, default: int = -1) -> int:
    try:
        return int((q.get(k) or [default])[0])
    except ValueError:
        return default


class Handler(BaseHTTPRequestHandler):
    server_version = "loop-viewer"

    def __init__(self, *a, out_dir: Path, dist: Path, **kw):
        self.out_dir, self.dist = out_dir, dist
        super().__init__(*a, **kw)

    def log_message(self, fmt, *args):  # quiet: the page polls twice a second
        pass

    def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_HEAD(self):  # noqa: N802
        self.do_GET()

    def do_GET(self):  # noqa: N802
        u = urlsplit(self.path)
        if u.path == "/events":
            q = parse_qs(u.query)
            body = json.dumps(feed(self.out_dir, _int(q, "session"), _int(q, "after")), ensure_ascii=False).encode()
            origin = self.headers.get("Origin", "")
            cors = {"Access-Control-Allow-Origin": origin} if origin in DEV_ORIGINS else {}
            return self._send(200, body, "application/json", cors)
        rel = u.path.lstrip("/") or "index.html"
        root = self.dist.resolve()
        path = (self.dist / rel).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            if "." in Path(rel).name:
                return self._send(404, b"not found", "text/plain")
            path = (self.dist / "index.html").resolve()
            if not path.is_relative_to(root) or not path.is_file():
                return self._send(404, b"not found", "text/plain")
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        return self._send(200, path.read_bytes(), ctype)


def make_server(out_dir: Path, port: int, dist: Path = DIST) -> ThreadingHTTPServer:
    return ThreadingHTTPServer(("127.0.0.1", port), partial(Handler, out_dir=Path(out_dir), dist=Path(dist)))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m loop.viewer", description=__doc__.split("\n\n")[0])
    p.add_argument("--out", required=True, type=Path, help="the loop's --out dir (events.jsonl is read from it)")
    p.add_argument("--port", type=int, default=5300)
    p.add_argument("--dist", type=Path, default=DIST, help="built web app (default web/dist)")
    a = p.parse_args(argv)
    if not (a.dist / "index.html").is_file():
        print(f"error: no built web app at {a.dist}. Run: npm --prefix web run build", file=sys.stderr)
        return 2
    srv = make_server(a.out, a.port, a.dist)
    print(f"loop viewer: http://127.0.0.1:{a.port}/#/loop/live  (events from {a.out / EV.FILENAME}; Ctrl-C to stop)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
