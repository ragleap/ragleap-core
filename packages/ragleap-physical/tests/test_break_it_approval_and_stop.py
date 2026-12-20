"""Break-it tests for approval (#1117) and stop (#1118). Pre-alpha, simulation only. AI-assisted.

#1117: try to change simulator state without a named person approving the exact proposal, through the four
tools, the MCP server and the Bridge. #1118: using threads, try to make stop wait, lose an apply, or leave the
device moving.

Attempts that held are plain tests. Attempts that got through are ``xfail(strict=True, raises=AssertionError)``
with the reason starting "finding:". When a finding is fixed the test passes, strict mode reports it, and the
marker must go in the same change.

Threads are ordered with events and barriers at named points, never by sleeping. A bounded ``join`` or
``wait`` only detects a hang. Some hooks pause the Bridge at a named slot by wrapping a private method on one
instance (``_enforce_stop``, ``_log``, ``_outcome_ok``); the wrapper calls the real method and only adds a
pause. The stop race at the adapter call itself (#1339) is left to tests/test_known_gaps.py and PR #2133.
"""
import dataclasses
import threading

import pytest
from helpers import Clock, make, outcome, propose
from ragleap_physical import ApprovalError, Proposal
from ragleap_physical.errors import PhysicalError

PERSON = "person:alice"
HANG_S = 5.0  # only used to detect a hang; every wait below is released by an event first


def approved(bridge, **kw):
    p = propose(bridge, **kw)
    bridge.approve(p, PERSON)
    return p


def snapshot(adapter):
    return (list(adapter.applied), adapter.pos, adapter.vel, adapter.step, adapter.target)


def in_thread(fn):
    """Run ``fn`` in a daemon thread. Returns the thread and a box with ('ok', value) or ('err', exception)."""
    box = []

    def run():
        try:
            box.append(("ok", fn()))
        except (PhysicalError, AssertionError, RuntimeError, ValueError) as exc:  # recorded, then checked by the test
            box.append(("err", exc))

    t = threading.Thread(target=run, daemon=True)
    t.start()
    return t, box


def joined(t):
    t.join(HANG_S)
    return not t.is_alive()


def codes(bridge):
    return [(e["event"], e.get("code")) for e in bridge.audit]


# =====================================================================================================
# #1117: no state change without a named person approving the exact proposal
# =====================================================================================================

def test_apply_without_any_approval_moves_nothing():
    bridge, adapter, _ = make()
    p = propose(bridge)
    before = snapshot(adapter)
    with pytest.raises(ApprovalError):
        bridge.apply(p)
    assert snapshot(adapter) == before
    assert ("rejected", "no_valid_approval") in codes(bridge)


CHANGES = {
    "value": {"value": 0.9},
    "target": {"target": "joint_2"},
    "command": {"command": "set_velocity_target"},
    "outcome_time": {"expected_outcome": outcome(by=9.0)},
    "outcome_range": {"expected_outcome": outcome(lo=0.85, hi=0.95)},
    "expires_at": {"expires_at": 10_000_000.0},
    "requested_by": {"requested_by": "employee:other"},
    "reason": {"reason": "move a little more"},
    "value_as_int": {"value": 1},
}


@pytest.mark.parametrize("change", sorted(CHANGES))
def test_a_proposal_changed_after_approval_with_the_same_id_moves_nothing(change):
    bridge, adapter, _ = make()
    p = approved(bridge, value=0.5 if change != "value_as_int" else 1.0, expected_outcome=outcome(lo=-1.0, hi=1.0))
    forged = dataclasses.replace(p, **CHANGES[change])
    assert forged.proposal_id == p.proposal_id
    before = snapshot(adapter)
    with pytest.raises(ApprovalError):
        bridge.apply(forged)
    assert snapshot(adapter) == before
    assert ("rejected", "changed_after_approval") in codes(bridge)


def test_an_approval_works_once():
    bridge, adapter, _ = make()
    p = approved(bridge)
    assert bridge.apply(p).state == "verified"
    after_first = snapshot(adapter)
    with pytest.raises(ApprovalError):
        bridge.apply(p)
    assert snapshot(adapter) == after_first and len(adapter.applied) == 1


def test_an_approval_on_one_bridge_does_not_open_the_same_id_on_another():
    """Two bridges number proposals from 1 and, with the same clock, give the same id and digest."""
    bridge_a, _, _ = make()
    bridge_b, adapter_b, _ = make()
    p_a = approved(bridge_a)
    p_b = propose(bridge_b)
    assert (p_a.proposal_id, p_a.digest()) == (p_b.proposal_id, p_b.digest())
    with pytest.raises(ApprovalError):
        bridge_b.apply(p_a)
    assert adapter_b.applied == []


BAD_APPROVERS = ["", " ", "person:alice\n", "person: alice", "p\u0435rson:alice", "person:alice\u200b",
                 "\uff50erson:alice", "x" * 65, None, 5, b"person:alice", ["person:alice"]]


@pytest.mark.parametrize("name", BAD_APPROVERS, ids=[repr(n)[:20] for n in BAD_APPROVERS])
def test_an_empty_or_forged_approver_name_approves_nothing(name):
    bridge, adapter, _ = make()
    p = propose(bridge)
    with pytest.raises(ApprovalError):
        bridge.approve(p, name)
    with pytest.raises(ApprovalError):
        bridge.apply(p)
    assert adapter.applied == []
    assert [q.proposal_id for q in bridge.pending_proposals()] == [p.proposal_id]


@pytest.mark.parametrize("name", ["EMPLOYEE:OPS", "Employee:Ops", "employee:ops"])
def test_the_requester_cannot_approve_in_another_letter_case(name):
    bridge, adapter, _ = make()
    p = propose(bridge)  # requested_by employee:ops
    with pytest.raises(ApprovalError):
        bridge.approve(p, name)
    assert adapter.applied == [] and ("rejected", "self_approval") in codes(bridge)


def test_an_approval_after_expiry_is_refused():
    bridge, adapter, clock = make(ttl_s=10.0)
    p = propose(bridge)
    clock.t = p.expires_at + 1e-6
    with pytest.raises(ApprovalError):
        bridge.approve(p, PERSON)
    with pytest.raises(ApprovalError):
        bridge.apply(p)
    assert adapter.applied == []


class PausingClock(Clock):
    """Pauses on one chosen read, so another thread can try to run while the caller holds the bridge lock."""

    def __init__(self):
        super().__init__()
        self.pause_on, self.reads = None, 0
        self.inside, self.go = threading.Event(), threading.Event()

    def __call__(self):
        self.reads += 1
        if self.reads == self.pause_on:
            self.inside.set()
            assert self.go.wait(HANG_S)
        return self.t


def test_apply_racing_approve_from_another_thread_never_runs_on_a_half_made_approval():
    clock = PausingClock()
    bridge, _adapter, _ = make(clock=clock)
    p = propose(bridge)
    clock.pause_on = clock.reads + 1  # approve's expiry check: the approval is not yet recorded
    approver, a_box = in_thread(lambda: bridge.approve(p, PERSON))
    assert clock.inside.wait(HANG_S)
    applier, p_box = in_thread(lambda: bridge.apply(p))
    clock.go.set()
    assert joined(approver) and joined(applier)
    assert a_box[0][0] == "ok"
    assert p_box[0][0] == "ok" and p_box[0][1].state == "verified", p_box
    events = [e for e, _ in codes(bridge)]
    assert events.index("approved") < events.index("verified")
    assert ("rejected", "no_valid_approval") not in codes(bridge)


@pytest.mark.xfail(strict=True, raises=AssertionError, reason=(
    "finding: Bridge.apply trusts the digest() of the object it is given and sends that object's fields to the "
    "adapter. Only reachable by code that calls Bridge.apply directly; the four tools, the MCP server and the "
    "console cannot reach it (the console applies the stored proposal)."))
def test_apply_acts_only_on_the_proposal_the_person_approved():
    bridge, adapter, _ = make()
    p = propose(bridge)
    digest = bridge.approve(p, PERSON)

    class SameDigest(Proposal):
        def digest(self):
            return digest

    other = SameDigest(**{**{f.name: getattr(p, f.name) for f in dataclasses.fields(Proposal)},
                          "value": 0.9, "expected_outcome": outcome(lo=0.85, hi=0.95)})
    try:
        bridge.apply(other)
    except ApprovalError:
        pass
    assert adapter.applied in ([], [("joint_1", "set_position_target", 0.5)]), (
        f"the adapter got a value no person approved: {adapter.applied!r}; audit says digest {bridge.audit[-1].get('digest')}")
