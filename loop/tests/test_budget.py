from __future__ import annotations

import pytest

from loop import budget as B


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_modal_dollars_gate():
    b = B.Budget(usd_limit=1.5)
    ok, _ = b.can_afford(agent_runs=100)          # 100 * 2 min * (0.0021 + 0.0011) = 0.64
    assert ok
    b.charge(agent_runs=200)                       # 1.28 spent (browser + claude -p containers)
    ok, why = b.can_afford(agent_runs=100)
    assert not ok and "Modal budget" in why
    assert b.usd == pytest.approx(200 * B.BROWSER_MIN_PER_RUN * (B.MODAL_BROWSER_USD_PER_MIN
                                                                 + B.MODAL_SHOPPER_USD_PER_MIN))


def test_gpu_scans_are_dollars():
    b = B.Budget(usd_limit=1.0)
    ok, why = b.can_afford(scans=2)                # 2 * 12 * 0.066 = 1.58
    assert not ok and "Modal" in why


def test_agent_runs_are_usage_not_dollars():
    b = B.Budget(usd_limit=1000.0, agent_run_limit=50)
    b.charge(agent_runs=40, critic_calls=3, writer_calls=2)
    ok, why = b.can_afford(agent_runs=20)
    assert not ok and "agent-run cap" in why
    assert b.used["critic_calls"] == 3 and b.used["writer_calls"] == 2


def test_time_limit_and_restore():
    clock = Clock()
    b = B.Budget(usd_limit=10, sec_limit=100, clock=clock)
    clock.t = 60
    assert b.can_afford()[0]
    b.charge(agent_runs=10)
    d = b.to_dict()
    b2 = B.Budget(usd_limit=10, sec_limit=100, clock=clock)
    b2.restore(d)
    clock.t = 101
    assert b2.used["agent_runs"] == 10
    ok, why = b2.can_afford()
    assert not ok and "time budget" in why


def test_confirm_runs():
    assert B.confirm_runs(45, 2) == 135 + 40 + 60
