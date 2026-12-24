# AI court: cross-examination

Status: **library only, nothing calls it yet** (issue #2058, part of the AI court, see ai-court.md). This page describes `core/court/crossexam.py`. It is plain code: no network, no database, no files and no model. Every function returns a dictionary with `ok` and never raises. A refusal comes back as `{"ok": False, "error": code}`.

## What it is for

A critic asks typed questions about a claim. An advocate must answer each one with exactly one of three things: a citation with a locator, a calculation that checks out, or an honest admission. The number of rounds is limited. When the cross-examination closes, the claim of every question that is still open counts as unsupported.

## Who writes the log

The caller writes the entries with `prooflog.append`; nothing here writes to the log. Every function that accepts something returns `entries`, a list of `{"kind", "agent", "payload", "tokens"}`. Write all of them, in order, before the next call. The log is the only memory: an entry that was not written did not happen.

The functions read the case so far from `records`, the list that `prooflog.read` returns. `prooflog.read` returns at most 1000 records at a time, so a longer log must be read in parts and joined. The functions take at most 10000 records.

The entries use the kinds `message` (questions, answers and admissions) and `note` (rounds and closing). Their payload has the key `crossexam` with the type of the record: `round`, `question`, `answer`, `admission`, `unanswered` or `closed`.

## What these records do not do

- The claim row in the ledger is never changed. A downgrade is a record in the log, and `state` reports it under `effects`.
- The verdict gate does not read these records yet. So a claim that was downgraded here can still support a `proven` or `likely` verdict.
- A role is a word supplied by the caller. The module stops a name that asked from answering, and a name that answered from asking. It cannot prove who an agent is.
- The calculation check is arithmetic only. It does not show that the numbers come from the evidence, or that the calculation answers the question. `4200 * 1` passes.
- A citation shows that the place exists in the item. It does not show that the place supports the claim.
- A `not_in_file` admission is a proposal and starts no search. A trusted controller decides what to do with it.
- The bounds come from the trusted caller, never from the answer. An item without bounds cannot be cited. There is no locator for plain text, so plain text cannot be cited in an answer yet.
- `state` checks the form of recorded answers again, not their content. It does not compute a recorded calculation again, and it does not check a recorded citation against the evidence. Those checks are made once, by `answer`, before the entry is written.
- `state` does not check that a recorded calculation is a calculation, or that the claim and the evidence item of a recorded question exist in the case.
- The case id of a question is not compared with the case of the log. Passing the records of the right case is up to the caller.

## Rounds

A case has at most 10 rounds. The first round record fixes the limit for the case, and it cannot be changed afterwards. A limit of 0 means no cross-examination can start. An open question carries over to the next round. A question asked in the last round has only the rest of that round.

## Questions

A question is a message of the kind `question` (see court-messages.md). It names one claim, at most one evidence item, and one of nine words: `why`, `where`, `what`, `when`, `who`, `how`, `how much`, `what if` or `what else`. Text is optional, at most 500 characters. The id of a question is the digest of its message.

A case has at most 200 questions. The same question is not accepted twice, whoever asks it and also after it was answered. Two questions are the same when the claim, the word, the evidence item and the text are the same; upper and lower case and white space in the text do not count.

A question is `open`, `answered`, `admitted` or `unanswered`.

## Functions

## round_limit

`round_limit(budget, round_tokens)` works out the number of rounds from a `tokens.Budget`: the smaller of the critics' cap and the advocates' cap, divided by `round_tokens` and rounded down, and never more than 10. `round_tokens` is what one round may cost each side. Only the caps are read: nothing is reserved, and tokens already used do not count.

## state

`state(records)` says what happened so far: `round`, `limit` (`None` before the first round), `closed`, `reason` (`None` while it is not closed), `questions` in the order asked, `open` (ids), `effects`, `missing`, `cited`, `skipped` and `ignored`.

- `effects` holds the claims that count for less now, for example `{"C3": {"status": "unsupported", "questions": [ids]}}`. The status is `assumption` or `unsupported`; `unsupported` wins when a claim has both. Nothing here makes a claim stronger.
- `missing` holds the texts of the `not_in_file` admissions.
- `cited` holds, for each question that was answered by a citation, the evidence item and its hash: `{question id: {"evidence": "E3", "sha256": "..."}}`. Only the first valid answer counts.
- `skipped` counts records that are malformed, or that claim to belong to a cross-examination and are not valid at their place in the log. They change nothing. Ordinary records of the log are passed over and not counted.
- `ignored` counts valid records that came too late to count: a second answer (the first one in the log counts), a repeated question, a question over the maximum, or an `unanswered` record for a question that was already settled.

A record must belong to the round that is running at its place in the log. If two writers work at the same time, an entry can end up in the wrong round and is then skipped. So let one caller write, one result at a time.

## missing_requests

`missing_requests(records)` replays the same records as `state` and returns
`{"ok": true, "requests": [...], "skipped": 0, "ignored": 0}`. The request
list contains the key, exact description and provider hint from every
accepted `not_in_file` admission, in admission order. Assumptions and
refused, malformed, repeated or late admissions add no request. This does
not change the `state` result. Read and verify the complete scoped log of
one case before using these historical proposals, and reconcile them
against subsequent evidence acquisitions. A provider hint is not permission
to search: see [court-evidence-stop.md](court-evidence-stop.md) for the
offline source-proposal rules and required approval gate.

## next_round

`next_round(records, limit)` starts the next round. Pass the same `limit` each time.

## ask

`ask(records, claims, evidence, *, case, seq, critic, role, to, claim, ask, text="", evidence_ref=None)` asks a question. `role` must be `critic`. `claims` is a list of dictionaries with a `ref`, as in `ledger.list_claims`, and `claim` must be one of them. `evidence` is a dictionary such as `{"E1": {"sha256": "...", "bounds": {...}}}`, where `bounds` may be `None`. Both hold at most 200 items. `seq` is a whole number from 1 to 2**53-1. The result has the id of the question under `question`.

## answer

`answer(records, evidence, *, question, agent, role, citation=None, calculation=None, admission=None, text="")` answers an open question. `role` must be `advocate`. Exactly one form is needed:

- `citation`: `{"evidence": "E3", "locator": {...}}`. The locator is checked by `locators.validate_locator` (see court-locators.md). The record keeps the hash of the item.
- `calculation`: `{"expression": "1200 * 3.5", "claimed": "4200"}`, both as text. It is computed exactly. It needs at least one operation, so a number alone is not a calculation.
- `admission`: one of two types, with a text of 1 to 500 printable characters.
  - `{"type": "assumption", "text": "..."}`: the claim rests on an assumption and counts as `assumption` from now on.
  - `{"type": "not_in_file", "text": "...", "provider": "..."}`: the file does not hold the answer. `provider` is optional and is `unknown` when left out. The claim is not downgraded. The result has a `request` with the values for an `evidence_stop.MissingEvidence`, and the text is listed as missing in the report of the proof log. The report of the proof log shows the first 300 characters of a missing text.

`text` is a note of at most 500 characters next to a citation or a calculation. Alone it is not an answer, and an admission takes none. For a citation or a calculation, `checks` holds what was checked, and `prooflog.log_gate_result` can write it to the log. For an admission `checks` is empty: nothing was checked, so there is no check to write. After a refusal the question is still open.

## expire

`expire(records, budget_spent=False)` closes the cross-examination. It returns one `unanswered` entry for each open question and then one `closed` entry. The reason is the first of these that fits:

1. `round_limit`: the last round is running.
2. `budget`: a question is open and `budget_spent` is `True`, or a question is already `unanswered` because an earlier closing was cut off.
3. `no_open_questions`: no question is open.

Otherwise it is refused with `rounds_left`. If writing was cut off, call `expire` again. It returns the entries that are still needed; the `closed` entry counts all unanswered questions. `budget_spent` is the caller's word. The module does not look at the budget, so the same records always give the same result.

Call it when the last round is over: nothing here watches the clock. After closing, no round, question or answer is accepted.

## Error codes

For the records and the limits: `bad_records`, `too_many_records`, `bad_budget`, `bad_round_tokens`, `bad_limit`, `limit_changed`, `round_limit`, `round_not_started`, `rounds_left`, `bad_budget_spent` and `closed`.

For `ask`: `bad_claims`, `bad_evidence`, `not_a_critic` (another role, or a name that has answered), `unknown_claim`, `bad_evidence_ref`, `unknown_evidence`, `bad_text`, `duplicate_question` (with the id of the first one under `question`) and `too_many_questions`. The codes of `messages` are passed on, for example `bad_case`, `bad_seq`, `bad_name` and `bad_ask`.

For `answer`: `unknown_question`, `late_answer` (the cross-examination is closed), `already_answered`, `answer_by_critic` (another role, a name that has asked, or a name that is not valid), `answer_needs_form` (no form, or a citation with other keys), `one_form_only`, `bad_evidence`, `bad_evidence_ref`, `unknown_evidence`, `bad_text`, `calculation_wrong` (with the right value under `computed`), `calculation_invalid` (with the cause under `detail`), `not_a_calculation` and `bad_admission`. The codes of `locators` are passed on: `bad_locator`, `locator_bounds_unavailable` and `locator_out_of_bounds`.
