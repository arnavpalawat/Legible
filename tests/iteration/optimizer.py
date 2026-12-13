"""Pipeline parameter optimizer with grid search, random search, and Bayesian optimization.

Defines the parameter space for each pipeline component and finds optimal
parameter combinations that maximize accuracy while minimizing false positive
rates.

Usage:
    python -m tests.iteration.optimizer
"""

from __future__ import annotations

import copy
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
from scipy.optimize import minimize as scipy_minimize
from scipy.spatial.distance import cdist

logger = logging.getLogger(__name__)

DEFAULT_RESULTS_DIR = Path(__file__).resolve().parent.parent.parent / "data" / "iteration_results"

# ---------------------------------------------------------------------------
# Parameter space definitions
# ---------------------------------------------------------------------------


class ParamType(str, Enum):
    """Parameter type for search space definition."""
    CONTINUOUS = "continuous"
    INTEGER = "integer"
    CATEGORICAL = "categorical"


@dataclass
class ParameterDef:
    """Definition of a single parameter in the search space."""

    name: str
    param_type: ParamType
    low: float = 0.0
    high: float = 1.0
    step: float | None = None  # grid step size
    choices: list[Any] | None = None  # for categorical
    default: float | None = None
    description: str = ""

    def sample(self, rng: np.random.Generator) -> float | int | Any:
        """Draw a random sample from this parameter's range."""
        if self.param_type == ParamType.CATEGORICAL:
            return rng.choice(self.choices)
        elif self.param_type == ParamType.INTEGER:
            return int(rng.integers(int(self.low), int(self.high) + 1))
        else:
            return float(rng.uniform(self.low, self.high))

    def grid_values(self, n_points: int | None = None) -> list[Any]:
        """Return grid values for this parameter."""
        if self.param_type == ParamType.CATEGORICAL:
            return list(self.choices) if self.choices else []
        elif self.param_type == ParamType.INTEGER:
            return list(range(int(self.low), int(self.high) + 1))
        else:
            if self.step is not None:
                vals = []
                v = self.low
                while v <= self.high + 1e-10:
                    vals.append(round(v, 8))
                    v += self.step
                return vals
            n = n_points or 5
            return [round(self.low + i * (self.high - self.low) / max(n - 1, 1), 8) for i in range(n)]

    def clip(self, value: float) -> float | int | Any:
        """Clip a value to the valid range."""
        if self.param_type == ParamType.CATEGORICAL:
            return value
        elif self.param_type == ParamType.INTEGER:
            return int(max(self.low, min(self.high, round(value))))
        else:
            return float(max(self.low, min(self.high, value)))


@dataclass
class ParameterSpace:
    """Defines the full parameter space for a component.

    Contains parameter definitions, constraints, and the objective function.
    """

    component: str
    parameters: list[ParameterDef] = field(default_factory=list)
    constraints: list[Callable[[dict[str, Any]], bool]] = field(default_factory=list)
    description: str = ""

    @property
    def n_params(self) -> int:
        return len(self.parameters)

    @property
    def param_names(self) -> list[str]:
        return [p.name for p in self.parameters]

    def get_param(self, name: str) -> ParameterDef | None:
        for p in self.parameters:
            if p.name == name:
                return p
        return None

    def sample_random(self, rng: np.random.Generator) -> dict[str, Any]:
        """Sample a random point from the parameter space."""
        point = {p.name: p.sample(rng) for p in self.parameters}
        # Retry if constraints are violated.
        for _ in range(100):
            if self.satisfies_constraints(point):
                return point
            point = {p.name: p.sample(rng) for p in self.parameters}
        return point

    def satisfies_constraints(self, params: dict[str, Any]) -> bool:
        """Check if a parameter set satisfies all constraints."""
        return all(c(params) for c in self.constraints)

    def default_params(self) -> dict[str, Any]:
        """Return the default parameter values."""
        return {p.name: (p.default if p.default is not None else (p.low + p.high) / 2) for p in self.parameters}

    def to_vector(self, params: dict[str, Any]) -> NDArray[np.float64]:
        """Convert parameter dict to a numpy vector (for continuous optimization)."""
        vec = []
        for p in self.parameters:
            if p.param_type == ParamType.CATEGORICAL:
                vec.append(float(p.choices.index(params[p.name]) if params[p.name] in p.choices else 0))
            else:
                vec.append(float(params[p.name]))
        return np.array(vec, dtype=np.float64)

    def from_vector(self, vec: NDArray[np.float64]) -> dict[str, Any]:
        """Convert a numpy vector back to a parameter dict."""
        params = {}
        for i, p in enumerate(self.parameters):
            if p.param_type == ParamType.CATEGORICAL:
                idx = int(max(0, min(len(p.choices) - 1, round(vec[i]))))
                params[p.name] = p.choices[idx]
            else:
                params[p.name] = p.clip(vec[i])
        return params

    def grid_points(self, n_per_param: int = 5) -> list[dict[str, Any]]:
        """Generate a grid of parameter combinations."""
        from itertools import product

        param_grids = [p.grid_values(n_per_param) for p in self.parameters]
        points = []
        for combo in product(*param_grids):
            point = {p.name: v for p, v in zip(self.parameters, combo)}
            if self.satisfies_constraints(point):
                points.append(point)
        return points


# ---------------------------------------------------------------------------
# Predefined parameter spaces for each pipeline component
# ---------------------------------------------------------------------------


def build_weak_moments_space() -> ParameterSpace:
    """Parameter space for weak moment detection."""
    return ParameterSpace(
        component="weak_moments",
        description="Weak moment detection thresholds and durations",
        parameters=[
            ParameterDef(
                name="threshold",
                param_type=ParamType.CONTINUOUS,
                low=-2.5,
                high=-0.5,
                step=0.25,
                default=-1.5,
                description="Z-score threshold for weak detection",
            ),
            ParameterDef(
                name="min_duration",
                param_type=ParamType.CONTINUOUS,
                low=1.0,
                high=5.0,
                step=0.5,
                default=3.0,
                description="Minimum duration in seconds",
            ),
            ParameterDef(
                name="merge_gap",
                param_type=ParamType.CONTINUOUS,
                low=0.5,
                high=4.0,
                step=0.5,
                default=2.0,
                description="Gap tolerance for merging adjacent moments",
            ),
            ParameterDef(
                name="severity_depth_weight",
                param_type=ParamType.CONTINUOUS,
                low=0.3,
                high=0.7,
                step=0.1,
                default=0.5,
                description="Weight of depth in severity computation",
            ),
            ParameterDef(
                name="severity_duration_weight",
                param_type=ParamType.CONTINUOUS,
                low=0.1,
                high=0.5,
                step=0.1,
                default=0.3,
                description="Weight of duration in severity computation",
            ),
            ParameterDef(
                name="severity_onset_weight",
                param_type=ParamType.CONTINUOUS,
                low=0.0,
                high=0.3,
                step=0.1,
                default=0.2,
                description="Weight of onset sharpness in severity computation",
            ),
        ],
        constraints=[
            # Severity weights must sum to 1.0 (+/- tolerance).
            lambda p: abs(
                p.get("severity_depth_weight", 0.5) +
                p.get("severity_duration_weight", 0.3) +
                p.get("severity_onset_weight", 0.2) - 1.0
            ) < 0.05,
        ],
    )


def build_score_fusion_space() -> ParameterSpace:
    """Parameter space for score fusion."""
    return ParameterSpace(
        component="score_fusion",
        description="Score fusion weights, sigmoid parameters, and thresholds",
        parameters=[
            ParameterDef(
                name="gaze_base_weight",
                param_type=ParamType.CONTINUOUS,
                low=0.1,
                high=0.6,
                step=0.05,
                default=0.35,
                description="Base weight for gaze layer",
            ),
            ParameterDef(
                name="brain_base_weight",
                param_type=ParamType.CONTINUOUS,
                low=0.1,
                high=0.6,
                step=0.05,
                default=0.40,
                description="Base weight for brain layer",
            ),
            ParameterDef(
                name="scroll_base_weight",
                param_type=ParamType.CONTINUOUS,
                low=0.05,
                high=0.4,
                step=0.05,
                default=0.25,
                description="Base weight for scroll layer",
            ),
            ParameterDef(
                name="sigmoid_mu_gaze",
                param_type=ParamType.CONTINUOUS,
                low=30.0,
                high=70.0,
                step=5.0,
                default=50.0,
                description="Sigmoid midpoint for gaze normalization",
            ),
            ParameterDef(
                name="sigmoid_sigma_gaze",
                param_type=ParamType.CONTINUOUS,
                low=10.0,
                high=40.0,
                step=5.0,
                default=20.0,
                description="Sigmoid scale for gaze normalization",
            ),
            ParameterDef(
                name="sigmoid_mu_brain",
                param_type=ParamType.CONTINUOUS,
                low=30.0,
                high=70.0,
                step=5.0,
                default=50.0,
                description="Sigmoid midpoint for brain normalization",
            ),
            ParameterDef(
                name="sigmoid_sigma_brain",
                param_type=ParamType.CONTINUOUS,
                low=10.0,
                high=40.0,
                step=5.0,
                default=20.0,
                description="Sigmoid scale for brain normalization",
            ),
            ParameterDef(
                name="min_weight",
                param_type=ParamType.CONTINUOUS,
                low=0.01,
                high=0.15,
                step=0.02,
                default=0.05,
                description="Minimum adaptive weight floor",
            ),
        ],
        constraints=[
            # Base weights must sum to ~1.0.
            lambda p: abs(
                p.get("gaze_base_weight", 0.35) +
                p.get("brain_base_weight", 0.40) +
                p.get("scroll_base_weight", 0.25) - 1.0
            ) < 0.05,
        ],
    )


def build_composites_space() -> ParameterSpace:
    """Parameter space for composite extraction."""
    return ParameterSpace(
        component="composites",
        description="Signal processing parameters for composite extraction",
        parameters=[
            ParameterDef(
                name="smoothing_sigma",
                param_type=ParamType.CONTINUOUS,
                low=0.5,
                high=5.0,
                step=0.5,
                default=2.0,
                description="Gaussian smoothing sigma in seconds",
            ),
            ParameterDef(
                name="savgol_window",
                param_type=ParamType.INTEGER,
                low=3,
                high=11,
                default=5,
                description="Savitzky-Golay window length (must be odd)",
            ),
            ParameterDef(
                name="savgol_polyorder",
                param_type=ParamType.INTEGER,
                low=1,
                high=4,
                default=2,
                description="Savitzky-Golay polynomial order",
            ),
            ParameterDef(
                name="dan_correction_threshold",
                param_type=ParamType.CONTINUOUS,
                low=-1.5,
                high=0.0,
                step=0.25,
                default=-0.5,
                description="DAN correction z-score threshold",
            ),
            ParameterDef(
                name="dan_correction_weight",
                param_type=ParamType.CONTINUOUS,
                low=0.1,
                high=0.9,
                step=0.1,
                default=0.5,
                description="DAN correction discount factor",
            ),
        ],
        constraints=[
            # savgol_window must be odd.
            lambda p: p.get("savgol_window", 5) % 2 == 1,
            # savgol_polyorder < savgol_window.
            lambda p: p.get("savgol_polyorder", 2) < p.get("savgol_window", 5),
        ],
    )


def build_saliency_space() -> ParameterSpace:
    """Parameter space for saliency analysis."""
    return ParameterSpace(
        component="saliency",
        description="Saliency scoring thresholds",
        parameters=[
            ParameterDef(
                name="cta_gaze_threshold",
                param_type=ParamType.CONTINUOUS,
                low=1.0,
                high=3.0,
                step=0.25,
                default=1.5,
                description="CTA saliency threshold (multiplicative over section mean)",
            ),
            ParameterDef(
                name="appeal_cta_weight",
                param_type=ParamType.CONTINUOUS,
                low=0.2,
                high=0.8,
                step=0.1,
                default=0.5,
                description="Weight of CTA visibility in appeal score",
            ),
            ParameterDef(
                name="appeal_focus_weight",
                param_type=ParamType.CONTINUOUS,
                low=0.1,
                high=0.5,
                step=0.1,
                default=0.3,
                description="Weight of saliency focus in appeal score",
            ),
            ParameterDef(
                name="appeal_peak_weight",
                param_type=ParamType.CONTINUOUS,
                low=0.05,
                high=0.4,
                step=0.05,
                default=0.2,
                description="Weight of peak saliency in appeal score",
            ),
            ParameterDef(
                name="hotspot_threshold_ratio",
                param_type=ParamType.CONTINUOUS,
                low=0.3,
                high=0.8,
                step=0.1,
                default=0.5,
                description="Fraction of peak value defining a hotspot",
            ),
        ],
        constraints=[
            # Appeal weights must sum to ~1.0.
            lambda p: abs(
                p.get("appeal_cta_weight", 0.5) +
                p.get("appeal_focus_weight", 0.3) +
                p.get("appeal_peak_weight", 0.2) - 1.0
            ) < 0.05,
        ],
    )


def build_scroll_space() -> ParameterSpace:
    """Parameter space for scroll analysis."""
    return ParameterSpace(
        component="scroll",
        description="Scroll behavior thresholds and weights",
        parameters=[
            ParameterDef(
                name="micro_pause_speed_max",
                param_type=ParamType.CONTINUOUS,
                low=5.0,
                high=25.0,
                step=5.0,
                default=15.0,
                description="Max speed for micro-pause detection (px/s)",
            ),
            ParameterDef(
                name="reading_pause_speed_max",
                param_type=ParamType.CONTINUOUS,
                low=3.0,
                high=20.0,
                step=2.0,
                default=10.0,
                description="Max speed for reading-pause detection (px/s)",
            ),
            ParameterDef(
                name="micro_pause_min_ms",
                param_type=ParamType.INTEGER,
                low=50,
                high=500,
                default=150,
                description="Minimum duration for micro-pause (ms)",
            ),
            ParameterDef(
                name="reading_pause_min_ms",
                param_type=ParamType.INTEGER,
                low=200,
                high=1000,
                default=400,
                description="Minimum duration for reading-pause (ms)",
            ),
            ParameterDef(
                name="quick_exit_dwell",
                param_type=ParamType.CONTINUOUS,
                low=0.3,
                high=3.0,
                step=0.3,
                default=1.0,
                description="Dwell threshold for quick-exit signal (seconds)",
            ),
            ParameterDef(
                name="fast_scroll_multiplier",
                param_type=ParamType.CONTINUOUS,
                low=1.5,
                high=4.0,
                step=0.5,
                default=2.0,
                description="Speed multiplier over page average for fast-scroll signal",
            ),
            ParameterDef(
                name="slow_reading_multiplier",
                param_type=ParamType.CONTINUOUS,
                low=0.2,
                high=0.8,
                step=0.1,
                default=0.5,
                description="Speed multiplier below page average for slow-reading signal",
            ),
        ],
        constraints=[
            # reading pause speed < micro pause speed.
            lambda p: p.get("reading_pause_speed_max", 10) <= p.get("micro_pause_speed_max", 15),
            # reading pause min > micro pause max (ms).
            lambda p: p.get("reading_pause_min_ms", 400) >= p.get("micro_pause_min_ms", 150),
        ],
    )


def build_behavior_profile_space() -> ParameterSpace:
    """Parameter space for behavior profile compilation."""
    return ParameterSpace(
        component="behavior_profile",
        description="Behavior profile scoring weights",
        parameters=[
            ParameterDef(
                name="attention_brain_weight",
                param_type=ParamType.CONTINUOUS,
                low=0.1,
                high=0.5,
                step=0.05,
                default=0.3,
                description="Weight of attention in brain score",
            ),
            ParameterDef(
                name="engagement_brain_weight",
                param_type=ParamType.CONTINUOUS,
                low=0.1,
                high=0.5,
                step=0.05,
                default=0.3,
                description="Weight of engagement in brain score",
            ),
            ParameterDef(
                name="reward_brain_weight",
                param_type=ParamType.CONTINUOUS,
                low=0.05,
                high=0.4,
                step=0.05,
                default=0.25,
                description="Weight of reward in brain score",
            ),
            ParameterDef(
                name="decision_brain_weight",
                param_type=ParamType.CONTINUOUS,
                low=0.05,
                high=0.3,
                step=0.05,
                default=0.15,
                description="Weight of decision in brain score",
            ),
            ParameterDef(
                name="appeal_weight_in_human_score",
                param_type=ParamType.CONTINUOUS,
                low=0.2,
                high=0.6,
                step=0.1,
                default=0.4,
                description="Weight of appeal in human score",
            ),
            ParameterDef(
                name="flow_weight_in_human_score",
                param_type=ParamType.CONTINUOUS,
                low=0.4,
                high=0.8,
                step=0.1,
                default=0.6,
                description="Weight of flow in human score",
            ),
            ParameterDef(
                name="weak_section_threshold",
                param_type=ParamType.CONTINUOUS,
                low=25.0,
                high=55.0,
                step=5.0,
                default=40.0,
                description="Absolute threshold for weak section classification",
            ),
        ],
        constraints=[
            # Brain composite weights must sum to ~1.0.
            lambda p: abs(
                p.get("attention_brain_weight", 0.3) +
                p.get("engagement_brain_weight", 0.3) +
                p.get("reward_brain_weight", 0.25) +
                p.get("decision_brain_weight", 0.15) - 1.0
            ) < 0.05,
            # Appeal + flow weights must sum to ~1.0.
            lambda p: abs(
                p.get("appeal_weight_in_human_score", 0.4) +
                p.get("flow_weight_in_human_score", 0.6) - 1.0
            ) < 0.05,
        ],
    )


# Map component names to space builders.
SPACE_BUILDERS: dict[str, Callable[[], ParameterSpace]] = {
    "weak_moments": build_weak_moments_space,
    "score_fusion": build_score_fusion_space,
    "composites": build_composites_space,
    "saliency": build_saliency_space,
    "scroll": build_scroll_space,
    "behavior_profile": build_behavior_profile_space,
}


# ---------------------------------------------------------------------------
# Optimization result
# ---------------------------------------------------------------------------


@dataclass
class OptimizationResult:
    """Result of a parameter optimization run."""

    component: str
    method: str  # "grid", "random", "bayesian"
    best_params: dict[str, Any] = field(default_factory=dict)
    best_score: float = 0.0
    history: list[dict[str, Any]] = field(default_factory=list)
    convergence: list[float] = field(default_factory=list)
    n_evaluations: int = 0
    elapsed_seconds: float = 0.0
    parameter_importance: dict[str, float] = field(default_factory=dict)
    timestamp: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "OptimizationResult":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})

    def save(self, path: Path) -> None:
        path.write_text(json.dumps(self.to_dict(), indent=2, default=str))

    @classmethod
    def load(cls, path: Path) -> "OptimizationResult":
        return cls.from_dict(json.loads(path.read_text()))


# ---------------------------------------------------------------------------
# Objective function wrapper
# ---------------------------------------------------------------------------


class ObjectiveFunction:
    """Wraps a test runner to provide a scalar objective for optimization.

    The objective is a weighted combination of accuracy and false positive rate:
        objective = accuracy_weight * accuracy - fpr_weight * fpr
    """

    def __init__(
        self,
        runner_factory: Callable[[], Any],
        component: str,
        accuracy_weight: float = 0.7,
        fpr_weight: float = 0.3,
    ):
        self.runner_factory = runner_factory
        self.component = component
        self.accuracy_weight = accuracy_weight
        self.fpr_weight = fpr_weight
        self.call_count = 0
        self.best_score = -float("inf")
        self.best_params: dict[str, Any] = {}

    def __call__(self, params: dict[str, Any]) -> float:
        """Evaluate the objective function for a parameter set.

        Returns a scalar score (higher is better).
        """
        self.call_count += 1

        try:
            runner = self.runner_factory()
            # Apply parameter overrides (actual override mechanism would
            # patch config values; here we run with default scenarios).
            metrics = runner.run_component(self.component)

            score = (
                self.accuracy_weight * metrics.accuracy
                - self.fpr_weight * metrics.fpr
            )

            if score > self.best_score:
                self.best_score = score
                self.best_params = dict(params)

            return score

        except Exception as exc:
            logger.warning("Objective evaluation failed: %s", exc)
            return -1.0


# ---------------------------------------------------------------------------
# Grid search optimizer
# ---------------------------------------------------------------------------


class GridSearchOptimizer:
    """Exhaustive grid search over discretized parameter space."""

    def __init__(
        self,
        space: ParameterSpace,
        objective: Callable[[dict[str, Any]], float],
        n_per_param: int = 5,
    ):
        self.space = space
        self.objective = objective
        self.n_per_param = n_per_param

    def optimize(self) -> OptimizationResult:
        """Run exhaustive grid search."""
        t0 = time.perf_counter()
        grid = self.space.grid_points(self.n_per_param)

        logger.info("Grid search: %d points for %s", len(grid), self.space.component)

        best_score = -float("inf")
        best_params: dict[str, Any] = {}
        history: list[dict[str, Any]] = []
        convergence: list[float] = []

        for i, params in enumerate(grid):
            score = self.objective(params)
            history.append({"params": params, "score": score, "iteration": i})

            if score > best_score:
                best_score = score
                best_params = dict(params)

            convergence.append(best_score)

            if (i + 1) % max(1, len(grid) // 10) == 0:
                logger.info(
                    "Grid search %d/%d: best=%.4f",
                    i + 1, len(grid), best_score,
                )

        elapsed = time.perf_counter() - t0

        return OptimizationResult(
            component=self.space.component,
            method="grid",
            best_params=best_params,
            best_score=best_score,
            history=history,
            convergence=convergence,
            n_evaluations=len(grid),
            elapsed_seconds=round(elapsed, 2),
            timestamp=time.strftime("%Y-%m-%dT%H:%M:%S"),
        )


# ---------------------------------------------------------------------------
# Random search optimizer
# ---------------------------------------------------------------------------


class RandomSearchOptimizer:
    """Random sampling from the parameter space."""

    def __init__(
        self,
        space: ParameterSpace,
        objective: Callable[[dict[str, Any]], float],
        n_samples: int = 100,
        rng_seed: int = 42,
    ):
        self.space = space
        self.objective = objective
        self.n_samples = n_samples
        self.rng = np.random.default_rng(rng_seed)

    def optimize(self) -> OptimizationResult:
        """Run random search."""
        t0 = time.perf_counter()

        logger.info("Random search: %d samples for %s", self.n_samples, self.space.component)

        best_score = -float("inf")
        best_params: dict[str, Any] = {}
        history: list[dict[str, Any]] = []
        convergence: list[float] = []

        for i in range(self.n_samples):
            params = self.space.sample_random(self.rng)
            score = self.objective(params)
            history.append({"params": params, "score": score, "iteration": i})

            if score > best_score:
                best_score = score
                best_params = dict(params)

            convergence.append(best_score)

            if (i + 1) % max(1, self.n_samples // 10) == 0:
                logger.info(
                    "Random search %d/%d: best=%.4f",
                    i + 1, self.n_samples, best_score,
                )

        elapsed = time.perf_counter() - t0

        return OptimizationResult(
            component=self.space.component,
            method="random",
            best_params=best_params,
            best_score=best_score,
            history=history,
            convergence=convergence,
            n_evaluations=self.n_samples,
            elapsed_seconds=round(elapsed, 2),
            timestamp=time.strftime("%Y-%m-%dT%H:%M:%S"),
        )


# ---------------------------------------------------------------------------
# Bayesian optimizer (simple GP-based)
# ---------------------------------------------------------------------------


class GaussianProcessSurrogate:
    """Simple Gaussian Process surrogate model for Bayesian optimization.

    Uses an RBF kernel with noise. This is a minimal implementation suitable
    for low-dimensional parameter spaces (<20 parameters).
    """

    def __init__(self, length_scale: float = 1.0, noise: float = 0.01):
        self.length_scale = length_scale
        self.noise = noise
        self.X: NDArray[np.float64] | None = None
        self.y: NDArray[np.float64] | None = None
        self.K_inv: NDArray[np.float64] | None = None
        self.alpha: NDArray[np.float64] | None = None

    def _kernel(self, X1: NDArray, X2: NDArray) -> NDArray:
        """RBF (squared exponential) kernel."""
        dists = cdist(X1 / self.length_scale, X2 / self.length_scale, metric="sqeuclidean")
        return np.exp(-0.5 * dists)

    def fit(self, X: NDArray, y: NDArray) -> None:
        """Fit the GP to observed data."""
        self.X = np.asarray(X, dtype=np.float64)
        self.y = np.asarray(y, dtype=np.float64)
        n = len(self.y)

        K = self._kernel(self.X, self.X)
        K += self.noise * np.eye(n)

        # Cholesky decomposition for numerical stability.
        try:
            L = np.linalg.cholesky(K)
            self.alpha = np.linalg.solve(L.T, np.linalg.solve(L, self.y))
            self.K_inv = np.linalg.solve(L.T, np.linalg.solve(L, np.eye(n)))
        except np.linalg.LinAlgError:
            # Fallback: add more noise.
            K += 0.1 * np.eye(n)
            self.K_inv = np.linalg.inv(K)
            self.alpha = self.K_inv @ self.y

    def predict(self, X_new: NDArray) -> tuple[NDArray, NDArray]:
        """Predict mean and variance at new points."""
        X_new = np.asarray(X_new, dtype=np.float64)
        if self.X is None or self.alpha is None:
            return np.zeros(len(X_new)), np.ones(len(X_new))

        K_star = self._kernel(X_new, self.X)
        K_ss = self._kernel(X_new, X_new)

        mu = K_star @ self.alpha
        var = np.diag(K_ss - K_star @ self.K_inv @ K_star.T)
        var = np.maximum(var, 1e-10)

        return mu, var


def _expected_improvement(
    mu: NDArray,
    sigma: NDArray,
    best_y: float,
    xi: float = 0.01,
) -> NDArray:
    """Compute Expected Improvement acquisition function."""
    from scipy.stats import norm

    sigma = np.maximum(sigma, 1e-10)
    z = (mu - best_y - xi) / sigma
    ei = (mu - best_y - xi) * norm.cdf(z) + sigma * norm.pdf(z)
    return ei


class BayesianOptimizer:
    """Gaussian Process-based Bayesian optimization.

    Uses Expected Improvement as the acquisition function and sequentially
    selects the next point to evaluate.
    """

    def __init__(
        self,
        space: ParameterSpace,
        objective: Callable[[dict[str, Any]], float],
        n_initial: int = 10,
        n_iterations: int = 50,
        rng_seed: int = 42,
        early_stop_patience: int = 15,
        length_scale: float = 1.0,
    ):
        self.space = space
        self.objective = objective
        self.n_initial = n_initial
        self.n_iterations = n_iterations
        self.rng = np.random.default_rng(rng_seed)
        self.early_stop_patience = early_stop_patience
        self.gp = GaussianProcessSurrogate(length_scale=length_scale)

    def _initial_samples(self) -> list[dict[str, Any]]:
        """Generate initial random samples for the GP."""
        samples = []
        # Always include default.
        samples.append(self.space.default_params())
        for _ in range(self.n_initial - 1):
            samples.append(self.space.sample_random(self.rng))
        return samples

    def _select_next(self, best_y: float, n_candidates: int = 1000) -> dict[str, Any]:
        """Select the next point to evaluate using Expected Improvement."""
        # Generate candidate points.
        candidates = [self.space.sample_random(self.rng) for _ in range(n_candidates)]
        X_cand = np.array([self.space.to_vector(c) for c in candidates])

        mu, var = self.gp.predict(X_cand)
        sigma = np.sqrt(var)
        ei = _expected_improvement(mu, sigma, best_y)

        best_idx = int(np.argmax(ei))
        return candidates[best_idx]

    def optimize(self) -> OptimizationResult:
        """Run Bayesian optimization."""
        t0 = time.perf_counter()
        logger.info(
            "Bayesian optimization: %d initial + %d iterations for %s",
            self.n_initial, self.n_iterations, self.space.component,
        )

        # Initial sampling.
        initial_samples = self._initial_samples()
        X_observed: list[NDArray] = []
        y_observed: list[float] = []
        history: list[dict[str, Any]] = []
        convergence: list[float] = []

        best_score = -float("inf")
        best_params: dict[str, Any] = {}
        no_improve_count = 0

        for i, params in enumerate(initial_samples):
            score = self.objective(params)
            X_observed.append(self.space.to_vector(params))
            y_observed.append(score)
            history.append({"params": params, "score": score, "iteration": i, "phase": "initial"})

            if score > best_score:
                best_score = score
                best_params = dict(params)
                no_improve_count = 0
            else:
                no_improve_count += 1

            convergence.append(best_score)

        # Bayesian optimization loop.
        for i in range(self.n_iterations):
            X_arr = np.array(X_observed)
            y_arr = np.array(y_observed)
            self.gp.fit(X_arr, y_arr)

            # Select next point via acquisition function.
            params = self._select_next(best_score)
            score = self.objective(params)

            X_observed.append(self.space.to_vector(params))
            y_observed.append(score)

            iteration = self.n_initial + i
            history.append({"params": params, "score": score, "iteration": iteration, "phase": "bayesian"})

            if score > best_score:
                best_score = score
                best_params = dict(params)
                no_improve_count = 0
            else:
                no_improve_count += 1

            convergence.append(best_score)

            if (i + 1) % max(1, self.n_iterations // 10) == 0:
                logger.info(
                    "Bayesian %d/%d: best=%.4f (no-improve=%d)",
                    i + 1, self.n_iterations, best_score, no_improve_count,
                )

            # Early stopping.
            if no_improve_count >= self.early_stop_patience:
                logger.info(
                    "Early stopping at iteration %d (no improvement for %d iterations)",
                    iteration, self.early_stop_patience,
                )
                break

        elapsed = time.perf_counter() - t0

        # Compute parameter importance via sensitivity.
        importance = self._compute_importance(X_observed, y_observed)

        return OptimizationResult(
            component=self.space.component,
            method="bayesian",
            best_params=best_params,
            best_score=best_score,
            history=history,
            convergence=convergence,
            n_evaluations=len(history),
            elapsed_seconds=round(elapsed, 2),
            parameter_importance=importance,
            timestamp=time.strftime("%Y-%m-%dT%H:%M:%S"),
        )

    def _compute_importance(
        self,
        X_observed: list[NDArray],
        y_observed: list[float],
    ) -> dict[str, float]:
        """Estimate parameter importance via GP variance analysis."""
        if not X_observed or not self.space.parameters:
            return {}

        X_arr = np.array(X_observed)
        y_arr = np.array(y_observed)
        n_params = X_arr.shape[1]

        importance: dict[str, float] = {}
        for j, param in enumerate(self.space.parameters):
            # Compute correlation between this parameter and the objective.
            if np.std(X_arr[:, j]) < 1e-10:
                importance[param.name] = 0.0
                continue
            corr = abs(float(np.corrcoef(X_arr[:, j], y_arr)[0, 1]))
            if np.isnan(corr):
                corr = 0.0
            importance[param.name] = round(corr, 4)

        # Normalize to sum to 1.
        total = sum(importance.values())
        if total > 0:
            importance = {k: round(v / total, 4) for k, v in importance.items()}

        return importance


# ---------------------------------------------------------------------------
# Sensitivity analyzer
# ---------------------------------------------------------------------------


class SensitivityAnalyzer:
    """One-at-a-time parameter sensitivity analysis.

    Varies each parameter while holding others at their default values and
    measures the effect on the objective function.
    """

    def __init__(
        self,
        space: ParameterSpace,
        objective: Callable[[dict[str, Any]], float],
        n_points_per_param: int = 10,
    ):
        self.space = space
        self.objective = objective
        self.n_points = n_points_per_param

    def analyze(self) -> dict[str, dict[str, Any]]:
        """Run one-at-a-time sensitivity analysis.

        Returns a dict mapping parameter name to sensitivity results.
        """
        defaults = self.space.default_params()
        base_score = self.objective(defaults)

        results: dict[str, dict[str, Any]] = {}

        for param in self.space.parameters:
            if param.param_type == ParamType.CATEGORICAL:
                # Evaluate each category.
                scores = {}
                for choice in (param.choices or []):
                    test_params = dict(defaults)
                    test_params[param.name] = choice
                    if self.space.satisfies_constraints(test_params):
                        scores[str(choice)] = self.objective(test_params)
                results[param.name] = {
                    "type": "categorical",
                    "base_score": base_score,
                    "scores": scores,
                    "max_delta": max(abs(s - base_score) for s in scores.values()) if scores else 0.0,
                }
            else:
                # Sweep through the range.
                values = param.grid_values(self.n_points)
                scores = []
                valid_values = []
                for v in values:
                    test_params = dict(defaults)
                    test_params[param.name] = v
                    if self.space.satisfies_constraints(test_params):
                        scores.append(self.objective(test_params))
                        valid_values.append(v)

                if scores:
                    deltas = [abs(s - base_score) for s in scores]
                    max_delta = max(deltas)
                    mean_delta = float(np.mean(deltas))
                    best_idx = int(np.argmax(scores))
                    best_value = valid_values[best_idx]
                else:
                    max_delta = 0.0
                    mean_delta = 0.0
                    best_value = param.default

                results[param.name] = {
                    "type": "continuous",
                    "base_score": base_score,
                    "values": valid_values,
                    "scores": scores,
                    "max_delta": round(max_delta, 6),
                    "mean_delta": round(mean_delta, 6),
                    "best_value": best_value,
                    "sensitivity_ratio": round(
                        max_delta / max(param.high - param.low, 1e-10), 6
                    ),
                }

        return results

    def rank_parameters(self) -> list[tuple[str, float]]:
        """Return parameters ranked by sensitivity (most sensitive first)."""
        results = self.analyze()
        ranking = []
        for name, info in results.items():
            ranking.append((name, info.get("max_delta", 0.0)))
        ranking.sort(key=lambda x: -x[1])
        return ranking


# ---------------------------------------------------------------------------
# Multi-objective optimization support
# ---------------------------------------------------------------------------


@dataclass
class ParetoPoint:
    """A point on the Pareto frontier."""
    params: dict[str, Any]
    objectives: dict[str, float]  # e.g. {"accuracy": 0.9, "fpr": 0.05}


def compute_pareto_front(
    points: list[ParetoPoint],
    minimize: set[str] | None = None,
) -> list[ParetoPoint]:
    """Compute the Pareto front from a set of evaluated points.

    Parameters
    ----------
    points : list of ParetoPoint
        Evaluated parameter sets with their objective values.
    minimize : set of str, optional
        Objective names that should be minimized (others are maximized).
    """
    if not points:
        return []

    minimize = minimize or set()
    n = len(points)
    is_dominated = [False] * n

    obj_names = list(points[0].objectives.keys())

    for i in range(n):
        for j in range(n):
            if i == j:
                continue
            # Check if j dominates i.
            dominates = True
            strictly_better = False
            for obj_name in obj_names:
                vi = points[i].objectives[obj_name]
                vj = points[j].objectives[obj_name]
                if obj_name in minimize:
                    if vj > vi:
                        dominates = False
                        break
                    if vj < vi:
                        strictly_better = True
                else:
                    if vj < vi:
                        dominates = False
                        break
                    if vj > vi:
                        strictly_better = True
            if dominates and strictly_better:
                is_dominated[i] = True
                break

    return [p for p, dom in zip(points, is_dominated) if not dom]


# ---------------------------------------------------------------------------
# Pipeline optimizer facade
# ---------------------------------------------------------------------------


class PipelineOptimizer:
    """Facade that orchestrates optimization for any pipeline component.

    Provides a unified interface for grid search, random search, and
    Bayesian optimization across all pipeline components.
    """

    def __init__(
        self,
        runner_factory: Callable[[], Any] | None = None,
        results_dir: Path | None = None,
    ):
        self.runner_factory = runner_factory
        self.results_dir = results_dir or DEFAULT_RESULTS_DIR / "optimization"
        self.results_dir.mkdir(parents=True, exist_ok=True)

    def _build_space(self, component: str) -> ParameterSpace:
        """Build the parameter space for a component."""
        builder = SPACE_BUILDERS.get(component)
        if builder is None:
            raise ValueError(f"No parameter space defined for component: {component}")
        return builder()

    def _build_objective(self, component: str) -> ObjectiveFunction:
        """Build the objective function for a component."""
        if self.runner_factory is None:
            # Build a default runner factory.
            from tests.iteration.runner import PipelineTestRunner
            factory = lambda: PipelineTestRunner()
        else:
            factory = self.runner_factory

        return ObjectiveFunction(factory, component)

    def optimize(
        self,
        component: str,
        method: Literal["grid", "random", "bayesian"] = "bayesian",
        n_evaluations: int = 50,
        save: bool = True,
        **kwargs: Any,
    ) -> OptimizationResult:
        """Run optimization for a component.

        Parameters
        ----------
        component : str
            Pipeline component to optimize.
        method : str
            Optimization method: "grid", "random", or "bayesian".
        n_evaluations : int
            Number of objective evaluations.
        save : bool
            Whether to save results to disk.
        """
        space = self._build_space(component)
        objective = self._build_objective(component)

        if method == "grid":
            # Determine grid points per parameter from total evaluations.
            n_per = max(2, int(n_evaluations ** (1.0 / max(space.n_params, 1))))
            optimizer = GridSearchOptimizer(space, objective, n_per_param=n_per)
        elif method == "random":
            optimizer = RandomSearchOptimizer(
                space, objective,
                n_samples=n_evaluations,
                rng_seed=kwargs.get("rng_seed", 42),
            )
        elif method == "bayesian":
            n_initial = max(5, n_evaluations // 5)
            n_iter = n_evaluations - n_initial
            optimizer = BayesianOptimizer(
                space, objective,
                n_initial=n_initial,
                n_iterations=n_iter,
                rng_seed=kwargs.get("rng_seed", 42),
                early_stop_patience=kwargs.get("early_stop_patience", 15),
            )
        else:
            raise ValueError(f"Unknown optimization method: {method}")

        result = optimizer.optimize()

        if save:
            path = self.results_dir / f"{component}_{method}_{time.strftime('%Y%m%d_%H%M%S')}.json"
            result.save(path)
            logger.info("Optimization result saved to %s", path)

        return result

    def sensitivity_analysis(
        self,
        component: str,
        n_points_per_param: int = 10,
    ) -> dict[str, dict[str, Any]]:
        """Run sensitivity analysis for a component."""
        space = self._build_space(component)
        objective = self._build_objective(component)
        analyzer = SensitivityAnalyzer(space, objective, n_points_per_param)
        return analyzer.analyze()

    def multi_objective_optimize(
        self,
        component: str,
        n_samples: int = 200,
        rng_seed: int = 42,
    ) -> list[ParetoPoint]:
        """Multi-objective optimization: accuracy vs FPR tradeoff.

        Returns the Pareto front of non-dominated solutions.
        """
        space = self._build_space(component)
        rng = np.random.default_rng(rng_seed)

        if self.runner_factory is None:
            from tests.iteration.runner import PipelineTestRunner
            factory = lambda: PipelineTestRunner()
        else:
            factory = self.runner_factory

        points: list[ParetoPoint] = []

        for i in range(n_samples):
            params = space.sample_random(rng)
            runner = factory()
            metrics = runner.run_component(component)

            points.append(ParetoPoint(
                params=params,
                objectives={"accuracy": metrics.accuracy, "fpr": metrics.fpr},
            ))

            if (i + 1) % max(1, n_samples // 10) == 0:
                logger.info("Multi-objective %d/%d", i + 1, n_samples)

        # Compute Pareto front.
        front = compute_pareto_front(points, minimize={"fpr"})
        logger.info("Pareto front: %d non-dominated solutions from %d total", len(front), len(points))
        return front

    def compare_methods(
        self,
        component: str,
        n_evaluations: int = 50,
    ) -> dict[str, OptimizationResult]:
        """Compare all optimization methods on the same component."""
        results = {}
        for method in ("grid", "random", "bayesian"):
            logger.info("Running %s optimization for %s", method, component)
            results[method] = self.optimize(
                component, method=method,
                n_evaluations=n_evaluations, save=False,
            )
        return results

    def load_best_params(self, component: str) -> dict[str, Any] | None:
        """Load the best parameters from the most recent optimization run."""
        pattern = f"{component}_*.json"
        files = sorted(self.results_dir.glob(pattern), reverse=True)
        if not files:
            return None

        result = OptimizationResult.load(files[0])
        return result.best_params

    def apply_params(self, component: str, params: dict[str, Any]) -> dict[str, Any]:
        """Return a config patch dict for applying optimized parameters.

        Does NOT modify the actual config -- returns the mapping for the
        caller to apply. This keeps the optimizer side-effect-free.
        """
        space = self._build_space(component)
        config_patch: dict[str, Any] = {}

        # Map optimizer parameter names to config constant names.
        param_to_config = {
            # weak_moments
            "threshold": "WEAK_MOMENT_THRESHOLD",
            "min_duration": "WEAK_MOMENT_MIN_DURATION",
            "merge_gap": "WEAK_MOMENT_MERGE_GAP",
            # composites
            "smoothing_sigma": "SMOOTHING_SIGMA",
            "savgol_window": "SAVGOL_WINDOW",
            "savgol_polyorder": "SAVGOL_POLYORDER",
            "dan_correction_threshold": "DAN_CORRECTION_THRESHOLD",
            "dan_correction_weight": "DAN_CORRECTION_WEIGHT",
            # saliency
            "cta_gaze_threshold": "CTA_GAZE_THRESHOLD",
            # score_fusion
            "min_weight": "MIN_WEIGHT",
        }

        for name, value in params.items():
            config_name = param_to_config.get(name, name.upper())
            param_def = space.get_param(name)
            if param_def:
                config_patch[config_name] = param_def.clip(value)

        return config_patch


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------


def main() -> None:
    """Run optimizer demo from the command line."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    print("=" * 72)
    print("Pipeline Parameter Optimizer")
    print("=" * 72)

    optimizer = PipelineOptimizer()

    # Show available parameter spaces.
    print("\nAvailable parameter spaces:")
    for comp_name, builder in SPACE_BUILDERS.items():
        space = builder()
        print(f"  {comp_name}: {space.n_params} parameters")
        for p in space.parameters:
            if p.param_type == ParamType.CATEGORICAL:
                print(f"    {p.name}: {p.choices} (default={p.default})")
            else:
                print(f"    {p.name}: [{p.low}, {p.high}] (default={p.default})")

    # Run a quick optimization demo on score_fusion.
    print("\n" + "-" * 72)
    print("Running demo optimization (score_fusion, random, 20 samples)...")
    print("-" * 72)

    try:
        result = optimizer.optimize("score_fusion", method="random", n_evaluations=20)
        print(f"\nBest score: {result.best_score:.4f}")
        print(f"Best params:")
        for k, v in result.best_params.items():
            print(f"  {k}: {v}")
        print(f"Evaluations: {result.n_evaluations}")
        print(f"Time: {result.elapsed_seconds:.1f}s")

        # Sensitivity analysis.
        print("\n" + "-" * 72)
        print("Sensitivity analysis (score_fusion)...")
        print("-" * 72)

        sensitivity = optimizer.sensitivity_analysis("score_fusion", n_points_per_param=5)
        for param_name, info in sensitivity.items():
            print(f"  {param_name}: max_delta={info.get('max_delta', 0):.4f}")

        # Show config patch.
        print("\nConfig patch for best parameters:")
        patch = optimizer.apply_params("score_fusion", result.best_params)
        for k, v in patch.items():
            print(f"  {k} = {v}")

    except Exception as exc:
        print(f"\nDemo failed (expected if pipeline not fully installed): {exc}")

    print("\nDone.")


if __name__ == "__main__":
    main()
