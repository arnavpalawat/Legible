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
                   help="ship accepted fixes through the fix pass (our own Whop store only)")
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
    return a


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
    a = parse_args(argv)
    if a.rollback:
        return rollback(a.out, a.rollback)
    budget = B.Budget(usd_limit=a.budget_usd,
                      sec_limit=a.budget_minutes * 60 if a.budget_minutes is not None else None,
                      agent_run_limit=a.max_agent_runs)
    cfg = Config(url=a.url, out_dir=a.out, max_rounds=a.max_rounds, screen_runs=a.screen_runs, ship=a.ship,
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
