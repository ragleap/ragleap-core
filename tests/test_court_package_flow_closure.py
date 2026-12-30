"""decide_from: the package state taken from the real closure engine."""
import pytest

from core.court import package_flow as C
from tests.test_court_closure import P1, World, evaluate


def test_closed_package_from_the_real_engine():
    out = C.decide_from(evaluate(World()), P1, 0)
    assert out["ok"] is True and out["state"] == "closed"
    assert out["payload"] == {"package": P1, "closure": "closed", "missing": []}


def _open():
    return {"ok": True, "packages": {P1: {"closed": False, "reasons": [{"code": "question_open", "claim": "C1"}]}}}


def test_open_while_budget_is_left_then_stops_with_cannot_decide():
    assert C.decide_from(_open(), P1, 1)["state"] == "open"
    out = C.decide_from(_open(), P1, 0)
    assert out["ok"] is True and out["state"] == "stop"
    assert out["report"] == {"verdict": "cannot decide", "missing": ["C1: question open"]}
    assert out["payload"]["closure"] == "stopped"


@pytest.mark.parametrize("evaluation", [
    None, [], {}, {"ok": False, "packages": {}}, {"ok": True, "packages": []}, {"ok": True, "packages": {}},
    {"ok": True, "packages": {P1: {"closed": True, "reasons": [{"code": "no_claims"}]}}},
    {"ok": True, "packages": {P1: {"closed": False, "reasons": []}}},
    {"ok": True, "packages": {P1: {"closed": 1, "reasons": []}}},
    {"ok": True, "packages": {P1: {"closed": False, "reasons": [None]}}},
])
def test_an_answer_that_cannot_be_used_is_refused(evaluation):
    assert C.decide_from(evaluation, P1, 0) == {"ok": False, "error": "bad_evaluation"}


def test_bad_id_and_budget():
    for package_id in (None, [], "", "a b"):
        assert C.decide_from(_open(), package_id, 0)["error"] == "bad_evaluation"
    for budget in (None, -1, True, 1.5):
        assert C.decide_from(_open(), P1, budget)["error"] == "bad_budget"
