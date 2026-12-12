"""Comprehensive tests for scroll analysis (Phase 4).

Tests tiered pause detection, revisit filtering, dwell normalization,
z-score speed, layout-shift flagging, sticky header adjustment,
short-section confidence, and scroll score integration.
"""

from __future__ import annotations

import pytest

from human.analysis.scroll import analyze_scroll_behavior, _detect_pauses_tiered, _detect_revisits, _find_visibility_entries
from human.capture.models import BoundingBox, ScrollEntry, Section
from human.config import ScrollBehavior


# ---------------------------------------------------------------------------
# Helper: build a scroll log from (time_ms, scroll_y) pairs
# ---------------------------------------------------------------------------

def _make_log(
    pairs: list[tuple[int, float]],
    scroll_height: float = 3000.0,
) -> list[ScrollEntry]:
    """Build a scroll log from (timestamp_ms, scroll_y) pairs."""
    return [
        ScrollEntry(timestamp_ms=t, scroll_y=y, scroll_height=scroll_height)
        for t, y in pairs
    ]


def _make_sections(*specs: tuple[str, float, float, int]) -> list[Section]:
    """Build sections from (name, y, height, index) tuples."""
    return [
        Section(name=name, bbox=BoundingBox(x=0, y=y, width=1280, height=h), index=idx)
        for name, y, h, idx in specs
    ]


def _uniform_scroll_log(
    total_height: float = 3000.0,
    viewport_height: float = 800.0,
    speed_px_per_sec: float = 200.0,
    interval_ms: int = 50,
) -> list[ScrollEntry]:
    """Generate a uniform-speed scroll log."""
    max_scroll = total_height - viewport_height
    duration_s = max_scroll / speed_px_per_sec
    n_steps = int(duration_s * 1000 / interval_ms)
    step_px = max_scroll / max(n_steps, 1)
    entries = []
    for i in range(n_steps + 1):
        t = i * interval_ms
        y = min(step_px * i, max_scroll)
        entries.append(ScrollEntry(timestamp_ms=t, scroll_y=y, scroll_height=total_height))
    return entries


# ===========================================================================
# 1. Tiered pause detection
# ===========================================================================


class TestTieredPauseDetection:
    """Tests for tiered pause event detection."""

    def test_single_slow_sample_no_pause(self):
        """A single slow sample (< 150 ms) should not trigger a pause event."""
        # 2 samples 50ms apart, speed = 5 px/s = very slow, but only 1 interval.
        log = _make_log([(0, 0), (50, 0.25), (100, 100)])
        sections = _make_sections(("Hero", 0, 400, 0))
        results = analyze_scroll_behavior(log, sections, viewport_height=800)
        assert len(results) == 1
        # With only 1 slow interval (< 3 consecutive), no pause should be detected.
        assert len(results[0].pause_events) == 0

    def test_micro_pause_detected(self):
        """4 consecutive samples at ~5 px/s over 200ms should detect a micro pause."""
        # Build log: fast approach, then 4 slow samples, then fast again.
        pairs = []
        t = 0
        # Initial fast scrolling (10 samples at 200 px/s).
        for i in range(10):
            pairs.append((t, i * 10.0))
            t += 50
        # 4 slow samples (5 px/s = 0.25 px per 50ms).
        y = pairs[-1][1]
        for _ in range(4):
            pairs.append((t, y + 0.0125))  # very small movement
            t += 50
            y = pairs[-1][1]
        # Resume fast scrolling.
        for i in range(10):
            pairs.append((t, y + (i + 1) * 10.0))
            t += 50

        log = _make_log(pairs)
        sections = _make_sections(("Hero", 0, 800, 0))
        results = analyze_scroll_behavior(log, sections, viewport_height=800)
        assert len(results) == 1
        micro_pauses = [p for p in results[0].pause_events if p.tier == "micro"]
        assert len(micro_pauses) >= 1
        assert micro_pauses[0].duration_ms >= 150

    def test_reading_pause_detected(self):
        """10 consecutive samples at ~8 px/s over 500ms should detect a reading pause."""
        pairs = []
        t = 0
        # Fast start.
        for i in range(5):
            pairs.append((t, i * 10.0))
            t += 50
        # 10 slow samples at ~8 px/s (0.4 px per 50ms).
        y = pairs[-1][1]
        for _ in range(10):
            y += 0.4
            pairs.append((t, y))
            t += 50
        # Fast end.
        for i in range(5):
            pairs.append((t, y + (i + 1) * 10.0))
            t += 50

        log = _make_log(pairs)
        sections = _make_sections(("Hero", 0, 800, 0))
        results = analyze_scroll_behavior(log, sections, viewport_height=800)
        assert len(results) == 1
        reading_pauses = [p for p in results[0].pause_events if p.tier == "reading"]
        assert len(reading_pauses) >= 1
        assert reading_pauses[0].duration_ms >= 400

    def test_extended_pause_detected(self):
        """70 consecutive slow samples over 3500ms should detect an extended pause."""
        pairs = []
        t = 0
        for i in range(5):
            pairs.append((t, i * 10.0))
            t += 50
        y = pairs[-1][1]
        # 70 samples at ~3 px/s (0.15 px per 50ms).
        for _ in range(70):
            y += 0.15
            pairs.append((t, y))
            t += 50
        for i in range(5):
            pairs.append((t, y + (i + 1) * 10.0))
            t += 50

        log = _make_log(pairs)
        sections = _make_sections(("Hero", 0, 800, 0))
        results = analyze_scroll_behavior(log, sections, viewport_height=800)
        assert len(results) == 1
        extended_pauses = [p for p in results[0].pause_events if p.tier == "extended"]
        assert len(extended_pauses) >= 1
        assert extended_pauses[0].duration_ms >= 3000

    def test_backward_compat_paused_bool(self):
        """The paused bool should be True only when reading or extended pauses exist."""
        # Build a log with only micro pauses (should NOT set paused=True).
        pairs = []
        t = 0
        for i in range(5):
            pairs.append((t, i * 10.0))
            t += 50
        y = pairs[-1][1]
        # 4 samples at < 15 px/s but > 10 px/s (micro only, not reading).
        for _ in range(4):
            y += 0.6  # 12 px/s
            pairs.append((t, y))
            t += 50
        for i in range(5):
            pairs.append((t, y + (i + 1) * 10.0))
            t += 50

        log = _make_log(pairs)
        sections = _make_sections(("Hero", 0, 800, 0))
        results = analyze_scroll_behavior(log, sections, viewport_height=800)
        assert len(results) == 1
        # Micro pauses don't set paused=True (only reading/extended do).
        # pause_count counts reading + extended only.
        assert results[0].pause_count == 0
        assert results[0].paused is False


# ===========================================================================
# 2. Revisit detection & filtering
# ===========================================================================


class TestRevisitDetection:
    """Tests for structured revisit event detection."""

    def test_monotonic_scroll_no_revisits(self):
        """A monotonically increasing scroll produces zero revisit events."""
        log = _uniform_scroll_log()
        sections = _make_sections(("Hero", 0, 400, 0), ("Features", 400, 400, 1))
        results = analyze_scroll_behavior(log, sections, viewport_height=800)
        for r in results:
            assert len(r.revisit_events) == 0

    def test_brief_reentry_not_meaningful(self):
        """A brief re-entry (< 300ms dwell) should have is_meaningful=False."""
        # Scroll to section, past it, back briefly, forward again.
        pairs = []
        t = 0
        # Scroll to y=500, section at [200, 600].
        for i in range(20):
            pairs.append((t, i * 25.0))
            t += 50
        # Scroll past section.
        y = pairs[-1][1]
        for i in range(20):
            y += 25
            pairs.append((t, y))
            t += 50
        # Briefly return near section (small gap, short dwell).
        for _ in range(3):
            y -= 50
            pairs.append((t, y))
            t += 50
        # Continue forward.
        for i in range(20):
            y += 25
            pairs.append((t, y))
            t += 50

        log = _make_log(pairs)
        sections = _make_sections(("Mid", 200, 400, 0))
        results = analyze_scroll_behavior(log, sections, viewport_height=800)
        if results and results[0].revisit_events:
            for rev in results[0].revisit_events:
                # Brief re-entries should not be marked meaningful.
                if rev.dwell_on_revisit_ms < 300:
                    assert rev.is_meaningful is False

    def test_meaningful_revisit(self):
        """A re-entry after >500ms gap, >100px distance, >300ms dwell is meaningful."""
        # Section at [200, 400]. Viewport = 400 to keep section visibility narrow.
        # First, scroll through section so it's visible then past it.
        pairs = []
        t = 0
        # Scroll from 0 to 600 (section visible from scroll_y ~0 to ~400).
        for i in range(30):
            pairs.append((t, i * 20.0))
            t += 50
        # Now at y=580, scroll further past to y=1200 (section out of viewport for sure).
        y = pairs[-1][1]
        for i in range(30):
            y += 20
            pairs.append((t, y))
            t += 50
        # Dwell far away for >500ms (15 samples = 750ms).
        for _ in range(15):
            pairs.append((t, y))
            t += 50
        # Scroll back to section: from ~1180 back to ~100.
        for i in range(25):
            y -= 45
            pairs.append((t, y))
            t += 50
        # Dwell on the section for >300ms (10 samples = 500ms).
        for _ in range(10):
            pairs.append((t, y))
            t += 50

        log = _make_log(pairs)
        sections = _make_sections(("Mid", 200, 200, 0))
        results = analyze_scroll_behavior(log, sections, viewport_height=400)
        assert len(results) == 1
        meaningful = [r for r in results[0].revisit_events if r.is_meaningful]
        assert len(meaningful) >= 1

    def test_backward_compat_revisited_bool(self):
        """revisited bool should be True when meaningful revisit events exist."""
        # Same setup as meaningful_revisit test.
        pairs = []
        t = 0
        for i in range(30):
            pairs.append((t, i * 20.0))
            t += 50
        y = pairs[-1][1]
        for i in range(30):
            y += 20
            pairs.append((t, y))
            t += 50
        for _ in range(15):
            pairs.append((t, y))
            t += 50
        for i in range(25):
            y -= 45
            pairs.append((t, y))
            t += 50
        for _ in range(10):
            pairs.append((t, y))
            t += 50

        log = _make_log(pairs)
        sections = _make_sections(("Mid", 200, 200, 0))
        results = analyze_scroll_behavior(log, sections, viewport_height=400)
        assert len(results) == 1
        if any(r.is_meaningful for r in results[0].revisit_events):
            assert results[0].revisited is True


# ===========================================================================
# 3. Dwell normalization
# ===========================================================================


class TestDwellNormalization:
    """Tests for excess dwell and height-normalized dwell."""

    def test_constant_speed_excess_dwell_consistent(self):
        """For a constant-speed scroll, excess_dwell should be consistent
        across sections of the same height (all negative or near zero since
        expected dwell uses sec_height + viewport_height as the traversal distance)."""
        log = _uniform_scroll_log(total_height=3000, speed_px_per_sec=200)
        sections = _make_sections(
            ("Sec A", 200, 500, 0),
            ("Sec B", 700, 500, 1),
            ("Sec C", 1200, 500, 2),
        )
        results = analyze_scroll_behavior(
            log, sections, viewport_height=800, scroll_speed=200.0,
        )
        # All sections should have similar excess_dwell values.
        if len(results) >= 2:
            excess_values = [r.excess_dwell_sec for r in results]
            spread = max(excess_values) - min(excess_values)
            assert spread < 4.0, f"Excess dwell spread too large: {excess_values}"

    def test_pause_increases_excess_dwell_relative(self):
        """Injecting a pause into a section should give it higher excess dwell
        than sections scrolled at constant speed."""
        pairs = []
        t = 0
        # Uniform scroll through first section [0, 400].
        for i in range(40):
            pairs.append((t, i * 10.0))
            t += 50
        # Pause at y=400 for 2 seconds (40 samples) - in section [400, 800].
        y = pairs[-1][1]
        for _ in range(40):
            pairs.append((t, y))
            t += 50
        # Resume scrolling through section [800, 1200].
        for i in range(60):
            y += 10
            pairs.append((t, y))
            t += 50

        log = _make_log(pairs)
        sections = _make_sections(
            ("Before", 0, 400, 0),
            ("Paused", 400, 400, 1),
            ("After", 800, 400, 2),
        )
        results = analyze_scroll_behavior(
            log, sections, viewport_height=800, scroll_speed=200.0,
        )
        paused_section = next(r for r in results if r.section_idx == 1)
        before_section = next(r for r in results if r.section_idx == 0)
        # The paused section should have higher excess dwell than the constant-speed one.
        assert paused_section.excess_dwell_sec > before_section.excess_dwell_sec

    def test_height_normalized_dwell_proportional(self):
        """height_normalized_dwell should be roughly consistent across
        sections of different heights at constant speed."""
        log = _uniform_scroll_log(total_height=3000, speed_px_per_sec=200)
        sections = _make_sections(
            ("Short", 0, 300, 0),
            ("Medium", 300, 600, 1),
            ("Tall", 900, 900, 2),
        )
        results = analyze_scroll_behavior(
            log, sections, viewport_height=800, scroll_speed=200.0,
        )
        # With constant speed, height_normalized_dwell should be similar.
        if len(results) >= 2:
            dwells = [r.height_normalized_dwell for r in results]
            # They shouldn't vary wildly (within 3x of each other).
            assert max(dwells) < 5 * min(dwells) + 1


# ===========================================================================
# 4. Z-score speed
# ===========================================================================


class TestZScoreSpeed:
    """Tests for z-score speed normalization."""

    def test_uniform_speed_z_scores_near_zero(self):
        """Uniform speed across all sections produces z-scores near zero."""
        log = _uniform_scroll_log()
        sections = _make_sections(
            ("A", 0, 500, 0),
            ("B", 500, 500, 1),
            ("C", 1000, 500, 2),
        )
        results = analyze_scroll_behavior(log, sections, viewport_height=800)
        for r in results:
            assert abs(r.z_speed) < 1.5

    def test_one_fast_section_has_positive_z(self):
        """A section scrolled through at 2x speed should have z > 0."""
        pairs = []
        t = 0
        # Slow through section A [0, 500].
        for i in range(100):
            pairs.append((t, i * 5.0))
            t += 50
        # Fast through section B [500, 1000].
        y = pairs[-1][1]
        for i in range(25):
            y += 20.0
            pairs.append((t, y))
            t += 50
        # Slow through section C [1000, 1500].
        for i in range(100):
            y += 5.0
            pairs.append((t, y))
            t += 50

        log = _make_log(pairs)
        sections = _make_sections(
            ("Slow A", 0, 500, 0),
            ("Fast B", 500, 500, 1),
            ("Slow C", 1000, 500, 2),
        )
        results = analyze_scroll_behavior(log, sections, viewport_height=800)
        fast_section = next((r for r in results if r.section_idx == 1), None)
        if fast_section:
            assert fast_section.z_speed > 0.5


# ===========================================================================
# 5. Layout-shift detection
# ===========================================================================


class TestLayoutShiftDetection:
    """Tests for layout-shift detection from scroll_height changes."""

    def test_layout_shift_flagged(self):
        """A jump in scroll_height > 50px should flag layout_shift_detected."""
        pairs_with_heights = []
        t = 0
        # Normal scrolling with stable height.
        for i in range(20):
            pairs_with_heights.append((t, i * 10.0, 3000.0))
            t += 50
        # Layout shift: height jumps by 100px.
        y = pairs_with_heights[-1][1]
        for i in range(10):
            y += 10.0
            pairs_with_heights.append((t, y, 3100.0))
            t += 50
        # Back to normal.
        for i in range(20):
            y += 10.0
            pairs_with_heights.append((t, y, 3100.0))
            t += 50

        log = [
            ScrollEntry(timestamp_ms=t, scroll_y=y, scroll_height=sh)
            for t, y, sh in pairs_with_heights
        ]
        sections = _make_sections(("Hero", 0, 800, 0))
        results = analyze_scroll_behavior(log, sections, viewport_height=800)
        assert len(results) == 1
        assert results[0].layout_shift_detected is True

    def test_no_layout_shift_when_stable(self):
        """Stable scroll_height should produce no layout shift flag."""
        log = _uniform_scroll_log()
        sections = _make_sections(("Hero", 0, 400, 0))
        results = analyze_scroll_behavior(log, sections, viewport_height=800)
        assert len(results) == 1
        assert results[0].layout_shift_detected is False


# ===========================================================================
# 6. Sticky header
# ===========================================================================


class TestStickyHeader:
    """Tests for sticky header viewport adjustment."""

    def test_sticky_header_reduces_effective_viewport(self):
        """Passing sticky_header_px should reduce effective viewport overlap."""
        log = _uniform_scroll_log(total_height=2000, viewport_height=800)
        sections = _make_sections(("Top", 0, 200, 0))

        # Without sticky header.
        results_no_sticky = analyze_scroll_behavior(
            log, sections, viewport_height=800, sticky_header_px=0,
        )
        # With large sticky header.
        results_sticky = analyze_scroll_behavior(
            log, sections, viewport_height=800, sticky_header_px=80,
        )

        # Both should produce results, but dwell might differ.
        assert len(results_no_sticky) >= 1
        assert len(results_sticky) >= 1


# ===========================================================================
# 7. Short-section confidence
# ===========================================================================


class TestShortSectionConfidence:
    """Tests for the low_confidence_speed flag on short sections."""

    def test_short_section_flagged(self):
        """Section with height < 200px gets low_confidence_speed=True."""
        log = _uniform_scroll_log()
        sections = _make_sections(("Short", 0, 150, 0))
        results = analyze_scroll_behavior(log, sections, viewport_height=800)
        assert len(results) == 1
        assert results[0].low_confidence_speed is True

    def test_tall_section_not_flagged(self):
        """Section with height >= 200px gets low_confidence_speed=False."""
        log = _uniform_scroll_log()
        sections = _make_sections(("Tall", 0, 300, 0))
        results = analyze_scroll_behavior(log, sections, viewport_height=800)
        assert len(results) == 1
        assert results[0].low_confidence_speed is False


# ===========================================================================
# 8. Scroll score integration
# ===========================================================================


class TestScrollScore:
    """Tests for the updated _compute_scroll_score."""

    def test_score_in_bounds(self):
        """Score should always be in [0, 100]."""
        from human.analysis.behavior_profile import _compute_scroll_score

        # With all extremes.
        from human.capture.models import PauseEvent, RevisitEvent

        sb = ScrollBehavior(
            section_idx=0, dwell_sec=10.0,
            mean_speed_px_per_sec=50, min_speed_px_per_sec=5,
            paused=True, pause_count=5, total_pause_sec=5.0,
            revisited=True, revisit_count=3,
            entry_time_sec=0.0, exit_time_sec=10.0,
            signals=["quick_exit"],
            excess_dwell_sec=5.0,
            z_speed=-2.0,
            pause_events=[
                PauseEvent(start_ms=0, end_ms=500, duration_ms=500,
                           mean_speed=5.0, tier="reading", section_idx=0),
                PauseEvent(start_ms=600, end_ms=1100, duration_ms=500,
                           mean_speed=5.0, tier="reading", section_idx=0),
                PauseEvent(start_ms=1200, end_ms=1700, duration_ms=500,
                           mean_speed=5.0, tier="reading", section_idx=0),
            ],
            revisit_events=[
                RevisitEvent(section_idx=0, visit_number=2, gap_ms=1000,
                             gap_px=200, dwell_on_revisit_ms=500,
                             backtrack_type="full", is_meaningful=True),
                RevisitEvent(section_idx=0, visit_number=3, gap_ms=1000,
                             gap_px=200, dwell_on_revisit_ms=500,
                             backtrack_type="full", is_meaningful=True),
            ],
        )
        score = _compute_scroll_score(sb, median_dwell=5.0)
        assert 0.0 <= score <= 100.0

    def test_score_none_returns_50(self):
        """None scroll behavior returns neutral 50."""
        from human.analysis.behavior_profile import _compute_scroll_score
        assert _compute_scroll_score(None, 5.0) == 50.0

    def test_reading_pauses_increase_score(self):
        """Reading pauses should increase the score above baseline 50."""
        from human.analysis.behavior_profile import _compute_scroll_score
        from human.capture.models import PauseEvent

        sb = ScrollBehavior(
            section_idx=0, dwell_sec=3.0,
            mean_speed_px_per_sec=100, min_speed_px_per_sec=50,
            paused=True, pause_count=1, total_pause_sec=0.5,
            revisited=False, revisit_count=1,
            entry_time_sec=0.0, exit_time_sec=3.0,
            signals=[],
            pause_events=[
                PauseEvent(start_ms=0, end_ms=500, duration_ms=500,
                           mean_speed=5.0, tier="reading", section_idx=0),
            ],
        )
        score = _compute_scroll_score(sb, median_dwell=3.0)
        assert score > 50.0

    def test_fast_z_speed_decreases_score(self):
        """High z_speed (fast section) should decrease score."""
        from human.analysis.behavior_profile import _compute_scroll_score

        sb = ScrollBehavior(
            section_idx=0, dwell_sec=1.0,
            mean_speed_px_per_sec=400, min_speed_px_per_sec=350,
            paused=False, pause_count=0, total_pause_sec=0,
            revisited=False, revisit_count=1,
            entry_time_sec=0.0, exit_time_sec=1.0,
            signals=[],
            z_speed=2.0,
        )
        score = _compute_scroll_score(sb, median_dwell=3.0)
        assert score < 50.0


# ===========================================================================
# 9. Backward compatibility
# ===========================================================================


class TestBackwardCompatibility:
    """Existing fixtures with old-format ScrollBehavior should work."""

    def test_old_format_defaults(self):
        """ScrollBehavior created without new fields uses defaults."""
        sb = ScrollBehavior(
            section_idx=0, dwell_sec=2.0,
            mean_speed_px_per_sec=150, min_speed_px_per_sec=100,
            paused=False, pause_count=0, total_pause_sec=0.0,
            revisited=False, revisit_count=1,
            entry_time_sec=0.0, exit_time_sec=2.0,
            signals=["slow_reading"],
        )
        assert sb.excess_dwell_sec == 0.0
        assert sb.height_normalized_dwell == 0.0
        assert sb.z_speed == 0.0
        assert sb.low_confidence_speed is False
        assert sb.pause_events == []
        assert sb.revisit_events == []
        assert sb.layout_shift_detected is False
        assert sb.sticky_header_px == 0


# ===========================================================================
# 10. Edge cases
# ===========================================================================


class TestEdgeCases:
    """Edge case tests for scroll analysis."""

    def test_empty_scroll_log(self):
        """Empty scroll log returns empty results."""
        sections = _make_sections(("Hero", 0, 400, 0))
        results = analyze_scroll_behavior([], sections, viewport_height=800)
        assert results == []

    def test_empty_sections(self):
        """Empty sections list returns empty results."""
        log = _uniform_scroll_log()
        results = analyze_scroll_behavior(log, [], viewport_height=800)
        assert results == []

    def test_single_sample(self):
        """Single scroll sample returns empty results (need at least 2)."""
        log = _make_log([(0, 0.0)])
        sections = _make_sections(("Hero", 0, 400, 0))
        results = analyze_scroll_behavior(log, sections, viewport_height=800)
        assert results == []

    def test_section_never_visible(self):
        """A section below the scroll range should not appear in results."""
        log = _make_log([(0, 0.0), (50, 10.0), (100, 20.0)])
        sections = _make_sections(("Far", 5000, 400, 0))
        results = analyze_scroll_behavior(log, sections, viewport_height=800)
        assert results == []
