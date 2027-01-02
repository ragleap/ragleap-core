"""roles.build: the run loop driven by whatever models the operator lists, with a scripted send."""
import json
import uuid

import pytest

from core.court import ledger as L
from core.court import roles
from core.court.run import run_case
from tests.test_court_run import PFX, clean, new_case  # noqa: F401  (clean removes the cases after each test)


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
    assert built["think"]("p", [], {}) == [] and built["relevance"]("claim", "q", {"text": "t"}, []) is None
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


@pytest.mark.parametrize("given, kept", [
    ("12 \u00d7 7", {"expression": "12 * 7"}), ("12 \u00d7 7 = 84", {"expression": "12 * 7", "claimed": "84"}),
    ("84 \u00f7 7 \u2212 2", {"expression": "84 / 7 - 2"}), ("= 84", {"expression": "= 84"}), ("1=1=1", {"expression": "1=1=1"}),
])
def test_sums_written_with_signs_or_a_result_are_read(given, kept):
    assert roles._sum({"expression": given}) == kept


@pytest.mark.parametrize("expression, state", [("12 \u00d7 7", "closed"), ("12 \u00d7 7 = 84", "closed"), ("12 \u00d7 7 = 85", "cannot decide")])
def test_a_real_models_way_of_writing_a_sum(expression, state):
    """The shape a real model sent on 2026-12-31. A wrong written result is still refused."""
    fact = "The store room has 12 boxes, and each box holds 7 pens."
    replies = dict(GOOD, think={"questions": []},
                   answer={"text": "12 \u00d7 7 = 84", "value": "84", "evidence": ["E1"], "quotes": [{"ref": "E1", "quote": fact}],
                           "calculations": [{"expression": expression}]})
    send, _ = scripted(replies)
    built = roles.build(*setup("one", "two"), send)
    case_id = L.create_case(PFX + str(uuid.uuid4())[:8], "How many pens?")["case"]["id"]
    assert L.add_evidence(case_id, fact)["ref"] == "E1"
    got = run_case(case_id, "How many pens are there in all?", built["think"], built["answer"], relevance=built["relevance"], final=True)
    assert got["state"] == state, got


def test_the_judge_is_shown_only_the_claim_text_at_the_claim_stage():
    seen = []

    def send(choice, messages):
        seen.append(messages[1]["content"])
        return {"ok": True, "text": '{"answers": true}'}

    built = roles.build(*setup("one", "two"), send)
    evidence = [{"ref": "E1", "content": "A fact."}]
    assert built["relevance"]("claim", "How many?", {"text": "There are 84.", "calculations": [{"expression": "12*7"}]}, evidence)
    assert seen[-1] == "Question: How many?\nClaim: There are 84.\nDocuments:\nE1: A fact."
    assert built["relevance"]("defense", "Why?", {"claim": "c", "answer": "a"}, evidence)
    assert '"answer": "a"' in seen[-1] and "Candidate (defense)" in seen[-1]


def test_a_claim_longer_than_the_run_takes_is_a_bad_reply_not_a_silent_loss():
    from core.court import run as run_module
    assert roles.MAX_CLAIM == run_module.MAX_TEXT
    assert "under 300 characters" in roles._ASK["answer"]
    for size, outcome in ((400, "ok"), (401, "bad_output")):
        reply = json.dumps({"text": "x" * size})
        built = roles.build(*setup("one"), lambda *a: {"ok": True, "text": reply})
        built["answer"]("q", [], [])
        assert built["calls"][0]["outcome"] == outcome, size


@pytest.mark.parametrize("copied", ["the short answer only", "...", " The Short Answer. "])
def test_a_copied_placeholder_is_never_an_answer(copied):
    reply = json.dumps({"text": "Co-occurrence does not prove causation.", "value": copied})
    built = roles.build(*setup("one"), lambda *a: {"ok": True, "text": reply})
    assert "value" not in built["answer"]("q", [], [])


def test_a_model_that_tries_again_is_told_what_a_refusal_means():
    seen = []

    def send(choice, messages):
        seen.append(messages)
        return {"ok": True, "text": '{"missing": "x"}'}

    built = roles.build(*setup("one"), send)
    built["answer"]("q", [], ["unverified_number", "something_else"])
    asked = seen[-1][1]["content"]
    assert "unverified_number (a number in text is not in any document" in asked and "; something_else\n" in asked
    assert "Do not write your working" in seen[-1][0]["content"]


def test_the_prompts_say_what_closing_needs():
    assert "one exact quote in quotes for each document" in roles._ASK["answer"]
    assert "keeps the claim open" in roles._ASK["defend"] and "no_locator" in roles._HINTS


def test_a_critic_label_the_court_does_not_accept_is_never_silence():
    from core.court.messages import ASKS
    assert all(ask in roles._ASK["criticise"] for ask in ASKS) and '"ask": "why or how"' not in roles._ASK["criticise"]
    odd, good = {"ask": "why or how", "text": "t"}, {"ask": "how", "text": "u"}
    assert roles._shaped("criticise", {"questions": [odd]}) is None
    assert roles._shaped("criticise", {"questions": [odd, good]}) == [good]
    assert roles._shaped("criticise", {"questions": []}) == []
