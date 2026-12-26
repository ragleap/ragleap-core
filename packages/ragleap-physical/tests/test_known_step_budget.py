"""Bridge episode budgets and bounded simulator calls (issue #2321)."""
import pytest
from helpers import cfg, make

from ragleap_physical import EnvelopeViolation, ExpectedOutcome
from ragleap_physical.adapters.backlash_compliance import FakeBacklashComplianceAxisAdapter
from ragleap_physical.adapters.geared_joint import FakeGearedJointAdapter
from ragleap_physical.adapters.gripper import FakeGripperAdapter
from ragleap_physical.adapters.hydraulic import FakeHydraulicRotaryActuatorAdapter

CASES = [(FakeGearedJointAdapter, "joint_1", 0.3), (FakeHydraulicRotaryActuatorAdapter, "joint_1", 0.3),
         (FakeBacklashComplianceAxisAdapter, "joint_1", 0.3), (FakeGripperAdapter, "gripper_1", 0.5)]


@pytest.mark.parametrize("cls, target, value", CASES, ids=[c[0].__name__ for c in CASES])
@pytest.mark.parametrize("budget", [100_001, 10 ** 100])
def test_a_large_step_budget_can_be_applied(cls, target, value, budget):
    config = cfg(episode={"max_sim_time_s": 60, "max_steps": budget})
    config["targets"] = {target: {"pos_min": -1.0, "pos_max": 1.0, "vel_max": 1e6, "force_max": 1e9}}
    bridge, _, _ = make(config=config, adapter=cls())
    outcome = ExpectedOutcome(target, "pos", -1.0, 1.0, "rad", 1.0)
    proposal = bridge.propose(requested_by="employee:ops", target=target, command="set_position_target", value=value,
                              unit="rad", expected_outcome=outcome, reason="large step budget")
    bridge.approve(proposal, "person:alice")
    result = bridge.apply(proposal)
    assert result.state == "verified"
    assert result.final_observation.sim_time_s >= 1.0 - 1e-12
    assert result.final_observation.step <= budget


def test_incomplete_capped_prediction_is_rejected_before_apply():
    adapter = FakeGearedJointAdapter(dt_s=0.00001)
    config = cfg(episode={"max_sim_time_s": 60, "max_steps": 200_000})
    config["targets"]["joint_1"]["vel_max"] = 1e6
    config["targets"]["joint_1"]["force_max"] = 1e9
    bridge, _, _ = make(config=config, adapter=adapter)
    expected = ExpectedOutcome("joint_1", "pos", -1.0, 1.0, "rad", 1.01)
    proposal = bridge.propose(requested_by="employee:ops", target="joint_1", command="set_position_target",
                              value=0.3, unit="rad", expected_outcome=expected, reason="bounded prediction")
    bridge.approve(proposal, "person:alice")
    before = adapter.observe_raw()
    # The envelope allows this many steps, but the single dry run cannot cover them.
    with pytest.raises(EnvelopeViolation) as error:
        bridge.apply(proposal)
    assert error.value.code == "max_steps"
    assert adapter.applied == []
    assert adapter.observe_raw() == before


@pytest.mark.parametrize("cls, target, value", CASES, ids=[c[0].__name__ for c in CASES])
def test_direct_over_cap_calls_are_still_refused(cls, target, value):
    adapter = cls()
    before = adapter.observe_raw()
    with pytest.raises(ValueError):
        adapter.dry_run(target, "set_position_target", value, 1.0, 100_001)
    with pytest.raises(ValueError):
        adapter.advance(1.0, 100_001)
    assert adapter.observe_raw() == before
