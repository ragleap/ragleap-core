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

Table `english-letter-counts`, version `1`, holds the single-letter counts for
`A` to `Z` in billions of letters, rounded to 0.1, as published in Peter
Norvig's [English Letter Frequency Counts: Mayzner Revisited](https://norvig.com/mayzner.html),
computed from the Google Books Ngrams English 20120701 corpus. The page itself
is undated. The rounded counts add up to 3563.6 billion; the page states a total
of about 3563.5 billion. `core/court/ciphers.py` divides each count by the sum
of the 26 stored values.
