# AI court checks: medical records

Status: **library only, nothing calls it yet** (part of issue #1986, the medicine and health sciences pack, in the mathematics and science toolkit, issue #1973, see ai-court.md). This page describes `core/court/record_checks.py`. It is plain code: standard library only, no network, no database, no files and no model. It is off by default because no checker, route or pack calls it. Every function returns a dictionary with `ok` and never raises. A refusal comes back as `{"ok": False, "error": code}`.

## What it is for

Medical records and skeletal measurements turn up in forensic pathology, anthropology and psychiatry cases. Before anyone reads meaning into a record, the record itself can be checked. Are the times in order? Is every entry inside the stay it belongs to? Is one measurement written in two units? Is an entry copied twice, or written with two values? Does a reported value sit inside the reference range the laboratory gave? Does a reported infusion rate follow from the amount and the time? What stature interval does a published formula give for a measured bone? This module answers those questions with exact arithmetic and says under which assumptions.

## What it does not do

It never diagnoses. It does not say what caused a death or an injury, it does not judge the manner of death, it does not identify a person or remains, it does not match dental or skeletal records and it says nothing about a person's mental state or sanity. Those stay with a licensed expert. The court flags inconsistencies and missing records; it does not explain them. A result is worded "under these assumptions the calculation gives X"; a qualified human expert signs anything that names a cause, a person or a match (#1996).

It gives no clinical judgement. `dose_rate` does arithmetic on the numbers in the record. It does not say whether a dose is right, safe or usual, and it gives no recommended doses. A reference range is not a diagnosis.

It holds no medical reference values of its own. Reference ranges, rate limits and their sources come from the caller, because ranges differ between laboratories, methods and populations.

Not built yet, on purpose: cause or manner of death, identification of remains, odontology or skeletal matching, age at death, stature from two or more bones or from fragments, anything about mental state, drug concentrations from a dilution, drip rates in drops per minute and conversions between mass and volume.

## Privacy

Health data is sensitive and private by default (#1849). The functions read only the numbers, times and opaque ids the caller passes in. Results carry those ids, refs, times and numbers back, nothing more: no names, no free text from the record. Keep record ids opaque. The tests use invented records only.

## Exact results

Numbers are given as whole numbers, fractions or decimals written as text; a float is refused because it is not exact. Every computed number is an exact fraction, shown with its exact form and a decimal with 12 places. Times are ISO 8601 text such as `2026-01-05T08:00`, with optional seconds, fractions of a second and a zone (`Z` or `+02:00`). The shape is checked by the same code as `timelines.py`. Times with a zone are compared in UTC; a call that mixes times with and without a zone is refused.

## Functions

## record_consistency

`record_consistency(entries, bounds, max_rates)` reports facts about the entries of a record. Each entry is `{"record", "ref", "at", "kind", "value", "unit"}`: an opaque record id, an opaque ref that is unique in the call, a time, a measurement kind (an id such as `pulse` or `glucose`), an exact value and a unit label as written (such as `mmol/L`). Ids are 1 to 64 characters: an ASCII letter or digit, then letters, digits, `-` and `_`. Units are 1 to 32 printable characters with no white space.

`bounds` is optional: a list of `{"record", "start", "end", "label", "source"}`, one per record, with a start, an end or both. An example is an admission and a discharge with the page of the record they come from. `max_rates` is optional: a list of `{"kind", "unit", "max_change", "per_seconds", "source"}`, one per kind and unit. These limits are the caller's, with their source. This module has none of its own.

The findings come in seven lists:

- `out_of_order`: an entry whose time is earlier than the entry just before it in the same record, in the order given. The order of the list is taken as the order of the record, so this depends on that order (`timelines.py` sorts by id; this function does not).
- `before_start` and `after_end`: an entry strictly before its record's start or strictly after its end. An entry exactly at a bound is inside.
- `mixed_units`: one kind written in more than one unit in the same record, with the refs for each unit. Nothing is converted.
- `duplicates`: entries of one record with the same time, kind, unit and value (compared exactly, so `80` and `80.0` are the same) under different refs.
- `conflicting_values`: entries of one record with the same time, kind and unit but different values.
- `fast_changes`: two entries of one record, kind and unit, next to each other in time, whose change is faster than the caller's limit. The change, the seconds between them, the change scaled to `per_seconds`, the limit and its source are given. A change exactly at the limit is not listed. Two entries at the same time are left to the duplicate and conflict lists.

The result gives `counts` for each list, `consistent` (true when every list is empty), `records` and, when bounds are given, `records_without_bounds`. Each list shows at most 200 findings; `truncated` names the lists that were cut. A duplicate or a conflict can be a copying error, a correction or two real measurements; the record alone does not say which.

## reference_range

`reference_range(value, unit, range)` says where a reported value lies against a reference range the caller supplies. The range is `{"low", "high", "unit", "source", "population"}` with an optional `"source_date"`. The source and the population are required, because laboratories differ and a range belongs to the group it was built from. The range is closed. The result's `position` is one of `below`, `at_low`, `inside`, `at_high` and `above`, and `outside_by` gives the distance outside the range (0 when inside or at a limit). The units must be written the same way; `mmol/L` and `mmol/l` are refused with `unit_mismatch` and nothing is converted. A reference range is not a diagnosis: a value outside it also occurs in healthy people, and a value inside it does not show that a person is well.

## dose_rate

`dose_rate(amount, unit, duration, duration_unit, weight, weight_unit, reported)` does exact dose and rate arithmetic from reported numbers. The amount is in `mcg`, `mg` or `g` (mass) or `mL` or `L` (volume), and is 0 or more. Give a duration with its unit (`s`, `min`, `h` or `day`), a weight with its unit (`kg`, `g`, `lb` or `oz`, with the exact factors of `forensics.py`), or both. The result's `rates` lists the amount per time (such as mL/h), per weight (such as mg/kg) or per weight per time (such as mg/kg/h), first in the caller's units and then per kg and per hour, without repeats.

`reported` is optional: `{"value", "unit", "source"}`, a rate written in the record, such as `{"value": "125", "unit": "mL/h", "source": "chart page 3"}`. Its unit is the amount unit, then `/` and a weight unit, a time unit or both in that order (such as `mcg/kg/min`). The amount must be the same kind as the given amount (mass or volume); mass and volume are never mixed. The computed rate is changed to the reported unit exactly and compared: `matches`, `difference` (reported minus computed) and `ratio` (reported over computed, `None` when the computed rate is 0). Reported figures are often rounded, so a small difference can be rounding. The amount is taken as the total over the whole duration, given at a constant rate.

## stature_range

`stature_range(bone, length_cm, formula, k)` gives a stature estimate from the length of one long bone (`femur`, `tibia`, `fibula`, `humerus`, `radius` or `ulna`) in centimetres, with a regression formula the caller supplies: `{"bone", "slope", "intercept", "standard_error", "unit", "population", "source"}` with an optional `"source_date"`. The unit must be `cm` and the formula's bone must be the bone given. The estimate is slope times length plus intercept, and the interval is the estimate plus or minus k standard errors; k is 2 unless given, a choice of this module, and the result says whether it was given. Everything is exact. The result repeats the formula, its population and its source, marked as not checked by this module.

Why there is no built-in table: the caller supplies the formula. The plan was a versioned table of Trotter and Gleser coefficients. Jeong and others (Forensic Sciences Research 2023, doi:10.1093/fsr/owad008, Table 1) print the 1952 and 1958 coefficients for US White males, but that table prints no standard errors, and no fetched primary or reliable secondary source gave the standard errors next to the same coefficients. A table without its error band would break the rule that every estimate comes with its band, so the coefficients, the standard error, the population and the source all come from the caller. The tests use the Jeong coefficients with synthetic standard errors and say so.

The guidance followed is the SWGANTH Stature Estimation guideline (Scientific Working Group for Forensic Anthropology, issue date 08/02/2012, revision 1, read 2026-12-20). An estimate plus or minus k standard errors is not a full prediction interval: a prediction interval is wider away from the sample's mean bone length. SWGANTH asks for an explicit prediction interval and for the word interval, not range; the function keeps the name `stature_range` from the issue, and its result says interval. No age correction is applied: regression formulas estimate a maximum living height and may overestimate height at death for older adults. For a tibia the result adds the SWGANTH warning that Trotter's tibia length apparently left out the medial malleolus. A stature interval narrows a search; it does not identify a person or remains.

## Limits



Records of at most 2000 entries, at most 100 bounds and 100 rate limits, at most 200 findings shown in each list, ids of at most 64 characters, units of at most 32 characters, sources and labels of at most 500 characters, input numbers of at most 256 bits in numerator and denominator, durations and rate periods of at most 1000000000 seconds and weights of at most 1000 kg. Bone lengths above 0 and at most 200 cm, slopes above 0 and at most 1000, intercepts of at most 1000 either way, standard errors above 0 and at most 50 cm and k above 0 and at most 4. A list over its limit gives `too_big`. A refusal about one entry, bound or limit also gives its `index` in the list.

## Error codes

`no_entries`, `too_big`, `bad_entry`, `bad_record`, `bad_ref`, `bad_kind`, `bad_time`, `bad_value`, `bad_unit`, `duplicate_ref`, `bad_bounds`, `bad_bound`, `bad_bound_time`, `duplicate_bound`, `bad_rates`, `bad_rate`, `duplicate_rate`, `mixed_zones`, `bad_range`, `bad_range_bounds`, `bad_range_unit`, `missing_range_source`, `missing_population`, `unit_mismatch`, `bad_amount`, `bad_duration`, `bad_duration_unit`, `bad_weight`, `bad_weight_unit`, `missing_divisor`, `bad_reported`, `bad_reported_unit`, `reported_not_computable`, `bad_bone`, `bad_length`, `bad_formula`, `bone_mismatch`, `bad_formula_unit`, `bad_standard_error`, `missing_formula_source` and `bad_k`.
