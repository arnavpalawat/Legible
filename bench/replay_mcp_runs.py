"""MCP-channel runs of one fix-pass task, on Modal, for the site's agent replay.

The same shopper, prompt and grading as the MCP channel (bench.mcp_channel.run, bench.grader.grade); the
`claude -p` process runs in a Modal container (bench.modal_shopper), never on this machine. Rows go to
<out>/runs.jsonl and raw transcripts to <out>/raw/.

    .venv/bin/python -m bench.replay_mcp_runs designforge-pro/seats_period-3-seats-8mo --repeats 4
"""

from __future__ import annotations

import argparse
import dataclasses
import json
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from bench import harness, mcp_channel, modal_shopper
from bench.grader import grade
from bench.schema import Task

REPO = Path(__file__).resolve().parent.parent
TASK_FILE = REPO / "bench" / "tasks" / "fixpass_v1.json"


def load_task(task_id: str) -> Task:
    raw = json.loads(TASK_FILE.read_text())
    rows = raw if isinstance(raw, list) else raw["tasks"]
    d = next(r for r in rows if r["task_id"] == task_id)
    return Task(**{k: v for k, v in d.items() if k in Task.__dataclass_fields__})


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("task_id")
    ap.add_argument("--repeats", type=int, default=4)
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    task = load_task(a.task_id)
    out = Path(a.out or REPO / "test_output" / "bench" / ("replay-mcp-" + a.task_id.replace("/", "__")))
    out.mkdir(parents=True, exist_ok=True)
    harness.run_agent = modal_shopper.shared_runner()  # mcp_channel.run calls harness.run_agent: run it on Modal

    def one(rep: int) -> dict:
        r = grade(task, mcp_channel.run(task, repeat=rep, out_dir=out))
        return {**dataclasses.asdict(r), "ts": datetime.now(timezone.utc).isoformat(timespec="seconds")}

    with ThreadPoolExecutor(max_workers=a.repeats) as ex:
        rows = list(ex.map(one, range(a.repeats)))
    with (out / "runs.jsonl").open("a") as f:
        for row in rows:
            f.write(json.dumps(row) + "\n")
    for row in rows:
        print(row["repeat"], row["success"], row["turns"], row["seconds"], row["input_tokens"], row["output_tokens"],
              row["checkout"], row["error"])


if __name__ == "__main__":
    main()
