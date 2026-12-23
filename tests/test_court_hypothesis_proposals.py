"""Only input validation is exercised here; no model or court run is simulated."""
import copy
import random

import pytest

from core.court import hypothesis_proposals as P


FRESH = {
    "kind": "explanation",
    "text": "A stale queue causes the delayed result.",
    "test": "Hold all other inputs fixed and compare fresh and stale queues.",
    "refuted_if": "The delay is unchanged when only the queue state varies.",
}
METHOD = {
    "kind": "method",
    "text": "Check each stage separately using paired synthetic inputs.",
    "test": "Run the same case with and without the stage under investigation.",
    "refuted_if": "The two runs fail to distinguish the source of the error.",
}


def test_fresh_explanation_and_method_are_only_hypotheses():
    candidates = [FRESH, METHOD]
    snapshot = copy.deepcopy(candidates)
    r = P.validate_proposals(candidates, ["An arithmetic error causes the delay."])
    assert r == {"ok": True, "proposals": [{**FRESH, "status": "hypothesis"},
                                           {**METHOD, "status": "hypothesis"}]}
    r["proposals"][0]["text"] = "untrusted text changed by caller"
    assert candidates == snapshot


def test_empty_batch_is_honest():
    assert P.validate_proposals([], ["Already known"]) == {"ok": True, "proposals": []}


@pytest.mark.parametrize("field", P.FIELDS)
def test_each_field_is_required(field):
    item = {key: value for key, value in FRESH.items() if key != field}
    assert P.validate_proposals([item], []) == {"ok": False, "error": "bad_proposal"}


@pytest.mark.parametrize("extra", ["status", "verified", "claim", "verdict", "tool", "permissions", "budget", "command"])
def test_model_cannot_attach_executable_or_authoritative_fields(extra):
    assert P.validate_proposals([{**FRESH, extra: True}], []) == {"ok": False, "error": "bad_proposal"}


@pytest.mark.parametrize("kind", ["claim", "verified", "EXPLANATION", None, 1, ["method"]])
def test_kind_does_not_set_a_verdict(kind):
    assert P.validate_proposals([{**FRESH, "kind": kind}], []) == {"ok": False, "error": "bad_kind"}


@pytest.mark.parametrize("field", ["text", "test", "refuted_if"])
@pytest.mark.parametrize("value", ["", "  ", "x" * 501, "a\nb", "a\u202eb", "a\ud800b", "a\u2028b", None, 7, ["a"]])
def test_fields_are_bounded_printable_text(field, value):
    r = P.validate_proposals([{**FRESH, field: value}], [])
    assert r == {"ok": False, "error": "bad_text"}


def test_lexical_repeat_is_refused_even_with_different_test_or_kind():
    listed = "  A STALE  queue causes the delayed result. "
    assert P.validate_proposals([FRESH], [listed]) == {"ok": False, "error": "already_listed"}
    second = {**FRESH, "kind": "method", "test": "Try another test."}
    assert P.validate_proposals([FRESH, second], []) == {"ok": False, "error": "duplicate_proposal"}


def test_canonically_equivalent_unicode_is_a_lexical_repeat():
    item = {**FRESH, "text": "CAFÉ"}
    assert P.validate_proposals([item], ["cafe\u0301"]) == {"ok": False, "error": "already_listed"}


def test_batch_failure_never_returns_partially_accepted_proposals_or_input():
    unsafe = {**METHOD, "command": "private string"}
    r = P.validate_proposals([FRESH, unsafe], [])
    assert r == {"ok": False, "error": "bad_proposal"}


def test_batch_and_known_limits_and_input_types():
    for value in (None, {}, "x", (FRESH,), [FRESH] * (P.MAX_PROPOSALS + 1)):
        assert P.validate_proposals(value, []) == {"ok": False, "error": "bad_proposals"}
    for value in (None, {}, "x", ("x",), [None], ["x"] * (P.MAX_KNOWN + 1)):
        assert P.validate_proposals([], value) == {"ok": False, "error": "bad_known_texts"}
    candidates = [{**FRESH, "text": f"Example {i}"} for i in range(P.MAX_PROPOSALS)]
    assert P.validate_proposals(candidates, ["x"] * P.MAX_KNOWN)["ok"]


def test_mixed_malformed_json_shapes_are_refused_without_raising():
    rng = random.Random(2290)
    choices = [None, True, 42, "", "x", {}, [1], {"kind": "method"}]
    for _ in range(150):
        item = {key: rng.choice(choices) for key in rng.sample(P.FIELDS, rng.randint(0, len(P.FIELDS)))}
        assert P.validate_proposals([item], [])["ok"] is False
