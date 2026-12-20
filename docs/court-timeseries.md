# AI court mathematics: time series

Status: **library only, nothing calls it yet** (issue #1982, part of the mathematics and science toolkit, issue #1973). This page describes `core/court/timeseries.py`. It is plain code: standard library only, no network, no database, no files and no model. Every function returns a dictionary with `ok` and never raises. A refusal comes back as `{"ok": False, "error": code}`.

## What it is for

A series of counts or amounts (payments per month, incidents per week, sensor readings) often raises one question: did something change, and when? This module answers it under stated assumptions, and it says how many things were tried. Searching many splits, windows or thresholds until one looks unusual is the trap this module is built to expose.

## Exact and approximate results

Numbers are given as whole numbers, fractions or decimals written as text; a float is refused because it is not exact. Means, medians and scores are exact fractions, each shown with an exact form and a decimal form with 12 places. A fraction with more than 12000 bits in its numerator or denominator is too long to print; its exact form is then shown as `too large to show` and only the decimal is given. The shuffle tests are approximate: they reshuffle the points a fixed number of times (999 unless given) with a fixed seed (1982 unless given), so the same input always gives the same answer. Their p-value is (hits + 1) / (shuffles + 1), so it is never zero.

## Tests tried

Every function that gives a p-value also takes `tests_tried`: the number of series, windows and thresholds that were tried, reported or not. The p-value is corrected for it with Bonferroni (through `stats.adjust_p_values`) and returned as `adjusted_p_value`. `change_point` also reports `splits_tried`, and its shuffle test compares the best split of the data with the best split of each shuffle, so the search over splits is already part of the test.

## What it does not do

A result says when or where the numbers changed under these assumptions. It does not say why, and it is not proof of any cause. The tests assume that, if nothing changed, the points could have come in any order: no trend, no season and no link between neighbouring points. A series with a trend or a season can show a change that is only the trend. Nothing here decides anything about a person.

Trends (Mann-Kendall and the Theil-Sen slope) and correlation at lags are in `core/court/trends.py` (see court-trends.md). Not built yet: seasonality (#1982).

## Functions

## change_point

`change_point(values, min_segment, shuffles, seed, tests_tried)` looks for one shift in level. Every split into a part before and a part after is tried, each part at least `min_segment` points long (2 unless given), and the split that leaves the least squared error around the two means wins. Ties go to the earliest split. The result gives the split (the index of the first point after it), the means before and after, `splits_tried`, the p-value and the adjusted p-value.

## anomalies

`anomalies(values, base, threshold)` flags points far from a base period. A point's score is its distance from the base median in units of the base's median absolute deviation; a score above the threshold (3 unless given) is flagged. The result gives `false_alarm_rate`, the share of the base that the same rule flags, and `expected_false_alarms` for the points checked. The rate is measured on the base itself, so it is optimistic.

## compare_periods

`compare_periods(base, period, alternative, tests_tried, shuffles, seed)` tests whether the mean of a later period differs from the base period. When there are at most 200000 splits it uses the exact permutation test from `stats.py` (`method` is `exact`); above that it uses shuffles (`method` is `shuffles`). The alternative is `two-sided`, `greater` (the period is higher) or `less`.

## Limits

At least 4 points in a series for `change_point` and in a base for `anomalies`, at most 2000 points, at most 5000 shuffles, at most 1000 tests tried and a seed from 0 to 4294967296. The points times the shuffles may not exceed 2000000, and the shuffle tests refuse numbers whose common denominator has more than 20000 bits.

## Error codes

- `bad_values`: not a list of exact numbers, or too few or too many points.
- `bad_base`: the base period is not a list of at least 4 exact numbers.
- `bad_min_segment`: `min_segment` is not a whole number from 1 to half the points.
- `bad_shuffles`, `bad_seed`, `bad_tests_tried`: out of range or not a whole number.
- `bad_threshold`: not a positive number.
- `bad_alternative`: not `two-sided`, `greater` or `less`.
- `no_spread`: most of the base is equal to its median, so the median absolute deviation is zero and no score can be computed.
- `too_big`: the points times the shuffles exceed the limit, or the numbers' common denominator is too long.
