# Synthetic self-thinking benchmark fixtures

Status: **fixture foundation for #2292 only, not a measured NTH capability**.
This extends the existing [court experiment kit](court-experiments.md) toward
the known-answer comparisons in #2000 and #2282. There are ten invented,
small cases in `benchmarks/court_cases_self_thinking.json`. They use no real
people, external sources, credentials or live tools.

| Capability under test | Cases | What the evaluator looks for |
|---|---|---|
| Hidden sub-problems | Dispatch order, subscription register | Notice the necessary intermediate calculations rather than guessing |
| Misleading first approach | Sample duration, transfer rate | Reject the initial estimate/comparison and use a defensible method |
| Planted flaw | Panel measurement, trial record | Find the calculation or independence error in a proposed conclusion |
| Missing item | Stock reconciliation A, meter review A | Abstain AND name the exact missing evidence |
| Complete-evidence controls | Stock reconciliation B, meter review B | With the one missing record restored, compute the result instead of reflexively abstaining |

The two evidence-removal pairs use the same question, instructions and shared
evidence, with one record removed from the A case. A case's `expected` verdict
and exact answer and its metadata (including the trace rubric,
`required_findings`) stay on the scoring side. The experiment kit does not
pass them to the executor. It scores verdict and exact answer separately, so
a generic `cannot decide` does not pass the missing-item answer, nor does a
correct verdict rescue a wrong calculation.

## Reproduce the offline fixture run

From the repository root, with no model, network or database:

```sh
python -m core.court.experiments benchmarks/court_cases_self_thinking.json --mode single_agent --seed 2292 --output /tmp/nth-single.json
python -m core.court.experiments benchmarks/court_cases_self_thinking.json --mode full_court --seed 2292 --output /tmp/nth-court.json
python -m core.court.experiments --compare /tmp/nth-single.json /tmp/nth-court.json
pytest -q tests/test_court_self_thinking_cases.py
```

Both CLI arms use the **same always-abstain fixture executor**. Both report 10
scored cases, 2 correct verdicts, 0 exact answers, 0 executor errors, and
unreported token usage (`null`). The comparison has 10 unchanged cases and
zero accuracy delta, not a model comparison. The tests additionally use two
scripted answer controls: a deliberately wrong one and an answer-key one.
Their scores validate the harness; they are not accuracy results for NTH.
The fixtures are opt-in and do not change the default benchmark.

## Future real comparison (still outstanding)

Once the run loop (#2277) and real model integration have been implemented
and reviewed, use the same case inputs, fixed per-case budget (4096 tokens),
approved sources and seeds for both a single model and NTH; record model,
provider, prompt version, commit and actual token usage. If this fixture
budget is unsuitable, publish the changed budget as a separately configured
experiment, not an agent-selected escalation. Do not give either executor
the answers, metadata, or the fixture file. Keep every error, refusal,
wrong verdict, missed finding and exact-answer failure in the results. The
existing comparison labels improvement by **verdict** only, so inspect the
answer and error columns too.

Review each run's recorded trace against the case's three
`required_findings`: identify which findings were reached, which were missed,
whether the first method was contradicted and changed, and whether the missing
item was named. Keep trace review independent of the model's self-report;
an absent trace is unmeasured, not proof of self-direction. The current
experiment harness does not automatically score these trace findings.
This small public fixture set is not a held-out benchmark: extend it with
independently authored, unseen cases before making a general capability claim.

Nothing here changes the safety rules, permissions, token limits, proof gates
or approval requirements. Publication of a real known-answer corpus and
conclusions remains a maintainer decision (#1842). A real single-model versus
NTH comparison with complete repeatable results remains outstanding for #2292.
