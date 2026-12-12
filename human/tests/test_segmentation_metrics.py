"""Tests for segmentation quality metrics."""

from __future__ import annotations

import pytest

from human.capture.models import BoundingBox, Section
from human.capture.segmentation_metrics import compute_quality


def _make_section(y: float, height: float, name: str = "Test") -> Section:
    """Helper to create a Section with minimal fields."""
    return Section(
        name=name,
        bbox=BoundingBox(x=0, y=y, width=1280, height=height),
        index=0,
    )


def test_empty_sections():
    """Empty section list returns zero metrics and under_segmented flag."""
    q = compute_quality([], page_height=3000)
    assert q.section_count == 0
    assert q.coverage_pct == 0.0
    assert q.fragmentation_flag == "under_segmented"


def test_zero_page_height():
    """Zero page height returns zero metrics."""
    q = compute_quality([], page_height=0)
    assert q.section_count == 0
    assert q.fragmentation_flag == "under_segmented"


def test_full_coverage():
    """Sections covering the entire page have 100% coverage."""
    sections = [
        _make_section(0, 500),
        _make_section(500, 500),
    ]
    q = compute_quality(sections, page_height=1000)
    assert q.coverage_pct == pytest.approx(1.0)
    assert q.gap_count == 0


def test_partial_coverage_with_gap():
    """A gap between sections reduces coverage and counts as a gap."""
    sections = [
        _make_section(0, 400),
        _make_section(600, 400),  # 200px gap at y=400..600
    ]
    q = compute_quality(sections, page_height=1000)
    assert q.coverage_pct == pytest.approx(0.8)
    assert q.gap_count == 1  # 200px gap > 50px threshold


def test_small_gap_not_counted():
    """A gap smaller than 50px is not counted."""
    sections = [
        _make_section(0, 480),
        _make_section(510, 490),  # 30px gap, below 50px threshold
    ]
    q = compute_quality(sections, page_height=1000)
    assert q.gap_count == 0


def test_overlap_ratio():
    """Overlapping sections produce a positive overlap ratio."""
    sections = [
        _make_section(0, 500),
        _make_section(300, 500),  # overlaps by 200px height
    ]
    q = compute_quality(sections, page_height=1000)
    # Overlap area = 200 * 1280, total area = 2 * 500 * 1280
    expected_overlap = (200 * 1280) / (2 * 500 * 1280)
    assert q.overlap_ratio == pytest.approx(expected_overlap)


def test_no_overlap():
    """Non-overlapping sections have zero overlap ratio."""
    sections = [
        _make_section(0, 400),
        _make_section(500, 400),
    ]
    q = compute_quality(sections, page_height=1000)
    assert q.overlap_ratio == pytest.approx(0.0)


def test_height_distribution():
    """Height statistics are computed correctly."""
    sections = [
        _make_section(0, 100),
        _make_section(100, 300),
        _make_section(400, 600),
    ]
    q = compute_quality(sections, page_height=1000)
    assert q.mean_height_px == pytest.approx((100 + 300 + 600) / 3)
    assert q.median_height_px == pytest.approx(300.0)
    assert q.pct_under_200px == pytest.approx(1 / 3)


def test_pct_over_half_page():
    """Large sections exceeding half the page height are flagged."""
    sections = [
        _make_section(0, 600),   # > 500 (50% of 1000)
        _make_section(600, 400),
    ]
    q = compute_quality(sections, page_height=1000)
    assert q.pct_over_half_page == pytest.approx(0.5)


def test_over_segmented_flag():
    """More than 15 sections triggers over_segmented flag."""
    sections = [_make_section(i * 100, 90) for i in range(20)]
    q = compute_quality(sections, page_height=5000)
    assert q.fragmentation_flag == "over_segmented"


def test_under_segmented_flag():
    """Fewer than 3 sections on a tall page triggers under_segmented."""
    sections = [_make_section(0, 500)]
    q = compute_quality(sections, page_height=3000)
    assert q.fragmentation_flag == "under_segmented"


def test_ok_flag():
    """Normal section count on a page yields ok flag."""
    sections = [_make_section(i * 300, 250) for i in range(8)]
    q = compute_quality(sections, page_height=3000)
    assert q.fragmentation_flag == "ok"
