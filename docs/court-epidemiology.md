# AI court checks: epidemiology and public health

Status: **library only, nothing calls it yet** (part of issue #1994, in the mathematics and science toolkit, issue #1973, see ai-court.md). This page describes `core/court/epidemiology.py`. It is plain code: standard library only, no network, no database, no files and no model. It is off by default because no checker, route or pack calls it. Every function returns a dictionary with `ok` and never raises. A refusal comes back as `{"ok": False, "error": code}`, sometimes with an `index` naming the list entry at fault.

## What it is for

Outbreak reports and public health studies rest on a few numbers: how many people fell ill out of how many at risk, how fast new cases came per unit of person-time, how many cases died, how many deaths a population had compared with what reference rates give, what its rate would be on a standard age structure, and when the cases began. This module recomputes those numbers from aggregate counts so a claim in a report can be checked against the evidence ledger.

## What it does not do

It never diagnoses and it never names a person. It does not name the cause of a death or the source of an outbreak, and it does not say a rate proves anything. A result is worded "under these assumptions the calculation gives X" and is a signal for an epidemiologist; a qualified human expert signs anything that names a cause, a person or a match (#1996). Health data is sensitive (#1849): the module takes aggregate counts and bare onset dates only. An onset given as a record (a dictionary with a name or a number) is refused.

Already elsewhere and not repeated here: the Wilson interval for a proportion such as an attack rate (`stats.wilson_interval`), the risk ratio and odds ratio of a 2 by 2 table (`study_checks.two_by_two`, and `stats.risk_comparison` for intervals), Fisher's exact test (`stats.fisher_exact`) and changes in a series over time (`timeseries`).

Not built yet: an interval for the ratio of two standardized rates, transmission models (an SIR sketch, #1977), cluster tests and checks on how cases were found.

## Exact and approximate results

Numbers are given as whole numbers, fractions or decimals written as text; a float is refused because it is not exact. Every rate, ratio, expected count and bin count is an exact fraction or a whole number, shown with an exact form and a decimal with 12 places.

The results that are not exact are the optional intervals. For an incidence rate or an SMR (see below) the definition is exact, but the limits are found numerically, and the page says how. For a directly standardized rate the interval is the gamma interval of Fay and Feuer, which is itself an approximation; its limits are also found numerically.

Every result lists its assumptions. The usual ones are a closed population (nobody joined or left during the period) and complete case finding (every case was found and counted once). Real outbreaks rarely meet both.

## Functions

## attack_rate

`attack_rate(cases, population)` gives cases / population at risk over one outbreak period, and the same as a percent. It is a proportion (an incidence proportion), not a rate over time. The cases cannot be more than the population (`cases_above_population`).

## secondary_attack_rate

`secondary_attack_rate(secondary_cases, contacts, primary_cases)` gives secondary cases / (contacts - primary cases). `contacts` counts everyone in the group, a household or a ward, primary cases included. The primary cases come out of the denominator because they cannot become secondary cases. The caller sorts primary from secondary cases, for example by onset within one incubation period. A secondary case shows when it began, not who passed the infection to whom.

## case_fatality_ratio

`case_fatality_ratio(deaths, cases, still_ill)` gives deaths among cases / cases. `still_ill` counts cases whose outcome is not known yet and is 0 unless given. With any, the result also gives `bounds_if_still_ill_resolve`: the ratio if none of them die and if all of them die. Cases still ill can still die, so a ratio counted during an outbreak can be too low (right censoring); mild cases that were never found make it too high. The ratio is a proportion of cases, not the death rate of the population.

## incidence_rate

`incidence_rate(cases, person_time, per, unit, confidence)` gives new cases / person-time at risk, times `per`. `per` is 1 unless given; 1000 gives cases per 1000 person-years. `unit` is `person-years` unless given and is only a label: the caller makes sure the person-time is counted in it. Person-time counts only time at risk, so it stops at a person's first case, death or end of follow-up. With `confidence` the result also gives exact Poisson limits for the rate (see the interval below); with none, `interval` is `None`.

## standardized_mortality_ratio

`standardized_mortality_ratio(observed, bands, confidence)` gives the SMR by indirect standardization: observed deaths / expected deaths. The expected count is the sum over the bands of rate / per x population. Each band is a dictionary with exactly these fields:

- `band`: a label such as `45-49`.
- `rate`: the reference rate for that band.
- `per`: the number the rate is quoted for, such as 100000.
- `population`: the study population in that band.
- `source`: where the reference rate comes from.
- `source_date`: the date of that source, or when it was read.

A band without a source or a date is refused. The result lists each band's expected count, the total expected, the SMR, the SMR times 100, the excess (observed - expected) and the sources used. The rates must cover the same length of time as the observed deaths: an 11-year rate goes with 11 years of deaths. An SMR compares one population with the reference rates only, so two SMRs with different age structures are not comparable with each other. With `confidence` the result also gives limits for the SMR: the Poisson limits for the observed count divided by the expected count, which is treated as known without error.

## direct_standardized_rate

`direct_standardized_rate(bands, standard, per, confidence)` gives the directly standardized (age-adjusted) rate: the sum over the bands of w_i x rate_i, divided by the sum of the w_i, times `per`. `per` is 100000 unless given. The band rate is cases / population. The result is exact. Each study band is a dictionary with exactly these fields:

- `band`: a label such as `45-54 years`, or any other stratum.
- `cases`: the cases or deaths in that band.
- `population`: the study population in that band.

`standard` is a dictionary with exactly these fields:

- `name`: the name of the standard, such as `US 1940 standard million (NCHS)`.
- `source`: where the standard comes from.
- `source_date`: the date of that source, or when it was read.
- `bands`: a list of dictionaries, each with a `band` label and a `weight`.

A weight is a standard population count or a share; only the shares matter, so a standard million and the same standard as proportions give the same rate. A weight can be 0, but not all of them. Every label must appear in the study bands and in the standard exactly once, written the same way. Otherwise the result is `bands_do_not_match`, with the labels `missing` from the study bands and the `extra` ones. A standard without a source or a date is refused, and so is a band with a population of 0 (`zero_population`) or with more cases than people (`cases_above_population`).

The result gives the rate, the rate per person, the crude rate, the total cases and population, each band's rate, its share of the standard and its weighted rate, and the standard as it was used, so a reader can see which one it was. `STANDARD_MILLION_1940` holds the US 1940 standard million in 11 age bands, from Curtin and Klein (NCHS, March 1995, appendix table II), as one ready standard. It can be passed as `standard` as it is.

With `confidence` the result also gives the gamma interval (see below); with none, `interval` is `None`.

A directly standardized rate is an index for comparison only. Its size depends on the standard chosen, so compare two such rates only when both use the same standard. Rates from few cases vary a lot from chance alone; Curtin and Klein give at least 25 deaths in total as a very rough guide. The function uses the exact band rates. NCHS rounds band rates to one decimal before weighting, so a published rate can differ in the last place.

## rate_ratio

`rate_ratio(rate_a, rate_b)` gives rate A / rate B for two results of `direct_standardized_rate`, and the difference per person. The result is exact. Both rates must use the same standard: the same name, source and date, and the same shares band by band. Otherwise the result is `different_standards`. The function does not trust the rate fields of the results. It recomputes each rate from the bands and the standard the result echoes, so an edited rate field changes nothing. A band or a standard that fails the checks is refused (`bad_rate_result`, with `which` naming the result and `reason` the refusal). The function cannot tell whether valid counts were changed after the fact: it trusts the counts it is given, as every function here does. A rate B of 0 gives `zero_rate`. The `per` of the two results does not matter. A ratio of standardized rates depends on the standard when the band rates of the two groups do not keep the same ratio from band to band; then compare the band rates instead. No interval is given for the ratio.

## The interval for a count

`incidence_rate` and `standardized_mortality_ratio` take an optional `confidence`, one of `80`, `90`, `95`, `98`, `99` and `99.8` (the levels of the published table the tests use). The limits are the exact Poisson limits of Garwood. The lower limit is the mean that makes a count this large or larger have probability alpha/2; the upper limit is the mean that makes a count this small or smaller have probability alpha/2; for a count of 0 the lower limit is 0. That definition is exact. The limits are found by bisection on the Poisson tail sums computed with 60 significant digits, to within 1e-25, then rounded outward to 10 decimal places (`count_low`, `count_high`). The rate or SMR limits are those numbers times the scale, given exactly (`low_exact`, `high_exact`) and as 12-place decimals rounded outward (`low`, `high`). The interval assumes the count follows a Poisson distribution: cases occur independently at a constant rate. It covers counts of at most 1000; a larger count gives `too_big`. The person-time or the expected count is treated as known without error. For larger counts and for proportions, `stats.wilson_interval` and `stats.risk_comparison` hold the approximate intervals.

## The gamma interval for a standardized rate

`direct_standardized_rate` takes an optional `confidence`, one of the same six levels. The interval is the gamma interval of Fay and Feuer (Statistics in Medicine 1997; 16: 791-801). It treats the cases in each band as independent Poisson counts and the populations and the standard as known without error. Let w_i be the standard share of band i divided by the study population of band i, y the sum of w_i x cases_i (the rate per person), v the sum of w_i^2 x cases_i and wM the largest w_i. The lower limit is the alpha/2 quantile of a gamma distribution with shape y^2/v and scale v/y, and 0 when there are no cases. The upper limit is the 1 - alpha/2 quantile of a gamma distribution with shape (y + wM)^2/(v + wM^2) and scale (v + wM^2)/(y + wM).

This interval is an approximation. The paper shows it is exact when the standard is proportional to the study population, and it was conservative (too wide rather than too narrow) in the paper's simulations. When one band with few people has a large weight, the upper limit can be far above the rate.

Each gamma quantile is computed for scale 1 in 60 significant digits. The incomplete gamma series is summed until the terms left are below 1e-60 of the sum. It is divided by the same series at a point far into the upper tail, where the Chernoff bound on the share left out is below 1e-60. Bisection runs to within 1e-25 and the quantile is rounded outward to 10 decimal places, then multiplied by the exact scale. The limits are given exactly (`low_exact`, `high_exact`) and as 12-place decimals rounded outward (`low`, `high`), with v (`variance_per_person`) and wM (`largest_weight_per_person`). A whole-number shape gives the same numbers as the exact Poisson limits above, which the tests check. The interval covers at most 1000 cases in total; more give `too_big`.

## epidemic_curve

`epidemic_curve(onsets, bin_days, start)` counts onset dates per bin of `bin_days` days (1 unless given). `onsets` is a list of dates written `YYYY-MM-DD`, one per case and nothing else. The first bin starts at `start` if given and at the first onset otherwise; `start` cannot be after the first onset. Give a Monday as `start` for weeks that begin on Monday. Every bin up to the one holding the last onset is listed, empty bins too, each with its first and last day. The result gives the first and last onset, the span in days and the `gaps`: runs of empty bins between the first and the last onset. The shape of a curve does not identify a source or a way of spreading. Recent bins are often incomplete because cases are reported late, and a gap can be a gap in reporting.

## Published cases in the tests

The tests recompute numbers printed in CDC, Principles of Epidemiology in Public Health Practice, Lesson 3 (attack rates, the secondary attack rate, person-time rates and a case fatality ratio), and the Pennsylvania Department of Health worked SMR example (male lung cancer, Scranton, 1975 to 1985: 481 observed, 430.98 expected, SMR 1.12). Direct standardization is checked against Curtin and Klein, Healthy People 2000 Statistical Notes No. 6 Revised (NCHS, March 1995): tables A and B (communities A and B, 42 and 52 per 1,000 on a three-band standard) and appendix table III (stroke in a hypothetical state on the 1940 standard million, 33.0 and 27.8 per 100,000). The text of that report gives the female rate as 27.9 once; its table and the exact computation give 27.8. The gamma interval is checked against table I of Fay and Feuer (Down syndrome births in Michigan, 1950 to 1964, by birth order: five rates and their 95 percent intervals to one decimal, such as 75.5 with 67.7 to 188.3 for birth order 5+). The interval is checked against the table of exact Poisson limits in James Hanley's McGill course notes (counts 0 to 30, six confidence levels, 2 places) and, to 10 places, against two closed forms. The epidemic curve tests are synthetic.

## Limits

Counts and populations of at most 1000000000000, person-time of at most 1000000000000000, `per` of at most 1000000000000, labels of at most 100 characters, sources of at most 500 characters, at most 200 bands (in a study group, a standard or a reference table), at most 100000 onsets, bins of 1 to 366 days, at most 5000 bins and counts of at most 1000 for an interval (the total over the bands for a standardized rate). Input numbers have at most 256 bits in numerator and denominator. A count or a list over its limit gives `too_big`.

## Error codes

`bad_cases`, `bad_population`, `cases_above_population`, `bad_contacts`, `bad_primary_cases`, `bad_secondary_cases`, `no_one_at_risk`, `bad_deaths`, `bad_still_ill`, `deaths_above_cases`, `still_ill_above_survivors`, `bad_person_time`, `bad_per`, `bad_unit`, `bad_observed`, `bad_bands`, `bad_band_entry`, `bad_band`, `bad_rate`, `missing_source`, `missing_source_date`, `duplicate_band`, `zero_expected`, `bad_confidence`, `bad_onsets`, `no_onsets`, `bad_onset`, `bad_bin_days`, `bad_start`, `start_after_first_onset`, `zero_population`, `bad_standard`, `bad_standard_name`, `bad_weight`, `zero_standard`, `bands_do_not_match`, `bad_rate_result`, `different_standards`, `zero_rate` and `too_big`.
