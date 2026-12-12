"""Human side -> shared suggestion layer: the human pipeline's UX detections become Findings.

The human side's own data path. It runs the existing detection modules (human/analysis/detections) on the
pipeline's outputs and maps each UxDetection onto the shared contract (suggest/schema.py, docs/suggestions.md):
detection_id -> shared issue type, section -> anchor box, source -> claim kind.

Honesty rules (project-context §7):
- Foveacast and TRIBE detections are model predictions about people: claim "prediction". Never eye-tracking.
- D1 rules check the page's structure (counts, positions): claim "heuristic".
- When TRIBE ran on the synthetic fallback (no GPU), TRIBE-based detections are dropped, not reported.
"""

from __future__ import annotations

import logging
from typing import Any

from suggest.schema import Anchor, Finding

logger = logging.getLogger(__name__)

# detection_id -> shared issue type. Unlisted ids map to "other".
ISSUE_OF: dict[str, str] = {
    # the next step / which button is which
    "foveacast.delayed_cta_discovery": "cta_unclear",
    "foveacast.competing_focal_points": "cta_unclear",
    "foveacast.microcopy_blindness": "cta_unclear",
    "tribe.post_cta_hesitation": "cta_unclear",
    "tribe.decision_conflict": "cta_unclear",
    # plans hard to tell apart
    "d1_rule.pricing_confusion": "plans_hard_to_compare",
    "d1_rule.choice_overload": "plans_hard_to_compare",
    "d1_rule.product_variant_confusion": "plans_hard_to_compare",
    "d1_rule.cross_sell_overload": "plans_hard_to_compare",
    "tribe.cognitive_overload_spike": "plans_hard_to_compare",
    "tribe.anchoring_failure": "plans_hard_to_compare",
    # price
    "foveacast.price_cta_path_fragmentation": "price_unclear",
    "tribe.price_pain": "price_unclear",
    # needed info missed
    "cross_model.info_present_but_invisible": "key_info_hidden",
    "tribe_cross.info_invisible_brain_confirmed": "key_info_hidden",
    "foveacast.banner_blindness": "key_info_hidden",
    "foveacast.scroll_decay": "key_info_hidden",
    "foveacast.mobile_fold_misallocation": "key_info_hidden",
    "d1_rule.orphaned_product_context": "key_info_hidden",
    # trust
    "foveacast.trust_signal_invisibility": "trust_missing",
    "foveacast.social_proof_burial": "trust_missing",
    "d1_rule.missing_trust_near_cta": "trust_missing",
    "tribe.trust_deficit": "trust_missing",
    # checkout path
    "d1_rule.checkout_friction": "checkout_friction",
    "foveacast.navigation_trap": "checkout_friction",
    # attention
    "foveacast.fz_pattern_violation": "attention_hierarchy",
    "foveacast.hero_image_dominance": "attention_hierarchy",
    "tribe.attention_exhaustion": "attention_hierarchy",
    "tribe.visual_expectation_violation": "attention_hierarchy",
    "cross_model.dark_pattern_impact": "attention_hierarchy",
    "tribe_cross.dark_pattern_brain_impact": "attention_hierarchy",
    "tribe.fake_urgency": "attention_hierarchy",
}

_CLAIM_OF_SOURCE = {"foveacast": "prediction", "tribe": "prediction", "tribe_cross": "prediction",
                    "cross_model": "prediction", "d1_rule": "heuristic", "d1_semantic": "heuristic"}
_WHO_OF_SOURCE = {"foveacast": "Predicted gaze", "tribe": "Predicted brain response (TRIBE)",
                  "tribe_cross": "Predicted brain response + gaze", "cross_model": "Predicted gaze + page structure",
                  "d1_rule": "Page structure check", "d1_semantic": "Page content check"}


def _bbox(sections: list[Any], idx: int | None) -> tuple[float, float, float, float] | None:
    if idx is None:
        return None
    for s in sections:
        if getattr(s, "index", None) == idx:
            b = s.bbox
            return (b.x, b.y, b.width, b.height)
    return None


def _section_name(sections: list[Any], idx: int | None) -> str:
    return next((s.name for s in sections if getattr(s, "index", None) == idx), "") if idx is not None else ""


def detection_to_finding(det: Any, url: str, sections: list[Any]) -> Finding:
    """One UxDetection -> one Finding (side="human")."""
    src = det.source
    who = _WHO_OF_SOURCE.get(src, "Model")
    sec = f":{det.section_idx}" if det.section_idx is not None else ""
    return Finding(
        finding_id=f"human:{det.detection_id}{sec}",
        side="human",
        issue=ISSUE_OF.get(det.detection_id, "other"),
        title=det.title,
        detail=det.description,
        severity=det.severity,
        claim=_CLAIM_OF_SOURCE.get(src, "prediction"),  # type: ignore[arg-type]
        source=src,
        anchor=Anchor(page_url=url, bbox=_bbox(sections, det.section_idx),
                      section_name=_section_name(sections, det.section_idx)),
        evidence={"detection_id": det.detection_id, "category": det.category, "metric": det.metric,
                  "section_idx": det.section_idx},
        summary=f"{who}: {det.title}" + (f" ({det.metric})" if det.metric else ""),
        confidence=float(det.confidence),
    )


def detections_to_findings(detections: list[Any], url: str, sections: list[Any], *,
                           tribe_real: bool = False) -> list[Finding]:
    """Map detections, dropping TRIBE-based ones when TRIBE ran on synthetic data. Exact repeats (same id, section,
    title and metric) collapse; a second distinct detection with the same id and section gets a numbered id."""
    out: list[Finding] = []
    seen: dict[str, int] = {}
    exact: set[tuple] = set()
    for det in detections:
        if det.source in ("tribe", "tribe_cross") and not tribe_real:
            continue
        key = (det.detection_id, det.section_idx, det.title, det.metric)
        if key in exact:
            continue
        exact.add(key)
        f = detection_to_finding(det, url, sections)
        n = seen.get(f.finding_id, 0)
        seen[f.finding_id] = n + 1
        if n:
            f.finding_id = f"{f.finding_id}#{n + 1}"
        out.append(f)
    return out


def findings_from_pipeline(url: str, sections: list[Any], elements: list[Any], saliency_results: list[Any],
                           d1_analyses: list[Any] | None = None, *, tribe_timeseries: Any = None,
                           tribe_section_means: dict | None = None, tribe_section_assignments: Any = None,
                           tribe_report: Any = None, tribe_real: bool = False) -> list[Finding]:
    """Run every detection module on the pipeline outputs (same inputs as diagnose_page_v2) -> Findings."""
    from human.analysis.detections import cross_model, d1_rules, foveacast_rules, tribe_cross_model, tribe_rules

    dets: list[Any] = []

    def run(name: str, fn, *args, **kw) -> None:
        try:
            dets.extend(fn(*args, **kw))
        except Exception as e:  # one broken module must not sink the scan
            logger.warning("detections %s failed: %s", name, e)

    run("foveacast", foveacast_rules.detect_all, sections, elements, saliency_results)
    run("d1_rules", d1_rules.detect_all, sections, elements, saliency_results)
    if d1_analyses:
        run("cross_model", cross_model.detect_all, sections, elements, saliency_results, d1_analyses)
    if tribe_real and tribe_timeseries is not None and tribe_section_means is not None \
            and tribe_section_assignments is not None:
        run("tribe", tribe_rules.detect_all, sections=sections, elements=elements, timeseries=tribe_timeseries,
            section_means=tribe_section_means, section_assignments=tribe_section_assignments,
            report=tribe_report, real_tribe=True)
        if d1_analyses:
            run("tribe_cross", tribe_cross_model.detect_all, sections=sections, elements=elements,
                saliency=saliency_results, d1_analyses=d1_analyses, timeseries=tribe_timeseries,
                section_means=tribe_section_means, section_assignments=tribe_section_assignments,
                real_tribe=True)
    return detections_to_findings(dets, url, sections, tribe_real=tribe_real)
