# ragleap-physical: a Gymnasium-style wrapper for the simulated machine tool

**Status: pre-alpha, simulation only. AI-assisted contribution, MIT. Refs #1137.**

This note describes `benchmarks/machine_tool_learning/`: a wrapper for reinforcement-learning experiments on the
simulated machine tool, three fixed baseline policies and their report. It adds no behaviour to the safety layer.
None of `envelope.py`, `bridge.py`, `tools.py`, `mcp_server.py` or `observation.py` is changed.

## 1. What it is

`MachineToolEnv` has the API shape of Gymnasium, with no dependency on it:

- `reset(seed)` returns `(obs, info)`.
- `step(action)` returns `(obs, reward, terminated, truncated, info)`.
- `action_space` is a `Box` from -10 to 10 um: the requested change of the tool offset. An action of exactly 0.0 sends no command.
- `observation_space` is a dict of `Box` entries: offset, gauge reading, reading age, tool age, scrap count, time since the last change, simulated time.

It wraps `FakeMachineToolAdapter` (and subclasses, such as the thermal one) and nothing else. It lives in
`benchmarks/`, so it is not in the wheel, not exported from the package and not part of the public API snapshot.
Section 10 of `phase0-interface.md` planned this: "Reward and training code live outside the bridge".

## 2. It sits outside the safety layer

Every non-zero action becomes a `Proposal` and goes through `Bridge.propose`, `Bridge.approve` and `Bridge.apply`.
The envelope checks it at propose time and again at apply time, and the bridge runs its dry run and outcome check.

- An envelope refusal comes back as `info["refused"] = True`, `info["refusal_code"]` (for example `step` or `range`) and a reward penalty of 0.5. Nothing reaches the adapter.
- A stop ends the episode: `terminated = True` and `info["stopped"] = True`. The wrapper never calls `clear_stop()`. After a stop, `reset()` raises `SafetyStop`: the experiment needs a new wrapper.
- The wrapper never clamps an action. The action box is wider than the envelope's 4 um step on purpose, so the envelope, not the wrapper, decides.

Time passes by the machine's own clock. One step is one gauge period: 5 parts, 5 s of simulated time. An applied
change is checked one part later, inside `Bridge.apply`. The rest of the period is made by `adapter.advance`, the way
`benchmarks/thermal_drift_study.py` runs the machine. That call makes parts. It sends no command, and a stopped
machine makes no parts. The bridge's clock follows simulated time, so the time to live, the rate limit and the audit
times are the same on every run.

A test checks that every command the adapter received has a `verified` or `failed` record in the bridge's audit, and
that the offset never passes the envelope's range. `breakcheck_learning.py` changes one line at a time in a copy and
checks that a named test fails. Changing the wrapper to call `adapter.apply` directly is one of its rows.

## 3. The approval caveat

The bridge needs an approval for every command. A person cannot approve 800 commands one by one, so the wrapper
takes the approver as a required argument with no default, for example `MachineToolEnv(approver="person:alice")`.
It refuses any id that is not a `person:` id, with `ConfigError`, before it builds anything. It uses that id for
every proposal of the run. The requester is `agent:policy`.

The approval is a named person's standing approval for the run. That person approves the whole experiment, given
once at the start, and every proposal the bridge validates during the run is approved in their name. Each
`approved` audit record names them. An automated id such as `experiment:auto` is not accepted: an approval must
name a person (S2 in `docs/safety-invariants.md`), and an automated id would make an approval that no one gave look
normal.

What this does not do:

- It is not a per-command approval. Within the run, only the envelope and the stop refuse.
- The wrapper checks only the form of the id, with the same rule the operator console applies to its people. It cannot know that the named person agreed. Whoever starts the run is responsible for naming the person who did.
- The Bridge has no standing approval. Whether it should have one is an open decision. This form stays in `benchmarks/` and must not become a pattern for anything outside simulation.

It is acceptable only in simulation, for these reasons:

- The bridge refuses any adapter whose `simulated` flag is not exactly `True`, when it is built and again before every command (S13).
- The wrapper builds a bridge when it is constructed, so a non-simulated adapter is refused before any episode starts.

A trained policy is trusted no more than a language model: outside this wrapper, its outputs are proposals for a
named person to approve one by one.

## 4. Task and reward

The task is to keep the parts in tolerance while the tool wears. The reward for one step uses observed values only:

```text
reward = -|gauge reading| / 10 um - 1 x (new scrap parts) - 0.5 x (1 if the bridge refused the command, else 0)
```

10 um is the adapter's default scrap tolerance and only scales the reward. An episode is 40 steps (200 parts) and
ends with `truncated = True`.

## 5. Baselines

Three fixed policies, seeds 0 to 19, 20 episodes each. Full report: `benchmarks/machine_tool_learning/BASELINES.md`;
results: `baselines.json`.

| Policy | Return mean | Return stdev | Refused | Scrap (of 4000 parts) |
| --- | ---: | ---: | ---: | ---: |
| random | -461.8 | 62.9 | 495 | 3421 |
| hold | -457.6 | 55.8 | 0 | 3491 |
| proportional | -214.8 | 54.7 | 281 | 1449 |

Two negative results. The random policy was refused in 495 of its 800 steps and did no better than holding still.
The proportional policy was refused with code `range` in all 20 episodes: the tool wears past what the 60 um offset
range can correct, and changing the tool is a human action the wrapper does not offer.

## 6. What it does not cover

- No claim about real machines and no sim-to-real claim. The wear model and its numbers are invented.
- No training algorithm and no learning library. The baselines are fixed rules.
- One simulated machine, one tool, one command (`set_tool_offset`). No tool change.
- No GPU and no Gymnasium registration. Code written for Gymnasium may need a thin adapter (for example, for its space classes).
- The baseline numbers were checked on CPython 3.12 and 3.10 on one macOS machine. Other platforms run the same check in CI; floating returns are compared to a relative 1e-9.
- A stop is seen when the machine does not make the parts of the step. An adapter whose `advance` ignores a stop would hide it.
