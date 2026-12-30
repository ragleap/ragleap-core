"""roles.build: the run loop driven by whatever models the operator lists, with a scripted send."""
import json

import pytest

from core.court import roles
from core.court.run import run_case
from tests.test_court_run import clean, new_case  # noqa: F401  (clean removes the cases after each test)


def model(family, local=True):
    return {"provider": "p", "model": "m-" + family, "family": family, "context_window": 1000, "tool_use": False, "reasoning": 3,
            "cost": 1, "latency": 1, "local": local, "needs_key": False, "entered": "2026-12-30"}


def setup(*names, local=True):
    config = {"version": 1, "models": {n: model(n, local) for n in names}, "profiles": {"all": [{"model": n} for n in names]},
              "tasks": {t: {"profile": "all"} for t in ("reason", "critique", "judge")},
              "rules": {e: ["other_model"] for e in ("bad_output", "outage", "timeout")}}
    return config, {"models": list(names), "keys": {}}


GOOD = {"think": {"questions": [{"id": "units", "question": "How many units were sold?"}]},
        "answer": {"text": "Sales were 1200 units.", "evidence": ["E1"], "quotes": [{"ref": "E1", "quote": "Sales were 1200 units"}]},
        "criticise": {"questions": []}, "relevance": {"answers": True}}


def role_of(messages):
    return next(r for r, text in roles._ASK.items() if messages[0]["content"].endswith(text))


def scripted(replies=GOOD, broken=()):
    seen = []

    def send(choice, messages):
        seen.append((role_of(messages), choice["model_id"]))
        if choice["model_id"] in broken:
            return {"ok": False, "error": "timeout"}
        return {"ok": True, "text": "<think>{}</think> " + json.dumps(replies[role_of(messages)])}
    return send, seen


def run(built):
    return run_case(new_case(), "What happened to sales?", built["think"], built["answer"], relevance=built["relevance"],
                    criticise=built["criticise"], defend=built["defend"])


def test_a_run_closes_and_the_judge_is_never_the_author():
    send, seen = scripted()
    got = run(roles.build(*setup("one", "two"), send))
    assert got["ok"] is True and got["state"] == "closed", got
    assert ("answer", "one") in seen and {m for r, m in seen if r == "relevance"} == {"two"}


def test_with_one_model_nothing_can_close():
    send, seen = scripted()
    got = run(roles.build(*setup("one"), send))
    assert got["state"] == "cannot decide" and not [r for r, _ in seen if r == "relevance"]


def test_a_failing_model_falls_back_to_the_next():
    send, _ = scripted(broken=("one",))
    built = roles.build(*setup("one", "two", "three"), send)
    assert run(built)["state"] == "closed"
    assert {"role": "think", "model_id": "one", "outcome": "timeout"} in built["calls"]


@pytest.mark.parametrize("reply", ["", "no json", "[1]", '{"other": 1}', None])
def test_a_reply_in_the_wrong_shape_is_never_an_answer(reply):
    built = roles.build(*setup("one"), lambda *a: {"ok": True, "text": reply})
    assert built["answer"]("q", [], []) == {"missing": "a usable reply from a model"}
    assert built["think"]("p", [], {}) == [] and built["relevance"]("claim", "q", {"text": "t"}, []) is False
    assert built["calls"][0]["outcome"] == "bad_output"
    with pytest.raises(RuntimeError):
        built["criticise"]("c", [])


def test_a_broken_send_and_an_unknown_error_are_an_outage():
    for send in (lambda *a: 1 / 0, lambda *a: {"ok": False, "error": "odd"}, lambda *a: None):
        built = roles.build(*setup("one"), send)
        assert built["think"]("p", [], {}) == [] and built["calls"][0]["outcome"] == "outage"


def test_cloud_models_are_not_used_unless_the_operator_allows_it():
    send, seen = scripted()
    built = roles.build(*setup("one", local=False), send)
    assert built["think"]("p", [], {}) == [] and seen == []
    assert roles.build(*setup("one", local=False), send, local_only=False)["think"]("p", [], {})


def test_bad_requests():
    config, tenant = setup("one")
    assert roles.build({}, tenant, print)["ok"] is False
    for kwargs in ({"local_only": 1}, {"tasks": "x"}, {"tasks": {"think": "nope"}}, {"clock": 1}):
        assert roles.build(config, tenant, print, **kwargs)["ok"] is False, kwargs
    assert roles.build(config, tenant, None) == {"ok": False, "error": "bad_request"}
