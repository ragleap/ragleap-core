# AI court: closure criteria

Status: **library only, nothing calls it yet** (issue #2058, part of the AI court, see ai-court.md). This page describes `core/court/closure.py`. It is plain code: no network, no database, no files, no model and no clock. Its one function returns a dictionary with `ok` and never raises.

## What it is for

A work package is a small part of a case with its own list of claims. `evaluate` says for each package whether it is `closed` or `open`, and lists every reason why it is open. A package is closed only when five conditions hold for every claim in it. A condition holds only when a record shows it: a record that is missing, malformed or of another form never counts in favour.

The ledger stores optional locator bounds with evidence and checked typed locators per claim. A package is still open with `citation_without_locator` when no accepted quote, typed locator, or citation answer records a position for that claim.

Closed does not mean true. Coverage counts say what was checked and cited. They are not accuracy. Accuracy is measured only on known-answer cases.

## Who reads the database

The caller reads the database; nothing here does. Read these for one case, and pass each result on as it is:

| Argument | Where it comes from |
|---|---|
| `file` | `ledger.case_file(case_id)` |
| `records` | `prooflog.read(case_id, after=...)`, the `records` of every page from `after=0`, joined into one list |
| `chain` | `prooflog.verify(case_id)`, better with a head and a length that were kept somewhere else |
| `integrity` | `ledger.verify_integrity(case_id)` |
| `packages` | the trusted controller |
| `replication` | `replication.agreement(first, second)`, or `None` |

`prooflog.read` returns 200 records when no limit is given and at most 1000, so a longer log needs several calls. The reads are not one snapshot. If a record was added between them, the answer is `log_not_whole`: read again.

The chain of the log is computed again here before anything is read out of it. A changed, removed, moved or foreign record refuses the whole call.

## evaluate

`evaluate(file, records, chain, integrity, packages, replication=None)`

`packages` is a list of dictionaries with exactly these keys: `{"id": "documents-01", "claims": ["C1", "C4"], "replication": None}`.

- `id`: 1 to 64 letters, digits, `.`, `_`, `:` or `-`, starting with a letter or a digit (the ids of the control rods).
- `claims`: refs of the ledger. A claim can be listed once, in one package.
- `replication`: `None` when the case does not require one for this package, or the id of a case in the agreement report. The key must be there; nothing defaults to "not required".

The list of claims of a package comes from the caller. Nothing in the ledger or the log ties a claim to a package.

## The five conditions

### `figures`

What shows it: a `check` record for each claim in the form that `prooflog.log_gate_result` writes for the `numbers` check of `proof.admit_claim`, with as many figures as the text of the claim has now. A claim without a figure needs the record too, with the count 0. One `numbers` record that matches is enough, also when others do not match, unless another check of the claim did not pass.

What it does not show: that the check really ran. A record of the right form counts. Anyone who can add a log record can add one. The function does not compute a check again. The subject of a check record is the word of whoever wrote it. The limit of the gate stays: a figure passes when it is anywhere in a cited item (see court-proof.md).

### `citations`

What shows it: each claim cites at least one item, each cited item is in the case file and unchanged, and each has a recorded position for this claim. Three records can give a position: a `quote` check of the gate, a typed locator check from the gate that exactly matches the per-claim locator in the case file, or a citation answer that the cross-examination accepted on a question about this claim, with the hash that the item has in the case file.

What it does not show: that the place supports the claim. A citation shows that the place exists, not that it supports the claim. A quote position is a character range, not a typed locator. Typed locators are stored per claim and checked against admitted evidence bounds; neither establishes that the evidence supports the claim.

### `questions`

What shows it: `crossexam.state` lists no open question about a claim of the package. A question about a claim of another package changes nothing here.

What it does not show: that anybody asked. A case with no cross-examination has no open question. The count `questions` is then 0.

### `claims`

What shows it: the package has claims, each is in the ledger with the status `supported`, and the cross-examination neither downgraded it nor found that evidence is missing. A package has no conclusion of its own in the ledger or the log, so this is how the rule "the conclusion follows from claims that passed the gates" is read. That the gate checked the claim is shown under `figures`.

What it does not show: that the conclusion follows. No verdict is read. The verdict gate does not read these results. A claim of an open package can still support a verdict. A not-in-file admission keeps a package open for good; no record resolves it yet.

### `replication`

What shows it: when the package requires one, the named case of the agreement report was scored in both runs, with the same verdict and the same cited evidence. When it requires none, the condition is `None`.

What it does not show: that the two runs were independent. The replication report is the caller's word and is not tied to the case. What the report says about known answers is not read.

## The result

```json
{"ok": true, "head": "<64 hex characters>", "length": 9,
 "packages": {"documents-01": {
   "closed": false, "state": "open",
   "conditions": {"figures": true, "citations": false, "questions": true, "claims": true, "replication": null},
   "reasons": [{"code": "citation_without_locator", "claim": "C4", "evidence": ["E2"]}],
   "coverage": {"claims": 2, "claims_checked": 2}}},
 "coverage": {"claims": 2, "crossexam_skipped": 0, "crossexam_ignored": 0}}
```

(The example shows only some of the counts.)

- `head` and `length` name the log that was read. The result is true for the head and length it names, and for nothing later. A new question can open a closed package again.
- `packages` has one entry for each package: `closed`, `state` (`closed` or `open`), `conditions`, `reasons` and `coverage`. There is no `closed` for the whole call.
- `conditions` has one value for each condition. `figures` and `citations` are also `false` when the package has no claims or the row of a claim is missing or malformed, because nothing was read that shows them.
- `reasons` lists every reason, not only the first. Reasons about a claim come first, in the order of the claims; reasons about the package come after them. For one claim they follow the order of the list below. When there are more than are listed, `reasons_total` has the true number.
- A reason has a `code`, the `claim` it is about, and where it helps the refs under `evidence` or the ids of the questions under `questions`. No stored text is returned.

The counts in `coverage` of a package:

- `claims`, and `claims_checked`: those with no reason under `figures`. A claim whose row is missing or malformed is left out of `claims_checked` too.
- `figures`: the figures written in the claims, checked or not.
- `citations`: the items cited, counted for each claim. `citations_located`: those with a position. `located_by_quote`, `located_by_answer` and `located_by_gate` say how; an item can be in more than one category.
- `questions`, `questions_open`, `questions_answered`, `questions_admitted` and `questions_unanswered`: the questions about the claims.

A claim whose row is missing or malformed adds nothing to the figures and the citations. The `coverage` of the whole call holds the sums of the counts of the packages, and two more. `crossexam_skipped` and `crossexam_ignored` are the records of the cross-examination that did not count (see court-crossexam.md).

A package that cannot close within its budget stops, and that is a decision of the controller: nothing here says `stopped`. Its `reasons` are the exact list of what is missing. No record of a stop is written here. "Never split a package of one checker call or one citation" is not enforced by any code.

## Reason codes

- `figures_not_checked`: no `numbers` record of the right form for this claim.
- `figures_count_differs`: the check counted another number of figures than the claim text has.
- `check_not_passed`: a check of this claim has an `ok` that is not `true`. A later check that passed does not lift it.
- `no_citation`: the claim cites nothing.
- `evidence_not_in_file`: a cited item is not in the case file.
- `citation_without_locator`: a cited item has no recorded position for this claim.
- `evidence_changed`: a cited item was changed after it was added.
- `question_open`: a question about this claim is open.
- `no_claims`: the package has no claims, so nothing was verified.
- `claim_not_in_ledger`: a listed claim is not in the case file.
- `claim_row_malformed`: the row of the claim has a value of the wrong type or over a limit.
- `claim_is_assumption`: the claim was stored as an assumption.
- `claim_is_unsupported`: the claim was stored without evidence.
- `claim_admitted_assumption`: the advocate admitted that the claim rests on an assumption.
- `claim_unanswered`: a question about the claim was still open when the cross-examination closed.
- `evidence_requested`: the advocate admitted that the answer is not in the file.
- `replication_not_supplied`: a replication is required and no report was passed.
- `replication_case_not_found`: the report does not have the named case.
- `replication_not_scored`: one of the two runs did not score the case.
- `replication_differs`: the runs gave another verdict or cited other evidence, or their evidence could not be compared.

## Refusal codes

A refusal is `{"ok": false, "closed": false, "error": code}` and says nothing about any package. Every refusal carries `"closed": False`.

- `bad_file`: not an `ok` answer of `ledger.case_file`, a repeated ref, or too many evidence items.
- `too_many_claims`: too many claims in the case file.
- `bad_records`: not a list.
- `too_many_records`: more records than can be evaluated.
- `bad_chain`: `chain` does not have the form that `prooflog.verify` returns.
- `chain_not_verified`: `prooflog.verify` did not say `ok`.
- `chain_broken`: `seq` is the place in the list, counted here, and `problem` is `record` (not the form of a record), `gap` (a number is missing or out of place), `prev` (it does not point to the one before) or `digest` (its content was changed, or it is of another case).
- `log_not_whole`: the records are not all the records that `prooflog.verify` saw.
- `bad_integrity`: not an `ok` answer of `ledger.verify_integrity`. An integrity answer about another number of items than the case file holds is `bad_integrity`: read both again.
- `bad_packages`: no packages, a package of another shape, a repeated id, a claim listed twice in one package, or too many claims in one.
- `too_many_packages`: more packages than can be evaluated.
- `claim_in_two_packages`: a claim can be in one package only.
- `bad_replication`: not an `ok` answer of `replication.agreement`, or a case that is in it twice.

## Limits

One call takes at most 10000 records, at most 20000 characters for each payload, at most 64 packages, at most 200 claims in one package, at most 5000 claims in the case file, at most 5000 evidence items in the case file, at most 200 evidence refs in one claim and at most 5000 characters in a claim text. The answer has at most 200 reasons listed for one package. A payload may be nested at most 8 levels deep, the payload itself included, as `prooflog.append` accepts it.

- A log with more than 10000 records cannot be evaluated.
- A log record written by hand in another JSON form is reported as a broken chain. A payload that was written with numbers as keys can be reported as a broken chain too, because its keys sort in another way when they are read back.
- The case file is table data that the chain does not cover. Somebody who can write to the tables can change a status or a citation.
- A citation answer counts as a position whatever its `tokens` value is, because the cross-examination does not compare it. A check record counts in favour only with 0 tokens.
- The time grows with the size of the input; an input near the limits can take tens of seconds.
- The answers of `prooflog.verify` and `ledger.verify_integrity` are the caller's word.

## The word "closed"

The word has other meanings in the court. Nothing here reads any of them.

| Where | What "closed" means there |
|---|---|
| `closure.evaluate` | the five conditions hold for the log as read |
| `resume.run_package` | every step of the package ran and was saved; it is announced as `package.closed` |
| `observe.py` and `reuse.measures` | the checkpoint event `package.closed`; `reuse.measures` counts it as a closed package |
| `orchestrator.next_step` | says `done`, not closed: a `check` or `message` record names each package |
| `crossexam.state` | the cross-examination ended |
| `ledger.close_case` | the case was closed without a verdict |
| `evidence_stop.py` | the search for missing evidence ended |

A package can be `package.closed` for `resume` and `reuse` and open here. So "tokens per closed package" in `reuse.measures` is not "tokens per verified package".
