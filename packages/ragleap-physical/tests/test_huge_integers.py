"""Integers above the float range (for example 10**400) are refused with the package's own errors, never with a raw OverflowError."""
import dataclasses

import pytest

from ragleap_physical import Bridge, Capability, ConfigError, Envelope, EnvelopeViolation, ExpectedOutcome
from ragleap_physical.adapters import (FakeArm3Adapter, FakeArmAdapter, FakeEnergySiteAdapter, FakeJointAdapter,
                                       FakeMachineToolAdapter, MockROS2ObserveAdapter)

from helpers import BASE, Clock, cfg, make, propose

BIG = 10 ** 400
BAD = [BIG, -BIG, float("nan"), float("inf")]
FACTORIES = {"joint": FakeJointAdapter, "arm": FakeArmAdapter, "arm3": FakeArm3Adapter, "machine": FakeMachineToolAdapter,
             "energy": FakeEnergySiteAdapter}


@pytest.mark.parametrize("name", list(FACTORIES))
def test_advance_refuses_huge_numbers_and_keeps_the_state(name):
    adapter = FACTORIES[name]()
    before = adapter.observe_raw()
    for target in BAD:
        with pytest.raises(ValueError):
            adapter.advance(target, 1)
        assert adapter.observe_raw() == before


def test_mujoco_servo_advance_refuses_huge_numbers_and_keeps_the_state():
    pytest.importorskip("mujoco")
    from ragleap_physical.adapters.mujoco import MujocoServoAdapter

    adapter = MujocoServoAdapter()
    before = adapter.observe_raw()
    for target in BAD:
        with pytest.raises(ValueError):
            adapter.advance(target, 1)
        assert adapter.observe_raw() == before


def test_ordinary_targets_are_still_accepted():
    for name, factory in FACTORIES.items():
        for target in (0, 0.0, 1, 2.5):
            assert factory().advance(target, 1) in (True, False), name


def test_bridge_refuses_huge_ttl_and_chunk():
    for key in ("ttl_s", "chunk_s"):
        for value in (BIG, -BIG):
            with pytest.raises(ConfigError):
                Bridge(FakeJointAdapter(), Envelope(BASE), org_id="org_demo", max_capability=Capability.CONTROL, **{key: value})


def test_ros2_fixture_refuses_huge_integers_and_keeps_the_state():
    adapter = MockROS2ObserveAdapter()
    before = adapter.observe_raw()
    for kwargs in ({"position": BIG, "sim_time_s": 1.0}, {"position": -BIG, "sim_time_s": 1.0}, {"position": 0.0, "sim_time_s": BIG}):
        with pytest.raises(ValueError):
            adapter.ingest_fixture(step=1, **kwargs)
        assert adapter.observe_raw() == before


def code_of(fn):
    try:
        fn()
    except EnvelopeViolation as exc:
        return exc.code
    return None


class SpeedLiar(FakeJointAdapter):
    """An adapter whose dry run predicts a speed above the float range."""

    def dry_run(self, *args, **kwargs):
        return dataclasses.replace(super().dry_run(*args, **kwargs), max_abs_vel=BIG)


def test_dry_run_speed_above_the_float_range_is_a_prediction_error():
    bridge, adapter, _ = make(adapter=SpeedLiar())

    def flow():
        p = propose(bridge)
        bridge.approve(p, "person:alice")
        bridge.apply(p)

    assert code_of(flow) == "prediction_invalid"
    assert adapter.applied == []


JOINT = {"pos_min": -1.2, "pos_max": 1.2, "vel_max": 10.0, "force_max": 10.0}
BOX = {"x": [0.3, 1.0], "y": [-0.1, 0.1], "z": [0.4, 1.5]}


class SiteLiar(FakeArmAdapter):
    """An arm whose dry run predicts positions above the float range."""

    def dry_run(self, *args, **kwargs):
        return dataclasses.replace(super().dry_run(*args, **kwargs), site_min=(-BIG, 0.0, 0.5), site_max=(BIG, 0.0, 0.5))


def test_dry_run_site_bounds_above_the_float_range_are_a_prediction_error():
    adapter = SiteLiar()
    config = cfg(targets={"joint_1": dict(JOINT), "joint_2": dict(JOINT)}, workspace=BOX)
    bridge = Bridge(adapter, Envelope(config), org_id="org_demo", max_capability=Capability.CONTROL, clock=Clock())

    def flow():
        p = bridge.propose(requested_by="employee:ops", target="joint_1", command="set_position_target", value=0.5, unit="rad",
                           expected_outcome=ExpectedOutcome("joint_1", "pos", 0.45, 0.55, "rad", 6.0))
        bridge.approve(p, "person:alice")
        bridge.apply(p)

    assert code_of(flow) == "prediction_invalid"
    assert adapter.applied == []
