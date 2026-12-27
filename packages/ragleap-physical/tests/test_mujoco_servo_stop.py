"""stop() on the MuJoCo servo adapter holds the joints with zero velocity. Simulation only."""
import pytest

pytest.importorskip("mujoco")
from test_adapter_conformance import CASES  # noqa: E402

SERVO = [case for case in CASES if case.name.startswith("mujoco_servo")]


@pytest.mark.parametrize("case", SERVO, ids=lambda case: case.name)
def test_stop_leaves_the_velocity_at_zero_and_does_not_move_the_joints(case):
    adapter = case.factory()
    first = adapter.observe_raw()
    target = adapter.targets()[0]
    start = next(e["pos"] for e in first["entities"] if e["id"] == target)
    adapter.apply(target, "set_position_target", start + 0.1)
    adapter.advance(first["sim_time_s"] + 0.05, 10000)
    moving = adapter.observe_raw()["entities"]
    assert any(abs(e["vel"]) > 1e-3 for e in moving)
    adapter.stop()
    held = adapter.observe_raw()["entities"]
    assert all(e["vel"] == 0.0 for e in held)
    assert [e["pos"] for e in held] == [e["pos"] for e in moving]
