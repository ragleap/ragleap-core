"""Issue 1339: a stop from another thread lands after the Bridge's last check, at the adapter call.

The Bridge holds its lock for the whole apply, and ``stop()`` never waits for that lock. So the stop has to reach
the adapter without it, and the adapter has to refuse the command. These tests force the interleaving with a
second thread that is started and joined at the entry of ``adapter.apply()``. There are no sleeps: the join
returns as soon as ``stop()`` returns, and ``stop()`` never waits for a running apply. Simulation only.
"""
from __future__ import annotations

import threading

import pytest

from ragleap_physical.adapters import FakeJointAdapter
from ragleap_physical.errors import SafetyStop

from helpers import make, propose

PERSON = "person:alice"


def _stop_from_another_thread(bridge) -> None:
    stopper = threading.Thread(target=bridge.stop)
    stopper.start()
    stopper.join(5)
    assert not stopper.is_alive(), "stop() must not wait for the running apply"


class StopAtApplyEntry(FakeJointAdapter):
    """Calls ``bridge.stop()`` from another thread at the entry of ``apply()``, before the adapter's own check."""

    def __init__(self) -> None:
        super().__init__()
        self.bridge = None
        self.fired = False

    def apply(self, target, command, value):
        if not self.fired:
            self.fired = True
            _stop_from_another_thread(self.bridge)
        return super().apply(target, command, value)


def _approved_bridge(adapter):
    bridge, _adapter, _clock = make(adapter=adapter)
    adapter.bridge = bridge
    proposal = propose(bridge)
    bridge.approve(proposal, PERSON)
    return bridge, proposal


def test_no_command_reaches_the_adapter_when_a_stop_from_another_thread_lands_at_the_call():
    adapter = StopAtApplyEntry()
    bridge, proposal = _approved_bridge(adapter)
    before = adapter.observe_raw()["entities"][0]["pos"]

    with pytest.raises(SafetyStop):
        bridge.apply(proposal)

    assert adapter.fired, "the stop must land at the adapter call"
    assert adapter.applied == [], "the adapter accepted a command after the stop"
    assert adapter.target == before and adapter.stopped
    assert bridge.get_proposal(proposal.proposal_id) is proposal
    assert bridge._ledger[proposal.proposal_id]["state"] == "stopped"
    codes = [e.get("code") for e in bridge.audit if e["event"] == "rejected"]
    assert codes[-1] == "stopped_during_apply"
