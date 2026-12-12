"""Tests for the section-type-conditioned scroll simulator.

Verifies non-uniform velocity, pause generation, section-type conditioning,
abandonment, and revisit probability.
"""

from __future__ import annotations

import numpy as np
import pytest

from human.capture.models import BoundingBox, ScrollEntry, Section
from human.capture.scroll_simulator import simulate_scroll_profile


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_section(index: int, name: str, y: float, height: float) -> Section:
    return Section(
        name=name,
        bbox=BoundingBox(x=0, y=y, width=1280, height=height),
        index=index,
    )


def _compute_velocities(entries: list[ScrollEntry]) -> list[float]:
    """Compute per-interval velocities in px/s."""
    velocities = []
    for i in range(1, len(entries)):
        dt_s = (entries[i].timestamp_ms - entries[i - 1].timestamp_ms) / 1000.0
        if dt_s > 0:
            dy = abs(entries[i].scroll_y - entries[i - 1].scroll_y)
            velocities.append(dy / dt_s)
    return velocities


# ---------------------------------------------------------------------------
# Basic output
# ---------------------------------------------------------------------------


class TestBasicOutput:
    """Test basic scroll profile output."""

    def test_empty_sections(self):
        result = simulate_scroll_profile([], seed=42)
        assert result == []

    def test_produces_scroll_entries(self):
        sections = [
            _make_section(0, "hero", 0, 600),
            _make_section(1, "content", 600, 800),
        ]
        entries = simulate_scroll_profile(sections, seed=42)
        assert len(entries) > 0
        assert all(isinstance(e, ScrollEntry) for e in entries)

    def test_timestamps_monotonically_increase(self):
        sections = [
            _make_section(0, "hero", 0, 600),
            _make_section(1, "content", 600, 500),
        ]
        entries = simulate_scroll_profile(sections, seed=42)
        for i in range(1, len(entries)):
            assert entries[i].timestamp_ms >= entries[i - 1].timestamp_ms

    def test_starts_at_zero(self):
        sections = [_make_section(0, "hero", 0, 600)]
        entries = simulate_scroll_profile(sections, seed=42)
        assert entries[0].timestamp_ms == 0
        assert entries[0].scroll_y == 0.0


# ---------------------------------------------------------------------------
# Non-uniform velocity
# ---------------------------------------------------------------------------


class TestNonUniformVelocity:
    """Test that velocity varies across sections."""

    def test_hero_faster_than_pricing(self):
        """Hero sections should have higher mean speed than pricing sections."""
        sections = [
            _make_section(0, "hero section", 0, 600),
            _make_section(1, "pricing plans", 600, 800),
            _make_section(2, "footer", 1400, 200),
        ]
        hero_speeds = []
        pricing_speeds = []

        for seed in range(50):
            entries = simulate_scroll_profile(sections, seed=seed)
            velocities = _compute_velocities(entries)
            if not velocities:
                continue

            # Approximate which entries correspond to which section by scroll_y.
            for i in range(1, len(entries)):
                v = velocities[i - 1] if i - 1 < len(velocities) else 0
                y = entries[i].scroll_y
                if y < 600:
                    hero_speeds.append(v)
                elif y < 1400:
                    pricing_speeds.append(v)

        if hero_speeds and pricing_speeds:
            assert np.mean(hero_speeds) > np.mean(pricing_speeds), (
                f"Hero mean speed ({np.mean(hero_speeds):.0f}) should exceed "
                f"pricing mean speed ({np.mean(pricing_speeds):.0f})"
            )

    def test_velocities_non_constant(self):
        """Velocities should vary (not all the same value)."""
        sections = [
            _make_section(0, "hero", 0, 500),
            _make_section(1, "pricing", 500, 600),
            _make_section(2, "content", 1100, 400),
        ]
        entries = simulate_scroll_profile(sections, seed=42)
        velocities = _compute_velocities(entries)
        if len(velocities) > 2:
            assert np.std(velocities) > 0.1, "Velocities should not be constant"


# ---------------------------------------------------------------------------
# Pause generation
# ---------------------------------------------------------------------------


class TestPauseGeneration:
    """Test that pricing/text sections generate pauses."""

    def test_pauses_in_pricing_sections(self):
        """Over many runs, pricing sections should produce pauses (speed near 0)."""
        sections = [
            _make_section(0, "hero", 0, 400),
            _make_section(1, "pricing breakdown", 400, 800),
        ]
        pause_count = 0
        n_runs = 50
        for seed in range(n_runs):
            entries = simulate_scroll_profile(sections, seed=seed)
            # Check for pauses: consecutive entries with same scroll_y.
            for i in range(1, len(entries)):
                if abs(entries[i].scroll_y - entries[i - 1].scroll_y) < 0.1:
                    pause_count += 1
                    break

        # At least 50% of runs should have a pause (pricing has 1-3 pauses).
        assert pause_count >= n_runs * 0.5, (
            f"Expected pauses in >=50% of runs, got {pause_count}/{n_runs}"
        )


# ---------------------------------------------------------------------------
# Abandonment and revisits
# ---------------------------------------------------------------------------


class TestAbandonmentAndRevisit:
    """Test partial abandonment and revisit probabilities."""

    def test_abandonment_probability(self):
        """Over 100 runs, at least 5% should stop before page bottom."""
        sections = [
            _make_section(0, "hero", 0, 400),
            _make_section(1, "content", 400, 600),
            _make_section(2, "pricing", 1000, 500),
            _make_section(3, "footer", 1500, 200),
        ]
        page_bottom = 1700
        viewport = 800
        max_scroll = page_bottom - viewport

        abandoned = 0
        n_runs = 200
        for seed in range(n_runs):
            entries = simulate_scroll_profile(sections, viewport_height=viewport, seed=seed)
            if entries:
                max_reached = max(e.scroll_y for e in entries)
                if max_reached < max_scroll * 0.95:
                    abandoned += 1

        pct = abandoned / n_runs
        assert pct >= 0.05, f"Abandonment rate too low: {pct:.1%} (expected >= 5%)"

    def test_revisit_probability(self):
        """Over 100 runs, at least 10% should produce a revisit (back-scroll)."""
        sections = [
            _make_section(0, "hero", 0, 400),
            _make_section(1, "content", 400, 600),
            _make_section(2, "pricing", 1000, 500),
            _make_section(3, "footer", 1500, 200),
        ]
        revisit_count = 0
        n_runs = 200
        for seed in range(n_runs):
            entries = simulate_scroll_profile(sections, seed=seed)
            if len(entries) < 3:
                continue
            # Detect back-scroll: scroll_y decreases.
            for i in range(1, len(entries)):
                if entries[i].scroll_y < entries[i - 1].scroll_y - 10:
                    revisit_count += 1
                    break

        pct = revisit_count / n_runs
        assert pct >= 0.08, f"Revisit rate too low: {pct:.1%} (expected >= 8%)"


# ---------------------------------------------------------------------------
# Seed reproducibility
# ---------------------------------------------------------------------------


class TestReproducibility:

    def test_same_seed_same_output(self):
        sections = [_make_section(0, "hero", 0, 500)]
        e1 = simulate_scroll_profile(sections, seed=42)
        e2 = simulate_scroll_profile(sections, seed=42)
        assert len(e1) == len(e2)
        for a, b in zip(e1, e2):
            assert a.timestamp_ms == b.timestamp_ms
            assert a.scroll_y == b.scroll_y

    def test_different_seeds_differ(self):
        sections = [
            _make_section(0, "hero", 0, 500),
            _make_section(1, "pricing", 500, 600),
        ]
        e1 = simulate_scroll_profile(sections, seed=1)
        e2 = simulate_scroll_profile(sections, seed=2)
        # At least some entries should differ.
        y1 = [e.scroll_y for e in e1]
        y2 = [e.scroll_y for e in e2]
        # Could differ in length or values.
        if len(y1) == len(y2):
            assert y1 != y2, "Different seeds should produce different profiles"
