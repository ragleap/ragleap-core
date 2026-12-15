from dataclasses import FrozenInstanceError
from itertools import product

import pytest

from core.court.specialist_cards import describe_capability, validate_card


def fixture():
    return {
        "card_id": "table-reader", "version": 1, "name": "Table reader",
        "field": "numbers", "checker_ids": ["unit-check"],
        "tool_ids": ["local-table"], "model_tier": "small", "token_cap": 100,
        "must_cite": True, "leader_id": "numbers-lead",
    }


def validate(record):
    return validate_card(
        record, fields=frozenset({"numbers"}), checkers=frozenset({"unit-check"}),
        tools=frozenset({"local-table"}), leaders=frozenset({"numbers-lead"}), max_tokens=100,
    )


def test_card_is_frozen_and_detaches_input_lists():
    raw = fixture()
    card = validate(raw)
    assert card is not None
    raw["checker_ids"].append("injected")
    assert card.checker_ids == ("unit-check",)
    with pytest.raises(FrozenInstanceError):
        card.token_cap = 101


@pytest.mark.parametrize(("key", "value"), [
    ("field", "unregistered"), ("checker_ids", ["unknown"]),
    ("tool_ids", ["unregistered"]), ("tool_ids", [["unhashable"]]),
    ("checker_ids", ["unit-check", "unit-check"]), ("token_cap", 101),
    ("token_cap", True), ("token_cap", 0), ("must_cite", 1),
    ("leader_id", "unregistered"), ("card_id", "numbers-lead"),
    ("version", True), ("model_tier", "large"), ("name", "name\nother"),
])
def test_invalid_card_rejected(key, value):
    assert validate({**fixture(), key: value}) is None


def test_extra_fields_and_absent_fields_are_refused():
    assert validate({**fixture(), "permissions": ["extra"]}) is None
    raw = fixture()
    del raw["must_cite"]
    assert validate(raw) is None


@pytest.mark.parametrize(
    ("cited", "checked", "failed", "references", "missing", "conflict"),
    list(product((False, True), repeat=6)),
)
def test_capability_never_upgrades_unresolved_claims(cited, checked, failed, references, missing, conflict):
    out = describe_capability(
        cited=cited, checked=checked, check_failed=failed, versioned_references=references,
        needs_missing_data=missing, conflicted=conflict,
    )
    if not cited or failed or conflict:
        assert (out["level"], out["ceiling"]) == (None, "cannot decide")
    elif missing:
        assert (out["level"], out["ceiling"]) == ("C", "cannot decide")
    elif checked and references:
        assert out["level"] == "A" and out["ceiling"] is None
    else:
        assert (out["level"], out["ceiling"]) == ("B", "likely")
