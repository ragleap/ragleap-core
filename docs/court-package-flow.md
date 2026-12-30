# AI court package flow: when a package may be split, when it must stop, when fusion may start

Status: **library only, nothing calls it yet** (issue #2058, part of the nth agentic system, issue #2079). This page describes `core/court/package_flow.py`. The criteria that make a package closed are also evaluated, from the case file and the whole proof log with its hash chain recomputed, by `core/court/closure.py` (court-closure.md); this module is the orchestration side and checks the log records a caller has already read. It is plain code: no model, no network, no database. The functions read what a caller has already read: the claims of the case as the ledger gives them (`ledger.list_claims`) and the records of the proof log (`prooflog.read`).

## What it is for

The method splits a question into many small work packages (fission) and joins the results again (fusion). Closure answers one question exactly: is this package finished, so it may be joined, and if not, what is missing? Closure is defined on **coverage and agreement**, never on an accuracy number: on a real case nobody knows the true answer, so the court cannot measure its accuracy there. Nothing here decides whether a claim is true.

## Log conventions

A record is a dictionary with `kind` and `payload`.

- `check` with `{"checker": "numbers", "subject": "C1", "ok": true, "detail": {"checked": 1}}` and no tokens, as `prooflog.log_gate_result` writes it for an answer of the proof gate. A quote check is `{"checker": "quote", "subject": "C1", "ok": true, "detail": {"ref": "E1", "start": 0, "end": 5}}`: it is the locator of that evidence item. Any check of a claim whose `ok` is not exactly `true` keeps the claim open. The count of figures is not compared with the claim text here; `closure.py` does that.
- The cross-examination records of court-crossexam.md: questions, answers, admissions and `unanswered` notes. A question is known by its id and its claim together. The id is the `digest` of the question's message, as `crossexam.py` writes it. The digest is not computed again here: a question on a claim of the package whose digest is text counts, even when `crossexam.state` skips or ignores its record. An answer, an admission or an `unanswered` note counts only when its claim is a claim of the package, and it settles only the question with the same id and the same claim that comes before it in the log. A record that settles no question still gives its reason or its assumption.
- `note` with `{"package": id, "conclusion": text, "basis": [claim refs]}`: the conclusion of a package (the latest of that package counts).
- `note` with `{"package": id, "replication": "agree" or "disagree"}`: the result of an independent replication (the latest of that package counts).
- `note` with `{"package": id, "closure": "closed" or "stopped", "missing": [...]}`: written by the orchestrator from `decide`.

A package is `{"id", "claims": [refs], "unit", "replication"}`. `unit` is `work` (default), `checker_call` or `citation`. `replication` is `none` (default) or `required`. The ids are 1 to 64 letters, digits, dots, colons, hyphens or underscores, there are at most 200 claims in a package and at most 10000 records. Claims are the ledger's: `{"ref": "C1", "status": "supported" or "unsupported" or "assumption", "evidence": ["E1"]}`.

## package_closure

`package_closure(package, claims, records)` answers `closed: true` only when **all** of these hold:

1. Every supported claim has its figures checked (`figures_not_checked`) and no check that did not pass (`check_not_passed`).
2. Every supported claim cites evidence (`no_evidence`) with a checked locator for each item (`no_locator`).
3. No critic question on its claims is open (`question_open`), left unanswered at the round limit (`unsupported_after_round_limit`), or admitted as not in the file (`missing_evidence`, with the missing text).
4. Its conclusion exists (`no_conclusion`), rests only on its own claims (`conclusion_outside_package`) and not on an assumption (`conclusion_rests_on_assumption`).
5. If the package requires it, an independent replication agrees (`replication_missing`, `replication_disagrees`).

Other reasons are `no_claims`, `unknown_claim` (a claim that is not in the ledger snapshot) and `claim_unsupported`. An assumption is not hidden: it is listed in `assumptions` and does not count toward criteria 1 and 2, but it can never be the basis of a conclusion. Every reason names its `claim`, and where relevant the `ref` or `detail`. The answer also lists the `supported` claims.

## may_split

`may_split(package, claims, records)` says whether a package may be split further: never when it is one checker call or one citation (`atomic_unit`), or when it is already closed (`already_closed`); otherwise `open`.

## decide

`decide(package, claims, records, budget_left)` answers with a `state`. `closed`, or `open` while tokens are left (`budget_left` is a whole number of tokens, 0 or more). A package that is not closed and has no budget left **stops**: the report says `cannot decide` and lists exactly what is missing (at most 50 lines, such as "C1: no locator E2"). The answer carries the `payload` of the note to write, so a stop is a record and never silent. It never says guilty or proven.

## decide_from

`decide_from(evaluation, package_id, budget_left)` gives the same states from the answer of `evaluate` in [court-closure](court-closure.md), which reads the case file and the whole proof log and recomputes the hash chain. A package is closed only when that answer says so and lists no reason. An answer that cannot be used gives `bad_evaluation`. The run loop uses it as a second check before it closes, when `engine_check=True`.

## fusion_status

`fusion_status(sides, records)` says where fusion may start. `sides` has exactly the three sides `advocates`, `critics` and `bench`, each with its package ids (1 to 200 per side, no id in two sides). A package is done when its latest `closure` note says closed or stopped. A side is ready when all its packages are done, and the court is ready when all three sides are. The answer lists, per side, the closed, the stopped and the waiting packages. Fusion itself (no averaging, the bench votes, dissent kept) is described in ai-court.md and is not done here.

## Errors

`bad_package`, `bad_claims`, `bad_records`, `too_many_records`, `bad_budget`, `bad_evaluation` and `bad_sides` (with the side where it applies).

## What it does not do

It does not run agents, check evidence or write to the log: the proof gates, the cross-examination and the orchestrator do that and report in the records above. It cannot tell whether a check was done well, only that the log says it passed. A replication agreeing means two independent runs agree, not that they are right. Nothing here claims that a closed package is correct.
