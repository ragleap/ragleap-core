"""What holds when the audit sink raises around stops and approvals. Simulation only."""
import pytest
from helpers import BASE, Clock, propose
from test_break_it_approval_and_stop import PERSON, approved
from test_console import Running, call
from test_stop_clear_overtaken import StopDuringClear

from ragleap_physical import Bridge, Capability, Envelope
from ragleap_physical.adapters import FakeJointAdapter
from ragleap_physical.errors import PhysicalError


def build(event, adapter=None):
    adapter, armed = adapter or FakeJointAdapter(), [False]

    def sink(record):
        if armed[0] and record["event"] == event:
            raise RuntimeError("audit sink is down")

    bridge = Bridge(adapter, Envelope(BASE), org_id="org_demo", max_capability=Capability.CONTROL, clock=Clock(),
                    audit_sink=sink)
    return bridge, adapter, armed


def test_every_earlier_approval_is_revoked_even_when_the_sink_raises_during_clear_stop():
    bridge, adapter, armed = build("approval_revoked_by_stop")
    first, second = approved(bridge), approved(bridge)
    bridge.stop()
    armed[0] = True
    with pytest.raises(RuntimeError):
        bridge.clear_stop()
    states = [bridge._ledger[p.proposal_id]["state"] for p in (first, second)]
    assert "approved" not in states, states


def test_no_command_approved_before_the_stop_reaches_the_adapter_after_such_a_clear():
    bridge, adapter, armed = build("approval_revoked_by_stop")
    proposals = approved(bridge), approved(bridge)
    bridge.stop()
    armed[0] = True
    with pytest.raises(RuntimeError):
        bridge.clear_stop()
    armed[0] = False
    for proposal in proposals:
        with pytest.raises(PhysicalError):
            bridge.apply(proposal)
    assert adapter.applied == []


def test_an_apply_whose_success_record_cannot_be_written_ends_failed_and_stopped():
    bridge, adapter, armed = build("verified")
    proposal = approved(bridge)
    armed[0] = True
    with pytest.raises(RuntimeError):
        bridge.apply(proposal)
    assert len(adapter.applied) == 1 and adapter.stopped
    assert bridge._ledger[proposal.proposal_id]["state"] == "failed"


def test_the_console_reports_a_stop_that_took_effect():
    bridge, adapter, armed = build("safe_stop")
    armed[0] = True
    with Running(bridge) as console:
        status, body = call(console.base, "/v1/stop", {})
    assert adapter.stopped
    assert status == 200 and body == {"stopped": True, "audit_recorded": False}


def test_the_console_reports_a_clear_that_took_effect():
    bridge, adapter, armed = build("stop_cleared")
    bridge.stop()
    armed[0] = True
    with Running(bridge) as console:
        status, body = call(console.base, "/v1/clear-stop", {})
    assert not adapter.stopped
    assert status == 200 and body == {"stopped": False, "audit_recorded": False}


def test_an_approval_that_returned_an_error_does_not_stand():
    bridge, adapter, armed = build("approved")
    proposal = propose(bridge)
    armed[0] = True
    with pytest.raises(RuntimeError):
        bridge.approve(proposal, PERSON)
    assert bridge._ledger[proposal.proposal_id]["state"] != "approved"


def test_a_withdrawn_approval_is_recorded_as_withdrawn():
    bridge, _adapter, armed = build("approved")
    proposal = propose(bridge)
    armed[0] = True
    with pytest.raises(RuntimeError):
        bridge.approve(proposal, PERSON)
    assert [r["event"] for r in bridge.audit][-2:] == ["approved", "approval_withdrawn"]
    armed[0] = False
    with pytest.raises(PhysicalError):
        bridge.apply(proposal)


class StopBreaks(FakeJointAdapter):
    def stop(self):
        raise RuntimeError("adapter fault")


@pytest.mark.parametrize("sink_also_fails", [False, True], ids=["adapter_only", "adapter_and_sink"])
def test_the_console_does_not_claim_a_stop_when_the_adapter_failed(sink_also_fails):
    def sink(record):
        if sink_also_fails and record["event"] == "safe_stop":
            raise RuntimeError("audit sink is down")

    bridge = Bridge(StopBreaks(), Envelope(BASE), org_id="org_demo", max_capability=Capability.CONTROL, clock=Clock(),
                    audit_sink=sink)
    with Running(bridge) as console:
        status, _ = call(console.base, "/v1/stop", {})
    assert status == 500


@pytest.mark.parametrize("sink_fails, missing", [(False, {}), (True, {"audit_recorded": False})],
                         ids=["working_sink", "failing_sink"])
def test_the_console_answers_still_stopped_when_a_new_stop_overtook_the_clear(sink_fails, missing):
    bridge, adapter, armed = build("stop_clear_overtaken", adapter=StopDuringClear())
    bridge.stop()
    adapter.bridge = bridge
    armed[0] = sink_fails
    with Running(bridge) as console:
        status, body = call(console.base, "/v1/clear-stop", {})
    assert adapter.stopped and bridge._stop_flag.is_set()
    assert status == 409, body
    message = body["error"].pop("message")
    assert isinstance(message, str) and message
    assert body == {"error": {"code": "still_stopped"}, "stopped": True, **missing}


class ClearBreaks(StopDuringClear):
    """Once ``fails`` names a call, that adapter call raises. A failing stop is the one that holds the adapter again after the clear."""

    fails = None

    def stop(self):
        if self.fails == "stop":
            raise RuntimeError("adapter fault")
        super().stop()

    def clear_stop(self):
        super().clear_stop()
        if self.fails == "clear_stop":
            raise RuntimeError("adapter fault")


@pytest.mark.parametrize("fails, sink_fails", [("clear_stop", False), ("stop", False), ("stop", True)],
                         ids=["the_clear_fails", "holding_again_fails", "holding_again_and_sink_fail"])
def test_an_overtaken_clear_stays_an_error_when_the_adapter_failed(fails, sink_fails):
    bridge, adapter, armed = build("stop_clear_overtaken", adapter=ClearBreaks())
    bridge.stop()
    adapter.bridge, adapter.fails, armed[0] = bridge, fails, sink_fails
    with Running(bridge) as console:
        status, body = call(console.base, "/v1/clear-stop", {})
    assert status == 500 and body["error"]["code"] == "internal"
    assert bridge._stop_flag.is_set()


def test_a_stop_and_a_clear_with_no_race_are_answered_with_200():
    bridge, adapter, _ = build(None)
    with Running(bridge) as console:
        for _ in range(2):  # a stop that is already in force is answered in the same way
            assert call(console.base, "/v1/stop", {}) == (200, {"stopped": True})
        assert call(console.base, "/v1/clear-stop", {}) == (200, {"stopped": False})
    assert not adapter.stopped
