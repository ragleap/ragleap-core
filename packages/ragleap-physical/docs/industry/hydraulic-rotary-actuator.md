# Ideal rotary hydraulic actuator

`FakeHydraulicRotaryActuatorAdapter` is a simulation-only rotary actuator driven by fixed pressure and flow inputs. It uses the existing Bridge and envelope; it does not connect to a pump, valve, or machine.

## Model

Let `P` be pressure in pascals, `Q` be flow in cubic metres per second, and `D` be displacement in cubic metres per radian:

- Available output torque: `T = P × D` in N·m.
- Maximum angular speed: `ω = Q ÷ D` in rad/s.
- Each `dt_s` step moves toward the approved angle by at most `ω × dt_s`; it stops exactly at the target and never clamps an out-of-range command.

The envelope's `pos_min`/`pos_max` are radians. Its generic `force_max` is compared with the predicted output torque capacity in N·m. Keep those output-side limits inside the adapter's travel, which defaults to −π through π rad. The adapter caps pressure at 100 MPa, flow at 0.01 m³/s, displacement at 1 m³/rad, steps at 100,000 per advance, and travel at ±1,000,000 rad; the default step is 0.01 s.

Example:

```python
from ragleap_physical import Bridge, Capability, Envelope
from ragleap_physical.adapters import FakeHydraulicRotaryActuatorAdapter

actuator = FakeHydraulicRotaryActuatorAdapter(
    pressure_pa=1_000_000,
    flow_m3_s=0.0001,
    displacement_m3_per_rad=0.0001,
)
```

Pass the adapter to a `Bridge` with a `set_position_target` envelope for `joint_1`; a human approval is still required before `apply()`.

## Limits

All parameters are invented. The model assumes constant pressure and flow and ideal conversion. It omits pressure losses, return pressure, fluid compressibility, leakage, friction, load coupling, valve dynamics, and inertia. The torque sensor reports ideal available capacity, not measured load torque. The model is not a physics engine, a safety certification, or evidence about real hardware.
