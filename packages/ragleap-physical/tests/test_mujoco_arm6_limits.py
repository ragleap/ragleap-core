"""Each of the six joints of the simulated arm keeps its limit: a target past it is refused and nothing moves."""
import pytest
from test_mujoco_arm6 import JOINTS, build, propose

from ragleap_physical import EnvelopeViolation


@pytest.mark.parametrize("value", [2.9, -2.9], ids=["above", "below"])
@pytest.mark.parametrize("joint", JOINTS)
def test_a_target_past_a_joint_limit_is_refused_and_nothing_moves(joint, value):
    bridge, adapter = build()
    with pytest.raises(EnvelopeViolation):
        proposal = propose(bridge, joint, value, value - 0.01, value + 0.01)
        bridge.approve(proposal, "person:alice")
        bridge.apply(proposal)
    assert adapter.observe_raw()["step"] == 0
