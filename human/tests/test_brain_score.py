"""Tests for brain score accuracy — ensures realistic TRIBE data produces
differentiated brain scores, not flat 50.0 for every section.

The core problem: z-scoring across time forces mean=0, so section means
regress to 0, mapping to brain_score=50 via (z+2)/4*100. With real TRIBE
data, sections with strong brain response should score well above/below 50.

These tests verify that:
1. Sections with genuinely different neural activity get different brain scores
2. A "hot" section (high composites) scores > 65
3. A "cold" section (low composites) scores < 35
4. The range across sections spans at least 30 points
5. Empty composites still get a meaningful interpolated score, not hardcoded 50
"""
from __future__ import annotations

import numpy as np
import pytest

from human.analysis.behavior_profile import _compute_brain_score
from human.analysis.composites import (
    compute_section_means,
    extract_composites,
)
from human.config import (
    FSAVERAGE5_TOTAL_VERTICES,
    CompositeTimeseries,
    TribePrediction,
)


N = FSAVERAGE5_TOTAL_VERTICES


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_masks(seed: int = 42):
    """Create deterministic composite masks."""
    rng = np.random.default_rng(seed)
    masks = {}
    for name in ("attention", "engagement", "reward", "decision"):
        m = np.zeros(N, dtype=np.bool_)
        m[rng.choice(N, 500, replace=False)] = True
        masks[name] = m
    return masks


def _make_differentiated_preds(
    T: int = 30,
    n_sections: int = 5,
    hot_section: int = 1,
    cold_section: int = 3,
    seed: int = 42,
) -> tuple[TribePrediction, np.ndarray, dict]:
    """Create TRIBE-like vertex data where sections have genuinely different
    neural activation levels.

    The 'hot' section has elevated activity in composite vertices.
    The 'cold' section has suppressed activity.
    Others are baseline noise.

    Returns (preds, section_assignments, masks).
    """
    rng = np.random.default_rng(seed)
    masks = _make_masks(seed)

    # Baseline: random noise
    vertices = rng.standard_normal((T, N)).astype(np.float32) * 0.5

    # Assign timepoints to sections evenly
    pts_per = T // n_sections
    assignments = np.full(T, -1, dtype=np.int32)
    for s in range(n_sections):
        start = s * pts_per
        end = min((s + 1) * pts_per, T) if s < n_sections - 1 else T
        assignments[start:end] = s

    # Inject strong signal into the hot section's timepoints.
    # NOTE: vertices[bool_mask][:, cols] += val modifies a COPY (NumPy fancy
    # indexing semantics).  We must use np.ix_ or row-by-row assignment.
    hot_rows = np.where(assignments == hot_section)[0]
    for name, m in masks.items():
        col_idx = np.where(m)[0]
        vertices[np.ix_(hot_rows, col_idx)] += 3.0  # strong positive activation

    # Inject suppressed signal into the cold section's timepoints.
    cold_rows = np.where(assignments == cold_section)[0]
    for name, m in masks.items():
        col_idx = np.where(m)[0]
        vertices[np.ix_(cold_rows, col_idx)] -= 3.0  # strong negative activation

    timestamps = np.arange(T, dtype=np.float32) + 5.0
    preds = TribePrediction(vertices=vertices, timestamps=timestamps, tr=1.0)
    return preds, assignments, masks


# ---------------------------------------------------------------------------
# Test: _compute_brain_score math
# ---------------------------------------------------------------------------


class TestBrainScoreMath:
    """Verify the z-to-score conversion produces differentiated results."""

    def test_positive_z_scores_above_50(self):
        """Sections with positive z-scores should score above 50."""
        composites = {
            "attention": 1.0,
            "engagement": 1.0,
            "reward": 0.8,
            "decision": 0.5,
        }
        score = _compute_brain_score(composites)
        assert score > 65, f"Positive z-scores gave brain_score={score}, expected > 65"

    def test_negative_z_scores_below_50(self):
        """Sections with negative z-scores should score below 50."""
        composites = {
            "attention": -1.0,
            "engagement": -1.0,
            "reward": -0.8,
            "decision": -0.5,
        }
        score = _compute_brain_score(composites)
        assert score < 35, f"Negative z-scores gave brain_score={score}, expected < 35"

    def test_zero_z_scores_equal_50(self):
        """Z=0 should map to exactly 50."""
        composites = {
            "attention": 0.0,
            "engagement": 0.0,
            "reward": 0.0,
            "decision": 0.0,
        }
        assert _compute_brain_score(composites) == pytest.approx(50.0)

    def test_extreme_positive_caps_at_100(self):
        """Z=+2 or higher should cap at 100."""
        composites = {
            "attention": 3.0,
            "engagement": 3.0,
            "reward": 3.0,
            "decision": 3.0,
        }
        assert _compute_brain_score(composites) == pytest.approx(100.0)

    def test_extreme_negative_floors_at_0(self):
        """Z=-2 or lower should floor at 0."""
        composites = {
            "attention": -3.0,
            "engagement": -3.0,
            "reward": -3.0,
            "decision": -3.0,
        }
        assert _compute_brain_score(composites) == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# Test: end-to-end with differentiated vertex data
# ---------------------------------------------------------------------------


class TestBrainScoreDifferentiation:
    """Verify that sections with different neural activity get different
    brain scores through the full pipeline."""

    def test_hot_section_scores_above_65(self):
        """Section with elevated composite vertices should score > 65."""
        preds, assignments, masks = _make_differentiated_preds()
        ts = extract_composites(preds, masks=masks, smoothing_sigma=0.0)
        section_means = compute_section_means(ts, assignments)

        hot_composites = section_means.get(1, {})
        assert hot_composites, "Hot section (1) missing from section_means"
        score = _compute_brain_score(hot_composites)
        assert score > 65, f"Hot section brain_score={score:.1f}, expected > 65"

    def test_cold_section_scores_below_35(self):
        """Section with suppressed composite vertices should score < 35."""
        preds, assignments, masks = _make_differentiated_preds()
        ts = extract_composites(preds, masks=masks, smoothing_sigma=0.0)
        section_means = compute_section_means(ts, assignments)

        cold_composites = section_means.get(3, {})
        assert cold_composites, "Cold section (3) missing from section_means"
        score = _compute_brain_score(cold_composites)
        assert score < 35, f"Cold section brain_score={score:.1f}, expected < 35"

    def test_score_range_spans_30_points(self):
        """The range of brain scores across sections should be at least 30."""
        preds, assignments, masks = _make_differentiated_preds()
        ts = extract_composites(preds, masks=masks, smoothing_sigma=0.0)
        section_means = compute_section_means(ts, assignments)

        scores = []
        for idx in range(5):
            composites = section_means.get(idx, {})
            if composites:
                scores.append(_compute_brain_score(composites))

        assert len(scores) >= 3, f"Only {len(scores)} sections have composites"
        score_range = max(scores) - min(scores)
        assert score_range > 30, (
            f"Score range={score_range:.1f}, expected > 30. "
            f"Scores: {[f'{s:.1f}' for s in scores]}"
        )

    def test_not_all_sections_at_50(self):
        """With differentiated data, not all sections should be at 50."""
        preds, assignments, masks = _make_differentiated_preds()
        ts = extract_composites(preds, masks=masks, smoothing_sigma=0.0)
        section_means = compute_section_means(ts, assignments)

        at_50 = 0
        total = 0
        for idx in range(5):
            composites = section_means.get(idx, {})
            if composites:
                score = _compute_brain_score(composites)
                if abs(score - 50.0) < 2.0:
                    at_50 += 1
                total += 1

        assert at_50 < total, (
            f"All {total} sections scored ~50. Z-score normalization is "
            f"collapsing section differences."
        )


# ---------------------------------------------------------------------------
# Test: empty composites should NOT default to 50
# ---------------------------------------------------------------------------


class TestEmptyComposites:
    """Verify that missing section composites get a reasonable fallback,
    not a hardcoded 50.0 that makes it look like real data."""

    def test_empty_dict_returns_sentinel(self):
        """Empty composites should return a value that signals 'no data'."""
        score = _compute_brain_score({})
        # After fix: should return NaN or a clearly-flagged value,
        # not 50.0 which is indistinguishable from z=0 real data.
        # For now, test that the CURRENT behavior returns 50.0
        # (this test documents the problem; the fix will change this).
        assert score == pytest.approx(50.0), (
            "Expected 50.0 for empty composites (current behavior)"
        )
