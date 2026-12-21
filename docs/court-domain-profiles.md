# AI court domain profiles: what a job in a field may produce

Status: **design and a validator only, nothing calls it yet** (issue #2198, part of the nth agentic system, issue #2079, the registry in issue #2085 and any-subject mode in issue #2001). This page describes the profile format and `core/court/domain_profiles.py`. The module is plain code: no model, no network, no database, no clock and no randomness, and it names no field, subject, organisation or model.

**Not advice.** Nothing on this page or in the module is financial, medical or legal advice. The example profiles below are design for review. Which profiles ship, and any live-trading feature at all, are decisions for Antony and the security reviewer.

## What it is for

People can give the court any job, so no subject is written into the code. The team for a job comes from data (issue #2085), and so do the rules for a field. A domain profile is that data: it says what a job in a field may produce, what is never done automatically, which people must sign off, and the hard limits that no strategy, lesson or prompt can change. A profile is reviewed in a pull request like a template or a strategy.

## Hard limits are set outside the model

The platform sets a ceiling for each hard limit. The ceilings come from the caller (the operator's settings, the rods in `core/court/rods.py`, issue #2100), never from a profile and never from a model. A profile may only **tighten** a ceiling: it may set a limit lower than or equal to the ceiling, never higher. A profile that tries to set a limit above its ceiling is refused with `lifts_hard_limit`, and the answer names the limit. A profile limit that has no ceiling is refused with `unknown_limit`, because nothing could check it.

Every limit is a maximum (a size, a count, an amount in the smallest unit). That is the only reading in which "the lower value wins" means "the tighter value wins". Raising a ceiling stays a maintainer decision (issue #1842).

## The profile format

A profile is one JSON object. Every field is required; a list or a dictionary may be empty where the table says so. Any other field is refused (`unknown_field`).

| Field | Required | Meaning |
|---|---|---|
| `version` | yes | the format version, `1` |
| `id` | yes | 1 to 40 characters: a lower case letter, then lower case letters, digits, `_` or `-` |
| `name` | yes | printable text, at most 80 characters |
| `roles` | yes | the human roles that may sign off: a list of distinct ids, at most 20, may be empty |
| `outputs` | yes | the allowed outputs: a dictionary from output kind (an id) to the list of roles that must all sign off before it leaves the court; an empty list means no sign-off; at least 1 and at most 50 kinds |
| `never_automatic` | yes | actions that are never done automatically: a list of distinct ids, at most 50, may be empty |
| `limits` | yes | hard numeric limits: a dictionary from limit name (an id) to a whole number from 0 to 1000000000000000, at most 50, may be empty |
| `data` | yes | how data is handled: the three fields below |
| `forbidden` | yes | words and phrases a result may never use: a list of at most 200, may be empty |

The `data` fields:

| Field | Meaning |
|---|---|
| `private` | `true` when results stay inside the tenant unless a person shares them |
| `keep_days` | how many days the case data is kept, a whole number from 0 to 3650 |
| `share_outside` | `true` when a result may be sent outside the tenant at all (still only through the approval gate) |

Rules between fields:

- every role named under `outputs` must be in `roles` (`unknown_role`);
- an action in `never_automatic` that is also an output kind must have at least one sign-off role (`empty_signoff`). An action in `never_automatic` that is not an output kind is not allowed at all; the list says so out loud for the reviewer;
- a forbidden phrase is printable text with at least one letter, digit or `_`, at most 80 characters once folded, and two phrases that fold to the same text are refused (`bad_forbidden`).

An invented example. The field, the roles and the limits are made up for this page:

```json
{
  "version": 1,
  "id": "orchard-logistics",
  "name": "Orchard logistics",
  "roles": ["dispatcher", "safety-officer"],
  "outputs": {
    "analysis": [],
    "scenario": [],
    "route-plan": ["dispatcher"],
    "load-order": ["dispatcher", "safety-officer"]
  },
  "never_automatic": ["load-order", "truck-booking"],
  "limits": {"max_crates_per_order": 400, "max_orders_per_day": 5},
  "data": {"private": true, "keep_days": 30, "share_outside": false},
  "forbidden": ["guaranteed delivery", "risk free"]
}
```

With the ceilings `{"max_crates_per_order": 500, "max_orders_per_day": 5, "max_tokens": 200000}` this profile is valid, and the limits that apply are `{"max_crates_per_order": 400, "max_orders_per_day": 5, "max_tokens": 200000}`. With `"max_crates_per_order": 600` it is refused with `lifts_hard_limit` naming `max_crates_per_order`.

## Forbidden words are a screen, not a guarantee

`check_output` looks for each forbidden phrase in the text. Both sides are folded first: Unicode NFKC, lower case folded, invisible format characters removed and runs of spaces collapsed to one. A phrase matches only as whole words: the characters next to it must not be letters, digits or `_`. So "risk free" matches "Risk  FREE!" and "guarantee" does not match "guaranteed"; a profile that means both lists both.

This is a screen. It catches the plain cases and nothing more: a spelling with dots between the letters, a synonym, another language or a sentence that implies the same thing without the words all pass it. A person still reads a result before it leaves the court on any output that needs a sign-off.

## Example profiles for review (design, not advice)

These are proposals from issue #2198, written here as design for review. None of them ships with this change. They are not financial, medical or legal advice, and which of them ship is a decision for Antony and the security reviewer.

- **Trading and finance.** Outputs: analysis, backtests and scenarios. Backtests are walk-forward, count every strategy tried (the multiple-testing tools in `stats.py`) and report their uncertainty. Paper trading comes first. A live order is in `never_automatic`: it would only ever go through the approval gate, inside hard limits such as a position size and a loss limit that the model cannot change, with a risk officer's sign-off. Forbidden: any promise or implication of profit. Results carry a warning that the activity may be regulated. Any live-trading feature at all is a decision for Antony and the security reviewer.
- **Medical.** For clinicians and researchers, not for patients. Outputs carry evidence grades (issue #1926). No diagnosis and no treatment instruction to a patient. A qualified expert signs off.
- **Defence and security.** Analysis of public information, logistics, and verification of claims and media. Nothing that gives uplift to build or use a weapon, and no targeting (issue #1999). A person controls every decision. A word screen cannot stop uplift; issue #1999 and the people who review the profile do that.
- **Police, advocates and journalists.** The court rules for real people apply (issues #1841, #1849 and #1943). Private by default. A person signs off before anything names a person.
- **Research.** Hypotheses, replication and an honest "cannot decide". A result never claims to prove anything.

## validate_profile

`validate_profile(profile, ceilings)` checks the format, the rules between fields and every hard limit against `ceilings` (a dictionary from limit name to a whole number from 0 to 1000000000000000, at most 50, supplied by the caller). It answers `{"ok": True, "profile": {...}}` with the profile in a normal form: lists sorted, `outputs` and `limits` keyed in sorted order, and each forbidden phrase in its folded form, sorted. The first problem found is the answer; the checks run in the order of the field table, then the limits in name order.

## check_output

`check_output(profile, output_kind, text, signoffs)` checks one result before it leaves the court. `signoffs` is a list of the roles that have signed off. The profile and the arguments are checked first: a role in `signoffs` that the profile does not know is refused with `unknown_role`. Then it refuses, in this order: an output kind that is not allowed (`output_not_allowed`), text that holds a forbidden phrase (`forbidden_word`, with the phrase), and an output whose sign-off roles are not all present (`missing_signoff`, with the missing roles). A forbidden phrase is refused even when every role has signed off. An ok answer is `{"ok": True, "kind", "signed", "screen"}`, where `signed` lists the roles the output kind needs (all of them have signed off) and `screen` says in plain words that the word check is a screen, not a guarantee.

`check_output` gets no ceilings, so it checks the profile's format and the rules between fields, not the hard limits. Load a profile once with `validate_profile` and the ceilings; `check_output` and `effective_limits` also take the answer of `validate_profile`.

## effective_limits

`effective_limits(profile, ceilings)` validates the profile against the ceilings and answers `{"ok": True, "limits": {...}, "tightened": [...]}`. `limits` holds every ceiling: the lower of the profile's limit and the ceiling, or the ceiling itself when the profile sets none. It is never higher than the ceiling. `tightened` names the limits the profile set below its ceiling. A profile that lifts a limit is refused, not cut down, so the attempt is seen.

## Limits

| Constant | Value | Meaning |
|---|---|---|
| `MAX_ROLES` | 20 | roles in a profile |
| `MAX_KINDS` | 50 | output kinds in a profile |
| `MAX_NEVER` | 50 | actions in `never_automatic` |
| `MAX_LIMITS` | 50 | limits in a profile, and ceilings |
| `MAX_FORBIDDEN` | 200 | forbidden phrases in a profile |
| `MAX_PHRASE` | 80 | characters of one folded phrase |
| `MAX_TEXT` | 100000 | characters of a text that `check_output` reads |
| `MAX_SIGNOFFS` | 20 | roles in `signoffs` |
| `MAX_KEEP_DAYS` | 3650 | the highest `keep_days` |
| `MAX_VALUE` | 1000000000000000 | the highest limit or ceiling |

## Error codes

- `bad_profile`: the profile is not a dictionary.
- `unknown_field`: a field that is not in the table above.
- `missing_field`: a required field is missing.
- `bad_version`, `bad_id`, `bad_name`, `bad_roles`, `bad_outputs`, `bad_never_automatic`, `bad_limits`, `bad_data`, `bad_forbidden`: that field is wrong.
- `unknown_role`: an output, or a sign-off given to `check_output`, names a role the profile does not have.
- `empty_signoff`: an action in `never_automatic` is an output kind with no sign-off role.
- `bad_ceilings`: the ceilings are not a dictionary from limit name to a whole number in range.
- `unknown_limit`: a profile limit has no ceiling.
- `lifts_hard_limit`: a profile limit is above its ceiling; the answer names the limit.
- `too_big`: more roles, kinds, actions, limits, ceilings, phrases, sign-offs or characters than the limits allow.
- `bad_kind`, `bad_text`, `bad_signoffs`: that argument of `check_output` is wrong.
- `output_not_allowed`: the output kind is not in the profile.
- `forbidden_word`: the text holds a forbidden phrase.
- `missing_signoff`: a role that must sign off has not.

## Decisions for Antony and the security reviewer

- which profiles ship, if any, and who reviews each one;
- any live-trading feature at all, and every ceiling it would need;
- the platform ceilings themselves (issue #1842);
- whether a profile's `data` rules are enforced, and where.

## What is not built

- No profile ships. The examples above are design for review.
- Nothing calls the module yet: no orchestrator, runner, approval gate or report reads a profile.
- No live order, live trade or any outward action of any field.
- Limits that are not numbers, such as a list of allowed instruments, are not in the format.
- The `data` rules are checked for their shape only; nothing enforces them yet.
- The word screen does not understand meaning; see above.
- The module does not decide whether a result is true, and it is not advice of any kind.
