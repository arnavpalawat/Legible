"""Export the "Website: before / after" view's data: the store's real saved page before the fix and after it.

    python -m bench.beforeafter_export designforge-pro/seats_period-3-seats-8mo --store designforge-pro \
        [--confirm test_output/fixpass/confirm/designforge-pro__seats_period-3-seats-8mo]

Inputs, all from the fix pass's confirm run of that task (the same directory bench/replay_export.py reads):
- site/manifest.json and site/<port>/: the saved copy of the store page the confirm served (original, fix, control),
  built by bench.static_site from the live page;
- fix.sha256: the identity of the fix + control the confirm measured (bench.fixpass.confirm.fix_sha);
- main/runs.jsonl: the confirm's shopper runs, one row per run, each carrying its arm.

What it checks before writing anything:
- the edits in the manifest hash to fix.sha256, and every counted run row carries that same hash;
- bench.static_site.apply_edits(original copy, edits) reproduces the saved fix copy byte for byte, so the "after"
  page is the before page plus exactly the accepted edits and nothing else.

What it writes (site/src/agent-replay/data/beforeafter/<store>.json):
- css: the page's own stylesheet, once;
- before / after: index.html of the original copy and of apply_edits(original copy), made static for a sandboxed
  iframe: scripts, preloads and third-party links (Google Fonts, analytics) removed, link targets and event handlers
  dropped, a CSP that allows inline styles only. The same transform runs on both pages after the edits are applied;
- edits: find / replace / how many places each replaced (from apply_edits' own report);
- evidence: wrong-plan counts per arm from the runs (re-graded as confirm.analyze does) and Fisher p-values from
  bench.fixpass.stats, the same test the confirm used.
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from bench.fixpass import confirm, screen, stats
from bench.static_site import apply_edits

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "site" / "src" / "agent-replay" / "data" / "beforeafter"
CSS_SLOT = "<style data-ba-css></style>"
CSP = ("<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'; "
       "img-src data:; font-src 'none'; form-action 'none'; base-uri 'none'\">")


def read_site(d: Path) -> dict[str, bytes]:
    return {str(p.relative_to(d)): p.read_bytes() for p in sorted(d.rglob("*")) if p.is_file()}


def static_page(files: dict[str, bytes]) -> tuple[str, str]:
    """(html, css): index.html with nothing that runs or fetches; the local stylesheet goes into CSS_SLOT."""
    html = files["index.html"].decode("utf-8")
    css_parts: list[str] = []

    def link(m: re.Match) -> str:
        tag = m.group(0)
        href = re.search(r'\bhref="([^"]*)"', tag)
        if re.search(r'\brel="stylesheet"', tag) and href and href.group(1).startswith("/") \
                and not href.group(1).startswith("//"):
            css_parts.append(files[href.group(1).lstrip("/")].decode("utf-8"))
            return CSS_SLOT if len(css_parts) == 1 else ""
        return ""  # modulepreload, preconnect, Google Fonts: nothing the static page needs

    html = re.sub(r"<script\b[^>]*>.*?</script\s*>", "", html, flags=re.S | re.I)
    html = re.sub(r"<link\b[^>]*>", link, html, flags=re.I)
    html = re.sub(r"<meta\b[^>]*\b(?:property|http-equiv)=[^>]*>", "", html, flags=re.I)
    html = re.sub(r'<meta\b[^>]*\bname="(?:description|twitter:[a-z]+|theme-color)"[^>]*>', "", html, flags=re.I)
    html = re.sub(r'\s(?:href|src|srcset|action|formaction|xlink:href|ping)="[^"]*"', "", html, flags=re.I)
    html = re.sub(r'\son[a-z]+="[^"]*"', "", html, flags=re.I)
    if re.search(r"<(?:script|iframe|object|embed|base)\b|\son[a-z]+=|javascript:", html, flags=re.I):
        raise SystemExit("[beforeafter] the static page still has something that runs or loads; check static_page")
    html = html.replace("<head>", "<head>" + CSP, 1)
    css = "\n".join(css_parts)
    if "</style" in css.lower():
        raise SystemExit("[beforeafter] the stylesheet contains </style; refusing to inline it")
    return html, css


def evidence(confirm_dir: Path, sha: str, task_id: str) -> dict:
    rows = confirm.runner.load_rows(confirm_dir / "main" / "runs.jsonl")
    other = sorted({r.get("base_task") for r in rows} - {task_id})
    if other:
        raise SystemExit(f"[beforeafter] runs of other tasks in main/runs.jsonl: {other}")
    bad = sorted({r.get("fix_sha256") for r in rows} - {sha})
    if bad:
        raise SystemExit(f"[beforeafter] runs of another fix in main/runs.jsonl: {bad}")
    rows = screen.regrade(rows, confirm.all_tasks())
    o, f, c = (confirm._fails(rows, a) for a in confirm.ARMS)
    return {"original": {"wrong": o[0], "runs": o[1]}, "fix": {"wrong": f[0], "runs": f[1]},
            "control": {"wrong": c[0], "runs": c[1]},
            "p_fix": stats.fisher(f[0], f[1], o[0], o[1]), "p_control": stats.fisher(c[0], c[1], o[0], o[1]),
            "test": "two-sided Fisher exact, each arm vs original (bench/fixpass/stats.py)",
            "model": sorted({r["model"] for r in rows})}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m bench.beforeafter_export", description=__doc__.split("\n\n")[0])
    ap.add_argument("task_id")
    ap.add_argument("--store", required=True, help="the site's store slug (the replay's data/<store>.json)")
    ap.add_argument("--confirm", default="")
    a = ap.parse_args(argv)

    cdir = Path(a.confirm or confirm.OUT / "confirm" / confirm.slug(a.task_id))
    manifest = json.loads((cdir / "site" / "manifest.json").read_text())
    port = {v["name"]: p for p, v in manifest["variants"].items()}
    var = {name: manifest["variants"][port[name]] for name in confirm.ARMS}
    as_spec = lambda name: [{"find": e["find"], "replace": e["replace"], "count": e["replaced"]} for e in var[name]["edits"]]
    fix, control = as_spec("fix"), as_spec("control")
    sha = confirm.fix_sha({"fix": fix, "control": control})
    marker = (cdir / "fix.sha256").read_text().strip()
    if sha != marker:
        raise SystemExit(f"[beforeafter] the manifest's edits hash to {sha[:12]}, the confirm measured {marker[:12]}")

    before_files = read_site(cdir / "site" / port["original"])
    after_files, report = apply_edits(before_files, fix)
    saved_fix = read_site(cdir / "site" / port["fix"])
    if after_files != saved_fix:
        diff = sorted(k for k in set(after_files) | set(saved_fix) if after_files.get(k) != saved_fix.get(k))
        raise SystemExit(f"[beforeafter] apply_edits(original) differs from the saved fix copy in {diff}")

    before, css = static_page(before_files)
    after, css_after = static_page(after_files)
    assert css == css_after, "an edit changed the stylesheet; this view shows text edits only"

    doc = {
        "store": a.store, "task_id": a.task_id, "source_url": manifest["source_url"],
        "source": {"confirm": str(cdir.relative_to(REPO)) if cdir.is_relative_to(REPO) else str(cdir),
                   "before": f"site/{port['original']} (saved copy of {manifest['source_url']}, served as the "
                             f"'original' arm of the confirm)",
                   "exported": datetime.now(timezone.utc).strftime("%Y-%m-%d"), "by": "bench/beforeafter_export.py"},
        "fix_sha256": sha,
        "edits": [{"find": r["find"], "replace": r["replace"], "replaced": r["replaced"], "files": r["files"]}
                  for r in report],
        "control": control,
        "evidence": evidence(cdir, sha, a.task_id),
        "css": css, "before": before, "after": after,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"{a.store}.json"
    path.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n")
    e = doc["evidence"]
    print(f"{path.relative_to(REPO)}: {len(doc['edits'])} edits, before {len(before)} B, after {len(after)} B, "
          f"css {len(css)} B; wrong {e['original']['wrong']}/{e['original']['runs']} -> {e['fix']['wrong']}/"
          f"{e['fix']['runs']}, control {e['control']['wrong']}/{e['control']['runs']}, p = {e['p_fix']:.2g}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
