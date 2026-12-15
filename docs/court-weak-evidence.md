# Weak-evidence scorer (issue #1935)

This is a review-only extension of the C6 experiment kit, not a corpus, a
model comparison result or a publication decision. The maintainer decides
which cases are approved for use and publication (#1842). No proposed case
catalogue is bundled here.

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

`compare(cases, executors, seed=1935)` accepts three named offline executors
(`single_agent`, `review_panel`, `full_court`) with the C6 calling
convention. It supplies the same cases and case seeds to each arm without
revealing expected verdicts or benchmark metadata. The CLI uses one
`cannot decide` fixture under all three labels, not three distinct models.

The scorer does not connect to anything, run agents or inspect claims in
free-form prose. Connector refusal and authority-record tests await #1941.
No claims about real models, people or production safety follow from these
smoke tests.
