# Invented thermal-drift study

This is a simulation-only sensitivity check, not a thermal model or a claim
about a real machine. The adapter adds a configured positive bias of
`thermal_drift_um_per_part` micrometres after each part. It defaults to zero.
The bias represents machine warm-up, so replacing a tool resets tool wear and
offset but does not reset the machine's accumulated drift.

The table below was generated with CPython 3.13.11, pytest 9.2.0 and
`ragleap-physical` 0.0.7.

The controller observes a gauge reading every five parts. It proposes an
offset change only when the absolute measured error exceeds 3 µm, limits each
change to 4 µm, and sends each change through the Bridge approval path. It has
no direct access to the model's thermal bias. Each cell below sums five
deterministic seeds (1–5) over 150 parts per seed.

| Invented drift (µm/part) | No correction: scrap parts | Approved controller: scrap parts |
| ---: | ---: | ---: |
| 0.00 | 628 | 123 |
| 0.08 | 652 | 198 |
| 0.20 | 673 | 252 |
| 0.50 | 698 | 506 |
| 1.00 | 717 | 692 |

The controller reduced scrap by about 70% at 0.08 µm/part, but by only about
3.5% at 1.00 µm/part. This small seeded study shows the chosen controller can
compensate for slow drift in this toy model and loses most of that benefit at
the fastest tested rate. Five seeds are not independent field observations,
and the rates, noise, wear, tolerances and controller are invented.

Reproduce from the package directory with the package installed:

```sh
python benchmarks/thermal_drift_study.py
python -m pytest tests/test_machine_tool.py tests/test_thermal_drift_study.py -q
```

Versions: the table above was reproduced on Linux with Python 3.10.12.
