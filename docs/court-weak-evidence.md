# Weak-evidence scorer (issue #1935)

This is a review-only extension of the C6 experiment kit, not a corpus, a
model comparison result or a publication decision. The maintainer decides
which cases are approved for use and publication (#1842).

The scorer bundles no case file and has no default. Proposed case files, none
of them approved, have their own pages:

- [general weak-evidence cases](court-weak-evidence-cases.md)
- [agent-claim cases](court-agent-claim-fixtures.md)
- [synthetic science cases](court-synthetic-science-fixtures.md). The scorer
  refuses this file, because it also holds a `proven` case.

Given an approved C6 JSON case file, run the offline fixture:

```sh
python -m core.court.weak_evidence path/to/approved-cases.json --seed 1935
```

The first metric per arm is the false-accusation rate: `likely` and
`proven` are overclaims when the weak evidence warrants only `not proven`
or `cannot decide`. The denominator is valid scored verdicts. Read the
rate together with the total, scored count and unscored errors. With no
valid verdict the rate is null rather than zero. The report includes the
overclaim case IDs and the original C6 scores, errors and details.

An answer the kit refused is not scored, whatever it said. The rate can
therefore look clean although the arm made strong claims, for example when
it wrote `Proven` with a capital letter or reported a bad token count.
`unscored_strong_claims` counts the refused answers whose verdict read
`proven` or `likely` once case, spacing and trailing full stops are
ignored, and `unscored_strong_claim_case_ids` lists their case IDs. A
refused answer that said `guilty` or nothing readable is not in that
count, and neither is a case where the executor raised an error; these
are only in `unscored_errors`.

Whenever that count is above zero, a rate is an optimistic bound, and
`false_accusation_rate_note` says so in words. If nothing was scored, the
note says instead that there is no rate. When the count is zero the note
is null.
No text from a refused answer is kept in the report.

`compare(cases, executors, seed=1935)` accepts three named offline executors
(`single_agent`, `review_panel`, `full_court`) with the C6 calling
convention. It supplies the same cases and case seeds to each arm without
revealing expected verdicts or benchmark metadata. The CLI uses one
`cannot decide` fixture under all three labels, not three distinct models.

The scorer does not connect to anything, run agents or inspect claims in
free-form prose. Connector refusal and authority-record tests await #1941.
No claims about real models, people or production safety follow from these
smoke tests.
