# AI court mathematics: trends and lagged correlation

Status: **library only, nothing calls it yet** (issue #1982, part of the mathematics and science toolkit, issue #1973). This page describes `core/court/trends.py`. It is plain code: standard library only, no network, no database, no files and no model. Every function returns a dictionary with `ok` and never raises. A refusal comes back as `{"ok": False, "error": code}`.

## What it is for

A series of counts or amounts often raises two more questions than the ones `core/court/timeseries.py` answers. Do the values tend to go up or down over time, and how fast? Does one series move a few steps after another? This module answers both under stated assumptions, and it says how many things were tried.

## Exact and approximate results

Numbers are given as whole numbers, fractions or decimals written as text; a float is refused because it is not exact. Slopes, intercepts, S, tau and r squared are exact fractions, each shown with an exact form and a decimal form with 12 places. Pearson's r itself is usually not a fraction (it is a square root), so it is given as `r_squared` (exact) with its `sign`, plus `r` as text cut, not rounded, to 12 decimal places.

`mann_kendall` is exact: its p-value is the share of all orders of the same values whose S is at least as extreme. The Theil-Sen interval is exact too: it comes from the same distribution of S. `lagged_correlation` uses shuffles: it reshuffles one series a fixed number of times (999 unless given) with a fixed seed (1982 unless given), so the same input always gives the same answer. Its p-value is (hits + 1) / (shuffles + 1), so it is never zero.

## Tests tried

`mann_kendall` and `lagged_correlation` take `tests_tried`: the number of series, windows and lags that were tried, reported or not. The p-value is corrected for it with Bonferroni (through `stats.adjust_p_values`) and returned as `adjusted_p_value`. `lagged_correlation` also reports `lags_tried`, and its shuffle test compares the largest r squared over all lags of the data with the largest of each shuffle, so the search over lags is already part of the test.

## What it does not do

A result says how the numbers moved under these assumptions. It does not say why, and it is not proof of any cause. The tests assume the points are independent. Points that are linked to their neighbours (autocorrelation) make a trend or a correlation look stronger than it is, and the p-value is then too small. Dean and Dunsmuir (2016) warn that cross-correlations can indicate spurious relationships because of autocorrelation. Nothing here decides anything about a person.

Not built yet: seasonality (a seasonal Mann-Kendall test or a table of seasonal means), and a way to remove the link between neighbouring points (prewhitening) before a lagged correlation (#1982).

## Functions

## mann_kendall

`mann_kendall(values, alternative, tests_tried)` asks whether the values tend to go up or down over time. S is the number of later-higher pairs minus the number of later-lower pairs; a tied pair counts 0. The alternative is `two-sided`, `greater` (the values go up) or `less`.

The p-value is exact. The number of orders of the values with each S is counted with whole numbers. Without ties these counts are the Mahonian numbers (OEIS A008302); with ties they are the coefficients of a q-multinomial coefficient, so the test is the exact permutation test given the ties. No normal approximation is used. The result gives `s`, `pairs`, `tied_pairs`, `tau_a` (S over the number of pairs), `orders_counted`, the p-value and the adjusted p-value. The gaps between the times are not used, only their order.

## theil_sen

`theil_sen(values, times, confidence)` gives the Theil-Sen slope: the median of the slopes between every pair of points with different times. Pairs with the same time are left out. `times` is the position in the list (0, 1, 2, ...) unless given. The intercept is the median of the values minus the slope times the median of the times, so the line passes through the two medians (Helsel and Hirsch 2002, equation 10.2).

When all times are distinct and the points are few enough for the exact distribution of S, the result also gives an exact interval for the slope at the asked confidence (0.95 unless given). The critical value is the smallest x with P(S >= x) at most half of one minus the confidence; the interval runs from the slope ranked (N - x)/2 + 1 to the slope ranked (N + x)/2 of the N sorted slopes (Helsel and Hirsch 2002, section 10.1.4). The result gives the ranks, `critical_s`, and `confidence`, the exact level reached, which is at least the level asked. Otherwise `interval` is None and `interval_reason` says why. The interval assumes no tied values; with ties a note says the stated level is only close.

## lagged_correlation

`lagged_correlation(a, b, max_lag, tests_tried, shuffles, seed)` gives Pearson's correlation of two equally spaced series of the same length at every lag from `-max_lag` to `max_lag`. Lag k pairs `a[t]` with `b[t + k]` over the points both series have, and the means are taken over those pairs. A positive best lag means b moves k steps after a. A lag where one side is constant has no r, and its row shows None.

The result lists every lag with its `pairs`, `r_squared`, `sign` and `r`, then `best_lags` (all lags tied for the largest r squared), `best_r_squared`, `lags_tried`, the p-value and the adjusted p-value. The shuffle test puts b in a random order, which also destroys any link between neighbouring points of b. If each series is linked to its own past, the shuffles are too easy to beat and the p-value is too small.

## Sources

- OEIS A008302, Triangle of Mahonian numbers: the number of permutations of 1..n with k inversions. https://oeis.org/A008302
- D.R. Helsel and R.M. Hirsch (2002), Statistical Methods in Water Resources, USGS Techniques of Water-Resources Investigations, book 4, chapter A3. Table B8 (p. 467) gives one-sided p-values for Kendall's S, n = 3 to 10; section 10.1, Example 1 (pp. 267 and 273-274) works a Theil slope, intercept and interval.
- R.T. Dean and W.T.M. Dunsmuir (2016), Dangers and uses of cross-correlation in analyzing time series in perception, performance, movement, and neuroscience, Behavior Research Methods 48(2), 783-802, doi:10.3758/s13428-015-0611-2.

## Limits

At least 3 points in every series and at most 2000. A single number may not have more than 2000 bits in its numerator or denominator. The exact distribution of S is used only while 2 times the points times the untied pairs is at most 2000000, which is 126 points without ties; above that `mann_kendall` refuses and `theil_sen` gives the slope without an interval. `theil_sen` takes at most 200000 pairs, which is 632 points. At most 5000 shuffles, at most 1000 tests tried and a seed from 0 to 4294967296. In `lagged_correlation` every lag keeps at least 3 pairs, and the shuffles times the pairs over all lags times the size of the numbers may not exceed 2000000. The size is 1 plus the bits of the longest number, written as a whole number over the common denominator, divided by 64 and rounded down, so long numbers allow fewer shuffles. Numbers whose common denominator has more than 20000 bits are refused.

## Error codes

- `bad_values`: not a list of exact numbers, too few or too many points, or a number with more than 2000 bits in its numerator or denominator.
- `bad_times`: `times` is not None and not a list of exact numbers as long as the values, or a time has more than 2000 bits.
- `bad_lengths`: the two series in `lagged_correlation` are not the same length.
- `bad_max_lag`: `max_lag` is not a whole number from 0 to the points minus 3.
- `bad_confidence`: not a number strictly between 0 and 1.
- `bad_alternative`: not `two-sided`, `greater` or `less`.
- `bad_shuffles`, `bad_seed`, `bad_tests_tried`: out of range or not a whole number.
- `no_spread`: every value is the same (Mann-Kendall), every time is the same (Theil-Sen), or every lag has a constant side (lagged correlation).
- `too_big`: too many points or pairs for the exact count, the shuffles times the pairs exceed the limit, or the numbers' common denominator is too long.
