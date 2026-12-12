import json
from dataclasses import asdict

import pytest

from suggest.merge import ISSUE_TEXT, build_report, merge, page_key, same_spot
from suggest.schema import Anchor, Finding, SuggestionReport

URL = "https://glowup-fitness.whop.site/"


def f(fid, side, issue, bbox=None, text="", sev="warning", claim="prediction", fix="", url=URL, **kw):
    return Finding(finding_id=fid, side=side, issue=issue, title=fid, detail="", severity=sev, claim=claim,
                   source="x", anchor=Anchor(page_url=url, bbox=bbox, element_text=text), summary=f"{fid} summary",
                   fix=fix, **kw)


def test_page_key_ignores_scheme_www_slash_query_but_keeps_ports():
    assert page_key("https://www.a.com/p/?x=1#y") == page_key("http://a.com/p") == "a.com/p"
    assert page_key("https://a.com:8443/") != page_key("https://a.com:9443/")


def test_big_box_does_not_bridge_two_separate_buttons():
    sec = f("h:sec", "human", "cta_unclear", bbox=(0, 0, 1000, 1000))
    b1 = f("a:b1", "agent", "cta_unclear", bbox=(0, 0, 100, 100), claim="behavior")
    b2 = f("a:b2", "agent", "cta_unclear", bbox=(900, 900, 100, 100), claim="behavior")
    assert sorted(len(s.finding_ids) for s in merge([sec, b1, b2])) == [1, 1, 1]


def test_report_from_dict_round_trip():
    hero = f("a", "agent", "cta_unclear", text="Buy Now", claim="intervention", fix="x",
             evidence={"verification": {"metric": "m", "before": 0.6, "after": 0.1, "control": 0.6, "n": 10}})
    rep = build_report(URL, human=[], agent=[hero])
    back = SuggestionReport.from_dict(json.loads(json.dumps(rep.to_dict())))
    assert back.to_dict() == rep.to_dict()


def test_no_verified_boost_without_a_control():
    def one(control):
        ev = {"verification": {"metric": "m", "before": 0.6, "after": 0.1, "control": control, "n": 10}}
        return merge([f("a", "agent", "cta_unclear", text="B", claim="intervention", fix="x", evidence=ev)])[0]
    assert one(0.6).priority == one(None).priority + 10
    assert one(0.15).priority == one(None).priority  # control did about as well as the fix


def test_same_spot_rules():
    sec = Anchor(URL, bbox=(0, 800, 1200, 600))
    btn = Anchor(URL, bbox=(100, 1200, 200, 40), element_text="Buy Now")
    far = Anchor(URL, bbox=(0, 3000, 1200, 400))
    assert same_spot(sec, btn)  # element center inside a section
    assert not same_spot(sec, far)
    assert same_spot(Anchor(URL, element_text=" buy  now "), btn)  # same text, no box


def test_human_and_agent_on_same_button_become_one_suggestion():
    human = f("human:fov:3", "human", "cta_unclear", bbox=(0, 800, 1200, 600), sev="warning")
    agent = f("agent:wrong", "agent", "cta_unclear", bbox=(100, 1200, 200, 40), text="Buy Now",
              sev="critical", claim="behavior")
    [s] = merge([human, agent])
    assert s.affects == ["human", "agent"]
    assert s.title == "The next step isn't clear"  # neutral headline when both sides hit it
    assert s.anchor.element_text == "Buy Now"  # most specific anchor wins
    assert s.why == {"agent": ["agent:wrong summary"], "human": ["human:fov:3 summary"]}
    assert s.severity == "critical"


def test_different_issue_or_spot_stays_separate_and_ranked():
    a = f("h1", "human", "trust_missing", bbox=(0, 0, 100, 100), sev="info")
    b = f("a1", "agent", "cta_unclear", bbox=(0, 0, 100, 100), sev="critical", claim="behavior")
    c = f("h2", "human", "cta_unclear", bbox=(0, 5000, 100, 100), sev="warning")
    out = merge([a, b, c])
    assert len(out) == 3
    assert out[0].finding_ids == ["a1"]  # critical + measured first
    assert [s.affects for s in out] == [["agent"], ["human"], ["human"]]


def test_page_level_finding_joins_the_only_located_group():
    loose = f("a:lost", "agent", "key_info_hidden", claim="behavior")
    located = f("h:hidden", "human", "key_info_hidden", bbox=(0, 0, 10, 10))
    [s] = merge([loose, located])
    assert set(s.finding_ids) == {"a:lost", "h:hidden"}


def test_page_level_finding_stays_alone_when_ambiguous():
    loose = f("a:lost", "agent", "key_info_hidden", claim="behavior")
    one = f("h1", "human", "key_info_hidden", bbox=(0, 0, 10, 10))
    two = f("h2", "human", "key_info_hidden", bbox=(0, 5000, 10, 10))
    assert len(merge([loose, one, two])) == 3


def test_fix_prefers_tested_intervention_and_verification_boosts():
    pred = f("h", "human", "cta_unclear", text="Buy Now", fix="Make the button bigger")
    hero = f("a:brain", "agent", "cta_unclear", text="Buy Now", claim="intervention",
             fix="relabel 'Buy Now' to 'Buy Starter'",
             evidence={"verification": {"metric": "wrong-plan rate", "before": 0.6, "after": 0.1,
                                        "control": 0.6, "n": 10}})
    [s] = merge([pred, hero])
    assert s.fix == "relabel 'Buy Now' to 'Buy Starter'"
    assert s.verified.after == 0.1
    [s2] = merge([pred, f("a:brain", "agent", "cta_unclear", text="Buy Now", claim="intervention", fix="x")])
    assert s.priority > s2.priority


def test_default_fix_from_issue_when_no_side_has_one():
    [s] = merge([f("a", "agent", "price_unclear", claim="behavior")])
    assert "price" in s.fix.lower()


def test_unknown_issue_rejected():
    with pytest.raises(ValueError):
        merge([f("a", "agent", "vibes")])


def test_report_filters_page_and_round_trips_json():
    on = f("a", "agent", "cta_unclear", text="Buy Now", claim="behavior")
    off = f("b", "human", "cta_unclear", text="Buy Now", url="https://other.whop.site")
    rep = build_report(URL, human=[off], agent=[on])
    assert [x.finding_id for x in rep.findings] == ["a"]
    d = json.loads(json.dumps(rep.to_dict()))
    assert d["schema_version"] == "1.0" and d["suggestions"][0]["affects"] == ["agent"]
    back = Finding.from_dict(d["findings"][0])
    assert asdict(back) == asdict(on) | {"anchor": asdict(back.anchor)}
    assert isinstance(rep, SuggestionReport)


# --- TRIBE predictions are hypotheses: "To test", severity info, ranked below everything else -------------------


def tribe(fid, issue="trust_missing", bbox=(0, 0, 1280, 500), sev="warning", fix="", source="tribe"):
    x = f(fid, "human", issue, bbox=bbox, sev=sev, fix=fix, evidence={"detection_id": f"{source}.x"})
    x.source = source
    return x


def test_tribe_only_suggestion_is_to_test_info_and_ranked_last():
    t = tribe("h:tribe", sev="critical")
    gaze = f("h:fov", "human", "cta_unclear", bbox=(0, 3000, 1280, 400), sev="info")  # weakest possible other one
    heur = f("h:d1", "human", "plans_hard_to_compare", bbox=(0, 5000, 1280, 400), sev="warning", claim="heuristic")
    agent = f("a:x", "agent", "price_unclear", text="Buy", sev="warning", claim="behavior")
    out = merge([t, gaze, heur, agent])
    s = out[-1]
    assert s.finding_ids == ["h:tribe"]
    assert s.to_test and s.severity == "info"
    assert s.fix == "To test: Put reviews, guarantees or refund terms next to the buy button."
    assert all(s.priority < o.priority for o in out[:-1])
    assert not any(o.to_test or o.fix.startswith("To test") for o in out[:-1])


def test_tribe_cross_and_detection_id_also_count_and_own_fix_is_prefixed_once():
    s = merge([tribe("h:tc", source="tribe_cross", fix="To test: Add a guarantee.")])[0]
    assert s.to_test and s.fix == "To test: Add a guarantee."
    odd = f("h:odd", "human", "trust_missing", bbox=(0, 0, 10, 10), evidence={"detection_id": "tribe.reward_decay"})
    assert merge([odd])[0].to_test


def test_mixed_group_takes_fix_severity_and_sides_from_the_non_tribe_findings():
    t = tribe("h:tribe", issue="cta_unclear", sev="critical", fix="tribe fix")
    agent = f("a:x", "agent", "cta_unclear", bbox=(100, 100, 200, 40), sev="warning", claim="behavior")
    [s] = merge([t, agent])
    assert not s.to_test and s.fix == ISSUE_TEXT["cta_unclear"][1]
    assert s.severity == "warning" and s.affects == ["agent"]
    assert set(s.finding_ids) == {"h:tribe", "a:x"} and "human" in s.why  # TRIBE evidence still shown


def test_agent_brain_source_is_not_tribe():
    x = f("a:brain", "agent", "cta_unclear", text="Buy", claim="intervention", fix="do it")
    x.source = "brain"
    assert not merge([x])[0].to_test
