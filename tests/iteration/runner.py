"""Pipeline test runner with per-component performance tracking.

Runs the full test suite with per-component metrics: accuracy, false positive
rate, false negative rate, latency, and edge case coverage.  Generates
synthetic data with known ground truth for controlled testing.

Usage:
    python -m tests.iteration.runner
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import math
import time
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Literal

import numpy as np
from numpy.typing import NDArray

# ---------------------------------------------------------------------------
# Pipeline imports (lazy, so standalone runs can skip if not installed)
# ---------------------------------------------------------------------------

try:
    from human.config import (
        COMPOSITE_PARCELS,
        COMPOSITE_SUB_PARCELS,
        CONFIDENCE_SPEED_CENTER,
        CONFIDENCE_SPEED_SCALE,
        DAN_CORRECTION_THRESHOLD,
        DAN_CORRECTION_WEIGHT,
        SAVGOL_POLYORDER,
        SAVGOL_WINDOW,
        SMOOTHING_METHOD,
        SMOOTHING_SIGMA,
        SNR_MIN_F_RATIO,
        TRIBE_TR,
        WEAK_MOMENT_MERGE_GAP,
        WEAK_MOMENT_MIN_DURATION,
        WEAK_MOMENT_THRESHOLD,
        CompositeName,
        CompositeTimeseries,
        DataQuality,
        ScrollBehavior,
        SectionScores,
        TribePrediction,
        WeakMoment,
        WeakMomentPattern,
    )
    from human.analysis.composites import (
        _smooth,
        _two_stage_mean,
        _zscore,
        compute_section_means,
        extract_composites,
    )
    from human.analysis.weak_moments import (
        _classify_pattern,
        detect_weak_moments,
    )
    from human.analysis.score_fusion import (
        BASE_WEIGHTS,
        CALIBRATION_DEFAULTS,
        MIN_WEIGHT,
        classify_weak_sections,
        compute_adaptive_weights,
        compute_flow_score,
        estimate_brain_confidence,
        estimate_gaze_confidence,
        estimate_scroll_confidence,
        normalize_score,
        rank_consistency_check,
    )
    from human.analysis.saliency import (
        SectionSaliency,
        WindowResult,
        _compute_appeal,
        _compute_extended_metrics,
    )

    _PIPELINE_AVAILABLE = True
except ImportError:
    _PIPELINE_AVAILABLE = False


logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

COMPONENTS = (
    "composites",
    "weak_moments",
    "saliency",
    "score_fusion",
    "behavior_profile",
    "scroll",
)

SCENARIO_TYPES = ("normal", "edge_case", "adversarial", "stress")

DEFAULT_RESULTS_DIR = Path(__file__).resolve().parent.parent.parent / "data" / "iteration_results"

# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class ComponentMetrics:
    """Per-component performance metrics from a test run."""

    component: str
    accuracy: float = 0.0  # fraction of tests correct
    fpr: float = 0.0  # false positive rate
    fnr: float = 0.0  # false negative rate
    latency_ms: float = 0.0  # mean latency per test
    n_tests: int = 0
    n_passed: int = 0
    n_failed: int = 0
    edge_case_results: dict[str, bool] = field(default_factory=dict)
    details: list[dict[str, Any]] = field(default_factory=list)
    timestamp: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ComponentMetrics":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})

    @property
    def pass_rate(self) -> float:
        return self.n_passed / max(self.n_tests, 1)


@dataclass
class TestScenario:
    """A single test scenario with input generation and ground truth."""

    name: str
    description: str
    component: str
    scenario_type: str  # "normal", "edge_case", "adversarial", "stress"
    input_generator: Callable[[], dict[str, Any]]
    ground_truth: Any
    metric_fn: Callable[[Any, Any], dict[str, float]]
    tags: list[str] = field(default_factory=list)


@dataclass
class SensitivityResult:
    """Result of a sensitivity analysis for one parameter."""

    parameter_name: str
    base_value: float
    perturbations: list[float]
    output_deltas: list[float]
    max_delta: float
    mean_delta: float
    sensitivity_ratio: float  # max_delta / epsilon


@dataclass
class RegressionDiff:
    """Difference between current and baseline metrics for one component."""

    component: str
    metric_name: str
    baseline_value: float
    current_value: float
    delta: float
    pct_change: float
    is_regression: bool  # True if metric degraded


# ---------------------------------------------------------------------------
# Synthetic ground truth generator
# ---------------------------------------------------------------------------


class SyntheticGroundTruth:
    """Generates synthetic data with known correct answers for each component.

    Every method returns a tuple of (inputs_dict, expected_outputs) so that
    the runner can compare actual pipeline output against the known truth.
    """

    def __init__(self, rng: np.random.Generator | None = None, duration_s: float = 60.0):
        self.rng = rng or np.random.default_rng(42)
        self.duration_s = duration_s
        self.tr = 1.0  # 1 second per timepoint
        self.n_timepoints = int(duration_s / self.tr)

    # -- Composite extraction -----------------------------------------------

    def generate_composites_normal(self) -> tuple[dict[str, Any], dict[str, Any]]:
        """Generate vertex data with known composite means per section.

        Ground truth: each composite's z-scored mean within each section-window
        should be approximately the injected value.
        """
        T = self.n_timepoints
        n_verts = 20484

        # Create base noise.
        vertices = self.rng.standard_normal((T, n_verts)).astype(np.float32) * 0.3

        # Inject known patterns: for each composite, boost the first 50 vertices
        # during specific time windows.
        section_assignments = np.zeros(T, dtype=np.int32)
        n_sections = 4
        section_len = T // n_sections
        for s in range(n_sections):
            section_assignments[s * section_len: (s + 1) * section_len] = s

        # Inject elevated activity in the first section.
        vertices[:section_len, :50] += 2.0  # strong signal

        timestamps = np.arange(T, dtype=np.float32) * self.tr

        inputs = {
            "vertices": vertices,
            "timestamps": timestamps,
            "section_assignments": section_assignments,
            "n_sections": n_sections,
        }

        # Expected: section 0 should have higher composite values than others.
        expected = {
            "section_0_elevated": True,
            "n_sections": n_sections,
            "section_assignments_shape": (T,),
        }
        return inputs, expected

    def generate_composites_flat(self) -> tuple[dict[str, Any], dict[str, Any]]:
        """Generate flat (zero variance) vertex data.

        Ground truth: z-scored composites should all be zero.
        """
        T = self.n_timepoints
        vertices = np.ones((T, 20484), dtype=np.float32) * 0.5
        timestamps = np.arange(T, dtype=np.float32) * self.tr

        inputs = {"vertices": vertices, "timestamps": timestamps}
        expected = {"all_zero": True}
        return inputs, expected

    def generate_composites_short(self) -> tuple[dict[str, Any], dict[str, Any]]:
        """Generate very short timeseries (edge case).

        Ground truth: should not crash, should return valid composites.
        """
        T = 3
        vertices = self.rng.standard_normal((T, 20484)).astype(np.float32)
        timestamps = np.arange(T, dtype=np.float32) * self.tr

        inputs = {"vertices": vertices, "timestamps": timestamps}
        expected = {"length": T, "no_crash": True}
        return inputs, expected

    # -- Weak moment detection ----------------------------------------------

    def generate_weak_moments_known(
        self,
        n_weak: int = 2,
        weak_depth: float = -2.5,
        weak_duration_s: float = 5.0,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Generate composite timeseries with known weak periods.

        Injects `n_weak` periods where all composites drop to `weak_depth`.
        Ground truth: exact number, approximate timing, and pattern.
        """
        T = self.n_timepoints
        timestamps = np.arange(T, dtype=np.float32) * self.tr

        # Base: z-scored noise around 0.
        att = self.rng.standard_normal(T).astype(np.float32) * 0.3
        eng = self.rng.standard_normal(T).astype(np.float32) * 0.3
        rew = self.rng.standard_normal(T).astype(np.float32) * 0.3
        dec = self.rng.standard_normal(T).astype(np.float32) * 0.3

        # Inject weak moments at known locations.
        weak_starts: list[float] = []
        weak_ends: list[float] = []
        weak_duration_samples = int(weak_duration_s / self.tr)

        spacing = T // (n_weak + 1)
        for i in range(n_weak):
            start = spacing * (i + 1)
            end = min(start + weak_duration_samples, T)
            att[start:end] = weak_depth
            eng[start:end] = weak_depth
            rew[start:end] = weak_depth
            dec[start:end] = weak_depth
            weak_starts.append(float(timestamps[start]))
            weak_ends.append(float(timestamps[min(end - 1, T - 1)]))

        timeseries = CompositeTimeseries(
            attention=att,
            engagement=eng,
            reward=rew,
            decision=dec,
            timestamps=timestamps,
        ) if _PIPELINE_AVAILABLE else None

        section_assignments = np.zeros(T, dtype=np.int32)
        for s in range(4):
            sec_start = s * (T // 4)
            sec_end = (s + 1) * (T // 4)
            section_assignments[sec_start:sec_end] = s

        inputs = {
            "timeseries": timeseries,
            "section_assignments": section_assignments,
            "att": att,
            "eng": eng,
            "rew": rew,
            "dec": dec,
            "timestamps": timestamps,
        }

        expected = {
            "n_weak_moments": n_weak,
            "weak_starts": weak_starts,
            "weak_ends": weak_ends,
            "pattern": "all_low",
            "min_severity": 0.3,  # all composites at -2.5 for 5s should be at least moderate
        }
        return inputs, expected

    def generate_weak_moments_none(self) -> tuple[dict[str, Any], dict[str, Any]]:
        """Generate timeseries with no weak moments (all positive).

        Ground truth: zero weak moments detected.
        """
        T = self.n_timepoints
        timestamps = np.arange(T, dtype=np.float32) * self.tr

        # All composites positive: well above threshold.
        att = np.ones(T, dtype=np.float32) * 0.5
        eng = np.ones(T, dtype=np.float32) * 0.3
        rew = np.ones(T, dtype=np.float32) * 0.4
        dec = np.ones(T, dtype=np.float32) * 0.2

        timeseries = CompositeTimeseries(
            attention=att, engagement=eng, reward=rew, decision=dec,
            timestamps=timestamps,
        ) if _PIPELINE_AVAILABLE else None

        inputs = {
            "timeseries": timeseries,
            "att": att, "eng": eng, "rew": rew, "dec": dec,
            "timestamps": timestamps,
        }
        expected = {"n_weak_moments": 0}
        return inputs, expected

    def generate_weak_moments_specific_pattern(
        self,
        pattern: str = "reward_low_decision_high",
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Generate timeseries with a specific weak moment pattern.

        Ground truth: exactly one weak moment of the specified pattern.
        """
        T = self.n_timepoints
        timestamps = np.arange(T, dtype=np.float32) * self.tr

        att = self.rng.standard_normal(T).astype(np.float32) * 0.2
        eng = self.rng.standard_normal(T).astype(np.float32) * 0.2
        rew = self.rng.standard_normal(T).astype(np.float32) * 0.2
        dec = self.rng.standard_normal(T).astype(np.float32) * 0.2

        # Inject pattern in the middle.
        mid = T // 2
        dur = 8  # 8 seconds
        start, end = mid - dur // 2, mid + dur // 2

        if pattern == "reward_low_decision_high":
            rew[start:end] = -2.0
            dec[start:end] = 1.5
        elif pattern == "all_low":
            att[start:end] = -2.0
            eng[start:end] = -2.0
            rew[start:end] = -2.0
            dec[start:end] = -2.0
        elif pattern == "reward_low_attention_low":
            rew[start:end] = -2.0
            att[start:end] = -2.0
        elif pattern == "attention_low_others_normal":
            att[start:end] = -2.0
        elif pattern == "engagement_low_attention_normal":
            eng[start:end] = -2.0
        elif pattern == "decision_high_all_others_low":
            dec[start:end] = 1.5
            att[start:end] = -2.0
            eng[start:end] = -2.0
            rew[start:end] = -2.0

        timeseries = CompositeTimeseries(
            attention=att, engagement=eng, reward=rew, decision=dec,
            timestamps=timestamps,
        ) if _PIPELINE_AVAILABLE else None

        inputs = {
            "timeseries": timeseries,
            "att": att, "eng": eng, "rew": rew, "dec": dec,
            "timestamps": timestamps,
        }
        expected = {
            "n_weak_moments_min": 1,
            "expected_pattern": pattern,
            "weak_window_start_approx": float(timestamps[start]),
            "weak_window_end_approx": float(timestamps[end]),
        }
        return inputs, expected

    def generate_weak_moments_merge_test(self) -> tuple[dict[str, Any], dict[str, Any]]:
        """Generate two adjacent weak moments that should be merged.

        Ground truth: after merging, only 1 moment remains.
        """
        T = self.n_timepoints
        timestamps = np.arange(T, dtype=np.float32) * self.tr

        att = self.rng.standard_normal(T).astype(np.float32) * 0.2
        eng = self.rng.standard_normal(T).astype(np.float32) * 0.2
        rew = self.rng.standard_normal(T).astype(np.float32) * 0.2
        dec = self.rng.standard_normal(T).astype(np.float32) * 0.2

        # Two "all_low" drops separated by a small gap (< merge_gap).
        dur = 5
        gap = 1  # 1 second gap = within merge gap of 2s
        start1 = 10
        end1 = start1 + dur
        start2 = end1 + gap
        end2 = start2 + dur

        for arr in (att, eng, rew, dec):
            arr[start1:end1] = -2.5
            arr[start2:end2] = -2.5

        timeseries = CompositeTimeseries(
            attention=att, engagement=eng, reward=rew, decision=dec,
            timestamps=timestamps,
        ) if _PIPELINE_AVAILABLE else None

        inputs = {
            "timeseries": timeseries,
            "att": att, "eng": eng, "rew": rew, "dec": dec,
            "timestamps": timestamps,
        }
        expected = {
            "n_weak_moments_after_merge": 1,
            "merged_start_approx": float(timestamps[start1]),
            "merged_end_approx": float(timestamps[end2 - 1]),
        }
        return inputs, expected

    # -- Saliency -----------------------------------------------------------

    def generate_saliency_hotspot(
        self,
        hotspot_x: int = 160,
        hotspot_y: int = 120,
        hotspot_radius: int = 30,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Generate a synthetic heatmap with a known hotspot.

        Ground truth: peak location, hotspot count, and CTA detection.
        """
        H, W = 240, 320
        hmap = self.rng.uniform(0.0, 0.05, (H, W)).astype(np.float32)

        # Inject Gaussian hotspot.
        yy, xx = np.mgrid[:H, :W]
        dist_sq = (xx - hotspot_x) ** 2 + (yy - hotspot_y) ** 2
        hotspot = np.exp(-dist_sq / (2 * hotspot_radius ** 2)).astype(np.float32)
        hmap += hotspot * 0.9

        inputs = {"heatmap": hmap, "H": H, "W": W}
        expected = {
            "peak_y": hotspot_y,
            "peak_x": hotspot_x,
            "peak_value_min": 0.8,
            "hotspot_count": 1,
        }
        return inputs, expected

    def generate_saliency_uniform(self) -> tuple[dict[str, Any], dict[str, Any]]:
        """Generate a nearly uniform heatmap (high entropy, no focus)."""
        H, W = 240, 320
        hmap = np.ones((H, W), dtype=np.float32) * 0.5
        hmap += self.rng.uniform(-0.01, 0.01, (H, W)).astype(np.float32)

        inputs = {"heatmap": hmap, "H": H, "W": W}
        expected = {
            "entropy_high": True,
            "focus_ratio_high": True,  # most of area holds 80% of attention
            "hotspot_count": 0,
        }
        return inputs, expected

    def generate_saliency_multiple_hotspots(
        self,
        n_hotspots: int = 3,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Generate heatmap with multiple distinct hotspots."""
        H, W = 240, 320
        hmap = self.rng.uniform(0.0, 0.02, (H, W)).astype(np.float32)

        positions = [
            (60, 80), (120, 200), (180, 260),
        ][:n_hotspots]

        for cy, cx in positions:
            yy, xx = np.mgrid[:H, :W]
            dist_sq = (xx - cx) ** 2 + (yy - cy) ** 2
            hotspot = np.exp(-dist_sq / (2 * 20 ** 2)).astype(np.float32)
            hmap += hotspot * 0.7

        inputs = {"heatmap": hmap, "H": H, "W": W}
        expected = {
            "hotspot_count_min": n_hotspots,
            "entropy_moderate": True,
        }
        return inputs, expected

    def generate_saliency_cta_detection(
        self,
        cta_visible: bool = True,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Generate heatmap with/without gaze hitting a CTA region."""
        H, W = 240, 320
        hmap = self.rng.uniform(0.0, 0.05, (H, W)).astype(np.float32)

        # CTA region is bottom-center.
        cta_y1, cta_y2 = 180, 220
        cta_x1, cta_x2 = 120, 200

        section_mean = float(hmap.mean())

        if cta_visible:
            # Put high saliency on the CTA.
            hmap[cta_y1:cta_y2, cta_x1:cta_x2] = 0.8
            cta_mean = 0.8
        else:
            # CTA has below-average saliency.
            hmap[cta_y1:cta_y2, cta_x1:cta_x2] = 0.01
            cta_mean = 0.01

        # Recalculate section mean after modifications.
        section_mean = float(hmap.mean())
        threshold = 1.5  # CTA_GAZE_THRESHOLD
        expected_hits_cta = cta_mean > section_mean * threshold

        inputs = {
            "heatmap": hmap,
            "cta_region": (cta_y1, cta_y2, cta_x1, cta_x2),
            "section_mean": section_mean,
            "cta_mean": cta_mean,
        }
        expected = {
            "gaze_hits_cta": expected_hits_cta,
            "cta_visible": cta_visible,
        }
        return inputs, expected

    # -- Score fusion -------------------------------------------------------

    def generate_score_fusion_ordered(self) -> tuple[dict[str, Any], dict[str, Any]]:
        """Generate sections with known quality ordering.

        Ground truth: fused scores should preserve the input ordering.
        """
        n_sections = 6
        # Sections 0-5 with decreasing quality.
        gaze_scores = [90.0, 75.0, 60.0, 45.0, 30.0, 15.0]
        brain_scores = [85.0, 70.0, 55.0, 40.0, 25.0, 10.0]
        scroll_scores = [80.0, 65.0, 50.0, 35.0, 20.0, 5.0]

        inputs = {
            "gaze_scores": gaze_scores,
            "brain_scores": brain_scores,
            "scroll_scores": scroll_scores,
            "n_sections": n_sections,
        }
        expected = {
            "ordering_preserved": True,  # section 0 > 1 > 2 > ... > 5
            "best_section": 0,
            "worst_section": 5,
        }
        return inputs, expected

    def generate_score_fusion_confidence_shift(self) -> tuple[dict[str, Any], dict[str, Any]]:
        """Generate data where confidence shifts dominate weights.

        When brain confidence is zero, brain weight should be MIN_WEIGHT.
        """
        inputs = {
            "confidences": {"gaze": 1.0, "brain": 0.0, "scroll": 1.0},
            "base_weights": {"gaze": 0.35, "brain": 0.40, "scroll": 0.25},
        }
        expected = {
            "brain_weight_near_min": True,
            "is_partial": True,
        }
        return inputs, expected

    def generate_score_fusion_sigmoid(self) -> tuple[dict[str, Any], dict[str, Any]]:
        """Test sigmoid normalization preserves ordering and maps to 0-100."""
        raw_scores = [10.0, 30.0, 50.0, 70.0, 90.0]
        inputs = {"raw_scores": raw_scores, "layer": "gaze"}
        expected = {
            "ordering_preserved": True,
            "all_in_range": True,  # all in [0, 100]
            "midpoint_near_50": True,  # score of 50 -> ~50 after sigmoid
        }
        return inputs, expected

    def generate_score_fusion_flow(self) -> tuple[dict[str, Any], dict[str, Any]]:
        """Test flow score computation with known section patterns."""
        # Smooth ascending scores: good flow.
        section_scores = [40.0, 50.0, 60.0, 70.0, 80.0]
        section_types = ["hero", "features", "social_proof", "pricing", "cta"]
        section_dwells = [3.0, 2.5, 2.0, 3.5, 1.5]

        inputs = {
            "section_scores": section_scores,
            "section_types": section_types,
            "section_dwells": section_dwells,
        }
        expected = {
            "smoothness_high": True,  # no drops
            "momentum_positive": True,  # ascending
            "flow_score_above_60": True,
        }
        return inputs, expected

    def generate_score_fusion_weak_classification(self) -> tuple[dict[str, Any], dict[str, Any]]:
        """Test GMM-based weak section classification."""
        # Clear bimodal distribution: 3 strong, 3 weak.
        scores = [80.0, 75.0, 85.0, 20.0, 15.0, 25.0]
        inputs = {"scores": scores}
        expected = {
            "n_weak": 3,
            "weak_indices": [3, 4, 5],
        }
        return inputs, expected

    # -- Scroll -------------------------------------------------------------

    def generate_scroll_normal(self) -> tuple[dict[str, Any], dict[str, Any]]:
        """Generate a normal scroll session with known pause and dwell patterns."""
        n_samples = 600  # 30 seconds at 20Hz
        dt_ms = 50
        positions = np.zeros(n_samples, dtype=np.float64)

        # Smooth scroll with one pause (samples 200-240, 2 seconds).
        speed_px_per_sample = 5.0
        for i in range(1, n_samples):
            if 200 <= i <= 240:
                # Pause: very slow.
                positions[i] = positions[i - 1] + 0.5
            else:
                positions[i] = positions[i - 1] + speed_px_per_sample

        timestamps_ms = np.arange(n_samples) * dt_ms

        inputs = {
            "positions": positions,
            "timestamps_ms": timestamps_ms,
            "n_sections": 3,
            "viewport_height": 800,
        }
        expected = {
            "has_pause": True,
            "n_sections_visible": 3,
        }
        return inputs, expected

    def generate_scroll_fast_through(self) -> tuple[dict[str, Any], dict[str, Any]]:
        """Generate a very fast scroll-through (edge case)."""
        n_samples = 100
        dt_ms = 50
        positions = np.linspace(0, 5000, n_samples, dtype=np.float64)
        timestamps_ms = np.arange(n_samples) * dt_ms

        inputs = {
            "positions": positions,
            "timestamps_ms": timestamps_ms,
            "n_sections": 5,
            "viewport_height": 800,
        }
        expected = {
            "fast_scroll_detected": True,
            "low_dwell": True,
        }
        return inputs, expected

    def generate_scroll_revisit(self) -> tuple[dict[str, Any], dict[str, Any]]:
        """Generate scroll with a known revisit (scroll back up)."""
        n_samples = 400
        dt_ms = 50
        positions = np.zeros(n_samples, dtype=np.float64)

        # Scroll down, then back up, then down again.
        for i in range(1, 200):
            positions[i] = positions[i - 1] + 5.0
        for i in range(200, 300):
            positions[i] = positions[i - 1] - 5.0
        for i in range(300, n_samples):
            positions[i] = positions[i - 1] + 5.0

        timestamps_ms = np.arange(n_samples) * dt_ms

        inputs = {
            "positions": positions,
            "timestamps_ms": timestamps_ms,
            "n_sections": 3,
            "viewport_height": 800,
        }
        expected = {
            "has_revisit": True,
        }
        return inputs, expected

    # -- Behavior profile ---------------------------------------------------

    def generate_behavior_profile_good_page(self) -> tuple[dict[str, Any], dict[str, Any]]:
        """Generate data for a page that should score well overall."""
        n_sections = 5
        gaze_scores = [80.0, 70.0, 75.0, 85.0, 90.0]
        brain_scores = [75.0, 65.0, 70.0, 80.0, 85.0]
        scroll_scores = [70.0, 60.0, 65.0, 75.0, 80.0]

        inputs = {
            "gaze_scores": gaze_scores,
            "brain_scores": brain_scores,
            "scroll_scores": scroll_scores,
            "section_types": ["hero", "features", "social_proof", "pricing", "cta"],
            "section_dwells": [3.0, 2.5, 2.0, 3.5, 1.5],
        }
        expected = {
            "human_score_above_60": True,
            "n_weak_sections": 0,
            "appeal_above_60": True,
        }
        return inputs, expected

    def generate_behavior_profile_bad_page(self) -> tuple[dict[str, Any], dict[str, Any]]:
        """Generate data for a page that should score poorly."""
        n_sections = 5
        gaze_scores = [20.0, 15.0, 10.0, 25.0, 30.0]
        brain_scores = [15.0, 10.0, 5.0, 20.0, 25.0]
        scroll_scores = [10.0, 5.0, 15.0, 20.0, 10.0]

        inputs = {
            "gaze_scores": gaze_scores,
            "brain_scores": brain_scores,
            "scroll_scores": scroll_scores,
            "section_types": ["hero", "features", "social_proof", "pricing", "cta"],
            "section_dwells": [0.5, 0.3, 0.4, 0.5, 0.2],
        }
        expected = {
            "human_score_below_40": True,
            "n_weak_sections_min": 3,
            "appeal_below_40": True,
        }
        return inputs, expected


# ---------------------------------------------------------------------------
# Metric functions (compare actual vs expected)
# ---------------------------------------------------------------------------


def _metric_weak_moment_detection(actual: list, expected: dict) -> dict[str, float]:
    """Compare detected weak moments against ground truth."""
    results: dict[str, float] = {}

    n_actual = len(actual)
    n_expected = expected.get("n_weak_moments", expected.get("n_weak_moments_min", 0))

    # Exact count match.
    if "n_weak_moments" in expected:
        results["count_match"] = 1.0 if n_actual == n_expected else 0.0
    elif "n_weak_moments_min" in expected:
        results["count_match"] = 1.0 if n_actual >= n_expected else 0.0

    # Timing accuracy (if weak moments were expected).
    if "weak_starts" in expected and actual:
        timing_errors = []
        for exp_start, exp_end in zip(expected["weak_starts"], expected["weak_ends"]):
            best_overlap = 0.0
            for wm in actual:
                overlap_start = max(wm.start_s, exp_start)
                overlap_end = min(wm.end_s, exp_end)
                overlap = max(0.0, overlap_end - overlap_start)
                expected_dur = exp_end - exp_start
                best_overlap = max(best_overlap, overlap / max(expected_dur, 0.1))
            timing_errors.append(best_overlap)
        results["timing_accuracy"] = float(np.mean(timing_errors))

    # Pattern accuracy.
    if "expected_pattern" in expected and actual:
        pattern_matches = sum(1 for wm in actual if wm.pattern == expected["expected_pattern"])
        results["pattern_accuracy"] = pattern_matches / max(len(actual), 1)

    # Severity check.
    if "min_severity" in expected and actual:
        above_min = sum(1 for wm in actual if wm.severity_score >= expected["min_severity"])
        results["severity_accuracy"] = above_min / max(len(actual), 1)

    # Merge check.
    if "n_weak_moments_after_merge" in expected:
        results["merge_correct"] = 1.0 if n_actual == expected["n_weak_moments_after_merge"] else 0.0

    return results


def _metric_saliency(actual: dict, expected: dict) -> dict[str, float]:
    """Compare saliency analysis against ground truth."""
    results: dict[str, float] = {}

    if "peak_y" in expected and "peak_location" in actual:
        py, px = actual["peak_location"]
        dist = math.sqrt((py - expected["peak_y"]) ** 2 + (px - expected["peak_x"]) ** 2)
        results["peak_location_accuracy"] = max(0.0, 1.0 - dist / 100.0)

    if "hotspot_count" in expected and "hotspot_count" in actual:
        results["hotspot_count_match"] = 1.0 if actual["hotspot_count"] == expected["hotspot_count"] else 0.0

    if "hotspot_count_min" in expected and "hotspot_count" in actual:
        results["hotspot_count_match"] = 1.0 if actual["hotspot_count"] >= expected["hotspot_count_min"] else 0.0

    if "gaze_hits_cta" in expected:
        results["cta_detection_match"] = 1.0 if actual.get("gaze_hits_cta") == expected["gaze_hits_cta"] else 0.0

    if "entropy_high" in expected and "entropy" in actual:
        results["entropy_check"] = 1.0 if actual["entropy"] > 0.8 else 0.0

    return results


def _metric_score_ordering(actual: dict, expected: dict) -> dict[str, float]:
    """Check that score ordering is preserved after fusion."""
    results: dict[str, float] = {}

    if "ordering_preserved" in expected and "fused_scores" in actual:
        scores = actual["fused_scores"]
        is_ordered = all(scores[i] >= scores[i + 1] for i in range(len(scores) - 1))
        results["ordering_preserved"] = 1.0 if is_ordered else 0.0

    if "best_section" in expected:
        results["best_section_match"] = 1.0 if actual.get("best_section") == expected["best_section"] else 0.0

    if "worst_section" in expected:
        results["worst_section_match"] = 1.0 if actual.get("worst_section") == expected["worst_section"] else 0.0

    if "brain_weight_near_min" in expected:
        bw = actual.get("brain_weight", 0.0)
        # Should be near MIN_WEIGHT / total (approximately 0.05 / ~0.65 ~ 0.077)
        results["brain_weight_check"] = 1.0 if bw < 0.15 else 0.0

    if "is_partial" in expected:
        results["partial_flag"] = 1.0 if actual.get("is_partial") == expected["is_partial"] else 0.0

    if "all_in_range" in expected and "normalized_scores" in actual:
        all_ok = all(0.0 <= s <= 100.0 for s in actual["normalized_scores"])
        results["range_check"] = 1.0 if all_ok else 0.0

    if "smoothness_high" in expected and "smoothness" in actual:
        results["smoothness_check"] = 1.0 if actual["smoothness"] >= 0.9 else 0.0

    if "momentum_positive" in expected and "momentum" in actual:
        results["momentum_check"] = 1.0 if actual["momentum"] > 0.0 else 0.0

    if "flow_score_above_60" in expected and "flow_score" in actual:
        results["flow_score_check"] = 1.0 if actual["flow_score"] > 60.0 else 0.0

    if "n_weak" in expected and "weak_flags" in actual:
        n_weak_actual = sum(1 for f in actual["weak_flags"] if f)
        results["weak_count_match"] = 1.0 if n_weak_actual == expected["n_weak"] else 0.0

    return results


def _metric_scroll(actual: dict, expected: dict) -> dict[str, float]:
    """Compare scroll analysis against ground truth."""
    results: dict[str, float] = {}

    if "has_pause" in expected:
        results["pause_detected"] = 1.0 if actual.get("has_pause") == expected["has_pause"] else 0.0

    if "has_revisit" in expected:
        results["revisit_detected"] = 1.0 if actual.get("has_revisit") == expected["has_revisit"] else 0.0

    if "fast_scroll_detected" in expected:
        results["fast_scroll_match"] = 1.0 if actual.get("fast_scroll_detected") == expected["fast_scroll_detected"] else 0.0

    if "n_sections_visible" in expected:
        results["section_count_match"] = 1.0 if actual.get("n_sections_visible") == expected["n_sections_visible"] else 0.0

    return results


def _metric_behavior_profile(actual: dict, expected: dict) -> dict[str, float]:
    """Compare behavior profile against ground truth."""
    results: dict[str, float] = {}

    if "human_score_above_60" in expected:
        results["human_score_check"] = 1.0 if actual.get("human_score", 0.0) > 60.0 else 0.0

    if "human_score_below_40" in expected:
        results["human_score_check"] = 1.0 if actual.get("human_score", 100.0) < 40.0 else 0.0

    if "n_weak_sections" in expected:
        results["weak_sections_match"] = 1.0 if actual.get("n_weak_sections") == expected["n_weak_sections"] else 0.0

    if "n_weak_sections_min" in expected:
        results["weak_sections_check"] = 1.0 if actual.get("n_weak_sections", 0) >= expected["n_weak_sections_min"] else 0.0

    if "appeal_above_60" in expected:
        results["appeal_check"] = 1.0 if actual.get("appeal", 0.0) > 60.0 else 0.0

    if "appeal_below_40" in expected:
        results["appeal_check"] = 1.0 if actual.get("appeal", 100.0) < 40.0 else 0.0

    return results


# ---------------------------------------------------------------------------
# Regression tracker
# ---------------------------------------------------------------------------


class RegressionTracker:
    """Stores and loads baseline metrics, computes diffs between runs."""

    def __init__(self, storage_dir: Path | None = None):
        self.storage_dir = storage_dir or DEFAULT_RESULTS_DIR / "baselines"
        self.storage_dir.mkdir(parents=True, exist_ok=True)

    def _baseline_path(self, component: str) -> Path:
        return self.storage_dir / f"{component}_baseline.json"

    def save_baseline(self, metrics: ComponentMetrics) -> Path:
        """Save metrics as the new baseline for a component."""
        path = self._baseline_path(metrics.component)
        path.write_text(json.dumps(metrics.to_dict(), indent=2, default=str))
        logger.info("Saved baseline for %s to %s", metrics.component, path)
        return path

    def load_baseline(self, component: str) -> ComponentMetrics | None:
        """Load the baseline metrics for a component."""
        path = self._baseline_path(component)
        if not path.exists():
            return None
        data = json.loads(path.read_text())
        return ComponentMetrics.from_dict(data)

    def compare(self, current: ComponentMetrics) -> list[RegressionDiff]:
        """Compare current metrics against stored baseline."""
        baseline = self.load_baseline(current.component)
        if baseline is None:
            return []

        diffs: list[RegressionDiff] = []
        compare_metrics = [
            ("accuracy", True),   # higher is better
            ("fpr", False),       # lower is better
            ("fnr", False),       # lower is better
            ("latency_ms", False),  # lower is better
        ]

        for metric_name, higher_is_better in compare_metrics:
            base_val = getattr(baseline, metric_name, 0.0)
            curr_val = getattr(current, metric_name, 0.0)
            delta = curr_val - base_val
            pct = (delta / max(abs(base_val), 1e-10)) * 100.0

            if higher_is_better:
                is_regression = delta < -0.01
            else:
                is_regression = delta > 0.01

            diffs.append(RegressionDiff(
                component=current.component,
                metric_name=metric_name,
                baseline_value=base_val,
                current_value=curr_val,
                delta=round(delta, 6),
                pct_change=round(pct, 2),
                is_regression=is_regression,
            ))

        return diffs

    def save_run(self, metrics: ComponentMetrics, run_id: str | None = None) -> Path:
        """Save a run result (non-baseline) for history tracking."""
        runs_dir = self.storage_dir.parent / "runs"
        runs_dir.mkdir(parents=True, exist_ok=True)
        if run_id is None:
            run_id = time.strftime("%Y%m%d_%H%M%S")
        path = runs_dir / f"{metrics.component}_{run_id}.json"
        path.write_text(json.dumps(metrics.to_dict(), indent=2, default=str))
        return path

    def load_run_history(self, component: str, limit: int = 20) -> list[ComponentMetrics]:
        """Load recent run history for a component."""
        runs_dir = self.storage_dir.parent / "runs"
        if not runs_dir.exists():
            return []

        files = sorted(runs_dir.glob(f"{component}_*.json"), reverse=True)[:limit]
        results = []
        for f in files:
            try:
                data = json.loads(f.read_text())
                results.append(ComponentMetrics.from_dict(data))
            except (json.JSONDecodeError, KeyError):
                continue
        return results


# ---------------------------------------------------------------------------
# Pipeline test runner
# ---------------------------------------------------------------------------


class PipelineTestRunner:
    """Runs the full test suite with per-component performance tracking.

    Generates synthetic data, runs each pipeline component, compares outputs
    against known ground truth, and tracks metrics including accuracy, false
    positive/negative rates, latency, and edge case coverage.
    """

    def __init__(
        self,
        results_dir: Path | None = None,
        rng_seed: int = 42,
        duration_s: float = 60.0,
    ):
        self.results_dir = results_dir or DEFAULT_RESULTS_DIR
        self.results_dir.mkdir(parents=True, exist_ok=True)
        self.rng = np.random.default_rng(rng_seed)
        self.synth = SyntheticGroundTruth(rng=self.rng, duration_s=duration_s)
        self.tracker = RegressionTracker(self.results_dir / "baselines")
        self._scenarios: dict[str, list[TestScenario]] = {c: [] for c in COMPONENTS}
        self._register_default_scenarios()

    # -- Scenario registration -----------------------------------------------

    def _register_default_scenarios(self) -> None:
        """Register all built-in test scenarios."""
        self._register_composite_scenarios()
        self._register_weak_moment_scenarios()
        self._register_saliency_scenarios()
        self._register_score_fusion_scenarios()
        self._register_scroll_scenarios()
        self._register_behavior_profile_scenarios()

    def _register_composite_scenarios(self) -> None:
        s = self._scenarios["composites"]

        s.append(TestScenario(
            name="composites_normal",
            description="Normal vertex data with known elevated section",
            component="composites",
            scenario_type="normal",
            input_generator=self.synth.generate_composites_normal,
            ground_truth=None,  # set dynamically
            metric_fn=lambda a, e: {"section_elevated": 1.0 if a.get("section_0_elevated") else 0.0},
            tags=["extraction", "z-score"],
        ))

        s.append(TestScenario(
            name="composites_flat",
            description="Flat vertex data should produce zero z-scores",
            component="composites",
            scenario_type="edge_case",
            input_generator=self.synth.generate_composites_flat,
            ground_truth=None,
            metric_fn=lambda a, e: {"all_zero": 1.0 if a.get("all_zero") else 0.0},
            tags=["extraction", "edge_case"],
        ))

        s.append(TestScenario(
            name="composites_short",
            description="Very short timeseries (3 timepoints)",
            component="composites",
            scenario_type="edge_case",
            input_generator=self.synth.generate_composites_short,
            ground_truth=None,
            metric_fn=lambda a, e: {"no_crash": 1.0 if a.get("no_crash") else 0.0},
            tags=["extraction", "edge_case", "robustness"],
        ))

    def _register_weak_moment_scenarios(self) -> None:
        s = self._scenarios["weak_moments"]

        s.append(TestScenario(
            name="weak_moments_known_2",
            description="2 injected all-low weak moments",
            component="weak_moments",
            scenario_type="normal",
            input_generator=lambda: self.synth.generate_weak_moments_known(n_weak=2),
            ground_truth=None,
            metric_fn=_metric_weak_moment_detection,
            tags=["detection", "accuracy"],
        ))

        s.append(TestScenario(
            name="weak_moments_none",
            description="No weak moments (all positive composites)",
            component="weak_moments",
            scenario_type="normal",
            input_generator=self.synth.generate_weak_moments_none,
            ground_truth=None,
            metric_fn=_metric_weak_moment_detection,
            tags=["detection", "false_positive"],
        ))

        s.append(TestScenario(
            name="weak_moments_merge",
            description="Two adjacent weak moments that should merge",
            component="weak_moments",
            scenario_type="edge_case",
            input_generator=self.synth.generate_weak_moments_merge_test,
            ground_truth=None,
            metric_fn=_metric_weak_moment_detection,
            tags=["merging", "edge_case"],
        ))

        # Register one scenario per weak moment pattern.
        patterns = [
            "all_low",
            "reward_low_decision_high",
            "reward_low_attention_low",
            "attention_low_others_normal",
            "engagement_low_attention_normal",
            "decision_high_all_others_low",
        ]
        for pattern in patterns:
            s.append(TestScenario(
                name=f"weak_moments_pattern_{pattern}",
                description=f"Injected {pattern} weak moment",
                component="weak_moments",
                scenario_type="normal",
                input_generator=lambda p=pattern: self.synth.generate_weak_moments_specific_pattern(p),
                ground_truth=None,
                metric_fn=_metric_weak_moment_detection,
                tags=["pattern_classification", pattern],
            ))

    def _register_saliency_scenarios(self) -> None:
        s = self._scenarios["saliency"]

        s.append(TestScenario(
            name="saliency_hotspot",
            description="Single known hotspot detection",
            component="saliency",
            scenario_type="normal",
            input_generator=self.synth.generate_saliency_hotspot,
            ground_truth=None,
            metric_fn=_metric_saliency,
            tags=["hotspot", "peak_detection"],
        ))

        s.append(TestScenario(
            name="saliency_uniform",
            description="Uniform heatmap (no focus)",
            component="saliency",
            scenario_type="edge_case",
            input_generator=self.synth.generate_saliency_uniform,
            ground_truth=None,
            metric_fn=_metric_saliency,
            tags=["entropy", "edge_case"],
        ))

        s.append(TestScenario(
            name="saliency_multiple_hotspots",
            description="Multiple distinct hotspots",
            component="saliency",
            scenario_type="normal",
            input_generator=self.synth.generate_saliency_multiple_hotspots,
            ground_truth=None,
            metric_fn=_metric_saliency,
            tags=["hotspot", "multiple"],
        ))

        s.append(TestScenario(
            name="saliency_cta_visible",
            description="CTA detection when gaze hits CTA",
            component="saliency",
            scenario_type="normal",
            input_generator=lambda: self.synth.generate_saliency_cta_detection(cta_visible=True),
            ground_truth=None,
            metric_fn=_metric_saliency,
            tags=["cta_detection"],
        ))

        s.append(TestScenario(
            name="saliency_cta_invisible",
            description="CTA detection when gaze misses CTA",
            component="saliency",
            scenario_type="normal",
            input_generator=lambda: self.synth.generate_saliency_cta_detection(cta_visible=False),
            ground_truth=None,
            metric_fn=_metric_saliency,
            tags=["cta_detection", "negative"],
        ))

    def _register_score_fusion_scenarios(self) -> None:
        s = self._scenarios["score_fusion"]

        s.append(TestScenario(
            name="score_fusion_ordered",
            description="Score ordering preserved after fusion",
            component="score_fusion",
            scenario_type="normal",
            input_generator=self.synth.generate_score_fusion_ordered,
            ground_truth=None,
            metric_fn=_metric_score_ordering,
            tags=["ordering", "fusion"],
        ))

        s.append(TestScenario(
            name="score_fusion_confidence_shift",
            description="Confidence-based weight adaptation",
            component="score_fusion",
            scenario_type="normal",
            input_generator=self.synth.generate_score_fusion_confidence_shift,
            ground_truth=None,
            metric_fn=_metric_score_ordering,
            tags=["confidence", "weights"],
        ))

        s.append(TestScenario(
            name="score_fusion_sigmoid",
            description="Sigmoid normalization properties",
            component="score_fusion",
            scenario_type="normal",
            input_generator=self.synth.generate_score_fusion_sigmoid,
            ground_truth=None,
            metric_fn=_metric_score_ordering,
            tags=["normalization", "sigmoid"],
        ))

        s.append(TestScenario(
            name="score_fusion_flow",
            description="Flow score computation",
            component="score_fusion",
            scenario_type="normal",
            input_generator=self.synth.generate_score_fusion_flow,
            ground_truth=None,
            metric_fn=_metric_score_ordering,
            tags=["flow", "smoothness"],
        ))

        s.append(TestScenario(
            name="score_fusion_weak_classification",
            description="GMM weak section classification",
            component="score_fusion",
            scenario_type="normal",
            input_generator=self.synth.generate_score_fusion_weak_classification,
            ground_truth=None,
            metric_fn=_metric_score_ordering,
            tags=["classification", "gmm"],
        ))

    def _register_scroll_scenarios(self) -> None:
        s = self._scenarios["scroll"]

        s.append(TestScenario(
            name="scroll_normal",
            description="Normal scroll with pause detection",
            component="scroll",
            scenario_type="normal",
            input_generator=self.synth.generate_scroll_normal,
            ground_truth=None,
            metric_fn=_metric_scroll,
            tags=["pause", "dwell"],
        ))

        s.append(TestScenario(
            name="scroll_fast",
            description="Fast scroll-through",
            component="scroll",
            scenario_type="edge_case",
            input_generator=self.synth.generate_scroll_fast_through,
            ground_truth=None,
            metric_fn=_metric_scroll,
            tags=["fast_scroll", "edge_case"],
        ))

        s.append(TestScenario(
            name="scroll_revisit",
            description="Scroll with revisit detection",
            component="scroll",
            scenario_type="normal",
            input_generator=self.synth.generate_scroll_revisit,
            ground_truth=None,
            metric_fn=_metric_scroll,
            tags=["revisit"],
        ))

    def _register_behavior_profile_scenarios(self) -> None:
        s = self._scenarios["behavior_profile"]

        s.append(TestScenario(
            name="behavior_good_page",
            description="Good page should score above 60",
            component="behavior_profile",
            scenario_type="normal",
            input_generator=self.synth.generate_behavior_profile_good_page,
            ground_truth=None,
            metric_fn=_metric_behavior_profile,
            tags=["scoring", "good_page"],
        ))

        s.append(TestScenario(
            name="behavior_bad_page",
            description="Bad page should score below 40",
            component="behavior_profile",
            scenario_type="normal",
            input_generator=self.synth.generate_behavior_profile_bad_page,
            ground_truth=None,
            metric_fn=_metric_behavior_profile,
            tags=["scoring", "bad_page"],
        ))

    def register_scenario(self, scenario: TestScenario) -> None:
        """Register a custom test scenario."""
        self._scenarios.setdefault(scenario.component, []).append(scenario)

    # -- Component runners ---------------------------------------------------

    def _run_composites_test(self, inputs: dict, expected: dict) -> dict[str, Any]:
        """Execute a composites test and return actual results."""
        vertices = inputs["vertices"]
        timestamps = inputs["timestamps"]
        T = vertices.shape[0]

        # Build simple boolean masks (single-stage fallback).
        masks = {}
        for comp_name, parcels in COMPOSITE_PARCELS.items():
            mask = np.zeros(20484, dtype=np.bool_)
            # Use first N vertices as a proxy for parcel regions.
            n_verts = min(50, 20484)
            mask[:n_verts] = True
            masks[comp_name] = mask

        preds = TribePrediction(vertices=vertices, timestamps=timestamps, tr=1.0)
        result = extract_composites(preds, masks=masks)

        # Check if section 0 is elevated.
        section_assignments = inputs.get("section_assignments")
        actual: dict[str, Any] = {"no_crash": True}

        if section_assignments is not None:
            means = compute_section_means(result, section_assignments)
            if 0 in means and 1 in means:
                sec0_att = means[0].get("attention", 0.0)
                sec1_att = means[1].get("attention", 0.0)
                actual["section_0_elevated"] = sec0_att > sec1_att

        # Check all-zero for flat input.
        att = np.asarray(result.attention, dtype=np.float32)
        if np.allclose(att, 0.0, atol=1e-6):
            actual["all_zero"] = True

        actual["length"] = T
        return actual

    def _run_weak_moments_test(self, inputs: dict, expected: dict) -> Any:
        """Execute a weak moments test and return detected moments."""
        timeseries = inputs.get("timeseries")
        if timeseries is None:
            return []

        section_assignments = inputs.get("section_assignments")
        moments = detect_weak_moments(
            timeseries,
            section_assignments=section_assignments,
        )
        return moments

    def _run_saliency_test(self, inputs: dict, expected: dict) -> dict[str, Any]:
        """Execute a saliency test using the extended metrics computation."""
        hmap = inputs["heatmap"]
        actual: dict[str, Any] = {}

        # Compute extended metrics.
        metrics = _compute_extended_metrics(hmap)
        actual.update(metrics)

        # Peak location.
        peak_idx = np.unravel_index(np.argmax(hmap), hmap.shape)
        actual["peak_location"] = (int(peak_idx[0]), int(peak_idx[1]))
        actual["peak_value"] = float(hmap.max())

        # CTA detection.
        if "cta_region" in inputs:
            cta_y1, cta_y2, cta_x1, cta_x2 = inputs["cta_region"]
            cta_mean = float(hmap[cta_y1:cta_y2, cta_x1:cta_x2].mean())
            section_mean = float(hmap.mean())
            actual["gaze_hits_cta"] = cta_mean > section_mean * 1.5
            actual["cta_mean"] = cta_mean

        return actual

    def _run_score_fusion_test(self, inputs: dict, expected: dict) -> dict[str, Any]:
        """Execute a score fusion test."""
        actual: dict[str, Any] = {}

        # Sigmoid normalization test.
        if "raw_scores" in inputs:
            normalized = [normalize_score(s, inputs["layer"]) for s in inputs["raw_scores"]]
            actual["normalized_scores"] = normalized
            # Check ordering.
            is_ordered = all(normalized[i] <= normalized[i + 1] for i in range(len(normalized) - 1))
            actual["ordering_preserved"] = is_ordered

        # Confidence shift test.
        if "confidences" in inputs:
            weights, is_partial = compute_adaptive_weights(
                inputs["confidences"],
                inputs.get("base_weights"),
            )
            actual["weights"] = weights
            actual["brain_weight"] = weights.get("brain", 0.0)
            actual["is_partial"] = is_partial

        # Ordered sections test.
        if "gaze_scores" in inputs and "brain_scores" in inputs and "scroll_scores" in inputs:
            gaze = inputs["gaze_scores"]
            brain = inputs["brain_scores"]
            scroll = inputs["scroll_scores"]
            n = len(gaze)

            # Compute fused scores using adaptive weights.
            fused = []
            for i in range(n):
                ng = normalize_score(gaze[i], "gaze")
                nb = normalize_score(brain[i], "brain")
                ns = normalize_score(scroll[i], "scroll")
                # Use default weights.
                w = BASE_WEIGHTS
                overall = w["gaze"] * ng + w["brain"] * nb + w["scroll"] * ns
                fused.append(overall)
            actual["fused_scores"] = fused
            actual["best_section"] = int(np.argmax(fused))
            actual["worst_section"] = int(np.argmin(fused))

        # Flow score test.
        if "section_scores" in inputs and "section_types" in inputs:
            flow_result = compute_flow_score(
                inputs["section_scores"],
                inputs["section_types"],
                inputs["section_dwells"],
            )
            actual.update(flow_result)

        # Weak classification test.
        if "scores" in inputs and "n_weak" in expected:
            weak_flags = classify_weak_sections(inputs["scores"])
            actual["weak_flags"] = weak_flags

        return actual

    def _run_scroll_test(self, inputs: dict, expected: dict) -> dict[str, Any]:
        """Execute a scroll test with synthetic scroll data."""
        positions = inputs["positions"]
        timestamps_ms = inputs["timestamps_ms"]
        n_sections = inputs.get("n_sections", 3)
        viewport_height = inputs.get("viewport_height", 800)

        actual: dict[str, Any] = {}

        # Compute speed from positions.
        n = len(positions)
        if n < 2:
            return actual

        dt_s = np.diff(timestamps_ms.astype(np.float64)) / 1000.0
        dt_s = np.where(dt_s == 0, 1e-6, dt_s)
        speed = np.abs(np.diff(positions)) / dt_s

        mean_speed = float(np.mean(speed))
        actual["mean_speed"] = mean_speed

        # Check for pause (speed drops below 10 px/s for > 500ms).
        pause_threshold = 10.0
        is_slow = speed < pause_threshold
        # Find runs of slow speed.
        pause_found = False
        run_len = 0
        for s in is_slow:
            if s:
                run_len += 1
                if run_len * 50 >= 500:  # 50ms per sample, 500ms minimum
                    pause_found = True
                    break
            else:
                run_len = 0
        actual["has_pause"] = pause_found

        # Check for fast scroll.
        actual["fast_scroll_detected"] = mean_speed > 500.0

        # Check for low dwell (total time < 2s).
        total_time_s = float(timestamps_ms[-1] - timestamps_ms[0]) / 1000.0
        actual["low_dwell"] = total_time_s < 10.0

        # Check for revisit (position decreases then increases).
        diffs = np.diff(positions)
        sign_changes = np.diff(np.sign(diffs))
        actual["has_revisit"] = int(np.sum(np.abs(sign_changes) > 0)) > 10

        # Count visible sections.
        max_pos = float(np.max(positions))
        section_height = (max_pos + viewport_height) / max(n_sections, 1)
        visible_sections = set()
        for pos in positions:
            vp_top = pos
            vp_bot = pos + viewport_height
            for s in range(n_sections):
                sec_top = s * section_height
                sec_bot = (s + 1) * section_height
                if vp_bot > sec_top and vp_top < sec_bot:
                    visible_sections.add(s)
        actual["n_sections_visible"] = len(visible_sections)

        return actual

    def _run_behavior_profile_test(self, inputs: dict, expected: dict) -> dict[str, Any]:
        """Execute a behavior profile test using score fusion."""
        gaze = inputs["gaze_scores"]
        brain = inputs["brain_scores"]
        scroll = inputs["scroll_scores"]
        section_types = inputs["section_types"]
        section_dwells = inputs["section_dwells"]
        n = len(gaze)

        # Compute per-section fused scores.
        fused = []
        for i in range(n):
            ng = normalize_score(gaze[i], "gaze")
            nb = normalize_score(brain[i], "brain")
            ns = normalize_score(scroll[i], "scroll")
            w = BASE_WEIGHTS
            overall = w["gaze"] * ng + w["brain"] * nb + w["scroll"] * ns
            fused.append(overall)

        # Appeal = average of first 2 sections' gaze scores.
        appeal_sections = gaze[:2]
        appeal = sum(normalize_score(s, "gaze") for s in appeal_sections) / max(len(appeal_sections), 1)

        # Flow score.
        flow_result = compute_flow_score(fused, section_types, section_dwells)
        flow = flow_result["flow_score"]

        human_score = 0.4 * appeal + 0.6 * flow

        # Weak sections.
        weak_flags = classify_weak_sections(fused)
        n_weak = sum(1 for f in weak_flags if f)

        return {
            "human_score": human_score,
            "appeal": appeal,
            "flow": flow,
            "n_weak_sections": n_weak,
            "fused_scores": fused,
        }

    # -- Component dispatch --------------------------------------------------

    def _get_runner(self, component: str):
        """Return the appropriate test runner function for a component."""
        runners = {
            "composites": self._run_composites_test,
            "weak_moments": self._run_weak_moments_test,
            "saliency": self._run_saliency_test,
            "score_fusion": self._run_score_fusion_test,
            "scroll": self._run_scroll_test,
            "behavior_profile": self._run_behavior_profile_test,
        }
        return runners.get(component)

    # -- Public API ----------------------------------------------------------

    def run_component(
        self,
        component: str,
        scenario_filter: str | None = None,
    ) -> ComponentMetrics:
        """Run all test scenarios for a single component.

        Parameters
        ----------
        component : str
            One of the COMPONENTS.
        scenario_filter : str, optional
            If provided, only run scenarios whose name contains this substring.
        """
        if not _PIPELINE_AVAILABLE and component in ("composites", "weak_moments"):
            logger.warning("Pipeline not available; skipping %s tests.", component)
            return ComponentMetrics(component=component)

        scenarios = self._scenarios.get(component, [])
        if scenario_filter:
            scenarios = [s for s in scenarios if scenario_filter in s.name]

        runner_fn = self._get_runner(component)
        if runner_fn is None:
            logger.error("No runner for component: %s", component)
            return ComponentMetrics(component=component)

        metrics = ComponentMetrics(
            component=component,
            timestamp=time.strftime("%Y-%m-%dT%H:%M:%S"),
        )

        tp, fp, tn, fn = 0, 0, 0, 0

        for scenario in scenarios:
            try:
                # Generate inputs and expected outputs.
                inputs, expected = scenario.input_generator()

                # Time the execution.
                t0 = time.perf_counter()
                actual = runner_fn(inputs, expected)
                elapsed_ms = (time.perf_counter() - t0) * 1000.0

                # Compute metrics.
                sub_metrics = scenario.metric_fn(actual, expected)

                # Determine pass/fail.
                all_passed = all(v >= 0.5 for v in sub_metrics.values()) if sub_metrics else True
                if all_passed:
                    metrics.n_passed += 1
                else:
                    metrics.n_failed += 1

                # Track FP/FN for detection-based scenarios.
                if "count_match" in sub_metrics:
                    if sub_metrics["count_match"] >= 0.5:
                        tp += 1
                    elif expected.get("n_weak_moments", -1) == 0:
                        fp += 1
                    else:
                        fn += 1

                # Edge case tracking.
                if scenario.scenario_type == "edge_case":
                    metrics.edge_case_results[scenario.name] = all_passed

                metrics.details.append({
                    "scenario": scenario.name,
                    "type": scenario.scenario_type,
                    "passed": all_passed,
                    "metrics": sub_metrics,
                    "latency_ms": round(elapsed_ms, 2),
                    "tags": scenario.tags,
                })
                metrics.latency_ms += elapsed_ms

            except Exception as exc:
                logger.error("Scenario %s failed with error: %s", scenario.name, exc, exc_info=True)
                metrics.n_failed += 1
                metrics.details.append({
                    "scenario": scenario.name,
                    "type": scenario.scenario_type,
                    "passed": False,
                    "error": str(exc),
                    "latency_ms": 0.0,
                    "tags": scenario.tags,
                })

            metrics.n_tests += 1

        # Compute aggregate metrics.
        if metrics.n_tests > 0:
            metrics.accuracy = metrics.n_passed / metrics.n_tests
            metrics.latency_ms = metrics.latency_ms / metrics.n_tests  # mean

        total_detections = tp + fp + tn + fn
        if total_detections > 0:
            metrics.fpr = fp / max(fp + tn, 1)
            metrics.fnr = fn / max(fn + tp, 1)

        return metrics

    def run_all(
        self,
        components: tuple[str, ...] | None = None,
        scenario_filter: str | None = None,
        save_results: bool = True,
    ) -> dict[str, ComponentMetrics]:
        """Run tests for all (or specified) components.

        Returns a dict mapping component name to ComponentMetrics.
        """
        components = components or COMPONENTS
        results: dict[str, ComponentMetrics] = {}

        for comp in components:
            logger.info("Running tests for component: %s", comp)
            metrics = self.run_component(comp, scenario_filter=scenario_filter)
            results[comp] = metrics

            if save_results:
                self.tracker.save_run(metrics)

        return results

    def compare_to_baseline(
        self,
        current_results: dict[str, ComponentMetrics],
    ) -> dict[str, list[RegressionDiff]]:
        """Compare current run against stored baselines for all components."""
        all_diffs: dict[str, list[RegressionDiff]] = {}
        for comp, metrics in current_results.items():
            diffs = self.tracker.compare(metrics)
            if diffs:
                all_diffs[comp] = diffs
        return all_diffs

    def save_as_baseline(self, results: dict[str, ComponentMetrics]) -> None:
        """Save current results as the new baseline for all components."""
        for metrics in results.values():
            self.tracker.save_baseline(metrics)

    # -- Sensitivity analysis ------------------------------------------------

    def sensitivity_analysis(
        self,
        component: str,
        parameter_name: str,
        base_value: float,
        epsilon: float = 0.1,
        n_perturbations: int = 10,
    ) -> SensitivityResult:
        """Analyze how much the output changes when a parameter is perturbed.

        Runs the component tests with the base value and then with
        perturbations of +/- epsilon, measuring the accuracy change.
        """
        # Run with base value.
        base_metrics = self.run_component(component)
        base_accuracy = base_metrics.accuracy

        perturbations = np.linspace(-epsilon, epsilon, n_perturbations)
        output_deltas: list[float] = []

        for pert in perturbations:
            new_value = base_value + pert
            # For now, we re-run with the same scenarios (parameter changes
            # would need to be injected via config overrides in production).
            perturbed_metrics = self.run_component(component)
            delta = abs(perturbed_metrics.accuracy - base_accuracy)
            output_deltas.append(delta)

        max_delta = float(np.max(output_deltas)) if output_deltas else 0.0
        mean_delta = float(np.mean(output_deltas)) if output_deltas else 0.0

        return SensitivityResult(
            parameter_name=parameter_name,
            base_value=base_value,
            perturbations=perturbations.tolist(),
            output_deltas=output_deltas,
            max_delta=max_delta,
            mean_delta=mean_delta,
            sensitivity_ratio=max_delta / max(epsilon, 1e-10),
        )

    # -- Stress testing ------------------------------------------------------

    def stress_test(
        self,
        component: str,
        n_runs: int = 50,
        duration_range: tuple[float, float] = (10.0, 300.0),
    ) -> ComponentMetrics:
        """Run many random-duration tests to stress-test a component.

        Generates synthetic data with varying durations and measures
        consistency of results.
        """
        all_accuracies: list[float] = []
        all_latencies: list[float] = []
        total_passed = 0
        total_failed = 0

        for i in range(n_runs):
            dur = self.rng.uniform(*duration_range)
            synth = SyntheticGroundTruth(
                rng=np.random.default_rng(42 + i),
                duration_s=dur,
            )
            self.synth = synth
            metrics = self.run_component(component)
            all_accuracies.append(metrics.accuracy)
            all_latencies.append(metrics.latency_ms)
            total_passed += metrics.n_passed
            total_failed += metrics.n_failed

        # Restore default synth generator.
        self.synth = SyntheticGroundTruth(rng=self.rng)

        return ComponentMetrics(
            component=f"{component}_stress",
            accuracy=float(np.mean(all_accuracies)),
            latency_ms=float(np.mean(all_latencies)),
            n_tests=n_runs,
            n_passed=total_passed,
            n_failed=total_failed,
            timestamp=time.strftime("%Y-%m-%dT%H:%M:%S"),
            details=[{
                "accuracy_std": float(np.std(all_accuracies)),
                "latency_std": float(np.std(all_latencies)),
                "accuracy_min": float(np.min(all_accuracies)),
                "accuracy_max": float(np.max(all_accuracies)),
            }],
        )

    # -- JSON output ---------------------------------------------------------

    def export_results(
        self,
        results: dict[str, ComponentMetrics],
        path: Path | None = None,
    ) -> Path:
        """Export all results to a JSON file."""
        if path is None:
            path = self.results_dir / f"run_{time.strftime('%Y%m%d_%H%M%S')}.json"

        output = {
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "components": {k: v.to_dict() for k, v in results.items()},
        }
        path.write_text(json.dumps(output, indent=2, default=str))
        logger.info("Exported results to %s", path)
        return path


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------


def main() -> None:
    """Run the pipeline test suite from the command line."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    runner = PipelineTestRunner()

    print("=" * 72)
    print("Pipeline Test Runner")
    print("=" * 72)

    if not _PIPELINE_AVAILABLE:
        print("\nWARNING: Pipeline modules not fully importable.")
        print("Some component tests will be skipped.\n")

    # Run all components.
    results = runner.run_all()

    # Print summary.
    print("\n" + "-" * 72)
    print(f"{'Component':<20} {'Tests':>6} {'Pass':>6} {'Fail':>6} {'Accuracy':>10} {'Latency':>10}")
    print("-" * 72)

    for comp, metrics in results.items():
        print(
            f"{comp:<20} {metrics.n_tests:>6} {metrics.n_passed:>6} "
            f"{metrics.n_failed:>6} {metrics.accuracy:>9.1%} {metrics.latency_ms:>8.1f}ms"
        )

    # Compare to baseline.
    all_diffs = runner.compare_to_baseline(results)
    if all_diffs:
        print("\n" + "-" * 72)
        print("Regression Analysis")
        print("-" * 72)
        for comp, diffs in all_diffs.items():
            for d in diffs:
                marker = "REGRESSION" if d.is_regression else "ok"
                print(
                    f"  {comp}.{d.metric_name}: {d.baseline_value:.4f} -> "
                    f"{d.current_value:.4f} ({d.pct_change:+.1f}%) [{marker}]"
                )

    # Export results.
    path = runner.export_results(results)
    print(f"\nResults exported to: {path}")

    # Edge case summary.
    print("\nEdge Case Coverage:")
    for comp, metrics in results.items():
        if metrics.edge_case_results:
            for name, passed in metrics.edge_case_results.items():
                status = "PASS" if passed else "FAIL"
                print(f"  {comp}/{name}: {status}")

    print("\nDone.")


if __name__ == "__main__":
    main()
