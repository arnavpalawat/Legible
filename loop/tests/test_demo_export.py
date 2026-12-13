"""loop.demo_export: recorded events -> LoopEmitter messages (synthetic test fixtures only)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from loop import demo_export as D
from loop.prereg import edits_sha256

URL = "https://demo-studio.whop.site/"
T0 = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
TID_A, TID_B = "demo-studio/task-a", "demo-studio/task-b"
PATCH_B = [{"find": "Old line.", "replace": "Old line, now clearer."}]
TS = {"attention": [0.1, 0.2], "engagement": [0.3, 0.4], "reward": [0.5, 0.6], "decision": [0.7, 0.8],
      "timestamps": [0.0, 1.0]}


def ev(seq, typ, sec, payload=None, rnd=None, tid=None):
    return {"seq": seq, "type": typ, "ts": (T0 + timedelta(seconds=sec)).isoformat(), "round": rnd,
            "task_id": tid, "payload": payload or {}}


def gate(key, status="pass", detail="", fix="pass", control="pass"):
    return {"gate": key, "label": key, "status": status, "detail": detail, "fix": fix, "control": control,
            "group": "guardrails"}


def synthetic_events():
    old = [ev(0, "loop.start", -100, {"url": URL, "max_rounds": 4}), ev(1, "tasks", -99)]
    run = [
        ev(2, "loop.start", 0, {"url": URL, "max_rounds": 3}),
        ev(3, "tasks", 0.1, {"tasks": []}),
        ev(4, "screen.start", 0.2, {"task_ids": [TID_A, TID_B]}),
        ev(5, "screen.run", 50, {"task_id": TID_A, "success": False}, tid=TID_A),
        ev(6, "screen.task", 50, {"task_id": TID_A, "runs": 2, "failures": 2, "failure_rate": 1.0,
                                  "ci95": [0.3, 1.0], "kept": True, "failure_classes": {}}, tid=TID_A),
        ev(7, "screen.task", 50, {"task_id": TID_B, "runs": 2, "failures": 1, "failure_rate": 0.5,
                                  "ci95": [0.1, 0.9], "kept": True, "failure_classes": {}}, tid=TID_B),
        ev(8, "screen.done", 50, {"kept": [TID_A, TID_B]}),
        ev(9, "budget", 50.1, {"limits": {"usd": 20.0}, "used": {"agent_runs": 4}, "elapsed_sec": 50.0}),
        ev(10, "round.start", 51, {"open": [TID_A, TID_B]}, 1),
        ev(11, "attempt.start", 51, {}, 1, TID_A),
        ev(12, "attempt.start", 51, {}, 1, TID_B),
        ev(13, "fix.proposed", 60, {"failure_class": "fc-a", "patch": [{"find": "x", "replace": "y"}],
                                    "control": [{"find": "x", "replace": "z"}]}, 1, TID_A),
        ev(14, "check", 60, {"gate": "fixpass", "status": "pass", "detail": ""}, 1, TID_A),
        ev(15, "check", 60.1, gate("shape"), 1, TID_A),
        ev(16, "check", 60.1, gate("g4", "fail", "fix: edit 0: touches a price; control: edit 0: touches a price",
                                   "fail", "fail"), 1, TID_A),
        ev(17, "check", 60.2, {"gate": "overlap", "status": "pass", "detail": ""}, 1, TID_A),
        ev(18, "check", 70, {"gate": "critic", "status": "fail", "detail": "misleading; adds a claim",
                             "model": "d1-3B", "quality": 4, "flags": {"misleading": True}}, 1, TID_A),
        ev(19, "attempt.end", 70, {"outcome": "rejected", "reasons": ["critic veto: misleading"],
                                   "state": "open"}, 1, TID_A),
        ev(20, "fix.proposed", 71, {"failure_class": "fc-b", "patch": PATCH_B, "control": PATCH_B}, 1, TID_B),
        ev(21, "check", 71.1, gate("shape"), 1, TID_B),
        ev(22, "check", 72, {"gate": "critic", "status": "pass", "detail": "no concerns", "model": "d1-3B"},
           1, TID_B),
        ev(23, "check", 90, {"gate": "human", "status": "fail", "detail": "gaze on the buy button dropped",
                             "layers_used": {"gaze": True, "brain": True}, "warnings": []}, 1, TID_B),
        ev(24, "attempt.end", 90, {"outcome": "rejected", "reasons": ["gaze on the buy button dropped"]}, 1, TID_B),
        ev(25, "confirm.start", 91, {"arms": ["original", "fix", "control"]}, 1, TID_A),
    ]
    nxt = [ev(26, "loop.start", 500, {"url": URL})]
    return old + run + nxt


def scan(tmp_path, name, edits, saved_sec, ts=TS):
    d = tmp_path / "scans" / name
    d.mkdir(parents=True)
    (d / "cache.json").write_text(json.dumps({"key": {"store_url": URL, "edits_sha256": edits_sha256(edits)},
                                              "saved": (T0 + timedelta(seconds=saved_sec)).timestamp()}))
    (d / "scan_result.json").write_text(json.dumps({
        "meta": {"tribe_real": True, "data_quality": {"gaze": "real_model", "brain": "real_model"}},
        "brain": {"timeseries": ts}, "scores": {"human_score": 42.0}}))


REPLAY = {"store": "demo-studio", "task_id": TID_A,
          "web": {"before": {"tally": {"runs": 45, "wrong": 8}, "run": {"date": "2026-01-01"}},
                  "after": {"tally": {"runs": 45, "wrong": 0}, "run": {"date": "2026-01-01"}}}}
FIX = {"task_id": TID_A, "failure_class": "fc-a", "written": "2026-01-01",
       "fix": [{"find": "Plan\n$1", "replace": "Plan\n$1, 3 seats"}], "control": [{"find": "a", "replace": "b"}]}


@pytest.fixture
def doc(tmp_path):
    scan(tmp_path, "old-baseline", [], -150)  # before the run window: must not be picked
    scan(tmp_path, "baseline", [], 49)
    scan(tmp_path, "after-b", PATCH_B, 89)
    events = synthetic_events()
    path = tmp_path / "events.jsonl"
    path.write_text("\n".join(json.dumps(e) for e in events))
    return D.build_demo(D.load_events(path), 2, D.load_scans(tmp_path / "scans"), REPLAY, FIX,
                        events_path=str(path))


def events_of(doc):
    return [m["msg"]["event"] for m in doc["messages"]]


def test_select_run_bounds_and_rejects_non_start():
    events = synthetic_events()
    run, end = D.select_run(events, 2)
    assert run[0]["seq"] == 2 and end == 25 and run[-1]["type"] == "confirm.start"
    with pytest.raises(ValueError):
        D.select_run(events, 3)


def test_schema_keys_and_contract(doc):
    assert {"schema", "store", "url", "speed", "duration_sec", "generated", "notes", "sources", "messages",
            "handoff"} <= set(doc)
    assert doc["schema"] == "legible-demo/1" and doc["speed"] == 50 and doc["url"] == URL
    assert doc["handoff"]["path"] == "/agent-replay.html?store=demo-studio&open=1&tab=after"
    ctx = doc["handoff"]["context"]  # ties the demo's ending to the replay: same task, same fix, the replay's tallies
    assert ctx["task_id"] and ctx["fix"] and {"before", "after"} <= set(ctx["tally"])
    assert doc["sources"][0]["lines"] == "2-25" and doc["sources"][0]["real"] is True
    assert any(s["real"] is False for s in doc["sources"])
    for m in doc["messages"]:
        assert {"t", "simulated", "source", "label", "msg"} <= set(m) and m["label"]


def test_msg_shape_matches_server_format(doc):
    for m in doc["messages"]:
        msg = m["msg"]
        assert list(msg)[:2] == ["event", "report"] and isinstance(msg["report"], dict)
        assert msg["report"]["schema"] == "legible-web/1"
    first = doc["messages"][0]["msg"]
    assert first["event"] == "init" and first["report"]["loop"]["max_rounds"] == 3
    fix = next(m["msg"] for m in doc["messages"] if m["msg"]["event"] == "fix")
    assert set(fix) == {"event", "report", "task_id", "round"}


def test_event_to_callback_mapping_and_order(doc):
    real = [m["msg"]["event"] for m in doc["messages"] if not m["simulated"]]
    assert real == ["init", "human_scan_start", "human_scan_done", "screen", "budget", "round",
                    "fix", "guardrails", "critic", "accept",
                    "fix", "guardrails", "critic", "human", "accept"]
    msgs = doc["messages"]
    screen = next(m["msg"] for m in msgs if m["msg"]["event"] == "screen")
    assert screen["report"]["agent"]["summary"] == {"succeeded": 1, "runs": 4}
    g = next(m["msg"] for m in msgs if m["msg"]["event"] == "guardrails")
    ev_ = g["report"]["fixes"][0]["evidence"]["agent"]
    assert "Guardrail (fix): edit 0: touches a price" in ev_ and "Guardrail (control): edit 0: touches a price" in ev_
    critic = next(m["msg"] for m in msgs if m["msg"]["event"] == "critic")
    a = critic["report"]["fixes"][0]
    assert a["severity"] == "critical" and "Critic: misleading" in a["evidence"]["agent"]
    budget = next(m["msg"] for m in msgs if m["msg"]["event"] == "budget")
    assert budget["report"]["loop"]["budget"]["elapsed_sec"] == 50.0


def test_human_scans_baseline_and_patched(doc):
    msgs = doc["messages"]
    done = next(m for m in msgs if m["msg"]["event"] == "human_scan_done")
    assert done["source"].endswith("baseline/scan_result.json")
    h = done["msg"]["report"]["human"]
    assert h["tribe"] == TS and h["human_score"] == 42.0 and h["scanning"] is False
    human = next(m for m in msgs if m["msg"]["event"] == "human")
    assert "after-b" in human["source"] and human["msg"]["report"]["human"]["tribe"] == TS
    # on_human does not update the fix entry (emitter behavior); the violation shows from the next accept on
    acc_b = next(m["msg"] for m in msgs if m["msg"]["event"] == "accept" and m["msg"]["task_id"] == TID_B)
    assert acc_b["report"]["fixes"][1]["evidence"]["human"] == ["gaze on the buy button dropped"]


def test_t_offsets_are_real_and_non_decreasing(doc):
    ts = [m["t"] for m in doc["messages"]]
    assert ts == sorted(ts) and ts[0] == 0.0
    by = {(m["msg"]["event"], m["msg"].get("task_id")): m["t"] for m in doc["messages"] if not m["simulated"]}
    assert by[("human_scan_start", None)] == 0.2
    assert by[("human_scan_done", None)] == 50.0
    assert by[("critic", TID_A)] == 70.0 and by[("human", TID_B)] == 90.0
    assert doc["duration_sec"] == round(ts[-1], 1)


def test_rejections_are_real(doc):
    acc = [m for m in doc["messages"] if m["msg"]["event"] == "accept" and not m["simulated"]]
    assert [m["msg"]["outcome"] for m in acc] == ["rejected", "rejected"]
    assert acc[0]["msg"]["report"]["fixes"][0]["detail"].startswith("Round 1: rejected")


def test_ending_is_simulated_and_uses_real_tallies_only(doc):
    msgs = doc["messages"]
    last_real = max(i for i, m in enumerate(msgs) if not m["simulated"])
    tail = msgs[last_real + 1:]
    assert [m["msg"]["event"] for m in tail] == ["round", "fix", "confirm", "accept", "stop"]
    assert all(m["simulated"] is True and "(simulated)" in m["label"] for m in tail)
    accept = tail[3]["msg"]
    assert accept["outcome"] == "accepted" and accept["task_id"] == TID_A
    fx = next(f for f in accept["report"]["fixes"] if f["id"] == TID_A)
    assert "8 of 45" in fx["detail"] and "0 of 45" in fx["detail"]
    assert fx["verified"] == "Confirmed (round 2)"  # no invented control-arm counts
    assert "control" not in fx["verified"]
    stop = tail[4]["msg"]
    assert stop["reason"] == D.STOP_REASON and stop["report"]["loop"]["status"] == "stopped"
    assert "task-a" in stop["detail"]  # the unfinished real confirm is disclosed


def test_main_writes_file(tmp_path, capsys):
    scan(tmp_path, "baseline", [], 49)
    path = tmp_path / "events.jsonl"
    path.write_text("\n".join(json.dumps(e) for e in synthetic_events()))
    (tmp_path / "replay.json").write_text(json.dumps(REPLAY))
    (tmp_path / "fix.json").write_text(json.dumps(FIX))
    out = tmp_path / "out" / "demo.json"
    assert D.main(["--events", str(path), "--run-start", "2", "--scans-dir", str(tmp_path / "scans"),
                   "--replay-data", str(tmp_path / "replay.json"), "--fix-file", str(tmp_path / "fix.json"),
                   "-o", str(out)]) == 0
    d = json.loads(out.read_text())
    assert "_stats" not in d and d["messages"]
    assert "5 simulated" in capsys.readouterr().out


def test_extra_rounds_are_simulated_one_accept_each(tmp_path):
    scan(tmp_path, "baseline", [], 49)
    path = tmp_path / "events.jsonl"
    path.write_text("\n".join(json.dumps(e) for e in synthetic_events()))
    fix_b = {"task_id": TID_B, "written": "2026-01-01", "fix": PATCH_B, "control": PATCH_B, "accepted": False}
    d = D.build_demo(D.load_events(path), 2, D.load_scans(tmp_path / "scans"), REPLAY, FIX,
                     events_path=str(path), extra_fixes=[(fix_b, "fixes/demo-studio__task-b.json")])
    msgs = d["messages"]
    last_real = max(i for i, m in enumerate(msgs) if not m["simulated"])
    tail = msgs[last_real + 1:]
    assert all(m["simulated"] is True and "(simulated)" in m["label"] for m in tail)
    assert [m["msg"]["event"] for m in tail] == ["round", "fix", "confirm", "human", "accept",
                                                 "round", "fix", "guardrails", "critic", "human", "accept", "stop"]
    accepts = [m["msg"] for m in tail if m["msg"]["event"] == "accept"]
    assert [a["task_id"] for a in accepts] == [TID_A, TID_B]
    end = tail[-1]["msg"]["report"]
    assert end["loop"]["max_rounds"] == 3 and end["loop"]["round"] == 3
    fb = next(f for f in end["fixes"] if f["id"] == TID_B)
    assert fb["verified"] == "Confirmed (round 3)" and "control" not in fb["verified"]  # no invented counts
    assert all(v != "not used" for v in end["human"]["quality"]["labels"].values())
    assert [t["t"] for t in tail] == sorted(t["t"] for t in tail)
    assert any(s["real"] is False and "rounds 3-3" in s["what"] for s in d["sources"])


def test_extra_fixes_for_skips_main_task_and_orders_accepted_first(tmp_path):
    for name, acc in (("task-a", True), ("task-b", False), ("task-c", True)):
        (tmp_path / f"demo-studio__{name}.json").write_text(json.dumps(
            {"task_id": f"demo-studio/{name}", "fix": [{"find": "a", "replace": "b"}], "accepted": acc}))
    got = [f["task_id"] for f, _ in D.extra_fixes_for(tmp_path, "demo-studio", TID_A)]
    assert got == ["demo-studio/task-c", "demo-studio/task-b"]
