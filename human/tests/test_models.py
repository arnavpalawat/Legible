"""Tests for data models."""

from pathlib import Path

from human.capture.models import (
    BoundingBox,
    CaptureResult,
    InteractiveElement,
    ScrollEntry,
    Section,
    SectionCrop,
)


class TestBoundingBox:
    def test_properties(self):
        bb = BoundingBox(x=10, y=20, width=100, height=50)
        assert bb.x2 == 110
        assert bb.y2 == 70
        assert bb.area == 5000

    def test_overlaps_true(self):
        a = BoundingBox(x=0, y=0, width=100, height=100)
        b = BoundingBox(x=50, y=50, width=100, height=100)
        assert a.overlaps(b)
        assert b.overlaps(a)

    def test_overlaps_false(self):
        a = BoundingBox(x=0, y=0, width=100, height=100)
        b = BoundingBox(x=200, y=200, width=100, height=100)
        assert not a.overlaps(b)

    def test_overlaps_touching_edge(self):
        a = BoundingBox(x=0, y=0, width=100, height=100)
        b = BoundingBox(x=100, y=0, width=100, height=100)
        # Touching at edge — no overlap.
        assert not a.overlaps(b)

    def test_overlap_area(self):
        a = BoundingBox(x=0, y=0, width=100, height=100)
        b = BoundingBox(x=50, y=50, width=100, height=100)
        assert a.overlap_area(b) == 2500

    def test_overlap_area_disjoint(self):
        a = BoundingBox(x=0, y=0, width=10, height=10)
        b = BoundingBox(x=100, y=100, width=10, height=10)
        assert a.overlap_area(b) == 0.0

    def test_frozen(self):
        bb = BoundingBox(x=0, y=0, width=10, height=10)
        try:
            bb.x = 5  # type: ignore[misc]
            assert False, "Should raise"
        except AttributeError:
            pass


class TestSection:
    def test_creation(self):
        sec = Section(
            name="Hero",
            bbox=BoundingBox(x=0, y=0, width=1280, height=400),
            index=0,
        )
        assert sec.name == "Hero"
        assert sec.index == 0


class TestInteractiveElement:
    def test_defaults(self):
        el = InteractiveElement(
            tag="button",
            text="Buy",
            href=None,
            bbox=BoundingBox(x=0, y=0, width=100, height=40),
            section_idx=0,
        )
        assert el.source == "detected"
        assert el.importance_prob == 0.0
        assert el.conversion_score == 0

    def test_whop_funnel(self):
        el = InteractiveElement(
            tag="a",
            text="Checkout",
            href="/checkout/plan_1",
            bbox=BoundingBox(x=0, y=0, width=100, height=40),
            section_idx=0,
            source="whop_funnel",
            importance_prob=1.0,
            conversion_score=5,
        )
        assert el.source == "whop_funnel"
        assert el.conversion_score == 5


class TestSectionCrop:
    def test_creation(self):
        crop = SectionCrop(
            crop_path=Path("/tmp/crop_000.png"),
            section_idx=0,
            original_bbox=BoundingBox(x=0, y=0, width=1280, height=400),
            scale_x=240 / 1280,
            scale_y=320 / 400,
        )
        assert crop.section_idx == 0
        assert crop.scale_x < 1.0


class TestScrollEntry:
    def test_creation(self):
        entry = ScrollEntry(timestamp_ms=100, scroll_y=42.5)
        assert entry.timestamp_ms == 100
        assert entry.scroll_y == 42.5


class TestCaptureResult:
    def test_defaults(self):
        result = CaptureResult(
            url="https://example.com",
            screenshot_path=Path("/tmp/screenshot.png"),
            video_path=None,
        )
        assert result.url == "https://example.com"
        assert result.scroll_log == []
        assert result.sections == []
        assert result.elements == []
        assert result.crops == []
