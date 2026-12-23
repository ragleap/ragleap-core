# AI court verified lessons: a local store with an adoption gate (stage 0)

Status: **library only, nothing calls it yet** (issue #2197, stage 0, part of the nth agentic system, issue #2079). This page describes `core/court/lessons.py`. It is plain code: no network, no files, no model, no database, no clock and no randomness. It keeps lessons on one instance and decides nothing by itself: a person approves every adoption and every rollback. Nothing here shares a lesson with another instance.

## What it is for

One instance should not have to rediscover what another has already shown. Before any lesson can travel, each instance needs a place to keep lessons, a gate that a lesson must pass before it changes anything, and a way back. Stage 0 builds only that local part: the lesson record, its private screen, the adoption gate, quarantine, rollback and a hash chain that keeps the trace.

## Antony's principles

The issue lists seven mandatory principles. This is what stage 0 does for each:

1. **No raw-data sharing.** Nothing is shared. A lesson that looks private is refused (`private_<kind>`), and a quarantine record keeps no lesson content.
2. **Opt-in participation.** There is nothing to opt into yet: no import, no export and no network.
3. **Independent verification.** The origin of a lesson is kept but never read for a decision. Adoption needs a validation record from this instance; a validation from the lesson's own origin is refused (`not_local`).
4. **Poisoning protection.** A lesson that fails any check is quarantined with the reason. A protected target is refused whatever else the lesson carries.
5. **Human approval.** Every adoption and every rollback needs the approval of a named person (`person:` id) for that lesson and that hash.
6. **Rollback.** Every adoption is versioned, recorded in the hash chain and reversible.
7. **Local validation.** Adoption needs a local validation record with no failed case and a measured result that went up.

## A lesson is data, never code or authority

A lesson can improve things that are already approved kinds of data. It can never change a rule, a permission or a ceiling. Those stay deterministic and change only through reviewed code.

What a lesson may touch:

| Kind | Target | What it may change |
|---|---|---|
| `strategy_entry` | `strategies` | one strategy record of the strategy ladder (`core/court/strategies.py`, issue #2157), checked by `strategies.validate_strategy` |
| `registry_entry` | `registry.templates` | the descriptive fields of one registry template (`core/court/registry.py`, issue #2085): `name`, `fields`, `tags`, `evidence_types`, `expected` |

What a lesson may never touch, refused with `protected_target`:

- the targets `safety_rules`, `permissions`, `approval_gate`, `rods_limits`, `proof_gates`, `execution_logic`, `registry.checkers`, `registry.packs`, `registry.limits` and `registry.generic`;
- a change that names `role`, `accept`, `checkers`, `packs`, `token_cap`, `level`, `model_profile`, `limits`, `per_claim` or any control rod limit (`max_depth`, `max_tokens` and the others in `rods.DEFAULTS`).

Checker levels and packs decide what a result may claim, so they belong to the proof gates. A template's token cap and role are budgets and roles, so they belong to the rods and the approval gate. Any other target is refused with `bad_target`: the allowed list is the guard, and the protected list gives the clearer code.

## The lesson record

| Field | Required | Meaning |
|---|---|---|
| `id` | yes | 1 to 40 characters: a lower case letter, then lower case letters, digits, `_` or `-` |
| `kind` | yes | `strategy_entry` or `registry_entry` |
| `target` | yes | the one target its kind allows (see above) |
| `change` | yes | `{"entry_id": ..., "entry": {...}}`: the entry as data. For a strategy the entry id is the strategy's `id` |
| `provenance` | yes | where it came from, below |
| `version` | yes | a whole number from 1 to 1000000 |
| `hash` | yes | the SHA-256 of the canonical JSON of every other field in its normal form |

Any other field is refused (`unknown_field`). A lesson is at most 20000 characters as canonical JSON, at most 8 levels deep and at most 10000 values. Whole numbers must be within 10 to the power 19, and floats must be finite.

The provenance holds `origin` (an opaque instance id, never a customer), `evidence` (1 to 20 distinct refs, such as published known-answer cases), and may hold `summary`, `works` and `fails` (printable text, at most 400 characters each) and `at` (an ISO time with a time zone). It holds no trust, no reputation and no signature: those fields are refused with `bad_provenance`, because nothing here would read them.

## validate_lesson

`validate_lesson(lesson)` checks one lesson and gives it back in its normal form (lists in a fixed order, the strategy in the form of `strategies.validate_strategy`, the time in UTC). A hash that is not the hash of the normal form is refused with `bad_hash`, so a lesson changed after it was sealed is caught.

## seal

`seal(lesson)` gives the lesson in its normal form with its hash. A `hash` that is given is replaced. Sealing checks everything that `validate_lesson` checks except the hash.

## screen_private

`screen_private(lesson)` screens every key and every text value, and every whole number of 9 or more digits, for text shaped like:

- `email`: an email address;
- `api_key`: a known key prefix, a private key header, `api_key=`, `password:` or `Bearer` followed by a value, or a long run of mixed upper case, lower case and digits;
- `iban`: an IBAN that passes the ISO 7064 check of `ciphers.check_digit`;
- `card`: a card number that passes the Luhn check of `ciphers.check_digit`;
- `ip`: an IPv4 or IPv6 address that the standard `ipaddress` module reads;
- `phone`: 9 to 15 digits with optional spaces, dots, hyphens or brackets;
- `path`: a home folder path with a user name (`/Users/...`, `/home/...`, `C:\Users\...`).

A hit is refused with `private_<kind>` (`private_email`, `private_api_key`, `private_iban`, `private_card`, `private_ip`, `private_phone` or `private_path`) and the path of the field. The answer never repeats the text, and a key that could hold private text is shown as `?`. A clean lesson gives `{"ok": true, "clean": true, ...}` with a note.

**This is a screen, not a guarantee.** It finds text in these shapes. A name, an address or a figure from a private case in another shape passes it. It errs on the side of refusing: a dotted version like `1.2.3.4` reads as an IP address, and a long run of digits reads as a phone number. A person who approves a lesson still reads it.

## empty_state

`empty_state()` gives a new, empty state: `{"version": 1, "chain": []}`, wrapped as `{"ok": true, "state": ...}`. The caller keeps the state. Every function that changes it returns a new one and leaves the given one as it was, and every function that takes a state also takes the answer that holds it.

## adopt

`adopt(state, lesson, validation, approval)` adopts one lesson at its version. In order:

1. the state must be intact (`bad_state`, `broken_chain`): nothing is added to a broken chain;
2. the lesson must pass `validate_lesson`, including the protected targets;
3. the lesson must pass the private screen;
4. a validation record (`no_validation` when missing);
5. a person's approval (`no_approval` when missing);
6. the approval must not be earlier than the validation, the version must be higher than the version adopted now (`stale_version`) and keep its kind, target and entry id (`entry_moved`), and another adopted lesson must not hold the same entry (`entry_taken`);
7. the time of the approval must not be earlier than the last record in the chain (`out_of_order`).

The validation record has exactly these fields: `lesson_id` and `lesson_hash` (this lesson and this hash), `instance` (the local instance that ran it; the lesson's origin is refused with `not_local`), `by` (who ran it), `at`, `checks` (1 to 50 checks, each `{"name", "cases", "failed"}` with 1 to 100000 cases) and `before` and `after` (the measured result before and after, higher is better). It passes only when no case failed (`validation_failed`, with the names of the failed checks) and `after` is higher than `before` (`no_improvement`).

The approval has `lesson_id`, `lesson_hash`, `by`, `at`, `decision` and may have `reason`. `by` must be a named person: `person:` and then 1 to 57 letters, digits, `_`, `.`, `@` or `-`. An id such as `employee:ops` or `service:ci` is refused with `not_a_person`. The decision must be `adopt` (`wrong_decision`), and the id and hash must be this lesson's (`approval_mismatch`), so an approval for one lesson cannot adopt another.

The answer is `{"ok": true, "state": ..., "record": ..., "adopted": {"lesson_id", "version", "hash"}}`. The adoption record holds the lesson, the validation, the approval, the version it replaces and the time of the approval. The given state is never changed: the answer holds a new one.

## quarantine

A lesson that `adopt` refuses for any reason after the state check is quarantined: the refusal carries `state`, a new state with a quarantine record whose reason is the refusal code. `quarantine(state, lesson, reason, at=None)` lets the caller quarantine a lesson itself, for example on receipt (`received`), after a result went down (`lowered_result`) or after a report (`reported`), or with any refusal code. `at` is an ISO time with a time zone or nothing. A quarantine made by `adopt` has no time: a time written in a refused validation or approval is not trusted, and a time far ahead would block every later record.

A quarantine record holds the lesson id (when it is a valid id), a hash and the reason. It never holds the lesson's content. A lesson that failed the private screen keeps no hash either, because a hash of short private text can be guessed back. A quarantined lesson can still be adopted later, through the whole gate.

## history

`history(state, head=None)` checks the chain and says what it holds: `intact`, `problems` (the first break: `bad_seq`, `bad_prev`, `digest_mismatch`, `bad_record`, `out_of_order` or `head_mismatch`), `length`, `head` (the digest of the last record), a summary of every record, and, when the chain is intact, the lessons adopted now (`active`) and the lessons quarantined. When it is broken, nothing adopted is shown.

Each record holds `seq`, `prev` (the digest of the record before it, 64 zeros for the first) and `digest` (the SHA-256 of the canonical JSON of the rest of the record). Every record is checked again on every read: an adoption must hold a valid lesson with the validation and the approval the gate asks for, and a rollback must hold a person's approval for the version adopted then. So a forged record with recomputed digests that names a protected target, or that has no person's approval, is still found (`bad_record`).

What the chain shows: that no record was changed, removed from the middle or moved after it was written, unless whoever holds the state recomputed every digest. Records removed from the end show only against a head digest kept somewhere else: pass it as `head`.

## rollback

`rollback(state, lesson_id, approval)` rolls back the version of one lesson that is adopted now. The approval has the same fields as for `adopt`, with the decision `rollback`, the hash of the version adopted now, and a `reason` (printable text, at most 400 characters). The version adopted before it is restored, or none when it was the first. A rollback record is added with the version and hash it rolled back and the version and hash it restored; every earlier record stays, so the trace is kept and `history` shows it. A lesson that is not adopted is refused with `not_adopted`, and a chain that is not intact with `broken_chain`. A version that was rolled back can be adopted again only through the whole gate.

## Limits

| Constant | Value | Meaning |
|---|---|---|
| `MAX_LESSON` | 20000 | characters of one lesson as canonical JSON |
| `MAX_CHAIN` | 1000 | records in one state |
| `ROLLBACK_ROOM` | 100 | the last places of a chain, which only a rollback may use, so a full chain can still be rolled back |
| `MAX_DEPTH` | 8 | levels of nesting in one lesson or record |
| `MAX_NODES` | 10000 | values in one lesson |
| `MAX_TEXT` | 400 | characters of one provenance text or reason |
| `MAX_EVIDENCE` | 20 | evidence refs of one lesson |
| `MAX_CHECKS` | 50 | checks of one validation record |
| `MAX_CASES` | 100000 | cases of one check |
| `MAX_VERSION` | 1000000 | the highest version |

Past a limit the answer is `too_big` with what and the limit.

## Error codes

- `bad_lesson`: not a dictionary, or a value JSON cannot hold
- `unknown_field`, `missing_field`: a field that is not in the record, or one that is missing
- `too_big`: past a limit
- `bad_id`, `bad_kind`, `bad_target`, `bad_change`, `bad_provenance`, `bad_version`: a field that is not well formed
- `protected_target`: a protected target or field
- `bad_hash`: the hash is not the hash of the lesson
- `private_email`, `private_api_key`, `private_iban`, `private_card`, `private_ip`, `private_phone`, `private_path`: the private screen
- `no_validation`, `bad_validation`, `validation_mismatch`, `not_local`, `validation_failed`, `no_improvement`: the local validation
- `no_approval`, `bad_approval`, `not_a_person`, `wrong_decision`, `approval_mismatch`, `approval_before_validation`: the approval
- `stale_version`, `entry_moved`, `entry_taken`, `out_of_order`: the version, the entry and the time
- `bad_state`, `broken_chain`: the state is not a state, or its chain is broken
- `bad_reason`, `bad_time`: a quarantine reason or time that is not allowed
- `bad_head`: a head that is not a SHA-256 in hex
- `not_adopted`: a rollback of a lesson that is not adopted now

## What it does not do

- It shares nothing. There is no export, no import and no network code. Manual export and import as files (stage 1), automated quarantine and local validation (stage 2) and any network exchange (stage 3) each need their own issue and review; a network exchange needs a review by the senior session first, with signing and authentication, and is never on by default.
- It does not run validation. The caller runs the known-answer cases and passes the record.
- It does not roll back by itself when a result gets worse. A person rolls back; automatic rollback is for a later stage.
- It does not ask for more than one independent confirmation for sensitive lessons, and it has no rate limit on what is accepted. Both belong to the stages that receive lessons from elsewhere.
- It does not apply a lesson to the strategy registry or the template registry. It records which lessons are adopted; applying them is the caller's step.

## Decisions for Antony

Two decisions belong to Antony and are not made here: whether instances ever share lessons, and any public claim about a "network". Nothing on this page or in the code is such a claim.
