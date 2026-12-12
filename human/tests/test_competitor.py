"""Tests for competitor intelligence module."""

from __future__ import annotations

import os
from unittest.mock import AsyncMock, patch

import pytest

from human.capture.whop_client import WhopPlan, WhopProduct, WhopStore
from human.competitor import (
    competitor_findings,
    fetch_competitors,
)

PAGE = "https://target-store.whop.site/"


def _plan(price: str = "$50/mo", trial_days: int | None = None) -> WhopPlan:
    return WhopPlan(
        plan_id="plan_1",
        product_id="prod_1",
        title="Monthly",
        price=price,
        billing_type="recurring",
        billing_period_days=30,
        trial_days=trial_days,
        purchase_url="https://whop.com/checkout/plan_1",
    )


def _product(
    member_count: int = 100,
    review_count: int = 50,
    plans: list[WhopPlan] | None = None,
) -> WhopProduct:
    return WhopProduct(
        product_id="prod_1",
        title="Main Product",
        description=None,
        member_count=member_count,
        avg_rating=4.5,
        review_count=review_count,
        plans=plans or [_plan()],
    )


def _store(
    name: str = "Target",
    route: str = "target-store",
    member_count: int = 100,
    review_count: int = 50,
    price: str = "$50/mo",
    trial_days: int | None = None,
    num_plans: int = 1,
) -> WhopStore:
    plans = [_plan(price=price, trial_days=trial_days)] * num_plans
    return WhopStore(
        company_id="comp_1",
        name=name,
        route=route,
        description=None,
        target_audience=None,
        products=[_product(member_count=member_count, review_count=review_count, plans=plans)],
    )


class TestNoCompetitors:
    def test_empty_list_returns_empty(self):
        target = _store()
        assert competitor_findings(target, [], PAGE) == []


class TestPricePositioning:
    def test_expensive_target_triggers_finding(self):
        target = _store(price="$100/mo")
        comps = [_store(name="Cheap1", price="$30/mo"), _store(name="Cheap2", price="$40/mo")]
        findings = competitor_findings(target, comps, PAGE)
        price_findings = [f for f in findings if "price_positioning" in f.finding_id]
        assert len(price_findings) == 1
        f = price_findings[0]
        assert f.issue == "price_unclear"
        assert f.side == "human"
        assert f.claim == "heuristic"
        assert f.source == "competitor"

    def test_similar_price_no_finding(self):
        target = _store(price="$40/mo")
        comps = [_store(name="Comp", price="$35/mo")]
        findings = competitor_findings(target, comps, PAGE)
        price_findings = [f for f in findings if "price_positioning" in f.finding_id]
        assert len(price_findings) == 0


class TestTrialGap:
    def test_competitors_with_trial_target_without(self):
        target = _store(trial_days=None)
        comps = [
            _store(name="Comp1", trial_days=7),
            _store(name="Comp2", trial_days=14),
        ]
        findings = competitor_findings(target, comps, PAGE)
        trial_findings = [f for f in findings if "trial_gap" in f.finding_id]
        assert len(trial_findings) == 1
        assert trial_findings[0].issue == "checkout_friction"
        assert "2 of 2" in trial_findings[0].summary

    def test_no_competitor_trials_no_finding(self):
        target = _store(trial_days=None)
        comps = [_store(name="Comp", trial_days=None)]
        findings = competitor_findings(target, comps, PAGE)
        trial_findings = [f for f in findings if "trial_gap" in f.finding_id]
        assert len(trial_findings) == 0


class TestSocialProofGap:
    def test_fewer_reviews_triggers_finding(self):
        target = _store(review_count=5)
        comps = [_store(name="Comp1", review_count=100), _store(name="Comp2", review_count=80)]
        findings = competitor_findings(target, comps, PAGE)
        review_findings = [f for f in findings if "social_proof_gap" in f.finding_id]
        assert len(review_findings) == 1
        assert review_findings[0].issue == "trust_missing"

    def test_comparable_reviews_no_finding(self):
        target = _store(review_count=80)
        comps = [_store(name="Comp", review_count=100)]
        findings = competitor_findings(target, comps, PAGE)
        review_findings = [f for f in findings if "social_proof_gap" in f.finding_id]
        assert len(review_findings) == 0


class TestMemberCountGap:
    def test_fewer_members_triggers_finding(self):
        target = _store(member_count=10)
        comps = [_store(name="Comp1", member_count=200), _store(name="Comp2", member_count=300)]
        findings = competitor_findings(target, comps, PAGE)
        member_findings = [f for f in findings if "member_count_gap" in f.finding_id]
        assert len(member_findings) == 1
        assert member_findings[0].issue == "trust_missing"
        assert member_findings[0].severity == "info"


class TestChoiceOverload:
    def test_too_many_plans_triggers_finding(self):
        target = _store(num_plans=8)
        comps = [_store(name="Comp1", num_plans=3), _store(name="Comp2", num_plans=4)]
        findings = competitor_findings(target, comps, PAGE)
        overload = [f for f in findings if "choice_overload" in f.finding_id]
        assert len(overload) == 1
        assert overload[0].issue == "plans_hard_to_compare"

    def test_similar_plan_count_no_finding(self):
        target = _store(num_plans=4)
        comps = [_store(name="Comp", num_plans=3)]
        findings = competitor_findings(target, comps, PAGE)
        overload = [f for f in findings if "choice_overload" in f.finding_id]
        assert len(overload) == 0


class TestFindingSchema:
    def test_findings_have_correct_fields(self):
        target = _store(price="$200/mo", trial_days=None, review_count=1, member_count=1, num_plans=20)
        comps = [
            _store(name="Comp1", price="$30/mo", trial_days=7, review_count=100, member_count=500, num_plans=3),
            _store(name="Comp2", price="$40/mo", trial_days=14, review_count=80, member_count=400, num_plans=4),
        ]
        findings = competitor_findings(target, comps, PAGE)
        assert len(findings) == 5  # all 5 rules fire
        for f in findings:
            assert f.side == "human"
            assert f.claim == "heuristic"
            assert f.source == "competitor"
            assert f.finding_id.startswith("human:competitor.")
            assert f.anchor.page_url == PAGE
            assert f.anchor.bbox is None  # page-level
            assert 0 < f.confidence <= 1
            assert f.fix  # every finding has a fix
            assert f.summary  # every finding has a summary


class TestFetchNoApiKey:
    @pytest.mark.asyncio
    async def test_returns_empty_without_key(self):
        with patch.dict(os.environ, {}, clear=True):
            # fetch_store returns None when WHOP_API_KEY is unset
            with patch("human.competitor.fetch_store", new_callable=AsyncMock, return_value=None):
                result = await fetch_competitors(["store1", "store2"])
                assert result == []
