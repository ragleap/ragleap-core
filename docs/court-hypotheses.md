# AI court: evidence grades and competing hypotheses

Status: **library only, nothing calls it yet** (issue #1926, part of the AI court, see ai-court.md). There is no route, no setting and no dashboard page. This page describes two modules. `core/court/hypotheses.py` is plain code: no database, no network, no files, no clock and no model. `core/court/grades.py` keeps the grades in the table `court_evidence_grades` and writes a proof log record for every change. Every function returns a dictionary with `ok` and never raises. A refusal comes back as `{"ok": False, "error": code}`.

## What it is for

Two analyst techniques, in a form that code can check.

- Every evidence item can get two grades: how reliable its source is, and how credible the information is. A claim is no stronger than its weakest cited item.
- A matrix of competing hypotheses. A person marks each evidence item as consistent, inconsistent or neutral for each hypothesis. Items that separate the hypotheses are marked diagnostic. A hypothesis is judged by what contradicts it, not by what agrees with it. The whole matrix is shown, so a person can disagree cell by cell.

## The two grades

A grade is an input. It is given by a person, never computed by a model. The two grades are never combined into one score. Each is reported on its own.

Source reliability, strongest first:

| Grade | Meaning |
|---|---|
| `A` | completely reliable |
| `B` | usually reliable |
| `C` | fairly reliable |
| `D` | not usually reliable |
| `E` | unreliable |
| `F` | reliability cannot be judged |

Information credibility, strongest first:

| Grade | Meaning |
|---|---|
| `1` | confirmed by other sources |
| `2` | probably true |
| `3` | possibly true |
| `4` | doubtful |
| `5` | improbable |
| `6` | truth cannot be judged |

A source grade is exactly one of the six capital letters. An information grade is exactly a whole number from 1 to 6, not `True`, not `3.0` and not `"3"`. An item is graded on both scales at once or not at all. F and 6 are what "not known" looks like on one scale.

An item with no grade is ungraded. Ungraded is not the same as F6. Every item is ungraded until someone grades it, including every item that was added before this table existed.

For "weakest", F is below E and 6 is below 5. An item whose source or information cannot be judged lends no strength to a claim.

The existing `reliability` field of an evidence item (`primary_record`, `official_report`, `reputable_report`, `forum`, `unknown`) describes the kind of source and is not a grade. Whoever adds the item sets it. The new code does not read it and does not turn it into a grade.

## Who gives a grade

A grade is set by a named person. The name is only a name: the code cannot check that it belongs to a person and not to a program. The proof gate has the same limit for the judges (see court-proof.md). Tying the name to a signed-in user comes with a route, which does not exist yet.

Rules that compute a grade (the issue says "a person or a fixed rule") are not built yet. The table already allows a row of kind `rule`, so a later rule path needs no schema change.

## Rules the grade writer enforces

- **History, not an update.** Evidence rows are never updated, so a grade is not a column of the item. Each grading adds a row. The newest row of an item is its grade. Old rows stay.
- **Every change is logged.** The grade row and a proof log record are written in one transaction. Both are stored or neither is. The row names its record (`log_seq`), and a foreign key refuses a grade row without its record.
- **Changes only.** The same grade as the current one is refused with `same_grade`, and nothing is written. Changing one scale only is a change. Going back to an earlier grade is a change too.
- **A frozen case.** A grade change on a decided or closed case is refused with `case_not_open`. A grade changed after the verdict would quietly change what the verdict rested on. The grades can still be read.
- **Tenants.** Every query names the tenant. Another tenant's case is `not_found`.
- **Two writers.** The case row is locked while a grade is written. Two people grading the same item at once are put in a line: the log has no gap, and each row matches its record.

The log record has kind `human`, the person's name as agent, and 0 tokens. Its payload is `{"event": "grade", "evidence": "E3", "sha256": ..., "source": "B", "information": 2, "previous": null or {"source", "information"}, "by_kind": "person", "by": name}`. `sha256` is the fingerprint the ledger keeps for the item.

## The matrix

- 2 to 10 hypotheses. Each has an id (`H1`, `H2`, ...) and a text of at most 500 characters, with no control characters, no line or paragraph separators (U+2028, U+2029) and no bidi marks, embeddings, overrides or isolates.
- 1 to 200 evidence ids (`E1`, `E2`, ...). The same 200 evidence ids limit applies to a claim.
- A mark for every cell: `consistent`, `inconsistent` or `neutral`. A missing cell is refused. It is never filled in as neutral.

An item is diagnostic when its marks are not all the same across the hypotheses. All consistent, all inconsistent and all neutral are not diagnostic. Neutral counts as a mark: consistent for one hypothesis and neutral for another is diagnostic.

The ranking is a count of contradictions: the number of items marked inconsistent for each hypothesis. Consistent and neutral marks add nothing. The count is not weighted by grades. The grades are shown beside each item, so a person can discount a weak contradiction. Hypotheses with the same count share a rank (1, 1, 3). The ranking is not a result. Fewest contradictions is a count, not a finding, and the answer has no key that names a winner.

The marks are inputs too. The code does not check that a mark is right.

## What it does not do yet

- The verdict gate does not read grades or the matrix. A grade does not block or allow a claim or a verdict.
- The matrix is not stored. It exists only in the answer of `compare` and `render`.
- `prooflog.report` does not print the grades or the matrix yet. Until it does, `render` is how a person sees the matrix.
- `render` prints the hypothesis texts as given. A report that shows them must pass them through the report's own wording check.
- There is no reason text on a grade, no reader of the grade history, and no check that compares grade rows with their log records.

## Functions

## compare

`compare(hypotheses, evidence, cells, grades=None)` returns the whole matrix. `hypotheses` is a list of `{"id", "text"}` with exactly those two keys. `evidence` is a list of evidence ids. `cells` is `{evidence id: {hypothesis id: mark}}`. `grades` is `None` or a dictionary such as the `grades` of `current`: only the listed evidence ids are looked up, an absent or `None` entry means ungraded, and other keys of an entry are ignored.

The answer has `hypotheses` (in id order), `matrix` (one row per item in id order, with `evidence`, `grade`, `marks` and `diagnostic`), `diagnostic` and `not_diagnostic` (the ids of each kind), `ranking` (one entry per hypothesis with `hypothesis`, `rank`, `inconsistent` and `contradicted_by`, fewest first) and `least_contradicted` (every hypothesis at rank 1; two or more mean a tie). Ids are in numeric order, so `E2` comes before `E10`. The answer is the same for any order of the lists and keys, and the inputs are not changed.

A refusal names only ids that passed the checks, never an unknown key or value.

## claim_grade

`claim_grade(evidence_refs, grades)` is the grade of a claim that cites the given items: `cited`, `source`, `information`, `source_items`, `information_items` and `ungraded`. When every cited item is graded, `source` is the weakest source grade among them and `source_items` the items that hold it. The same is done for `information`, separately, so the two can come from different items. When any cited item is ungraded, both grades are `None`, both item lists are empty and `ungraded` lists those items. A claim citing nothing has `cited` 0 and no grade. Here `grades` may not be `None`.

## render

`render(hypotheses, evidence, cells, grades=None)` runs `compare` and returns `text`: a line for each hypothesis with its text, a line for each item with its grade (`B2`, or `--` when ungraded), a letter per hypothesis (`C`, `I`, `N`) and `*` on a diagnostic item, then each hypothesis with its count and the items that contradict it. The last line is always "Marks and grades are inputs. Fewest contradictions does not mean true." A refusal of `compare` comes back as it is.

## set_grade

`set_grade(case_id, ref, source, information, person)` grades one item of an open case. The checks of the arguments come before any database call. `person` is a name of at most 100 characters after spaces at both ends are removed, with no control characters, no line or paragraph separators (U+2028, U+2029) and none of the invisible format characters that the proof log report removes. It is stored without those spaces. The answer is `{"ok": True, "ref", "source", "information", "previous", "log": {"seq", "digest"}}`, where `previous` is the grade before (or `None`) and `log` is the proof log record. `same_grade` comes back with the current `source` and `information`.

## current

`current(case_id)` returns `grades`, `{ref: {"source", "information", "by_kind", "by", "at", "log_seq"}}` for every graded item, and `ungraded`, the ids of the items with no grade, in numeric order. The `grades` value can be given to `compare` and `claim_grade` as it is. It also answers for a decided or closed case.

## The table

The table `court_evidence_grades` has the columns `id`, `case_id`, `evidence_id`, `source_reliability`, `information_credibility`, `graded_by_kind`, `graded_by`, `log_seq`, `created_at` and `tenant_id`. The database refuses a value off either scale, a kind other than `person` or `rule`, an empty name, a row whose (`case_id`, `log_seq`) has no proof log record, and a second row on the same record. It is a tenant table: it is in the tenant inventory and in both row-level security files, and tenant export and erase find it through its foreign keys. Deleting a case removes its grade rows.

Needs a schema block on production. On a server with an existing database, apply the block at the end of `db/schema.sql` before a release that contains this code. The block starts with `-- AI court, stage C1c`. It is additive and idempotent, and it must come after the court tables and the proof log block. If row-level security was applied with `db/tenant_rls.sql`, apply that file again afterwards.

## Error codes

From `compare`, `claim_grade` and `render`, checked in this order: `bad_hypotheses`, `needs_two_hypotheses`, `duplicate_hypothesis`, `bad_evidence_refs`, `bad_cells` (not a dictionary, a row that is not a dictionary, more rows than items or more marks in a row than hypotheses), `unknown_cell` (a row or a mark for an id that is not listed), `missing_cell` (with `evidence` and `hypothesis` of the first missing cell), `bad_mark` (with the cell's ids), `bad_grades` (not a dictionary) and `bad_grade` (with `evidence`).

From `set_grade` and `current`: `bad_id`, `bad_ref`, `bad_source`, `bad_information`, `bad_person`, `not_found`, `case_not_open` (with `status`), `unknown_evidence`, `same_grade` and `database`.

## Limits

2 to 10 hypotheses, 200 evidence ids in a matrix or a claim, 500 characters in a hypothesis text, 12 characters in an id and 100 characters in a name.
