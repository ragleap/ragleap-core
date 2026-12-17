# AI court mathematics: statistics

Status: **library only, nothing calls it yet** (issue #1975, part of the mathematics and science toolkit, issue #1973, see ai-court.md). This page describes `core/court/stats.py`. It is plain code: standard library only, no network, no database, no files and no model. Every function returns a dictionary with `ok` and never raises. A refusal comes back as `{"ok": False, "error": code}`.

## What it is for

A court has to say how surprising a result is and what it can and cannot show. This module runs exact tests, says how many tests were tried, and flags the usual statistical traps: searching many things until one looks significant, p-values that pile up just below a threshold, and digit patterns in numbers.

## Exact and approximate results

The binomial test, Fisher's exact test, the permutation test and the many-comparisons adjustments are sums of exact probabilities and are computed with exact fractions. The Wilson interval, the risk comparison and the Benford test need a logarithm, a square root or an exponential: they are computed with 60 digits and said to be approximate in the result. Numbers are given as whole numbers, fractions or decimals written as text; a float is refused because it is not exact. Every exact number in a result has an exact form and a decimal form with 12 places. A fraction with more than 12000 bits in its numerator or denominator is too long to print; its exact form is then shown as `too large to show` and only the decimal is given.

## What it does not do

A p-value is the chance of a result at least this extreme if the assumptions hold. It is not the chance that the hypothesis is true, and a small p-value does not show that an effect is large or important. A confidence interval says which values fit the data under the assumptions. An association is not a cause. Every result carries its assumptions and a note. Nothing here decides anything about a person.

## Functions

## binomial_test

`binomial_test(successes, trials, p, alternative)` is the exact binomial test: how surprising are the successes out of the trials if each succeeds with probability p (1/2 unless given)? The alternative is `two-sided` (adds up every outcome no more likely than the one seen), `greater` or `less`.

## fisher_exact

`fisher_exact(a, b, c, d, alternative)` is the exact test for a 2 by 2 table with the margins fixed, with the odds ratio of the table.

## permutation_test

`permutation_test(group_a, group_b, alternative)` is the exact permutation test for a difference in means: every way of splitting the pooled values into two groups of these sizes is tried, and the only assumption is that the group labels do not matter. It is refused when there are more than 200000 splits.

## family_wise_error

`family_wise_error(alpha, tests)` is the chance of at least one false alarm in that many independent tests, each run at level alpha: search many things and something will look significant.

## adjust_p_values

`adjust_p_values(pvalues, method, tests_tried, alpha)` adjusts p-values for the number of tests tried. The methods are `bonferroni` and `holm` (they control the chance of any false alarm) and `benjamini_hochberg` (it controls the share of false alarms among the findings). `tests_tried` is the number of tests that were run, reported or not; the missing ones count as p = 1, the worst case, so tests that were run but not reported count against every finding.

## caliper_test

`caliper_test(pvalues, boundary, width)` is a p-hacking signal: honestly reported results should fall as often just above a threshold as just below it. It counts the p-values just below and just above the boundary (0.05 with a width of 0.005 unless given) and tests the split exactly against 1 to 1. It is a signal for a human, not proof.

## wilson_interval

`wilson_interval(successes, trials, confidence)` is the Wilson score interval for a proportion, with a confidence of `90`, `95`, `99` or `99.9` percent.

## risk_comparison

`risk_comparison(a, b, c, d, confidence)` gives the risk ratio and the odds ratio of a 2 by 2 table (rows: exposed and not exposed; columns: event and no event) with intervals from the log method. A table with an empty cell is refused: use `fisher_exact` there.

## benford_first_digit

`benford_first_digit(values, min_n)` compares the first digits of a list of numbers with Benford's law: the chi-square statistic with 8 degrees of freedom, its p-value and the mean absolute deviation, with Nigrini's bands (close, acceptable and marginal conformity, and nonconformity). At least 100 usable numbers are needed unless `min_n` says otherwise; zeros are skipped and counted. It is a signal for a human, not proof: honest data often departs from the law and manipulated data can fit it.

## Error codes

`bad_trials`, `bad_successes`, `bad_probability`, `bad_alternative`, `too_big`, `bad_counts`, `bad_groups`, `bad_values`, `too_many_splits`, `bad_alpha`, `bad_tests`, `bad_method`, `bad_pvalues`, `bad_tests_tried`, `bad_boundary`, `bad_width`, `no_p_values_near_the_boundary`, `bad_confidence`, `zero_cell`, `bad_min_n` and `too_few_values`.

## Limits

At most 2000 trials, a 2 by 2 table of 5000 observations, 200000 splits, 5000 values, 1000 p-values, 1000 tests, and a size guard of 20000 bits for the exact probabilities (a probability with a long denominator and many trials is refused with `too_big`). The Benford test needs 100 usable numbers unless told otherwise.
