"""Store-wide audit — aggregate scan results across all pages of a store.

Loads per-page scan_result.json files from subdirectories of an audit
output folder.  Produces a store-level score summary, per-page breakdown,
and cross-page findings (consistency issues, systemic weaknesses).

Called from the agent tier after String Web Access discovers all pages
via sitemap and generate_report() has been run on each.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from statistics import mean
from urllib.parse import urlparse

from human.competitive_landscape import extract_scores

logger = logging.getLogger(__name__)


@dataclass
class PageScan:
    """A loaded page scan result."""

    url: str
    slug: str
    scan_result: dict
    output_dir: Path


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------


def load_page_scans(audit_dir: Path) -> list[PageScan]:
    """Discover ``scan_result.json`` in immediate subdirectories.

    Each subdirectory represents one page of the store.
    """
    pages: list[PageScan] = []
    if not audit_dir.is_dir():
        logger.warning("Audit directory does not exist: %s", audit_dir)
        return pages

    for child in sorted(audit_dir.iterdir()):
        if not child.is_dir():
            continue
        path = child / "scan_result.json"
        if not path.exists():
            continue
        try:
            data = json.loads(path.read_text())
        except (json.JSONDecodeError, OSError) as exc:
            logger.warning("Failed to load %s: %s", path, exc)
            continue

        url = data.get("meta", {}).get("url", str(child))
        parsed = urlparse(url)
        slug = parsed.path or "/"
        pages.append(PageScan(url=url, slug=slug, scan_result=data, output_dir=child))

    return pages


# ---------------------------------------------------------------------------
# Aggregation
# ---------------------------------------------------------------------------


def aggregate_scores(pages: list[PageScan]) -> dict:
    """Compute store-wide mean scores and identify weakest/strongest pages."""
    if not pages:
        return {}

    per_page: list[dict] = []
    for p in pages:
        scores = extract_scores(p.scan_result)
        per_page.append({"url": p.url, "slug": p.slug, **scores})

    # Mean of each numeric score
    score_keys = ["human_score", "appeal_score", "flow_score"]
    means: dict = {}
    for key in score_keys:
        vals = [pp[key] for pp in per_page if pp.get(key) is not None]
        means[f"store_{key}"] = round(mean(vals), 2) if vals else None

    # Weakest / strongest by human_score
    scored = [pp for pp in per_page if pp.get("human_score") is not None]
    weakest = min(scored, key=lambda pp: pp["human_score"]) if scored else None
    strongest = max(scored, key=lambda pp: pp["human_score"]) if scored else None

    return {
        **means,
        "weakest_page": {"url": weakest["url"], "slug": weakest["slug"], "human_score": weakest["human_score"]} if weakest else None,
        "strongest_page": {"url": strongest["url"], "slug": strongest["slug"], "human_score": strongest["human_score"]} if strongest else None,
    }


# ---------------------------------------------------------------------------
# Cross-page findings
# ---------------------------------------------------------------------------


def cross_page_findings(pages: list[PageScan]) -> list[dict]:
    """Detect patterns that span multiple pages.

    Returns a list of finding dicts.
    """
    if len(pages) < 2:
        return []

    findings: list[dict] = []
    all_scores = [extract_scores(p.scan_result) for p in pages]

    # 1. Appeal variance — max/min appeal ratio > 2x
    appeals = [s["appeal_score"] for s in all_scores if s.get("appeal_score") is not None and s["appeal_score"] > 0]
    if len(appeals) >= 2:
        ratio = max(appeals) / min(appeals)
        if ratio > 2.0:
            findings.append({
                "pattern": "appeal_variance",
                "detail": f"Appeal scores range from {min(appeals):.1f} to {max(appeals):.1f} (ratio {ratio:.1f}x) — inconsistent visual hierarchy across pages.",
                "severity": "warning",
                "pages_affected": len(appeals),
            })

    # 2. Systemic CTA weakness — >50% pages with CTA visibility < 30%
    cta_rates = [s["cta_visibility_rate"] for s in all_scores if s.get("cta_visibility_rate") is not None]
    if cta_rates:
        weak_cta_count = sum(1 for r in cta_rates if r < 0.3)
        if weak_cta_count > len(cta_rates) * 0.5:
            findings.append({
                "pattern": "systemic_cta_weakness",
                "detail": f"{weak_cta_count} of {len(cta_rates)} pages have CTA visibility below 30% — store-wide CTA design issue.",
                "severity": "warning",
                "pages_affected": weak_cta_count,
            })

    # 3. Consistent section-type weakness — same section type weak on >50% of pages
    type_weakness: dict[str, int] = {}
    type_total: dict[str, int] = {}
    for p in pages:
        per_section = p.scan_result.get("scores", {}).get("per_section", [])
        capture_sections = p.scan_result.get("capture", {}).get("sections", [])
        section_tags = {s.get("idx"): s.get("tag", "section") for s in capture_sections}
        for sp in per_section:
            idx = sp.get("section_idx")
            tag = section_tags.get(idx, "section")
            type_total[tag] = type_total.get(tag, 0) + 1
            if sp.get("is_weak"):
                type_weakness[tag] = type_weakness.get(tag, 0) + 1

    for tag, weak_count in type_weakness.items():
        total = type_total.get(tag, 0)
        if total >= 2 and weak_count > total * 0.5:
            findings.append({
                "pattern": "consistent_section_type_weakness",
                "detail": f"Section type '{tag}' is weak in {weak_count} of {total} occurrences across pages.",
                "severity": "warning",
                "section_type": tag,
                "pages_affected": weak_count,
            })

    return findings


# ---------------------------------------------------------------------------
# Report builder
# ---------------------------------------------------------------------------


def build_audit_report(
    pages: list[PageScan],
    store_url: str,
    store_name: str | None = None,
) -> dict:
    """Produce the full store-wide audit report dict."""
    scores = aggregate_scores(pages)
    findings = cross_page_findings(pages)

    per_page = []
    for p in pages:
        s = extract_scores(p.scan_result)
        per_page.append({
            "url": p.url,
            "slug": p.slug,
            "human_score": s.get("human_score"),
            "appeal_score": s.get("appeal_score"),
            "flow_score": s.get("flow_score"),
            "n_sections": s.get("n_sections"),
            "n_weak_sections": s.get("n_weak_sections"),
        })

    return {
        "store_url": store_url,
        "store_name": store_name,
        "page_count": len(pages),
        "scores": scores,
        "per_page": per_page,
        "findings": findings,
    }
