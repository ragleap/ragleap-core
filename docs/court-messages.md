# AI court: typed messages between agents

Status: **library only, nothing calls it yet** (issue #1880, part of the AI court, see ai-court.md). This page describes `core/court/messages.py`. It is plain code: no network, no database, no files and no model. Every function returns a dictionary with `ok` and never raises. A message that breaks a rule comes back as `{"ok": False, "error": code}`.

## Why not a hidden agent language

Separate hosted models exchange tokens, not internal states, so a hidden vector channel between them is not possible. Where it is possible (one model, the same weights), it hides the reasoning, and a court needs reasoning that a human can read when asked for proof. So the agents use small typed records instead. A message carries ids and hashes, never a whole document. That is the token saving, it can be checked by code, and the proof log (#1882) can chain it.

## The message

A message is a dictionary with these fields. `v`, `case`, `seq`, `from`, `to` and `kind` are required. The others depend on the kind.

| Field | Meaning |
|---|---|
| `v` | format version, always 1 |
| `case` | the case id, a lower-case UUID of 36 characters |
| `seq` | the number of the message in the case, a whole number from 1 |
| `from`, `to` | sender and receiver, ASCII letters, digits, `-`, `_` and `.`, at most 60 characters |
| `kind` | `claim`, `evidence_request`, `check_result`, `objection`, `vote` or `question` |
| `claim` | a claim id such as `C1` |
| `evidence` | a list of evidence ids such as `E1`, at most 50, no repeats |
| `evidence_hash` | 64 lower-case hex characters, from `evidence_hash` |
| `text` | at most 500 characters, no control characters except newline and tab |
| `tokens` | the token count, computed by the code from the message itself |
| `ask` | only in a `question`, and required there: one of the nine words below |
| `digest` | the SHA-256 of the canonical form of every other field |

Ids are checked with ASCII digits only, no leading zero. A key that is not in this list is refused with `unknown_field`, so a document cannot be smuggled through an extra field.

## Kinds

- `claim` needs a claim id.
- `evidence_request` needs text: it asks for more material and cites none.
- `check_result`, `objection` carry text and the ids they refer to.
- `vote` needs one of the four verdicts as its text: `proven`, `likely`, `not proven` or `cannot decide` (the same words as in ai-court.md).
- `question` needs a claim id and an `ask` word: `why`, `where`, `what`, `when`, `who`, `how`, `how much`, `what if` or `what else`, written exactly like that. Text and evidence ids are optional. Questions and their answers are described in court-crossexam.md.

## Functions

## make

`make(case, seq, sender, to, kind, claim=None, evidence=(), evidence_hash_value=None, text="", ask=None)` builds a valid message with its token count and digest, or returns the error.

## validate

`validate(message)` checks a message and returns `{"ok": True}` or an error code. The count in `tokens` must equal the code's own estimate (a quarter of the characters of the message, rounded up), so a sender cannot state a smaller count.

## canonical

`canonical(message)` is the one way a message is written down: sorted keys, no spaces, non-ASCII characters as escapes. It leaves out `digest`.

## digest

`digest(message)` is the SHA-256 of the canonical form.

## evidence_hash

`evidence_hash(hashes)` is one fingerprint for the evidence a message relies on: the SHA-256 of the item hashes from the ledger, one per line, in the order given.

## to_wire

`to_wire(message)` is the compact text that goes between agents and into the log. It is refused with `too_big` over 6000 characters.

## from_wire

`from_wire(text)` reads a message that arrived as text and accepts only a valid message with a count and a digest.

## Error codes

`not_a_message`, `unknown_field`, `missing_field`, `bad_version`, `bad_case`, `bad_seq`, `bad_name`, `bad_kind`, `bad_claim_ref`, `bad_evidence_refs`, `bad_evidence_hash`, `bad_text`, `bad_tokens`, `tokens_mismatch`, `tokens_missing`, `claim_needs_ref`, `vote_needs_verdict`, `request_needs_text`, `bad_ask`, `question_needs_claim`, `digest_mismatch`, `digest_missing`, `too_big` and `not_json`.

## Limits

At most 500 characters of text, 50 evidence ids, 60 characters in a name and 6000 characters on the wire. The digest proves that a message was not changed after it was made. It does not prove that the message is true: the proof gates (court-proof.md) decide what may be admitted.
