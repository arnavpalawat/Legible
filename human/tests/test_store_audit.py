"""Tests for human.store_audit."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from human.store_audit import (
    PageScan,
    aggregate_scores,
    build_audit_report,
    cross_page_findings,
    load_page_scans,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _make_scan_result(
    url: str = "https://store.whop.com/page",
    human_score: float = 60.0,
    appeal_score: float = 55.0,
    flow_score: float = 65.0,
    n_sections: int = 3,
    n_weak_sections: int = 0,
    cta_visibility: float = 0.5,
    per_section: list | None = None,
    section_tags: list | None = None,
) -> dict:
    gaze_sections = []
    for i in range(n_sections):
        cta_mean = 0.4 if cta_visibility > 0.3 else 0.0
        gaze_sections.append({
            "section_idx": i,
            "appeal_score": appeal_score / 100.0,
            "windows": {"3s": {"cta_mean": cta_mean}},
        })

    if per_section is None:
        per_section = [
            {"section_idx": i, "is_weak": i < n_weak_sections}
            for i in range(n_sections)
        ]

    capture_sections = []
    if section_tags:
        for i, tag in enumerate(section_tags):
            capture_sections.append({"idx": i, "tag": tag})
    else:
        for i in range(n_sections):
            capture_sections.append({"idx": i, "tag": "section"})

    return {
        "meta": {"url": url},
        "store": {"name": "Test Store"},
        "capture": {"sections": capture_sections},
        "gaze": {"sections": gaze_sections},
        "brain": {},
        "scroll": {},
        "scores": {
            "human_score": human_score,
            "appeal_score": appeal_score,
            "flow_score": flow_score,
            "n_sections": n_sections,
            "n_weak_sections": n_weak_sections,
            "per_section": per_section,
        },
    }


def _make_page_scan(
    url: str = "https://store.whop.com/page",
    slug: str = "/page",
    **kwargs,
) -> PageScan:
    sr = _make_scan_result(url=url, **kwargs)
    return PageScan(url=url, slug=slug, scan_result=sr, output_dir=Path("/tmp/page"))


def _write_page_dir(parent: Path, name: str, scan_result: dict) -> Path:
    d = parent / name
    d.mkdir()
    (d / "scan_result.json").write_text(json.dumps(scan_result))
    return d


# ---------------------------------------------------------------------------
# load_page_scans
# ---------------------------------------------------------------------------


class TestLoadPageScans:
    def test_discovers_files(self, tmp_path: Path):
        _write_page_dir(tmp_path, "home", _make_scan_result(url="https://s.whop.com/"))
        _write_page_dir(tmp_path, "pricing", _make_scan_result(url="https://s.whop.com/pricing"))
        _write_page_dir(tmp_path, "about", _make_scan_result(url="https://s.whop.com/about"))

        pages = load_page_scans(tmp_path)
        assert len(pages) == 3
        slugs = {p.slug for p in pages}
        assert "/" in slugs
        assert "/pricing" in slugs

    def test_skips_non_dirs(self, tmp_path: Path):
        (tmp_path / "readme.txt").write_text("not a dir")
        _write_page_dir(tmp_path, "home", _make_scan_result())
        pages = load_page_scans(tmp_path)
        assert len(pages) == 1

    def test_empty_dir(self, tmp_path: Path):
        pages = load_page_scans(tmp_path)
        assert pages == []


# ---------------------------------------------------------------------------
# aggregate_scores
# ---------------------------------------------------------------------------


class TestAggregateScores:
    def test_computes_mean(self):
        pages = [
            _make_page_scan(human_score=50.0, appeal_score=40.0, flow_score=55.0),
            _make_page_scan(human_score=70.0, appeal_score=60.0, flow_score=75.0),
        ]
        agg = aggregate_scores(pages)
        assert agg["store_human_score"] == pytest.approx(60.0)
        assert agg["store_appeal_score"] == pytest.approx(50.0)
        assert agg["store_flow_score"] == pytest.approx(65.0)

    def test_weakest_strongest(self):
        pages = [
            _make_page_scan(url="https://s.whop.com/a", slug="/a", human_score=40.0),
            _make_page_scan(url="https://s.whop.com/b", slug="/b", human_score=80.0),
            _make_page_scan(url="https://s.whop.com/c", slug="/c", human_score=60.0),
        ]
        agg = aggregate_scores(pages)
        assert agg["weakest_page"]["slug"] == "/a"
        assert agg["strongest_page"]["slug"] == "/b"

    def test_empty_pages(self):
        assert aggregate_scores([]) == {}


# ---------------------------------------------------------------------------
# cross_page_findings
# ---------------------------------------------------------------------------


class TestCrossPageFindings:
    def test_detects_appeal_variance(self):
        pages = [
            _make_page_scan(appeal_score=20.0),
            _make_page_scan(appeal_score=80.0),
        ]
        findings = cross_page_findings(pages)
        patterns = {f["pattern"] for f in findings}
        assert "appeal_variance" in patterns

    def test_no_appeal_variance_when_similar(self):
        pages = [
            _make_page_scan(appeal_score=55.0),
            _make_page_scan(appeal_score=60.0),
        ]
        findings = cross_page_findings(pages)
        patterns = {f["pattern"] for f in findings}
        assert "appeal_variance" not in patterns

    def test_detects_cta_weakness(self):
        pages = [
            _make_page_scan(cta_visibility=0.1),
            _make_page_scan(cta_visibility=0.1),
            _make_page_scan(cta_visibility=0.5),
        ]
        findings = cross_page_findings(pages)
        patterns = {f["pattern"] for f in findings}
        assert "systemic_cta_weakness" in patterns

    def test_detects_section_type_weakness(self):
        # Both pages have "pricing" section that is weak
        per_section_a = [
            {"section_idx": 0, "is_weak": False},
            {"section_idx": 1, "is_weak": True},
        ]
        per_section_b = [
            {"section_idx": 0, "is_weak": False},
            {"section_idx": 1, "is_weak": True},
        ]
        pages = [
            _make_page_scan(
                n_sections=2,
                per_section=per_section_a,
            ),
            _make_page_scan(
                n_sections=2,
                per_section=per_section_b,
            ),
        ]
        # Override capture sections to have the "pricing" tag
        for p in pages:
            p.scan_result["capture"]["sections"] = [
                {"idx": 0, "tag": "hero"},
                {"idx": 1, "tag": "pricing"},
            ]

        findings = cross_page_findings(pages)
        patterns = {f["pattern"] for f in findings}
        assert "consistent_section_type_weakness" in patterns
        pricing_finding = [f for f in findings if f.get("section_type") == "pricing"]
        assert len(pricing_finding) == 1

    def test_single_page_no_findings(self):
        pages = [_make_page_scan()]
        findings = cross_page_findings(pages)
        assert findings == []


# ---------------------------------------------------------------------------
# build_audit_report
# ---------------------------------------------------------------------------


class TestBuildAuditReport:
    def test_structure(self):
        pages = [
            _make_page_scan(url="https://s.whop.com/a", slug="/a", human_score=50.0),
            _make_page_scan(url="https://s.whop.com/b", slug="/b", human_score=70.0),
        ]
        report = build_audit_report(pages, "https://s.whop.com", "Test Store")

        assert report["store_url"] == "https://s.whop.com"
        assert report["store_name"] == "Test Store"
        assert report["page_count"] == 2
        assert "scores" in report
        assert "per_page" in report
        assert "findings" in report
        assert len(report["per_page"]) == 2

        # Per-page entries have expected keys
        for pp in report["per_page"]:
            assert "url" in pp
            assert "slug" in pp
            assert "human_score" in pp
            assert "appeal_score" in pp

    def test_empty_pages(self):
        report = build_audit_report([], "https://s.whop.com")
        assert report["page_count"] == 0
        assert report["per_page"] == []
        assert report["scores"] == {}
