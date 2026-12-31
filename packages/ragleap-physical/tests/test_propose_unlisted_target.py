"""propose() refuses a target that the adapter does not list, before anyone can approve it. Simulation only."""
import pytest

from helpers import make, propose
from ragleap_physical.adapters.fake import FakeJointAdapter
from ragleap_physical.errors import EnvelopeViolation


class ListsNothing(FakeJointAdapter):
    def targets(self):
        return []


class CannotSay(FakeJointAdapter):
    def targets(self):
        return None


def test_propose_refuses_a_target_the_adapter_does_not_list():
    bridge, adapter, _ = make(adapter=ListsNothing())
    with pytest.raises(EnvelopeViolation) as refused:
        propose(bridge)
    assert refused.value.code == "unknown_target"
    assert not bridge._ledger and not adapter.stopped


def test_an_adapter_that_cannot_say_still_takes_a_proposal():
    bridge, _, _ = make(adapter=CannotSay())
    assert propose(bridge).target == "joint_1"
