# AI court checks: peak lists

Status: **library only, nothing calls it yet** (part of issue #1984, in the mathematics and science toolkit, issue #1973, see ai-court.md). This page describes `core/court/peak_lists.py`. It is plain code: standard library only, no network, no database, no files and no model. It is off by default because no checker, route or pack calls it. Every function returns a dictionary with `ok` and never raises. A refusal comes back as `{"ok": False, "error": code}`.

## What it is for

A lab report, an expert statement or a paper often lists the peaks of a spectrum: m/z values from a mass spectrum, wavenumbers from an infrared spectrum, wavelengths from a UV or visible spectrum, or chemical shifts from an NMR spectrum. A claim then says the list "fits" a reference entry. This module pairs the reported peaks with the peaks of a reference list the caller supplies, under a tolerance the caller states, and gives the counts exactly. The reader can then see how many reference peaks were found, which were missing and which reported peaks had no partner.

## What it does not do

It never says what a substance is, and it never says two spectra match. A result is worded "under these assumptions the calculation gives: the reported list agrees with reference X on k of n reference peaks under tolerance T". Agreement on peaks is not an identification: other substances can share the same peaks, and a mixture can show peaks from several. A qualified expert signs anything that names a substance match (#1996).

Not built: peak picking from raw spectra, a spectral library, library downloads or look-ups, unit conversion between scales, and scoring or similarity measures. The module holds no reference data; every reference list comes from the caller with its source. It gives no synthesis routes and no quantities for making any substance (#1999).

## Inputs

Numbers are given as whole numbers, fractions or decimals written as text; a float is refused because it is not exact.

- A reported list is `{"unit", "source", "peaks"}`. The source names where the list came from, for example a ledger item.
- A reference list is `{"id", "version", "source", "source_date", "unit", "peaks"}`, for example a library entry with its number, the library version, where it was read and when.
- A peak is `{"position"}` or `{"position", "intensity"}`. The intensity is a relative intensity above 0 on any scale.
- The unit is one of `m/z`, `cm^-1`, `nm` and `ppm`. Both lists must use the same unit; nothing is converted. Positions must be above 0, except in `ppm`, where chemical shifts can be zero or negative.
- A tolerance is `{"kind", "value", "source"}`. The kind is `absolute` (in the unit of the lists) or `relative` (a plain fraction of the reference position, below 1, so 5 ppm of mass accuracy is written `5/1000000`). The source names where the tolerance came from, for example the instrument's stated accuracy. A relative tolerance on `ppm` positions is refused, because a chemical shift is measured from an arbitrary zero.

## Matching rule

A reported peak and a reference peak can pair when the absolute difference of their positions is at most the tolerance (the boundary counts). All such pairs are taken closest first; ties go to the lower reference position, then the lower reported position, then the earlier reference peak in its list, then the earlier reported peak in its list. A pair is kept only when neither peak is already paired, so each reference peak pairs with at most one reported peak and each reported peak with at most one reference peak. The order of the lists matters only through the last two tie rules, which apply only to peaks at the same position in one list.

Closest first is not a maximum matching. In a crowded region a different pairing could pair more peaks. Duplicate positions are kept as separate peaks.

## Functions

## compare_peaks

`compare_peaks(reported, reference, tolerance, intensity_check)` pairs one reported list with one reference list. It returns:

- `matched`: each pair with both indexes, both positions, the `difference` (reported minus reference), `abs_difference` and `allowed`, the tolerance in the unit of the lists for that reference peak.
- `reported_unmatched` and `reference_missing`: the peaks left without a partner, with their indexes and positions.
- `counts`, `share_of_reference_matched` (k / n), `share_of_reported_matched` (k / m), `total_abs_difference` and `largest_abs_difference` (`None` when nothing paired), all exact.
- `statement`, `matching_rule`, `assumptions` and `notes`, with the reference and tolerance echoed with their sources.

`intensity_check` is `None` unless given as `{"max_ratio", "source"}` with a ratio bound of at least 1. Each list is scaled to its own largest intensity. For each pair where both peaks carry an intensity, the ratio of the scaled reported intensity to the scaled reference intensity is given exactly, with `within` true when it lies between 1 / max_ratio and max_ratio (both ends count). A pair without an intensity on one side is marked `no_intensity` and not compared. This is a ratio check for each pair, not a score: relative intensities depend on the instrument and its settings.

## rank_references

`rank_references(reported, references, tolerance)` compares one reported list with each of 1 to 20 reference lists by the same matching rule and orders them. The order rule: higher share of reference peaks matched first; then lower total absolute difference over the pairs; then the earlier reference in the list given. Reference ids are never sorted. No two references may share both id and version. Each row of `ranking` gives the `rank`, the `reference_index` in the list given, the reference with its source, the counts, both shares, the total absolute difference, `tied_with_previous` (true when share and total equal those of the row above) and its own statement. Intensities are not used for the order; for one reference, `compare_peaks` gives the ratio check and the details of each pair.

A high share is not an identification. The first reference is the one whose listed peaks were found most often under the tolerance. It is not shown to be the substance in the sample, and the right substance may not be among the references at all. A short reference list reaches a high share easily: one peak found out of one listed is a share of 1.

## Assumptions

Every result lists them: both lists use the same unit and scale; the reported positions were calibrated as their source says; the tolerance and its source suit the instrument and the method; the reference entry was measured under comparable conditions (for example ionisation energy, solvent, phase and resolution). A reference peak missing from the reported list may be below the detection limit or cut by a reporting threshold, and a reported peak with no partner may come from another substance, the background or noise.

## Tests

`tests/test_court_peak_lists.py` uses two published peak tables as data: the electron ionization mass spectra of ethanol (NIST MS number 118507) and water (NIST MS number 7) from the NIST Chemistry WebBook (NIST Standard Reference Database 69), read from the JCAMP-DX files on 2026-12-20. The tolerances used with them and every other peak list in the tests are synthetic and labelled as such.

## Limits

Lists of 1 to 200 peaks, 1 to 20 reference lists in a ranking, at most 100000 candidate pairs within tolerance in one call (added up over all references in a ranking), position, intensity and tolerance numbers of at most 256 bits in numerator and denominator, labels of at most 240 characters and sources of at most 500 characters. A list of peaks or of references over its limit gives `too_big`, and so do too many candidate pairs, with `argument` set to `pairs`. A reference id, version or date goes into the statement, so it must be printable text without line breaks or control characters.

## Error codes

`bad_peak_list`, `unknown_unit`, `missing_source`, `bad_reference_label`, `bad_peaks`, `empty_peaks`, `bad_peak`, `bad_position`, `bad_intensity`, `unit_mismatch`, `bad_tolerance`, `relative_tolerance_on_ppm`, `bad_intensity_check`, `bad_references`, `empty_references`, `duplicate_reference` and `too_big`. A refusal about a list names it in `argument`; a refusal about a peak also gives its `index`; a refusal about one of the references in a ranking also gives its `reference_index`.
