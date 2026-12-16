"""The gripper is an invented, simulation-only hinged-jaw contact model."""
import pytest

from ragleap_physical import Bridge, Capability, Envelope, EnvelopeViolation, ExpectedOutcome
from ragleap_physical.adapters import FakeGripperAdapter

from helpers import Clock


def make_adapter(**kwargs):
    params = {
        "contact_angle_rad": 0.4,
        "stiffness_n_per_rad": 100.0,
        "max_speed_rad_s": 0.2,
        "dt_s": 0.01,
        "position_rad": 0.8,
    }
    params.update(kwargs)
    return FakeGripperAdapter(**params)


def make_bridge(*, force_max=15.0, pos_min=0.0, pos_max=1.0):
    adapter = make_adapter()
    config = {
        "envelope_version": 0,
        "allowed_commands": ["set_position_target"],
        "targets": {"gripper_1": {
            "pos_min": pos_min,
            "pos_max": pos_max,
            "vel_max": 0.25,
            "force_max": force_max,
        }},
        "rate": {"max_commands_per_s": 5},
        "episode": {"max_sim_time_s": 10.0, "max_steps": 10_000},
        "on_violation": "reject",
    }
    return Bridge(
        adapter,
        Envelope(config),
        org_id="org_demo",
        max_capability=Capability.CONTROL,
        clock=Clock(),
    ), adapter


def propose(bridge, opening_angle, until=3.0):
    now = bridge.observe().sim_time_s
    return bridge.propose(
        requested_by="employee:operator",
        target="gripper_1",
        command="set_position_target",
        value=opening_angle,
        unit="rad",
        expected_outcome=ExpectedOutcome(
            "gripper_1", "pos", opening_angle - 0.001, opening_angle + 0.001, "rad", now + until
        ),
    )


def test_open_and_close_positions_have_expected_contact_force_without_clamping():
    adapter = make_adapter()
    before = adapter.observe_raw()
    opened = adapter.dry_run("gripper_1", "set_position_target", 0.8, 0.1, 20)
    assert opened.final_pos == pytest.approx(0.8)
    assert opened.max_abs_force == 0.0

    closed = adapter.dry_run("gripper_1", "set_position_target", 0.2, 3.0, 400)
    assert closed.final_pos == pytest.approx(0.2)
    assert closed.max_abs_force == pytest.approx(20.0)
    assert adapter.observe_raw() == before


def test_bridge_allows_open_and_safe_close_after_human_approval():
    bridge, adapter = make_bridge()
    opening = propose(bridge, 0.8, until=0.1)
    bridge.approve(opening, "person:alice")
    assert bridge.apply(opening).state == "verified"

    closing = propose(bridge, 0.3)
    bridge.approve(closing, "person:alice")
    assert bridge.apply(closing).state == "verified"
    assert adapter.position == pytest.approx(0.3)
    assert adapter.applied == [
        ("gripper_1", "set_position_target", 0.8),
        ("gripper_1", "set_position_target", 0.3),
    ]


def test_bridge_rejects_force_above_limit_instead_of_clamping_or_applying():
    bridge, adapter = make_bridge(force_max=15.0)
    proposal = propose(bridge, 0.2)
    bridge.approve(proposal, "person:alice")
    with pytest.raises(EnvelopeViolation) as exc:
        bridge.apply(proposal)

    assert exc.value.code == "force"
    assert adapter.position == 0.8
    assert adapter.applied == []


def test_bridge_rejects_opening_angle_outside_position_envelope():
    bridge, adapter = make_bridge(pos_max=0.9)
    with pytest.raises(EnvelopeViolation) as exc:
        propose(bridge, 1.0)

    assert exc.value.code == "range"
    assert adapter.position == 0.8
    assert adapter.applied == []


def test_invalid_configuration_targets_and_step_counts_are_refused():
    for kwargs in (
        {"contact_angle_rad": -0.01},
        {"contact_angle_rad": 1.2, "position_max_rad": 1.0},
        {"stiffness_n_per_rad": 0.0},
        {"max_speed_rad_s": float("inf")},
        {"dt_s": True},
        {"position_rad": 1.2},
    ):
        with pytest.raises(ValueError):
            make_adapter(**kwargs)

    adapter = make_adapter()
    before = adapter.observe_raw()
    for value in (float("nan"), float("inf"), True, "0.2", 1.2):
        with pytest.raises(ValueError):
            adapter.apply("gripper_1", "set_position_target", value)
        assert adapter.observe_raw() == before
    for steps in (-1, True, 100_001):
        with pytest.raises(ValueError):
            adapter.advance(1.0, steps)
        assert adapter.observe_raw() == before
