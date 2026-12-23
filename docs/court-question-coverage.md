# Known-answer coverage of the first court run loop

Status: **offline evaluator only**, a contribution toward #2287 and the NTH tracking issue #2293.
The first slice in #2300 checks each question the thinker actually supplies. Closing those questions
does not show that it found every necessary sub-problem. This evaluator measures that distinction
on a known-answer synthetic case. It does not modify or approve a run.

## Rubrics and scoring

Write a separate rubric before running the case. Each target has a stable id, one or more
accepted exact claim-text aliases, and a nonempty list of required evidence references.
For example, for a fictional shop whose records state sales of 1200 and returns of 50:

```python
rubric = [
    {"id": "sales", "answers": ["Sales were 1200 units.", "1200 units were sold."], "evidence": ["E1"]},
    {"id": "returns", "answers": ["Returns were 50 units."], "evidence": ["E2"]},
]
from core.court.question_coverage import score

# Only in a controlled experiment: result = run.run_case(...) from the fresh case.
# Once the run is complete, use the actual same-case ledger snapshot.
report = score(rubric, result, claims)
```

Keep the rubric outside the model inputs: the thinker receives the problem and evidence,
not the expected targets or answer aliases. Use a fresh case, and obtain the actual run result
and its corresponding ledger rows before scoring. The function itself does not query the database,
verify the proof-log chain, call a model or access the network.

A returned claim covers one target only when its text matches a predeclared alias (case and whitespace
folded), its recorded status is supported, and all required evidence references are present.
The evaluator counts each target once; duplicate, unexpected, unsupported or insufficiently cited
returned claims count as useless for this particular rubric. A claim outside the rubric is not
necessarily false or useless in a real case. Only returned claim references are considered, not unrelated
existing ledger rows. Missing/malformed run or ledger information produces an error rather than a score.

- Coverage = covered targets / expected targets.
- Precision = covered targets / returned claims, null when no claims were returned.
- Missed targets, useless claim references and their reason codes are included separately.
- The run's state is reported separately: a closed run can still miss a required target.

The evaluator is bounded to the current run's maximum question count, 20 aliases per target, and
the ledger's existing text/reference/list limits. The rubric rejects ambiguous aliases.
This is exact-match known-answer scoring, not semantic equivalence or a measure of real model intelligence.

## Verification

`python -m pytest tests/test_court_question_coverage.py` checks malformed inputs, coverage,
duplicate claims, evidence requirements, closed-but-incomplete and empty runs. Scripted tests invoke
the actual run loop, proof checks, log preparation and package closure with in-memory storage doubles.
They exercise complete, missed, wrong-number refusal and additional-claim cases.
They demonstrate evaluator wiring, not real database persistence, real model performance, or completion
of the NTH tracking issue. Future runs need independently authored cases and reported failures.
