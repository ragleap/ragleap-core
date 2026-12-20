# AI court checks: degree days and taxon lists

Status: **library only, nothing calls it yet** (part of issue #1984, in the mathematics and science toolkit, issue #1973, see ai-court.md). This page describes `core/court/degree_days.py`. It is plain code: standard library only, no network, no database, no files and no model. It is off by default because no checker, route or pack calls it. Every function returns a dictionary with `ok` and never raises. A refusal comes back as `{"ok": False, "error": code}`.

## What it is for

Entomology and botany questions in a case file. Insects develop faster when it is warm, so the heat above a base temperature, added up day by day as degree days, says how far development could have gone. The module adds up degree days from daily minimum and maximum temperatures, finds the range of start dates from which a published number of degree days could be reached by a stated date, and compares an observed pollen or plant list with a regional reference list.

## What it does not do

It never gives a time of death. It does not identify a species, and it holds no species table: the base, the upper threshold and the degree days a stage needs are caller-supplied, because published tables vary by species, study and population. It does not correct weather station temperatures for the scene and does not model the heat a larval mass makes. A taxon list comparison is a signal for an expert, not evidence of where a sample came from. It never names a person; a qualified expert signs anything that names a person or a source (#1996). It does not call genotypes or compute allele frequencies.

## Exact and approximate results

Every degree day is an exact fraction under its method, shown with an exact form and a decimal with 12 places. The methods are models of a day's temperature curve, so the result is exact arithmetic on an approximate model. Numbers are given as whole numbers, fractions or decimals written as ASCII text; a float is refused because it is not exact.

## Inputs

A day is a record `{date, min, max, ref}`: the date as `YYYY-MM-DD`, the day's minimum and maximum temperature, and a ledger reference (`E1`, `E2` ...) to the evidence the temperatures come from. Days must follow each other with no gap and no repeat, and the minimum may not be above the maximum. The unit is `C` or `F` and applies to every temperature, the base and the upper threshold. The two units give different degree days: nine Fahrenheit degree days make five Celsius degree days.

## Functions

## accumulated_degree_days

`accumulated_degree_days(temperatures, base, method, unit, upper, scale)` gives each day's degree days above the base (the lower developmental threshold) and the running total. The methods:

- `average`: degree days = max(0, (max + min) / 2 - base). A day whose mean is at or below the base adds 0, never less. This method takes no upper threshold: giving one is refused.
- `single_triangle`: the temperature is taken to rise in a straight line from the minimum to the maximum over the day, and the degree days are the mean of max(0, T - base) over that line. With an upper threshold, T is held at the upper threshold above it (horizontal cutoff). The formulas are the six cases on the Oregon State page below, in its order, and a day with min equal to max never reaches a division.

With `scale` set to `hours` each value is 24 times the day's degree days (degree hours). These come from daily minimum and maximum temperatures, not from hourly readings. The result echoes the method, its formula, the unit, the base and the upper threshold, and carries its assumptions.

## development_window

`development_window(temperatures, unit, required_add, by_date, method, upper)` finds the range of start dates from which the degree days a stage needs could be reached by the end of `by_date`. `required_add` is `{low, high, base, unit, source}`: the degree days as an interval from a published table, the base they were measured above, their unit and their source. Its unit must equal the unit of the temperatures. The base comes from `required_add`, so the series is always computed above the base the table used. Days after `by_date` are not used.

A start at the beginning of a day counts that whole day; a start part way through a day counts part of it, anywhere from none of it to all of it. `by_date` counts in full. So a day is a possible start when the total from its beginning is at least `low` and the total from the next day is at most `high`. The latest start is the last day whose total reaches `low`. The earliest start is the first possible day. When the first day of the series is already a possible start and its total is at most `high`, earlier days could be possible too: `earliest_bounded` is false and the statement says "on or before". When even the first day falls short of `low`, `reached` is false and earlier temperatures are needed. The statement reads "Under these assumptions the development could have started between A and B". The uncertainty is large: weather station temperatures can differ from the scene, a larval mass makes its own heat, the species must be identified by an expert, and published degree days vary by study and population.

## list_compare

`list_compare(observed, reference, source)` compares an observed pollen or plant taxon list with a regional reference list from `source`. Each name is normalized (Unicode NFC, runs of spaces collapsed to one, case folded) and the lists are compared by exact set arithmetic: `in_both`, `observed_only` and `reference_only`, each sorted, with the counts, the share of observed taxa on the reference list and the names that appear more than once. Synonyms, authors, misspellings and names at different ranks (a genus and a species in it) are not linked. A taxon missing from the reference list does not show that the sample came from elsewhere.

## Sources

Each page was read on 2026-12-20.

- Average method and its known answer: Utah State University Extension, "Using Degree Days to Time Treatments for Insect Pests", Marion Murray, March 2020 (https://extension.usu.edu/pests/research/degree-days). Example 1: a high of 72 F and a low of 44 F give 8 degree days above a base of 50 F, and days that do not exceed the base add zero.
- One degree day: UC IPM, "Degree-days" (https://ipm.ucanr.edu/WEATHER/ddconcepts.html): 52 F held for 24 hours, 1 degree above a lower threshold of 51 F, gives one degree-day; nine Fahrenheit degree-days make five Celsius degree-days.
- Single triangle formulas: Oregon State University, "Degree-Day Calculation Methods" (https://hopper.science.oregonstate.edu/CalcMethods.html), which lists the six cases with horizontal cutoff. The page sits behind a bot check, so it was read through a fetch tool, not downloaded; two readings agreed on the cases and their order. It gives no worked numbers, so the triangle tests are synthetic and check every case against an exact integral of the straight-line day.

## Limits

At most 1000 days, temperatures, bases and thresholds of at most 200 in size, numbers of at most 64 bits in numerator and denominator, required degree days of at most 100000, sources of at most 500 characters, and at most 5000 taxon names of at most 200 characters each per list.

## Error codes

`bad_temperatures`, `empty_series`, `too_big`, `bad_record`, `bad_ref`, `bad_date`, `bad_temperature`, `min_above_max`, `not_consecutive`, `bad_method`, `bad_unit`, `bad_base`, `upper_not_used`, `bad_upper`, `bad_scale`, `bad_required_add`, `unit_mismatch`, `missing_source`, `bad_by_date`, `date_not_in_series`, `bad_observed`, `bad_reference`, `empty_list` and `bad_name`.
