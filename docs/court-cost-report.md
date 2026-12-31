# Cost measures over saved experiment reports

Status: **library only, reads reports and changes nothing** (issue #2083 part 2, part of #2079). This page describes `core/court/cost_report.py`. It reads reports written by `core/court/experiments.py` and never changes those reports. Standard library only.

## What it measures

`measures(report)` recomputes everything from the per-case results (a summary edited inside a saved file changes nothing):

- tokens in total, supported and unsupported claims, correct verdicts and correct answers;
- tokens per supported claim, per correct verdict and per correct answer;
- cases that cite an id that is not in their evidence.

A **supported** claim is one that cites at least one evidence item. Whether the citation is right is not decided here.

**Missing is not zero.** A total is `None` unless every scored case reported it, and a division by nothing is `None`.

## Before and after

`compare(before, after)` needs the same cases with the same expected verdicts, answers, unit policies and answer-scoring rule version. New answer scores are recomputed from saved answers and policies rather than stored correctness flags. Comparisons are valid only when the same case ids were scored on both sides. If the scored sets differ, every delta is `None` and the verdict is `unmeasurable`, while each report's totals and errors remain visible in `before` and `after`. Errors in the same cases on both sides leave the shared scored subset comparable. The result includes token and coverage deltas and one verdict:

| Verdict | Meaning |
|---|---|
| `saving` | fewer tokens, nothing lost, everything measured |
| `saving_with_loss` | fewer tokens, but supported claims, correct verdicts or correct answers went down (`lost` names them) |
| `saving_coverage_unknown` | fewer tokens, but coverage was not reported on one side, so no saving is claimed |
| `cost_increase` | more tokens |
| `no_change` | the same tokens |
| `unmeasurable` | tokens were not reported on one side, or the scored cases differ |

## Numbers (fake executors, from `tests/test_court_cost_report.py`)

These come from fixed fake executors on the 5 bundled cases. They show how the measures behave and are not a real saving.

| Run | Tokens | Supported claims | Correct verdicts | Verdict |
|---|---|---|---|---|
| baseline: 1,100 tokens and 2 cited claims per case | 5,500 | 10 | 5 | |
| half the tokens, same claims | 2,750 | 10 | 5 | `saving` |
| half the tokens, 1 claim per case | 2,750 | 5 | 5 | `saving_with_loss` |
| half the tokens, wrong verdicts | 2,750 | 10 | 1 | `saving_with_loss` |
| half the tokens, claims not reported | 2,750 | not reported | 5 | `saving_coverage_unknown` |
| more tokens, same claims | higher | 10 | 5 | `cost_increase` |

## Limits

- Reports from real models do not exist yet (the court run and real runs are not built), so nothing here measures a real saving.
- The report has no agent or side, so there is no per-agent breakdown here; the live events (court-observability.md) have one.
- The fixed `0` versus `None` rules cover what the report contains; an executor that under-reports tokens makes every number look better.

## Not included

Provider prompt caching, wiring into the court run, changes to the report format.
