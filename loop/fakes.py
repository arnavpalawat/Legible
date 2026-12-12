"""Fakes for --dry-run and the tests: no network, no shoppers, no GPU, no claude -p.

The scripted store has two failing tasks that exercise every branch of the loop:
- ``demo-seats``: a clean fix that passes the guardrails, the critic and the human guardrail, and confirms.
- ``demo-trial``: round 1 its fix addresses AI assistants (blocked by the guardrails); round 2 it repeats a word
  (vetoed by the critic); round 3 it is clean but its confirm fails (the control is significant too).
"""

from __future__ import annotations

import re
from pathlib import Path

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
        ([{"find": "Start your plan today.", "replace": "Start your plan today. 7 day free trial."}],
         [{"find": "Start your plan today.", "replace": "Start your plan today. Shared design files."}]),
    ],
}


class FakeEngine:
    def __init__(self, out_dir: Path):
        self.out_dir = Path(out_dir)
        self.writes: dict[str, int] = {}
        self.calls: list[str] = []

    def generate_tasks(self, store_url: str) -> list[dict]:
        self.calls.append("generate_tasks")
        return [{**t, "url": store_url} for t in TASKS]

    def screen(self, store_url: str, tasks: list[dict], runs: int) -> dict:
        self.calls.append("screen")
        rows, summaries = [], []
        for t in tasks:
            fails, _ = _SCREEN[t["task_id"]]
            fails = round(fails * runs / 20)
            rows += [{"task_id": t["task_id"], "success": i >= fails} for i in range(runs)]
            summaries.append({"task_id": t["task_id"], "runs": runs, "failures": fails,
                              "failure_rate": fails / runs if runs else 0.0, "kept": fails > 0,
                              "failure_classes": {"wrong_plan": fails} if fails else {}})
        return {"tasks": summaries, "rows": rows, "runs_path": "(fake)"}

    def write_fix(self, task: dict, screen_rows: list[dict] | None) -> dict:
        self.calls.append(f"write_fix:{task['task_id']}")
        k = self.writes.get(task["task_id"], 0)
        self.writes[task["task_id"]] = k + 1
        script = _FIXES[task["task_id"]]
        patch, control = script[min(k, len(script) - 1)]
        return {"patch": patch, "control": control, "checks": {"fix": [], "control": []}, "accepted": True,
                "diagnosis": "fake", "failure_class": "visitors ended at the wrong plan"}

    def confirm(self, task: dict, fix: dict, screen_rows: list[dict] | None,
                other_tasks: list[dict] | None) -> dict:
        self.calls.append(f"confirm:{task['task_id']}")
        prereg = self.out_dir / "fake_prereg" / f"{task['task_id']}.md"
        prereg.parent.mkdir(parents=True, exist_ok=True)
        edits = [f"- `{e['find']}` -> `{e['replace']}`" for e in fix["patch"] + fix["control"]]
        prereg.write_text("# Fix pass confirm (fake)\n## Pre-registration\n" + "\n".join(edits) + "\n")
        good = task["task_id"] == "demo-seats"
        return {
            "accepted": good, "before": [20, 45], "after": [3, 45] if good else [8, 45],
            "control": [19, 45] if good else [9, 45], "p": 0.00004 if good else 0.0006,
            "p_control": 0.83 if good else 0.002,
            "regression": [{"task_id": o["task_id"], "original": [1, 10], "fix": [1, 10], "p": 1.0,
                            "regression": False} for o in other_tasks or []],
            "second_model": {"original": [12, 30], "fix": [4, 30], "p": 0.04},
            "parity": {"live": list(_SCREEN[task["task_id"]]), "p": 0.8, "gap": False},
            "checks": {}, "results_file": str(prereg),
        }

    def ship(self, task: dict, fix: dict) -> dict:
        self.calls.append(f"ship:{task['task_id']}")
        return {"whop_changes": ["(fake)"], "experiment_id": "exp_fake", "experiment_kind": "draft",
                "live_rerun": {"task": [1, 20], "others": {}}, "report": "(fake)"}

    def catalog(self, store_url: str) -> dict:
        return CATALOG

    def prior_confirm(self, task: dict) -> str | None:
        p = self.out_dir / "fake_prereg" / f"{task['task_id']}.md"
        return str(p) if p.exists() else None

    def page_html(self, store_url: str) -> str:
        return PAGE_HTML


class FakeCritic:
    """Vetoes an added word repeated back to back (a stand-in for "confusing to a person")."""

    def __init__(self):
        self.calls = 0

    def review(self, page_text: str, edits: list[dict]) -> dict:
        self.calls += 1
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
