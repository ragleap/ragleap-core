"""The backlash axis: which way the output follows the motor, and how fast.

Two properties of the model, pinned with exact numbers from the model's own constants (backlash 0.02 rad, stiffness
100 N*m/rad, load 1 N*m, so the output settles half a backlash plus load over stiffness, 0.02 rad, behind the motor):

* the output is pushed from the side the motor comes from, for a positive and for a negative direction;
* the output never moves faster than ``output_speed_rad_s`` per second, so never more than that times dt in one step.

No pytest features are used, so the file also runs on a plain runner.
"""
import math

from ragleap_physical.adapters.backlash_compliance import FakeBacklashComplianceAxisAdapter

TARGET = "joint_1"


def test_the_output_settles_behind_the_motor_on_the_side_it_came_from():
    for start in (0.5, -0.5):
        adapter = FakeBacklashComplianceAxisAdapter(position_rad=start)
        adapter.apply(TARGET, "set_position_target", 0.0)
        adapter.advance(1.0, 100_000)
        settle = adapter.backlash_rad / 2.0 + adapter.load_torque_nm / adapter.stiffness_nm_per_rad
        assert math.isclose(adapter.motor_position, 0.0, abs_tol=1e-12)
        assert math.isclose(adapter.position, math.copysign(settle, start), abs_tol=1e-9), (start, adapter.position)


def test_the_output_moves_no_faster_than_its_speed_limit():
    limit_speed, dt = 0.5, 0.01
    adapter = FakeBacklashComplianceAxisAdapter(position_rad=0.5, output_speed_rad_s=limit_speed, dt_s=dt)
    adapter.apply(TARGET, "set_position_target", 0.0)
    biggest, previous = 0.0, adapter.position
    for _ in range(100):
        adapter.advance(adapter.t + dt, 1)
        biggest = max(biggest, abs(adapter.position - previous))
        assert abs(adapter.position - previous) <= limit_speed * dt + 1e-12, (adapter.t, adapter.position - previous)
        previous = adapter.position
    assert math.isclose(biggest, limit_speed * dt, rel_tol=1e-9)    # the limit is reached, so the bound is not vacuous


def test_after_a_move_the_output_sits_at_or_beyond_the_edge_of_the_backlash_gap():
    # a clamped step lands exactly on the edge of the gap, never inside it: only the side the motor came from is a valid edge
    for start in (0.5, -0.5):
        adapter = FakeBacklashComplianceAxisAdapter(position_rad=start)
        adapter.apply(TARGET, "set_position_target", 0.0)
        edge = adapter.backlash_rad / 2.0 + adapter.load_torque_nm / adapter.stiffness_nm_per_rad
        moved, previous = 0, adapter.position
        for _ in range(100):
            adapter.advance(adapter.t + adapter.dt_s, 1)
            if adapter.position != previous:
                moved += 1
                assert abs(adapter.motor_position - adapter.position) >= edge - 1e-9, (start, adapter.t)
            previous = adapter.position
        assert moved >= 10     # the output really followed the motor
