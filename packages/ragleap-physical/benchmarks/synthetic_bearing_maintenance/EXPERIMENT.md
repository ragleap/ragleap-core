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
they are not a general untrusted-data validator. The chosen grid and models
are fixed for this experiment, not optimized on the held-out results. The
scenario family, noise, wear and maintenance model are all invented. The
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

Local standalone tests: 50 passed (39 existing generator + 11 new predictor
and evaluator tests). Sixteen deliberate mutations detected in valid scratch
copies. The first mutation command timed out after 14 complete pairs; the
remaining cases ran with the same harness and all saved reports were checked.

The subsequent OSC-05F Windows qualification at commit
`7849ab22fd1d889348c12ebb5f9f5685dcf74568` used Python 3.12.10, pytest
9.2.0 and ragleap-physical 0.0.7: 65 focused tests (including five replay
parity tests), 30 deliberate mutations, and full package regression
(970 passed, 160 skipped, two xfailed). Official mypy 2.4.1 found no issues
in 21 source files. Two reports were byte-identical within that environment
(SHA-256 `aebbe7abefe238de406d6b32bf0c9cc89a438888fddf2f877fa41ace34a39575`);
thresholds and confusion counts matched the Linux Python 3.13.5 run. This is
not a guarantee of reproducibility across arbitrary versions or machines.

## Not tested yet

The subsequent serializer input guard and centralized replay test assertions
requested after PR #1868 require checkout requalification. The synthetic
generation and scoring algorithms are unchanged. No real-equipment results
are claimed. The final claim and `docs/claims.json` entry are for maintainer
review.
