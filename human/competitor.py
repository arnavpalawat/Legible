"""Competitor intelligence: fetch rival Whop stores and compare against the target.

Reuses fetch_store() from whop_client.py with bounded concurrency.
Emits Finding objects (side="human", claim="heuristic", source="competitor")
that merge into the suggestion layer alongside gaze/brain/agent findings.
"""

from __future__ import annotations

import asyncio
import logging
from statistics import median

from human.capture.whop_client import WhopStore, fetch_store
from suggest.schema import Anchor, Finding

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Fetch
# ---------------------------------------------------------------------------


async def fetch_competitors(competitor_ids: list[str]) -> list[WhopStore]:
    """Fetch WhopStore snapshots for each competitor. Skips failures."""
    sem = asyncio.Semaphore(5)

    async def _fetch(cid: str) -> WhopStore | None:
        async with sem:
            return await fetch_store(cid)

    results = await asyncio.gather(*[_fetch(c) for c in competitor_ids], return_exceptions=True)
    stores: list[WhopStore] = []
    for r in results:
        if isinstance(r, WhopStore):
            stores.append(r)
        elif isinstance(r, Exception):
            logger.warning("Competitor fetch failed: %s", r)
    return stores


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _lowest_price(store: WhopStore) -> float | None:
    """Extract the lowest numeric price across all plans. Returns None if unparseable."""
    prices: list[float] = []
    for prod in store.products:
        for plan in prod.plans:
            try:
                cleaned = plan.price.replace("$", "").replace(",", "").split("/")[0].strip()
                if cleaned and float(cleaned) > 0:
                    prices.append(float(cleaned))
            except (ValueError, AttributeError):
                continue
    return min(prices) if prices else None


def _has_trial(store: WhopStore) -> bool:
    """True if any plan offers a trial."""
    return any(
        (plan.trial_days or 0) > 0
        for prod in store.products
        for plan in prod.plans
    )


def _total_reviews(store: WhopStore) -> int:
    return sum(p.review_count for p in store.products)


def _total_members(store: WhopStore) -> int:
    return sum(p.member_count for p in store.products)


def _total_plans(store: WhopStore) -> int:
    return sum(len(p.plans) for p in store.products)


# ---------------------------------------------------------------------------
# Comparison rules
# ---------------------------------------------------------------------------


def competitor_findings(
    target: WhopStore,
    competitors: list[WhopStore],
    page_url: str,
) -> list[Finding]:
    """Compare *target* against *competitors* and return findings for gaps."""
    if not competitors:
        return []

    findings: list[Finding] = []
    route = target.route

    def _anchor() -> Anchor:
        return Anchor(page_url=page_url)

    # --- Price positioning ---
    target_price = _lowest_price(target)
    comp_prices = [p for c in competitors if (p := _lowest_price(c)) is not None]
    if target_price is not None and comp_prices:
        med = median(comp_prices)
        if med > 0 and target_price > med * 1.3:
            comp_detail = [{"name": c.name, "value": _lowest_price(c)} for c in competitors if _lowest_price(c) is not None]
            findings.append(Finding(
                finding_id=f"human:competitor.price_positioning:{route}",
                side="human",
                issue="price_unclear",
                title="Priced above competitors",
                detail=f"Lowest plan (${target_price:.0f}) is >{30}% above the competitor median (${med:.0f}).",
                severity="warning",
                claim="heuristic",
                source="competitor",
                anchor=_anchor(),
                evidence={"target_value": target_price, "competitor_median": med, "competitors": comp_detail},
                summary=f"Lowest price ${target_price:.0f} vs competitor median ${med:.0f}",
                fix="Consider adding a lower-priced entry plan or highlighting unique value to justify the premium.",
                confidence=0.7,
            ))

    # --- Trial gap ---
    target_trial = _has_trial(target)
    comp_trials = [_has_trial(c) for c in competitors]
    trials_offering = sum(comp_trials)
    if not target_trial and trials_offering > 0:
        findings.append(Finding(
            finding_id=f"human:competitor.trial_gap:{route}",
            side="human",
            issue="checkout_friction",
            title="No free trial offered",
            detail=f"{trials_offering} of {len(competitors)} competitors offer free trials; this store does not.",
            severity="warning",
            claim="heuristic",
            source="competitor",
            anchor=_anchor(),
            evidence={
                "target_value": False,
                "competitor_median": trials_offering / len(competitors),
                "competitors": [{"name": c.name, "value": _has_trial(c)} for c in competitors],
            },
            summary=f"{trials_offering} of {len(competitors)} competitors offer free trials; this store does not",
            fix="Add a 7-day free trial to match competitor expectations.",
            confidence=0.7,
        ))

    # --- Social proof gap ---
    target_reviews = _total_reviews(target)
    comp_reviews = [_total_reviews(c) for c in competitors]
    if comp_reviews:
        med_reviews = median(comp_reviews)
        if med_reviews > 0 and target_reviews < med_reviews * 0.5:
            findings.append(Finding(
                finding_id=f"human:competitor.social_proof_gap:{route}",
                side="human",
                issue="trust_missing",
                title="Fewer reviews than competitors",
                detail=f"This store has {target_reviews} reviews vs a competitor median of {med_reviews:.0f}.",
                severity="warning",
                claim="heuristic",
                source="competitor",
                anchor=_anchor(),
                evidence={
                    "target_value": target_reviews,
                    "competitor_median": med_reviews,
                    "competitors": [{"name": c.name, "value": _total_reviews(c)} for c in competitors],
                },
                summary=f"{target_reviews} reviews vs competitor median {med_reviews:.0f}",
                fix="Encourage existing members to leave reviews; display review count prominently.",
                confidence=0.7,
            ))

    # --- Member count gap ---
    target_members = _total_members(target)
    comp_members = [_total_members(c) for c in competitors]
    if comp_members:
        med_members = median(comp_members)
        if med_members > 0 and target_members < med_members * 0.5:
            findings.append(Finding(
                finding_id=f"human:competitor.member_count_gap:{route}",
                side="human",
                issue="trust_missing",
                title="Fewer members than competitors",
                detail=f"This store has {target_members} members vs a competitor median of {med_members:.0f}.",
                severity="info",
                claim="heuristic",
                source="competitor",
                anchor=_anchor(),
                evidence={
                    "target_value": target_members,
                    "competitor_median": med_members,
                    "competitors": [{"name": c.name, "value": _total_members(c)} for c in competitors],
                },
                summary=f"{target_members} members vs competitor median {med_members:.0f}",
                fix="Display member count or testimonials to build social proof.",
                confidence=0.7,
            ))

    # --- Choice overload ---
    target_plans = _total_plans(target)
    comp_plan_counts = [_total_plans(c) for c in competitors]
    if comp_plan_counts:
        med_plans = median(comp_plan_counts)
        if med_plans > 0 and target_plans >= med_plans * 2:
            findings.append(Finding(
                finding_id=f"human:competitor.choice_overload:{route}",
                side="human",
                issue="plans_hard_to_compare",
                title="Too many plans compared to competitors",
                detail=f"This store offers {target_plans} plans vs a competitor median of {med_plans:.0f}.",
                severity="warning",
                claim="heuristic",
                source="competitor",
                anchor=_anchor(),
                evidence={
                    "target_value": target_plans,
                    "competitor_median": med_plans,
                    "competitors": [{"name": c.name, "value": _total_plans(c)} for c in competitors],
                },
                summary=f"{target_plans} plans vs competitor median {med_plans:.0f}",
                fix="Consolidate plans or add a comparison table to reduce decision fatigue.",
                confidence=0.7,
            ))

    return findings
