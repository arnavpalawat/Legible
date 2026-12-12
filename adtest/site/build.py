"""Build the two static variants (A = the page as it is, B = one visible change) that
the ad test serves, plus the logger and the privacy page.

    .venv/bin/python -m adtest.site.build --spec adtest/spec.json --out adtest/site/build

Reuses ``bench.static_site``: a byte-for-byte mirror of the live page (HTML plus every
same-origin file it loads) with plain text edits applied to the HTML and the JS bundles
alike, so React's hydration keeps the edit on screen. On top of that this build:

- also mirrors same-origin images (``/img/...``) and the extra routes in the spec
  (e.g. ``/checkout``), read-only GETs;
- strips third-party scripts and links (the Whop pixel, Cloudflare analytics, web
  fonts), so visitors' browsers talk to nobody but this site. The server's CSP
  (``connect-src 'self'`` etc.) enforces the same thing;
- moves each variant's files under ``/_a/`` or ``/_b/`` so both variants can be served
  at ``/`` from one origin (the SPA router keeps seeing ``/``), with the variant
  picked server-side;
- adds a placeholder ``<script id="adtest-config">`` (filled per request by the
  collector) and ``<script src="/_t/tracker.js">`` to every page's ``<head>``;
- writes ``manifest.json`` with the sha256 of every file and a ``build_id`` over all
  of them, which predictions.json records and every logged event carries.

Edits must be visible to human visitors (CLAUDE.md hard rule): text a visitor reads,
never hidden text or instructions aimed at agents.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

from adtest.common import canonical_json, sha256_bytes
from bench.static_site import _get, apply_edits, mirror

HERE = Path(__file__).resolve().parent
CONFIG_PLACEHOLDER = "__ADTEST_CONFIG__"
HEAD_SNIPPET = (f'<script id="adtest-config" type="application/json">{CONFIG_PLACEHOLDER}</script>'
                '<script src="/_t/tracker.js" defer></script>')
VARIANTS = ("a", "b")
TEXT_EXT = {".html", ".js", ".css"}
_MEDIA_REF = re.compile(r"""["'`(](/[A-Za-z0-9_\-/]+\.(?:png|jpe?g|webp|gif|svg|ico|avif|woff2?))""")
_STRIP = [
    re.compile(r"<script\b[^>]*\bsrc=\"https?://[^\"]*\"[^>]*>.*?</script>", re.S | re.I),
    re.compile(r"<script\b[^>]*\bdata-whop-pixel\b[^>]*>.*?</script>", re.S | re.I),
    re.compile(r"<link\b[^>]*\bhref=\"https?://[^\"]*\"[^>]*/?>", re.S | re.I),
]
_EXTERNAL_LOAD = re.compile(r"<(?:script|link|img|iframe|source)\b[^>]*\b(?:src|href)=\"(?:https?:)?//", re.I)


def route_file(route: str) -> str:
    """'/' -> 'index.html', '/checkout' -> 'checkout/index.html'."""
    r = route.strip("/")
    return "index.html" if not r else f"{r}/index.html"


def mirror_all(url: str, routes: list[str], get: Callable[[str], bytes] = _get,
               mirror_fn: Callable[[str], dict[str, bytes]] = mirror) -> dict[str, bytes]:
    """The page, its /assets/ files, the same-origin media they reference, and extra routes."""
    origin = "{0.scheme}://{0.netloc}".format(urlsplit(url))
    files = dict(mirror_fn(url))
    for r in routes:
        name = route_file(r)
        if name not in files:
            files[name] = get(origin + "/" + r.strip("/"))
    media: set[str] = set()
    for name, data in files.items():
        if Path(name).suffix in TEXT_EXT:
            media |= set(_MEDIA_REF.findall(data.decode("utf-8", "replace")))
    for m in sorted(media):
        if m.lstrip("/") not in files:
            files[m.lstrip("/")] = get(origin + m)
    return files


def strip_third_party(html: str) -> tuple[str, int]:
    n = 0
    for rx in _STRIP:
        html, k = rx.subn("", html)
        n += k
    if _EXTERNAL_LOAD.search(html):
        raise ValueError(f"external resource left after stripping: {_EXTERNAL_LOAD.search(html).group(0)[:120]}")
    return html, n


def served_name(name: str, variant: str) -> str:
    """Where a mirrored file is served: pages at their route, JS/CSS (which edits may
    change) under /_<variant>/, media (identical in both variants) once under /_m/."""
    if name.endswith(".html"):
        return name
    return f"_{variant}/{name}" if Path(name).suffix in TEXT_EXT else f"_m/{name}"


def prefix_paths(files: dict[str, bytes], variant: str) -> dict[str, bytes]:
    """Move every non-HTML file to its served path and rewrite the references to it."""
    assets = sorted((n for n in files if not n.endswith(".html")), key=len, reverse=True)
    out: dict[str, bytes] = {}
    for name, data in files.items():
        if Path(name).suffix in TEXT_EXT:
            text = data.decode("utf-8", "surrogateescape")
            for a in assets:
                # keep the leading slash as it was: Vite's preload map lists deps as
                # "assets/x.js" and prepends the base "/" itself
                text = re.sub(r"""(["'`(])(/?)""" + re.escape(a) + r"""(?=["'`)?#])""",
                              lambda m, a=a: f"{m.group(1)}{m.group(2)}{served_name(a, variant)}", text)
            data = text.encode("utf-8", "surrogateescape")
        out[served_name(name, variant)] = data
    return out


def inject_head(html: str) -> str:
    if "</head>" not in html:
        raise ValueError("no </head> to inject the logger into")
    return html.replace("</head>", HEAD_SNIPPET + "</head>", 1)


def build(spec: dict, out: Path, *, files: dict[str, bytes] | None = None) -> dict:
    """Write out/<variant>/... and out/_t/..., plus out/manifest.json; return the manifest.
    ``files`` (a ready mirror) skips the network, for tests."""
    base = files if files is not None else mirror_all(spec["url"], spec.get("routes", []))
    stripped: dict[str, bytes] = {}
    n_stripped = 0
    for name, data in base.items():
        if name.endswith(".html"):
            html, k = strip_third_party(data.decode("utf-8", "surrogateescape"))
            n_stripped += k
            data = html.encode("utf-8", "surrogateescape")
        stripped[name] = data

    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    manifest: dict = {"source_url": spec["url"], "routes": ["/"] + list(spec.get("routes", [])),
                      "third_party_tags_stripped": n_stripped, "variants": {}, "files": {}}
    for v in VARIANTS:
        vs = spec["variants"][v]
        edited, report = apply_edits(stripped, vs.get("edits", []))
        served = prefix_paths(edited, v)
        for name in list(served):
            if name.endswith(".html"):
                served[name] = inject_head(served[name].decode("utf-8", "surrogateescape")).encode(
                    "utf-8", "surrogateescape")
        for name, data in served.items():
            rel = name if name.startswith("_m/") else f"{v}/{name}"
            if rel in manifest["files"] and manifest["files"][rel] != sha256_bytes(data):
                raise ValueError(f"{rel} differs between variants; edits may only touch HTML/JS/CSS")
            p = out / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
            manifest["files"][rel] = sha256_bytes(data)
        manifest["variants"][v] = {"name": vs["name"], "edits": report}
        manifest["variants"][v]["why"] = vs.get("why", "")
    tracker_cfg = spec.get("tracker", {})
    if not tracker_cfg.get("units"):
        raise ValueError("spec.tracker.units is empty: the logger needs the page sections")
    if len(tracker_cfg["units"]) > 16 or len(tracker_cfg.get("aux", [])) > 4:
        raise ValueError("at most 16 units and 4 aux selectors")
    statics = {"tracker.js": (HERE / "tracker.js").read_bytes(),
               "privacy.html": (HERE / "privacy.html").read_bytes(),
               "site_config.json": (json.dumps(tracker_cfg, indent=2, sort_keys=True) + "\n").encode()}
    (out / "_t").mkdir(exist_ok=True)
    for name, data in statics.items():
        (out / "_t" / name).write_bytes(data)
        manifest["files"][f"_t/{name}"] = sha256_bytes(data)
    manifest["build_id"] = build_id(manifest["files"])
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    return manifest


def build_id(file_hashes: dict[str, str]) -> str:
    return sha256_bytes(canonical_json(file_hashes))[:16]


def hash_tree(root: Path) -> dict[str, str]:
    """{relative path: sha256} for every served file under a build dir (not manifest.json)."""
    return {str(p.relative_to(root)): sha256_bytes(p.read_bytes())
            for p in sorted(root.rglob("*")) if p.is_file() and p.name != "manifest.json"}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m adtest.site.build", description=__doc__.split("\n\n")[0])
    ap.add_argument("--spec", default="adtest/spec.json")
    ap.add_argument("--out", default="adtest/site/build")
    a = ap.parse_args(argv)
    m = build(json.loads(Path(a.spec).read_text()), Path(a.out))
    for v, info in m["variants"].items():
        print(f"{v} ({info['name']}): edits replaced {[e['replaced'] for e in info['edits']]}", file=sys.stderr)
    print(f"build_id {m['build_id']}  files {len(m['files'])}  third-party tags stripped "
          f"{m['third_party_tags_stripped']}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
