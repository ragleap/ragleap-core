# AI court: blind independent replication

Issue #1927, built on the [C6 experiment kit](court-experiments.md). Plain code in
`core/court/replication.py`: no network, no database and no model of its own. Nothing in
the product calls it yet; it measures whatever executors the caller passes in.

## replicate

`replicate(cases, first_executor, second_executor, mode="single_agent", seed=0, first_config=None, second_config=None)`
plays the same cases through two separate `run_experiment` calls with the same mode and seed. Each
run keeps its own report, config and token totals. The second executor receives only the case
input (id, title, question, rules of proof, token budget, evidence), exactly as the first one
did, and never the first run's claims, votes or verdict. Record the model of each run in its
config (`{"model": ...}`) so the result shows whether the replication used a different model,
which is the stronger check (#1938).

It returns `{"ok": true, "kind": "court_replication", "first": <report>, "second": <report>, "agreement": <agreement>}`.
An executor that is not callable is refused with `bad_executor`.

## agreement

`agreement(first, second)` compares two saved `court_experiment_report`s of the same cases, so
it also works on runs made elsewhere or at another time. Reports over different case ids, or
with different expected verdicts or answers, are refused (`case_mismatch`); a malformed report
is `bad_report` with the side named. Neither input is changed.

Per case it reports:

- `same_verdict`: both runs gave the same verdict.
- `same_cited_evidence`: both runs cited the same evidence refs in their claims. `null` when
  either run reported no claims: missing is not zero.
- `known_answer`: `both_correct`, `both_wrong_same` (stable but wrong), `both_wrong_different`,
  or `split` (one run right, one wrong).

Only cases scored on both sides count toward agreement. An executor error on either side is
counted in `errors_first` or `errors_second` and is never counted as agreement. The summary
lists `disagreement_case_ids`. Disagreement is a result and a signal to ask for more evidence,
not an error to hide. `same_model` is `true`, `false`, or `null` when either config names no
model.

On known-answer cases this also measures stability: two runs that agree on a wrong verdict are
stable, not right, and are counted apart from `both_correct`.

## Command line

```sh
python -m core.court.replication first-report.json second-report.json
```

Exit 0 when the comparison happened, 2 when an input could not be used. Low agreement is a
result, not a failure.

## Not covered yet

"Same missing evidence?" is not compared, because the executor contract has no field for it.
That waits for C11 (#1846). A same-model replication says little about independence; the
report makes that visible instead of hiding it.
