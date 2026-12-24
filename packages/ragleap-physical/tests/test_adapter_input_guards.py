"""The input checks of the geared-joint, hydraulic, backlash and gripper adapters, one by one.

Each case below pins one refusal that the adapter makes today: a setting out of range, a seed that is not an integer, a
negative time. Every refusal is a ValueError. If a check is deleted, the matching test fails. Values just inside the range
are accepted. No pytest features are used, so the file also runs on a plain runner.
"""
import copy

from ragleap_physical.adapters.backlash_compliance import FakeBacklashComplianceAxisAdapter
from ragleap_physical.adapters.geared_joint import FakeGearedJointAdapter
from ragleap_physical.adapters.gripper import FakeGripperAdapter
from ragleap_physical.adapters.hydraulic import FakeHydraulicRotaryActuatorAdapter

NAN = float("nan")
BAD_SEEDS = [1.5, 2.0, NAN, "1", "", None, True, False, b"1", [1]]
CLASSES = [FakeGearedJointAdapter, FakeHydraulicRotaryActuatorAdapter, FakeBacklashComplianceAxisAdapter, FakeGripperAdapter]
BAD_STEPS_OUT_OF_RANGE = [0.0, -1.0, 1e-7, 1.5, 2.0, -0.01]     # for a time step (valid: 1e-6 to 1)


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


def test_a_seed_that_is_not_an_integer_is_refused():
    for cls in CLASSES:
        for bad in BAD_SEEDS:
            assert refused(lambda: cls(seed=bad)), (cls.__name__, repr(bad))
        assert cls(seed=5).seed == 5


def test_geared_joint_motor_speed_and_time_step_are_range_checked():
    for bad in (0.0, 0, -1.0, -1e-9, 1000.0001, 2000.0, 1e9):
        assert refused(lambda: FakeGearedJointAdapter(motor_speed_rad_s=bad)), ("motor_speed_rad_s", bad)
    for bad in BAD_STEPS_OUT_OF_RANGE:
        assert refused(lambda: FakeGearedJointAdapter(dt_s=bad)), ("dt_s", bad)
    for good in (1e-9, 1.0, 1000.0, 1000):
        assert FakeGearedJointAdapter(motor_speed_rad_s=good).motor_speed_rad_s == good
    for good in (1e-6, 0.5, 1.0):
        assert FakeGearedJointAdapter(dt_s=good).dt_s == good


def test_backlash_torque_speed_and_time_step_are_range_checked():
    for bad in (0.0, 0, -1.0, -1e-9, 1_000_000.01, 2_000_000.0):
        assert refused(lambda: FakeBacklashComplianceAxisAdapter(max_torque_nm=bad)), ("max_torque_nm", bad)
    for bad in (0.0, 0, -1.0, -1e-9, 1000.0001, 2000.0):
        assert refused(lambda: FakeBacklashComplianceAxisAdapter(output_speed_rad_s=bad)), ("output_speed_rad_s", bad)
    for bad in BAD_STEPS_OUT_OF_RANGE:
        assert refused(lambda: FakeBacklashComplianceAxisAdapter(dt_s=bad)), ("dt_s", bad)
    for good in (1e-9, 100.0, 1_000_000.0):
        assert FakeBacklashComplianceAxisAdapter(max_torque_nm=good, load_torque_nm=0.0).max_torque_nm == good
    for good in (1e-9, 1.5, 1000.0):
        assert FakeBacklashComplianceAxisAdapter(output_speed_rad_s=good).output_speed_rad_s == good
    for good in (1e-6, 0.5, 1.0):
        assert FakeBacklashComplianceAxisAdapter(dt_s=good).dt_s == good


def test_gripper_contact_angle_speed_and_time_step_are_range_checked():
    for bad in (-1e-9, -0.1, 1.0000001, 1.5, 2.0):
        assert refused(lambda: FakeGripperAdapter(contact_angle_rad=bad)), ("contact_angle_rad", bad)
    for bad in (0.0, 0, -1.0, -1e-9, 1.0000001, 1.5):
        assert refused(lambda: FakeGripperAdapter(max_speed_rad_s=bad)), ("max_speed_rad_s", bad)
    for bad in BAD_STEPS_OUT_OF_RANGE:
        assert refused(lambda: FakeGripperAdapter(dt_s=bad)), ("dt_s", bad)
    for good in (0.0, 0.5, 1.0):
        assert FakeGripperAdapter(contact_angle_rad=good).contact_angle_rad == good
    for good in (1e-9, 0.5, 1.0):
        assert FakeGripperAdapter(max_speed_rad_s=good).max_speed_rad_s == good
    for good in (1e-6, 0.5, 1.0):
        assert FakeGripperAdapter(dt_s=good).dt_s == good


def test_backlash_and_gripper_refuse_a_negative_time_and_change_nothing():
    cases = [(FakeBacklashComplianceAxisAdapter, "joint_1", 0.1), (FakeGripperAdapter, "gripper_1", 0.5)]
    for cls, target, value in cases:
        for bad in (-1.0, -1e-9, -1, -1e9):
            adapter = cls()
            before = snapshot(adapter)
            assert refused(lambda: adapter.advance(bad, 10)), (cls.__name__, "advance", bad)
            assert refused(lambda: adapter.dry_run(target, "set_position_target", value, bad, 10)), (cls.__name__, "dry_run", bad)
            assert snapshot(adapter) == before
        adapter = cls()
        assert adapter.advance(0.0, 10) is True                       # zero is a valid time
        assert adapter.dry_run(target, "set_position_target", value, 0.0, 10).reached_time is True
