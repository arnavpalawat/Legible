"""--skip-confirm fixes are "unconfirmed" (not tested), never "accepted"/"confirmed"."""
from loop import history as H


def test_unconfirmed_accept_has_its_own_state_and_marker(tmp_path):
    h = H.History.__new__(H.History)
    h.tasks = {"t1": {"state": H.OPEN}}
    h.accepted = []
    h.accept("t1", 1, [{"find": "a", "replace": "b"}], human_check="waived", confirmed=False)
    assert h.tasks["t1"]["state"] == H.UNCONFIRMED
    assert h.accepted[0]["confirmed"] is False and h.accepted[0]["human_check"] == "waived"


def test_prior_confirm_guard_is_always_on():
    src = open("loop/orchestrator.py").read()
    assert "if prior and not self.cfg.skip_confirm" not in src
    assert 'done("unconfirmed"' in src and 'done("accepted", ["confirm skipped' not in src


def test_public_server_cannot_skip_confirm():
    src = open("loop/modal_server.py").read()
    assert 'alias="skip-confirm"' not in src and "skip_confirm=False" in src
