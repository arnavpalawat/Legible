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
                '<script src="/_t/rrweb.js" defer></script><script src="/_t/tracker.js" defer></script>')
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


def loop_guardrails(page: dict[str, bytes], variant: dict, spec: dict) -> dict:
    """Run a variant's edits through the loop's own edit guardrails (loop.guardrails.check_patch,
    the same call the loop makes on every fix) against the unedited page as served: index.html
    plus its JS/CSS bundles, and the store's catalog (spec["catalog"]). Any blocking problem
    stops the build. Returns the result, which goes into manifest.json."""
    from loop import guardrails  # noqa: PLC0415

    cat_path = spec.get("guardrails_catalog") or spec.get("catalog")  # seeded: the catalog the loop checked with
    catalog = json.loads(Path(cat_path).read_text()) if cat_path else None
    files = {k: d for k, d in page.items() if k == "index.html" or k.endswith((".js", ".css"))}
    edits = [{"find": e["find"], "replace": e["replace"]} for e in variant.get("edits", [])]
    res = guardrails.check_patch(edits, catalog=catalog,
                                 page_html=files["index.html"].decode("utf-8", "surrogateescape"), page_files=files)
    if res["blocking"]:
        raise ValueError(f"variant {variant.get('name')!r} fails loop.guardrails.check_patch: {res['blocking']}")
    return {"check": "loop.guardrails.check_patch", "blocking": [], "warnings": res["warnings"],
            "impl": res["impl"], "catalog": spec.get("catalog")}


def seed(spec: dict, base: dict[str, bytes]) -> tuple[dict[str, bytes], dict | None]:
    """A seeded study (spec["seed"]): apply the seeded store's planted edits (loop/seeded/<store>.json, truthfulness
    checked in code) to the mirror, so A is the seeded copy and B's edits apply on top of it. Returns (files,
    manifest entry), or the mirror unchanged when the spec has no seed."""
    if not spec.get("seed"):
        return base, None
    from loop.seeded import desktangle  # noqa: PLC0415

    sspec = json.loads(Path(spec["seed"]["spec"]).read_text())
    if sspec["base_url"].rstrip("/") != spec["url"].rstrip("/"):
        raise ValueError(f"seed {sspec['id']} is a copy of {sspec['base_url']}, not of {spec['url']}")
    probs = desktangle.check_truthful(sspec)
    if probs:
        raise ValueError("planted edits fail the truthfulness check: " + "; ".join(probs))
    seeded, report = apply_edits(base, desktangle.planted_edits(sspec))
    return seeded, {"id": sspec["id"], "spec": spec["seed"]["spec"], "spec_sha256": sha256_bytes(
        Path(spec["seed"]["spec"]).read_bytes()), "planted": [p["id"] for p in sspec["planted"]], "edits": report}


def loop_output(spec: dict, variant: dict) -> dict | None:
    """B of a seeded study must be exactly what the loop accepted: its edits equal the trajectory's combined patch
    (the accepted fixes, in order), nothing added or left out. Returns the provenance for the manifest."""
    src = variant.get("loop_trajectory")
    if not src:
        return None
    t = json.loads(Path(src).read_text())
    accepted = (t.get("history") or {}).get("accepted") or []
    want = [{"find": e["find"], "replace": e["replace"]} for a in accepted for e in a["patch"]]
    got = [{"find": e["find"], "replace": e["replace"]} for e in variant.get("edits", [])]
    if got != want or t.get("combined_patch") is None or \
            [{"find": e["find"], "replace": e["replace"]} for e in t["combined_patch"]] != want:
        raise ValueError(f"variant {variant.get('name')!r}: edits are not exactly the loop's accepted fixes in {src}")
    if t.get("url") != json.loads(Path(spec["seed"]["spec"]).read_text())["seeded_url"]:
        raise ValueError(f"{src} is a loop run on {t.get('url')}, not on the seeded copy")
    return {"trajectory": src, "trajectory_sha256": sha256_bytes(Path(src).read_bytes()),
            "accepted": [{"task_id": a["task_id"], "round": a.get("round"), "human_check": a.get("human_check")}
                         for a in accepted]}


def build(spec: dict, out: Path, *, files: dict[str, bytes] | None = None) -> dict:
    """Write out/<variant>/... and out/_t/..., plus out/manifest.json; return the manifest.
    ``files`` (a ready mirror) skips the network, for tests."""
    base = files if files is not None else mirror_all(spec["url"], spec.get("routes", []))
    original = dict(base)
    base, seeded = seed(spec, base)

    def strip_all(fs: dict[str, bytes]) -> tuple[dict[str, bytes], int]:
        st, n = {}, 0
        for name, data in fs.items():
            if name.endswith(".html"):
                html, k = strip_third_party(data.decode("utf-8", "surrogateescape"))
                n += k
                data = html.encode("utf-8", "surrogateescape")
            st[name] = data
        return st, n

    stripped, n_stripped = strip_all(base)
    stripped_original, _ = strip_all(original)

    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    manifest: dict = {"source_url": spec["url"], "routes": ["/"] + list(spec.get("routes", [])),
                      "third_party_tags_stripped": n_stripped, "variants": {}, "files": {}}
    if seeded:
        manifest["seed"] = seeded
    for v in VARIANTS:
        vs = spec["variants"][v]
        design = None
        if vs.get("agent_design"):  # an agent-designed variant on the ORIGINAL page (adtest/agent_design.py)
            from adtest import agent_design  # noqa: PLC0415

            design = agent_design.load(vs["agent_design"])
            cat = json.loads(Path(spec.get("guardrails_catalog") or spec["catalog"]).read_text())
            probs = agent_design.check(design, cat)
            if probs:
                raise ValueError(f"variant {v} fails the agent-design checks: {probs}")
            vs = {**vs, "edits": [{k: e[k] for k in ("find", "replace", "count")} for e in design["edits"]]}
        guard = loop_guardrails(stripped, vs, spec) if vs.get("loop_guardrails") else None
        placeholder = vs.get("name") == "placeholder-b-same-as-a" and not vs.get("edits")
        provenance = loop_output(spec, vs) if seeded and not placeholder and not design else None
        if placeholder:
            manifest["placeholder_b"] = "B = A, for scanning A early; this build is never used for the study"
        if seeded and v == "b" and provenance is None and not placeholder and not design:
            raise ValueError("a seeded study's B must be the loop's output (loop_trajectory) or an agent design")
        edited, report = apply_edits(stripped_original if design else stripped, vs.get("edits", []))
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
        if guard is not None:
            manifest["variants"][v]["loop_guardrails"] = guard
        if provenance is not None:
            manifest["variants"][v]["loop_output"] = provenance
        if design is not None:
            manifest["variants"][v]["agent_design"] = {
                "file": vs["agent_design"], "sha256": sha256_bytes(Path(vs["agent_design"]).read_bytes()),
                "label": design["label"], "applies_to": design["applies_to"], "checks": "adtest/agent_design.py: pass"}
    tracker_cfg = spec.get("tracker", {})
    if not tracker_cfg.get("units"):
        raise ValueError("spec.tracker.units is empty: the logger needs the page sections")
    if len(tracker_cfg["units"]) > 16 or len(tracker_cfg.get("aux", [])) > 4:
        raise ValueError("at most 16 units and 4 aux selectors")
    if len(tracker_cfg.get("first_step", [])) > 8 or len(tracker_cfg.get("hover", [])) > 16:
        raise ValueError("at most 8 first-step and 16 hover selectors")
    statics = {"tracker.js": (HERE / "tracker.js").read_bytes(),
               "privacy.html": (HERE / "privacy.html").read_bytes(),
               "rrweb.js": (HERE / "vendor" / "rrweb-2.4.0.min.js").read_bytes(),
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
    ap.add_argument("--mirror-cache", type=Path, default=None,
                    help="reuse the mirror saved here (fetch and save it if absent), so A builds byte-identically "
                         "across builds (the live page's bundles carry per-fetch timestamps)")
    ap.add_argument("--b-same-as-a", action="store_true",
                    help="placeholder build for scanning A early: B gets no edits (never used for the study)")
    a = ap.parse_args(argv)
    spec = json.loads(Path(a.spec).read_text())
    files = None
    if a.mirror_cache:
        if a.mirror_cache.exists():
            files = {str(p.relative_to(a.mirror_cache)): p.read_bytes()
                     for p in sorted(a.mirror_cache.rglob("*")) if p.is_file()}
        else:
            files = mirror_all(spec["url"], spec.get("routes", []))
            for k, v in files.items():
                (a.mirror_cache / k).parent.mkdir(parents=True, exist_ok=True)
                (a.mirror_cache / k).write_bytes(v)
    if a.b_same_as_a:
        spec["variants"]["b"] = {"name": "placeholder-b-same-as-a", "edits": [],
                                 "loop_trajectory": spec["variants"]["b"].get("loop_trajectory")}
        spec.pop("seed_b_check", None)
    m = build(spec, Path(a.out), files=files)
    for v, info in m["variants"].items():
        print(f"{v} ({info['name']}): edits replaced {[e['replaced'] for e in info['edits']]}", file=sys.stderr)
    print(f"build_id {m['build_id']}  files {len(m['files'])}  third-party tags stripped "
          f"{m['third_party_tags_stripped']}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
