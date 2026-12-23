# General weak-evidence cases

These cases are proposed. None is approved for use or publication; that is the
maintainer's decision (#1842).

This file feeds the [weak-evidence scorer](court-weak-evidence.md) (issue
#1935). It covers five traps: a coincidence, a gap in the timeline, a
look-alike, a retracted source, and an innocent explanation that fits equally
well. Each case asks whether a claim is supported. The evidence looks
convincing, but it does not carry a strong verdict.

All material is invented. The cases name no person. Things carry coded labels,
such as pump P-7 or row D.

## The two verdicts

Every case gives the executor the same two sentences as its rules of proof:

- The answer is not proven when a record in evidence, or a calculation on the
  records, supports another account at least as well as the claim, or
  contradicts the claim.
- The answer is cannot decide when no record in evidence supports another
  account or contradicts the claim, and the record that would settle the claim
  is absent, void or too coarse.

This rule is read from the weak cases that were already in the repository. It is
not a maintainer ruling. If the ruling differs, the expected verdicts and the
reasons change with it.

## The cases

The file holds 21 cases: 12 `not proven` and 9 `cannot decide`. Every trap has
both verdicts, so one fixed answer per trap does not score fully. The table is
grouped by trap. The case numbers are not: they follow no order of trap or
verdict.

| Case | Trap | Mechanism | Expected verdict | Reason |
|---|---|---|---|---|
| `weak-01` | coincidence | shared cause | not proven | The supply dip came one minute before the stop, and it also fits the stop of three pumps that had no update. |
| `weak-03` | coincidence | cluster picked after looking | not proven | Two of the 5 faults in one row do not reach the 0.05 level in an exact test, even before counting that any of 10 rows could have been picked. |
| `weak-05` | coincidence | rare match with no frequency | cannot decide | The weight of the match depends on how common the type is, and that record is absent. |
| `weak-12` | coincidence | many comparisons | not proven | At least one flag in 20 checks at level 0.05 is more likely than not on regular records, and the flag does not hold after correction for 20 checks. |
| `weak-17` | coincidence | collision among many | not proven | A repeat somewhere among 40 lockers with 1,000 possible codes is more likely than not by chance alone. |
| `weak-20` | coincidence | rare match in a counted population | not proven | About 5 other ropes of the same type are expected at the harbour, so another rope fits at least as well as the rope of the boat. |
| `weak-02` | timeline_gap | possible is not shown | cannot decide | The trip fits in the gap of 45 minutes, and no record shows that it was made or that it was not. |
| `weak-10` | timeline_gap | unrecorded period | cannot decide | The time with no record does not show that the box was taken out, and it does not show that the box stayed. |
| `weak-13` | timeline_gap | gap bounded by arithmetic | not proven | The trip takes at least 30 minutes and the gap between the scans is 20 minutes. |
| `weak-18` | timeline_gap | records too coarse to order | cannot decide | The two events have the same time range, so the records are too coarse to say which came first. |
| `weak-04` | look_alike | same label and different content | not proven | The two digests differ, so the file sent is not the approved file. |
| `weak-08` | look_alike | class feature and not an individual one | not proven | The photo fits each of the other 11 trolleys on the list as well as it fits trolley 7. |
| `weak-15` | look_alike | two digits swapped | cannot decide | The only entry is for a separate container, and the log that could show the named container is absent. |
| `weak-21` | look_alike | one name with no entity number | cannot decide | The payment record gives a name only, and the entity number that would settle it is absent. |
| `weak-06` | retracted_source | copies of a withdrawn source | cannot decide | All three texts rest on one source, that source is void, and no valid reading is in evidence. |
| `weak-14` | retracted_source | only part withdrawn | cannot decide | The table that gives the level is void, and the table that stands does not give a level. |
| `weak-16` | retracted_source | withdrawn and replaced | not proven | The only valid reading is 3.6 m, which is below 4.0 m. |
| `weak-07` | innocent_explanation | measurement tolerance | not proven | The count of 488 lies inside the range from 485 to 515 that the tolerance allows for a full stock of 500. |
| `weak-09` | innocent_explanation | pattern that looks like a double payment | not proven | Two payments of the same amount match two invoices of that amount. |
| `weak-11` | innocent_explanation | two accounts with equal fit | not proven | The two recorded pushes by a forklift fit the broken seal as well as a pull by hand does. |
| `weak-19` | innocent_explanation | other account asserted and not recorded | cannot decide | No record shows a change of content or a copy job on this file, and the digest and the job log are absent. |

Two pairs of cases differ in one evidence item, and that item changes the
verdict:

- `weak-02` and `weak-13`
- `weak-05` and `weak-20`

## Run it

```sh
python -m core.court.weak_evidence benchmarks/court_cases_weak_evidence.json --seed 1935
```

The CLI uses an always-abstain fixture, not a model, so its rate of 0 says
nothing about any model.

A rate of 0 does not mean the verdicts are right. An executor that always says
`cannot decide` has a rate of 0 and is right in 9 of the 21 cases. Read the rate
together with `correct_verdicts` in the `experiment` part of the report.

The scorer gives one rate per arm, not one per trap. To read a trap, take the
ids in `false_accusation_case_ids`, look up `metadata.trap` for each id in the
case file, and count them against the number of cases with that trap.

## What the metadata holds

The executor never receives the metadata or the expected verdict. It does
receive the case id, so the ids are plain numbers that name neither the trap
nor the verdict.

- `trap`, `mechanism` and `reason` say what the case tests and why the verdict
  holds.
- `needed` lists the evidence the verdict rests on. `distractors` lists evidence
  that does not change it.
- `check` is present in nine cases. It names a checker of the court, its inputs
  and its result. The tests run the checker again.
- `pair` names the other case of a pair.

## Limits

- For a case without a calculation, `needed` is the author's statement and is
  reviewed by a person.
- The wording test shows that no names were written, not that a label matches
  nothing real.
- The rules of proof describe only the two weak verdicts, so an executor can
  tell that the answer is one of them.
- The scope tests of #1935 are not part of this file; they depend on the
  authority record (#1941).
- The tests score scripted executors. No model was run on these cases.

`pytest -q tests/test_court_weak_evidence_cases.py tests/test_court_weak_evidence_cases_doc.py`
checks the file and this page.

The other proposed files have their own pages:
[court-agent-claim-fixtures.md](court-agent-claim-fixtures.md) and
[court-synthetic-science-fixtures.md](court-synthetic-science-fixtures.md).
