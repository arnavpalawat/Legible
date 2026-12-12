"""Human side -> shared suggestion layer: the human pipeline's UX detections become Findings.

The human side's own data path. It runs the existing detection modules (human/analysis/detections) on the
pipeline's outputs and maps each UxDetection onto the shared contract (suggest/schema.py, docs/suggestions.md):
detection_id -> shared issue type, section -> anchor box, source -> claim kind.

Honesty rules (project-context §7):
- Foveacast and TRIBE detections are model predictions about people: claim "prediction". Never eye-tracking.
- D1 rules check the page's structure (counts, positions): claim "heuristic".
- When TRIBE ran on the synthetic fallback (no GPU), TRIBE-based detections are dropped, not reported.
- TRIBE composites are sets of cortical parcels (human/config.py COMPOSITE_PARCELS): "engagement" is visual cortex
  V1-V4/MT, "reward" is orbitofrontal/medial prefrontal, and so on. A TRIBE finding says which regions the model
  predicts are more or less active, never an emotion ("Emotional Flatline", "Price Pain" are reverse inference).
  The detection modules keep their own titles; this adapter rewrites title, detail and metric (tribe_wording).
- Low-signal detections that fire on nearly every section of every page are dropped (LOW_SIGNAL).
"""

from __future__ import annotations

import logging
import re
from typing import Any

from suggest.schema import Anchor, Finding

logger = logging.getLogger(__name__)

# Detections dropped before they become findings, with the reason. Checked against the four real scans of
# Dec 12 (codementor, cryptovault, designforge, glowup): typography_readability fired on 6-21 sections per page,
# every page, because it flags any section wider than 900px. That is section width, not text line length, and as a
# full-width box it can be containment-merged with almost anything.
LOW_SIGNAL: dict[str, str] = {
    "d1_rule.typography_readability": "flags every section wider than 900px; measures box width, not line length",
}

# TRIBE composite -> the cortical regions it is made of (human/config.py COMPOSITE_PARCELS). Short form for titles.
REGION_SHORT: dict[str, str] = {
    "attention": "fronto-parietal (FEF, IPS, TPJ)",
    "engagement": "visual cortex (V1-V4, MT)",
    "reward": "orbitofrontal/medial prefrontal (OFC, vmPFC)",
    "decision": "lateral prefrontal/cingulate (dlPFC, ACC)",
}
_KEY_ALIAS = {"att": "attention", "eng": "engagement", "rew": "reward", "dec": "decision"}
_KEY_LABEL = {"att_exhaust": "first section with low fronto-parietal", "gaze_decay": "first section with low gaze",
              "wasted": "key content after it"}

# TRIBE detection -> the activity pattern it checks, in region terms. {attention} etc. are filled from REGION_SHORT.
TRIBE_PATTERN: dict[str, str] = {
    "tribe.decision_conflict": "high {decision}, low {reward}",
    "tribe.trust_deficit": "high {decision}, below-average {reward}",
    "tribe.reward_anticipation_failure": "{engagement} active, {reward} near baseline",
    "tribe.cognitive_overload_spike": "a spike in {decision} while {engagement} falls",
    "tribe.attention_exhaustion": "{attention} high early on the page, low by the end",
    "tribe.emotional_flatline": "{engagement} near baseline across the whole page",
    "tribe.price_pain": "at the price: {decision} above baseline, {reward} below",
    "tribe.anchoring_failure": "at the crossed-out price: {reward} near baseline",
    "tribe.fake_urgency": "at urgency wording: {decision} above baseline, {reward} below",
    "tribe.auto_scroll": "{engagement} active, {attention} low",
    "tribe.reward_decay": "{reward} peaks early, then drops in later sections",
    "tribe.visual_expectation_violation": "a mid-page spike in {engagement}",
    "tribe.post_cta_hesitation": "at the buy button: high {decision}, below-average {reward}",
    "tribe.dmn_intrusion": "{attention} and {engagement} low, {reward} near baseline, {decision} below average",
    "tribe.audio_visual_conflict": "{engagement} oscillating quickly",
    "tribe.section_transition_disorientation": "{attention} spikes at section boundaries",
    "tribe_cross.looks_good_doesnt_convert": "strong predicted gaze with {reward} active and high {decision}",
    "tribe_cross.info_invisible_brain_confirmed":
        "key info gets little predicted gaze; {decision} above baseline, {reward} below",
    "tribe_cross.dark_pattern_brain_impact": "at a flagged page pattern: {decision} and {reward} relative to baseline",
    "tribe_cross.optimal_page_length": "predicted gaze and {attention} both drop before key content",
}


def _region_key(key: str) -> str:
    """'first_third_att' -> 'first third fronto-parietal (FEF, IPS, TPJ)'; non-composite keys pass through."""
    if key in _KEY_LABEL:
        return _KEY_LABEL[key]
    parts = key.split("_")
    if not any(_KEY_ALIAS.get(p, p) in REGION_SHORT for p in parts):
        return key
    return " ".join(REGION_SHORT.get(_KEY_ALIAS.get(p, p), p) for p in parts)


def tribe_metric(metric: str) -> str:
    """Composite names in a TRIBE metric string -> the regions they are made of. Interpretive labels are cut."""
    metric = re.sub(r",?\s*impact=\w+", "", metric or "")
    return re.sub(r"([A-Za-z_]+)=", lambda m: _region_key(m.group(1)) + "=", metric)


def tribe_wording(detection_id: str, metric: str, section_name: str = "") -> tuple[str, str, str]:
    """(title, detail, metric) for a TRIBE-derived detection, in terms of predicted regional activity."""
    pattern = TRIBE_PATTERN.get(detection_id, "a pattern of activity in the regions named in the metric")
    pattern = pattern.format(**REGION_SHORT)
    title = f"Predicted activity: {pattern}"
    where = f" in section '{section_name}'" if section_name else ""
    detail = (f"Model prediction for an average viewer{where}: {pattern}. TRIBE predicts activity of these "
              "cortical regions; it does not measure emotion, intention or decision.")
    return title, detail, tribe_metric(metric)


def is_tribe_source(source: str | None) -> bool:
    return source in ("tribe", "tribe_cross")


def is_reportable(finding: dict, *, tribe_real: bool) -> bool:
    """For a Finding dict read from a file (human_findings.json, suggestions.json): False for LOW_SIGNAL detections,
    and for TRIBE-derived ones unless TRIBE ran on real data."""
    did = (finding.get("evidence") or {}).get("detection_id") or ""
    if did in LOW_SIGNAL:
        return False
    return tribe_real or not (is_tribe_source(finding.get("source")) or did.startswith("tribe"))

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
    # --- newly mapped (Dec 12 integration pass) ---
    # Clear signal-to-issue relationship:
    "tribe.auto_scroll": "key_info_hidden",                     # content scrolled past = effectively hidden
    "tribe.reward_decay": "trust_missing",                      # reward fading = value proposition weakening
    "tribe.reward_anticipation_failure": "trust_missing",       # engagement without reward = value not felt
    "tribe_cross.looks_good_doesnt_convert": "cta_unclear",     # strong gaze but no conversion
    "tribe_cross.optimal_page_length": "key_info_hidden",       # content after attention drop = hidden
    "cross_model.optimal_page_length": "key_info_hidden",       # same pattern, non-TRIBE variant
    "d1_rule.accessibility_violations": "checkout_friction",    # accessibility issues block interaction
    "d1_rule.layout_shift_risk": "attention_hierarchy",         # layout shifts disrupt visual flow
    # scroll-derived detections
    "scroll.fast_skip": "key_info_hidden",                      # section scrolled past too quickly
    "scroll.back_scroll": "plans_hard_to_compare",              # section revisited multiple times
    "scroll.prolonged_pause": "trust_missing",                  # long pause suggesting hesitation
    # weak-moment-derived detections (TRIBE, only when tribe_real=True)
    "tribe.weak_all_low": "attention_hierarchy",                # dead zone — nothing registers
    "tribe.weak_cognitive_overload": "plans_hard_to_compare",   # decision network overwhelmed
    "tribe.weak_deliberation_no_value": "trust_missing",        # deliberating without reward
    "tribe.weak_disengaged": "key_info_hidden",                 # checked out — content missed
    "tribe.weak_focus_drift": "attention_hierarchy",            # focus drifted away
    "tribe.weak_shallow_processing": "attention_hierarchy",     # visual content not processed
    # Deliberately left as "other" (genuinely ambiguous — these patterns don't map cleanly to one issue):
    #   tribe.emotional_flatline       — full baseline across all composites; not clearly one issue
    #   tribe.dmn_intrusion            — complete disengagement; more diagnostic than actionable
    #   tribe.audio_visual_conflict    — rapid engagement oscillation; cause is unclear without context
    #   tribe.section_transition_disorientation — attention spikes at boundaries; layout vs. content issue
}

_CLAIM_OF_SOURCE = {"foveacast": "prediction", "tribe": "prediction", "tribe_cross": "prediction",
                    "cross_model": "prediction", "d1_rule": "heuristic", "d1_semantic": "heuristic",
                    "scroll": "prediction"}
_WHO_OF_SOURCE = {"foveacast": "Predicted gaze", "tribe": "Predicted brain response (TRIBE)",
                  "tribe_cross": "Predicted brain response + gaze", "cross_model": "Predicted gaze + page structure",
                  "d1_rule": "Page structure check", "d1_semantic": "Page content check",
                  "scroll": "Predicted scroll behavior"}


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


def detection_to_finding(det: Any, url: str, sections: list[Any], *,
                         fix_hints: dict[int, list[str]] | None = None) -> Finding:
    """One UxDetection -> one Finding (side="human")."""
    src = det.source
    who = _WHO_OF_SOURCE.get(src, "Model")
    sec = f":{det.section_idx}" if det.section_idx is not None else ""
    title, detail, metric = det.title, det.description, det.metric
    if is_tribe_source(src):
        title, detail, metric = tribe_wording(det.detection_id, det.metric,
                                              _section_name(sections, det.section_idx))
    summary = (f"{title} ({metric})" if is_tribe_source(src) and metric
               else title if is_tribe_source(src)
               else f"{who}: {title}" + (f" ({metric})" if metric else ""))
    fix = ""
    if fix_hints and det.section_idx is not None:
        hints = fix_hints.get(det.section_idx, [])
        if hints:
            fix = hints[0]
    return Finding(
        finding_id=f"human:{det.detection_id}{sec}",
        side="human",
        issue=ISSUE_OF.get(det.detection_id, "other"),
        title=title,
        detail=detail,
        severity=det.severity,
        claim=_CLAIM_OF_SOURCE.get(src, "prediction"),  # type: ignore[arg-type]
        source=src,
        anchor=Anchor(page_url=url, bbox=_bbox(sections, det.section_idx),
                      section_name=_section_name(sections, det.section_idx)),
        evidence={"detection_id": det.detection_id, "category": det.category, "metric": metric,
                  "section_idx": det.section_idx},
        summary=summary,
        fix=fix,
        confidence=float(det.confidence),
    )


def detections_to_findings(detections: list[Any], url: str, sections: list[Any], *,
                           tribe_real: bool = False,
                           fix_hints: dict[int, list[str]] | None = None) -> list[Finding]:
    """Map detections, dropping TRIBE-based ones when TRIBE ran on synthetic data and LOW_SIGNAL ones always. Exact
    repeats (same id, section, title and metric) collapse; a second distinct detection with the same id and section
    gets a numbered id."""
    out: list[Finding] = []
    seen: dict[str, int] = {}
    exact: set[tuple] = set()
    for det in detections:
        if is_tribe_source(det.source) and not tribe_real:
            continue
        if det.detection_id in LOW_SIGNAL:
            continue
        key = (det.detection_id, det.section_idx, det.title, det.metric)
        if key in exact:
            continue
        exact.add(key)
        f = detection_to_finding(det, url, sections, fix_hints=fix_hints)
        n = seen.get(f.finding_id, 0)
        seen[f.finding_id] = n + 1
        if n:
            f.finding_id = f"{f.finding_id}#{n + 1}"
        out.append(f)
    return out


def findings_from_pipeline(url: str, sections: list[Any], elements: list[Any], saliency_results: list[Any],
                           d1_analyses: list[Any] | None = None, *, tribe_timeseries: Any = None,
                           tribe_section_means: dict | None = None, tribe_section_assignments: Any = None,
                           tribe_report: Any = None, tribe_real: bool = False,
                           scroll_behaviors: list[Any] | None = None,
                           weak_moments: list[Any] | None = None,
                           fix_hints: dict[int, list[str]] | None = None) -> list[Finding]:
    """Run every detection module on the pipeline outputs (same inputs as diagnose_page_v2) -> Findings.

    scroll_behaviors: optional list of ScrollBehavior from Layer 4.
    weak_moments: optional list of WeakMoment from Layer 3.
    fix_hints: optional dict of section_idx -> list[str] from the behavior profile compilation.
    When provided, each finding's `fix` field is set to the first hint for its section.
    """
    from human.analysis.detections import cross_model, d1_rules, foveacast_rules, tribe_cross_model, tribe_rules
    from human.analysis.detections import scroll_rules, weak_moment_rules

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
    if scroll_behaviors:
        run("scroll", scroll_rules.detect_all, scroll_behaviors,
            section_means=tribe_section_means if tribe_real else None)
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
        # Weak moments: deduplicate against existing TRIBE detections for the same section
        if weak_moments:
            tribe_sections = {d.section_idx for d in dets if d.source in ("tribe", "tribe_cross") and d.section_idx is not None}
            run("weak_moments", weak_moment_rules.detect_all, weak_moments,
                existing_tribe_sections=tribe_sections)
    return detections_to_findings(dets, url, sections, tribe_real=tribe_real, fix_hints=fix_hints)
