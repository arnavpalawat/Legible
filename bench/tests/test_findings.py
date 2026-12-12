from bench.findings import bench_findings, brain_findings
from suggest.merge import merge
from suggest.schema import Anchor, Finding

URL = "https://glowup-fitness.whop.site/"
TASKS = {"glow/cheap": {"url": URL, "prompt": "Buy the cheapest program", "expected_plan": "plan_starter"}}

SNAP = {
    "url": URL,
    "items": [
        {"ref": "el:1", "text": "Starter $19", "clickable": False, "bbox": [0, 100, 300, 40], "section_idx": 1},
        {"ref": "el:2", "text": "Buy Now", "clickable": True, "bbox": [0, 150, 300, 40], "section_idx": 1},
        {"ref": "el:3", "text": "Premium $99", "clickable": False, "bbox": [400, 100, 300, 40], "section_idx": 2},
        {"ref": "el:4", "text": "Buy Now", "clickable": True, "bbox": [400, 150, 300, 40], "section_idx": 2},
    ],
}


def run(i, failure="", success=False, turns=3, channel="browser", click="Buy Now"):
    steps = [{"n": 1, "tool": "browser_click", "args": {"element": "Buy Now premium"}, "url": URL,
              "snapshot": "snap.json", "clicked_text": click}]
    return {"task_id": "glow/cheap", "channel": channel, "model": "sonnet", "repeat": i, "success": success,
            "failure": failure, "turns": turns, "shortest_turns": 3, "steps": steps, "checkout": "",
            "first_wrong_step": 0 if failure == "wrong_plan" else None}


def test_wrong_plan_on_identical_buttons_is_cta_unclear_at_the_clicked_button():
    runs = [run(0, "wrong_plan"), run(1, "wrong_plan"), run(2, success=True)]
    [fd] = bench_findings(runs, TASKS, load_snapshot=lambda p: SNAP)
    assert fd.issue == "cta_unclear" and fd.claim == "behavior" and fd.side == "agent"
    assert fd.anchor.element_text == "Buy Now"
    assert fd.severity == "critical"  # 2 of 3
    assert "2 of 3" in fd.summary


def test_mcp_wrong_plan_is_page_level_plan_comparison():
    [fd] = bench_findings([run(0, "wrong_plan", channel="mcp")], TASKS, load_snapshot=lambda p: None)
    assert fd.issue == "plans_hard_to_compare" and fd.anchor.bbox is None and not fd.anchor.element_text


def test_lost_access_and_friction():
    runs = [run(0, "lost"), run(1, "not_exposed"), run(2, success=True, turns=9), run(3, success=True, turns=9)]
    issues = sorted(f.issue for f in bench_findings(runs, TASKS, load_snapshot=lambda p: SNAP))
    assert issues == ["agent_access", "checkout_friction", "key_info_hidden"]


def test_all_success_no_findings():
    assert bench_findings([run(0, success=True), run(1, success=True)], TASKS) == []


BRAIN = {"snapshot_id": "glow", "url": URL, "task": "cheapest", "model": "Qwen2.5-32B", "choice": "D",
         "elements": [{"ref": "el:4", "bbox": [400, 150, 300, 40]}],
         "hero": {"edit": "relabel 'Buy Now' to 'Buy Premium'", "target_ref": "el:4", "flipped": True,
                  "new_choice": "B", "delta_margin": 3.1, "rank": 1, "control_ref": "el:1",
                  "control_flipped": False, "flips": 9, "eligible": 10, "k": 10}}


def test_brain_hero_becomes_intervention_finding():
    [fd] = brain_findings(BRAIN, SNAP, expected_choice="B")
    assert fd.claim == "intervention" and fd.issue == "cta_unclear"
    assert fd.anchor.element_text == "Buy Now" and fd.fix.startswith("relabel")
    assert "Open model" in fd.summary and "9 of 10" in fd.summary


def test_brain_hero_not_a_fix_when_it_moves_to_the_wrong_option_or_target_unknown():
    assert brain_findings(BRAIN, SNAP, expected_choice="A")[0].fix == ""
    assert brain_findings(BRAIN, SNAP)[0].fix == ""


def test_summary_names_the_model_not_claude():
    r = run(0, "lost")
    r["model"] = "qwen2.5"
    [fd] = bench_findings([r], TASKS, load_snapshot=lambda p: SNAP)
    assert "Claude" not in fd.summary and "qwen2.5" in fd.summary


def test_wrong_click_anchors_on_the_page_clicked_not_the_page_after():
    r = run(0, "wrong_plan")
    r["steps"][0]["url"] = "https://glowup-fitness.whop.site/checkout/premium"  # page after the click
    [fd] = bench_findings([r], TASKS, load_snapshot=lambda p: None)
    assert fd.anchor.page_url == URL


def test_brain_no_finding_when_control_also_flips_or_no_flip():
    assert brain_findings({**BRAIN, "hero": {**BRAIN["hero"], "control_flipped": True}}) == []
    assert brain_findings({**BRAIN, "hero": {**BRAIN["hero"], "flipped": False}}) == []


def test_end_to_end_with_a_human_finding_on_the_same_button():
    agent = bench_findings([run(0, "wrong_plan"), run(1, "wrong_plan")], TASKS, load_snapshot=lambda p: SNAP)
    agent += brain_findings(BRAIN, SNAP, expected_choice="B", verification={"metric": "wrong-plan rate", "before": 1.0,
                                                       "after": 0.1, "control": 0.9, "n": 10})
    human = [Finding(finding_id="human:foveacast.competing_focal_points:1", side="human", issue="cta_unclear",
                     title="Competing focal points", detail="", severity="warning", claim="prediction",
                     source="foveacast", anchor=Anchor(URL, bbox=(380, 80, 340, 140)),
                     summary="Predicted gaze splits between four identical buttons")]
    [s] = merge(human + agent)
    assert s.affects == ["human", "agent"]
    assert s.fix.startswith("relabel")  # the tested edit
    assert s.verified is not None and s.verified.after == 0.1
    assert len(s.why["agent"]) == 2 and len(s.why["human"]) == 1


def test_brain_no_finding_without_an_evaluated_control():
    assert brain_findings({**BRAIN, "hero": {**BRAIN["hero"], "control_flipped": None}}, SNAP, expected_choice="B") == []


def test_brain_below_flip_bar_needs_a_claude_rerun_that_helped_and_says_so():
    hero = {**BRAIN["hero"], "flipped": False, "new_choice": None, "flips": 7, "new_choice_counts": {"B": 7}}
    res = {**BRAIN, "hero": hero}
    assert brain_findings(res, SNAP, expected_choice="B") == []  # no rerun: not reported
    worse = {"metric": "wrong-plan rate", "before": 0.5, "after": 0.6, "control": 0.5, "n": 15}
    assert brain_findings(res, SNAP, expected_choice="B", verification=worse) == []
    ok = {**worse, "after": 0.0}
    [fd] = brain_findings(res, SNAP, expected_choice="B", verification=ok)
    assert "7 of 10" in fd.summary and "below our 8-in-10 bar" in fd.summary
    assert fd.fix.startswith("relabel")
