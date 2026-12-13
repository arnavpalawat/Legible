"""Ship the loop's accepted fixes into a whop.site website's code, and the store owner's actions on it.

    ship(url, fixes, catalog, out_dir)          # DRAFT build (the live site is unchanged) + the owner's patch
    ship(..., promote=True)                     # --ship-promote: also promote, live check, auto-rollback
    accept(out_dir)                             # the owner's "Accept changes": promote THAT draft build
    undo(out_dir)                               # roll back what accept put live
    history(target) / revert(target, build_id)  # version history; restore an earlier build of the same app

``target`` is a run's out dir (its site_patch.json names the app), an app id (``app_...``) or a site URL.

Owner-only: every write goes through ``whopsite`` (``WhopSite``), which refuses any app whose owner is not the
company that owns the WHOP_API_KEY running the command (read from Whop). A store owner running with their own
key can draft, accept and revert on their own sites; nobody can write to a store their key does not own.

All accepted fixes of a run ship as ONE build (the combined patch), through ``whopsite.edit.ship_fix``: the
loop guardrails again, plus the code checks (text inside JS string literals only, exactly one visible
occurrence, one copy per client/server side), checkout links / plan ids / prices unchanged.

The owner's patch is written to ``OUT/site_patch.json`` (machine-readable: the edits, each fix's evidence, the
draft and before build ids, how to accept, undo and revert) and ``OUT/site_patch.diff`` (a unified diff of
every changed served file, before/after).
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

PATCH_JSON = "site_patch.json"
PATCH_DIFF = "site_patch.diff"
SCHEMA = "whopsite_patch/1"


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def applies(url: str) -> bool:
    """A live *.whop.site page (not a seeded copy): its fixes ship into the site's code."""
    from loop import seeded  # noqa: PLC0415

    host = (urlsplit(url or "").hostname or "").lower()
    return host.endswith(".whop.site") and not seeded.is_seeded(url)


def _client(client=None):
    if client is not None:
        return client
    from whopsite.client import WhopSite  # noqa: PLC0415

    return WhopSite()


def _log(log_path):
    from whopsite import edit  # noqa: PLC0415

    return Path(log_path) if log_path else edit.LOG_PATH


def fixes_from_history(history) -> list[dict]:
    """Each accepted fix of a loop History with its evidence (the confirm's counts), for the owner's patch."""
    out = []
    for acc in history.accepted:
        tid = acc["task_id"]
        att = next((a for a in reversed(history.attempts)
                    if a["task_id"] == tid and str(a.get("outcome", "")).startswith("accepted")), None) or {}
        dec = att.get("decision") or {}
        scr = (history.tasks.get(tid) or {}).get("screen") or {}
        out.append({"task_id": tid, "round": acc.get("round"), "patch": acc["patch"],
                    "confirmed": acc.get("confirmed", True), "guardrails": acc.get("guardrails", "pass"),
                    "human_check": acc.get("human_check"),
                    "evidence": {"counts": dec.get("counts"), "checks": dec.get("checks"),
                                 "required_n": dec.get("required_n"),
                                 "screen": {k: scr.get(k) for k in ("runs", "failures", "failure_rate")},
                                 "prereg_sha256": (att.get("prereg") or {}).get("sha256")}})
    return out


def result_event(rec: dict, out_dir: Path) -> dict:
    """The ship.result payload for a whop.site ship record ({"result": patch} or {"error": ...})."""
    res = rec.get("result") or {}
    path = Path(out_dir) / PATCH_JSON
    return {"target": "whopsite", "task_ids": rec.get("task_ids"), "status": res.get("status") or "error",
            "build_id": res.get("draft_build_id"), "before_build_id": res.get("before_build_id"),
            "app_id": res.get("app_id"), "base_url": res.get("base_url"), "promoted": bool(res.get("promoted")),
            "patch_path": str(path) if path.is_file() else None, "problems": res.get("problems"),
            "error": rec.get("error")}


def refusals(fixes: list[dict]) -> list[str]:
    """Why these fixes may not ship (the hard rules, checked again here whatever the caller did)."""
    probs = []
    if not fixes:
        probs.append("no accepted fixes")
    for f in fixes:
        if f.get("confirmed") is not True:
            probs.append(f"{f.get('task_id')}: not confirmed by shopper runs")
        if f.get("guardrails") != "pass":
            probs.append(f"{f.get('task_id')}: failed the loop guardrails ({f.get('guardrails')})")
        if not f.get("patch"):
            probs.append(f"{f.get('task_id')}: empty patch")
    return probs


def _how_to(out_dir: Path, app_id: str, build_id: str | None, before: str | None) -> dict:
    o = str(out_dir)
    return {
        "accept": f"python -m loop accept {o}",
        "accept_dashboard": "viz dashboard: Accept changes (loop server POST /runs/<id>/accept, localhost only)",
        "accept_whop": f"or in Whop's dashboard: the app's Builds, promote {build_id}",
        "undo": f"python -m loop undo {o}",
        "history": f"python -m loop history {o}",
        "revert": f"python -m loop revert {o} <build_id>" + (f"   (the build before this patch: {before})"
                                                          if before else ""),
        "note": "Accept promotes exactly this draft build; it never re-patches. Undo and revert promote an earlier "
                f"build of {app_id} and check the live page.",
    }


def write_patch(out_dir: Path, patch: dict, diff: str | None) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / PATCH_JSON
    if diff is not None:
        head = [f"# Legible site patch for {patch.get('store_url')} ({patch.get('app_id')})",
                f"# status: {patch.get('status')}; draft build: {patch.get('draft_build_id')}; "
                f"before: {patch.get('before_build_id')}"]
        head += [f"# {k}: {v}" for k, v in (patch.get("how_to") or {}).items()]
        (out_dir / PATCH_DIFF).write_text("\n".join(head) + "\n" + diff)
        patch["diff_file"] = PATCH_DIFF
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(patch, indent=1, ensure_ascii=False) + "\n")
    tmp.replace(path)
    return path


def load_patch(out_dir: Path | str) -> dict:
    path = Path(out_dir) / PATCH_JSON
    if not path.is_file():
        raise FileNotFoundError(f"no {PATCH_JSON} in {out_dir}: run the loop with --ship on a whop.site store first")
    d = json.loads(path.read_text())
    if d.get("schema") != SCHEMA:
        raise ValueError(f"{path} is not a {SCHEMA} file")
    return d


def ship(url: str, fixes: list[dict], *, catalog: dict | None, out_dir: Path | str, promote: bool = False,
         client=None, log_path=None, label: str = "", demo_test_app: bool = False) -> dict:
    """Ship the accepted fixes of one run as one whop.site build. Returns the patch dict (also written to
    OUT/site_patch.json). A refused patch writes the file with status "refused" and no build."""
    from whopsite import edit  # noqa: PLC0415
    from whopsite.client import GuardError, WhopSiteError  # noqa: PLC0415

    out_dir = Path(out_dir)
    probs = refusals(fixes)
    if demo_test_app:  # the demo draft on OUR test app only (loop/site_demo.py): the fix is labelled unconfirmed
        from whopsite import live_check  # noqa: PLC0415

        probs = [p for p in probs if not p.endswith("not confirmed by shopper runs")]
        if _client(client).app_for_url(url)["id"] != live_check.TEST_APP:
            probs.append("the unconfirmed demo draft is only allowed on our test app")
    base = {"schema": SCHEMA, "store_url": url, "created_at": _now(), "promote_requested": promote,
            "fixes": [{k: f.get(k) for k in ("task_id", "round", "patch", "evidence", "human_check")} for f in fixes],
            "edits": [], "draft_build_id": None, "before_build_id": None, "actions": []}
    if probs:
        return {**base, "status": "refused", "problems": probs}  # nothing shipped, nothing written to Whop
    w = _client(client)
    # The fix pass's "count" is relative to its page mirror; ship_fix checks occurrences in the build itself
    # (exactly one visible, one per client/server side), which is the stricter check for code.
    edits = [{"find": e["find"], "replace": e["replace"]} for f in fixes for e in f["patch"]]
    base["edits"] = edits
    try:
        app = w.app_for_url(url)
        res = edit.ship_fix(app["id"], edits, catalog=catalog, dry_run=False, promote=promote, client=w,
                            log_path=_log(log_path), label=label or f"loop {out_dir.name}")
    except edit.PatchRefused as e:
        patch = {**base, "status": "refused", "problems": e.problems}
        write_patch(out_dir, patch, None)
        return patch
    except (GuardError, WhopSiteError) as e:
        patch = {**base, "status": "refused" if isinstance(e, GuardError) else "error", "problems": [str(e)[:400]]}
        write_patch(out_dir, patch, None)
        return patch
    status = res.get("status")
    promoted = status == "live"
    patch = {**base, "status": status, "app_id": app["id"], "company_id": res.get("company_id"),
             "base_url": app.get("base_url"), "draft_build_id": res.get("after_build_id"),
             "before_build_id": res.get("before_build_id"), "promoted": promoted,
             "changed_files": res.get("changed_files"), "renames": res.get("renames"),
             "source_synced": res.get("source_synced"), "warnings": res.get("warnings"),
             "verify": res.get("verify"), "how_to": _how_to(out_dir, app["id"], res.get("after_build_id"),
                                                            res.get("before_build_id"))}
    if promoted:
        patch["actions"].append({"action": "ship_promote", "at": _now(), "status": status,
                                 "build_id": res.get("after_build_id")})
    write_patch(out_dir, patch, res.get("diff") or "")
    return patch


# --- the owner's actions -------------------------------------------------------------------------------

def _record(out_dir: Path, patch: dict, action: dict) -> None:
    from loop import events as EV  # noqa: PLC0415

    patch.setdefault("actions", []).append(action)
    write_patch(out_dir, patch, None)
    EV.EventLog(out_dir).emit(f"site.{action['action']}", action)


def accept(out_dir: Path | str, *, client=None, log_path=None, verify_timeout: float = 180.0) -> dict:
    """Promote the run's draft build (exactly the build id in site_patch.json), live check, auto-rollback."""
    from whopsite import edit  # noqa: PLC0415

    out_dir = Path(out_dir)
    patch = load_patch(out_dir)
    if not patch.get("draft_build_id") or not patch.get("app_id"):
        raise ValueError(f"{out_dir}/{PATCH_JSON} has no draft build (status {patch.get('status')!r})")
    res = edit.accept_draft(patch["app_id"], patch["draft_build_id"], client=_client(client),
                            log_path=_log(log_path), label=f"accept {out_dir.name}", verify_timeout=verify_timeout)
    act = {"action": "accept", "at": _now(), "status": res.get("status"), "build_id": patch["draft_build_id"],
           "before_build_id": res.get("before_build_id"), "verify": res.get("verify"), "base_url": patch.get("base_url")}
    patch["promoted"] = res.get("status") == "live"
    _record(out_dir, patch, act)
    return {**act, "app_id": patch["app_id"]}


def undo(out_dir: Path | str, *, client=None, log_path=None) -> dict:
    """Roll back what accept (or --ship-promote) put live for THIS run. Refuses when the latest live change on
    the app is not this run's build (then use history/revert)."""
    from whopsite import edit  # noqa: PLC0415

    out_dir = Path(out_dir)
    patch = load_patch(out_dir)
    app_id, build_id = patch.get("app_id"), patch.get("draft_build_id")
    if not app_id or not build_id:
        raise ValueError(f"{out_dir}/{PATCH_JSON} has no shipped build")
    lp = _log(log_path)
    act_entry = edit._active(edit._read_log(lp), app_id)
    if not act_entry or act_entry.get("after_build_id") != build_id:
        raise ValueError(f"this run's build {build_id} is not the latest live change on {app_id}; "
                         f"see `python -m loop history {out_dir}` and use revert")
    res = edit.rollback(app_id, client=_client(client), log_path=lp, reason=f"undo {out_dir.name}")
    act = {"action": "undo", "at": _now(), "status": "rolled_back" if res.get("rolled_back") else "nothing",
           "build_id": res.get("rolled_back"), "undid": build_id, "base_url": patch.get("base_url")}
    patch["promoted"] = False
    _record(out_dir, patch, act)
    return {**act, "app_id": app_id}


def resolve_app(target: str, client=None) -> tuple[str, Path | None]:
    """(app id, out dir or None) for an out dir, an app id or a site URL. A URL resolves only among the key
    company's own sites."""
    p = Path(target)
    if p.is_dir():
        patch = load_patch(p)
        if not patch.get("app_id"):
            raise ValueError(f"{p}/{PATCH_JSON} names no app (status {patch.get('status')!r})")
        return patch["app_id"], p
    if target.startswith("app_"):
        return target, None
    if "." in target:
        return _client(client).app_for_url(target)["id"], None
    raise ValueError(f"{target!r} is not an out dir, an app id or a site URL")


def history(target: str, *, client=None, log_path=None) -> dict:
    from whopsite import edit  # noqa: PLC0415

    w = _client(client)
    app_id, out_dir = resolve_app(target, w)
    h = edit.history(app_id, client=w, log_path=_log(log_path))
    if out_dir is not None:
        patch = load_patch(out_dir)
        for row in h["builds"]:
            row["this_run"] = row["build_id"] == patch.get("draft_build_id")
            row["before_this_run"] = row["build_id"] == patch.get("before_build_id")
    return h


def revert(target: str, build_id: str, *, client=None, log_path=None, verify_timeout: float = 180.0) -> dict:
    from whopsite import edit  # noqa: PLC0415

    w = _client(client)
    app_id, out_dir = resolve_app(target, w)
    res = edit.revert_to(app_id, build_id, client=w, log_path=_log(log_path), verify_timeout=verify_timeout,
                         reason=f"revert from {out_dir.name if out_dir else 'cli'}")
    act = {"action": "revert", "at": _now(), "status": res.get("status"), "build_id": build_id,
           "before_build_id": res.get("before_build_id"), "verify": res.get("verify")}
    if out_dir is not None:
        patch = load_patch(out_dir)
        patch["promoted"] = build_id == patch.get("draft_build_id")
        act["base_url"] = patch.get("base_url")
        _record(out_dir, patch, act)
    return {**act, "app_id": app_id}
