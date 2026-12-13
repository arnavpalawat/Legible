"""Live check on OUR OWN Whop company only (Momentum Labs): reproduces docs/whop-site-edits.md Part 1 b-d.
Not run by pytest. Writes only to apps named legible-test-* owned by WHOP_COMPANY_ID (the client refuses
anything else).

    python -m whopsite.live_check                       # reuse the kept test site (TEST_APP), steps c-d
    python -m whopsite.live_check --create legible-test-20261213 \\
        --base-archive dist/whop-build.zip --base-source source.zip   # steps b-d on a new site
    python -m whopsite.live_check --delete app_xxx      # delete a legible-test-* app
    python -m whopsite.live_check --agent-ready         # also: agents.md, llms.txt, ai-catalog, footer link
    python -m whopsite.live_check --agent-ready --skip-fix --keep   # leave the agent-ready build live

Build the base archive from whopsite/testsite/ (a TanStack Start site: Whop rejects website builds without a
TanStack router): ``npm install && npx vite build`` there writes dist/whop-build.zip (the @whop/cli/vite
plugin). Zip src/ + configs for --base-source.

Steps: (b) create the app, upload the base build, promote, wait until the edge serves it; (c) download the
production build and its source archive, report where the visible text lives; (d) dry run, then ship the
seat-count fix with promote=True (verified live), then roll back and verify. Prints timings.
"""

from __future__ import annotations

import argparse
import io
import json
import sys
import time
import zipfile

from whopsite import agent_ready, edit
from whopsite.client import WhopSite

TEST_APP = "app_ZRFOx5Bu8ZsCNR"  # legible-test-20261212.whop.site, kept for the demo
PLAN_ID = "plan_zgIoAZRZu6LCl"   # Studio, on our "Legible for Teams" test product
FIND = "30 store scans a month, with ranked fixes for every scan."
FIX = [{"find": FIND, "replace": FIND + " Includes 3 team seats.", "count": 2}]
LINK_LABEL = "Plans and checkout links for this store"  # passes check_patch on this store (see the doc)


def catalog_from_whop(w: WhopSite) -> dict:
    """The facts the fix may use, read live from the plan on Whop (not from this script)."""
    p = w.get(f"/plans/{PLAN_ID}")
    prod = w.get(f"/products/{(p.get('product') or {}).get('id')}")
    return {"products": [{"id": prod.get("id"), "title": prod.get("title"), "headline": prod.get("headline"),
                          "description": prod.get("description")}],
            "plans": [{"plan_id": p["id"], "product_id": prod.get("id"), "plan_title": p.get("title"),
                       "description": p.get("description"),
                       "price": p.get("renewal_price") or p.get("initial_price") or 0}]}


def step(name: str, t0: float) -> None:
    print(f"[{time.time() - t0:6.1f}s] {name}", flush=True)


def create_site(w: WhopSite, name: str, archive_path: str, source_path: str | None, t0: float) -> str:
    app = w.create_test_app(name)
    step(f"b: created {app['id']} at {app.get('base_url')}", t0)
    archive = open(archive_path, "rb").read()
    source = open(source_path, "rb").read() if source_path else None
    b = w.create_build(app["id"], archive, source=source, slug=name)
    step(f"b: uploaded draft build {b['id']} (status {b['status']})", t0)
    code, _ = w.promote(app["id"], b["id"])
    w.wait_production(app["id"], b["id"])
    served = edit.wait_served(w, w.allowed_app(app["id"]), b["id"])
    step(f"b: promote HTTP {code}; edge serving it: {served}", t0)
    return app["id"]


def inspect(w: WhopSite, app_id: str, t0: float) -> None:
    prod = w.production_build(app_id)
    _, _, archive = w.fetch(prod["file_url"])
    manifest, files = edit.read_archive(archive)
    where = [n for n, d in files.items() if FIND.encode() in d]
    step(f"c: production build {prod['id']}: {len(files)} files, index.html in build: "
         f"{'client/index.html' in files}; visible text found in: {where}", t0)
    if prod.get("source_url"):
        _, _, src = w.fetch(prod["source_url"])
        names = zipfile.ZipFile(io.BytesIO(src)).namelist()
        step(f"c: source archive downloadable: {len(names)} entries, e.g. {names[:4]}", t0)
    else:
        step("c: this build was uploaded without a source archive (source_url null)", t0)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m whopsite.live_check")
    ap.add_argument("--app", default=TEST_APP)
    ap.add_argument("--create", metavar="NAME")
    ap.add_argument("--base-archive")
    ap.add_argument("--base-source")
    ap.add_argument("--delete", metavar="APP_ID")
    ap.add_argument("--log", default=str(edit.LOG_PATH))
    ap.add_argument("--agent-ready", action="store_true", help="also ship + verify + roll back agent-ready files")
    ap.add_argument("--link-label", default=LINK_LABEL)
    ap.add_argument("--skip-fix", action="store_true", help="skip the text-fix steps")
    ap.add_argument("--keep", action="store_true", help="leave the agent-ready build live")
    a = ap.parse_args(argv)
    w = WhopSite()
    t0 = time.time()
    if a.delete:
        print(json.dumps(w.delete_test_app(a.delete)))
        return 0
    app_id = a.app
    if a.create:
        if not a.base_archive:
            ap.error("--create needs --base-archive")
        app_id = create_site(w, a.create, a.base_archive, a.base_source, t0)
    app = w.allowed_app(app_id)
    if not str(app.get("name", "")).startswith("legible-test-"):
        sys.exit(f"refusing: live_check only runs on legible-test-* apps, not {app.get('name')!r}")
    inspect(w, app_id, t0)

    cat = catalog_from_whop(w)
    ok = True
    if not a.skip_fix:
        ok = text_fix(w, app_id, app, cat, a.log, t0)
    if ok and a.agent_ready:
        ok = agent_ready_check(w, app_id, app, cat, a, t0)
    return 0 if ok else 1


def text_fix(w: WhopSite, app_id: str, app: dict, cat: dict, log: str, t0: float) -> bool:
    plan = edit.ship_fix(app_id, FIX, catalog=cat, client=w, log_path=log)
    step(f"d: dry run ok: changed {plan['changed_files']}, renamed {len(plan['renames'])}, "
         f"source_synced={plan['source_synced']}; writes so far {len(w.writes)}", t0)
    live = edit.ship_fix(app_id, FIX, catalog=cat, client=w, log_path=log, dry_run=False, promote=True,
                         label="live_check")
    step(f"d: shipped {live['after_build_id']} over {live['before_build_id']}: status {live['status']}, "
         f"promote HTTP {live.get('promote_http')} in {live.get('promote_seconds')}s, build status "
         f"{live.get('build_status')}, verify {live.get('verify')}", t0)
    if live["status"] != "live":
        return False
    rb = edit.rollback(app_id, client=w, log_path=log, reason="live_check")
    step(f"d: rolled back to {rb['rolled_back']}: HTTP {rb['http']}, {rb['seconds']}s, edge {rb['served']}", t0)
    html, served = edit._live_page(w, app)
    ok = served == live["before_build_id"] and "Includes 3 team seats." not in html
    step(f"d: live page after rollback served by {served}; fix gone: {ok}", t0)
    return ok


def agent_ready_check(w: WhopSite, app_id: str, app: dict, cat: dict, a, t0: float) -> bool:
    live = agent_ready.make_agent_ready(app_id, catalog=cat, link_label=a.link_label, client=w, log_path=a.log,
                                        dry_run=False, promote=True, label="live_check agent-ready")
    step(f"e: agent-ready {live['after_build_id']} over {live['before_build_id']}: status {live['status']}, "
         f"added {live['added']}, verify {live.get('verify')}", t0)
    if live["status"] != "live":
        return False
    base = app["base_url"].rstrip("/")
    for path in ("/agents.md", "/llms.txt", "/.well-known/ai-catalog.json"):
        st, h, raw = w.fetch(base + path)
        step(f"e: GET {path} -> {st} {({k.lower(): v for k, v in h.items()}).get('content-type')} "
             f"{raw[:60]!r}", t0)
    html, served = edit._live_page(w, app)
    foot = html[html.find("<footer"):html.find("</footer>") + 9] if "<footer" in html else None
    step(f"e: home page served by {served}; footer: {foot}", t0)
    if a.keep:
        step("e: --keep: leaving the agent-ready build live", t0)
        return True
    rb = edit.rollback(app_id, client=w, log_path=a.log, reason="live_check agent-ready")
    html, served = edit._live_page(w, app)
    st, _, _ = w.fetch(base + "/agents.md")
    gone = served == live["before_build_id"] and "<footer" not in html
    step(f"e: rolled back to {rb['rolled_back']} ({rb['seconds']}s); footer gone: {gone}; /agents.md now {st}", t0)
    return gone


if __name__ == "__main__":
    raise SystemExit(main())
