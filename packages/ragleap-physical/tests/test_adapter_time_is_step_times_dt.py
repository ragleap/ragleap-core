"""The geared-joint, hydraulic, backlash and gripper adapters keep simulated time as step * dt.

A running sum (t += dt) drifts from step * dt, and on a long run with a small time step the Bridge read that drift as "no progress":
the Bridge asks for one more slice because the time is a few 1e-11 short of the target, while the adapter's own tolerance (1e-9)
says it is there. The one-joint adapter always computed step * dt and was not affected. Simulation only.
"""
import pytest
from helpers import cfg, make

from ragleap_physical import ExpectedOutcome
from ragleap_physical.adapters.backlash_compliance import FakeBacklashComplianceAxisAdapter
from ragleap_physical.adapters.geared_joint import FakeGearedJointAdapter
from ragleap_physical.adapters.gripper import FakeGripperAdapter
from ragleap_physical.adapters.hydraulic import FakeHydraulicRotaryActuatorAdapter

CASES = [(FakeGearedJointAdapter, "joint_1", 0.3), (FakeHydraulicRotaryActuatorAdapter, "joint_1", 0.3),
         (FakeBacklashComplianceAxisAdapter, "joint_1", 0.3), (FakeGripperAdapter, "gripper_1", 0.5)]
IDS = [c[0].__name__ for c in CASES]


@pytest.mark.parametrize("cls, target, value", CASES, ids=IDS)
def test_simulated_time_is_step_times_dt_exactly(cls, target, value):
    adapter = cls(dt_s=0.001)
    adapter.advance(50.0, 100000)
    assert adapter.step == 50000 and adapter.t == adapter.step * 0.001


@pytest.mark.parametrize("cls, target, value", CASES, ids=IDS)
@pytest.mark.parametrize("dt, horizon", [(0.001, 50.0), (0.0001, 8.0)])
def test_a_long_run_with_a_small_time_step_is_applied_not_reported_as_no_progress(cls, target, value, dt, horizon):
    config = cfg(episode={"max_sim_time_s": 100000, "max_steps": 10 ** 9})
    config["targets"] = {target: {"pos_min": -1.0, "pos_max": 1.0, "vel_max": 1e6, "force_max": 1e9}}
    bridge, _, _ = make(config=config, adapter=cls(dt_s=dt))
    outcome = ExpectedOutcome(target, "pos", -1.0, 1.0, "rad", horizon)
    proposal = bridge.propose(requested_by="employee:ops", target=target, command="set_position_target", value=value,
                              unit="rad", expected_outcome=outcome, reason="long run, small time step")
    bridge.approve(proposal, "person:alice")
    assert bridge.apply(proposal).state == "verified"
