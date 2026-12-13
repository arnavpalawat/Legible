#!/usr/bin/env python3
"""Apply this folder's edits.json to a copy of the DeskTangle source tree.

    python apply_edits.py ~/desktangle-a           # dry run: shows what would change, writes nothing
    python apply_edits.py ~/desktangle-a --write   # apply

Searches .tsx/.ts/.jsx/.js/.json/.md/.html/.css files (skipping node_modules, .git, dist, build, .output, .next,
.vercel) for each edit's find text, in order. Each find must occur exactly its expected number of times across
the tree; otherwise nothing is written and the mismatch is printed with every place it was found. Visible text
only: no styling, prices, checkout or other facts change. Run it on a COPY of your repo, never on the live store's.
Standard library only (Python 3.8+).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

EXT = {".tsx", ".ts", ".jsx", ".js", ".json", ".md", ".html", ".css"}
SKIP = {"node_modules", ".git", "dist", "build", ".output", ".next", ".vercel", ".turbo", "coverage"}
HERE = Path(__file__).resolve().parent


def source_files(root: Path) -> list[Path]:
    out = []
    for p in sorted(root.rglob("*")):
        if p.is_file() and p.suffix in EXT and not (set(p.relative_to(root).parts) & SKIP) \
                and p.name not in ("edits.json", "package-lock.json"):
            out.append(p)
    return out


def apply(root: Path, edits: list[dict], write: bool) -> int:
    files = {p: p.read_text(encoding="utf-8", errors="surrogateescape") for p in source_files(root)}
    bad = []
    for i, e in enumerate(edits, 1):
        if e.get("append_css"):  # add style rules to the one stylesheet that styles the given selector
            sel = re.compile(re.escape(e["append_css"]) + r"\s*\{")
            css = [p for p, t in files.items() if p.suffix == ".css" and sel.search(t)]
            label = f"{i}. [{e.get('id', '')}] append styles to the stylesheet with {e['append_css']!r}"
            if len(css) != 1:
                bad.append(f"{label}: expected 1 such .css file, found {len(css)} "
                           f"({', '.join(str(p.relative_to(root)) for p in css) or 'none'})")
                continue
            print(f"ok  {label}  ({css[0].relative_to(root)})")
            files[css[0]] = files[css[0]].rstrip("\n") + "\n" + e["text"] + "\n"
            continue
        rx = re.compile(e["find"]) if e.get("regex") else re.compile(re.escape(e["find"]))
        hits = [(p, len(rx.findall(t))) for p, t in files.items()]
        hits = [(p, n) for p, n in hits if n]
        total = sum(n for _, n in hits)
        where = ", ".join(f"{p.relative_to(root)} x{n}" for p, n in hits) or "nowhere"
        label = f"{i}. [{e.get('id', '')}] {e['find'][:90]!r} -> {e['replace'][:90]!r}"
        if total != e["count"]:
            bad.append(f"{label}: expected {e['count']}, found {total} ({where})")
            continue
        print(f"ok  {label}  ({where})")
        for p, _ in hits:  # later edits see earlier ones (B = the planted problems, then the fixes)
            files[p] = rx.sub((lambda m: m.expand(e["replace"])) if e.get("regex") else (lambda m: e["replace"]),
                              files[p])
    if bad:
        print("\nREFUSED, nothing written. These finds did not match their expected count:", file=sys.stderr)
        for b in bad:
            print("  " + b, file=sys.stderr)
        print("Is this the original DeskTangle source (not already edited)? Post this output on issue #1.",
              file=sys.stderr)
        return 2
    if not write:
        print("\ndry run: all edits match. Re-run with --write to apply.")
        return 0
    for p, t in files.items():
        if p.read_text(encoding="utf-8", errors="surrogateescape") != t:
            p.write_text(t, encoding="utf-8", errors="surrogateescape")
            print(f"wrote {p.relative_to(root)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("source", type=Path, help="a COPY of the DeskTangle source tree")
    ap.add_argument("--write", action="store_true", help="apply (default: dry run)")
    ap.add_argument("--edits", type=Path, default=HERE / "edits.json")
    a = ap.parse_args(argv)
    if not a.source.is_dir():
        print(f"{a.source} is not a directory", file=sys.stderr)
        return 2
    spec = json.loads(a.edits.read_text())
    print(f"{spec['variant'].upper()}: {spec['what']}\n")
    return apply(a.source.resolve(), spec["edits"], a.write)


if __name__ == "__main__":
    sys.exit(main())
