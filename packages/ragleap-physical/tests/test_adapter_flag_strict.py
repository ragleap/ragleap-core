"""S13, strict: the Bridge accepts an adapter only if its `simulated` flag is exactly True, when it is built and again in apply (before the dry run and
just before the command reaches the adapter). Anything else, and a flag that cannot be read, is refused with CapabilityError. Simulation only."""
import pytest

from ragleap_physical import Bridge, Capability, CapabilityError, Envelope
from ragleap_physical.adapters import FakeJointAdapter

from helpers import BASE, Clock, propose

NOT_TRUE = [False, None, 0, 0.0, "", [], {}, (), "False", "no", "0", [0], 1, 2, 0.5, "simulated=False", "True", object()]
IDS = [str(i) for i in range(len(NOT_TRUE))]
NO_FLIP = object()  # None is a flag value to test, so it cannot also mean "do not flip"


class FlagJoint(FakeJointAdapter):
    """A joint that says whatever it is told about being simulated (or fails to say anything), and counts its dry runs."""

    def __init__(self, flag=True, flip_in_dry_run=NO_FLIP):
        super().__init__()
        self.flag, self.flip_in_dry_run, self.dry_runs = flag, flip_in_dry_run, 0

    @property
    def simulated(self):
        if isinstance(self.flag, BaseException):
            raise self.flag
        return self.flag

    def dry_run(self, *args, **kwargs):
        self.dry_runs += 1
        result = super().dry_run(*args, **kwargs)
        if self.flip_in_dry_run is not NO_FLIP:
            self.flag = self.flip_in_dry_run
        return result


def new_bridge(adapter):
    return Bridge(adapter, Envelope(BASE), org_id="org_demo", max_capability=Capability.CONTROL, clock=Clock())


def approved(bridge):
    p = propose(bridge)
    bridge.approve(p, "person:alice")
    return p


def test_s13_the_flag_true_is_accepted():
    assert new_bridge(FlagJoint(True)).observe().simulated


@pytest.mark.parametrize("flag", NOT_TRUE, ids=IDS)
def test_s13_a_flag_that_is_not_exactly_true_is_refused_when_the_bridge_is_built(flag):
    with pytest.raises(CapabilityError):
        new_bridge(FlagJoint(flag))


@pytest.mark.parametrize("error", [RuntimeError("no answer"), AttributeError("no such attribute"), ValueError("bad")], ids=["runtime", "attribute", "value"])
def test_s13_a_flag_that_cannot_be_read_is_refused_when_the_bridge_is_built(error):
    with pytest.raises(CapabilityError):
        new_bridge(FlagJoint(error))


@pytest.mark.parametrize("flag", NOT_TRUE + [RuntimeError("no answer")], ids=IDS + ["error"])
def test_s13_a_flag_changed_after_the_bridge_was_built_refuses_the_apply_before_any_dry_run(flag):
    adapter = FlagJoint(True)
    b = new_bridge(adapter)
    p = approved(b)
    adapter.flag = flag
    with pytest.raises(CapabilityError):
        b.apply(p)
    assert adapter.applied == [] and adapter.dry_runs == 0
    assert adapter.stopped is True
    assert any(e["event"] == "rejected" and e.get("code") == "not_simulated" for e in b.audit)


@pytest.mark.parametrize("flag", [False, "False", 1, None], ids=["false", "text", "one", "none"])
def test_s13_a_flag_changed_during_the_dry_run_stops_the_command_before_it_reaches_the_adapter(flag):
    adapter = FlagJoint(True, flip_in_dry_run=flag)
    b = new_bridge(adapter)
    p = approved(b)
    with pytest.raises(CapabilityError):
        b.apply(p)
    assert adapter.dry_runs == 1 and adapter.applied == []
    assert adapter.stopped is True
