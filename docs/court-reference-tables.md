# Court reference tables (proposed first slice, #1997)

The versioned, read-only catalogue starts with the exact common prefixes in
[BIPM's SI Brochure, ninth edition (2026 update), section 3](https://doi.org/10.59161/AUEZ1291).
Use explicit `(name, version, key)` via `core.court.reference_tables.lookup`.
For replay, retain the table, version, key and exact quantity from the result.
An unknown version or key is an error; do not substitute the latest table.
New values belong in a reviewed new version; preserve old snapshots. There is
no runtime fetch. Existing checkers and the proof log are not connected yet.

Example: `lookup("si-prefix-scale", "1", "milli")` returns exact `1/1000` with
unit `1` (a dimensionless multiplier), a version, source and source date.
This table does not validate the dimensions or precision of a case input.

Pass the complete original lookup result to `validate_replay_record` to
check a saved reference against the pinned value and metadata. It rejects
altered quantities, units or source metadata and never falls back to a newer
version. This checks a lookup record, not the authority of an evidence item.

Table `english-letter-counts`, version `1`, holds the exact single-letter
counts for `A` to `Z` from the letter chart in Peter Norvig's
[English Letter Frequency Counts: Mayzner Revisited](https://norvig.com/mayzner.html),
computed from the Google Books Ngrams English 20120701 corpus. The page itself
is undated. The 26 counts add up to the page's stated total of
3,563,505,777,820 letters. `core/court/ciphers.py` divides each count by that
sum.

Table `standard-gravity`, version `1`, holds the standard acceleration of
gravity `g_n`, exactly `9.80665` m/s^2, as listed by
[NIST in the 2022 CODATA recommended values](https://physics.nist.gov/cgi-bin/cuu/Value?gn).
It is exact by definition (3rd CGPM, 1901). It is a conventional value: local
gravity differs by up to about 0.3 percent with latitude and height.
`core/court/calculus.py` uses it for the skid-mark speed range.

Table `video-frame-rates`, version `1`, holds the eight exact frame rates of
Table 6-4 (`frame_rate_value`) in ITU-T Rec. H.262 | ISO/IEC 13818-2, for
`frame_rate_code` 0001 to 1000. The keys are the rounded rates written with
a decimal point (the table prints them with decimal commas, such as 29,97):
`23.976` is exactly 24000/1001, `29.97` is
30000/1001 and `59.94` is 60000/1001; `24`, `25`, `30`, `50` and `60` are
whole numbers. The unit is `frames per second`. The values were checked
against the Draft International Standard (ISO/IEC JTC1/SC29/WG11 N0702,
25 March 1994). `core/court/signals.py` accepts a lookup result from this
table as the stated frame rate.

Table `carbon-14-half-life`, version `1`, holds the half-life of carbon-14 as
listed by [NNDC NuDat 3](https://www.nndc.bnl.gov/nudat3/decaysearchdirect.jsp?nuc=14C&unc=NDS):
`half_life` is `5700` y and `uncertainty` is `30` y, from the ENSDF evaluation
by F. Ajzenberg-Selove, Nuclear Physics A523, 1 (1991). The page was read on
2026-12-19. The uncertainty is a standard uncertainty, not a hard bound.
`core/court/motion_models.py` can use it for a decay elapsed-time range.

Table `standard-atomic-weights`, version `1`, holds the abridged standard
atomic weight and its plus-or-minus for each of the 84 elements that have
one in the
[CIAAW Abridged Standard Atomic Weights 2024](https://www.ciaaw.org/abridged-atomic-weights.htm)
table (Atomic Weights 2021 with the 2024 revisions for gadolinium, lutetium
and zirconium). The page was last modified on 2024-10-23 (its HTTP header)
and was read on 2026-12-20. Values are copied as printed, trailing zeros
kept: key `H` is `1.0080` and key `H:uncertainty` is `0.0002`. Key
`H:footnotes` holds the CIAAW footnote letters as printed (`g`, `m`, `r`),
and is absent for elements without footnotes. These are the abridged values,
not the interval standard atomic weights and not conventional values. On its
[standard atomic weights page](https://www.ciaaw.org/atomic-weights.htm),
CIAAW reads a full-table value plus or minus U as the range in which the
atomic weights of normal materials are expected to lie. The abridged page
does not say how to read its plus-or-minus; reading it the same way is
`core/court/chemistry.py`'s choice. The unit is `1`: atomic weights are
dimensionless. `core/court/chemistry.py` uses it for molar masses.
