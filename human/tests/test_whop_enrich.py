"""Tests for Whop funnel enrichment."""

from __future__ import annotations

from human.capture.models import BoundingBox, InteractiveElement
from human.capture.whop_client import WhopPlan, WhopProduct, WhopStore
from human.capture.whop_enrich import enrich_from_whop


def _make_element(href: str | None = None, text: str = "Click") -> InteractiveElement:
    return InteractiveElement(
        tag="a",
        text=text,
        href=href,
        bbox=BoundingBox(x=0, y=0, width=100, height=40),
        section_idx=0,
    )


def _make_store() -> WhopStore:
    plan = WhopPlan(
        plan_id="plan_abc",
        product_id="prod_123",
        title="Monthly",
        price="$99/mo",
        billing_type="recurring",
        billing_period_days=30,
        trial_days=7,
        purchase_url="https://whop.com/checkout/plan_abc",
    )
    product = WhopProduct(
        product_id="prod_123",
        title="CodeMentor Elite",
        description="Coding mentorship",
        member_count=150,
        avg_rating=4.8,
        review_count=42,
        plans=[plan],
    )
    return WhopStore(
        company_id="biz_xyz",
        name="CodeMentor Elite",
        route="codementor-elite",
        description="Coding mentorship platform",
        target_audience="developers",
        products=[product],
        reviews=[{"id": "rev_1", "stars": 5, "description": "Great!"}],
        funnel_urls={"https://whop.com/checkout/plan_abc"},
    )


def test_url_match_tags_whop_funnel():
    """Elements with hrefs matching funnel URLs get whop_funnel tagging."""
    store = _make_store()
    elements = [
        _make_element(href="https://whop.com/checkout/plan_abc", text="Buy Now"),
        _make_element(href="/about", text="About"),
    ]
    result = enrich_from_whop(elements, store)

    assert result[0].source == "whop_funnel"
    assert result[0].importance_prob == 1.0
    assert result[0].conversion_score == 5
    assert result[0].whop_plan_id == "plan_abc"
    assert result[0].whop_product_id == "prod_123"
    assert result[0].whop_price == "$99/mo"
    assert result[0].whop_trial_days == 7
    assert result[0].whop_member_count == 150
    # Non-matching element stays as detected.
    assert result[1].source == "detected"
    assert result[1].whop_plan_id is None


def test_price_text_match():
    """Elements with price text get Whop metadata."""
    store = _make_store()
    elements = [_make_element(text="Get access for $99/mo")]
    result = enrich_from_whop(elements, store)

    assert result[0].whop_plan_id == "plan_abc"
    assert result[0].whop_price == "$99/mo"


def test_product_title_match():
    """Elements with product title text get Whop metadata."""
    store = _make_store()
    elements = [_make_element(text="Check out CodeMentor Elite today")]
    result = enrich_from_whop(elements, store)

    assert result[0].whop_product_id == "prod_123"
    assert result[0].whop_member_count == 150


def test_does_not_mutate_original():
    """Original elements are not mutated."""
    store = _make_store()
    original = _make_element(href="https://whop.com/checkout/plan_abc")
    enrich_from_whop([original], store)
    assert original.source == "detected"
    assert original.whop_plan_id is None


def test_no_match_returns_clean():
    """Elements that don't match anything keep defaults."""
    store = _make_store()
    elements = [_make_element(href="/contact", text="Contact Us")]
    result = enrich_from_whop(elements, store)
    assert result[0].source == "detected"
    assert result[0].whop_product_id is None
    assert result[0].whop_plan_id is None
