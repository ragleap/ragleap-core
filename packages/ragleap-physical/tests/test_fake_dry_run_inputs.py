"""FakeJointAdapter.dry_run() and FakeArmAdapter.dry_run() check the end time and the step budget.

The Bridge only passes a validated end time and a positive step budget, so this is defence in depth, in line with the
checks the adapters already make on the command value. A refused call changes nothing and a dry run never moves the
adapter. The three-joint arm already did this. No pytest features are used, so the file also runs on a plain runner.
"""
import copy
from decimal import Decimal
from fractions import Fraction

from ragleap_physical.adapters.fake import FakeArm3Adapter, FakeArmAdapter, FakeJointAdapter

NAN, INF = float("nan"), float("inf")
BAD_TIMES = [NAN, INF, -INF, -1.0, -1, True, False, None, "1", b"1", [1.0], Decimal("1"), Fraction(1, 1), complex(1, 0),
             10 ** 400, -(10 ** 400), 10 ** 309, 2 ** 1024]
BAD_STEPS = [NAN, INF, -INF, -1, -(10 ** 400), 1.5, 2.0, True, False, None, "3", b"3", [3], Decimal("3"), Fraction(3, 1), complex(3, 0)]
CASES = [(FakeJointAdapter, "joint_1"), (FakeArmAdapter, "joint_1"), (FakeArm3Adapter, "joint_1")]


def refused(fn) -> bool:
    try:
        fn()
    except ValueError:
        return True
    except Exception as exc:  # any other class is a failure of the contract
        raise AssertionError("expected ValueError, got " + type(exc).__name__ + ": " + str(exc))
    return False


def snapshot(adapter):
    return (copy.deepcopy(adapter.observe_raw()), adapter.t, adapter.step, adapter.stopped, list(adapter.applied))


def test_a_bad_end_time_is_refused_with_value_error_and_nothing_changes():
    for cls, target in CASES:
        for bad in BAD_TIMES:
            adapter = cls()
            before = snapshot(adapter)
            assert refused(lambda: adapter.dry_run(target, "set_position_target", 0.1, bad, 100)), (cls.__name__, repr(bad))
            assert snapshot(adapter) == before


def test_a_bad_step_budget_is_refused_with_value_error_and_nothing_changes():
    for cls, target in CASES:
        for bad in BAD_STEPS:
            adapter = cls()
            before = snapshot(adapter)
            assert refused(lambda: adapter.dry_run(target, "set_position_target", 0.1, 1.0, bad)), (cls.__name__, repr(bad))
            assert snapshot(adapter) == before


def test_good_values_keep_working_and_a_dry_run_does_not_move_the_adapter():
    for cls, target in CASES:
        adapter = cls()
        before = snapshot(adapter)
        run = adapter.dry_run(target, "set_position_target", 0.1, 1.0, 10 ** 12)
        assert run.reached_time is True
        assert adapter.dry_run(target, "set_position_target", 0.1, 0, 5).reached_time is True       # an integer, zero time
        assert adapter.dry_run(target, "set_position_target", 0.1, 5, 10 ** 400).reached_time is True  # a huge budget is fine
        assert adapter.dry_run(target, "set_position_target", 0.1, 1.0, 0).reached_time is False     # a zero budget moves nothing
        assert snapshot(adapter) == before
