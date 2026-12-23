# Critic question proposals (NTH #2289)

Status: **library only, no model or run loop wired**. This is an input boundary for
the criticise step of [the run-loop design](court-run.md), not an implementation of
self-directed reasoning or a change to the proof rules.

An authorised critic may propose its own questions based on the claims and
evidence it was given. The future controller chooses the critic and advocate,
admits the work under the control rods and budget, and supplies only authorised
claims and evidence. It calls its chosen role function (scripted in simulation,
a reviewed model integration later). The function's output is treated as
untrusted data. The controller should expect a JSON list of proposals; it must
bound the raw response before decoding.

Each proposal has exactly these required fields:

- `claim`: a claim reference in the supplied claims.
- `ask`: one of the typed question words in [cross-examination](court-crossexam.md).
- `text`: non-blank question text, at most 500 characters, describing the
  particular concern rather than just restating the question word.

An optional `evidence_ref` names one evidence item from the supplied evidence
map; leave it out to ask at claim level. No other fields are allowed. The model
cannot choose agent names, role, case, sequence, tools, permissions or limits.

`critic_proposals.accept_questions(records, claims, evidence, proposals, *, case,
seq, critic, role, to, limit)` accepts only a list of at most `limit` proposals
(the controller's remaining question allowance for that turn, bounded by 20).
It does not start or extend a round. Each candidate passes through the existing
`crossexam.ask` gate with the controller's trusted context, including pending
entries so duplicates in the same response are refused as well as previous
questions. Accepted sequence numbers are consecutive starting at `seq`.

The result on a well-formed batch has `ok: true`, `accepted` (candidate index
and question digest), `refused` (candidate index and refusal code), and
`entries` (accepted items to append). `ok: true` means the batch was processed;
individual proposals can fail. A malformed batch or unavailable round returns
`ok: false` with an error and no entries. The caller must append the accepted
entries in order against the same log, before calling the existing answer and
expiry functions. It must account for model tokens, record refusals/limits,
and verify the log before choosing subsequent work. This adapter reserves no
tokens, grants no permissions, and does not write or search anything.

Synthetic example: for a claim that a figure rose by 12%, the critic may propose
`{"claim":"C1","ask":"how","text":"How was the 12% increase calculated?"}`;
another may ask what happens if the denominator comes from another year. The
adapter does not invent these questions; it checks such proposals and produces
normal cross-examination records that the advocate must answer.

## Verification and limits

Run the offline tests:

```sh
python -m pytest -q tests/test_court_critic_proposals.py tests/test_court_crossexam.py
```

The tests use invented questions, demonstrate accepted/refused candidates and
replay, and verify that the existing arithmetic-answer and expiry gates still
apply. No real model has been measured. A structurally accepted question is
not evidence of a flaw, and an empty list cannot establish a sound conclusion.
A subsequent known-answer benchmark (#2292) must measure actual flaw detection
and misses (not count accepted questions as found flaws); it must publish the
failures as well. The controller and real model evaluation planned in #2277,
#2282 and #1839 remain necessary before claiming the capability in #2289.
