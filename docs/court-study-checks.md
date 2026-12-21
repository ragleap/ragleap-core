# AI court checks: surveys and studies

Status: **library only, nothing calls it yet** (part of issue #1987, in the mathematics and science toolkit, issue #1973, see ai-court.md). This page describes `core/court/study_checks.py`. It is plain code: standard library only, no network, no database, no files and no model. It is off by default because no checker, route or pack calls it. Every function returns a dictionary with `ok` and never raises. A refusal comes back as `{"ok": False, "error": code}`.

## What it is for

Surveys, polls and studies come up in psychology, criminology, sociology and economics. Three questions keep coming back. How much can missing answers move a survey result? What do the counts in a 2 by 2 table say about the difference between two groups? Was the sample big enough for the margin of error that was claimed? This module answers them under stated assumptions.

## What it does not do

It never says a study proves anything. It does not profile offenders, it does not detect lies, it does no behavioural analysis of a person and it never names a person. A result is worded "under these assumptions the calculation gives X"; a qualified human expert signs anything that names a cause, a person or a match (#1996). Every result lists its assumptions: simple random sampling, independent units and answers recorded without error. Survey results rarely meet all three.

Already in `stats.py` and not repeated here: the Wilson interval for a proportion (`wilson_interval`), the exact binomial test, Fisher's exact test for a 2 by 2 table (`fisher_exact`), the risk ratio and odds ratio with log-method intervals (`risk_comparison`), the permutation test, the many-comparisons adjustments and the Benford test.

Power and sample size for comparing two proportions are in `core/court/study_power.py`, with the normal distribution function they need (see court-study-power.md).

## Exact and approximate results

Numbers are given as whole numbers, fractions or decimals written as text; a float is refused because it is not exact. The nonresponse bounds, the risks, the risk difference, the risk ratio, the odds ratio and the sample size formula are exact fractions, each shown with an exact form and a decimal with 12 places. The sample size and the margin of error rest on the normal approximation to a proportion, so those results carry `approximate: true`. The margin is a square root: it is given as its exact square and as two decimals with 12 places that contain the root, rounded outward.

## The critical value z

`sample_size_for_proportion` and `margin_for_sample` need a critical value z. The caller gives exactly one of two things. Either `z` with `z_source`, a text naming where the value came from, or `confidence`, one of `90`, `95` and `99`, read from the module's table `nist-sematech-normal-critical-values` version 1. That table holds 1.645, 1.960 and 2.576, the values the NIST/SEMATECH e-Handbook of Statistical Methods (section 1.3.6.7.1) lists for p = 0.950, 0.975 and 0.995, to three decimal places. Two-sided confidence C uses p = (1 + C) / 2; that mapping is this module's, the page does not state it. The page was last modified on 2026-04-22 (its HTTP header) and was read on 2026-12-19. The result names the source of the z it used.

## Functions

## nonresponse_bounds

`nonresponse_bounds(yes, no, missing)` gives worst-case bounds on the share of sampled units that would say yes, when `missing` of them did not answer. The low end counts every missing unit as a no, `yes / n`; the high end counts every missing unit as a yes, `(yes + missing) / n`, where n is all three counts added. Nothing is assumed about the units that did not answer (bounds of this kind are often called Manski bounds). The result also gives `response_rate`, the `width` of the bounds and `share_among_respondents`, the share of yes among those who answered (`None` when nobody answered). That share equals the sampled share only if the missing units answer like the others. The bounds cover the missing answers only; sampling error comes on top.

## two_by_two

`two_by_two(a, b, c, d, correction)` reads a 2 by 2 table `[[a, b], [c, d]]` with rows exposed and not exposed and columns event and no event. It returns the risk in each row, the risk difference, the risk ratio and the odds ratio, all exact. A ratio with a zero in its denominator is refused with a reason, never shown as infinite: the risk ratio gives `unexposed_risk_zero` or `both_risks_zero`, and the odds ratio gives `zero_cell`. The correction is `none` unless given. With `add_half` and at least one zero cell, the ratios are also given under `corrected` with 1/2 added to every cell (the Haldane and Anscombe correction); the raw ratios stay refused. The risk difference and the risk ratio change when the table is turned the other way round; the odds ratio does not. For significance use `stats.fisher_exact`; for intervals use `stats.risk_comparison`.

## sample_size_for_proportion

`sample_size_for_proportion(margin, confidence, z, z_source, p, population)` gives the sample size for a margin of error on a proportion: n0 = z^2 p (1 - p) / margin^2, rounded up. The expected proportion `p` is 1/2 unless given, which gives the largest n. With a population size (`population`, `none` unless given), Cochran's finite population correction n = n0 / (1 + (n0 - 1) / N) is applied to the exact n0 before rounding up. The result gives `n_without_correction`, `n_exact` and `sample_size`. Nonresponse is not planned for: units that do not answer shrink the sample and can bias it.

## margin_for_sample

`margin_for_sample(n, confidence, z, z_source, p, population)` gives the margin of error of a proportion from a sample of n: z sqrt(p (1 - p) / n), times sqrt((N - n) / (N - 1)) when a population size is given. The result gives `margin_squared` exactly and `margin_low` and `margin_high`, two decimals that contain the margin. It covers sampling error only, not nonresponse, a biased frame or wrong answers.

## Limits

Counts of at most 1000000000, populations of 2 to 1000000000000, sample sizes of at most 1000000000000000, z above 0 and at most 10, and input numbers of at most 256 bits in numerator and denominator. A count, population or sample size over its limit gives `too_big`.

## Error codes

`bad_yes`, `bad_no`, `bad_missing`, `empty_sample`, `bad_counts`, `empty_row`, `bad_correction`, `bad_margin`, `bad_p`, `bad_n`, `bad_population`, `bad_confidence`, `bad_z`, `missing_z`, `missing_z_source`, `z_and_confidence`, `sample_larger_than_population` and `too_big`.
