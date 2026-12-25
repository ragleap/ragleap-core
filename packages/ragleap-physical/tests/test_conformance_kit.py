"""The adapter conformance kit (#1204, AI-assisted) passes on every built-in adapter.

The adapter list is the case table of tests/test_adapter_conformance.py, so a new built-in adapter is checked by the kit as
soon as it gets a conformance case. MuJoCo cases are skipped when the optional dependency is not installed. The deliberate
breaks, one or more per invariant, are in tests/test_conformance_kit_breaks.py. Simulation only.
"""
from __future__ import annotations

import pytest
from test_adapter_conformance import CASES

from ragleap_physical.adapters import FakeJointAdapter
from ragleap_physical.conformance import CHECKS, assert_conforms, check_adapter

INVARIANTS = ("I1", "I2", "I3", "I4", "I5")
OBSERVE_ONLY_CHECKS = {"I5.observe_only_refuses"}
CONTROL_CHECKS = {f"{inv}.{name}" for inv, name, scope, _ in CHECKS if scope == "control"}
BOUND_S = 2.0  # generous: these runs only need to tell a hang from a slow thread start on a loaded machine


def _factory(case):
    try:
        case.factory()
    except ImportError as exc:
        pytest.skip(f"optional dependency unavailable: {exc}")
    return case.factory


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
def test_every_built_in_adapter_conforms(case):
    results = check_adapter(_factory(case), stop_bound_s=BOUND_S)

    failed = [(r.check_id, r.detail) for r in results if r.failed]
    assert failed == []
    assert [r.check_id for r in results] == [f"{inv}.{name}" for inv, name, _scope, _check in CHECKS]


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
def test_the_kit_detects_control_and_observe_only_like_the_case_table(case):
    results = check_adapter(_factory(case), stop_bound_s=BOUND_S)

    skipped = {r.check_id for r in results if r.outcome == "skip"}
    assert skipped == (OBSERVE_ONLY_CHECKS if case.mode == "control" else CONTROL_CHECKS)


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
def test_every_invariant_has_a_check_that_ran_and_passed(case):
    results = check_adapter(_factory(case), stop_bound_s=BOUND_S)

    # I2 is about a command at apply, so an observe-only adapter, which takes no command, has no I2 check
    expected = set(INVARIANTS) if case.mode == "control" else set(INVARIANTS) - {"I2"}
    assert {r.invariant for r in results if r.passed} == expected


def test_assert_conforms_returns_the_results_for_a_conforming_adapter():
    results = assert_conforms(FakeJointAdapter, stop_bound_s=BOUND_S)

    assert len(results) == len(CHECKS)
    assert all(r.passed or r.outcome == "skip" for r in results)


def test_the_kit_is_not_part_of_the_public_api():
    import ragleap_physical

    assert "conformance" not in ragleap_physical.__all__
    assert "check_adapter" not in ragleap_physical.__all__


class TargetsUnknown(FakeJointAdapter):
    """A control adapter that keeps the Adapter default for targets(), so it cannot say what it moves."""

    def targets(self):
        return None


def test_control_true_checks_an_adapter_whose_targets_are_unknown():
    detected = check_adapter(TargetsUnknown, stop_bound_s=BOUND_S)
    overridden = check_adapter(TargetsUnknown, control=True, stop_bound_s=BOUND_S)

    assert [r.check_id for r in detected if r.failed] == ["I5.observe_only_refuses"]
    assert [r.check_id for r in overridden if r.failed] == []
    assert {r.check_id for r in overridden if r.outcome == "skip"} == OBSERVE_ONLY_CHECKS


@pytest.mark.parametrize("factory, control", [("FakeJointAdapter", False), ("MockROS2ObserveAdapter", True)])
def test_a_control_flag_that_contradicts_the_targets_is_a_setup_failure(factory, control):
    import ragleap_physical.adapters as adapters

    results = check_adapter(getattr(adapters, factory), control=control)

    assert [(r.check_id, r.outcome) for r in results] == [("setup.plan", "fail")]
    assert f"control={control}" in results[0].detail
