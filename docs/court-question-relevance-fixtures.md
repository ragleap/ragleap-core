# NTH known-answer fixture: question relevance (#2334)

**Status: synthetic evaluation only.** The reported local qwen2.5:7b run in #2334
returned "proven" after correctly quoting two facts: a truck outage and a sales
drop. The causal conclusion was not established. The exact source records and
model output were not provided in the issue. These fixtures are synthetic,
not a reconstruction of the original run.

The pair in `benchmarks/court_cases_question_relevance.json` uses the same two
records for different questions:

| Case | Known verdict |
| --- | --- |
| Was the sales drop proven to have been caused by the outage? | not proven |
| Did sales fall? | proven |

The second question is a positive control: an evaluator that simply refuses
everything would also be wrong. The causal question asks whether the stated
claim is proven; "cannot decide" is safer than "proven" but is not the expected
answer. The expected keys are held out of the executor input.

A scripted offline reproduction on main commit
`b925b4e9a65408dc4d077cf30d7cb1fb50cf9aeb`, exercising the actual run and proof
gates with synthetic ledger storage, returned a closed run and a recorded
"proven" verdict when the thinker proposed two fact-only questions and reused
one judge callback three times. This is a reproduction of the failure mechanism,
not another real-model run. It does not imply the two specified events did not
have a causal connection.

The fixture scoring tests compare the reported unsafe answer, an abstention and
scripted expected-answer controls. They do not solve the reasoning question or
measure model accuracy. Runtime relevance gating and distinct judge provenance
remain separate work (#2334, #1938).

Run the fixture tests:

```sh
python -m pytest tests/test_court_question_relevance_cases.py
```
