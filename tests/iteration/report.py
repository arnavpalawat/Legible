"""Iteration report generator for pipeline test and optimization runs.

Takes ComponentMetrics + OptimizationResult and produces structured reports
in Markdown, JSON, and console formats.  Supports historical trend tracking,
regression alerts, comparative before/after analysis, ASCII sparklines,
convergence summaries, and actionable parameter change recommendations.

The report pipeline:

    1. Collect ComponentMetrics from PipelineTestRunner.run_all()
    2. Collect OptimizationResult from PipelineOptimizer.optimize()
    3. Compute regression diffs via RegressionTracker.compare()
    4. Build IterationReport -> ComponentReport per component
    5. Generate executive summary with top issues/improvements
    6. Format as Markdown, JSON, or console text
    7. Save to disk and track historical trends

Usage:
    python -m tests.iteration.report
"""

from __future__ import annotations

import json
import logging
import math
import statistics
import time
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

import numpy as np

from tests.iteration.runner import ComponentMetrics, RegressionDiff, RegressionTracker
from tests.iteration.optimizer import OptimizationResult

logger = logging.getLogger(__name__)

DEFAULT_RESULTS_DIR = Path(__file__).resolve().parent.parent.parent / "data" / "iteration_results"

# ---------------------------------------------------------------------------
# Scoring thresholds for health assessment
# ---------------------------------------------------------------------------

HEALTH_CRITICAL_ACCURACY = 0.5
HEALTH_DEGRADED_ACCURACY = 0.8
HEALTH_CRITICAL_REGRESSION_PCT = 20.0
HEALTH_DEGRADED_REGRESSION_PCT = 5.0
RECOMMENDATION_MIN_CHANGE_PCT = 5.0
RECOMMENDATION_HIGH_IMPORTANCE = 0.1
RECOMMENDATION_MED_IMPORTANCE = 0.05

# ---------------------------------------------------------------------------
# Component report
# ---------------------------------------------------------------------------


@dataclass
class ComponentReport:
    """Per-component sub-report with metrics, regression info, and recommendations.

    Contains everything needed to understand a single component's current state:
    its test metrics, comparison to baseline, any regressions or improvements,
    edge case coverage, optimization suggestions, and an overall health label.
    """

    component: str
    current_metrics: dict[str, Any] = field(default_factory=dict)
    baseline_metrics: dict[str, Any] | None = None
    regressions: list[dict[str, Any]] = field(default_factory=list)
    improvements: list[dict[str, Any]] = field(default_factory=list)
    edge_case_summary: dict[str, bool] = field(default_factory=dict)
    optimization_result: dict[str, Any] | None = None
    parameter_recommendations: list[dict[str, Any]] = field(default_factory=list)
    health: str = "unknown"  # "healthy", "degraded", "critical", "unknown"
    notes: list[str] = field(default_factory=list)

    # Detailed per-scenario breakdown.
    scenario_details: list[dict[str, Any]] = field(default_factory=list)

    # Latency distribution.
    latency_p50: float = 0.0
    latency_p90: float = 0.0
    latency_p99: float = 0.0
    latency_max: float = 0.0

    # Trend data (populated from history).
    accuracy_trend: list[float] = field(default_factory=list)
    fpr_trend: list[float] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def edge_case_pass_rate(self) -> float:
        """Fraction of edge cases that passed."""
        if not self.edge_case_summary:
            return 1.0
        return sum(1 for v in self.edge_case_summary.values() if v) / len(self.edge_case_summary)

    @property
    def has_regressions(self) -> bool:
        return len(self.regressions) > 0

    @property
    def has_improvements(self) -> bool:
        return len(self.improvements) > 0

    @property
    def n_recommendations(self) -> int:
        return len(self.parameter_recommendations)

    @property
    def accuracy(self) -> float:
        return float(self.current_metrics.get("accuracy", 0.0))

    @property
    def fpr(self) -> float:
        return float(self.current_metrics.get("fpr", 0.0))

    def summary_line(self) -> str:
        """One-line summary of this component's status."""
        parts = [f"{self.component}: {self.health}"]
        parts.append(f"accuracy={self.accuracy:.1%}")
        if self.has_regressions:
            parts.append(f"{len(self.regressions)} regression(s)")
        if self.has_improvements:
            parts.append(f"{len(self.improvements)} improvement(s)")
        return ", ".join(parts)


# ---------------------------------------------------------------------------
# Report history
# ---------------------------------------------------------------------------


class ReportHistory:
    """Load, save, and compare historical iteration reports."""

    def __init__(self, storage_dir: Path | None = None):
        self.storage_dir = storage_dir or DEFAULT_RESULTS_DIR / "reports"
        self.storage_dir.mkdir(parents=True, exist_ok=True)

    def save(self, report: "IterationReport") -> Path:
        """Save a report to disk."""
        ts = report.timestamp.replace(":", "-").replace(" ", "_")
        path = self.storage_dir / f"report_{ts}.json"
        path.write_text(json.dumps(report.to_dict(), indent=2, default=str))
        logger.info("Report saved to %s", path)
        return path

    def load(self, path: Path) -> dict[str, Any]:
        """Load a report from disk."""
        return json.loads(path.read_text())

    def list_reports(self, limit: int = 20) -> list[Path]:
        """List recent report files."""
        files = sorted(self.storage_dir.glob("report_*.json"), reverse=True)
        return files[:limit]

    def load_recent(self, limit: int = 10) -> list[dict[str, Any]]:
        """Load the N most recent reports."""
        files = self.list_reports(limit)
        reports = []
        for f in files:
            try:
                reports.append(self.load(f))
            except (json.JSONDecodeError, OSError):
                continue
        return reports

    def trend(self, component: str, metric: str, limit: int = 20) -> list[tuple[str, float]]:
        """Extract a time series for a specific metric from recent reports.

        Returns list of (timestamp, value) tuples, oldest first.
        """
        reports = self.load_recent(limit)
        points: list[tuple[str, float]] = []

        for report_dict in reversed(reports):
            ts = report_dict.get("timestamp", "")
            comp_reports = report_dict.get("component_reports", {})
            if component in comp_reports:
                cr = comp_reports[component]
                current = cr.get("current_metrics", {})
                if metric in current:
                    points.append((ts, float(current[metric])))

        return points

    def compare_reports(
        self,
        report_a: dict[str, Any],
        report_b: dict[str, Any],
    ) -> dict[str, dict[str, Any]]:
        """Compare two reports and return per-component diffs."""
        diffs: dict[str, dict[str, Any]] = {}

        comps_a = report_a.get("component_reports", {})
        comps_b = report_b.get("component_reports", {})
        all_comps = set(comps_a.keys()) | set(comps_b.keys())

        for comp in sorted(all_comps):
            cr_a = comps_a.get(comp, {}).get("current_metrics", {})
            cr_b = comps_b.get(comp, {}).get("current_metrics", {})

            comp_diff: dict[str, Any] = {}
            for metric in ("accuracy", "fpr", "fnr", "latency_ms"):
                va = cr_a.get(metric, 0.0)
                vb = cr_b.get(metric, 0.0)
                comp_diff[metric] = {
                    "before": va,
                    "after": vb,
                    "delta": round(vb - va, 6),
                    "pct_change": round(
                        ((vb - va) / max(abs(va), 1e-10)) * 100, 2
                    ),
                }
            diffs[comp] = comp_diff

        return diffs

    def aggregate_stats(self, limit: int = 20) -> dict[str, dict[str, Any]]:
        """Compute aggregate statistics across recent reports.

        Returns per-component aggregate stats: mean, std, min, max for each
        tracked metric, plus the number of reports sampled.
        """
        reports = self.load_recent(limit)
        if not reports:
            return {}

        # Collect metric values per component.
        comp_metrics: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
        for report_dict in reports:
            comp_reports = report_dict.get("component_reports", {})
            for comp, cr in comp_reports.items():
                current = cr.get("current_metrics", {})
                for metric in ("accuracy", "fpr", "fnr", "latency_ms"):
                    if metric in current:
                        comp_metrics[comp][metric].append(float(current[metric]))

        result: dict[str, dict[str, Any]] = {}
        for comp, metrics_dict in comp_metrics.items():
            result[comp] = {"n_reports": len(reports)}
            for metric, values in metrics_dict.items():
                if values:
                    result[comp][metric] = {
                        "mean": round(float(np.mean(values)), 6),
                        "std": round(float(np.std(values)), 6),
                        "min": round(float(np.min(values)), 6),
                        "max": round(float(np.max(values)), 6),
                        "median": round(float(np.median(values)), 6),
                    }

        return result

    def find_best_run(self, component: str, metric: str = "accuracy") -> dict[str, Any] | None:
        """Find the report with the best value for a metric on a component."""
        reports = self.load_recent(50)
        best_val = -float("inf")
        best_report = None

        for report_dict in reports:
            comp_reports = report_dict.get("component_reports", {})
            cr = comp_reports.get(component, {})
            current = cr.get("current_metrics", {})
            val = current.get(metric)
            if val is not None and float(val) > best_val:
                best_val = float(val)
                best_report = report_dict

        return best_report

    def detect_anomalies(
        self,
        component: str,
        metric: str = "accuracy",
        z_threshold: float = 2.0,
    ) -> list[dict[str, Any]]:
        """Detect anomalous metric values across report history.

        Uses z-score based detection: points more than z_threshold standard
        deviations from the mean are flagged as anomalies.
        """
        points = self.trend(component, metric, limit=50)
        if len(points) < 5:
            return []

        values = np.array([v for _, v in points])
        mean_val = float(np.mean(values))
        std_val = float(np.std(values))

        if std_val < 1e-10:
            return []

        anomalies: list[dict[str, Any]] = []
        for ts, val in points:
            z = (val - mean_val) / std_val
            if abs(z) > z_threshold:
                anomalies.append({
                    "timestamp": ts,
                    "value": val,
                    "z_score": round(z, 3),
                    "direction": "above" if z > 0 else "below",
                })

        return anomalies


# ---------------------------------------------------------------------------
# Report formatter
# ---------------------------------------------------------------------------


class ReportFormatter:
    """Formats reports in Markdown, JSON, and console output.

    Provides three output formats:
    - Markdown: for rendering in GitHub PRs, documentation, and notebooks.
    - JSON: for machine consumption and pipeline integration.
    - Console: for terminal display with ASCII charts.
    """

    # -- ASCII chart helpers ------------------------------------------------

    @staticmethod
    def _ascii_sparkline(values: list[float], width: int = 20) -> str:
        """Generate an ASCII sparkline from a series of values.

        Uses Unicode block characters for compact visual display.
        """
        if not values:
            return ""

        blocks = " _.-~^*"
        min_val = min(values)
        max_val = max(values)
        val_range = max_val - min_val

        if val_range < 1e-10:
            return blocks[3] * min(len(values), width)

        # Resample to width if needed.
        if len(values) > width:
            step = len(values) / width
            resampled = [values[int(i * step)] for i in range(width)]
        else:
            resampled = values

        chars = []
        for v in resampled:
            normalized = (v - min_val) / val_range
            idx = int(normalized * (len(blocks) - 1))
            idx = max(0, min(len(blocks) - 1, idx))
            chars.append(blocks[idx])

        return "".join(chars)

    @staticmethod
    def _ascii_bar(value: float, max_value: float = 1.0, width: int = 30) -> str:
        """Generate an ASCII progress bar."""
        if max_value <= 0:
            return "[" + " " * width + "]"
        fraction = max(0.0, min(1.0, value / max_value))
        filled = int(fraction * width)
        bar = "#" * filled + "-" * (width - filled)
        return f"[{bar}]"

    @staticmethod
    def _ascii_histogram(
        values: list[float],
        n_bins: int = 10,
        width: int = 40,
        label: str = "",
    ) -> str:
        """Generate an ASCII histogram from values."""
        if not values:
            return "  (no data)"

        min_val = min(values)
        max_val = max(values)
        if max_val == min_val:
            return f"  All values: {min_val:.4f}"

        bin_width = (max_val - min_val) / n_bins
        bins = [0] * n_bins
        for v in values:
            idx = int((v - min_val) / bin_width)
            idx = min(idx, n_bins - 1)
            bins[idx] += 1

        max_count = max(bins) if bins else 1
        lines: list[str] = []
        if label:
            lines.append(f"  {label}")
        for i, count in enumerate(bins):
            lo = min_val + i * bin_width
            hi = lo + bin_width
            bar_len = int(count / max_count * width)
            bar = "#" * bar_len
            lines.append(f"  {lo:7.2f}-{hi:7.2f} |{bar} ({count})")

        return "\n".join(lines)

    @staticmethod
    def _convergence_chart(
        values: list[float],
        width: int = 50,
        height: int = 10,
        title: str = "Convergence",
    ) -> str:
        """Generate an ASCII convergence chart.

        Displays how the best score improved over iterations.
        """
        if not values:
            return f"  {title}: (no data)"

        min_val = min(values)
        max_val = max(values)
        val_range = max_val - min_val

        if val_range < 1e-10:
            return f"  {title}: flat at {min_val:.4f}"

        # Resample to width.
        if len(values) > width:
            step = len(values) / width
            resampled = [values[int(i * step)] for i in range(width)]
        else:
            resampled = values
            width = len(resampled)

        lines: list[str] = []
        lines.append(f"  {title} ({len(values)} iterations)")
        lines.append(f"  {max_val:.4f} |")

        for row in range(height):
            threshold = max_val - (row + 0.5) * val_range / height
            line_chars = []
            for v in resampled:
                if v >= threshold:
                    line_chars.append("*")
                else:
                    line_chars.append(" ")
            y_label = f"  {threshold:7.4f} |"
            lines.append(y_label + "".join(line_chars))

        lines.append(f"  {min_val:.4f} |" + "-" * width)
        lines.append("           " + "0" + " " * (width - 5) + str(len(values)))

        return "\n".join(lines)

    @staticmethod
    def _format_duration(seconds: float) -> str:
        """Format seconds into a human-readable duration string."""
        if seconds < 1.0:
            return f"{seconds * 1000:.0f}ms"
        elif seconds < 60.0:
            return f"{seconds:.1f}s"
        elif seconds < 3600.0:
            minutes = int(seconds // 60)
            secs = seconds % 60
            return f"{minutes}m {secs:.0f}s"
        else:
            hours = int(seconds // 3600)
            minutes = int((seconds % 3600) // 60)
            return f"{hours}h {minutes}m"

    @staticmethod
    def _health_indicator(health: str) -> str:
        """Return a text indicator for health status."""
        indicators = {
            "healthy": "[OK]",
            "degraded": "[!!]",
            "critical": "[XX]",
            "unknown": "[??]",
        }
        return indicators.get(health, "[??]")

    # -- Markdown -----------------------------------------------------------

    @staticmethod
    def to_markdown(report: "IterationReport") -> str:
        """Generate a Markdown report."""
        lines: list[str] = []
        lines.append(f"# Pipeline Iteration Report")
        lines.append(f"")
        lines.append(f"**Generated:** {report.timestamp}")
        lines.append(f"")

        # Executive summary.
        lines.append(f"## Executive Summary")
        lines.append(f"")
        if report.executive_summary:
            if report.executive_summary.get("top_issues"):
                lines.append(f"### Top Issues")
                for issue in report.executive_summary["top_issues"]:
                    lines.append(f"- {issue}")
                lines.append(f"")
            if report.executive_summary.get("top_improvements"):
                lines.append(f"### Top Improvements")
                for imp in report.executive_summary["top_improvements"]:
                    lines.append(f"- {imp}")
                lines.append(f"")
            if report.executive_summary.get("overall_health"):
                lines.append(f"**Overall Health:** {report.executive_summary['overall_health']}")
                lines.append(f"")

        # Component summary table.
        lines.append(f"## Component Summary")
        lines.append(f"")
        lines.append(f"| Component | Tests | Pass | Fail | Accuracy | FPR | Latency | Health |")
        lines.append(f"|-----------|-------|------|------|----------|-----|---------|--------|")

        for comp_name, cr in report.component_reports.items():
            m = cr.current_metrics
            lines.append(
                f"| {comp_name} "
                f"| {m.get('n_tests', 0)} "
                f"| {m.get('n_passed', 0)} "
                f"| {m.get('n_failed', 0)} "
                f"| {m.get('accuracy', 0):.1%} "
                f"| {m.get('fpr', 0):.3f} "
                f"| {m.get('latency_ms', 0):.1f}ms "
                f"| {cr.health} |"
            )
        lines.append(f"")

        # Per-component details.
        for comp_name, cr in report.component_reports.items():
            lines.append(f"## {comp_name}")
            lines.append(f"")

            # Metrics vs baseline.
            if cr.baseline_metrics:
                lines.append(f"### Metrics vs Baseline")
                lines.append(f"")
                lines.append(f"| Metric | Baseline | Current | Change |")
                lines.append(f"|--------|----------|---------|--------|")
                for metric in ("accuracy", "fpr", "fnr", "latency_ms"):
                    base_val = cr.baseline_metrics.get(metric, 0.0)
                    curr_val = cr.current_metrics.get(metric, 0.0)
                    delta = curr_val - base_val
                    pct = (delta / max(abs(base_val), 1e-10)) * 100
                    lines.append(
                        f"| {metric} | {base_val:.4f} | {curr_val:.4f} | {delta:+.4f} ({pct:+.1f}%) |"
                    )
                lines.append(f"")

            # Regressions.
            if cr.regressions:
                lines.append(f"### Regressions")
                lines.append(f"")
                for reg in cr.regressions:
                    lines.append(
                        f"- **{reg['metric_name']}**: {reg['baseline_value']:.4f} -> "
                        f"{reg['current_value']:.4f} ({reg['pct_change']:+.1f}%)"
                    )
                lines.append(f"")

            # Improvements.
            if cr.improvements:
                lines.append(f"### Improvements")
                lines.append(f"")
                for imp in cr.improvements:
                    lines.append(
                        f"- **{imp['metric_name']}**: {imp['baseline_value']:.4f} -> "
                        f"{imp['current_value']:.4f} ({imp['pct_change']:+.1f}%)"
                    )
                lines.append(f"")

            # Edge cases.
            if cr.edge_case_summary:
                lines.append(f"### Edge Case Coverage")
                lines.append(f"")
                for name, passed in cr.edge_case_summary.items():
                    status = "PASS" if passed else "FAIL"
                    lines.append(f"- {name}: **{status}**")
                lines.append(f"")

            # Parameter recommendations.
            if cr.parameter_recommendations:
                lines.append(f"### Parameter Recommendations")
                lines.append(f"")
                lines.append(f"| Parameter | Current | Recommended | Confidence |")
                lines.append(f"|-----------|---------|-------------|------------|")
                for rec in cr.parameter_recommendations:
                    lines.append(
                        f"| {rec['parameter']} "
                        f"| {rec.get('current_value', 'N/A')} "
                        f"| {rec.get('recommended_value', 'N/A')} "
                        f"| {rec.get('confidence', 'N/A')} |"
                    )
                lines.append(f"")

            # Notes.
            if cr.notes:
                lines.append(f"### Notes")
                lines.append(f"")
                for note in cr.notes:
                    lines.append(f"- {note}")
                lines.append(f"")

        # Optimization results.
        if report.optimization_results:
            lines.append(f"## Optimization Results")
            lines.append(f"")
            for comp_name, opt in report.optimization_results.items():
                lines.append(f"### {comp_name} ({opt.get('method', 'N/A')})")
                lines.append(f"")
                lines.append(f"- **Best Score:** {opt.get('best_score', 0):.4f}")
                lines.append(f"- **Evaluations:** {opt.get('n_evaluations', 0)}")
                lines.append(f"- **Time:** {opt.get('elapsed_seconds', 0):.1f}s")
                lines.append(f"")
                if opt.get("best_params"):
                    lines.append(f"Best parameters:")
                    lines.append(f"```json")
                    lines.append(json.dumps(opt["best_params"], indent=2))
                    lines.append(f"```")
                    lines.append(f"")
                if opt.get("parameter_importance"):
                    lines.append(f"Parameter importance:")
                    for pname, imp in sorted(
                        opt["parameter_importance"].items(), key=lambda x: -x[1]
                    ):
                        bar = "#" * max(1, int(imp * 50))
                        lines.append(f"- {pname}: {imp:.4f} {bar}")
                    lines.append(f"")

        # Latency distribution.
        lines.append(f"## Latency Distribution")
        lines.append(f"")
        lines.append(f"| Component | P50 | P90 | P99 | Max |")
        lines.append(f"|-----------|-----|-----|-----|-----|")

        for comp_name, cr in report.component_reports.items():
            lines.append(
                f"| {comp_name} "
                f"| {cr.latency_p50:.1f}ms "
                f"| {cr.latency_p90:.1f}ms "
                f"| {cr.latency_p99:.1f}ms "
                f"| {cr.latency_max:.1f}ms |"
            )
        lines.append(f"")

        # Trend sparklines.
        any_trends = any(cr.accuracy_trend for cr in report.component_reports.values())
        if any_trends:
            lines.append(f"## Historical Trends")
            lines.append(f"")
            lines.append(f"Accuracy trend (oldest -> newest):")
            lines.append(f"")
            for comp_name, cr in report.component_reports.items():
                if cr.accuracy_trend:
                    spark = ReportFormatter._ascii_sparkline(cr.accuracy_trend, width=20)
                    latest = cr.accuracy_trend[-1] if cr.accuracy_trend else 0.0
                    lines.append(f"- **{comp_name}**: `{spark}` (latest: {latest:.1%})")
            lines.append(f"")

        # Scenario detail appendix.
        any_details = any(
            cr.scenario_details for cr in report.component_reports.values()
        )
        if any_details:
            lines.append(f"## Appendix: Scenario Details")
            lines.append(f"")
            for comp_name, cr in report.component_reports.items():
                if not cr.scenario_details:
                    continue
                lines.append(f"### {comp_name}")
                lines.append(f"")
                lines.append(f"| Scenario | Type | Status | Latency | Tags |")
                lines.append(f"|----------|------|--------|---------|------|")
                for detail in cr.scenario_details:
                    name = detail.get("scenario", "?")
                    stype = detail.get("type", "?")
                    status = "PASS" if detail.get("passed") else "FAIL"
                    latency = detail.get("latency_ms", 0.0)
                    tags = ", ".join(detail.get("tags", []))
                    lines.append(
                        f"| {name} | {stype} | {status} | {latency:.1f}ms | {tags} |"
                    )
                lines.append(f"")

        lines.append(f"---")
        lines.append(f"*Report generated by tests.iteration.report*")
        return "\n".join(lines)

    # -- JSON ---------------------------------------------------------------

    @staticmethod
    def to_json(report: "IterationReport") -> str:
        """Generate a JSON report."""
        return json.dumps(report.to_dict(), indent=2, default=str)

    # -- Console ------------------------------------------------------------

    @staticmethod
    def to_console(report: "IterationReport") -> str:
        """Generate a console-friendly text report with ASCII visualizations."""
        lines: list[str] = []
        w = 78

        lines.append("=" * w)
        lines.append("  PIPELINE ITERATION REPORT")
        lines.append(f"  Generated: {report.timestamp}")
        lines.append("=" * w)

        # Executive summary.
        if report.executive_summary:
            lines.append("")
            lines.append("  EXECUTIVE SUMMARY")
            lines.append("  " + "-" * (w - 4))
            health = report.executive_summary.get("overall_health", "unknown")
            n_comp = report.executive_summary.get("n_components", 0)
            n_healthy = report.executive_summary.get("n_healthy", 0)
            n_degraded = report.executive_summary.get("n_degraded", 0)
            n_critical = report.executive_summary.get("n_critical", 0)
            lines.append(f"  Overall Health: {health}")
            lines.append(
                f"  Components: {n_comp} total, "
                f"{n_healthy} healthy, {n_degraded} degraded, {n_critical} critical"
            )

            issues = report.executive_summary.get("top_issues", [])
            if issues:
                lines.append("")
                lines.append("  Top Issues:")
                for issue in issues:
                    lines.append(f"    [!] {issue}")

            improvements = report.executive_summary.get("top_improvements", [])
            if improvements:
                lines.append("")
                lines.append("  Top Improvements:")
                for imp in improvements:
                    lines.append(f"    [+] {imp}")

        # Component summary table.
        lines.append("")
        lines.append("  " + "-" * (w - 4))
        header = (
            f"  {'Component':<20} {'Tests':>5} {'Pass':>5} {'Fail':>5} "
            f"{'Acc':>7} {'FPR':>7} {'Latency':>9} {'Health':>8}"
        )
        lines.append(header)
        lines.append("  " + "-" * (w - 4))

        for comp_name, cr in report.component_reports.items():
            m = cr.current_metrics
            acc = m.get("accuracy", 0)
            fpr_val = m.get("fpr", 0)
            latency = m.get("latency_ms", 0)
            indicator = ReportFormatter._health_indicator(cr.health)
            lines.append(
                f"  {comp_name:<20} {m.get('n_tests', 0):>5} {m.get('n_passed', 0):>5} "
                f"{m.get('n_failed', 0):>5} {acc:>6.1%} {fpr_val:>6.3f} "
                f"{latency:>7.1f}ms {indicator:>8}"
            )

        # Accuracy bars.
        lines.append("")
        lines.append("  Accuracy Distribution:")
        for comp_name, cr in report.component_reports.items():
            acc = cr.accuracy
            bar = ReportFormatter._ascii_bar(acc, 1.0, 30)
            lines.append(f"    {comp_name:<18} {bar} {acc:.1%}")

        # Regressions section.
        all_regressions: list[tuple[str, dict]] = []
        for comp_name, cr in report.component_reports.items():
            for reg in cr.regressions:
                all_regressions.append((comp_name, reg))

        if all_regressions:
            lines.append("")
            lines.append("  REGRESSIONS")
            lines.append("  " + "-" * (w - 4))
            for comp_name, reg in all_regressions:
                lines.append(
                    f"    {comp_name}.{reg['metric_name']}: "
                    f"{reg['baseline_value']:.4f} -> {reg['current_value']:.4f} "
                    f"({reg['pct_change']:+.1f}%)"
                )

        # Improvements section.
        all_improvements: list[tuple[str, dict]] = []
        for comp_name, cr in report.component_reports.items():
            for imp in cr.improvements:
                if imp.get("pct_change", 0) > 1.0:
                    all_improvements.append((comp_name, imp))

        if all_improvements:
            lines.append("")
            lines.append("  IMPROVEMENTS")
            lines.append("  " + "-" * (w - 4))
            for comp_name, imp in all_improvements:
                lines.append(
                    f"    {comp_name}.{imp['metric_name']}: "
                    f"{imp['baseline_value']:.4f} -> {imp['current_value']:.4f} "
                    f"({imp['pct_change']:+.1f}%)"
                )

        # Edge case coverage.
        any_edge_cases = False
        for cr in report.component_reports.values():
            if cr.edge_case_summary:
                any_edge_cases = True
                break

        if any_edge_cases:
            lines.append("")
            lines.append("  EDGE CASE COVERAGE")
            lines.append("  " + "-" * (w - 4))
            for comp_name, cr in report.component_reports.items():
                if cr.edge_case_summary:
                    n_pass = sum(1 for v in cr.edge_case_summary.values() if v)
                    n_total = len(cr.edge_case_summary)
                    lines.append(f"    {comp_name}: {n_pass}/{n_total} passed")
                    for name, passed in cr.edge_case_summary.items():
                        status = "PASS" if passed else "FAIL"
                        lines.append(f"      {status}: {name}")

        # Parameter recommendations.
        any_recs = any(cr.parameter_recommendations for cr in report.component_reports.values())
        if any_recs:
            lines.append("")
            lines.append("  PARAMETER RECOMMENDATIONS")
            lines.append("  " + "-" * (w - 4))
            for comp_name, cr in report.component_reports.items():
                for rec in cr.parameter_recommendations:
                    lines.append(
                        f"    {comp_name}.{rec['parameter']}: "
                        f"{rec.get('current_value', '?')} -> {rec.get('recommended_value', '?')} "
                        f"(confidence={rec.get('confidence', '?')})"
                    )

        # Optimization convergence (if present).
        if report.optimization_results:
            lines.append("")
            lines.append("  OPTIMIZATION RESULTS")
            lines.append("  " + "-" * (w - 4))
            for comp_name, opt in report.optimization_results.items():
                method = opt.get("method", "?")
                best_score = opt.get("best_score", 0)
                n_eval = opt.get("n_evaluations", 0)
                elapsed = opt.get("elapsed_seconds", 0)
                lines.append(
                    f"    {comp_name} ({method}): best={best_score:.4f}, "
                    f"evals={n_eval}, time={ReportFormatter._format_duration(elapsed)}"
                )
                # ASCII convergence.
                convergence = opt.get("convergence", [])
                if convergence:
                    spark = ReportFormatter._ascii_sparkline(convergence, width=40)
                    lines.append(f"    convergence: {spark}")

        # Per-component scenario detail (compact).
        lines.append("")
        lines.append("  SCENARIO DETAILS")
        lines.append("  " + "-" * (w - 4))
        for comp_name, cr in report.component_reports.items():
            if cr.scenario_details:
                lines.append(f"    {comp_name}:")
                for detail in cr.scenario_details:
                    name = detail.get("scenario", "?")
                    passed = detail.get("passed", False)
                    latency = detail.get("latency_ms", 0.0)
                    status = "OK" if passed else "FAIL"
                    lines.append(f"      [{status:>4}] {name} ({latency:.1f}ms)")

        lines.append("")
        lines.append("=" * w)
        return "\n".join(lines)

    # -- HTML (simple) -------------------------------------------------------

    @staticmethod
    def to_html_table(report: "IterationReport") -> str:
        """Generate a simple HTML table for embedding in dashboards."""
        rows: list[str] = []
        rows.append("<table>")
        rows.append(
            "<tr><th>Component</th><th>Tests</th><th>Pass</th><th>Fail</th>"
            "<th>Accuracy</th><th>FPR</th><th>Latency</th><th>Health</th></tr>"
        )

        for comp_name, cr in report.component_reports.items():
            m = cr.current_metrics
            health_color = {
                "healthy": "green",
                "degraded": "orange",
                "critical": "red",
            }.get(cr.health, "gray")

            rows.append(
                f"<tr>"
                f"<td>{comp_name}</td>"
                f"<td>{m.get('n_tests', 0)}</td>"
                f"<td>{m.get('n_passed', 0)}</td>"
                f"<td>{m.get('n_failed', 0)}</td>"
                f"<td>{m.get('accuracy', 0):.1%}</td>"
                f"<td>{m.get('fpr', 0):.3f}</td>"
                f"<td>{m.get('latency_ms', 0):.1f}ms</td>"
                f"<td style='color:{health_color}'>{cr.health}</td>"
                f"</tr>"
            )

        rows.append("</table>")
        return "\n".join(rows)


# ---------------------------------------------------------------------------
# Main iteration report
# ---------------------------------------------------------------------------


class IterationReport:
    """Generates human-readable and machine-readable reports from test/optimization runs.

    Combines ComponentMetrics, OptimizationResults, regression diffs, and
    historical trends into a unified report with executive summary.
    """

    def __init__(
        self,
        test_results: dict[str, ComponentMetrics] | None = None,
        optimization_results: dict[str, OptimizationResult] | None = None,
        regression_diffs: dict[str, list[RegressionDiff]] | None = None,
        results_dir: Path | None = None,
    ):
        self.test_results = test_results or {}
        self.opt_results = optimization_results or {}
        self.regression_diffs = regression_diffs or {}
        self.results_dir = results_dir or DEFAULT_RESULTS_DIR
        self.tracker = RegressionTracker(self.results_dir / "baselines")
        self.history = ReportHistory(self.results_dir / "reports")
        self.timestamp = time.strftime("%Y-%m-%d %H:%M:%S")

        # Built lazily.
        self._component_reports: dict[str, ComponentReport] | None = None
        self._executive_summary: dict[str, Any] | None = None

    # -- Properties ----------------------------------------------------------

    @property
    def component_reports(self) -> dict[str, ComponentReport]:
        if self._component_reports is None:
            self._component_reports = self._build_component_reports()
        return self._component_reports

    @property
    def executive_summary(self) -> dict[str, Any]:
        if self._executive_summary is None:
            self._executive_summary = self._build_executive_summary()
        return self._executive_summary

    @property
    def optimization_results(self) -> dict[str, dict[str, Any]]:
        return {k: v.to_dict() for k, v in self.opt_results.items()}

    # -- Building ------------------------------------------------------------

    def _build_component_reports(self) -> dict[str, ComponentReport]:
        """Build per-component reports from test results and regression diffs."""
        reports: dict[str, ComponentReport] = {}

        for comp, metrics in self.test_results.items():
            cr = ComponentReport(component=comp)

            # Current metrics.
            cr.current_metrics = metrics.to_dict()

            # Baseline comparison.
            baseline = self.tracker.load_baseline(comp)
            if baseline is not None:
                cr.baseline_metrics = baseline.to_dict()

            # Regression diffs.
            diffs = self.regression_diffs.get(comp, [])
            for diff in diffs:
                d = asdict(diff)
                if diff.is_regression:
                    cr.regressions.append(d)
                elif diff.delta != 0:
                    cr.improvements.append(d)

            # Edge cases.
            cr.edge_case_summary = dict(metrics.edge_case_results)

            # Optimization result.
            if comp in self.opt_results:
                cr.optimization_result = self.opt_results[comp].to_dict()
                cr.parameter_recommendations = self._build_param_recommendations(
                    comp, self.opt_results[comp]
                )

            # Health assessment.
            cr.health = self._assess_health(metrics, diffs)

            # Scenario details.
            cr.scenario_details = list(metrics.details) if metrics.details else []

            # Latency distribution from scenario details.
            latencies = [d.get("latency_ms", 0.0) for d in metrics.details if "latency_ms" in d]
            if latencies:
                sorted_lat = sorted(latencies)
                cr.latency_p50 = round(sorted_lat[len(sorted_lat) // 2], 2)
                cr.latency_p90 = round(sorted_lat[int(len(sorted_lat) * 0.9)], 2)
                cr.latency_p99 = round(sorted_lat[int(len(sorted_lat) * 0.99)], 2)
                cr.latency_max = round(max(sorted_lat), 2)

            # Historical trends (from report history).
            acc_trend_data = self.history.trend(comp, "accuracy", limit=20)
            cr.accuracy_trend = [v for _, v in acc_trend_data]
            fpr_trend_data = self.history.trend(comp, "fpr", limit=20)
            cr.fpr_trend = [v for _, v in fpr_trend_data]

            # Notes.
            if metrics.n_failed > 0:
                cr.notes.append(f"{metrics.n_failed} test(s) failed out of {metrics.n_tests}.")
            if any(not v for v in cr.edge_case_summary.values()):
                n_fail = sum(1 for v in cr.edge_case_summary.values() if not v)
                cr.notes.append(f"{n_fail} edge case(s) failing.")
            if cr.regressions:
                cr.notes.append(f"{len(cr.regressions)} regression(s) detected.")
            if cr.accuracy_trend and len(cr.accuracy_trend) >= 3:
                recent_3 = cr.accuracy_trend[-3:]
                if all(a < b for a, b in zip(recent_3, recent_3[1:])):
                    cr.notes.append("Accuracy trending upward over last 3 runs.")
                elif all(a > b for a, b in zip(recent_3, recent_3[1:])):
                    cr.notes.append("WARNING: Accuracy trending downward over last 3 runs.")

            reports[comp] = cr

        return reports

    def _build_param_recommendations(
        self,
        component: str,
        opt_result: OptimizationResult,
    ) -> list[dict[str, Any]]:
        """Build parameter change recommendations from optimization results."""
        recs: list[dict[str, Any]] = []

        if not opt_result.best_params:
            return recs

        # Load the parameter space for this component.
        from tests.iteration.optimizer import SPACE_BUILDERS
        builder = SPACE_BUILDERS.get(component)
        if builder is None:
            return recs
        space = builder()
        defaults = space.default_params()

        for name, best_val in opt_result.best_params.items():
            default_val = defaults.get(name)
            if default_val is not None and best_val != default_val:
                # Only recommend if the change is significant.
                param_def = space.get_param(name)
                if param_def is None:
                    continue
                param_range = param_def.high - param_def.low
                if param_range > 0:
                    change_pct = abs(best_val - default_val) / param_range * 100
                else:
                    change_pct = 0.0

                if change_pct > 5.0:  # Only recommend if > 5% of range changed.
                    importance = opt_result.parameter_importance.get(name, 0.0)
                    if importance > 0.1:
                        confidence = "high"
                    elif importance > 0.05:
                        confidence = "medium"
                    else:
                        confidence = "low"

                    recs.append({
                        "parameter": name,
                        "current_value": default_val,
                        "recommended_value": best_val,
                        "change_pct": round(change_pct, 1),
                        "importance": importance,
                        "confidence": confidence,
                    })

        # Sort by importance.
        recs.sort(key=lambda r: -r.get("importance", 0.0))
        return recs

    def _assess_health(
        self,
        metrics: ComponentMetrics,
        diffs: list[RegressionDiff],
    ) -> str:
        """Assess component health based on metrics and regressions.

        Health levels:
        - critical: accuracy < 50%, or any regression > 20%.
        - degraded: accuracy < 80%, or any regression > 5%, or FPR > 0.15.
        - healthy: all metrics within acceptable bounds.
        """
        # Critical conditions.
        if metrics.accuracy < HEALTH_CRITICAL_ACCURACY:
            return "critical"

        severe_regressions = [
            d for d in diffs
            if d.is_regression and abs(d.pct_change) > HEALTH_CRITICAL_REGRESSION_PCT
        ]
        if severe_regressions:
            return "critical"

        # Degraded conditions.
        moderate_regressions = [
            d for d in diffs
            if d.is_regression and abs(d.pct_change) > HEALTH_DEGRADED_REGRESSION_PCT
        ]
        if moderate_regressions:
            return "degraded"

        if metrics.accuracy < HEALTH_DEGRADED_ACCURACY:
            return "degraded"

        if metrics.fpr > 0.15:
            return "degraded"

        # Healthy.
        return "healthy"

    def _build_executive_summary(self) -> dict[str, Any]:
        """Build the executive summary: top issues, improvements, and overall health."""
        top_issues: list[str] = []
        top_improvements: list[str] = []

        for comp_name, cr in self.component_reports.items():
            # Issues.
            if cr.health == "critical":
                top_issues.append(
                    f"{comp_name} is CRITICAL: accuracy={cr.current_metrics.get('accuracy', 0):.1%}"
                )
            elif cr.health == "degraded":
                top_issues.append(
                    f"{comp_name} is DEGRADED"
                )

            for reg in cr.regressions:
                top_issues.append(
                    f"{comp_name}.{reg['metric_name']} regressed by {abs(reg['pct_change']):.1f}%"
                )

            # Edge case failures.
            for name, passed in cr.edge_case_summary.items():
                if not passed:
                    top_issues.append(f"{comp_name}/{name} edge case failing")

            # Improvements.
            for imp in cr.improvements:
                if imp.get("pct_change", 0) > 5.0:
                    top_improvements.append(
                        f"{comp_name}.{imp['metric_name']} improved by {imp['pct_change']:.1f}%"
                    )

        # Overall health.
        healths = [cr.health for cr in self.component_reports.values()]
        if "critical" in healths:
            overall = "CRITICAL"
        elif "degraded" in healths:
            overall = "DEGRADED"
        elif healths:
            overall = "HEALTHY"
        else:
            overall = "NO DATA"

        return {
            "top_issues": top_issues[:3],
            "top_improvements": top_improvements[:3],
            "overall_health": overall,
            "n_components": len(self.component_reports),
            "n_critical": healths.count("critical"),
            "n_degraded": healths.count("degraded"),
            "n_healthy": healths.count("healthy"),
        }

    # -- Output methods ------------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        """Convert the full report to a dict."""
        return {
            "timestamp": self.timestamp,
            "executive_summary": self.executive_summary,
            "component_reports": {
                k: v.to_dict() for k, v in self.component_reports.items()
            },
            "optimization_results": self.optimization_results,
            "metadata": {
                "n_components": len(self.component_reports),
                "total_tests": sum(
                    m.n_tests for m in self.test_results.values()
                ),
                "total_passed": sum(
                    m.n_passed for m in self.test_results.values()
                ),
                "total_failed": sum(
                    m.n_failed for m in self.test_results.values()
                ),
                "overall_accuracy": self._overall_accuracy(),
            },
        }

    def _overall_accuracy(self) -> float:
        """Compute the overall accuracy across all components."""
        total_tests = sum(m.n_tests for m in self.test_results.values())
        total_passed = sum(m.n_passed for m in self.test_results.values())
        return total_passed / max(total_tests, 1)

    def to_markdown(self) -> str:
        """Generate Markdown report."""
        return ReportFormatter.to_markdown(self)

    def to_json(self) -> str:
        """Generate JSON report."""
        return ReportFormatter.to_json(self)

    def to_console(self) -> str:
        """Generate console text report."""
        return ReportFormatter.to_console(self)

    def to_html(self) -> str:
        """Generate a simple HTML table."""
        return ReportFormatter.to_html_table(self)

    def save(self) -> Path:
        """Save the report to disk and return the file path."""
        return self.history.save(self)

    def save_markdown(self, path: Path | None = None) -> Path:
        """Save the Markdown report to a file."""
        if path is None:
            ts = self.timestamp.replace(":", "-").replace(" ", "_")
            path = self.results_dir / "reports" / f"report_{ts}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.to_markdown())
        logger.info("Markdown report saved to %s", path)
        return path

    # -- Aggregate queries ---------------------------------------------------

    def worst_component(self) -> str | None:
        """Return the component name with the lowest accuracy."""
        if not self.component_reports:
            return None
        return min(
            self.component_reports,
            key=lambda c: self.component_reports[c].accuracy,
        )

    def best_component(self) -> str | None:
        """Return the component name with the highest accuracy."""
        if not self.component_reports:
            return None
        return max(
            self.component_reports,
            key=lambda c: self.component_reports[c].accuracy,
        )

    def critical_components(self) -> list[str]:
        """Return list of components with critical health."""
        return [
            name for name, cr in self.component_reports.items()
            if cr.health == "critical"
        ]

    def all_regressions(self) -> list[tuple[str, dict[str, Any]]]:
        """Collect all regressions across components."""
        result = []
        for comp_name, cr in self.component_reports.items():
            for reg in cr.regressions:
                result.append((comp_name, reg))
        return result

    def all_edge_case_failures(self) -> list[tuple[str, str]]:
        """Collect all edge case failures: (component, test_name)."""
        result = []
        for comp_name, cr in self.component_reports.items():
            for name, passed in cr.edge_case_summary.items():
                if not passed:
                    result.append((comp_name, name))
        return result

    def total_latency_budget(self) -> dict[str, float]:
        """Return total and per-component latency budget."""
        budget: dict[str, float] = {}
        total = 0.0
        for comp, metrics in self.test_results.items():
            budget[comp] = metrics.latency_ms
            total += metrics.latency_ms
        budget["_total"] = total
        return budget

    # -- Comparative analysis ------------------------------------------------

    def compare_to_previous(self) -> dict[str, dict[str, Any]] | None:
        """Compare this report to the most recent previous report."""
        recent = self.history.list_reports(limit=2)
        if len(recent) < 1:
            return None

        previous = self.history.load(recent[0])
        current = self.to_dict()
        return self.history.compare_reports(previous, current)

    def compare_before_after(
        self,
        before_results: dict[str, ComponentMetrics],
        after_results: dict[str, ComponentMetrics],
    ) -> dict[str, dict[str, Any]]:
        """Compare two sets of test results directly (before/after parameter changes).

        Returns a dict mapping component name to per-metric comparisons.
        """
        diffs: dict[str, dict[str, Any]] = {}

        all_comps = set(before_results.keys()) | set(after_results.keys())
        for comp in sorted(all_comps):
            before = before_results.get(comp)
            after = after_results.get(comp)
            if before is None or after is None:
                continue

            comp_diff: dict[str, Any] = {}
            for metric in ("accuracy", "fpr", "fnr", "latency_ms"):
                va = getattr(before, metric, 0.0)
                vb = getattr(after, metric, 0.0)
                comp_diff[metric] = {
                    "before": va,
                    "after": vb,
                    "delta": round(vb - va, 6),
                    "pct_change": round(
                        ((vb - va) / max(abs(va), 1e-10)) * 100, 2
                    ),
                    "improved": self._is_improvement(metric, va, vb),
                }
            diffs[comp] = comp_diff

        return diffs

    @staticmethod
    def _is_improvement(metric: str, before: float, after: float) -> bool:
        """Determine if a metric change is an improvement."""
        if metric in ("fpr", "fnr", "latency_ms"):
            return after < before  # lower is better
        return after > before  # higher is better

    def trend_analysis(
        self,
        component: str,
        metric: str = "accuracy",
        limit: int = 20,
    ) -> dict[str, Any]:
        """Analyze the trend of a metric over recent reports.

        Returns direction, slope, volatility, and change information.
        Uses linear regression for trend direction and coefficient of
        variation for stability assessment.
        """
        points = self.history.trend(component, metric, limit)
        if len(points) < 2:
            return {
                "direction": "insufficient_data",
                "n_points": len(points),
            }

        values = [v for _, v in points]
        timestamps = [t for t, _ in points]

        # Simple linear regression for trend direction.
        x = np.arange(len(values), dtype=np.float64)
        y = np.array(values, dtype=np.float64)

        if np.std(y) < 1e-10:
            slope = 0.0
        else:
            slope = float(np.polyfit(x, y, 1)[0])

        # Direction.
        if abs(slope) < 0.001:
            direction = "stable"
        elif slope > 0:
            direction = "improving"
        else:
            direction = "declining"

        # Volatility = coefficient of variation.
        mean_val = float(np.mean(y))
        if abs(mean_val) > 1e-10:
            volatility = float(np.std(y) / abs(mean_val))
        else:
            volatility = 0.0

        # Stability assessment.
        if volatility < 0.05:
            stability = "very_stable"
        elif volatility < 0.15:
            stability = "stable"
        elif volatility < 0.30:
            stability = "moderate"
        else:
            stability = "volatile"

        # Recent trend (last 5 points).
        recent_direction = "stable"
        if len(values) >= 5:
            recent = values[-5:]
            recent_slope = float(np.polyfit(np.arange(5), recent, 1)[0])
            if abs(recent_slope) < 0.001:
                recent_direction = "stable"
            elif recent_slope > 0:
                recent_direction = "improving"
            else:
                recent_direction = "declining"

        return {
            "direction": direction,
            "recent_direction": recent_direction,
            "slope": round(slope, 6),
            "volatility": round(volatility, 4),
            "stability": stability,
            "n_points": len(points),
            "latest_value": values[-1] if values else None,
            "first_value": values[0] if values else None,
            "mean_value": round(mean_val, 6),
            "total_change": round(values[-1] - values[0], 6) if len(values) >= 2 else 0.0,
            "timestamps": timestamps,
            "values": values,
            "sparkline": ReportFormatter._ascii_sparkline(values, width=20),
        }

    def full_trend_report(self, limit: int = 20) -> dict[str, dict[str, Any]]:
        """Generate trend analysis for all components and key metrics.

        Returns a nested dict: component -> metric -> trend_info.
        """
        result: dict[str, dict[str, Any]] = {}
        for comp in self.test_results:
            result[comp] = {}
            for metric in ("accuracy", "fpr", "fnr", "latency_ms"):
                result[comp][metric] = self.trend_analysis(comp, metric, limit)
        return result

    def anomaly_report(self) -> dict[str, list[dict[str, Any]]]:
        """Detect anomalies across all components."""
        result: dict[str, list[dict[str, Any]]] = {}
        for comp in self.test_results:
            for metric in ("accuracy", "fpr"):
                anomalies = self.history.detect_anomalies(comp, metric)
                if anomalies:
                    result[f"{comp}/{metric}"] = anomalies
        return result


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------


def _build_demo_metrics() -> dict[str, ComponentMetrics]:
    """Build synthetic demo metrics for the report generator CLI."""
    ts = time.strftime("%Y-%m-%dT%H:%M:%S")
    return {
        "composites": ComponentMetrics(
            component="composites",
            accuracy=0.85, fpr=0.05, fnr=0.10,
            latency_ms=12.3, n_tests=5, n_passed=4, n_failed=1,
            edge_case_results={"flat_input": True, "short_timeseries": False},
            timestamp=ts,
            details=[
                {"scenario": "composites_normal", "type": "normal", "passed": True, "latency_ms": 15.2, "tags": ["extraction"], "metrics": {"section_elevated": 1.0}},
                {"scenario": "composites_flat", "type": "edge_case", "passed": True, "latency_ms": 8.1, "tags": ["edge_case"], "metrics": {"all_zero": 1.0}},
                {"scenario": "composites_short", "type": "edge_case", "passed": False, "latency_ms": 3.5, "tags": ["edge_case"], "metrics": {"no_crash": 0.0}},
                {"scenario": "composites_noisy", "type": "adversarial", "passed": True, "latency_ms": 18.7, "tags": ["robustness"], "metrics": {"within_bounds": 1.0}},
                {"scenario": "composites_long_ts", "type": "stress", "passed": True, "latency_ms": 16.0, "tags": ["performance"], "metrics": {"completed": 1.0}},
            ],
        ),
        "weak_moments": ComponentMetrics(
            component="weak_moments",
            accuracy=0.90, fpr=0.03, fnr=0.07,
            latency_ms=8.1, n_tests=10, n_passed=9, n_failed=1,
            edge_case_results={"merge_test": True, "empty_timeseries": True},
            timestamp=ts,
            details=[
                {"scenario": "weak_moments_known_2", "type": "normal", "passed": True, "latency_ms": 10.0, "tags": ["detection"], "metrics": {"count_match": 1.0, "timing_accuracy": 0.95}},
                {"scenario": "weak_moments_none", "type": "normal", "passed": True, "latency_ms": 5.2, "tags": ["false_positive"], "metrics": {"count_match": 1.0}},
                {"scenario": "weak_moments_merge", "type": "edge_case", "passed": True, "latency_ms": 7.1, "tags": ["merging"], "metrics": {"merge_correct": 1.0}},
                {"scenario": "weak_moments_pattern_all_low", "type": "normal", "passed": True, "latency_ms": 8.5, "tags": ["pattern"], "metrics": {"pattern_accuracy": 1.0}},
                {"scenario": "weak_moments_pattern_reward_low", "type": "normal", "passed": True, "latency_ms": 9.0, "tags": ["pattern"], "metrics": {"pattern_accuracy": 1.0}},
                {"scenario": "weak_moments_pattern_cognitive", "type": "normal", "passed": True, "latency_ms": 8.3, "tags": ["pattern"], "metrics": {"pattern_accuracy": 1.0}},
                {"scenario": "weak_moments_pattern_attention", "type": "normal", "passed": True, "latency_ms": 7.8, "tags": ["pattern"], "metrics": {"pattern_accuracy": 1.0}},
                {"scenario": "weak_moments_pattern_engagement", "type": "normal", "passed": True, "latency_ms": 8.0, "tags": ["pattern"], "metrics": {"pattern_accuracy": 1.0}},
                {"scenario": "weak_moments_pattern_decision", "type": "normal", "passed": True, "latency_ms": 8.2, "tags": ["pattern"], "metrics": {"pattern_accuracy": 1.0}},
                {"scenario": "weak_moments_boundary", "type": "adversarial", "passed": False, "latency_ms": 9.1, "tags": ["boundary"], "metrics": {"count_match": 0.0}},
            ],
        ),
        "saliency": ComponentMetrics(
            component="saliency",
            accuracy=0.80, fpr=0.08, fnr=0.12,
            latency_ms=5.5, n_tests=5, n_passed=4, n_failed=1,
            edge_case_results={"uniform_heatmap": True, "zero_heatmap": True},
            timestamp=ts,
            details=[
                {"scenario": "saliency_hotspot", "type": "normal", "passed": True, "latency_ms": 6.0, "tags": ["hotspot"], "metrics": {"peak_location_accuracy": 0.95}},
                {"scenario": "saliency_uniform", "type": "edge_case", "passed": True, "latency_ms": 4.2, "tags": ["entropy"], "metrics": {"entropy_check": 1.0}},
                {"scenario": "saliency_multiple", "type": "normal", "passed": True, "latency_ms": 7.1, "tags": ["hotspot"], "metrics": {"hotspot_count_match": 1.0}},
                {"scenario": "saliency_cta_visible", "type": "normal", "passed": True, "latency_ms": 5.3, "tags": ["cta"], "metrics": {"cta_detection_match": 1.0}},
                {"scenario": "saliency_cta_invisible", "type": "normal", "passed": False, "latency_ms": 4.9, "tags": ["cta"], "metrics": {"cta_detection_match": 0.0}},
            ],
        ),
        "score_fusion": ComponentMetrics(
            component="score_fusion",
            accuracy=0.95, fpr=0.02, fnr=0.03,
            latency_ms=3.2, n_tests=5, n_passed=5, n_failed=0,
            timestamp=ts,
            details=[
                {"scenario": "score_fusion_ordered", "type": "normal", "passed": True, "latency_ms": 3.0, "tags": ["ordering"], "metrics": {"ordering_preserved": 1.0}},
                {"scenario": "score_fusion_confidence", "type": "normal", "passed": True, "latency_ms": 2.8, "tags": ["confidence"], "metrics": {"brain_weight_check": 1.0}},
                {"scenario": "score_fusion_sigmoid", "type": "normal", "passed": True, "latency_ms": 2.5, "tags": ["normalization"], "metrics": {"range_check": 1.0}},
                {"scenario": "score_fusion_flow", "type": "normal", "passed": True, "latency_ms": 4.1, "tags": ["flow"], "metrics": {"smoothness_check": 1.0}},
                {"scenario": "score_fusion_gmm", "type": "normal", "passed": True, "latency_ms": 3.6, "tags": ["classification"], "metrics": {"weak_count_match": 1.0}},
            ],
        ),
        "scroll": ComponentMetrics(
            component="scroll",
            accuracy=0.75, fpr=0.10, fnr=0.15,
            latency_ms=6.8, n_tests=3, n_passed=2, n_failed=1,
            edge_case_results={"fast_scroll": False},
            timestamp=ts,
            details=[
                {"scenario": "scroll_normal", "type": "normal", "passed": True, "latency_ms": 6.5, "tags": ["pause", "dwell"], "metrics": {"pause_detected": 1.0}},
                {"scenario": "scroll_fast", "type": "edge_case", "passed": False, "latency_ms": 5.2, "tags": ["fast_scroll"], "metrics": {"fast_scroll_match": 0.0}},
                {"scenario": "scroll_revisit", "type": "normal", "passed": True, "latency_ms": 8.7, "tags": ["revisit"], "metrics": {"revisit_detected": 1.0}},
            ],
        ),
        "behavior_profile": ComponentMetrics(
            component="behavior_profile",
            accuracy=0.88, fpr=0.04, fnr=0.08,
            latency_ms=15.0, n_tests=2, n_passed=2, n_failed=0,
            timestamp=ts,
            details=[
                {"scenario": "behavior_good_page", "type": "normal", "passed": True, "latency_ms": 18.0, "tags": ["scoring"], "metrics": {"human_score_check": 1.0}},
                {"scenario": "behavior_bad_page", "type": "normal", "passed": True, "latency_ms": 12.0, "tags": ["scoring"], "metrics": {"human_score_check": 1.0}},
            ],
        ),
    }


def _build_demo_regression_diffs() -> dict[str, list[RegressionDiff]]:
    """Build synthetic regression diffs for the demo report."""
    return {
        "scroll": [
            RegressionDiff(
                component="scroll",
                metric_name="accuracy",
                baseline_value=0.85,
                current_value=0.75,
                delta=-0.10,
                pct_change=-11.8,
                is_regression=True,
            ),
            RegressionDiff(
                component="scroll",
                metric_name="fpr",
                baseline_value=0.05,
                current_value=0.10,
                delta=0.05,
                pct_change=100.0,
                is_regression=True,
            ),
        ],
        "composites": [
            RegressionDiff(
                component="composites",
                metric_name="accuracy",
                baseline_value=0.80,
                current_value=0.85,
                delta=0.05,
                pct_change=6.25,
                is_regression=False,
            ),
        ],
    }


def main() -> None:
    """Generate a demo report from the command line.

    Attempts to run the full pipeline test suite first. If the pipeline
    is not available, falls back to synthetic demo data to demonstrate
    the report generation capabilities.
    """
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    print("=" * 72)
    print("Pipeline Iteration Report Generator")
    print("=" * 72)

    report: IterationReport | None = None
    test_results: dict[str, ComponentMetrics] | None = None

    try:
        from tests.iteration.runner import PipelineTestRunner

        # Run tests.
        print("\nRunning pipeline tests...")
        runner = PipelineTestRunner()
        test_results = runner.run_all()

        # Compare to baseline.
        regression_diffs = runner.compare_to_baseline(test_results)

        # Build report.
        report = IterationReport(
            test_results=test_results,
            regression_diffs=regression_diffs,
        )

    except Exception as exc:
        print(f"\nPipeline tests unavailable: {exc}")
        print("Falling back to demo data...\n")

    # Fallback to demo if pipeline is not available.
    if report is None:
        demo_metrics = _build_demo_metrics()
        demo_diffs = _build_demo_regression_diffs()
        report = IterationReport(
            test_results=demo_metrics,
            regression_diffs=demo_diffs,
        )
        test_results = demo_metrics

    # Print console report.
    print("\n" + report.to_console())

    # Save reports.
    reports_dir = DEFAULT_RESULTS_DIR / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)

    # Save Markdown.
    md_path = report.save_markdown()
    print(f"\nMarkdown report saved to: {md_path}")

    # Save JSON.
    json_path = report.save()
    print(f"JSON report saved to: {json_path}")

    # Trend analysis.
    print("\nTrend Analysis:")
    print("-" * 72)
    if test_results:
        for comp in test_results:
            trend = report.trend_analysis(comp)
            if trend["n_points"] >= 2:
                spark = trend.get("sparkline", "")
                print(
                    f"  {comp}/accuracy: {trend['direction']} "
                    f"(slope={trend['slope']:.6f}, stability={trend.get('stability', '?')}) "
                    f"{spark}"
                )
            else:
                print(f"  {comp}/accuracy: (insufficient history)")

    # Summary statistics.
    print("\nSummary:")
    print("-" * 72)
    print(f"  Overall accuracy: {report._overall_accuracy():.1%}")
    best = report.best_component()
    worst = report.worst_component()
    if best:
        print(f"  Best component: {best} ({report.component_reports[best].accuracy:.1%})")
    if worst:
        print(f"  Worst component: {worst} ({report.component_reports[worst].accuracy:.1%})")

    critical = report.critical_components()
    if critical:
        print(f"  Critical components: {', '.join(critical)}")
    else:
        print(f"  No critical components.")

    edge_failures = report.all_edge_case_failures()
    if edge_failures:
        print(f"  Edge case failures: {len(edge_failures)}")
        for comp, name in edge_failures:
            print(f"    {comp}/{name}")

    regressions = report.all_regressions()
    if regressions:
        print(f"  Regressions: {len(regressions)}")
        for comp, reg in regressions:
            print(f"    {comp}.{reg['metric_name']}: {reg['pct_change']:+.1f}%")

    latency = report.total_latency_budget()
    print(f"  Total latency budget: {latency.get('_total', 0):.1f}ms")

    print("\nDone.")


if __name__ == "__main__":
    main()
