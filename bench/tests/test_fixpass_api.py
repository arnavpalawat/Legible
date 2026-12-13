import json

import pytest

from bench.fixpass import api, confirm


def test_generate_tasks_for_a_test_store_is_json_and_registered():
    tasks = api.generate_tasks("https://designforge-pro.whop.site/")
    json.dumps(tasks)
    ids = {t["task_id"] for t in tasks}
    assert "designforge-pro/team-seats-year" in ids and "designforge-pro/seats_period-3-seats-8mo" in ids
    assert all(t["fact_family"] for t in tasks)
    assert confirm.task_by_id("designforge-pro/seats_period-3-seats-8mo")["store"] == "designforge-pro"


def test_our_whop_store_and_unsupported_urls():
    tasks = api.generate_tasks("https://whop.com/momentum-labs-57cd/legible-for-teams")
    assert tasks and all(t.get("plan_title") for t in tasks)
    with pytest.raises(ValueError):
        api.store_for_url("https://example.com/shop")
