"""CLI for the loop.

    python -m loop --url https://designforge-pro.whop.site/ --max-rounds 3 --budget-usd 20 --out loop_out/df
    python -m loop --url https://demo-studio.whop.site/ --dry-run --out /tmp/loop-dry
    python -m loop --url ... --out loop_out/df --rollback <task_id>     # drop an accepted fix from the trajectory
    python -m loop --url https://designforge-pro.whop.site/ --human-scanner modal --out loop_out/df  # real human check

--budget-usd caps the Modal estimate (browser containers + H100 scans). Agent runs, the fix writer and the
critic are claude -p usage, capped by --max-agent-runs. --dry-run swaps in fakes for the fix pass, the critic
and the human scanner: no network, no shoppers, no GPU, no claude -p.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from loop import budget as B
from loop import events as EV
from loop.qwen_critic import MODEL as DEFAULT_MODEL, QwenCritic
from loop.engine import EngineUnavailable, FixPassEngine
from loop.history import History, load_checkpoint, save_checkpoint
from loop.human_guard import NullScanner
from loop.orchestrator import Config, Loop


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="python -m loop", description=__doc__.split("\n\n")[0])
    p.add_argument("--url", required=True, help="store page (a *.whop.site page or our own Whop test store)")
    p.add_argument("--out", required=True, type=Path, help="output dir; trajectory.json is written here")
    p.add_argument("--max-rounds", type=int, default=3, help="fix attempts per failing task (default 3)")
    p.add_argument("--budget-usd", type=float, default=20.0, help="Modal dollar cap (estimate; default 20)")
    p.add_argument("--budget-minutes", type=float, default=None, help="wall-clock cap")
    p.add_argument("--max-agent-runs", type=int, default=None, help="cap on shopper runs (claude -p usage)")
    p.add_argument("--screen-runs", type=int, default=20, help="screen runs per task (default 20)")
    p.add_argument("--critic-model", default=DEFAULT_MODEL)
    p.add_argument("--ship", action="store_true",
                   help="ship accepted fixes. A *.whop.site store: one DRAFT build of the site's code (the live "
                        "site is unchanged; the owner accepts it with `python -m loop accept OUT`), writable only "
                        "with the store owner's own WHOP_API_KEY. Other stores: the fix pass (our Whop store only)")
    p.add_argument("--ship-promote", action="store_true",
                   help="with --ship on a *.whop.site store: also promote the build, check the live page, and roll "
                        "back automatically if the check fails")
    p.add_argument("--allow-unchecked-human", action="store_true",
                   help="let fixes reach the confirm when no real-model human scan could check them (recorded in "
                        "the trajectory). Default: an unchecked human guardrail blocks the fix")
    p.add_argument("--human-scanner", choices=("null", "modal"), default="null",
                   help="human guardrail scans. null (default): none, so the guardrail is unchecked and blocks "
                        "unless --allow-unchecked-human. modal: real Foveacast + TRIBE (H100) on static copies of the "
                        "page (loop/modal_scanner.py), cached in OUT/human_scans; a failed scan counts as unchecked")
    p.add_argument("--human-scan-timeout", type=float, default=None, metavar="SECONDS",
                   help="per-scan timeout for --human-scanner modal (default 1500)")
    p.add_argument("--resume", action="store_true", help="continue from OUT/trajectory.json")
    p.add_argument("--rollback", metavar="TASK_ID", help="remove TASK_ID's accepted fix from the trajectory and exit")
    p.add_argument("--relaxed-guardrails", action="store_true",
                   help="skip fix pass's own code checks and loop guardrail blocks; let patches through to confirm")
    p.add_argument("--skip-confirm", action="store_true",
                   help="auto-accept patches that pass checks without running shopper confirm tests")
    p.add_argument("--dry-run", action="store_true", help="fakes end to end (no network, shoppers, GPU or claude -p)")
    p.add_argument("--only-tasks", default="", help="comma-separated task ids to fix (pre-registered scope); the "
                   "others still count for regression")
    p.add_argument("--n-rule", choices=("standard", "small-n"), default="standard",
                   help="confirm runs per arm (bench/fixpass/nrule.py); small-n = small-n check for planted effects")
    p.add_argument("--parallel-attempts", action="store_true", help="run a round's fixes and confirms at once")
    a = p.parse_args(argv)
    if a.max_rounds < 1 or a.screen_runs < 1 or a.budget_usd < 0:
        p.error("--max-rounds and --screen-runs must be >= 1, --budget-usd >= 0")
    if a.human_scan_timeout is not None and a.human_scan_timeout <= 0:
        p.error("--human-scan-timeout must be > 0")
    if a.ship and a.relaxed_guardrails:
        p.error("--ship cannot be combined with --relaxed-guardrails: guardrail-failing fixes never ship")
    if a.ship and a.skip_confirm:
        p.error("--ship cannot be combined with --skip-confirm: only shopper-confirmed fixes ship")
    if a.ship_promote and not a.ship:
        p.error("--ship-promote needs --ship")
    return a


OWNER_USAGE = """owner commands (a whop.site store; the WHOP_API_KEY must be the store owner's own):
    python -m loop ship OUT [--promote] [--catalog FILE]   ship a finished run's accepted fixes (draft by default)
    python -m loop accept OUT                              promote the run's draft build (live check, auto-rollback)
    python -m loop undo OUT                                roll back what accept put live
    python -m loop history OUT|APP_ID|URL                  the site's builds: live marker, which fixes each holds
    python -m loop revert OUT|APP_ID|URL BUILD_ID          restore an earlier build of the same app"""


def trajectory_refusals(t: dict) -> list[str]:
    """The hard rules for shipping a finished run, from its trajectory (same as the loop's own ship step)."""
    cfg, acc = t.get("config") or {}, (t.get("history") or {}).get("accepted") or []
    probs = []
    if cfg.get("skip_confirm"):
        probs.append("the run used --skip-confirm: only shopper-confirmed fixes ship")
    if cfg.get("relaxed_guardrails") or any(a.get("guardrails") == "overridden" for a in acc):
        probs.append("a fix that failed the loop guardrails never ships")
    if cfg.get("dry_run"):
        probs.append("a --dry-run trajectory is simulated: nothing from it ships")
    if not acc:
        probs.append("the run has no accepted fixes")
    return probs


def owner_main(argv: list[str]) -> int:
    import json  # noqa: PLC0415

    from loop import site_ship  # noqa: PLC0415

    p = argparse.ArgumentParser(prog="python -m loop", description=OWNER_USAGE,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", choices=("ship", "accept", "undo", "history", "revert"))
    p.add_argument("target", help="the run's out dir (or, for history/revert, an app id or site URL)")
    p.add_argument("build_id", nargs="?", help="revert: the build to restore")
    p.add_argument("--promote", action="store_true", help="ship: also promote (live check, auto-rollback)")
    p.add_argument("--catalog", type=Path, help="ship: the store's catalog JSON (default: the fix pass's)")
    p.add_argument("--json", action="store_true", help="print the full result as JSON")
    a = p.parse_args(argv)
    try:
        if a.command == "ship":
            out = Path(a.target)
            t = load_checkpoint(out / "trajectory.json")
            if not t:
                print(f"no trajectory at {out / 'trajectory.json'}", file=sys.stderr)
                return 2
            if not site_ship.applies(t.get("url", "")):
                print(f"{t.get('url')} is not a live *.whop.site store", file=sys.stderr)
                return 2
            probs = trajectory_refusals(t)
            if probs:
                print("ship refused: " + "; ".join(probs), file=sys.stderr)
                return 2
            if a.catalog:
                catalog = json.loads(a.catalog.read_text())
            else:
                catalog = FixPassEngine().catalog(t["url"])
            h = History.from_dict(t["history"])
            tids = [x["task_id"] for x in h.accepted]
            ev = EV.EventLog(out)
            ev.emit("ship.start", {"target": "whopsite", "patch": h.combined_patch(), "task_ids": tids,
                                   "promote": a.promote, "simulated": False})
            res = site_ship.ship(t["url"], site_ship.fixes_from_history(h), catalog=catalog, out_dir=out,
                                 promote=a.promote)
            ev.emit("ship.result", {**site_ship.result_event({"task_ids": tids, "result": res}, out),
                                    "simulated": False})
            t = {k: v for k, v in t.items() if k not in ("schema", "updated")}
            t["shipped"] = (t.get("shipped") or []) + [{"kind": "whopsite", "task_ids": tids, "result": res}]
            save_checkpoint(out / "trajectory.json", t)
        elif a.command == "accept":
            res = site_ship.accept(a.target)
        elif a.command == "undo":
            res = site_ship.undo(a.target)
        elif a.command == "history":
            res = site_ship.history(a.target)
        else:
            if not a.build_id:
                p.error("revert needs BUILD_ID")
            res = site_ship.revert(a.target, a.build_id)
    except (FileNotFoundError, ValueError, EngineUnavailable) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except Exception as e:  # noqa: BLE001 - GuardError / PatchRefused / WhopSiteError: say why, exit non-zero
        print(f"refused: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    if a.json:
        print(json.dumps(res, indent=1, default=str))
    else:
        print(owner_summary(a.command, res))
    ok = res.get("status") in ("draft", "live", "rolled_back", "already_live", None) or a.command == "history"
    return 0 if ok else 1


def owner_summary(cmd: str, r: dict) -> str:
    if cmd == "history":
        lines = [f"{r['app_id']}  {r.get('base_url')}  live: {r.get('live_build_id')}"]
        for b in r["builds"]:
            mark = "LIVE " if b["is_live"] else "     "
            run = " [this run]" if b.get("this_run") else (" [before this run]" if b.get("before_this_run") else "")
            lines.append(f"  {mark}{b['build_id']}  {b.get('created_at', '')[:19]}  {b.get('status'):9}  "
                         f"{b['summary'][:90]}{run}" + ("" if b["can_revert"] or b["is_live"] else "  (cannot revert)"))
        return "\n".join(lines)
    if cmd == "ship":
        lines = [f"status: {r.get('status')}" + (f" ({'; '.join(r.get('problems') or [])})" if r.get("problems") else "")]
        if r.get("draft_build_id"):
            lines.append(f"build: {r['draft_build_id']} on {r.get('app_id')} ({r.get('base_url')}); "
                         f"live before: {r.get('before_build_id')}; promoted: {r.get('promoted')}")
            lines += [f"  {k}: {v}" for k, v in (r.get("how_to") or {}).items()]
        return "\n".join(lines)
    return (f"{cmd}: {r.get('status')}  build {r.get('build_id')}" +
            (f" (was {r.get('before_build_id')})" if r.get("before_build_id") else "") +
            (f"  verify: {r.get('verify')}" if r.get("verify") else "") +
            (f"  {r.get('base_url')}" if r.get("base_url") else ""))


def rollback(out: Path, task_id: str) -> int:
    path = out / "trajectory.json"
    d = load_checkpoint(path)
    if not d:
        print(f"no trajectory at {path}", file=sys.stderr)
        return 2
    h = History.from_dict(d["history"])
    if h.rollback(task_id, "manual rollback (--rollback)") is None:
        print(f"{task_id} has no accepted fix", file=sys.stderr)
        return 2
    d = {k: v for k, v in d.items() if k not in ("schema", "updated")}
    d["history"], d["combined_patch"] = h.to_dict(), h.combined_patch()
    save_checkpoint(path, d)
    print(f"rolled back {task_id}; {len(h.accepted)} accepted fix(es) remain in {path}")
    return 0


def summary(t: dict) -> str:
    h = t["history"]
    lines = [f"stop: {t['stop_reason']}" + (f" ({t['stop_detail']})" if t.get("stop_detail") else "")]
    for tid, v in h["tasks"].items():
        rate = (v.get("screen") or {}).get("failure_rate")
        rate_s = f"{rate:.0%}" if isinstance(rate, (int, float)) else "?"
        lines.append(f"  {tid}: {v['state']} (screen failure rate {rate_s}, attempts {v['attempts']})")
    for a in h["attempts"]:
        why = "; ".join(a.get("reasons") or [])[:160]
        lines.append(f"    round {a['round']} {a['task_id']}: {a['outcome']}" + (f" - {why}" if why else ""))
    b = t["budget"]
    lines.append(f"usage: {b['used']['agent_runs']} shopper runs, {b['used']['writer_calls']} fix-writer calls, "
                 f"{b['used']['critic_calls']} critic calls, {b['used']['scans']} human scans; "
                 f"Modal estimate ${b['modal_usd_estimate']:.2f} of ${b['limits']['usd']:.2f}")
    lines.append(f"applied fixes: {len(h['accepted'])}; combined patch: {len(t['combined_patch'])} edit(s)")
    for a in h["accepted"]:
        lines.append(f"  {a['task_id']}: human check {'WAIVED' if a.get('human_check') == 'waived' else 'passed'}"
                     + ("" if a.get("confirmed", True) else "; NOT TESTED (confirm skipped)"))
    if t.get("human_check_waived"):
        lines.append(f"HUMAN CHECK WAIVED for {', '.join(t['human_check_waived'])} (--allow-unchecked-human)")
    return "\n".join(lines)


def make_scanner(a: argparse.Namespace):
    if a.human_scanner == "modal":
        from loop.modal_scanner import DEFAULT_TIMEOUT_S, ModalScanner  # noqa: PLC0415

        return ModalScanner(cache_dir=a.out / "human_scans",
                            timeout_s=a.human_scan_timeout if a.human_scan_timeout else DEFAULT_TIMEOUT_S)
    return NullScanner()


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args and args[0] in ("ship", "accept", "undo", "history", "revert"):
        return owner_main(args)
    a = parse_args(argv)
    if a.rollback:
        return rollback(a.out, a.rollback)
    budget = B.Budget(usd_limit=a.budget_usd,
                      sec_limit=a.budget_minutes * 60 if a.budget_minutes is not None else None,
                      agent_run_limit=a.max_agent_runs)
    cfg = Config(url=a.url, out_dir=a.out, max_rounds=a.max_rounds, screen_runs=a.screen_runs, ship=a.ship,
                 ship_promote=a.ship_promote,
                 dry_run=a.dry_run, resume=a.resume, allow_unchecked_human=a.allow_unchecked_human,
                 relaxed_guardrails=a.relaxed_guardrails, skip_confirm=a.skip_confirm,
                 only_tasks=[t for t in (a.only_tasks or "").split(",") if t], n_rule=a.n_rule,
                 parallel_attempts=a.parallel_attempts, extra={"critic_model": a.critic_model})
    if a.dry_run:
        from loop.fakes import FakeCritic, FakeEngine, FakeScanner  # noqa: PLC0415

        loop = Loop(cfg, FakeEngine(a.out), FakeCritic(), FakeScanner(), budget)
    else:
        loop = Loop(cfg, FixPassEngine(), QwenCritic(model=a.critic_model), make_scanner(a), budget)
    try:
        t = loop.run()
    except EngineUnavailable as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(summary(t))
    print(f"trajectory: {loop.path}")
    # Generate patch output files
    try:
        from loop.patch_output import generate  # noqa: PLC0415
        files = generate(loop.path)
        for name, path in files.items():
            print(f"  {name}: {path}")
    except Exception as e:  # noqa: BLE001
        print(f"warning: patch output generation failed: {e}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
