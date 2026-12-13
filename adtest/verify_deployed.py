"""Check the store owner's two deployed sites before any ad runs.

    .venv/bin/python -m adtest.verify_deployed https://<site A> https://<site B> [--out adtest/prereg/deployed.json]

For each site: its visible text (server-rendered HTML) must equal our built copy of that variant
(adtest/deploy/desktangle-{a,b}/preview), checkout must stay unavailable ("Orders are unavailable"), and the page
must carry the tracker tag with its own data-variant. Exit 0 only if both pass; adtest/launch.sh refuses otherwise.
Read-only GETs.
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def lines(html: str) -> list[str]:
    from loop.guardrails import visible_text  # noqa: PLC0415

    return [ln.strip() for ln in visible_text(html).splitlines() if ln.strip()]


def check(url: str, variant: str, html: str) -> dict:
    want = lines((ROOT / "adtest" / "deploy" / f"desktangle-{variant}" / "preview" / "index.html").read_text())
    got = lines(html)
    diff = [d for d in difflib.unified_diff(want, got, lineterm="", n=0)
            if d[:1] in "+-" and not d.startswith(("+++", "---"))]
    tag = re.search(r'<script[^>]+/_t/tracker\.js[^>]*data-variant="([ab])"', html) or \
        re.search(r'<script[^>]+data-variant="([ab])"[^>]*/_t/tracker\.js', html)
    probs = []
    if diff:
        probs.append("visible text differs from the built copy")
    if "Orders are unavailable" not in html:
        probs.append("'Orders are unavailable' missing: checkout must stay unavailable")
    if not tag:
        probs.append("tracker tag missing")
    elif tag.group(1) != variant:
        probs.append(f"tracker tag says data-variant={tag.group(1)!r}, expected {variant!r}")
    return {"url": url, "variant": variant, "ok": not probs, "problems": probs, "text_diff": diff[:60]}


def fetch(url: str) -> str:
    req = urllib.request.Request(url, headers={"user-agent": "adtest-verify/1"})
    with urllib.request.urlopen(req, timeout=30) as r:  # noqa: S310 - the URLs the owner posted
        return r.read().decode("utf-8", "replace")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m adtest.verify_deployed", description=__doc__.split("\n\n")[0])
    ap.add_argument("url_a")
    ap.add_argument("url_b")
    ap.add_argument("--out", default="adtest/prereg/deployed.json")
    a = ap.parse_args(argv)
    res = [check(u, v, fetch(u)) for u, v in ((a.url_a, "a"), (a.url_b, "b"))]
    rec = {"checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "sites": res,
           "ok": all(r["ok"] for r in res)}
    Path(a.out).write_text(json.dumps(rec, indent=2, ensure_ascii=False) + "\n")
    for r in res:
        print(f"{r['variant'].upper()} {r['url']}: {'OK' if r['ok'] else 'FAIL: ' + '; '.join(r['problems'])}")
        for d in r["text_diff"][:20]:
            print("   " + d)
    return 0 if rec["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
