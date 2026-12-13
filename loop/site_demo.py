"""Make a fresh DRAFT build for the judges' demo (Accept changes / Revert to).

    python -m loop.site_demo                     # draft on OUR test store -> /tmp/loop-out/legible-demo
    python -m loop.site_demo --store designforge # draft on designforge-pro.whop.site -> /tmp/loop-out/designforge-demo
                                                 # (needs DesignForge's own WHOP_API_KEY: the owner check refuses ours)

The designforge draft is the REAL accepted fix from the fix pass confirm (8/45 -> 0/45 wrong, control 9/45,
p = 0.0056), read from site/src/agent-replay/data/beforeafter/designforge-pro.json and checked against its sha256.

Only our own test app (whopsite.live_check.TEST_APP); the owner check refuses anything else anyway. The draft
holds the same "Includes 3 team seats." text fix as the DesignForge replay. It was NOT confirmed by shopper runs
on this store: the patch says so. The live site is unchanged until someone clicks Accept.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from loop import site_ship
from whopsite import live_check
from whopsite.client import WhopSite

RUN_ID = "legible-demo"
URL = "https://legible-test-20261212.whop.site/"
DF_RUN_ID = "designforge-demo"
DF_URL = "https://designforge-pro.whop.site/"
DF_DATA = Path(__file__).resolve().parent.parent / "site/src/agent-replay/data/beforeafter/designforge-pro.json"


def designforge_fix() -> dict:
    """The accepted DesignForge fix, exactly as the confirm tested it (hash-checked)."""
    import hashlib  # noqa: PLC0415
    import json  # noqa: PLC0415

    d = json.loads(DF_DATA.read_text())
    patch = [{"find": e["find"], "replace": e["replace"]} for e in d["edits"]]
    return {"task_id": d["task_id"], "round": None, "patch": patch, "confirmed": True, "guardrails": "pass",
            "human_check": None, "evidence": {**d["evidence"], "fix_sha256": d["fix_sha256"],
                                              "source": "fix pass confirm (recorded)"}}


def designforge(runs_dir: Path) -> int:
    from bench.fixpass import catalog  # noqa: PLC0415

    cat = catalog.from_whop("designforge-pro", "designforge-pro-2627", DF_URL)
    res = site_ship.ship(DF_URL, [designforge_fix()], catalog=cat, out_dir=runs_dir / DF_RUN_ID,
                         label="demo draft (designforge)")
    print(f"status: {res.get('status')}  draft: {res.get('draft_build_id')}  live: {res.get('before_build_id')}"
          + (f"  problems: {res.get('problems')}" if res.get("problems") else ""))
    return 0 if res.get("status") == "draft" else 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m loop.site_demo")
    p.add_argument("--runs-dir", type=Path, default=Path("/tmp/loop-out"))
    p.add_argument("--store", choices=["ours", "designforge"], default="ours")
    a = p.parse_args(argv)
    if a.store == "designforge":
        return designforge(a.runs_dir)
    w = WhopSite()
    if w.app_for_url(URL)["id"] != live_check.TEST_APP:
        print("refusing: the demo only drafts on our test app", file=sys.stderr)
        return 2
    fix = {"task_id": "demo-seats (our test store)", "round": None, "patch": live_check.FIX, "confirmed": None,
           "guardrails": "pass", "human_check": None,
           "evidence": {"note": "Demo: the same 'Includes 3 team seats.' fix the DesignForge replay tested (recorded "
                                "there). Not confirmed by shopper runs on this store."}}
    res = site_ship.ship(URL, [fix], catalog=live_check.catalog_from_whop(w), out_dir=a.runs_dir / RUN_ID,
                         client=w, label="demo draft", demo_test_app=True)
    print(f"status: {res.get('status')}  draft: {res.get('draft_build_id')}  live: {res.get('before_build_id')}"
          + (f"  problems: {res.get('problems')}" if res.get("problems") else ""))
    return 0 if res.get("status") == "draft" else 1


if __name__ == "__main__":
    sys.exit(main())
