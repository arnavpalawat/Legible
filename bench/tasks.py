"""Pre-registered WhopBench tasks.

The task data lives in bench/tasks/*.json and was written and committed before
any agent run (docs/workflows/swarm-orchestration.md §2: tasks have known answers
so grading is automatic). Do not edit a registered file after runs exist; add a
new file (whop_checkout_v2.json) instead so old results stay comparable.
"""

from __future__ import annotations

import json
from pathlib import Path

from bench.schema import Task

TASKS_DIR = Path(__file__).resolve().parent / "tasks"
DEFAULT_FILE = TASKS_DIR / "whop_checkout.json"
MCP_BASE = "https://legibleperi.netlify.app/mcp/"


def load_file(path: Path = DEFAULT_FILE) -> dict:
    return json.loads(Path(path).read_text())


def load_tasks(
    path: Path = DEFAULT_FILE,
    stores: list[str] | None = None,
    task_ids: list[str] | None = None,
) -> list[Task]:
    """Tasks from one registered file, optionally filtered by store or task id."""
    doc = load_file(path)
    fields = Task.__dataclass_fields__
    out = []
    for raw in doc["tasks"]:
        t = Task(**{k: v for k, v in raw.items() if k in fields})
        if stores and t.store not in stores:
            continue
        if task_ids and t.task_id not in task_ids:
            continue
        out.append(t)
    return out


def mcp_url(task: Task) -> str:
    """The store MCP endpoint for a task (whop company route, see Task.mcp_slug)."""
    return MCP_BASE + (task.mcp_slug or task.store)
