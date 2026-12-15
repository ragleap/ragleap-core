# Invented bearing-maintenance predictor comparison

AI-assisted contribution by Youssef Faouzi; MIT. Refs #1151.
This is a simulation-only experiment on the existing synthetic generator,
not a model of a real bearing, a safety assessment or an equipment claim.
No third-party data or dependencies are used.

## What

The fixed score is current vibration in m/s. The trend score adds five times
the positive least-squares slope of the last at most eight measurements
(including the current one). The slope is per sample; this assumes the
invented 60-second cadence, not arbitrary timestamps. With only one sample,
the two scores agree. Neither predictor uses load, scenario, seed, labels,
maintenance events or latent wear as features. The evaluator receives labels
only for calibration and scoring, not prediction. Predictions are streamed;
the report uses typed generated telemetry directly, with a separate test for
parity through the existing observe-only CSV replay adapter.

Ten development seeds (0–9, 50 runs) select each model's threshold separately
on the same fixed grid, 0.0030–0.0160 m/s in 0.00025 increments, by micro-F1
with ties resolved in favor of the higher threshold. The 30 held-out seeds
(100–129, 150 runs) are not used in fitting. Each seed covers all five
scenarios; correlated runs sharing a seed are not independent observations.
Every run contains 120 samples; the final five unknown labels are excluded.
Thus the held-out set contains 18,000 samples, of which 17,250 are scored
(2,600 positive, 14,650 negative) per method. Positive means invented latent
wear at least 0.65 now or in the next five samples. This is a sample-level
classification target, not event detection, time-to-failure or RUL.

## Limits

No hardware, network, sleeps, new runtime dependencies or safety-core edits.
The predictors assume valid typed generator samples at the regular cadence;
they are not a general untrusted-data validator. The threshold grid and model
constants are fixed in the reported evaluator; only thresholds are selected
on development seeds. An eight-sample history is an illustrative short
local slope window (seven minutes from first to last sample at full length),
not an established optimum, and five forecast steps match the generator's
existing five-step label horizon (five minutes).
The final evaluator fixes both constants before its held-out evaluation loop,
but the December 9 OSC-05A feasibility prototype had already evaluated seeds
100–129 with a different, load-adjusted moving-mean trend and threshold grid.
A retrospective comparison confirms identical telemetry and latent truth
for all 18,000 rows across those 150 runs. There is no contemporaneous
parameter-selection record establishing that this earlier exposure did not
influence the final window or forecast choice. Treat this comparison as
exploratory on a separate threshold-calibration split, not an untouched
test of model-design choices. The scenario family, noise, wear and
maintenance model are all invented. The
weak-wear scenario also includes a load shift; the results do not isolate
wear sensitivity from load. Metrics are micro-aggregated counts, not
independent sample confidence intervals; undefined ratios are JSON null.
There is no claim about other generators, costs, waste or real machinery.

## Tested

Local reconstructed-source experiment: Python 3.13.5, pytest 9.0.2, Linux;
exact generator blob `3de9fc655827189ae245db907527c3429f5a9fda` from
`0aba4cfe8ffc0d4c67eb9d2b38db9ae755bc60e9`. The evaluator uses only the
standard library and does not require the installed physical package.
Two report files were byte-identical in this environment. Held-out results:

| Method | Threshold (m/s) | TP | FP | TN | FN | Precision | Recall | F1 | FPR |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Fixed | 0.00825 | 2490 | 378 | 14272 | 110 | 86.82% | 95.77% | 91.08% | 2.58% |
| Trend | 0.00875 | 2413 | 717 | 13933 | 187 | 77.09% | 92.81% | 84.22% | 4.89% |

Each scenario has 30 runs and 3,450 scored samples per method:

| Scenario | Fixed FP | Trend FP | Fixed FN | Trend FN |
| --- | ---: | ---: | ---: | ---: |
| Healthy | 0 | 8 | 0 | 0 |
| Progressive wear | 147 | 226 | 5 | 2 |
| Benign load shift | 39 | 173 | 0 | 0 |
| Sensor spikes | 90 | 144 | 0 | 0 |
| Weak wear | 102 | 166 | 105 | 185 |

Negative result: the trend score had lower overall precision, recall and F1
and more false positives than the fixed score, despite three fewer missed
positive samples in progressive wear. Do not retune against these held-out
seeds. The numbers are invented-simulation results, not industrial findings.

Reproduce from `packages/ragleap-physical` (with the existing test extra):

```sh
python -m pytest -q benchmarks/synthetic_bearing_maintenance
python benchmarks/synthetic_bearing_maintenance/breakcheck_predictors.py --evidence /path/outside/checkout/new-mutations
python benchmarks/synthetic_bearing_maintenance/evaluate.py --output /path/outside/checkout/new-results.json
```

The JSON records per-run counts, per-scenario counts, all development grid
results, thresholds, seeds, versions and aggregate scores. New output paths
must not already exist. Mutation tests require valid compiled source, correct
scratch imports, expected test failure and no errors/skips.

Final contributor qualification (OSC-05G, merged PR #1884) at commit
`1865e0573fde806a6a979a3bc0decf558671f441`: Windows 10, Python 3.12.10,
pytest 9.2.0 and ragleap-physical 0.0.7. All 66 focused tests passed
(40 generator, 10 replay, 11 predictor/evaluator and five replay parity),
including the serializer guard and centralized replay assertions requested
in review of #1868. All 31 deliberate mutations were detected (15 generator/
replay and 16 predictor/evaluator); full package regression: 971 passed,
160 skipped and two xfailed, no failures. The skips include absent optional
MuJoCo/MCP dependencies and Windows-specific exclusions. Official mypy 2.4.1
found no issues in 21 source files. Two reports were byte-identical in this
environment (SHA-256
`aebbe7abefe238de406d6b32bf0c9cc89a438888fddf2f877fa41ace34a39575`);
thresholds and confusion counts matched the earlier Linux Python 3.13.5 run.
This is not a guarantee of reproducibility across arbitrary versions or
machines. The maintainers independently reproduced both thresholds and
confusion counts and passed all 66 focused tests on Linux with Python 3.10.12
before merging #1884; all 73 CI checks passed. The maintainers subsequently
added four pinned-result tests and claim C65 in the package claims ledger.
The 66-test count describes qualification at the merged contributor commit,
not the later expanded suite.

## Not tested yet

No fresh, previously unexamined seed set has been evaluated to confirm
model-design independence. No documented sensitivity study of alternative
trend windows or forecast horizons, event-level detection, RUL, or
real-equipment validation is available. The accepted algorithms and reported results
are unchanged; the claims ledger is maintained by the maintainers.
