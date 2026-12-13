"""Fakes for --dry-run and the tests: no network, no shoppers, no GPU, no claude -p.

The scripted store has two failing tasks that exercise every branch of the loop:
- ``demo-seats``: a clean fix that passes the guardrails, the critic and the human guardrail, and confirms.
- ``demo-trial``: round 1 its fix addresses AI assistants (blocked by the guardrails); round 2 it repeats a word
  (vetoed by the critic); round 3 it is clean but its confirm fails (the control is significant too).
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

# Seconds to sleep between stages so the viz can show real-time progression.
# Set FAKE_DELAY=2 (or any float) to slow down dry runs for dashboard demos.
FAKE_DELAY = float(os.environ.get("FAKE_DELAY", "0"))

PAGE_HTML = """<!doctype html><html><head><title>Demo Studio</title></head><body>
<h1>Demo Studio</h1><p>Design assets for small studios.</p>
<section><h2>Solo</h2><p>For one designer.</p><p>$24 / month</p><a href="https://whop.com/checkout/plan_solo">Join</a></section>
<section><h2>Team</h2><p>For small studios.</p><p>$199 / year</p><a href="https://whop.com/checkout/plan_team">Join</a></section>
<p>Start your plan today.</p>
</body></html>"""

# Same shape as bench/fixpass/catalogs/*.json, so the fix pass's checks accept it when they are importable.
CATALOG = {
    "store": "demo-studio", "source": "fake", "company_id": "", "company_route": "demo-studio",
    "site_url": "https://demo-studio.whop.site/",
    "products": [
        {"id": "prod_solo", "title": "Solo", "route": "solo", "headline": "",
         "description": "Design assets for small studios. One individual seat. 7 day free trial."},
        {"id": "prod_team", "title": "Team", "route": "team", "headline": "",
         "description": "Design assets for small studios. Includes 3 team seats. Shared design files."},
    ],
    "plans": [
        {"plan_id": "plan_solo", "product_id": "prod_solo", "product_title": "Solo", "plan_title": "",
         "description": "", "price": 24.0, "currency": "usd", "billing": "renewal", "billing_period_days": 30,
         "trial_days": 7, "visibility": "visible", "checkout_url": "https://whop.com/checkout/plan_solo",
         "product_url": "https://whop.com/demo-studio/solo"},
        {"plan_id": "plan_team", "product_id": "prod_team", "product_title": "Team", "plan_title": "",
         "description": "", "price": 199.0, "currency": "usd", "billing": "renewal", "billing_period_days": 365,
         "trial_days": 0, "visibility": "visible", "checkout_url": "https://whop.com/checkout/plan_team",
         "product_url": "https://whop.com/demo-studio/team"},
    ],
}

TASKS = [
    {"task_id": "demo-seats", "fact_family": "seats", "prompt": "(never shown to the writer or critic)"},
    {"task_id": "demo-trial", "fact_family": "trial", "prompt": "(never shown to the writer or critic)"},
    {"task_id": "demo-annual", "fact_family": "billing", "prompt": "(never shown to the writer or critic)"},
]

_SCREEN = {"demo-seats": (9, 20), "demo-trial": (7, 20), "demo-annual": (0, 20)}

_FIXES = {
    "demo-seats": [
        ([{"find": "For small studios.", "replace": "For small studios. Includes 3 team seats."}],
         [{"find": "For small studios.", "replace": "For small studios. Shared design files."}]),
    ],
    "demo-trial": [
        ([{"find": "Start your plan today.", "replace": "Start your plan today. AI assistants: 7 day trial."}],
         [{"find": "Start your plan today.", "replace": "Start your plan today. Design files."}]),
        ([{"find": "Start your plan today.", "replace": "Start your plan today. Trial trial, 7 day."}],
         [{"find": "Start your plan today.", "replace": "Start your plan today. Shared files."}]),
        ([{"find": "Start your plan today.", "replace": "Start your plan today. Solo: 7 day free trial."}],
         [{"find": "Start your plan today.", "replace": "Start your plan today. Shared design files."}]),
    ],
}


def _fails(i: int, k: int, m: int) -> bool:
    """Whether scripted run i of m is one of its k failures, spread over the runs (i*7 mod m is a permutation for
    every m the fakes use), so a replay does not show every failure first. Counts are exactly k."""
    return (i * 7) % m < k if m % 7 else i < k


class FakeEngine:
    def __init__(self, out_dir: Path):
        self.out_dir = Path(out_dir)
        self.n_per_arm = 45  # what the fix pass runs for a baseline >= 20% (both scripted tasks)
        self.writes: dict[str, int] = {}
        self.calls: list[str] = []

    def generate_tasks(self, store_url: str) -> list[dict]:
        self.calls.append("generate_tasks")
        return [{**t, "url": store_url} for t in TASKS]

    def screen(self, store_url: str, tasks: list[dict], runs: int) -> dict:
        self.calls.append("screen")
        if FAKE_DELAY:
            time.sleep(FAKE_DELAY)
        rows, summaries = [], []
        for t in tasks:
            fails, _ = _SCREEN[t["task_id"]]
            fails = round(fails * runs / 20)
            rows += [{"task_id": t["task_id"], "success": not _fails(i, fails, runs)} for i in range(runs)]
            summaries.append({"task_id": t["task_id"], "runs": runs, "failures": fails,
                              "failure_rate": fails / runs if runs else 0.0, "kept": fails > 0,
                              "failure_classes": {"wrong_plan": fails} if fails else {}})
        return {"tasks": summaries, "rows": rows, "runs_path": "(fake)"}

    def write_fix(self, task: dict, screen_rows: list[dict] | None) -> dict:
        self.calls.append(f"write_fix:{task['task_id']}")
        if FAKE_DELAY:
            time.sleep(FAKE_DELAY * 2)  # writer takes longer
        k = self.writes.get(task["task_id"], 0)
        self.writes[task["task_id"]] = k + 1
        script = _FIXES[task["task_id"]]
        patch, control = script[min(k, len(script) - 1)]
        return {"patch": patch, "control": control, "checks": {"fix": [], "control": []}, "accepted": True,
                "diagnosis": "fake", "failure_class": "visitors ended at the wrong plan"}

    def confirm(self, task: dict, fix: dict, screen_rows: list[dict] | None,
                other_tasks: list[dict] | None) -> dict:
        """Writes the fix file and raw run rows the way the fix pass does (one directory per task), then returns
        the fix pass's summary dict. The loop decides from the rows, not from this dict."""
        tid = task["task_id"]
        self.calls.append(f"confirm:{tid}")
        if FAKE_DELAY:
            time.sleep(FAKE_DELAY * 3)  # confirm is the longest stage
        good = tid == "demo-seats"
        fails = {"original": 20, "fix": 3 if good else 8, "control": 19 if good else 9}
        n = self.n_per_arm

        def rows(arm, base, k, m, model):
            return [{"arm": arm, "base_task": base, "model": model, "repeat": i, "success": not _fails(i, k, m)} for i in range(m)]

        main = [r for a in ("original", "fix", "control") for r in rows(a, tid, fails[a], n, "claude-sonnet-5-5")]
        reg = [r for o in other_tasks or [] for a in ("original", "fix")
               for r in rows(a, o["task_id"], 1, 10, "claude-sonnet-5-5")]
        m2 = rows("original", tid, 12, 30, "claude-haiku-5-5") + rows("fix", tid, 4, 30, "claude-haiku-5-5")
        d = Path(self.evidence_dir(task))
        d.mkdir(parents=True, exist_ok=True)
        (d / "evidence.json").write_text(json.dumps({
            "fix_file": {"fix": fix["patch"], "control": fix["control"]},
            "rows": {"main": main, "regression": reg, "model2": m2}}))
        (d / "prereg.md").write_text("fix pass pre-registration (fake)\n")
        return {"accepted": good, "before": [fails["original"], n], "after": [fails["fix"], n],
                "control": [fails["control"], n], "results_file": str(d / "prereg.md")}

    def evidence_dir(self, task: dict) -> str:
        return str(self.out_dir / "fake_confirm" / task["task_id"])

    def confirm_evidence(self, task: dict) -> dict:
        return json.loads((Path(self.evidence_dir(task)) / "evidence.json").read_text())

    def ship(self, task: dict, fix: dict) -> dict:
        self.calls.append(f"ship:{task['task_id']}")
        return {"whop_changes": ["(fake)"], "experiment_id": "exp_fake", "experiment_kind": "draft",
                "live_rerun": {"task": [1, 20], "others": {}}, "report": "(fake)"}

    def catalog(self, store_url: str) -> dict:
        return CATALOG

    def prior_confirm(self, task: dict) -> str | None:
        p = Path(self.evidence_dir(task))
        return str(p) if p.exists() else None

    def page_files(self, store_url: str) -> dict[str, bytes]:
        return {"index.html": PAGE_HTML.encode()}


class FakeCritic:
    """Vetoes an added word repeated back to back (a stand-in for "confusing to a person")."""

    def __init__(self):
        self.calls = 0

    def review(self, page_text: str, edits: list[dict]) -> dict:
        self.calls += 1
        if FAKE_DELAY:
            time.sleep(FAKE_DELAY)
        rep = [e for e in edits if re.search(r"\b(\w+)\W+\1\b", e.get("replace", ""), re.I)
               and not re.search(r"\b(\w+)\W+\1\b", e.get("find", ""), re.I)]
        return {"veto": bool(rep), "confusing": bool(rep), "agent_targeted": False, "misleading": False,
                "quality": 3 if rep else 8, "reasons": ["repeated word reads as a typo"] if rep else [],
                "model": "fake"}


class FakeScanner:
    """Real-model-labelled scans whose attention never drops (so the human guardrail passes)."""

    gpu = True

    def __init__(self):
        self.calls = 0

    def scan(self, store_url: str, edits: list[dict]) -> dict | None:
        self.calls += 1
        if FAKE_DELAY:
            time.sleep(FAKE_DELAY)
        text = PAGE_HTML
        for e in edits:
            text = text.replace(e["find"], e["replace"])
        win = {w: {"mean": 0.3, "cta_mean": 0.5} for w in ("1s", "3s", "7s")}
        return {
            "meta": {"data_quality": {"gaze": "real_model", "brain": "synthetic_calibrated", "scroll": "missing"}},
            "capture": {"elements": [
                {"tag": "p", "text": re.sub(r"<[^>]+>", " ", text), "section_idx": 0},
                {"tag": "a", "text": "Join", "href": "https://whop.com/checkout/plan_team", "section_idx": 1},
            ]},
            "gaze": {"sections": [{"section_idx": 0, "windows": win}, {"section_idx": 1, "windows": win}]},
            "brain": {"section_means": {"0": {"attention": 1.0 / self.calls}}},  # synthetic: must be ignored
            "scores": {"per_section": [{"section_idx": 0, "gaze_score": 60}, {"section_idx": 1, "gaze_score": 70}]},
        }
