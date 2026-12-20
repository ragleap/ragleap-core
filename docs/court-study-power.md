# AI court checks: power for two proportions

Status: **library only, nothing calls it yet** (part of issue #1987, in the mathematics and science toolkit, issue #1973, see ai-court.md). This page describes `core/court/study_power.py`. It is plain code: standard library only, no network, no database, no files and no model. It is off by default because no checker, route or pack calls it. Every function returns a dictionary with `ok` and never raises. A refusal comes back as `{"ok": False, "error": code}`. It reuses the helpers and the z table of `core/court/study_checks.py` (see court-study-checks.md).

## What it is for

A study compares two groups on a yes or no outcome. One question comes up before anyone reads the result: was the study big enough to find a difference of the size claimed? This module answers it with the usual normal approximation, and it gives the standard normal distribution function that the answer needs.

## What it does not do

It never says a study proves anything. Power is a planning number: it says how often the test would reject if p1 and p2 were the true proportions, and nothing about whether they are. It does not profile offenders, it does not detect lies and it never names a person. A result is worded "under these assumptions the calculation gives X"; a qualified human expert signs anything that names a cause, a person or a match (#1996). Every power result lists its assumptions: the two samples are independent, each is a simple random sample with independent units, the samples are large enough for the normal approximation and p1 and p2 are given before the study.

## Exact and approximate results

Numbers are given as whole numbers, fractions or decimals written as text; a float is refused because it is not exact. `normal_cdf` gives an interval of two decimals with 20 places that contains the true value. Power is an interval built from those bounds. Both rest on exact arithmetic, but power uses a formula that is itself an approximation, so it carries `approximate: true`. The bounds hold the value of the formula, not the true power of the test.

## Sources

- The series for the normal distribution function: Marsaglia G., Evaluating the Normal Distribution, Journal of Statistical Software 11(4), 2004, page 5, doi:10.18637/jss.v011.i04. Published 2004-07-18, read 2026-12-20. The paper gives the series; the bound on the part left out is this module's.
- The power formula: Stata Power, Precision, and Sample-Size Reference Manual, [PSS-2] power twoproportions, Methods and formulas, Pearson's chi-squared test, equation (1), which is based on Fleiss, Levin and Paik (2003). File Last-Modified 2026-11-04 (its HTTP header), read 2026-12-20.
- The rule of at least 5: OpenStax, Introductory Statistics 2e, section 10.3, "The number of successes is at least five, and the number of failures is at least five, for each of the samples." Publication date 2023-12-13, read 2026-12-20. OpenStax states it for observed counts; applying it to the expected counts n p and n (1 - p) is this module's choice.
- z for the significance level: the table `nist-sematech-normal-critical-values` version 1 of study_checks.py, with `90`, `95` and `99`.

## Functions

## normal_cdf

`normal_cdf(z)` gives an interval that contains Phi(z), the standard normal distribution function, to 20 decimal places, rounded outward. The method: Phi(z) = 1/2 + phi(z) (z + z^3/3 + z^5/(3*5) + ...) for z at least 0, and Phi(z) = 1 - Phi(-z) for z below 0, with phi(z) = exp(-z^2/2) / sqrt(2 pi). Every term of the series is positive. The sum stops once the ratio of one term to the one before, z^2/(2k+3), is at most 1/2; the rest of the series is then at most the last term, which is added to the high end. exp is its own Taylor series, bounded the same way. pi comes from Machin's formula 16 arctan(1/5) - 4 arctan(1/239), summed in exact fractions. z is first put on a grid of 40 decimal places, rounded down for the low end and up for the high end. Each Decimal step rounds down for the low end and up for the high end, in its own context. The precision is absolute: far in a tail the low end can be 0 or the high end can be 1. For |z| above 10 the series is not summed: the result is `clamped` and uses Phi(10) as the bound, which is valid because Phi is increasing.

## power_two_proportions

`power_two_proportions(p1, p2, n1, n2, confidence, alpha_z, alpha_z_source)` gives the normal approximation to the power of a two-sided two-sample test of proportions (Pearson's chi-squared test), with no continuity correction: power = Phi((|p1 - p2| - z s0) / s1) + Phi((-|p1 - p2| - z s0) / s1). Here s0 = sqrt(p (1 - p) (1/n1 + 1/n2)) uses the pooled proportion p = (n1 p1 + n2 p2) / (n1 + n2), as under the null hypothesis, and s1 = sqrt(p1 (1 - p1) / n1 + p2 (1 - p2) / n2) uses the two proportions apart, as under the alternative. z is z for 1 - alpha/2. The caller gives exactly one of `confidence`, read from the table, or `alpha_z` with `alpha_z_source`. Each argument is written as a difference of two square roots, each square root is bracketed with 40 places, and Phi is increasing, so the bounds of `normal_cdf` give `power_low` and `power_high`. It is refused with `approximation_poor` when any expected count n1 p1, n1 (1 - p1), n2 p2 or n2 (1 - p2) is below 5; the refusal lists the counts.

## Limits

Group sizes of 1 to 1000000000, z above 0 and at most 10 for `alpha_z`, and input numbers of at most 256 bits in numerator and denominator. `normal_cdf` takes any such number and sums the series for |z| up to 10. A group size over its limit gives `too_big`.

## Error codes

`bad_z`, `bad_p1`, `bad_p2`, `bad_n1`, `bad_n2`, `approximation_poor`, `bad_confidence`, `missing_z`, `missing_z_source`, `z_and_confidence` and `too_big`.
