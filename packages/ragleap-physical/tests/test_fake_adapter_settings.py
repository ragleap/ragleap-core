"""FakeJointAdapter, FakeArmAdapter and FakeArm3Adapter check their numeric constructor settings and the step budget.

A bad setting (NaN, infinity, a boolean, text, None, an integer above the float range, or a value that makes the model
meaningless such as a zero time step) is refused with a ValueError when the adapter is built. The three-joint arm
already did this; the one-joint and two-link adapters now follow the same rule, and ``max_steps`` of advance() is
checked in all three. Valid settings keep their exact earlier behaviour (reference values taken before this check existed).
No pytest features are used, so the file also runs on a plain runner.
"""
import copy
from decimal import Decimal
from fractions import Fraction

from ragleap_physical.adapters.fake import FakeArm3Adapter, FakeArmAdapter, FakeJointAdapter
from ragleap_physical.observation import Observation

NAN, INF = float("nan"), float("inf")
NOT_NUMBERS = [True, False, None, "1", "", b"1", [1.0], (1.0,), {"v": 1.0}, Decimal("1"), Fraction(1, 1), complex(1, 0)]
HUGE = [10 ** 400, -(10 ** 400), 10 ** 309, 2 ** 1024]
NON_FINITE = [NAN, INF, -INF]
POSITIVE = ("dt", "amax", "inertia")       # must be above zero
NON_NEGATIVE = ("kp", "kd")                # zero is a valid gain
CLASSES = [FakeJointAdapter, FakeArmAdapter, FakeArm3Adapter]
SEED_BAD = [1.5, 2.0, NAN, INF, "1", None, True, False, b"1", [1], Decimal("1")]


def refused(fn) -> bool:
    try:
        fn()
    except ValueError:
        return True
    except Exception as exc:  # any other class is a failure of the contract
        raise AssertionError("expected ValueError, got " + type(exc).__name__ + ": " + str(exc))
    return False


def test_every_number_setting_refuses_non_numbers_non_finite_and_huge_values():
    for cls in CLASSES:
        for name in POSITIVE + NON_NEGATIVE:
            for bad in NOT_NUMBERS + HUGE + NON_FINITE:
                assert refused(lambda: cls(**{name: bad})), (cls.__name__, name, repr(bad))


def test_the_sign_rules():
    for cls in CLASSES:
        for name in POSITIVE:
            for bad in (0, 0.0, -1, -1e-12):
                assert refused(lambda: cls(**{name: bad})), (cls.__name__, name, bad)
        for name in NON_NEGATIVE:
            assert refused(lambda: cls(**{name: -1e-12})), (cls.__name__, name)
            assert getattr(cls(**{name: 0}), name) == 0
            assert getattr(cls(**{name: 0.0}), name) == 0


def test_the_start_position_is_checked():
    for bad in NOT_NUMBERS + HUGE + NON_FINITE:
        assert refused(lambda: FakeJointAdapter(pos=bad)), repr(bad)
    for cls, count in ((FakeArmAdapter, 2), (FakeArm3Adapter, 3)):
        for bad in NOT_NUMBERS + HUGE + NON_FINITE:
            assert refused(lambda: cls(pos=[bad] + [0.0] * (count - 1))), (cls.__name__, repr(bad))
            assert refused(lambda: cls(pos=[0.0] * (count - 1) + [bad])), (cls.__name__, repr(bad))
        for length in range(0, 5):
            if length != count:
                assert refused(lambda: cls(pos=[0.0] * length)), (cls.__name__, length)
        for wrong in (None, 5, 1.5):
            assert refused(lambda: cls(pos=wrong)), (cls.__name__, repr(wrong))

def test_the_seed_must_be_an_integer():
    for cls in CLASSES:
        for bad in SEED_BAD:
            assert refused(lambda: cls(seed=bad)), (cls.__name__, repr(bad))
        for good in (0, 1, -5, 2 ** 40):
            assert cls(seed=good).seed == good


def test_a_bad_setting_hidden_among_good_ones_is_refused():
    for cls in CLASSES:
        assert refused(lambda: cls(seed=3, dt=0.01, kp=NAN, kd=3.0, amax=4.0, inertia=1.0))
        assert refused(lambda: cls(seed=3, dt=0.01, kp=4.0, kd=3.0, amax=4.0, inertia=INF))


def snapshot(adapter):
    return (copy.deepcopy(adapter.observe_raw()), adapter.t, adapter.step, adapter.stopped)


def test_a_bad_step_budget_is_refused_and_nothing_changes():
    bad_steps = [NAN, INF, -INF, -1, -(10 ** 400), 1.5, 2.0, True, False, None, "3", b"3", [3], Decimal("3"), Fraction(3, 1), complex(3, 0)]
    for cls in CLASSES:
        for bad in bad_steps:
            adapter = cls()
            before = snapshot(adapter)
            assert refused(lambda: adapter.advance(1.0, bad)), (cls.__name__, repr(bad))
            assert snapshot(adapter) == before, (cls.__name__, repr(bad))
            assert adapter.advance(0.05, 100) is True


def test_a_very_large_step_budget_and_a_zero_budget_are_accepted():
    for cls in CLASSES:
        adapter = cls()
        assert adapter.advance(0.1, 10 ** 400) is True and adapter.step == 10
        assert adapter.advance(1.0, 0) is False and adapter.step == 10
        assert adapter.advance(0.2, 10 ** 12) is True and adapter.step == 20


def test_a_valid_adapter_still_gives_observations_that_pass_the_check():
    for cls in CLASSES:
        adapter = cls(dt=0.02, kp=0, kd=1)
        adapter.advance(0.5, 100)
        Observation.from_raw(adapter.observe_raw(), org_id="org_demo", observation_id="obs_000001")


def test_valid_settings_keep_their_exact_earlier_behaviour():
    # reference values taken from the adapters as they were before the settings were checked
    joint = FakeJointAdapter()
    joint.apply("joint_1", "set_position_target", 0.5)
    joint.advance(1.0, 10 ** 6)
    assert (round(joint.pos, 9), round(joint.vel, 9), joint.step) == (0.352667831, 0.325014055, 100)
    arm = FakeArmAdapter()
    arm.apply("joint_2", "set_position_target", -0.4)
    arm.advance(1.0, 10 ** 6)
    assert [round(x, 9) for x in arm.pos] == [0.0, -0.282134265] and arm.step == 100
