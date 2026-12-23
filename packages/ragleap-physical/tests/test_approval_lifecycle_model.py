"""The proposal lifecycle model (benchmarks/approval_lifecycle_model.py, issue #1206).

1. The checker explores the bounded model and every invariant holds; the state count is pinned.
2. The model is not vacuous: every ledger state is reached, and approve, apply and propose are each
   accepted somewhere and refused somewhere.
3. Deliberate breaks: with one guard of bridge.py removed from the model, the checker finds a trace
   that breaks the named invariant. The same trace, replayed on the real Bridge, is refused at its
   last step.
4. Conformance: seeded and exhaustive short sequences run through the model and the real Bridge
   (FakeJointAdapter, fake clock) give the same answers and the same ledger states.
The model is abstract; these tests compare it with the code on the traces they run, nothing more.

The tests use small bounds so that the file runs in a few seconds: m.Bounds() (one proposal, a clock
of three values, four approver ids), replay sequences of up to SHORT_MAX_ACTIONS actions and
SEEDED_RUNS seeded sequences. The documented run at larger bounds is
`python benchmarks/approval_lifecycle_model.py`; both are in docs/design/approval-model.md.
"""
import dataclasses
import importlib.util
import itertools
import random
import sys
from pathlib import Path

import pytest
from helpers import BASE, Clock

from ragleap_physical import (
    ApprovalError,
    Bridge,
    Capability,
    Envelope,
    EnvelopeViolation,
    ExpectedOutcome,
    SafetyStop,
)
from ragleap_physical.adapters import FakeJointAdapter

_path = Path(__file__).resolve().parents[1] / "benchmarks" / "approval_lifecycle_model.py"
_spec = importlib.util.spec_from_file_location("approval_lifecycle_model", _path)
m = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = m  # dataclasses look the module up while the file runs
_spec.loader.exec_module(m)

TTL_S = 300.0  # one model tick is one ttl of the real Bridge
# The tests' bounds and the counts they give; all quoted in docs/design/approval-model.md.
STATES_AT_DEFAULT_BOUNDS = 1410  # m.Bounds(); the benchmark bounds give 183054
SHORT_MAX_ACTIONS = 4
# one proposal, up to SHORT_MAX_ACTIONS actions: (sequences, compared steps); 5 is the longer run in the note
SHORT_SEQUENCES, SHORT_STEPS = {4: (4550, 16301), 5: (53696, 237462)}[SHORT_MAX_ACTIONS]
SEEDED_RUNS = 300  # sequences of 12 actions with two proposals
PENDING_BOUNDS = m.Bounds(proposals=2, max_pending=1, ttl=0, max_time=1)  # the limit is reached, and expiry frees it


@pytest.fixture(scope="module")
def full():
    """Every reachable state at the tests' default bounds, m.Bounds()."""
    return m.check(m.Bounds(), properties={**m.INVARIANTS, **m.KNOWN_GAPS})


def test_every_invariant_holds_at_the_default_bounds(full):
    """The tests' default bounds, m.Bounds(). The benchmark script checks the larger ones."""
    broken = sorted(set(full.counterexamples) & set(m.INVARIANTS))
    assert broken == [], {n: m.format_trace(full.counterexamples[n]) for n in broken}
    assert full.states == STATES_AT_DEFAULT_BOUNDS


def test_the_model_is_not_vacuous(full):
    reached = {r.state for s in full.seen_states for r in s.records}
    assert set(m.LEDGER_STATES) | {"evicted"} <= reached
    for action in ("approve", "apply"):
        assert action in full.actions_accepted and action in full.actions_refused
    assert any(s.stop_flag and s.busy is not None for s in full.seen_states)  # a stop during an apply


def test_the_pending_limit_is_reached_and_every_invariant_still_holds():
    res = m.check(PENDING_BOUNDS)
    assert res.counterexamples == {}
    assert "propose" in res.actions_accepted and "propose" in res.actions_refused


def test_known_gap_k1_is_the_stop_between_the_dry_run_check_and_the_adapter_call(full):
    """#1339: on upstream main a stop that lands after bridge.py:398 does not stop bridge.py:404."""
    trace = full.counterexamples["K1 no adapter command while the stop flag is set (#1339)"]
    assert [s.action[0] for s in trace] == ["propose", "approve", "apply", "dry_run_ok", "stop", "command_sent"]


# ---- deliberate breaks

@pytest.mark.parametrize("mutation, prop", sorted(m.BREAKS.items()))
def test_removing_one_guard_breaks_the_named_invariant(mutation, prop):
    res = m.check(m.Bounds(), [mutation], properties={prop: m.INVARIANTS[prop]}, stop_when_found=True)
    assert prop in res.counterexamples, mutation


def test_every_mutation_has_a_break_and_every_invariant_is_broken_by_one():
    assert set(m.BREAKS) == set(m.MUTATIONS)
    assert set(m.BREAKS.values()) == set(m.INVARIANTS)


def test_the_checker_rejects_an_unknown_mutation():
    with pytest.raises(ValueError):
        m.check(m.Bounds(proposals=1), ["no_such_guard"])


# ---- the real Bridge driven by model actions

class Real:
    """Runs model actions on a real Bridge and reads its ledger (read only)."""

    def __init__(self, bounds):
        self.clock = Clock()
        self.adapter = FakeJointAdapter()
        self.bridge = Bridge(self.adapter, Envelope(BASE), org_id="org_demo", max_capability=Capability.CONTROL,
                             clock=self.clock, ttl_s=TTL_S, max_pending=bounds.max_pending)
        self.proposals = []

    def _proposal(self, slot, digest):
        p = self.proposals[slot]
        return p if digest == m.DIGEST else dataclasses.replace(p, value=p.value + 0.01)

    def run(self, action):
        """Return True if the call went through, False if it was refused or ended in an error."""
        name, args = action[0], action[1:]
        try:
            if name == "propose":
                by = self.bridge.observe().sim_time_s + 5.0
                self.proposals.append(self.bridge.propose(
                    requested_by=m.REQUESTER, target="joint_1", command="set_position_target", value=0.5,
                    unit="rad", expected_outcome=ExpectedOutcome("joint_1", "pos", 0.45, 0.55, "rad", by)))
            elif name == "propose_refused_by_envelope":
                self.bridge.propose(requested_by=m.REQUESTER, target="joint_1", command="set_position_target",
                                    value=5.0, unit="rad",
                                    expected_outcome=ExpectedOutcome("joint_1", "pos", 0.45, 0.55, "rad", 99.0))
            elif name == "approve":
                slot, approver, digest = args
                self.bridge.approve(self._proposal(slot, digest), approver)
            elif name == "apply":
                slot, digest = args
                self.bridge.apply(self._proposal(slot, digest))
            elif name == "stop":
                self.bridge.stop()
            elif name == "clear_stop":
                self.bridge.clear_stop()
            elif name == "tick":
                self.clock.t += TTL_S
            elif name == "pending_proposals":
                self.bridge.pending_proposals()
            else:
                raise AssertionError(f"not in the replay domain: {action!r}")
        except (ApprovalError, SafetyStop, EnvelopeViolation):
            return False
        return True

    def view(self):
        ledger = self.bridge._ledger
        states = tuple(ledger[p.proposal_id]["state"] if p.proposal_id in ledger else "evicted"
                       for p in self.proposals)
        return states, self.bridge._stop_flag.is_set(), self.bridge._adapter_held


def model_view(s):
    return tuple(r.state for r in s.records), s.stop_flag, s.adapter_held


def run_whole_apply(s, b, mut=frozenset()):
    """Every end state of an apply that no stop or tick interrupts (the real apply is one call)."""
    ends, todo = set(), [s]
    while todo:
        cur = todo.pop()
        if cur.busy is None:
            ends.add(cur)
            continue
        todo.extend(step.state for step in m.apply_progress(cur, b, mut))
    return ends


def model_options(s, b, action, mut=frozenset()):
    """The model's possible states after one replayable action, as {state: accepted}."""
    name = action[0]
    if name == "propose":
        return {st.state: st.accepted for st in m.propose(s, b, mut) if st.action == ("propose",)}
    if name == "propose_refused_by_envelope":
        return {st.state: st.accepted for st in m.propose(s, b, mut) if st.action[0] == name}
    if name == "approve":
        st = m.approve(s, b, mut, *action[1:])
        return {st.state: st.accepted}
    if name == "apply":
        st = m.apply_start(s, b, mut, *action[1:])
        if not st.accepted:
            return {st.state: False}
        return {end: True for end in run_whole_apply(st.state, b, mut)}
    single = {"stop": m.stop, "clear_stop": m.clear_stop, "tick": m.tick, "pending_proposals": m.pending_view}
    st = single[name](s, b, mut)
    return {st.state: st.accepted} if st else {}


COMPARED = {"steps": 0}


def replay(actions, b, mut=frozenset()):
    """Run ``actions`` on the model and the real Bridge side by side. Return the disagreements.
    An action the model cannot take within its bounds (a third proposal, the clock past its end)
    is skipped on both sides."""
    s, real, problems = m.State(), Real(b), []
    for i, action in enumerate(actions):
        options = model_options(s, b, action, mut)
        if not options:
            continue
        COMPARED["steps"] += 1
        real_ok = real.run(action)
        got = real.view()
        match = [st for st in options if model_view(st) == got]
        if not match:
            problems.append((i, action, real_ok, got, sorted(model_view(st) for st in options)))
            return problems
        s = match[0]
        if action[0] in ("approve", "propose", "propose_refused_by_envelope") and options[s] != real_ok:
            problems.append((i, action, real_ok, got, "accepted differs"))
            return problems
    return problems


def replay_domain(b):
    acts = [("propose",), ("propose_refused_by_envelope",), ("stop",), ("clear_stop",), ("tick",),
            ("pending_proposals",)]
    for slot in range(b.proposals):
        acts += [("approve", slot, a, m.DIGEST) for a in b.approvers]
        acts += [("approve", slot, b.approvers[0], m.ALTERED), ("apply", slot, m.DIGEST), ("apply", slot, m.ALTERED)]
    return acts


def _valid(seq):
    """Keep sequences that name only proposals already made."""
    made = 0
    for a in seq:
        if a[0] == "propose":
            made += 1
        elif a[0] in ("approve", "apply") and a[1] >= made:
            return False
    return True


def test_every_short_sequence_gives_the_same_answers_on_the_model_and_the_bridge():
    b = m.Bounds(proposals=1)
    seqs = [seq for n in range(1, SHORT_MAX_ACTIONS + 1)
            for seq in itertools.product(replay_domain(b), repeat=n) if _valid(seq)]
    before = COMPARED["steps"]
    bad = [(seq, p) for seq in seqs for p in [replay(seq, b)] if p]
    assert bad == [], bad[:3]
    assert len(seqs) == SHORT_SEQUENCES
    assert COMPARED["steps"] - before == SHORT_STEPS


def test_seeded_long_sequences_with_two_proposals_agree():
    b = m.Bounds(proposals=2)
    rng = random.Random(1206)
    domain = replay_domain(b)
    bad, checked, before = [], 0, COMPARED["steps"]
    while checked < SEEDED_RUNS:
        seq = [("propose",)] + [rng.choice(domain) for _ in range(11)]
        if not _valid(seq):
            continue
        checked += 1
        p = replay(seq, b)
        if p:
            bad.append((seq, p))
    assert bad == [], bad[:3]
    assert COMPARED["steps"] - before > 3000


INSIDE_APPLY = {"dry_run_ok", "command_sent", "outcome_verified", "outcome_failed", "refused_before_command",
                "error_before_command", "stop_seen_after_dry_run", "adapter_refused_command",
                "stop_seen_while_running", "refused_after_command", "error_after_command"}


def _replayable(trace):
    """The trace as calls of the real Bridge: each apply with its inner steps is one call."""
    if any(step.action[0] == "evict" for step in trace):
        return None
    return [step.action for step in trace if step.action[0] not in INSIDE_APPLY]


@pytest.mark.parametrize("mutation, prop", sorted(m.BREAKS.items()))
def test_the_bridge_refuses_the_last_step_of_each_counterexample(mutation, prop):
    """The trace that breaks the mutated model, run on the real Bridge: every step before the last
    agrees with the mutated model, and the real Bridge then keeps the invariant."""
    b = m.Bounds()
    res = m.check(b, [mutation], properties={prop: m.INVARIANTS[prop]}, stop_when_found=True)
    calls = _replayable(res.counterexamples[prop])
    assert calls, "the counterexample has no replayable calls"
    real = Real(b)
    oks = [real.run(a) for a in calls]
    final = real.view()
    if prop.startswith("I8"):
        assert final[1] and final[2], "the real stop holds the adapter"
    elif prop.startswith(("I4", "I7")):
        assert oks[-1] is False and calls[-1][0] == "approve"
    else:
        assert calls[-1][0] == "apply" and oks[-1] is False
        earlier = sum(1 for a, ok in zip(calls[:-1], oks[:-1]) if a[0] == "apply" and ok)
        assert len(real.adapter.applied) == earlier, "no command reached the adapter at the last step"
    # the unmutated model agrees with the Bridge on the whole trace
    assert replay(calls, b) == []


@pytest.mark.parametrize("mutation, seq", [
    ("clear_keeps_approvals", [("propose",), ("approve", 0, "person:alice", "d"), ("stop",), ("clear_stop",)]),
    ("approve_ignores_expiry", [("propose",), ("tick",), ("tick",), ("approve", 0, "person:alice", "d")]),
    ("apply_ignores_stop", [("propose",), ("approve", 0, "person:alice", "d"), ("stop",), ("apply", 0, "d")]),
])
def test_the_replay_reports_a_disagreement_with_a_mutated_model(mutation, seq):
    """The comparison itself can fail: a model with one guard removed disagrees with the Bridge."""
    assert replay(seq, m.Bounds(proposals=1)) == []
    assert replay(seq, m.Bounds(proposals=1), frozenset({mutation})) != []
