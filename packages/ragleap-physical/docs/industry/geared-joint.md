# Ideal geared-joint model

`FakeGearedJointAdapter` is a deterministic, simulation-only reduction gear. The constructor's torque and speed values are on the **motor side**. The observation and envelope limits are on the **output-joint side**.

## Equations

For motor torque `T_m`, motor speed `ω_m`, gear ratio `G` (motor speed divided by output speed), and efficiency `η`:

- Output torque capacity: `T_out = T_m × G × η` in N·m.
- Output speed limit: `ω_out = ω_m ÷ G` in rad/s.
- Each `dt_s` step moves toward the approved output angle by at most `ω_out × dt_s`.

The envelope's position bounds use radians. Its generic `force_max` is compared with `T_out` in N·m, never with `T_m`. Keep the envelope inside the adapter's travel, which defaults to −π through π rad. A human must still approve each command.

## Limits

All parameters are invented. Bounds are motor torque at most 1,000,000 N·m, motor speed at most 1,000 rad/s, ratio at most 1,000, efficiency strictly between 0 and 1, step size from 1 μs to 1 s, and 100,000 steps per advance. Travel is capped at ±1,000,000 rad. The model has a fixed motor torque, speed, ratio, and efficiency; it omits acceleration, load, friction, backlash, thermal effects, and gear failure. It is not a physics engine, a safety certification, or evidence about real hardware.
