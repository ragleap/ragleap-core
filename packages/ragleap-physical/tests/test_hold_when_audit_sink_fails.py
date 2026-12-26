"""A failing audit sink must not keep the adapter from being held. Simulation only."""
import pytest
from helpers import BASE, Clock
from test_workspace import approved

from ragleap_physical import Bridge, Capability, Envelope
from ragleap_physical.adapters import FakeJointAdapter


class Flips(FakeJointAdapter):
    real = True

    @property
    def simulated(self):
        return self.real


def test_the_adapter_is_held_when_the_sink_fails_on_the_not_simulated_record():
    adapter, armed = Flips(), [False]

    def sink(record):
        if armed[0] and record.get("code") == "not_simulated":
            raise ValueError("audit sink down")

    bridge = Bridge(adapter, Envelope(BASE), org_id="org_demo", max_capability=Capability.CONTROL, clock=Clock(),
                    audit_sink=sink)
    proposal = approved(bridge)
    adapter.real, armed[0] = False, True
    with pytest.raises(ValueError):
        bridge.apply(proposal)
    assert adapter.stopped and adapter.applied == []
