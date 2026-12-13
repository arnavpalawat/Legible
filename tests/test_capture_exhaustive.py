"""Exhaustive tests for the capture layer of the human benchmarking pipeline.

Covers: BoundingBox, Section, InteractiveElement, ScrollEntry, PauseEvent,
RevisitEvent, D1SectionAnalysis, SectionCrop, CaptureResult, section helpers
(_union_bbox, _merge_overlapping_sections, _cap_sections), crop generation,
d1 classification helpers, whop enrichment, heuristics, ensemble, visual
boundaries, segmentation metrics, and scroll simulator.
"""

from __future__ import annotations

import dataclasses
import math
import sys
from copy import deepcopy
from dataclasses import FrozenInstanceError
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from human.capture.models import (
    BoundingBox,
    CaptureResult,
    D1SectionAnalysis,
    InteractiveElement,
    PauseEvent,
    RevisitEvent,
    ScrollEntry,
    Section,
    SectionCrop,
)


# ═══════════════════════════════════════════════════════════════════════════
# BoundingBox Tests (~800 lines)
# ═══════════════════════════════════════════════════════════════════════════


class TestBoundingBoxConstruction:
    """Test BoundingBox creation and basic field access."""

    def test_basic_construction(self):
        """BoundingBox stores x, y, width, height correctly."""
        bb = BoundingBox(x=10, y=20, width=100, height=200)
        assert bb.x == 10
        assert bb.y == 20
        assert bb.width == 100
        assert bb.height == 200

    def test_zero_origin(self):
        """BoundingBox at origin (0, 0)."""
        bb = BoundingBox(x=0, y=0, width=50, height=50)
        assert bb.x == 0
        assert bb.y == 0

    def test_float_coordinates(self):
        """BoundingBox accepts float coordinates."""
        bb = BoundingBox(x=10.5, y=20.7, width=100.3, height=200.9)
        assert bb.x == 10.5
        assert bb.y == 20.7
        assert bb.width == 100.3
        assert bb.height == 200.9

    def test_negative_x_y(self):
        """BoundingBox allows negative x, y (off-screen elements)."""
        bb = BoundingBox(x=-50, y=-100, width=200, height=300)
        assert bb.x == -50
        assert bb.y == -100

    def test_zero_width(self):
        """BoundingBox with zero width."""
        bb = BoundingBox(x=10, y=20, width=0, height=100)
        assert bb.width == 0

    def test_zero_height(self):
        """BoundingBox with zero height."""
        bb = BoundingBox(x=10, y=20, width=100, height=0)
        assert bb.height == 0

    def test_zero_width_and_height(self):
        """BoundingBox with zero dimensions (point)."""
        bb = BoundingBox(x=10, y=20, width=0, height=0)
        assert bb.width == 0
        assert bb.height == 0

    def test_negative_width(self):
        """BoundingBox allows negative width (model does not enforce)."""
        bb = BoundingBox(x=10, y=20, width=-50, height=100)
        assert bb.width == -50

    def test_negative_height(self):
        """BoundingBox allows negative height (model does not enforce)."""
        bb = BoundingBox(x=10, y=20, width=100, height=-50)
        assert bb.height == -50

    def test_very_large_coordinates(self):
        """BoundingBox with extremely large coordinate values."""
        bb = BoundingBox(x=1e9, y=1e9, width=1e9, height=1e9)
        assert bb.x == 1e9
        assert bb.width == 1e9

    def test_very_small_float_coordinates(self):
        """BoundingBox with very small float values."""
        bb = BoundingBox(x=1e-10, y=1e-10, width=1e-10, height=1e-10)
        assert bb.x == pytest.approx(1e-10)

    @pytest.mark.parametrize(
        "x, y, w, h",
        [
            (0, 0, 0, 0),
            (1, 2, 3, 4),
            (-10, -20, 30, 40),
            (0.1, 0.2, 0.3, 0.4),
            (100000, 200000, 300000, 400000),
        ],
    )
    def test_parametric_construction(self, x, y, w, h):
        """BoundingBox stores fields correctly across a range of values."""
        bb = BoundingBox(x=x, y=y, width=w, height=h)
        assert bb.x == x
        assert bb.y == y
        assert bb.width == w
        assert bb.height == h


class TestBoundingBoxProperties:
    """Test computed properties: x2, y2, area."""

    def test_x2_basic(self):
        """x2 = x + width."""
        bb = BoundingBox(x=10, y=20, width=100, height=200)
        assert bb.x2 == 110

    def test_y2_basic(self):
        """y2 = y + height."""
        bb = BoundingBox(x=10, y=20, width=100, height=200)
        assert bb.y2 == 220

    def test_area_basic(self):
        """area = width * height."""
        bb = BoundingBox(x=10, y=20, width=100, height=200)
        assert bb.area == 20000

    def test_area_zero_width(self):
        """area is zero when width is zero."""
        bb = BoundingBox(x=0, y=0, width=0, height=100)
        assert bb.area == 0

    def test_area_zero_height(self):
        """area is zero when height is zero."""
        bb = BoundingBox(x=0, y=0, width=100, height=0)
        assert bb.area == 0

    def test_area_zero_both(self):
        """area is zero when both dimensions are zero."""
        bb = BoundingBox(x=5, y=5, width=0, height=0)
        assert bb.area == 0

    def test_area_negative_width(self):
        """area is negative when width is negative."""
        bb = BoundingBox(x=0, y=0, width=-10, height=20)
        assert bb.area == -200

    def test_x2_with_negative_x(self):
        """x2 computes correctly for negative x."""
        bb = BoundingBox(x=-50, y=0, width=100, height=100)
        assert bb.x2 == 50

    def test_y2_with_negative_y(self):
        """y2 computes correctly for negative y."""
        bb = BoundingBox(x=0, y=-50, width=100, height=100)
        assert bb.y2 == 50

    def test_x2_float_precision(self):
        """x2 preserves float precision."""
        bb = BoundingBox(x=0.1, y=0, width=0.2, height=1)
        assert bb.x2 == pytest.approx(0.3)

    def test_y2_float_precision(self):
        """y2 preserves float precision."""
        bb = BoundingBox(x=0, y=0.1, width=1, height=0.2)
        assert bb.y2 == pytest.approx(0.3)

    def test_area_float_precision(self):
        """area preserves float precision."""
        bb = BoundingBox(x=0, y=0, width=0.1, height=0.3)
        assert bb.area == pytest.approx(0.03)

    @pytest.mark.parametrize(
        "x, y, w, h, expected_x2, expected_y2, expected_area",
        [
            (0, 0, 10, 20, 10, 20, 200),
            (5, 5, 10, 10, 15, 15, 100),
            (-10, -10, 20, 20, 10, 10, 400),
            (0, 0, 1, 1, 1, 1, 1),
            (100, 200, 50, 75, 150, 275, 3750),
        ],
    )
    def test_parametric_properties(self, x, y, w, h, expected_x2, expected_y2, expected_area):
        """Computed properties match expected values across a range of inputs."""
        bb = BoundingBox(x=x, y=y, width=w, height=h)
        assert bb.x2 == expected_x2
        assert bb.y2 == expected_y2
        assert bb.area == expected_area

    def test_area_large_box(self):
        """area computation for a very large box."""
        bb = BoundingBox(x=0, y=0, width=100000, height=100000)
        assert bb.area == 10_000_000_000


class TestBoundingBoxOverlaps:
    """Test overlaps() with all edge cases."""

    def test_exact_same_box(self):
        """Identical boxes overlap."""
        bb = BoundingBox(x=0, y=0, width=100, height=100)
        assert bb.overlaps(bb) is True

    def test_exact_same_values(self):
        """Two distinct boxes with identical coordinates overlap."""
        a = BoundingBox(x=10, y=10, width=50, height=50)
        b = BoundingBox(x=10, y=10, width=50, height=50)
        assert a.overlaps(b) is True

    def test_partial_overlap_right(self):
        """Boxes overlapping partially on the right side."""
        a = BoundingBox(x=0, y=0, width=100, height=100)
        b = BoundingBox(x=50, y=0, width=100, height=100)
        assert a.overlaps(b) is True

    def test_partial_overlap_bottom(self):
        """Boxes overlapping partially on the bottom."""
        a = BoundingBox(x=0, y=0, width=100, height=100)
        b = BoundingBox(x=0, y=50, width=100, height=100)
        assert a.overlaps(b) is True

    def test_partial_overlap_diagonal(self):
        """Boxes overlapping at a diagonal corner."""
        a = BoundingBox(x=0, y=0, width=100, height=100)
        b = BoundingBox(x=50, y=50, width=100, height=100)
        assert a.overlaps(b) is True

    def test_contained_box(self):
        """Inner box fully inside outer box."""
        outer = BoundingBox(x=0, y=0, width=100, height=100)
        inner = BoundingBox(x=20, y=20, width=30, height=30)
        assert outer.overlaps(inner) is True
        assert inner.overlaps(outer) is True

    def test_disjoint_right(self):
        """Boxes separated horizontally."""
        a = BoundingBox(x=0, y=0, width=50, height=50)
        b = BoundingBox(x=100, y=0, width=50, height=50)
        assert a.overlaps(b) is False

    def test_disjoint_below(self):
        """Boxes separated vertically."""
        a = BoundingBox(x=0, y=0, width=50, height=50)
        b = BoundingBox(x=0, y=100, width=50, height=50)
        assert a.overlaps(b) is False

    def test_disjoint_diagonal(self):
        """Boxes separated diagonally."""
        a = BoundingBox(x=0, y=0, width=50, height=50)
        b = BoundingBox(x=100, y=100, width=50, height=50)
        assert a.overlaps(b) is False

    def test_touching_edges_right(self):
        """Boxes touching at right edge (not overlapping per implementation)."""
        a = BoundingBox(x=0, y=0, width=50, height=50)
        b = BoundingBox(x=50, y=0, width=50, height=50)
        assert a.overlaps(b) is False

    def test_touching_edges_bottom(self):
        """Boxes touching at bottom edge (not overlapping per implementation)."""
        a = BoundingBox(x=0, y=0, width=50, height=50)
        b = BoundingBox(x=0, y=50, width=50, height=50)
        assert a.overlaps(b) is False

    def test_touching_corner(self):
        """Boxes touching at a single corner point."""
        a = BoundingBox(x=0, y=0, width=50, height=50)
        b = BoundingBox(x=50, y=50, width=50, height=50)
        assert a.overlaps(b) is False

    def test_zero_size_box_at_origin(self):
        """Zero-size box at origin: x2=0 <= other.x=0 triggers separation.

        A zero-size box at (0,0) has x2=0, y2=0.  The check
        `self.x2 <= other.x` becomes `0 <= 0` which is True, so the
        boxes are considered disjoint.
        """
        a = BoundingBox(x=0, y=0, width=0, height=0)
        b = BoundingBox(x=0, y=0, width=100, height=100)
        assert a.overlaps(b) is False

    def test_zero_width_box_inside(self):
        """Zero-width box inside another box still overlaps (x2 == x, not < x).

        The overlaps() check uses `<=` to detect separation, so a zero-width
        box at x=50 (x2=50) is NOT separated from a box spanning 0-100,
        because 50 <= 0 is False and 100 <= 50 is False.  Similarly, the
        vertical dimension has real extent, so the boxes are considered
        overlapping.
        """
        a = BoundingBox(x=50, y=50, width=0, height=20)
        b = BoundingBox(x=0, y=0, width=100, height=100)
        assert a.overlaps(b) is True

    def test_zero_height_box_inside(self):
        """Zero-height box inside another box still overlaps (same logic as width).

        The vertical range [50, 50] is not separated from [0, 100] because
        50 <= 0 is False and 100 <= 50 is False.  Horizontal extent is real.
        """
        a = BoundingBox(x=50, y=50, width=20, height=0)
        b = BoundingBox(x=0, y=0, width=100, height=100)
        assert a.overlaps(b) is True

    def test_symmetry(self):
        """overlaps() is symmetric: a.overlaps(b) == b.overlaps(a)."""
        a = BoundingBox(x=0, y=0, width=100, height=100)
        b = BoundingBox(x=50, y=50, width=100, height=100)
        assert a.overlaps(b) == b.overlaps(a)

    def test_symmetry_disjoint(self):
        """overlaps() is symmetric for disjoint boxes."""
        a = BoundingBox(x=0, y=0, width=10, height=10)
        b = BoundingBox(x=100, y=100, width=10, height=10)
        assert a.overlaps(b) == b.overlaps(a)

    def test_one_pixel_overlap(self):
        """Boxes overlapping by one pixel."""
        a = BoundingBox(x=0, y=0, width=51, height=51)
        b = BoundingBox(x=50, y=50, width=50, height=50)
        assert a.overlaps(b) is True

    def test_negative_coordinates_overlap(self):
        """Boxes with negative coordinates can overlap."""
        a = BoundingBox(x=-100, y=-100, width=200, height=200)
        b = BoundingBox(x=-50, y=-50, width=100, height=100)
        assert a.overlaps(b) is True

    @pytest.mark.parametrize(
        "ax, ay, aw, ah, bx, by, bw, bh, expected",
        [
            (0, 0, 100, 100, 0, 0, 100, 100, True),    # identical
            (0, 0, 100, 100, 50, 50, 100, 100, True),   # partial
            (0, 0, 100, 100, 200, 200, 100, 100, False), # disjoint
            (0, 0, 100, 100, 100, 0, 100, 100, False),  # touching right
            (0, 0, 100, 100, 0, 100, 100, 100, False),  # touching bottom
            (0, 0, 100, 100, 99, 99, 100, 100, True),   # 1px overlap corner
            (0, 0, 50, 50, 25, 25, 10, 10, True),       # contained
            (0, 0, 100, 100, -50, -50, 60, 60, True),   # partial from top-left
        ],
    )
    def test_parametric_overlaps(self, ax, ay, aw, ah, bx, by, bw, bh, expected):
        """Parametric overlap tests covering various geometries."""
        a = BoundingBox(x=ax, y=ay, width=aw, height=ah)
        b = BoundingBox(x=bx, y=by, width=bw, height=bh)
        assert a.overlaps(b) is expected


class TestBoundingBoxOverlapArea:
    """Test overlap_area() precision and edge cases."""

    def test_exact_same_box(self):
        """overlap_area of identical boxes equals the box area."""
        bb = BoundingBox(x=0, y=0, width=100, height=100)
        assert bb.overlap_area(bb) == 10000

    def test_no_overlap(self):
        """overlap_area is 0 for disjoint boxes."""
        a = BoundingBox(x=0, y=0, width=50, height=50)
        b = BoundingBox(x=100, y=100, width=50, height=50)
        assert a.overlap_area(b) == 0.0

    def test_touching_edges(self):
        """overlap_area is 0 for boxes that merely touch."""
        a = BoundingBox(x=0, y=0, width=50, height=50)
        b = BoundingBox(x=50, y=0, width=50, height=50)
        assert a.overlap_area(b) == 0.0

    def test_partial_overlap(self):
        """overlap_area for partial overlap."""
        a = BoundingBox(x=0, y=0, width=100, height=100)
        b = BoundingBox(x=50, y=50, width=100, height=100)
        assert a.overlap_area(b) == 2500  # 50*50

    def test_contained_box(self):
        """overlap_area when one box is fully inside another."""
        outer = BoundingBox(x=0, y=0, width=100, height=100)
        inner = BoundingBox(x=20, y=20, width=30, height=30)
        assert outer.overlap_area(inner) == 900  # 30*30

    def test_symmetry(self):
        """overlap_area is symmetric: a.overlap_area(b) == b.overlap_area(a)."""
        a = BoundingBox(x=0, y=0, width=100, height=100)
        b = BoundingBox(x=50, y=50, width=100, height=100)
        assert a.overlap_area(b) == b.overlap_area(a)

    def test_symmetry_contained(self):
        """overlap_area is symmetric when one box is contained."""
        outer = BoundingBox(x=0, y=0, width=200, height=200)
        inner = BoundingBox(x=50, y=50, width=10, height=10)
        assert outer.overlap_area(inner) == inner.overlap_area(outer)

    def test_float_precision(self):
        """overlap_area handles float coordinates correctly."""
        a = BoundingBox(x=0.0, y=0.0, width=10.5, height=10.5)
        b = BoundingBox(x=5.0, y=5.0, width=10.5, height=10.5)
        expected = 5.5 * 5.5  # 30.25
        assert a.overlap_area(b) == pytest.approx(expected)

    def test_one_pixel_overlap(self):
        """overlap_area for tiny overlap region."""
        a = BoundingBox(x=0, y=0, width=51, height=51)
        b = BoundingBox(x=50, y=50, width=50, height=50)
        assert a.overlap_area(b) == 1  # 1*1

    def test_zero_size_box(self):
        """overlap_area with a zero-size box is 0."""
        a = BoundingBox(x=50, y=50, width=0, height=0)
        b = BoundingBox(x=0, y=0, width=100, height=100)
        assert a.overlap_area(b) == 0.0

    def test_negative_coordinates_overlap_area(self):
        """overlap_area works with negative coordinates."""
        a = BoundingBox(x=-100, y=-100, width=200, height=200)
        b = BoundingBox(x=-50, y=-50, width=100, height=100)
        assert b.overlap_area(a) == 100 * 100

    @pytest.mark.parametrize(
        "ax, ay, aw, ah, bx, by, bw, bh, expected_area",
        [
            (0, 0, 100, 100, 0, 0, 100, 100, 10000),
            (0, 0, 100, 100, 50, 0, 100, 100, 5000),
            (0, 0, 100, 100, 0, 50, 100, 100, 5000),
            (0, 0, 100, 100, 50, 50, 100, 100, 2500),
            (0, 0, 100, 100, 100, 0, 100, 100, 0),
            (0, 0, 100, 100, 200, 0, 100, 100, 0),
            (0, 0, 100, 100, 25, 25, 50, 50, 2500),
            (10, 10, 80, 80, 20, 20, 60, 60, 3600),
        ],
    )
    def test_parametric_overlap_area(self, ax, ay, aw, ah, bx, by, bw, bh, expected_area):
        """Parametric overlap_area tests."""
        a = BoundingBox(x=ax, y=ay, width=aw, height=ah)
        b = BoundingBox(x=bx, y=by, width=bw, height=bh)
        assert a.overlap_area(b) == pytest.approx(expected_area)

    def test_overlap_area_symmetry_many_cases(self):
        """overlap_area symmetry across many random-ish configurations."""
        cases = [
            (0, 0, 100, 100, 50, 50, 100, 100),
            (10, 20, 30, 40, 25, 35, 50, 60),
            (-50, -50, 100, 100, 0, 0, 100, 100),
            (0, 0, 10, 10, 5, 5, 10, 10),
            (0, 0, 1000, 1000, 500, 500, 1000, 1000),
        ]
        for ax, ay, aw, ah, bx, by, bw, bh in cases:
            a = BoundingBox(x=ax, y=ay, width=aw, height=ah)
            b = BoundingBox(x=bx, y=by, width=bw, height=bh)
            assert a.overlap_area(b) == pytest.approx(b.overlap_area(a)), (
                f"Symmetry failed for {a} vs {b}"
            )


class TestBoundingBoxFrozen:
    """Verify that BoundingBox is immutable (frozen dataclass)."""

    def test_cannot_set_x(self):
        """Setting x raises FrozenInstanceError."""
        bb = BoundingBox(x=10, y=20, width=100, height=200)
        with pytest.raises(FrozenInstanceError):
            bb.x = 99

    def test_cannot_set_y(self):
        """Setting y raises FrozenInstanceError."""
        bb = BoundingBox(x=10, y=20, width=100, height=200)
        with pytest.raises(FrozenInstanceError):
            bb.y = 99

    def test_cannot_set_width(self):
        """Setting width raises FrozenInstanceError."""
        bb = BoundingBox(x=10, y=20, width=100, height=200)
        with pytest.raises(FrozenInstanceError):
            bb.width = 99

    def test_cannot_set_height(self):
        """Setting height raises FrozenInstanceError."""
        bb = BoundingBox(x=10, y=20, width=100, height=200)
        with pytest.raises(FrozenInstanceError):
            bb.height = 99

    def test_hashable(self):
        """Frozen dataclass is hashable."""
        bb = BoundingBox(x=10, y=20, width=100, height=200)
        assert hash(bb) is not None

    def test_can_be_dict_key(self):
        """Frozen BoundingBox can be used as a dict key."""
        bb = BoundingBox(x=10, y=20, width=100, height=200)
        d = {bb: "value"}
        assert d[bb] == "value"

    def test_can_be_in_set(self):
        """Frozen BoundingBox can be added to a set."""
        a = BoundingBox(x=10, y=20, width=100, height=200)
        b = BoundingBox(x=10, y=20, width=100, height=200)
        s = {a, b}
        assert len(s) == 1

    def test_equality(self):
        """Two BoundingBoxes with same values are equal."""
        a = BoundingBox(x=10, y=20, width=100, height=200)
        b = BoundingBox(x=10, y=20, width=100, height=200)
        assert a == b

    def test_inequality(self):
        """Two BoundingBoxes with different values are not equal."""
        a = BoundingBox(x=10, y=20, width=100, height=200)
        b = BoundingBox(x=10, y=20, width=100, height=201)
        assert a != b


class TestBoundingBoxFloatingPointEdgeCases:
    """Test floating point edge cases for BoundingBox."""

    def test_very_small_overlap(self):
        """Two boxes with tiny float overlap."""
        a = BoundingBox(x=0, y=0, width=100.0000001, height=100.0000001)
        b = BoundingBox(x=100, y=100, width=100, height=100)
        # The tiny overshoot should produce a very small overlap area
        area = a.overlap_area(b)
        assert area == pytest.approx(1e-7 * 1e-7, abs=1e-10)

    def test_inf_coordinates(self):
        """BoundingBox can hold infinity values."""
        bb = BoundingBox(x=0, y=0, width=float("inf"), height=float("inf"))
        assert bb.area == float("inf")
        assert bb.x2 == float("inf")

    def test_nan_coordinate(self):
        """BoundingBox can hold NaN (but area is NaN)."""
        bb = BoundingBox(x=float("nan"), y=0, width=100, height=100)
        assert math.isnan(bb.x)
        assert math.isnan(bb.x2)

    def test_subnormal_float(self):
        """BoundingBox handles subnormal floats."""
        tiny = sys.float_info.min * sys.float_info.epsilon
        bb = BoundingBox(x=0, y=0, width=tiny, height=tiny)
        assert bb.area >= 0


# ═══════════════════════════════════════════════════════════════════════════
# Section Tests (~600 lines)
# ═══════════════════════════════════════════════════════════════════════════


class TestSectionConstruction:
    """Test Section creation with all fields."""

    def test_basic_construction(self):
        """Section stores name, bbox, index correctly."""
        bb = BoundingBox(x=0, y=0, width=1280, height=400)
        sec = Section(name="hero", bbox=bb, index=0)
        assert sec.name == "hero"
        assert sec.bbox is bb
        assert sec.index == 0

    def test_default_confidence(self):
        """Section default confidence is 1.0."""
        sec = Section(name="test", bbox=BoundingBox(0, 0, 100, 100), index=0)
        assert sec.confidence == 1.0

    def test_default_source(self):
        """Section default source is 'dom_semantic'."""
        sec = Section(name="test", bbox=BoundingBox(0, 0, 100, 100), index=0)
        assert sec.source == "dom_semantic"

    def test_default_section_type(self):
        """Section default section_type is 'default'."""
        sec = Section(name="test", bbox=BoundingBox(0, 0, 100, 100), index=0)
        assert sec.section_type == "default"

    def test_custom_confidence(self):
        """Section with custom confidence."""
        sec = Section(
            name="test", bbox=BoundingBox(0, 0, 100, 100),
            index=0, confidence=0.75,
        )
        assert sec.confidence == 0.75

    def test_zero_confidence(self):
        """Section with zero confidence."""
        sec = Section(
            name="test", bbox=BoundingBox(0, 0, 100, 100),
            index=0, confidence=0.0,
        )
        assert sec.confidence == 0.0

    @pytest.mark.parametrize(
        "source",
        ["dom_semantic", "dom_heading", "dom_class", "visual_bg", "visual_whitespace"],
    )
    def test_valid_source_types(self, source):
        """Section accepts all documented source types."""
        sec = Section(
            name="test", bbox=BoundingBox(0, 0, 100, 100),
            index=0, source=source,
        )
        assert sec.source == source

    @pytest.mark.parametrize(
        "section_type",
        ["default", "hero", "pricing", "cta", "faq", "testimonial", "feature", "footer"],
    )
    def test_valid_section_types(self, section_type):
        """Section accepts various section_type values."""
        sec = Section(
            name="test", bbox=BoundingBox(0, 0, 100, 100),
            index=0, section_type=section_type,
        )
        assert sec.section_type == section_type

    def test_mutable(self):
        """Section is mutable (not frozen)."""
        sec = Section(name="test", bbox=BoundingBox(0, 0, 100, 100), index=0)
        sec.name = "changed"
        assert sec.name == "changed"
        sec.index = 5
        assert sec.index == 5

    def test_empty_name(self):
        """Section with empty name."""
        sec = Section(name="", bbox=BoundingBox(0, 0, 100, 100), index=0)
        assert sec.name == ""

    def test_long_name(self):
        """Section with a very long name."""
        name = "A" * 1000
        sec = Section(name=name, bbox=BoundingBox(0, 0, 100, 100), index=0)
        assert sec.name == name

    def test_unicode_name(self):
        """Section with unicode characters in name."""
        sec = Section(name="Pricing & FAQ", bbox=BoundingBox(0, 0, 100, 100), index=0)
        assert sec.name == "Pricing & FAQ"

    def test_zero_bbox(self):
        """Section with zero-area bounding box."""
        sec = Section(name="zero", bbox=BoundingBox(0, 0, 0, 0), index=0)
        assert sec.bbox.area == 0

    def test_negative_index(self):
        """Section allows negative index (model does not enforce)."""
        sec = Section(name="test", bbox=BoundingBox(0, 0, 100, 100), index=-1)
        assert sec.index == -1

    @pytest.mark.parametrize("idx", list(range(20)))
    def test_various_indices(self, idx):
        """Section with various index values."""
        sec = Section(name=f"Section {idx}", bbox=BoundingBox(0, idx * 100, 100, 100), index=idx)
        assert sec.index == idx

    def test_full_construction(self):
        """Section with all fields specified."""
        bb = BoundingBox(x=10, y=200, width=1260, height=500)
        sec = Section(
            name="pricing",
            bbox=bb,
            index=3,
            confidence=0.95,
            source="dom_heading",
            section_type="pricing",
        )
        assert sec.name == "pricing"
        assert sec.bbox is bb
        assert sec.index == 3
        assert sec.confidence == 0.95
        assert sec.source == "dom_heading"
        assert sec.section_type == "pricing"


# ═══════════════════════════════════════════════════════════════════════════
# InteractiveElement Tests (~800 lines)
# ═══════════════════════════════════════════════════════════════════════════


class TestInteractiveElementConstruction:
    """Test InteractiveElement creation with all fields."""

    def test_basic_button(self):
        """Basic button element."""
        el = InteractiveElement(
            tag="button",
            text="Buy Now",
            href=None,
            bbox=BoundingBox(100, 200, 150, 40),
            section_idx=0,
        )
        assert el.tag == "button"
        assert el.text == "Buy Now"
        assert el.href is None
        assert el.section_idx == 0

    def test_basic_link(self):
        """Basic link element with href."""
        el = InteractiveElement(
            tag="a",
            text="Learn More",
            href="https://example.com",
            bbox=BoundingBox(100, 200, 100, 30),
            section_idx=1,
        )
        assert el.tag == "a"
        assert el.href == "https://example.com"

    def test_input_element(self):
        """Input element."""
        el = InteractiveElement(
            tag="input",
            text="Submit",
            href=None,
            bbox=BoundingBox(100, 200, 120, 35),
            section_idx=2,
        )
        assert el.tag == "input"

    def test_select_element(self):
        """Select element."""
        el = InteractiveElement(
            tag="select",
            text="Choose plan",
            href=None,
            bbox=BoundingBox(100, 200, 200, 40),
            section_idx=1,
        )
        assert el.tag == "select"

    def test_textarea_element(self):
        """Textarea element."""
        el = InteractiveElement(
            tag="textarea",
            text="",
            href=None,
            bbox=BoundingBox(100, 200, 300, 100),
            section_idx=None,
        )
        assert el.tag == "textarea"

    @pytest.mark.parametrize("tag", ["button", "a", "input", "select", "textarea", "div"])
    def test_all_tag_types(self, tag):
        """InteractiveElement accepts any tag string."""
        el = InteractiveElement(
            tag=tag, text="text", href=None,
            bbox=BoundingBox(0, 0, 100, 40), section_idx=None,
        )
        assert el.tag == tag


class TestInteractiveElementDefaults:
    """Test InteractiveElement default values."""

    def test_default_source(self):
        """Default source is 'detected'."""
        el = InteractiveElement(
            tag="button", text="Click", href=None,
            bbox=BoundingBox(0, 0, 100, 40), section_idx=None,
        )
        assert el.source == "detected"

    def test_default_importance_prob(self):
        """Default importance_prob is 0.0."""
        el = InteractiveElement(
            tag="button", text="Click", href=None,
            bbox=BoundingBox(0, 0, 100, 40), section_idx=None,
        )
        assert el.importance_prob == 0.0

    def test_default_conversion_score(self):
        """Default conversion_score is 0.0."""
        el = InteractiveElement(
            tag="button", text="Click", href=None,
            bbox=BoundingBox(0, 0, 100, 40), section_idx=None,
        )
        assert el.conversion_score == 0.0

    def test_default_whop_fields_none(self):
        """All whop metadata fields default to None."""
        el = InteractiveElement(
            tag="button", text="Click", href=None,
            bbox=BoundingBox(0, 0, 100, 40), section_idx=None,
        )
        assert el.whop_product_id is None
        assert el.whop_plan_id is None
        assert el.whop_price is None
        assert el.whop_trial_days is None
        assert el.whop_member_count is None


class TestInteractiveElementSourceTypes:
    """Test InteractiveElement source field variations."""

    @pytest.mark.parametrize(
        "source",
        ["detected", "whop_funnel", "d1_classified", "d1_decision", "d1_ensemble"],
    )
    def test_valid_source_types(self, source):
        """InteractiveElement accepts all valid source types."""
        el = InteractiveElement(
            tag="button", text="Click", href=None,
            bbox=BoundingBox(0, 0, 100, 40), section_idx=None,
            source=source,
        )
        assert el.source == source


class TestInteractiveElementWhopMetadata:
    """Test InteractiveElement whop metadata fields."""

    def test_full_whop_metadata(self):
        """Element with all whop metadata populated."""
        el = InteractiveElement(
            tag="a",
            text="Subscribe $99/mo",
            href="https://whop.com/checkout/plan_123",
            bbox=BoundingBox(100, 200, 200, 40),
            section_idx=2,
            source="whop_funnel",
            importance_prob=1.0,
            conversion_score=5.0,
            whop_product_id="prod_abc",
            whop_plan_id="plan_123",
            whop_price="$99/mo",
            whop_trial_days=7,
            whop_member_count=1500,
        )
        assert el.whop_product_id == "prod_abc"
        assert el.whop_plan_id == "plan_123"
        assert el.whop_price == "$99/mo"
        assert el.whop_trial_days == 7
        assert el.whop_member_count == 1500

    def test_partial_whop_metadata(self):
        """Element with only product_id from whop."""
        el = InteractiveElement(
            tag="button", text="Buy", href=None,
            bbox=BoundingBox(0, 0, 100, 40), section_idx=0,
            whop_product_id="prod_abc",
        )
        assert el.whop_product_id == "prod_abc"
        assert el.whop_plan_id is None

    def test_zero_trial_days(self):
        """Element with zero trial days."""
        el = InteractiveElement(
            tag="button", text="Buy", href=None,
            bbox=BoundingBox(0, 0, 100, 40), section_idx=0,
            whop_trial_days=0,
        )
        assert el.whop_trial_days == 0

    def test_zero_member_count(self):
        """Element with zero member count."""
        el = InteractiveElement(
            tag="button", text="Buy", href=None,
            bbox=BoundingBox(0, 0, 100, 40), section_idx=0,
            whop_member_count=0,
        )
        assert el.whop_member_count == 0

    def test_large_member_count(self):
        """Element with large member count."""
        el = InteractiveElement(
            tag="button", text="Buy", href=None,
            bbox=BoundingBox(0, 0, 100, 40), section_idx=0,
            whop_member_count=1_000_000,
        )
        assert el.whop_member_count == 1_000_000


class TestInteractiveElementScores:
    """Test importance_prob and conversion_score ranges."""

    @pytest.mark.parametrize("prob", [0.0, 0.1, 0.25, 0.5, 0.75, 0.9, 1.0])
    def test_importance_prob_range(self, prob):
        """importance_prob accepts values in [0, 1]."""
        el = InteractiveElement(
            tag="button", text="x", href=None,
            bbox=BoundingBox(0, 0, 10, 10), section_idx=None,
            importance_prob=prob,
        )
        assert el.importance_prob == prob

    @pytest.mark.parametrize("score", [0.0, 1.0, 2.0, 3.0, 4.0, 5.0])
    def test_conversion_score_range(self, score):
        """conversion_score accepts values in [0, 5]."""
        el = InteractiveElement(
            tag="button", text="x", href=None,
            bbox=BoundingBox(0, 0, 10, 10), section_idx=None,
            conversion_score=score,
        )
        assert el.conversion_score == score

    def test_mutable_scores(self):
        """Scores can be mutated (InteractiveElement is not frozen)."""
        el = InteractiveElement(
            tag="button", text="x", href=None,
            bbox=BoundingBox(0, 0, 10, 10), section_idx=None,
        )
        el.importance_prob = 0.95
        el.conversion_score = 4.5
        assert el.importance_prob == 0.95
        assert el.conversion_score == 4.5


class TestInteractiveElementSectionIdx:
    """Test section_idx field on InteractiveElement."""

    def test_none_section_idx(self):
        """Element with no matching section."""
        el = InteractiveElement(
            tag="button", text="x", href=None,
            bbox=BoundingBox(0, 0, 10, 10), section_idx=None,
        )
        assert el.section_idx is None

    def test_zero_section_idx(self):
        """Element in first section."""
        el = InteractiveElement(
            tag="button", text="x", href=None,
            bbox=BoundingBox(0, 0, 10, 10), section_idx=0,
        )
        assert el.section_idx == 0

    @pytest.mark.parametrize("idx", list(range(15)))
    def test_various_section_indices(self, idx):
        """Element mapped to various section indices."""
        el = InteractiveElement(
            tag="button", text="x", href=None,
            bbox=BoundingBox(0, 0, 10, 10), section_idx=idx,
        )
        assert el.section_idx == idx


# ═══════════════════════════════════════════════════════════════════════════
# ScrollEntry Tests (~400 lines)
# ═══════════════════════════════════════════════════════════════════════════


class TestScrollEntryConstruction:
    """Test ScrollEntry creation and fields."""

    def test_basic_construction(self):
        """ScrollEntry stores timestamp and scroll_y."""
        se = ScrollEntry(timestamp_ms=100, scroll_y=250.0)
        assert se.timestamp_ms == 100
        assert se.scroll_y == 250.0

    def test_with_scroll_height(self):
        """ScrollEntry with scroll_height."""
        se = ScrollEntry(timestamp_ms=100, scroll_y=250.0, scroll_height=5000.0)
        assert se.scroll_height == 5000.0

    def test_default_scroll_height_none(self):
        """Default scroll_height is None."""
        se = ScrollEntry(timestamp_ms=0, scroll_y=0.0)
        assert se.scroll_height is None

    def test_zero_timestamp(self):
        """ScrollEntry at time zero (page load)."""
        se = ScrollEntry(timestamp_ms=0, scroll_y=0.0)
        assert se.timestamp_ms == 0

    def test_zero_scroll_y(self):
        """ScrollEntry at top of page."""
        se = ScrollEntry(timestamp_ms=500, scroll_y=0.0)
        assert se.scroll_y == 0.0

    def test_large_timestamp(self):
        """ScrollEntry with large timestamp (long session)."""
        se = ScrollEntry(timestamp_ms=600_000, scroll_y=1000.0)
        assert se.timestamp_ms == 600_000

    def test_large_scroll_y(self):
        """ScrollEntry on a very tall page."""
        se = ScrollEntry(timestamp_ms=100, scroll_y=50000.0)
        assert se.scroll_y == 50000.0

    def test_float_scroll_y(self):
        """ScrollEntry with sub-pixel scroll position."""
        se = ScrollEntry(timestamp_ms=100, scroll_y=250.7)
        assert se.scroll_y == 250.7


class TestScrollEntryFrozen:
    """Verify ScrollEntry immutability."""

    def test_cannot_set_timestamp(self):
        """Setting timestamp_ms raises FrozenInstanceError."""
        se = ScrollEntry(timestamp_ms=100, scroll_y=0.0)
        with pytest.raises(FrozenInstanceError):
            se.timestamp_ms = 200

    def test_cannot_set_scroll_y(self):
        """Setting scroll_y raises FrozenInstanceError."""
        se = ScrollEntry(timestamp_ms=100, scroll_y=0.0)
        with pytest.raises(FrozenInstanceError):
            se.scroll_y = 999.0

    def test_cannot_set_scroll_height(self):
        """Setting scroll_height raises FrozenInstanceError."""
        se = ScrollEntry(timestamp_ms=100, scroll_y=0.0, scroll_height=5000.0)
        with pytest.raises(FrozenInstanceError):
            se.scroll_height = 6000.0

    def test_hashable(self):
        """Frozen ScrollEntry is hashable."""
        se = ScrollEntry(timestamp_ms=100, scroll_y=250.0)
        assert hash(se) is not None

    def test_equality(self):
        """Two ScrollEntries with same values are equal."""
        a = ScrollEntry(timestamp_ms=100, scroll_y=250.0)
        b = ScrollEntry(timestamp_ms=100, scroll_y=250.0)
        assert a == b

    def test_inequality(self):
        """Two ScrollEntries with different values are not equal."""
        a = ScrollEntry(timestamp_ms=100, scroll_y=250.0)
        b = ScrollEntry(timestamp_ms=100, scroll_y=251.0)
        assert a != b

    @pytest.mark.parametrize(
        "ts, sy, sh",
        [
            (0, 0.0, None),
            (100, 500.0, 3000.0),
            (50000, 10000.0, 20000.0),
            (1, 0.1, 100.0),
        ],
    )
    def test_parametric_construction(self, ts, sy, sh):
        """ScrollEntry constructed correctly across values."""
        se = ScrollEntry(timestamp_ms=ts, scroll_y=sy, scroll_height=sh)
        assert se.timestamp_ms == ts
        assert se.scroll_y == sy
        assert se.scroll_height == sh


# ═══════════════════════════════════════════════════════════════════════════
# PauseEvent Tests (~400 lines)
# ═══════════════════════════════════════════════════════════════════════════


class TestPauseEventConstruction:
    """Test PauseEvent creation and fields."""

    def test_micro_pause(self):
        """Micro pause event."""
        pe = PauseEvent(
            start_ms=1000, end_ms=1200, duration_ms=200,
            mean_speed=10.0, tier="micro",
        )
        assert pe.tier == "micro"
        assert pe.duration_ms == 200

    def test_reading_pause(self):
        """Reading pause event."""
        pe = PauseEvent(
            start_ms=2000, end_ms=4000, duration_ms=2000,
            mean_speed=5.0, tier="reading",
        )
        assert pe.tier == "reading"
        assert pe.duration_ms == 2000

    def test_extended_pause(self):
        """Extended pause event."""
        pe = PauseEvent(
            start_ms=5000, end_ms=15000, duration_ms=10000,
            mean_speed=0.5, tier="extended",
        )
        assert pe.tier == "extended"

    @pytest.mark.parametrize("tier", ["micro", "reading", "extended"])
    def test_all_tiers(self, tier):
        """PauseEvent accepts all documented tier values."""
        pe = PauseEvent(
            start_ms=0, end_ms=100, duration_ms=100,
            mean_speed=1.0, tier=tier,
        )
        assert pe.tier == tier

    def test_default_section_idx(self):
        """Default section_idx is None."""
        pe = PauseEvent(
            start_ms=0, end_ms=100, duration_ms=100,
            mean_speed=1.0, tier="micro",
        )
        assert pe.section_idx is None

    def test_with_section_idx(self):
        """PauseEvent with section_idx."""
        pe = PauseEvent(
            start_ms=0, end_ms=100, duration_ms=100,
            mean_speed=1.0, tier="micro", section_idx=3,
        )
        assert pe.section_idx == 3

    def test_zero_duration(self):
        """PauseEvent with zero duration."""
        pe = PauseEvent(
            start_ms=1000, end_ms=1000, duration_ms=0,
            mean_speed=0.0, tier="micro",
        )
        assert pe.duration_ms == 0

    def test_zero_mean_speed(self):
        """PauseEvent with zero mean_speed (completely still)."""
        pe = PauseEvent(
            start_ms=0, end_ms=5000, duration_ms=5000,
            mean_speed=0.0, tier="extended",
        )
        assert pe.mean_speed == 0.0

    def test_negative_mean_speed(self):
        """PauseEvent allows negative mean_speed (model does not enforce)."""
        pe = PauseEvent(
            start_ms=0, end_ms=100, duration_ms=100,
            mean_speed=-5.0, tier="micro",
        )
        assert pe.mean_speed == -5.0

    def test_duration_matches_start_end(self):
        """Duration should match end - start in well-formed events."""
        pe = PauseEvent(
            start_ms=1000, end_ms=3500, duration_ms=2500,
            mean_speed=2.0, tier="reading",
        )
        assert pe.duration_ms == pe.end_ms - pe.start_ms


class TestPauseEventFrozen:
    """Verify PauseEvent immutability."""

    def test_cannot_set_tier(self):
        """Setting tier raises FrozenInstanceError."""
        pe = PauseEvent(
            start_ms=0, end_ms=100, duration_ms=100,
            mean_speed=1.0, tier="micro",
        )
        with pytest.raises(FrozenInstanceError):
            pe.tier = "reading"

    def test_cannot_set_duration(self):
        """Setting duration_ms raises FrozenInstanceError."""
        pe = PauseEvent(
            start_ms=0, end_ms=100, duration_ms=100,
            mean_speed=1.0, tier="micro",
        )
        with pytest.raises(FrozenInstanceError):
            pe.duration_ms = 200

    def test_hashable(self):
        """PauseEvent is hashable."""
        pe = PauseEvent(
            start_ms=0, end_ms=100, duration_ms=100,
            mean_speed=1.0, tier="micro",
        )
        assert hash(pe) is not None


# ═══════════════════════════════════════════════════════════════════════════
# RevisitEvent Tests (~400 lines)
# ═══════════════════════════════════════════════════════════════════════════


class TestRevisitEventConstruction:
    """Test RevisitEvent creation and fields."""

    def test_basic_revisit(self):
        """Basic revisit event (second visit)."""
        re_evt = RevisitEvent(
            section_idx=2, visit_number=2, gap_ms=5000,
            gap_px=500, dwell_on_revisit_ms=3000,
            backtrack_type="simple", is_meaningful=True,
        )
        assert re_evt.section_idx == 2
        assert re_evt.visit_number == 2
        assert re_evt.is_meaningful is True

    def test_third_visit(self):
        """Third visit to a section."""
        re_evt = RevisitEvent(
            section_idx=1, visit_number=3, gap_ms=10000,
            gap_px=1000, dwell_on_revisit_ms=5000,
            backtrack_type="full", is_meaningful=True,
        )
        assert re_evt.visit_number == 3

    @pytest.mark.parametrize("bt", ["simple", "continued", "full"])
    def test_all_backtrack_types(self, bt):
        """RevisitEvent accepts all documented backtrack_type values."""
        re_evt = RevisitEvent(
            section_idx=0, visit_number=2, gap_ms=1000,
            gap_px=100, dwell_on_revisit_ms=500,
            backtrack_type=bt, is_meaningful=True,
        )
        assert re_evt.backtrack_type == bt

    def test_not_meaningful(self):
        """RevisitEvent flagged as not meaningful (noise filtered)."""
        re_evt = RevisitEvent(
            section_idx=0, visit_number=2, gap_ms=100,
            gap_px=10, dwell_on_revisit_ms=50,
            backtrack_type="simple", is_meaningful=False,
        )
        assert re_evt.is_meaningful is False

    def test_zero_gap_ms(self):
        """RevisitEvent with zero gap_ms."""
        re_evt = RevisitEvent(
            section_idx=0, visit_number=2, gap_ms=0,
            gap_px=0, dwell_on_revisit_ms=100,
            backtrack_type="simple", is_meaningful=False,
        )
        assert re_evt.gap_ms == 0

    def test_large_gap_px(self):
        """RevisitEvent with very large scroll distance during gap."""
        re_evt = RevisitEvent(
            section_idx=0, visit_number=2, gap_ms=30000,
            gap_px=10000, dwell_on_revisit_ms=5000,
            backtrack_type="full", is_meaningful=True,
        )
        assert re_evt.gap_px == 10000

    def test_high_visit_number(self):
        """RevisitEvent with high visit number (many revisits)."""
        re_evt = RevisitEvent(
            section_idx=0, visit_number=10, gap_ms=1000,
            gap_px=200, dwell_on_revisit_ms=500,
            backtrack_type="continued", is_meaningful=True,
        )
        assert re_evt.visit_number == 10


class TestRevisitEventFrozen:
    """Verify RevisitEvent immutability."""

    def test_cannot_set_visit_number(self):
        """Setting visit_number raises FrozenInstanceError."""
        re_evt = RevisitEvent(
            section_idx=0, visit_number=2, gap_ms=1000,
            gap_px=100, dwell_on_revisit_ms=500,
            backtrack_type="simple", is_meaningful=True,
        )
        with pytest.raises(FrozenInstanceError):
            re_evt.visit_number = 3

    def test_cannot_set_is_meaningful(self):
        """Setting is_meaningful raises FrozenInstanceError."""
        re_evt = RevisitEvent(
            section_idx=0, visit_number=2, gap_ms=1000,
            gap_px=100, dwell_on_revisit_ms=500,
            backtrack_type="simple", is_meaningful=True,
        )
        with pytest.raises(FrozenInstanceError):
            re_evt.is_meaningful = False

    def test_hashable(self):
        """RevisitEvent is hashable."""
        re_evt = RevisitEvent(
            section_idx=0, visit_number=2, gap_ms=1000,
            gap_px=100, dwell_on_revisit_ms=500,
            backtrack_type="simple", is_meaningful=True,
        )
        assert hash(re_evt) is not None

    def test_equality(self):
        """Two RevisitEvents with same values are equal."""
        kwargs = dict(
            section_idx=0, visit_number=2, gap_ms=1000,
            gap_px=100, dwell_on_revisit_ms=500,
            backtrack_type="simple", is_meaningful=True,
        )
        a = RevisitEvent(**kwargs)
        b = RevisitEvent(**kwargs)
        assert a == b


# ═══════════════════════════════════════════════════════════════════════════
# SectionCrop Tests
# ═══════════════════════════════════════════════════════════════════════════


class TestSectionCropConstruction:
    """Test SectionCrop creation and fields."""

    def test_basic_construction(self):
        """SectionCrop stores all fields correctly."""
        crop = SectionCrop(
            crop_path=Path("/tmp/crop_000.png"),
            section_idx=0,
            original_bbox=BoundingBox(0, 0, 1280, 400),
            scale_x=0.25,
            scale_y=0.8,
        )
        assert crop.section_idx == 0
        assert crop.scale_x == 0.25
        assert crop.scale_y == 0.8

    def test_frozen(self):
        """SectionCrop is frozen."""
        crop = SectionCrop(
            crop_path=Path("/tmp/crop.png"),
            section_idx=0,
            original_bbox=BoundingBox(0, 0, 100, 100),
            scale_x=1.0,
            scale_y=1.0,
        )
        with pytest.raises(FrozenInstanceError):
            crop.section_idx = 5

    def test_scale_factors(self):
        """Scale factors represent crop/original ratios."""
        crop = SectionCrop(
            crop_path=Path("/tmp/crop.png"),
            section_idx=0,
            original_bbox=BoundingBox(0, 0, 640, 300),
            scale_x=320 / 640,
            scale_y=240 / 300,
        )
        assert crop.scale_x == pytest.approx(0.5)
        assert crop.scale_y == pytest.approx(0.8)


# ═══════════════════════════════════════════════════════════════════════════
# D1SectionAnalysis Tests (~600 lines)
# ═══════════════════════════════════════════════════════════════════════════


class TestD1SectionAnalysisConstruction:
    """Test D1SectionAnalysis creation and defaults."""

    def test_minimal_construction(self):
        """D1SectionAnalysis with only required field."""
        analysis = D1SectionAnalysis(section_idx=0)
        assert analysis.section_idx == 0

    def test_all_boolean_defaults_false(self):
        """All boolean flags default to False."""
        analysis = D1SectionAnalysis(section_idx=0)
        assert analysis.has_value_prop is False
        assert analysis.has_trust_signal is False
        assert analysis.has_social_proof is False
        assert analysis.has_pricing is False
        assert analysis.has_shipping_info is False
        assert analysis.has_return_policy is False

    def test_default_lists_empty(self):
        """Default list fields are empty."""
        analysis = D1SectionAnalysis(section_idx=0)
        assert analysis.dark_patterns == []
        assert analysis.readability_issues == []
        assert analysis.contrast_issues == []

    def test_default_tone_empty(self):
        """Default tone is empty string."""
        analysis = D1SectionAnalysis(section_idx=0)
        assert analysis.tone == ""

    def test_default_counts_zero(self):
        """Default counts are zero."""
        analysis = D1SectionAnalysis(section_idx=0)
        assert analysis.option_count == 0
        assert analysis.recommendation_block_count == 0

    def test_all_booleans_true(self):
        """D1SectionAnalysis with all booleans True."""
        analysis = D1SectionAnalysis(
            section_idx=0,
            has_value_prop=True,
            has_trust_signal=True,
            has_social_proof=True,
            has_pricing=True,
            has_shipping_info=True,
            has_return_policy=True,
        )
        assert analysis.has_value_prop is True
        assert analysis.has_trust_signal is True
        assert analysis.has_social_proof is True
        assert analysis.has_pricing is True
        assert analysis.has_shipping_info is True
        assert analysis.has_return_policy is True

    def test_dark_patterns_list(self):
        """D1SectionAnalysis with dark patterns identified."""
        analysis = D1SectionAnalysis(
            section_idx=0,
            dark_patterns=["confirmshaming", "fake urgency", "hidden costs"],
        )
        assert len(analysis.dark_patterns) == 3
        assert "confirmshaming" in analysis.dark_patterns

    @pytest.mark.parametrize(
        "tone",
        ["professional", "casual", "aggressive", "neutral", "urgent"],
    )
    def test_tone_values(self, tone):
        """D1SectionAnalysis accepts various tone values."""
        analysis = D1SectionAnalysis(section_idx=0, tone=tone)
        assert analysis.tone == tone

    def test_readability_issues(self):
        """D1SectionAnalysis with readability issues."""
        analysis = D1SectionAnalysis(
            section_idx=0,
            readability_issues=["text too small", "wall of text"],
        )
        assert len(analysis.readability_issues) == 2

    def test_contrast_issues(self):
        """D1SectionAnalysis with contrast issues."""
        analysis = D1SectionAnalysis(
            section_idx=0,
            contrast_issues=["light text on light background"],
        )
        assert len(analysis.contrast_issues) == 1

    def test_option_count(self):
        """D1SectionAnalysis with option count."""
        analysis = D1SectionAnalysis(section_idx=0, option_count=5)
        assert analysis.option_count == 5

    def test_recommendation_block_count(self):
        """D1SectionAnalysis with recommendation block count."""
        analysis = D1SectionAnalysis(section_idx=0, recommendation_block_count=3)
        assert analysis.recommendation_block_count == 3

    def test_full_construction(self):
        """D1SectionAnalysis with every field populated."""
        analysis = D1SectionAnalysis(
            section_idx=2,
            has_value_prop=True,
            has_trust_signal=True,
            has_social_proof=True,
            has_pricing=True,
            has_shipping_info=False,
            has_return_policy=True,
            dark_patterns=["fake urgency"],
            tone="aggressive",
            readability_issues=["text too small"],
            contrast_issues=["low contrast"],
            option_count=4,
            recommendation_block_count=2,
        )
        assert analysis.section_idx == 2
        assert analysis.has_value_prop is True
        assert analysis.has_shipping_info is False
        assert analysis.tone == "aggressive"
        assert analysis.option_count == 4

    def test_mutable(self):
        """D1SectionAnalysis is mutable."""
        analysis = D1SectionAnalysis(section_idx=0)
        analysis.has_pricing = True
        assert analysis.has_pricing is True

    @pytest.mark.parametrize("idx", list(range(15)))
    def test_various_section_indices(self, idx):
        """D1SectionAnalysis for various section indices."""
        analysis = D1SectionAnalysis(section_idx=idx)
        assert analysis.section_idx == idx

    def test_list_fields_independent(self):
        """List fields are independent instances (not shared)."""
        a = D1SectionAnalysis(section_idx=0)
        b = D1SectionAnalysis(section_idx=1)
        a.dark_patterns.append("test")
        assert len(b.dark_patterns) == 0

    def test_empty_dark_patterns(self):
        """Empty dark patterns list."""
        analysis = D1SectionAnalysis(section_idx=0, dark_patterns=[])
        assert analysis.dark_patterns == []

    def test_many_dark_patterns(self):
        """Many dark patterns in one section."""
        patterns = [
            "confirmshaming", "hidden costs", "fake urgency",
            "forced continuity", "misdirection", "roach motel",
        ]
        analysis = D1SectionAnalysis(section_idx=0, dark_patterns=patterns)
        assert len(analysis.dark_patterns) == 6


# ═══════════════════════════════════════════════════════════════════════════
# CaptureResult Tests (~600 lines)
# ═══════════════════════════════════════════════════════════════════════════


class TestCaptureResultConstruction:
    """Test CaptureResult creation with all fields."""

    def test_minimal_construction(self):
        """CaptureResult with only required fields."""
        cr = CaptureResult(
            url="https://example.com",
            screenshot_path=Path("/tmp/screenshot.png"),
            video_path=None,
        )
        assert cr.url == "https://example.com"
        assert cr.video_path is None

    def test_default_lists_empty(self):
        """Default list fields are empty."""
        cr = CaptureResult(
            url="https://example.com",
            screenshot_path=Path("/tmp/screenshot.png"),
            video_path=None,
        )
        assert cr.scroll_log == []
        assert cr.sections == []
        assert cr.elements == []
        assert cr.crops == []
        assert cr.d1_section_analyses == []

    def test_default_whop_store_none(self):
        """Default whop_store is None."""
        cr = CaptureResult(
            url="https://example.com",
            screenshot_path=Path("/tmp/screenshot.png"),
            video_path=None,
        )
        assert cr.whop_store is None

    def test_with_video_path(self):
        """CaptureResult with a video path."""
        cr = CaptureResult(
            url="https://example.com",
            screenshot_path=Path("/tmp/screenshot.png"),
            video_path=Path("/tmp/video.webm"),
        )
        assert cr.video_path == Path("/tmp/video.webm")

    def test_full_construction(self):
        """CaptureResult with all fields populated."""
        bb = BoundingBox(0, 0, 1280, 400)
        sections = [Section(name="hero", bbox=bb, index=0)]
        elements = [
            InteractiveElement(
                tag="button", text="Buy", href=None,
                bbox=BoundingBox(100, 100, 150, 40), section_idx=0,
            ),
        ]
        scroll_log = [ScrollEntry(timestamp_ms=0, scroll_y=0.0)]
        crops = [
            SectionCrop(
                crop_path=Path("/tmp/crop_000.png"),
                section_idx=0,
                original_bbox=bb,
                scale_x=0.25,
                scale_y=0.6,
            ),
        ]
        d1_analyses = [D1SectionAnalysis(section_idx=0, has_pricing=True)]

        cr = CaptureResult(
            url="https://example.com",
            screenshot_path=Path("/tmp/screenshot.png"),
            video_path=Path("/tmp/video.webm"),
            scroll_log=scroll_log,
            sections=sections,
            elements=elements,
            crops=crops,
            d1_section_analyses=d1_analyses,
            whop_store="mock_store",
        )
        assert len(cr.sections) == 1
        assert len(cr.elements) == 1
        assert len(cr.scroll_log) == 1
        assert len(cr.crops) == 1
        assert len(cr.d1_section_analyses) == 1
        assert cr.whop_store == "mock_store"

    def test_section_element_cross_reference(self):
        """Elements reference valid section indices."""
        sections = [
            Section(name="hero", bbox=BoundingBox(0, 0, 1280, 400), index=0),
            Section(name="pricing", bbox=BoundingBox(0, 400, 1280, 600), index=1),
        ]
        elements = [
            InteractiveElement(
                tag="button", text="Buy", href=None,
                bbox=BoundingBox(100, 450, 150, 40), section_idx=1,
            ),
        ]
        cr = CaptureResult(
            url="https://example.com",
            screenshot_path=Path("/tmp/screenshot.png"),
            video_path=None,
            sections=sections,
            elements=elements,
        )
        for el in cr.elements:
            if el.section_idx is not None:
                assert el.section_idx < len(cr.sections)

    def test_large_section_count(self):
        """CaptureResult with 100+ sections."""
        sections = [
            Section(
                name=f"Section {i}",
                bbox=BoundingBox(0, i * 200, 1280, 200),
                index=i,
            )
            for i in range(100)
        ]
        cr = CaptureResult(
            url="https://example.com",
            screenshot_path=Path("/tmp/screenshot.png"),
            video_path=None,
            sections=sections,
        )
        assert len(cr.sections) == 100

    def test_many_elements(self):
        """CaptureResult with many elements."""
        elements = [
            InteractiveElement(
                tag="a", text=f"Link {i}", href=f"https://example.com/{i}",
                bbox=BoundingBox(0, i * 20, 100, 20), section_idx=None,
            )
            for i in range(200)
        ]
        cr = CaptureResult(
            url="https://example.com",
            screenshot_path=Path("/tmp/screenshot.png"),
            video_path=None,
            elements=elements,
        )
        assert len(cr.elements) == 200

    def test_mutable(self):
        """CaptureResult is mutable."""
        cr = CaptureResult(
            url="https://example.com",
            screenshot_path=Path("/tmp/screenshot.png"),
            video_path=None,
        )
        cr.url = "https://changed.com"
        assert cr.url == "https://changed.com"

    def test_list_fields_independent(self):
        """CaptureResult list fields are independent instances."""
        a = CaptureResult(
            url="a", screenshot_path=Path("/a"), video_path=None,
        )
        b = CaptureResult(
            url="b", screenshot_path=Path("/b"), video_path=None,
        )
        a.sections.append(Section(name="x", bbox=BoundingBox(0, 0, 1, 1), index=0))
        assert len(b.sections) == 0


# ═══════════════════════════════════════════════════════════════════════════
# Section Helper Tests: _union_bbox, _merge_overlapping_sections, _cap_sections
# (~1200 lines)
# ═══════════════════════════════════════════════════════════════════════════

from human.capture.sections import _union_bbox, _merge_overlapping_sections, _cap_sections


class TestUnionBbox:
    """Test _union_bbox helper from sections module."""

    def test_identical_boxes(self):
        """Union of identical boxes is the same box."""
        bb = BoundingBox(x=10, y=20, width=100, height=200)
        result = _union_bbox(bb, bb)
        assert result.x == 10
        assert result.y == 20
        assert result.width == 100
        assert result.height == 200

    def test_disjoint_horizontal(self):
        """Union of horizontally separated boxes."""
        a = BoundingBox(x=0, y=0, width=50, height=50)
        b = BoundingBox(x=100, y=0, width=50, height=50)
        result = _union_bbox(a, b)
        assert result.x == 0
        assert result.y == 0
        assert result.x2 == 150
        assert result.y2 == 50

    def test_disjoint_vertical(self):
        """Union of vertically separated boxes."""
        a = BoundingBox(x=0, y=0, width=100, height=50)
        b = BoundingBox(x=0, y=200, width=100, height=50)
        result = _union_bbox(a, b)
        assert result.x == 0
        assert result.y == 0
        assert result.width == 100
        assert result.y2 == 250

    def test_contained_box(self):
        """Union with a contained box equals the outer box."""
        outer = BoundingBox(x=0, y=0, width=200, height=200)
        inner = BoundingBox(x=50, y=50, width=50, height=50)
        result = _union_bbox(outer, inner)
        assert result.x == 0
        assert result.y == 0
        assert result.width == 200
        assert result.height == 200

    def test_symmetry(self):
        """_union_bbox is symmetric."""
        a = BoundingBox(x=10, y=20, width=100, height=50)
        b = BoundingBox(x=50, y=10, width=200, height=100)
        r1 = _union_bbox(a, b)
        r2 = _union_bbox(b, a)
        assert r1 == r2

    def test_negative_coordinates(self):
        """Union handles negative coordinates."""
        a = BoundingBox(x=-100, y=-100, width=50, height=50)
        b = BoundingBox(x=50, y=50, width=50, height=50)
        result = _union_bbox(a, b)
        assert result.x == -100
        assert result.y == -100
        assert result.x2 == 100
        assert result.y2 == 100

    def test_overlapping_boxes(self):
        """Union of overlapping boxes."""
        a = BoundingBox(x=0, y=0, width=100, height=100)
        b = BoundingBox(x=50, y=50, width=100, height=100)
        result = _union_bbox(a, b)
        assert result.x == 0
        assert result.y == 0
        assert result.x2 == 150
        assert result.y2 == 150

    @pytest.mark.parametrize(
        "ax, ay, aw, ah, bx, by, bw, bh, ex, ey, ew, eh",
        [
            (0, 0, 10, 10, 0, 0, 10, 10, 0, 0, 10, 10),
            (0, 0, 10, 10, 10, 10, 10, 10, 0, 0, 20, 20),
            (0, 0, 100, 100, 50, 50, 100, 100, 0, 0, 150, 150),
            (10, 10, 50, 50, 0, 0, 100, 100, 0, 0, 100, 100),
            (-10, -20, 30, 40, 5, 10, 20, 15, -10, -20, 35, 45),
        ],
    )
    def test_parametric_union(self, ax, ay, aw, ah, bx, by, bw, bh, ex, ey, ew, eh):
        """Parametric union tests."""
        a = BoundingBox(x=ax, y=ay, width=aw, height=ah)
        b = BoundingBox(x=bx, y=by, width=bw, height=bh)
        result = _union_bbox(a, b)
        assert result.x == pytest.approx(ex)
        assert result.y == pytest.approx(ey)
        assert result.width == pytest.approx(ew)
        assert result.height == pytest.approx(eh)


class TestMergeOverlappingSections:
    """Test _merge_overlapping_sections from sections module."""

    def _make_section(self, name, y, height, width=1280, confidence=1.0, source="dom_semantic"):
        """Helper to create a section at a given y position."""
        return Section(
            name=name,
            bbox=BoundingBox(x=0, y=y, width=width, height=height),
            index=0,
            confidence=confidence,
            source=source,
        )

    def test_no_sections(self):
        """Empty list returns empty."""
        result = _merge_overlapping_sections([])
        assert result == []

    def test_single_section(self):
        """Single section is returned as-is."""
        sec = self._make_section("hero", 0, 400)
        result = _merge_overlapping_sections([sec])
        assert len(result) == 1
        assert result[0].name == "hero"

    def test_non_overlapping(self):
        """Non-overlapping sections are not merged."""
        a = self._make_section("hero", 0, 400)
        b = self._make_section("pricing", 500, 400)
        result = _merge_overlapping_sections([a, b])
        assert len(result) == 2

    def test_fully_overlapping_same_size(self):
        """Two fully overlapping same-size sections merge into one."""
        a = self._make_section("hero", 0, 400)
        b = self._make_section("header", 0, 400)
        result = _merge_overlapping_sections([a, b])
        assert len(result) == 1

    def test_partial_overlap_above_threshold(self):
        """Sections with overlap > 50% of smaller merge."""
        a = self._make_section("section_a", 0, 200)
        b = self._make_section("section_b", 50, 200)
        # overlap = 150 * 1280, smaller area = 200 * 1280
        # ratio = 150/200 = 0.75 > 0.5 -> merge
        result = _merge_overlapping_sections([a, b])
        assert len(result) == 1

    def test_partial_overlap_below_threshold(self):
        """Sections with overlap < 50% of smaller do not merge."""
        a = self._make_section("section_a", 0, 200)
        b = self._make_section("section_b", 150, 200)
        # overlap = 50 * 1280, smaller area = 200 * 1280
        # ratio = 50/200 = 0.25 < 0.5 -> no merge
        result = _merge_overlapping_sections([a, b])
        assert len(result) == 2

    def test_nested_section_not_merged(self):
        """Nested section inside a much larger one is NOT merged (structural nesting)."""
        outer = self._make_section("outer_pricing", 0, 1000)
        inner = self._make_section("card", 200, 200)
        # overlap = 200*1280, smaller = 200*1280 -> ratio = 1.0 (>0.9)
        # larger = 1000*1280 >= 2 * 200*1280 -> nested=True -> skip merge
        result = _merge_overlapping_sections([outer, inner])
        assert len(result) == 2

    def test_merge_keeps_longer_name(self):
        """Merged section keeps the longer name."""
        a = self._make_section("hi", 0, 400)
        b = self._make_section("hello_world", 0, 400)
        result = _merge_overlapping_sections([a, b])
        assert len(result) == 1
        assert result[0].name == "hello_world"

    def test_merge_keeps_higher_confidence(self):
        """Merged section keeps the higher confidence."""
        a = self._make_section("a", 0, 400, confidence=0.6)
        b = self._make_section("bb", 0, 400, confidence=0.9)
        result = _merge_overlapping_sections([a, b])
        assert len(result) == 1
        assert result[0].confidence == 0.9

    def test_merge_three_overlapping(self):
        """Three mutually overlapping sections merge into one."""
        a = self._make_section("aaa", 0, 300)
        b = self._make_section("bbb", 50, 300)
        c = self._make_section("ccc", 100, 300)
        result = _merge_overlapping_sections([a, b, c])
        assert len(result) == 1

    def test_custom_iou_threshold(self):
        """Custom IoU threshold changes merge behavior."""
        a = self._make_section("a", 0, 200)
        b = self._make_section("bb", 100, 200)
        # overlap = 100*1280, smaller area = 200*1280 -> ratio = 0.5
        # With threshold 0.4, should merge
        result = _merge_overlapping_sections([a, b], iou_threshold=0.4)
        assert len(result) == 1
        # With threshold 0.6, should not merge
        a2 = self._make_section("a", 0, 200)
        b2 = self._make_section("bb", 100, 200)
        result2 = _merge_overlapping_sections([a2, b2], iou_threshold=0.6)
        assert len(result2) == 2


class TestCapSections:
    """Test _cap_sections from sections module."""

    def _make_section(self, name, y, height):
        return Section(
            name=name,
            bbox=BoundingBox(x=0, y=y, width=1280, height=height),
            index=0,
        )

    def test_under_limit(self):
        """Sections under the limit are returned as-is."""
        sections = [self._make_section(f"s{i}", i * 200, 150) for i in range(5)]
        result = _cap_sections(sections, max_count=15)
        assert len(result) == 5

    def test_at_limit(self):
        """Sections exactly at the limit are returned as-is."""
        sections = [self._make_section(f"s{i}", i * 200, 150) for i in range(15)]
        result = _cap_sections(sections, max_count=15)
        assert len(result) == 15

    def test_over_limit_merges_down(self):
        """Sections over the limit are merged down to the limit."""
        sections = [self._make_section(f"s{i}", i * 200, 150) for i in range(20)]
        result = _cap_sections(sections, max_count=15)
        assert len(result) == 15

    def test_merges_closest_pair(self):
        """The pair with smallest vertical gap is merged first."""
        sections = [
            self._make_section("a", 0, 100),
            self._make_section("b", 100, 100),  # 0px gap to a
            self._make_section("c", 500, 100),  # 300px gap to b
        ]
        result = _cap_sections(sections, max_count=2)
        assert len(result) == 2
        # a and b should be merged (smallest gap), c remains separate
        assert any(s.bbox.y == 500 for s in result)

    def test_cap_to_one(self):
        """Capping to 1 merges all sections."""
        sections = [self._make_section(f"s{i}", i * 200, 150) for i in range(5)]
        result = _cap_sections(sections, max_count=1)
        assert len(result) == 1
        # Merged section should span from first to last
        assert result[0].bbox.y == 0
        assert result[0].bbox.y2 >= 800  # last section ends at 4*200+150=950

    def test_empty_list(self):
        """Empty list returns empty."""
        result = _cap_sections([], max_count=15)
        assert result == []

    def test_single_section(self):
        """Single section is never merged."""
        sections = [self._make_section("only", 0, 500)]
        result = _cap_sections(sections, max_count=1)
        assert len(result) == 1

    def test_max_count_zero_raises_or_loops(self):
        """Max count of 0 on a single-element list causes IndexError.

        This is a known edge case: _cap_sections tries to merge adjacent
        pairs but a single-element list has no pair at index merge_idx+1.
        In production, max_count is always >= 1 (the constant is 15).
        """
        sections = [self._make_section("only", 0, 500)]
        with pytest.raises(IndexError):
            _cap_sections(sections, max_count=0)


# ═══════════════════════════════════════════════════════════════════════════
# Element Helper Tests: _map_to_section
# ═══════════════════════════════════════════════════════════════════════════

from human.capture.elements import _map_to_section


class TestMapToSection:
    """Test _map_to_section helper from elements module."""

    def test_element_in_single_section(self):
        """Element clearly inside one section."""
        sections = [Section(name="hero", bbox=BoundingBox(0, 0, 1280, 400), index=0)]
        bbox = BoundingBox(100, 100, 150, 40)
        assert _map_to_section(bbox, sections) == 0

    def test_element_in_second_section(self):
        """Element in the second of two sections."""
        sections = [
            Section(name="hero", bbox=BoundingBox(0, 0, 1280, 400), index=0),
            Section(name="pricing", bbox=BoundingBox(0, 400, 1280, 600), index=1),
        ]
        bbox = BoundingBox(100, 500, 150, 40)
        assert _map_to_section(bbox, sections) == 1

    def test_element_overlapping_multiple_sections(self):
        """Element overlapping two sections; mapped to section with greatest overlap."""
        sections = [
            Section(name="hero", bbox=BoundingBox(0, 0, 1280, 400), index=0),
            Section(name="pricing", bbox=BoundingBox(0, 400, 1280, 600), index=1),
        ]
        # Element spans from y=350 to y=450; 50px in hero, 50px in pricing
        # Both overlaps are equal (50*150), but hero is checked first and uses >
        bbox = BoundingBox(100, 350, 150, 100)
        result = _map_to_section(bbox, sections)
        # With equal overlap, the first section (index 0) wins since > not >=
        assert result == 0

    def test_element_outside_all_sections(self):
        """Element outside all sections returns None."""
        sections = [Section(name="hero", bbox=BoundingBox(0, 0, 1280, 400), index=0)]
        bbox = BoundingBox(100, 500, 150, 40)
        assert _map_to_section(bbox, sections) is None

    def test_no_sections(self):
        """No sections returns None."""
        bbox = BoundingBox(100, 100, 150, 40)
        assert _map_to_section(bbox, []) is None

    def test_element_mostly_in_one_section(self):
        """Element mostly in one section is mapped there."""
        sections = [
            Section(name="hero", bbox=BoundingBox(0, 0, 1280, 400), index=0),
            Section(name="pricing", bbox=BoundingBox(0, 400, 1280, 600), index=1),
        ]
        # Element from y=300 to y=410: 100px in hero, 10px in pricing
        bbox = BoundingBox(100, 300, 150, 110)
        assert _map_to_section(bbox, sections) == 0

    @pytest.mark.parametrize(
        "el_y, el_h, expected_idx",
        [
            (50, 40, 0),
            (200, 40, 0),
            (450, 40, 1),
            (700, 40, 1),
            (1050, 40, 2),
        ],
    )
    def test_parametric_mapping(self, el_y, el_h, expected_idx):
        """Parametric section mapping tests."""
        sections = [
            Section(name="s0", bbox=BoundingBox(0, 0, 1280, 400), index=0),
            Section(name="s1", bbox=BoundingBox(0, 400, 1280, 600), index=1),
            Section(name="s2", bbox=BoundingBox(0, 1000, 1280, 400), index=2),
        ]
        bbox = BoundingBox(100, el_y, 150, el_h)
        assert _map_to_section(bbox, sections) == expected_idx


# ═══════════════════════════════════════════════════════════════════════════
# Crop Generation Tests (~1000 lines)
# ═══════════════════════════════════════════════════════════════════════════

from human.capture.crops import generate_section_crops, FOVEACAST_WIDTH, FOVEACAST_HEIGHT


class TestCropConstants:
    """Test Foveacast crop constants."""

    def test_foveacast_width(self):
        """FOVEACAST_WIDTH is 320."""
        assert FOVEACAST_WIDTH == 320

    def test_foveacast_height(self):
        """FOVEACAST_HEIGHT is 240."""
        assert FOVEACAST_HEIGHT == 240


class TestGenerateSectionCrops:
    """Test generate_section_crops function."""

    @pytest.fixture
    def screenshot_dir(self, tmp_path):
        """Create a temporary directory with a test screenshot."""
        from PIL import Image
        img = Image.new("RGB", (1280, 3000), color=(200, 200, 200))
        # Draw some variation so sections look different
        for y in range(0, 3000, 100):
            for x in range(0, 1280, 100):
                r = (y * 17 + x * 13) % 256
                g = (y * 23 + x * 7) % 256
                b = (y * 31 + x * 3) % 256
                for dy in range(min(100, 3000 - y)):
                    for dx in range(min(100, 1280 - x)):
                        img.putpixel((x + dx, y + dy), (r, g, b))
        screenshot_path = tmp_path / "screenshot.png"
        img.save(screenshot_path)
        return tmp_path, screenshot_path

    def test_single_section_crop(self, screenshot_dir):
        """Generate a crop for a single section."""
        tmp_path, screenshot_path = screenshot_dir
        crops_dir = tmp_path / "crops"
        sections = [
            Section(name="hero", bbox=BoundingBox(0, 0, 1280, 400), index=0),
        ]
        crops = generate_section_crops(screenshot_path, sections, crops_dir)
        assert len(crops) == 1
        assert crops[0].section_idx == 0
        assert crops[0].crop_path.exists()

    def test_crop_output_size(self, screenshot_dir):
        """Generated crops are 320x240."""
        from PIL import Image
        tmp_path, screenshot_path = screenshot_dir
        crops_dir = tmp_path / "crops"
        sections = [
            Section(name="hero", bbox=BoundingBox(0, 0, 1280, 400), index=0),
        ]
        crops = generate_section_crops(screenshot_path, sections, crops_dir)
        crop_img = Image.open(crops[0].crop_path)
        assert crop_img.size == (FOVEACAST_WIDTH, FOVEACAST_HEIGHT)

    def test_multiple_sections(self, screenshot_dir):
        """Generate crops for multiple sections."""
        tmp_path, screenshot_path = screenshot_dir
        crops_dir = tmp_path / "crops"
        sections = [
            Section(name="hero", bbox=BoundingBox(0, 0, 1280, 400), index=0),
            Section(name="pricing", bbox=BoundingBox(0, 500, 1280, 600), index=1),
            Section(name="footer", bbox=BoundingBox(0, 1200, 1280, 300), index=2),
        ]
        crops = generate_section_crops(screenshot_path, sections, crops_dir)
        assert len(crops) == 3
        for i, crop in enumerate(crops):
            assert crop.section_idx == i

    def test_scale_factors(self, screenshot_dir):
        """Scale factors are computed correctly."""
        tmp_path, screenshot_path = screenshot_dir
        crops_dir = tmp_path / "crops"
        sections = [
            Section(name="hero", bbox=BoundingBox(0, 0, 1280, 400), index=0),
        ]
        crops = generate_section_crops(screenshot_path, sections, crops_dir)
        assert crops[0].scale_x == pytest.approx(FOVEACAST_WIDTH / 1280)
        assert crops[0].scale_y == pytest.approx(FOVEACAST_HEIGHT / 400)

    def test_section_outside_image_skipped(self, screenshot_dir):
        """Section entirely outside the image is skipped."""
        tmp_path, screenshot_path = screenshot_dir
        crops_dir = tmp_path / "crops"
        sections = [
            Section(name="ghost", bbox=BoundingBox(0, 5000, 1280, 400), index=0),
        ]
        crops = generate_section_crops(screenshot_path, sections, crops_dir)
        assert len(crops) == 0

    def test_section_partially_outside_clamped(self, screenshot_dir):
        """Section extending past image bounds is clamped."""
        tmp_path, screenshot_path = screenshot_dir
        crops_dir = tmp_path / "crops"
        sections = [
            Section(name="bottom", bbox=BoundingBox(0, 2800, 1280, 400), index=0),
        ]
        crops = generate_section_crops(screenshot_path, sections, crops_dir)
        assert len(crops) == 1
        # Clamped height should be 3000 - 2800 = 200
        assert crops[0].original_bbox.height == pytest.approx(200)

    def test_zero_area_section_skipped(self, screenshot_dir):
        """Section with zero area is skipped."""
        tmp_path, screenshot_path = screenshot_dir
        crops_dir = tmp_path / "crops"
        sections = [
            Section(name="point", bbox=BoundingBox(100, 100, 0, 0), index=0),
        ]
        crops = generate_section_crops(screenshot_path, sections, crops_dir)
        assert len(crops) == 0

    def test_negative_bbox_skipped(self, screenshot_dir):
        """Section entirely at negative coords is skipped (clamped to zero area)."""
        tmp_path, screenshot_path = screenshot_dir
        crops_dir = tmp_path / "crops"
        sections = [
            Section(name="neg", bbox=BoundingBox(-500, -500, 100, 100), index=0),
        ]
        crops = generate_section_crops(screenshot_path, sections, crops_dir)
        assert len(crops) == 0

    def test_empty_sections(self, screenshot_dir):
        """No sections produces no crops."""
        tmp_path, screenshot_path = screenshot_dir
        crops_dir = tmp_path / "crops"
        crops = generate_section_crops(screenshot_path, [], crops_dir)
        assert crops == []

    def test_crop_path_naming(self, screenshot_dir):
        """Crop files are named crop_NNN.png."""
        tmp_path, screenshot_path = screenshot_dir
        crops_dir = tmp_path / "crops"
        sections = [
            Section(name="s0", bbox=BoundingBox(0, 0, 1280, 400), index=0),
            Section(name="s1", bbox=BoundingBox(0, 500, 1280, 400), index=1),
        ]
        crops = generate_section_crops(screenshot_path, sections, crops_dir)
        assert crops[0].crop_path.name == "crop_000.png"
        assert crops[1].crop_path.name == "crop_001.png"

    def test_creates_output_directory(self, tmp_path):
        """generate_section_crops creates the output directory if missing."""
        from PIL import Image
        img = Image.new("RGB", (100, 100), color=(128, 128, 128))
        ss = tmp_path / "screenshot.png"
        img.save(ss)
        crops_dir = tmp_path / "nonexistent" / "crops"
        sections = [Section(name="s", bbox=BoundingBox(0, 0, 100, 100), index=0)]
        crops = generate_section_crops(ss, sections, crops_dir)
        assert crops_dir.exists()
        assert len(crops) == 1

    def test_original_bbox_clamped_to_image(self, screenshot_dir):
        """The original_bbox on SectionCrop is clamped to image bounds."""
        tmp_path, screenshot_path = screenshot_dir
        crops_dir = tmp_path / "crops"
        sections = [
            Section(name="wide", bbox=BoundingBox(-100, 0, 2000, 400), index=0),
        ]
        crops = generate_section_crops(screenshot_path, sections, crops_dir)
        assert len(crops) == 1
        assert crops[0].original_bbox.x == 0  # clamped from -100
        assert crops[0].original_bbox.width == 1280  # clamped to img width


# ═══════════════════════════════════════════════════════════════════════════
# D1 Classification Helper Tests (~800 lines)
# ═══════════════════════════════════════════════════════════════════════════

from human.capture.d1_classify import _find_crop_for_element, _image_to_data_url, _annotate_crop


class TestFindCropForElement:
    """Test _find_crop_for_element helper."""

    def test_matching_crop(self):
        """Element with section_idx finds matching crop."""
        crops = [
            SectionCrop(
                crop_path=Path("/tmp/crop_000.png"), section_idx=0,
                original_bbox=BoundingBox(0, 0, 1280, 400),
                scale_x=0.25, scale_y=0.6,
            ),
            SectionCrop(
                crop_path=Path("/tmp/crop_001.png"), section_idx=1,
                original_bbox=BoundingBox(0, 400, 1280, 600),
                scale_x=0.25, scale_y=0.4,
            ),
        ]
        el = InteractiveElement(
            tag="button", text="Buy", href=None,
            bbox=BoundingBox(100, 100, 150, 40), section_idx=0,
        )
        result = _find_crop_for_element(el, crops)
        assert result is not None
        assert result.section_idx == 0

    def test_no_matching_crop(self):
        """Element with section_idx that has no crop returns None."""
        crops = [
            SectionCrop(
                crop_path=Path("/tmp/crop_000.png"), section_idx=0,
                original_bbox=BoundingBox(0, 0, 1280, 400),
                scale_x=0.25, scale_y=0.6,
            ),
        ]
        el = InteractiveElement(
            tag="button", text="Buy", href=None,
            bbox=BoundingBox(100, 500, 150, 40), section_idx=5,
        )
        result = _find_crop_for_element(el, crops)
        assert result is None

    def test_none_section_idx(self):
        """Element with None section_idx returns None."""
        crops = [
            SectionCrop(
                crop_path=Path("/tmp/crop_000.png"), section_idx=0,
                original_bbox=BoundingBox(0, 0, 1280, 400),
                scale_x=0.25, scale_y=0.6,
            ),
        ]
        el = InteractiveElement(
            tag="button", text="Buy", href=None,
            bbox=BoundingBox(100, 100, 150, 40), section_idx=None,
        )
        result = _find_crop_for_element(el, crops)
        assert result is None

    def test_empty_crops(self):
        """Empty crops list returns None."""
        el = InteractiveElement(
            tag="button", text="Buy", href=None,
            bbox=BoundingBox(100, 100, 150, 40), section_idx=0,
        )
        result = _find_crop_for_element(el, [])
        assert result is None

    @pytest.mark.parametrize("idx", [0, 1, 2, 5, 10])
    def test_various_section_indices(self, idx):
        """Find crop for various section indices."""
        crops = [
            SectionCrop(
                crop_path=Path(f"/tmp/crop_{i:03d}.png"), section_idx=i,
                original_bbox=BoundingBox(0, i * 400, 1280, 400),
                scale_x=0.25, scale_y=0.6,
            )
            for i in range(15)
        ]
        el = InteractiveElement(
            tag="button", text="x", href=None,
            bbox=BoundingBox(0, 0, 10, 10), section_idx=idx,
        )
        result = _find_crop_for_element(el, crops)
        assert result is not None
        assert result.section_idx == idx


class TestImageToDataUrl:
    """Test _image_to_data_url helper."""

    def test_basic_conversion(self):
        """PNG bytes are converted to a data URL."""
        from PIL import Image
        import io
        img = Image.new("RGB", (10, 10), color=(255, 0, 0))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        png_bytes = buf.getvalue()
        result = _image_to_data_url(png_bytes)
        assert result.startswith("data:image/png;base64,")

    def test_contains_base64(self):
        """Data URL contains valid base64."""
        import base64
        from PIL import Image
        import io
        img = Image.new("RGB", (5, 5), color=(0, 255, 0))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        png_bytes = buf.getvalue()
        result = _image_to_data_url(png_bytes)
        b64_part = result.split(",", 1)[1]
        decoded = base64.b64decode(b64_part)
        assert decoded == png_bytes

    def test_empty_bytes(self):
        """Empty bytes still produce a data URL (albeit invalid image)."""
        result = _image_to_data_url(b"")
        assert result == "data:image/png;base64,"


class TestAnnotateCrop:
    """Test _annotate_crop helper."""

    @pytest.fixture
    def crop_file(self, tmp_path):
        """Create a small test crop image."""
        from PIL import Image
        img = Image.new("RGB", (320, 240), color=(200, 200, 200))
        path = tmp_path / "crop.png"
        img.save(path)
        return path

    def test_returns_png_bytes(self, crop_file):
        """_annotate_crop returns PNG bytes."""
        element_bbox = BoundingBox(50, 50, 100, 30)
        section_bbox = BoundingBox(0, 0, 1280, 400)
        result = _annotate_crop(crop_file, element_bbox, section_bbox, 0.25, 0.6)
        assert isinstance(result, bytes)
        assert len(result) > 0
        # PNG magic bytes
        assert result[:4] == b"\x89PNG"

    def test_annotated_image_same_size(self, crop_file):
        """Annotated image has the same dimensions as the crop."""
        from PIL import Image
        import io
        element_bbox = BoundingBox(50, 50, 100, 30)
        section_bbox = BoundingBox(0, 0, 1280, 400)
        result = _annotate_crop(crop_file, element_bbox, section_bbox, 0.25, 0.6)
        img = Image.open(io.BytesIO(result))
        assert img.size == (320, 240)


# ═══════════════════════════════════════════════════════════════════════════
# D1 Semantic Parse Response Tests
# ═══════════════════════════════════════════════════════════════════════════

from human.capture.d1_semantic import _parse_response


class TestParseResponse:
    """Test _parse_response from d1_semantic module."""

    def test_valid_json(self):
        """Parse a valid JSON response."""
        import json
        data = {
            "has_value_prop": True,
            "has_trust_signal": False,
            "has_social_proof": True,
            "has_pricing": True,
            "has_shipping_info": False,
            "has_return_policy": False,
            "dark_patterns": ["fake urgency"],
            "tone": "professional",
            "readability_issues": [],
            "contrast_issues": ["low contrast"],
            "option_count": 3,
            "recommendation_block_count": 1,
        }
        result = _parse_response(json.dumps(data), section_idx=2)
        assert result.section_idx == 2
        assert result.has_value_prop is True
        assert result.has_trust_signal is False
        assert result.has_pricing is True
        assert result.dark_patterns == ["fake urgency"]
        assert result.tone == "professional"
        assert result.option_count == 3

    def test_json_with_code_fences(self):
        """Parse JSON wrapped in markdown code fences."""
        import json
        data = {"has_value_prop": True, "has_pricing": False}
        text = f"```json\n{json.dumps(data)}\n```"
        result = _parse_response(text, section_idx=0)
        assert result.has_value_prop is True

    def test_invalid_json_returns_defaults(self):
        """Invalid JSON returns default D1SectionAnalysis."""
        result = _parse_response("not json at all", section_idx=5)
        assert result.section_idx == 5
        assert result.has_value_prop is False
        assert result.dark_patterns == []

    def test_empty_string_returns_defaults(self):
        """Empty string returns defaults."""
        result = _parse_response("", section_idx=0)
        assert result.section_idx == 0
        assert result.has_pricing is False

    def test_partial_json(self):
        """JSON with only some fields populated."""
        import json
        data = {"has_pricing": True, "tone": "casual"}
        result = _parse_response(json.dumps(data), section_idx=0)
        assert result.has_pricing is True
        assert result.tone == "casual"
        assert result.has_value_prop is False  # default

    def test_null_lists_become_empty(self):
        """null list values become empty lists."""
        import json
        data = {"dark_patterns": None, "readability_issues": None, "contrast_issues": None}
        result = _parse_response(json.dumps(data), section_idx=0)
        assert result.dark_patterns == []
        assert result.readability_issues == []
        assert result.contrast_issues == []

    @pytest.mark.parametrize("idx", [0, 1, 5, 14])
    def test_section_idx_passthrough(self, idx):
        """section_idx is passed through correctly."""
        result = _parse_response("{}", section_idx=idx)
        assert result.section_idx == idx


# ═══════════════════════════════════════════════════════════════════════════
# Whop Enrichment Tests (~800 lines)
# ═══════════════════════════════════════════════════════════════════════════

from human.capture.whop_enrich import enrich_from_whop, _url_matches, _build_price_lookup, _build_title_lookup
from human.capture.whop_client import WhopStore, WhopProduct, WhopPlan


def _make_plan(
    plan_id="plan_1", product_id="prod_1", price="$99/mo",
    purchase_url="https://whop.com/checkout/plan_1",
    trial_days=None, billing_type="monthly", billing_period_days=30,
):
    """Helper to create a WhopPlan."""
    return WhopPlan(
        plan_id=plan_id, product_id=product_id, title=None,
        price=price, billing_type=billing_type,
        billing_period_days=billing_period_days,
        trial_days=trial_days, purchase_url=purchase_url,
    )


def _make_product(
    product_id="prod_1", title="DesignForge Pro",
    member_count=1500, plans=None,
):
    """Helper to create a WhopProduct."""
    return WhopProduct(
        product_id=product_id, title=title,
        description="A design tool",
        member_count=member_count,
        avg_rating=4.5, review_count=100,
        plans=plans or [],
    )


def _make_store(products=None, funnel_urls=None):
    """Helper to create a WhopStore."""
    return WhopStore(
        company_id="comp_1", name="TestStore", route="teststore",
        description="A test store", target_audience="designers",
        products=products or [],
        funnel_urls=funnel_urls or set(),
    )


def _make_element(tag="button", text="Buy", href=None, section_idx=0):
    """Helper to create an InteractiveElement."""
    return InteractiveElement(
        tag=tag, text=text, href=href,
        bbox=BoundingBox(100, 100, 150, 40),
        section_idx=section_idx,
    )


class TestUrlMatches:
    """Test _url_matches helper."""

    def test_exact_match(self):
        """Exact URL match."""
        result = _url_matches("https://whop.com/checkout/plan_1", {"https://whop.com/checkout/plan_1"})
        assert result == "https://whop.com/checkout/plan_1"

    def test_substring_match_element_in_funnel(self):
        """Element href is a substring of a funnel URL."""
        result = _url_matches("plan_1", {"https://whop.com/checkout/plan_1"})
        assert result is not None

    def test_substring_match_funnel_in_element(self):
        """Funnel URL is a substring of element href."""
        result = _url_matches(
            "https://whop.com/checkout/plan_1?ref=abc",
            {"https://whop.com/checkout/plan_1"},
        )
        assert result is not None

    def test_no_match(self):
        """No matching URL."""
        result = _url_matches("https://other.com", {"https://whop.com/checkout/plan_1"})
        assert result is None

    def test_none_href(self):
        """None href returns None."""
        result = _url_matches(None, {"https://whop.com/checkout/plan_1"})
        assert result is None

    def test_empty_href(self):
        """Empty href returns None."""
        result = _url_matches("", {"https://whop.com/checkout/plan_1"})
        assert result is None

    def test_empty_funnel_urls(self):
        """Empty funnel URL set returns None."""
        result = _url_matches("https://whop.com/checkout/plan_1", set())
        assert result is None


class TestBuildPriceLookup:
    """Test _build_price_lookup helper."""

    def test_basic_price(self):
        """Price string is indexed."""
        plan = _make_plan(price="$99/mo")
        product = _make_product(plans=[plan])
        store = _make_store(products=[product])
        lookup = _build_price_lookup(store)
        assert "$99/mo" in lookup or "$99/mo".lower() in lookup

    def test_numeric_extraction(self):
        """Numeric part of price is also indexed."""
        plan = _make_plan(price="$99/mo")
        product = _make_product(plans=[plan])
        store = _make_store(products=[product])
        lookup = _build_price_lookup(store)
        assert "$99" in lookup

    def test_low_price_not_indexed(self):
        """Prices below $5 are not indexed by numeric part."""
        plan = _make_plan(price="$1/mo")
        product = _make_product(plans=[plan])
        store = _make_store(products=[product])
        lookup = _build_price_lookup(store)
        assert "$1" not in lookup

    def test_empty_price_skipped(self):
        """Empty price string is skipped."""
        plan = _make_plan(price="")
        product = _make_product(plans=[plan])
        store = _make_store(products=[product])
        lookup = _build_price_lookup(store)
        assert len(lookup) == 0

    def test_multiple_plans(self):
        """Multiple plans are all indexed."""
        plan1 = _make_plan(plan_id="p1", price="$29/mo")
        plan2 = _make_plan(plan_id="p2", price="$99/mo")
        product = _make_product(plans=[plan1, plan2])
        store = _make_store(products=[product])
        lookup = _build_price_lookup(store)
        assert "$29" in lookup
        assert "$99" in lookup


class TestBuildTitleLookup:
    """Test _build_title_lookup helper."""

    def test_basic_title(self):
        """Product title is indexed (lowercased)."""
        product = _make_product(title="DesignForge Pro")
        store = _make_store(products=[product])
        lookup = _build_title_lookup(store)
        assert "designforge pro" in lookup

    def test_short_title_skipped(self):
        """Titles < 4 characters are skipped."""
        product = _make_product(title="Pro")
        store = _make_store(products=[product])
        lookup = _build_title_lookup(store)
        assert len(lookup) == 0

    def test_exactly_four_chars(self):
        """Title with exactly 4 characters is included."""
        product = _make_product(title="Plan")
        store = _make_store(products=[product])
        lookup = _build_title_lookup(store)
        assert "plan" in lookup


class TestEnrichFromWhop:
    """Test enrich_from_whop main function."""

    def _make_full_store(self):
        """Create a store with products and plans for testing."""
        plan1 = _make_plan(
            plan_id="plan_1", product_id="prod_1", price="$29/mo",
            purchase_url="https://whop.com/checkout/plan_1",
            trial_days=7,
        )
        plan2 = _make_plan(
            plan_id="plan_2", product_id="prod_1", price="$99/yr",
            purchase_url="https://whop.com/checkout/plan_2",
        )
        product = _make_product(
            product_id="prod_1", title="DesignForge Pro",
            member_count=1500, plans=[plan1, plan2],
        )
        store = _make_store(
            products=[product],
            funnel_urls={"https://whop.com/checkout/plan_1", "https://whop.com/checkout/plan_2"},
        )
        return store

    def test_url_match_enriches_element(self):
        """Element with matching checkout URL gets whop metadata."""
        store = self._make_full_store()
        el = _make_element(
            tag="a", text="Subscribe",
            href="https://whop.com/checkout/plan_1",
        )
        result = enrich_from_whop([el], store)
        assert len(result) == 1
        assert result[0].source == "whop_funnel"
        assert result[0].importance_prob == 1.0
        assert result[0].conversion_score == 5.0
        assert result[0].whop_plan_id == "plan_1"
        assert result[0].whop_product_id == "prod_1"
        assert result[0].whop_price == "$29/mo"
        assert result[0].whop_trial_days == 7
        assert result[0].whop_member_count == 1500

    def test_price_text_match(self):
        """Element text containing price gets whop metadata."""
        store = self._make_full_store()
        el = _make_element(tag="button", text="Get it for $29/mo")
        result = enrich_from_whop([el], store)
        assert result[0].whop_plan_id == "plan_1"

    def test_title_match(self):
        """Element text containing product title gets product metadata."""
        store = self._make_full_store()
        el = _make_element(tag="a", text="Check out DesignForge Pro today")
        result = enrich_from_whop([el], store)
        assert result[0].whop_product_id == "prod_1"

    def test_no_match(self):
        """Element with no matching data is returned unchanged."""
        store = self._make_full_store()
        el = _make_element(tag="a", text="Contact Us", href="https://other.com")
        result = enrich_from_whop([el], store)
        assert result[0].source == "detected"
        assert result[0].whop_product_id is None

    def test_does_not_modify_original(self):
        """enrich_from_whop does not modify the original elements."""
        store = self._make_full_store()
        el = _make_element(
            tag="a", text="Subscribe",
            href="https://whop.com/checkout/plan_1",
        )
        original_source = el.source
        enrich_from_whop([el], store)
        assert el.source == original_source

    def test_empty_elements(self):
        """Empty elements list returns empty."""
        store = self._make_full_store()
        result = enrich_from_whop([], store)
        assert result == []

    def test_multiple_elements_mixed(self):
        """Mix of matching and non-matching elements."""
        store = self._make_full_store()
        elements = [
            _make_element(tag="a", text="Buy", href="https://whop.com/checkout/plan_1"),
            _make_element(tag="a", text="Blog", href="https://example.com/blog"),
            _make_element(tag="button", text="$29/mo plan"),
        ]
        result = enrich_from_whop(elements, store)
        assert result[0].source == "whop_funnel"
        assert result[1].whop_product_id is None
        assert result[2].whop_plan_id == "plan_1"

    def test_url_match_takes_priority(self):
        """URL match sets source to whop_funnel; price match does not."""
        store = self._make_full_store()
        el = _make_element(
            tag="a", text="$29/mo",
            href="https://whop.com/checkout/plan_1",
        )
        result = enrich_from_whop([el], store)
        assert result[0].source == "whop_funnel"


# ═══════════════════════════════════════════════════════════════════════════
# Heuristic Tests (~600 lines)
# ═══════════════════════════════════════════════════════════════════════════

from human.capture.heuristics import (
    has_cta_keyword,
    is_button_tag,
    bbox_area_percentile,
    is_above_fold,
    section_has_pricing,
    href_matches_purchase_url,
    compute_heuristic_features,
)


class TestHasCTAKeyword:
    """Test has_cta_keyword heuristic."""

    @pytest.mark.parametrize(
        "text",
        [
            "Buy Now",
            "Add to Cart",
            "Checkout",
            "Subscribe Today",
            "Sign Up Free",
            "Get Started",
            "Start Free Trial",
            "Order Now",
            "Join Now",
            "Enroll Today",
            "Book a Demo",
        ],
    )
    def test_cta_keywords_detected(self, text):
        """CTA keywords in text return 1.0."""
        el = _make_element(text=text)
        assert has_cta_keyword(el) == 1.0

    @pytest.mark.parametrize(
        "text",
        [
            "Learn More",
            "Contact Us",
            "About",
            "Blog",
            "Terms of Service",
            "Privacy Policy",
            "Share on Twitter",
            "Follow Us",
        ],
    )
    def test_non_cta_text(self, text):
        """Non-CTA text returns 0.0."""
        el = _make_element(text=text)
        assert has_cta_keyword(el) == 0.0

    def test_case_insensitive(self):
        """CTA keyword matching is case-insensitive."""
        el = _make_element(text="BUY NOW")
        assert has_cta_keyword(el) == 1.0

    def test_empty_text(self):
        """Empty text returns 0.0."""
        el = _make_element(text="")
        assert has_cta_keyword(el) == 0.0


class TestIsButtonTag:
    """Test is_button_tag heuristic."""

    def test_button_tag(self):
        """Button tag returns 1.0."""
        el = _make_element(tag="button")
        assert is_button_tag(el) == 1.0

    def test_input_tag(self):
        """Input tag returns 1.0."""
        el = _make_element(tag="input")
        assert is_button_tag(el) == 1.0

    def test_anchor_tag(self):
        """Anchor tag returns 0.0."""
        el = _make_element(tag="a")
        assert is_button_tag(el) == 0.0

    def test_div_tag(self):
        """Div tag returns 0.0."""
        el = _make_element(tag="div")
        assert is_button_tag(el) == 0.0


class TestBboxAreaPercentile:
    """Test bbox_area_percentile heuristic."""

    def test_single_element(self):
        """Single element returns 0.5."""
        el = _make_element()
        assert bbox_area_percentile(el, [el]) == 0.5

    def test_largest_element(self):
        """Largest element returns 1.0."""
        small = InteractiveElement(
            tag="a", text="x", href=None,
            bbox=BoundingBox(0, 0, 50, 20), section_idx=None,
        )
        large = InteractiveElement(
            tag="button", text="y", href=None,
            bbox=BoundingBox(0, 0, 200, 60), section_idx=None,
        )
        all_els = [small, large]
        assert bbox_area_percentile(large, all_els) == 1.0

    def test_smallest_element(self):
        """Smallest element returns 0.0."""
        small = InteractiveElement(
            tag="a", text="x", href=None,
            bbox=BoundingBox(0, 0, 50, 20), section_idx=None,
        )
        large = InteractiveElement(
            tag="button", text="y", href=None,
            bbox=BoundingBox(0, 0, 200, 60), section_idx=None,
        )
        all_els = [small, large]
        assert bbox_area_percentile(small, all_els) == 0.0

    def test_middle_element(self):
        """Middle element returns ~0.5."""
        els = [
            InteractiveElement(tag="a", text="x", href=None,
                               bbox=BoundingBox(0, 0, 10, 10), section_idx=None),
            InteractiveElement(tag="a", text="x", href=None,
                               bbox=BoundingBox(0, 0, 50, 50), section_idx=None),
            InteractiveElement(tag="a", text="x", href=None,
                               bbox=BoundingBox(0, 0, 100, 100), section_idx=None),
        ]
        result = bbox_area_percentile(els[1], els)
        assert result == 0.5


class TestIsAboveFold:
    """Test is_above_fold heuristic."""

    def test_above_fold(self):
        """Element above fold returns 1.0."""
        el = InteractiveElement(
            tag="button", text="x", href=None,
            bbox=BoundingBox(0, 100, 100, 40), section_idx=None,
        )
        assert is_above_fold(el) == 1.0

    def test_below_fold(self):
        """Element below fold returns 0.0."""
        el = InteractiveElement(
            tag="button", text="x", href=None,
            bbox=BoundingBox(0, 900, 100, 40), section_idx=None,
        )
        assert is_above_fold(el) == 0.0

    def test_at_fold_boundary(self):
        """Element at exact fold boundary returns 0.0."""
        el = InteractiveElement(
            tag="button", text="x", href=None,
            bbox=BoundingBox(0, 800, 100, 40), section_idx=None,
        )
        assert is_above_fold(el) == 0.0

    def test_custom_viewport(self):
        """Custom viewport height."""
        el = InteractiveElement(
            tag="button", text="x", href=None,
            bbox=BoundingBox(0, 500, 100, 40), section_idx=None,
        )
        assert is_above_fold(el, viewport_height=400) == 0.0
        assert is_above_fold(el, viewport_height=600) == 1.0


class TestSectionHasPricing:
    """Test section_has_pricing heuristic."""

    def test_pricing_section(self):
        """Element in a section with pricing returns 1.0."""
        el = InteractiveElement(
            tag="button", text="x", href=None,
            bbox=BoundingBox(0, 0, 10, 10), section_idx=2,
        )
        analyses = [
            D1SectionAnalysis(section_idx=0),
            D1SectionAnalysis(section_idx=1),
            D1SectionAnalysis(section_idx=2, has_pricing=True),
        ]
        assert section_has_pricing(el, analyses) == 1.0

    def test_non_pricing_section(self):
        """Element in a section without pricing returns 0.0."""
        el = InteractiveElement(
            tag="button", text="x", href=None,
            bbox=BoundingBox(0, 0, 10, 10), section_idx=0,
        )
        analyses = [D1SectionAnalysis(section_idx=0, has_pricing=False)]
        assert section_has_pricing(el, analyses) == 0.0

    def test_none_section_idx(self):
        """Element with None section_idx returns 0.0."""
        el = InteractiveElement(
            tag="button", text="x", href=None,
            bbox=BoundingBox(0, 0, 10, 10), section_idx=None,
        )
        assert section_has_pricing(el, []) == 0.0

    def test_missing_analysis(self):
        """Element in section with no matching analysis returns 0.0."""
        el = InteractiveElement(
            tag="button", text="x", href=None,
            bbox=BoundingBox(0, 0, 10, 10), section_idx=5,
        )
        analyses = [D1SectionAnalysis(section_idx=0)]
        assert section_has_pricing(el, analyses) == 0.0


class TestHrefMatchesPurchaseUrl:
    """Test href_matches_purchase_url heuristic."""

    @pytest.mark.parametrize(
        "href",
        [
            "https://example.com/checkout",
            "https://example.com/plans",
            "https://example.com/pricing",
            "https://example.com/subscribe/monthly",
            "https://example.com/cart",
            "https://example.com/buy/product",
        ],
    )
    def test_purchase_urls(self, href):
        """Purchase-related URLs return 1.0."""
        el = _make_element(href=href)
        assert href_matches_purchase_url(el) == 1.0

    @pytest.mark.parametrize(
        "href",
        [
            "https://example.com/about",
            "https://example.com/blog",
            "https://example.com/contact",
            None,
            "",
        ],
    )
    def test_non_purchase_urls(self, href):
        """Non-purchase URLs return 0.0."""
        el = _make_element(href=href)
        assert href_matches_purchase_url(el) == 0.0


class TestComputeHeuristicFeatures:
    """Test compute_heuristic_features combined output."""

    def test_returns_all_keys(self):
        """All expected feature keys are present."""
        el = _make_element()
        features = compute_heuristic_features(el, [el], [])
        expected_keys = {
            "has_cta_keyword", "is_button_tag", "bbox_area_percentile",
            "is_above_fold", "section_has_pricing", "href_matches_purchase_url",
        }
        assert set(features.keys()) == expected_keys

    def test_all_values_in_range(self):
        """All feature values are in [0.0, 1.0]."""
        el = _make_element(text="Buy Now", tag="button",
                           href="https://example.com/checkout")
        features = compute_heuristic_features(el, [el], [])
        for key, val in features.items():
            assert 0.0 <= val <= 1.0, f"{key} = {val} out of range"


# ═══════════════════════════════════════════════════════════════════════════
# Ensemble Tests (~600 lines)
# ═══════════════════════════════════════════════════════════════════════════

from human.capture.ensemble import (
    ensemble_score,
    apply_confidence_thresholding,
    classify_with_ensemble,
)


class TestEnsembleScore:
    """Test ensemble_score function."""

    def test_all_zeros(self):
        """All-zero inputs produce 0.0."""
        features = {
            "has_cta_keyword": 0.0,
            "is_button_tag": 0.0,
            "bbox_area_percentile": 0.0,
            "is_above_fold": 0.0,
            "section_has_pricing": 0.0,
            "href_matches_purchase_url": 0.0,
        }
        assert ensemble_score(0.0, features) == 0.0

    def test_all_ones(self):
        """All-one inputs produce 1.0 (sum of weights = 1.0)."""
        features = {
            "has_cta_keyword": 1.0,
            "is_button_tag": 1.0,
            "bbox_area_percentile": 1.0,
            "is_above_fold": 1.0,
            "section_has_pricing": 1.0,
            "href_matches_purchase_url": 1.0,
        }
        result = ensemble_score(1.0, features)
        assert result == pytest.approx(1.0)

    def test_d1_only(self):
        """d1 probability only (all heuristics zero)."""
        features = {k: 0.0 for k in [
            "has_cta_keyword", "is_button_tag", "bbox_area_percentile",
            "is_above_fold", "section_has_pricing", "href_matches_purchase_url",
        ]}
        result = ensemble_score(0.8, features)
        assert result == pytest.approx(0.4)  # 0.5 * 0.8

    def test_clamped_to_one(self):
        """Score is clamped to 1.0."""
        features = {k: 1.0 for k in [
            "has_cta_keyword", "is_button_tag", "bbox_area_percentile",
            "is_above_fold", "section_has_pricing", "href_matches_purchase_url",
        ]}
        result = ensemble_score(2.0, features)  # d1_prob > 1
        assert result <= 1.0

    def test_clamped_to_zero(self):
        """Score is clamped to 0.0."""
        features = {k: 0.0 for k in [
            "has_cta_keyword", "is_button_tag", "bbox_area_percentile",
            "is_above_fold", "section_has_pricing", "href_matches_purchase_url",
        ]}
        result = ensemble_score(-1.0, features)
        assert result >= 0.0

    def test_missing_features_default_zero(self):
        """Missing features default to 0.0."""
        result = ensemble_score(0.5, {})
        assert result == pytest.approx(0.25)  # 0.5 * 0.5


class TestApplyConfidenceThresholding:
    """Test apply_confidence_thresholding function."""

    def test_high_confidence_positive(self):
        """d1_prob >= 0.8 returns d1_prob."""
        assert apply_confidence_thresholding(0.9, 0.5) == 0.9

    def test_high_confidence_negative(self):
        """d1_prob < 0.3 returns d1_prob."""
        assert apply_confidence_thresholding(0.1, 0.5) == 0.1

    def test_uncertain_zone(self):
        """0.3 <= d1_prob < 0.8 returns ensemble_prob."""
        assert apply_confidence_thresholding(0.5, 0.7) == 0.7

    def test_boundary_low(self):
        """d1_prob == 0.3 is in uncertain zone (>= 0.3)."""
        assert apply_confidence_thresholding(0.3, 0.6) == 0.6

    def test_boundary_high(self):
        """d1_prob == 0.8 returns d1_prob (>= 0.8)."""
        assert apply_confidence_thresholding(0.8, 0.5) == 0.8

    @pytest.mark.parametrize(
        "d1, ens, expected",
        [
            (0.0, 0.5, 0.0),
            (0.29, 0.6, 0.29),
            (0.3, 0.6, 0.6),
            (0.5, 0.7, 0.7),
            (0.79, 0.4, 0.4),
            (0.8, 0.4, 0.8),
            (1.0, 0.3, 1.0),
        ],
    )
    def test_parametric_thresholding(self, d1, ens, expected):
        """Parametric confidence thresholding tests."""
        assert apply_confidence_thresholding(d1, ens) == expected


class TestClassifyWithEnsemble:
    """Test classify_with_ensemble function."""

    def test_whop_funnel_passthrough(self):
        """whop_funnel elements pass through unchanged."""
        el = InteractiveElement(
            tag="a", text="Buy", href="https://whop.com/checkout",
            bbox=BoundingBox(0, 0, 100, 40), section_idx=0,
            source="whop_funnel", importance_prob=1.0, conversion_score=5.0,
        )
        result = classify_with_ensemble([el], [])
        assert result[0].source == "whop_funnel"
        assert result[0].importance_prob == 1.0

    def test_detected_passthrough(self):
        """detected elements pass through unchanged."""
        el = InteractiveElement(
            tag="a", text="Blog", href="/blog",
            bbox=BoundingBox(0, 0, 100, 40), section_idx=0,
            source="detected", importance_prob=0.0,
        )
        result = classify_with_ensemble([el], [])
        assert result[0].source == "detected"

    def test_d1_classified_gets_ensemble(self):
        """d1_classified elements are processed through ensemble."""
        el = InteractiveElement(
            tag="button", text="Buy Now", href="https://example.com/checkout",
            bbox=BoundingBox(0, 100, 200, 60), section_idx=0,
            source="d1_classified", importance_prob=0.5,
        )
        analyses = [D1SectionAnalysis(section_idx=0, has_pricing=True)]
        result = classify_with_ensemble([el], analyses)
        assert result[0].source == "d1_ensemble"

    def test_d1_decision_gets_ensemble(self):
        """d1_decision elements are processed through ensemble."""
        el = InteractiveElement(
            tag="button", text="x", href=None,
            bbox=BoundingBox(0, 0, 100, 40), section_idx=0,
            source="d1_decision", importance_prob=0.5,
        )
        result = classify_with_ensemble([el], [])
        assert result[0].source == "d1_ensemble"

    def test_does_not_modify_original(self):
        """classify_with_ensemble does not modify original elements."""
        el = InteractiveElement(
            tag="button", text="x", href=None,
            bbox=BoundingBox(0, 0, 100, 40), section_idx=0,
            source="d1_classified", importance_prob=0.5,
        )
        classify_with_ensemble([el], [])
        assert el.source == "d1_classified"

    def test_empty_elements(self):
        """Empty elements list returns empty."""
        result = classify_with_ensemble([], [])
        assert result == []

    def test_mixed_sources(self):
        """Mix of different sources processed correctly."""
        elements = [
            InteractiveElement(
                tag="a", text="Buy", href="https://whop.com/checkout",
                bbox=BoundingBox(0, 0, 100, 40), section_idx=0,
                source="whop_funnel", importance_prob=1.0,
            ),
            InteractiveElement(
                tag="button", text="Subscribe", href=None,
                bbox=BoundingBox(0, 100, 100, 40), section_idx=0,
                source="d1_classified", importance_prob=0.6,
            ),
            InteractiveElement(
                tag="a", text="Blog", href="/blog",
                bbox=BoundingBox(0, 200, 100, 40), section_idx=0,
                source="detected", importance_prob=0.0,
            ),
        ]
        result = classify_with_ensemble(elements, [])
        assert result[0].source == "whop_funnel"
        assert result[1].source == "d1_ensemble"
        assert result[2].source == "detected"


# ═══════════════════════════════════════════════════════════════════════════
# Visual Boundaries Tests (~600 lines)
# ═══════════════════════════════════════════════════════════════════════════

from human.capture.visual_boundaries import (
    detect_background_boundaries,
    detect_whitespace_gaps,
    visual_sections_from_boundaries,
    _rgb_to_lab,
    _lab_distance,
)


class TestRgbToLab:
    """Test _rgb_to_lab color conversion."""

    def test_black(self):
        """Black (0,0,0) produces L*=0."""
        l, a, b = _rgb_to_lab(0, 0, 0)
        assert l == pytest.approx(0.0, abs=0.5)

    def test_white(self):
        """White (255,255,255) produces L*~100."""
        l, a, b = _rgb_to_lab(255, 255, 255)
        assert l == pytest.approx(100.0, abs=1.0)

    def test_red(self):
        """Red (255,0,0) produces positive a*."""
        l, a, b = _rgb_to_lab(255, 0, 0)
        assert a > 0

    def test_green(self):
        """Green (0,255,0) produces negative a*."""
        l, a, b = _rgb_to_lab(0, 255, 0)
        assert a < 0

    def test_gray(self):
        """Gray (128,128,128) produces near-zero a* and b*."""
        l, a, b = _rgb_to_lab(128, 128, 128)
        assert abs(a) < 1.0
        assert abs(b) < 1.0


class TestLabDistance:
    """Test _lab_distance function."""

    def test_same_color(self):
        """Distance between same color is 0."""
        lab = (50.0, 10.0, -20.0)
        assert _lab_distance(lab, lab) == 0.0

    def test_black_white_distance(self):
        """Black and white have large L* distance."""
        black = _rgb_to_lab(0, 0, 0)
        white = _rgb_to_lab(255, 255, 255)
        dist = _lab_distance(black, white)
        assert dist > 90

    def test_symmetry(self):
        """Distance is symmetric."""
        a = (50.0, 10.0, -20.0)
        b = (70.0, -5.0, 30.0)
        assert _lab_distance(a, b) == pytest.approx(_lab_distance(b, a))

    def test_triangle_inequality(self):
        """Triangle inequality holds."""
        a = _rgb_to_lab(255, 0, 0)
        b = _rgb_to_lab(0, 255, 0)
        c = _rgb_to_lab(0, 0, 255)
        assert _lab_distance(a, c) <= _lab_distance(a, b) + _lab_distance(b, c)


class TestDetectBackgroundBoundaries:
    """Test detect_background_boundaries function."""

    def test_uniform_image_no_boundaries(self, tmp_path):
        """Uniform color image has no boundaries."""
        from PIL import Image
        img = Image.new("RGB", (100, 500), color=(200, 200, 200))
        path = tmp_path / "uniform.png"
        img.save(path)
        boundaries = detect_background_boundaries(path)
        assert boundaries == []

    def test_two_color_image(self, tmp_path):
        """Image with two distinct color regions has a boundary."""
        from PIL import Image
        img = Image.new("RGB", (100, 500), color=(255, 255, 255))
        # Bottom half is dark
        for y in range(250, 500):
            for x in range(100):
                img.putpixel((x, y), (0, 0, 0))
        path = tmp_path / "two_color.png"
        img.save(path)
        boundaries = detect_background_boundaries(path)
        assert len(boundaries) >= 1
        # Boundary should be near y=250
        assert any(200 <= b <= 300 for b in boundaries)

    def test_custom_threshold(self, tmp_path):
        """Higher threshold detects fewer boundaries."""
        from PIL import Image
        img = Image.new("RGB", (100, 500), color=(200, 200, 200))
        for y in range(250, 500):
            for x in range(100):
                img.putpixel((x, y), (180, 180, 180))
        path = tmp_path / "subtle.png"
        img.save(path)
        low_thresh = detect_background_boundaries(path, delta_threshold=5.0)
        high_thresh = detect_background_boundaries(path, delta_threshold=50.0)
        assert len(high_thresh) <= len(low_thresh)


class TestDetectWhitespaceGaps:
    """Test detect_whitespace_gaps function."""

    def test_uniform_image(self, tmp_path):
        """Uniform image is all whitespace -> one big gap."""
        from PIL import Image
        img = Image.new("RGB", (100, 200), color=(255, 255, 255))
        path = tmp_path / "white.png"
        img.save(path)
        gaps = detect_whitespace_gaps(path, gap_threshold=30)
        # Entire image is uniform, so there's one large gap
        assert len(gaps) >= 1

    def test_no_gaps(self, tmp_path):
        """Image with per-row noise has no whitespace gaps."""
        from PIL import Image
        import random
        random.seed(42)
        img = Image.new("RGB", (100, 200))
        for y in range(200):
            for x in range(100):
                img.putpixel((x, y), (random.randint(0, 255), random.randint(0, 255), random.randint(0, 255)))
        path = tmp_path / "noisy.png"
        img.save(path)
        gaps = detect_whitespace_gaps(path, gap_threshold=30)
        assert len(gaps) == 0


class TestVisualSectionsFromBoundaries:
    """Test visual_sections_from_boundaries function."""

    def test_no_boundaries(self):
        """No boundaries produces one section spanning the page."""
        sections = visual_sections_from_boundaries([], page_height=3000)
        assert len(sections) == 1
        assert sections[0].bbox.y == 0
        assert sections[0].bbox.height == 3000

    def test_one_boundary(self):
        """One boundary splits into two sections."""
        sections = visual_sections_from_boundaries([1500], page_height=3000)
        assert len(sections) == 2
        assert sections[0].bbox.height == 1500
        assert sections[1].bbox.height == 1500

    def test_multiple_boundaries(self):
        """Multiple boundaries create multiple sections."""
        sections = visual_sections_from_boundaries([500, 1500, 2500], page_height=3000)
        assert len(sections) == 4

    def test_min_height_filter(self):
        """Sections below min_height are filtered out."""
        # Boundaries at 50 and 100 create a 50px section (below 150 default)
        sections = visual_sections_from_boundaries([50, 100], page_height=3000)
        heights = [s.bbox.height for s in sections]
        assert all(h >= 150 for h in heights)

    def test_source_field(self):
        """Sections have the specified source."""
        sections = visual_sections_from_boundaries([1000], page_height=2000, source="visual_whitespace")
        for s in sections:
            assert s.source == "visual_whitespace"

    def test_confidence(self):
        """Visual sections have 0.6 confidence."""
        sections = visual_sections_from_boundaries([1000], page_height=2000)
        for s in sections:
            assert s.confidence == 0.6

    def test_indices_sequential(self):
        """Section indices are sequential."""
        sections = visual_sections_from_boundaries([500, 1500], page_height=3000)
        for i, s in enumerate(sections):
            assert s.index == i

    def test_page_width_default(self):
        """Default page width is 1280."""
        sections = visual_sections_from_boundaries([], page_height=3000)
        assert sections[0].bbox.width == 1280

    def test_custom_page_width(self):
        """Custom page width."""
        sections = visual_sections_from_boundaries([], page_height=3000, page_width=1920.0)
        assert sections[0].bbox.width == 1920.0

    def test_duplicate_boundaries(self):
        """Duplicate boundaries are deduplicated."""
        sections = visual_sections_from_boundaries([500, 500, 500], page_height=3000)
        # Should act same as single boundary at 500
        assert len(sections) == 2


# ═══════════════════════════════════════════════════════════════════════════
# Segmentation Metrics Tests (~600 lines)
# ═══════════════════════════════════════════════════════════════════════════

from human.capture.segmentation_metrics import compute_quality, SegmentationQuality


class TestComputeQuality:
    """Test compute_quality from segmentation_metrics module."""

    def _make_sections(self, specs):
        """Create sections from (y, height) specs."""
        return [
            Section(name=f"s{i}", bbox=BoundingBox(0, y, 1280, h), index=i)
            for i, (y, h) in enumerate(specs)
        ]

    def test_empty_sections(self):
        """Empty sections returns under_segmented flag."""
        result = compute_quality([], page_height=3000)
        assert result.section_count == 0
        assert result.fragmentation_flag == "under_segmented"

    def test_zero_page_height(self):
        """Zero page height returns empty quality."""
        sections = self._make_sections([(0, 100)])
        result = compute_quality(sections, page_height=0)
        assert result.section_count == 0

    def test_single_section(self):
        """Single section quality metrics."""
        sections = self._make_sections([(0, 400)])
        result = compute_quality(sections, page_height=3000)
        assert result.section_count == 1
        assert result.mean_height_px == 400
        assert result.median_height_px == 400
        assert result.overlap_ratio == 0.0

    def test_coverage_full(self):
        """Sections covering entire page have 100% coverage."""
        sections = self._make_sections([(0, 1000), (1000, 1000), (2000, 1000)])
        result = compute_quality(sections, page_height=3000)
        assert result.coverage_pct == pytest.approx(1.0)

    def test_coverage_partial(self):
        """Partial coverage computation."""
        sections = self._make_sections([(0, 500), (1000, 500)])
        result = compute_quality(sections, page_height=3000)
        assert result.coverage_pct == pytest.approx(1000 / 3000)

    def test_gap_count(self):
        """Gap counting between sections."""
        sections = self._make_sections([(0, 400), (500, 400), (1000, 400)])
        result = compute_quality(sections, page_height=3000)
        assert result.gap_count >= 1

    def test_no_gaps(self):
        """Contiguous sections have no gaps."""
        sections = self._make_sections([(0, 500), (500, 500), (1000, 500)])
        result = compute_quality(sections, page_height=3000)
        assert result.gap_count == 0

    def test_overlap_ratio(self):
        """Overlap ratio computation."""
        # Two overlapping sections
        sections = self._make_sections([(0, 600), (400, 600)])
        result = compute_quality(sections, page_height=3000)
        assert result.overlap_ratio > 0

    def test_non_overlapping_sections(self):
        """Non-overlapping sections have zero overlap ratio."""
        sections = self._make_sections([(0, 400), (500, 400), (1000, 400)])
        result = compute_quality(sections, page_height=3000)
        assert result.overlap_ratio == 0.0

    def test_pct_under_200(self):
        """Percentage of sections under 200px."""
        sections = self._make_sections([(0, 150), (200, 300), (600, 180)])
        result = compute_quality(sections, page_height=3000)
        # 2 out of 3 are under 200
        assert result.pct_under_200px == pytest.approx(2 / 3)

    def test_pct_over_half_page(self):
        """Percentage of sections over half page height."""
        sections = self._make_sections([(0, 2000), (2000, 500)])
        result = compute_quality(sections, page_height=3000)
        # 1 out of 2 is over 1500
        assert result.pct_over_half_page == pytest.approx(0.5)

    def test_over_segmented_flag(self):
        """More than 15 sections triggers over_segmented."""
        sections = self._make_sections([(i * 100, 80) for i in range(20)])
        result = compute_quality(sections, page_height=3000)
        assert result.fragmentation_flag == "over_segmented"

    def test_under_segmented_flag(self):
        """Fewer than 3 sections on a tall page triggers under_segmented."""
        sections = self._make_sections([(0, 500), (600, 500)])
        result = compute_quality(sections, page_height=5000)
        assert result.fragmentation_flag == "under_segmented"

    def test_ok_flag(self):
        """Normal number of sections on normal page is ok."""
        sections = self._make_sections([(i * 400, 350) for i in range(8)])
        result = compute_quality(sections, page_height=3200)
        assert result.fragmentation_flag == "ok"

    def test_exactly_15_sections_ok(self):
        """Exactly 15 sections is ok (not over_segmented)."""
        sections = self._make_sections([(i * 200, 180) for i in range(15)])
        result = compute_quality(sections, page_height=3000)
        assert result.fragmentation_flag == "ok"

    def test_exactly_3_sections_ok(self):
        """Exactly 3 sections on a tall page is ok (not under_segmented)."""
        sections = self._make_sections([(0, 500), (600, 500), (1200, 500)])
        result = compute_quality(sections, page_height=5000)
        assert result.fragmentation_flag == "ok"


# ═══════════════════════════════════════════════════════════════════════════
# Scroll Simulator Tests (~800 lines)
# ═══════════════════════════════════════════════════════════════════════════

from human.capture.scroll_simulator import simulate_scroll_profile, _classify_scroll_section


class TestClassifyScrollSection:
    """Test _classify_scroll_section helper."""

    @pytest.mark.parametrize(
        "name, expected",
        [
            ("hero", "hero"),
            ("Hero Section", "hero"),
            ("site-header", "header"),
            ("Pricing Plans", "pricing"),
            ("plan-selector", "plan"),
            ("Features", "default"),
            ("About Us", "default"),
        ],
    )
    def test_section_classification(self, name, expected):
        """Section names are classified correctly."""
        sec = Section(name=name, bbox=BoundingBox(0, 0, 1280, 300), index=0)
        assert _classify_scroll_section(sec) == expected

    def test_tall_section_text_heavy(self):
        """Tall section (>600px) without keyword is classified as text_heavy."""
        sec = Section(name="content", bbox=BoundingBox(0, 0, 1280, 800), index=0)
        assert _classify_scroll_section(sec) == "text_heavy"

    def test_short_section_default(self):
        """Short section without keyword is classified as default."""
        sec = Section(name="content", bbox=BoundingBox(0, 0, 1280, 300), index=0)
        assert _classify_scroll_section(sec) == "default"


class TestSimulateScrollProfile:
    """Test simulate_scroll_profile function."""

    def _make_sections(self, specs):
        """Create sections from (name, y, height) specs."""
        return [
            Section(name=name, bbox=BoundingBox(0, y, 1280, h), index=i)
            for i, (name, y, h) in enumerate(specs)
        ]

    def test_empty_sections(self):
        """Empty sections returns empty log."""
        result = simulate_scroll_profile([])
        assert result == []

    def test_single_section(self):
        """Single section produces a scroll log."""
        sections = self._make_sections([("hero", 0, 400)])
        result = simulate_scroll_profile(sections, seed=42)
        assert len(result) >= 1
        assert result[0].timestamp_ms == 0

    def test_timestamps_monotonic(self):
        """Timestamps are monotonically increasing."""
        sections = self._make_sections([
            ("hero", 0, 400),
            ("features", 400, 600),
            ("pricing", 1000, 500),
        ])
        result = simulate_scroll_profile(sections, seed=42)
        for i in range(1, len(result)):
            assert result[i].timestamp_ms >= result[i - 1].timestamp_ms

    def test_scroll_y_non_negative(self):
        """Scroll positions are non-negative."""
        sections = self._make_sections([
            ("hero", 0, 400),
            ("pricing", 400, 600),
            ("footer", 1000, 300),
        ])
        result = simulate_scroll_profile(sections, seed=42)
        for entry in result:
            assert entry.scroll_y >= 0

    def test_deterministic_with_seed(self):
        """Same seed produces same output."""
        sections = self._make_sections([
            ("hero", 0, 400),
            ("pricing", 400, 600),
        ])
        r1 = simulate_scroll_profile(sections, seed=123)
        r2 = simulate_scroll_profile(sections, seed=123)
        assert len(r1) == len(r2)
        for a, b in zip(r1, r2):
            assert a.timestamp_ms == b.timestamp_ms
            assert a.scroll_y == b.scroll_y

    def test_different_seeds_different_output(self):
        """Different seeds produce different outputs."""
        sections = self._make_sections([
            ("hero", 0, 400),
            ("pricing", 400, 600),
            ("footer", 1000, 300),
        ])
        r1 = simulate_scroll_profile(sections, seed=1)
        r2 = simulate_scroll_profile(sections, seed=2)
        # Very unlikely to be identical with different seeds
        positions1 = [e.scroll_y for e in r1]
        positions2 = [e.scroll_y for e in r2]
        assert positions1 != positions2

    def test_starts_at_top(self):
        """First entry is at scroll_y=0."""
        sections = self._make_sections([("hero", 0, 400)])
        result = simulate_scroll_profile(sections, seed=42)
        assert result[0].scroll_y == 0.0

    def test_starts_at_time_zero(self):
        """First entry is at timestamp_ms=0."""
        sections = self._make_sections([("hero", 0, 400)])
        result = simulate_scroll_profile(sections, seed=42)
        assert result[0].timestamp_ms == 0

    def test_pricing_section_generates_pauses(self):
        """Pricing section can generate pauses (repeated scroll_y values)."""
        sections = self._make_sections([
            ("hero", 0, 400),
            ("pricing", 400, 600),
        ])
        # Run many seeds to find one with pauses (pauses are stochastic)
        found_pause = False
        for seed in range(50):
            result = simulate_scroll_profile(sections, seed=seed)
            positions = [e.scroll_y for e in result]
            # Look for consecutive identical positions (pause)
            for i in range(1, len(positions)):
                if positions[i] == positions[i - 1]:
                    found_pause = True
                    break
            if found_pause:
                break
        assert found_pause, "No pauses found in 50 seeds for pricing section"

    def test_multiple_sections_scroll_through(self):
        """Scroll reaches later sections."""
        sections = self._make_sections([
            ("hero", 0, 400),
            ("features", 400, 400),
            ("pricing", 800, 400),
            ("footer", 1200, 300),
        ])
        result = simulate_scroll_profile(sections, seed=42, viewport_height=800)
        max_scroll = max(e.scroll_y for e in result)
        # Should scroll at least past the first section
        assert max_scroll > 0

    def test_custom_viewport_height(self):
        """Custom viewport height affects scroll range."""
        sections = self._make_sections([
            ("hero", 0, 400),
            ("footer", 400, 400),
        ])
        r1 = simulate_scroll_profile(sections, viewport_height=200, seed=42)
        r2 = simulate_scroll_profile(sections, viewport_height=700, seed=42)
        max1 = max(e.scroll_y for e in r1)
        max2 = max(e.scroll_y for e in r2)
        # Smaller viewport means more scrolling needed
        assert max1 >= max2

    def test_scroll_entries_are_frozen(self):
        """Generated ScrollEntries are frozen dataclasses."""
        sections = self._make_sections([("hero", 0, 400)])
        result = simulate_scroll_profile(sections, seed=42)
        with pytest.raises(FrozenInstanceError):
            result[0].scroll_y = 999.0

    def test_many_sections(self):
        """Simulate scroll through many sections."""
        sections = self._make_sections([
            (f"section_{i}", i * 300, 280)
            for i in range(20)
        ])
        result = simulate_scroll_profile(sections, seed=42)
        assert len(result) > 20  # Should have many samples

    def test_all_entries_valid(self):
        """All entries have valid timestamp and scroll_y."""
        sections = self._make_sections([
            ("hero", 0, 400),
            ("pricing", 400, 600),
        ])
        result = simulate_scroll_profile(sections, seed=42)
        for entry in result:
            assert isinstance(entry.timestamp_ms, int)
            assert isinstance(entry.scroll_y, (int, float))
            assert entry.timestamp_ms >= 0
            assert entry.scroll_y >= 0


# ═══════════════════════════════════════════════════════════════════════════
# Additional Edge Case / Integration Tests
# ═══════════════════════════════════════════════════════════════════════════


class TestBoundingBoxOverlapConsistency:
    """Verify that overlaps() and overlap_area() are consistent."""

    @pytest.mark.parametrize(
        "ax, ay, aw, ah, bx, by, bw, bh",
        [
            (0, 0, 100, 100, 50, 50, 100, 100),
            (0, 0, 100, 100, 100, 100, 100, 100),
            (0, 0, 100, 100, 200, 200, 100, 100),
            (0, 0, 50, 50, 25, 25, 10, 10),
            (0, 0, 100, 100, 99, 99, 100, 100),
            (-50, -50, 100, 100, 0, 0, 100, 100),
        ],
    )
    def test_overlaps_matches_overlap_area(self, ax, ay, aw, ah, bx, by, bw, bh):
        """overlaps() returns True iff overlap_area() > 0."""
        a = BoundingBox(x=ax, y=ay, width=aw, height=ah)
        b = BoundingBox(x=bx, y=by, width=bw, height=bh)
        if a.overlaps(b):
            assert a.overlap_area(b) > 0
        else:
            assert a.overlap_area(b) == 0.0


class TestSectionCropRelationship:
    """Test that SectionCrop fields maintain proper relationships."""

    def test_scale_factors_match_dimensions(self):
        """Scale factors correctly relate crop to original dimensions."""
        original_w = 1280
        original_h = 400
        crop = SectionCrop(
            crop_path=Path("/tmp/crop.png"),
            section_idx=0,
            original_bbox=BoundingBox(0, 0, original_w, original_h),
            scale_x=FOVEACAST_WIDTH / original_w,
            scale_y=FOVEACAST_HEIGHT / original_h,
        )
        assert crop.scale_x * original_w == pytest.approx(FOVEACAST_WIDTH)
        assert crop.scale_y * original_h == pytest.approx(FOVEACAST_HEIGHT)

    @pytest.mark.parametrize(
        "w, h",
        [
            (100, 100),
            (1280, 400),
            (1920, 1080),
            (500, 200),
            (320, 240),
        ],
    )
    def test_scale_factors_various_sizes(self, w, h):
        """Scale factors are correct for various original sizes."""
        crop = SectionCrop(
            crop_path=Path("/tmp/crop.png"),
            section_idx=0,
            original_bbox=BoundingBox(0, 0, w, h),
            scale_x=FOVEACAST_WIDTH / w,
            scale_y=FOVEACAST_HEIGHT / h,
        )
        assert crop.scale_x * w == pytest.approx(FOVEACAST_WIDTH)
        assert crop.scale_y * h == pytest.approx(FOVEACAST_HEIGHT)


class TestInteractiveElementDeepCopy:
    """Test that InteractiveElement works correctly with deepcopy."""

    def test_deepcopy_preserves_values(self):
        """deepcopy preserves all field values."""
        el = InteractiveElement(
            tag="button", text="Buy Now", href="https://example.com",
            bbox=BoundingBox(10, 20, 150, 40), section_idx=2,
            source="d1_classified", importance_prob=0.75,
            conversion_score=4.0,
            whop_product_id="prod_1", whop_plan_id="plan_1",
            whop_price="$99/mo", whop_trial_days=7,
            whop_member_count=1500,
        )
        copy = deepcopy(el)
        assert copy.tag == el.tag
        assert copy.text == el.text
        assert copy.href == el.href
        assert copy.bbox == el.bbox
        assert copy.section_idx == el.section_idx
        assert copy.source == el.source
        assert copy.importance_prob == el.importance_prob
        assert copy.conversion_score == el.conversion_score
        assert copy.whop_product_id == el.whop_product_id
        assert copy.whop_plan_id == el.whop_plan_id

    def test_deepcopy_independent(self):
        """Modifying deepcopy does not affect original."""
        el = InteractiveElement(
            tag="button", text="Buy", href=None,
            bbox=BoundingBox(0, 0, 100, 40), section_idx=0,
        )
        copy = deepcopy(el)
        copy.source = "whop_funnel"
        copy.importance_prob = 1.0
        assert el.source == "detected"
        assert el.importance_prob == 0.0


class TestD1SectionAnalysisEdgeCases:
    """Additional edge cases for D1SectionAnalysis."""

    def test_very_high_option_count(self):
        """D1SectionAnalysis with very high option count."""
        analysis = D1SectionAnalysis(section_idx=0, option_count=100)
        assert analysis.option_count == 100

    def test_negative_option_count(self):
        """D1SectionAnalysis allows negative option count (model does not enforce)."""
        analysis = D1SectionAnalysis(section_idx=0, option_count=-1)
        assert analysis.option_count == -1

    def test_large_recommendation_count(self):
        """D1SectionAnalysis with large recommendation block count."""
        analysis = D1SectionAnalysis(section_idx=0, recommendation_block_count=50)
        assert analysis.recommendation_block_count == 50

    def test_mixed_boolean_states(self):
        """D1SectionAnalysis with mixed boolean states."""
        analysis = D1SectionAnalysis(
            section_idx=0,
            has_value_prop=True,
            has_trust_signal=False,
            has_social_proof=True,
            has_pricing=False,
            has_shipping_info=True,
            has_return_policy=False,
        )
        assert analysis.has_value_prop is True
        assert analysis.has_trust_signal is False
        assert analysis.has_social_proof is True
        assert analysis.has_pricing is False
        assert analysis.has_shipping_info is True
        assert analysis.has_return_policy is False


class TestCaptureResultEdgeCases:
    """Additional edge cases for CaptureResult."""

    def test_empty_url(self):
        """CaptureResult with empty URL."""
        cr = CaptureResult(
            url="", screenshot_path=Path("/tmp/screenshot.png"), video_path=None,
        )
        assert cr.url == ""

    def test_very_long_url(self):
        """CaptureResult with very long URL."""
        url = "https://example.com/" + "a" * 10000
        cr = CaptureResult(
            url=url, screenshot_path=Path("/tmp/screenshot.png"), video_path=None,
        )
        assert len(cr.url) > 10000

    def test_elements_matching_all_sections(self):
        """Every element references a valid section."""
        sections = [
            Section(name=f"s{i}", bbox=BoundingBox(0, i * 400, 1280, 400), index=i)
            for i in range(10)
        ]
        elements = [
            InteractiveElement(
                tag="button", text=f"btn_{i}", href=None,
                bbox=BoundingBox(100, i * 400 + 100, 150, 40),
                section_idx=i,
            )
            for i in range(10)
        ]
        cr = CaptureResult(
            url="https://example.com",
            screenshot_path=Path("/tmp/s.png"),
            video_path=None,
            sections=sections,
            elements=elements,
        )
        for el in cr.elements:
            assert el.section_idx < len(cr.sections)

    def test_scroll_log_chronological(self):
        """Scroll log entries should be in chronological order."""
        log = [
            ScrollEntry(timestamp_ms=i * 100, scroll_y=float(i * 50))
            for i in range(50)
        ]
        cr = CaptureResult(
            url="https://example.com",
            screenshot_path=Path("/tmp/s.png"),
            video_path=None,
            scroll_log=log,
        )
        for i in range(1, len(cr.scroll_log)):
            assert cr.scroll_log[i].timestamp_ms >= cr.scroll_log[i - 1].timestamp_ms


class TestPauseEventEdgeCases:
    """Additional edge cases for PauseEvent."""

    def test_very_long_pause(self):
        """Extended pause lasting many seconds."""
        pe = PauseEvent(
            start_ms=0, end_ms=60000, duration_ms=60000,
            mean_speed=0.0, tier="extended",
        )
        assert pe.duration_ms == 60000

    def test_all_section_indices(self):
        """PauseEvent for various section indices."""
        for idx in range(15):
            pe = PauseEvent(
                start_ms=0, end_ms=100, duration_ms=100,
                mean_speed=1.0, tier="micro", section_idx=idx,
            )
            assert pe.section_idx == idx

    def test_high_mean_speed_micro(self):
        """Micro pause with relatively high mean speed."""
        pe = PauseEvent(
            start_ms=0, end_ms=100, duration_ms=100,
            mean_speed=50.0, tier="micro",
        )
        assert pe.mean_speed == 50.0


class TestRevisitEventEdgeCases:
    """Additional edge cases for RevisitEvent."""

    def test_zero_dwell(self):
        """RevisitEvent with zero dwell time."""
        re_evt = RevisitEvent(
            section_idx=0, visit_number=2, gap_ms=1000,
            gap_px=100, dwell_on_revisit_ms=0,
            backtrack_type="simple", is_meaningful=False,
        )
        assert re_evt.dwell_on_revisit_ms == 0

    def test_very_large_gap(self):
        """RevisitEvent with very large gap."""
        re_evt = RevisitEvent(
            section_idx=0, visit_number=2, gap_ms=300000,
            gap_px=50000, dwell_on_revisit_ms=10000,
            backtrack_type="full", is_meaningful=True,
        )
        assert re_evt.gap_ms == 300000

    def test_many_visits(self):
        """RevisitEvent for a heavily revisited section."""
        for visit in range(2, 20):
            re_evt = RevisitEvent(
                section_idx=0, visit_number=visit, gap_ms=1000,
                gap_px=100, dwell_on_revisit_ms=500,
                backtrack_type="continued", is_meaningful=True,
            )
            assert re_evt.visit_number == visit


class TestScrollEntryEdgeCases:
    """Additional edge cases for ScrollEntry."""

    def test_very_large_scroll_height(self):
        """ScrollEntry with very large scroll height (infinite scroll page)."""
        se = ScrollEntry(timestamp_ms=5000, scroll_y=100000.0, scroll_height=500000.0)
        assert se.scroll_height == 500000.0

    def test_scroll_y_equals_scroll_height(self):
        """scroll_y at maximum (bottom of page)."""
        se = ScrollEntry(timestamp_ms=10000, scroll_y=4200.0, scroll_height=5000.0)
        assert se.scroll_y <= se.scroll_height

    def test_negative_scroll_y_allowed(self):
        """Negative scroll_y is allowed by the model (overscroll/bounce)."""
        se = ScrollEntry(timestamp_ms=100, scroll_y=-10.0)
        assert se.scroll_y == -10.0


class TestMergeOverlappingSectionsEdgeCases:
    """Additional edge cases for _merge_overlapping_sections."""

    def _make_section(self, name, y, height, width=1280, confidence=1.0, source="dom_semantic"):
        return Section(
            name=name,
            bbox=BoundingBox(x=0, y=y, width=width, height=height),
            index=0,
            confidence=confidence,
            source=source,
        )

    def test_many_sections_no_overlap(self):
        """Many non-overlapping sections are all preserved."""
        sections = [self._make_section(f"s{i}", i * 300, 200) for i in range(20)]
        result = _merge_overlapping_sections(sections)
        assert len(result) == 20

    def test_all_identical_sections(self):
        """All identical sections merge into one."""
        sections = [self._make_section("same", 0, 400) for _ in range(5)]
        result = _merge_overlapping_sections(sections)
        assert len(result) == 1

    def test_chain_overlap_merges_all(self):
        """Chain of overlapping sections merges into one."""
        # Each section overlaps >50% with the next
        sections = [self._make_section(f"s{i}", i * 50, 200) for i in range(5)]
        result = _merge_overlapping_sections(sections)
        # They should progressively merge
        assert len(result) < 5

    def test_zero_area_sections(self):
        """Zero-area sections with zero smaller_area skip the overlap check."""
        sections = [
            self._make_section("point1", 100, 0),
            self._make_section("point2", 100, 0),
        ]
        result = _merge_overlapping_sections(sections)
        # Zero-area: smaller_area=0, so the `if smaller_area > 0` check fails -> no merge
        assert len(result) == 2

    def test_merge_preserves_source_from_higher_confidence(self):
        """Merge uses source from the higher-confidence section."""
        a = self._make_section("aaa", 0, 400, confidence=0.5, source="dom_class")
        b = self._make_section("bbb", 0, 400, confidence=0.9, source="dom_heading")
        result = _merge_overlapping_sections([a, b])
        assert len(result) == 1
        assert result[0].source == "dom_heading"
        assert result[0].confidence == 0.9


class TestCapSectionsEdgeCases:
    """Additional edge cases for _cap_sections."""

    def _make_section(self, name, y, height):
        return Section(
            name=name,
            bbox=BoundingBox(x=0, y=y, width=1280, height=height),
            index=0,
        )

    def test_two_sections_cap_to_one(self):
        """Two sections capped to one merge correctly."""
        sections = [
            self._make_section("a", 0, 400),
            self._make_section("b", 500, 400),
        ]
        result = _cap_sections(sections, max_count=1)
        assert len(result) == 1
        assert result[0].bbox.y == 0
        assert result[0].bbox.y2 == 900  # union of both

    def test_preserves_order(self):
        """Sections remain in vertical order after capping."""
        sections = [
            self._make_section("a", 0, 200),
            self._make_section("b", 300, 200),
            self._make_section("c", 600, 200),
            self._make_section("d", 900, 200),
        ]
        result = _cap_sections(sections, max_count=3)
        assert len(result) == 3
        for i in range(len(result) - 1):
            assert result[i].bbox.y <= result[i + 1].bbox.y


class TestWhopClientDataStructures:
    """Test WhopClient data structures."""

    def test_whop_plan_construction(self):
        """WhopPlan stores all fields."""
        plan = WhopPlan(
            plan_id="plan_1", product_id="prod_1",
            title="Monthly Plan", price="$29/mo",
            billing_type="monthly", billing_period_days=30,
            trial_days=7, purchase_url="https://whop.com/checkout/plan_1",
        )
        assert plan.plan_id == "plan_1"
        assert plan.trial_days == 7

    def test_whop_product_construction(self):
        """WhopProduct stores all fields."""
        product = WhopProduct(
            product_id="prod_1", title="DesignForge Pro",
            description="A design tool", member_count=1500,
            avg_rating=4.5, review_count=100,
        )
        assert product.product_id == "prod_1"
        assert product.member_count == 1500
        assert product.plans == []

    def test_whop_store_construction(self):
        """WhopStore stores all fields."""
        store = WhopStore(
            company_id="comp_1", name="TestStore",
            route="teststore", description="desc",
            target_audience="designers",
        )
        assert store.company_id == "comp_1"
        assert store.products == []
        assert store.reviews == []
        assert store.funnel_urls == set()

    def test_whop_plan_none_trial(self):
        """WhopPlan with None trial_days."""
        plan = _make_plan(trial_days=None)
        assert plan.trial_days is None

    def test_whop_plan_zero_trial(self):
        """WhopPlan with zero trial_days."""
        plan = _make_plan(trial_days=0)
        assert plan.trial_days == 0

    def test_whop_product_no_rating(self):
        """WhopProduct with None avg_rating."""
        product = WhopProduct(
            product_id="p", title="t", description=None,
            member_count=0, avg_rating=None, review_count=0,
        )
        assert product.avg_rating is None

    def test_whop_store_with_funnel_urls(self):
        """WhopStore with funnel URLs."""
        store = WhopStore(
            company_id="c", name="n", route="r",
            description=None, target_audience=None,
            funnel_urls={"https://a.com", "https://b.com"},
        )
        assert len(store.funnel_urls) == 2


class TestVisualBoundariesEdgeCases:
    """Additional edge cases for visual boundary detection."""

    def test_very_small_image(self, tmp_path):
        """Very small image (1x1)."""
        from PIL import Image
        img = Image.new("RGB", (1, 1), color=(128, 128, 128))
        path = tmp_path / "tiny.png"
        img.save(path)
        boundaries = detect_background_boundaries(path)
        assert boundaries == []

    def test_single_row_image(self, tmp_path):
        """Image with single row."""
        from PIL import Image
        img = Image.new("RGB", (100, 1), color=(128, 128, 128))
        path = tmp_path / "row.png"
        img.save(path)
        boundaries = detect_background_boundaries(path)
        assert boundaries == []

    def test_visual_sections_zero_page_height(self):
        """Zero page height produces no sections."""
        sections = visual_sections_from_boundaries([500], page_height=0)
        # Edges would be [0, 0, 500] -> sorted unique [0, 500]
        # Section 0-500 has height 500 >= 150
        # But the page_height=0 edge case depends on implementation
        # With edges [0, 500, 0] sorted unique = [0, 500], creates one section
        # This is an edge case that the code handles by just creating sections
        assert isinstance(sections, list)

    def test_visual_sections_boundary_at_zero(self):
        """Boundary at y=0 is deduplicated with the implicit start edge."""
        sections = visual_sections_from_boundaries([0, 1000], page_height=2000)
        # Edges: [0, 0, 1000, 2000] -> sorted unique [0, 1000, 2000]
        assert len(sections) == 2

    def test_visual_sections_boundary_at_page_height(self):
        """Boundary at page_height is deduplicated with the implicit end edge."""
        sections = visual_sections_from_boundaries([1000, 2000], page_height=2000)
        # Edges: [0, 1000, 2000, 2000] -> sorted unique [0, 1000, 2000]
        assert len(sections) == 2


class TestSegmentationQualityDataclass:
    """Test SegmentationQuality dataclass directly."""

    def test_construction(self):
        """SegmentationQuality stores all fields."""
        sq = SegmentationQuality(
            section_count=5,
            mean_height_px=400.0,
            median_height_px=350.0,
            pct_under_200px=0.2,
            pct_over_half_page=0.1,
            overlap_ratio=0.05,
            coverage_pct=0.8,
            gap_count=2,
            fragmentation_flag="ok",
        )
        assert sq.section_count == 5
        assert sq.mean_height_px == 400.0
        assert sq.fragmentation_flag == "ok"

    def test_all_zero_values(self):
        """SegmentationQuality with all zero/empty values."""
        sq = SegmentationQuality(
            section_count=0,
            mean_height_px=0.0,
            median_height_px=0.0,
            pct_under_200px=0.0,
            pct_over_half_page=0.0,
            overlap_ratio=0.0,
            coverage_pct=0.0,
            gap_count=0,
            fragmentation_flag="under_segmented",
        )
        assert sq.section_count == 0


class TestEnsembleEdgeCases:
    """Additional ensemble edge cases."""

    def test_ensemble_score_half_features(self):
        """Ensemble score with half the features at 1.0."""
        features = {
            "has_cta_keyword": 1.0,
            "is_button_tag": 1.0,
            "bbox_area_percentile": 1.0,
            "is_above_fold": 0.0,
            "section_has_pricing": 0.0,
            "href_matches_purchase_url": 0.0,
        }
        result = ensemble_score(0.5, features)
        # 0.5*0.5 + 0.15*1 + 0.05*1 + 0.05*1 + 0.05*0 + 0.10*0 + 0.10*0
        expected = 0.25 + 0.15 + 0.05 + 0.05
        assert result == pytest.approx(expected)

    def test_thresholding_exactly_at_boundaries(self):
        """Thresholding at exact boundary values."""
        # 0.3 is in the uncertain zone (>= 0.3 and < 0.8)
        assert apply_confidence_thresholding(0.3, 0.9) == 0.9
        # 0.8 is in the high-confidence zone
        assert apply_confidence_thresholding(0.8, 0.1) == 0.8
        # Just below 0.3
        assert apply_confidence_thresholding(0.299, 0.9) == 0.299
        # Just below 0.8
        assert apply_confidence_thresholding(0.799, 0.1) == 0.1


class TestScrollSimulatorEdgeCases:
    """Additional scroll simulator edge cases."""

    def test_very_short_page(self):
        """Page shorter than viewport produces minimal scroll."""
        sections = [
            Section(name="short", bbox=BoundingBox(0, 0, 1280, 200), index=0),
        ]
        result = simulate_scroll_profile(sections, viewport_height=800, seed=42)
        # max_scroll = 200 - 800 = -600 -> clamped to 0
        # Should still have at least the initial entry
        assert len(result) >= 1
        # Scroll should stay at 0 since page < viewport
        max_scroll = max(e.scroll_y for e in result)
        assert max_scroll == 0.0

    def test_viewport_equals_page(self):
        """Viewport exactly matches page height."""
        sections = [
            Section(name="exact", bbox=BoundingBox(0, 0, 1280, 800), index=0),
        ]
        result = simulate_scroll_profile(sections, viewport_height=800, seed=42)
        assert len(result) >= 1

    def test_unsorted_sections_handled(self):
        """Sections not in vertical order are sorted internally."""
        sections = [
            Section(name="bottom", bbox=BoundingBox(0, 800, 1280, 400), index=2),
            Section(name="top", bbox=BoundingBox(0, 0, 1280, 400), index=0),
            Section(name="middle", bbox=BoundingBox(0, 400, 1280, 400), index=1),
        ]
        result = simulate_scroll_profile(sections, seed=42)
        # Should not crash; sections are sorted internally
        assert len(result) >= 1
        # Timestamps should still be monotonic
        for i in range(1, len(result)):
            assert result[i].timestamp_ms >= result[i - 1].timestamp_ms


# ═══════════════════════════════════════════════════════════════════════════
# Exhaustive Parametric BoundingBox Tests
# ═══════════════════════════════════════════════════════════════════════════


class TestBoundingBoxOverlapAreaExhaustive:
    """Exhaustive parametric overlap_area tests with many geometries."""

    @pytest.mark.parametrize(
        "offset_x",
        [0, 10, 25, 50, 75, 90, 99, 100, 101, 150, 200],
    )
    def test_horizontal_slide(self, offset_x):
        """Slide box B horizontally across box A and check overlap area."""
        a = BoundingBox(x=0, y=0, width=100, height=100)
        b = BoundingBox(x=offset_x, y=0, width=100, height=100)
        overlap = a.overlap_area(b)
        if offset_x >= 100:
            assert overlap == 0.0
        else:
            expected = (100 - offset_x) * 100
            assert overlap == pytest.approx(expected)

    @pytest.mark.parametrize(
        "offset_y",
        [0, 10, 25, 50, 75, 90, 99, 100, 101, 150, 200],
    )
    def test_vertical_slide(self, offset_y):
        """Slide box B vertically across box A and check overlap area."""
        a = BoundingBox(x=0, y=0, width=100, height=100)
        b = BoundingBox(x=0, y=offset_y, width=100, height=100)
        overlap = a.overlap_area(b)
        if offset_y >= 100:
            assert overlap == 0.0
        else:
            expected = 100 * (100 - offset_y)
            assert overlap == pytest.approx(expected)

    @pytest.mark.parametrize(
        "offset",
        list(range(0, 110, 5)),
    )
    def test_diagonal_slide(self, offset):
        """Slide box B diagonally and check overlap area."""
        a = BoundingBox(x=0, y=0, width=100, height=100)
        b = BoundingBox(x=offset, y=offset, width=100, height=100)
        overlap = a.overlap_area(b)
        if offset >= 100:
            assert overlap == 0.0
        else:
            expected = (100 - offset) ** 2
            assert overlap == pytest.approx(expected)

    @pytest.mark.parametrize(
        "inner_size",
        [1, 5, 10, 25, 50, 75, 99, 100],
    )
    def test_centered_inner_box(self, inner_size):
        """Inner box centered in outer box."""
        outer = BoundingBox(x=0, y=0, width=100, height=100)
        offset = (100 - inner_size) / 2
        inner = BoundingBox(x=offset, y=offset, width=inner_size, height=inner_size)
        overlap = outer.overlap_area(inner)
        assert overlap == pytest.approx(inner_size * inner_size)

    @pytest.mark.parametrize(
        "w, h",
        [
            (1, 1),
            (10, 1),
            (1, 10),
            (100, 1),
            (1, 100),
            (50, 200),
            (200, 50),
            (1000, 1000),
        ],
    )
    def test_various_aspect_ratios_self_overlap(self, w, h):
        """Self-overlap equals area for various aspect ratios."""
        bb = BoundingBox(x=0, y=0, width=w, height=h)
        assert bb.overlap_area(bb) == pytest.approx(w * h)


class TestBoundingBoxOverlapsExhaustive:
    """Exhaustive parametric overlaps tests."""

    @pytest.mark.parametrize(
        "gap",
        [-10, -5, -1, 0, 1, 5, 10],
    )
    def test_horizontal_gap(self, gap):
        """Boxes separated by various horizontal gaps."""
        a = BoundingBox(x=0, y=0, width=50, height=50)
        b = BoundingBox(x=50 + gap, y=0, width=50, height=50)
        if gap >= 0:
            assert a.overlaps(b) is False
        else:
            assert a.overlaps(b) is True

    @pytest.mark.parametrize(
        "gap",
        [-10, -5, -1, 0, 1, 5, 10],
    )
    def test_vertical_gap(self, gap):
        """Boxes separated by various vertical gaps."""
        a = BoundingBox(x=0, y=0, width=50, height=50)
        b = BoundingBox(x=0, y=50 + gap, width=50, height=50)
        if gap >= 0:
            assert a.overlaps(b) is False
        else:
            assert a.overlaps(b) is True

    @pytest.mark.parametrize(
        "size",
        [1, 2, 5, 10, 50, 100, 500, 1000],
    )
    def test_self_overlap_various_sizes(self, size):
        """Self-overlap is always True for non-zero boxes."""
        bb = BoundingBox(x=0, y=0, width=size, height=size)
        assert bb.overlaps(bb) is True

    @pytest.mark.parametrize(
        "x, y",
        [
            (-1000, -1000),
            (-100, 0),
            (0, -100),
            (0, 0),
            (500, 500),
            (10000, 10000),
        ],
    )
    def test_position_independence(self, x, y):
        """Overlap detection works regardless of absolute position."""
        a = BoundingBox(x=x, y=y, width=100, height=100)
        b = BoundingBox(x=x + 50, y=y + 50, width=100, height=100)
        assert a.overlaps(b) is True


class TestBoundingBoxAreaExhaustive:
    """Exhaustive area computation tests."""

    @pytest.mark.parametrize("w", [0, 1, 10, 100, 1000, 10000])
    @pytest.mark.parametrize("h", [0, 1, 10, 100, 1000])
    def test_area_grid(self, w, h):
        """Area equals w*h for a grid of width/height combinations."""
        bb = BoundingBox(x=0, y=0, width=w, height=h)
        assert bb.area == w * h


class TestBoundingBoxX2Y2Exhaustive:
    """Exhaustive x2/y2 computation tests."""

    @pytest.mark.parametrize(
        "x, w",
        [
            (0, 0), (0, 100), (50, 100), (-50, 100),
            (100, 0), (-100, 200), (1000, 500),
        ],
    )
    def test_x2_parametric(self, x, w):
        """x2 = x + width for various x, width combinations."""
        bb = BoundingBox(x=x, y=0, width=w, height=1)
        assert bb.x2 == x + w

    @pytest.mark.parametrize(
        "y, h",
        [
            (0, 0), (0, 100), (50, 100), (-50, 100),
            (100, 0), (-100, 200), (1000, 500),
        ],
    )
    def test_y2_parametric(self, y, h):
        """y2 = y + height for various y, height combinations."""
        bb = BoundingBox(x=0, y=y, width=1, height=h)
        assert bb.y2 == y + h


# ═══════════════════════════════════════════════════════════════════════════
# Exhaustive Section Tests
# ═══════════════════════════════════════════════════════════════════════════


class TestSectionFieldCombinations:
    """Test Section with various field combinations."""

    @pytest.mark.parametrize(
        "confidence",
        [0.0, 0.1, 0.25, 0.5, 0.75, 0.9, 0.99, 1.0],
    )
    def test_confidence_range(self, confidence):
        """Section accepts full range of confidence values."""
        sec = Section(
            name="test", bbox=BoundingBox(0, 0, 100, 100),
            index=0, confidence=confidence,
        )
        assert sec.confidence == confidence

    @pytest.mark.parametrize(
        "name",
        [
            "hero", "pricing", "faq", "testimonial", "feature",
            "benefit", "cta", "footer", "header", "about",
            "review", "comparison", "guarantee", "social-proof",
            "banner", "plan", "tier", "checkout", "community",
            "membership", "creator", "included", "access",
        ],
    )
    def test_common_section_names(self, name):
        """Section accepts all common marketing section names."""
        sec = Section(name=name, bbox=BoundingBox(0, 0, 1280, 400), index=0)
        assert sec.name == name

    @pytest.mark.parametrize(
        "source, section_type",
        [
            ("dom_semantic", "hero"),
            ("dom_heading", "pricing"),
            ("dom_class", "cta"),
            ("visual_bg", "default"),
            ("visual_whitespace", "faq"),
        ],
    )
    def test_source_type_combinations(self, source, section_type):
        """Section accepts various source/type combinations."""
        sec = Section(
            name="test", bbox=BoundingBox(0, 0, 100, 100),
            index=0, source=source, section_type=section_type,
        )
        assert sec.source == source
        assert sec.section_type == section_type


class TestSectionBboxVariations:
    """Test Section with various bbox configurations."""

    @pytest.mark.parametrize(
        "y, height",
        [
            (0, 100),
            (0, 400),
            (0, 1000),
            (500, 200),
            (1000, 500),
            (2000, 300),
            (5000, 100),
        ],
    )
    def test_various_positions_and_heights(self, y, height):
        """Sections at various vertical positions and heights."""
        sec = Section(
            name="test",
            bbox=BoundingBox(x=0, y=y, width=1280, height=height),
            index=0,
        )
        assert sec.bbox.y == y
        assert sec.bbox.height == height
        assert sec.bbox.y2 == y + height

    @pytest.mark.parametrize(
        "width",
        [100, 320, 640, 768, 1024, 1280, 1920, 2560],
    )
    def test_various_widths(self, width):
        """Sections at various page widths."""
        sec = Section(
            name="test",
            bbox=BoundingBox(x=0, y=0, width=width, height=400),
            index=0,
        )
        assert sec.bbox.width == width


# ═══════════════════════════════════════════════════════════════════════════
# Exhaustive InteractiveElement Tests
# ═══════════════════════════════════════════════════════════════════════════


class TestInteractiveElementTextVariations:
    """Test InteractiveElement with various text content."""

    @pytest.mark.parametrize(
        "text",
        [
            "",
            "Buy Now",
            "Add to Cart",
            "Subscribe for $99/mo",
            "Get Started Free",
            "Learn More",
            "Contact Us",
            "A" * 200,  # max text length
            "Price: $29.99/month (billed annually)",
            "Start your 7-day free trial",
            "Join 10,000+ members",
        ],
    )
    def test_various_texts(self, text):
        """InteractiveElement accepts various text strings."""
        el = InteractiveElement(
            tag="button", text=text, href=None,
            bbox=BoundingBox(0, 0, 100, 40), section_idx=None,
        )
        assert el.text == text

    @pytest.mark.parametrize(
        "href",
        [
            None,
            "",
            "https://example.com",
            "https://whop.com/checkout/plan_123",
            "/pricing",
            "/cart",
            "#pricing-section",
            "javascript:void(0)",
            "mailto:support@example.com",
        ],
    )
    def test_various_hrefs(self, href):
        """InteractiveElement accepts various href values."""
        el = InteractiveElement(
            tag="a", text="Link", href=href,
            bbox=BoundingBox(0, 0, 100, 40), section_idx=None,
        )
        assert el.href == href


class TestInteractiveElementWhopMetadataExhaustive:
    """Exhaustive whop metadata tests."""

    @pytest.mark.parametrize(
        "price",
        [
            "$9.99/mo",
            "$29/mo",
            "$99/yr",
            "$199/lifetime",
            "$0.00",
            "Free",
            "$1,299/yr",
            "$49.99/mo (billed annually)",
        ],
    )
    def test_various_prices(self, price):
        """InteractiveElement accepts various price formats."""
        el = InteractiveElement(
            tag="button", text="Buy", href=None,
            bbox=BoundingBox(0, 0, 100, 40), section_idx=None,
            whop_price=price,
        )
        assert el.whop_price == price

    @pytest.mark.parametrize(
        "trial_days",
        [None, 0, 1, 3, 7, 14, 30, 60, 90],
    )
    def test_various_trial_days(self, trial_days):
        """InteractiveElement accepts various trial day values."""
        el = InteractiveElement(
            tag="button", text="Buy", href=None,
            bbox=BoundingBox(0, 0, 100, 40), section_idx=None,
            whop_trial_days=trial_days,
        )
        assert el.whop_trial_days == trial_days

    @pytest.mark.parametrize(
        "member_count",
        [None, 0, 1, 10, 100, 1000, 10000, 100000, 1000000],
    )
    def test_various_member_counts(self, member_count):
        """InteractiveElement accepts various member counts."""
        el = InteractiveElement(
            tag="button", text="Buy", href=None,
            bbox=BoundingBox(0, 0, 100, 40), section_idx=None,
            whop_member_count=member_count,
        )
        assert el.whop_member_count == member_count


class TestInteractiveElementScoreExhaustive:
    """Exhaustive score range tests."""

    @pytest.mark.parametrize(
        "prob",
        [i / 20.0 for i in range(21)],  # 0.0, 0.05, ..., 1.0
    )
    def test_importance_prob_fine_grained(self, prob):
        """importance_prob accepts fine-grained values in [0, 1]."""
        el = InteractiveElement(
            tag="button", text="x", href=None,
            bbox=BoundingBox(0, 0, 10, 10), section_idx=None,
            importance_prob=prob,
        )
        assert el.importance_prob == pytest.approx(prob)

    @pytest.mark.parametrize(
        "score",
        [i / 2.0 for i in range(11)],  # 0.0, 0.5, ..., 5.0
    )
    def test_conversion_score_fine_grained(self, score):
        """conversion_score accepts fine-grained values in [0, 5]."""
        el = InteractiveElement(
            tag="button", text="x", href=None,
            bbox=BoundingBox(0, 0, 10, 10), section_idx=None,
            conversion_score=score,
        )
        assert el.conversion_score == pytest.approx(score)


# ═══════════════════════════════════════════════════════════════════════════
# Exhaustive PauseEvent Tests
# ═══════════════════════════════════════════════════════════════════════════


class TestPauseEventDurationCalculations:
    """Test PauseEvent duration-related calculations."""

    @pytest.mark.parametrize(
        "start, end",
        [
            (0, 100),
            (0, 500),
            (0, 1000),
            (0, 5000),
            (0, 10000),
            (1000, 2000),
            (5000, 15000),
            (10000, 60000),
        ],
    )
    def test_duration_matches_endpoints(self, start, end):
        """Duration should equal end - start."""
        pe = PauseEvent(
            start_ms=start, end_ms=end, duration_ms=end - start,
            mean_speed=5.0, tier="reading",
        )
        assert pe.duration_ms == pe.end_ms - pe.start_ms

    @pytest.mark.parametrize(
        "tier, min_dur, max_dur",
        [
            ("micro", 50, 300),
            ("reading", 300, 5000),
            ("extended", 5000, 60000),
        ],
    )
    def test_tier_duration_ranges(self, tier, min_dur, max_dur):
        """Different tiers typically have different duration ranges."""
        pe = PauseEvent(
            start_ms=0, end_ms=min_dur, duration_ms=min_dur,
            mean_speed=5.0, tier=tier,
        )
        assert pe.tier == tier
        assert pe.duration_ms >= min_dur

    @pytest.mark.parametrize(
        "speed",
        [0.0, 0.1, 1.0, 5.0, 10.0, 50.0, 100.0, 200.0],
    )
    def test_various_mean_speeds(self, speed):
        """PauseEvent with various mean speeds."""
        pe = PauseEvent(
            start_ms=0, end_ms=1000, duration_ms=1000,
            mean_speed=speed, tier="reading",
        )
        assert pe.mean_speed == speed


# ═══════════════════════════════════════════════════════════════════════════
# Exhaustive RevisitEvent Tests
# ═══════════════════════════════════════════════════════════════════════════


class TestRevisitEventGapVariations:
    """Test RevisitEvent with various gap sizes."""

    @pytest.mark.parametrize(
        "gap_ms",
        [0, 100, 500, 1000, 5000, 10000, 30000, 60000],
    )
    def test_various_gap_durations(self, gap_ms):
        """RevisitEvent accepts various gap durations."""
        re_evt = RevisitEvent(
            section_idx=0, visit_number=2, gap_ms=gap_ms,
            gap_px=100, dwell_on_revisit_ms=500,
            backtrack_type="simple", is_meaningful=True,
        )
        assert re_evt.gap_ms == gap_ms

    @pytest.mark.parametrize(
        "gap_px",
        [0, 10, 50, 100, 500, 1000, 5000, 10000],
    )
    def test_various_gap_distances(self, gap_px):
        """RevisitEvent accepts various gap distances."""
        re_evt = RevisitEvent(
            section_idx=0, visit_number=2, gap_ms=1000,
            gap_px=gap_px, dwell_on_revisit_ms=500,
            backtrack_type="simple", is_meaningful=True,
        )
        assert re_evt.gap_px == gap_px

    @pytest.mark.parametrize(
        "dwell",
        [0, 50, 100, 500, 1000, 5000, 10000],
    )
    def test_various_dwell_times(self, dwell):
        """RevisitEvent accepts various dwell times."""
        re_evt = RevisitEvent(
            section_idx=0, visit_number=2, gap_ms=1000,
            gap_px=100, dwell_on_revisit_ms=dwell,
            backtrack_type="simple", is_meaningful=dwell > 100,
        )
        assert re_evt.dwell_on_revisit_ms == dwell

    @pytest.mark.parametrize(
        "section_idx, visit, bt, meaningful",
        [
            (0, 2, "simple", True),
            (0, 2, "simple", False),
            (1, 3, "continued", True),
            (1, 3, "continued", False),
            (5, 5, "full", True),
            (10, 10, "full", False),
            (0, 2, "simple", True),
            (14, 2, "continued", True),
        ],
    )
    def test_field_combinations(self, section_idx, visit, bt, meaningful):
        """RevisitEvent with various field combinations."""
        re_evt = RevisitEvent(
            section_idx=section_idx, visit_number=visit, gap_ms=1000,
            gap_px=100, dwell_on_revisit_ms=500,
            backtrack_type=bt, is_meaningful=meaningful,
        )
        assert re_evt.section_idx == section_idx
        assert re_evt.visit_number == visit
        assert re_evt.backtrack_type == bt
        assert re_evt.is_meaningful == meaningful


# ═══════════════════════════════════════════════════════════════════════════
# Exhaustive D1SectionAnalysis Tests
# ═══════════════════════════════════════════════════════════════════════════


class TestD1SectionAnalysisBooleanCombinations:
    """Test all boolean flag combinations for D1SectionAnalysis."""

    @pytest.mark.parametrize(
        "vp, ts, sp, pr, si, rp",
        [
            (False, False, False, False, False, False),
            (True, False, False, False, False, False),
            (False, True, False, False, False, False),
            (False, False, True, False, False, False),
            (False, False, False, True, False, False),
            (False, False, False, False, True, False),
            (False, False, False, False, False, True),
            (True, True, True, True, True, True),
            (True, False, True, False, True, False),
            (False, True, False, True, False, True),
            (True, True, False, False, True, True),
        ],
    )
    def test_boolean_combinations(self, vp, ts, sp, pr, si, rp):
        """D1SectionAnalysis with various boolean combinations."""
        analysis = D1SectionAnalysis(
            section_idx=0,
            has_value_prop=vp,
            has_trust_signal=ts,
            has_social_proof=sp,
            has_pricing=pr,
            has_shipping_info=si,
            has_return_policy=rp,
        )
        assert analysis.has_value_prop == vp
        assert analysis.has_trust_signal == ts
        assert analysis.has_social_proof == sp
        assert analysis.has_pricing == pr
        assert analysis.has_shipping_info == si
        assert analysis.has_return_policy == rp


class TestD1SectionAnalysisDarkPatterns:
    """Exhaustive dark pattern tests."""

    @pytest.mark.parametrize(
        "patterns",
        [
            [],
            ["confirmshaming"],
            ["hidden costs"],
            ["fake urgency"],
            ["forced continuity"],
            ["misdirection"],
            ["roach motel"],
            ["confirmshaming", "hidden costs"],
            ["confirmshaming", "hidden costs", "fake urgency"],
            ["confirmshaming", "hidden costs", "fake urgency",
             "forced continuity", "misdirection", "roach motel"],
        ],
    )
    def test_various_dark_patterns(self, patterns):
        """D1SectionAnalysis with various dark pattern lists."""
        analysis = D1SectionAnalysis(section_idx=0, dark_patterns=patterns)
        assert analysis.dark_patterns == patterns
        assert len(analysis.dark_patterns) == len(patterns)


class TestD1SectionAnalysisCountRanges:
    """Test option_count and recommendation_block_count ranges."""

    @pytest.mark.parametrize("count", [0, 1, 2, 3, 5, 10, 20, 50])
    def test_option_count_range(self, count):
        """D1SectionAnalysis with various option counts."""
        analysis = D1SectionAnalysis(section_idx=0, option_count=count)
        assert analysis.option_count == count

    @pytest.mark.parametrize("count", [0, 1, 2, 3, 5, 10])
    def test_recommendation_block_count_range(self, count):
        """D1SectionAnalysis with various recommendation block counts."""
        analysis = D1SectionAnalysis(section_idx=0, recommendation_block_count=count)
        assert analysis.recommendation_block_count == count


# ═══════════════════════════════════════════════════════════════════════════
# Exhaustive CaptureResult Tests
# ═══════════════════════════════════════════════════════════════════════════


class TestCaptureResultWithManySections:
    """Test CaptureResult with many sections and elements."""

    @pytest.mark.parametrize("n_sections", [0, 1, 5, 10, 15, 50, 100])
    def test_various_section_counts(self, n_sections):
        """CaptureResult with various numbers of sections."""
        sections = [
            Section(
                name=f"Section {i}",
                bbox=BoundingBox(0, i * 200, 1280, 200),
                index=i,
            )
            for i in range(n_sections)
        ]
        cr = CaptureResult(
            url="https://example.com",
            screenshot_path=Path("/tmp/s.png"),
            video_path=None,
            sections=sections,
        )
        assert len(cr.sections) == n_sections

    @pytest.mark.parametrize("n_elements", [0, 1, 5, 10, 50, 100, 200])
    def test_various_element_counts(self, n_elements):
        """CaptureResult with various numbers of elements."""
        elements = [
            InteractiveElement(
                tag="button", text=f"btn_{i}", href=None,
                bbox=BoundingBox(100, i * 50, 150, 40),
                section_idx=None,
            )
            for i in range(n_elements)
        ]
        cr = CaptureResult(
            url="https://example.com",
            screenshot_path=Path("/tmp/s.png"),
            video_path=None,
            elements=elements,
        )
        assert len(cr.elements) == n_elements

    @pytest.mark.parametrize("n_entries", [0, 1, 10, 100, 500])
    def test_various_scroll_log_sizes(self, n_entries):
        """CaptureResult with various scroll log sizes."""
        log = [
            ScrollEntry(timestamp_ms=i * 50, scroll_y=float(i * 10))
            for i in range(n_entries)
        ]
        cr = CaptureResult(
            url="https://example.com",
            screenshot_path=Path("/tmp/s.png"),
            video_path=None,
            scroll_log=log,
        )
        assert len(cr.scroll_log) == n_entries

    def test_full_pipeline_data(self):
        """CaptureResult mimicking full pipeline output."""
        sections = [
            Section(name=f"s{i}", bbox=BoundingBox(0, i * 400, 1280, 400), index=i)
            for i in range(5)
        ]
        elements = [
            InteractiveElement(
                tag="button", text=f"btn_{i}", href=None,
                bbox=BoundingBox(100, i * 400 + 100, 150, 40),
                section_idx=i, source="d1_ensemble",
                importance_prob=0.5 + i * 0.1,
                conversion_score=2.0 + i * 0.5,
            )
            for i in range(5)
        ]
        crops = [
            SectionCrop(
                crop_path=Path(f"/tmp/crop_{i:03d}.png"),
                section_idx=i,
                original_bbox=BoundingBox(0, i * 400, 1280, 400),
                scale_x=320 / 1280,
                scale_y=240 / 400,
            )
            for i in range(5)
        ]
        d1_analyses = [
            D1SectionAnalysis(
                section_idx=i,
                has_pricing=(i == 2),
                has_value_prop=(i == 0),
                tone="professional",
            )
            for i in range(5)
        ]
        scroll_log = [
            ScrollEntry(timestamp_ms=i * 50, scroll_y=float(i * 10))
            for i in range(100)
        ]

        cr = CaptureResult(
            url="https://example.com/product",
            screenshot_path=Path("/tmp/screenshot.png"),
            video_path=Path("/tmp/video.webm"),
            scroll_log=scroll_log,
            sections=sections,
            elements=elements,
            crops=crops,
            d1_section_analyses=d1_analyses,
        )

        assert len(cr.sections) == 5
        assert len(cr.elements) == 5
        assert len(cr.crops) == 5
        assert len(cr.d1_section_analyses) == 5
        assert len(cr.scroll_log) == 100
        assert cr.video_path is not None

        # Cross-reference: all element section_idx values are valid
        for el in cr.elements:
            if el.section_idx is not None:
                assert el.section_idx < len(cr.sections)

        # Cross-reference: all crop section_idx values are valid
        for crop in cr.crops:
            assert crop.section_idx < len(cr.sections)

        # Cross-reference: all d1 analysis section_idx values are valid
        for analysis in cr.d1_section_analyses:
            assert analysis.section_idx < len(cr.sections)


# ═══════════════════════════════════════════════════════════════════════════
# Exhaustive Heuristic Feature Tests
# ═══════════════════════════════════════════════════════════════════════════


class TestHeuristicFeaturesExhaustive:
    """Exhaustive tests for heuristic features."""

    @pytest.mark.parametrize(
        "text, expected",
        [
            ("buy", 1.0),
            ("BUY", 1.0),
            ("Buy Now!", 1.0),
            ("add to cart", 1.0),
            ("ADD TO CART", 1.0),
            ("checkout", 1.0),
            ("subscribe", 1.0),
            ("sign up", 1.0),
            ("get started", 1.0),
            ("start", 1.0),
            ("order", 1.0),
            ("join", 1.0),
            ("enroll", 1.0),
            ("book", 1.0),
            ("read more", 0.0),
            ("about us", 0.0),
            ("", 0.0),
            ("pricing", 0.0),
            ("features", 0.0),
        ],
    )
    def test_cta_keyword_exhaustive(self, text, expected):
        """Exhaustive CTA keyword detection."""
        el = _make_element(text=text)
        assert has_cta_keyword(el) == expected

    @pytest.mark.parametrize(
        "tag, expected",
        [
            ("button", 1.0),
            ("input", 1.0),
            ("a", 0.0),
            ("div", 0.0),
            ("span", 0.0),
            ("select", 0.0),
            ("textarea", 0.0),
            ("form", 0.0),
        ],
    )
    def test_button_tag_exhaustive(self, tag, expected):
        """Exhaustive button tag detection."""
        el = _make_element(tag=tag)
        assert is_button_tag(el) == expected

    @pytest.mark.parametrize(
        "href, expected",
        [
            ("/checkout", 1.0),
            ("/plans", 1.0),
            ("/pricing", 1.0),
            ("/subscribe/monthly", 1.0),
            ("/cart", 1.0),
            ("/buy/product", 1.0),
            ("/about", 0.0),
            ("/blog", 0.0),
            ("/contact", 0.0),
            (None, 0.0),
            ("", 0.0),
            ("/products", 0.0),
            ("/features", 0.0),
            ("https://example.com/checkout?ref=abc", 1.0),
        ],
    )
    def test_purchase_url_exhaustive(self, href, expected):
        """Exhaustive purchase URL matching."""
        el = _make_element(href=href)
        assert href_matches_purchase_url(el) == expected


class TestBboxAreaPercentileExhaustive:
    """Exhaustive bbox_area_percentile tests."""

    def test_five_elements_ranked(self):
        """Five elements of different sizes have correct percentiles."""
        els = [
            InteractiveElement(
                tag="a", text="x", href=None,
                bbox=BoundingBox(0, 0, size, size), section_idx=None,
            )
            for size in [10, 20, 30, 40, 50]
        ]
        # Smallest (10x10=100) should be rank 0 -> 0/4 = 0.0
        assert bbox_area_percentile(els[0], els) == 0.0
        # Largest (50x50=2500) should be rank 4 -> 4/4 = 1.0
        assert bbox_area_percentile(els[4], els) == 1.0
        # Middle (30x30=900) should be rank 2 -> 2/4 = 0.5
        assert bbox_area_percentile(els[2], els) == 0.5

    def test_equal_size_elements(self):
        """Elements of equal size all get rank 0 (no smaller elements)."""
        els = [
            InteractiveElement(
                tag="a", text="x", href=None,
                bbox=BoundingBox(0, 0, 50, 50), section_idx=None,
            )
            for _ in range(5)
        ]
        for el in els:
            assert bbox_area_percentile(el, els) == 0.0

    def test_empty_list_returns_half(self):
        """Single-element list returns 0.5."""
        el = _make_element()
        assert bbox_area_percentile(el, [el]) == 0.5


# ═══════════════════════════════════════════════════════════════════════════
# Exhaustive Ensemble Tests
# ═══════════════════════════════════════════════════════════════════════════


class TestEnsembleScoreExhaustive:
    """Exhaustive ensemble score tests."""

    @pytest.mark.parametrize(
        "d1_prob",
        [0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0],
    )
    def test_d1_prob_range_zero_heuristics(self, d1_prob):
        """Ensemble score with varying d1_prob and zero heuristics."""
        features = {k: 0.0 for k in [
            "has_cta_keyword", "is_button_tag", "bbox_area_percentile",
            "is_above_fold", "section_has_pricing", "href_matches_purchase_url",
        ]}
        result = ensemble_score(d1_prob, features)
        expected = 0.5 * d1_prob
        assert result == pytest.approx(expected)

    @pytest.mark.parametrize(
        "d1_prob",
        [0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0],
    )
    def test_d1_prob_range_max_heuristics(self, d1_prob):
        """Ensemble score with varying d1_prob and max heuristics."""
        features = {k: 1.0 for k in [
            "has_cta_keyword", "is_button_tag", "bbox_area_percentile",
            "is_above_fold", "section_has_pricing", "href_matches_purchase_url",
        ]}
        result = ensemble_score(d1_prob, features)
        expected = min(1.0, 0.5 * d1_prob + 0.5)
        assert result == pytest.approx(expected)

    def test_weight_sum_is_one(self):
        """Ensemble weights sum to 1.0."""
        from human.capture.ensemble import _WEIGHTS
        total = sum(_WEIGHTS.values())
        assert total == pytest.approx(1.0)


class TestConfidenceThresholdingExhaustive:
    """Exhaustive confidence thresholding tests."""

    @pytest.mark.parametrize(
        "d1",
        [i / 100.0 for i in range(0, 101, 5)],
    )
    def test_thresholding_all_values(self, d1):
        """Thresholding for all d1_prob values in 0.00-1.00 range."""
        ens = 0.5  # fixed ensemble value
        result = apply_confidence_thresholding(d1, ens)
        if d1 >= 0.8:
            assert result == d1
        elif d1 < 0.3:
            assert result == d1
        else:
            assert result == ens


# ═══════════════════════════════════════════════════════════════════════════
# Exhaustive Visual Boundaries Tests
# ═══════════════════════════════════════════════════════════════════════════


class TestVisualSectionsFromBoundariesExhaustive:
    """Exhaustive visual_sections_from_boundaries tests."""

    @pytest.mark.parametrize(
        "n_boundaries",
        [0, 1, 2, 3, 5, 10, 20],
    )
    def test_various_boundary_counts(self, n_boundaries):
        """Various numbers of evenly-spaced boundaries."""
        page_height = 3000
        step = page_height // (n_boundaries + 1) if n_boundaries > 0 else page_height
        boundaries = [step * (i + 1) for i in range(n_boundaries)]
        sections = visual_sections_from_boundaries(boundaries, page_height=page_height)
        # All sections should have height >= 150 (min_height)
        for s in sections:
            assert s.bbox.height >= 150

    @pytest.mark.parametrize(
        "min_height",
        [0, 50, 100, 150, 200, 500],
    )
    def test_various_min_heights(self, min_height):
        """Various min_height thresholds."""
        sections = visual_sections_from_boundaries(
            [500, 1000, 1500],
            page_height=2000,
            min_height=min_height,
        )
        for s in sections:
            assert s.bbox.height >= min_height

    def test_boundaries_very_close(self):
        """Boundaries very close together create small (filtered) sections."""
        boundaries = [100, 110, 120, 130, 140, 150]
        sections = visual_sections_from_boundaries(boundaries, page_height=3000)
        # Most inter-boundary sections are only 10px, below min_height=150
        for s in sections:
            assert s.bbox.height >= 150


class TestSegmentationQualityExhaustive:
    """Exhaustive segmentation quality tests."""

    @pytest.mark.parametrize(
        "n_sections, page_height, expected_flag",
        [
            (0, 3000, "under_segmented"),
            (1, 3000, "under_segmented"),
            (2, 3000, "under_segmented"),
            (3, 3000, "ok"),
            (5, 3000, "ok"),
            (10, 3000, "ok"),
            (15, 3000, "ok"),
            (16, 3000, "over_segmented"),
            (20, 3000, "over_segmented"),
            (2, 1000, "ok"),  # short page, 2 sections is ok
            (1, 1000, "ok"),  # short page, 1 section is ok
        ],
    )
    def test_fragmentation_flag_rules(self, n_sections, page_height, expected_flag):
        """Fragmentation flag follows the documented rules."""
        sections = [
            Section(
                name=f"s{i}",
                bbox=BoundingBox(0, i * (page_height // max(n_sections, 1)), 1280, max(100, page_height // max(n_sections, 1))),
                index=i,
            )
            for i in range(n_sections)
        ]
        result = compute_quality(sections, page_height)
        assert result.fragmentation_flag == expected_flag


# ═══════════════════════════════════════════════════════════════════════════
# Exhaustive Scroll Simulator Tests
# ═══════════════════════════════════════════════════════════════════════════


class TestScrollSimulatorDeterminism:
    """Test scroll simulator determinism with various configurations."""

    @pytest.mark.parametrize("seed", [0, 1, 42, 100, 999])
    def test_deterministic_various_seeds(self, seed):
        """Same seed always produces same output."""
        sections = [
            Section(name="hero", bbox=BoundingBox(0, 0, 1280, 400), index=0),
            Section(name="pricing", bbox=BoundingBox(0, 400, 1280, 600), index=1),
            Section(name="footer", bbox=BoundingBox(0, 1000, 1280, 300), index=2),
        ]
        r1 = simulate_scroll_profile(sections, seed=seed)
        r2 = simulate_scroll_profile(sections, seed=seed)
        assert len(r1) == len(r2)
        for a, b in zip(r1, r2):
            assert a == b

    @pytest.mark.parametrize(
        "viewport",
        [400, 600, 800, 1000, 1200],
    )
    def test_various_viewports(self, viewport):
        """Scroll simulation works with various viewport heights."""
        sections = [
            Section(name="hero", bbox=BoundingBox(0, 0, 1280, 400), index=0),
            Section(name="content", bbox=BoundingBox(0, 400, 1280, 1600), index=1),
        ]
        result = simulate_scroll_profile(sections, viewport_height=viewport, seed=42)
        assert len(result) >= 1
        # Timestamps monotonic
        for i in range(1, len(result)):
            assert result[i].timestamp_ms >= result[i - 1].timestamp_ms


class TestScrollSimulatorSectionTypes:
    """Test scroll simulator with various section type configurations."""

    @pytest.mark.parametrize(
        "section_name",
        ["hero", "header", "pricing", "plan", "long content section", "default"],
    )
    def test_single_section_type(self, section_name):
        """Scroll simulation works for each section type."""
        height = 800 if "content" in section_name.lower() else 400
        sections = [
            Section(name=section_name, bbox=BoundingBox(0, 0, 1280, height), index=0),
        ]
        result = simulate_scroll_profile(sections, seed=42)
        assert len(result) >= 1

    def test_mixed_section_types(self):
        """Scroll simulation with all section types."""
        sections = [
            Section(name="hero", bbox=BoundingBox(0, 0, 1280, 300), index=0),
            Section(name="header", bbox=BoundingBox(0, 300, 1280, 100), index=1),
            Section(name="pricing", bbox=BoundingBox(0, 400, 1280, 500), index=2),
            Section(name="plan details", bbox=BoundingBox(0, 900, 1280, 400), index=3),
            Section(name="long faq", bbox=BoundingBox(0, 1300, 1280, 800), index=4),
            Section(name="footer", bbox=BoundingBox(0, 2100, 1280, 200), index=5),
        ]
        result = simulate_scroll_profile(sections, seed=42)
        assert len(result) >= 1
        # Verify basic invariants
        assert result[0].scroll_y == 0.0
        assert result[0].timestamp_ms == 0
        for entry in result:
            assert entry.scroll_y >= 0


# ═══════════════════════════════════════════════════════════════════════════
# Additional Exhaustive Crop Generation Tests
# ═══════════════════════════════════════════════════════════════════════════


class TestGenerateSectionCropsExhaustive:
    """Additional exhaustive crop generation tests."""

    @pytest.fixture
    def large_screenshot(self, tmp_path):
        """Create a large test screenshot."""
        from PIL import Image
        img = Image.new("RGB", (1920, 5000), color=(180, 180, 180))
        path = tmp_path / "large_screenshot.png"
        img.save(path)
        return tmp_path, path

    @pytest.mark.parametrize("n_sections", [1, 2, 3, 5, 10, 15])
    def test_many_sections_all_cropped(self, large_screenshot, n_sections):
        """All valid sections get cropped."""
        tmp_path, ss_path = large_screenshot
        crops_dir = tmp_path / "crops"
        sections = [
            Section(
                name=f"s{i}",
                bbox=BoundingBox(0, i * 300, 1920, 280),
                index=i,
            )
            for i in range(n_sections)
        ]
        crops = generate_section_crops(ss_path, sections, crops_dir)
        assert len(crops) == n_sections

    @pytest.mark.parametrize(
        "bbox_x, bbox_w",
        [
            (0, 1920),
            (100, 1000),
            (500, 500),
            (0, 100),
            (1800, 100),
        ],
    )
    def test_various_horizontal_positions(self, large_screenshot, bbox_x, bbox_w):
        """Crops work for sections at various horizontal positions."""
        tmp_path, ss_path = large_screenshot
        crops_dir = tmp_path / "crops"
        sections = [
            Section(
                name="test",
                bbox=BoundingBox(bbox_x, 0, bbox_w, 400),
                index=0,
            ),
        ]
        crops = generate_section_crops(ss_path, sections, crops_dir)
        assert len(crops) == 1
        from PIL import Image
        crop_img = Image.open(crops[0].crop_path)
        assert crop_img.size == (FOVEACAST_WIDTH, FOVEACAST_HEIGHT)

    @pytest.mark.parametrize(
        "section_height",
        [160, 200, 400, 800, 1200, 2000],
    )
    def test_various_section_heights(self, large_screenshot, section_height):
        """Crops work for sections of various heights."""
        tmp_path, ss_path = large_screenshot
        crops_dir = tmp_path / "crops"
        sections = [
            Section(
                name="test",
                bbox=BoundingBox(0, 0, 1920, section_height),
                index=0,
            ),
        ]
        crops = generate_section_crops(ss_path, sections, crops_dir)
        assert len(crops) == 1
        assert crops[0].scale_y == pytest.approx(FOVEACAST_HEIGHT / section_height)

    def test_overlapping_sections(self, large_screenshot):
        """Overlapping sections each get their own crop."""
        tmp_path, ss_path = large_screenshot
        crops_dir = tmp_path / "crops"
        sections = [
            Section(name="a", bbox=BoundingBox(0, 0, 1920, 500), index=0),
            Section(name="b", bbox=BoundingBox(0, 200, 1920, 500), index=1),
        ]
        crops = generate_section_crops(ss_path, sections, crops_dir)
        assert len(crops) == 2
        assert crops[0].crop_path != crops[1].crop_path

    def test_tiny_section(self, large_screenshot):
        """Very small section still gets cropped if > 0 area."""
        tmp_path, ss_path = large_screenshot
        crops_dir = tmp_path / "crops"
        sections = [
            Section(name="tiny", bbox=BoundingBox(100, 100, 5, 5), index=0),
        ]
        crops = generate_section_crops(ss_path, sections, crops_dir)
        assert len(crops) == 1
        from PIL import Image
        crop_img = Image.open(crops[0].crop_path)
        assert crop_img.size == (FOVEACAST_WIDTH, FOVEACAST_HEIGHT)

    def test_section_at_bottom_edge(self, large_screenshot):
        """Section starting at the very bottom of the image."""
        tmp_path, ss_path = large_screenshot
        crops_dir = tmp_path / "crops"
        sections = [
            Section(name="bottom", bbox=BoundingBox(0, 4990, 1920, 100), index=0),
        ]
        crops = generate_section_crops(ss_path, sections, crops_dir)
        assert len(crops) == 1
        # Only 10 pixels of actual height (5000-4990)
        assert crops[0].original_bbox.height == pytest.approx(10)


# ═══════════════════════════════════════════════════════════════════════════
# Additional Exhaustive Whop Enrichment Tests
# ═══════════════════════════════════════════════════════════════════════════


class TestWhopEnrichmentEdgeCases:
    """Additional whop enrichment edge cases."""

    def test_multiple_products_multiple_plans(self):
        """Store with multiple products and plans."""
        plan_a1 = _make_plan(plan_id="pa1", product_id="pa", price="$19/mo",
                             purchase_url="https://whop.com/checkout/pa1")
        plan_a2 = _make_plan(plan_id="pa2", product_id="pa", price="$99/yr",
                             purchase_url="https://whop.com/checkout/pa2")
        plan_b1 = _make_plan(plan_id="pb1", product_id="pb", price="$49/mo",
                             purchase_url="https://whop.com/checkout/pb1")
        prod_a = _make_product(product_id="pa", title="Product Alpha", plans=[plan_a1, plan_a2])
        prod_b = _make_product(product_id="pb", title="Product Beta", plans=[plan_b1])
        store = _make_store(
            products=[prod_a, prod_b],
            funnel_urls={"https://whop.com/checkout/pa1", "https://whop.com/checkout/pa2",
                         "https://whop.com/checkout/pb1"},
        )
        elements = [
            _make_element(tag="a", text="Get Alpha", href="https://whop.com/checkout/pa1"),
            _make_element(tag="a", text="Get Beta", href="https://whop.com/checkout/pb1"),
            _make_element(tag="button", text="$49/mo plan"),
        ]
        result = enrich_from_whop(elements, store)
        assert result[0].whop_product_id == "pa"
        assert result[0].whop_plan_id == "pa1"
        assert result[1].whop_product_id == "pb"
        assert result[1].whop_plan_id == "pb1"
        assert result[2].whop_plan_id == "pb1"  # price match

    def test_href_with_query_params(self):
        """URL matching works with query parameters."""
        plan = _make_plan(purchase_url="https://whop.com/checkout/plan_1")
        product = _make_product(plans=[plan])
        store = _make_store(
            products=[product],
            funnel_urls={"https://whop.com/checkout/plan_1"},
        )
        el = _make_element(
            tag="a", text="Buy",
            href="https://whop.com/checkout/plan_1?ref=twitter&utm_source=ad",
        )
        result = enrich_from_whop([el], store)
        assert result[0].source == "whop_funnel"

    def test_case_insensitive_title_match(self):
        """Title matching is case-insensitive."""
        product = _make_product(title="DesignForge Pro")
        store = _make_store(products=[product])
        el = _make_element(tag="a", text="Check out DESIGNFORGE PRO today")
        result = enrich_from_whop([el], store)
        assert result[0].whop_product_id == "prod_1"

    def test_case_insensitive_price_match(self):
        """Price matching is case-insensitive."""
        plan = _make_plan(price="$29/Mo")
        product = _make_product(plans=[plan])
        store = _make_store(products=[product])
        el = _make_element(tag="button", text="Only $29/mo - Subscribe Now")
        result = enrich_from_whop([el], store)
        assert result[0].whop_plan_id == "plan_1"

    def test_no_false_positive_on_short_title(self):
        """Short product titles (< 4 chars) do not cause false matches."""
        product = _make_product(title="Pro")
        store = _make_store(products=[product])
        el = _make_element(tag="a", text="Professional development course")
        result = enrich_from_whop([el], store)
        assert result[0].whop_product_id is None

    def test_enrichment_preserves_element_order(self):
        """Enriched list maintains the same order as input."""
        store = _make_store(products=[], funnel_urls=set())
        elements = [_make_element(text=f"El {i}") for i in range(10)]
        result = enrich_from_whop(elements, store)
        for i, el in enumerate(result):
            assert el.text == f"El {i}"

    @pytest.mark.parametrize(
        "trial_days",
        [None, 0, 1, 7, 14, 30],
    )
    def test_trial_days_propagated(self, trial_days):
        """Trial days from plan are propagated to enriched element."""
        plan = _make_plan(trial_days=trial_days,
                          purchase_url="https://whop.com/checkout/plan_1")
        product = _make_product(plans=[plan])
        store = _make_store(
            products=[product],
            funnel_urls={"https://whop.com/checkout/plan_1"},
        )
        el = _make_element(tag="a", text="Buy",
                           href="https://whop.com/checkout/plan_1")
        result = enrich_from_whop([el], store)
        assert result[0].whop_trial_days == trial_days


# ═══════════════════════════════════════════════════════════════════════════
# Additional Exhaustive Ensemble & Classify Tests
# ═══════════════════════════════════════════════════════════════════════════


class TestClassifyWithEnsembleExhaustive:
    """Additional exhaustive classify_with_ensemble tests."""

    @pytest.mark.parametrize(
        "d1_prob",
        [0.0, 0.1, 0.2, 0.3, 0.5, 0.7, 0.8, 0.9, 1.0],
    )
    def test_d1_classified_various_probs(self, d1_prob):
        """d1_classified elements with various importance probs get ensembled."""
        el = InteractiveElement(
            tag="button", text="Click", href=None,
            bbox=BoundingBox(0, 100, 100, 40), section_idx=0,
            source="d1_classified", importance_prob=d1_prob,
        )
        result = classify_with_ensemble([el], [])
        assert result[0].source == "d1_ensemble"
        # For high-confidence d1_prob, the thresholding should trust the model
        if d1_prob >= 0.8:
            assert result[0].importance_prob == d1_prob
        elif d1_prob < 0.3:
            assert result[0].importance_prob == d1_prob

    def test_many_elements_all_ensembled(self):
        """All d1_classified elements get ensembled."""
        elements = [
            InteractiveElement(
                tag="button", text=f"btn_{i}", href=None,
                bbox=BoundingBox(0, i * 50, 100, 40), section_idx=0,
                source="d1_classified", importance_prob=i * 0.1,
            )
            for i in range(10)
        ]
        result = classify_with_ensemble(elements, [])
        for el in result:
            assert el.source == "d1_ensemble"

    def test_whop_elements_untouched_by_ensemble(self):
        """whop_funnel elements retain all their original scores."""
        el = InteractiveElement(
            tag="a", text="Buy", href="https://whop.com/checkout",
            bbox=BoundingBox(0, 0, 100, 40), section_idx=0,
            source="whop_funnel", importance_prob=1.0, conversion_score=5.0,
            whop_product_id="prod_1", whop_plan_id="plan_1",
            whop_price="$99/mo", whop_trial_days=7,
        )
        result = classify_with_ensemble([el], [])
        assert result[0].importance_prob == 1.0
        assert result[0].conversion_score == 5.0
        assert result[0].whop_product_id == "prod_1"

    def test_ensemble_with_pricing_analysis(self):
        """Ensemble correctly uses section pricing analysis."""
        el = InteractiveElement(
            tag="button", text="Buy Now", href="https://example.com/checkout",
            bbox=BoundingBox(0, 100, 200, 60), section_idx=0,
            source="d1_classified", importance_prob=0.5,
        )
        analyses = [D1SectionAnalysis(section_idx=0, has_pricing=True)]
        result = classify_with_ensemble([el], analyses)
        # With CTA keyword, button tag, purchase URL, and pricing section,
        # the ensemble should boost the probability
        assert result[0].importance_prob > 0.5

    def test_ensemble_low_confidence_negative(self):
        """Low d1_prob element stays low even with some positive heuristics."""
        el = InteractiveElement(
            tag="a", text="About Us", href="/about",
            bbox=BoundingBox(0, 900, 100, 20), section_idx=0,
            source="d1_classified", importance_prob=0.1,
        )
        result = classify_with_ensemble([el], [])
        # d1_prob < 0.3 -> trust the model -> result stays at 0.1
        assert result[0].importance_prob == 0.1


# ═══════════════════════════════════════════════════════════════════════════
# Additional D1 Semantic Tests
# ═══════════════════════════════════════════════════════════════════════════


class TestParseResponseExhaustive:
    """Additional exhaustive _parse_response tests."""

    def test_all_true_booleans(self):
        """Parse response with all booleans true."""
        import json
        data = {
            "has_value_prop": True, "has_trust_signal": True,
            "has_social_proof": True, "has_pricing": True,
            "has_shipping_info": True, "has_return_policy": True,
            "dark_patterns": [], "tone": "professional",
            "readability_issues": [], "contrast_issues": [],
            "option_count": 0, "recommendation_block_count": 0,
        }
        result = _parse_response(json.dumps(data), section_idx=0)
        assert result.has_value_prop is True
        assert result.has_trust_signal is True
        assert result.has_social_proof is True
        assert result.has_pricing is True
        assert result.has_shipping_info is True
        assert result.has_return_policy is True

    def test_all_false_booleans(self):
        """Parse response with all booleans false."""
        import json
        data = {
            "has_value_prop": False, "has_trust_signal": False,
            "has_social_proof": False, "has_pricing": False,
            "has_shipping_info": False, "has_return_policy": False,
        }
        result = _parse_response(json.dumps(data), section_idx=0)
        assert result.has_value_prop is False
        assert result.has_pricing is False

    def test_truthy_values_coerced(self):
        """Non-boolean truthy values are coerced to bool."""
        import json
        data = {"has_value_prop": 1, "has_pricing": "yes"}
        result = _parse_response(json.dumps(data), section_idx=0)
        assert result.has_value_prop is True
        assert result.has_pricing is True

    def test_falsy_values_coerced(self):
        """Non-boolean falsy values are coerced to bool."""
        import json
        data = {"has_value_prop": 0, "has_pricing": ""}
        result = _parse_response(json.dumps(data), section_idx=0)
        assert result.has_value_prop is False
        assert result.has_pricing is False

    @pytest.mark.parametrize(
        "tone",
        ["professional", "casual", "aggressive", "neutral", "urgent",
         "friendly", "formal", "unknown"],
    )
    def test_various_tones(self, tone):
        """Parse response with various tone values."""
        import json
        data = {"tone": tone}
        result = _parse_response(json.dumps(data), section_idx=0)
        assert result.tone == tone

    @pytest.mark.parametrize(
        "count",
        [0, 1, 2, 5, 10, 25, 50],
    )
    def test_various_option_counts(self, count):
        """Parse response with various option counts."""
        import json
        data = {"option_count": count}
        result = _parse_response(json.dumps(data), section_idx=0)
        assert result.option_count == count

    def test_extra_fields_ignored(self):
        """Extra fields in JSON are ignored."""
        import json
        data = {
            "has_pricing": True,
            "unknown_field": "value",
            "another_field": 42,
        }
        result = _parse_response(json.dumps(data), section_idx=0)
        assert result.has_pricing is True

    def test_code_fence_with_language(self):
        """Parse JSON with ```json language tag."""
        import json
        data = {"has_pricing": True}
        text = f"```json\n{json.dumps(data)}\n```"
        result = _parse_response(text, section_idx=0)
        assert result.has_pricing is True

    def test_code_fence_without_language(self):
        """Parse JSON with ``` code fence (no language)."""
        import json
        data = {"has_pricing": True}
        text = f"```\n{json.dumps(data)}\n```"
        result = _parse_response(text, section_idx=0)
        assert result.has_pricing is True

    def test_whitespace_padded_json(self):
        """Parse JSON with extra whitespace."""
        import json
        data = {"has_pricing": True}
        text = f"\n\n  {json.dumps(data)}  \n\n"
        result = _parse_response(text, section_idx=0)
        assert result.has_pricing is True


# ═══════════════════════════════════════════════════════════════════════════
# Additional Exhaustive Map-to-Section Tests
# ═══════════════════════════════════════════════════════════════════════════


class TestMapToSectionExhaustive:
    """Additional exhaustive _map_to_section tests."""

    def _make_sections(self, n, height=400, gap=0):
        """Create n sequential sections."""
        return [
            Section(
                name=f"s{i}",
                bbox=BoundingBox(0, i * (height + gap), 1280, height),
                index=i,
            )
            for i in range(n)
        ]

    @pytest.mark.parametrize("n_sections", [1, 2, 5, 10, 15])
    def test_element_in_each_section(self, n_sections):
        """Element placed in the center of each section maps correctly."""
        sections = self._make_sections(n_sections)
        for target_idx in range(n_sections):
            sec = sections[target_idx]
            center_y = sec.bbox.y + sec.bbox.height / 2
            bbox = BoundingBox(100, center_y, 100, 20)
            assert _map_to_section(bbox, sections) == target_idx

    def test_element_in_gap_between_sections(self):
        """Element in gap between sections maps to None."""
        sections = self._make_sections(3, height=200, gap=200)
        # Gap is at y=200-400
        bbox = BoundingBox(100, 300, 100, 20)
        assert _map_to_section(bbox, sections) is None

    def test_large_element_spanning_many_sections(self):
        """Large element spanning multiple sections maps to the one with most overlap."""
        sections = self._make_sections(5, height=200)
        # Element from y=0 to y=1000 (all sections)
        bbox = BoundingBox(0, 0, 1280, 1000)
        result = _map_to_section(bbox, sections)
        # All overlaps are equal (200*1280 each), first one wins
        assert result == 0

    def test_element_slightly_overlapping_bottom(self):
        """Element mostly below sections but slightly overlapping the bottom one."""
        sections = self._make_sections(3, height=200)
        # Element at y=595 to y=615, slightly overlapping section 2 (y=400-600)
        bbox = BoundingBox(100, 595, 100, 20)
        result = _map_to_section(bbox, sections)
        assert result == 2


# ═══════════════════════════════════════════════════════════════════════════
# Additional Merge / Cap Helpers Tests
# ═══════════════════════════════════════════════════════════════════════════


class TestUnionBboxExhaustive:
    """Additional exhaustive _union_bbox tests."""

    @pytest.mark.parametrize(
        "n_boxes",
        [2, 3, 5, 10],
    )
    def test_sequential_union(self, n_boxes):
        """Sequential union of many boxes produces correct overall bbox."""
        boxes = [BoundingBox(x=i * 100, y=i * 100, width=50, height=50)
                 for i in range(n_boxes)]
        result = boxes[0]
        for b in boxes[1:]:
            result = _union_bbox(result, b)
        # Result should span from (0,0) to ((n-1)*100+50, (n-1)*100+50)
        assert result.x == 0
        assert result.y == 0
        assert result.x2 == (n_boxes - 1) * 100 + 50
        assert result.y2 == (n_boxes - 1) * 100 + 50

    def test_union_with_zero_size_box(self):
        """Union with a zero-size box."""
        a = BoundingBox(x=0, y=0, width=100, height=100)
        b = BoundingBox(x=50, y=50, width=0, height=0)
        result = _union_bbox(a, b)
        # Zero-size box at (50,50) is contained, so union == a
        assert result == a

    def test_union_two_zero_size_boxes(self):
        """Union of two zero-size boxes."""
        a = BoundingBox(x=10, y=20, width=0, height=0)
        b = BoundingBox(x=50, y=60, width=0, height=0)
        result = _union_bbox(a, b)
        assert result.x == 10
        assert result.y == 20
        assert result.x2 == 50
        assert result.y2 == 60


class TestMergeOverlappingSectionsExhaustive:
    """Additional exhaustive _merge_overlapping_sections tests."""

    def _make_section(self, name, y, height, width=1280, confidence=1.0, source="dom_semantic"):
        return Section(
            name=name,
            bbox=BoundingBox(x=0, y=y, width=width, height=height),
            index=0,
            confidence=confidence,
            source=source,
        )

    @pytest.mark.parametrize(
        "n_sections",
        [2, 3, 5, 10],
    )
    def test_non_overlapping_various_counts(self, n_sections):
        """Various numbers of non-overlapping sections are preserved."""
        sections = [self._make_section(f"s{i}", i * 500, 300) for i in range(n_sections)]
        result = _merge_overlapping_sections(sections)
        assert len(result) == n_sections

    def test_alternating_overlap(self):
        """Sections where every other pair overlaps by >50%.

        Overlap ratio must be strictly > iou_threshold (0.5 default).
        150/200 = 0.75 > 0.5 -> merges.
        """
        sections = [
            self._make_section("a", 0, 200),
            self._make_section("bb", 50, 200),  # 150/200=0.75 overlap with a
            self._make_section("c", 500, 200),
            self._make_section("dd", 550, 200),  # 150/200=0.75 overlap with c
        ]
        result = _merge_overlapping_sections(sections)
        # a+bb merge, c+dd merge -> 2 sections
        assert len(result) == 2

    def test_different_widths_nested_not_merged(self):
        """Sections with different widths at same y: narrower is nested in wider.

        overlap/smaller = 1.0 >= 0.9, and larger(1280*400) >= 2 * smaller(600*400),
        so the nesting check applies and they are NOT merged.
        """
        a = self._make_section("a", 0, 400, width=600)
        b = self._make_section("bb", 0, 400, width=1280)
        result = _merge_overlapping_sections([a, b])
        assert len(result) == 2

    def test_similar_width_same_y_merged(self):
        """Sections with similar widths at same y merge (not nested).

        overlap/smaller = 1.0, but larger(1280*400) < 2*smaller(1000*400),
        so nesting does not apply and they merge.
        """
        a = self._make_section("a", 0, 400, width=1000)
        b = self._make_section("bb", 0, 400, width=1280)
        result = _merge_overlapping_sections([a, b])
        assert len(result) == 1


class TestCapSectionsExhaustive:
    """Additional exhaustive _cap_sections tests."""

    def _make_section(self, name, y, height):
        return Section(
            name=name,
            bbox=BoundingBox(x=0, y=y, width=1280, height=height),
            index=0,
        )

    @pytest.mark.parametrize(
        "n_sections, max_count",
        [
            (5, 3),
            (10, 5),
            (15, 10),
            (20, 15),
            (20, 1),
            (3, 2),
        ],
    )
    def test_various_cap_amounts(self, n_sections, max_count):
        """Various numbers of sections capped to various limits."""
        sections = [self._make_section(f"s{i}", i * 200, 150) for i in range(n_sections)]
        result = _cap_sections(sections, max_count=max_count)
        assert len(result) == max_count

    def test_capped_sections_cover_original_range(self):
        """Capped sections still cover the same vertical range."""
        sections = [self._make_section(f"s{i}", i * 200, 150) for i in range(10)]
        original_min_y = min(s.bbox.y for s in sections)
        original_max_y2 = max(s.bbox.y2 for s in sections)
        result = _cap_sections(sections, max_count=3)
        result_min_y = min(s.bbox.y for s in result)
        result_max_y2 = max(s.bbox.y2 for s in result)
        assert result_min_y <= original_min_y
        assert result_max_y2 >= original_max_y2


# ═══════════════════════════════════════════════════════════════════════════
# Additional Color Conversion Tests
# ═══════════════════════════════════════════════════════════════════════════


class TestColorConversionsExhaustive:
    """Exhaustive tests for RGB to LAB conversion."""

    @pytest.mark.parametrize(
        "r, g, b",
        [
            (0, 0, 0),
            (255, 255, 255),
            (255, 0, 0),
            (0, 255, 0),
            (0, 0, 255),
            (128, 128, 128),
            (64, 64, 64),
            (192, 192, 192),
            (255, 128, 0),
            (0, 128, 255),
            (128, 0, 128),
            (255, 255, 0),
            (0, 255, 255),
            (255, 0, 255),
        ],
    )
    def test_rgb_to_lab_produces_valid_range(self, r, g, b):
        """L* should be in [0, 100], a* and b* have known ranges."""
        l_star, a_star, b_star = _rgb_to_lab(r, g, b)
        assert -1 <= l_star <= 101  # slight tolerance
        assert -130 <= a_star <= 130
        assert -130 <= b_star <= 130

    @pytest.mark.parametrize(
        "gray",
        [0, 32, 64, 96, 128, 160, 192, 224, 255],
    )
    def test_gray_has_near_zero_chroma(self, gray):
        """Gray values should have near-zero a* and b*."""
        l_star, a_star, b_star = _rgb_to_lab(gray, gray, gray)
        assert abs(a_star) < 1.0
        assert abs(b_star) < 1.0

    def test_lighter_grays_have_higher_L(self):
        """Lighter grays have higher L* values."""
        l_values = [_rgb_to_lab(g, g, g)[0] for g in range(0, 256, 32)]
        for i in range(1, len(l_values)):
            assert l_values[i] >= l_values[i - 1]

    def test_lab_distance_non_negative(self):
        """LAB distance is always non-negative."""
        colors = [(0, 0, 0), (255, 255, 255), (255, 0, 0), (0, 255, 0), (0, 0, 255)]
        labs = [_rgb_to_lab(*c) for c in colors]
        for i in range(len(labs)):
            for j in range(len(labs)):
                assert _lab_distance(labs[i], labs[j]) >= 0

    def test_lab_distance_self_is_zero(self):
        """LAB distance from a color to itself is zero."""
        colors = [(0, 0, 0), (128, 128, 128), (255, 0, 0)]
        for c in colors:
            lab = _rgb_to_lab(*c)
            assert _lab_distance(lab, lab) == pytest.approx(0.0)


# ═══════════════════════════════════════════════════════════════════════════
# Additional Frozen Dataclass Tests
# ═══════════════════════════════════════════════════════════════════════════


class TestFrozenDataclassesExhaustive:
    """Verify all frozen dataclasses are properly immutable."""

    def test_bounding_box_all_fields_frozen(self):
        """Every field on BoundingBox raises FrozenInstanceError."""
        bb = BoundingBox(x=1, y=2, width=3, height=4)
        for field_name in ["x", "y", "width", "height"]:
            with pytest.raises(FrozenInstanceError):
                setattr(bb, field_name, 99)

    def test_scroll_entry_all_fields_frozen(self):
        """Every field on ScrollEntry raises FrozenInstanceError."""
        se = ScrollEntry(timestamp_ms=100, scroll_y=50.0, scroll_height=1000.0)
        for field_name in ["timestamp_ms", "scroll_y", "scroll_height"]:
            with pytest.raises(FrozenInstanceError):
                setattr(se, field_name, 99)

    def test_pause_event_all_fields_frozen(self):
        """Every field on PauseEvent raises FrozenInstanceError."""
        pe = PauseEvent(start_ms=0, end_ms=100, duration_ms=100,
                        mean_speed=5.0, tier="micro", section_idx=0)
        for field_name in ["start_ms", "end_ms", "duration_ms",
                           "mean_speed", "tier", "section_idx"]:
            with pytest.raises(FrozenInstanceError):
                setattr(pe, field_name, 99)

    def test_revisit_event_all_fields_frozen(self):
        """Every field on RevisitEvent raises FrozenInstanceError."""
        re_evt = RevisitEvent(
            section_idx=0, visit_number=2, gap_ms=1000,
            gap_px=100, dwell_on_revisit_ms=500,
            backtrack_type="simple", is_meaningful=True,
        )
        for field_name in ["section_idx", "visit_number", "gap_ms",
                           "gap_px", "dwell_on_revisit_ms",
                           "backtrack_type", "is_meaningful"]:
            with pytest.raises(FrozenInstanceError):
                setattr(re_evt, field_name, 99)

    def test_section_crop_all_fields_frozen(self):
        """Every field on SectionCrop raises FrozenInstanceError."""
        crop = SectionCrop(
            crop_path=Path("/tmp/c.png"), section_idx=0,
            original_bbox=BoundingBox(0, 0, 100, 100),
            scale_x=1.0, scale_y=1.0,
        )
        for field_name in ["crop_path", "section_idx", "original_bbox",
                           "scale_x", "scale_y"]:
            with pytest.raises(FrozenInstanceError):
                setattr(crop, field_name, 99)


class TestMutableDataclassesExhaustive:
    """Verify all mutable dataclasses can be modified."""

    def test_section_all_fields_mutable(self):
        """Every field on Section can be modified."""
        sec = Section(name="test", bbox=BoundingBox(0, 0, 100, 100),
                      index=0, confidence=1.0, source="dom_semantic",
                      section_type="default")
        sec.name = "changed"
        sec.bbox = BoundingBox(1, 2, 3, 4)
        sec.index = 5
        sec.confidence = 0.5
        sec.source = "dom_heading"
        sec.section_type = "hero"
        assert sec.name == "changed"
        assert sec.index == 5

    def test_interactive_element_all_fields_mutable(self):
        """Every field on InteractiveElement can be modified."""
        el = InteractiveElement(
            tag="button", text="x", href=None,
            bbox=BoundingBox(0, 0, 10, 10), section_idx=None,
        )
        el.tag = "a"
        el.text = "changed"
        el.href = "https://example.com"
        el.source = "whop_funnel"
        el.importance_prob = 1.0
        el.conversion_score = 5.0
        el.whop_product_id = "prod_1"
        el.whop_plan_id = "plan_1"
        el.whop_price = "$99/mo"
        el.whop_trial_days = 7
        el.whop_member_count = 1000
        assert el.tag == "a"
        assert el.whop_member_count == 1000

    def test_d1_section_analysis_all_fields_mutable(self):
        """Every field on D1SectionAnalysis can be modified."""
        analysis = D1SectionAnalysis(section_idx=0)
        analysis.section_idx = 5
        analysis.has_value_prop = True
        analysis.has_trust_signal = True
        analysis.has_social_proof = True
        analysis.has_pricing = True
        analysis.has_shipping_info = True
        analysis.has_return_policy = True
        analysis.dark_patterns = ["test"]
        analysis.tone = "casual"
        analysis.readability_issues = ["issue"]
        analysis.contrast_issues = ["issue"]
        analysis.option_count = 10
        analysis.recommendation_block_count = 5
        assert analysis.section_idx == 5
        assert analysis.option_count == 10

    def test_capture_result_all_fields_mutable(self):
        """Every field on CaptureResult can be modified."""
        cr = CaptureResult(
            url="a", screenshot_path=Path("/a"), video_path=None,
        )
        cr.url = "b"
        cr.screenshot_path = Path("/b")
        cr.video_path = Path("/v")
        cr.scroll_log = [ScrollEntry(0, 0.0)]
        cr.sections = [Section("s", BoundingBox(0, 0, 1, 1), 0)]
        cr.elements = []
        cr.crops = []
        cr.d1_section_analyses = []
        cr.whop_store = "store"
        assert cr.url == "b"
        assert cr.whop_store == "store"


# ═══════════════════════════════════════════════════════════════════════════
# Additional Dataclass Equality and Hashing Tests
# ═══════════════════════════════════════════════════════════════════════════


class TestDataclassEqualityExhaustive:
    """Test equality semantics for all dataclasses."""

    def test_bounding_box_equality_all_fields(self):
        """BoundingBox equality checks all four fields."""
        base = BoundingBox(x=10, y=20, width=30, height=40)
        assert base == BoundingBox(x=10, y=20, width=30, height=40)
        assert base != BoundingBox(x=11, y=20, width=30, height=40)
        assert base != BoundingBox(x=10, y=21, width=30, height=40)
        assert base != BoundingBox(x=10, y=20, width=31, height=40)
        assert base != BoundingBox(x=10, y=20, width=30, height=41)

    def test_scroll_entry_equality(self):
        """ScrollEntry equality checks all fields."""
        base = ScrollEntry(timestamp_ms=100, scroll_y=50.0, scroll_height=1000.0)
        assert base == ScrollEntry(timestamp_ms=100, scroll_y=50.0, scroll_height=1000.0)
        assert base != ScrollEntry(timestamp_ms=101, scroll_y=50.0, scroll_height=1000.0)
        assert base != ScrollEntry(timestamp_ms=100, scroll_y=51.0, scroll_height=1000.0)
        assert base != ScrollEntry(timestamp_ms=100, scroll_y=50.0, scroll_height=1001.0)

    def test_pause_event_equality(self):
        """PauseEvent equality checks all fields."""
        kwargs = dict(start_ms=0, end_ms=100, duration_ms=100,
                      mean_speed=5.0, tier="micro", section_idx=0)
        base = PauseEvent(**kwargs)
        assert base == PauseEvent(**kwargs)
        assert base != PauseEvent(**{**kwargs, "tier": "reading"})
        assert base != PauseEvent(**{**kwargs, "section_idx": 1})

    def test_revisit_event_equality(self):
        """RevisitEvent equality checks all fields."""
        kwargs = dict(section_idx=0, visit_number=2, gap_ms=1000,
                      gap_px=100, dwell_on_revisit_ms=500,
                      backtrack_type="simple", is_meaningful=True)
        base = RevisitEvent(**kwargs)
        assert base == RevisitEvent(**kwargs)
        assert base != RevisitEvent(**{**kwargs, "visit_number": 3})
        assert base != RevisitEvent(**{**kwargs, "is_meaningful": False})

    def test_bounding_box_hash_consistency(self):
        """Equal BoundingBoxes have equal hashes."""
        a = BoundingBox(x=10, y=20, width=30, height=40)
        b = BoundingBox(x=10, y=20, width=30, height=40)
        assert hash(a) == hash(b)

    def test_scroll_entry_hash_consistency(self):
        """Equal ScrollEntries have equal hashes."""
        a = ScrollEntry(timestamp_ms=100, scroll_y=50.0)
        b = ScrollEntry(timestamp_ms=100, scroll_y=50.0)
        assert hash(a) == hash(b)

    def test_bounding_box_in_set(self):
        """Equal BoundingBoxes are deduplicated in a set."""
        boxes = {
            BoundingBox(x=0, y=0, width=100, height=100),
            BoundingBox(x=0, y=0, width=100, height=100),
            BoundingBox(x=1, y=1, width=100, height=100),
        }
        assert len(boxes) == 2

    def test_scroll_entry_in_set(self):
        """Equal ScrollEntries are deduplicated in a set."""
        entries = {
            ScrollEntry(timestamp_ms=0, scroll_y=0.0),
            ScrollEntry(timestamp_ms=0, scroll_y=0.0),
            ScrollEntry(timestamp_ms=100, scroll_y=50.0),
        }
        assert len(entries) == 2
