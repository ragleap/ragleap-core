"""Explicit-state model of the proposal lifecycle in the Bridge ledger (issue #1206).

A hand-written abstract model, not a proof about the code. It follows the record states that
``src/ragleap_physical/bridge.py`` really uses (validated, approved, applying, dry_run_ok, applied,
verified, failed, rejected, expired, stopped), with several proposals, a discrete clock with lazy
expiry, the stop flag, ``clear_stop`` and the steps inside ``apply``. Each transition names the lines
of ``bridge.py`` it copies. The checker explores every reachable state breadth first and checks the
invariants in ``INVARIANTS``; it returns the shortest trace to the first state that breaks one.

The mapping to the code, the limits and a run are in ``docs/design/approval-model.md``.
The older model in ``benchmarks/approval_model.py`` (one proposal, no clock) is left as it is.

Run with: python benchmarks/approval_lifecycle_model.py
Standard library only; no TLA+ and no simulator is needed.
"""
from __future__ import annotations

import unicodedata
from collections import deque
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, replace

# ---- names copied from bridge.py
LIVE = ("validated", "approved", "applying", "dry_run_ok", "applied")  # bridge.py:33, never evicted
PENDING = ("validated", "approved")  # bridge.py:289, the states that expire and count as pending
BUSY = ("applying", "dry_run_ok", "applied")  # an apply is running and holds the lock
TERMINAL = ("verified", "failed", "rejected", "expired", "stopped")
LEDGER_STATES = LIVE + TERMINAL

REQUESTER = "employee:ops"  # tests/helpers.py propose()
APPROVERS = ("person:alice", REQUESTER, "EMPLOYEE:OPS", "not a person id")
MALFORMED = frozenset({"not a person id"})  # refused by observation.actor(), bridge.py:343-346
DIGEST, ALTERED = "d", "d*"  # the validated digest and the digest of an altered copy

# Each mutation removes one guard of bridge.py. A deliberate-break test checks that the named
# invariant fails when the guard is gone.
MUTATIONS = {
    "apply_without_approved_state": "bridge.py:373 does not require the state approved",
    "apply_ignores_digest": "bridge.py:378 does not compare the digests",
    "apply_ignores_stop": "bridge.py:365 does not refuse while stopped",
    "approve_ignores_expiry": "bridge.py:352 does not refuse an expired proposal",
    "apply_ignores_expiry": "bridge.py:381 does not refuse after expiry",
    "clear_keeps_approvals": "bridge.py:489-493 do not revoke approvals",
    "self_approval_allowed": "bridge.py:349 does not refuse the requester",
    "identity_without_casefold": "bridge.py:162-165 compares ids as plain text",
    "stop_does_not_hold": "bridge.py:470-474 do not hold the adapter when idle",
}


@dataclass(frozen=True)
class Bounds:
    """How far the checker looks. The defaults are the small bounds the tests use (one proposal);
    ``BENCHMARK_BOUNDS`` below are the bounds of the documented run."""

    proposals: int = 1  # proposal slots
    max_pending: int = 2  # Bridge(max_pending=...)
    ttl: int = 1  # clock ticks; a proposal made at t expires when the clock is above t + ttl
    max_time: int = 2  # the clock stops here
    approvers: tuple = APPROVERS


# The documented run (python benchmarks/approval_lifecycle_model.py): two proposals, and a second
# check where the pending limit is reached. Too slow for every test run; the tests use Bounds().
BENCHMARK_BOUNDS = Bounds(proposals=2)
BENCHMARK_PENDING_BOUNDS = Bounds(proposals=2, max_pending=1)


@dataclass(frozen=True)
class Approval:
    approver: str
    digest: str
    t: int
    uses: int = 0  # how many applies started with this approval
    before_clear: bool = False  # a clear_stop after a stop happened since it was given


@dataclass(frozen=True)
class Record:
    state: str
    created: int
    expires: int
    approval: Approval | None = None
    approves: tuple = ()  # facts of each accepted approve: (t, expires, approver, presented digest)
    starts: tuple = ()  # facts of each apply that went past bridge.py:385, see _start_fact


@dataclass(frozen=True)
class State:
    t: int = 0
    records: tuple = ()  # Record per slot, in the order the proposals were made
    stop_flag: bool = False
    adapter_held: bool = False
    busy: int | None = None  # slot of the running apply
    commands_while_stopped: int = 0  # adapter calls made while the stop flag was set (capped at 1)


def same_identity(a: str, b: str, *, casefold: bool = True) -> bool:
    """bridge.py:162-165."""
    if not casefold:
        return a.strip() == b.strip()
    fold = lambda s: unicodedata.normalize("NFKC", s).casefold().strip()
    return fold(a) == fold(b)


def _set(state: State, slot: int, rec: Record) -> State:
    records = list(state.records)
    records[slot] = rec
    return replace(state, records=tuple(records))


def _expire_all(state: State) -> State:
    """bridge.py:286-294: lazy expiry of every pending record."""
    records = tuple(replace(r, state="expired") if r.state in PENDING and state.t > r.expires else r
                    for r in state.records)
    return replace(state, records=records)


def _pending(state: State) -> int:
    return sum(1 for r in state.records if r.state in PENDING)


def _enforce_stop(state: State, mut: frozenset) -> State:
    """bridge.py:265-268, run in the finally of every locked call (bridge.py:168-176)."""
    if state.stop_flag and not state.adapter_held:
        return replace(state, adapter_held=True)
    return state


def _safe_stop(state: State) -> State:
    """bridge.py:257-263."""
    return replace(state, stop_flag=True, adapter_held=True)


def _cap(facts: tuple, fact: tuple) -> tuple:
    return facts if len(facts) >= 2 else facts + (fact,)  # two facts are enough to see a reuse


@dataclass(frozen=True)
class Step:
    action: tuple
    accepted: bool
    state: State


# ---- transitions. Each yields every possible next state (some steps have several outcomes).

def propose(s: State, b: Bounds, mut: frozenset) -> Iterator[Step]:
    """bridge.py:303-321. An envelope refusal (bridge.py:316-317) adds no record."""
    if len(s.records) >= b.proposals:
        return
    s1 = _expire_all(s)
    if _pending(s1) >= b.max_pending:  # bridge.py:309-311
        yield Step(("propose",), False, _enforce_stop(s1, mut))
        return
    rec = Record("validated", s.t, s.t + b.ttl)
    yield Step(("propose",), True, _enforce_stop(replace(s1, records=s1.records + (rec,)), mut))
    yield Step(("propose_refused_by_envelope",), False, _enforce_stop(s1, mut))


def approve(s: State, b: Bounds, mut: frozenset, slot: int, approver: str, digest: str) -> Step:
    """bridge.py:337-358, checks in the code's order."""
    act = ("approve", slot, approver, digest)
    rec = s.records[slot]
    refused = Step(act, False, _enforce_stop(s, mut))
    if rec.state != "validated":  # bridge.py:341
        return refused
    if approver in MALFORMED:  # bridge.py:343-346
        return refused
    if digest != DIGEST:  # bridge.py:347
        return refused
    if "self_approval_allowed" not in mut and same_identity(
            approver, REQUESTER, casefold="identity_without_casefold" not in mut):  # bridge.py:349
        return refused
    if "approve_ignores_expiry" not in mut and s.t > rec.expires:  # bridge.py:352-354
        return Step(act, False, _enforce_stop(_set(s, slot, replace(rec, state="expired")), mut))
    fact = (s.t, rec.expires, approver, digest)
    new = replace(rec, state="approved", approval=Approval(approver, digest, s.t),
                  approves=_cap(rec.approves, fact))  # bridge.py:355-356
    return Step(act, True, _enforce_stop(_set(s, slot, new), mut))


def _start_fact(s: State, rec: Record, digest: str) -> tuple:
    a = rec.approval
    return (digest, a.digest if a else None, a.uses if a else 0, a.before_clear if a else False,
            s.stop_flag, s.t, rec.expires)


def apply_start(s: State, b: Bounds, mut: frozenset, slot: int, digest: str) -> Step:
    """bridge.py:361-385: the checks before the approval is consumed."""
    act = ("apply", slot, digest)
    rec = s.records[slot]
    refused = Step(act, False, _enforce_stop(s, mut))
    if "apply_ignores_stop" not in mut and s.stop_flag:  # bridge.py:365-367
        return refused
    if "apply_without_approved_state" in mut:
        # Without bridge.py:373 a record with no approval still fails at bridge.py:378, where
        # rec["approval"]["digest"] raises TypeError outside the try, so nothing is consumed.
        state_ok = rec.approval is not None
    else:
        state_ok = rec.state == "approved"  # bridge.py:373
    if not state_ok:
        return refused
    a_digest = rec.approval.digest if rec.approval else None
    if "apply_ignores_digest" not in mut and (digest != a_digest or digest != DIGEST):  # bridge.py:378
        return refused
    if "apply_ignores_expiry" not in mut and s.t > rec.expires:  # bridge.py:381-384
        return Step(act, False, _enforce_stop(_set(s, slot, replace(rec, state="expired")), mut))
    approval = replace(rec.approval, uses=min(2, rec.approval.uses + 1)) if rec.approval else None
    new = replace(rec, state="applying", approval=approval,
                  starts=_cap(rec.starts, _start_fact(s, rec, digest)))  # bridge.py:385
    return Step(act, True, replace(_set(s, slot, new), busy=slot))


def _finish(s: State, slot: int, end: str, *, stop: bool, mut: frozenset) -> State:
    s1 = _set(s, slot, replace(s.records[slot], state=end))
    if stop:
        s1 = _safe_stop(s1)
    return _enforce_stop(replace(s1, busy=None), mut)


def apply_progress(s: State, b: Bounds, mut: frozenset) -> Iterator[Step]:
    """bridge.py:386-427 and 429-444: the outcomes of the running apply, step by step."""
    slot = s.busy
    rec = s.records[slot]
    if rec.state == "applying":
        # bridge.py:388-397: a re-check, the rate or the dry run refuses before any command
        yield Step(("refused_before_command", slot), False, _finish(s, slot, "rejected", stop=False, mut=mut))
        # bridge.py:424-427: any other error (an adapter error, S13 at bridge.py:400)
        yield Step(("error_before_command", slot), False, _finish(s, slot, "failed", stop=True, mut=mut))
        if s.stop_flag:  # bridge.py:398-399 then 413-417
            yield Step(("stop_seen_after_dry_run", slot), False, _finish(s, slot, "stopped", stop=True, mut=mut))
        else:  # bridge.py:402
            yield Step(("dry_run_ok", slot), True, _set(s, slot, replace(rec, state="dry_run_ok")))
    elif rec.state == "dry_run_ok":
        # bridge.py:404-406. No stop check between bridge.py:398 and 404 (#1339).
        n = min(1, s.commands_while_stopped + (1 if s.stop_flag else 0))
        s1 = replace(_set(s, slot, replace(rec, state="applied")), commands_while_stopped=n)
        yield Step(("command_sent", slot), True, s1)
        yield Step(("adapter_refused_command", slot), False, _finish(s, slot, "failed", stop=True, mut=mut))
    elif rec.state == "applied":
        if s.stop_flag:  # bridge.py:433-434
            yield Step(("stop_seen_while_running", slot), False, _finish(s, slot, "stopped", stop=True, mut=mut))
        # bridge.py:407-412 (a stop may land after the last check of bridge.py:433, so these stay possible)
        yield Step(("outcome_verified", slot), True, _finish(s, slot, "verified", stop=False, mut=mut))
        yield Step(("outcome_failed", slot), False, _finish(s, slot, "failed", stop=False, mut=mut))
        # bridge.py:418-423: workspace, step limit or no progress after the command
        yield Step(("refused_after_command", slot), False, _finish(s, slot, "rejected", stop=True, mut=mut))
        yield Step(("error_after_command", slot), False, _finish(s, slot, "failed", stop=True, mut=mut))


def stop(s: State, b: Bounds, mut: frozenset) -> Step:
    """bridge.py:463-476: sets the flag at once; holds the adapter only when no call holds the lock."""
    s1 = replace(s, stop_flag=True)
    if s.busy is None and "stop_does_not_hold" not in mut:
        s1 = _enforce_stop(s1, mut)
    return Step(("stop",), True, s1)


def clear_stop(s: State, b: Bounds, mut: frozenset) -> Step:
    """bridge.py:478-494."""
    was_stopped = s.stop_flag
    records = s.records
    if was_stopped:
        if "clear_keeps_approvals" in mut:
            records = tuple(replace(r, approval=replace(r.approval, before_clear=True)) if r.approval else r
                            for r in records)
        else:
            records = tuple(replace(r, state="validated", approval=None) if r.state == "approved" else r
                            for r in records)
            records = tuple(replace(r, approval=replace(r.approval, before_clear=True)) if r.approval else r
                            for r in records)
    return Step(("clear_stop",), True, replace(s, records=records, stop_flag=False, adapter_held=False))


def tick(s: State, b: Bounds, mut: frozenset) -> Step | None:
    """The clock moves on. Nothing expires until a call looks (bridge.py:286-294, 352, 381)."""
    if s.t >= b.max_time:
        return None
    return Step(("tick",), True, replace(s, t=s.t + 1))


def pending_view(s: State, b: Bounds, mut: frozenset) -> Step:
    """bridge.py:331-335: the operator's pending list also expires records."""
    return Step(("pending_proposals",), True, _enforce_stop(_expire_all(s), mut))


def evict(s: State, b: Bounds, mut: frozenset, slot: int) -> Step | None:
    """bridge.py:296-301: a record that is not live may be dropped when the ledger is full."""
    rec = s.records[slot]
    if rec.state in LIVE or rec.state == "evicted":
        return None
    return Step(("evict", slot), True, _set(s, slot, replace(rec, state="evicted")))


def successors(s: State, b: Bounds, mut: frozenset = frozenset(), *, with_evict: bool = True) -> Iterator[Step]:
    """Every step the Bridge allows from ``s``. While an apply runs it holds the lock: only
    ``stop()`` (which never takes it), the clock and the apply itself can move."""
    t = tick(s, b, mut)
    if t:
        yield t
    yield stop(s, b, mut)
    if s.busy is not None:
        yield from apply_progress(s, b, mut)
        return
    yield from propose(s, b, mut)
    yield pending_view(s, b, mut)
    yield clear_stop(s, b, mut)
    for slot, rec in enumerate(s.records):
        if rec.state == "evicted":  # an unknown id: approve and apply refuse (bridge.py:341, 373)
            continue
        for approver in b.approvers:
            yield approve(s, b, mut, slot, approver, DIGEST)
        yield approve(s, b, mut, slot, b.approvers[0], ALTERED)
        yield apply_start(s, b, mut, slot, DIGEST)
        yield apply_start(s, b, mut, slot, ALTERED)
        if with_evict:
            e = evict(s, b, mut, slot)
            if e:
                yield e


# ---- invariants: each reads the facts a state carries, never the action that made it

def inv_matching_approval(s: State, b: Bounds) -> bool:
    """I1. No apply without a matching approval: an apply starts only with an approval of the
    exact validated digest."""
    return all(f[1] is not None and f[0] == f[1] == DIGEST for r in s.records for f in r.starts)


def inv_single_use(s: State, b: Bounds) -> bool:
    """I2. An approval is single use: no apply starts with an approval that was already used."""
    return all(f[2] == 0 for r in s.records for f in r.starts)


def inv_stop_blocks_apply(s: State, b: Bounds) -> bool:
    """I3. Stop blocks apply: no apply starts while the stop flag is set."""
    return all(not f[4] for r in s.records for f in r.starts)


def inv_no_approval_after_expiry(s: State, b: Bounds) -> bool:
    """I4. An expired proposal cannot be approved: every accepted approval came at or before expiry."""
    return all(f[0] <= f[1] for r in s.records for f in r.approves)


def inv_no_apply_after_expiry(s: State, b: Bounds) -> bool:
    """I5. An approval is not used after the proposal expired."""
    return all(f[5] <= f[6] for r in s.records for f in r.starts)


def inv_clear_revokes(s: State, b: Bounds) -> bool:
    """I6. An approval given before a stop and its clear is never used after the clear (#1338)."""
    return all(not f[3] for r in s.records for f in r.starts)


def inv_not_self_approved(s: State, b: Bounds) -> bool:
    """I7. The requester never approves its own proposal (ids compared after NFKC and case folding)."""
    return all(not same_identity(f[2], REQUESTER) for r in s.records for f in r.approves)


def inv_stop_holds_adapter(s: State, b: Bounds) -> bool:
    """I8. When no call is running and the stop flag is set, the adapter is held (S8)."""
    return s.busy is not None or not s.stop_flag or s.adapter_held


def gap_no_command_after_stop(s: State, b: Bounds) -> bool:
    """K1, a known gap (#1339): no adapter command is sent while the stop flag is set. Upstream main
    does not have this property; the checker shows the trace. It is not in INVARIANTS."""
    return s.commands_while_stopped == 0


INVARIANTS: dict[str, Callable[[State, Bounds], bool]] = {
    "I1 no apply without a matching approval": inv_matching_approval,
    "I2 an approval is single use": inv_single_use,
    "I3 stop blocks apply": inv_stop_blocks_apply,
    "I4 an expired proposal cannot be approved": inv_no_approval_after_expiry,
    "I5 an approval is not used after expiry": inv_no_apply_after_expiry,
    "I6 a stop and clear revoke earlier approvals": inv_clear_revokes,
    "I7 the requester never approves its own proposal": inv_not_self_approved,
    "I8 a stop holds the adapter when no call is running": inv_stop_holds_adapter,
}
KNOWN_GAPS: dict[str, Callable[[State, Bounds], bool]] = {
    "K1 no adapter command while the stop flag is set (#1339)": gap_no_command_after_stop,
}

# The mutation each invariant must catch.
BREAKS = {
    "apply_ignores_digest": "I1 no apply without a matching approval",
    "apply_without_approved_state": "I2 an approval is single use",
    "apply_ignores_stop": "I3 stop blocks apply",
    "approve_ignores_expiry": "I4 an expired proposal cannot be approved",
    "apply_ignores_expiry": "I5 an approval is not used after expiry",
    "clear_keeps_approvals": "I6 a stop and clear revoke earlier approvals",
    "self_approval_allowed": "I7 the requester never approves its own proposal",
    "identity_without_casefold": "I7 the requester never approves its own proposal",
    "stop_does_not_hold": "I8 a stop holds the adapter when no call is running",
}


@dataclass
class Result:
    states: int
    edges: int
    counterexamples: dict  # property name -> shortest trace (tuple of Step) to a state that breaks it
    seen_states: set
    actions_accepted: set
    actions_refused: set


def check(bounds: Bounds | None = None, mutations: Iterable[str] = (), *,
          properties: dict | None = None, with_evict: bool = True, stop_when_found: bool = False) -> Result:
    """Breadth-first search of every reachable state. Records the shortest trace per broken property.

    With ``stop_when_found`` the search ends once every property has a counterexample (used for the
    deliberate breaks, where the whole graph is not needed)."""
    bounds = bounds or Bounds()
    mut = frozenset(mutations)
    unknown = mut - set(MUTATIONS)
    if unknown:
        raise ValueError("unknown mutation: " + ", ".join(sorted(unknown)))
    props = dict(INVARIANTS if properties is None else properties)
    initial = State()
    parent: dict = {initial: None}
    queue = deque([initial])
    found: dict = {}
    edges = 0
    accepted, refused = set(), set()
    while queue:
        s = queue.popleft()
        for name, ok in props.items():
            if name not in found and not ok(s, bounds):
                found[name] = _trace(parent, s)
        if stop_when_found and len(found) == len(props):
            break
        for step in successors(s, bounds, mut, with_evict=with_evict):
            edges += 1
            (accepted if step.accepted else refused).add(step.action[0])
            if step.state not in parent:
                parent[step.state] = (s, step)
                queue.append(step.state)
    return Result(len(parent), edges, found, set(parent), accepted, refused)


def _trace(parent: dict, s: State) -> tuple:
    steps = []
    while parent[s] is not None:
        prev, step = parent[s]
        steps.append(step)
        s = prev
    return tuple(reversed(steps))


def format_trace(trace: tuple) -> list:
    lines = []
    for i, step in enumerate(trace, 1):
        verdict = "accepted" if step.accepted else "refused"
        lines.append(f"{i}. {' '.join(str(x) for x in step.action)} ({verdict})")
    return lines


def main() -> int:
    import platform
    import time
    b = BENCHMARK_BOUNDS
    started = time.perf_counter()
    res = check(b, properties={**INVARIANTS, **KNOWN_GAPS})
    elapsed = time.perf_counter() - started
    print(f"Proposal lifecycle model (issue #1206), Python {platform.python_version()}")
    print(f"Bounds: {b.proposals} proposals, max_pending {b.max_pending}, ttl {b.ttl} tick,"
          f" clock 0..{b.max_time}, approvers {', '.join(b.approvers)}")
    print(f"Reachable states: {res.states}, transitions: {res.edges}, {elapsed:.1f} s")
    for name in INVARIANTS:
        print(f"{'FAIL' if name in res.counterexamples else 'PASS'}: {name}")
        for line in format_trace(res.counterexamples.get(name, ())):
            print("    " + line)
    for name in KNOWN_GAPS:
        trace = res.counterexamples.get(name)
        print(f"{'KNOWN GAP, trace found' if trace else 'holds'}: {name}")
        for line in format_trace(trace or ()):
            print("    " + line)
    pb = BENCHMARK_PENDING_BOUNDS
    pending = check(pb)
    pending_ok = not pending.counterexamples and "propose" in pending.actions_refused
    print(f"{'PASS' if pending_ok else 'FAIL'}: every invariant with max_pending {pb.max_pending}"
          f" ({pending.states} states, the pending limit {'is' if 'propose' in pending.actions_refused else 'is not'} reached)")
    print("Deliberate breaks (one guard removed each):")
    missed = 0
    for mutation, prop in BREAKS.items():
        caught = prop in check(b, [mutation], properties={prop: INVARIANTS[prop]},
                               stop_when_found=True).counterexamples
        missed += not caught
        print(f"  {'caught' if caught else 'MISSED'}: {mutation} -> {prop}")
    print("Limits: abstract model, not a proof. Threads beyond stop(), timing, the adapter, the envelope")
    print("checks and real hardware are not modelled; see docs/design/approval-model.md.")
    return 1 if set(res.counterexamples) & set(INVARIANTS) or missed or not pending_ok else 0


if __name__ == "__main__":
    raise SystemExit(main())
