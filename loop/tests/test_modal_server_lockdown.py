"""The public loop-viz endpoint must not start real runs without a server-side token."""
import pytest

ms = pytest.importorskip("loop.modal_server")


def test_no_secret_means_no_real_runs():
    assert not ms.real_run_allowed("anything", expected="")
    assert not ms.real_run_allowed("", expected="")


def test_token_must_match():
    assert ms.real_run_allowed("s3cret", expected="s3cret")
    assert not ms.real_run_allowed("wrong", expected="s3cret")
    assert not ms.real_run_allowed("", expected="s3cret")
    assert not ms.real_run_allowed(None, expected="s3cret")


def test_env_secret_used_by_default(monkeypatch):
    monkeypatch.delenv("LOOP_RUN_TOKEN", raising=False)
    assert not ms.real_run_allowed("x")
    monkeypatch.setenv("LOOP_RUN_TOKEN", "x")
    assert ms.real_run_allowed("x")


def test_clamps_spend_rounds_and_output_path():
    rounds, budget, out = ms.clamp_request(999, 10_000.0, "../../etc/passwd")
    assert rounds == ms.MAX_ROUNDS_CAP and budget == ms.BUDGET_USD_CAP
    assert out.startswith("/tmp/loop-out/") and ".." not in out and out.count("/") == 3
    assert ms.clamp_request(0, -5, "")[0:2] == (1, 0.0)


def test_total_spend_is_bounded_and_token_not_in_url():
    src = open(ms.__file__).read()
    assert "max_containers=1" in src            # one container
    assert "real_run_lock" in src               # one real run at a time
    assert 'Query("", description="required for a real run")' not in src  # no token query param
