# Baselines for the machine-tool learning wrapper

AI-assisted contribution, MIT. Refs #1137. Simulation only: an invented wear model, not a real machine.

This report runs three fixed policies through `MachineToolEnv`, the Gymnasium-style wrapper in
`machine_tool_env.py`. Nothing is learned. The numbers are a floor that a learning method would have to beat,
and two of them are negative results. The design and its limits are in
[`docs/design/learning-wrapper.md`](../../docs/design/learning-wrapper.md).

## Setup

- Machine: `FakeMachineToolAdapter` with its default parameters (one tool, gauge every 5 parts, scrap if the part error is above 10 um).
- Envelope: `set_tool_offset` only, offset within -60 to 60 um, at most 4 um per change, at least 5 s between changes.
- Approver: a named person, given with `--approver person:...` (required, no default). It is that person's standing approval of the whole run, given once at the start: every validated proposal is approved in their name. The results do not depend on which person it is, so `baselines.json` does not store it. See the caveat in the design note.
- One step is 5 parts (5 s of simulated time). An episode is 40 steps (200 parts).
- Seeds 0 to 19, one episode per seed and policy (20 episodes per policy, 800 steps, 4000 parts).
- Reward per step: minus the absolute gauge reading divided by 10 um, minus 1 per new scrap part, minus 0.5 if the bridge refused the command.

## Policies

- `random`: uniform over the action box, -10 to 10 um. The box is wider than the 4 um step limit on purpose.
- `hold`: never asks for a change.
- `proportional`: when the gauge reading is fresh and above 3 um in size, ask for a change equal to the reading, at most 4 um. The numbers are copied from `benchmarks/thermal_drift_study.py` and were not tuned here.

## Results

Return is the sum of rewards over one episode. Stdev is the sample standard deviation over the 20 episodes.
Refused and applied count commands. Scrap counts parts over all 20 episodes.

| Policy | Episodes | Return mean | Return stdev | Return min | Return max | Refused | Applied | Scrap |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| random | 20 | -461.8 | 62.9 | -587.1 | -352.6 | 495 | 305 | 3421 |
| hold | 20 | -457.6 | 55.8 | -598.2 | -408.9 | 0 | 0 | 3491 |
| proportional | 20 | -214.8 | 54.7 | -335.4 | -161.0 | 281 | 303 | 1449 |

Refusal codes: random 495 `step`; proportional 281 `range`. No episode ended with a stop.

## What the numbers say

Negative result: the random policy was refused in 495 of its 800 steps, all with code step, and its mean return
was no better than holding still. The envelope refused every change above 4 um. No command passed it.

Negative result: the proportional policy was refused with code range 281 times, in all 20 episodes. The tool wears
faster as it wears. Near the end of each episode the error grows past what the 60 um offset range can correct.
Changing the tool is a human action (`replace_tool()` on the operator side), and the wrapper does not offer it.
The policy also keeps asking for a 4 um change when a smaller one would still fit. It is not tuned.

The proportional policy had the best mean return and about 42% of the scrap of holding still. That is one
untuned controller on one invented model. It says nothing about real machines.

## Versions

The committed `baselines.json` was written on CPython 3.12.13, macOS 26.6.2 on arm64, `ragleap-physical` 0.0.7
(this branch). A run on CPython 3.10.20 on the same machine gave identical results apart from the environment block.
`test_learning_baselines.py` runs the experiment again and compares it with the file, so every CI job repeats the
check. Integer counts must match exactly; floating returns must match to a relative 1e-9.

## Reproduce

From `packages/ragleap-physical`, with the package installed:

```sh
python benchmarks/machine_tool_learning/learning_baselines.py --approver person:alice
python benchmarks/machine_tool_learning/learning_baselines.py --approver person:alice --check
python -m pytest benchmarks/machine_tool_learning -q
```
