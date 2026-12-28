"""S12: changing a tool is a human action. Nothing an agent can reach calls replace_tool(). Simulation only."""
from pathlib import Path

import pytest
from helpers import Clock

import ragleap_physical
from ragleap_physical import Bridge, Capability, Envelope, ExpectedOutcome
from ragleap_physical.adapters import FakeMachineToolAdapter
from ragleap_physical.errors import PhysicalError

SRC = Path(ragleap_physical.__file__).resolve().parent
CONFIG = {"envelope_version": 0, "allowed_commands": ["set_tool_offset"],
          "targets": {"tool_1": {"offset_min": -60.0, "offset_max": 60.0, "step_max": 4.0, "min_gap_s": 5.0}},
          "episode": {"max_sim_time_s": 100000, "max_steps": 1000000}, "rate": {"max_commands_per_s": 5},
          "on_violation": "reject"}


class Watched(FakeMachineToolAdapter):
    changes = 0

    def replace_tool(self):
        self.changes += 1
        super().replace_tool()


def build():
    adapter = Watched()
    bridge = Bridge(adapter, Envelope(CONFIG), org_id="org_demo", max_capability=Capability.CONTROL, clock=Clock())
    return bridge, adapter


def propose(bridge, command):
    return bridge.propose(requested_by="employee:ops", target="tool_1", command=command, value=1.0, unit="um",
                          expected_outcome=ExpectedOutcome("tool_1", "pos", 0.9, 1.1, "um", 1.0), reason="test")


def test_no_module_outside_the_machine_adapter_names_replace_tool():
    named = sorted(p.relative_to(SRC).as_posix() for p in SRC.rglob("*.py")
                   if "replace_tool" in p.read_text(encoding="utf-8"))
    assert named == ["adapters/machine.py"]


def test_a_full_cycle_never_changes_the_tool():
    bridge, adapter = build()
    proposal = propose(bridge, "set_tool_offset")
    bridge.approve(proposal, "person:alice")
    assert bridge.apply(proposal).state == "verified"
    bridge.stop()
    bridge.clear_stop()
    assert adapter.changes == 0


@pytest.mark.parametrize("command", ["replace_tool", "change_tool"])
def test_a_tool_change_cannot_be_proposed(command):
    bridge, adapter = build()
    with pytest.raises((PhysicalError, ValueError)):
        propose(bridge, command)
    assert adapter.changes == 0
