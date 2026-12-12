import json
import re

from human.analysis.detections import UxDetection
from human.capture.models import BoundingBox, Section
from human.findings import ISSUE_OF, detections_to_findings
from suggest.build import main as build_main
from suggest.schema import ISSUE_TYPES

URL = "https://glowup-fitness.whop.site/"
SECTIONS = [Section(name="Programs", bbox=BoundingBox(0, 1300, 1280, 600), index=3)]


def det(did, source, sec=3, sev="warning"):
    return UxDetection(detection_id=did, title=did.split(".")[1], description="d", severity=sev,
                       category="c", source=source, section_idx=sec, metric="m=1", confidence=0.7)


def test_every_mapped_issue_is_a_shared_issue_type():
    assert set(ISSUE_OF.values()) <= set(ISSUE_TYPES)


def test_detection_becomes_human_finding_with_section_box_and_claim():
    [f] = detections_to_findings([det("foveacast.competing_focal_points", "foveacast")], URL, SECTIONS)
    assert f.side == "human" and f.issue == "cta_unclear" and f.claim == "prediction"
    assert f.anchor.bbox == (0, 1300, 1280, 600) and f.anchor.section_name == "Programs"
    assert f.summary.startswith("Predicted gaze") and f.confidence == 0.7
    assert f.finding_id == "human:foveacast.competing_focal_points:3"


def test_d1_is_heuristic_and_unknown_ids_are_other():
    fs = detections_to_findings([det("d1_rule.pricing_confusion", "d1_rule"),
                                 det("tribe_cross.optimal_page_length", "tribe_cross", sec=None)],
                                URL, SECTIONS, tribe_real=True)
    assert [(f.issue, f.claim) for f in fs] == [("plans_hard_to_compare", "heuristic"), ("key_info_hidden", "prediction")]
    assert fs[1].anchor.bbox is None


def test_synthetic_tribe_detections_are_dropped():
    fs = detections_to_findings([det("tribe.price_pain", "tribe"), det("foveacast.banner_blindness", "foveacast")],
                                URL, SECTIONS, tribe_real=False)
    assert [f.source for f in fs] == ["foveacast"]


def test_build_merges_human_and_agent_into_suggestions(tmp_path):
    hf = detections_to_findings([det("foveacast.competing_focal_points", "foveacast")], URL, SECTIONS)
    (tmp_path / "human_findings.json").write_text(json.dumps([f.__dict__ | {"anchor": f.anchor.__dict__}
                                                              for f in hf]))
    run_dir = tmp_path / "bench" / "glowup-fitness__cheapest-program" / "mcp" / "m" / "r0"
    run_dir.mkdir(parents=True)
    (run_dir / "run.json").write_text(json.dumps({
        "task_id": "glowup-fitness/cheapest-program", "channel": "mcp", "model": "m", "repeat": 0,
        "success": False, "failure": "wrong_plan", "turns": 4, "shortest_turns": 3, "steps": []}))
    out = tmp_path / "suggestions.json"
    build_main(["--page", URL, "--human-findings", str(tmp_path / "human_findings.json"),
                "--bench-dir", str(tmp_path / "bench"), "--out", str(out)])
    d = json.loads(out.read_text())
    assert d["page_url"] == URL and len(d["findings"]) == 2
    sides = sorted(tuple(s["affects"]) for s in d["suggestions"])
    assert sides == [("agent",), ("human",)]  # different issues stay separate


def test_distinct_detections_with_same_id_and_section_both_kept():
    a, b = det("d1_rule.choice_overload", "d1_rule"), det("d1_rule.choice_overload", "d1_rule")
    b.metric = "m=2"
    fs = detections_to_findings([a, b, a], URL, SECTIONS)
    assert [f.finding_id for f in fs] == ["human:d1_rule.choice_overload:3", "human:d1_rule.choice_overload:3#2"]


def test_build_accepts_report_shaped_human_file_and_bad_urls(tmp_path):
    from suggest.merge import page_key
    assert page_key("http://[") == "http://["
    hf = detections_to_findings([det("foveacast.banner_blindness", "foveacast")], URL, SECTIONS)
    (tmp_path / "h.json").write_text(json.dumps({"findings": [f.__dict__ | {"anchor": f.anchor.__dict__}
                                                             for f in hf]}))
    out = tmp_path / "s.json"
    build_main(["--page", URL, "--human-findings", str(tmp_path / "h.json"), "--out", str(out)])
    assert len(json.loads(out.read_text())["suggestions"]) == 1


def test_tribe_findings_name_regions_not_emotions():
    from human.config import COMPOSITE_PARCELS
    from human.findings import REGION_SHORT, TRIBE_PATTERN

    assert set(REGION_SHORT) == set(COMPOSITE_PARCELS)
    d = det("tribe.emotional_flatline", "tribe", sec=None, sev="critical")
    d.title, d.description = "Emotional Flatline", "Visual cortex engagement is flat; ~79% purchase intent"
    d.metric = "engagement_mean=0.01σ, engagement_std=0.20"
    p = det("tribe.price_pain", "tribe")
    p.title, p.metric = "Price Pain Response", "decision=0.10σ, reward=-0.90σ"
    x = det("tribe_cross.dark_pattern_brain_impact", "tribe_cross")
    x.title, x.metric = "Dark Pattern Brain Impact: Manipulation Detected", "decision=0.1σ, impact=manipulation_detected"
    fs = detections_to_findings([d, p, x], URL, SECTIONS, tribe_real=True)
    banned = ("emotion", "flatline", "pain", "purchase intent", "manipulation", "engagement", "reward", "trust")
    for f in fs:
        text = " ".join([f.title, f.detail, f.summary, str(f.evidence["metric"])]).lower()
        assert f.title.startswith("Predicted activity: "), f.title
        assert not [w for w in banned if w in text.replace("does not measure emotion", "")], text
    assert "visual cortex (V1-V4, MT)" in fs[0].title
    assert "orbitofrontal" in fs[1].summary and "Programs" in fs[1].detail
    # every TRIBE detection id in the detection modules has a region-worded pattern
    import inspect

    from human.analysis.detections import tribe_cross_model, tribe_rules
    ids = set(re.findall(r'detection_id="(tribe[a-z_]*\.[a-z_]+)"',
                         inspect.getsource(tribe_rules) + inspect.getsource(tribe_cross_model)))
    assert ids and ids <= set(TRIBE_PATTERN), ids - set(TRIBE_PATTERN)


def test_low_signal_d1_detections_are_dropped():
    """typography_readability fires on every section wider than 900px (6-21 per page on all four real scans)."""
    from human.findings import LOW_SIGNAL

    wide = [Section(name=f"s{i}", bbox=BoundingBox(0, 600 * i, 1280, 600), index=i) for i in range(5)]
    dets = [det("d1_rule.typography_readability", "d1_rule", sec=i, sev="info") for i in range(5)]
    dets.append(det("d1_rule.pricing_confusion", "d1_rule", sec=2))
    fs = detections_to_findings(dets, URL, wide)
    assert "d1_rule.typography_readability" in LOW_SIGNAL
    assert [f.evidence["detection_id"] for f in fs] == ["d1_rule.pricing_confusion"]
