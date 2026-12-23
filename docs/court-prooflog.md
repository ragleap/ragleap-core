# AI court: the proof log

Status: **library only** (issue #1882, part of the AI court, see ai-court.md). Two functions write to the log: the verdict gate, `proof.admit_verdict` (court-proof.md), and `grades.set_grade` (court-hypotheses.md). Each writes its record in the transaction of what it records, and no court run calls them yet. This page describes `core/court/prooflog.py` and the table `court_log`. It is plain code: no network, no files and no model. `append`, `read`, `verify`, `log_gate_result` and `report` return a dictionary with `ok` and never raise. One known limit: a payload nested thousands of levels deep, which `append` cannot write but someone writing to the table directly could, may still make `read` and `report` raise on some Python versions. A refusal comes back as `{"ok": False, "error": code}`. `replay` returns a dictionary of counts and never raises. `canonical` and `record_digest` return text; `canonical` raises `ValueError` or `TypeError` for a value that JSON cannot hold.

## What it is for

When a case is finished, people ask for proof: what was claimed, what was checked and by which checker, what was refused, who voted how, and what was still missing. The log is the record of that, written as the case runs. Each record holds the SHA-256 of the record before it, so a record that is changed, removed from the middle or moved breaks the chain and `verify` says where.

## What the chain shows and what it does not

It shows that the records were not changed after they were written, unless someone who controls the database recomputes every digest after the change. The last records can only be shown to be missing against a head digest and a length that were written down somewhere else (in the report, in an export): pass them to `verify`. The log does not show that a record is true. It is a record of how the case was handled.

## The table

The table `court_log` has the columns `id`, `case_id`, `seq`, `prev_digest`, `digest`, `kind`, `agent`, `payload`, `tokens`, `created_at` and `tenant_id`. `seq` counts from 1 and is unique in a case. `payload` is the exact text that was hashed. The table follows the tenant rules of the other court tables (one policy line set, export and erase through the foreign key). Needs a schema block on production: the block starts with `-- AI court, stage C1b` in `db/schema.sql`.

## The record

A record has a kind: `case`, `evidence`, `message`, `check`, `refusal`, `budget`, `spawn`, `vote`, `verdict`, `human` or `note`. It also has an agent name (at most 100 characters), a token count, a payload, and the time. The payload is a small JSON object with ids, hashes and short results, never secrets or whole documents: at most 20000 characters and at most 8 levels deep. Floats that are not finite are refused.

Payload conventions that `replay` and `report` read: a `check` has `checker`, `subject` and `ok`; a `refusal` has `gate`, `subject` and `codes`; a `vote` has `judge`, `verdict` and `reason`; a `verdict` has `verdict` and `basis`; any record may have `missing`, a list of what is still needed. A matrix of competing hypotheses is a `note` with `hypotheses` (the word `matrix`), `v`, `list`, `evidence` and `marks` (court-hypotheses.md); only `report` reads it, and `replay` counts it as a note. The record of a grade is a `human` record with `event` (the word `grade`), `evidence`, `source`, `information`, `by_kind` and `by`.

## Functions

## canonical

`canonical(value)` is the one way a value is written before it is hashed: sorted keys, no spaces, non-ASCII characters as escapes, no NaN.

## record_digest

`record_digest(prev, case, seq, kind, agent, payload_text, tokens, at)` is the SHA-256 of the previous digest and every field of the record, including the exact payload text and the time (in UTC).

## append

`append(case_id, kind, agent="", payload=None, tokens=0, cur=None)` adds one record. The case is locked while the record is written, so two writers get numbers without gaps. A decided or closed case still takes records, so later sign-offs can be added. The record of an admitted verdict is written by the gate while it decides the case: a caller must not append a second `verdict` record afterwards.

Without `cur`, the record is written and committed in a transaction of its own. With `cur`, the open cursor of a transaction of the caller, it is written on that cursor: `append` opens no connection and does not commit, so the record is saved or lost with the rest of that transaction. The checks and the answers are the same. After an answer that is not ok, the owner of the transaction must roll back; after a database error PostgreSQL takes no more statements in it.

## read

`read(case_id, after=0, limit=200)` returns the records in order, from the one after `after`, at most 1000 at a time.

## verify

`verify(case_id, expected_head=None, expected_length=None)` recomputes the whole chain. It returns the length and the head digest, or `chain_broken` with the record number and the problem: `gap` (a record is missing or out of place), `prev` (it does not point to the one before) or `digest` (its content was changed). With `expected_head` and `expected_length` a removed last record or a rewritten chain is found too. The report uses the same check on the records it read.

## log_gate_result

`log_gate_result(case_id, agent, subject, result)` writes down what `proof.admit_claim` or `proof.admit_verdict` answered: one `check` record for each check that ran, or one `refusal` record with the violation codes. The records of one result are written together or not at all. Every record is checked before anything is written, and all of them are written in one transaction, so a payload that is refused or a database failure halfway leaves the log as it was. A result whose `checks` or `violations` is not a list is refused with `bad_result`. Entries in the list that are not objects are skipped.

## replay

`replay(records)` is plain code over a list from `read`: counts by kind, tokens, agents, checks, refusals, votes, the verdict and what is missing. A kind that is not text is counted as `unknown`. Refusal codes come back as a list of text (one text becomes a list of one, anything else no codes), and a verdict basis that is not a list comes back empty.

## report

`report(case_id)` is a plain-language report for a person: the question, the evidence (with its fingerprint, not its text), the claims, the grades, the matrix of competing hypotheses, what was checked and by which checker, what was refused, votes and dissent, the result, what is missing, the tokens used and the state of the log. A broken chain is said at the top. The result is one of the four results, worded about the evidence.

The log is read once, and the length and the head in the report are those of the records it shows. The result and the votes are taken from the log. The result is the last `verdict` record when it holds one of the four results, and each `vote` record is listed, marked when it differs from that result. Evidence, claims, the summary and the votes in the case file are table data: the chain does not cover them, and the report says so. If the case file's result differs from the log's, the report says so in capitals and shows the log's. A result that is only in the case file is shown with a note that the chain does not cover it. A verdict record whose word is not one of the four results is never shown as the result. If the last verdict record is like that, the report says that no usable verdict record is in the log and shows the case file's result, if there is one; it does not go back to an earlier verdict record.

A verdict admitted by `proof.admit_verdict` has its record written by the gate, so the source of its result is `log`. `ledger.record_verdict` called directly writes no log record; unless someone adds one, the result of such a case comes from the case file (`case_file`).

When the chain is broken, `chain_ok` is `False` and `length` and `head` are `None`. The report then does not say that the chain covers the result or the votes, and a difference between the case file and the log is reported without saying which one is right. `result` still holds the word that was found, but it must not be relied on.

"Consistent with itself" means that no record in the middle was changed, removed or moved. It does not mean that the last records are all there or that the chain was not rewritten as a whole. For that, compare the head and the length with a copy kept outside the database.

GRADES. The section has a line for each evidence item of the case file: its two grades (`B2`), the name they were given under and the number of the log record, or `--  not graded`. Then it has a line for each claim: its weakest source grade and, apart from it, its weakest information grade, each with the items that hold it. A claim that cites an ungraded item has no grade. The grades come from the grades table, which the chain does not cover, and they are the grades of the moment the report is read. When the grades could not be read, the section is one line that says so, the report still answers and `grades_read` is `False`. A row whose values are not on the two scales is shown as `--  the grade in the table cannot be read`.

With an unbroken chain, each item is compared with the grade records of the log. Only a record of exactly the form that `grades.set_grade` writes counts as a grade.

- The line ends with "matches its log record" when the record that the grade names is the last grade record of the item, and it holds the same item with the same two values and the same giver.
- It ends with `DOES NOT MATCH LOG RECORD` and the number when the record that the grade names is not a record of that grade.
- It ends with `LOG RECORD n HOLDS A LATER GRADE` when the log holds a later grade of the item than the table.
- `not graded in the table, BUT LOG RECORD n HOLDS A GRADE` is an item that has a grade in the log and none in the table.
- `WITHOUT A USABLE LOG RECORD NUMBER` is a grade whose row names no log record.

The last grade can be missing from the table for two reasons: the table was changed, or the grade was given between the two reads, because the grades are read before the log. The report cannot tell which, so it states only the difference: run the report again, and a grade that was given between the two reads then matches. With a broken chain no grade is compared with its log record, and the section says so.

One more line comes after the items when the log holds grades of items the case file does not hold; it names the last grade record of each. The item was deleted from the case, or it was added between the reads, because the case file is read before the log: run the report again, and an item that was added between the reads is then in the report.

Limits of the grades and of this comparison:

- The claim lines and the matrix use the grades of the table, also when the log holds a later grade, and the section says so when an item is marked.
- The fingerprint in a grade record is not compared with the fingerprint of the item.
- Anyone who can add a log record can add a record of the form of a grade, and the report cannot tell it from one that `grades.set_grade` wrote.
- The note about grades given after the matrix names only grades of the table that match their log record, so a later grade that is only in the log is not named there.

COMPETING HYPOTHESES. The matrix is taken from the log. The section shows the last matrix record: who the marks were given under, each hypothesis, every mark, the grade of each item, `*` on a diagnostic item and the count of contradictions of each hypothesis. It names no hypothesis as the answer, and it changes neither the result nor the votes. When the last matrix record cannot be read, the section names it with the problem and shows no matrix; it does not go back to an earlier matrix record. With a broken chain the matrix is still shown, and its header says that the log does not vouch for the record. Notes come before the matrix when they apply:

- The log holds several matrix records: how many and which (the last 50 numbers), and that the last one is shown or cannot be read.
- An item was graded or regraded after the matrix was recorded: the marks were made before that grade. A grade that does not match its log record is not named in this note.
- Items of the case file are not in the matrix, because they were added later or left out.
- Items of the matrix are NOT IN THE CASE FILE. Their marks still count.
- The matrix was recorded after the verdict record, so the verdict did not rest on it. Only a verdict record that holds one of the four results gets this note. On a closed case, or a decided case with no verdict record in the log, the log cannot tell whether the matrix came before or after.
- The grades could not be read, or one of the grade rows cannot be, so the matrix is shown without grades and `--` does not mean not graded.

A note or a claim line names at most 50 items and then gives the total. With a broken chain the two notes about what came after what say "by the record numbers, which the log does not vouch for", and draw no conclusion. An item that is not in the case file has no grade in the matrix.

The report is as of the moment it was read; the case file and then the grades are read just before the log, so run it again if the case was being written at that moment. It returns `text`, `length`, `head` (both `None` for a broken chain), `chain_ok` (`True` or `False`), `result`, `result_source` (`log`, `case_file` or `None`), `mismatch`, `withheld` (the number of texts withheld, see below), `matrix_seq` (the number of the matrix record shown, else `None`), `matrix_records` (how many the log holds) and `grades_read` (`True` or `False`).

Wording. A stored text that contains the word "guilty" or another form of "guilt" is not printed; the report shows `[withheld: this text uses wording the report does not print]` in its place, and the LOG part of the report says how many texts were withheld. Capitals, full-width letters, accents, and invisible format characters or combining marks inside the word do not hide it. Look-alike letters from other alphabets are not caught, and neither are special Latin letters (such as a dotless i), spaces or blank letters inside the word. The case title and the question are exempt: they ask, they do not state, so they are printed even with the word. A hypothesis text is not exempt: it goes through the wording check, and the rest of the matrix is still shown. This is a keyword check for one English word family. It does not know who is named, and other words and other languages pass. In the GRADES and COMPETING HYPOTHESES sections a text of which nothing can be seen is shown as `(no visible character)`. It does not make a report fit to publish: the wording rules and the human sign-off are #1841. Control characters (such as terminal escapes) and some format characters (right-to-left marks, overrides and isolates, zero-width spaces, the byte order mark, soft hyphens) are removed from every stored text the report prints, also from the title and the question. The zero-width joiner and non-joiner are kept, because emoji and some scripts need them.

## Error codes

`bad_id`, `bad_kind`, `bad_agent`, `bad_tokens`, `bad_payload`, `payload_too_big`, `not_found`, `bad_range`, `bad_head`, `bad_length`, `chain_broken`, `length_mismatch`, `head_mismatch`, `bad_result` and `database`.

## Limits

At most 20000 characters in a payload, 8 levels of nesting, 100 characters in an agent name, 10000000 tokens in one record and 1000 records in one read.
