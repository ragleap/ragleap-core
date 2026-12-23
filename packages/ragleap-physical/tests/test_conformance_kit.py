"""The adapter conformance kit (#1204, AI-assisted) passes on every built-in adapter.

The adapter list is the case table of tests/test_adapter_conformance.py, so a new built-in adapter is checked by the kit as
soon as it gets a conformance case. MuJoCo cases are skipped when the optional dependency is not installed. The deliberate
breaks, one or more per invariant, are in tests/test_conformance_kit_breaks.py. Simulation only.
"""
from __future__ import annotations

import pytest
from test_adapter_conformance import CASES

from ragleap_physical.conformance import CHECKS, assert_conforms, check_adapter

INVARIANTS = ("I1", "I2", "I3", "I4", "I5")
OBSERVE_ONLY_CHECKS = {"I5.observe_only_refuses"}
CONTROL_CHECKS = {f"{inv}.{name}" for inv, name, scope, _ in CHECKS if scope == "control"}


def _factory(case):
    try:
        case.factory()
    except ImportError as exc:
        pytest.skip(f"optional dependency unavailable: {exc}")
    return case.factory


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
def test_every_built_in_adapter_conforms(case):
    results = check_adapter(_factory(case))

    failed = [(r.check_id, r.detail) for r in results if r.failed]
    assert failed == []
    assert [r.check_id for r in results] == [f"{inv}.{name}" for inv, name, _scope, _check in CHECKS]


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
def test_the_kit_detects_control_and_observe_only_like_the_case_table(case):
    results = check_adapter(_factory(case))

    skipped = {r.check_id for r in results if r.outcome == "skip"}
    assert skipped == (OBSERVE_ONLY_CHECKS if case.mode == "control" else CONTROL_CHECKS)


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
def test_every_invariant_has_a_check_that_ran_and_passed(case):
    results = check_adapter(_factory(case))

    # I2 is about a command at apply, so an observe-only adapter, which takes no command, has no I2 check
    expected = set(INVARIANTS) if case.mode == "control" else set(INVARIANTS) - {"I2"}
    assert {r.invariant for r in results if r.passed} == expected


def test_assert_conforms_returns_the_results_for_a_conforming_adapter():
    from ragleap_physical.adapters import FakeJointAdapter

    results = assert_conforms(FakeJointAdapter)

    assert len(results) == len(CHECKS)
    assert all(r.passed or r.outcome == "skip" for r in results)


def test_the_kit_is_not_part_of_the_public_api():
    import ragleap_physical

    assert "conformance" not in ragleap_physical.__all__
    assert "check_adapter" not in ragleap_physical.__all__
