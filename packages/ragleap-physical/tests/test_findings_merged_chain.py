"""Cross-change tests on main for the four merged stop and audit changes: #2133 (adapter refuses commands), #2216 (failed record),
#2229 (ledgered proposal) and #2230 (a stop during clear_stop is kept). """
import threading

import pytest
from helpers import BASE, Clock, make, propose
from test_break_it_approval_and_stop import HANG_S, PERSON, AdvanceRaises, Gate, approved, codes, in_thread, joined

from ragleap_physical import Bridge, Capability, Envelope, SafetyStop
from ragleap_physical.adapters import FakeJointAdapter


class RefuseRaises(Gate):
    def refuse_commands(self):
        raise RuntimeError("refusal failed")


def test_after_a_stop_overlaps_clear_stop_the_adapter_itself_still_refuses_a_command():
    # defence in depth: the bridge is stopped AND the adapter would refuse a command sent around the bridge
    adapter = Gate("clear_stop")
    bridge, _, _ = make(adapter=adapter)
    bridge.stop()
    clearer, _ = in_thread(bridge.clear_stop)
    try:
        assert adapter.inside.wait(HANG_S)
        stopper, _ = in_thread(bridge.stop)
        assert joined(stopper)
    finally:
        adapter.go.set()
    assert joined(clearer)
    assert bridge._stop_flag.is_set() and adapter.stopped
    with pytest.raises(ValueError):
        adapter.apply("joint_1", "set_position_target", 0.1)
    assert adapter.applied == []


def test_a_stop_that_lands_during_an_apply_whose_adapter_cannot_refuse_still_ends_stopped_and_named():
    adapter = RefuseRaises("advance")
    bridge, _, _ = make(adapter=adapter)
    p = approved(bridge)
    worker, box = in_thread(lambda: bridge.apply(p))
    try:
        assert adapter.inside.wait(HANG_S)
        stopper, sbox = in_thread(bridge.stop)
        assert joined(stopper) and sbox[0][0] == "ok"
    finally:
        adapter.go.set()
    assert joined(worker)
    assert adapter.stopped and bridge._stop_flag.is_set()
    assert ("refuse_commands_failed", None) in codes(bridge)
    assert any(e["event"] == "rejected" and e.get("proposal_id") == p.proposal_id for e in bridge.audit)


def test_a_sink_that_calls_stop_while_the_failed_record_is_written_neither_deadlocks_nor_loses_the_hold():
    adapter = AdvanceRaises()
    holder = []

    def sink(rec):
        if rec["event"] == "failed":
            holder[0].stop()          # same thread, inside _log: the bridge lock is re-entrant

    bridge = Bridge(adapter, Envelope(BASE), org_id="org_demo", max_capability=Capability.CONTROL, clock=Clock(), audit_sink=sink)
    holder.append(bridge)
    p = approved(bridge)
    worker, box = in_thread(lambda: bridge.apply(p))
    assert joined(worker), "deadlock"
    assert box[0][0] == "err" and isinstance(box[0][1], RuntimeError)
    assert adapter.stopped and bridge._stop_flag.is_set()


def test_an_approval_is_not_reused_after_a_failed_apply_and_a_clear():
    adapter = AdvanceRaises()
    bridge, _, _ = make(adapter=adapter)
    p = approved(bridge)
    with pytest.raises(RuntimeError):
        bridge.apply(p)
    bridge.clear_stop()
    adapter_ok = FakeJointAdapter()
    with pytest.raises(Exception):
        bridge.apply(p)            # one approval, one use: it must not apply a second time
    assert adapter.applied == [("joint_1", "set_position_target", 0.5)] or adapter.applied == []


def test_the_ledgered_copy_is_used_after_a_stop_and_clear_revoked_and_the_proposal_was_approved_again():
    bridge, adapter, _ = make()
    p = approved(bridge)
    bridge.stop()
    bridge.clear_stop()
    with pytest.raises(Exception):
        bridge.apply(p)            # revoked by the stop
    bridge.approve(p, PERSON)
    assert bridge.apply(p).state == "verified" and len(adapter.applied) == 1


class NoRefuse(Gate):
    refuse_commands = None      # a duck-typed adapter that predates refuse_commands()


def test_a_busy_stop_with_an_adapter_that_has_no_refuse_commands_logs_no_failure():
    adapter = NoRefuse("advance")
    bridge, _, _ = make(adapter=adapter)
    p = approved(bridge)
    worker, _ = in_thread(lambda: bridge.apply(p))
    try:
        assert adapter.inside.wait(HANG_S)
        stopper, sbox = in_thread(bridge.stop)
        assert joined(stopper) and sbox[0][0] == "ok"
    finally:
        adapter.go.set()
    assert joined(worker)
    assert adapter.stopped and bridge._stop_flag.is_set()
    assert ("refuse_commands_failed", None) not in codes(bridge), "a missing refuse_commands() was reported as a failed one"
