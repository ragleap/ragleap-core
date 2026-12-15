# AI court: the proof log

Status: **library only, nothing calls it yet** (issue #1882, part of the AI court, see ai-court.md). This page describes `core/court/prooflog.py` and the table `court_log`. It is plain code: no network, no files and no model. `append`, `read`, `verify`, `log_gate_result` and `report` return a dictionary with `ok` and never raise. One known limit: a payload nested thousands of levels deep, which `append` cannot write but someone writing to the table directly could, may still make `read` and `report` raise on some Python versions. A refusal comes back as `{"ok": False, "error": code}`. `replay` returns a dictionary of counts and never raises. `canonical` and `record_digest` return text; `canonical` raises `ValueError` or `TypeError` for a value that JSON cannot hold.

## What it is for

When a case is finished, people ask for proof: what was claimed, what was checked and by which checker, what was refused, who voted how, and what was still missing. The log is the record of that, written as the case runs. Each record holds the SHA-256 of the record before it, so a record that is changed, removed from the middle or moved breaks the chain and `verify` says where.

## What the chain shows and what it does not

It shows that the records were not changed after they were written, unless someone who controls the database recomputes every digest after the change. The last records can only be shown to be missing against a head digest and a length that were written down somewhere else (in the report, in an export): pass them to `verify`. The log does not show that a record is true. It is a record of how the case was handled.

## The table

The table `court_log` has the columns `id`, `case_id`, `seq`, `prev_digest`, `digest`, `kind`, `agent`, `payload`, `tokens`, `created_at` and `tenant_id`. `seq` counts from 1 and is unique in a case. `payload` is the exact text that was hashed. The table follows the tenant rules of the other court tables (one policy line set, export and erase through the foreign key). Needs a schema block on production: the block starts with `-- AI court, stage C1b` in `db/schema.sql`.

## The record

A record has a kind: `case`, `evidence`, `message`, `check`, `refusal`, `budget`, `spawn`, `vote`, `verdict`, `human` or `note`. It also has an agent name (at most 100 characters), a token count, a payload, and the time. The payload is a small JSON object with ids, hashes and short results, never secrets or whole documents: at most 20000 characters and at most 8 levels deep. Floats that are not finite are refused.

Payload conventions that `replay` and `report` read: a `check` has `checker`, `subject` and `ok`; a `refusal` has `gate`, `subject` and `codes`; a `vote` has `judge`, `verdict` and `reason`; a `verdict` has `verdict` and `basis`; any record may have `missing`, a list of what is still needed.

## Functions

## canonical

`canonical(value)` is the one way a value is written before it is hashed: sorted keys, no spaces, non-ASCII characters as escapes, no NaN.

## record_digest

`record_digest(prev, case, seq, kind, agent, payload_text, tokens, at)` is the SHA-256 of the previous digest and every field of the record, including the exact payload text and the time (in UTC).

## append

`append(case_id, kind, agent="", payload=None, tokens=0)` adds one record. The case is locked while the record is written, so two writers get numbers without gaps. A decided or closed case still takes records: the verdict and later sign-offs belong in the log.

## read

`read(case_id, after=0, limit=200)` returns the records in order, from the one after `after`, at most 1000 at a time.

## verify

`verify(case_id, expected_head=None, expected_length=None)` recomputes the whole chain. It returns the length and the head digest, or `chain_broken` with the record number and the problem: `gap` (a record is missing or out of place), `prev` (it does not point to the one before) or `digest` (its content was changed). With `expected_head` and `expected_length` a removed last record or a rewritten chain is found too.

## log_gate_result

`log_gate_result(case_id, agent, subject, result)` writes down what `proof.admit_claim` or `proof.admit_verdict` answered: one `check` record for each check that ran, or one `refusal` record with the violation codes. The records of one result are written together or not at all. Every record is checked before anything is written, and all of them are written in one transaction, so a payload that is refused or a database failure halfway leaves the log as it was. A result whose `checks` or `violations` is not a list is refused with `bad_result`. Entries in the list that are not objects are skipped.

## replay

`replay(records)` is plain code over a list from `read`: counts by kind, tokens, agents, checks, refusals, votes, the verdict and what is missing. A kind that is not text is counted as `unknown`. Refusal codes come back as a list of text (one text becomes a list of one, anything else no codes), and a verdict basis that is not a list comes back empty.

## report

`report(case_id)` is a plain-language report for a person: the question, the evidence (with its fingerprint, not its text), the claims, what was checked and by which checker, what was refused, votes and dissent, the result, what is missing, the tokens used and the state of the log. A broken chain is said at the top. The result is worded about the evidence and never says that a named person is guilty.

## Error codes

`bad_id`, `bad_kind`, `bad_agent`, `bad_tokens`, `bad_payload`, `payload_too_big`, `not_found`, `bad_range`, `bad_head`, `bad_length`, `chain_broken`, `length_mismatch`, `head_mismatch`, `bad_result` and `database`.

## Limits

At most 20000 characters in a payload, 8 levels of nesting, 100 characters in an agent name, 10000000 tokens in one record and 1000 records in one read.
