# The court as an experiment executor

Status: **library only, nothing calls it yet** (#1838, #2000). `core/court/court_executor.py` plays each benchmark case of [the experiment kit](court-experiments.md) through [the run loop](court-run.md), so the court itself can be measured, not a separate script.

`make(callbacks, engine_check=True, strict_value_binding=False)` returns an executor for `experiments.run_experiment`. `callbacks` are those of [court roles](court-roles.md). Each case is written to the database as a real case: use a test database.

- A closed run with a short answer is reported as `proven` with that answer. Everything else is `cannot decide`.
- By default the short value is associated with the admitted final claim but its semantic support is unchecked. A trusted host may opt in to `make(callbacks, strict_value_binding=True)` for the deliberately narrow explicit-value check described in [the run loop](court-run.md). This may refuse correct values in ordinary prose; the default preserves eligibility for those replies. The strict option does not change the proof, independent relevance or closure checks and cannot be enabled or disabled from model replies or benchmark data.
- The default run loop cannot say `likely` or `not proven`, so cases that expect those count as wrong verdicts.
- A trusted host may opt in to `make(callbacks, comparison=spec)` for the narrow synthetic arithmetic contract below.
- A run that stops with an error is counted as an error, not as an answer.
- The run loop accepts a question of at most 400 characters after stripping surrounding whitespace, even though the experiment kit permits 5000 characters including whitespace. The executor checks this limit before creating a ledger case or invoking any callbacks; the full original question is passed through if accepted. A longer question raises `QuestionTooLong`, which the kit reports as `question_too_long` and counts in `summary.question_too_long` (a subset of errors, excluded from scoring). No question is truncated.

## Synthetic counterevidence (proposed narrow slice, #2624)

`spec = SyntheticComparison(("E1", "E2"), "E3")` from `core.court.counterevidence`
compares the exact product of two synthetic quantities with a minimum (one
factor instead checks a quantity directly). `spec.question` and `spec.rules`
are the exact question and rule: the contract does not interpret arbitrary
prose. All and only the named, distinct evidence refs must be intact benchmark
primary records, with exact text of the form `synthetic quantity: 12`. The
final claim must cite the whole comparison and pass the existing proof,
relevance, cross-examination and closure-engine gates. If the checked product
is below the minimum, the benchmark verdict is `not proven` with the computed
short answer; otherwise it is `proven`. Unbound, missing, changed, invalid or
unreviewed evidence and an open run give `cannot decide`, never a negative
finding inferred from silence. An auditable note records the comparison
outcome, claim, refs and evidence digests for a checked result; the evidence
snapshot and note are held under the case and evidence locks. No final verdict is written to
the ledger.

The opt-in comparison is host configuration, not a model response or an
experiment expected value/metadata. It is not a general contradiction or
alternative-explanation detector and does not make any finding about people.
It does not change the default executor, enable a product feature, or resolve
the maintainer's decisions on the proposed known-answer set (#1842).

## Limits

Not run with a real model yet. A score on these made-up cases does not show accuracy on real problems.
