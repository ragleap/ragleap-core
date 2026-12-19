"""The gear model keeps motor-side and output-side values explicit and invented."""
import pytest

from ragleap_physical import Bridge, Capability, Envelope, EnvelopeViolation, ExpectedOutcome
from ragleap_physical.adapters import FakeGearedJointAdapter

from helpers import Clock


def make_adapter(**kwargs):
    params = {
        "motor_torque_nm": 5.0,
        "motor_speed_rad_s": 10.0,
        "gear_ratio": 10.0,
        "efficiency": 0.8,
        "dt_s": 0.1,
    }
    params.update(kwargs)
    return FakeGearedJointAdapter(**params)


def make_bridge(*, force_max=50.0, pos_min=-1.0, pos_max=1.0):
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
        expected_outcome=ExpectedOutcome("joint_1", "pos", value - 0.01, value + 0.01, "rad", now + 1.0),
    )


def test_ratio_and_efficiency_convert_motor_values_to_output_values():
    adapter = make_adapter()
    raw = adapter.observe_raw()
    values = {sensor["id"]: sensor for sensor in raw["sensors"]}
    assert values["motor_torque_nm"]["value"] == 5.0
    assert values["output_torque_capacity_nm"]["value"] == pytest.approx(40.0)
    assert values["motor_speed_rad_s"]["value"] == 10.0
    assert values["output_speed_limit_rad_s"]["value"] == pytest.approx(1.0)
    assert values["motor_torque_nm"]["unit"] == values["output_torque_capacity_nm"]["unit"] == "N*m"
    assert values["motor_speed_rad_s"]["unit"] == values["output_speed_limit_rad_s"]["unit"] == "rad/s"

    prediction = adapter.dry_run("joint_1", "set_position_target", 0.2, 0.2, 10)
    assert prediction.final_pos == pytest.approx(0.2)
    assert prediction.max_abs_vel == pytest.approx(1.0)
    assert prediction.max_abs_force == pytest.approx(40.0)  # the envelope sees output torque, not motor torque
    assert adapter.observe_raw() == raw


def test_bridge_uses_output_torque_and_speed_limits_for_approved_motion():
    bridge, adapter = make_bridge()
    proposal = propose(bridge, 0.5)
    bridge.approve(proposal, "person:alice")
    result = bridge.apply(proposal)

    assert result.state == "verified"
    assert adapter.position == pytest.approx(0.5)
    assert adapter.applied == [("joint_1", "set_position_target", 0.5)]


def test_envelope_rejects_excess_output_torque_without_applying_the_target():
    bridge, adapter = make_bridge(force_max=30.0)
    proposal = propose(bridge, 0.5)
    bridge.approve(proposal, "person:alice")
    with pytest.raises(EnvelopeViolation) as exc:
        bridge.apply(proposal)

    assert exc.value.code == "force"
    assert adapter.position == 0.0
    assert adapter.applied == []


def test_envelope_rejects_output_position_outside_its_range():
    bridge, adapter = make_bridge()
    with pytest.raises(EnvelopeViolation) as exc:
        propose(bridge, 1.5)

    assert exc.value.code == "range"
    assert adapter.position == 0.0
    assert adapter.applied == []


def test_model_requires_efficiency_below_one_and_rejects_invalid_inputs():
    for kwargs in (
        {"motor_torque_nm": 0.0},
        {"motor_speed_rad_s": float("inf")},
        {"gear_ratio": 0.5},
        {"gear_ratio": 1001.0},
        {"efficiency": 0.0},
        {"efficiency": 1.0},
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


def test_advance_rejects_bad_time_and_step_counts_without_mutation():
    adapter = make_adapter()
    before = adapter.observe_raw()
    for target in (-1.0, float("inf"), True, "1.0"):
        with pytest.raises(ValueError):
            adapter.advance(target, 10)
    for steps in (-1, True, 100_001):
        with pytest.raises(ValueError):
            adapter.advance(1.0, steps)
    assert adapter.observe_raw() == before
