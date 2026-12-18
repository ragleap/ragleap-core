# Synthetic wear study: noisy and sparse measurements

This is one repeatable run of [Section 2b of the wear-study notebook](wear_study.ipynb).
The gauge noise, simulated tool wear, tolerances and downtime are invented. The results
do not validate any actual gauge, tooling, machine or manufacturing process.

## Reproduce

Use Python 3.12.16 and NumPy 2.3.5 (the example was run on Linux x86-64). Open the
notebook and run from the beginning through Section 2b. Keep the notebook's default
600 parts per seed and unmodified tuning. The search uses seeds 0–49; the
evaluation uses seeds 1000–1199 for both policies in all six conditions. Each
gauge noise listed is a standard deviation. The predictor retains its base noise
assumption and neither policy is retuned after the measurement conditions change.

The winning tuning settings were:

```text
operator rule : {'frac': 0.05} | fixed tool life: {'life': 30} | kalman: {'lead': 0, 'deadband': 0.2, 'q_w': 1.0}
```

## Results

Lost parts is scrap plus the simulated production cost of tool changes. Means are
per 600 simulated parts. Delta is predictor minus rule, so a positive delta
favors the rule. The descriptive 95% percentile intervals resample paired
seed differences 2,000 times (bootstrap seed 0, no multiple-comparison adjustment).

| Noise (µm) | Measure every N parts | Rule mean | Predictor mean | Delta | Paired interval | Rule wins / ties / predictor wins |
|---:|---:|---:|---:|---:|:---:|---:|
| 1.0 | 5 | 78.98 | 81.06 | +2.08 | [+1.09, +3.10] | 69 / 86 / 45 |
| 1.0 | 25 | 493.24 | 101.86 | -391.38 | [-397.07, -385.65] | 0 / 0 / 200 |
| 3.0 | 5 | 88.98 | 89.28 | +0.30 | [-1.00, +1.66] | 72 / 17 / 111 |
| 3.0 | 25 | 494.81 | 154.35 | -340.46 | [-347.30, -334.04] | 0 / 0 / 200 |
| 6.0 | 5 | 144.79 | 170.63 | +25.84 | [+21.62, +29.85] | 155 / 3 / 42 |
| 6.0 | 25 | 500.46 | 248.81 | -251.65 | [-259.72, -244.27] | 0 / 0 / 200 |

The simple rule had lower mean loss in: 1.0 µm noise with sampling every 5 parts, 3.0 µm noise with sampling every 5 parts, 6.0 µm noise with sampling every 5 parts. For example, at 1.0 µm and a measurement
every 5 parts, the rule beat the predictor on 69 of 200 seeds.
Each scenario is kept in the table regardless of which policy did better.
