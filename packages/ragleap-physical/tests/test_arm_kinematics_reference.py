"""Compare the stand-in arms with independent planar closed-form kinematics."""
import math

import pytest

from ragleap_physical.adapters.fake import FakeArm3Adapter, FakeArmAdapter


def _closed_form(lengths, joint_angles, base_z=1.0):
    angle = 0.0
    x, z = 0.0, base_z
    for length, joint_angle in zip(lengths, joint_angles):
        angle += joint_angle
        x += length * math.cos(angle)
        z -= length * math.sin(angle)
    return x, z


def _assert_end_effector_matches(adapter, lengths, joint_angles):
    sensors = {sensor["id"]: sensor["value"] for sensor in adapter.observe_raw()["sensors"]}
    expected_x, expected_z = _closed_form(lengths, joint_angles)
    assert sensors["ee_x"] == pytest.approx(expected_x, rel=0, abs=1e-12)
    assert sensors["ee_y"] == pytest.approx(0.0, rel=0, abs=1e-12)
    assert sensors["ee_z"] == pytest.approx(expected_z, rel=0, abs=1e-12)


@pytest.mark.parametrize(
    "angles",
    [
        pytest.param((0.0, 0.0), id="fully-stretched"),
        pytest.param((0.0, math.pi), id="folded"),
        pytest.param((1e-8, -2e-8), id="near-singular"),
        pytest.param((0.4, -0.7), id="general-pose"),
    ],
)
def test_two_link_standin_matches_independent_closed_form(angles):
    _assert_end_effector_matches(FakeArmAdapter(pos=angles), (0.5, 0.4), angles)


@pytest.mark.parametrize(
    "angles",
    [
        pytest.param((0.0, 0.0, 0.0), id="fully-stretched"),
        pytest.param((0.0, math.pi, -math.pi), id="folded"),
        pytest.param((1e-8, -2e-8, 1e-8), id="near-singular"),
        pytest.param((0.4, -0.7, 0.2), id="general-pose"),
    ],
)
def test_three_joint_standin_matches_independent_closed_form(angles):
    _assert_end_effector_matches(FakeArm3Adapter(pos=angles), (0.4, 0.3, 0.2), angles)
