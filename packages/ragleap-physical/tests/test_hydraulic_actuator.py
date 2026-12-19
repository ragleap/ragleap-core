"""The rotary actuator is an ideal, invented model; it is not validated hardware behavior."""
import math

import pytest

from ragleap_physical import Bridge, Capability, Envelope, EnvelopeViolation, ExpectedOutcome
from ragleap_physical.adapters import FakeHydraulicRotaryActuatorAdapter

from helpers import Clock


def make_adapter(**kwargs):
    parameters = {
        "pressure_pa": 1_000_000.0,
        "flow_m3_s": 1e-4,
        "displacement_m3_per_rad": 1e-4,
        "dt_s": 0.1,
    }
    parameters.update(kwargs)
    return FakeHydraulicRotaryActuatorAdapter(**parameters)


def make_bridge(*, force_max=150.0, pos_min=-1.0, pos_max=1.0):
    adapter = make_adapter()
    config = {
        "envelope_version": 0,
        "allowed_commands": ["set_position_target"],
        "targets": {"joint_1": {
            "pos_min": pos_min,
            "pos_max": pos_max,
            "vel_max": 1.1,
            "force_max": force_max,
        }},
        "rate": {"max_commands_per_s": 5},
        "episode": {"max_sim_time_s": 100.0, "max_steps": 10_000},
        "on_violation": "reject",
    }
    bridge = Bridge(
        adapter,
        Envelope(config),
        org_id="org_demo",
        max_capability=Capability.CONTROL,
        clock=Clock(),
    )
    return bridge, adapter


def propose(bridge, target):
    now = bridge.observe().sim_time_s
    return bridge.propose(
        requested_by="employee:operator",
        target="joint_1",
        command="set_position_target",
        value=target,
        unit="rad",
        expected_outcome=ExpectedOutcome(
            "joint_1", "pos", target - 0.01, target + 0.01, "rad", now + 1.0
        ),
    )


def test_pressure_and_flow_determine_output_torque_and_speed():
    adapter = make_adapter()
    before = adapter.observe_raw()
    assert before["entities"][0]["pos_unit"] == "rad"
    assert before["sensors"] == [{
        "id": "output_torque_capacity",
        "kind": "torque",
        "value": 100.0,
        "unit": "N*m",
    }]
    prediction = adapter.dry_run("joint_1", "set_position_target", 0.2, 0.2, 10)

    assert prediction.final_pos == pytest.approx(0.2)
    assert prediction.max_abs_vel == pytest.approx(1.0)
    assert prediction.max_abs_force == pytest.approx(100.0)
    assert prediction.reached_time is True
    assert adapter.observe_raw() == before  # dry-run does not mutate state
    assert math.isclose(1_000_000.0 * 1e-4, 100.0)  # P*displacement = N*m
    assert math.isclose(1e-4 / 1e-4, 1.0)  # Q/displacement = rad/s


def test_bridge_approval_path_moves_only_within_the_envelope():
    bridge, adapter = make_bridge()
    proposal = propose(bridge, 0.5)
    bridge.approve(proposal, "person:alice")
    result = bridge.apply(proposal)

    assert result.state == "verified"
    assert adapter.position == pytest.approx(0.5)
    assert adapter.applied == [("joint_1", "set_position_target", 0.5)]


def test_envelope_rejects_position_outside_the_allowed_range_without_clamping():
    bridge, adapter = make_bridge()
    with pytest.raises(EnvelopeViolation) as exc:
        propose(bridge, 1.5)

    assert exc.value.code == "range"
    assert adapter.position == 0.0
    assert adapter.applied == []


def test_envelope_rejects_excess_output_torque_before_apply():
    bridge, adapter = make_bridge(force_max=50.0)
    proposal = propose(bridge, 0.5)
    bridge.approve(proposal, "person:alice")
    with pytest.raises(EnvelopeViolation) as exc:
        bridge.apply(proposal)

    assert exc.value.code == "force"
    assert adapter.position == 0.0
    assert adapter.applied == []


def test_configuration_and_commands_refuse_invalid_values_without_mutation():
    for kwargs in (
        {"pressure_pa": 0.0},
        {"pressure_pa": float("inf")},
        {"flow_m3_s": 0.0},
        {"displacement_m3_per_rad": 0.0},
        {"dt_s": True},
        {"dt_s": 1e-12},
        {"position_rad": 4.0},
        {"position_min_rad": 1.0, "position_max_rad": -1.0},
        {"position_min_rad": -1e9, "position_max_rad": 1e9},
    ):
        with pytest.raises(ValueError):
            make_adapter(**kwargs)

    adapter = make_adapter()
    before = adapter.observe_raw()
    for value in (float("nan"), float("inf"), True, "0.5", 4.0):
        with pytest.raises(ValueError):
            adapter.apply("joint_1", "set_position_target", value)
        assert adapter.observe_raw() == before
    with pytest.raises(ValueError):
        adapter.apply("not_a_joint", "set_position_target", 0.5)
    with pytest.raises(ValueError):
        adapter.apply("joint_1", "unsupported", 0.5)


def test_advance_rejects_bad_targets_and_excessive_step_counts_without_mutation():
    adapter = make_adapter()
    before = adapter.observe_raw()
    for target in (-1.0, float("inf"), True, "1.0"):
        with pytest.raises(ValueError):
            adapter.advance(target, 10)
    for steps in (-1, True, 100_001):
        with pytest.raises(ValueError):
            adapter.advance(1.0, steps)
    assert adapter.observe_raw() == before


def test_stop_holds_position_and_blocks_commands_until_cleared():
    adapter = make_adapter()
    adapter.apply("joint_1", "set_position_target", 1.0)
    adapter.advance(0.2, 10)
    held = adapter.position
    adapter.stop()
    assert adapter.advance(1.0, 100) is False
    assert adapter.position == held
    with pytest.raises(ValueError, match="stopped"):
        adapter.apply("joint_1", "set_position_target", 0.0)
    adapter.clear_stop()
    assert adapter.apply("joint_1", "set_position_target", 0.0) is None
