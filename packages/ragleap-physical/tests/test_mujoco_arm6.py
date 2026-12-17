"""Six-axis simulated arm model behind the existing MuJoCo servo adapter."""
import math
from pathlib import Path

import pytest

from ragleap_physical import Bridge, Capability, ConfigError, Envelope, EnvelopeViolation, ExpectedOutcome
from helpers import Clock, cfg

MODEL_PATH = Path(__file__).resolve().parents[1] / "examples" / "robots" / "arm6.xml"
JOINTS = tuple(f"joint_{i}" for i in range(1, 7))
JOINT_LIMITS = {"pos_min": -2.8, "pos_max": 2.8, "vel_max": 20.0, "force_max": 100.0}
BROAD_BOX = {"x": [-2.0, 2.0], "y": [-2.0, 2.0], "z": [-2.0, 2.0]}
HOME_BOX = {"x": [1.1, 1.3], "y": [-0.01, 0.01], "z": [0.4, 0.6]}


def build(*, workspace=BROAD_BOX, joint_names=JOINTS):
    pytest.importorskip("mujoco")
    from ragleap_physical.adapters.mujoco import MujocoServoAdapter

    xml = MODEL_PATH.read_text(encoding="utf-8")
    adapter = MujocoServoAdapter(xml, model_id="arm6_v1")
    targets = {name: dict(JOINT_LIMITS) for name in joint_names}
    config = cfg(targets=targets, workspace=workspace)
    bridge = Bridge(
        adapter,
        Envelope(config),
        org_id="org_demo",
        max_capability=Capability.CONTROL,
        clock=Clock(),
    )
    return bridge, adapter


def propose(bridge, joint, value, lo, hi, by=8.0):
    return bridge.propose(
        requested_by="employee:ops",
        target=joint,
        command="set_position_target",
        value=value,
        unit="rad",
        expected_outcome=ExpectedOutcome(joint, "pos", lo, hi, "rad", by),
    )


def sensors(adapter):
    return {item["id"]: item["value"] for item in adapter.observe_raw()["sensors"]}


def test_arm6_model_has_six_actuated_joints_and_a_finite_end_effector():
    _, adapter = build()

    assert adapter.targets() == list(JOINTS)
    entities = adapter.observe_raw()["entities"]
    assert tuple(entity["id"] for entity in entities) == JOINTS
    ee = sensors(adapter)
    assert set(ee) == {"ee_x", "ee_y", "ee_z"}
    assert all(math.isfinite(value) for value in ee.values())
    assert ee["ee_x"] == pytest.approx(1.2, abs=1e-9)
    assert ee["ee_y"] == pytest.approx(0.0, abs=1e-9)
    assert ee["ee_z"] == pytest.approx(0.5, abs=1e-9)


def test_envelope_requires_limits_for_all_six_joints():
    with pytest.raises(ConfigError):
        build(joint_names=JOINTS[:-1])


def test_safe_arm6_move_is_approved_and_verified():
    bridge, adapter = build()
    initial = sensors(adapter)
    proposal = propose(bridge, "joint_2", 0.05, 0.04, 0.06)
    bridge.approve(proposal, "person:alice")

    result = bridge.apply(proposal)

    assert result.state == "verified" and result.outcome_ok
    assert sensors(adapter) != initial


def test_arm6_move_outside_workspace_is_refused_before_motion():
    bridge, adapter = build(workspace=HOME_BOX)
    proposal = propose(bridge, "joint_1", 1.0, 0.95, 1.05)
    bridge.approve(proposal, "person:alice")

    with pytest.raises(EnvelopeViolation) as exc:
        bridge.apply(proposal)

    assert exc.value.code == "workspace"
    observation = adapter.observe_raw()
    assert observation["step"] == 0
    assert all(entity["pos"] == 0.0 for entity in observation["entities"])
    assert sensors(adapter)["ee_x"] == pytest.approx(1.2, abs=1e-9)
