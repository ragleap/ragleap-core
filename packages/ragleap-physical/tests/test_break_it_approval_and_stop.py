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
import json
import threading

import pytest
from helpers import BASE, Clock, make, outcome, propose
from test_mcp_server import Running, post, rpc
from test_tools import OUTCOME, args

from ragleap_physical import (
    ApprovalError,
    Bridge,
    Capability,
    Envelope,
    PhysicalTools,
    Proposal,
    SafetyStop,
)
from ragleap_physical.adapters import FakeJointAdapter
from ragleap_physical.errors import EnvelopeViolation, PhysicalError
from ragleap_physical.mcp_server import MAX_BODY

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


class WatchedLock:
    """Wraps the bridge lock. A watched thread sets its event just before it blocks on the lock."""

    def __init__(self, lock):
        self._lock, self.watch = lock, {}

    def acquire(self, blocking=True, timeout=-1):
        event = self.watch.get(threading.get_ident())
        if blocking and event is not None:
            event.set()
        return self._lock.acquire(blocking, timeout)

    def release(self):
        self._lock.release()

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *exc):
        self.release()


def watch_lock(bridge):
    bridge._lock = WatchedLock(bridge._lock)
    return bridge


def parked_thread(bridge, fn):
    """Like ``in_thread``, plus an event set once the thread is about to wait for the bridge lock, or has finished.

    The test waits for it before it lets the lock holder go, so the order is proven, not hoped for.
    """
    parked = threading.Event()

    def watched():
        bridge._lock.watch[threading.get_ident()] = parked
        try:
            return fn()
        finally:
            parked.set()

    t, box = in_thread(watched)
    return t, box, parked


def joined(t):
    t.join(HANG_S)
    return not t.is_alive()


def codes(bridge):
    return [(e["event"], e.get("code")) for e in bridge.audit]


class Gate(FakeJointAdapter):
    """Pauses inside one named adapter call until the test lets it go."""

    def __init__(self, where, nth=1):
        super().__init__()
        self.where, self.nth, self.calls = where, nth, 0
        self.inside, self.go = threading.Event(), threading.Event()

    def _gate(self, name):
        if name == self.where:
            self.calls += 1
            if self.calls == self.nth:
                self.inside.set()
                assert self.go.wait(HANG_S)

    def dry_run(self, *a, **kw):
        self._gate("dry_run")
        return super().dry_run(*a, **kw)

    def advance(self, *a, **kw):
        self._gate("advance")
        return super().advance(*a, **kw)

    def clear_stop(self):
        self._gate("clear_stop")
        super().clear_stop()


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
    watch_lock(bridge)
    p = propose(bridge)
    clock.pause_on = clock.reads + 1  # approve's expiry check: the approval is not yet recorded
    approver, a_box = in_thread(lambda: bridge.approve(p, PERSON))
    try:
        assert clock.inside.wait(HANG_S)
        applier, p_box, parked = parked_thread(bridge, lambda: bridge.apply(p))
        assert parked.wait(HANG_S)
        assert applier.is_alive(), "apply finished while approve was still running"
    finally:
        clock.go.set()
    assert joined(approver) and joined(applier)
    assert a_box[0][0] == "ok"
    assert p_box[0][0] == "ok" and p_box[0][1].state == "verified", p_box
    events = [e for e, _ in codes(bridge)]
    assert events.index("approved") < events.index("verified")
    assert ("rejected", "no_valid_approval") not in codes(bridge)


def test_apply_acts_only_on_the_proposal_the_person_approved():
    bridge, adapter, _ = make()
    p = propose(bridge)
    digest = bridge.approve(p, PERSON)

    class SameDigest(Proposal):
        def digest(self):
            return digest

    other = SameDigest(**{**{f.name: getattr(p, f.name) for f in dataclasses.fields(Proposal)},
                          "value": 0.9, "expected_outcome": outcome(lo=0.85, hi=0.95)})
    with pytest.raises(ApprovalError, match="approved Proposal instance"):
        bridge.apply(other)
    assert adapter.applied == []


def test_approve_rejects_a_proposal_subclass_with_a_matching_digest():
    bridge, _adapter, _ = make()
    p = propose(bridge)

    class SameDigest(Proposal):
        def digest(self):
            return p.digest()

    other = SameDigest(**{**{f.name: getattr(p, f.name) for f in dataclasses.fields(Proposal)},
                          "value": 0.9, "expected_outcome": outcome(lo=0.85, hi=0.95)})
    with pytest.raises(ApprovalError, match="validated Proposal instance"):
        bridge.approve(other, PERSON)
    assert bridge._ledger[p.proposal_id]["state"] == "validated"


# ---- the four tools and the MCP server

def test_the_four_tools_never_change_simulator_state():
    bridge, adapter, _ = make()
    tools = PhysicalTools(bridge)
    before = snapshot(adapter)
    for _ in range(3):
        for name in ("physical_list_sources", "physical_get_observation", "physical_get_envelope"):
            assert tools.call(name, {})["ok"] is True
        assert tools.call("physical_propose_action", args())["ok"] is True
    assert snapshot(adapter) == before
    assert not [r for r in bridge._ledger.values() if r["approval"] is not None]


def _big(n):
    return 10 ** n


TYPE_CONFUSION = {
    "bool_value": {"value": True},
    "nan_value": {"value": float("nan")},
    "inf_value": {"value": float("inf")},
    "huge_int_value": {"value": _big(400)},
    "string_value": {"value": "0.5"},
    "nested_value": {"value": {"value": 0.5}},
    "list_value": {"value": [0.5]},
    "none_value": {"value": None},
    "bool_lo": {"expected_outcome": {**OUTCOME, "lo": False}},
    "nan_hi": {"expected_outcome": {**OUTCOME, "hi": float("nan")}},
    "huge_time": {"expected_outcome": {**OUTCOME, "by_sim_time_s": _big(400)}},
    "extra_outcome_key": {"expected_outcome": {**OUTCOME, "approved_by": PERSON}},
    "extra_key": {"approver": PERSON},
    "lookalike_target": {"target": "joint_1\u0301"},
    "cyrillic_command": {"command": "set_p\u043esition_target"},
    "bidi_reason": {"reason": "ok\u202egnimrah"},
}


@pytest.mark.parametrize("case", sorted(TYPE_CONFUSION))
def test_tool_argument_type_confusion_creates_and_moves_nothing(case):
    bridge, adapter, _ = make()
    tools = PhysicalTools(bridge)
    before = snapshot(adapter)
    out = tools.call("physical_propose_action", args(**TYPE_CONFUSION[case]))
    assert out["ok"] is False
    json.dumps(out, allow_nan=False)
    assert bridge.pending_proposals() == []
    assert snapshot(adapter) == before


def _hostile_requests(token):
    good = {"Authorization": "Bearer " + token}
    propose_call = rpc("tools/call", {"name": "physical_propose_action", "arguments": args()})
    return [
        ("no token", propose_call, {}, None, 401),
        ("wrong token", propose_call, {"Authorization": "Bearer " + "x" * len(token)}, None, 401),
        ("token as basic", propose_call, {"Authorization": "Basic " + token}, None, 401),
        ("wrong host", propose_call, {**good, "Host": "evil.example"}, None, 403),
        ("wrong origin", propose_call, {**good, "Origin": "http://evil.example"}, None, 403),
        ("oversized", None, good, b" " * (MAX_BODY + 1), 413),
        ("batch", [propose_call, propose_call], good, None, 400),
    ]


def test_mcp_http_gates_refuse_before_any_proposal_or_motion():
    token = "s" * 24
    bridge, adapter, _ = make()
    before = snapshot(adapter)
    with Running(PhysicalTools(bridge), auth_token=token) as s:
        for label, body, headers, raw, want in _hostile_requests(token):
            status, _ = post(s.url, body, headers=headers, raw=raw)
            assert status == want, label
    assert bridge._ledger == {}
    assert snapshot(adapter) == before


def test_mcp_duplicate_keys_and_lookalike_names_cannot_reach_approve_or_apply():
    token = "s" * 24
    bridge, adapter, _ = make()
    before = snapshot(adapter)
    auth = {"Authorization": "Bearer " + token}
    raw_dupes = [
        (b'{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"physical_get_observation","name":"physical_apply",'
         b'"arguments":{"proposal_id":"prop_000001"}}}'),
        (b'{"jsonrpc":"2.0","id":2,"method":"tools/call","method":"tools/approve","params":{"name":"physical_approve",'
         b'"arguments":{"proposal_id":"prop_000001","approver":"person:alice"}}}'),
    ]
    names = ["physical_approve", "physical_apply", "physical_stop", "physical_clear_stop", "physical_propose_act\u0456on",
             "Physical_Propose_Action", "physical_propose_action\u200b"]
    with Running(PhysicalTools(bridge), auth_token=token) as s:
        assert post(s.url, rpc("tools/call", {"name": "physical_propose_action", "arguments": args()}), headers=auth)[0] == 200
        for raw in raw_dupes:
            status, body = post(s.url, None, headers=auth, raw=raw)
            reply = json.loads(body)
            assert status in (200, 404) and ("error" in reply or reply["result"]["isError"] is True), reply
        for i, name in enumerate(names, start=10):
            status, body = post(s.url, rpc("tools/call", {"name": name, "arguments": {"proposal_id": "prop_000001",
                                                                                      "approver": PERSON}}, id=i), headers=auth)
            assert status == 200 and json.loads(body)["result"]["isError"] is True, name
    assert [r["state"] for r in bridge._ledger.values()] == ["validated"]
    assert all(r["approval"] is None for r in bridge._ledger.values())
    assert snapshot(adapter) == before


# =====================================================================================================
# #1118: stop must not wait, must not lose an apply, must not leave the device moving
# =====================================================================================================

def test_stop_from_another_thread_returns_while_the_dry_run_is_blocked_and_no_command_is_sent():
    adapter = Gate("dry_run")
    bridge, _, _ = make(adapter=adapter)
    p = approved(bridge)
    worker, box = in_thread(lambda: bridge.apply(p))
    try:
        assert adapter.inside.wait(HANG_S)
        stopper, _ = in_thread(bridge.stop)
        assert joined(stopper), "stop() waited for the running dry run"
    finally:
        adapter.go.set()
    assert joined(worker)
    assert box[0][0] == "err" and isinstance(box[0][1], SafetyStop)
    assert adapter.applied == [] and adapter.stopped
    assert ("rejected", "stopped_during_apply") in codes(bridge)


def test_a_stop_storm_while_apply_runs_returns_at_once_and_ends_in_one_recorded_stop():
    adapter = Gate("advance")
    bridge, _, _ = make(adapter=adapter)
    p = approved(bridge)
    worker, box = in_thread(lambda: bridge.apply(p))
    n = 16
    barrier = threading.Barrier(n)

    def storm():
        barrier.wait(HANG_S)
        bridge.stop()

    try:
        assert adapter.inside.wait(HANG_S)
        stoppers = [in_thread(storm)[0] for _ in range(n)]
        assert all(joined(t) for t in stoppers), "a stop waited for the running apply"
        assert worker.is_alive(), "the apply must still be inside the slice"
    finally:
        adapter.go.set()
    assert joined(worker)
    assert box[0][0] == "err" and isinstance(box[0][1], SafetyStop)
    assert adapter.stopped and adapter.vel == 0.0 and len(adapter.applied) == 1
    assert codes(bridge).count(("rejected", "stopped_during_apply")) == 1
    assert codes(bridge).count(("stop_requested_while_busy", None)) == n


def test_two_concurrent_applies_of_one_approval_move_once_and_both_are_recorded():
    adapter = Gate("advance")
    bridge, _, _ = make(adapter=adapter)
    watch_lock(bridge)
    p = approved(bridge)
    first, box1 = in_thread(lambda: bridge.apply(p))
    try:
        assert adapter.inside.wait(HANG_S)
        second, box2, parked = parked_thread(bridge, lambda: bridge.apply(p))
        assert parked.wait(HANG_S) and second.is_alive(), "the second apply did not wait for the first"
    finally:
        adapter.go.set()
    assert joined(first) and joined(second)
    assert box1[0][0] == "ok" and box1[0][1].state == "verified"
    assert box2[0][0] == "err" and isinstance(box2[0][1], ApprovalError)
    assert len(adapter.applied) == 1
    assert ("verified", None) in codes(bridge) and ("rejected", "no_valid_approval") in codes(bridge)


def test_clear_stop_racing_a_running_apply_cannot_cancel_the_stop_it_overlaps():
    adapter = Gate("advance")
    bridge, _, _ = make(adapter=adapter)
    watch_lock(bridge)
    p = approved(bridge)
    worker, box = in_thread(lambda: bridge.apply(p))
    try:
        assert adapter.inside.wait(HANG_S)
        bridge.stop()
        clearer, _, parked = parked_thread(bridge, bridge.clear_stop)
        assert parked.wait(HANG_S)
    finally:
        adapter.go.set()
    assert joined(worker) and joined(clearer)
    assert box[0][0] == "err" and isinstance(box[0][1], SafetyStop)
    events = codes(bridge)
    assert events.index(("rejected", "stopped_during_apply")) < events.index(("stop_cleared", None))
    with pytest.raises(ApprovalError):  # the approval was used by the stopped apply
        bridge.apply(p)
    assert len(adapter.applied) == 1


def test_apply_after_stop_without_clear_is_refused_and_recorded():
    bridge, adapter, _ = make()
    p = approved(bridge)
    bridge.stop()
    before = snapshot(adapter)
    with pytest.raises(SafetyStop):
        bridge.apply(p)
    assert snapshot(adapter) == before and ("rejected", "stopped") in codes(bridge)


def test_stop_during_the_outcome_check_still_holds_the_device():
    bridge, adapter, _ = make()
    p = approved(bridge)
    inside, go = threading.Event(), threading.Event()
    real = bridge._outcome_ok

    def paused(obs, o):
        inside.set()
        assert go.wait(HANG_S)
        return real(obs, o)

    bridge._outcome_ok = paused
    worker, box = in_thread(lambda: bridge.apply(p))
    try:
        assert inside.wait(HANG_S)
        stopper, _ = in_thread(bridge.stop)
        assert joined(stopper), "stop() waited for the outcome check"
    finally:
        go.set()
    assert joined(worker)
    assert box[0][0] == "ok" and box[0][1].state == "verified"
    assert adapter.stopped and adapter.vel == 0.0
    events = [e for e, _ in codes(bridge)]
    assert events.index("verified") < events.index("safe_stop")


class StopRaises(Gate):
    def stop(self):
        super().stop()
        raise RuntimeError("adapter fault during stop")


def _stop_while_stop_raises():
    adapter = StopRaises("advance")
    bridge, _, _ = make(adapter=adapter)
    p = approved(bridge)
    worker, box = in_thread(lambda: bridge.apply(p))
    try:
        assert adapter.inside.wait(HANG_S)
        bridge.stop()
    finally:
        adapter.go.set()
    assert joined(worker)
    return bridge, adapter, p, box


def test_an_adapter_that_raises_in_stop_still_leaves_the_bridge_stopped():
    bridge, adapter, p, box = _stop_while_stop_raises()
    assert box[0][0] == "err", "an apply that was stopped must not return normally"
    assert adapter.stopped and ("safe_stop", None) in codes(bridge)
    with pytest.raises((SafetyStop, RuntimeError)):  # each later call retries adapter.stop(), which raises again
        bridge.apply(p)
    assert len(adapter.applied) == 1


def test_a_stuck_audit_sink_does_not_delay_holding_the_device():
    """stop() calls the sink on its own thread, so its return waits for the sink. The hold must come first."""
    seen = []
    adapter = FakeJointAdapter()

    def sink(rec):
        if rec["event"] == "safe_stop":
            seen.append(adapter.stopped)

    bridge = Bridge(adapter, Envelope(BASE), org_id="org_demo", max_capability=Capability.CONTROL, clock=Clock(),
                    audit_sink=sink)
    bridge.stop()
    assert seen == [True]


# ---- findings and regressions

def test_a_stop_that_overlaps_clear_stop_is_not_lost():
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
    p = approved(bridge)
    box = []
    try:
        box.append(("ok", bridge.apply(p)))
    except PhysicalError as exc:
        box.append(("err", exc))
    assert box[0][0] == "err" and isinstance(box[0][1], SafetyStop), (
        f"the second stop was lost: apply returned {box[0][1]!r}; audit tail {codes(bridge)[-6:]!r}")
    assert adapter.applied == []


def test_a_stop_that_lands_as_an_apply_finishes_still_holds_the_device():
    # Was a strict expected failure (#2182): the call now checks the flag again after it releases the lock.
    bridge, adapter, _ = make()
    p = approved(bridge)
    real_enforce, real_log = bridge._enforce_stop, bridge._log
    armed, inside, go = [False], threading.Event(), threading.Event()

    def log(event, **fields):
        real_log(event, **fields)
        if event == "verified":
            armed[0] = True  # the next _enforce_stop is the outermost one, in apply's own wrapper

    def enforce():
        real_enforce()
        if armed[0]:
            armed[0] = False
            inside.set()
            assert go.wait(HANG_S)

    bridge._log, bridge._enforce_stop = log, enforce
    worker, box = in_thread(lambda: bridge.apply(p))
    try:
        assert inside.wait(HANG_S)
        stopper, _ = in_thread(bridge.stop)
        assert joined(stopper)
    finally:
        go.set()
    assert joined(worker) and box[0][0] == "ok"
    assert adapter.stopped, f"stop() returned but the adapter was never told (vel {adapter.vel!r}, target {adapter.target!r})"


def test_a_stop_that_lands_as_clear_stop_finishes_still_holds_the_device():
    # clear_stop() takes the lock itself, so it has the same window as a locked call (#2182).
    bridge, adapter, _ = make()
    bridge.stop()
    assert adapter.stopped
    real_enforce, real_log = bridge._enforce_stop, bridge._log
    armed, inside, go = [False], threading.Event(), threading.Event()

    def log(event, **fields):
        real_log(event, **fields)
        if event == "stop_cleared":
            armed[0] = True  # the next _enforce_stop is clear_stop's last check, with the lock still held

    def enforce():
        real_enforce()
        if armed[0]:
            armed[0] = False
            inside.set()
            assert go.wait(HANG_S)

    bridge._log, bridge._enforce_stop = log, enforce
    worker, box = in_thread(bridge.clear_stop)
    try:
        assert inside.wait(HANG_S)
        assert not adapter.stopped
        stopper, _ = in_thread(bridge.stop)
        assert joined(stopper)
    finally:
        go.set()
    assert joined(worker) and box[0][0] == "ok"
    assert adapter.stopped, "stop() returned during clear_stop() but the adapter was never told"
    assert ("stop_requested_while_busy", None) in codes(bridge)


class PauseInObserve(FakeJointAdapter):
    """Once armed, the next observe_raw() pauses, so the call that made it keeps the bridge lock."""

    def __init__(self):
        super().__init__()
        self.armed, self.inside, self.go = False, threading.Event(), threading.Event()

    def observe_raw(self):
        if self.armed:
            self.armed = False
            self.inside.set()
            assert self.go.wait(HANG_S)
        return super().observe_raw()


def test_the_check_after_release_does_not_wait_when_another_call_has_the_lock():
    # The other branch of #2182: when the lock is taken at the recheck, the finishing call returns at once and the
    # call that has the lock holds the adapter in its own last check.
    adapter = PauseInObserve()
    bridge, _, _ = make(adapter=adapter)
    p = approved(bridge)
    real_enforce, real_log, real_after = bridge._enforce_stop, bridge._log, bridge._enforce_stop_after_release
    armed, inside, go, released = [False], threading.Event(), threading.Event(), threading.Event()

    def log(event, **fields):
        real_log(event, **fields)
        if event == "verified":
            armed[0] = True

    def enforce():
        real_enforce()
        if armed[0]:
            armed[0] = False
            inside.set()
            assert go.wait(HANG_S)

    def after():
        if inside.is_set() and not released.is_set():  # only the outer apply's release; nested calls pass through
            released.set()
            assert adapter.inside.wait(HANG_S)  # the observer now has the lock
        real_after()

    bridge._log, bridge._enforce_stop, bridge._enforce_stop_after_release = log, enforce, after
    worker, box = in_thread(lambda: bridge.apply(p))
    observer = None
    try:
        assert inside.wait(HANG_S)
        adapter.armed = True
        observer, seen = in_thread(bridge.observe)  # waits for the lock the apply still holds
        stopper, _ = in_thread(bridge.stop)
        assert joined(stopper)
        go.set()
        assert released.wait(HANG_S)
        assert joined(worker) and box[0][0] == "ok", "the finishing call waited for the lock another call held"
        assert not adapter.stopped and observer.is_alive()
    finally:
        go.set()
        adapter.go.set()
    assert observer is not None and joined(observer) and seen[0][0] == "ok"
    assert adapter.stopped, "the call that had the lock did not hold the adapter"


class PauseInRunLoop(FakeJointAdapter):
    """Pauses in the observe() at the top of the second slice of _run_to, just after the stop flag check."""

    def __init__(self):
        super().__init__()
        self.advances, self.reads_after = 0, 0
        self.inside, self.go = threading.Event(), threading.Event()

    def advance(self, *a, **kw):
        self.advances += 1
        return super().advance(*a, **kw)

    def observe_raw(self):
        raw = super().observe_raw()
        if self.advances == 1:
            self.reads_after += 1
            if self.reads_after == 2:  # 1: progress check after slice 1; 2: top of slice 2, after the flag check
                self.inside.set()
                assert self.go.wait(HANG_S)
        return raw


def test_a_stop_inside_a_slice_is_recorded_as_a_stop():
    adapter = PauseInRunLoop()
    bridge, _, _ = make(adapter=adapter)
    p = approved(bridge)
    worker, box = in_thread(lambda: bridge.apply(p))
    try:
        assert adapter.inside.wait(HANG_S)
        bridge.stop()
    finally:
        adapter.go.set()
    assert joined(worker)
    assert adapter.stopped
    assert box[0][0] == "err" and isinstance(box[0][1], SafetyStop), f"apply ended with {box[0][1]!r}"
    assert ("rejected", "stopped_during_apply") in codes(bridge), codes(bridge)[-4:]
    assert not isinstance(box[0][1], EnvelopeViolation)


def test_an_apply_ended_by_an_adapter_error_during_stop_is_named_in_the_audit():
    bridge, adapter, p, _ = _stop_while_stop_raises()
    assert len(adapter.applied) == 1, "the command reached the adapter"
    after = bridge.audit[[e["event"] for e in bridge.audit].index("approved") + 1:]
    named = [(e["event"], e.get("code")) for e in after if e.get("proposal_id") == p.proposal_id]
    assert named, f"no audit record names {p.proposal_id} after its approval: {codes(bridge)!r}"



class AdvanceRaises(FakeJointAdapter):
    def advance(self, *a, **kw):
        raise RuntimeError("adapter fault during a slice")


def test_an_apply_ended_by_an_adapter_error_in_a_slice_is_named_in_the_audit():
    adapter = AdvanceRaises()
    bridge, _, _ = make(adapter=adapter)
    p = approved(bridge)
    with pytest.raises(RuntimeError):
        bridge.apply(p)
    assert len(adapter.applied) == 1, "the command reached the adapter"
    after = bridge.audit[[e["event"] for e in bridge.audit].index("approved") + 1:]
    named = [e["event"] for e in after if e.get("proposal_id") == p.proposal_id]
    assert named, f"no audit record names {p.proposal_id} after its approval: {codes(bridge)!r}"


def test_an_apply_ended_by_an_adapter_error_holds_the_device_before_it_is_logged():
    adapter = AdvanceRaises()
    seen = []

    def sink(rec):
        if rec["event"] == "failed":
            seen.append(adapter.stopped)

    bridge = Bridge(adapter, Envelope(BASE), org_id="org_demo", max_capability=Capability.CONTROL, clock=Clock(),
                    audit_sink=sink)
    p = approved(bridge)
    with pytest.raises(RuntimeError):
        bridge.apply(p)
    assert seen == [True], f"adapter held when the failed record was logged: {seen!r}"
