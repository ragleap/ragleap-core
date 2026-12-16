# Ideal backlash and compliance axis

`FakeBacklashComplianceAxisAdapter` is a deterministic, simulation-only rotary-axis model. The command sets a motor-side angle; the observed joint angle is the output side. It uses the existing Bridge and envelope and never clamps a requested target.

## Model

- Backlash is a total angular gap `b`; the half-gap is `b/2`.
- Spring deflection is `δ = max(0, |θ_motor − θ_output| − b/2)`.
- Transmitted output torque is `τ = min(k × δ, τ_max)`, where `k` is torsional stiffness in N·m/rad.
- A fixed resisting load `τ_load` holds the output until transmitted torque exceeds that load. The output then follows the motor-side angle toward the spring/load equilibrium, at a bounded output speed.

The envelope position bounds are on the output joint in radians. Its generic `force_max` is compared with the predicted peak transmitted output torque in N·m. The motor position and spring measurements are also exposed as separate sensors.

## Limits

The model is a quasi-static kinematic approximation: it omits inertia, acceleration, damping, variable loads, gear geometry, and material hysteresis. Every parameter is invented. It is not a physics engine, a safety certification, or evidence about real hardware.
