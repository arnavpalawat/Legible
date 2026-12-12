"""Tests for human.competitive_landscape."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from human.competitive_landscape import (
    CompetitorScan,
    build_landscape_report,
    compare_scores,
    extract_scores,
    load_competitor_scans,
)


# ---------------------------------------------------------------------------
# Fixtures — minimal scan_result dicts
# ---------------------------------------------------------------------------


def _make_scan_result(
    url: str = "https://example.whop.com",
    human_score: float = 60.0,
    appeal_score: float = 55.0,
    flow_score: float = 65.0,
    n_sections: int = 4,
    n_weak_sections: int = 1,
    gaze_sections: list | None = None,
) -> dict:
    if gaze_sections is None:
        gaze_sections = [
            {
                "section_idx": i,
                "appeal_score": 0.5 + i * 0.1,
                "windows": {"3s": {"cta_mean": 0.3 if i < 2 else 0.0}},
            }
            for i in range(n_sections)
        ]
    return {
        "meta": {"url": url},
        "store": {"name": "Test Store"},
        "capture": {"sections": []},
        "gaze": {"sections": gaze_sections},
        "brain": {},
        "scroll": {},
        "scores": {
            "human_score": human_score,
            "appeal_score": appeal_score,
            "flow_score": flow_score,
            "n_sections": n_sections,
            "n_weak_sections": n_weak_sections,
            "per_section": [],
        },
    }


def _make_competitor(
    name: str,
    human_score: float = 60.0,
    appeal_score: float = 55.0,
    flow_score: float = 65.0,
) -> CompetitorScan:
    sr = _make_scan_result(
        url=f"https://{name}.whop.com",
        human_score=human_score,
        appeal_score=appeal_score,
        flow_score=flow_score,
    )
    return CompetitorScan(
        url=sr["meta"]["url"],
        name=name,
        scan_result=sr,
        output_dir=Path(f"/tmp/{name}"),
    )


# ---------------------------------------------------------------------------
# extract_scores
# ---------------------------------------------------------------------------


class TestExtractScores:
    def test_basic_extraction(self):
        sr = _make_scan_result(human_score=72.0, appeal_score=68.0, flow_score=75.0, n_sections=5, n_weak_sections=2)
        scores = extract_scores(sr)

        assert scores["human_score"] == 72.0
        assert scores["appeal_score"] == 68.0
        assert scores["flow_score"] == 75.0
        assert scores["n_sections"] == 5
        assert scores["n_weak_sections"] == 2
        assert scores["weak_section_ratio"] == pytest.approx(0.4)

    def test_cta_visibility_rate(self):
        # 4 sections, 2 with cta_mean > 0
        sr = _make_scan_result(n_sections=4)
        scores = extract_scores(sr)
        assert scores["cta_visibility_rate"] == pytest.approx(0.5)

    def test_avg_section_appeal(self):
        sr = _make_scan_result(n_sections=4)
        scores = extract_scores(sr)
        # appeal_scores: 0.5, 0.6, 0.7, 0.8 → mean 0.65
        assert scores["avg_section_appeal"] == pytest.approx(0.65)

    def test_empty_scores(self):
        scores = extract_scores({})
        assert scores["human_score"] is None
        assert scores["n_sections"] == 0
        assert scores["weak_section_ratio"] is None


# ---------------------------------------------------------------------------
# compare_scores
# ---------------------------------------------------------------------------


class TestCompareScores:
    def test_detects_below_median(self):
        target = _make_scan_result(human_score=40.0, appeal_score=30.0, flow_score=45.0)
        comps = [
            _make_competitor("a", human_score=70.0, appeal_score=65.0, flow_score=72.0),
            _make_competitor("b", human_score=75.0, appeal_score=68.0, flow_score=78.0),
        ]
        findings = compare_scores(target, comps)
        metrics = {f["metric"] for f in findings}
        assert "human_score" in metrics
        assert "appeal_score" in metrics

    def test_no_findings_when_above_median(self):
        target = _make_scan_result(human_score=80.0, appeal_score=75.0, flow_score=82.0)
        comps = [
            _make_competitor("a", human_score=60.0, appeal_score=55.0, flow_score=62.0),
            _make_competitor("b", human_score=65.0, appeal_score=58.0, flow_score=66.0),
        ]
        findings = compare_scores(target, comps)
        # Target is above median — no findings for the main scores
        score_findings = [f for f in findings if f["metric"] in ("human_score", "appeal_score", "flow_score")]
        assert score_findings == []

    def test_empty_competitors(self):
        target = _make_scan_result()
        findings = compare_scores(target, [])
        assert findings == []


# ---------------------------------------------------------------------------
# load_competitor_scans
# ---------------------------------------------------------------------------


class TestLoadCompetitorScans:
    def test_loads_valid_dirs(self, tmp_path: Path):
        d1 = tmp_path / "comp_a"
        d1.mkdir()
        sr = _make_scan_result(url="https://a.whop.com")
        (d1 / "scan_result.json").write_text(json.dumps(sr))

        d2 = tmp_path / "comp_b"
        d2.mkdir()
        sr2 = _make_scan_result(url="https://b.whop.com")
        (d2 / "scan_result.json").write_text(json.dumps(sr2))

        scans = load_competitor_scans([d1, d2])
        assert len(scans) == 2
        assert scans[0].url == "https://a.whop.com"

    def test_skips_missing_file(self, tmp_path: Path):
        d = tmp_path / "empty"
        d.mkdir()
        scans = load_competitor_scans([d])
        assert scans == []


# ---------------------------------------------------------------------------
# build_landscape_report
# ---------------------------------------------------------------------------


class TestBuildLandscapeReport:
    def test_structure(self):
        target = _make_scan_result(human_score=65.0, appeal_score=60.0, flow_score=70.0)
        comps = [
            _make_competitor("a", human_score=70.0, appeal_score=65.0, flow_score=72.0),
            _make_competitor("b", human_score=60.0, appeal_score=55.0, flow_score=68.0),
        ]
        report = build_landscape_report(target, comps)

        assert "target" in report
        assert "competitors" in report
        assert "comparison" in report
        assert "findings" in report
        assert report["target"]["url"] == "https://example.whop.com"
        assert len(report["competitors"]) == 2

        # Comparison has the three main scores
        for key in ("human_score", "appeal_score", "flow_score"):
            assert key in report["comparison"]
            entry = report["comparison"][key]
            assert "target" in entry
            assert "median" in entry
            assert "rank" in entry
            assert "percentile" in entry

    def test_zero_competitors(self):
        target = _make_scan_result()
        report = build_landscape_report(target, [])
        assert report["competitors"] == []
        assert report["findings"] == []
        # Comparison medians should be None
        for key in ("human_score", "appeal_score", "flow_score"):
            assert report["comparison"][key]["median"] is None
