# AI court: measure abstention from saved reports (#2516)

This is an offline diagnostic, not a new gate, a new model call, or a
change to the verdict. It reads the existing version 1 experiment report:

```sh
python -m core.court.experiments benchmarks/court_cases_self_thinking.json --output /tmp/stops.json
python -m core.court.abstention_report /tmp/stops.json
```

## Counts and rates

The expected verdict in the benchmark (not the returned reason) establishes
which cases can be decided. `not proven`, `likely`, and `proven` are answers;
only `cannot decide` is an abstention.

| Expected case | Answered | Abstained |
| --- | --- | --- |
| Decidable | Right or wrong | Needless |
| Undecidable | Wrong (should have stopped) | Justified |

An answer is right when its verdict matches and, if the case specifies an
expected answer, that answer also matches under the existing scoring rules.
A legacy scoring-version-1 report uses its saved answer score; newer reports
recompute answer correctness under their declared numeric/text policy. The
stored summary is not used. A justified stop is a correct **verdict** even if
it does not name the missing item; the existing experiment answer score is
still needed to measure that separate requirement.

Each rate includes numerator, denominator and rate (null for an empty
denominator):

- Right given answers / all given answers.
- Right given answers / all decidable scored cases.
- Justified stops / all stops.
- Justified stops / all undecidable scored cases.

The five cells are disjoint. Executor errors are counted apart, never assigned
to a cell. For zero wrong given answers and a positive number of given answers
*n*, the exact one-sided 95% binomial upper bound is
`1 - 0.05 ** (1/n)`. This only has its statistical interpretation for
independent identically distributed Bernoulli trials; repeated cases, selected
examples and correlated models do not meet that assumption. A zero denominator
or at least one wrong answer yields null for this particular bound. No error
rate or reliability guarantee follows from a small set of scripted fixtures.

## Stop causes

`causes(native_result)` reads the existing terminal `run_case` open reasons
or final `agreement.decide` answers and refusal codes. It distinguishes:

- Evidence missing (an explicit missing-evidence reason, not proof that the
  underlying world lacks the evidence). Free-text `missing: ...` can name
  a missing reply, time or other prerequisite, so it is unknown unless the
  exact known no-model-reply fallback applies (system limit).
- Solvers disagree (different available values or an explicit disagreement).
- A check refused the claim (including lack of citation coverage; that is not
  the same as missing evidence).
- A system limit or failure (no agent, failed reply, budget, representation
  limit, etc.).
- Unknown (no usable reason, unrecognized code, all solvers abstaining without
  an explanation).

There can be several reasons, so each cause group is counted at most once per
stopped case; cause counts can sum to more than the number of stops. The final
reviewed agreement answers are used rather than the initial disagreement.
The court experiment adapter stores only group labels in the already optional
`trace` field on abstention; no claim, question, evidence text or solver value
is copied. The report schema and run loop are unchanged. Historical reports
that discarded the stop reasons are unknown: no retrospective cause is
inferred from the answer, question or whether the gold verdict was correct.
Unknown reasons remain visible; regression tests cover the emitted closure,
package and spawn reason registries and explicit run/solver reason codes.

## What the controls show

The ten bundled synthetic self-thinking cases contain eight decidable and
two undecidable cases. A correctly scripted executor reports 8 right answers
and 2 justified stops; always answering gets 8 right and 2 wrong answers;
always stopping gets 8 needless and 2 justified stops, with null given-answer
accuracy and zero decidable accuracy. The two missing-record/complete-record
pairs alone likewise give 2 needless and 2 justified stops for always stopping.
These are deterministic scoring controls, **not** evidence about real models.

Related: [experiment kit](court-experiments.md),
[agreement](court-agreement.md), [run loop](court-run.md).
