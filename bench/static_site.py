"""Static copies of a live store page, with visible text edits, for the
Claude transfer check (docs/agent-brain.md §8: "edit the actual page,
re-capture it, rerun the agents ... with a control").

We cannot edit Polly's live Whop sites, so each variant is a byte-for-byte
mirror of the live page (HTML plus every same-origin /assets/ file it loads,
JS included, so the page behaves exactly as live: expanders, modals,
hydration) with a list of plain text replacements applied to the HTML and the
JS bundles alike. Applying the same edit to the server-rendered HTML and to the
bundle's data keeps React's hydration consistent, so the edit stays on screen.

Each variant is served at the ROOT of its own port (http://127.0.0.1:<port>/)
inside the Modal browser container (``bench.browser_modal``), so absolute
``/assets/...`` paths keep working and the URL the shopper sees carries no
variant name. Which port is which variant lives only in ``manifest.json``,
never in anything the shopper reads.

Edits must be visible to human visitors (CLAUDE.md hard rule): text a
visitor reads, never hidden text or instructions aimed at agents.

    python -m bench.static_site --spec spec.json --out DIR

spec.json::

    {"url": "https://designforge-pro.whop.site/",
     "variants": {"8001": {"name": "original", "edits": []},
                  "8002": {"name": "fix", "edits": [{"find": "...", "replace": "...", "count": 2}]}}}

``count`` (default: at least 1) is the exact number of occurrences the edit
must replace across all files, so a page change upstream fails loudly instead
of silently producing an unedited "fix".
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import ssl
import sys
import urllib.request
from pathlib import Path
from urllib.parse import urljoin, urlsplit

try:
    import certifi
    _SSL_CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    _SSL_CTX = ssl.create_default_context()

UA = "Mozilla/5.0 (compatible; WhopBench static mirror)"
# /assets/ bundles, plus images a bundle names by absolute path (/img/hero.png on the cart stores).
_ASSET_REF = re.compile(r"""["'`(](/assets/[A-Za-z0-9_.\-/]+|/(?:img|images|static)/[A-Za-z0-9_.\-/]+"""
                        r"""\.(?:png|jpe?g|webp|gif|svg|avif))""")
_REL_JS = re.compile(r"""["'`](\./[A-Za-z0-9_.\-]+\.(?:js|css))["'`]""")
TEXT_EXT = {".html", ".js", ".css"}


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30, context=_SSL_CTX) as r:
        return r.read()


def mirror(url: str) -> dict[str, bytes]:
    """{relative path: bytes} for the page (index.html) and every same-origin
    /assets/ file it references, followed through JS/CSS imports.

    A seeded store URL (``loop.seeded``: a static copy with disclosed problems planted
    into the copy) returns that seeded copy; it has no live page of its own."""
    from loop import seeded  # noqa: PLC0415

    if seeded.is_seeded(url):
        return seeded.files(url)
    return _mirror_live(url)


def _mirror_live(url: str) -> dict[str, bytes]:
    origin = "{0.scheme}://{0.netloc}".format(urlsplit(url))
    files: dict[str, bytes] = {"index.html": _get(url)}
    todo = sorted(set(_ASSET_REF.findall(files["index.html"].decode("utf-8", "replace"))))
    seen: set[str] = set()
    while todo:
        path = todo.pop()
        if path in seen:
            continue
        seen.add(path)
        data = _get(origin + path)
        files[path.lstrip("/")] = data
        if Path(path).suffix in (".js", ".css"):
            text = data.decode("utf-8", "replace")
            refs = set(_ASSET_REF.findall(text))
            refs |= {urljoin(path, r) for r in _REL_JS.findall(text)}
            todo += sorted(r for r in refs if r not in seen)
    return files


def apply_edits(files: dict[str, bytes], edits: list[dict]) -> tuple[dict[str, bytes], list[dict]]:
    """Apply text replacements to every text file; return (files, per-edit report)."""
    out = dict(files)
    report = []
    for e in edits:
        find, repl = e["find"], e["replace"]
        hits: dict[str, int] = {}
        for name, data in out.items():
            if Path(name).suffix not in TEXT_EXT:
                continue
            text = data.decode("utf-8", "surrogateescape")
            n = text.count(find)
            if n:
                hits[name] = n
                out[name] = text.replace(find, repl).encode("utf-8", "surrogateescape")
        total = sum(hits.values())
        want = e.get("count")
        if total == 0 or (want is not None and total != want):
            raise ValueError(f"edit {find[:60]!r}: replaced {total} occurrence(s) {hits}, expected {want or '>= 1'}")
        report.append({"find": find, "replace": repl, "replaced": total, "files": hits})
    return out, report


def build(spec: dict, out: Path) -> dict:
    """Write one directory per port under *out* plus manifest.json; return the manifest."""
    base = mirror(spec["url"])
    out.mkdir(parents=True, exist_ok=True)
    manifest = {"source_url": spec["url"], "variants": {}}
    for port, v in spec["variants"].items():
        files, report = apply_edits(base, v.get("edits", []))
        root = out / str(port)
        for name, data in files.items():
            p = root / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
        manifest["variants"][str(port)] = {
            "name": v["name"],
            "url": f"http://127.0.0.1:{port}/",
            "edits": report,
            "index_sha256": hashlib.sha256(files["index.html"]).hexdigest(),
            "files": sorted(files),
        }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def load_site(static_dir: str | Path) -> dict[str, bytes]:
    """Every file under the numeric port directories of *static_dir*, keyed
    '<port>/<path>', for ``bench.browser_modal.serve``."""
    root = Path(static_dir)
    files: dict[str, bytes] = {}
    for d in sorted(root.iterdir()):
        if d.is_dir() and d.name.isdigit():
            for p in d.rglob("*"):
                if p.is_file():
                    files[str(p.relative_to(root))] = p.read_bytes()
    if not files:
        raise SystemExit(f"[static_site] no <port>/ directories under {root}")
    return files


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m bench.static_site", description=__doc__.split("\n\n")[0])
    ap.add_argument("--spec", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    m = build(json.loads(Path(a.spec).read_text()), Path(a.out))
    for port, v in m["variants"].items():
        print(f"{v['url']}  {v['name']:10s} edits: {[e['replaced'] for e in v['edits']]}  {len(v['files'])} files",
              file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
