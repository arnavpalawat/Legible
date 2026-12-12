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

Read-only helpers: ``catalog(store_url)`` (the store's Whop catalog, via ``api.store_for_url``),
``page_html(store_url)`` (the live page as served, via bench.static_site) and ``prior_confirm(task)`` (an
existing pre-registration for the task, which would make a new confirm a second test).
"""

from __future__ import annotations

from typing import Protocol


class EngineUnavailable(RuntimeError):
    pass


class Engine(Protocol):
    def generate_tasks(self, store_url: str) -> list[dict]: ...
    def screen(self, store_url: str, tasks: list[dict], runs: int) -> dict: ...
    def write_fix(self, task: dict, screen_rows: list[dict] | None) -> dict: ...
    def confirm(self, task: dict, fix: dict, screen_rows: list[dict] | None,
                other_tasks: list[dict] | None) -> dict: ...
    def ship(self, task: dict, fix: dict) -> dict: ...
    def catalog(self, store_url: str) -> dict: ...
    def page_html(self, store_url: str) -> str: ...
    def prior_confirm(self, task: dict) -> str | None: ...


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
    """Real engine. Shopper runs are ``claude -p`` on the local login with browsers on Modal (the fix pass's
    runner); nothing heavy runs in this process."""

    def generate_tasks(self, store_url: str) -> list[dict]:
        return _api().generate_tasks(store_url)

    def screen(self, store_url: str, tasks: list[dict], runs: int) -> dict:
        return _api().screen(store_url, tasks, runs=runs)

    def write_fix(self, task: dict, screen_rows: list[dict] | None) -> dict:
        return _api().write_fix(task, screen_rows)

    def confirm(self, task: dict, fix: dict, screen_rows: list[dict] | None,
                other_tasks: list[dict] | None) -> dict:
        return _api().confirm(task, fix, screen_rows, other_tasks)

    def ship(self, task: dict, fix: dict) -> dict:
        return _api().ship(task, fix)

    def catalog(self, store_url: str) -> dict:
        return _api().store_for_url(store_url)

    def page_html(self, store_url: str) -> str:
        from bench import static_site  # noqa: PLC0415

        return static_site._get(store_url).decode("utf-8", "replace")

    def prior_confirm(self, task: dict) -> str | None:
        """The task's pre-registration/results file if a confirm already exists for it (run outside this loop
        or by an earlier loop run). The fix pass reuses an existing file instead of pre-registering again, so
        the loop must not start a second confirm on top of it."""
        _api()
        from bench.fixpass import confirm as CF  # noqa: PLC0415

        p = CF.results_path(task["task_id"])
        return str(p) if p.exists() else None
