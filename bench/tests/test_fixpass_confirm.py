from bench.fixpass import confirm


def _rows(arm, fails, n, base="s/t", model="m"):
    return [{"arm": arm, "base_task": base, "success": i >= fails, "repeat": i, "model": model} for i in range(n)]


def test_decide_accepts_hero_like_result():
    main = _rows("original", 19, 45) + _rows("fix", 0, 45) + _rows("control", 15, 45)
    reg = _rows("original", 1, 10, "s/a") + _rows("fix", 1, 10, "s/a")
    m2 = _rows("original", 10, 30) + _rows("fix", 2, 30)
    d = confirm.decide(main, reg, m2, live=(20, 20), others=["s/a"])
    assert d["checks"] == {"fix_beats_original": True, "control_not_significant": True, "no_regression": True,
                           "model2_not_worse": True}
    assert d["accepted"]
    assert d["parity_gap"]  # 19/45 on the copy vs 20/20 live: reported, does not block
    assert d["batches"]["original"] == ["15/15", "4/15", "0/15"]


def test_decide_rejects_when_control_also_moves():
    main = _rows("original", 20, 45) + _rows("fix", 2, 45) + _rows("control", 5, 45)
    d = confirm.decide(main, [], _rows("original", 5, 30) + _rows("fix", 5, 30), live=(10, 20), others=[])
    assert d["checks"]["fix_beats_original"] and not d["checks"]["control_not_significant"]
    assert not d["accepted"]


def test_decide_flags_regression_and_model2():
    main = _rows("original", 20, 45) + _rows("fix", 0, 45) + _rows("control", 18, 45)
    reg = _rows("original", 0, 10, "s/a") + _rows("fix", 6, 10, "s/a")
    m2 = _rows("original", 3, 30) + _rows("fix", 6, 30)
    d = confirm.decide(main, reg, m2, live=(10, 20), others=["s/a"])
    assert not d["checks"]["no_regression"] and not d["checks"]["model2_not_worse"]
    assert not d["accepted"]


def test_prompt_words_spread_over_fields_are_caught():
    import pytest

    from bench.fixpass import catalog, writer
    cat = catalog.load("designforge-pro")
    prompt = "My team of three needs DesignForge Pro with team seats for a full year at the lowest total cost."
    page = "Pro Annual $199/year Includes 3 team seats"
    shown = {"traces": [{"clicked_text": "needs DesignForge"}, {"clicked_text": "lowest total"}]}
    with pytest.raises(writer.PromptLeakError):
        confirm.assert_no_prompt_words(prompt, shown, page, cat)
    confirm.assert_no_prompt_words(prompt, {"traces": [{"clicked_text": "See all features"}],
                                            "failure_class": confirm.FAMILY_WORDS["seats"]}, page, cat)


def test_ports_are_shuffled_per_task_and_stable():
    a, b = confirm.ports("x/one"), confirm.ports("x/one")
    assert a == b and sorted(a.values()) == [8001, 8002, 8003]


def test_runs_are_bound_to_the_fix_they_measured(tmp_path, monkeypatch):
    """Codex review: a rewritten fix must not inherit the old fix's runs."""
    import pytest
    monkeypatch.setattr(confirm, "OUT", tmp_path)
    a = {"fix": [{"find": "x", "replace": "x y"}], "control": [{"find": "x", "replace": "x z"}]}
    b = {"fix": [{"find": "x", "replace": "x w"}], "control": a["control"]}
    with pytest.raises(SystemExit):
        confirm._bind_runs("s/t", a, create=False)  # no marker: unbound runs are not analysed
    confirm._bind_runs("s/t", a, create=True)
    confirm._bind_runs("s/t", a, create=False)
    with pytest.raises(SystemExit):
        confirm._bind_runs("s/t", b, create=True)


def test_arm_rows_carry_variant_and_fix_sha():
    tasks, extra = confirm._arm_tasks({"task_id": "s/t", "url": "u"}, {"original": "a", "fix": "b"}, "abc")
    assert [t["task_id"] for t in tasks] == ["s/t~original", "s/t~fix"]
    assert extra["s/t~fix"] == {"arm": "fix", "variant": "fix", "base_task": "s/t", "fix_sha256": "abc"}


def test_stamp_rows_backfills_from_the_bound_fix(tmp_path, monkeypatch):
    import json
    monkeypatch.setattr(confirm, "OUT", tmp_path)
    fx = {"fix": [{"find": "x", "replace": "x y"}], "control": [{"find": "x", "replace": "x z"}]}
    confirm._bind_runs("s/t", fx, create=True)
    log = tmp_path / "confirm" / "s__t" / "main" / "runs.jsonl"
    log.parent.mkdir(parents=True)
    log.write_text(json.dumps({"task_id": "s/t~fix", "model": "m", "repeat": 0, "arm": "fix"}) + "\n")
    rj = log.parent / "s__t~fix" / "browser" / "m" / "r0" / "run.json"
    rj.parent.mkdir(parents=True)
    rj.write_text("{}")
    assert confirm.stamp_rows("s/t") == 1
    row = json.loads(log.read_text())
    assert row["variant"] == "fix" and row["fix_sha256"] == confirm.fix_sha(fx) and row["ts"].endswith("+00:00")


def test_infra_runs_are_excluded_in_every_arm_and_requeued(tmp_path, monkeypatch):
    import json
    monkeypatch.setattr(confirm, "OUT", tmp_path)
    log = tmp_path / "confirm" / "s__t" / "main" / "runs.jsonl"
    log.parent.mkdir(parents=True)
    rows = [{"task_id": "s/t~fix", "arm": "fix", "turns": 0, "error": ""},
            {"task_id": "s/t~original", "arm": "original", "turns": 4, "error": "cli: RuntimeError: x"},
            {"task_id": "s/t~control", "arm": "control", "turns": 5, "error": ""}]
    log.write_text("".join(json.dumps(r) + "\n" for r in rows))
    assert confirm.requeue_infra("s/t") == 2
    assert [json.loads(x)["arm"] for x in log.read_text().splitlines()] == ["control"]
    assert confirm.infra_excluded("s/t") == {"main": {"fix": 1, "original": 1}}


def test_arm_short_of_planned_n_does_not_count(monkeypatch):
    monkeypatch.setattr(confirm, "n_per_arm", lambda _: 2)
    monkeypatch.setattr(confirm, "other_tasks", lambda _: [])
    rows = {"main": [{"arm": a} for a in ("original", "original", "fix", "fix", "control")],
            "regression": [], "model2": [{"arm": a} for a in ["original"] * 30 + ["fix"] * 30]}
    assert confirm.planned_n_short({"task_id": "s/t"}, rows) == ["main control: 1/2"]


def test_control_may_not_use_the_failure_familys_words():
    guard = confirm._with_family_guard({"fact_family": "seats"}, None)
    assert guard.control([{"find": "A.", "replace": "A. Built for small teams."}])
    assert guard.control([{"find": "A.", "replace": "A. Figma, SVG and PNG files."}]) == []
    assert guard([{"find": "A.", "replace": "A. Includes 3 team seats."}]) == []  # the fix may
