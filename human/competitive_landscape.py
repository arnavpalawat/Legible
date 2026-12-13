"""Competitive landscape analysis — compare scan results across stores.

Loads scan_result.json files from competitor output directories and
compares page-level scores against a target store.  Called from the
agent tier after String Web Access discovers competitors and
generate_report() has been run on each.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from statistics import median

logger = logging.getLogger(__name__)


@dataclass
class CompetitorScan:
    """A loaded competitor scan result."""

    url: str
    name: str
    scan_result: dict
    output_dir: Path


# ---------------------------------------------------------------------------
# Score extraction (shared by both features)
# ---------------------------------------------------------------------------


def extract_scores(scan_result: dict) -> dict:
    """Pull page-level scores from a scan_result dict.

    Returns a flat dict with the keys used for comparison.  Missing keys
    default to ``None`` so callers can filter.
    """
    scores = scan_result.get("scores", {})
    gaze_sections = scan_result.get("gaze", {}).get("sections", [])

    # CTA visibility: fraction of sections where the 3s-window cta_mean > 0
    cta_visible = 0
    total_sections = len(gaze_sections)
    for gs in gaze_sections:
        w3 = gs.get("windows", {}).get("3s", {})
        if w3.get("cta_mean", 0) > 0:
            cta_visible += 1
    cta_visibility_rate = cta_visible / total_sections if total_sections else None

    # Avg section appeal from gaze layer
    section_appeals = [gs.get("appeal_score") for gs in gaze_sections]
    section_appeals = [a for a in section_appeals if a is not None]
    avg_section_appeal = (
        sum(section_appeals) / len(section_appeals) if section_appeals else None
    )

    n_sections = scores.get("n_sections", 0)
    n_weak = scores.get("n_weak_sections", 0)
    weak_ratio = n_weak / n_sections if n_sections else None

    return {
        "human_score": scores.get("human_score"),
        "appeal_score": scores.get("appeal_score"),
        "flow_score": scores.get("flow_score"),
        "n_sections": n_sections,
        "n_weak_sections": n_weak,
        "weak_section_ratio": weak_ratio,
        "cta_visibility_rate": cta_visibility_rate,
        "avg_section_appeal": avg_section_appeal,
    }


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------


def load_competitor_scans(competitor_dirs: list[Path]) -> list[CompetitorScan]:
    """Load ``scan_result.json`` from each directory.

    Skips directories where the file is missing or unparseable.
    """
    scans: list[CompetitorScan] = []
    for d in competitor_dirs:
        path = d / "scan_result.json"
        if not path.exists():
            logger.warning("No scan_result.json in %s — skipping", d)
            continue
        try:
            data = json.loads(path.read_text())
        except (json.JSONDecodeError, OSError) as exc:
            logger.warning("Failed to load %s: %s", path, exc)
            continue

        url = data.get("meta", {}).get("url", str(d))
        name = data.get("store", {}).get("name", d.name) if data.get("store") else d.name
        scans.append(CompetitorScan(url=url, name=name, scan_result=data, output_dir=d))
    return scans


# ---------------------------------------------------------------------------
# Comparison
# ---------------------------------------------------------------------------


def compare_scores(
    target: dict,
    competitors: list[CompetitorScan],
) -> list[dict]:
    """Compare target scores against competitor medians.

    *target* is a full scan_result dict (not pre-extracted scores).
    Returns a list of finding dicts for metrics where the target is
    notably worse (>20% below the competitor median).
    """
    if not competitors:
        return []

    target_scores = extract_scores(target)
    comp_scores_list = [extract_scores(c.scan_result) for c in competitors]

    findings: list[dict] = []
    metric_keys = [
        "human_score",
        "appeal_score",
        "flow_score",
        "cta_visibility_rate",
        "avg_section_appeal",
    ]

    for key in metric_keys:
        t_val = target_scores.get(key)
        if t_val is None:
            continue
        comp_vals = [cs[key] for cs in comp_scores_list if cs.get(key) is not None]
        if not comp_vals:
            continue
        med = median(comp_vals)
        if med <= 0:
            continue
        if t_val < med * 0.8:
            findings.append({
                "metric": key,
                "target_value": round(t_val, 4),
                "competitor_median": round(med, 4),
                "gap_pct": round((med - t_val) / med * 100, 1),
                "severity": "warning" if t_val < med * 0.6 else "info",
            })

    # Weak section ratio — higher is worse, so invert the comparison
    t_weak = target_scores.get("weak_section_ratio")
    comp_weak = [cs["weak_section_ratio"] for cs in comp_scores_list if cs.get("weak_section_ratio") is not None]
    if t_weak is not None and comp_weak:
        med_weak = median(comp_weak)
        if t_weak > med_weak * 1.2 and t_weak > 0:
            findings.append({
                "metric": "weak_section_ratio",
                "target_value": round(t_weak, 4),
                "competitor_median": round(med_weak, 4),
                "gap_pct": round((t_weak - med_weak) / max(med_weak, 0.01) * 100, 1),
                "severity": "warning",
            })

    return findings


# ---------------------------------------------------------------------------
# Report builder
# ---------------------------------------------------------------------------


def _rank_and_percentile(
    target_val: float | None,
    comp_vals: list[float],
) -> tuple[int, float]:
    """Return (1-based rank, percentile) of target among all values.

    Rank 1 = best.  Percentile is the fraction of values at or below target.
    """
    if target_val is None or not comp_vals:
        return 0, 0.0
    all_vals = sorted(comp_vals + [target_val], reverse=True)
    rank = all_vals.index(target_val) + 1
    n_at_or_below = sum(1 for v in all_vals if v <= target_val)
    percentile = round(n_at_or_below / len(all_vals) * 100, 1)
    return rank, percentile


def build_landscape_report(
    target: dict,
    competitors: list[CompetitorScan],
) -> dict:
    """Produce the full competitive landscape report dict.

    *target* is a full scan_result dict.
    """
    target_scores = extract_scores(target)
    target_url = target.get("meta", {}).get("url", "")

    comp_entries = []
    for c in competitors:
        comp_entries.append({
            "url": c.url,
            "name": c.name,
            "scores": extract_scores(c.scan_result),
        })

    # Build comparison block for the three main scores
    comparison: dict = {}
    for key in ("human_score", "appeal_score", "flow_score"):
        t_val = target_scores.get(key)
        comp_vals = [e["scores"][key] for e in comp_entries if e["scores"].get(key) is not None]
        rank, percentile = _rank_and_percentile(t_val, comp_vals)
        comparison[key] = {
            "target": t_val,
            "median": round(median(comp_vals), 4) if comp_vals else None,
            "rank": rank,
            "percentile": percentile,
        }

    findings = compare_scores(target, competitors)

    return {
        "target": {"url": target_url, "scores": target_scores},
        "competitors": comp_entries,
        "comparison": comparison,
        "findings": findings,
    }
