# Synthetic known-answer science fixtures

This small fixture set exercises the existing [AI court experiment kit](ai-court.md)
without models, real people, or external sources. It is separate from the default
cases and contains two invented examples: a denominator reversal in an
inspection lot and a withdrawn report with no replacement observation.

To inspect the per-case report locally, run:

```sh
python -m core.court.experiments benchmarks/court_cases_synthetic_science.json
```

The CLI uses the existing always-abstain fixture executor, not a trained model.
A wrong answer is retained alongside the expected answer. Judge verdict accuracy
and exact answer accuracy separately: selecting the expected verdict does not
make a wrong calculation correct.

`pytest -q tests/test_court_synthetic_science_cases.py` exercises scoring with
scripted correct and incorrect outputs. These tests do not establish pack
accuracy, infer the status of any real report, or approve a published-case
corpus. Which published cases may be used and released remains a maintainer
decision (issues #1842 and #2000).
