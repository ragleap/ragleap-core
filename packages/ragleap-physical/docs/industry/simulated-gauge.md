# Simulated gauge measurement uncertainty

The fake machine tool keeps its true simulated part error separate from the
measurement exposed as the `measured_error` sensor. Scrap counts use the
simulated part error. The optional gauge settings only change what a
controller would read, not the wear, the part error, or the scrap decision.

Opt in by importing the adapter from its own module. The original
`FakeMachineToolAdapter` and package exports are unchanged:

```python
from ragleap_physical.adapters.machine_gauge import GaugeFakeMachineToolAdapter

gauge = GaugeFakeMachineToolAdapter(
    seed=7, measure_every=5, burst_prob=0, meas_sigma=1,
    gauge_resolution_um=0.5, gauge_drift_um_per_part=0.125,
)
gauge.advance(5, 5)
reading = next(s for s in gauge.observe_raw()["sensors"] if s["id"] == "measured_error")
assert reading["value"] == 5.5  # invented example, not hardware data
```

When a measurement is due:

1. The existing seeded Gaussian repeatability error uses `meas_sigma`
   (standard deviation in micrometres).
2. `gauge_drift_um_per_part` adds a signed linear calibration offset
   multiplied by the total number of simulated parts. Replacing the cutting
   tool does not recalibrate the gauge.
3. `gauge_resolution_um` rounds the result to the nearest resolution step,
   with ties rounded to an even step for exactly represented ties.

Both new settings default to zero, which preserves the original readings.
The resolution is limited to [0, 1,000,000] µm and the drift to
[-1,000,000, +1,000,000] µm per part. These broad limits bound synthetic
parameters, not real instrument specifications; one metre already far exceeds
the model's micrometre scale. A nonzero resolution no wider than one
floating-point spacing at the current reading leaves that reading unchanged,
rather than dividing by an unrepresentably fine step.
Between samples, the last displayed measurement and its age are unchanged
by the new settings.

## Small reproducible example

Values are invented. Linux x86-64, CPython 3.12.16, seed 7, one measurement
every five parts, with `burst_prob=0`. The last column uses 1 µm repeatability
standard deviation, 0.125 µm drift per part, and 0.5 µm resolution.

| Part | Gauge without repeatability noise | Gauge with 1 µm repeatability noise | Same noise, with resolution and drift |
| ---: | ---: | ---: | ---: |
| 5 | 4.516937 µm | 5.087496 µm | 5.5 µm |
| 10 | 3.972241 µm | 2.482498 µm | 3.5 µm |
| 15 | 2.254714 µm | 2.774865 µm | 4.5 µm |

The three runs had the same simulated wear at those samples and zero scrap.
This demonstrates a possible change in the controller's input, not an
improvement in controller decisions, a real gauge calibration, or a physical
accuracy claim.
