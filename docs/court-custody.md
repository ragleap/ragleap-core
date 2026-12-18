# AI court: custody records for copies of evidence

A first slice of C13 (issue #1848). Plain code in `core/court/custody.py`: no network, no database, no
files and no model. Nothing calls it yet: there is no route, no setting and no table.

The ledger already keeps each original with its sha256, who added it and when, and
`ledger.verify_integrity` re-checks the stored content. This module records what happens next: every
copy made from an original or from another copy, such as a transcript, a translation, a crop or a
redaction.

## A copy record

```json
{"id": "C2", "parent": "C1", "operation": "redact", "actor": "reviewer",
 "at": "2026-12-01T11:00:00+00:00", "tool": "manual", "sha256": "<64 hex>", "note": "names removed"}
```

- `id`: `C1`, `C2`, ... unique within the chain.
- `parent`: an evidence ref (`E1`) or an earlier copy (`C1`).
- `operation`: one of `copy`, `transcribe`, `translate`, `crop`, `redact`, `convert`, `extract`, `other`.
- `actor`: who made the copy (required). `tool` and `note` are optional text.
- `at`: ISO 8601 with a time zone. A time without a zone is refused, because it cannot be ordered.
- `sha256`: the copy's own hash, as the ledger computes it (`digest(text)`).

Unknown fields are refused, so a misspelled field cannot pass silently.

## verify_chain

`verify_chain(original, copies, contents=None)` takes a ledger evidence entry (`ref`, `sha256`,
`added_at`) and its copies in the order they were recorded. Malformed input is refused with an error
code (`bad_original`, `bad_copies`, `bad_copy_id`, `duplicate_copy_id`, `bad_operation`, `bad_time`,
`bad_sha256`, `unknown_field` and others). A record that is well formed but inconsistent comes back
with `intact: false` and a list of problems:

- `unknown_parent`: the parent is neither the original nor a copy in the chain.
- `parent_not_earlier`: the parent is recorded after the copy made from it.
- `dated_before_parent`: the copy is dated before its parent.
- `hash_mismatch`: supplied content does not match the recorded hash (original or copy).

`contents` maps an id to its text so its hash can be re-computed. An id without content is listed in
`checks_not_run` with the reason and `fully_checked` is `false`: a check that could not run is never
counted as passed.

## lineage

`lineage(copies, "C2")` returns the path back to the original (`["C2", "C1", "E1"]`) and the
operations applied, newest first.

## Limits

A clean result says the records agree with each other and with the content supplied. It does not say
the content is true, and the module never calls evidence real or fake. The manipulation checks for
media and documents in #1848 (metadata, edited regions, repeated patterns) are not part of this slice,
and copies are not stored in the database yet.
