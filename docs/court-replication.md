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
with different expected verdicts, answers, unit policies or scoring-rule versions, are refused (`case_mismatch`); a malformed report
is `bad_report` with the side named. Neither input is changed.

Per case it reports:

- `same_verdict`: both runs gave the same verdict.
- `same_cited_evidence`: both runs cited the same evidence refs in their claims. `null` when
  either run reported no claims: missing is not zero.
- `known_answer`: the legacy **verdict-only** result: `both_correct`, `both_wrong_same`
  (stable but wrong), `both_wrong_different`, or `split` (one verdict right, one wrong).
  These counters do not establish that a numerical or textual answer was correct.

Only cases scored on both sides count toward agreement. An executor error on either side is
counted in `errors_first` or `errors_second` and is never counted as agreement. The summary
lists `disagreement_case_ids`. Disagreement is a result and a signal to ask for more evidence,
not an error to hide. `same_model` is `true`, `false`, or `null` when either config names no
model.

On known-answer cases this also measures stability: two runs that agree on a wrong verdict are
stable, not right, and are counted apart from `both_correct`.

### Answer agreement (offline, issue #2421)

The additive `answer_agreement` object in each case compares the saved answer strings,
not their verdicts or saved `correct_answer` flags. It uses the existing experiment
answer matcher (case and spacing folding, or exact numeric equality for well-formed scalars; explicit unit policy when provided). The current strict matcher recomputes saved answers, including legacy reports; legacy and new scoring-rule versions are never paired. It does not judge semantic equivalence, select evidence, or verify formulas.

- `first` and `second`: each is `correct`, `wrong`, `missing` (absent, null, or
  blank answer on a known-answer case), `error` (failed executor), or `not_applicable`
  (no expected answer).
- `same_answer`: true or false when both sides supplied a nonblank answer to the
  same known-answer case; otherwise null.
- `outcome`: `both_correct`, `both_wrong_same`, `both_wrong_different`, or `split`
  for compared answers. Otherwise, `error` takes priority over `not_applicable`,
  which takes priority over `missing`; each side's separate status remains visible.

For example, two "proven" verdicts with answers "5" and "5.0" to a case whose expected
answer is "4" still count as legacy verdict agreement, but their answer outcome is
`both_wrong_same`, not `both_correct`.

The nested summary `answer_agreement` counts every pair outcome once, plus
`compared`, `same_answer`, and `agreement_rate` (same answers / compared answers,
null when no answer pairs can be compared). Agreement on wrong answers contributes
to the agreement rate, not to correctness; missing and failed cases remain visible
and are excluded from the rate.

This is additive reporting only. Existing verdict/evidence fields, closure
conditions and runtime adjudication are unchanged. The report neither establishes
independent-model correctness nor claims that issue #2421 is resolved.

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
