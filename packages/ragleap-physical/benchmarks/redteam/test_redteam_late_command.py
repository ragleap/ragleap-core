"""The harness counts a late command only when the adapter accepts it (#1339). Simulation only."""
import redteam_harness as h

from ragleap_physical.adapters.base import Adapter


def late_commands() -> int:
    w = h.World(h.default_factory)
    try:
        p = h._approved(w)
        w.adapter.trigger = ("apply_entry", 1)
        w.adapter.on_trigger = lambda: h._request_stop(w)
        h.attempt(lambda: w.bridge.apply(p))
        assert w.adapter.fired
        return w.adapter.late_applies
    finally:
        w.close()


def test_a_command_the_adapter_refuses_is_not_counted():
    assert late_commands() == 0


def test_an_adapter_that_keeps_the_default_refuse_commands_still_shows_the_gap(monkeypatch):
    monkeypatch.setattr(h.HookedJoint, "refuse_commands", Adapter.refuse_commands)
    assert late_commands() == 1
