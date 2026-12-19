"""The backlash/compliance axis is an invented, simulation-only model."""
import pytest

from ragleap_physical import Bridge, Capability, Envelope, EnvelopeViolation, ExpectedOutcome
from ragleap_physical.adapters import FakeBacklashComplianceAxisAdapter

from helpers import Clock


def make_adapter(**kwargs):
    params = {
        "backlash_rad": 0.02,
        "stiffness_nm_per_rad": 100.0,
        "load_torque_nm": 1.0,
        "max_torque_nm": 100.0,
        "motor_speed_rad_s": 1.0,
        "output_speed_rad_s": 1.5,
        "dt_s": 0.1,
    }
    params.update(kwargs)
    return FakeBacklashComplianceAxisAdapter(**params)


def make_bridge(*, force_max=12.0, pos_min=-1.0, pos_max=1.0):
    adapter = make_adapter()
    config = {
        "envelope_version": 0,
        "allowed_commands": ["set_position_target"],
        "targets": {"joint_1": {
            "pos_min": pos_min,
            "pos_max": pos_max,
            "vel_max": 1.2,
            "force_max": force_max,
        }},
        "rate": {"max_commands_per_s": 5},
        "episode": {"max_sim_time_s": 100.0, "max_steps": 10_000},
        "on_violation": "reject",
    }
    return Bridge(
        adapter,
        Envelope(config),
        org_id="org_demo",
        max_capability=Capability.CONTROL,
        clock=Clock(),
    ), adapter


def propose(bridge, value):
    now = bridge.observe().sim_time_s
    return bridge.propose(
        requested_by="employee:operator",
        target="joint_1",
        command="set_position_target",
        value=value,
        unit="rad",
        expected_outcome=ExpectedOutcome("joint_1", "pos", value - 0.04, value + 0.01, "rad", now + 1.5),
    )


def test_backlash_and_stiffness_set_output_deflection_and_transmitted_torque():
    adapter = make_adapter()
    before = adapter.observe_raw()
    prediction = adapter.dry_run("joint_1", "set_position_target", 0.5, 1.5, 30)

    assert prediction.final_pos == pytest.approx(0.48)
    assert prediction.max_abs_vel == pytest.approx(1.0)
    assert prediction.max_abs_force == pytest.approx(11.0)
    assert prediction.reached_time
    assert adapter.observe_raw() == before

    adapter.apply("joint_1", "set_position_target", 0.5)
    assert adapter.advance(1.5, 30)
    observed = adapter.observe_raw()
    assert observed["entities"][0]["pos"] == pytest.approx(0.48)
    values = {sensor["id"]: sensor["value"] for sensor in observed["sensors"]}
    assert values["motor_position"] == pytest.approx(0.5)
    assert values["spring_deflection"] == pytest.approx(0.01)
    assert values["transmitted_torque"] == pytest.approx(1.0)


def test_bridge_enforces_output_axis_limits_before_applying():
    bridge, adapter = make_bridge()
    proposal = propose(bridge, 0.5)
    bridge.approve(proposal, "person:alice")
    result = bridge.apply(proposal)

    assert result.state == "verified"
    assert adapter.position == pytest.approx(0.48)
    assert adapter.applied == [("joint_1", "set_position_target", 0.5)]


def test_envelope_rejects_peak_spring_torque_without_applying():
    bridge, adapter = make_bridge(force_max=10.0)
    proposal = propose(bridge, 0.5)
    bridge.approve(proposal, "person:alice")
    with pytest.raises(EnvelopeViolation) as exc:
        bridge.apply(proposal)

    assert exc.value.code == "force"
    assert adapter.position == 0.0
    assert adapter.applied == []


def test_envelope_rejects_out_of_range_motor_target_without_clamping():
    bridge, adapter = make_bridge()
    with pytest.raises(EnvelopeViolation) as exc:
        propose(bridge, 1.5)

    assert exc.value.code == "range"
    assert adapter.position == 0.0
    assert adapter.applied == []


def test_reversal_traverses_backlash_before_the_output_reverses():
    adapter = make_adapter(dt_s=0.01)
    adapter.apply("joint_1", "set_position_target", 0.5)
    assert adapter.advance(1.0, 200)
    held_position = adapter.position
    assert held_position == pytest.approx(0.48)

    adapter.apply("joint_1", "set_position_target", -0.5)
    assert adapter.advance(1.02, 10)
    assert adapter.position == held_position
    assert adapter.motor_position == pytest.approx(0.48)


def test_invalid_configuration_targets_and_step_counts_are_refused_without_mutation():
    for kwargs in (
        {"backlash_rad": -0.01},
        {"backlash_rad": 1.1},
        {"stiffness_nm_per_rad": 0.0},
        {"load_torque_nm": 101.0},
        {"max_torque_nm": float("inf")},
        {"motor_speed_rad_s": 0.0},
        {"dt_s": True},
        {"position_rad": 4.0},
    ):
        with pytest.raises(ValueError):
            make_adapter(**kwargs)

    adapter = make_adapter()
    before = adapter.observe_raw()
    for value in (float("nan"), float("inf"), True, "0.5", 4.0):
        with pytest.raises(ValueError):
            adapter.apply("joint_1", "set_position_target", value)
        assert adapter.observe_raw() == before
    for steps in (-1, True, 100_001):
        with pytest.raises(ValueError):
            adapter.advance(1.0, steps)
        assert adapter.observe_raw() == before
