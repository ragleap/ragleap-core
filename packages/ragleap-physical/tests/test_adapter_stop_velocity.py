"""stop() on the geared-joint, hydraulic, backlash and gripper adapters brings the reported velocity to zero.

A stopped adapter must not keep reporting the speed it had. Each test first checks that the adapter really moves (so the
check cannot pass by accident), then stops it and reads the observation. No pytest features are used.
"""
from ragleap_physical.adapters.backlash_compliance import FakeBacklashComplianceAxisAdapter
from ragleap_physical.adapters.geared_joint import FakeGearedJointAdapter
from ragleap_physical.adapters.gripper import FakeGripperAdapter
from ragleap_physical.adapters.hydraulic import FakeHydraulicRotaryActuatorAdapter

CASES = [(FakeGearedJointAdapter, 0.5), (FakeHydraulicRotaryActuatorAdapter, 0.5),
         (FakeBacklashComplianceAxisAdapter, 0.5), (FakeGripperAdapter, 0.2)]


def velocity(adapter) -> float:
    return adapter.observe_raw()["entities"][0]["vel"]


def moving(cls, goal):
    adapter = cls()
    adapter.apply(adapter.TARGET, "set_position_target", goal)
    for _ in range(300):                      # the backlash axis needs a few steps before the output moves
        adapter.advance(adapter.t + adapter.dt_s, 1)
        if velocity(adapter) != 0.0:
            return adapter
    raise AssertionError(cls.__name__ + " never moved")


def test_stop_zeroes_the_reported_velocity():
    for cls, goal in CASES:
        adapter = moving(cls, goal)
        assert velocity(adapter) != 0.0, cls.__name__
        adapter.stop()
        assert velocity(adapter) == 0.0, cls.__name__
        assert adapter.stopped is True


def test_a_stopped_adapter_stays_at_zero_velocity_when_advanced():
    for cls, goal in CASES:
        adapter = moving(cls, goal)
        adapter.stop()
        position, t = adapter.observe_raw()["entities"][0]["pos"], adapter.t
        adapter.advance(adapter.t + 1.0, 1000)
        assert velocity(adapter) == 0.0 and adapter.t == t, cls.__name__
        assert adapter.observe_raw()["entities"][0]["pos"] == position, cls.__name__


def test_clearing_the_stop_does_not_bring_an_old_velocity_back():
    for cls, goal in CASES:
        adapter = moving(cls, goal)
        adapter.stop()
        adapter.clear_stop()
        assert velocity(adapter) == 0.0, cls.__name__
