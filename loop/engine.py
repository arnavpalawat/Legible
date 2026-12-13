"""The loop's only door to agent evaluation: the fix pass (bench/fixpass/, krish-agent).

The loop never runs shoppers itself. ``FixPassEngine`` forwards to ``bench.fixpass.api`` with the same five
signatures, imported lazily so the loop (and its tests) work before that branch is merged; calling a step
without it raises ``EngineUnavailable`` with what to do.

    generate_tasks(store_url) -> [task]
    screen(store_url, tasks, runs) -> {"tasks": [per-task summary incl. failure_rate, kept], "rows": [...]}
    write_fix(task, screen_rows) -> {"patch", "control", "checks", "accepted", "failure_class", ...}
    confirm(task, fix, screen_rows, other_tasks) -> {"accepted", "before", "after", "control", "p", "p_control",
                                                     "regression", "second_model", "parity", "results_file"}
    ship(task, fix) -> {"whop_changes", "experiment_id", "live_rerun", ...}

Read-only helpers:
- ``catalog(store_url)``: the store's Whop catalog (``api.store_for_url``);
- ``page_files(store_url)``: the page as served, index.html plus its JS/CSS bundles (bench.static_site);
- ``evidence_dir(task)`` / ``prior_confirm(task)``: where the fix pass keeps a task's confirm runs, and whether a
  confirm (results file or run directory) already exists, which would make a new confirm a second test;
- ``confirm_evidence(task)``: the fix file and raw run rows the confirm actually produced.
"""

from __future__ import annotations

from typing import Protocol


class EngineUnavailable(RuntimeError):
    pass


class Engine(Protocol):
    def generate_tasks(self, store_url: str) -> list[dict]: ...
    def screen(self, store_url: str, tasks: list[dict], runs: int, total: int | None = None) -> dict: ...
    def write_fix(self, task: dict, screen_rows: list[dict] | None) -> dict: ...
    def confirm(self, task: dict, fix: dict, screen_rows: list[dict] | None,
                other_tasks: list[dict] | None) -> dict: ...
    def ship(self, task: dict, fix: dict) -> dict: ...
    def catalog(self, store_url: str) -> dict: ...
    def page_files(self, store_url: str) -> dict[str, bytes]: ...
    def evidence_dir(self, task: dict) -> str: ...
    def prior_confirm(self, task: dict) -> str | None: ...
    def confirm_evidence(self, task: dict) -> dict: ...


_MISSING = ("bench.fixpass is not importable on this branch. The fix pass lives on "
            "origin/fixpass/diagnose-fix-confirm until it is merged: merge it (or check it out) to run the loop "
            "for real, or use --dry-run to exercise the loop with fakes.")


def _api():
    try:
        from bench.fixpass import api  # noqa: PLC0415
    except ImportError as e:
        raise EngineUnavailable(_MISSING) from e
    return api


class FixPassEngine:
    """Real engine. Shopper runs are ``claude -p`` inside Modal containers (bench.modal_shopper) with browsers on
    Modal (the fix pass's runner); nothing heavy runs in this process."""

    def generate_tasks(self, store_url: str) -> list[dict]:
        return _api().generate_tasks(store_url)

    def screen(self, store_url: str, tasks: list[dict], runs: int, total: int | None = None) -> dict:
        return _api().screen(store_url, tasks, runs=runs, total=total)

    def write_fix(self, task: dict, screen_rows: list[dict] | None) -> dict:
        return _api().write_fix(task, screen_rows)

    def confirm(self, task: dict, fix: dict, screen_rows: list[dict] | None,
                other_tasks: list[dict] | None) -> dict:
        return _api().confirm(task, fix, screen_rows, other_tasks)

    def ship(self, task: dict, fix: dict) -> dict:
        return _api().ship(task, fix)

    def catalog(self, store_url: str) -> dict:
        return _api().store_for_url(store_url)

    def page_files(self, store_url: str) -> dict[str, bytes]:
        """The page as served: index.html plus, for *.whop.site pages, every same-origin JS/CSS asset (the text
        a visitor sees is rendered from those bundles, and the fix pass's edits apply to them too)."""
        from urllib.parse import urlsplit  # noqa: PLC0415

        from bench import static_site  # noqa: PLC0415

        from loop import seeded  # noqa: PLC0415

        if urlsplit(store_url).netloc.lower().endswith(".whop.site") or seeded.is_seeded(store_url):
            return static_site.mirror(store_url)  # a seeded URL gives the seeded copy (loop/seeded)
        return {"index.html": static_site._get(store_url)}

    def evidence_dir(self, task: dict) -> str:
        _api()
        from bench.fixpass import confirm as CF  # noqa: PLC0415

        return str(CF.OUT / "confirm" / CF.slug(task["task_id"]))

    def prior_confirm(self, task: dict) -> str | None:
        """An earlier confirm for this task: its results file or its run directory. The fix pass reuses both
        (it skips the pre-registration when the file exists, and resumes rows already in the directory), so
        the loop must not start a second confirm on top of either."""
        _api()
        from pathlib import Path  # noqa: PLC0415

        from bench.fixpass import confirm as CF  # noqa: PLC0415

        for p in (CF.results_path(task["task_id"]), Path(self.evidence_dir(task))):
            if p.exists():
                return str(p)
        return None

    def confirm_evidence(self, task: dict) -> dict:
        """What the confirm actually ran, read from the fix pass's files: the fix file and the raw run rows
        (graded by the fix pass's own grader, as its analyze step does). The loop computes every count from
        these, never from the confirm's summary."""
        _api()
        from pathlib import Path  # noqa: PLC0415

        from bench.fixpass import confirm as CF, runner, screen  # noqa: PLC0415

        out = Path(self.evidence_dir(task))
        fx = CF.load_fix(task["task_id"])
        rows = {k: screen.regrade(runner.load_rows(out / k / "runs.jsonl"), CF.all_tasks())
                for k in ("main", "regression", "model2")}
        slim = {k: [{"arm": r.get("arm"), "base_task": r.get("base_task"), "model": r.get("model"),
                     "repeat": r.get("repeat"), "success": r.get("success")} for r in v] for k, v in rows.items()}
        return {"fix_file": {"fix": fx["fix"], "control": fx["control"]}, "rows": slim}
