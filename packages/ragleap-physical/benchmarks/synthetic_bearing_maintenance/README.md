# Synthetic bearing-maintenance logs (issue #1151)

## What

AI-assisted contribution by Youssef Faouzi, under the repository MIT licence.
Adapted from the contributor's independent issue #1151 feasibility prototype;
no third-party data or machine model is included. All parameters and labels
are invented. This generator/replay description is not an equipment model.
The follow-up predictor comparison is described in [EXPERIMENT.md](EXPERIMENT.md).

`generate(seed, scenario)` returns two immutable tuples, each with 120 records
at invented 60-second intervals. `Sample` has only time, vibration velocity
(m/s) and dimensionless load. `Evaluation` holds time, latent wear, maintenance
and the evaluation label separately. `telemetry_csv(samples)` produces plain
ASCII bytes for the existing `FakeCsvReplayAdapter`. `make_replay(data)` uses a
fixed specification, no ignored columns, and a 120-row cap. It does not add a
parser, a command, a target or a write path.

Five invented scenarios: healthy, progressive wear, benign load shift, sensor
spikes, and weak wear response combined with a load shift. The wear scenarios
reset at index 95. A positive label means latent wear >= 0.65 at the current
sample or any of the next five samples; the last five labels are unknown
(`None`) rather than assumed negative. These labels and scenario names are
not telemetry columns and must not become predictor features.

## Limits

Simulation only. No hardware, network, sleep, third-party runtime dependencies,
protected-core edits or physical claims. Seed range is 0 to 2**32 - 1;
serializer accepts a sequence of 1–120 telemetry samples, strictly increasing integer times
from 0 to 7140, vibration 0–0.1 m/s and load 0–1. These are invented benchmark
limits, not equipment specifications. Non-sequence inputs are refused with
ValueError before iteration. CSV is kept inside the upstream parser's
caps. Reproducibility is asserted within the tested environment, not across
arbitrary Python versions. Gaussian noise is invented, not calibrated.

## Tested

From `packages/ragleap-physical`, install the existing test extra and run:

```sh
python -m pytest -q benchmarks/synthetic_bearing_maintenance
python benchmarks/synthetic_bearing_maintenance/breakcheck.py --evidence /path/outside/checkout/mutation-evidence
```

Use a new evidence directory. The mutation script compiles every modified
source in a disposable copy, verifies pristine tests first, requires pytest
exit 1 and failing JUnit test cases without errors/skips, and preserves logs
and diffs. `--generator-only` runs only the standalone generator mutations;
it is not evidence of replay compatibility.

## Not tested yet

See [EXPERIMENT.md](EXPERIMENT.md) for the separate predictor evaluation
and its qualification limitations. No claim about real equipment, cost or waste is made.
Refs #1151.
