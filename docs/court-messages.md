# Court messages

The compact typed message format between court agents (#1880), in `core/court/messages.py`. Part of the AI court (see ai-court.md).

Agents pass **ids and hashes, not documents**. The evidence text never travels between agents; what travels is which evidence item a claim relies on and the fingerprint it had when it was read. That is where the token saving comes from (stage C3, court-tokens.md) and it is what makes a message cheap to check and possible to log.

A hidden channel between agents is not a design goal. Two separate hosted models exchange tokens, not internal states, so a "neuralese" channel is not available to them; and where it would be (one model, same weights) it hides the reasoning, which is the opposite of what a court needs. A person who asks "why" has to be able to read the answer, so every message has a readable form.

Nothing calls these functions yet: the court controller that will (stage C4, #1836) is not built. They are plain code with no network, no database and no model of their own.

## The format

| Field | Meaning |
|---|---|
| `sender`, `receiver` | agent names, up to 40 characters of letters, digits, `-`, `_` and `.`; a message to yourself is refused |
| `kind` | `claim`, `evidence_request`, `check_result`, `objection` or `vote` |
| `claim` | the claim id the message is about, as the ledger writes it (`C1`, `C2` ...) |
| `evidence` | the evidence ids it relies on (`E1`, `E2` ...), at most 20, no repeats |
| `hashes` | the SHA-256 of each evidence item, 64 hex characters, **one per evidence id, in the same order** |
| `text` | the short text: at most 400 characters |
| `checker`, `result` | for a `check_result`: which checker ran and what it said (`pass`, `fail`, `inconclusive`) |
| `verdict` | for a `vote`: one of `proven`, `likely`, `not proven`, `cannot decide` |
| `tokens` | what the message costs, computed by this module, never taken from the sender |

A key that is not in the format is refused (`unknown_field`), so a document cannot ride along in an extra field. The message is stored normalised: empty fields are dropped and the keys are in one order, so the same message always produces the same bytes and the same hash.

## What each kind must carry

- **`claim`**: a claim id, at least one evidence id with its hash, and text (`missing_claim`, `missing_evidence`, `missing_text`).
- **`objection`**: the claim it objects to, and text (`missing_claim`, `missing_text`). Evidence is optional; when it is given, every id needs its hash.
- **`evidence_request`**: text, and optionally the claim it is about. It carries no evidence ids and no hashes (`refs_not_allowed`): there is nothing to cite yet, which is the point of the message.
- **`check_result`**: the claim or the evidence it is about (`missing_ref`), the checker (`missing_checker`) and the result (`missing_result`).
- **`vote`**: one of the four verdicts (`missing_verdict`), and optionally the claim.

## The token count is not the sender's to claim

`count(message)` is the token estimate of the message's compact JSON without the count itself. A message that arrives with a `tokens` value of its own is checked against that number (`tokens_mismatch`, with the computed value), so a sender cannot understate what it costs. A message over 400 tokens is refused (`message_too_long`): that cap is what stops a long document from being pasted into a `text` field.

## The functions

- `make(sender, receiver, kind, text="", claim="", evidence=(), hashes=(), checker="", result="", verdict="")` builds a message and checks it. Returns `{"ok": True, "message": {...}}` with the token count filled in, or `{"ok": False, "error": code}`.
- `check(message)` validates a message that was built or received and returns it normalised. A message without a token count gets one.
- `count(message)` is the token cost of one message (0 when the value is not a dict).
- `digest(message)` is the SHA-256 of a valid message, for the chain in the proof log (#1882). Empty when the message does not pass `check()`.
- `to_record(message)` is one row for the proof log: `{"kind": "message", "hash": ..., "message": {...}}`, with the message stored normalised so the hash is the hash of exactly what is stored.
- `render(message)` is one readable line: who sent what to whom, the claim and evidence ids it relies on, the checker's result or the judge's vote, then the text.

Every function returns a dict and never raises; a malformed message comes back as `{"ok": False, "error": code}`. The other codes are `bad_message` (not a dict at all), `bad_sender`, `bad_receiver`, `self_message`, `unknown_kind`, `bad_text`, `text_too_long` (with the limit and the length), `bad_claim`, `bad_evidence`, `too_many_evidence`, `duplicate_evidence`, `bad_hash` (with the number of characters expected), `hash_count` (with how many ids and how many hashes arrived), `bad_checker`, `bad_result` and `bad_verdict` (a vote for something that is not one of the four).

## What this does not do

It does not decide whether a claim is true, and it does not check that a hash really is the hash of the evidence item: that is the ledger's `verify_integrity()` (court-ledger.md). It does not write to the proof log; it produces the row the log will chain. And a valid message proves only that the message is well formed, not that the agent that sent it was honest.
