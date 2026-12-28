"""Break tests for "apply only the ledgered proposal" (#2199, PR 2229).

Only exact Proposal objects can be hostile in a way the project defends (S9 scope): a subclass whose digest() lies is
what the PR closes. The tests below try the neighbours: a tampered ledger object, equal copies, objects that are not
proposals at all, and the approve() side.
"""
import dataclasses
import types

import pytest
from helpers import make, outcome, propose
from test_break_it_approval_and_stop import PERSON, approved

from ragleap_physical import ApprovalError, Proposal

EXPECTED = ("joint_1", "set_position_target", 0.5)


def copy_of(p):
    return dataclasses.replace(p)       # a new exact Proposal with equal fields (validated again)


def test_an_equal_copy_of_the_proposal_still_applies_and_the_adapter_gets_the_approved_values():
    bridge, adapter, _ = make()
    p = approved(bridge)
    result = bridge.apply(copy_of(p))
    assert result.state == "verified" and adapter.applied == [EXPECTED]


def test_an_equal_copy_can_be_approved():
    bridge, adapter, _ = make()
    p = propose(bridge)
    bridge.approve(copy_of(p), PERSON)
    assert bridge.apply(p).state == "verified" and adapter.applied == [EXPECTED]


def test_a_tampered_ledger_object_is_not_applied_even_when_a_clean_copy_is_passed():
    # the caller holds the very object the ledger stores; after approval it is changed in place (frozen or not)
    bridge, adapter, _ = make()
    p = approved(bridge)
    clean = copy_of(p)
    object.__setattr__(p, "value", 0.9)
    object.__setattr__(p, "expected_outcome", outcome(lo=0.85, hi=0.95))
    with pytest.raises(ApprovalError, match="changed after approval"):
        bridge.apply(clean)
    assert adapter.applied == []


def test_a_tampered_ledger_object_is_not_approved_either():
    bridge, _adapter, _ = make()
    p = propose(bridge)
    clean = copy_of(p)
    object.__setattr__(p, "value", 0.9)
    with pytest.raises(ApprovalError, match="differs from the validated"):
        bridge.approve(clean, PERSON)
    assert bridge._ledger[p.proposal_id]["state"] == "validated"


@pytest.mark.parametrize("thing", [None, "proposal", 5, {"proposal_id": "x"}, [], object(), types.SimpleNamespace()])
def test_objects_that_are_not_proposals_are_refused_with_approval_error_by_both_calls(thing):
    bridge, adapter, _ = make()
    p = approved(bridge)
    with pytest.raises(ApprovalError):
        bridge.apply(thing)
    with pytest.raises(ApprovalError):
        bridge.approve(thing, PERSON)
    assert adapter.applied == []
    assert bridge.apply(p).state == "verified"          # the real approval is untouched by the refused attempts


def test_a_harmless_subclass_without_overrides_is_refused_too():
    # a behaviour change worth stating: any subclass is refused, not only one that overrides digest()
    class Mine(Proposal):
        pass

    bridge, adapter, _ = make()
    p = approved(bridge)
    mine = Mine(**{f.name: getattr(p, f.name) for f in dataclasses.fields(Proposal)})
    with pytest.raises(ApprovalError):
        bridge.apply(mine)
    assert adapter.applied == []


def test_a_refused_object_does_not_consume_the_approval():
    bridge, adapter, _ = make()
    p = approved(bridge)
    with pytest.raises(ApprovalError):
        bridge.apply(None)
    assert bridge.apply(p).state == "verified" and adapter.applied == [EXPECTED]


def test_the_refusal_of_a_foreign_object_is_recorded():
    bridge, _adapter, _ = make()
    with pytest.raises(ApprovalError):
        bridge.apply(None)
    assert ("rejected", "invalid_proposal") in [(e["event"], e.get("code")) for e in bridge.audit]


def _lying_subclass(p, **changes):
    """A subclass that lies one level lower than digest(): it reports the approved proposal's dictionary."""
    approved_dict = p.to_dict()

    class Liar(Proposal):
        def to_dict(self):
            return approved_dict

    fields = {f.name: getattr(p, f.name) for f in dataclasses.fields(Proposal)}
    fields.update(changes)
    return Liar(**fields)


def test_a_subclass_that_lies_in_to_dict_is_refused_by_both_calls():
    # the unbound Proposal.digest(x) still calls x.to_dict(), so only the exact-type check stops this one
    bridge, adapter, _ = make()
    p = propose(bridge)
    liar = _lying_subclass(p, value=0.9, expected_outcome=outcome(lo=0.85, hi=0.95))
    assert Proposal.digest(liar) == p.digest(), "the lie works against the unbound digest"
    with pytest.raises(ApprovalError):
        bridge.approve(liar, PERSON)
    bridge.approve(p, PERSON)
    with pytest.raises(ApprovalError):
        bridge.apply(liar)
    assert adapter.applied == []


def test_a_tampered_approval_digest_in_the_ledger_is_refused():
    bridge, adapter, _ = make()
    p = approved(bridge)
    bridge._ledger[p.proposal_id]["approval"]["digest"] = "0" * 64
    with pytest.raises(ApprovalError, match="changed after approval"):
        bridge.apply(p)
    assert adapter.applied == []


def test_a_lying_subclass_planted_in_the_ledger_is_not_applied():
    # private state, so only code inside the process can do this; the PR guards it with type(approved) is not Proposal
    bridge, adapter, _ = make()
    p = approved(bridge)
    planted = _lying_subclass(p, value=0.9, expected_outcome=outcome(lo=0.85, hi=0.95))
    bridge._ledger[p.proposal_id]["proposal"] = planted
    with pytest.raises(ApprovalError):
        bridge.apply(copy_of(p))
    assert adapter.applied == []


def test_a_lying_subclass_planted_in_the_ledger_is_not_approved():
    bridge, _adapter, _ = make()
    p = propose(bridge)
    planted = _lying_subclass(p, value=0.9, expected_outcome=outcome(lo=0.85, hi=0.95))
    bridge._ledger[p.proposal_id]["proposal"] = planted
    with pytest.raises(ApprovalError):
        bridge.approve(copy_of(p), PERSON)
    assert bridge._ledger[p.proposal_id]["state"] == "validated"
