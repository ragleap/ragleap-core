"""Break tests for the two fixes of #2184 (PRs 2187 and 2216): an apply ended by an adapter error must be named in the
audit, and the adapter must still be held when the audit sink raises.

The sink is code the operator supplies, so it can fail at any time. Bridge._log() appends the record and then calls the
sink without catching anything, so a raising sink turns every _log() call into a possible exception: any _log() that
comes before the hold can keep the adapter from being held.
"""
import pytest
from helpers import BASE, Clock, outcome, propose
from test_break_it_approval_and_stop import PERSON, AdvanceRaises, codes

from ragleap_physical import Bridge, Capability, Envelope
from ragleap_physical.adapters import FakeJointAdapter
from ragleap_physical.errors import EnvelopeViolation


class Sink:
    def __init__(self, adapter):
        self.adapter, self.records, self.armed, self.raise_on = adapter, [], False, None

    def __call__(self, rec):
        self.records.append((rec["event"], self.adapter.stopped))
        if self.armed and (self.raise_on is None or rec["event"] in self.raise_on):
            raise RuntimeError("audit sink is down")


def build(adapter):
    sink = Sink(adapter)
    bridge = Bridge(adapter, Envelope(BASE), org_id="org_demo", max_capability=Capability.CONTROL, clock=Clock(), audit_sink=sink)
    return bridge, sink


def approved_p(bridge):
    p = propose(bridge)
    bridge.approve(p, PERSON)
    return p


class DryRunRaises(FakeJointAdapter):
    def dry_run(self, *a, **kw):
        raise RuntimeError("adapter fault in the dry run")


class NoProgress(FakeJointAdapter):
    """advance() returns without moving: the run ends with an envelope violation after the command was sent."""

    def advance(self, *a, **kw):
        return False


def failed_records(bridge, p):
    return [e for e in bridge.audit if e["event"] == "failed" and e.get("proposal_id") == p.proposal_id]


def test_the_failed_record_names_the_proposal_and_the_error_type():
    bridge, _ = build(AdvanceRaises())
    p = approved_p(bridge)
    with pytest.raises(RuntimeError):
        bridge.apply(p)
    records = failed_records(bridge, p)
    assert len(records) == 1 and records[0]["code"] == "RuntimeError" and records[0]["digest"] == p.digest()


def test_the_failed_record_is_logged_once_and_the_normal_failed_outcome_is_not_confused_with_it():
    bridge, _ = build(AdvanceRaises())
    p = approved_p(bridge)
    with pytest.raises(RuntimeError):
        bridge.apply(p)
    assert [e["event"] for e in bridge.audit].count("failed") == 1


def test_the_failed_record_says_whether_the_command_was_sent_actuated():
    for adapter, actuated in ((AdvanceRaises(), True), (DryRunRaises(), False)):
        bridge, _ = build(adapter)
        p = approved_p(bridge)
        with pytest.raises(RuntimeError):
            bridge.apply(p)
        rec = failed_records(bridge, p)[0]
        assert rec["actuated"] is actuated, (type(adapter).__name__, rec)


def test_a_dry_run_error_before_the_command_is_named_and_holds_the_adapter():
    adapter = DryRunRaises()
    bridge, _ = build(adapter)
    p = approved_p(bridge)
    with pytest.raises(RuntimeError):
        bridge.apply(p)
    assert failed_records(bridge, p) and adapter.stopped and adapter.applied == []


def test_the_failed_record_reaches_the_sink_after_the_adapter_is_held__sink_sees_the_adapter_held():
    adapter = AdvanceRaises()
    bridge, sink = build(adapter)
    p = approved_p(bridge)
    with pytest.raises(RuntimeError):
        bridge.apply(p)
    seen = dict(sink.records)
    assert seen["failed"] is True, f"the sink saw the failed record while the adapter was not yet held: {sink.records!r}"


def test_the_adapter_is_held_when_the_sink_raises_on_the_failed_record():
    adapter = AdvanceRaises()
    bridge, sink = build(adapter)
    p = approved_p(bridge)
    sink.armed, sink.raise_on = True, {"failed"}
    with pytest.raises(Exception):
        bridge.apply(p)
    assert adapter.stopped, f"the adapter was never stopped; audit {codes(bridge)[-5:]!r}"
    assert bridge._stop_flag.is_set()
    assert failed_records(bridge, p), "the record is in the in-memory audit even though the sink raised"


def test_the_adapter_is_held_when_the_sink_raises_on_every_event_after_the_approval():
    adapter = AdvanceRaises()
    bridge, sink = build(adapter)
    p = approved_p(bridge)
    sink.armed = True
    with pytest.raises(Exception):
        bridge.apply(p)
    assert adapter.stopped and bridge._stop_flag.is_set()


def test_the_bridge_stays_stopped_when_both_the_adapter_stop_and_the_sink_fail():
    class StopFails(AdvanceRaises):
        def stop(self):
            raise RuntimeError("adapter fault during stop")

    adapter = StopFails()
    bridge, sink = build(adapter)
    p = approved_p(bridge)
    sink.armed, sink.raise_on = True, {"failed"}
    with pytest.raises(Exception):
        bridge.apply(p)
    assert bridge._stop_flag.is_set()
    assert failed_records(bridge, p)


def test_rejected_record_precedes_the_hold_after_an_envelope_violation():
    # Regression: the EnvelopeViolation branch logged "rejected" BEFORE _safe_stop(), so a sink
    # that raises on that record leaves the adapter running although the command was sent
    adapter = NoProgress()
    bridge, sink = build(adapter)
    p = approved_p(bridge)
    sink.armed, sink.raise_on = True, {"rejected"}
    with pytest.raises(Exception) as caught:
        bridge.apply(p)
    assert adapter.stopped, f"the adapter was not stopped after the violation ({caught.value!r}); audit {codes(bridge)[-4:]!r}"


def test_an_envelope_violation_after_the_command_still_holds_and_records_with_a_healthy_sink():
    adapter = NoProgress()
    bridge, _ = build(adapter)
    p = approved_p(bridge)
    with pytest.raises(EnvelopeViolation):
        bridge.apply(p)
    assert adapter.stopped and ("rejected", "no_progress") in codes(bridge)
