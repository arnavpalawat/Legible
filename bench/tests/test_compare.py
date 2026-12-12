import json

from bench import compare
from bench.schema import RunResult
from bench.tasks import DEFAULT_FILE, load_tasks


def _row(task_id, channel, turns, shortest, plan):
    return RunResult(task_id=task_id, channel=channel, model="m", repeat=0, success=True, final_answer="",
                     checkout=f"https://whop.com/checkout/{plan}", turns=turns, shortest_turns=shortest).to_dict()


def _write(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return path


def test_keeps_run_time_shortest_and_filters_channels(tmp_path):
    t = load_tasks()[0]
    a = _write(tmp_path / "a" / "runs.jsonl", [_row(t.task_id, "browser", 3, 20, t.expected_plan),
                                               _row(t.task_id, "mcp", 9, 5, t.expected_plan)])
    b = _write(tmp_path / "b" / "runs.jsonl", [_row(t.task_id, "mcp", 2, 5, t.expected_plan)])
    out = tmp_path / "res" / "side"
    assert compare.main([f"{a}:browser", f"{b}:mcp", "--summary", str(out), "--note", "local server, pre-deploy"]) == 0
    doc = json.loads(out.with_suffix(".json").read_text())
    over = {r["channel"]: r for r in doc["overall"]}
    assert over["browser"]["median_friction"] == 0.15  # 3/20: the value recorded at run time, not the task file's
    assert over["mcp"]["median_turns"] == 2 and over["mcp"]["runs"] == 1  # a's mcp row was filtered out
    assert "run time" in doc["meta"]["friction basis"]
    assert doc["meta"]["note"] == "local server, pre-deploy"
    assert f"browser: {t.task_id} 20" in doc["meta"]["shortest turns used"]
    assert "local server, pre-deploy" in out.with_suffix(".md").read_text()


def test_regrade_uses_the_given_task_file(tmp_path):
    t = load_tasks()[0]
    a = _write(tmp_path / "runs.jsonl", [_row(t.task_id, "browser", 3, 20, t.expected_plan)])
    out = tmp_path / "side"
    compare.main([str(a), "--summary", str(out), "--regrade", str(DEFAULT_FILE)])
    doc = json.loads(out.with_suffix(".json").read_text())
    assert doc["by_task"][0]["shortest_turns"] == t.shortest_turns["browser"]
    assert "re-graded" in doc["meta"]["friction basis"]
