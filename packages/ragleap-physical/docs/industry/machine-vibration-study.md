# Synthetic machine-tool vibration

`VibratingFakeMachineToolAdapter` in
`ragleap_physical.adapters.machine_vibration` adds a read-only
`vibration_rms` observation in m/s to the existing fake machine. The original
adapter and its sensor set remain unchanged. The model ID
`machine_tool_wear_vibration` distinguishes observations from the two models.

The modeled RMS velocity level is **invented**: 0.002 m/s plus
0.0002 (m/s)/µm of simulated tool wear and independent uniform noise in
[−0.001, +0.001] m/s, clipped to [0, 0.1] m/s. Noise is determined by the
simulation seed and part number, so repeated observation at the same state
does not advance the random wear process. It is not an RMS calculation on
a sampled waveform, a calibration for any equipment, or a new control input.

## Toy next-part forecast

From the package directory:

```sh
PYTHONPATH=src python examples/machine_vibration_study.py
```

On CPython 3.12.16, ten seeds and 100 forecasts per seed gave the following
mean absolute errors in µm. The age-only estimate uses a nominal 0.35 µm
per part. The sensor estimate inverts the known synthetic calibration and
adds the same nominal next-part increment. Neither sees the next-part wear
until scoring. No threshold or coefficient was fitted to the scores.

| Scenario | Age only | Vibration |
| --- | ---: | ---: |
| Default accelerating wear with occasional bursts | 3.575 | 2.533 |
| Near-linear wear without bursts | 0.494 | 2.509 |

The sensor helped in the default scenario, but its noise made the forecast
worse with near-linear wear. Both conclusions describe only this simulator
and this experiment. No real machine, hardware, maintenance decision,
or physical sensor was evaluated.
