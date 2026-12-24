"""Known gap: four adapters refuse a Bridge step budget above their own limit of 100000. Simulation only."""
import pytest
from helpers import cfg, make

from ragleap_physical import ExpectedOutcome
from ragleap_physical.adapters.backlash_compliance import FakeBacklashComplianceAxisAdapter
from ragleap_physical.adapters.geared_joint import FakeGearedJointAdapter
from ragleap_physical.adapters.gripper import FakeGripperAdapter
from ragleap_physical.adapters.hydraulic import FakeHydraulicRotaryActuatorAdapter

CASES = [(FakeGearedJointAdapter, "joint_1", 0.3), (FakeHydraulicRotaryActuatorAdapter, "joint_1", 0.3),
         (FakeBacklashComplianceAxisAdapter, "joint_1", 0.3), (FakeGripperAdapter, "gripper_1", 0.5)]


@pytest.mark.xfail(strict=True, raises=ValueError, reason="gap: issue 2321")
@pytest.mark.parametrize("cls, target, value", CASES, ids=[c[0].__name__ for c in CASES])
def test_a_large_step_budget_can_be_applied(cls, target, value):
    config = cfg(episode={"max_sim_time_s": 60, "max_steps": 100_001})
    config["targets"] = {target: {"pos_min": -1.0, "pos_max": 1.0, "vel_max": 1e6, "force_max": 1e9}}
    bridge, _, _ = make(config=config, adapter=cls())
    outcome = ExpectedOutcome(target, "pos", -1.0, 1.0, "rad", 1.0)
    proposal = bridge.propose(requested_by="employee:ops", target=target, command="set_position_target", value=value,
                              unit="rad", expected_outcome=outcome, reason="large step budget")
    bridge.approve(proposal, "person:alice")
    assert bridge.apply(proposal).state == "verified"
