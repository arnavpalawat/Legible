"""An in-memory Whop for whopsite tests: apps, app builds, files, presigned uploads, and a whop.site edge that
renders the home page from whichever build is live (like TanStack Start SSR, from the server route chunk)."""

from __future__ import annotations

import io
import json
import re
import urllib.parse
import zipfile

from whopsite.client import WhopSite, sha256

OURS = "biz_ours0000000001"
THEIRS = "biz_theirs00000001"
KEY = "sk_test_fake_key_123"
DESC = "30 store scans a month, with ranked fixes for every scan."
CATALOG = {
    "products": [{"id": "prod_1", "title": "Legible for Teams", "description": "Store scans for teams."}],
    "plans": [{"plan_id": "plan_zgIoAZRZu6LCl", "product_id": "prod_1", "plan_title": "Studio", "price": 39.0,
               "description": "30 store scans a month, with ranked fixes for every scan and a before/after "
                              "report. Includes 3 team seats."}],
}


def site_files(desc: str = DESC, *, extra_client_js: str = "") -> dict[str, bytes]:
    """A TanStack-Start-shaped build: the visible copy lives in the client and server route chunks."""
    route = ('import{j as t}from"./index-C9NWrkvh.js";function H(){return(0,t.jsx)(`main`,{children:['
             '(0,t.jsx)(`h2`,{children:`Studio`}),(0,t.jsx)(`p`,{className:`mt-1`,children:`' + desc + '`}),'
             '(0,t.jsx)(`p`,{children:`$39 / month`}),(0,t.jsx)(`a`,{href:`https://whop.com/checkout/'
             'plan_zgIoAZRZu6LCl`,children:`Buy now`})]})}export{H as component};' + extra_client_js)
    return {
        "client/assets/index-C9NWrkvh.js": b'const r=()=>import("./routes-DmNbU88p.js");export{r as j};',
        "client/assets/routes-DmNbU88p.js": route.encode(),
        "client/assets/styles-Clg9oAJq.css": b"main{padding:2rem}",
        "client/img/hero.png": b"\x89PNG\r\n\x1a\nnot-really-a-png",
        "server/index.js": b'import "./assets/routes-BCAypH0f.js";',
        "server/assets/routes-BCAypH0f.js": route.replace("./index-C9NWrkvh.js", "./jsx.js").encode(),
        "server/assets/_tanstack-start-manifest_v-BJBi71-O.js":
            b'export default{"/":{"preloads":["/assets/index-C9NWrkvh.js","/assets/routes-DmNbU88p.js"]}};',
    }


def make_archive(files: dict[str, bytes]) -> bytes:
    manifest = {"version": 1, "entry": "index.js",
                "server": sorted(n.removeprefix("server/") for n in files if n.startswith("server/")),
                "client": sorted(n.removeprefix("client/") for n in files if n.startswith("client/"))}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("manifest.json", json.dumps(manifest))
        for n in sorted(files):
            z.writestr(n, files[n])
    return buf.getvalue()


def make_source(desc: str = DESC) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("src/routes/index.tsx", f"export function Home() {{ return <p>{desc}</p> }}\n")
        z.writestr("package.json", '{"name": "site"}')
    return buf.getvalue()


class FakeWhop:
    def __init__(self):
        self.calls: list[tuple[str, str, dict, bytes | None]] = []
        self.apps: dict[str, dict] = {}
        self.builds: dict[str, dict] = {}  # id -> {app_id, archive, source, status, is_production}
        self.files: dict[str, dict] = {}
        self.blobs: dict[str, bytes] = {}
        self.served: dict[str, str] = {}  # app id -> build id the edge serves
        self.stale_edge = False  # when true the edge keeps serving the old build after a promote
        self.fail_next: list[int] = []  # statuses to return before the next API call succeeds
        self.n = 0
        self.mcp_docs: dict[str, str] = {}  # path on legibleperi.netlify.app -> body
        self.key_company: str | None = OURS  # what GET /accounts/me says owns the key (None: an error)

    # -- setup -------------------------------------------------------------------------------------
    def add_app(self, app_id: str, owner: str, *, app_type: str = "website", name: str = "legible-test-x",
                archive: bytes | None = None, source: bytes | None = None) -> None:
        self.apps[app_id] = {"id": app_id, "name": name, "app_type": app_type,
                             "account": {"id": owner, "title": owner},
                             "base_url": f"https://{app_id.lower().replace('_', '-')}.whop.site", "production_web_build": None}
        if archive is not None:
            bid = self._new_build(app_id, archive, source)
            self._make_live(bid)
            self.served[app_id] = bid

    def _id(self, prefix: str) -> str:
        self.n += 1
        return f"{prefix}{self.n:012d}"

    def _new_build(self, app_id: str, archive: bytes, source: bytes | None) -> str:
        bid = self._id("apbu_")
        self.blobs[f"https://prod-whop-assets-1.s3.amazonaws.com/build/{bid}.zip"] = archive
        if source:
            self.blobs[f"https://prod-whop-assets-1.s3.amazonaws.com/source/{bid}.zip"] = source
        self.builds[bid] = {"id": bid, "app_id": app_id, "platform": "web", "status": "draft",
                            "is_production": False, "checksum": sha256(archive), "review_message": None,
                            "file_url": f"https://prod-whop-assets-1.s3.amazonaws.com/build/{bid}.zip",
                            "source_url": f"https://prod-whop-assets-1.s3.amazonaws.com/source/{bid}.zip" if source else None}
        return bid

    def _make_live(self, bid: str) -> None:
        b = self.builds[bid]
        for other in self.builds.values():
            if other["app_id"] == b["app_id"]:
                other["is_production"] = False
        b.update(status="approved", is_production=True)
        self.apps[b["app_id"]]["production_web_build"] = {k: b[k] for k in ("id", "file_url", "source_url",
                                                                              "checksum", "status")}
        if not self.stale_edge:
            self.served[b["app_id"]] = bid

    def _served_files(self, app_id: str) -> dict[str, bytes]:
        with zipfile.ZipFile(io.BytesIO(self.blobs[self.builds[self.served[app_id]]["file_url"]])) as z:
            return {n: z.read(n) for n in z.namelist()}

    def page(self, app_id: str) -> str:
        html = self._page(app_id)
        files = self._served_files(app_id)
        if "server/legible-app.js" in files:  # emulate the agent-ready wrapper: its FOOTER before </body>
            footer = json.loads(re.search(r"const FOOTER = (.*);\n", files["server/index.js"].decode()).group(1))
            i = html.rfind("</body>")
            html = html[:i] + footer + html[i:]
        return html

    def _page(self, app_id: str) -> str:
        bid = self.served[app_id]
        with zipfile.ZipFile(io.BytesIO(self.blobs[self.builds[bid]["file_url"]])) as z:
            route = next(z.read(n).decode() for n in z.namelist() if re.match(r"server/assets/routes-", n))
            preloads = z.read(next(n for n in z.namelist() if "_tanstack-start-manifest" in n)).decode()
        desc = re.search(r"className:`mt-1`,children:`([^`]*)`", route).group(1)
        links = "".join(f'<link rel="modulepreload" href="{p}">' for p in re.findall(r'"(/assets/[^"]+)"', preloads))
        return (f"<!DOCTYPE html><html><head>{links}</head><body><main><h2>Studio</h2><p class=\"mt-1\">{desc}"
                "</p><p>$39 / month</p><a href=\"https://whop.com/checkout/plan_zgIoAZRZu6LCl\">Buy now</a>"
                "</main></body></html>")

    # -- transport ---------------------------------------------------------------------------------
    def __call__(self, method: str, url: str, headers: dict, body: bytes | None):
        self.calls.append((method, url, headers, body))
        u = urllib.parse.urlsplit(url)
        if u.hostname == "prod-whop-assets-1.s3.amazonaws.com":
            if method == "PUT":
                self.blobs[url.split("?")[0]] = body
                return 200, {}, b""
            return (200, {}, self.blobs[url]) if url in self.blobs else (404, {}, b"")
        if u.hostname == "legibleperi.netlify.app":  # the store MCP's agents.md / llms.txt
            doc = self.mcp_docs.get(u.path)
            return (200, {"content-type": "text/markdown"}, doc.encode()) if doc is not None else (404, {}, b"")
        if u.hostname and u.hostname.endswith(".whop.site"):
            app_id = next(a for a, v in self.apps.items() if v["base_url"].endswith(u.hostname))
            hdr = {"x-whop-build": self.served[app_id]}
            if u.path in ("", "/"):
                return 200, hdr, self.page(app_id).encode()
            f = self._served_files(app_id).get("client" + u.path)
            return (200, hdr, f) if f is not None else (404, hdr, b"Not found")
        if self.fail_next:
            return self.fail_next.pop(0), {"Retry-After": "1"}, b'{"error":"busy"}'
        path = u.path.removeprefix("/api/v1")
        q = dict(urllib.parse.parse_qsl(u.query))
        data = json.loads(body) if body else {}
        return self.api(method, path, q, data)

    def api(self, method: str, path: str, q: dict, data: dict):
        def ok(obj, status=200):
            return status, {}, json.dumps(obj).encode()

        parts = path.strip("/").split("/")
        if path == "/accounts/me" and method == "GET":
            if not self.key_company:
                return ok({"error": "unauthorized"}, 401)
            return ok({"id": self.key_company, "title": "Key company"})
        if path == "/apps" and method == "GET":  # a company's apps, filtered like Whop's list
            rows = [a for a in self.apps.values() if a["account"]["id"] == q.get("company_id")
                    and (not q.get("app_type") or a["app_type"] == q["app_type"])]
            return ok({"data": rows, "page_info": {"has_next_page": False, "end_cursor": None}})
        if parts[0] == "apps" and len(parts) == 2:
            app = self.apps.get(parts[1])
            if not app:
                return ok({"error": "not found"}, 404)
            if method == "GET":
                return ok(app)
            if method == "DELETE":
                del self.apps[parts[1]]
                return ok({"id": parts[1], "deleted": True})
        if path == "/apps" and method == "POST":
            aid = self._id("app_")
            self.add_app(aid, data["account_id"], name=data["name"])
            return ok(self.apps[aid])
        if path == "/files" and method == "POST":
            fid = self._id("file_")
            self.files[fid] = {"id": fid, "upload_status": "pending"}
            return ok({"id": fid, "upload_url": f"https://prod-whop-assets-1.s3.amazonaws.com/up/{fid}?sig=1", "upload_headers": {}}, 201)
        if parts[0] == "files" and method == "GET":
            f = self.files[parts[1]]
            if f"https://prod-whop-assets-1.s3.amazonaws.com/up/{parts[1]}" in self.blobs:
                f["upload_status"] = "ready"
            return ok(f)
        if path == "/app_builds" and method == "GET":
            rows = [{k: v for k, v in b.items() if k != "app_id"} for b in self.builds.values()
                    if b["app_id"] == q.get("app_id")]
            if any(self.apps[q["app_id"]]["account"]["id"] != OURS for _ in [0]):
                return ok({"error": {"message": "not authorized for developer:manage_builds"}}, 403)
            return ok({"data": rows[::-1], "page_info": {"has_next_page": False, "end_cursor": None}})
        if path == "/app_builds" and method == "POST":
            archive = self.blobs[f"https://prod-whop-assets-1.s3.amazonaws.com/up/{data['attachment']['id']}"]
            if sha256(archive) != data["checksum"]:
                return ok({"error": "checksum"}, 400)
            src = (self.blobs[f"https://prod-whop-assets-1.s3.amazonaws.com/up/{data['source_attachment']['id']}"]
                   if data.get("source_attachment") else None)
            bid = self._new_build(data["app_id"], archive, src)
            return ok({k: v for k, v in self.builds[bid].items() if k != "app_id"})
        if parts[0] == "app_builds" and len(parts) == 2 and method == "GET":
            return ok({k: v for k, v in self.builds[parts[1]].items() if k != "app_id"})
        if parts[0] == "app_builds" and len(parts) == 3 and parts[2] == "promote":
            self._make_live(parts[1])
            return ok({k: v for k, v in self.builds[parts[1]].items() if k != "app_id"})
        return ok({"error": f"unhandled {method} {path}"}, 400)

    # -- helpers -----------------------------------------------------------------------------------
    def writes(self) -> list[tuple[str, str]]:
        return [(m, urllib.parse.urlsplit(u).path) for m, u, _, _ in self.calls
                if m != "GET" and "api.whop.com" in u]


def client(fake: FakeWhop, **kw) -> WhopSite:
    return WhopSite(api_key=KEY, company_id=OURS, transport=fake, sleep=lambda s: None, **kw)
